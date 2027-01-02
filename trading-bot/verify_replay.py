#!/usr/bin/env python3
"""Recompute published paper sessions on a disposable copy with live data. Publishes nothing.

Two checks: the latest session replayed on time, and the one before it treated as missed and
caught up. Money, holdings and fills must match the published record exactly.
"""
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd

import paper_forward as forward
import run_operations as ops
import run_paper as runner
import run_platform as review

PAPER = "reports/paper"


def git(root, *args, env=None):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True, env=env)


def table(text):
    return pd.read_csv(io.StringIO(text)) if text.strip() else pd.DataFrame()


def recorded(source, session):
    """The commit that first published this session."""
    return git(source, "log", "--format=%H", "--diff-filter=A", "--",
               f"{PAPER}/execution/{session}.json").split()[-1]


def folders(root):
    base = root / PAPER
    return [(reg, base / "shadow" / s.name if reg.get("shadow_of") else base)
            for reg, s in runner.load_registrations()]


def differences(source, work, ref, session, decisions):
    out = []
    for reg, folder in folders(work):
        rel, name = folder.relative_to(work).as_posix(), reg["strategy"]

        def both(file):
            return table(git(source, "show", f"{ref}:{rel}/{file}")), table((folder / file).read_text())

        for file, keys in (("equity.csv", None), ("positions.csv", "symbol"), ("trades.csv", "symbol")):
            old, new = both(file)
            if keys and len(old):
                old, new = (x.sort_values([keys, "entry_date"]).reset_index(drop=True) if len(x) else x
                            for x in (old, new))
            try:
                pd.testing.assert_frame_equal(old, new, check_dtype=False, check_like=True, atol=.005, rtol=0)
            except AssertionError as e:
                out.append(f"{name} {file}: {str(e).splitlines()[0]}")
        if decisions:
            old, new = both("next_orders.csv")
            want = [] if old.empty else old[["side", "symbol", "est_shares"]].values.tolist()
            got = [] if new.empty else new[["side", "symbol", "est_shares"]].values.tolist()
            if want != got:
                print(f"::warning::{name} {session} decisions differ (vendor history may have moved): {want} vs {got}")
        proof = f"execution/{session}.json"
        old = json.loads(git(source, "show", f"{ref}:{rel}/{proof}"))["prices"]
        new = json.loads((folder / proof).read_text())["prices"]
        if old.keys() != new.keys() or any(abs(old[s][k] - new[s][k]) > .005 for s in old for k in ("open", "close")):
            out.append(f"{name} {proof}: prices {old} vs {new}")
    return out


def publish(work, now):
    stamp = now.isoformat()
    env = dict(os.environ, GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    git(work, "add", PAPER)
    changed = git(work, "diff", "--cached", "--name-only").split()
    forward.check_publication(work, changed, now)
    git(work, "-c", "user.name=Replay", "-c", "user.email=replay@example.invalid",
        "commit", "-qm", "Disposable replay", env=env)


def replay(source, missed):
    sessions = sorted(p.stem for p in (source / PAPER / "execution").glob("20??-??-??.json"))
    latest = sessions[-1]
    first = sessions[-2] if missed else latest
    now = pd.Timestamp(f"{latest} 19:00", tz="Asia/Kolkata")
    runner.market_now = lambda: now
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp).resolve() / "evidence"
        subprocess.check_call(["git", "clone", "-q", str(source), str(work)])
        git(work, "checkout", "-q", f"{recorded(source, first)}^")
        problems = []
        for session in sessions[sessions.index(first):]:
            forward.main(work)
            publish(work, now)
            late = session != latest
            # After a missed day the later session differs by design, so compare only the missed one.
            if late or not missed:
                problems += differences(source, work, recorded(source, session), session, not missed)
            if late and any(len(table((d / "next_orders.csv").read_text())) for _, d in folders(work)):
                problems.append(f"{session} was missed but published decisions")
        history = review.publication_history(work)
        members = pd.read_csv(work / PAPER / "members.csv")
        sectors = {r.Symbol: str(r.Industry).strip() for r in members.itertuples()}
        sectors.update(runner.carried_sectors(work / PAPER))
        for reg, _ in folders(work):
            record = ops.audit(work, reg, history, now, sectors)[0]
            print(f"::notice::{'catch-up' if missed else 'replay'} {reg['strategy']} {record['session']} "
                  f"{record['execution']} equity {record['equity']}")
    return problems


def main(path):
    source = Path(path).resolve()
    original = forward.completed_inputs

    def inspected(members, day, active, **kwargs):
        result = original(members, day, active, **kwargs)
        frames, year = result[0][0], day - pd.Timedelta(days=365)
        found = {s: forward.events(frames[s], year, day) for s in sorted(active)}
        paid = [s for s, (_, dividend) in found.items() if dividend]
        print(f"::notice::Yahoo reports dividends in the past year for {len(paid)} of {len(found)} active stocks")
        return result

    forward.completed_inputs = inspected
    problems = replay(source, missed=False) + replay(source, missed=True)
    for problem in problems:
        print(f"::error::{problem}"[:900])
    if problems:
        raise SystemExit("Replay does not match the published record.")
    print("::notice::Replay matches the published record. Nothing was published.")


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception as exc:
        print(f"::error::{type(exc).__name__}: {exc}"[:900])
        raise
