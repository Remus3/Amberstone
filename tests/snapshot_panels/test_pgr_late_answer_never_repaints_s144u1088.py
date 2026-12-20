"""S144-U-1088: the Post Game Review shows one game, never two.

The review asks /api/last-match for the newest game, then
/api/post-game-rubric for that game's grade. Neither request knew whether a
newer one had been sent, and at the end of a game the page asks twice, ten
seconds apart. So:
  - a slow grade for the game before painted over the new game's grade, and a
    slow failure blanked it;
  - until the new grade came, the card kept the old game's grade, tags and bars
    under the new game's champion and score line;
  - a slow /api/last-match answer put the game before back on the page.

THE FIX (web/js/panels/last_match.js): each request carries a generation and
an answer older than the one on the page never paints, and the card reads "loading..." while it waits for
the grade of a game it does not show yet. A repaint of the same game keeps its
grade on screen.

Determinism: an init script holds the requests a test names until the test
lets them go, so the order of the answers is chosen, never raced.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Synthetic games: (champion, match id, total score, grade).
_OLD = ("Orianna", "MOCK_1", 41.0, "C")
_NEW = ("Ahri", "MOCK_2", 83.0, "S")

_HOLD = """
(() => {
  const real = window.fetch.bind(window);
  const waiting = [];
  window.__hold = [];
  window.__settled = 0;
  window.__held = () => waiting.length;
  window.__release = (ok) => { while (waiting.length) waiting.shift()(ok); };
  window.fetch = (input, init) => {
    const url = String((input && input.url) || input);
    if (!window.__hold.some((part) => url.includes(part))) return real(input, init);
    // The answer is the one the server gave when the request was sent.
    const sent = real(input, init);
    sent.catch(() => {});
    return new Promise((go) => waiting.push(go)).then((ok) => {
      const p = ok ? sent : Promise.reject(new TypeError("Failed to fetch"));
      // Counted once the body is read and every .then on it has run.
      const done = () => setTimeout(() => { window.__settled += 1; }, 0);
      p.then((r) => r.clone().text()).then(done, done);
      return p;
    });
  };
})();
"""

_READ = """() => {
  const card = document.getElementById("pgr-snapshot-card");
  const text = (sel) => {
    const el = card.querySelector(sel);
    return el ? el.textContent.trim() : null;
  };
  return {
    champ: document.getElementById("lm-champion-name").textContent.trim(),
    dial: text(":scope > .ps-dial .ps-dial-value"),
    grade: text(":scope > .ps-dial .ps-dial-label"),
    message: text(":scope > .ps-empty .ps-empty-msg"),
    height: card.getBoundingClientRect().height,
  };
}"""


def _review(game):
    champion, match_id, _, _ = game
    return {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "match_id": match_id,
            "timestamp": "2026-11-14 09:00:00", "mode": "SR",
            "champion": champion, "grade": "A", "kda_str": "12/2/14",
            "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
            "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
            "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
            "enriched": None,
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }


def _rubric(game):
    _, match_id, total, grade = game
    return {
        "ok": True, "match_id": match_id, "role": "MIDDLE",
        "total_score": total, "percentile_grade": grade,
        "components": {"kda": 2.0, "cs_per_min": 1.0, "obj_participation": 0.5,
                       "vision": 0.4, "dpm": 1.5},
        "weights_used": {"kda": 1.5, "cs_per_min": 1.2,
                         "obj_participation": 0.8, "vision_score": 0.5,
                         "damage_per_min": 1.0},
    }


class _Page:
    def __init__(self, mock_server, pw_browser, width=1920, height=920):
        mock_server._store["data"] = {}
        self.answer = _review(_OLD)
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/last-match*", lambda route: route.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(self.answer)))
        self.page.route("**/api/post-game-rubric*", self._grade)
        self.url = mock_server.url + "/#last-match"

    def _grade(self, route):
        game = _OLD if route.request.url.endswith(_OLD[1]) else _NEW
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_rubric(game)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def open(self, *hold):
        self.page.add_init_script(f"window.__hold = {json.dumps(hold)};")
        self.page.goto(self.url, wait_until="domcontentloaded", timeout=15_000)

    def hold(self, *parts):
        self.page.evaluate("(parts) => { window.__hold = parts; }", list(parts))

    def wait_held(self, n=1):
        self.page.wait_for_function("(n) => window.__held() >= n", arg=n,
                                    timeout=10_000)

    def release(self, ok=True):
        n = self.page.evaluate("window.__held()")
        before = self.page.evaluate("window.__settled")
        self.page.evaluate("(ok) => window.__release(ok)", ok)
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=before + n, timeout=10_000)

    def ask(self, answer):
        """The page's own refetch, with this answer for the newest game."""
        self.answer = answer
        self.page.evaluate(
            "async () => { const m = await import('/js/panels/last_match.js');"
            " m.fetchAndRenderLastMatch(); }")

    def wait_champ(self, name):
        self.page.wait_for_function(
            "(n) => document.getElementById('lm-champion-name').textContent"
            ".trim() === n", arg=name, timeout=10_000)

    def wait_grade(self, grade):
        self.page.wait_for_function(
            "(g) => { const el = document.querySelector("
            "'#pgr-snapshot-card > .ps-dial .ps-dial-label');"
            " return !!el && el.textContent.trim() === g; }",
            arg=grade, timeout=10_000)

    def read(self):
        return self.page.evaluate(_READ)


def _shown(got):
    return (got["champ"], got["dial"], got["grade"], got["message"])


_NEW_SHOWN = ("Ahri", "83", "S", None)


@pytest.mark.parametrize("ok", [True, False], ids=["answer", "failure"])
def test_a_late_grade_never_paints_over_the_newer_game(
        mock_server, pw_browser, ok):
    with _Page(mock_server, pw_browser) as p:
        p.open("/api/post-game-rubric")
        p.wait_held()
        p.hold()
        p.ask(_review(_NEW))
        p.wait_grade("S")
        p.release(ok)
        assert _shown(p.read()) == _NEW_SHOWN


@pytest.mark.parametrize(("width", "height"), [(1920, 920), (480, 900)])
def test_the_card_never_shows_the_last_games_grade_under_a_new_game(
        mock_server, pw_browser, width, height):
    with _Page(mock_server, pw_browser, width, height) as p:
        p.open()
        p.wait_grade("C")
        graded = p.read()["height"]
        p.hold("/api/post-game-rubric")
        p.ask(_review(_NEW))
        p.wait_champ("Ahri")
        p.wait_held()
        got = p.read()
        assert _shown(got) == ("Ahri", None, None, "loading...")
        assert got["height"] == pytest.approx(graded, abs=0.5)
        p.release()
        p.wait_grade("S")
        assert _shown(p.read()) == _NEW_SHOWN


def test_a_repaint_of_the_same_game_keeps_its_grade(mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as p:
        p.open()
        p.wait_grade("C")
        p.hold("/api/post-game-rubric")
        p.page.evaluate(
            "document.dispatchEvent(new CustomEvent('rc:items-ready'))")
        p.wait_held()
        assert _shown(p.read()) == ("Orianna", "41", "C", None)
        p.release()
        assert _shown(p.read()) == ("Orianna", "41", "C", None)


@pytest.mark.parametrize("ok", [True, False], ids=["answer", "failure"])
def test_a_late_review_never_brings_the_old_game_back(
        mock_server, pw_browser, ok):
    with _Page(mock_server, pw_browser) as p:
        p.open("/api/last-match")
        p.wait_held()
        p.hold()
        p.ask(_review(_NEW))
        p.wait_grade("S")
        p.release(ok)
        assert _shown(p.read()) == _NEW_SHOWN


def test_an_older_review_still_paints_when_the_newer_request_fails(
        mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as p:
        p.open("/api/last-match")
        p.wait_held()
        p.hold()
        p.page.route("**/api/last-match*", lambda route: route.abort())
        p.ask(None)
        p.page.wait_for_function(
            "document.getElementById('lm-meta').textContent"
            " === 'no match data - fetch failed'", timeout=10_000)
        p.release()
        p.wait_grade("C")
        assert _shown(p.read()) == ("Orianna", "41", "C", None)


@pytest.mark.parametrize("then", ["no_game", "no_id"])
def test_a_late_grade_never_paints_where_no_grade_belongs(
        mock_server, pw_browser, then):
    newer = {"found": False, "match": None, "history_count": 0}
    if then == "no_id":
        newer = _review(_NEW)
        del newer["match"]["match_id"]
    with _Page(mock_server, pw_browser) as p:
        p.open("/api/post-game-rubric")
        p.wait_champ("Orianna")
        p.wait_held()
        p.ask(newer)
        p.wait_champ("-" if then == "no_game" else "Ahri")
        before = _shown(p.read())
        assert before[1:3] == (None, None)
        p.release()
        assert _shown(p.read()) == before
