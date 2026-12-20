"""tools/rc_lane_cost.py first true-audit pass (S144-T-2842..2847; S144-R-130).

Each test names the defect it pins. The tool is read-only and reports USD per lane
commit; every defect below made it either crash on one junk row or print a number
that looked clean while its input was missing or unpriced.
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

from ops.loop import lane_run_ledger as RL
from tools import rc_lane_cost as LC

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = REPO_ROOT / "tools" / "rc_lane_cost.py"


def _usage(minute: int, cost: object, lane: str = "true-audit", effort: str = "medium",
           ts: str | None = None) -> dict:
    return {"ts": ts or f"2026-12-14T10:{minute:02d}:30-06:00", "note": f"lane-s144-{lane}",
            "rc": 0, "cost_usd": cost, "effort": effort}


def _cycle(minute: int, commits: object, lane: str = "true-audit",
           ended: str | None = None) -> dict:
    return {"lane": lane, "started": f"2026-12-14T10:{minute:02d}:00-06:00",
            "ended": ended or f"2026-12-14T10:{minute:02d}:31-06:00", "own_commits": commits}


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(REPO_ROOT),
                          capture_output=True, text=True, check=False, timeout=120)


# ------------------------------------------------ S144-T-2842: worktree default root


def _fake_main_and_linked(tmp_path: Path) -> tuple[Path, Path]:
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "w").mkdir(parents=True)
    linked = tmp_path / "linked"
    linked.mkdir()
    (linked / ".git").write_bytes(
        f"gitdir: {(main / '.git' / 'worktrees' / 'w').as_posix()}\n".encode("ascii"))
    return main, linked


def test_default_root_of_a_linked_worktree_is_the_main_checkout(tmp_path: Path) -> None:
    main, linked = _fake_main_and_linked(tmp_path)
    assert LC.default_root(linked) == main


def test_default_root_of_a_main_checkout_or_non_git_dir_is_itself(tmp_path: Path) -> None:
    main, _linked = _fake_main_and_linked(tmp_path)
    assert LC.default_root(main) == main
    plain = tmp_path / "plain"
    plain.mkdir()
    assert LC.default_root(plain) == plain


def test_cli_default_root_reads_the_main_checkout_files(tmp_path: Path, monkeypatch) -> None:
    main, linked = _fake_main_and_linked(tmp_path)
    upath = main / RL.USAGE_REL
    upath.parent.mkdir(parents=True)
    upath.write_bytes((json.dumps(_usage(1, 2.5)) + "\n").encode("ascii"))
    monkeypatch.setattr(LC, "_ROOT", linked)
    out = LC.collect(LC.parse_args(["--lane", "true-audit"]))
    assert out["true-audit"]["runs"] == 1
    assert out["true-audit"]["usd"] == 2.5


def test_cli_missing_usage_file_warns_on_stderr_and_still_exits_zero(tmp_path: Path) -> None:
    r = _run("--trial", "--json", "--root", str(tmp_path))
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["true-audit"]["runs"] == 0
    assert "no usage file" in r.stderr


def test_cli_present_usage_file_writes_nothing_to_stderr(tmp_path: Path) -> None:
    upath = tmp_path / RL.USAGE_REL
    upath.parent.mkdir(parents=True)
    upath.write_bytes((json.dumps(_usage(1, 1.0)) + "\n").encode("ascii"))
    r = _run("--trial", "--root", str(tmp_path))
    assert r.returncode == 0, r.stderr
    assert r.stderr == ""


# ------------------------------------------------ S144-T-2843: unpriced runs are counted


def test_unpriced_run_is_counted_and_named_on_the_line() -> None:
    usage = [_usage(1, 2.0), _usage(2, None)]
    doc = LC.lane_cost(usage, [_cycle(1, 1), _cycle(2, 1)], "true-audit")
    assert (doc["runs"], doc["usd"], doc["unpriced_runs"]) == (2, 2.0, 1)
    assert "unpriced 1" in LC.format_line(doc)


def test_all_priced_keeps_the_line_byte_identical() -> None:
    doc = LC.lane_cost([_usage(1, 3.5)], [_cycle(1, 1)], "true-audit")
    assert doc["unpriced_runs"] == 0
    assert LC.format_line(doc) == ("true-audit: runs 1 usd 3.50 commits 1 usd/run 3.50 "
                                   "usd/commit 3.50 baseline 3.78 (effort any, unattributed 0)")


@pytest.mark.parametrize("cost", [math.nan, math.inf, -math.inf, "1.5", True, [1]])
def test_non_finite_or_non_number_cost_is_unpriced_never_nan(cost: object) -> None:
    doc = LC.lane_cost([_usage(1, 2.0), _usage(2, cost)], [], "true-audit")
    assert doc["usd"] == 2.0
    assert doc["unpriced_runs"] == 1
    assert "nan" not in LC.format_line(doc)
    json.dumps(doc, allow_nan=False)


# ------------------------------------------------ S144-T-2844: junk own_commits


@pytest.mark.parametrize("junk", ["abc", [1], {"n": 1}, -3, True, 1.9, math.nan])
def test_junk_own_commits_never_raises_and_credits_zero(junk: object) -> None:
    doc = LC.lane_cost([_usage(1, 1.0)], [_cycle(1, junk)], "true-audit")
    assert doc["commits"] == 0
    assert doc["unattributed_runs"] == 0


def test_integer_own_commits_still_credit() -> None:
    doc = LC.lane_cost([_usage(1, 1.0)], [_cycle(1, 2)], "true-audit")
    assert doc["commits"] == 2


# ------------------------------------------------ S144-T-2845: out-of-range times


def test_year_one_naive_timestamp_is_skipped_not_raised() -> None:
    usage = [_usage(0, 5.0, ts="0001-01-01T00:00:00"), _usage(1, 1.0)]
    doc = LC.lane_cost(usage, [_cycle(1, 1)], "true-audit")
    assert (doc["runs"], doc["usd"], doc["commits"]) == (1, 1.0, 1)


def test_cycle_ending_at_datetime_max_is_skipped_not_raised() -> None:
    cycles = [_cycle(1, 1, ended="9999-12-31T23:59:59+00:00"), _cycle(1, 1)]
    doc = LC.lane_cost([_usage(1, 1.0)], cycles, "true-audit")
    assert doc["commits"] == 1


def test_non_dict_rows_are_skipped_not_raised() -> None:
    doc = LC.lane_cost([None, "x", 3, _usage(1, 1.0)], [None, [1], _cycle(1, 1)], "true-audit")
    assert (doc["runs"], doc["commits"]) == (1, 1)


# ------------------------------------------------ S144-T-2846: --since is validated


def test_unparseable_since_raises_instead_of_dropping_the_filter() -> None:
    with pytest.raises(ValueError, match="since"):
        LC.lane_cost([_usage(1, 1.0)], [], "true-audit", {"since": "not-a-date"})


def test_cli_unparseable_since_exits_two_with_no_stdout(tmp_path: Path) -> None:
    r = _run("--since", "yesterday", "--root", str(tmp_path))
    assert r.returncode == 2
    assert r.stdout == ""
    assert "--since" in r.stderr


def test_valid_date_since_still_filters() -> None:
    usage = [_usage(1, 1.0, ts="2026-12-13T10:00:00-06:00"), _usage(2, 2.0)]
    doc = LC.lane_cost(usage, [], "true-audit", {"since": "2026-12-14"})
    assert doc["usd"] == 2.0


# ------------------------------------------------ S144-T-2847: non-ASCII lane name


def test_line_is_ascii_even_for_a_non_ascii_note() -> None:
    doc = LC.lane_cost([_usage(1, 1.0, lane="tr\u00fce")], [], "tr\u00fce")
    line = LC.format_line(doc)
    line.encode("ascii")
    assert line.startswith("tr\\xfce: runs 1")
