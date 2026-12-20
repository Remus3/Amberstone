"""S144-U-1029 / -1030 / -1031: History shows the session that was picked.

tests/snapshot_panels/test_history_shows_the_session_you_picked_s144u1029.py

Three faults in one place, web/js/main.js `_historyFetchAndRender` and
`_historyApplyFilters`:
  - 1029: the picked session was kept by its place in the list, so a scope tab
    or a newer session on top put another day's matches on the card;
  - 1030: a scope with no games offered to "Filter across all 0 matches above"
    under the head SELECT A SESSION;
  - 1031: a Home card opened the session DATED like its match. A session is
    dated by its first game, so a game after midnight opened the latest
    session, and the second session of a day opened the first one listed.

Every row below is cut from the ui_mock History fixture (synthetic).
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR

_ROWS = "#history-session-list .history-session-row"
_MATCHES = "#history-match-list .history-match-row"
_PICKED = f"{_ROWS}[aria-pressed='true']"

_STATE = """() => {
  const all = (s) => Array.from(document.querySelectorAll(s));
  return {
    head: document.getElementById('history-detail-head').textContent,
    list: document.getElementById('history-match-list').textContent.trim(),
    count: document.getElementById('history-filter-count').textContent,
    stamps: all('#history-match-list .history-match-row').map((r) => r.dataset.matchTs),
    picked: all('#history-session-list .history-session-row')
      .map((r, i) => (r.getAttribute('aria-pressed') === 'true' ? i : -1)).filter((i) => i >= 0),
  };
}"""


def _scopes():
    body = json.loads((WEB_DIR / "data" / "ui_mock" / "history.json").read_text(encoding="utf-8"))
    return copy.deepcopy(body["scopes"])


def _stamps(session):
    return [m["timestamp"] for m in session["matches"]]


def _moved(session, start, *later):
    """`session` cut to 1 + len(later) games that start at the given times, newest first."""
    out = copy.deepcopy(session)
    times = [*reversed(later), start]
    out["matches"] = out["matches"][: len(times)]
    assert len(out["matches"]) == len(times), "premise: the session holds enough games"
    for match, stamp in zip(out["matches"], times, strict=True):
        match["timestamp"] = stamp
    out.update(started_at=start, last_at=times[0], date=start[:10], games=len(times))
    return out


class _History:
    """The History view over a `scopes` dict the test may change between fetches."""

    def __init__(self, pw_browser, mock_server, scopes, focus_ts=None):
        mock_server._store["data"] = {}
        self.scopes = scopes
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        self.ctx.set_default_timeout(10_000)
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        if focus_ts:
            self.page.add_init_script(f"sessionStorage.setItem('rc-history-focus-ts', {json.dumps(focus_ts)})")
        self.errors: list[str] = []
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/history?*", self._answer)
        self.page.goto(f"{mock_server.url}/#history", wait_until="domcontentloaded")
        self.wait_sessions("14d")

    def _answer(self, route):
        scope = route.request.url.rsplit("scope=", 1)[1]
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.scopes[scope]))

    def wait_sessions(self, scope):
        """Wait until the SESSIONS list shows `scope`, in its order."""
        want = [s["date"] for s in self.scopes[scope]["sessions"]]
        self.page.wait_for_function(
            """(want) => {
              const ul = document.getElementById('history-session-list');
              const got = Array.from(ul.querySelectorAll('.history-session-row')).map((r) => r.dataset.sessionDate);
              return want.length ? JSON.stringify(got) === JSON.stringify(want)
                                 : ul.textContent.trim() === 'no sessions in scope';
            }""",
            arg=want,
        )

    def scope(self, name):
        self.page.click(f"#history-scope-tabs .view-tab[data-scope='{name}']")
        self.wait_sessions(name)

    def revisit(self):
        for view in ("home", "history"):
            self.page.evaluate("(v) => { location.hash = '#' + v; }", view)
            self.page.wait_for_function("(v) => document.body.dataset.view === v", arg=view)
        self.wait_sessions("14d")

    def pick(self, idx):
        self.page.locator(_ROWS).nth(idx).click()

    def state(self):
        return self.page.evaluate(_STATE)

    def close(self):
        self.ctx.close()
        assert not self.errors, self.errors[:3]


@pytest.fixture
def history(pw_browser, mock_server):
    opened = []

    def _open(scopes, focus_ts=None):
        opened.append(_History(pw_browser, mock_server, scopes, focus_ts))
        return opened[-1]

    yield _open
    for view in opened:
        view.close()


def test_a_scope_without_the_picked_session_drops_the_pick(history):
    view = history(_scopes())
    view.pick(0)
    assert view.state()["picked"] == [0]
    view.scope("prior_season")
    got = view.state()
    assert got["picked"] == []
    assert got["stamps"] == []
    assert got["head"] == "SELECT A SESSION"


def test_a_scope_holding_the_picked_session_keeps_it_at_its_new_place(history):
    scopes = _scopes()
    want = scopes["prior_season"]["sessions"][0]
    at = [s["date"] for s in scopes["all"]["sessions"]].index(want["date"])
    assert at > 0, "premise: the session sits at another place in the wider scope"
    view = history(scopes)
    view.scope("prior_season")
    view.pick(0)
    view.scope("all")
    got = view.state()
    assert got["picked"] == [at]
    assert got["stamps"] == _stamps(want)
    assert want["date"] in got["head"]


def test_a_new_session_on_top_leaves_the_picked_one_on_the_card(history):
    scopes = _scopes()
    sessions = scopes["14d"]["sessions"]
    want = copy.deepcopy(sessions[1])
    view = history(scopes)
    view.pick(1)
    sessions.insert(0, _moved(sessions[0], "2026-05-23 20:00:00"))
    view.revisit()
    got = view.state()
    assert got["picked"] == [2]
    assert got["stamps"] == _stamps(want)


@pytest.mark.parametrize("cut", ["a newer game joins", "the scope edge cuts the first game"])
def test_a_session_whose_ends_move_is_still_the_picked_one(cut, history):
    scopes = _scopes()
    day = scopes["14d"]["sessions"]
    long = _moved(day[0], "2026-05-22 12:00:00", "2026-05-22 12:40:00", "2026-05-22 13:20:00")
    evening = _moved(day[1], "2026-05-22 21:00:00")
    late_start = _moved(day[0], "2026-05-22 12:40:00", "2026-05-22 13:20:00")
    early_end = _moved(day[0], "2026-05-22 12:00:00", "2026-05-22 12:40:00")
    before, after = (early_end, long) if cut == "a newer game joins" else (long, late_start)
    # Two sessions on one day: the date alone names the evening one.
    scopes["14d"]["sessions"] = [evening, before]
    view = history(scopes)
    view.pick(1)
    scopes["14d"]["sessions"] = [evening, after]
    view.revisit()
    view.page.wait_for_function(
        "(n) => document.querySelectorAll('#history-match-list .history-match-row').length === n",
        arg=len(after["matches"]),
    )
    got = view.state()
    assert got["picked"] == [1]
    assert got["stamps"] == _stamps(after)


@pytest.mark.parametrize("filtered", [False, True])
def test_a_scope_with_no_games_says_so(filtered, history):
    scopes = _scopes()
    scopes["prior_season"]["sessions"] = []
    view = history(scopes)
    if filtered:
        view.page.click("#history-filter-result .history-filter-rbtn[data-result='win']")
    view.scope("prior_season")
    got = view.state()
    assert got["list"] == "no matches in scope"
    assert got["head"] == ("FILTERED \u00b7 0 matches" if filtered else "MATCHES")


def test_a_filter_nothing_passes_still_blames_the_filter(history):
    scopes = _scopes()
    for session in scopes["14d"]["sessions"]:
        for match in session["matches"]:
            match.update(win=True, result="win")
    view = history(scopes)
    view.page.click("#history-filter-result .history-filter-rbtn[data-result='loss']")
    assert view.state()["list"] == "no matches match these filters"


@pytest.mark.parametrize("case", ["after midnight", "first session of a two-session day"])
def test_a_home_card_opens_the_session_that_holds_its_match(case, history):
    scopes = _scopes()
    day = scopes["14d"]["sessions"]
    if case == "after midnight":
        want = _moved(day[1], "2026-05-20 23:10:00", "2026-05-21 00:05:00")
        target = "2026-05-21 00:05:00"
    else:
        want = _moved(day[1], "2026-05-22 12:00:00")
        target = "2026-05-22 12:00:00"
    scopes["14d"]["sessions"] = [day[0], want, *day[2:]]
    view = history(scopes, focus_ts=target)
    view.page.wait_for_selector(_MATCHES)
    got = view.state()
    assert got["picked"] == [1]
    assert got["stamps"] == _stamps(want)
    view.page.wait_for_function("(ts) => document.activeElement.dataset.matchTs === ts", arg=target)


def test_focus_returns_to_the_same_row_on_a_two_session_day(history):
    scopes = _scopes()
    day = scopes["14d"]["sessions"]
    scopes["14d"]["sessions"] = [day[0], _moved(day[1], "2026-05-22 12:00:00"), *day[2:]]
    view = history(scopes)
    # The scope on the page, asked for again: another scope's rows are hidden
    # while it waits (S144-U-1091), so only these can hold the focus.
    scopes["14d"]["sessions"] = scopes["14d"]["sessions"][:4]
    view.page.evaluate(
        """(sel) => {
          document.querySelector("#history-scope-tabs .view-tab[data-scope='14d']").click();
          document.querySelectorAll(sel)[1].focus();
        }""",
        _ROWS,
    )
    view.wait_sessions("14d")
    at = view.page.evaluate("(s) => Array.from(document.querySelectorAll(s)).indexOf(document.activeElement)", _ROWS)
    assert at == 1
