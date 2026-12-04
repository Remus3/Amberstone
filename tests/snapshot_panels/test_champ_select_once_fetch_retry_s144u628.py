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

No forced re-render anywhere in this file: every second request must
come from the fetch itself. Time moves with Playwright's clock
(installed before navigation, so Date.now and setTimeout both move).
Payloads are synthetic (RM-906).
"""
import json

import pytest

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


def _run(mock_server, pw_browser, decide, steps):
    """Open SR champ select under ?ui_mock=1 with the four routes
    answered by decide(name, n, phase) -> "ok" | "fail" | "hang", where
    n is that route's 1-based hit number and phase is 0 until the first
    read, 1 after it. Then move the clock by each step and read the hit
    counts after each. Returns (hits_per_step, chip_texts).
    """
    mock_server._store["data"] = {}
    hits = {name: 0 for name in _ROUTES}
    parked = []
    phase = [0]

    def _handler(name):
        def _route(route):
            if name == "ds" and not _is_champ_select_ds(route):
                # The Active Match rerank shares the route: answer it,
                # never count it.
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(_BODY[name]))
                return
            hits[name] += 1
            verdict = decide(name, hits[name], phase[0])
            if verdict == "hang":
                parked.append(route)  # never fulfilled: a hung request
                return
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
        for _ in range(40):
            if all(hits[n] >= 1 for n in _ROUTES):
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(300)
        reads.append(dict(hits))
        phase[0] = 1
        for step in steps:
            # Move in 1 s slices so each timer's promise chain settles
            # before the next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                page.wait_for_timeout(20)
            page.wait_for_timeout(300)
            reads.append(dict(hits))
        chip = page.evaluate(_CHIP)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return reads, chip


@pytest.fixture(scope="module", params=sorted(_ROUTES))
def fail_once(request, mock_server, pw_browser):
    """One route answers 503 while the page opens (phase 0, which also
    covers the incidental re-renders other panels' answers cause), then
    every later answer is good; the other routes always answer. Nothing
    in the draft changes."""
    target = request.param
    reads, chip = _run(
        mock_server, pw_browser,
        lambda name, n, phase: (
            "fail" if name == target and phase == 0 else "ok"),
        steps=(5_000, 20_000))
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


@pytest.fixture(scope="module", params=sorted(_ROUTES))
def hung_once(request, mock_server, pw_browser):
    """One route's requests never answer while the page opens (the DS
    route asks twice there: before and after the archetype lands); every
    later answer, and every other route's, is good."""
    target = request.param
    reads, chip = _run(
        mock_server, pw_browser,
        lambda name, n, phase: (
            "hang" if name == target and phase == 0 else "ok"),
        steps=(5_000, 30_000))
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


@pytest.fixture(scope="module")
def always_fail(mock_server, pw_browser):
    """The archetype route never succeeds; the others answer."""
    return _run(mock_server, pw_browser,
                lambda name, n, phase: "fail" if name == "arch" else "ok",
                steps=(20_000, 20_000, 20_000, 60_000))


def test_down_route_is_retried_a_bounded_number_of_times(always_fail):
    reads, chip = always_fail
    seen = [r["arch"] for r in reads]
    # 1 first ask, then one scheduled retry per back-off, at most 3.
    assert seen == [1, 2, 3, 4, 4], seen
    # A down route never paints a chip.
    assert chip == [], chip
