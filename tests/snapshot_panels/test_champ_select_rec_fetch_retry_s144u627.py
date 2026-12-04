"""
tests/snapshot_panels/test_champ_select_rec_fetch_retry_s144u627.py
S144-U-627 (s144 uiux): the SR champ-select draft-recommendation fetches
(web/js/panels/champ_select.js _csvFetchPickBanRecs,
_csvFetchCounterPicks and _csvFetchTeamDamage, now all backed by
_csvGuardedRecFetch) recover from a failed or hung answer without a
draft change.

Before, each fetch marked its key in flight and cleared the mark only
when the request answered, and a failure cached nothing and asked
nobody to render again:
  (a) a 503 first answer left PICK / BAN on "[no data]", and the counter
      and team-damage cards on their placeholders, until something in
      the draft moved the render signature - nothing asked again;
  (b) a request that never answered pinned its key in flight for the
      page life, so that key was never asked again at all.
Now a request settles as failed after _CSV_REC_TIMEOUT_MS (8 s), a
failure is held off for _CSV_REC_FAIL_TTL_MS (15 s) and then asks for
one more render, at most _CSV_REC_RETRY_MAX (3) times in a row per key.

No forced re-render anywhere in this file: every second request must
come from the fetch itself. Time moves with Playwright's clock
(installed before navigation, so Date.now and setTimeout both move).
Payloads are synthetic (RM-906).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROUTES = ("pickban-recs", "counter-picks", "team-damage-mix")

_RECS = {
    "ok": True,
    "performance_picks": [
        {"champId": 103, "champName": "Ahri", "reason": "60% WR - 5 games"},
    ],
    "performance_bans": [],
    "last_in_queue": None,
    "struggle_ban": None,
    "cleanse_advisory": "",
}
_COUNTERS = {"ok": True, "counters": [
    {"champId": 517, "name": "Sylas", "note": "beats 2 enemies"}]}
_TDMG = {"ok": True, "n_champs": 5, "ad_pct": 60, "ap_pct": 35,
         "true_pct": 5, "lean": "AD"}
_BODY = {"pickban-recs": _RECS, "counter-picks": _COUNTERS,
         "team-damage-mix": _TDMG}

_PICK_NAMES = """() => [...document.querySelectorAll(
    '.csv-pb168-pick .csv-pb168-name')].map((e) => e.textContent.trim())"""


def _which(url):
    for name in _ROUTES:
        if "/api/champ-select/" + name in url:
            return name
    return None


def _run(mock_server, pw_browser, decide, steps):
    """Open SR champ select under ?ui_mock=1 with the three routes
    answered by decide(name, n, phase) -> "ok" | "fail" | "hang", where
    n is that route's 1-based hit number and phase is 0 until the first
    read, 1 after it. Then move the clock by each step and read the hit
    counts after each. Returns (hits_per_step, picks).
    """
    mock_server._store["data"] = {}
    hits = {name: 0 for name in _ROUTES}
    parked = []
    phase = [0]

    def _route(route):
        name = _which(route.request.url)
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

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    for name in _ROUTES:
        page.route("**/api/champ-select/" + name + "*", _route)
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
        picks = page.evaluate(_PICK_NAMES)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return reads, picks


@pytest.fixture(scope="module")
def fail_once(mock_server, pw_browser):
    """Every route answers 503 while the page opens (phase 0, which also
    covers the incidental re-renders other panels' answers cause), then
    every later answer is good. Nothing in the draft changes."""
    return _run(mock_server, pw_browser,
                lambda name, n, phase: "fail" if phase == 0 else "ok",
                steps=(5_000, 20_000))


def test_fail_once_every_route_was_asked(fail_once):
    reads, _ = fail_once
    # Positive control: each route really got a failing answer.
    assert all(reads[0][n] >= 1 for n in _ROUTES), reads


def test_fail_once_failed_key_is_held_off(fail_once):
    reads, _ = fail_once
    assert all(reads[0][n] == 1 for n in _ROUTES), (
        f"a failed route was asked again by an incidental re-render "
        f"inside the 15 s back-off: {reads}")
    assert reads[1] == reads[0], (
        f"a failed route was asked again inside the 15 s back-off: {reads}")


@pytest.mark.parametrize("name", _ROUTES)
def test_fail_once_route_is_asked_again_after_the_backoff(fail_once, name):
    reads, _ = fail_once
    assert reads[2][name] == reads[0][name] + 1, (
        f"{name}: a failed answer was never asked again without a "
        f"draft change: {reads}")


def test_fail_once_pick_row_paints_the_retried_answer(fail_once):
    _, picks = fail_once
    assert "Ahri" in picks, (
        f"the PICK row stayed on its placeholder after the retry: {picks}")


@pytest.fixture(scope="module")
def hung_once(mock_server, pw_browser):
    """pickban-recs' first request never answers; the rest answer."""
    return _run(mock_server, pw_browser,
                lambda name, n, phase: (
                    "hang" if name == "pickban-recs" and n == 1 else "ok"),
                steps=(5_000, 25_000))


def test_hung_request_was_pending(hung_once):
    reads, _ = hung_once
    assert reads[0]["pickban-recs"] == 1, reads
    assert reads[1]["pickban-recs"] == 1, reads


def test_hung_request_is_asked_again(hung_once):
    reads, picks = hung_once
    assert reads[2]["pickban-recs"] == 2, (
        f"a pickban-recs request that never answered pinned its key: "
        f"{reads}")
    assert "Ahri" in picks, picks


@pytest.fixture(scope="module")
def always_fail(mock_server, pw_browser):
    """pickban-recs never succeeds; the other two answer."""
    return _run(mock_server, pw_browser,
                lambda name, n, phase: (
                    "fail" if name == "pickban-recs" else "ok"),
                steps=(20_000, 20_000, 20_000, 60_000))


def test_down_route_is_retried_a_bounded_number_of_times(always_fail):
    reads, picks = always_fail
    seen = [r["pickban-recs"] for r in reads]
    # 1 first ask, then one scheduled retry per back-off, at most 3.
    assert seen == [1, 2, 3, 4, 4], seen
    # Still the placeholder row: a down route never paints a pick.
    assert picks and "Ahri" not in picks, picks
