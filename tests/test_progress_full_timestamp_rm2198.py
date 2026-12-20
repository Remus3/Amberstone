# arch: tests for the progress-file `updated` rule (RM-2198) | section=tests | frozen=no
"""RM-2198 - a progress file's `updated` must be a full ISO datetime.

An agent wrote `"updated": "2026-12-11"`. Every reader takes a bare date as
local midnight, so a run that had just reported read as silent for 1300
minutes. Two halves are pinned here:

- the prompts: every tracked agent prompt that spells out the progress row's
  fields also says what `updated` must hold, and the command it gives really
  prints such a value;
- RC's own reader (tools/progress_watch.py): a bare date says nothing about
  the time of day, so a live row's age comes from the file's mtime, the kit's
  own fallback for an `updated` it cannot read. Before this the watch pass
  alerted on a live run and the reaper could mark it failed.

Everything runs on tmp_path; the live progress dir is never read.
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, rel: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


pw = _load("rc_tools_progress_watch_rm2198", "tools/progress_watch.py")
checklist = _load("rc_fleet_checklist_rm2198", "ops/fleet_kit/fleet_checklist.py")

# 14:00 local on a fixed day, so "today at midnight" is always 14 h earlier
# whatever zone the box is in.
NOW = datetime(2026, 12, 11, 14, 0, 0).timestamp()
BARE = "2026-12-11"


# ---------------------------------------------------------------- the prompts

PROMPT_GLOBS = ("tools/*.md", "ops/loop/prompts/*.md")
KNOWN = {"ops/loop/prompts/drain_w23_common.md", "ops/loop/prompts/drain_w23_verifier.md"}
OPS_DOC = "docs/OPERATIONS.md"
ROW_SHAPE = re.compile(r'"eta_s".{0,80}"updated"')
EXAMPLE = re.compile(r"for example (\d{4}-\d\d-\d\dT\S+)")
COMMAND = re.compile(r'`python -c "([^"`]+)"`')


def _row_lines(text: str) -> list[str]:
    return [line for line in text.splitlines() if ROW_SHAPE.search(line)]


def _rule_gaps(line: str) -> list[str]:
    """What a line naming the row's fields fails to say about `updated`."""
    gaps = []
    if "FULL ISO datetime" not in line:
        gaps.append("no FULL ISO datetime rule")
    if "never a bare date" not in line:
        gaps.append("does not forbid a bare date")
    if not EXAMPLE.search(line):
        gaps.append("no example value")
    if not COMMAND.search(line):
        gaps.append("no command that prints the value")
    return gaps


def _prompt_rows() -> dict[str, list[str]]:
    out = {}
    for pattern in PROMPT_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            rows = _row_lines(path.read_text(encoding="utf-8"))
            if rows:
                out[path.relative_to(ROOT).as_posix()] = rows
    return out


def _ruled_lines() -> list[tuple[str, str]]:
    rows = [(name, line) for name, lines in _prompt_rows().items() for line in lines]
    ops = _row_lines((ROOT / OPS_DOC).read_text(encoding="utf-8"))
    return rows + [(OPS_DOC, line) for line in ops]


def test_the_prompt_sweep_finds_the_known_rows():
    assert set(_prompt_rows()) >= KNOWN


def test_every_prompt_naming_the_row_states_the_updated_rule():
    bad = {name: _rule_gaps(line) for name, line in _ruled_lines() if _rule_gaps(line)}
    assert not bad, bad


def test_operations_carries_the_line_for_hand_written_prompts():
    assert _row_lines((ROOT / OPS_DOC).read_text(encoding="utf-8"))


def test_the_rule_check_sees_the_shape_that_was_filed():
    old = 'write P.json {"task","pct","step","eta_s","status","updated"} atomically'
    assert _row_lines(old) == [old]
    assert len(_rule_gaps(old)) == 4


def test_the_example_value_is_readable_and_carries_an_offset():
    lines = _ruled_lines()
    assert lines
    for name, line in lines:
        value = EXAMPLE.search(line).group(1)
        assert datetime.fromisoformat(value).tzinfo is not None, name
        assert checklist.to_epoch(value) == pw.parse_updated(value), name


def test_the_command_prints_a_full_datetime():
    commands = {COMMAND.search(line).group(1) for _name, line in _ruled_lines()}
    assert len(commands) == 1, commands
    out = subprocess.run([sys.executable, "-c", commands.pop()], capture_output=True,
                         text=True, timeout=60, check=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d", out), out
    assert abs(datetime.fromisoformat(out).timestamp() - datetime.now().timestamp()) < 120


# ---------------------------------------------------------------- the reader

def _plant(d: Path, stem: str, updated, *, mtime_age: float, status="running", eta_s=600):
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{stem}.json"
    p.write_text(json.dumps({"task": stem, "pct": 40, "step": "planted", "eta_s": eta_s,
                             "status": status, "updated": updated}),
                 encoding="ascii", newline="\n")
    os.utime(p, (NOW - mtime_age, NOW - mtime_age))
    return p


def _scan(d: Path) -> dict:
    return {t["task"]: t for t in pw.scan(d, NOW)[0]}


def _reap(d: Path, root: Path) -> dict:
    return pw.reap(progress_dir=d, root=root, now=NOW, alive=lambda _o: None,
                   recycle=lambda _p: pytest.fail("nothing here is recyclable"))


@pytest.mark.parametrize("value", [BARE, f" {BARE} ", "20261211"])
def test_a_bare_date_row_that_just_reported_is_running(tmp_path, value):
    _plant(tmp_path / "p", "job", value, mtime_age=60)
    row = _scan(tmp_path / "p")["job"]
    assert row["verdict"] == "running"
    assert row["age_s"] == pytest.approx(60, abs=1)


def test_a_bare_date_row_that_really_went_silent_is_still_stale(tmp_path):
    _plant(tmp_path / "p", "job", BARE, mtime_age=1500)
    assert _scan(tmp_path / "p")["job"]["verdict"] == "stale"


def test_a_full_datetime_still_beats_the_mtime(tmp_path):
    old = datetime.fromtimestamp(NOW - 1500).astimezone().isoformat(timespec="seconds")
    _plant(tmp_path / "p", "job", old, mtime_age=0)
    assert _scan(tmp_path / "p")["job"]["verdict"] == "stale"


def test_the_reaper_leaves_a_live_bare_date_row_alone(tmp_path):
    d = tmp_path / "p"
    _plant(d, "live", BARE, mtime_age=60)
    _plant(d, "gone", BARE, mtime_age=pw.OWNER_ALIVE_GRACE_S + 60)
    assert _reap(d, tmp_path)["would_mark"] == ["gone"]


def test_a_second_write_on_the_same_date_clears_the_alert(tmp_path):
    """The alert memory is keyed on `updated`; a bare date does not change
    between two writes on one day, so a relapse would never alert again."""
    d, state, sent = tmp_path / "p", tmp_path / "state.json", []

    def run():
        pw.run(progress_dir=d, state_path=state, now=NOW,
               send=lambda _text, key: sent.append(key))

    d.mkdir()
    run()                                              # silent baseline
    _plant(d, "job", BARE, mtime_age=1500)
    run()
    first = len(sent)
    assert first
    run()
    assert len(sent) == first                          # no repeat without a write
    _plant(d, "job", BARE, mtime_age=1400)
    run()
    assert len(sent) == 2 * first
