"""S144-P-1067 - docs/MISSION_CONTROL_PLAN.md names symbols, never a drifted line.

Three `file.py:NNN` cites in the plan had drifted and two of the claims behind
them had gone stale (measured 2026-12-03 at lane/repo HEAD):

- `ops/loop/lanes.py:138` "is `MAX_SLOTS = 1`" and the "two concurrent RC lanes
  are NOT possible as the code stands" paragraph: FLEET-KIT v6 replaced that
  lock layer and v25 made the cap the machine's, read live by `lane_cap()`.
- `tests/test_lane_lock.py:138` "asserts the value": that line is now a comment
  about up to three different lanes at once.
- `dashboard/_dispatch.py:147` + `:210` "wire routes_loop_status /
  routes_loop_control": the dashboard dispatch carries no reference to either;
  both are MC-only on :8895 (`dashboard/_errors.py` records the adjudication).

The plan now reads those as history and names `lane_cap()` and the module.
This pins that the plan spells no `file.py:NNN` / `file.py:NNN-MMM` cite, that
the symbols the prose now leans on still exist, and that the cite regex fires
on the old spellings (positive control).
"""
from __future__ import annotations

import re

from tests._repo_walk import REPO_ROOT

_PLAN = "docs/MISSION_CONTROL_PLAN.md"
_LINE_CITE = re.compile(r"\b[\w/]+\.(?:py|js|mjs|css):\d{2,5}(?:-\d{1,5})?\b")


def _plan() -> str:
    return (REPO_ROOT / _PLAN).read_bytes().decode("utf-8")


def test_plan_exists_and_is_not_empty():
    assert len(_plan()) > 5000


def test_plan_spells_no_file_line_cite():
    hits = _LINE_CITE.findall(_plan())
    assert hits == [], hits


def test_cite_regex_fires_on_the_old_spellings():
    for old in (
        "`ops/loop/lanes.py:138` is `MAX_SLOTS = 1`",
        "`tests/test_lane_lock.py:138` asserts the value",
        "`dashboard/_dispatch.py:147` + `:210` wire",
        "core/game_snapshot.py:127-131",
    ):
        assert _LINE_CITE.search(old), old
    assert not _LINE_CITE.search("`ops/loop/lanes.py` `lane_cap()`")


def test_symbols_the_prose_names_still_exist():
    lanes = (REPO_ROOT / "ops/loop/lanes.py").read_text(encoding="utf-8")
    assert "def lane_cap()" in lanes
    plan = _plan()
    assert "lane_cap()" in plan
    assert "MC-only" in plan
    errors = (REPO_ROOT / "dashboard/_errors.py").read_text(encoding="utf-8")
    assert "MC-ONLY" in errors
