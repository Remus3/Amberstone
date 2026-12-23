"""S144-P-985 - docs/RC2_QA_CONSOLIDATED.md evidence cites point at the line
that defines the symbol they name.

The appendix table cites SHIPPED evidence as `<file>:<line> `<symbol>``. Five
of those line numbers had drifted (normScaleFactor 356 -> 399,
_serve_counter_picks 1231 -> 1279, MinIntervalGuard 198 -> 409, the
auto-accept sync renamed `_syncAutoAccept` -> `_syncAutoAcceptUI` and moved
5344 -> 6601, shouldPulse 113 -> 115) and several others named a bare file and
line with no symbol at all (main.js:2963 - and three different main.js files
are tracked). Every symbol-bearing code cite now names its tracked path and
the exact line the symbol sits on, and this guard re-reads each one from
source, so the next drift fails here instead of grading MOVED in a report.

Rows that carry no code symbol (the archived research file, the commit-hash
rows) are not matched by the cite regex and are out of scope.
"""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
DOC = REPO / "docs" / "RC2_QA_CONSOLIDATED.md"

# Bare basenames in the doc -> the one tracked file they mean.
_BARE = {
    "overlay_priority.js": "web/js/lib/overlay_priority.js",
    "overlay_state.js": "rc-shell/src/overlay_state.js",
    "routes_pickban.py": "dashboard/routes_pickban.py",
    "routes_scouting.py": "dashboard/routes_scouting.py",
    "lcu_rune_writer.py": "lcu/lcu_rune_writer.py",
    "status.js": "web/js/lib/status.js",
    "heal_threat.py": "core/heal_threat.py",
    "lcu_pool.py": "core/lcu_pool.py",
}

# `<path>:<line> `<symbol>``; the symbol may carry a hyphen (CSS class,
# media feature).
_CITE = re.compile(
    r"(?P<path>[A-Za-z0-9_./-]+\.(?:py|js|css)):(?P<line>\d+) `(?P<sym>[A-Za-z_][\w-]*)`")


def _resolve(path: str) -> str:
    return _BARE.get(path, path)


def _symbol_on_line(rel: str, line: int, sym: str) -> bool:
    lines = (REPO / rel).read_text(encoding="utf-8", errors="replace").splitlines()
    return 1 <= line <= len(lines) and sym in lines[line - 1]


def _cites(text: str):
    return [(m["path"], int(m["line"]), m["sym"]) for m in _CITE.finditer(text)]


def test_the_doc_is_ascii_lf():
    raw = DOC.read_bytes()
    assert b"\r" not in raw
    raw.decode("ascii")


def test_every_symbol_cite_sits_on_its_definition_line():
    cites = _cites(DOC.read_text(encoding="utf-8"))
    # Anchor: an empty enumeration would pass vacuously.
    assert len(cites) >= 13, cites
    bad = []
    for path, line, sym in cites:
        rel = _resolve(path)
        assert (REPO / rel).is_file(), (path, rel)
        if not _symbol_on_line(rel, line, sym):
            bad.append(f"{path}:{line} `{sym}` is not on that line of {rel}")
    assert not bad, "\n".join(bad)


def test_no_bare_main_js_cite_remains():
    """Three main.js files are tracked (web/js, rc-shell/src, lane-widget/src):
    a bare `main.js:<n>` cannot be resolved by a reader."""
    text = DOC.read_text(encoding="utf-8")
    assert not re.search(r"(?<![/\w])main\.js:\d+", text)


def test_positive_control_fires_on_the_old_drifted_cites():
    """The pre-fix rows: each stale line fails the line check, each fixed one
    passes, and a bare main.js cite is caught by the regex above."""
    stale = [("overlay_state.js", 356, "normScaleFactor"),
             ("routes_pickban.py", 1231, "_serve_counter_picks"),
             ("lcu_pool.py", 198, "MinIntervalGuard"),
             ("overlay_priority.js", 113, "shouldPulse")]
    for path, line, sym in stale:
        assert not _symbol_on_line(_resolve(path), line, sym), (path, line)
    # s204: 8160 -> 8173 after the RM-2253 / RM-2279 web/js/main.js edits; s205: 8176 after RM-2242.
    assert _symbol_on_line("web/js/main.js", 8176, "_syncAutoAcceptUI")
    assert not _symbol_on_line("web/js/main.js", 5344, "_syncAutoAccept")
    old = "| 18 | x | GATED | SHIPPED | E9 lcu_ranked.py + main.js:2963 |"
    assert re.search(r"(?<![/\w])main\.js:\d+", old)
    assert _cites("E4 routes_pickban.py:1231 `_serve_counter_picks`") == [
        ("routes_pickban.py", 1231, "_serve_counter_picks")]
