"""A frozen buy quantity is a ceiling. Filling fewer shares at the open is flagged, never fatal or credited."""
import hashlib
import json
import os
import subprocess

import pandas as pd
import pytest

import run_operations as ops
import run_platform as platform
from algo.paper_control import only_reduced_buys, reconcile
from algo.risk_gate import Market, Order
from tests.test_operations import NOW, reports  # noqa: F401  (fixture)

CHARGES = ops.Config().costs.charges


def ledger(shares):
    """Day-24 statement for `shares` of X bought at an open of 100 (100.05 with slippage)."""
    positions = "symbol,entry_date,shares,entry_price,last_price,unrealised_pnl\n"
    value = 1e6
    if shares:
        positions += f"X,2026-12-24,{shares},100.05,100,{-.05 * shares}\n"
        value -= .05 * shares + CHARGES("BUY", 100.05 * shares)
    return positions, value


def watch(reports, frozen_rows, shares):
    root, history = reports
    d = root / "reports/paper"
    frozen = d / "orders/2026-12-23.csv"
    with frozen.open("a") as f:
        f.writelines(f"BUY,{sym},{qty},100,2026-12-23\n" for sym, qty in frozen_rows)
    header = (d / "orders/2026-12-22.csv").read_text()
    (d / "orders/2026-12-24.csv").write_text(header)
    (d / "next_orders.csv").write_text(header)
    positions, value = ledger(shares)
    (d / "positions.csv").write_text(positions)
    path = d / "execution/2026-12-24.json"
    proof = json.loads(path.read_text())
    proof.update(prices={"X": {"open": 100., "close": 100.}} if shares else {},
                 sha256=hashlib.sha256(frozen.read_bytes()).hexdigest())
    path.write_text(json.dumps(proof))
    (d / "equity.csv").write_text("Date,equity\n2026-12-21,1000000\n2026-12-22,1000000\n"
                                  f"2026-12-23,1000000\n2026-12-24,{value}\n")
    reg = ops.load_registrations()[0][0]
    return ops.audit(root, reg, history, NOW, {"X": "Tech", "Y": "Power"})[0]


@pytest.mark.parametrize("frozen_rows,shares,short", [
    ([("X", 10)], 9, [["X", 10, 9]]),                  # trimmed at the open
    ([("X", 10), ("Y", 5)], 10, [["Y", 5, 0]]),        # one buy skipped
    ([("X", 10)], 0, [["X", 10, 0]]),                  # every buy skipped
])
def test_watchdog_flags_a_reduced_buy(reports, frozen_rows, shares, short):
    record = watch(reports, frozen_rows, shares)
    assert record["execution"] == "BUY_REDUCED" and record["reduced_buys"] == short


def test_watchdog_still_rejects_a_larger_buy(reports):
    with pytest.raises(ValueError, match="reconciliation"):
        watch(reports, [("X", 10)], 11)


@pytest.mark.parametrize("fills", [
    {("BUY", "A"): 11, ("SELL", "B"): 5},                       # more than frozen
    {("BUY", "A"): 9, ("SELL", "B"): 4},                        # exit size differs
    {("BUY", "A"): 9},                                          # exit missing
    {("BUY", "A"): 9, ("SELL", "B"): 5, ("BUY", "C"): 1},       # unplanned trade
])
def test_other_differences_are_not_excused(fills):
    orders = [Order("A", "BUY", 10, 100), Order("B", "SELL", 5, 100)]
    assert not only_reduced_buys(reconcile(orders, fills))


@pytest.mark.parametrize("shares,status,credit", [(10, "PASS", 1), (9, "BUY_REDUCED", 0), (0, "BUY_REDUCED", 0)])
def test_review_credits_only_an_exact_fill(tmp_path, shares, status, credit):
    def commit(stamp):
        env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
        for args in [["add", "."], ["-c", "user.name=Test", "-c", "user.email=t@example.invalid",
                                    "commit", "-qm", "fixture", "--allow-empty"]]:
            subprocess.run(["git", *args], cwd=tmp_path, env=env, check=True)

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    d = tmp_path / "reports/paper"
    (d / "orders").mkdir(parents=True)
    (d / "execution").mkdir()
    header = "side,symbol,est_price,est_shares,for_session_after\n"
    (d / "orders/2026-12-21.csv").write_text(header)
    commit("2026-12-21T15:00:00Z")
    frozen = d / "orders/2026-12-22.csv"
    frozen.write_text(header + "BUY,A,100,10,2026-12-22\n")
    commit("2026-12-22T15:00:00Z")
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=tmp_path, text=True).strip()
    positions, value = ledger(shares)
    (d / "positions.csv").write_text(positions.replace("X,2026-12-24", "A,2026-12-23"))
    (d / "trades.csv").write_text("\n")
    pd.Series([1e6, 1e6, value], index=pd.to_datetime(["2026-12-21", "2026-12-22", "2026-12-23"]),
              name="equity").to_csv(d / "equity.csv")
    (d / "execution/2026-12-23.json").write_text(json.dumps(dict(
        session="2026-12-23", decision="2026-12-22", commit=sha,
        sha256=hashlib.sha256(frozen.read_bytes()).hexdigest(),
        prices={"A": {"open": 100., "close": 100.}} if shares else {})))
    (d / "orders/2026-12-23.csv").write_text(header)
    (d / "next_orders.csv").write_text(header)
    commit("2026-12-23T14:00:00Z")
    out = platform.account(tmp_path, dict(strategy="rsi2", forward_start="2026-12-21"),
                           platform.publication_history(tmp_path),
                           pd.Timestamp("2026-12-23 23:20", tz="Asia/Kolkata"), {"A": "tech"},
                           {"A": Market(100., 1e8, 100.)}, False)
    assert out["execution"] == status and out["verified_rebalances"] == credit


def test_review_does_not_fail_the_run_for_a_reduced_buy(monkeypatch, tmp_path, capsys):
    result = dict(expected_session="2026-12-31", market_checks=dict(unavailable=[]),
                  accounts=[dict(strategy="rsi2", through="2026-12-31", issues=[], publication="TIMELY",
                                 sector_check={"status": "PASS"}, execution="BUY_REDUCED")])
    monkeypatch.setattr(platform, "build", lambda *a, **k: result)
    monkeypatch.setattr(platform, "summary", lambda r: "summary\n")
    monkeypatch.setattr("sys.argv", ["run_platform.py", "--reports-repo", str(tmp_path),
                                     "--out", str(tmp_path / "out")])
    platform.main()
    assert "::warning::" in capsys.readouterr().out
    result["accounts"][0]["execution"] = "FILL_MISMATCH"
    monkeypatch.setattr("sys.argv", ["run_platform.py", "--reports-repo", str(tmp_path),
                                     "--out", str(tmp_path / "out2")])
    with pytest.raises(SystemExit, match="Paper control exception"):
        platform.main()
