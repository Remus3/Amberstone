"""S144-P-1072 - lane-widget and web/js comments cite code by symbol, not by line.

Eight JS files located code by `<file>:<digits>` and every cite had drifted:

  lane-widget/src/model.js, src/poll.js, test/model.test.js, test/poll.test.js:
      `ops/loop/lanes.py:384-388` (that range is `_open_stop` today; the lock
      `ts` and `worktree` are written by the kit's `try_acquire_lane`),
      `ops/loop/lanes.py:280` (`index_of`; FREE is decided by the kit's
      `_lane_row`), `src/model.js:91-113`, `src/poll.js:121-131`
  web/js/lib/overlay_layout.drag.test.mjs: `overlay_layout.js:534`
  web/js/main.js: `player_gpi.js:444`, `champ_select.js:704`
  web/js/panels/codeql_xss_sinks.test.mjs: `augment_reco.js:114`,
      `coach_choices.js:223`, `champ_select.js:958 / :971 / :3636`
  web/js/panels/review_player_model.js: `core/post_game_score.py:6`

The comments now name the symbol. This guard pins three things: (1) none of the
files carries a `<file>.<ext>:<digits>` cite; (2) every symbol the rewritten
comments name still exists in the file they name, and the two behaviours the
lane-widget comments lean on (the kit stamps the lock `ts` with `time.time()`;
FREE means the lock file is absent) are still in the kit; (3) the cite regex
fires on the old shapes.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

_FILES = (
    "lane-widget/src/model.js",
    "lane-widget/src/poll.js",
    "lane-widget/test/model.test.js",
    "lane-widget/test/poll.test.js",
    "web/js/lib/overlay_layout.drag.test.mjs",
    "web/js/main.js",
    "web/js/panels/codeql_xss_sinks.test.mjs",
    "web/js/panels/review_player_model.js",
)

# `ops/loop/lanes.py:388`, `player_gpi.js:444`, `src/poll.js:121-131`.
_LINE_CITE = re.compile(r"\b[A-Za-z0-9_]+\.(?:py|js|mjs):\d+")

# (file, symbol the comments name in it)
_SYMBOLS = (
    ("ops/loop/lanes.py", "def try_acquire_lane"),
    ("ops/fleet_kit/fleet_lanes.py", "def try_acquire_lane"),
    ("ops/fleet_kit/fleet_lanes.py", "def _lane_row"),
    ("lane-widget/src/model.js", "function makeRow"),
    ("lane-widget/src/poll.js", "function listDir"),
    ("web/js/lib/overlay_layout.js", "function _installDrag"),
    ("web/js/panels/player_gpi.js", "export function showPlayerGpi"),
    ("web/js/panels/champ_select.js", "export function renderChampSelectView"),
    ("web/js/panels/champ_select.js", "function _csvArenaPaneHtml"),
    ("web/js/panels/champ_select.js", "function _csvBenchHtml"),
    ("web/js/panels/champ_select.js", "function _csvRenderEnemiesArena"),
    ("web/js/panels/augment_reco.js", "export function renderAugmentReco"),
    ("web/js/panels/coach_choices.js", "function _bandDots"),
)


def _text(rel: str) -> str:
    return (REPO / rel).read_text(encoding="utf-8")


def test_no_line_cite_remains() -> None:
    for rel in _FILES:
        hits = [ln.strip() for ln in _text(rel).splitlines() if _LINE_CITE.search(ln)]
        assert not hits, f"{rel} still cites a file by line: {hits}"


def test_every_named_symbol_exists() -> None:
    for rel, needle in _SYMBOLS:
        assert needle in _text(rel), f"{rel} no longer defines {needle!r}"


def test_kit_behaviours_the_lane_widget_comments_rely_on() -> None:
    kit = _text("ops/fleet_kit/fleet_lanes.py")
    acquire = kit[kit.index("def try_acquire_lane"):]
    assert '"ts": time.time()' in acquire[:acquire.index("\ndef ", 10)]
    row = kit[kit.index("def _lane_row"):]
    row = row[:row.index("\ndef ", 10)]
    # FREE is the initial state and the early return on an absent lock keeps it.
    assert '"state": FREE' in row
    assert "if raw is None:\n        return row" in row


def test_cite_regex_is_live() -> None:
    for old in ("ops/loop/lanes.py:388", "ops/loop/lanes.py:384-387", "player_gpi.js:444",
                "src/poll.js:121-131", "overlay_layout.js:534", "core/post_game_score.py:6"):
        assert _LINE_CITE.search(f"see ({old})"), old
    for quiet in ("`listDir` in src/poll.js", "champ_select.js: `if (x) return;`"):
        assert not _LINE_CITE.search(quiet), quiet
