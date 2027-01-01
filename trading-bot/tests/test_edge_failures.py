"""Regressions: index removal with an open holding, Yahoo outages, cache ranges, position cap."""
import sys
import types
from datetime import time

import pandas as pd

import paper_forward as f
from algo.data import download_frames
from algo.risk_gate import Limits, Market, Order, Portfolio, check_order


def fake_yahoo(monkeypatch, history):
    ticker = lambda name: types.SimpleNamespace(history=lambda **kw: history(name, **kw))
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=ticker))
    monkeypatch.setattr("algo.data.time.sleep", lambda s: None)


def bars(start):
    return pd.DataFrame(1.0, index=pd.bdate_range(start, "2026-12-30"),
                        columns=["Open", "High", "Low", "Close", "Volume"])


def test_network_error_is_not_cached_as_missing(monkeypatch, tmp_path):
    def down(name, **kw):
        raise ConnectionError("offline")
    fake_yahoo(monkeypatch, down)
    assert download_frames(["A"], "2026-12-01", cache_dir=tmp_path)[0] == {}
    fake_yahoo(monkeypatch, lambda name, **kw: bars(kw["start"]))
    assert "A" in download_frames(["A"], "2026-12-01", cache_dir=tmp_path)[0]


def test_cache_respects_requested_range(monkeypatch, tmp_path):
    fake_yahoo(monkeypatch, lambda name, **kw: bars(kw["start"]))
    download_frames(["A"], "2026-12-01", cache_dir=tmp_path)
    frames, _ = download_frames(["A"], "2026-01-01", cache_dir=tmp_path)
    assert frames["A"].index[0] == pd.Timestamp("2026-01-01")


def test_removed_index_member_is_carried_for_exit_only():
    previous = {"OLD": "Metals", "KEEP": "Power"}
    sectors, carried = f.carry_removed(members={"KEEP"}, sectors={"KEEP": "Power"},
                                       previous=previous, active={"OLD", "KEEP"})
    assert sectors["OLD"] == "Metals" and carried == {"OLD": "Metals"}


def test_position_cap_values_holdings_at_market():
    pf = Portfolio(equity=100_000, cash=50_000, day_start_equity=100_000, positions={"A": 95})
    # 95 held at 100 plus 5 at a lower limit of 98 is 9.99% at market, 9.80% at the limit.
    d = check_order(Order("A", "BUY", 6, 98.0), pf, Market(100.0, 1e9), Limits(), time(10, 0))
    assert not d.allowed


def test_carried_symbol_can_be_held_but_not_bought():
    from tests.test_paper_forward import DAY, SEC, All, decisions, panel
    from algo.engine import Config, run_backtest
    seed = dict(cash=1e6, equity=1e6, positions=pd.DataFrame(), blocked=[], orders=decisions().iloc[:0])
    r = run_backtest(panel(), All(), Config(paper_state=seed, sectors=SEC, start=DAY, no_entry=frozenset("A")))
    assert "A" not in r.next_orders.symbol.tolist() and "B" in r.next_orders.symbol.tolist()
