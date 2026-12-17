"""
tests/snapshot_panels/test_replay_events_unavailable_s144u947.py
S144-U-947 (s144 uiux): when the Replay Timeline's events request fails,
the ribbon says the events are unavailable, never "No timeline events for
this match.", and a request that never answers stops saying "Loading
timeline events..." once it times out.

THE DEFECT. MEASURED headless on the prior tree (live /api path, Replay
view, 1920x920, the ui_mock replay fixture's MOCK_NORMAL_DRAFT_WIN pick,
15 events): web/js/panels/replay_events.js loadReplayEvents read every
events reply through r.json() and treated anything but {ok: true} as "this
match has no events". So
  - a 503 (dashboard/routes_replay_events.py: rewind_history.db missing, or
    "rewind history unavailable - retry shortly"), a 500 ("internal error -
    see logs"), a refused request and a non-JSON body each painted
    "No timeline events for this match." with a count of 0, a false empty
    for a match whose timeline is stored;
  - a request that never answered had no timeout, so the ribbon held
    "Loading timeline events..." with the list aria-busy for good.

THE FIX. The events request is aborted after EVENTS_TIMEOUT_MS (15 s, the
guarded_fetch.js GUARDED_TIMEOUT_MS figure). A failed answer (non-2xx other
than 404, a refused or aborted request, a body that is not an object with
ok:true and an events array) paints NOTE_UNAVAILABLE "Timeline events
unavailable right now." with the count "-" (no data, never 0) and no
aria-busy. A 404 is the route's "match_id not found" - the store holds no
timeline for the match - so it keeps the plain note, like an ok:true reply
with no events.

WHAT IS MEASURED (headless Chromium, the painted ribbon):
  - 503 / 500 / refused / non-JSON / ok:true with a non-array events field:
    the unavailable note, count "-", 0 rows, section shown, no aria-busy;
  - hung: the loading note until the page clock passes 15 s, then the
    unavailable note;
  - controls: a 404 and an ok:true empty reply keep the plain note and a
    count of 0, and a good reply lists the fixture's 15 rows;
  - recovery: after a failure, an items filter toggle whose reply is good
    lists the rows again.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
         / "replay.json")
_ROWS = "#replay-match-list .replay-match-row"
_A = "MOCK_NORMAL_DRAFT_WIN"
_PLAIN = "No timeline events for this match."
_UNAVAILABLE = "Timeline events unavailable right now."
_LOADING_NOTE = "Loading timeline events..."

_LOADED = (
    "(id) => {"
    " const m = document.getElementById('replay-meta').textContent;"
    " return m.startsWith(id + ' - ') && / - patch /.test(m); }"
)
_NOTE_IS = (
    "(t) => { const e = document.getElementById('replay-events-empty');"
    " return !e.hidden && e.textContent.trim() === t; }"
)
_NOT_LOADING = (
    "(t) => { const c = document.getElementById('replay-events-count');"
    " const e = document.getElementById('replay-events-empty');"
    " return !(e.textContent.trim() === t && c.textContent === '-'); }"
)
_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_READ = """() => {
  const empty = document.getElementById('replay-events-empty');
  const section = document.getElementById('replay-events-section');
  const list = document.getElementById('replay-events-list');
  return {
    rows: list.querySelectorAll('.replay-events-row').length,
    count: document.getElementById('replay-events-count').textContent,
    sectionHidden: section.hidden,
    busy: list.getAttribute('aria-busy'),
    emptyShown: !empty.hidden && getComputedStyle(empty).display !== 'none',
    emptyText: empty.textContent.trim(),
  };
}"""


def _fixture():
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    return doc, {m["match_id"]: m for m in doc["matches"]}


def _json(route, obj, status=200):
    route.fulfill(status=status, content_type="application/json",
                  body=json.dumps(obj))


# Each answer takes (route, events) and replies for the FIRST events
# request (no include= filter); "hang" never replies.
_FAILED = {
    "http-503": lambda r, ev: _json(r, {
        "ok": False, "error": "rewind history unavailable - retry shortly"},
        503),
    "http-500": lambda r, ev: _json(
        r, {"ok": False, "error": "internal error - see logs"}, 500),
    "refused": lambda r, ev: r.abort("connectionrefused"),
    "not-json": lambda r, ev: r.fulfill(
        status=200, content_type="text/html", body="<html>busy</html>"),
    "events-not-list": lambda r, ev: _json(
        r, {"ok": True, "events": "x", "you_flagged": []}),
}
# Anchor: an empty case table would make the parametrized test vacuous.
assert len(_FAILED) >= 5


def _open(pw_browser, url, answer, clock=False):
    doc, by_id = _fixture()
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if clock:
        page.clock.install()
    seen = {"events": 0, "include": 0}

    def on_match(route):
        mid = route.request.url.rsplit("/", 1)[-1].split("?")[0]
        _json(route, by_id.get(mid))

    def on_events(route):
        u = route.request.url
        mid = u.split("match_id=", 1)[1].split("&")[0]
        events = (by_id.get(mid) or {}).get("events", [])
        if "include=" in u:
            seen["include"] += 1
            _json(route, {"ok": True, "events": events, "you_flagged": []})
            return
        seen["events"] += 1
        if answer == "hang":
            return
        answer(route, events)

    page.route("**/api/replay/matches*",
               lambda r: _json(r, {"matches": doc["matches"]}))
    page.route("**/api/replay/match/*", on_match)
    page.route("**/api/replay/events*", on_events)
    page.route("**/api/recordings/*", lambda r: _json(r, {"has_video": False}))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.add_init_script(
        "try { localStorage.removeItem('rc-replay-events-include'); }"
        " catch (_) {}")
    page.goto(url + "/#replay", wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_selector(_ROWS, timeout=10_000)
    page.locator(f'{_ROWS}[data-match-id="{_A}"]').click()
    page.wait_for_function(_LOADED, arg=_A, timeout=10_000)
    return ctx, page, errors, by_id, seen


def _settled(page) -> dict:
    page.wait_for_function(_NOT_LOADING, arg=_LOADING_NOTE, timeout=10_000)
    page.evaluate(_SETTLE)
    return page.evaluate(_READ)


def _assert_unavailable(state: dict) -> None:
    assert state["emptyShown"], state
    assert state["emptyText"] == _UNAVAILABLE, state
    assert state["count"] == "-", state
    assert state["rows"] == 0, state
    assert not state["sectionHidden"], state
    assert state["busy"] is None, state


@pytest.mark.parametrize("case", sorted(_FAILED))
def test_a_failed_events_reply_says_unavailable(mock_server, pw_browser,
                                                case):
    mock_server._store["data"] = {}
    ctx, page, errors, _by_id, seen = _open(pw_browser, mock_server.url,
                                            _FAILED[case])
    try:
        state = _settled(page)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert seen["events"] >= 1, "the events request never arrived"
    _assert_unavailable(state)


def test_a_hung_events_request_times_out_to_unavailable(mock_server,
                                                        pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, _by_id, seen = _open(pw_browser, mock_server.url,
                                            "hang", clock=True)
    try:
        page.wait_for_function(_NOTE_IS, arg=_LOADING_NOTE, timeout=10_000)
        page.clock.run_for(5_000)
        page.evaluate(_SETTLE)
        early = page.evaluate(_READ)
        page.clock.run_for(10_500)
        page.wait_for_function(_NOTE_IS, arg=_UNAVAILABLE, timeout=10_000)
        page.evaluate(_SETTLE)
        state = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert seen["events"] >= 1, "the events request never arrived"
    # Before the 15 s timeout the request is still pending, not failed.
    assert early["emptyText"] == _LOADING_NOTE, early
    assert early["busy"] == "true", early
    _assert_unavailable(state)


@pytest.mark.parametrize("case", ["http-404", "ok-empty"])
def test_control_no_stored_timeline_keeps_the_plain_note(mock_server,
                                                         pw_browser, case):
    answer = {
        "http-404": lambda r, ev: _json(r, {
            "ok": False, "error": "match_id not found", "match_id": _A}, 404),
        "ok-empty": lambda r, ev: _json(
            r, {"ok": True, "events": [], "you_flagged": []}),
    }[case]
    mock_server._store["data"] = {}
    ctx, page, errors, _by_id, _seen = _open(pw_browser, mock_server.url,
                                             answer)
    try:
        state = _settled(page)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert state["emptyShown"], state
    assert state["emptyText"] == _PLAIN, state
    assert state["count"] == "0", state
    assert state["rows"] == 0, state
    assert state["busy"] is None, state


def test_control_a_good_reply_lists_the_rows(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, by_id, _seen = _open(
        pw_browser, mock_server.url,
        lambda r, ev: _json(r, {"ok": True, "events": ev, "you_flagged": []}))
    try:
        state = _settled(page)
    finally:
        ctx.close()
    n = len(by_id[_A]["events"])
    assert n == 15, n  # premise: the fixture pick carries 15 events
    assert not errors, f"page errors: {errors[:3]}"
    assert state["rows"] == n, state
    assert state["count"] == str(n), state
    assert not state["emptyShown"], state


def test_a_filter_toggle_after_a_failure_lists_the_rows(mock_server,
                                                        pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, by_id, seen = _open(pw_browser, mock_server.url,
                                           _FAILED["http-503"])
    try:
        failed = _settled(page)
        page.locator("#replay-evt-items").check()
        n = len(by_id[_A]["events"])
        page.wait_for_function(
            "(n) => document.getElementById('replay-events-count')"
            ".textContent === String(n)", arg=n, timeout=10_000)
        page.evaluate(_SETTLE)
        state = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    _assert_unavailable(failed)
    assert seen["include"] >= 1, "the toggle did not re-fetch"
    assert state["rows"] == n, state
    assert not state["emptyShown"], state
    assert state["busy"] is None, state
