"""S144-U-1099: the Session cards keep their place when the first answers land.

SHOULD I QUEUE and the session trend stand above the rest of the Session view,
and both were hidden until their request answered. So on every load OVERVIEW,
PERFORMANCE and the lists were drawn at the top and then dropped 540 px at
1920x920.

THE FIX: until its first answer SHOULD I QUEUE is drawn with the room of a card
that has no data, and reads "loading..." (web/js/panels/session_hygiene.js,
web/css/panels/session_hygiene.css). The trend is authored the same way
(web/index.html). A session with fewer than two graded games, or a first
answer that fails, gives the trend's room back (web/js/main.js). At
1200 px and under the trend sentence has a row of its own, so a long one takes
the same room as a short one (web/css/panels/header.css).

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go, so the waiting state is chosen, never raced.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

_MOCK = json.loads((Path(__file__).resolve().parents[2]
                    / "web" / "data" / "ui_mock" / "session.json")
                   .read_text(encoding="utf-8"))
_HYGIENE = _MOCK["session_hygiene"]
_SUMMARY = {k: v for k, v in _MOCK.items()
            if k not in ("mock", "note", "session_hygiene")}
_SIZES = [(1920, 920), (1366, 768), (1201, 800), (1200, 800), (923, 1280),
          (860, 900)]

_READ = """() => {
  const box = (el) => {
    if (!el.getClientRects().length) return "not drawn";
    const r = el.getBoundingClientRect();
    return [r.x, r.y, r.width, r.height];
  };
  const card = document.getElementById("session-hygiene-card");
  const trend = document.getElementById("session-trend");
  // Every text node that paints: in the layout and not visibility: hidden.
  const shown = (host) => [...host.querySelectorAll("*")].filter((el) =>
    el.getClientRects().length && getComputedStyle(el).visibility === "visible"
    && [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim()))
    .map((el) => el.textContent.trim());
  return {
    place: [card, trend, ...[...document.querySelectorAll(
      "#view-session .session-grid > .session-card")].slice(0, 2)].map(box),
    card: shown(card), cardBusy: card.getAttribute("aria-busy"),
    trend: shown(trend), trendBusy: trend.getAttribute("aria-busy"),
  };
}"""
_HEAD = "SHOULD I QUEUE"


class _Session:
    """The Session view, held at its first two requests."""

    def __init__(self, mock_server, pw_browser, width=1920, height=920,
                 summary=_SUMMARY, hygiene=_HYGIENE, status=(200, 200)):
        mock_server._store["data"] = {}
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(
            "window.__hold = ['/api/session/summary', '/api/session-hygiene'];")
        self._route("**/api/session/summary*", status[0], summary)
        self._route("**/api/session-hygiene*", status[1], hygiene)
        self.page.goto(mock_server.url + "/#session",
                       wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function("() => window.__held() >= 2",
                                    timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def _route(self, glob, status, body):
        # s201 landing merge: a string glob, spelled so the RM-1506 guard reads it
        self.page.route(f"{glob}", lambda route: route.fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        return self.page.evaluate(_READ)

    def release(self):
        self._let("window.__release(true)", self.page.evaluate("window.__held()"))

    def release_first(self):
        """The summary is asked for first, so its answer goes first."""
        self._let("window.__release_first()", 1)

    def _let(self, script, count):
        want = self.page.evaluate("window.__settled") + count
        self.page.evaluate(script)
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)

    def spoken(self):
        """Every name a screen reader gets, from Chromium's own tree."""
        cdp = self.ctx.new_cdp_session(self.page)
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        cdp.detach()
        return [str(n["name"].get("value", "")) for n in nodes
                if not n.get("ignored") and n.get("name")
                and n["role"]["value"] != "InlineTextBox"]


def _assert_same_place(after, before):
    assert "not drawn" not in before["place"], before
    for now, was in zip(after["place"], before["place"], strict=True):
        assert now == pytest.approx(was, abs=0.49), (after, before)


@pytest.mark.parametrize(("width", "height"), _SIZES)
def test_nothing_moves_when_the_first_answers_land(
        mock_server, pw_browser, width, height):
    with _Session(mock_server, pw_browser, width, height) as view:
        before = view.read()
        assert before["card"] == [_HEAD, "loading..."]
        assert before["trend"] == ["Session trend", "loading..."]
        assert (before["cardBusy"], before["trendBusy"]) == ("true", "true")
        view.release_first()
        between = view.read()
        assert between["trendBusy"] is None
        assert between["trend"][0] != "Session trend"
        assert between["card"] == [_HEAD, "loading..."]
        _assert_same_place(between, before)
        view.release()
        after = view.read()
        assert after["cardBusy"] is None
        assert "loading..." not in after["card"] + after["trend"]
        assert any(t.endswith("/100") for t in after["card"])
        _assert_same_place(after, before)


def _graded(grades, hours):
    """The mock session with these grades, oldest first."""
    rows = [{**_SUMMARY["matches"][0], "grade": g} for g in reversed(grades)]
    return {**_SUMMARY, "games": len(rows), "matches": rows,
            "time_played_s": hours * 3600}


@pytest.mark.parametrize(("width", "height"), _SIZES)
@pytest.mark.parametrize(("grades", "hours", "label"), [
    ("AAAA", 1, "Steady"),
    ("CCSS", 1, "Heating up"),
    ("SSDD", 1, "Cooling off"),
    ("SSDD", 12, "Fatigue check"),
])
def test_every_trend_sentence_takes_the_same_room(
        mock_server, pw_browser, width, height, grades, hours, label):
    with _Session(mock_server, pw_browser, width, height,
                  summary=_graded(grades, hours)) as view:
        before = view.read()
        view.release()
        after = view.read()
        assert after["trend"][0] == label
        _assert_same_place(after, before)


def test_a_waiting_card_says_nothing_but_that_it_loads(mock_server, pw_browser):
    with _Session(mock_server, pw_browser) as view:
        said = view.spoken()
        assert said.count("loading...") == 2, said
        for word in ("/100", "UNKNOWN", "Win %", "no data", "Session position",
                     "baseline", "No flags"):
            assert not any(word in name for name in said), (word, said)
        view.release()
        said = view.spoken()
        assert "loading..." not in said
        assert any("baseline" in name for name in said)


@pytest.mark.parametrize("games", [0, 1])
def test_a_session_too_short_for_a_trend_gives_its_room_back(
        mock_server, pw_browser, games):
    summary = {**_SUMMARY, "games": games, "matches": _SUMMARY["matches"][:games]}
    with _Session(mock_server, pw_browser, summary=summary) as view:
        before = view.read()
        view.release()
        after = view.read()
        assert after["place"][1] == "not drawn"
        assert after["place"][0] == pytest.approx(before["place"][0], abs=0.49)
        assert after["place"][2][1] < before["place"][2][1] - 40


def test_a_first_summary_that_fails_never_loads_for_ever(
        mock_server, pw_browser):
    with _Session(mock_server, pw_browser, status=(500, 200)) as view:
        view.release()
        after = view.read()
        assert after["place"][1] == "not drawn"
        assert after["trendBusy"] is None


def test_a_later_summary_that_fails_keeps_the_trend(mock_server, pw_browser):
    with _Session(mock_server, pw_browser) as view:
        view.release()
        drawn = view.read()["trend"]
        view._route("**/api/session/summary*", 500, {"ok": False})
        view.page.evaluate("location.hash = '#history'")
        view.page.wait_for_function("document.body.dataset.view === 'history'",
                                    timeout=10_000)
        view.page.evaluate("location.hash = '#session'")
        view.page.wait_for_function("() => window.__held() >= 1",
                                    timeout=10_000)
        assert view.read()["trend"] == drawn
        view.release()
        assert view.read()["trend"] == drawn


def test_a_first_readiness_that_fails_says_so(mock_server, pw_browser):
    with _Session(mock_server, pw_browser, status=(200, 503)) as view:
        view.release()
        after = view.read()
        assert after["card"] == [_HEAD, "Session readiness unavailable."]
        assert after["cardBusy"] is None
