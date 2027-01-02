"""Scripted prices through the real runner: dividend, split, three missed sessions, then an exit."""
import json
import os
import subprocess

import pandas as pd
import pytest

import paper_forward as f
import run_operations as ops
import run_paper as runner
import run_platform as review
from algo.risk_gate import Market
from algo.strategies import Signals, Strategy
from tests.test_paper_forward import All, decisions, panel

SYMBOLS = [f"S{i:03d}" for i in range(500)]
SECTORS = {s: f"Sector {i}" for i, s in enumerate(SYMBOLS)}
DIVIDEND, SPLIT = pd.Timestamp("2026-12-29"), pd.Timestamp("2026-12-31")
REGISTERED = [reg for reg, _ in runner.load_registrations()]
NAMES = [reg["strategy"] for reg in REGISTERED]


def raw(symbol, day):
    if symbol == "S000" and day >= DIVIDEND:
        return 98.0                                     # Rs 2 dividend
    if symbol == "S001" and day >= SPLIT:
        return 20.0                                     # 5 for 1
    return 100.0


def sessions(start, end):
    return pd.bdate_range(start, end).difference(pd.DatetimeIndex(runner.HOLIDAYS))


def bars(days, closes):
    x = pd.DataFrame(dict(open=closes, high=[c * 1.01 for c in closes], low=[c * .99 for c in closes],
                          close=closes, volume=1e7), index=days)
    return x.assign(**{"dividends": 0.0, "stock splits": 0.0})


class Hold(Strategy):
    stop_atr_mult = None
    wanted = ["S000", "S001"]

    def __init__(self, name="rsi2"):
        self.name = name

    def signals(self, p):
        want = pd.DataFrame(False, index=p.close.index, columns=p.close.columns)
        want[[s for s in self.wanted if s in want]] = True
        return Signals(want, p.close)


class World:
    """A git-backed report repository and the exchange and vendor as seen at a scripted time."""

    def __init__(self, root, monkeypatch):
        self.root, self.now = root, pd.Timestamp("2026-12-22 22:30", tz="Asia/Kolkata")
        monkeypatch.setattr(runner, "market_now", lambda: self.now)
        monkeypatch.setattr(runner, "load_registrations", lambda: [(reg, Hold(reg["strategy"])) for reg in REGISTERED])
        monkeypatch.setattr(runner, "load_members", self.members)
        monkeypatch.setattr(runner, "download_frames", self.vendor)
        monkeypatch.setattr(f, "archive_index", lambda day: ({"NIFTY 50": 100.0, "NIFTY 500": 100.0}, {}))
        monkeypatch.setattr(f, "archive_equities", self.exchange)
        paper = root / "reports/paper"
        paper.mkdir(parents=True)
        (paper / "opening_adjustment.json").write_text(json.dumps(
            dict(original=f.ORIGINAL, accounts={n: dict(after=1e6) for n in NAMES})))
        header = "side,symbol,est_price,est_shares,for_session_after\n"
        for d in self.folders():
            (d / "orders").mkdir(parents=True)
            pd.Series([1e6, 1e6], index=pd.to_datetime(["2026-12-21", "2026-12-22"]), name="equity").to_csv(d / "equity.csv")
            for name, text in (("trades.csv", "\n"), ("positions.csv", "\n"),
                               ("orders/2026-12-22.csv", header), ("next_orders.csv", header)):
                (d / name).write_text(text)
        self.git("init", "-q")
        self.commit()

    def folders(self):
        paper = self.root / "reports/paper"
        return [paper, paper / "shadow" / NAMES[1], paper / "shadow" / NAMES[2]]

    def members(self, index, out):
        (out / "members.csv").write_text("Symbol,Industry\n" + "".join(f"{s},{v}\n" for s, v in SECTORS.items()))
        return set(SYMBOLS), "scripted"

    def vendor(self, symbols, start, *args, **kwargs):
        """Yahoo: history restated for every action that has happened by now."""
        today = self.now.tz_localize(None).normalize()
        days = sessions("2025-10-01", today)
        plain = bars(days, [100.0] * len(days))
        frames = {s: plain.copy() for s in symbols}
        for sym, ex, column, value, factor in (("S000", DIVIDEND, "dividends", 2.0, .98),
                                               ("S001", SPLIT, "stock splits", 5.0, .2)):
            if ex <= today:
                closes = [raw(sym, d) if d >= ex else raw(sym, d) * factor for d in days]
                frames[sym] = bars(days, closes)
                frames[sym].loc[ex, column] = value
        return frames, plain[["close"]].copy()

    def exchange(self, day):
        """NSE: unadjusted bars."""
        c = [raw(s, day) for s in SYMBOLS]
        return pd.DataFrame(dict(SYMBOL=SYMBOLS, OPEN=c, HIGH=[x * 1.01 for x in c], LOW=[x * .99 for x in c],
                                 CLOSE=c, TOTTRDQTY=1e7)), {}

    def git(self, *args):
        stamp = self.now.isoformat()
        env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                              cwd=self.root, env=env, check=True, capture_output=True, text=True).stdout

    def commit(self):
        """As the workflow does: guard, then publish."""
        self.git("add", "reports")
        changed = self.git("diff", "--cached", "--name-only").split()
        f.check_publication(self.root, changed, self.now)
        if changed:
            self.git("commit", "-qm", "publish")

    def run(self, when):
        self.now = pd.Timestamp(when, tz="Asia/Kolkata")
        f.main(self.root)
        self.commit()

    def equity(self, d):
        return pd.read_csv(d / "equity.csv", index_col=0, parse_dates=True)["equity"]

    def proof(self, day, d=None):
        return json.loads(((d or self.folders()[0]) / f"execution/{day}.json").read_text())

    def check(self, day):
        """Watchdog and review over everything published, with raw exchange quotes for `day`."""
        history = review.publication_history(self.root)
        quotes = {s: Market(raw(s, pd.Timestamp(day)), 1e9, raw(s, pd.Timestamp(day))) for s in SYMBOLS[:2]}
        out = []
        for reg in REGISTERED:
            record = ops.audit(self.root, reg, history, self.now, SECTORS)[0]
            seen = review.account(self.root, reg, history, self.now, SECTORS, quotes, False)
            assert not [i for i in seen["issues"] if "mark differs" in i], seen["issues"]
            assert seen["sector_check"]["status"] == "PASS" and seen["publication"] == "TIMELY"
            out.append((record["execution"], seen["execution"]))
        return out


def one_account(tmp_path, orders, held=False, stamp="2026-12-22T17:31:07Z"):
    """An account as of 22 December with a frozen basket, ready to advance to the 23rd."""
    d = tmp_path / "reports/paper"
    (d / "orders").mkdir(parents=True)
    cost = f.CFG.costs.charges("BUY", 10_000) if held else 0.0
    pd.Series([1e6, 1e6 - cost], index=pd.to_datetime(["2026-12-21", "2026-12-22"]), name="equity").to_csv(d / "equity.csv")
    (d / "trades.csv").write_text("\n")
    (d / "positions.csv").write_text("symbol,entry_date,shares,entry_price,last_price,unrealised_pnl\n"
                                     "A,2026-12-22,100,100,100,0\n" if held else "\n")
    frozen = d / "orders/2026-12-22.csv"
    orders.to_csv(frozen, index=False)
    (d / "next_orders.csv").write_bytes(frozen.read_bytes())
    history = {frozen.relative_to(tmp_path).as_posix(): [("frozen", stamp)]}

    def advance(market=None, data=None):
        data = data or panel()
        f.step(tmp_path, d, REGISTERED[0], All(), data, dict.fromkeys("ABC", "Financial Services"), history,
               pd.Timestamp("2026-12-23 19:00", tz="Asia/Kolkata"), data.benchmark, market=market)
    return d, advance


def test_actions_and_missed_sessions_need_no_manual_repair(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    main_account = world.folders()[0]
    world.run("2026-12-23 19:00")                       # decides two buys
    world.run("2026-12-24 19:00")                       # fills them
    held = pd.read_csv(main_account / "positions.csv")
    assert held.symbol.tolist() == ["S000", "S001"]
    # Nothing runs on 28, 29 or 30. The next runs record them one at a time, then today.
    for when in ("19:00", "19:05", "19:10", "19:15"):
        world.run(f"2026-12-31 {when}")
    for day in ("2026-12-28", "2026-12-29", "2026-12-30"):
        for d in world.folders():
            assert pd.read_csv(d / f"orders/{day}.csv").empty
            assert world.proof(day, d)["missed"] is True
    world.run("2027-01-01 19:00")
    assert world.proof("2026-12-29")["actions"]["S000"]["dividend"] == 2.0
    assert world.proof("2026-12-31")["actions"]["S001"]["split"] == 5.0
    assert world.proof("2027-01-01")["units"] == pytest.approx({"S000": 1 / .98, "S001": 5.0})
    # Neither the dividend nor the split creates or destroys money, and share counts are untouched.
    for d in world.folders():
        eq = world.equity(d)
        assert eq.loc["2026-12-28":].values == pytest.approx([eq.loc["2026-12-24"]] * 5, abs=.01)
        assert pd.read_csv(d / "positions.csv").shares.tolist() == held.shares.tolist()
    assert world.check("2027-01-01") == [("NO_TRADES", "NO_TRADES")] * 3
    # The split stock is then sold: same units, priced at five times the raw open less slippage.
    monkeypatch.setattr(Hold, "wanted", ["S000"])
    world.run("2027-01-04 19:00")
    world.run("2027-01-05 19:00")
    sold = pd.read_csv(main_account / "trades.csv")
    assert sold.symbol.tolist() == ["S001"] and sold.exit_price.iloc[0] == pytest.approx(100 * (1 - .0005))
    assert world.check("2027-01-05") == [("LEDGER_MATCH", "PASS")] * 3


def test_review_right_after_catching_up_reports_missed(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    for when in ("2026-12-23 19:00", "2026-12-24 19:00", "2026-12-29 19:00", "2026-12-29 19:05"):
        world.run(when)                                 # 28 is missed, 29 is on time
    assert world.check("2026-12-29") == [("NO_TRADES", "MISSED")] * 3


def test_late_basket_with_orders_is_still_rejected(tmp_path, monkeypatch):
    world = World(tmp_path, monkeypatch)
    world.run("2026-12-23 19:00")
    history = review.publication_history(tmp_path)
    key = "reports/paper/orders/2026-12-23.csv"
    history[key] = [(history[key][0][0], "2026-12-24T04:00:00Z")]       # 09:30 IST
    world.now = pd.Timestamp("2026-12-24 19:00", tz="Asia/Kolkata")
    with pytest.raises(ValueError, match="decision publication"):
        ops.audit(tmp_path, REGISTERED[0], history, world.now, SECTORS)
    _, advance = one_account(tmp_path / "late", decisions().iloc[:2], stamp="2026-12-23T04:00:00Z")
    with pytest.raises(ValueError, match="late"):
        advance()
    with pytest.raises(ValueError, match="outside publication"):
        f.check_publication(tmp_path, [f"reports/paper/{p}orders/2026-12-23.csv"
                                       for p in ("", "shadow/rsi2_timestop/", "shadow/rsi2_sectorcap/")], world.now)


@pytest.mark.parametrize("held", [True, False])
def test_unexplained_price_break(tmp_path, held):
    """A halving with no reported action stops a holding, but only drops a pending buy."""
    d, advance = one_account(tmp_path, decisions().iloc[1:1] if held else decisions().iloc[:2], held=held)
    market = {"A": dict(open=50.0, high=51.0, low=49.0, close=50.0, volume=1e7, prev_close=100.0, factor=1.0)}
    if held:
        with pytest.raises(ValueError, match="unexplained price break.*A"):
            advance(market)
        return
    advance(market)
    assert json.loads((d / "execution/2026-12-23.json").read_text())["unpriced_buys"] == ["A"]
    assert pd.read_csv(d / "positions.csv").symbol.tolist() == ["B"]


def test_vendor_gap_takes_the_exchange_bar(tmp_path):
    """The vendor has no bar today for a holding: price it from NSE rather than from nothing."""
    d, advance = one_account(tmp_path, decisions().iloc[1:1], held=True)
    market = {"A": dict(open=102.0, high=103.0, low=101.0, close=102.0, volume=1e7, prev_close=100.0, factor=1.0)}
    data = panel()
    for frame in (data.open, data.high, data.low, data.close, data.volume):
        frame.loc[frame.index[-1], "A"] = float("nan")
    advance(market, data)
    assert pd.read_csv(d / "positions.csv").last_price.tolist() == [102.0]


def test_record_holds_the_price_used_to_mark(tmp_path):
    """Vendor and exchange within a paisa: equity and the execution record must still agree."""
    d, advance = one_account(tmp_path, decisions().iloc[1:1], held=True)
    market = {"A": dict(open=100.0, high=101.0, low=99.0, close=100.008, volume=1e7, prev_close=100.0, factor=1.0)}
    advance(market)
    mark = json.loads((d / "execution/2026-12-23.json").read_text())["prices"]["A"]["close"]
    assert mark == pd.read_csv(d / "positions.csv").last_price.iloc[0]


def test_known_action_and_dividend_factors():
    day, prev = pd.Timestamp("2026-12-23"), pd.Timestamp("2026-12-22")
    frame = bars(pd.DatetimeIndex([prev, day, day + pd.Timedelta(days=5)]), [100.0, 60.0, 60.0])
    rows = {str(x.date()): {"A": dict(open=c, high=c, low=c, close=c, volume=1e6)}
            for x, c in ((prev, 100.0), (day, 60.0))}
    known = pd.DataFrame(dict(symbol=["A"], date=[day]))
    row = f.market_rows(dict(active=rows), {"A": frame}, prev, day, known)["A"]
    assert row["factor"] == pytest.approx(100 / 60)          # reviewed demerger: value unchanged
    frame.loc[day, "dividends"] = 1.0
    frame.loc[frame.index[-1], "stock splits"] = 2.0         # later split: Yahoo halved the old dividend
    row = f.market_rows(dict(active=rows), {"A": frame}, prev, day, known.iloc[:0])["A"]
    assert row["factor"] == pytest.approx(1 / (1 - 2 / 100))


def test_replay_check_reproduces_the_record_and_catches_a_change(tmp_path, monkeypatch):
    import verify_replay
    world = World(tmp_path, monkeypatch)
    for day in ("2026-12-23", "2026-12-24"):               # the 24th fills two buys
        world.run(f"{day} 19:00")
    monkeypatch.setattr(f, "completed_inputs", f.completed_inputs)    # restore what main() wraps
    verify_replay.main(str(tmp_path))                      # the entry point CI runs, both checks
    # Code that prices fills differently from the published record must be reported.
    real = f.Config
    monkeypatch.setattr(f, "Config", lambda **kw: real(slippage_bps=50.0, **kw))
    monkeypatch.setattr(ops, "audit", lambda *a, **k: (dict(session="-", execution="-", equity=0),))
    problems = verify_replay.replay(tmp_path, missed=False)
    assert any("equity.csv" in p for p in problems) and any("positions.csv" in p for p in problems)
