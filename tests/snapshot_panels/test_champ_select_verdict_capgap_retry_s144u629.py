"""
tests/snapshot_panels/test_champ_select_verdict_capgap_retry_s144u629.py
S144-U-629 (s144 uiux): the ARAM champ-select comp-verdict fetch
(web/js/panels/champ_select.js _csvFetchCompVerdict, POST
/api/aram-comp-verdict) and the capability-gap fetch
(_csvFetchCapabilityGap, POST /api/ds-preview with the enemy roster) recover
from a failed or hung answer without a draft change. Sibling sweep of
S144-U-627 / S144-U-628 (_csvGuardedOnceFetch).

Before:
  (a) the comp verdict kept ONE page-wide in-flight flag, cleared only when
      the request answered, so a request that never answered stopped every
      later comp verdict for the page life, whatever the draft;
  (b) a failed comp verdict (non-2xx, network error, ok !== true) asked
      nobody to render again, so the COMP VERDICT banner waited for an
      unrelated re-render;
  (c) a failed capability-gap answer (the DS engine's 503 "DS engine
      unavailable") cached `false`, the "resolved, no gap" value, so the GAP
      chip never asked again for that draft;
  (d) a hung capability-gap request pinned its key for the page life.
Now each request settles as failed after _CSV_ONCE_TIMEOUT_MS (15 s), a
failure is held off for _CSV_REC_FAIL_TTL_MS (15 s) and then asks for one
more render, at most _CSV_REC_RETRY_MAX (3) times in a row per key.

This drives the REAL poll path (no ui_mock: both fetches read a fixture file
under ?ui_mock=1, so only the live path reaches the routes): /api/state is
routed to an ARAM champ-select LCU envelope that never changes. The one
forced re-render is after the first clock step, inside the back-off, where it
must ask nothing: every second request must come from the fetch itself. Time
moves with Playwright's clock. Champion ids are DDragon static champion keys from
web/data/champions_index.json, not player data; payloads are synthetic
(RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    render_champ_select,
    settle_routes,
)
from tests.snapshot_panels._route_match import on_path

# S144-U-659 (RM-1506): the matcher is written at the call site; a bare name
# is refused by test_route_matcher_no_wide_interception_rm1506.py.
_ROUTES = {
    "verdict": "/api/aram-comp-verdict",
    "capgap": "/api/ds-preview",
}
_HOLD_MS = 1500
# One load per case, shared by the tests that read it.
_CASES = [(name, hold_ms) for name in sorted(_ROUTES)
          for hold_ms in (0, _HOLD_MS)]
_CASE_IDS = [f"{name}-held" if hold_ms else name for name, hold_ms in _CASES]

_VERDICT = {"ok": True, "recommendation": "stay", "swap_to": "",
            "variant_to": "", "reason": "Synthetic comp holds.",
            "confidence": "medium", "factors": {}, "gaps_before": [],
            "gaps_after": [], "caveat": ""}
_DS_BODY = {"ok": True, "ranked": [
    {"item_id": 3089, "name": "Synthetic Cap", "score": 1.0}],
    "capability_gap": {"applies": True, "top_gap": "anti_tank",
                       "verdict": "Synthetic: buy armor shred."}}

def _envelope(target):
    """The comp verdict is ARAM-only (queue 450); the capability-gap chip
    lives in the Suggestions panel, which renders on SR only (queue 420)."""
    aram = target == "verdict"
    return {"lcu": {
        "phase": "ChampSelect",
        "champ_select": {
            "queue_id": 450 if aram else 420,
            "is_aram": aram,
            "my_champion": 103,
            "my_team": [{"championId": c} for c in (103, 266, 84, 22, 12)],
            "their_team": [{"championId": c} for c in (32, 34, 1, 523, 136)],
            "bench": [],
        },
    }}


_PAINT = """() => {
  const rec = document.querySelector(
    '#view-champ-select .csv-bench-verdict-rec');
  const gap = document.getElementById('csv-sugg-capability-gap');
  return {
    verdict: rec ? rec.textContent.trim() : null,
    gap: (gap && !gap.hidden)
      ? gap.querySelector('.capability-gap-axis').textContent.trim() : null,
  };
}"""


def _is_capgap(route):
    """_csvFetchCapabilityGap posts {champion, enemies, mode, level: 6,
    items: []}; the DS build fetch carries no enemies."""
    try:
        body = json.loads(route.request.post_data or "{}")
    except ValueError:
        return False
    return (body.get("level") == 6 and body.get("items") == []
            and bool(body.get("enemies")))


def _run(mock_server, pw_browser, target, decide, steps, hold_ms=0):
    """Open champ select on the live poll path (the target's envelope) with
    the two routes answered
    by decide(name, phase) -> "ok" | "fail" | "hang" (phase is 0 until the
    first read, 1 after it), every answer but a hung one kept back hold_ms,
    move the clock by each step and read the hit counts after each. Returns (reads, paint)."""
    mock_server._store["data"] = {}
    envelope = _envelope(target)
    hits = dict.fromkeys(_ROUTES, 0)
    # Every request to the route, counted in hits or not: the parked ordinals
    # are the page's own.
    sent = dict.fromkeys(_ROUTES, 0)
    parked = {path: {} for path in _ROUTES.values()}
    phase = [0]

    def _handler(name):
        def _route(route):
            ordinal = sent[name]
            sent[name] += 1
            if name == "capgap" and not _is_capgap(route):
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(_DS_BODY))
                return
            hits[name] += 1
            verdict = decide(name, phase[0])
            if verdict == "hang":
                parked[_ROUTES[name]][ordinal] = route  # a hung request
                return
            if hold_ms:
                page.wait_for_timeout(hold_ms)
            if verdict == "fail":
                route.fulfill(status=503, content_type="application/json",
                              body=json.dumps({"ok": False,
                                               "error": "down"}))
                return
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(
                              _VERDICT if name == "verdict" else _DS_BODY))
        return _route

    def _state(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(envelope))

    from tests.snapshot_panels.conftest import _WS_STUB

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    ctx.route(on_path("/api/state"), _state)
    for name, path in _ROUTES.items():
        ctx.route(on_path(path), _handler(name))
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    reads = []
    try:
        page.goto(mock_server.url + "/#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        for _ in range(150):
            if hits[target] >= 1:
                break
            page.wait_for_timeout(100)
        settle_routes(page, parked)
        reads.append(dict(hits))
        phase[0] = 1
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                settle_routes(page, parked, quiet_ms=20)
            settle_routes(page, parked)
            if not reads[1:]:
                render_champ_select(page)
                settle_routes(page, parked)
            reads.append(dict(hits))
        paint = page.evaluate(_PAINT)
    finally:
        close_watched(ctx, page,
                      [r for left in parked.values() for r in left.values()])
    assert not errors, errors[:3]
    return reads, paint


def _first_paint(target, paint):
    return paint["verdict"] if target == "verdict" else paint["gap"]


_PAINTED = {"verdict": "STAY", "capgap": "Anti-tank"}


@pytest.fixture(scope="module", params=_CASES, ids=_CASE_IDS)
def fail_once(request, mock_server, pw_browser):
    """The target answers 503 while the page opens, then every later answer
    is good; every other route always answers. The draft never changes."""
    target, hold_ms = request.param
    reads, paint = _run(
        mock_server, pw_browser, target,
        lambda name, phase: "fail" if name == target and phase == 0 else "ok",
        steps=(5_000, 20_000), hold_ms=hold_ms)
    return target, reads, paint


def test_fail_once_route_was_asked(fail_once):
    target, reads, _ = fail_once
    # Positive control: the route really got a failing answer.
    assert reads[0][target] >= 1, reads


def test_fail_once_failed_key_is_held_off(fail_once):
    target, reads, _ = fail_once
    assert reads[1][target] == reads[0][target], (
        f"{target}: a failed route was asked again inside the 15 s "
        f"back-off: {reads}")


def test_fail_once_route_is_asked_again_after_the_backoff(fail_once):
    target, reads, _ = fail_once
    assert reads[2][target] == reads[0][target] + 1, (
        f"{target}: a failed answer was never asked again without a "
        f"draft change: {reads}")


def test_fail_once_retried_answer_is_painted(fail_once):
    target, _, paint = fail_once
    assert _first_paint(target, paint) == _PAINTED[target], (
        f"{target}: the retried answer never painted: {paint}")


@pytest.fixture(scope="module", params=_CASES, ids=_CASE_IDS)
def hung_once(request, mock_server, pw_browser):
    """The target's requests never answer while the page opens; every
    later answer, and every answer of the other route, is good."""
    target, hold_ms = request.param
    reads, paint = _run(
        mock_server, pw_browser, target,
        lambda name, phase: "hang" if name == target and phase == 0 else "ok",
        steps=(5_000, 30_000), hold_ms=hold_ms)
    return target, reads, paint


def test_hung_request_was_pending(hung_once):
    target, reads, _ = hung_once
    assert reads[0][target] >= 1, reads
    assert reads[1][target] == reads[0][target], reads


def test_hung_request_is_asked_again(hung_once):
    target, reads, _ = hung_once
    assert reads[2][target] == reads[0][target] + 1, (
        f"{target}: a request that never answered pinned its key: {reads}")


def test_hung_then_answered_is_painted(hung_once):
    target, _, paint = hung_once
    assert _first_paint(target, paint) == _PAINTED[target], (
        f"{target}: the answer after a hung request never painted: {paint}")


@pytest.mark.parametrize(("target", "hold_ms"), _CASES, ids=_CASE_IDS)
def test_good_answer_is_asked_once_and_painted(target, hold_ms, mock_server,
                                               pw_browser):
    """Positive control: with healthy routes the target is asked once for
    the unchanged draft and its surface paints."""
    reads, paint = _run(mock_server, pw_browser, target,
                        lambda name, phase: "ok", steps=(20_000,),
                        hold_ms=hold_ms)
    assert reads[0][target] == 1, reads
    assert reads[1] == reads[0], reads
    assert _first_paint(target, paint) == _PAINTED[target], paint
