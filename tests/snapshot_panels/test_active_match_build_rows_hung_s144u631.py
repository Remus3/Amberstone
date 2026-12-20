"""
tests/snapshot_panels/test_active_match_build_rows_hung_s144u631.py
S144-U-631 (s144 uiux): the Active Match build pane's four background
fetches (web/js/panels/active_match.js) recover from a request that never
answers.

  _maybeRefreshDsPicks        POST /api/ds-preview   (Daemon Slayer row)
  _maybeRefreshBuildPlan      POST /api/build-plan   (plan badges, COUNTER)
  _maybeRefreshBuildOrder     POST /api/build-order  (Meta Build row)
  _maybeRefreshUltimateOrder  POST /api/build-order  (Ultimate Build row,
                                                      level 18, no items)

Before: each held one boolean inFlight flag that only the answer cleared, so
one request that never answered froze its row on the old data for the rest
of the game (every later tick returned early on inFlight). Now a request
settles as failed after _AM_BUILD_FETCH_TIMEOUT_MS (30 s, above the routes'
worst case of two full plans at the 2.0 s engine timeout) and is aborted;
the next tick past the row's cooldown asks again, and a superseded request
can never clear a newer one's flag.

Drives the REAL poll path (no ui_mock): /api/state is routed to an
unchanged in-game SR envelope built from the tracked
web/data/ui_mock/active_match_sr.json fixture (synthetic names, RM-906).
Time moves with Playwright's clock. Text-first: per-route hit counts and the
item ids each build row painted. No pixels.
S144-Q-524: the page clock is stopped once the page has asked, every step
waits for the answers it asked for, and each test also runs with every answer
kept back 400 ms ("held").
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    freeze_clock,
    settle_routes,
)
from tests.snapshot_panels._route_match import on_path

ROOT = Path(__file__).resolve().parent.parent.parent
SR_FIXTURE = ROOT / "web" / "data" / "ui_mock" / "active_match_sr.json"

ROUTES = ("ds", "plan", "meta", "ult")

_PREVIEW = "/api/ds-preview"
_PLAN = "/api/build-plan"
_ORDER = "/api/build-order"
_HOLD_MS = 400
_HELD = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                ids=["at_once", "held"])

# Synthetic answers: a distinct real item id per row, none of them in the
# fixture's coach daemon_slayer_picks (the Daemon Slayer row's fallback), so a
# painted id names the answer it came from.
_DS_BODY = {"ok": True, "ranked": [
    {"item_id": 6672, "name": "Kraken Slayer", "score": 1.0, "delta": 1.0}]}
_PLAN_BODY = {"ok": True, "live": [{"item_id": 6672, "state": "next"}],
              "counter_hints": []}
_META_BODY = {"ok": True, "order": [
    {"item_id": 3085, "name": "Runaan's Hurricane"}]}
_ULT_BODY = {"ok": True, "order": [
    {"item_id": 3033, "name": "Mortal Reminder"}]}


def _envelope():
    data = json.loads(SR_FIXTURE.read_text(encoding="utf-8"))
    return {"mode_key": "sr", "coach": data["coach"],
            "liveclient": data["liveclient"],
            "lcu": {"phase": "InProgress"}}


_PAINT = """() => {
  const ids = (sel) => Array.from(document.querySelectorAll(sel + ' img'))
    .map((img) => {
      const m = /\\/(\\d+)\\.png/.exec(img.getAttribute('src') || '');
      return m ? m[1] : '';
    }).filter(Boolean);
  return {
    ds: ids('.bm-row.bm-live'),
    meta: ids('.bm-row.bm-meta'),
    ult: ids('.bm-row.bm-ult'),
  };
}"""


def _body(route):
    try:
        return json.loads(route.request.post_data or "{}")
    except ValueError:
        return {}


def _run(mock_server, pw_browser, decide, steps, hold_ms=0):
    """Open Active Match on the live poll path with every build-pane route
    answered by decide(phase) -> "ok" | "hang" (phase is 0 until the first
    read, 1 after it), move the clock by each step and read the per-route
    hit counts after each. hold_ms keeps back every answer but a hung one.
    Returns (reads, paint)."""
    mock_server._store["data"] = {}
    envelope = _envelope()
    hits = dict.fromkeys(ROUTES, 0)
    # Per route: the ordinal of each hung request -> its route.
    parked = {_PREVIEW: {}, _PLAN: {}, _ORDER: {}}
    asked = dict.fromkeys(parked, 0)
    phase = [0]

    def _send(route, body):
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    def _answer(route, part, kind, body):
        hits[kind] += 1
        if decide(phase[0]) == "hang":
            # Never fulfilled: a hung request.
            parked[part][asked[part] - 1] = route
            return
        _send(route, body)

    def _preview(route):
        asked[_PREVIEW] += 1
        if _body(route).get("enemies"):
            # The capability-gap chip (S144-U-630) - not a build row.
            _send(route, {"ok": True, "ranked": []})
            return
        _answer(route, _PREVIEW, "ds", _DS_BODY)

    def _plan(route):
        asked[_PLAN] += 1
        _answer(route, _PLAN, "plan", _PLAN_BODY)

    def _order(route):
        asked[_ORDER] += 1
        b = _body(route)
        if b.get("level") == 18 and b.get("items") == []:
            _answer(route, _ORDER, "ult", _ULT_BODY)
        else:
            _answer(route, _ORDER, "meta", _META_BODY)

    def _state(route):
        _send(route, envelope)

    def _settle(quiet_ms=100):
        # The state answer renders the pane, and the render asks the rest.
        settle_routes(page, {"/api/state": (), **parked}, quiet_ms)

    from tests.snapshot_panels.conftest import _WS_STUB

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    ctx.route(on_path("/api/state"), _state)
    ctx.route(on_path(_PREVIEW), _preview)
    ctx.route(on_path(_PLAN), _plan)
    ctx.route(on_path(_ORDER), _order)
    # A pushed state would switch the poll off for 4 s.
    ctx.route("**/api/state-stream*", lambda route: route.abort())
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    reads = []
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        for _ in range(150):
            if all(hits[k] >= 1 for k in ROUTES):
                break
            page.wait_for_timeout(100)
        freeze_clock(page)
        _settle()
        reads.append(dict(hits))
        phase[0] = 1
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                _settle(quiet_ms=20)
            _settle()
            reads.append(dict(hits))
        paint = page.evaluate(_PAINT)
    finally:
        close_watched(ctx, page,
                      [r for held in parked.values() for r in held.values()])
    assert not errors, errors[:3]
    return reads, paint


@pytest.fixture(scope="module", params=[0, _HOLD_MS],
                ids=["at_once", "held"])
def hung_once(request, mock_server, pw_browser):
    """Every build-pane request made while the page opens never answers;
    every later answer is good. The inputs never change."""
    return _run(mock_server, pw_browser,
                lambda phase: "hang" if phase == 0 else "ok",
                steps=(5_000, 40_000), hold_ms=request.param)


@pytest.mark.parametrize("kind", ROUTES)
def test_hung_request_was_asked_and_pending(hung_once, kind):
    reads, _ = hung_once
    # Positive control: the route really got the request, and it stayed
    # unanswered (no re-ask inside the timeout).
    assert reads[0][kind] >= 1, (kind, reads)
    assert reads[1][kind] == reads[0][kind], (kind, reads)


@pytest.mark.parametrize("kind", ROUTES)
def test_hung_request_is_asked_again(hung_once, kind):
    reads, _ = hung_once
    assert reads[2][kind] > reads[1][kind], (
        f"{kind}: a request that never answered pinned the row's in-flight "
        f"flag, so it was never asked again: {reads}")


@pytest.mark.parametrize(("kind", "item_id"), [("ds", "6672"), ("meta", "3085"),
                                          ("ult", "3033")])
def test_answer_after_a_hung_request_is_painted(hung_once, kind, item_id):
    _, paint = hung_once
    assert item_id in paint[kind], (
        f"{kind}: the answer after a hung request never painted: {paint}")


@_HELD
def test_healthy_routes_are_asked_and_painted(
        hold_ms, mock_server, pw_browser):
    """Positive control: with healthy routes every row is asked, the
    short-cooldown rows are asked again across ticks, and all three rows
    paint their answer."""
    reads, paint = _run(mock_server, pw_browser, lambda phase: "ok",
                        steps=(20_000,), hold_ms=hold_ms)
    assert all(reads[0][k] >= 1 for k in ROUTES), reads
    assert reads[1]["ds"] > reads[0]["ds"], reads
    assert "6672" in paint["ds"], paint
    assert "3085" in paint["meta"], paint
    assert "3033" in paint["ult"], paint
