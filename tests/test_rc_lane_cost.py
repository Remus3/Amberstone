"""tools/rc_lane_cost.py: RM-2205 (W50-RC-4) USD per lane commit next to the baseline.

MAIN ruling 2026-12-13 (docs/rulings/2026-12-13-mf5-lane-restart.md) item 2: true-audit
re-arms only at opus effort medium (RM-2139); its first 20 runs after the restart are
the trial, and RC prints USD per commit for them next to the 3.78 baseline.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from ops.loop import lane_run_ledger as RL
from tools import rc_lane_cost as LC

REPO_ROOT = Path(__file__).resolve().parent.parent
CONFIG = REPO_ROOT / "ops" / "loop" / "config.json"


def _usage(lane: str, minute: int, cost: float, effort: str = "medium") -> dict:
    return {"ts": f"2026-12-14T10:{minute:02d}:30-06:00", "note": f"lane-s144-{lane}",
            "rc": 0, "cost_usd": cost, "model": "claude-opus-5-5", "effort": effort}


def _cycle(lane: str, minute: int, commits: int) -> dict:
    return {"lane": lane, "started": f"2026-12-14T10:{minute:02d}:00-06:00",
            "ended": f"2026-12-14T10:{minute:02d}:31-06:00", "own_commits": commits}


def _write_tree(root: Path, usage: list, cycles: list) -> None:
    upath = root / RL.USAGE_REL
    upath.parent.mkdir(parents=True, exist_ok=True)
    upath.write_bytes("".join(json.dumps(r) + "\n" for r in usage).encode("ascii"))
    cdir = root / RL.CYCLES_REL
    cdir.mkdir(parents=True, exist_ok=True)
    by_lane: dict = {}
    for c in cycles:
        by_lane.setdefault(c["lane"], []).append(c)
    for lane, rows in by_lane.items():
        (cdir / f"s144_{lane}_cycles.jsonl").write_bytes(
            "".join(json.dumps(r) + "\n" for r in rows).encode("ascii"))


# ------------------------------------------------------------------ RM-2139 config


def test_true_audit_effort_is_medium_in_config_and_ledger_trial() -> None:
    cfg = json.loads(CONFIG.read_text(encoding="ascii"))
    assert cfg["lane_effort"]["true-audit"] == "medium"
    assert RL.EFFORT_TRIAL["true-audit"] == "medium"
    assert cfg["executor_effort"] == "high"  # every other lane keeps the control


def test_true_audit_trial_window_is_twenty_runs() -> None:
    assert RL.EFFORT_TRIAL_RUNS == {"true-audit": 20}
    assert set(RL.EFFORT_TRIAL_RUNS) <= set(RL.EFFORT_TRIAL)


def test_dated_effort_measure_skips_the_run_counted_lane() -> None:
    assert sorted(RL.effort_trial_measure([], [])) == ["ds", "research"]


# ------------------------------------------------------------------ rc_lane_cost


def test_baseline_is_mains_3_78_for_true_audit() -> None:
    assert LC.BASELINE_USD_PER_COMMIT == {"true-audit": 3.78}


def test_usd_per_commit_joins_cycles_to_runs_and_prints_the_baseline() -> None:
    usage = [_usage("true-audit", 1, 3.0), _usage("true-audit", 2, 2.0),
             _usage("true-audit", 3, 4.0), _usage("repo", 4, 9.0)]
    cycles = [_cycle("true-audit", 1, 1), _cycle("true-audit", 2, 0),
              _cycle("true-audit", 3, 2), _cycle("repo", 4, 5)]
    doc = LC.lane_cost(usage, cycles, "true-audit")
    assert (doc["runs"], doc["usd"], doc["commits"]) == (3, 9.0, 3)
    assert doc["usd_per_commit"] == 3.0
    assert doc["usd_per_run"] == 3.0
    assert doc["baseline_usd_per_commit"] == 3.78
    assert doc["unattributed_runs"] == 0
    line = LC.format_line(doc)
    assert "usd/commit 3.00" in line
    assert "baseline 3.78" in line


def test_a_run_without_a_cycle_is_counted_unattributed_not_hidden() -> None:
    usage = [_usage("true-audit", 1, 3.0), _usage("true-audit", 2, 2.0)]
    doc = LC.lane_cost(usage, [_cycle("true-audit", 1, 1)], "true-audit")
    assert doc["unattributed_runs"] == 1
    assert doc["commits"] == 1


def test_windows_first_last_since_and_effort() -> None:
    usage = [_usage("true-audit", 1, 1.0, "high"), _usage("true-audit", 2, 2.0),
             _usage("true-audit", 3, 3.0), _usage("true-audit", 4, 4.0)]
    cycles = [_cycle("true-audit", m, 1) for m in (1, 2, 3, 4)]
    assert LC.lane_cost(usage, cycles, "true-audit", {"first": 2})["usd"] == 3.0
    assert LC.lane_cost(usage, cycles, "true-audit", {"last": 2})["usd"] == 7.0
    assert LC.lane_cost(usage, cycles, "true-audit", {"effort": "medium", "first": 2})["usd"] == 5.0
    since = LC.lane_cost(usage, cycles, "true-audit",
                         {"since": "2026-12-14T10:03:00-06:00"})
    assert (since["runs"], since["usd"], since["commits"]) == (2, 7.0, 2)


def test_trial_takes_the_first_twenty_runs_at_the_trial_effort() -> None:
    usage = [_usage("true-audit", 0, 50.0, "high")]
    usage += [_usage("true-audit", m, 1.0) for m in range(1, 26)]
    cycles = [_cycle("true-audit", m, 1) for m in range(26)]
    doc = LC.trial(usage, cycles)["true-audit"]
    assert (doc["runs"], doc["usd"], doc["commits"]) == (20, 20.0, 20)
    assert doc["trial_runs"] == 20
    assert doc["trial_complete"] is True
    assert doc["effort"] == "medium"


def test_empty_usage_yields_a_defined_zero_row_with_the_baseline() -> None:
    doc = LC.trial([], [])["true-audit"]
    assert (doc["runs"], doc["usd"], doc["commits"]) == (0, 0.0, 0)
    assert doc["usd_per_commit"] is None
    assert doc["trial_complete"] is False
    line = LC.format_line(doc)
    assert line.startswith("true-audit: runs 0/20")
    assert "usd/commit n/a" in line
    assert "baseline 3.78" in line


def test_cli_trial_prints_one_line_per_trial_lane(tmp_path: Path) -> None:
    _write_tree(tmp_path, [_usage("true-audit", 1, 3.5)], [_cycle("true-audit", 1, 1)])
    r = subprocess.run([sys.executable, str(REPO_ROOT / "tools" / "rc_lane_cost.py"),
                        "--trial", "--root", str(tmp_path)], cwd=str(REPO_ROOT),
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    lines = r.stdout.splitlines()
    assert lines == ["true-audit: runs 1/20 usd 3.50 commits 1 usd/run 3.50 "
                     "usd/commit 3.50 baseline 3.78 (effort medium, unattributed 0)"]


def test_cli_on_an_empty_tree_exits_zero_with_the_baseline(tmp_path: Path) -> None:
    r = subprocess.run([sys.executable, str(REPO_ROOT / "tools" / "rc_lane_cost.py"),
                        "--trial", "--json", "--root", str(tmp_path)], cwd=str(REPO_ROOT),
                       capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    doc = json.loads(r.stdout)
    assert doc["true-audit"]["runs"] == 0
    assert doc["true-audit"]["baseline_usd_per_commit"] == 3.78
