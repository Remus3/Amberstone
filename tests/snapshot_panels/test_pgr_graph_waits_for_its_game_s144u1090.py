"""S144-U-1090: the old game's graph and phase list never stand under a new game.

The Post Game Review paints a new game at once, then asks /api/post-game-wpa
for its win probability graph and its "phases that mattered" list. Until that
answer came, both still showed the game before: its curve, its kills and its
clock times, under the new champion's name.

THE FIX (web/js/panels/pgr_winprob.js, post_game_phases.js, and one block in
web/css/panels/pgr_winprob.css): when the review asks for another game, a panel
that shows a game is marked aria-busy. Its data is hidden but keeps its room,
and it reads "loading..." until the answer lands, so nothing moves. A repaint
of the same game is not marked.

Determinism: the S144-U-1088 init script holds the answers until the test lets
them go, so the waiting state is chosen, never raced.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_late_answer_never_repaints_s144u1088 import _HOLD

# Synthetic games: (champion, match id, seconds of its two swings).
_OLD = ("Orianna", "MOCK_1", (300, 900))
_NEW = ("Ahri", "MOCK_2", (420, 1260))
_OLD_CLOCKS = ("5:00", "15:00")
_NEW_CLOCKS = ("7:00", "21:00")
_GAMES = {game[1]: game for game in (_OLD, _NEW)}

_WPA = "/api/post-game-wpa"
_PANELS = ("#lm-wpa-wrap", "#pgr-winprob-mount")

# The box of everything on the tab, from the tab's own top (the header above it
# may wrap with the champion's name), rounded to a tenth of a pixel.
_BOXES = """() => {
  const out = {};
  const root = document.getElementById("lm-panel-ai-analysis");
  const top = root.getBoundingClientRect().y;
  const round = (n) => Math.round(n * 10) / 10;
  [root, ...root.children].forEach((el, i) => {
    const r = el.getBoundingClientRect();
    out[`${i} ${el.id || el.className}`] =
      [r.x, r.y - top, r.width, r.height].map(round);
  });
  out.page = [document.documentElement.scrollWidth,
              document.documentElement.scrollHeight];
  return out;
}"""

# Whether the mouse can still reach the old game's hover titles.
_HOVERED = """() => {
  const mount = document.getElementById("pgr-winprob-mount");
  mount.scrollIntoView({ block: "center" });
  return [...mount.querySelectorAll(".pwp-dot, .pwp-flag-hit")].map((el) => {
    const r = el.getBoundingClientRect();
    const at = document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
    return !!at && !!at.closest(".pwp-svg");
  });
}"""


def _review(game):
    champion, match_id, _ = game
    return {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "match_id": match_id,
            "timestamp": "2026-11-14 09:00:00", "mode": "SR",
            "champion": champion, "grade": "A", "kda_str": "12/2/14",
            "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
            "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
            "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
            "tracked_side": 100, "enriched": None,
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }


def _wpa(game):
    _, match_id, (first, second) = game
    events = [
        {"type": "CHAMPION_KILL", "subtype": None, "game_time": t,
         "actor_team": team, "prob_before": a, "prob_after": b, "wpa": b - a}
        for t, team, a, b in ((first, 100, 0.5, 0.62), (second, 200, 0.62, 0.4))
    ]
    return {"ok": True, "match_id": match_id, "events": events,
            "top_phases": events, "event_count": 2, "model": "fallback",
            "you_flagged": [{"game_time_s": (first + second) // 2}]}


class _Page:
    def __init__(self, mock_server, pw_browser, width=1920, height=920):
        mock_server._store["data"] = {}
        self.game = _OLD
        self.status = 200
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/last-match*", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(_review(self.game))))
        # The grade is not this guard's subject: every game has none.
        self.page.route("**/api/post-game-rubric*", lambda route: route.fulfill(
            status=404, content_type="application/json", body='{"ok": false}'))
        self.page.route(f"**{_WPA}*", self._answer)
        self.page.goto(mock_server.url + "/#last-match",
                       wait_until="domcontentloaded", timeout=15_000)
        self.wait_drawn(_OLD_CLOCKS)

    def _answer(self, route):
        game = _GAMES[route.request.url.rpartition("match_id=")[2]]
        body = _wpa(game) if self.status == 200 else {"ok": False}
        route.fulfill(status=self.status, content_type="application/json",
                      body=json.dumps(body))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def wait_drawn(self, clocks):
        """Both panels hold this game's data."""
        self.page.wait_for_function(
            "(clocks) => ['lm-wpa-list', 'pgr-winprob-mount'].every((id) =>"
            " clocks.every((c) =>"
            " document.getElementById(id).textContent.includes(c)))",
            arg=list(clocks), timeout=10_000)

    def ask(self, game):
        """The page's own refetch, up to both panels' held requests."""
        self.page.evaluate("(part) => { window.__hold = [part]; }", _WPA)
        held = self.page.evaluate("window.__held()")
        self.game = game
        self.page.evaluate(
            "async () => { const m = await import('/js/panels/last_match.js');"
            " m.fetchAndRenderLastMatch(); }")
        self.page.wait_for_function("(n) => window.__held() >= n",
                                    arg=held + 2, timeout=10_000)
        assert self.page.inner_text("#lm-champion-name").strip() == game[0]

    def release(self, ok=True):
        want = self.page.evaluate("window.__settled + window.__held()")
        self.page.evaluate("(ok) => window.__release(ok)", ok)
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)

    def boxes(self):
        return self.page.evaluate(_BOXES)

    def spoken(self, panel):
        """What the panel says: drawn text as a screen reader gets it."""
        return self.page.locator(panel).aria_snapshot()

    def busy(self):
        return [self.page.get_attribute(sel, "aria-busy") for sel in _PANELS]


def _assert_waiting(p):
    for panel, title in zip(_PANELS, ("Phases that mattered",
                                      "WIN PROBABILITY"), strict=True):
        said = p.spoken(panel)
        seen = p.page.inner_text(panel)
        for old in (*_OLD_CLOCKS, "Kill", "50%", "62%", "event", "flagged"):
            assert old not in said, (panel, old, said)
            assert old not in seen, (panel, old, seen)
        assert title in said and "loading..." in said
    assert p.busy() == ["true", "true"]


@pytest.mark.parametrize(("width", "height"), [
    (1920, 920), (923, 1280), (480, 900), (320, 900)])
def test_a_new_game_waits_for_its_own_graph_and_nothing_moves(
        mock_server, pw_browser, width, height):
    with _Page(mock_server, pw_browser, width, height) as p:
        before = p.boxes()
        p.ask(_NEW)
        _assert_waiting(p)
        assert p.boxes() == before
        hovered = p.page.evaluate(_HOVERED)
        assert hovered and not any(hovered)
        p.release()
        p.wait_drawn(_NEW_CLOCKS)
        assert p.busy() == [None, None]
        assert p.boxes() == before
        for panel in _PANELS:
            said = p.spoken(panel)
            assert "loading" not in said
            assert not any(old in said for old in _OLD_CLOCKS)
        assert all(p.page.evaluate(_HOVERED))


def test_a_repaint_of_the_same_game_keeps_its_graph(mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as p:
        before = (p.boxes(), [p.spoken(panel) for panel in _PANELS])
        p.ask(_OLD)
        assert p.busy() == [None, None]
        assert (p.boxes(), [p.spoken(panel) for panel in _PANELS]) == before


@pytest.mark.parametrize("how", ["no_timeline", "failure"])
def test_a_game_with_no_graph_stops_waiting(mock_server, pw_browser, how):
    with _Page(mock_server, pw_browser) as p:
        p.status = 404 if how == "no_timeline" else 200
        p.ask(_NEW)
        _assert_waiting(p)
        p.release(ok=how == "no_timeline")
        assert p.busy() == [None, None]
        assert not any(p.page.is_visible(panel) for panel in _PANELS)


def test_the_wait_lasts_until_the_newest_game_answers(mock_server, pw_browser):
    """Back to the game before while the new one is still on its way."""
    with _Page(mock_server, pw_browser) as p:
        p.ask(_NEW)
        p.ask(_OLD)
        _assert_waiting(p)
        p.release()
        assert p.busy() == [None, None]
        for panel in _PANELS:
            said = p.spoken(panel)
            assert "15:00" in said and "21:00" not in said
