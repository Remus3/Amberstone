"""RM-2242: a TFT page keeps the user's place, and never shows League instead.

The rounds pane asks every 10 s. A landed round used to rebuild the
scrolling list: keyboard focus fell to the body and the list jumped to its
newest round. Focus and place now stay; the list follows the newest round
only for a user who is at that end.
The review asks again 10 s after a game, and its round blocks up to four
times: focus on a control in them stays too.
With no stored game the review of a TFT game is the TFT card, empty, with
the room of its full self. A League one is as it was.
"""
from __future__ import annotations

import copy

import pytest

import tests.snapshot_panels.test_tft_layout_rm2242 as layout
from tests.snapshot_panels.test_tft_layout_rm2242 import (
    _MATCH_READY,
    _MEASURE,
    _NO_RING,
    _RECTS,
    _WAIT,
    LIVE,
    Page,
    _league_state,
    _match_state,
    _post_state,
)

SIZES = [(1920, 920), (1280, 720), (360, 740)]
_AT = """() => { const b = document.querySelector('.tftr-scroll');
  return {focus: document.activeElement === b, left: Math.round(b.scrollLeft),
          end: Math.round(b.scrollWidth - b.clientWidth), n: b.querySelectorAll('.tftr-col').length}; }"""


def _live(rounds):
    live = copy.deepcopy(LIVE)
    live["series"] = [dict(live["series"][1], round_seq=n, hp_start=100 - n, hp_end=None)
                      for n in range(1, rounds + 1)]
    return live


def _rounds_page(browser, server, size, rounds):
    p = Page(browser, server, _match_state(), size, live=_live(rounds))
    p.page.clock.install()
    return p


def _land(p, rounds):
    p.answers["live"] = _live(rounds)
    p.page.clock.run_for(10_500)
    p.page.wait_for_function("(n) => document.querySelectorAll('.tftr-col').length === n",
                             arg=rounds, timeout=_WAIT)


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_landed_round_keeps_focus_and_follows_only_from_the_end(size, mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, size, 48) as p:
        page = p.open("active-match", _MATCH_READY)
        page.locator(".tftr-scroll").focus()
        start = page.evaluate(_AT)
        assert start["focus"] and start["end"] > 100 and start["left"] == start["end"]
        _land(p, 49)
        followed = page.evaluate(_AT)
        assert followed["focus"] and followed["end"] > start["end"]
        assert followed["left"] == followed["end"]
        page.evaluate("() => { document.querySelector('.tftr-scroll').scrollLeft = 40; }")
        _land(p, 50)
        away = page.evaluate(_AT)
    assert away["focus"] and away["left"] == 40


def test_the_rounds_pane_moves_with_its_focus_and_place(mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, (1280, 720), 48) as p:
        page = p.open("active-match", _MATCH_READY)
        page.locator(".tftr-scroll").focus()
        page.evaluate("() => { document.querySelector('.tftr-scroll').scrollLeft = 40; }")
        page.set_viewport_size({"width": 1920, "height": 920})
        page.wait_for_selector(".am-grid > .am-pane-tftrounds", timeout=_WAIT)
        got = page.evaluate(_AT)
    assert got["focus"] and got["left"] == 40


# ---------------------------------------------------------------- the review

NOTHING = {"found": False}
_VIEW = """() => ({
  tft: !!document.querySelector('#lm-tft').getClientRects().length,
  league: !!document.querySelector('#lm-body').getClientRects().length,
  meta: document.querySelector('#lm-meta').textContent,
  text: document.querySelector('#lm-tft').innerText.toLowerCase() })"""
_CARD = ["#lm-tft .lm-tft-hero", "#lm-tft .lm-tft-facts"] + [
    f"#lm-tft .lm-tft-section:nth-of-type({n})" for n in range(1, 6)]


class Review(Page):
    """The review page; `review` is what /api/last-match answers."""

    def __init__(self, browser, server, state, review, **kw):
        super().__init__(browser, server, state, **kw)
        self.review, self.status = review, 200
        self.page.clock.install()
        self.page.unroute("**/api/last-match**")
        self.page.route("**/api/last-match**", self._review)

    def _review(self, route):
        if self.review is None:
            return   # never answered
        route.fulfill(status=self.status, content_type="application/json",
                      body=layout.json.dumps(self.review))

    def show(self, words):
        self.page.goto(f"{self.server.url}/#last-match")
        self.page.wait_for_function(
            "(w) => document.querySelector('#view-last-match').innerText.toLowerCase().includes(w)",
            arg=words, timeout=_WAIT)
        self.settle()
        return self.page


@pytest.mark.parametrize(("review", "status", "words"), [
    (NOTHING, 200, "shows here once it is stored"),
    ({"found": False, "error": "OSError: disk"}, 500, "did not load"),
    (None, 200, "loading"),
], ids=["not-found", "error", "waiting"])
def test_a_tft_review_with_no_game_is_the_empty_tft_card(
        review, status, words, mock_server, pw_browser):
    with Review(pw_browser, mock_server, _post_state(), review) as p:
        p.status = status
        page = p.show(words)
        page.wait_for_selector("#lm-tft .lm-tft-hero", timeout=_WAIT)
        got = page.evaluate(_VIEW)
        top = page.get_attribute("#lm-tft .lm-tft-hero", "data-top")
    assert got["tft"] and not got["league"]
    assert words in got["text"] and "oserror" not in (got["text"] + got["meta"]).lower()
    # It claims nothing about a game it does not have.
    assert "recorded" not in got["text"] and "placement" not in got["text"]
    assert top is None


def test_nothing_moves_when_the_tft_review_lands(mock_server, pw_browser):
    with Review(pw_browser, mock_server, _post_state(), NOTHING) as p:
        page = p.show("shows here once it is stored")
        empty = page.evaluate(_RECTS, _CARD)
        p.review = layout.REVIEW
        page.evaluate("() => { location.hash = '#home'; }")
        page.wait_for_function("() => document.body.dataset.view === 'home'")
        page.evaluate("() => { location.hash = '#last-match'; }")
        page.wait_for_selector("#lm-tft .lm-tft-unit", timeout=_WAIT)
        p.settle()
        full = page.evaluate(_RECTS, _CARD)
    assert empty == full


def test_a_league_review_with_no_game_is_unchanged(mock_server, pw_browser):
    state = _league_state("last-match")
    state.update(mode_key="client", tft_context={"active": False, "phase": None})
    state["lcu"] = {"phase": "None"}
    with Review(pw_browser, mock_server, state, NOTHING) as p:
        page = p.show("no matches captured yet")
        page.wait_for_timeout(300)
        got = page.evaluate(_VIEW)
    assert got["league"] and not got["tft"] and got["text"] == ""
    assert got["meta"] == "no matches captured yet"


def test_a_review_asked_again_keeps_the_focused_control(mock_server, pw_browser):
    doc = {"ok": True, "found": True, "id": "m-1", "postgame": {},
           "rounds_db": {"rounds": LIVE["series"], "accuracy": []},
           "engine": {"status": "warming"}}
    pairs = {"ok": True, "status": "ready", "pairs": {"pairs": []}}
    review = copy.deepcopy(layout.REVIEW)
    review["match"]["game_id"] = 77
    with Review(pw_browser, mock_server, _post_state(), review) as p:
        for path, key in (("match/", "one"), ("engine/pairs", "pairs")):
            p.answers[key] = doc if key == "one" else pairs
            p.page.route(f"**/api/tft/{path}**", p._answer(key))
        page = p.show("final board")
        page.wait_for_selector("#lm-tft .tftpm button", timeout=_WAIT)
        btn = page.locator("#lm-tft .tftpm button").first
        btn.focus()
        kept = "() => document.activeElement.closest('.tftpm') !== null"
        assert page.evaluate(kept)
        # The round blocks ask again after 5 s and their milestones changed.
        p.answers["one"] = {**doc, "engine": {"status": "ready", "comp": {"label": "K/DA"},
                                              "milestones": []}}
        with page.expect_response("**/api/tft/match/**"):
            page.clock.run_for(5_500)
        page.wait_for_function(
            "() => document.querySelector('#lm-tft .tftpm').innerText.includes('No earlier top-four')",
            timeout=_WAIT)
        assert page.evaluate(kept)
        # The page asks for the review again, and its record has grown.
        p.review = copy.deepcopy(review)
        p.review["match"]["gold_left"] = 7
        page.evaluate("async () => (await import('/js/panels/last_match.js')).fetchAndRenderLastMatch()")
        page.wait_for_function("() => [...document.querySelectorAll('#lm-tft dd')]"
                               ".some((d) => d.textContent === '7')", timeout=_WAIT)
        assert page.evaluate(kept)


@pytest.mark.parametrize("size", layout.SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_five_phases_hold_on_the_empty_review(size, mock_server, pw_browser):
    with Review(pw_browser, mock_server, _post_state(), NOTHING, size=size) as p:
        page = p.show("shows here once it is stored")
        got = page.evaluate(_MEASURE, "#lm-tft")
        got["no_ring"] = page.evaluate(_NO_RING, "#lm-tft")
    print("RITUAL", size, layout.json.dumps(got))
    assert got["page_overflow"] <= 0   # STRUCTURE
    for phase in ("outside", "leaks", "text_spills", "clipped"):
        assert got[phase] == [], phase
    assert got["min_font"] >= 12 and got["low"] == []   # TYPOGRAPHY
    assert got["small"] == got["unnamed"] == got["no_ring"] == []   # HIT-TARGETS
    assert got["non_ascii"] == []   # ASCII
    assert set(got["headings"]) <= {"H3"}   # HIERARCHY
