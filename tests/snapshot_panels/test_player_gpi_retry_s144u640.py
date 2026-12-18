"""
tests/snapshot_panels/test_player_gpi_retry_s144u640.py
S144-U-640 (s144 uiux): the GPI radar (web/js/panels/player_gpi.js
fetchPlayerProfile, GET /api/player-profile), mounted by the Home card's
"View Profile" button, recovers from a failed or hung answer on its own,
keeps a painted profile when a refresh fails, and never paints a mode the
operator has left.

Before: the module marked its mode|champion key in flight and cleared the
mark only when the request answered, and cached a synthetic not-ok envelope
for the full 5 min TTL on any non-2xx or network error, so
  (a) a request that never answered pinned the key for the page life: the
      radar stayed hidden and a second "View Profile" click asked nobody;
  (b) a 503 / network error painted "profile unavailable" and nobody asked
      again for 5 min, not even a second click (the envelope was "fresh");
  (c) a refresh past the 5 min TTL meeting a 503 replaced the painted radar
      with "profile unavailable";
  (d) the answer (or failure) for a mode the operator had already left
      painted over the mode they went back to.
Now the fetch runs through web/js/lib/guarded_fetch.js: a request settles
as failed after 15 s (aborted), only an ok:true body is an answer, a failed
key paints "profile unavailable" (when it has no answer to keep) and is held
off 15 s, then asked again for the mount still showing it, at most 3 times
in a row; a landing paints only the mounts that still want that key.

Drive path: ?ui_mock=1#home, SR tab, the Home player-snapshot card's real
"View Profile" button (main.js delegated click -> showPlayerGpi into
#home-gpi-radar). Time moves with Playwright's clock. Text-first: hit
counts, the radar's hidden flag, its message line and its caption mode. No
pixels. Synthetic payloads only (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.test_home_snapshot_card import (
    _RANK_PAYLOAD,
    _SNAPSHOT_MODEL,
    _TABS_READY,
    FIXTURE,
)

_ROUTE = "/api/player-profile"
_HOLD_MS = 1500

_AXES = [
    {"key": k, "label": k.title(), "unit": "u", "scoring": "relative",
     "higher_is_better": True, "score": s, "recent_value": 1.0,
     "baseline_p50": 1.0, "sample_n": 20}
    for k, s in (("aggression", 52.4), ("farming", 71.0), ("vision", 38.5),
                 ("objectives", 64.2), ("survival", 47.0), ("tempo", 55.8),
                 ("versatility", 29.3), ("consistency", 81.6))
]

# What the radar shows: None while hidden, else (caption mode, message
# line, has the data polygon).
_READ = """() => {
  const r = document.getElementById('home-gpi-radar');
  if (!r || r.hidden) return null;
  const cap = r.querySelector('.gpi-cap-mode');
  const msg = r.querySelector('.gpi-msg');
  return [cap ? cap.textContent.trim() : '',
          msg ? msg.textContent.trim() : '',
          !!r.querySelector('.gpi-area')];
}"""
_RADAR_SR = ["SR", "", True]
_UNAVAILABLE = ["", "profile unavailable", False]


def _body(url):
    mode = "aram" if "mode=aram" in url else "sr"
    return {"ok": True, "mode": mode, "champion": None, "n_games": 40,
            "window": 20, "min_games": 10, "confidence": "high",
            "axes": _AXES, "overall": 55.0, "reference": None,
            "champions": [], "weakest_axis": None, "tip": None,
            "cached": False, "elapsed_ms": 4}


def _fulfill(route, verdict):
    if verdict == "neterr":
        route.abort("failed")
        return
    if verdict == "fail":
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False,
                                       "error": "rewind history unavailable"}))
        return
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(_body(route.request.url)))


def _open(mock_server, pw_browser, answers, hold_ms=0):
    """Open Home on the SR tab with /api/player-profile answered by
    answers(hit_number, url) ("ok" | "fail" | "neterr" | "hang"); hung
    routes are parked for the caller by request ordinal, every other answer
    is kept back hold_ms. Nothing is asked yet."""
    from tests.snapshot_panels.conftest import _WS_STUB

    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    fixture["rank"] = _RANK_PAYLOAD
    home = json.dumps(fixture)
    mock_server._store["data"] = {}
    urls: list[str] = []
    parked: dict = {}

    def _answer(route, request):
        ordinal = len(urls)
        urls.append(request.url)
        verdict = answers(ordinal + 1, request.url)
        if verdict == "hang":
            parked[ordinal] = route  # fulfilled only if the test does it
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        _fulfill(route, verdict)

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/data/ui_mock/home.json",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=home))
    page.route("**/api/home/summary*",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=home))
    page.route("**/api/player-snapshot*",
               lambda r, _q: r.fulfill(status=200,
                                       content_type="application/json",
                                       body=json.dumps(_SNAPSHOT_MODEL)))
    # S144-U-659 (RM-1506): the matcher is written at the call site.
    page.route("**/api/player-profile**", _answer)
    page.goto(mock_server.url + "/?ui_mock=1#home",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_TABS_READY, timeout=10_000)
    page.locator('.home-mode-tab[data-hmode="SR"]').click()
    page.wait_for_selector("#home-overlay .ps-viewprofile", timeout=10_000)
    return ctx, page, urls, parked, errors


def _view_profile(page, parked):
    page.locator("#home-overlay .ps-viewprofile").first.click()
    settle_answers(page, _ROUTE, parked)


def _close(ctx, page):
    page.unroute_all(behavior="ignoreErrors")
    page.close()
    ctx.close()


def _advance(page, ms, parked):
    # 1 s slices, so each timer's promise chain settles before the next one
    # is due.
    for _ in range(ms // 1000):
        page.clock.run_for(1000)
        settle_answers(page, _ROUTE, parked, quiet_ms=20)
    settle_answers(page, _ROUTE, parked)


def _run(mock_server, pw_browser, kind, hold_ms=0):
    """First ask answered as kind says ("fail-held": a 503 kept back
    _HOLD_MS, as is every later answer), every later ask good. Returns (hits,
    reads): the hit count after the click / 5 s / a second click / 35 s,
    and the radar read at each of those points."""
    first, _, held = kind.partition("-")
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda n, _u: first if n == 1 else "ok",
        _HOLD_MS if held else hold_ms)
    hits, reads = [], []
    try:
        _view_profile(page, parked)
        hits.append(len(urls))
        reads.append(page.evaluate(_READ))
        _advance(page, 5_000, parked)
        hits.append(len(urls))
        reads.append(page.evaluate(_READ))
        _view_profile(page, parked)  # a second click inside the back-off
        hits.append(len(urls))
        reads.append(page.evaluate(_READ))
        _advance(page, 30_000, parked)
        hits.append(len(urls))
        reads.append(page.evaluate(_READ))
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    return hits, reads


_FIRSTS = ("fail", "neterr", "hang", "fail-held")
_HOLDS = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                 ids=["at_once", "held"])


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, first):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if first not in measured:
        try:
            measured[first] = _run(mock_server, pw_browser, first)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[first] = exc
    if isinstance(measured[first], Exception):
        raise measured[first]
    return measured[first]


@pytest.mark.parametrize("first", _FIRSTS)
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, first):
    hits, _reads = _get(measured, mock_server, pw_browser, first)
    assert hits[:3] == [1, 1, 1], (
        f"{first}: asked again inside the 15 s window: {hits}")


@pytest.mark.parametrize("first", ["fail", "neterr", "fail-held"])
def test_a_failed_answer_paints_the_unavailable_line_at_once(
        measured, mock_server, pw_browser, first):
    _hits, reads = _get(measured, mock_server, pw_browser, first)
    assert reads[0] == _UNAVAILABLE, (first, reads)


@pytest.mark.parametrize("first", _FIRSTS)
def test_the_profile_is_asked_again_and_paints_without_a_click(
        measured, mock_server, pw_browser, first):
    hits, reads = _get(measured, mock_server, pw_browser, first)
    assert hits[3] == 2, (
        f"{first}: expected exactly one re-ask by 35 s: {hits}")
    assert reads[3] == _RADAR_SR, (first, reads)


@_HOLDS
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, hold_ms):
    hits, reads = _run(mock_server, pw_browser, "ok", hold_ms)
    assert hits == [1, 1, 1, 1], hits
    assert reads == [_RADAR_SR] * 4, reads


@_HOLDS
def test_a_refresh_meeting_a_failure_keeps_the_painted_radar(
        mock_server, pw_browser, hold_ms):
    """Past the 5 min TTL a second "View Profile" click asks again; a 503 on
    that refresh must leave the painted radar, not swap it for the
    unavailable line."""
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda n, _u: "ok" if n == 1 else "fail", hold_ms)
    try:
        _view_profile(page, parked)
        assert len(urls) == 1 and page.evaluate(_READ) == _RADAR_SR
        page.clock.run_for(5 * 60 * 1000 + 1000)
        settle_answers(page, _ROUTE, parked)
        _view_profile(page, parked)
        assert len(urls) == 2, f"the refresh was not asked: {urls}"
        assert page.evaluate(_READ) == _RADAR_SR, page.evaluate(_READ)
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]


@pytest.mark.parametrize("late", ["ok", "fail"])
def test_a_left_mode_answer_never_paints_over_the_mode_shown(
        mock_server, pw_browser, late):
    """SR painted; the ARAM toggle asks ARAM (parked); the operator goes
    back to SR with "View Profile" (painted from cache). ARAM's late answer
    or failure must not repaint the radar."""
    ctx, page, urls, parked, errors = _open(
        mock_server, pw_browser,
        lambda _n, u: "hang" if "mode=aram" in u else "ok")
    try:
        _view_profile(page, parked)
        assert page.evaluate(_READ) == _RADAR_SR
        page.locator('#home-gpi-radar [data-gpi-mode="aram"]').click()
        settle_answers(page, _ROUTE, parked)
        assert len(parked) == 1, urls
        _view_profile(page, parked)
        assert page.evaluate(_READ) == _RADAR_SR, page.evaluate(_READ)
        _fulfill(parked.popitem()[1], late)
        settle_answers(page, _ROUTE, parked)
        assert page.evaluate(_READ) == _RADAR_SR, (late, page.evaluate(_READ))
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
