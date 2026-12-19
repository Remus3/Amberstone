"""S144-U-1101: the AI Analysis tab keeps its place when its answers land.

The phase list and the win probability graph stand above "What went right" and
the two lists beside it, and both were hidden until /api/post-game-wpa
answered, so on every load of a Summoner's Rift game the lists dropped.

THE FIX: until the first answer both are drawn with the room of their full
selves and read "loading..." (web/js/panels/post_game_phases.js waitPhases,
pgr_winprob.js waitWinprob, asked for by last_match.js _showWaiting). A game
with no timeline gives the room back, once.

Determinism: the S144-U-1100 page holds the answers until the test lets them
go one at a time, so every half-loaded state is chosen, never raced.
"""
import json

import pytest

from tests.snapshot_panels.test_pgr_keeps_its_place_s144u1100 import (
    _MOCKS,
    _Review,
)

_WPA = json.loads((_MOCKS / "pgr_winprob.json").read_text(encoding="utf-8"))
_NO_TIMELINE = {"ok": False, "error": "no_timeline", "events": []}
_PANELS = ("#lm-wpa-wrap", "#pgr-winprob-mount")
_LISTS = "#lm-panel-ai-analysis .lm-qr-cols"
_PARTS = [*_PANELS, _LISTS]
_WAITING = {"#lm-wpa-wrap": ("Phases that mattered", "Kill"),
            "#pgr-winprob-mount": ("WIN PROBABILITY", "50%")}
_SIZES = [(1920, 920), (1366, 768), (1200, 800), (923, 1280), (860, 900)]

_READ = """([panels, lists]) => {
  const out = { place: {}, busy: [], wide:
    document.documentElement.scrollWidth - innerWidth };
  for (const sel of [...panels, lists]) {
    const el = document.querySelector(sel);
    const r = el.getBoundingClientRect();
    // The lists are measured by where they start: their rows may grow.
    out.place[sel] = !el.getClientRects().length ? "not drawn"
      : sel === lists ? [r.x, r.y, r.width] : [r.x, r.y, r.width, r.height];
    if (el.getAttribute("aria-busy") === "true") out.busy.push(sel);
  }
  return out;
}"""


class _AiTab(_Review):
    """The AI Analysis tab, with the graph's answer held like the others."""

    def __init__(self, *args, wpa=_WPA, wpa_status=200, **kwargs):
        super().__init__(*args, **kwargs)
        self._route("post-game-wpa", wpa_status, wpa)
        self.page.evaluate("window.__hold.push('/api/post-game-wpa')")

    def read(self):
        return self.page.evaluate(_READ, [list(_PANELS), _LISTS])

    def spoken(self, panel):
        return self.page.locator(panel).aria_snapshot()


def _assert_same_place(now, was):
    for sel in _PARTS:
        assert now["place"][sel] == pytest.approx(was["place"][sel], abs=0.49), (
            sel, now["place"], was["place"])


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_lists_keep_their_place_as_the_graph_lands(
        mock_server, pw_browser, size):
    with _AiTab(mock_server, pw_browser, size) as view:
        before = view.read()
        assert before["busy"] == list(_PANELS)
        assert "not drawn" not in before["place"].values(), before["place"]
        assert before["wide"] <= 0
        for after in view.steps():
            _assert_same_place(after, before)
        assert after["busy"] == []
        for panel, (title, data) in _WAITING.items():
            said = view.spoken(panel)
            assert title in said and data in said, said
            assert "loading" not in said


def test_a_waiting_panel_says_nothing_but_that_it_loads(
        mock_server, pw_browser):
    with _AiTab(mock_server, pw_browser) as view:
        for panel, (title, data) in _WAITING.items():
            said = view.spoken(panel)
            assert title in said and "loading..." in said, said
            for word in (data, "event", "model", "estimator", "#1", "0:00"):
                assert word not in said, (word, said)


@pytest.mark.parametrize(("mode", "wpa", "status"), [
    ("sr", _NO_TIMELINE, 200), ("sr", {"ok": False}, 404),
    ("sr", {"ok": False}, 503), ("aram", _WPA, 200), ("arena", _WPA, 200)])
def test_a_game_with_no_graph_gives_the_room_back_once(
        mock_server, pw_browser, mode, wpa, status):
    with _AiTab(mock_server, pw_browser, mode=mode, wpa=wpa,
                wpa_status=status) as view:
        before = view.read()
        assert before["busy"] == list(_PANELS)
        seen = [before, *view.steps()]
        assert seen[-1]["busy"] == []
        for panel in _PANELS:
            drawn = [s["place"][panel] != "not drawn" for s in seen]
            # Drawn until its answer, gone after it, and never back.
            assert drawn == sorted(drawn, reverse=True) and not drawn[-1], drawn
        tops = [s["place"][_LISTS][1] for s in seen]
        assert tops == sorted(tops, reverse=True), tops
        assert tops[-1] < tops[0] - 200, tops


@pytest.mark.parametrize(("status", "review"), [
    (200, {"found": False}),
    (503, {"found": False, "error": "store busy"}),
])
def test_no_game_never_loads_for_ever(mock_server, pw_browser, status, review):
    with _AiTab(mock_server, pw_browser, review=review, status=status) as view:
        assert view.read()["busy"] == list(_PANELS)
        after = view.finish()
        assert after["busy"] == []
        assert [after["place"][p] for p in _PANELS] == ["not drawn"] * 2


def test_a_later_visit_never_puts_loading_back(mock_server, pw_browser):
    with _AiTab(mock_server, pw_browser) as view:
        view.finish()
        drawn = [view.spoken(p) for p in _PANELS]
        view.page.evaluate("location.hash = '#history'")
        view.page.wait_for_function(
            "document.body.dataset.view === 'history'", timeout=10_000)
        view.page.evaluate("location.hash = '#last-match'")
        view.page.wait_for_function("() => window.__held() >= 1",
                                    timeout=10_000)
        assert view.read()["busy"] == []
        assert [view.spoken(p) for p in _PANELS] == drawn
