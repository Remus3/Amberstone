"""S144-P-991 - the lane widget names the symbol it mirrors, not a line of it.

lane-widget/src comments (and one installer comment) cited the Python and
Electron code they mirror by file:line: ``ops/loop/lanes.py:271-312``,
``:225-242``, ``:225``, ``:150``, ``:280``, ``:441-443`` and the rest. The lane
lock logic has since moved into the vendored kit (``ops/fleet_kit/fleet_lanes.py``:
``repo_lane_state``, ``holder_is_a_stranger``, ``PID_IDENTITY_EPS_S``,
``WRITE_GRACE_S``, ``repoint_lane_pid``) and ``ops/loop/lanes.py`` is now a thin
shim, so every one of those lines pointed at unrelated code, and the quoted
docstring sentence ("Freeing a lane on a guess ...") no longer exists anywhere.

This pins (a) none of the fixed files cites by line again, (b) each still names
its replacement symbol, (c) every named symbol still resolves in its target, and
(d) a ratchet over lane-widget/src and lane-widget/test: any other file that
cites ``<file>.<ext>:<n>`` fails unless it is in the shrinking _PENDING set.
"""
from __future__ import annotations

import re

import pytest

from tests._repo_walk import REPO_ROOT

# A file cited by position: "x.py:12", "x.md:12-15", "x.js:7506+", "x.toml:27".
_LINE_CITE = re.compile(r"[\w./\\-]+\.(?:py|md|js|mjs|css|ps1|html|toml|ya?ml|json|txt):\d+")

FIXED = (
    "lane-widget/src/locks.js",
    "lane-widget/src/heartbeat.js",
    "lane-widget/src/repos.js",
    "lane-widget/src/main.js",
    "lane-widget/src/renderer/widget.js",
    "lane-widget/src/renderer/widget.css",
    "lane-widget/test/locks.test.js",
    "lane-widget/test/heartbeat.test.js",
    "lane-widget/test/render.test.js",
    "tools/install_lane_widget_shortcut.ps1",
)

# Files that still cite by line and are owned elsewhere or not yet swept.
# Only shrinks. A pending file that stops citing fails until it is dropped.
_PENDING = {
    "lane-widget/src/model.js": "lane/true-audit carries unlanded edits to it",
    "lane-widget/src/poll.js": "lane/true-audit carries unlanded edits to it",
    "lane-widget/test/model.test.js": "its subject module is pending",
    "lane-widget/test/poll.test.js": "its subject module is pending",
}

# (file, prose it must still carry)
NEW_PROSE = (
    ("lane-widget/src/locks.js", "`repo_lane_state` in ops/fleet_kit/fleet_lanes.py"),
    ("lane-widget/src/locks.js", "`holder_is_a_stranger`"),
    ("lane-widget/src/locks.js", "`_probe_controller_lock` in dashboard/routes_loop_status.py"),
    ("lane-widget/src/locks.js", "`CONTROLLER_LOCK_NAME = \"RUNNING.lock\"` in dashboard/routes_loop_status.py"),
    ("lane-widget/src/locks.js", "`PID_IDENTITY_EPS_S = 1.0` in ops/fleet_kit/fleet_lanes.py"),
    ("lane-widget/src/locks.js", "`WRITE_GRACE_S = 30.0` in ops/fleet_kit/fleet_lanes.py"),
    ("lane-widget/src/locks.js", "`_read_payload` in ops/loop/lanes.py"),
    ("lane-widget/src/locks.js", "`repoint_lane_pid` in ops/fleet_kit/fleet_lanes.py"),
    ("lane-widget/src/locks.js", "`pid_alive` in ops/loop/slots.py"),
    ("lane-widget/src/locks.js", "proc_started"),
    ("lane-widget/src/heartbeat.js", "`_decode_lane_log` docstring in dashboard/routes_loop_status.py"),
    ("lane-widget/src/heartbeat.js", "`_LANE_LOG_RE` in dashboard/routes_loop_status.py"),
    ("lane-widget/src/repos.js", "`_load_repo_roots` in tools/moon_sync_poller.py"),
    ("lane-widget/src/repos.js", "`_norm_root`"),
    ("lane-widget/src/main.js", "`persistWindowState` in rc-shell/src/main.js"),
    ("lane-widget/src/main.js", "`openWindowMenu` in src/preload.js"),
    ("lane-widget/src/main.js", "`overlayWindow.setAlwaysOnTop(true, \"screen-saver\")` in rc-shell/src/main.js"),
    ("lane-widget/src/renderer/widget.css", "`:root[data-theme=\"arcane\"]` block of web/css/themes.css"),
    ("lane-widget/src/renderer/widget.css", "the `setOpacity` calls in src/main.js"),
    ("lane-widget/src/renderer/widget.js", "`makeRow` and `makeRepoRow` in src/model.js"),
    ("lane-widget/src/renderer/widget.js", "`FREE` / `RUNNING` / `RECLAIMABLE` in src/locks.js"),
    ("lane-widget/src/renderer/widget.js", "`labelFor` in src/model.js"),
    ("lane-widget/src/renderer/widget.js", "`id=\"cards\"` in src/renderer/index.html"),
    ("tools/install_lane_widget_shortcut.ps1", "`$electron` launch in tools/legion_on.ps1"),
    ("lane-widget/test/render.test.js", "`makeRow` in src/model.js"),
    ("lane-widget/test/render.test.js", "`labelFor` in src/model.js"),
    ("lane-widget/test/render.test.js", "the `STATE_ORDER` sort in `buildModel`, src/model.js"),
    ("lane-widget/test/render.test.js", "`buildView` in src/renderer/widget.js"),
    ("lane-widget/test/render.test.js", "`id=\\\"cards\\\"` in src/renderer/index.html"),
)

# (file the anchor must be IN, anchor text) - the replacement still resolves.
ANCHORS = (
    ("ops/fleet_kit/fleet_lanes.py", "def repo_lane_state("),
    ("ops/fleet_kit/fleet_lanes.py", "def holder_is_a_stranger("),
    ("ops/fleet_kit/fleet_lanes.py", "PID_IDENTITY_EPS_S = 1.0"),
    ("ops/fleet_kit/fleet_lanes.py", "WRITE_GRACE_S = 30.0"),
    ("ops/fleet_kit/fleet_lanes.py", "def repoint_lane_pid("),
    ("ops/fleet_kit/fleet_lanes.py", "True only when the live pid is PROVABLY not the recorded process"),
    ("ops/loop/lanes.py", "def _read_payload("),
    ("ops/loop/lanes.py", "_holder_is_a_stranger = fleet_lanes.holder_is_a_stranger"),
    ("ops/loop/lanes.py", "proc_started = fleet_lanes.proc_started"),
    ("ops/loop/slots.py", "def pid_alive("),
    ("dashboard/routes_loop_status.py", "def _probe_controller_lock("),
    ("dashboard/routes_loop_status.py", 'CONTROLLER_LOCK_NAME = "RUNNING.lock"'),
    ("dashboard/routes_loop_status.py", "_LANE_LOG_RE = re.compile("),
    ("dashboard/routes_loop_status.py", "def _decode_lane_log("),
    ("tools/moon_sync_poller.py", "def _load_repo_roots("),
    ("tools/moon_sync_poller.py", "def _norm_root("),
    ("rc-shell/src/main.js", "function persistWindowState("),
    ("rc-shell/src/main.js", 'overlayWindow.setAlwaysOnTop(true, "screen-saver")'),
    ("lane-widget/src/preload.js", "openWindowMenu:"),
    ("lane-widget/src/main.js", "mainWindow.setOpacity("),
    ("lane-widget/src/model.js", "function makeRow("),
    ("lane-widget/src/model.js", "function makeRepoRow("),
    ("lane-widget/src/model.js", "function labelFor("),
    ("lane-widget/src/model.js", "const STATE_ORDER = {"),
    ("lane-widget/src/model.js", "function buildModel("),
    ("lane-widget/src/renderer/widget.js", "function buildView("),
    ("lane-widget/src/renderer/widget.js", "var CARDS_ID = \"cards\";"),
    ("lane-widget/src/renderer/index.html", 'id="cards"'),
    ("web/css/themes.css", ':root[data-theme="arcane"] {'),
    ("tools/legion_on.ps1", "$electron = Join-Path $rcShellDir"),
)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_bytes().decode("utf-8")


@pytest.mark.parametrize("rel", FIXED)
def test_fixed_file_cites_nothing_by_line(rel):
    hits = _LINE_CITE.findall(_read(rel))
    assert not hits, f"{rel} cites by line again: {hits} (S144-P-991)"


@pytest.mark.parametrize("rel", FIXED)
def test_fixed_file_is_ascii_and_lf(rel):
    raw = (REPO_ROOT / rel).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw


@pytest.mark.parametrize(("rel", "prose"), NEW_PROSE)
def test_file_still_names_its_replacement(rel, prose):
    assert prose in _read(rel), f"{rel} lost {prose!r}"


@pytest.mark.parametrize(("rel", "anchor"), ANCHORS)
def test_anchor_still_exists_in_its_target(rel, anchor):
    assert anchor in _read(rel), f"{rel} no longer carries {anchor!r}; re-point"


def test_stale_docstring_quote_is_gone():
    # The kit's holder_is_a_stranger docstring is one sentence; the quoted
    # "Freeing a lane on a guess ..." paragraph exists nowhere any more.
    for rel in ("lane-widget/src/locks.js", "lane-widget/test/locks.test.js"):
        assert "Freeing a lane on a guess" not in _read(rel), rel


def _citers() -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for sub in ("lane-widget/src", "lane-widget/test"):
        for path in sorted((REPO_ROOT / sub).rglob("*")):
            if path.suffix not in (".js", ".mjs", ".css", ".html") or not path.is_file():
                continue
            rel = path.relative_to(REPO_ROOT).as_posix()
            hits = _LINE_CITE.findall(path.read_text(encoding="utf-8"))
            if hits:
                out[rel] = hits
    return out


def test_walk_is_not_vacuous():
    assert len(list((REPO_ROOT / "lane-widget/src").rglob("*.js"))) >= 10
    assert (REPO_ROOT / "lane-widget/test/locks.test.js").is_file()


def test_no_unclassified_line_cite_in_lane_widget():
    new = {r: h for r, h in _citers().items() if r not in _PENDING}
    assert not new, (
        f"lane-widget files cite by line: {new}. Name the symbol instead; a "
        "file another lane owns joins _PENDING with a reason.")


def test_pending_entries_still_cite_and_exist():
    citers = _citers()
    stale = sorted(r for r in _PENDING if r not in citers)
    assert not stale, f"no longer cite by line - drop from _PENDING: {stale}"
    assert not [r for r in _PENDING if not (REPO_ROOT / r).is_file()]
    assert not set(_PENDING) & set(FIXED)


def test_line_cite_regex_has_a_positive_control():
    assert _LINE_CITE.findall("see ops/loop/lanes.py:271-312 and src/model.js:99-113")
    assert not _LINE_CITE.findall("the `repo_lane_state` function in fleet_lanes.py")
