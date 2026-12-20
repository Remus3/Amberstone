"""
tests/snapshot_panels/test_active_match_capgap_retry_s144u630.py
S144-U-630 (s144 uiux): the Active Match capability-gap chip
(web/js/panels/active_match.js _amFetchCapabilityGap, POST /api/ds-preview
with the live enemy roster) recovers from a failed or hung answer without a
roster change. The S144-U-629 sibling (champ_select.js _csvFetchCapabilityGap).

Before:
  (a) a failed answer (the route's 503 "DS engine unavailable", any non-2xx)
      cached `false`, the "resolved, no gap" value, so the GAP chip never
      asked again for that roster;
  (b) a network error cached nothing and set no back-off, so every state
      tick (2 s poll) asked again;
  (c) a request that never answered pinned its key for the page life.
Now a request settles as failed after _AM_CAPGAP_TIMEOUT_MS (15 s), a failed
key is held off for _AM_CAPGAP_FAIL_TTL_MS (15 s) and then asks again, at
most _AM_CAPGAP_RETRY_MAX (3) times in a row.

This drives the REAL poll path (no ui_mock: under ?ui_mock=1 the chip reads
the fixture file, so only the live path reaches the route): /api/state is
routed to an unchanged in-game SR envelope built from the tracked
web/data/ui_mock/active_match_sr.json fixture (synthetic names, RM-906).
Time moves with Playwright's clock. Text-first: hit counts, the chip's
hidden flag and its axis text. No pixels.
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_routes,
)
from tests.snapshot_panels._route_match import on_path

ROOT = Path(__file__).resolve().parent.parent.parent
SR_FIXTURE = ROOT / "web" / "data" / "ui_mock" / "active_match_sr.json"

_HOLD_MS = 1500

_DS_BODY = {"ok": True, "ranked": [
    {"item_id": 3089, "name": "Synthetic Cap", "score": 1.0}],
    "capability_gap": {"applies": True, "top_gap": "anti_tank",
                       "verdict": "Synthetic: buy armor shred."}}


def _envelope():
    data = json.loads(SR_FIXTURE.read_text(encoding="utf-8"))
    return {"mode_key": "sr", "coach": data["coach"],
            "liveclient": data["liveclient"],
            "lcu": {"phase": "InProgress"}}


_PAINT = """() => {
  const gap = document.getElementById('am-sugg-capability-gap');
  if (!gap || gap.hidden) return null;
  const axis = gap.querySelector('.capability-gap-axis');
  return axis ? axis.textContent.trim() : '';
}"""


def _is_capgap(route):
    """_amFetchCapabilityGap posts {champion, enemies, mode, level: 6,
    items: []}; the DS rerank posts carry no enemies roster of that shape."""
    try:
        body = json.loads(route.request.post_data or "{}")
    except ValueError:
        return False
    return (body.get("level") == 6 and body.get("items") == []
            and bool(body.get("enemies")))


def _run(mock_server, pw_browser, decide, steps, hold_ms=0, quiet=False):
    """Open Active Match on the live poll path with /api/ds-preview answered
    by decide(phase) -> "ok" | "fail" | "neterr" | "hang" (phase is 0 until
    the first read, 1 after it), every answer but a hung one kept back
    hold_ms, move the clock by each step and read the capability-gap hit
    count after each. quiet=True refuses /api/state once the chip has asked
    (no further tick renders). Returns (reads, paint)."""
    mock_server._store["data"] = {}
    envelope = _envelope()
    hits = [0]
    # Every request to the route, the DS rerank's too: the parked ordinals
    # are the page's own.
    sent = [0]
    parked = {}
    # The state poll is what renders, so a step waits for its answer too.
    routes = {"/api/state": (), "/api/ds-preview": parked}
    phase = [0]

    def _preview(route):
        ordinal = sent[0]
        sent[0] += 1
        if not _is_capgap(route):
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps({"ok": True, "ranked": []}))
            return
        hits[0] += 1
        verdict = decide(phase[0])
        if verdict == "hang":
            parked[ordinal] = route  # a hung request
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "DS engine unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_DS_BODY))

    def _state(route):
        if quiet and hits[0]:
            route.abort("failed")
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(envelope))

    from tests.snapshot_panels.conftest import _WS_STUB

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    ctx.route(on_path("/api/state"), _state)
    ctx.route(on_path("/api/ds-preview"), _preview)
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
            if hits[0] >= 1:
                break
            page.wait_for_timeout(100)
        settle_routes(page, routes)
        reads.append(hits[0])
        phase[0] = 1
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                settle_routes(page, routes, quiet_ms=20)
            settle_routes(page, routes)
            reads.append(hits[0])
        paint = page.evaluate(_PAINT)
    finally:
        close_watched(ctx, page, list(parked.values()))
    assert not errors, errors[:3]
    return reads, paint


@pytest.fixture(scope="module", params=[0, _HOLD_MS], ids=["at_once", "held"])
def hold_ms(request):
    return request.param


@pytest.fixture(scope="module", params=["fail", "neterr"])
def fail_once(request, hold_ms, mock_server, pw_browser):
    """The chip's request fails (503, or a network error) while the page
    opens, then every later answer is good. The roster never changes."""
    kind = request.param
    reads, paint = _run(
        mock_server, pw_browser,
        lambda phase: kind if phase == 0 else "ok",
        steps=(5_000, 20_000), hold_ms=hold_ms)
    return kind, reads, paint


def test_fail_once_route_was_asked(fail_once):
    kind, reads, _ = fail_once
    # Positive control: the route really got a failing answer.
    assert reads[0] >= 1, (kind, reads)


def test_fail_once_failed_key_is_held_off(fail_once):
    kind, reads, _ = fail_once
    assert reads[1] == reads[0], (
        f"{kind}: a failed capability-gap key was asked again inside the "
        f"15 s back-off: {reads}")


def test_fail_once_route_is_asked_again_after_the_backoff(fail_once):
    kind, reads, _ = fail_once
    assert reads[2] == reads[0] + 1, (
        f"{kind}: a failed answer was never asked again without a roster "
        f"change, or was asked more than once: {reads}")


def test_fail_once_retried_answer_is_painted(fail_once):
    kind, _, paint = fail_once
    assert paint == "Anti-tank", (
        f"{kind}: the retried answer never painted the GAP chip: {paint}")


@pytest.fixture(scope="module")
def hung_once(hold_ms, mock_server, pw_browser):
    """The chip's requests never answer while the page opens; every later
    answer is good."""
    return _run(mock_server, pw_browser,
                lambda phase: "hang" if phase == 0 else "ok",
                steps=(5_000, 30_000), hold_ms=hold_ms)


def test_hung_request_was_pending(hung_once):
    reads, _ = hung_once
    assert reads[0] >= 1, reads
    assert reads[1] == reads[0], reads


def test_hung_request_is_asked_again(hung_once):
    reads, _ = hung_once
    assert reads[2] == reads[0] + 1, (
        f"a capability-gap request that never answered pinned its key: "
        f"{reads}")


def test_hung_then_answered_is_painted(hung_once):
    _, paint = hung_once
    assert paint == "Anti-tank", (
        f"the answer after a hung request never painted: {paint}")


def test_a_quiet_page_asks_again_and_paints_by_itself(hold_ms, mock_server,
                                                      pw_browser):
    """On a busy page the next state tick asks and paints too, so the cases
    above pass with the chip's own retry, or its own paint, taken out."""
    reads, paint = _run(
        mock_server, pw_browser, lambda phase: "fail" if phase == 0 else "ok",
        steps=(5_000, 20_000), hold_ms=hold_ms, quiet=True)
    assert reads == [1, 1, 2], reads
    assert paint == "Anti-tank", paint


def test_good_answer_is_asked_once_and_painted(hold_ms, mock_server,
                                               pw_browser):
    """Positive control: with a healthy route the chip is asked once for the
    unchanged roster, across many state ticks, and paints."""
    reads, paint = _run(mock_server, pw_browser, lambda phase: "ok",
                        steps=(20_000,), hold_ms=hold_ms)
    assert reads[0] == 1, reads
    assert reads[1] == reads[0], reads
    assert paint == "Anti-tank", paint
