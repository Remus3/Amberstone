"""
tests/snapshot_panels/test_pgr_mode_words_s144u895.py
S144-U-895 (s144 uiux): the Post Game Review and the archived-match review
name a folded game by its own name - "URF", "ARAM MAYHEM" - never by the mode
RC folded it into ("BRAWL", plain "ARAM").

WHY. performance_tracker.py stores a URF / ARURF / One for All / Nexus Blitz
/ Ultimate Spellbook game under its own category "BRAWL" (and ARAM Mayhem,
gameMode KIWI, under "ARAM"), and both reviews painted that stored mode as
the head of the meta line (#lm-meta, #hpgr-meta) and in the hero mode tag.
Measured on the prior tree, headless Chromium, ?ui_mock=1&mode=brawl
#last-match at 1920x920 (web/data/ui_mock/last_match_brawl.json, a real URF
game, enriched.game_mode "URF"): the meta line read "BRAWL - <ago> -
baseline - 20 prior games". "BRAWL" is the name of a different Riot mode RC
never touches (core/game_snapshot.py FORBIDDEN_GAME_MODES), so the review
named a game the player was not in. S144-U-892 / S144-U-894 fixed the same
words on the Active Match sub-line; the map now lives in
web/js/lib/mode_words.js and both surfaces read it.

Bound. The stored mode stays the authority: the LCU gameMode
(match.enriched.game_mode) only refines the word where RC folded the mode,
never renames a mode it did not fold ("SR" + KIWI stays "SR"), and never
fills a missing mode (no mode + URF leaves the mode out, as S144-U-457).
GAMEMODEX and a missing or unknown gameMode keep "BRAWL".
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"

_NOW_MS = 1794657600000  # Date.UTC(2026, 10, 14, 12, 0, 0)
_FREEZE = f"Date.now = () => {_NOW_MS};"
_TS = "2026-11-14 09:00:00"  # 3h before the frozen clock (UTC context)


def _brawl_body(mode, game_mode):
    body = json.loads((_MOCK / "last_match_brawl.json").read_text(encoding="utf-8"))
    body["match"]["timestamp"] = _TS
    body["match"]["mode"] = mode
    body["match"]["enriched"]["game_mode"] = game_mode
    return body


def _context(pw_browser, size, init=""):
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]},
                                 timezone_id="UTC")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_FREEZE)
    if init:
        page.add_init_script(init)
    return ctx, page


_READ_LIVE = """() => {
  const meta = document.getElementById('lm-meta');
  const tag = document.getElementById('lm-mode-tag');
  return {
    meta: meta.textContent, tag: tag.textContent,
    metaOverflow: meta.scrollWidth - meta.clientWidth,
    metaDisplay: getComputedStyle(meta).display,
    docOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
  };
}"""


def _render_live(mock_server, pw_browser, body, size=(1920, 920)):
    mock_server._store["data"] = {}
    ctx, page = _context(pw_browser, size)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/last_match_brawl.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=brawl#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(c) => document.getElementById('lm-champion-name').textContent === c",
            arg=body["match"]["champion"], timeout=10_000,
        )
        page.wait_for_function(
            "document.getElementById('lm-meta').textContent.includes('3h ago')",
            timeout=10_000,
        )
        out = page.evaluate(_READ_LIVE)
    finally:
        page.close()
        ctx.close()
    out["errors"] = errors
    return out


def _render_archived(mock_server, pw_browser, body):
    mock_server._store["data"] = {}
    ctx, page = _context(
        pw_browser, (1920, 920),
        f"sessionStorage.setItem('rc-hpgr-match-ts', {json.dumps(_TS)});")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/last-match*",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + "/#historical-pgr",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(c) => document.getElementById('hpgr-champion-name').textContent === c",
            arg=body["match"]["champion"], timeout=10_000,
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


def _live_meta(word):
    parts = ([word] if word else []) + ["3h ago", "baseline - 20 prior games"]
    return " - ".join(parts)


# (stored mode, enriched.game_mode, the word both reviews paint)
_NAMED = [
    ("BRAWL", "URF", "URF"),
    ("BRAWL", "ARURF", "ARURF"),
    ("BRAWL", "ONEFORALL", "ONE FOR ALL"),
    ("BRAWL", "NEXUSBLITZ", "NEXUS BLITZ"),
    ("BRAWL", "ULTBOOK", "ULTIMATE SPELLBOOK"),
    (" BRAWL ", " urf ", "URF"),
    ("ARAM", "KIWI", "ARAM MAYHEM"),
]

# A gameMode never renames a mode RC did not fold, and an unnamed token or
# no token keeps the stored word.
_KEPT = [
    ("BRAWL", "GAMEMODEX", "BRAWL"),
    ("BRAWL", "CLASSIC", "BRAWL"),
    ("BRAWL", "", "BRAWL"),
    ("BRAWL", None, "BRAWL"),
    ("BRAWL", 7, "BRAWL"),
    ("BRAWL", "__proto__", "BRAWL"),
    ("BRAWL", "KIWI", "BRAWL"),
    ("ARAM", "ARAM", "ARAM"),
    ("ARAM", "URF", "ARAM"),
    ("SR", "KIWI", "SR"),
    ("SR", "URF", "SR"),
    ("ARENA", "CHERRY", "ARENA"),
]


def test_the_brawl_fixture_reads_urf_never_brawl(mock_server, pw_browser):
    """The shipped ?ui_mock=1&mode=brawl fixture, unchanged but for the
    frozen clock: a real URF game."""
    body = json.loads((_MOCK / "last_match_brawl.json").read_text(encoding="utf-8"))
    assert body["match"]["mode"] == "BRAWL"
    assert body["match"]["enriched"]["game_mode"] == "URF"
    body["match"]["timestamp"] = _TS
    out = _render_live(mock_server, pw_browser, body)
    assert out["meta"] == _live_meta("URF"), out
    assert out["tag"] == "URF", out
    assert "BRAWL" not in out["meta"], out
    assert not out["errors"], out["errors"][:3]


@pytest.mark.parametrize(("mode", "game_mode", "word"), _NAMED + _KEPT)
def test_the_review_names_the_game(mock_server, pw_browser, mode, game_mode, word):
    out = _render_live(mock_server, pw_browser, _brawl_body(mode, game_mode))
    assert out["meta"] == _live_meta(word), (mode, game_mode, out)
    assert out["tag"] == word, (mode, game_mode, out)
    assert not out["errors"], out["errors"][:3]


@pytest.mark.parametrize("game_mode", ["URF", "KIWI", "ULTBOOK"])
def test_a_missing_mode_is_never_filled_from_the_game_mode(mock_server, pw_browser,
                                                          game_mode):
    out = _render_live(mock_server, pw_browser, _brawl_body(None, game_mode))
    assert out["meta"] == _live_meta(""), (game_mode, out)
    assert out["tag"] == "-", (game_mode, out)
    assert not out["errors"], out["errors"][:3]


def test_the_review_with_no_enriched_block_keeps_the_stored_mode(mock_server, pw_browser):
    body = _brawl_body("BRAWL", "URF")
    body["match"]["enriched"] = None
    out = _render_live(mock_server, pw_browser, body)
    assert out["meta"] == _live_meta("BRAWL"), out
    assert not out["errors"], out["errors"][:3]


@pytest.mark.parametrize("size", [(1920, 920), (920, 1280), (720, 900)])
def test_the_longest_name_fits_the_meta_line(mock_server, pw_browser, size):
    out = _render_live(mock_server, pw_browser, _brawl_body("BRAWL", "ULTBOOK"), size)
    assert out["meta"] == _live_meta("ULTIMATE SPELLBOOK"), out
    assert out["metaDisplay"] != "none", out
    assert out["metaOverflow"] <= 0, (size, out)
    assert out["docOverflow"] <= 0, (size, out)


@pytest.mark.parametrize(("mode", "game_mode", "word"),
                         [_NAMED[0], _NAMED[4], _NAMED[6], _KEPT[0], _KEPT[9]])
def test_the_archived_review_names_the_game(mock_server, pw_browser,
                                            mode, game_mode, word):
    out = _render_archived(mock_server, pw_browser, _brawl_body(mode, game_mode))
    assert out["meta"] == f"{word} - 3h ago - archived match", (mode, game_mode, out)
    assert out["tag"] == word, (mode, game_mode, out)
    assert not out["errors"], out["errors"][:3]
