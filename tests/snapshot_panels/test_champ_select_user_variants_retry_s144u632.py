"""
tests/snapshot_panels/test_champ_select_user_variants_retry_s144u632.py
S144-U-632 (s144 uiux): the champ-select build chooser's user-variant fetch
(web/js/panels/champ_select.js _csvFetchUserVariants, POST /api/loadout/list
through web/js/lib/dedup_fetch.js dedupFetch) recovers from a failed or hung
answer without a draft change. The open live-path half of the S144-U-628
FUTURE.

Before:
  (a) a failed answer (non-2xx, network error) cached the EMPTY variant
      list, so the chooser never asked again for that champion and mode and
      the operator's saved builds never showed for the page life;
  (b) a request that never answered pinned the key for the page life;
  (c) dedupFetch handed any later caller the still-pending request, so even
      a fresh ask for the same (champion, mode) waited on the same hang -
      item_build.js's retry after its own 8 s timeout too.
Now the fetch runs through _csvGuardedOnceFetch (15 s timeout, 15 s
failure back-off, at most 3 retries per key), and dedupFetch no longer
joins a request that has been pending for DEDUP_MAX_JOIN_MS (5 s): the
caller starts a fresh one.

This drives the REAL poll path (no ui_mock: under ?ui_mock=1 the fetch reads
a fixture file, so only the live path reaches the route): /api/state is
routed to an SR champ-select LCU envelope that never changes. The one
forced re-render is after the first clock step, inside the back-off, where it
must ask nothing: every second request must come from the fetch itself. Time
moves with Playwright's clock. Champion ids are DDragon static champion keys from
web/data/champions_index.json, not player data; the variants are synthetic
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
    settle_answers,
)
from tests.snapshot_panels._route_match import on_path

_ROUTE = "/api/loadout/list"
_HOLD_MS = 1500
_EACH_HOLD = {"params": [0, _HOLD_MS], "ids": ["at_once", "held"]}

_VARIANTS = {"variants": [
    {"key": "syn_a", "label": "Synthetic A", "keystone": "Electrocute",
     "item_ids": [3089, 3020]},
    {"key": "syn_b", "label": "Synthetic B", "keystone": "Arcane Comet",
     "item_ids": [3157]},
], "default": "syn_a"}

_ENVELOPE = {"lcu": {
    "phase": "ChampSelect",
    "champ_select": {
        "queue_id": 420,
        "is_aram": False,
        "my_champion": 103,
        "my_team": [{"championId": c} for c in (103, 266, 84, 22, 12)],
        "their_team": [{"championId": c} for c in (32, 34, 1, 523, 136)],
        "bench": [],
    },
}}

_PAINT = """() => Array.from(document.querySelectorAll(
  '#view-champ-select .csv-build-row[data-variant]'))
  .map((r) => r.getAttribute('data-variant'))"""


def _run(mock_server, pw_browser, decide, steps, hold_ms=0):
    """Open champ select on the live poll path with /api/loadout/list
    answered by decide(phase) -> "ok" | "fail" | "hang" (phase is 0 until
    the first read, 1 after it), every answer but a hung one kept back
    hold_ms, move the clock by each step and read the hit count after each. Returns (reads, painted variant keys)."""
    mock_server._store["data"] = {}
    hits = [0]
    parked = {}  # ordinal of the request -> its route
    phase = [0]

    def _list(route):
        hits[0] += 1
        verdict = decide(phase[0])
        if verdict == "hang":
            parked[hits[0] - 1] = route  # a hung request
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False, "error": "down"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_VARIANTS))

    def _state(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(_ENVELOPE))

    from tests.snapshot_panels.conftest import _WS_STUB

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    ctx.route(on_path("/api/state"), _state)
    # S144-U-659 (RM-1506): the matcher is written at the call site.
    ctx.route(on_path("/api/loadout/list"), _list)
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
        page.wait_for_function("(part) => window.__rcAsked(part) >= 1",
                               arg=_ROUTE, timeout=15_000)
        settle_answers(page, _ROUTE, parked)
        reads.append(hits[0])
        phase[0] = 1
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                settle_answers(page, _ROUTE, parked, quiet_ms=20)
            settle_answers(page, _ROUTE, parked)
            if not reads[1:]:
                render_champ_select(page)
                settle_answers(page, _ROUTE, parked)
            reads.append(hits[0])
        paint = page.evaluate(_PAINT)
    finally:
        close_watched(ctx, page, parked.values())
    assert not errors, errors[:3]
    return reads, paint


_PAINTED = ["syn_a", "syn_b"]


@pytest.fixture(scope="module", **_EACH_HOLD)
def fail_once(request, mock_server, pw_browser):
    """The list answers 503 while the page opens, then every later answer
    is good. The draft never changes."""
    return _run(mock_server, pw_browser,
                lambda phase: "fail" if phase == 0 else "ok",
                steps=(5_000, 20_000), hold_ms=request.param)


def test_fail_once_route_was_asked(fail_once):
    reads, _ = fail_once
    # Positive control: the route really got a failing answer.
    assert reads[0] >= 1, reads


def test_fail_once_failed_key_is_held_off(fail_once):
    reads, _ = fail_once
    assert reads[1] == reads[0], (
        f"a failed list was asked again inside the 15 s back-off: {reads}")


def test_fail_once_list_is_asked_again_after_the_backoff(fail_once):
    reads, _ = fail_once
    assert reads[2] == reads[0] + 1, (
        f"a failed list answer was cached as no variants and never asked "
        f"again without a draft change: {reads}")


def test_fail_once_retried_variants_are_painted(fail_once):
    _, paint = fail_once
    assert paint == _PAINTED, (
        f"the retried variant list never painted: {paint}")


@pytest.fixture(scope="module", **_EACH_HOLD)
def hung_once(request, mock_server, pw_browser):
    """The list requests never answer while the page opens; every later
    answer is good."""
    return _run(mock_server, pw_browser,
                lambda phase: "hang" if phase == 0 else "ok",
                steps=(5_000, 30_000), hold_ms=request.param)


def test_hung_request_was_pending(hung_once):
    reads, _ = hung_once
    assert reads[0] >= 1, reads
    assert reads[1] == reads[0], reads


def test_hung_request_is_asked_again(hung_once):
    reads, _ = hung_once
    assert reads[2] == reads[0] + 1, (
        f"a list request that never answered pinned its key (or a fresh "
        f"ask joined the same hung request): {reads}")


def test_hung_then_answered_is_painted(hung_once):
    _, paint = hung_once
    assert paint == _PAINTED, (
        f"the variant list after a hung request never painted: {paint}")


@pytest.mark.parametrize("hold_ms", _EACH_HOLD["params"],
                         ids=_EACH_HOLD["ids"])
def test_good_answer_is_asked_once_and_painted(
        mock_server, pw_browser, hold_ms):
    """Positive control: with a healthy route the list is asked once for
    the unchanged draft and the chooser paints the saved variants."""
    reads, paint = _run(mock_server, pw_browser, lambda phase: "ok",
                        steps=(20_000,), hold_ms=hold_ms)
    assert reads[0] == 1, reads
    assert reads[1] == reads[0], reads
    assert paint == _PAINTED, paint
