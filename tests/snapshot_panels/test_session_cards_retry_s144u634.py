"""
tests/snapshot_panels/test_session_cards_retry_s144u634.py
S144-U-634 (s144 uiux): the Session view's three self-fetching cards - SHOULD
I QUEUE (web/js/panels/session_hygiene.js renderSessionHygiene, GET
/api/session-hygiene), PLAYSTYLE (web/js/panels/playstyle_labels.js
renderPlaystyleLabels, GET /api/playstyle-labels) and PATCH
(web/js/panels/patch_impact.js renderPatchImpact, GET /api/patch-impact) -
recover from a failed or hung answer while the operator stays on the view.

Before: each module set a module-wide in-flight flag and cleared it only
when the request answered, and main.js renders the three cards only when
the Session view is activated, so
  (a) a request that never answered pinned the flag for the page life: the
      card stayed hidden on this visit and on every later visit (each later
      activation returned at the flag);
  (b) a failed answer (a non-2xx, a network error) painted "... unavailable."
      and asked nobody to render again, so the card stayed degraded until
      the operator left the view and came back.
Now the three run through web/js/lib/guarded_fetch.js (S144-U-633): a
request settles as failed after 15 s (aborted) and paints the degraded
line, the card is held off for 15 s, then asks again on its own, at most
3 times in a row.

Drive path: /#session for SHOULD I QUEUE (the live route; the ?ui_mock=1
path reads session.json, which the Session view itself also fetches) and
/?ui_mock=1#session for PLAYSTYLE and PATCH (they fetch their live route on
both paths). /api/state is refused and time moves with Playwright's clock.
Text-first: hit counts, the card's hidden flag and its caption / degraded
line. No pixels. Synthetic payloads only (RM-906).
S144-Q-524: every step waits for the answers it asked for, not a fixed time,
and each test also runs with every answer kept back 1500 ms ("held").
One forced render inside the back-off must ask nothing.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB

_HOLD_MS = 1500
_ROOT = Path(__file__).resolve().parents[2]


def _hygiene_body():
    path = _ROOT / "web" / "data" / "ui_mock" / "session.json"
    return json.loads(path.read_text(encoding="utf-8"))["session_hygiene"]


# Synthetic champions (DDragon champion ids / names, no game, match or
# player id anywhere).
_PLAYSTYLE = {
    "ok": True, "n": 151, "overall_wr": 0.55,
    "baseline": {"kills": 6.2, "deaths": 5.1, "assists": 7.4,
                 "kda_ratio": 2.66},
    "champions": [{
        "champion_id": 18, "champion_name": "Tristana", "games": 151,
        "wins": 90, "wr": 0.5948, "kda_cv": 0.799,
        "labels": [{"tag": "high-variance",
                    "verdict": "coinflip games - swings hard",
                    "basis": "kda_cv", "value": 0.799}],
    }],
}

_PATCH = {
    "ok": True, "mode": "ranked", "old_patch": "16.13.1",
    "new_patch": "16.14.1", "n_matches": 81, "changed_items": 1,
    "reason": None,
    "champions": [{
        "champion_id": 222, "champion": "Jinx", "name": "Jinx",
        "games": 81, "wins": 53, "winrate": 65.1, "play_share": 4.0,
        "change_count": 1,
        "champion_changes": [{"field": "stats.attackdamage", "old": 59,
                              "new": 57}],
        "ability_changes": [], "build_changes": [], "item_changes": [],
    }],
}

_CARDS = {
    "hygiene": {
        "query": "/#session", "api": "session-hygiene*",
        "mount": "session-hygiene-card", "caption": ".sh-caption",
        "body": None,
        "render": ["session_hygiene", "renderSessionHygiene"],
    },
    "playstyle": {
        "query": "/?ui_mock=1#session", "api": "playstyle-labels*",
        "mount": "playstyle-labels-card", "caption": ".pl-caption",
        "body": _PLAYSTYLE,
        "render": ["playstyle_labels", "renderPlaystyleLabels"],
    },
    "patch": {
        "query": "/?ui_mock=1#session", "api": "patch-impact*",
        "mount": "patch-impact-card", "caption": ".pi-caption",
        "body": _PATCH,
        "render": ["patch_impact", "renderPatchImpact"],
    },
}

# What the card shows: "hidden", "loading" (S144-U-1099), "degraded" (its "... unavailable." line),
# "good" (the painted card's caption) or "other".
_PAINT = """([mount, caption]) => {
  const h = document.getElementById(mount);
  if (!h) return 'absent';
  if (h.hidden) return 'hidden';
  if (h.getAttribute('aria-busy') === 'true') return 'loading';
  if (/unavailable/.test(h.textContent)) return 'degraded';
  if (h.querySelector(caption)) return 'good';
  return 'other';
}"""

# What main.js does when the Session view is opened again.
_RENDER = """async ([mod, fn]) => {
  const m = await import(`/js/panels/${mod}.js`);
  m[fn]();
}"""


def _run(mock_server, pw_browser, card, first, steps, hold_ms=0):
    """Open the Session view with the card's route answered `first` ("ok" |
    "fail" | "neterr" | "hang") on the first ask and good after, every
    answer but a hung one kept back hold_ms. Move the clock by each step (ms),
    render once more after the first, and read the hit count and the card's
    paint after each. Returns a list of (hits, paint)."""
    spec = _CARDS[card]
    body = spec["body"] if spec["body"] is not None else _hygiene_body()
    mock_server._store["data"] = {}
    hits = [0]
    parked = {}  # ordinal of the request -> its route
    part = f"/api/{spec['api'][:-1]}"

    def _answer(route, _request):
        hits[0] += 1
        verdict = first if hits[0] == 1 else "ok"
        if verdict == "hang":
            parked[hits[0] - 1] = route  # a hung request
            return
        if hold_ms:
            page.wait_for_timeout(hold_ms)
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # S144-U-659 (RM-1506): an f-string matcher, never a bare subscript;
    # "api" is the tail of the glob "**/api/<tail>".
    page.route(f"**/api/{spec['api']}", _answer)
    page.route("**/api/state", lambda route, _request: route.abort())
    reads = []
    arg = [spec["mount"], spec["caption"]]
    try:
        page.goto(mock_server.url + spec["query"],
                  wait_until="domcontentloaded", timeout=15_000)
        for _ in range(150):
            if hits[0] >= 1:
                break
            page.wait_for_timeout(100)
        settle_answers(page, part, parked)
        reads.append((hits[0], page.evaluate(_PAINT, arg)))
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                settle_answers(page, part, parked, quiet_ms=20)
            settle_answers(page, part, parked)
            if not reads[1:]:
                page.evaluate(_RENDER, spec["render"])
                settle_answers(page, part, parked)
            reads.append((hits[0], page.evaluate(_PAINT, arg)))
    finally:
        close_watched(ctx, page, list(parked.values()))
    assert not errors, errors[:3]
    return reads


_CASES = [(c, k, h) for c in ("hygiene", "playstyle", "patch")
          for k in ("fail", "neterr", "hang") for h in (0, _HOLD_MS)]
_CASE_IDS = [f"{c}-{k}-held" if h else f"{c}-{k}" for c, k, h in _CASES]


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, case):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if case not in measured:
        card, first, hold_ms = case
        try:
            measured[case] = _run(mock_server, pw_browser, card, first,
                                  steps=(5_000, 30_000), hold_ms=hold_ms)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=_CASE_IDS)
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, case):
    reads = _get(measured, mock_server, pw_browser, case)
    assert reads[0][0] == 1, reads
    assert reads[1][0] == 1, (
        f"{case}: asked again inside the 15 s window: {reads}")
    # A failed answer still says so at once; a hung one is not yet failed.
    waiting = "loading" if case[0] == "hygiene" else "hidden"
    want = waiting if case[1] == "hang" else "degraded"
    assert reads[1][1] == want, (case, reads)


@pytest.mark.parametrize("case", _CASES, ids=_CASE_IDS)
def test_the_card_asks_again_and_paints_without_a_revisit(
        measured, mock_server, pw_browser, case):
    reads = _get(measured, mock_server, pw_browser, case)
    assert reads[2] == (2, "good"), (
        f"{case}: expected exactly one re-ask and a painted card by 35 s: "
        f"{reads}")


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
@pytest.mark.parametrize("card", ["hygiene", "playstyle", "patch"])
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, card, hold_ms):
    reads = _run(mock_server, pw_browser, card, "ok", steps=(25_000,),
                 hold_ms=hold_ms)
    assert reads == [(1, "good"), (1, "good")], reads
