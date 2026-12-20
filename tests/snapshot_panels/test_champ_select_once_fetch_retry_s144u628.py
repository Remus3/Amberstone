"""
tests/snapshot_panels/test_champ_select_once_fetch_retry_s144u628.py
S144-U-628 (s144 uiux): the SR champ-select per-champion fetches
(web/js/panels/champ_select.js _csvFetchDsBuilds, _csvFetchArchetype,
_csvFetchAdaptiveSummoners and _csvFetchRunePages, now all backed by
_csvGuardedOnceFetch) recover from a failed or hung answer without a
draft change. Sibling sweep of S144-U-627 (_csvGuardedRecFetch).

Before, each fetch marked its key in flight and cleared the mark only
when the request answered:
  (a) a failed DS / archetype / adaptive answer cached nothing and asked
      nobody to render again, so the combat-style chip, the DS key and
      the adaptive spell pair waited for an unrelated re-render;
  (b) a failed rune-page answer cached the EMPTY model for the page
      life, so the rune side panel never asked again;
  (c) a request that never answered pinned its key in flight for the
      page life, so that key was never asked again at all.
Now a request settles as failed after _CSV_ONCE_TIMEOUT_MS (15 s), a
failure is held off for _CSV_REC_FAIL_TTL_MS (15 s) and then asks for
one more render, at most _CSV_REC_RETRY_MAX (3) times in a row per key.

The one forced re-render is after the first clock step, inside the
back-off, where it must ask nothing: every second request must come from
the fetch itself. Time moves with Playwright's clock
(installed before navigation, so Date.now and setTimeout both move).
Payloads are synthetic (RM-906).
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
from tests.snapshot_panels.conftest import _ARCHETYPE_PICK_FIXTURE, _WS_STUB

# S144-U-659 (RM-1506): the matcher is written at the call site; a bare name
# is refused by test_route_matcher_no_wide_interception_rm1506.py.
# Each value is the tail of the glob "**/api/<tail>".
_ROUTES = {
    "ds": "ds-preview*",
    "arch": "cs-archetype-pick*",
    "adapt": "champ-select/adaptive-summoners*",
    "runes": "loadout/rune-pages*",
}

_HOLD_MS = 1500

_BODY = {
    "ds": {"ok": True, "ranked": [
        {"item_id": 3031, "name": "Synthetic Edge", "score": 1.0}]},
    "arch": _ARCHETYPE_PICK_FIXTURE,
    "adapt": {"ok": True, "champion": "Jinx", "summoners": [4, 7],
              "swapped": False},
    "runes": {"champion": "Jinx", "mode": "sr", "pages": [], "builds": []},
}

_CHIP = """() => [...document.querySelectorAll(
    '#view-champ-select .csv-archetype-chip')].map((e) => e.textContent.trim())"""


def _is_champ_select_ds(route):
    """_csvFetchDsBuilds posts {champion, mode, level: 6, items: []} plus
    an optional archetype; every other /api/ds-preview caller differs."""
    try:
        body = json.loads(route.request.post_data or "{}")
    except ValueError:
        return False
    return (body.get("level") == 6 and body.get("items") == []
            and "enemies" not in body)


def _run(mock_server, pw_browser, decide, steps, hold_ms=0):
    """Open SR champ select under ?ui_mock=1 with the four routes
    answered by decide(name, n, phase) -> "ok" | "fail" | "hang", where
    n is that route's 1-based hit number and phase is 0 until the first
    read, 1 after it, and every answer but a hung one is kept back
    hold_ms. Then move the clock by each step and read the hit counts
    after each. Returns (hits_per_step, chip_texts).
    """
    mock_server._store["data"] = {}
    hits = dict.fromkeys(_ROUTES, 0)
    # Every request to the route's url, counted in hits or not: the parked
    # ordinals are the page's own.
    sent = dict.fromkeys(_ROUTES, 0)
    parked = {f"/api/{tail[:-1]}": {} for tail in _ROUTES.values()}
    phase = [0]

    def _handler(name):
        part = f"/api/{_ROUTES[name][:-1]}"

        def _route(route):
            ordinal = sent[name]
            sent[name] += 1
            if name == "ds" and not _is_champ_select_ds(route):
                # The Active Match rerank shares the route: answer it,
                # never count it.
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(_BODY[name]))
                return
            hits[name] += 1
            verdict = decide(name, hits[name], phase[0])
            if verdict == "hang":
                parked[part][ordinal] = route  # a hung request
                return
            if hold_ms:
                page.wait_for_timeout(hold_ms)
            if verdict == "fail":
                route.fulfill(status=503, content_type="application/json",
                              body=json.dumps({"ok": False, "error": "down"}))
                return
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_BODY[name]))
        return _route

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    for name, tail in _ROUTES.items():
        page.route(f"**/api/{tail}", _handler(name))
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    reads = []
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_selector("#view-champ-select .csv-pb168-pick",
                               state="attached", timeout=15_000)
        for _ in range(150):
            if all(hits[n] >= 1 for n in _ROUTES):
                break
            page.wait_for_timeout(100)
        settle_routes(page, parked)
        reads.append(dict(hits))
        phase[0] = 1
        for step in steps:
            # Move in 1 s slices so each timer's promise chain settles
            # before the next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                settle_routes(page, parked, quiet_ms=20)
            settle_routes(page, parked)
            if not reads[1:]:
                render_champ_select(page)
                settle_routes(page, parked)
            reads.append(dict(hits))
        chip = page.evaluate(_CHIP)
    finally:
        close_watched(ctx, page,
                      [r for left in parked.values() for r in left.values()])
    assert not errors, errors[:3]
    return reads, chip


# One load per case, shared by the tests that read it.
_CASES = [(name, hold_ms) for name in sorted(_ROUTES)
          for hold_ms in (0, _HOLD_MS)]
_CASE_IDS = [f"{name}-held" if hold_ms else name for name, hold_ms in _CASES]


@pytest.fixture(scope="module", params=_CASES, ids=_CASE_IDS)
def fail_once(request, mock_server, pw_browser):
    """One route answers 503 while the page opens (phase 0, which also
    covers the incidental re-renders other panels' answers cause), then
    every later answer is good; the other routes always answer. Nothing
    in the draft changes."""
    target, hold_ms = request.param
    reads, chip = _run(
        mock_server, pw_browser,
        lambda name, n, phase: (
            "fail" if name == target and phase == 0 else "ok"),
        steps=(5_000, 20_000), hold_ms=hold_ms)
    return target, reads, chip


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


def test_fail_once_archetype_chip_paints_the_retried_answer(fail_once):
    target, _, chip = fail_once
    # The chip is the archetype route's visible paint; the other routes'
    # params have no chip to check (S144-U-667: was a pytest.skip, which the
    # skip-hygiene guard refuses as an always-passing gate).
    assert target != "arch" or chip == ["CARRY"], (
        f"the combat-style chip stayed absent after the retry: {chip}")


@pytest.fixture(scope="module", params=_CASES, ids=_CASE_IDS)
def hung_once(request, mock_server, pw_browser):
    """One route's requests never answer while the page opens (the DS
    route asks twice there: before and after the archetype lands); every
    later answer, and every other route's, is good."""
    target, hold_ms = request.param
    reads, chip = _run(
        mock_server, pw_browser,
        lambda name, n, phase: (
            "hang" if name == target and phase == 0 else "ok"),
        steps=(5_000, 30_000), hold_ms=hold_ms)
    return target, reads, chip


def test_hung_request_was_pending(hung_once):
    target, reads, _ = hung_once
    assert reads[0][target] >= 1, reads
    assert reads[1][target] == reads[0][target], reads


def test_hung_request_is_asked_again(hung_once):
    target, reads, chip = hung_once
    assert reads[2][target] == reads[0][target] + 1, (
        f"{target}: a request that never answered pinned its key: {reads}")
    if target == "arch":
        assert chip == ["CARRY"], chip


@pytest.fixture(scope="module", params=[0, _HOLD_MS], ids=["at_once", "held"])
def always_fail(request, mock_server, pw_browser):
    """The archetype route never succeeds; the others answer."""
    return _run(mock_server, pw_browser,
                lambda name, n, phase: "fail" if name == "arch" else "ok",
                steps=(20_000, 20_000, 20_000, 60_000),
                hold_ms=request.param)


def test_down_route_is_retried_a_bounded_number_of_times(always_fail):
    reads, chip = always_fail
    seen = [r["arch"] for r in reads]
    # 1 first ask, then one scheduled retry per back-off, at most 3.
    assert seen == [1, 2, 3, 4, 4], seen
    # A down route never paints a chip.
    assert chip == [], chip
