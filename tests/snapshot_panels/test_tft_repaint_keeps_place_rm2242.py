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
import io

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

Image = pytest.importorskip("PIL.Image")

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


RESIZES = [((1920, 920), (1280, 720)), ((1280, 720), (1920, 920)), ((1280, 720), (1000, 720))]


def _resize(p, size):
    p.page.set_viewport_size({"width": size[0], "height": size[1]})
    p.page.wait_for_function("(w) => innerWidth === w", arg=size[0], timeout=_WAIT)
    p.page.wait_for_timeout(200)   # the frame that lays it out
    return p.page.evaluate(_AT)


def _back_to(page, left):
    page.evaluate("(x) => { document.querySelector('.tftr-scroll').scrollLeft = x; }", left)
    page.wait_for_timeout(100)


@pytest.mark.parametrize(("size", "then"), RESIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_resize_keeps_following_the_newest_round(size, then, mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, size, 44) as p:
        p.open("active-match", _MATCH_READY)
        for n, to in enumerate((then, size, then), 45):
            got = _resize(p, to)
            assert got["end"] > 100 and got["left"] == got["end"], (to, got)
            _land(p, n)
            got = p.page.evaluate(_AT)
            assert got["left"] == got["end"], (to, got)


@pytest.mark.parametrize(("size", "then"), RESIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_resize_keeps_the_place_scrolled_back_to(size, then, mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, size, 44) as p:
        page = p.open("active-match", _MATCH_READY)
        _back_to(page, 40)
        for n, to in enumerate((then, size, then), 45):
            assert _resize(p, to)["left"] == 40, to
            _land(p, n)
            assert page.evaluate(_AT)["left"] == 40, to


def test_a_place_a_wide_window_cannot_show_comes_back(mock_server, pw_browser):
    """The wide window ends before the place; that end is not the user's choice."""
    with _rounds_page(pw_browser, mock_server, (1280, 720), 44) as p:
        page = p.open("active-match", _MATCH_READY)
        place = page.evaluate(_AT)["end"] - 60
        _back_to(page, place)
        assert _resize(p, (1920, 920))["end"] < place
        _land(p, 45)
        assert _resize(p, (1280, 720))["left"] == place


@pytest.mark.parametrize("left", [None, 40], ids=["following", "scrolled-back"])
def test_a_page_hidden_and_shown_again_keeps_the_choice(left, mock_server, pw_browser):
    show = "(v) => { document.querySelector('#view-active-match .am-grid').style.display = v; }"
    with _rounds_page(pw_browser, mock_server, (1280, 720), 44) as p:
        page = p.open("active-match", _MATCH_READY)
        if left is not None:
            _back_to(page, left)
        page.evaluate(show, "none")
        page.wait_for_timeout(200)
        _land(p, 45)
        page.evaluate(show, "")
        page.wait_for_timeout(200)
        got = page.evaluate(_AT)
    assert got["end"] > 100 and got["left"] == (got["end"] if left is None else left)


def test_focus_stays_when_the_window_grows_past_the_list(mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, (1280, 720), 20) as p:
        page = p.open("active-match", _MATCH_READY)
        page.locator(".tftr-scroll").focus()
        assert page.evaluate(_AT)["end"] > 0
        got = _resize(p, (1920, 920))
        assert got["end"] == 0 and got["focus"]
        page.keyboard.press("Tab")
        assert not page.evaluate(_AT)["focus"]
        assert page.get_attribute(".tftr-scroll", "tabindex") is None


def test_the_scroller_and_its_focus_outlive_the_game(mock_server, pw_browser):
    with _rounds_page(pw_browser, mock_server, (1280, 720), 44) as p:
        page = p.open("active-match", _MATCH_READY)
        page.locator(".tftr-scroll").focus()
        page.evaluate("() => { window._box = document.querySelector('.tftr-scroll'); }")
        _back_to(page, 40)
        p.answers["live"] = {**LIVE, "match": None, "series": []}
        page.clock.run_for(10_500)
        page.wait_for_selector(".tftr-empty", timeout=_WAIT)
        page.wait_for_timeout(200)
        assert page.evaluate("() => document.activeElement === window._box")
        assert "first round" in page.locator(".tftr-scroll").inner_text()
        assert page.locator(".tftr-names").is_hidden()
        # The next game starts at its newest round again.
        _land(p, 44)
        got = page.evaluate(_AT)
        assert page.evaluate("() => document.activeElement === window._box")
        assert got["left"] == got["end"] > 100
        assert page.locator(".tftr-names").is_visible() and not page.locator(".tftr-empty").count()


@pytest.mark.parametrize("size", SIZES[:2], ids=lambda s: f"{s[0]}x{s[1]}")
def test_high_contrast_tells_the_hp_bands_apart(size, mock_server, pw_browser):
    """Seen, tracks included, and a healthy, a low and a critical bar differ."""
    live = _live(12)
    for row, hp in zip(live["series"], [90, 35, 15] * 4, strict=True):
        row.update(hp_start=hp, gold_start=30)
    with Page(pw_browser, mock_server, _match_state(), size, live=live) as p:
        p.page.emulate_media(forced_colors="active")
        page = p.open("active-match", _MATCH_READY)
        bars = page.locator(".tftr-hp > .tftr-bar")
        page.locator(".am-pane-tftrounds").scroll_into_view_if_needed()
        ink = [_ink(bars.nth(n)) for n in (9, 10, 11)]
        track = page.evaluate("() => getComputedStyle(document.querySelector('.tftr-plot')).outlineStyle")
    assert track == "solid"
    healthy, low, critical = ink
    assert healthy > 0.95 and 0.25 < low < 0.75 and critical < 0.05, ink


def _ink(bar):
    """Return the share of dark pixels inside the bar's outline, as painted."""
    im = Image.open(io.BytesIO(bar.screenshot(animations="disabled"))).convert("L")
    px = im.crop((3, 3, im.width - 3, im.height - 3)).tobytes()
    return sum(v < 60 for v in px) / len(px)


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
