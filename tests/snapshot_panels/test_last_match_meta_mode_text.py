"""
tests/snapshot_panels/test_last_match_meta_mode_text.py
S144-U-457 (s144 uiux): the LoL / ARAM / Arena / brawl Post Game Review and
the archived-match review name the game mode only when the stored mode is
honest text, and leave it out otherwise.

WHY. web/js/panels/last_match.js _setMeta painted [m.mode || "-", ago,
"baseline ..."] and web/js/panels/historical_pgr.js _setMeta painted
[m.mode || "-", ago, "archived match"], and both hero mode tags painted
m.mode || "-". So a missing mode left a dangling "-" part at the head of the
meta line ("- - 3h ago - archived match"), a blank "   " mode painted a run
of spaces, and a value that is not text painted its String() form: "5",
"true", "[object Object]", or "SR" out of a list. Worse, the same raw value
was cached for the rank-compare card (_lastMatchMode) and read by
_pgrInferMode, both of which call .toUpperCase() on it, so a mode that is
not text threw a TypeError out of the render.

Bound. match_history.db stores the mode as a TEXT column
(dashboard/builders_last_match.py passes the row's mode on: "Ranked Solo",
"ARAM", "Arena", ...). A mode is honest when it is a string with something
in it after trimming; it is painted trimmed. Anything else leaves the mode
out of the meta line, paints the no-data "-" on the hero mode tag, and is
read as "" by the rank-compare card, _pgrInferMode and the phase gate.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_NOW_MS = 1794657600000  # Date.UTC(2026, 10, 14, 12, 0, 0)
_FREEZE = f"Date.now = () => {_NOW_MS};"

_DOT = " \u00b7 "  # last_match.js joins its meta parts with a middle dot

_TS = "2026-11-14 09:00:00"  # 3h before the frozen clock (UTC context)


def _context(pw_browser, init=""):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920},
                                 timezone_id="UTC")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_FREEZE)
    if init:
        page.add_init_script(init)
    return ctx, page


def _render_live(mock_server, pw_browser, body, init=""):
    mock_server._store["data"] = {}
    ctx, page = _context(pw_browser, init)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/last_match_sr.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    champ = body["match"]["champion"]
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(c) => document.getElementById('lm-champion-name').textContent === c",
            arg=champ, timeout=10_000,
        )
        page.wait_for_timeout(300)
        out = {
            "meta": page.evaluate("document.getElementById('lm-meta').textContent"),
            "tag": page.evaluate("document.getElementById('lm-mode-tag').textContent"),
            "kda": page.evaluate("document.getElementById('lm-kda-text').textContent"),
        }
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


def _render_archived(mock_server, pw_browser, mode):
    mock_server._store["data"] = {}
    ctx, page = _context(
        pw_browser, f"sessionStorage.setItem('rc-hpgr-match-ts', {json.dumps(_TS)});")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    body = {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "timestamp": _TS, "mode": mode, "champion": "Orianna",
            "grade": "S", "kda_str": "12/2/14", "kda_ratio": 13.0,
            "duration_s": 1600, "kills": 12, "deaths": 2, "assists": 14,
            "cs": 230, "cs_per_min": 8.6, "gold": 15800, "gold_per_min": 593,
            "kp_pct": 72, "label": "", "ds_picks": [], "enriched": None,
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }
    page.route(
        "**/api/last-match*",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + "/#historical-pgr",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.getElementById('hpgr-champion-name').textContent === 'Orianna'",
            timeout=10_000,
        )
        out = {
            "meta": page.evaluate("document.getElementById('hpgr-meta').textContent"),
            "tag": page.evaluate("document.getElementById('hpgr-mode-tag').textContent"),
        }
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


def _sr_with(mode, game_mode="CLASSIC"):
    body = json.loads((_MOCK / "last_match_sr.json").read_text(encoding="utf-8"))
    body["match"]["timestamp"] = _TS
    body["match"]["mode"] = mode
    if body["match"].get("enriched") is not None:
        body["match"]["enriched"]["game_mode"] = game_mode
    return body


def _live_meta(mode_text):
    parts = ([mode_text] if mode_text else []) + ["3h ago", "baseline \u00b7 20 prior games"]
    return _DOT.join(parts)


_JUNK_MODES = [None, "", "   ", "\t\n", 5, 0, True, False,
               {"queue": 420}, ["Ranked Solo"], []]


def test_the_fixture_mode_is_named(mock_server, pw_browser):
    out = _render_live(mock_server, pw_browser, _sr_with("Ranked Solo"))
    assert out["meta"] == _live_meta("Ranked Solo"), out
    assert out["tag"] == "Ranked Solo", out
    assert not out["errors"], out["errors"][:3]


def test_a_padded_mode_is_painted_trimmed(mock_server, pw_browser):
    out = _render_live(mock_server, pw_browser, _sr_with("  ARAM  "))
    assert out["meta"] == _live_meta("ARAM"), out
    assert out["tag"] == "ARAM", out
    assert not out["errors"], out["errors"][:3]


@pytest.mark.parametrize("junk", _JUNK_MODES)
def test_a_mode_that_is_no_text_is_left_out_of_the_meta_line(mock_server, pw_browser, junk):
    out = _render_live(mock_server, pw_browser, _sr_with(junk))
    assert out["meta"] == _live_meta(""), (junk, out)
    assert out["tag"] == "-", (junk, out)
    assert out["kda"] == "9/3/11", out
    assert not out["errors"], (junk, out["errors"][:3])


@pytest.mark.parametrize("junk", [5, True, {"queue": 420}, ["Ranked Solo"]])
def test_a_mode_that_is_no_text_never_throws_out_of_the_rank_compare(
        mock_server, pw_browser, junk):
    out = _render_live(mock_server, pw_browser, _sr_with(junk),
                       init="localStorage.setItem('rc-pgr-rank-tier', 'gold');")
    assert not out["errors"], (junk, out["errors"][:3])
    assert out["meta"] == _live_meta(""), (junk, out)


@pytest.mark.parametrize("junk", [5, {"m": 1}, ["ARAM"]])
def test_an_enriched_game_mode_that_is_no_text_never_throws(mock_server, pw_browser, junk):
    out = _render_live(mock_server, pw_browser, _sr_with(None, game_mode=junk))
    assert not out["errors"], (junk, out["errors"][:3])
    assert out["meta"] == _live_meta(""), (junk, out)


@pytest.mark.parametrize(("mode", "want_meta", "want_tag"), [
    ("SR", "SR - 3h ago - archived match", "SR"),
    ("  ARAM ", "ARAM - 3h ago - archived match", "ARAM"),
])
def test_the_archived_review_names_an_honest_mode(mock_server, pw_browser,
                                                  mode, want_meta, want_tag):
    out = _render_archived(mock_server, pw_browser, mode)
    assert out["meta"] == want_meta, out
    assert out["tag"] == want_tag, out
    assert not out["errors"], out["errors"][:3]


@pytest.mark.parametrize("junk", _JUNK_MODES)
def test_the_archived_review_leaves_a_junk_mode_out(mock_server, pw_browser, junk):
    out = _render_archived(mock_server, pw_browser, junk)
    assert out["meta"] == "3h ago - archived match", (junk, out)
    assert out["tag"] == "-", (junk, out)
    assert not out["errors"], (junk, out["errors"][:3])
