"""
tests/snapshot_panels/test_personal_build_retry_s144u639.py
S144-U-639 (s144 uiux): the Champ Select "Your best build" card
(web/js/panels/personal_build.js fetchPersonalBuild, GET
/api/personal-build) recovers from a failed, hung or transient answer
without a draft change, and a failed refresh keeps the build it painted.

Before: the module marked its champion in flight and cleared the mark only
when the request answered, and cached any 2xx body, so
  (a) a request that never answered pinned the champion for the page life:
      the card stayed hidden;
  (b) a failed answer (a non-2xx, a network error) cleared the mark but
      asked nobody to render again: champ select renders only on an LCU
      change, so on a quiet draft the card never asked again;
  (c) a 200 carrying a transient store state (confidence read_error /
      no_db; dashboard/routes_personal_build.py does NOT cache those, they
      are "recomputed on the next poll") was cached here for 5 min, so the
      card stayed hidden that long, and a refresh past the 5 min TTL that
      met one swapped the painted build for the empty shell.
Now the fetch runs through web/js/lib/guarded_fetch.js: a request settles as
failed after 15 s (aborted), only a data verdict (confidence ok / thin /
insufficient) is an answer, a failed champion is held off 15 s and then the
module asks champ select to render once more, at most 3 times in a row, and
a failed refresh leaves the cached answer in place.

Drive path: the shipped ?ui_mock=1 sr champ-select fixture (my_champion 222,
which the card names Jinx), which fetches this route for real. /api/state is
refused (a quiet stream: no state tick re-renders the page), time moves with
Playwright's clock. Text-first: hit counts, the card's hidden flag and its
first row's item name. No pixels. Synthetic payloads only (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and the "held" cases keep each answer back 1500 ms.
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import WATCH_ANSWERS, settle_answers
from tests.snapshot_panels.conftest import _PERSONAL_BUILD_FIXTURE, _WS_STUB

_QUERY = "/?ui_mock=1&mode=sr#champ-select"
_ROUTE = "/api/personal-build"
_HOLD_MS = 1500

_PAINT = """() => {
  const b = document.getElementById('csv-personal-build');
  if (!b || b.hidden || b.hasAttribute('aria-busy')) return null;
  const n = b.querySelector('.pbw-row .pbw-row-name');
  return n ? n.textContent.trim() : '';
}"""

# The compute's own _empty() shell for a transient store state (no items,
# confidence = the reason), as the route serves it with a 200.
_TRANSIENT = {
    "champion": "Jinx", "champion_id": None, "mode": "sr", "games": 0,
    "win_rate": None, "baseline_win_rate": None, "confidence": "read_error",
    "items": [], "most_common_build": [], "source": "rewind_history.db",
    "cached": False, "elapsed_ms": 3,
}


def _fulfill(route, verdict):
    if verdict == "neterr":
        route.abort("failed")
        return
    if verdict == "fail":
        route.fulfill(status=503, content_type="application/json",
                      body=json.dumps({"ok": False,
                                       "error": "rewind history unavailable"}))
        return
    body = _TRANSIENT if verdict == "transient" else _PERSONAL_BUILD_FIXTURE
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(body))


def _open(mock_server, pw_browser, answers, hold_ms=0):
    """Open sr champ select with /api/personal-build answered by
    answers(hit_number) ("ok" | "fail" | "neterr" | "transient" | "hang"),
    every answer but a hung one kept back hold_ms."""
    mock_server._store["data"] = {}
    hits = [0]
    parked = {}  # ordinal of the request -> its route

    def _answer(route, _request):
        hits[0] += 1
        verdict = answers(hits[0])
        if verdict == "hang":
            parked[hits[0] - 1] = route  # never fulfilled: a hung request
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
    # S144-U-659 (RM-1506): the matcher is written at the call site.
    page.route("**/api/personal-build**", _answer)
    page.route("**/api/state", lambda route, _request: route.abort())
    page.goto(mock_server.url + _QUERY,
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("(part) => window.__rcAsked(part) >= 1", arg=_ROUTE,
                           timeout=15_000)
    settle_answers(page, _ROUTE, parked)
    return ctx, page, hits, parked, errors


def _close(ctx, page):
    try:
        page.unroute_all(behavior="ignoreErrors")
        page.close()
    finally:
        ctx.close()


def _advance(page, ms, parked):
    # 1 s slices, so each timer's promise chain settles before the next one
    # is due.
    for _ in range(ms // 1000):
        page.clock.run_for(1000)
        settle_answers(page, _ROUTE, parked, quiet_ms=20)
    settle_answers(page, _ROUTE, parked)


def _run(mock_server, pw_browser, first, steps, hold_ms=0):
    """First ask answered `first`, every later ask good. Returns (reads,
    paint): the hit count after load and after each clock step, and the
    card's first row text at the end (None while hidden)."""
    ctx, page, hits, parked, errors = _open(
        mock_server, pw_browser, lambda n: first if n == 1 else "ok", hold_ms)
    reads = [hits[0]]
    try:
        for step in steps:
            _advance(page, step, parked)
            reads.append(hits[0])
        paint = page.evaluate(_PAINT)
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    return reads, paint


_FIRSTS = ("fail", "neterr", "hang", "transient", "fail-held")
_HOLDS = pytest.mark.parametrize("hold_ms", [0, _HOLD_MS],
                                 ids=["at_once", "held"])
_WANT = "Infinity Edge"


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, first):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if first not in measured:
        try:
            verdict, _, held = first.partition("-")
            measured[first] = _run(mock_server, pw_browser, verdict,
                                   steps=(5_000, 30_000),
                                   hold_ms=_HOLD_MS if held else 0)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[first] = exc
    if isinstance(measured[first], Exception):
        raise measured[first]
    return measured[first]


@pytest.mark.parametrize("first", _FIRSTS)
def test_a_failed_hung_or_transient_first_answer_is_held_off(
        measured, mock_server, pw_browser, first):
    reads, _paint = _get(measured, mock_server, pw_browser, first)
    assert reads[0] == 1, reads
    assert reads[1] == 1, (
        f"{first}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("first", _FIRSTS)
def test_the_champion_is_asked_again_and_paints_without_a_draft_change(
        measured, mock_server, pw_browser, first):
    reads, paint = _get(measured, mock_server, pw_browser, first)
    assert reads[2] == 2, (
        f"{first}: expected exactly one re-ask by 35 s: {reads}")
    assert paint is not None and paint.startswith(_WANT), (first, paint)


@_HOLDS
def test_a_failed_ask_nudges_its_own_caller_once(
        mock_server, pw_browser, hold_ms):
    """Champ select also renders again for its other panels, so the case
    above passes with this card's own nudge taken out. Here the caller is
    the test and the champion is one the page never asks for."""
    ctx, page, hits, parked, errors = _open(
        mock_server, pw_browser, lambda n: "ok" if n == 1 else "fail", hold_ms)
    try:
        page.evaluate("""async () => {
          const m = await import('/js/panels/personal_build.js');
          window.__s144q524Nudges = 0;
          m.fetchPersonalBuild('Talon', 'sr',
                               () => { window.__s144q524Nudges += 1; });
        }""")
        settle_answers(page, _ROUTE, parked)
        reads = [(hits[0], page.evaluate("window.__s144q524Nudges"))]
        for ms in (5_000, 15_000, 20_000):
            _advance(page, ms, parked)
            reads.append((hits[0], page.evaluate("window.__s144q524Nudges")))
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    assert reads == [(2, 0), (2, 0), (2, 1), (2, 1)], reads


@_HOLDS
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, hold_ms):
    reads, paint = _run(mock_server, pw_browser, "ok", steps=(25_000,),
                        hold_ms=hold_ms)
    assert reads == [1, 1], reads
    assert paint is not None and paint.startswith(_WANT), paint


@_HOLDS
def test_a_refresh_meeting_a_transient_answer_keeps_the_cached_build(
        mock_server, pw_browser, hold_ms):
    """Past the 5 min TTL the module asks again (here asked directly from
    the page's own module instance, since a quiet champ select renders only
    on an LCU change); a transient 200 on that refresh must leave the
    cached build in place, not replace it with the empty shell."""
    ctx, page, hits, parked, errors = _open(
        mock_server, pw_browser, lambda n: "ok" if n == 1 else "transient",
        hold_ms)
    try:
        assert hits[0] == 1, hits
        assert (page.evaluate(_PAINT) or "").startswith(_WANT)
        page.clock.run_for(5 * 60 * 1000 + 1000)
        settle_answers(page, _ROUTE, parked)
        page.evaluate("""async () => {
          const m = await import('/js/panels/personal_build.js');
          m.fetchPersonalBuild('Jinx', 'sr', () => {});
        }""")
        settle_answers(page, _ROUTE, parked)
        assert hits[0] == 2, f"the refresh was not asked: {hits[0]}"
        cached = page.evaluate("""async () => {
          const m = await import('/js/panels/personal_build.js');
          const p = m.getCachedPersonalBuild('Jinx', 'sr');
          return p ? [p.confidence, (p.items || []).length] : null;
        }""")
    finally:
        _close(ctx, page)
    assert not errors, errors[:3]
    assert cached == ["ok", len(_PERSONAL_BUILD_FIXTURE["items"])], cached
