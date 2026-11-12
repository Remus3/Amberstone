# arch: run every web/js/panels/*.test.mjs from pytest so CI gates them | section=tests | frozen=no
"""Harness + covers-the-dir guard: every ``web/js/panels/*.test.mjs``, run by
``node --test`` from pytest, one file per node process.

Y-04 (external reference O + Q) changed the session-hygiene card's contract
(null score, state, flags) and pinned it in
``web/js/panels/session_hygiene.test.mjs``. MEASURED 2026-10-04 at origin/main
d1d078aab: nothing executed that file - no CI step runs ``node --test`` over
``web/js/panels/`` and no pytest module named it, so the JS half of the null
contract would have been a test that runs nowhere. The 22 panel ``.test.mjs``
files measured 238 passing tests / 0 failing on Node v24.15.0 in one run, so
the whole directory can be gated, not just this one file.

THE UNIVERSE IS THE DIRECTORY, NOT A HAND LIST. The paths are globbed off disk
here and handed to node explicitly, so a new ``*.test.mjs`` is gated the moment
it lands, and a hand-typed list cannot drift. Node's own directory mode is NOT
used: it varies by version, and ``node --test`` given a missing path exits 0
silently, which is why every globbed path is asserted to exist.

ONE NODE PROCESS PER FILE, EACH ITS OWN CASE (S144-U-371). Until then the
directory ran as ONE combined ``node --test`` and was checked against a summed
tally. MEASURED 2026-11-12 on lane/uiux (39 files, Node v24.15.0): a planted
``web/js/panels`` file defining no test passed the module green (6 passed),
because node reports a test-free file as one passing test named after its path
and the "tests >= files" check counted it; and a failing file reddened one
combined case whose message named no file. Each file now runs on its own under
the TAP reporter and must pass ``tests/_node_tap.py`` ``assert_file_passed``
(exit 0, no failure, at least one passing test of its own), the rule
``tests/test_web_lib_node_suite.py`` applies to ``web/js/lib`` (S144-U-364).

ASSERTS, NEVER SKIPS, WHEN node IS ABSENT - same reason as
``tests/test_lane_widget_node_suite.py``: a gate that excuses itself when its
runner is missing reports green over zero coverage. ubuntu-latest ships Node.

Positive control (recorded in the Y-04 commit): planting the Number(null)=0
defect back into session_hygiene.js turns this module red; restoring it turns
it green.
"""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from tests import _node_tap

ROOT = Path(__file__).resolve().parent.parent
PANELS = ROOT / "web" / "js" / "panels"
NODE = shutil.which("node")

_TIMEOUT_S = 120

# Vacuity floors. Measured 2026-10-04: 22 files, 238 passing tests. The floors
# only catch "the glob / runner is executing almost nothing"; they are not a
# count pin, so legitimate churn does not trip them.
_MIN_FILES = 15
_MIN_PASS = 150

# Files whose contract a shipped item depends on - must stay in the universe.
_REQUIRED = ("session_hygiene.test.mjs",
             # Y-08: ingest freshness card - fixed rows, in-place render.
             "ops_panels.test.mjs",
             # RM-641: review-player clustering / hotkeys / open time.
             "review_player_model.test.mjs")

_CACHE: dict = {}


def _files() -> list[Path]:
    return sorted(PANELS.glob("*.test.mjs"))


def _run(path: Path):
    if path.name not in _CACHE:
        _CACHE[path.name] = _node_tap.run_file(NODE, path, ROOT, _TIMEOUT_S)
    return _CACHE[path.name]


def test_enumeration_is_not_empty():
    """The glob reads the panels directory, not (almost) nothing."""
    files = _files()
    assert len(files) >= _MIN_FILES, (
        f"globbed only {len(files)} *.test.mjs under {PANELS}; the layout "
        f"changed and this guard is reading (almost) nothing")


def test_required_files_are_in_the_universe():
    """The files a shipped item depends on stay in the glob."""
    names = {p.name for p in _files()}
    missing = [n for n in _REQUIRED if n not in names]
    assert missing == [], f"required panel tests missing: {missing}"


def test_node_is_on_path():
    """A missing node fails the module instead of skipping it."""
    assert NODE is not None, (
        "node is not on PATH, so the web/js/panels suite cannot run. This "
        "module FAILS instead of skipping on purpose; add actions/setup-node "
        "to the job rather than softening it.")


@pytest.mark.parametrize("path", _files(), ids=lambda p: p.name)
def test_panel_file_passes(path: Path):
    """Each panel node file exits 0 with zero failures and at least one passing test of its own."""
    assert NODE is not None, "node is not on PATH; see test_node_is_on_path"
    # node --test exits 0 on a missing path; never hand it one.
    assert path.is_file(), f"{path.name} vanished; node --test exits 0 on a missing path"
    _node_tap.assert_file_passed(path, _run(path))


def test_suite_actually_ran():
    """The files together still run a directory's worth of passing tests."""
    assert NODE is not None, "node is not on PATH; see test_node_is_on_path"
    total = sum(_node_tap.tally(_run(p)).get("pass", 0) for p in _files())
    assert total >= _MIN_PASS, (
        f"only {total} passing tests across {len(_files())} files; files "
        f"stopped being executed")
