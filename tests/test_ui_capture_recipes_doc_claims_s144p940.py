"""S144-P-940 - the claims in ``docs/UI_CAPTURE_RECIPES.md`` are pinned against the web tree.

The page is the operator's per-page mock-capture recipe sheet. Read against the tree (2026-11-14) it had drifted three ways
and no test named it (only a tft overlay snapshot test mentions it in a docstring):
  * it cited ``web/js/main.js:548`` for ``_viewAutoDerive``, which sits at a different line (main.js line numbers move
    on every edit above them - cite by symbol, docs/CITE_BY_SYMBOL.md);
  * its Active Match mock list stopped at the tft_round mode while ``AM_MOCK_FIXTURES`` also carries ``mayhem`` and
    ``complete``, so two working capture URLs and their fixtures were undocumented;
  * it named ``_arena_teams()``, which no longer exists - the champ-select Arena distil is ``arena_teams`` in
    ``lcu/champ_select_shape.py``.

Pinned here, every value read from the code and never from the page:
  * no ``file.js:NNN`` line cite;
  * every mode in ``AM_MOCK_FIXTURES`` has its URL and its fixture named on the page, and every named fixture is tracked;
  * every ``last_match`` mode ``_lmMockUrl`` serves has its URL and fixture named;
  * every backticked symbol the page names is defined in the file it is read in;
  * every backticked repo path resolves;
  * the CSS sizes and the replay fixture shape the page quotes still hold.
"""
from __future__ import annotations

import json
import re

from tests._repo_walk import REPO_ROOT

_DOC = "docs/UI_CAPTURE_RECIPES.md"
_TEXT = (REPO_ROOT / _DOC).read_text(encoding="utf-8")
_FLAT = " ".join(_TEXT.split())


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _am_mock_fixtures() -> dict[str, str]:
    src = _read("web/js/panels/active_match.js")
    m = re.search(r"^const AM_MOCK_FIXTURES = \{(.*?)^\};", src, re.S | re.M)
    assert m, "AM_MOCK_FIXTURES is gone from web/js/panels/active_match.js"
    pairs = dict(re.findall(r"^\s*(\w+):\s*\"(/data/ui_mock/[\w.]+)\"", m.group(1), re.M))
    assert len(pairs) >= 9, pairs  # an empty parse would pass every loop below
    return pairs


def _lm_mock_fixtures() -> dict[str, str]:
    src = _read("web/js/panels/last_match.js")
    m = re.search(r"^function _lmMockUrl\(\) \{(.*?)^\}", src, re.S | re.M)
    assert m, "_lmMockUrl is gone from web/js/panels/last_match.js"
    pairs = dict(re.findall(r"m === \"(\w+)\"\)\s*url = \"(/data/ui_mock/[\w.]+)\"", m.group(1)))
    assert len(pairs) >= 5, pairs
    return pairs


def test_the_page_carries_no_file_line_citation():
    hits = re.findall(r"[\w/]+\.(?:js|css|py|mjs):\d+", _TEXT)
    assert not hits, f"the page cites file:line (cite by symbol): {hits}"


def test_every_active_match_mock_mode_and_fixture_is_named():
    for mode, url in _am_mock_fixtures().items():
        assert f"mode={mode}#active-match" in _TEXT, f"the page has no ?mode={mode}#active-match recipe"
        fixture = url.rsplit("/", 1)[1]
        assert f"web/data/ui_mock/{fixture}" in _TEXT, f"the page does not name the {fixture} fixture"
        assert (REPO_ROOT / "web/data/ui_mock" / fixture).is_file(), f"{fixture} is not on disk"


def test_every_last_match_mock_mode_and_fixture_is_named():
    for mode, url in _lm_mock_fixtures().items():
        assert f"mode={mode}#last-match" in _TEXT, f"the page has no ?mode={mode}#last-match recipe"
        fixture = url.rsplit("/", 1)[1]
        assert f"web/data/ui_mock/{fixture}" in _TEXT, f"the page does not name the {fixture} fixture"
        assert (REPO_ROOT / "web/data/ui_mock" / fixture).is_file(), f"{fixture} is not on disk"


def test_every_backticked_symbol_is_defined_where_the_page_reads_it():
    defs = {
        "_viewAutoDerive": ("web/js/main.js", r"function _viewAutoDerive\("),
        "_amMockLoad": ("web/js/main.js", r"function _amMockLoad\("),
        "_csMockLoad": ("web/js/main.js", r"function _csMockLoad\("),
        "_AM_SHARED_VISION": ("web/js/panels/active_match.js", r"^const _AM_SHARED_VISION\b"),
        "AM_MOCK_FIXTURES": ("web/js/panels/active_match.js", r"^const AM_MOCK_FIXTURES\b"),
        "_lmMockUrl": ("web/js/panels/last_match.js", r"^function _lmMockUrl\("),
        "arena_teams": ("lcu/champ_select_shape.py", r"^def arena_teams\("),
    }
    for sym, (rel, pat) in defs.items():
        assert re.search(r"`" + re.escape(sym) + r"(?:\(\))?`", _TEXT), f"the page no longer names {sym}"
        assert re.search(pat, _read(rel), re.M), f"{sym} is not defined in {rel}"
    assert "_arena_teams" not in _TEXT, "the page names _arena_teams(), which no longer exists"


def test_every_backticked_repo_path_resolves():
    checked = []
    for tok in sorted(set(re.findall(r"`([^`\s]+)`", _TEXT))):
        if not re.match(r"(?:web|tests|tools|lcu|core)/[\w./-]+\.\w+$", tok):
            continue
        assert (REPO_ROOT / tok).is_file(), f"the page names {tok!r}, which is not a file"
        checked.append(tok)
    assert len(checked) >= 12, checked  # an empty walk would pass


def test_the_css_sizes_and_replay_fixture_shape_the_page_quotes_hold():
    assert ".replay-grid-wrap min-height: 360px" in _FLAT
    assert re.search(r"\.replay-grid-wrap \{[^}]*min-height: 360px;", _read("web/css/panels/primitives.css"), re.S)
    assert ".replay-events-list max-height: 320px" in _FLAT
    assert re.search(r"\.replay-events-list \{[^}]*max-height: 320px;", _read("web/css/panels/replay_events.css"), re.S)
    matches = json.loads(_read("web/data/ui_mock/replay.json"))["matches"]
    assert len(matches) == 4 and "4 matches" in _FLAT
    assert sorted(len(m["participants"]) for m in matches) == [2, 2, 2, 10]


def test_the_page_is_ascii_and_lf_only():
    raw = (REPO_ROOT / _DOC).read_bytes()
    assert b"\r" not in raw
    assert not [b for b in raw if b > 127]
