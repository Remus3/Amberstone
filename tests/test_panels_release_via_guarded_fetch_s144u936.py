"""
tests/test_panels_release_via_guarded_fetch_s144u936.py
S144-U-936 (s144 uiux): fourteen panel modules ask their endpoint only through
web/js/lib/guarded_fetch.js, and that module releases a non-2xx body itself.

THE DEFECT. champ_benchmarks, draft_elo, draft_score, duration_winrate,
patch_impact, perf_curve, personal_build, player_gpi, playstyle_labels,
session_hygiene, snowball_elasticity, spike_markers, stats_panel and
threat_donut each imported releaseBody from ../lib/helpers.js and never
called it, so test_web_js_unused_named_imports_s144u268 was red on lane/uiux.
The calls went when S144-U-633..644 moved each module's own
`fetch(...).then(r => r.ok ? r.json() : (releaseBody(r), ...))` onto
createGuardedFetch (git show bc8beec217 -- web/js/panels/stats_panel.js shows
the removed call line); the import stayed behind.

WHY DROPPING THE IMPORT IS SAFE (RM-2174: an unread non-2xx body keeps its
Chromium loader alive). Measured per module: none of the fourteen holds a raw
fetch( call outside comments; each one's only GET is createGuardedFetch().get,
and guarded_fetch.js releases every non-2xx Response it drops
(`(r && r.ok) ? r.json() : _releaseBody(r)`), pinned behaviourally by
web/js/lib/guarded_fetch.test.mjs "a non-2xx answer's body is released, not
dropped unread (RM-2174)". op_score joined the list with S144-U-1072.

THE CHECK. Each listed module: no raw fetch( call with comments
blanked, imports createGuardedFetch from ../lib/guarded_fetch.js and calls
it, and does not import releaseBody. guarded_fetch.js keeps its release on
the non-2xx branch and its node test keeps the RM-2174 case. A module that
later adds its own fetch( fails here: it must then release its own non-2xx
body (helpers.js releaseBody / releaseUnlessOk) and leave this list.
"""
from __future__ import annotations

import re
from pathlib import Path

from tools.web_ascii_sweep import COMMENT, scan

ROOT = Path(__file__).resolve().parent.parent
PANELS = ROOT / "web" / "js" / "panels"
GUARDED = ROOT / "web" / "js" / "lib" / "guarded_fetch.js"
GUARDED_TEST = ROOT / "web" / "js" / "lib" / "guarded_fetch.test.mjs"

MODULES = (
    "champ_benchmarks", "draft_elo", "draft_score", "duration_winrate",
    "op_score", "patch_impact", "perf_curve", "personal_build", "player_gpi",
    "playstyle_labels", "session_hygiene", "snowball_elasticity",
    "spike_markers", "stats_panel", "threat_donut",
)

_RAW_FETCH = re.compile(r"(?<![\w.$])fetch\s*\(")
_GUARDED_IMPORT = re.compile(
    r"^import\s*\{[^}]*\bcreateGuardedFetch\b[^}]*\}\s*from\s*"
    r"(['\"])\.\./lib/guarded_fetch\.js\1", re.M)
_RELEASE_IMPORT = re.compile(r"^import\s*\{[^}]*\breleaseBody\b[^}]*\}", re.M)


def _code(text: str) -> str:
    out = []
    for span in scan(text, "js"):
        chunk = text[span.start:span.end]
        if span.kind == COMMENT:
            chunk = re.sub(r"[^\n]", " ", chunk)
        out.append(chunk)
    return "".join(out)


def _src(name: str) -> str:
    return (PANELS / f"{name}.js").read_text(encoding="utf-8")


def test_the_listed_modules_exist():
    missing = [m for m in MODULES if not (PANELS / f"{m}.js").is_file()]
    assert not missing, missing
    assert len(MODULES) == 15


def test_the_raw_fetch_detector_is_not_blind():
    assert _RAW_FETCH.search(_code("const r = fetch(url);"))
    assert _RAW_FETCH.search(_code("await fetch (u, o)"))
    assert not _RAW_FETCH.search(_code("// fetch(url) in a comment"))
    assert not _RAW_FETCH.search(_code("createGuardedFetch(); _fetchBench(m); a.fetch(x)"))


def test_no_listed_module_calls_fetch_itself():
    bad = [m for m in MODULES if _RAW_FETCH.search(_code(_src(m)))]
    assert not bad, (
        "these modules call fetch( directly; release a non-2xx body there "
        f"(helpers.js releaseBody) and drop them from MODULES: {bad}")


def test_every_listed_module_asks_through_guarded_fetch():
    bad = []
    for m in MODULES:
        code = _code(_src(m))
        if not _GUARDED_IMPORT.search(code):
            bad.append(f"{m}: no createGuardedFetch import")
        elif len(re.findall(r"\bcreateGuardedFetch\s*\(", code)) < 1:
            bad.append(f"{m}: createGuardedFetch never called")
    assert not bad, bad


def test_no_listed_module_imports_release_body():
    bad = [m for m in MODULES if _RELEASE_IMPORT.search(_code(_src(m)))]
    assert not bad, bad


def test_guarded_fetch_releases_every_non_2xx_answer():
    code = _code(GUARDED.read_text(encoding="utf-8"))
    assert re.search(
        r"\(r\s*&&\s*r\.ok\)\s*\?\s*r\.json\(\)\s*:\s*_releaseBody\(r\)", code)
    assert re.search(r"resp\.body\.cancel\(\)", code)
    node = GUARDED_TEST.read_text(encoding="utf-8")
    assert "a non-2xx answer's body is released, not dropped unread (RM-2174)" in node
