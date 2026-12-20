"""S144-U-1032: a link into History opens a scope that holds its match.

tests/snapshot_panels/test_history_link_finds_its_scope_s144u1032.py

A Home card, the Tonight's Pick name and the Post Game Review name all open
History on a match or a champion. History opened on its current scope (14 Days
at first) whatever the link named, so a match older than that opened the latest
session instead, or nothing at all when the scope was empty.

Now the link tries the scope in force, then 14 Days, Whole Season, Prior
Season and Whole DB, and opens the first one that holds what it names. When
none does, the card says so and nothing is picked.

Every row below is cut from the ui_mock History fixture (synthetic).
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR

_SCOPES = ("14d", "season", "prior_season", "all")
_TS_KEY = "rc-history-focus-ts"
_CHAMP_KEY = "rc-history-focus-champion"
_OLD = "2025-06-01 20:00:00"

_STATE = """() => {
  const all = (s) => Array.from(document.querySelectorAll(s));
  const on = (s) => all(s).filter((e) => e.getAttribute('aria-pressed') === 'true');
  return {
    tabs: on('#history-scope-tabs .view-tab').map((b) => b.dataset.scope),
    active: all('#history-scope-tabs .view-tab.active').map((b) => b.dataset.scope),
    picked: on('#history-session-list .history-session-row').map((r) => r.dataset.sessionDate),
    stamps: all('#history-match-list .history-match-row').map((r) => r.dataset.matchTs),
    list: document.getElementById('history-match-list').textContent.trim(),
    head: document.getElementById('history-detail-head').textContent,
    count: document.getElementById('history-filter-count').textContent,
    sessions: document.getElementById('history-session-list').textContent.trim(),
    keys: ['rc-history-focus-ts', 'rc-history-focus-champion'].filter((k) => sessionStorage.getItem(k)),
  };
}"""


def _scopes():
    """The fixture's scopes, plus one session older than Prior Season in Whole DB."""
    body = json.loads((WEB_DIR / "data" / "ui_mock" / "history.json").read_text(encoding="utf-8"))
    scopes = copy.deepcopy(body["scopes"])
    old = copy.deepcopy(scopes["prior_season"]["sessions"][0])
    old["matches"] = old["matches"][:1]
    old["matches"][0].update(timestamp=_OLD, champion="Miss Fortune")
    old.update(started_at=_OLD, last_at=_OLD, date=_OLD[:10], games=1)
    scopes["all"]["sessions"].append(old)
    return scopes


def _newest(scopes, scope):
    """Return a match of `scope` that no scope tried before it holds."""
    before = _SCOPES[: _SCOPES.index(scope)]
    seen = {m["timestamp"] for k in before for s in scopes[k]["sessions"] for m in s["matches"]}
    for session in scopes[scope]["sessions"]:
        for match in session["matches"]:
            if match["timestamp"] not in seen:
                return session, match
    raise AssertionError(f"premise: {scope} holds a match of its own")


class _History:
    """The page over a `scopes` dict, with every History request recorded."""

    def __init__(self, pw_browser, mock_server, scopes):
        mock_server._store["data"] = {}
        self.scopes = scopes
        self.asked: list[str] = []
        self.fail: set[str] = set()
        self.held: list = []
        self.hold: set[str] = set()
        self.url = mock_server.url
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        self.ctx.set_default_timeout(10_000)
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.errors: list[str] = []
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/history?*", self._answer)

    def _answer(self, route):
        scope = route.request.url.rsplit("scope=", 1)[1]
        self.asked.append(scope)
        if scope in self.hold:
            self.held.append(route)
        elif scope in self.fail:
            route.fulfill(status=500, body="{}")
        else:
            route.fulfill(status=200, content_type="application/json", body=json.dumps(self.scopes[scope]))

    def open(self, key=None, value=None):
        """Load the page on History, with a link pending when `key` is given."""
        if key:
            self.page.add_init_script(
                "if (!sessionStorage.getItem('seeded')) { sessionStorage.setItem('seeded', '1');"
                f" sessionStorage.setItem({json.dumps(key)}, {json.dumps(value)}); }}"
            )
        self.page.goto(f"{self.url}/#history", wait_until="domcontentloaded")

    def link(self, key, value):
        """Leave History, store the link, and come back, as a click elsewhere does."""
        self.page.evaluate(
            "([k, v]) => { location.hash = '#home'; sessionStorage.setItem(k, v); }", [key, value]
        )
        self.page.wait_for_function("document.body.dataset.view === 'home'")
        self.page.evaluate("location.hash = '#history'")

    def wait(self, text, selector="#history-match-list"):
        self.page.wait_for_function(
            "([s, t]) => document.querySelector(s).textContent.includes(t)", arg=[selector, text]
        )

    def wait_row(self, stamp):
        self.page.wait_for_selector(f"#history-match-list [data-match-ts='{stamp}']")

    def state(self):
        return self.page.evaluate(_STATE)

    def close(self):
        self.ctx.close()
        assert not self.errors, self.errors[:3]


@pytest.fixture
def history(pw_browser, mock_server):
    opened = []

    def _open(scopes):
        opened.append(_History(pw_browser, mock_server, scopes))
        return opened[-1]

    yield _open
    for view in opened:
        view.close()


@pytest.mark.parametrize("scope", _SCOPES)
def test_a_match_opens_the_first_scope_that_holds_it(scope, history):
    scopes = _scopes()
    session, match = _newest(scopes, scope)
    view = history(scopes)
    view.open(_TS_KEY, match["timestamp"])
    view.wait_row(match["timestamp"])
    got = view.state()
    assert got["tabs"] == got["active"] == [scope]
    assert got["picked"] == [session["date"]]
    assert got["stamps"] == [m["timestamp"] for m in session["matches"]]
    assert got["keys"] == []
    assert view.asked == list(_SCOPES[: _SCOPES.index(scope) + 1])
    view.page.wait_for_function("(ts) => document.activeElement.dataset.matchTs === ts", arg=match["timestamp"])


def test_an_empty_14_day_scope_still_opens_the_match(history):
    """The store as measured: nothing in 14 or 90 days, the newest game before that."""
    scopes = _scopes()
    scopes["14d"]["sessions"] = scopes["season"]["sessions"] = []
    match = scopes["prior_season"]["sessions"][0]["matches"][0]
    view = history(scopes)
    view.open(_TS_KEY, match["timestamp"])
    view.wait_row(match["timestamp"])
    assert view.state()["tabs"] == ["prior_season"]


def test_a_match_in_no_scope_says_so_and_picks_nothing(history):
    """Not the latest session, and not another session of the same day."""
    scopes = _scopes()
    day = scopes["14d"]["sessions"][0]["date"]
    view = history(scopes)
    view.open(_TS_KEY, f"{day} 03:33:33")
    view.wait("that match is not in History")
    got = view.state()
    assert got["tabs"] == ["14d"]
    assert got["picked"] == got["stamps"] == got["keys"] == []
    assert got["head"] == "MATCHES"
    assert view.asked == list(_SCOPES)


def test_the_note_clears_the_filter_readout(history):
    view = history(_scopes())
    view.open()
    view.page.wait_for_selector("#history-session-list .history-session-row")
    view.page.click("#history-filter-result .history-filter-rbtn[data-result='win']")
    assert view.state()["count"]
    view.link(_TS_KEY, "2020-01-01 00:00:00")
    view.wait("that match is not in History")
    assert not view.state()["count"]


@pytest.mark.parametrize("name", ["Miss Fortune", "MissFortune", "miss fortune"])
def test_a_champion_link_finds_its_scope_however_the_name_is_spelled(name, history):
    """The Post Game Review can hold the joined name, the store the spaced one."""
    scopes = _scopes()
    for scope in _SCOPES:
        for session in scopes[scope]["sessions"]:
            for match in session["matches"]:
                if match["timestamp"] != _OLD:
                    match["champion"] = "Jinx"
    view = history(scopes)
    view.open(_CHAMP_KEY, name)
    view.wait_row(_OLD)
    got = view.state()
    assert got["tabs"] == ["all"]
    assert got["picked"] == [_OLD[:10]]
    view.page.wait_for_selector(f"#history-match-list .is-focused[data-match-ts='{_OLD}']")


def test_a_champion_in_no_scope_says_so(history):
    view = history(_scopes())
    view.open(_CHAMP_KEY, "Teemo")
    view.wait("no Teemo match in History")
    got = view.state()
    assert got["picked"] == got["stamps"] == got["keys"] == []


def test_the_scope_in_force_is_kept_when_it_holds_the_match(history):
    scopes = _scopes()
    stamp = scopes["14d"]["sessions"][0]["matches"][0]["timestamp"]
    view = history(scopes)
    view.open()
    view.page.click("#history-scope-tabs .view-tab[data-scope='all']")
    view.wait(_OLD[:10], "#history-session-list")
    view.asked.clear()
    view.link(_TS_KEY, stamp)
    view.wait_row(stamp)
    assert view.state()["tabs"] == ["all"]
    assert view.asked == ["all"]


def test_a_scope_that_does_not_load_keeps_the_link_for_the_next_visit(history):
    scopes = _scopes()
    _, match = _newest(scopes, "prior_season")
    view = history(scopes)
    view.fail.add("season")
    view.open(_TS_KEY, match["timestamp"])
    view.wait("sessions did not load", "#history-session-list")
    got = view.state()
    assert got["tabs"] == ["14d"]
    assert got["keys"] == [_TS_KEY]
    view.fail.clear()
    view.page.evaluate("location.hash = '#home'")
    view.page.wait_for_function("document.body.dataset.view === 'home'")
    view.page.evaluate("location.hash = '#history'")
    view.wait_row(match["timestamp"])
    assert view.state()["tabs"] == ["prior_season"]


def test_a_scope_picked_while_the_link_is_looking_wins(history):
    scopes = _scopes()
    _, match = _newest(scopes, "prior_season")
    view = history(scopes)
    view.hold.add("season")
    # Listen before opening: the page may ask for the season before open() is back.
    with view.page.expect_request("**/api/history?scope=season"):
        view.open(_TS_KEY, match["timestamp"])
    view.page.click("#history-scope-tabs .view-tab[data-scope='all']")
    view.wait(_OLD[:10], "#history-session-list")
    for route in view.held:
        route.fulfill(status=200, content_type="application/json", body=json.dumps(scopes["season"]))
    view.page.evaluate("() => new Promise((r) => setTimeout(r, 200))")
    got = view.state()
    assert got["tabs"] == ["all"]
    assert got["picked"] == got["stamps"] == got["keys"] == []


def test_a_click_on_a_home_card_lands_on_its_match(history):
    """End to end from Home, with the newest games older than the current season."""
    scopes = _scopes()
    scopes["14d"]["sessions"] = scopes["season"]["sessions"] = []
    prior = scopes["prior_season"]["sessions"]
    matches = prior[0]["matches"]
    # Home's three recent cards are the newest three games. Since S144-R-236
    # the newest prior-season session holds two of them, so the third card is
    # the next session's newest game.
    home = json.loads((WEB_DIR / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
    newest = [m for s in prior for m in s["matches"]][:len(home["recent"])]
    assert len(matches) >= 2, matches
    for card, match in zip(home["recent"], newest, strict=True):
        card.update(timestamp=match["timestamp"], champion=match["champion"])
    view = history(scopes)
    view.page.route(
        "**/api/home/summary*",
        lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(home)),
    )
    view.page.goto(f"{view.url}/#home", wait_until="domcontentloaded")
    want = matches[1]["timestamp"]
    view.page.locator(f"#home-recent-list [role='button'][data-match-ts='{want}']").click()
    view.page.wait_for_function("(ts) => document.activeElement.dataset.matchTs === ts", arg=want)
    got = view.state()
    assert got["tabs"] == ["prior_season"]
    assert got["stamps"] == [m["timestamp"] for m in matches]
