"""RM-2239: stored TFT games in History, on Home, and one review each.

The rows come from the tracked ui_mock list (recorded placements, sets, dates
and boards under synthetic ids); the two reviews are the tracked TFT review
mocks. /api/tft/matches and /api/tft/match/<id> are routed per test, so empty,
failed and one-game states are the real page's own.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
MOCKS = ROOT / "web" / "data" / "ui_mock"
GAMES = json.loads((MOCKS / "tft_matches.json").read_text(encoding="utf-8"))
FULL = json.loads((MOCKS / "last_match_tft_merged.json").read_text(encoding="utf-8"))["match"]

TAB = '#history-scope-tabs [data-scope="tft"]'
ROW = "#history-tft-list .tft-match-row"


def _review(game_id):
    row = next(m for m in GAMES["matches"] if m["id"] == game_id)
    return {**copy.deepcopy(FULL), "placement": row["placement"],
            "set_number": row["set_id"], "game_id": row["game_id"]}


class _Page:
    """One live (not mock) page whose TFT answers the test decides."""

    def __init__(self, browser, server, view, matches=None, size=(1920, 920)):
        server._store["data"] = {}
        self.matches = GAMES if matches is None else matches
        self.asked = []
        self.review = {}   # what this test changes in every review it opens
        self.errors = []
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
        page = self.page = self.ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.route("**/api/tft/matches**", self._list)
        page.route("**/api/tft/match/**", self._one)
        page.goto(f"{server.url}/#{view}")
        page.wait_for_function("(v) => document.body.dataset.view === v", arg=view)

    def _list(self, route):
        if self.matches == "down":
            route.fulfill(status=500, content_type="application/json", body='{"ok": false}')
        else:
            route.fulfill(content_type="application/json", body=json.dumps(self.matches))

    def _one(self, route):
        gid = route.request.url.rsplit("/", 1)[1]
        self.asked.append(gid)
        if not any(m["id"] == gid for m in GAMES["matches"]):
            route.fulfill(status=404, content_type="application/json", body=json.dumps(
                {"ok": False, "found": False, "id": gid, "store": "absent", "error": "not_found"}))
            return
        row = next(m for m in GAMES["matches"] if m["id"] == gid)
        route.fulfill(content_type="application/json", body=json.dumps(
            {"ok": True, "found": True, "id": gid, "source": "store", "store": "absent",
             "match": row, "rounds_db": None, "postgame": {}, "review": {**_review(gid), **self.review},
             "engine": {"status": "no_set"}}))

    def text(self, selector):
        return self.page.locator(selector).text_content().strip()

    def close(self):
        self.ctx.close()
        assert not self.errors, self.errors[:3]


@pytest.fixture
def opened(mock_server, pw_browser):
    made = []

    def make(view, **kw):
        made.append(_Page(pw_browser, mock_server, view, **kw))
        return made[-1]

    yield make
    for p in made:
        p.close()


def _tft_tab(p):
    p.page.click(TAB)
    p.page.wait_for_selector("#history-tft:not([hidden]) #history-tft-list > li:not(:empty)")


def test_the_tft_tab_lists_every_stored_game_newest_first(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    ids = p.page.eval_on_selector_all(ROW, "els => els.map(e => e.dataset.tftId)")
    assert ids == [m["id"] for m in GAMES["matches"]]
    assert len(ids) == 18
    assert p.text("#history-tft-count") == "18 games"
    first = p.text(f"{ROW} >> nth=0")
    for want in ("6th", "Set 19 - Ranked", "2-star: ", "2026-1"):
        assert want in first, first
    assert not p.page.is_visible("#view-history .history-grid")
    assert p.page.get_attribute(TAB, "aria-pressed") == "true"
    assert p.page.locator('#history-scope-tabs [aria-pressed="true"]').count() == 1


def test_every_row_opens_its_own_review_and_back_returns_to_the_tab(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    for i in (0, 1, 17):
        game = GAMES["matches"][i]
        p.page.locator(ROW).nth(i).click()
        p.page.wait_for_selector("#hpgr-tft .lm-tft-place")
        assert p.asked[-1] == game["id"]
        nth = {1: "1st", 2: "2nd", 3: "3rd"}.get(game["placement"], f"{game['placement']}th")
        assert p.text("#hpgr-tft .lm-tft-place") == f"{nth} of 8"
        assert f"Set {game['set_id']}" in p.text("#hpgr-tft .lm-tft-sub")
        assert not p.page.is_visible("#hpgr-body")
        assert p.text("#hpgr-meta").endswith("archived match")
        p.page.click("#hpgr-back")
        p.page.wait_for_selector(ROW)
        assert p.page.is_visible(ROW + " >> nth=0")
        assert p.page.get_attribute(TAB, "aria-pressed") == "true"


def test_a_row_opens_from_the_keyboard(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    p.page.focus(ROW + " >> nth=2")
    p.page.keyboard.press("Enter")
    p.page.wait_for_selector("#hpgr-tft .lm-tft-place")
    assert p.asked == [GAMES["matches"][2]["id"]]


def test_the_archive_card_has_its_own_ids(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.locator(ROW).first.click()
    p.page.wait_for_selector("#hpgr-tft .lm-tft-place")
    ids = p.page.eval_on_selector_all("[id]", "els => els.map(e => e.id)")
    assert len(ids) == len(set(ids))
    assert "hpgr-tft-h-board" in ids and "lm-tft-h-board" not in ids
    named = p.page.eval_on_selector_all(
        "#hpgr-tft [aria-labelledby]",
        "els => els.map(e => (document.getElementById(e.getAttribute('aria-labelledby'))"
        " || {}).textContent)")
    assert named in (["Final board", "Traits (unit counts)", "Lobby"],
                     ["Final board", "Traits", "Lobby"])


@pytest.mark.parametrize(("note", "head"), [
    ("Partial count, so real numbers can be higher. <b>RC</b>",
     "Traits (partial count from the final board)"),
    ("", "Traits (counted from the final board)")])
def test_a_partial_trait_count_says_so_under_the_traits(opened, note, head):
    p = opened("history")
    p.review = {"traits_from_board": True, "traits_note": note}
    _tft_tab(p)
    p.page.locator(ROW).first.click()
    p.page.wait_for_selector("#hpgr-tft .lm-tft-place")
    assert p.text("#hpgr-tft-h-traits") == head
    shown = p.page.locator('#hpgr-tft [data-note="traits"]').all_text_contents()
    assert shown == ([note] if note else [])


def test_a_league_scope_brings_the_league_cards_back(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.click('#history-scope-tabs [data-scope="season"]')
    assert p.page.is_visible("#view-history .history-grid")
    assert not p.page.is_visible("#history-tft")
    assert p.page.get_attribute(TAB, "aria-pressed") == "false"


def test_a_league_link_leaves_the_tft_tab(opened):
    p = opened("history")
    _tft_tab(p)
    p.page.evaluate("""() => {
      location.hash = '#home';
    }""")
    p.page.wait_for_function("document.body.dataset.view === 'home'")
    p.page.evaluate("""() => {
      sessionStorage.setItem('rc-history-focus-ts', '2026-12-01 10:00:00');
      location.hash = '#history';
    }""")
    p.page.wait_for_function("document.body.dataset.view === 'history'")
    p.page.wait_for_selector("#history-tft", state="hidden")
    assert p.page.is_visible("#view-history .history-grid")


@pytest.mark.parametrize(("answer", "words", "count"), [
    ({"ok": True, "store": "absent", "postgame_store": "empty", "count": 0, "matches": []},
     "No TFT games stored yet", "0 games"),
    ("down", "TFT games did not load", "-"),
], ids=["empty", "failed"])
def test_no_games_and_no_answer_each_say_so(opened, answer, words, count):
    p = opened("history", matches=answer)
    _tft_tab(p)
    p.page.wait_for_function(
        "(w) => document.getElementById('history-tft-list').textContent.includes(w)", arg=words)
    assert p.text("#history-tft-count") == count


def test_one_game_reads_singular(opened):
    one = {**GAMES, "count": 1, "matches": GAMES["matches"][:1]}
    p = opened("history", matches=one)
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    assert p.page.locator(ROW).count() == 1
    assert p.text("#history-tft-count") == "1 game"


def test_a_game_without_a_board_is_listed_and_a_running_one_is_not(opened):
    base = {**GAMES["matches"][0], "board": [], "placement": None, "ended_at": None,
            "started_at": 1_790_000_000, "open": True}
    rows = [{**base, "id": "now", "in_progress": True}, {**base, "id": "left", "in_progress": False},
            {**GAMES["matches"][1], "board": [], "open": False, "in_progress": False}]
    p = opened("history", matches={**GAMES, "count": 3, "matches": rows})
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    ids = p.page.eval_on_selector_all(ROW, "els => els.map(e => e.dataset.tftId)")
    assert ids == ["left", rows[2]["id"]]
    assert p.text("#history-tft-count") == "2 games"
    assert p.page.locator(".tft-match-board").all_inner_texts() == ["no board recorded"] * 2


def test_an_unknown_game_says_there_is_no_review(opened):
    gone = {**GAMES["matches"][0], "id": "999"}
    p = opened("history", matches={**GAMES, "count": 1, "matches": [gone]})
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    p.page.click(ROW)
    p.page.wait_for_function(
        "document.getElementById('hpgr-tft').textContent.includes('No review is stored')")
    assert p.text("#hpgr-meta") == "match not found in history"


def test_home_shows_the_last_placements_and_opens_one(opened):
    p = opened("home")
    p.page.wait_for_selector(".home-tft-chip")
    chips = p.page.locator(".home-tft-chip")
    assert chips.all_inner_texts() == ["6th", "1st", "2nd", "6th", "3rd"]
    assert chips.nth(0).get_attribute("aria-label").startswith("6th, Set 19 - Ranked, 2026-")
    for box in p.page.eval_on_selector_all(
            ".home-tft-chip", "els => els.map(e => e.getBoundingClientRect().toJSON())"):
        assert box["width"] >= 44 and box["height"] >= 44
    chips.nth(1).click()
    p.page.wait_for_selector("#hpgr-tft .lm-tft-place")
    assert p.asked == [GAMES["matches"][1]["id"]]


@pytest.mark.parametrize(("answer", "words"), [
    ({"ok": True, "store": "absent", "postgame_store": "empty", "count": 0, "matches": []},
     "no games yet"), ("down", "not available")], ids=["empty", "failed"])
def test_the_home_strip_says_when_it_has_none(opened, answer, words):
    p = opened("home", matches=answer)
    p.page.wait_for_function(
        "(w) => document.getElementById('home-tft-list').textContent.trim() === w", arg=words)


def test_the_strip_sits_beside_the_tabs_and_moves_nothing(opened):
    """No height is added at the two design sizes, whatever the answer is."""
    empty = {"ok": True, "store": "absent", "postgame_store": "empty", "count": 0, "matches": []}
    js = """() => ['#home-mode-tabs', '#home-tft-strip', '.home-body'].map((s) => {
      const r = document.querySelector(s).getBoundingClientRect();
      return [r.left, r.top, r.right, r.bottom].map(Math.round); })"""
    for size in ((1920, 920), (923, 1280)):
        full = opened("home", size=size)
        full.page.wait_for_selector(".home-tft-chip")
        none = opened("home", matches=empty, size=size)
        none.page.wait_for_function(
            "document.getElementById('home-tft-list').textContent.includes('no games yet')")
        tabs, strip, _ = full.page.evaluate(js)
        assert strip[1] == tabs[1] and strip[3] == tabs[3], (size, tabs, strip)
        assert none.page.evaluate(js) == full.page.evaluate(js), size


@pytest.mark.parametrize("width", [320, 480, 768, 923, 1280, 1920])
def test_nothing_runs_off_the_page(opened, width):
    p = opened("history", size=(width, 920))
    _tft_tab(p)
    p.page.wait_for_selector(ROW)
    over = p.page.evaluate("""() => [...document.querySelectorAll('#history-tft, #history-tft *')]
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 0.5)
      .map((e) => e.className)""")
    assert over == []
    assert p.page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    p.page.evaluate("location.hash = '#home'")
    p.page.wait_for_selector(".home-tft-chip")
    assert p.page.evaluate("""() => [...document.querySelectorAll('.home-mode-row *')]
      .filter((e) => e.getBoundingClientRect().right > innerWidth + 0.5).length""") == 0


def test_the_mock_page_lists_and_opens_without_a_store(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.goto(f"{mock_server.url}/?ui_mock=1#history")
        page.click(TAB)
        page.wait_for_selector(ROW)
        assert page.locator(ROW).count() == 18
        page.locator(ROW).first.click()
        page.wait_for_selector("#hpgr-tft .lm-tft-place")
    finally:
        ctx.close()
