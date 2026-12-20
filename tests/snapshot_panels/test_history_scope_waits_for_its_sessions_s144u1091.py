"""S144-U-1091: the old scope's sessions never stand under a newly picked scope.

Picking another scope on History (14 Days, Whole Season, ...) moves the tab at
once and then asks /api/history for it. Until that answer came, the view still
showed the scope before: its session count, its sessions and its matches, all
under the new tab.

THE FIX (web/js/main.js _historyFetchAndRender, one block in
web/css/panels/home.css): while the scope in force is not the one on the page,
the cards are marked aria-busy. Their data is hidden but keeps its room, and
each list reads "loading..." until the answer lands, so nothing moves. The ALL
GAMES numbers are the whole store's on every scope, so they stay; filtered,
they count the old scope's matches, so they wait too. Asking again for the
scope on the page marks nothing.

Determinism: the S144-U-1088 init script holds the answers until the test lets
them go, so the waiting state is chosen, never raced.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_late_answer_never_repaints_s144u1088 import _HOLD

_MOCK = (Path(__file__).resolve().parents[2]
         / "web" / "data" / "ui_mock" / "history.json")
_SCOPES = json.loads(_MOCK.read_text(encoding="utf-8"))["scopes"]
_API = "/api/history"
_GRID = "#view-history .history-grid"
_LISTS = ("#history-session-list", "#history-match-list")

# The box of every card, head, list and control on the view.
_BOXES = """() => {
  const round = (n) => Math.round(n * 10) / 10;
  const out = [...document.querySelectorAll(
      "#view-history .history-grid, #view-history .history-grid *")].map((el) => {
    const r = el.getBoundingClientRect();
    return [el.id || el.className || el.tagName,
            ...[r.x, r.y, r.width, r.height].map(round)];
  });
  out.push(["page", document.documentElement.scrollWidth]);
  return out;
}"""


def _dates(scope):
    return [s["date"] for s in _SCOPES[scope]["sessions"]]


class _History:
    def __init__(self, mock_server, pw_browser, width=1920, height=920):
        mock_server._store["data"] = {}
        self.status = 200
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/history?*", self._answer)
        self.page.goto(mock_server.url + "/#history",
                       wait_until="domcontentloaded", timeout=15_000)
        self.wait_drawn("14d")
        self.page.click("#history-session-list .history-session-row")

    def _answer(self, route):
        scope = route.request.url.rpartition("scope=")[2]
        body = _SCOPES[scope] if self.status == 200 else {"ok": False}
        route.fulfill(status=self.status, content_type="application/json",
                      body=json.dumps(body))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def rows(self):
        return self.page.eval_on_selector_all(
            "#history-session-list .history-session-row",
            "(rows) => rows.map((r) => r.dataset.sessionDate)")

    def wait_drawn(self, scope):
        self.page.wait_for_function(
            "(want) => JSON.stringify([...document.querySelectorAll("
            "'#history-session-list .history-session-row')]"
            ".map((r) => r.dataset.sessionDate)) === want",
            arg=json.dumps(_dates(scope), separators=(",", ":")),
            timeout=10_000)

    def pick(self, scope):
        """Pick a scope tab, up to its held request."""
        self.page.evaluate("(part) => { window.__hold = [part]; }", _API)
        held = self.page.evaluate("window.__held()")
        self.page.click(f"#history-scope-tabs .view-tab[data-scope='{scope}']")
        self.page.wait_for_function("(n) => window.__held() >= n",
                                    arg=held + 1, timeout=10_000)

    def release(self, ok=True):
        want = self.page.evaluate("window.__settled + window.__held()")
        self.page.evaluate("(ok) => window.__release(ok)", ok)
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)

    def boxes(self):
        return self.page.evaluate(_BOXES)

    def spoken(self):
        """Every name a screen reader gets, from Chromium's own tree: the
        Playwright snapshot leaves out a shown line of a hidden list."""
        cdp = self.ctx.new_cdp_session(self.page)
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        cdp.detach()
        return [str(n["name"].get("value", "")) for n in nodes
                if not n.get("ignored") and n.get("name")
                and n["role"]["value"] != "InlineTextBox"]

    def stats(self):
        return self.page.locator(".history-card-season").inner_text()

    def busy(self):
        return self.page.get_attribute(_GRID, "aria-busy")


def _assert_waiting(view, old="14d"):
    said, seen = view.spoken(), view.page.inner_text(_GRID)
    for word in (*_dates(old), "MATCHES", "FILTERED \u00b7", " SESSIONS"):
        assert not any(word in name for name in said), (word, said)
        assert word not in seen, (word, seen)
    assert said.count("loading...") == 2, said
    assert view.busy() == "true"


def test_the_fixture_scopes_differ():
    assert _dates("14d") and _dates("season")
    assert _dates("14d") != _dates("season")
    assert _dates("14d") != _dates("prior_season")


@pytest.mark.parametrize(("width", "height"), [
    (1920, 920), (923, 1280), (480, 900), (320, 900)])
def test_a_new_scope_waits_for_its_sessions_and_nothing_moves(
        mock_server, pw_browser, width, height):
    with _History(mock_server, pw_browser, width, height) as view:
        before, stats = view.boxes(), view.stats()
        for word in (*_dates("14d"), "MATCHES", " SESSIONS"):
            assert any(word in name for name in view.spoken()), word
        view.pick("season")
        _assert_waiting(view)
        assert view.boxes() == before
        assert view.stats() == stats
        view.release()
        assert view.busy() is None
        assert view.rows() == _dates("season")
        assert "loading..." not in view.spoken()


def test_loading_is_in_view_when_the_old_list_was_scrolled(
        mock_server, pw_browser):
    with _History(mock_server, pw_browser, 1920, 420) as view:
        view.page.add_style_tag(
            content="#view-history .history-card { max-height: 200px; }")
        top = view.page.evaluate("""() => {
          const body = document.querySelector('.history-card-sessions .history-card-body');
          body.scrollTop = 9999;
          return body.scrollTop;
        }""")
        assert top > 60, "premise: the old list scrolls"
        view.pick("season")
        # A sticky line: its distance from the top of the scroll box is fixed.
        got = view.page.evaluate("""() => {
          const list = document.querySelector('#history-session-list');
          const cs = getComputedStyle(list, '::before');
          return [cs.content, cs.position, cs.top, cs.visibility, cs.height];
        }""")
        assert got == ['"loading..."', "sticky", "0px", "visible", "0px"], got


def test_asking_again_for_the_scope_on_the_page_hides_nothing(
        mock_server, pw_browser):
    with _History(mock_server, pw_browser) as view:
        before = (view.boxes(), view.spoken())
        view.pick("14d")
        assert view.busy() is None
        assert (view.boxes(), view.spoken()) == before


def test_back_to_the_scope_on_the_page_shows_it_at_once(
        mock_server, pw_browser):
    with _History(mock_server, pw_browser) as view:
        before = view.page.inner_text(_GRID)
        view.pick("season")
        _assert_waiting(view)
        view.pick("14d")
        assert view.busy() is None
        assert view.page.inner_text(_GRID) == before
        view.release()
        assert view.busy() is None
        assert view.rows() == _dates("14d")


@pytest.mark.parametrize("how", ["http_error", "refused"])
def test_a_scope_that_does_not_load_stops_waiting(mock_server, pw_browser, how):
    with _History(mock_server, pw_browser) as view:
        view.status = 500 if how == "http_error" else 200
        view.pick("season")
        _assert_waiting(view)
        view.release(ok=how == "http_error")
        assert view.busy() is None
        assert "sessions did not load" in view.page.inner_text(_GRID)
        # The next pick waits too: the failure line is not that scope's.
        view.status = 200
        view.pick("prior_season")
        assert view.busy() == "true"
        assert "did not load" not in view.page.inner_text(_GRID)
        view.release()
        assert view.rows() == _dates("prior_season")


def test_filtered_numbers_of_the_old_scope_wait_too(mock_server, pw_browser):
    with _History(mock_server, pw_browser) as view:
        view.page.click("#history-filter-result [data-result='win']")
        before = view.boxes()
        total = view.page.inner_text("#history-season-total").strip()
        assert total.isdigit()
        view.pick("season")
        _assert_waiting(view)
        assert view.boxes() == before
        for cell in ("total", "kda", "fav", "wr"):
            assert not view.page.is_visible(f"#history-season-{cell}"), cell
        # The filter stays in reach while the view waits.
        assert view.page.is_visible("#history-filter-result [data-result='win']")
        view.release()
        wins = sum(m["win"] is True for s in _SCOPES["season"]["sessions"]
                   for m in s["matches"])
        assert view.page.inner_text("#history-season-total").strip() == str(wins)


def test_a_filter_set_while_waiting_shows_nothing_old(mock_server, pw_browser):
    with _History(mock_server, pw_browser) as view:
        view.pick("season")
        view.page.click("#history-filter-result [data-result='loss']")
        _assert_waiting(view)
        assert not view.page.is_visible("#history-season-total")
        view.release()
        assert view.page.is_visible("#history-season-total")
