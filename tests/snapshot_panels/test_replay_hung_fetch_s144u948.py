"""
tests/snapshot_panels/test_replay_hung_fetch_s144u948.py
S144-U-948 (s144 uiux): a Replay request that never answers stops saying
"loading..." once it times out, for the RECENT MATCHES list and for a pick.

THE DEFECT. MEASURED headless on the prior tree (live /api path, Replay
view, 1920x920, replies routed from the ui_mock replay fixture):
web/js/panels/dev.js read GET /api/replay/matches (_replayViewRefresh) and
GET /api/replay/match/<id> (_replayLoadMatch) with a bare fetch and no
timeout. The failure paint for both already existed (S144-U-210 for the
list, S144-U-184 for a pick), but it ran only when the request settled, so
  - a list request that never answered held the page-open "loading..." line
    under RECENT MATCHES for good, with no row to pick;
  - a pick whose request never answered held "loading <id>..." on the meta
    line and the pending grid for good.
The Replay Timeline ribbon beside them (replay_events.js, S144-U-947)
already gave up after 15 s; these two did not.

THE FIX. Both requests go through _replayGetJson, which aborts after
REPLAY_FETCH_TIMEOUT_MS (15 s, the guarded_fetch.js GUARDED_TIMEOUT_MS
figure). An aborted request rejects, so it reaches the failure paint the
view already had: "matches did not load - reopen Replay to retry" for the
list, "could not load <id> - pick it again to retry" for a pick.

WHAT IS MEASURED (headless Chromium, the painted text):
  - list hung: "loading..." at 5 s on the page clock, the did-not-load line
    after 15 s, no rows;
  - pick hung: "loading <id>..." at 5 s, then the could-not-load meta line
    and the "match did not load" grid row; picking it again with a good
    reply loads it;
  - control: a pick answered at 10 s (inside the timeout) loads, and is
    still loaded 10 s later (the timer is cleared, never a late failure).
"""
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
         / "replay.json")
_ROWS = "#replay-match-list .replay-match-row"
_B = "MOCK_RANKED_SOLO_WIN_ZERO_KDA"
_LIST_LOADING = "loading..."
_LIST_FAILED = "matches did not load - reopen Replay to retry"

_SETTLE = (
    "() => new Promise((ok) => setTimeout(() =>"
    " requestAnimationFrame(() => requestAnimationFrame(ok)), 150))"
)
_LIST_TEXT_IS = (
    "(t) => document.getElementById('replay-match-list')"
    ".textContent.trim() === t"
)
_META_IS = (
    "(t) => document.getElementById('replay-meta').textContent === t"
)
_LOADED = (
    "(id) => {"
    " const m = document.getElementById('replay-meta').textContent;"
    " return m.startsWith(id + ' - ') && / - patch /.test(m); }"
)
_READ = """() => {
  const ul = document.getElementById('replay-match-list');
  return {
    listText: ul.textContent.trim(),
    rows: ul.querySelectorAll('.replay-match-row').length,
    meta: document.getElementById('replay-meta').textContent,
    gridRows: [...document.querySelectorAll('#replay-grid-body tr')]
      .map((tr) => tr.textContent.trim()),
    sliderDisabled: document.getElementById('replay-slider').disabled,
    clock: document.getElementById('replay-clock').textContent,
  };
}"""


def _fixture():
    doc = json.loads(_MOCK.read_text(encoding="utf-8"))
    return doc, {m["match_id"]: m for m in doc["matches"]}


def _json(route, obj, status=200):
    route.fulfill(status=status, content_type="application/json",
                  body=json.dumps(obj))


def _open(pw_browser, url, list_answer, match_plan):
    """The Replay view on the live /api path, with the page clock installed.

    list_answer: "hang" (the list request never answers) or None (the
    fixture's matches). match_plan maps a match id to one-shot actions for
    its match reply, consumed in order: "hang" (never answers) or "hold"
    (parked in held[] for the test to answer later); an id with no action
    left gets its fixture row."""
    doc, by_id = _fixture()
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.clock.install()
    seen = {"list": 0, "match": 0}
    held: list = []

    def on_list(route):
        seen["list"] += 1
        if list_answer == "hang":
            return
        _json(route, {"matches": doc["matches"]})

    def on_match(route):
        seen["match"] += 1
        mid = route.request.url.rsplit("/", 1)[-1].split("?")[0]
        todo = match_plan.get(mid) or []
        act = todo.pop(0) if todo else None
        if act == "hang":
            return
        if act == "hold":
            held.append((route, by_id.get(mid)))
            return
        _json(route, by_id.get(mid))

    def on_events(route):
        mid = route.request.url.split("match_id=", 1)[1].split("&")[0]
        hit = by_id.get(mid) or {}
        _json(route, {"ok": True, "events": hit.get("events", []),
                      "you_flagged": []})

    page.route("**/api/replay/matches*", on_list)
    page.route("**/api/replay/match/*", on_match)
    page.route("**/api/replay/events*", on_events)
    page.route("**/api/recordings/*", lambda r: _json(r, {"has_video": False}))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(url + "/#replay", wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors, by_id, seen, held


def test_a_hung_list_request_times_out_to_did_not_load(mock_server,
                                                       pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, _by_id, seen, _held = _open(
        pw_browser, mock_server.url, "hang", {})
    try:
        page.wait_for_function(
            "() => document.getElementById('replay-match-list')"
            ".checkVisibility()", timeout=10_000)
        page.clock.run_for(5_000)
        page.evaluate(_SETTLE)
        early = page.evaluate(_READ)
        page.clock.run_for(10_500)
        page.wait_for_function(_LIST_TEXT_IS, arg=_LIST_FAILED,
                               timeout=10_000)
        page.evaluate(_SETTLE)
        state = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert seen["list"] >= 1, "the list request never arrived"
    # Before the 15 s timeout the list request is still pending.
    assert early["listText"] == _LIST_LOADING, early
    assert early["rows"] == 0, early
    assert state["listText"] == _LIST_FAILED, state
    assert state["rows"] == 0, state


def test_a_hung_pick_times_out_to_could_not_load(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, by_id, seen, _held = _open(
        pw_browser, mock_server.url, None, {_B: ["hang"]})
    try:
        page.wait_for_selector(_ROWS, timeout=10_000)
        page.locator(f'{_ROWS}[data-match-id="{_B}"]').click()
        page.wait_for_function(_META_IS, arg=f"loading {_B}...",
                               timeout=10_000)
        page.clock.run_for(5_000)
        page.evaluate(_SETTLE)
        early = page.evaluate(_READ)
        page.clock.run_for(10_500)
        failed_meta = f"could not load {_B} - pick it again to retry"
        page.wait_for_function(_META_IS, arg=failed_meta, timeout=10_000)
        page.evaluate(_SETTLE)
        failed = page.evaluate(_READ)
        page.locator(f'{_ROWS}[data-match-id="{_B}"]').click()
        page.wait_for_function(_LOADED, arg=_B, timeout=10_000)
        page.evaluate(_SETTLE)
        retried = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert seen["match"] >= 2, seen
    # Before the 15 s timeout the pick is still pending.
    assert early["meta"] == f"loading {_B}...", early
    assert failed["meta"] == failed_meta, failed
    assert failed["gridRows"] == ["match did not load"], failed
    assert failed["sliderDisabled"], failed
    assert failed["clock"] == "-", failed
    assert len(by_id[_B]["snapshots"]) >= 1  # premise: B has frames
    assert retried["clock"].startswith("t = "), retried
    assert not retried["sliderDisabled"], retried


def test_control_a_pick_answered_inside_the_timeout_stays_loaded(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx, page, errors, _by_id, _seen, held = _open(
        pw_browser, mock_server.url, None, {_B: ["hold"]})
    try:
        page.wait_for_selector(_ROWS, timeout=10_000)
        page.locator(f'{_ROWS}[data-match-id="{_B}"]').click()
        page.wait_for_function(_META_IS, arg=f"loading {_B}...",
                               timeout=10_000)
        page.clock.run_for(10_000)
        assert len(held) == 1, held
        route, row = held.pop()
        _json(route, row)
        page.wait_for_function(_LOADED, arg=_B, timeout=10_000)
        page.clock.run_for(10_000)
        page.evaluate(_SETTLE)
        state = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    assert state["meta"].startswith(_B + " - "), state
    assert state["clock"].startswith("t = "), state
    assert "match did not load" not in state["gridRows"], state
