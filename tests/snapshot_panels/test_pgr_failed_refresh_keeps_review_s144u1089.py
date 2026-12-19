"""S144-U-1089: a refresh that fails never takes the review off the page.

The Post Game Review asks again on every visit, at the end of a game and when
the item names land. Three of its requests treated a failed second answer like
"there is nothing":
  - a store that could not be read emptied the whole review ("no match data"),
    while a refused connection kept it (S144-U-944). /api/last-match says so
    with a 503 / 500, or with a 200 that finds nothing and names an error;
  - a failed /api/post-game-rubric turned the grade into "No grade yet";
  - a failed /api/post-game-wpa hid the win probability graph and the phase
    list, so everything under them moved up.

THE FIX: a refused connection, a 5xx or a body that is not JSON is a failed
request, and what the page shows for the SAME game stays. An answer that says
there is nothing (a 404, a 200 that is not ok, a review that finds no game and
names no error) is still obeyed, and another game's panels are never kept.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# Synthetic games: (champion, match id).
_OLD = ("Orianna", "MOCK_1")
_NEW = ("Ahri", "MOCK_2")

# Counts the review's requests. One has ended when the page has read its answer
# (or seen it fail) and every .then on it has run, so nothing waits on a clock.
_COUNT = """
(() => {
  const real = window.fetch.bind(window);
  const parts = ["/api/last-match", "/api/post-game-rubric",
                 "/api/post-game-wpa"];
  window.__pending = 0;
  window.__ended = {};
  window.fetch = (input, init) => {
    const part = parts.find((p) => String(input).includes(p));
    const sent = real(input, init);
    if (!part) return sent;
    window.__pending += 1;
    const end = () => setTimeout(() => {
      window.__pending -= 1;
      window.__ended[part] = true;
    }, 0);
    return sent.then((r) => {
      let read = null;
      const json = r.json.bind(r);
      r.json = () => { read = json(); read.then(end, end); return read; };
      setTimeout(() => { if (!read) end(); }, 0);
      return r;
    }, (err) => { end(); throw err; });
  };
})();
"""

_READ = """() => {
  const card = document.getElementById("pgr-snapshot-card");
  const text = (root, sel) => {
    const el = root && root.querySelector(sel);
    return el ? el.textContent.trim() : null;
  };
  const shown = (id) => {
    const el = document.getElementById(id);
    return !!el && !el.hidden && el.getBoundingClientRect().height > 0;
  };
  return {
    champ: document.getElementById("lm-champion-name").textContent.trim(),
    kda: document.getElementById("lm-kda-text").textContent.trim(),
    empty: document.getElementById("lm-meta").textContent
      .startsWith("no match"),
    dial: text(card, ":scope > .ps-dial .ps-dial-value"),
    grade: text(card, ":scope > .ps-dial .ps-dial-label"),
    message: text(card, ":scope > .ps-empty .ps-empty-msg"),
    graph: shown("pgr-winprob-mount"),
    phases: shown("lm-wpa-wrap"),
    phase_rows: document.querySelectorAll("#lm-wpa-list .lm-wpa-row").length,
    page_height: document.documentElement.scrollHeight,
  };
}"""

# Both per-game routes' answers land on the card, the graph and the list.
_FULL = {"champ": "Orianna", "kda": "12/2/14", "empty": False, "dial": "41",
         "grade": "C", "message": None, "graph": True, "phases": True,
         "phase_rows": 2}


def _review(game, kda="12/2/14"):
    champion, match_id = game
    return {
        "found": True, "history_count": 5,
        "match": {
            "id": 412, "match_id": match_id,
            "timestamp": "2026-11-14 09:00:00", "mode": "SR",
            "champion": champion, "grade": "A", "kda_str": kda,
            "kda_ratio": 13.0, "duration_s": 1600, "kills": 12, "deaths": 2,
            "assists": 14, "cs": 230, "cs_per_min": 8.6, "gold": 15800,
            "gold_per_min": 593, "kp_pct": 72, "label": "", "ds_picks": [],
            "tracked_side": 100, "enriched": None,
        },
        "quick_review": {"right": [], "wrong_team": [], "my_chronic": []},
    }


def _rubric(match_id):
    return {
        "ok": True, "match_id": match_id, "role": "MIDDLE",
        "total_score": 41.0, "percentile_grade": "C",
        "components": {"kda": 2.0, "cs_per_min": 1.0, "obj_participation": 0.5,
                       "vision": 0.4, "dpm": 1.5},
        "weights_used": {"kda": 1.5, "cs_per_min": 1.2,
                         "obj_participation": 0.8, "vision_score": 0.5,
                         "damage_per_min": 1.0},
    }


def _wpa(match_id):
    events = [
        {"type": "CHAMPION_KILL", "subtype": None, "game_time": t,
         "actor_team": team, "prob_before": a, "prob_after": b, "wpa": b - a}
        for t, team, a, b in ((300, 100, 0.5, 0.62), (900, 200, 0.62, 0.4))
    ]
    return {"ok": True, "match_id": match_id, "events": events,
            "top_phases": events, "event_count": 2, "model": "fallback"}


_REFUSED = "refused"
_HTML = "html"
_DEGRADED = "degraded"
# dashboard/builders_last_match.py: no game, and no error unless the store broke.
_NO_GAME = {"found": False, "match": None, "history_count": 0}
_STORE_BROKE = {**_NO_GAME, "error": "internal error - see logs"}
# How each request can fail. The 5xx bodies are the routes' own.
_FAILED = [503, 500, _REFUSED, _HTML]
_REVIEW_ROUTE = "/api/last-match*"
_RUBRIC_ROUTE = "/api/post-game-rubric*"
_WPA_ROUTE = "/api/post-game-wpa*"


class _Page:
    def __init__(self, mock_server, pw_browser):
        mock_server._store["data"] = {}
        self.review = _review(_OLD)
        self.fail: dict[str, object] = {}
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": 1920, "height": 920})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_COUNT)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self._serve(_REVIEW_ROUTE, lambda _id: self.review)
        self._serve(_RUBRIC_ROUTE, _rubric)
        self._serve(_WPA_ROUTE, _wpa)
        self.url = mock_server.url + "/#last-match"

    def _serve(self, pattern, body):
        def handler(route):
            how = self.fail.get(pattern)
            if how is None:
                match_id = route.request.url.rpartition("match_id=")[2]
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(body(match_id)))
            elif how == _DEGRADED:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(_STORE_BROKE))
            elif how == _REFUSED:
                route.abort()
            elif how == _HTML:
                route.fulfill(status=502, content_type="text/html",
                              body="<html><body>Bad Gateway</body></html>")
            else:
                route.fulfill(
                    status=how, content_type="application/json",
                    body=json.dumps({"ok": False, "error": "not available"}))
        self.page.route(f"**{pattern}", handler)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def open(self):
        self.page.goto(self.url, wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function(
            "() => { const el = document.querySelector("
            "'#pgr-snapshot-card > .ps-dial .ps-dial-label');"
            " return !!el && el.textContent.trim() === 'C'"
            " && !document.getElementById('lm-wpa-wrap').hidden"
            " && !document.getElementById('pgr-winprob-mount').hidden; }",
            timeout=10_000)

    def ask(self, *patterns):
        """The page's own refetch, until every named route has been asked and
        every answer has been handled."""
        self.page.evaluate(
            "async () => { const m = await import('/js/panels/last_match.js');"
            " window.__ended = {}; m.fetchAndRenderLastMatch(); }")
        self.page.wait_for_function(
            "(parts) => window.__pending === 0"
            " && parts.every((part) => window.__ended[part])",
            arg=[p.strip("*") for p in patterns], timeout=10_000)

    def read(self):
        return self.page.evaluate(_READ)


def _facts(got):
    return {k: v for k, v in got.items() if k != "page_height"}


@pytest.mark.parametrize(("pattern", "how"), [
    *(pytest.param(route, how, id=f"{name}-{how}")
      for name, route in (("review", _REVIEW_ROUTE), ("grade", _RUBRIC_ROUTE),
                          ("win-probability", _WPA_ROUTE))
      for how in _FAILED),
    pytest.param(_REVIEW_ROUTE, _DEGRADED, id="review-degraded"),
])
def test_a_failed_refresh_keeps_what_the_page_shows(
        mock_server, pw_browser, pattern, how):
    with _Page(mock_server, pw_browser) as p:
        p.open()
        before = p.read()
        assert _facts(before) == _FULL
        p.fail[pattern] = how
        p.ask(pattern)
        assert p.read() == before
        # The next good answer is drawn as ever.
        p.fail.clear()
        p.review = _review(_OLD, kda="13/2/14")
        p.ask(_REVIEW_ROUTE, _RUBRIC_ROUTE, _WPA_ROUTE)
        assert _facts(p.read()) == {**_FULL, "kda": "13/2/14"}


@pytest.mark.parametrize("how", _FAILED)
def test_another_games_grade_and_graph_are_never_kept(
        mock_server, pw_browser, how):
    with _Page(mock_server, pw_browser) as p:
        p.open()
        p.review = _review(_NEW)
        p.fail = {_RUBRIC_ROUTE: how, _WPA_ROUTE: how}
        p.ask(_REVIEW_ROUTE, _RUBRIC_ROUTE, _WPA_ROUTE)
        nothing = {**_FULL, "champ": "Ahri", "dial": None, "grade": None,
                   "message": "No grade yet", "graph": False, "phases": False,
                   "phase_rows": 0}
        assert _facts(p.read()) == nothing
        # Asked again and failed again, there is still nothing to keep.
        p.ask(_REVIEW_ROUTE, _RUBRIC_ROUTE, _WPA_ROUTE)
        assert _facts(p.read()) == nothing


def test_an_answer_of_nothing_is_still_obeyed(mock_server, pw_browser):
    with _Page(mock_server, pw_browser) as p:
        p.open()
        p.fail = {_RUBRIC_ROUTE: 404, _WPA_ROUTE: 404}
        p.ask(_RUBRIC_ROUTE, _WPA_ROUTE)
        assert _facts(p.read()) == {
            **_FULL, "dial": None, "grade": None, "message": "No grade yet",
            "graph": False, "phases": False, "phase_rows": 0}
        p.review = _NO_GAME
        p.ask(_REVIEW_ROUTE)
        got = p.read()
        assert got["champ"] == "-" and got["empty"]


@pytest.mark.parametrize(("how", "why"), [
    (503, "not available"), (_DEGRADED, "internal error - see logs")])
def test_a_first_answer_that_fails_still_says_so(
        mock_server, pw_browser, how, why):
    with _Page(mock_server, pw_browser) as p:
        p.fail[_REVIEW_ROUTE] = how
        p.page.goto(p.url, wait_until="domcontentloaded", timeout=15_000)
        p.page.wait_for_function(
            "(why) => document.getElementById('lm-meta').textContent"
            " === 'no match data - ' + why", arg=why, timeout=10_000)


def test_a_kept_grade_is_drawn_with_the_new_reviews_facts(
        mock_server, pw_browser):
    """The card mixes the grade with the review's own score line, so a kept
    grade is drawn again for the review on the page, never left behind it."""
    with _Page(mock_server, pw_browser) as p:
        p.open()
        minis = "() => document.querySelector('#pgr-snapshot-card').innerText"
        before = p.page.evaluate(minis)
        newer = _review(_OLD)
        newer["match"].update(kills=3, deaths=9, assists=1, kda_ratio=0.4,
                              kp_pct=11, cs=90, cs_per_min=3.4)
        p.review = newer
        p.ask(_REVIEW_ROUTE, _RUBRIC_ROUTE)
        want = p.page.evaluate(minis)
        assert want != before, "the probe review must change the card"
    with _Page(mock_server, pw_browser) as p:
        p.open()
        p.review = newer
        p.fail[_RUBRIC_ROUTE] = 503
        p.ask(_REVIEW_ROUTE, _RUBRIC_ROUTE)
        assert p.page.evaluate(minis) == want
