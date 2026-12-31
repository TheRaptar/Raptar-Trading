"""Synthetic failure drills. No broker or network access."""
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from algo import benchmark, nse
from algo.costs import DeliveryCosts
from algo.engine import Config, run_backtest
from algo.execution import impact_bps, schedule_cost_bps, twap_schedule, vwap_schedule
from algo.provenance import Manifest
from algo.reconciliation import Report, replay
from algo.risk_gate import Limits, Market, Order, Portfolio, check_exposure
from run_build_history import adjustment_factor, adjust
from tests.test_algo import Manual, flat_panel
from tests.test_benchmark import PRICE, tri_frame


@pytest.mark.parametrize("where", [0, 900, -1])
def test_missing_official_session_is_never_carried(where):
    gap = PRICE.index[where]
    result, status = benchmark.load_benchmark_tr(
        PRICE, "NIFTY 50", Manifest(), fetch_tri=lambda *_: tri_frame().drop(gap))
    assert pd.isna(result.at[gap]) and status == "INCOMPLETE"


def test_duplicate_dates_and_missing_dates():
    keys = {"gross_tri": ("gross",)}
    row = {"Date": "30 Dec 2026", "gross": "1,000"}
    assert len(nse.parse_rows([row, row], keys)) == 1
    for bad in (dict(row, gross=11), dict(row, Date="bad")):
        with pytest.raises(nse.IndexDataError):
            nse.parse_rows([row, bad], keys)


def test_evidence_bound_to_universe_calendar_prices_and_actual_series(monkeypatch):
    monkeypatch.setattr(nse, "fetch_tri", lambda *_: tri_frame())
    m = Manifest()
    load = lambda fetch: benchmark.load_universe_benchmarks("nifty500", "NIFTY 500", PRICE, m, fetch)[0]
    series = load(lambda _: None)
    assert not benchmark.primary_verified(series, m, "nifty500", PRICE.index)
    series = load(lambda _: PRICE)
    assert benchmark.primary_verified(series, m, "nifty500", PRICE.index)
    assert not benchmark.primary_verified(series, m, "nifty50", PRICE.index)
    assert not benchmark.primary_verified(series, m, "nifty500", PRICE.index[:-1])
    series.iloc[3] += 1
    assert not benchmark.primary_verified(series, m, "nifty500", PRICE.index)


@pytest.mark.parametrize("bad", [np.nan, np.inf, True, -1, 1.5, "2", None])
def test_unknown_holdings_cannot_enable_a_sale_or_buy(bad):
    pf = Portfolio(10000., 8000., 10000., {"XX": bad})
    for side in ("BUY", "SELL"):
        assert not check_exposure(Order("XX", side, 2, 101), pf, Market(101, 1e8), Limits()).allowed


def test_bad_limits_counters_and_side():
    pf, o, m = Portfolio(10000, 8000, 10000), Order("XX", "BUY", 2, 101), Market(101, 1e8)
    assert check_exposure(o, pf, m, Limits()).allowed
    assert not check_exposure(o, pf, m, Limits(max_position_pct=np.nan)).allowed
    assert not check_exposure(o, replace(pf, orders_today=-1), m, Limits()).allowed
    assert not check_exposure(replace(o, side=None), pf, m, Limits()).allowed
    assert not check_exposure(replace(o, stop=0), pf, m, Limits()).allowed


@pytest.mark.parametrize("qty,profile", [([1, 0], [0, 1]), ([1, 1], [1]), ([0, 0], [1, 1]),
                                         ([1.5], [1]), ([1], [np.nan]), ([1, 2], [-1, 1])])
def test_impossible_slice_has_no_cost_estimate(qty, profile):
    with pytest.raises(ValueError):
        schedule_cost_bps(qty, 5000, .02, profile)


def test_integer_conservation_and_invalid_inputs():
    assert list(vwap_schedule(101, [0, 9, 1])) == [0, 91, 10]
    assert schedule_cost_bps([0, 5], 5000, .02, [0, 1]) == pytest.approx(impact_bps(5, 5000, .02))
    with pytest.raises(ValueError):
        twap_schedule(1.5)
    with pytest.raises(ValueError):
        impact_bps(5, 0, .02)


def test_missing_volatility_history_does_not_fall_back_to_flat():
    p = flat_panel()
    p.close.iloc[15, 0] = np.nan
    desired = pd.DataFrame(False, index=p.dates, columns=p.symbols)
    desired.iloc[25:35] = True
    with pytest.raises(ValueError, match="volatility"):
        run_backtest(p, Manual(desired), Config(max_positions=1, min_adv=0, slippage_model="impact"))


DAY = "2026-12-30"
SELL = Order("XX", "SELL", 10, 100.)
FIRST = Report("paper", DAY, "intent", "order", "event-1", "XX", "SELL", "PARTIAL", 4, 100., "t1")
LAST = replace(FIRST, status="FILLED", shares=6, price=99., event_id="event-2", trade_id="t2")
ACK = replace(FIRST, status="ACK", shares=0, price=0., event_id="ack", trade_id="")


def check(events, qty=10, sold=994., **changes):
    snapshots = dict(opening_cash=500., opening_positions={"XX": 10},
                     closing_cash=500. + sold - (DeliveryCosts().charges("SELL", sold) if sold else 0),
                     closing_positions={"XX": 10 - qty} if qty < 10 else {})
    return replay("paper", DAY, {"intent": SELL}, events, **{**snapshots, **changes})


def test_restart_idempotent_partial_fills_charge_dp_once():
    expected = check([ACK, FIRST, LAST])
    assert check([ACK, FIRST, FIRST, LAST, FIRST]) == expected
    assert expected["status"] == "MATCH"
    assert expected["orders"]["intent"]["vwap"] == pytest.approx(99.4)
    assert expected["orders"]["intent"]["adverse_bps"] == pytest.approx(60)


def test_hold_on_empty_unknown_partial_cancel_or_reject():
    assert replay("paper", DAY, {}, [], opening_cash=10., opening_positions={},
                  closing_cash=10., closing_positions={})["status"] == "HOLD"
    for rows in ([], [ACK], [replace(ACK, status="REJECTED")]):
        assert check(rows, 0, 0)["status"] == "HOLD"
    for rows in ([FIRST], [FIRST, replace(ACK, status="CANCELLED")]):
        result = check(rows, 4, 400)
        assert result["status"] == "HOLD" and result["orders"]["intent"]["remaining"] == 6


@pytest.mark.parametrize("change", [dict(account="other"), dict(session="2026-12-29"), dict(side="BUY"),
                                    dict(symbol="YY"), dict(order_id="other"), dict(intent_id="lost"),
                                    dict(shares=5), dict(shares=7), dict(trade_id="t1"),
                                    dict(price=np.nan), dict(event_id="event-1"), dict(status="PARTIAL")])
def test_mismatches_halt(change):
    with pytest.raises(ValueError):
        check([FIRST, replace(LAST, **change)])


def test_terminal_and_snapshot_disagreements():
    with pytest.raises(ValueError, match="terminal"):
        check([replace(ACK, status="CANCELLED"), FIRST, LAST])
    with pytest.raises(ValueError, match="holdings"):
        check([FIRST, LAST], closing_positions={"XX": 1})
    with pytest.raises(ValueError, match="cash"):
        check([FIRST, LAST], closing_cash=1494.)
    with pytest.raises(ValueError, match="oversell"):
        check([FIRST, LAST], opening_positions={"XX": 9})


@pytest.mark.parametrize("purpose", ["Bonus 2:1 redeemable preference shares", "Bonus RPS 2:1",
                                     "Issue of bonus debentures 1:1", "Bonus 1:2.5", "Bonus 1:1 cancelled",
                                     "Bonus 2:1 and rights 1:3", "Bonus 1:2, split from 10 to 5"])
def test_unverified_entitlement_never_multiplies_ordinary_shares(purpose):
    assert adjustment_factor(purpose) is None
    assert adjustment_factor("Bonus shares 1:2") == pytest.approx(2/3)


def test_duplicate_conflicting_and_missing_ex_dates():
    px = pd.DataFrame({"SYMBOL": "A", "date": pd.to_datetime(["2005-01-03", "2005-01-05"]),
                       "TOTTRDQTY": [10, 20], **{k: [100, 50] for k in ("OPEN", "CLOSE", "HIGH", "LOW")}})
    event = pd.DataFrame([dict(SYMBOL="A", date=px.date[1], factor=.5, purpose="Bonus 1:1")])
    out, checks = adjust(px, pd.concat([event, event]))
    assert len(checks) == 1 and out.CLOSE[0] == 50.
    with pytest.raises(ValueError, match="conflicting"):
        adjust(px, pd.concat([event, event.assign(factor=.25)]))
    missing = event.assign(date=pd.Timestamp("2005-01-04"))
    out, checks = adjust(px, missing)
    assert not checks.applied.any() and out.CLOSE[0] == 100.


def test_iso_date_is_not_interpreted_as_year_day_month():
    data = nse.parse_rows([{"date": "2026-04-03", "price": 50}], {"price": ("price",)})
    assert data.index[0] == pd.Timestamp("2026-04-03")
