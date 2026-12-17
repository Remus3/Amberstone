"""
tests/snapshot_panels/test_replay_events_note_status_s144u962.py
S144-U-962 (s144 uiux; the S144-U-947 FUTURE row): the Replay Timeline
ribbon note is a polite status line, and the ?ui_mock=1 events path says a
failed fixture load is "unavailable" and asks again on the next pick.

THE DEFECTS. MEASURED headless on the prior tree (Replay view, 1920x920):
  1. #replay-events-empty (web/index.html) is a plain <div>. Its text
     changes in place - "Loading timeline events..." while a pick is out,
     then "Timeline events unavailable right now." (S144-U-947) or "No
     timeline events for this match." - but nothing in the accessibility
     tree says it is a live region, so a screen reader hears none of those
     changes (the S144-U-947 FUTURE: "the ribbon note is not a live
     region").
  2. web/js/panels/replay_events.js _replayEventsMockLoad (the ?ui_mock=1
     path) read a failed fixture fetch as "no events": NOTE_PLAIN with a
     count of 0, the false empty S144-U-947 removed from the live path.
     And it cached the failed load for the page's life, so every later
     pick read the same false empty without asking again - the sibling
     miss of S144-U-210, which already stopped web/js/panels/dev.js
     _replayMockLoad caching a failed load.

THE FIX. The note carries role="status" (implicit aria-live polite) and
aria-atomic="true", and the render writes its text in place, so the node a
screen reader watches is the node that changes. The mock path paints
NOTE_UNAVAILABLE (count "-") when the fixture load fails or holds no
matches list, and drops a failed load from its cache, as dev.js does. A
match the fixture does not hold, or holds with no events, keeps the plain
note and a count of 0 (the live 404 rule).

WHAT IS MEASURED (headless Chromium, the painted ribbon and the
accessibility tree):
  - the note is exposed with the status role, and the loading ->
    unavailable change lands in the SAME node (a marker set on it before
    the pick is still on it after), shown in both states;
  - mock: a failed fixture fetch paints the unavailable note, count "-",
    0 rows, no aria-busy;
  - mock: after that failure, a good fixture answer to the next pick lists
    its rows (the failure was not cached);
  - controls: a good fixture lists the 15 MOCK_NORMAL_DRAFT_WIN rows, and
    MOCK_ARAM_NEUTRAL (held, no events) keeps the plain note with a count
    of 0.
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
         / "replay.json")
_ROWS = "#replay-match-list .replay-match-row"
_A = "MOCK_NORMAL_DRAFT_WIN"
_EMPTY_ID = "MOCK_ARAM_NEUTRAL"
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
_ROWS_ARE = (
    "(n) => document.querySelectorAll("
    "'#replay-events-list .replay-events-row').length === n"
)
_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_READ = """() => {
  const empty = document.getElementById('replay-events-empty');
  const list = document.getElementById('replay-events-list');
  return {
    rows: list.querySelectorAll('.replay-events-row').length,
    count: document.getElementById('replay-events-count').textContent,
    busy: list.getAttribute('aria-busy'),
    emptyShown: !empty.hidden && getComputedStyle(empty).display !== 'none',
    emptyText: empty.textContent.trim(),
    marked: empty.__u962 === 1,
  };
}"""


def _fixture():
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    return doc, {m["match_id"]: m for m in doc["matches"]}


def _json(route, obj, status=200):
    route.fulfill(status=status, content_type="application/json",
                  body=json.dumps(obj))


def _ctx(pw_browser):
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(
        "try { localStorage.removeItem('rc-replay-events-include'); }"
        " catch (_) {}")
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/recordings/*", lambda r: _json(r, {"has_video": False}))
    return ctx, page, errors


def _pick(page, match_id):
    page.locator(f'{_ROWS}[data-match-id="{match_id}"]').click()
    page.wait_for_function(_LOADED, arg=match_id, timeout=10_000)


# --- 1. the note is a polite status line that changes in place -----------

def test_the_note_is_a_status_line_changed_in_place(mock_server,
                                                    pw_browser):
    mock_server._store["data"] = {}
    doc, by_id = _fixture()
    ctx, page, errors = _ctx(pw_browser)
    # The events request is held until the test has read the loading
    # state, then answered 503.
    held = []

    page.route("**/api/replay/matches*",
               lambda r: _json(r, {"matches": doc["matches"]}))
    page.route("**/api/replay/match/*", lambda r: _json(
        r, by_id.get(r.request.url.rsplit("/", 1)[-1].split("?")[0])))
    page.route("**/api/replay/events*", lambda r: held.append(r))
    try:
        page.goto(mock_server.url + "/#replay",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector(_ROWS, timeout=10_000)
        attrs = page.evaluate("""() => {
          const e = document.getElementById('replay-events-empty');
          e.__u962 = 1;
          return {role: e.getAttribute('role'),
                  live: e.getAttribute('aria-live'),
                  atomic: e.getAttribute('aria-atomic')};
        }""")
        assert attrs["role"] == "status", attrs
        # role=status is polite by default; an explicit value must agree.
        assert attrs["live"] in (None, "polite"), attrs
        assert attrs["atomic"] == "true", attrs
        _pick(page, _A)
        page.wait_for_function(_NOTE_IS, arg=_LOADING_NOTE, timeout=10_000)
        loading = page.evaluate(_READ)
        status = page.get_by_role("status").filter(has_text=_LOADING_NOTE)
        assert status.count() == 1, "loading note not exposed as status"
        for _ in range(50):
            if held:
                break
            page.wait_for_timeout(100)
        assert len(held) == 1, f"events requests held: {len(held)}"
        _json(held[0], {"ok": False,
                        "error": "rewind history unavailable"}, 503)
        page.wait_for_function(_NOTE_IS, arg=_UNAVAILABLE, timeout=10_000)
        page.evaluate(_SETTLE)
        failed = page.evaluate(_READ)
        status = page.get_by_role("status").filter(has_text=_UNAVAILABLE)
        assert status.count() == 1, "unavailable note not exposed as status"
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert loading["emptyShown"] and loading["marked"], loading
    assert failed["emptyShown"] and failed["marked"], failed
    assert failed["count"] == "-", failed


# --- 2. the ?ui_mock=1 events path -----------------------------------------

def _open_mock(pw_browser, mock_server):
    """Open ?ui_mock=1#replay with the fixture served; returns a switch the
    test flips to make LATER fixture loads fail (the list and the match
    detail share dev.js's one load, made before the switch is flipped)."""
    mock_server._store["data"] = {}
    raw = _MOCK.read_text(encoding="utf-8")
    ctx, page, errors = _ctx(pw_browser)
    mode = {"fail": False, "loads": 0}

    def on_fixture(route):
        mode["loads"] += 1
        if mode["fail"]:
            route.fulfill(status=500, content_type="text/plain",
                          body="fixture unavailable")
        else:
            route.fulfill(status=200, content_type="application/json",
                          body=raw)

    page.route("**/data/ui_mock/replay.json*", on_fixture)
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector(_ROWS, timeout=10_000)
    return ctx, page, errors, mode


def test_mock_fixture_failure_says_unavailable_and_is_asked_again(
        mock_server, pw_browser):
    ctx, page, errors, mode = _open_mock(pw_browser, mock_server)
    try:
        before = mode["loads"]
        mode["fail"] = True
        _pick(page, _A)
        page.wait_for_function(_NOTE_IS, arg=_UNAVAILABLE, timeout=10_000)
        page.evaluate(_SETTLE)
        failed = page.evaluate(_READ)
        assert mode["loads"] > before, "the events fixture was never asked"
        mode["fail"] = False
        asked = mode["loads"]
        _pick(page, "MOCK_ARENA_LOSS_OVERFLOW_LONG_NAME_FOR_ELLIPSIS_TEST")
        page.wait_for_function(_ROWS_ARE, arg=3, timeout=10_000)
        page.evaluate(_SETTLE)
        recovered = page.evaluate(_READ)
        asked_again = mode["loads"] > asked
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert failed["emptyShown"], failed
    assert failed["emptyText"] == _UNAVAILABLE, failed
    assert failed["count"] == "-", failed
    assert failed["rows"] == 0, failed
    assert failed["busy"] is None, failed
    assert asked_again, "a failed fixture load was cached"
    assert recovered["rows"] == 3, recovered
    assert recovered["count"] == "3", recovered
    assert not recovered["emptyShown"], recovered


def test_mock_controls_rows_and_a_held_empty_match(mock_server, pw_browser):
    ctx, page, errors, _mode = _open_mock(pw_browser, mock_server)
    try:
        _pick(page, _A)
        page.wait_for_function(_ROWS_ARE, arg=15, timeout=10_000)
        page.evaluate(_SETTLE)
        rows = page.evaluate(_READ)
        _pick(page, _EMPTY_ID)
        page.wait_for_function(_NOTE_IS, arg=_PLAIN, timeout=10_000)
        page.evaluate(_SETTLE)
        empty = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert rows["rows"] == 15 and rows["count"] == "15", rows
    assert not rows["emptyShown"], rows
    assert empty["emptyText"] == _PLAIN, empty
    assert empty["count"] == "0", empty
    assert empty["rows"] == 0, empty


def test_ascii():
    raw = Path(__file__).read_bytes()
    assert all(b < 128 for b in raw), "non-ASCII byte in test file"
    assert b"\r" not in raw
