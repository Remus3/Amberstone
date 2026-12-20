"""S144-P-1282: the lane run ledger reads a cycle's own_commits through a vetted shape.

ops/loop/lane_run_ledger.py summed `int(c.get("own_commits") or 0)` in daily_figures
and _window, and tools/rc_lane_cost.py did the same in _commits_for. The cycle rows are
JSON read back from a gitignored jsonl that read_jsonl already promises to read
fail-soft ("a bad line is skipped"), yet one JSON-valid row whose own_commits was a
non-numeric string, a list or an object raised ValueError / TypeError and took the whole
daily line, the trial measure and the cost tool down with it; a bool, a float or a
negative number was counted as a commit count it is not, and zero_commit_cycles read
plain truthiness, so a "0" string counted as a committing cycle.

The driver writes own_commits as len(...) (a non-negative int); cycle_commits keeps only
that shape, the same one ops/loop/lane_backoff.own_commits accepts, and counts anything
else as 0. A BOM-prefixed jsonl also lost its first row (json.loads refuses a leading
U+FEFF); read_jsonl now decodes utf-8-sig.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from ops.loop import lane_run_ledger as RL
from tools import rc_lane_cost as LC

REPO_ROOT = Path(__file__).resolve().parent.parent
DAY = "2026-11-01"

# Every JSON value a foreign or hand-edited cycle row could carry that is not a
# non-negative int, plus the one good row each test also holds.
FOREIGN = ["x", "3", [1], {"n": 1}, None, True, False, -2, 2.5, 1e3]


def _cycle(commits, lane="repo", hour=10):
    return {"lane": lane, "started": f"{DAY}T{hour:02d}:00:00-06:00",
            "ended": f"{DAY}T{hour:02d}:00:31-06:00", "own_commits": commits}


def test_cycle_commits_keeps_only_a_non_negative_int():
    for good in (0, 1, 4, 250):
        assert RL.cycle_commits({"own_commits": good}) == good
    for bad in FOREIGN:
        assert RL.cycle_commits({"own_commits": bad}) == 0, bad
    assert RL.cycle_commits({}) == 0


def test_cycle_commits_never_raises_on_a_non_dict_record():
    for rec in (None, [], "row", 3):
        assert RL.cycle_commits(rec) == 0


def test_daily_figures_survive_foreign_own_commits():
    cycles = [_cycle(c) for c in FOREIGN] + [_cycle(4)]
    fig = RL.daily_figures([], cycles, DAY)
    assert fig["lane_commits"] == 4


def test_window_counts_only_vetted_commits_and_zero_cycles():
    usage = [{"ts": f"{DAY}T10:00:05-06:00", "note": "lane-s144-repo", "cost_usd": 8.0,
              "model": "m"}]
    cycles = [_cycle(c) for c in FOREIGN] + [_cycle(4)]
    win = RL._window(usage, cycles, "repo", DAY, "2026-11-02")
    assert win["lane_commits"] == 4
    assert win["usd_per_lane_commit"] == 2.0
    # Every foreign row reads as 0 commits, so each one is a zero-commit cycle - the
    # same reading lane_commits takes ("3" and True included, not just the falsy ones).
    assert win["zero_commit_cycles"] == len(FOREIGN)


def test_rc_lane_cost_join_survives_foreign_own_commits():
    usage = [{"ts": f"{DAY}T{h:02d}:00:10-06:00", "note": "lane-s144-repo", "rc": 0,
              "cost_usd": 1.0, "model": "m", "effort": "high"} for h in range(1, 5)]
    cycles = [_cycle("x", hour=1), _cycle([2], hour=2), _cycle(True, hour=3), _cycle(5, hour=4)]
    doc = LC.lane_cost(usage, cycles, "repo")
    assert doc["runs"] == 4
    assert doc["commits"] == 5
    assert doc["unattributed_runs"] == 0


def test_read_jsonl_keeps_the_first_row_of_a_bom_file(tmp_path):
    path = tmp_path / "rows.jsonl"
    body = "".join(json.dumps({"n": n}) + "\n" for n in range(3))
    path.write_bytes(b"\xef\xbb\xbf" + body.encode("ascii"))
    assert [r["n"] for r in RL.read_jsonl(path)] == [0, 1, 2]


def test_a_bom_cycles_file_reaches_the_daily_line(tmp_path):
    cdir = tmp_path / RL.CYCLES_REL
    cdir.mkdir(parents=True)
    (cdir / "s144_repo_cycles.jsonl").write_bytes(
        b"\xef\xbb\xbf" + (json.dumps(_cycle(3)) + "\n").encode("ascii"))
    assert RL.today_daily(tmp_path, DAY)["lane_commits"] == 3


def test_no_bare_int_read_of_own_commits_is_left():
    # Positive control first: the pattern matches the spelling this row removed.
    pattern = re.compile(r"int\(\s*\w+\.get\(\s*[\"']own_commits[\"']")
    assert pattern.search('int(c.get("own_commits") or 0)')
    for rel in ("ops/loop/lane_run_ledger.py", "tools/rc_lane_cost.py"):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert not pattern.search(text), rel
