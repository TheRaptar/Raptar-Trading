"""Benchmark total-return series with explicit provenance: official TRI > estimate from dividend yield > assumed constant."""
from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd

from . import nse


def load_benchmark_tr(price: pd.Series, index_name: str, manifest=None, fetch_tri=None, fetch_dy=None, const_div: float = 0.013,
                      same_index: bool = True, fetch_proxy=None, proxy_tickers=(), price_proxy_ticker: str | None = None, proxy_note: str = ""):
    """Returns (TRI level aligned to the price dates, status). `price` is the price index used for the same dates."""
    fetch_tri = fetch_tri or nse.fetch_tri
    fetch_dy = fetch_dy or nse.fetch_dividend_yield
    dates = price.index
    if (not isinstance(dates, pd.DatetimeIndex) or dates.hasnans or len(dates) < 2
            or not dates.is_unique or not dates.is_monotonic_increasing or not dates.equals(dates.normalize())
            or not np.isfinite(price).all() or not (price > 0).all()):
        raise ValueError("invalid benchmark calendar or price levels")
    label = f"{index_name} total return index"
    try:
        df = fetch_tri(index_name, dates[0] - pd.Timedelta(days=5), dates[-1])
    except nse.IndexDataError:
        raise
    except Exception:
        df = pd.DataFrame()
    if df is not None and len(df):
        if ("gross_tri" not in df or not isinstance(df.index, pd.DatetimeIndex)
                or not df.index.is_unique or df.index.hasnans or not df.index.is_monotonic_increasing
                or df.index.tz != dates.tz):
            raise nse.IndexDataError("invalid gross TRI schema or duplicate session")
        raw = pd.to_numeric(df["gross_tri"], errors="coerce")
        lvl = raw.reindex(dates)
        extra = len(raw.loc[dates[0]:dates[-1]].index.difference(dates))
        valid = np.isfinite(lvl) & (lvl > 0)
        missing = int((~valid).sum())
        lvl = lvl.where(valid)
        corr = lvl.pct_change(fill_method=None).corr(price.pct_change(fill_method=None)) if valid.sum() > 2 else np.nan
        years = (dates[-1] - dates[0]).days / 365.25
        uplift = ((lvl.iloc[-1] / lvl.iloc[0]) / (price.iloc[-1] / price.iloc[0])) ** (1 / years) - 1
        ok = (len(lvl) > 100 and not missing and not extra
              and (corr >= 0.98 and 0 <= uplift <= 0.05 if same_index else corr >= 0.95))
        status = ("VERIFIED" if same_index else "UNCONFIRMED") if ok else "INCOMPLETE"
        if manifest is not None:
            manifest.add(label, status, f"NSE Indices ({index_name} gross TRI)",
                         note=f"{missing} missing or invalid sessions, {extra} unexpected dates, "
                              f"daily correlation {corr:.3f}, implied dividend uplift {uplift:.2%}/yr",
                         series=lvl, missing=missing, unexpected=extra, same_index=same_index)
        return lvl, status
    rejected = []                                                          # why each proxy was not used, shown in the report
    for tk in (proxy_tickers if fetch_proxy is not None else ()):          # market-traded ETF whose NAV tracks the TRI (less a small fee)
        try:
            px = fetch_proxy(tk)
        except Exception:
            px = None
        if px is None or len(px) < 100:
            rejected.append(f"{tk}: download failed or too short")
            continue
        dropped = 0
        if same_index:                                                     # an ETF tracks its index: a price far off its usual ratio is a bad print
            ratio = (px / price.reindex(px.index)).dropna()
            off = (ratio / ratio.rolling(21, center=True, min_periods=5).median() - 1).abs()
            bad = off[off > 0.05].index
            if len(bad) <= 0.01 * len(ratio):                              # many bad days = bad source; leave it for the checks to reject
                px, dropped = px.drop(bad), len(bad)
        cleaned = f"; {dropped} bad price days dropped (more than 5% off the usual ETF/index ratio)" if dropped else ""
        lvl = px.reindex(px.index.union(dates)).ffill().reindex(dates)
        cover = px.reindex(dates).notna().mean()
        corr = lvl.pct_change().corr(price.pct_change())
        years = (dates[-1] - dates[0]).days / 365.25
        uplift = ((lvl.iloc[-1] / lvl.iloc[0]) / (price.iloc[-1] / price.iloc[0])) ** (1 / years) - 1
        if cover >= 0.97 and corr >= (0.98 if same_index else 0.95) and (not same_index or 0.0 <= uplift <= 0.05):
            if manifest is not None:
                manifest.add(label, "UNCONFIRMED", f"{tk} adjusted price (ETF proxy via Yahoo)",
                             note=f"official TRI not downloadable; ETF NAV tracks the TRI less a small fee; correlation {corr:.3f}; implied dividend uplift {uplift:.2%}/yr{cleaned}. {proxy_note}".strip(), series=px)
            return lvl * (price.iloc[0] / lvl.iloc[0]), "UNCONFIRMED"
        rejected.append(f"{tk} rejected: coverage {cover:.1%}, correlation {corr:.3f}, dividend uplift {uplift:.2%}/yr{cleaned}")
    if price_proxy_ticker and fetch_proxy is not None:
        try:
            pp = fetch_proxy(price_proxy_ticker)
        except Exception:
            pp = None
        if pp is not None and len(pp) > 100 and pp.reindex(dates).notna().mean() >= 0.97:
            lv = pp.reindex(pp.index.union(dates)).ffill().reindex(dates)
            ret = lv.pct_change().fillna(0.0) + const_div / 252
            if manifest is not None:
                manifest.add(label, "ESTIMATED", f"{price_proxy_ticker} price index + constant {const_div:.1%} dividend yield",
                             note=f"official TRI not downloadable; dividends are an assumption. {proxy_note}".strip(), series=pp)
            return price.iloc[0] * (1 + ret).cumprod(), "ESTIMATED"
    try:
        dy = fetch_dy(index_name, dates[0] - pd.Timedelta(days=5), dates[-1])
    except nse.IndexDataError:
        raise
    except Exception:
        dy = pd.Series(dtype=float)
    if dy is not None and len(dy) > 100:
        dyd = dy.reindex(dates.union(dy.index)).ffill().reindex(dates)
        ret = price.pct_change().fillna(0.0) + dyd.fillna(const_div * 100) / 100 / 252
        lvl = price.iloc[0] * (1 + ret).cumprod()
        if manifest is not None:
            manifest.add(label, "ESTIMATED", f"price index + NSE dividend-yield history ({index_name})",
                         note="official TRI not downloadable; daily yield/252 added to the price return", series=dy)
        return lvl, "ESTIMATED"
    ret = price.pct_change().fillna(0.0) + const_div / 252
    lvl = price.iloc[0] * (1 + ret).cumprod()
    if manifest is not None:
        manifest.add(label, "ASSUMED", f"price index + constant {const_div:.1%} dividend yield", note="; ".join(["no TRI or dividend-yield data could be downloaded"] + rejected))
    return lvl, "ASSUMED"


PRICE_PROXY = {"nifty200": "^CNX200", "nifty500": "^CRSLDX"}


def _digest(series):
    return hashlib.sha256(pd.util.hash_pandas_object(series, index=True).values.tobytes()).hexdigest()


def primary_verified(series, manifest, index, dates):
    """Tie the primary evidence to the actual series presented for evaluation."""
    entry = manifest.entries.get("primary gross TRI") if manifest else None
    return bool(entry and entry.status == "VERIFIED" and index and entry.checks.get("universe") == index
                and series is not None and series.index.equals(dates)
                and _digest(series) == entry.checks.get("levels_sha256"))


def load_universe_benchmarks(index: str, index_name: str, nsei: pd.Series, manifest, fetch):
    """Only an official TRI with a matching price index can support the benchmark gates."""
    if index not in ("nifty50", "nifty200", "nifty500") or index_name.lower().replace(" ", "") != index:
        raise ValueError("index name and registered universe disagree")
    nifty50 = dict(fetch_proxy=fetch, proxy_tickers=("NIFTYBEES.NS",))
    if index == "nifty50":
        tri, status = load_benchmark_tr(nsei, index_name, manifest, **nifty50)
        matched, secondary = True, None
    else:
        ticker = PRICE_PROXY[index]
        try:
            raw = fetch(ticker)
        except Exception:
            raw = None
        if raw is not None and not raw.index.is_unique:
            raise nse.IndexDataError("duplicate price index session")
        prices = raw.reindex(nsei.index) if raw is not None else None
        matched = prices is not None and np.isfinite(prices).all() and (prices > 0).all()
        tri, status = load_benchmark_tr(prices if matched else nsei, index_name, manifest,
                                       fetch_proxy=lambda _: raw, price_proxy_ticker=ticker,
                                       same_index=bool(matched), proxy_note=f"{ticker} price proxy")
        secondary, _ = load_benchmark_tr(nsei, "NIFTY 50", manifest, **nifty50)
    if manifest is not None:
        manifest.add("primary gross TRI", status, index_name, series=tri, universe=index,
                     levels_sha256=_digest(tri),
                     note="Matched price index" if matched else "No complete matching price index")
    return tri, secondary
