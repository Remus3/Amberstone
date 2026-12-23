"""RM-2242: the TFT-centred layout of the lobby and of the match.

The lobby and the match are the existing views, switched by /api/state's
tft_context. Pinned here, on pages driven by served states only:

  - a TFT lobby, champ select, match and review show no League panel;
  - each fits 1920x920 with no page or view scroll;
  - the match reads left to right Comp Book, own board, lobby HP, under one
    header strip, with HP and gold per round below the board;
  - a missing value keeps its slot: no pane moves when the data lands;
  - a League lobby, champ select and match carry none of it;
  - the five phases of the UI Fixture Ritual hold.
"""
from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR
from tests.snapshot_panels.test_tft_ui_ritual_rm2239 import _MEASURE, _NO_RING

_MOCK = WEB_DIR / "data" / "ui_mock"
_WAIT = 15_000


def _load(name):
    return json.loads((_MOCK / name).read_text(encoding="utf-8"))


ROUND, BOOK, GAMES = (_load(n) for n in (
    "active_match_tft_round.json", "tft_compbook.json", "tft_matches.json"))
LIVE, LOBBY = _load("tft_live_rounds.json"), _load("lobby.json")
NO_MATCH = {"ok": True, "status": "no_match", "match": None, "series": []}
REVIEW = _load("last_match_tft_merged.json")


def _ctx(phase, active=True):
    return {"active": active, "phase": phase, "queue_id": 1100, "source": "lcu_queue"}


def _lobby_state(phase="Lobby"):
    lobby = copy.deepcopy(LOBBY["lobby"])
    lobby.update(queue_id=1100, queue_name="TFT Ranked", game_mode="TFT", map_id=22)
    lobby["members"][1]["rank"] = {"tier": "GOLD", "division": "II", "lp": 40}
    lcu = {"phase": phase, "lobby": lobby, "config": {}}
    if phase == "ChampSelect":
        lcu["champ_select"] = {"queue_id": 1100, "my_team": [], "their_team": []}
    return {"mode_key": "tft", "coach": {}, "liveclient": {}, "lcu": lcu,
            "tft_context": _ctx("lobby")}


def _match_state(coach=None):
    return {"mode_key": "tft", "coach": ROUND["coach"] if coach is None else coach,
            "liveclient": ROUND["liveclient"] if coach is None else {},
            "lcu": {"phase": "InProgress", "game_queue_id": 1100},
            "tft_context": _ctx("match")}


def _post_state():
    return {"mode_key": "client", "coach": {}, "liveclient": {}, "lcu": {"phase": "None"},
            "tft_context": _ctx("post")}


def _league_state(view):
    st = _lobby_state("ChampSelect" if view == "champ-select" else "Lobby")
    st.update(mode_key="sr", tft_context=_ctx("lobby", active=False) | {"phase": None})
    st["lcu"]["lobby"] = copy.deepcopy(LOBBY["lobby"])
    if view == "champ-select":
        st["lcu"]["champ_select"]["queue_id"] = 420
    if view == "active-match":
        st["lcu"] = {"phase": "InProgress"}
        st["liveclient"] = {"game_mode": "CLASSIC", "game_time": 600.0}
    return st


class Page:
    """One page on one served state; every TFT route answers from the mocks."""

    def __init__(self, browser, server, state, size=(1920, 920), *, live=LIVE, book=BOOK,
                 games=GAMES):
        server._store["data"] = state
        self.server, self.errors = server, []
        self.ctx = browser.new_context(viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.answers = {"live": live, "engine/compbook": book, "matches": games}
        for route in self.answers:
            self.page.route(f"**/api/tft/{route}**", self._answer(route))
        self.page.route("**/api/last-match**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(REVIEW)))

    def _answer(self, route):
        return lambda r: r.fulfill(content_type="application/json",
                                   body=json.dumps(self.answers[route]))

    def open(self, view, ready):
        self.page.goto(f"{self.server.url}/#{view}")
        self.page.wait_for_function("(v) => document.body.dataset.view === v", arg=view)
        self.page.wait_for_selector(ready, timeout=_WAIT)
        self.settle()
        return self.page

    def settle(self):
        self.page.evaluate("async () => { await document.fonts.ready;"
                           " for (let i = 0; i < 3; i++)"
                           " await new Promise((r) => requestAnimationFrame(r)); }")

    def __enter__(self):
        """The page, unopened."""
        return self

    def __exit__(self, *exc):
        """Close it; a page error fails a test that got this far."""
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []


_LOBBY_READY = "#view-lobby .tftl .tft-match-row"
_CS_READY = "#view-champ-select .tftl .tft-match-row"
_MATCH_READY = "#view-active-match .tftr-col"
PAGES = {
    "lobby": (_lobby_state, "lobby", _LOBBY_READY),
    "champ-select": (lambda: _lobby_state("ChampSelect"), "champ-select", _CS_READY),
    "match": (_match_state, "active-match", _MATCH_READY),
    "review": (_post_state, "last-match", "#lm-tft .lm-tft-place"),
}

# The League-only parts of the three views.
_LEAGUE = [
    "#view-lobby .lobby-view-card-mainchamps", "#view-lobby .lobby-view-card-friends",
    "#view-lobby .lq-lane-pair", "#lv-duo-synergy", "#view-lobby .lv-party-section-prefs",
    "#view-lobby .lv-party-section-peak", "#view-lobby .lv-party-section-rank",
    "#view-lobby .lv-party-section-topchamps", "#view-champ-select .csv-grid",
    "#cs-team-context-block", "#lm-body", "#am-spike-curve", "#am-draft-elo", "#aram-balance-panel",
    "#view-active-match .am-map-shell",
]
_SHOWN = """(sels) => sels.filter((s) => [...document.querySelectorAll(s)]
  .some((e) => e.getClientRects().length))"""


@pytest.mark.parametrize("name", PAGES)
def test_a_tft_page_shows_no_league_panel_and_fits(name, mock_server, pw_browser):
    make, view, ready = PAGES[name]
    with Page(pw_browser, mock_server, make()) as p:
        page = p.open(view, ready)
        assert page.evaluate(_SHOWN, _LEAGUE) == []
        if name == "review":   # RM-2239 owns its layout: a long card scrolls
            return
        fit = page.evaluate("""(v) => { const s = document.getElementById('view-' + v);
          const d = document.documentElement;
          return [s.scrollHeight - s.clientHeight, s.scrollWidth - s.clientWidth,
                  d.scrollHeight - innerHeight, d.scrollWidth - innerWidth]; }""", view)
        assert max(fit) <= 0, fit


_RECTS = """(sels) => Object.fromEntries(sels.map((s) => {
  const r = document.querySelector(s).getBoundingClientRect();
  return [s, [r.left, r.top, r.right, r.bottom].map(Math.round)]; }))"""
_PANES = ["#view-active-match .am-pane-call", "#am-tft-compbook",
          "#view-active-match .am-pane-build", "#view-active-match .am-pane-map",
          "#view-active-match .am-pane-tftrounds"]


def test_the_match_page_reads_header_book_board_lobby_rounds(mock_server, pw_browser):
    with Page(pw_browser, mock_server, _match_state()) as p:
        r = p.open("active-match", _MATCH_READY).evaluate(_RECTS, _PANES)
    head, book, board, lobby, rounds = (r[s] for s in _PANES)
    assert head[0] == book[0] and head[2] == lobby[2]        # one full-width strip
    assert head[3] < min(book[1], board[1], lobby[1])
    assert book[2] < board[0] and board[2] < lobby[0]
    assert rounds[1] > board[3] and rounds[0] == board[0] and rounds[2] == lobby[2]
    assert book[3] == rounds[3]


def test_nothing_moves_when_the_match_data_lands(mock_server, pw_browser):
    got = []
    for coach, live, ready in (({"mode": "tft"}, NO_MATCH, ".tftr-empty"),
                               (None, LIVE, ".tftr-col")):
        with Page(pw_browser, mock_server, _match_state(coach), live=live) as p:
            got.append(p.open("active-match", f"#view-active-match {ready}")
                       .evaluate(_RECTS, _PANES))
    assert got[0] == got[1]


def test_nothing_moves_when_the_lobby_data_lands(mock_server, pw_browser):
    sels = ["#view-lobby .tftl-book", "#view-lobby .tftl-set", "#view-lobby .tftl-recent"]
    got = []
    for book, games, ready in (({}, {}, "#view-lobby .tftl-recent .home-empty"),
                               (BOOK, GAMES, _LOBBY_READY)):
        with Page(pw_browser, mock_server, _lobby_state(), book=book, games=games) as p:
            got.append(p.open("lobby", ready).evaluate(_RECTS, sels))
    assert got[0] == got[1]


def test_the_rounds_move_into_the_board_pane_where_their_row_has_no_room(
        mock_server, pw_browser):
    """RM-1770: the view never scrolls, so a short window keeps them reachable."""
    where = """() => { const v = document.getElementById('view-active-match');
      return [document.querySelector('.am-pane-tftrounds').parentElement.className,
              document.querySelectorAll('.tftr-col').length, v.scrollHeight - v.clientHeight]; }"""
    with Page(pw_browser, mock_server, _match_state(), (1280, 720)) as p:
        page = p.open("active-match", _MATCH_READY)
        small = page.evaluate(where)
        page.set_viewport_size({"width": 1920, "height": 920})
        page.wait_for_selector(".am-grid > .am-pane-tftrounds", timeout=_WAIT)
        big = page.evaluate(where)
    n = len(LIVE["series"])
    assert small == ["am-pane am-pane-build", n, 0]
    assert big == ["view-section-body am-grid", n, 0]


def test_the_rounds_read_as_words_and_as_bars(mock_server, pw_browser):
    live = copy.deepcopy(LIVE)
    live["series"][-1].update(label="3-2", gold_start=34, level=7, hp_start=12)
    with Page(pw_browser, mock_server, _match_state(), live=live) as p:
        page = p.open("active-match", _MATCH_READY)
        cols = page.evaluate("""() => [...document.querySelectorAll('.tftr-col')].map((c) => ({
          say: c.getAttribute('aria-label'), text: [...c.querySelectorAll('span')]
            .filter((s) => !s.children.length && s.textContent).map((s) => s.textContent),
          band: c.querySelector('.tftr-hp .tftr-bar').dataset.band || '',
          hp: c.querySelector('.tftr-hp .tftr-bar').getBoundingClientRect().height,
          plot: c.querySelector('.tftr-hp').getBoundingClientRect().height }))""")
    first, second, last = cols[0], cols[1], cols[-1]
    assert first["say"] == "Round 1, HP not recorded, gold not recorded"
    assert first["hp"] == 0
    assert second["say"] == "Round 2, 100 HP, gold not recorded"
    assert abs(second["hp"] - second["plot"]) <= 1
    assert last["say"] == "Round 3-2, 12 HP, 34 gold, level 7"
    assert last["text"] == ["12", "3-2", "34"] and last["band"] == "crit"


def test_a_match_left_open_by_a_stopped_rc_is_not_this_one(mock_server, pw_browser):
    old = copy.deepcopy(LIVE)
    old["match"]["in_progress"] = False
    with Page(pw_browser, mock_server, _match_state(), live=old) as p:
        page = p.open("active-match", "#view-active-match .tftr-empty")
        assert page.locator(".tftr-col").count() == 0


def test_the_lobby_names_the_set_and_the_last_games(mock_server, pw_browser):
    with Page(pw_browser, mock_server, _lobby_state()) as p:
        page = p.open("lobby", _LOBBY_READY)
        page.wait_for_function("document.querySelector('.tftl-set dd').textContent !== '-'")
        facts = page.evaluate("""() => [...document.querySelectorAll('#view-lobby .tftl-set dl > div')]
          .map((d) => [...d.children].map((e) => e.textContent))""")
        places = page.locator("#view-lobby .tftl-recent .tft-match-place").all_text_contents()
        page.locator("#view-lobby .tftl-recent .tft-match-row").first.click()
        page.wait_for_function("document.body.dataset.view === 'historical-pgr'")
        gone = page.locator("#view-lobby .tftl").count()
    assert facts == [["Set", "19"], ["Set data patch", "16.23"], ["Set data", "Complete"]]
    assert places == [f"{m['placement']}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(m['placement'], 'th')}"
                      for m in GAMES["matches"][:8]]
    assert gone == 0   # leaving the page stops its schedule


def test_the_page_follows_the_context_both_ways(mock_server, pw_browser):
    with Page(pw_browser, mock_server, _lobby_state()) as p:
        page = p.open("lobby", _LOBBY_READY)
        mock_server._store["data"] = _league_state("lobby")
        page.wait_for_selector("#view-lobby .lobby-view-card-mainchamps", timeout=_WAIT)
        assert page.locator(".tftl").count() == 0
        mock_server._store["data"] = _lobby_state()
        page.wait_for_selector(_LOBBY_READY, timeout=_WAIT)


@pytest.mark.parametrize(("view", "league"), [
    ("lobby", ".lobby-view-card-mainchamps"), ("champ-select", ".csv-grid"),
    ("active-match", ".am-pane-map")])
def test_a_league_page_has_none_of_it(view, league, mock_server, pw_browser):
    with Page(pw_browser, mock_server, _league_state(view)) as p:
        page = p.open(view, f"#view-{view} {league}")
        page.wait_for_timeout(500)
        assert page.locator("[data-game], .tftl, .am-pane-tftrounds, #am-tft-compbook").count() == 0


# ----------------------------------------------------------- the five phases

SIZES = [(1920, 920), (1440, 900), (1280, 720), (923, 1280), (640, 900), (360, 740)]
_SURFACES = {
    "lobby": ("lobby", "#view-lobby .tftl", _LOBBY_READY),
    "champ-select": ("champ-select", "#view-champ-select .tftl", _CS_READY),
    "match": ("match", "#view-active-match .am-pane-tftrounds", _MATCH_READY),
}


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("name", _SURFACES)
def test_the_five_phases_hold(name, size, mock_server, pw_browser):
    key, sel, ready = _SURFACES[name]
    make, view, _ = PAGES[key]
    with Page(pw_browser, mock_server, make(), size) as p:
        page = p.open(view, ready)
        got = page.evaluate(_MEASURE, sel)
        page.keyboard.press("Tab")
        got["no_ring"] = page.evaluate(_NO_RING, sel)
        squeezed = page.evaluate("""(sel) => [...document.querySelectorAll(sel + ', ' + sel + ' > *')]
          .filter((e) => e.getBoundingClientRect().height < 60 && !e.matches('.am-pane-head'))
          .map((e) => e.className)""", sel)
    print("RITUAL", name, size, json.dumps(got))
    # STRUCTURE
    assert got["page_overflow"] <= 0
    # #tcb-src-<n> are words for a screen reader, drawn nowhere.
    for phase in ("outside", "leaks", "text_spills", "clipped"):
        assert [e for e in got[phase] if not e.startswith("#tcb-src-")] == [], phase
    assert squeezed == []
    # TYPOGRAPHY
    assert got["min_font"] >= 12 and got["low"] == []
    # HIT-TARGETS
    # The Comp Book's own controls sit at the --hit-min token, 42px.
    small = [s for s in got["small"] if ".tcb-" not in s
             or min(int(n) for n in s.split()[-1].split("x")) < 42]
    assert small == got["unnamed"] == got["no_ring"] == []
    # ASCII
    assert got["non_ascii"] == []
    # HIERARCHY: the section heads step down from the view title.
    assert set(got["headings"]) <= {"H3"}
