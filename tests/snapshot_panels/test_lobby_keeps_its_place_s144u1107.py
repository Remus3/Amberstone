"""S144-U-1107: the Lobby keeps its place as its answers land.

The fourth slice of S144-U-1100. The lobby itself comes with the state feed,
but three of its parts ask a route of their own, and each waited short:

- DUO PICKS (/api/duo-synergy) waited as one line, so each time a party of two
  or more formed in a Summoner's Rift queue, MAINS and MY TOP 8 dropped 62 px.
  A failed or an empty answer was one line too.
- YOUR MAINS (/api/mains) waited as one line and read "main champions populate
  when LCU mastery data is wired" while it was still asking.
- MY TOP 8 (/api/top8) read as eight empty slots while it was still asking,
  and where its rows take two lines an empty slot was shorter than a filled one.

Without a lobby the party list was one line as well, not its five rows.

THE FIX (web/js/main.js, web/css/panels/header.css): each part keeps the room
of its answer, and the two lists read "loading..." until it lands.

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go one at a time, so every half-loaded state is chosen, never raced.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

_MOCK_DIR = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_LOBBY = json.loads((_MOCK_DIR / "lobby.json").read_text(encoding="utf-8"))
_DUO = json.loads((_MOCK_DIR / "duo_synergy.json").read_text(encoding="utf-8"))
_HELD = ["ui_mock/lobby.json", "/api/top8", "/api/mains", "/api/duo-synergy"]
_PARTY, _MAINS, _TOP8 = "#lv-members-list", "#lv-mainchamps-list", "#lv-top8-list"
_PICKS, _SEARCH = "#lv-duo-synergy", "#lv-top8-search"
_CARDS = [".lobby-view-card-queue", ".lobby-view-card-party",
          ".lobby-view-card-mainchamps", ".lobby-view-card-friends"]
_PARTS = [_PARTY, _PICKS, _MAINS, _TOP8, _SEARCH, ".lobby-view-mode-switcher"]
_SIZES = [(1920, 920), (1440, 900), (923, 1280), (640, 900)]

_READ = """([cards, parts]) => {
  const view = document.getElementById("view-lobby");
  const out = { boxes: {}, shown: {}, controls: 0 };
  for (const sel of [...cards, ...parts]) {
    const el = view.querySelector(sel), r = el.getBoundingClientRect();
    out.boxes[sel] = el.getClientRects().length
      ? [r.x, r.y + view.scrollTop, r.width, r.height] : "not drawn";
  }
  const seen = (n) => n.getClientRects().length
    && getComputedStyle(n).visibility === "visible";
  for (const sel of parts) {
    out.shown[sel] = [...view.querySelector(sel).querySelectorAll("*")]
      .filter((n) => seen(n)
        && [...n.childNodes].some((c) => c.nodeType === 3 && c.data.trim()))
      .map((n) => n.textContent.trim());
  }
  // A waiting word stands in its own list, with nothing to press beside it.
  const words = [...view.querySelectorAll(".lv-due")];
  out.wordsIn = words.every((w) => w.offsetParent === w.parentElement
    && w.scrollHeight <= w.parentElement.clientHeight);
  for (const w of words) {
    out.controls += [...w.parentElement.querySelectorAll("button, [tabindex]")]
      .filter(seen).length;
  }
  out.rows = view.querySelectorAll(
    "#lv-mainchamps-list .lv-mc-row:not(.is-placeholder)").length;
  out.wide = view.scrollWidth - view.clientWidth;
  return out;
}"""


def _solo():
    lobby = copy.deepcopy(_LOBBY["lobby"])
    lobby["members"] = lobby["members"][:1]
    lobby["party_size"] = 1
    return lobby


class _Lobby:
    """The Lobby with the answers of its own routes held.

    ``mock=True`` opens the audit page instead, with the lobby itself held.
    """

    def __init__(self, mock_server, pw_browser, lobby=None, size=(1920, 920),
                 mock=False, duo=None, mains=None, top8=None, status=200):
        lobby = lobby or _LOBBY["lobby"]
        mock_server._store["data"] = {} if mock else {"lcu": {
            "phase": "Lobby", "lobby": lobby, "config": {},
            "party_mains": _LOBBY["party_mains"]}}
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(f"window.__hold = {json.dumps(_HELD)};")
        self._answer("**/data/ui_mock/lobby.json", 200, {**_LOBBY, "lobby": lobby})
        self._answer("**/api/duo-synergy*", status, duo or _DUO)
        self._answer("**/api/mains*", status, {
            "ok": True,
            "main_champs": _LOBBY["main_champs"] if mains is None else mains})
        self._answer("**/api/top8", 200, {
            "ok": True, "entries": _LOBBY["top8"] if top8 is None else top8})
        self.page.goto(mock_server.url + ("/?ui_mock=1" if mock else "/") + "#lobby",
                       wait_until="domcontentloaded", timeout=15_000)
        # A solo lobby asks for YOUR MAINS, a party of three for DUO PICKS.
        self.page.wait_for_function("(n) => window.__held() >= n",
                                    arg=1 if mock else 2, timeout=10_000)
        if not mock:
            self.page.wait_for_selector(
                "#lv-members-list [data-member-idx], "
                "#lv-members-list .is-self", timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def _answer(self, url, status, body):
        # s201 landing merge: a string glob, spelled so the RM-1506 guard reads it
        self.page.route(f"{url}", lambda route: route.fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        self.page.evaluate(
            "new Promise((r) => requestAnimationFrame(() =>"
            " requestAnimationFrame(r)))")
        return self.page.evaluate(_READ, [_CARDS, _PARTS])

    def steps(self):
        while self.page.evaluate("window.__held()"):
            want = self.page.evaluate("window.__settled") + 1
            self.page.evaluate("window.__release_first()")
            self.page.wait_for_function("(n) => window.__settled >= n",
                                        arg=want, timeout=10_000)
            yield self.read()


def _same(now, was):
    for sel, box in was["boxes"].items():
        assert now["boxes"][sel] == pytest.approx(box, abs=0.49), (
            sel, box, now["boxes"][sel])


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("party", ["solo", "party"])
def test_nothing_moves_as_the_answers_land(mock_server, pw_browser, party, size):
    lobby = _solo() if party == "solo" else None
    # Ranked friends only: an unranked row is a line of another height.
    with _Lobby(mock_server, pw_browser, lobby, size, top8=_LOBBY["top8"][1:3]) as view:
        before = view.read()
        assert (before["boxes"][_PICKS] == "not drawn") == (party == "solo")
        assert before["wordsIn"]
        assert before["wide"] <= 0
        count = 0
        for after in view.steps():
            count += 1
            _same(after, before)
        assert count >= 2
        assert "loading" not in json.dumps(after["shown"])
        assert "Brawler" in after["shown"][_TOP8]
        if party == "solo":
            assert after["rows"] == 4
        else:
            assert "Smolder" in after["shown"][_PICKS]


def test_a_waiting_list_claims_nothing(mock_server, pw_browser):
    with _Lobby(mock_server, pw_browser, _solo()) as view:
        got = view.read()
        assert got["shown"][_MAINS] == ["loading..."]
        assert got["shown"][_TOP8] == ["loading..."]
        assert got["controls"] == 0


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize(("status", "duo", "says"), [
    (500, None, "duo picks unavailable right now"),
    (200, {"ok": True, "top_row": [], "bottom_row": []}, "no duo picks yet"),
], ids=["failed", "empty"])
def test_duo_picks_without_rows_keep_their_room(
        mock_server, pw_browser, status, duo, says, size):
    with _Lobby(mock_server, pw_browser, size=size, status=status, duo=duo,
                top8=[]) as view:
        before = view.read()
        assert before["shown"][_PICKS] == ["DUO PICKS", "loading duo picks..."]
        after = list(view.steps())[-1]
        assert after["shown"][_PICKS] == ["DUO PICKS", says]
        _same(after, before)


@pytest.mark.parametrize(("status", "mains", "says"), [
    (500, None, "Main champions unavailable."),
    (200, [], "no main champions yet"),
], ids=["failed", "empty"])
def test_mains_without_rows_keep_their_room(
        mock_server, pw_browser, status, mains, says):
    with _Lobby(mock_server, pw_browser, _solo(), (923, 1280), status=status,
                mains=mains, top8=[]) as view:
        before = view.read()
        after = list(view.steps())[-1]
        assert after["shown"][_MAINS] == [says]
        _same(after, before)


def test_an_empty_top_8_reads_as_eight_empty_slots(mock_server, pw_browser):
    with _Lobby(mock_server, pw_browser, _solo(), top8=[]) as view:
        after = list(view.steps())[-1]
        assert after["shown"][_TOP8] == ["-"] * 40


@pytest.mark.parametrize("size", [s for s in _SIZES if s[0] != 1440],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_solo_lobby_lands_in_its_own_room(mock_server, pw_browser, size):
    """Before the lobby the party list holds its five rows.

    Not at 1440: the lane buttons show once the queue is known to be a
    Summoner's Rift one, and there they narrow MY TOP 8 into its two-line rows.
    """
    with _Lobby(mock_server, pw_browser, _solo(), size, mock=True) as view:
        before = view.read()
        assert before["shown"][_PARTY] == ["no party members to show yet"]
        assert before["shown"][_MAINS] == ["loading..."]
        after = list(view.steps())[-1]
        assert "SamplePlayer" in after["shown"][_PARTY]
        assert after["rows"] == 4
        for sel in (_PARTY, ".lobby-view-card-mainchamps",
                    ".lobby-view-card-party"):
            assert after["boxes"][sel][3] == pytest.approx(
                before["boxes"][sel][3], abs=0.49), sel
        if size[0] > 840:   # under it the two lane buttons add a line
            assert after["boxes"][".lobby-view-card-friends"][1] == pytest.approx(
                before["boxes"][".lobby-view-card-friends"][1], abs=0.49)
