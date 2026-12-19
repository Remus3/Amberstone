"""
tests/snapshot_panels/test_draft_cards_retry_s144u633.py
S144-U-633 (s144 uiux): the Champ Select DRAFT SCORE card
(web/js/panels/draft_score.js fetchDraftScore, GET /api/draft-score) and
the Active Match draft-elo chip (web/js/panels/draft_elo.js fetchDraftElo,
GET /api/draft-elo) recover from a failed or hung answer without a draft
change.

Before: each module marked its key in flight and cleared the mark only when
the request answered, so
  (a) a request that never answered pinned its key for the page life: the
      card stayed hidden and the chip stayed on its empty shell;
  (b) a failed answer (a non-2xx, a network error) cleared the mark but
      asked nobody to render again, so on a quiet page (champ select between
      LCU changes, an Active Match stream that sends nothing new) the card
      never asked again; on a busy page every render re-asked with no
      back-off.
Now both run through web/js/lib/guarded_fetch.js: a request settles as
failed after 15 s (aborted), a failed key is held off for 15 s, then the
module asks its caller to render once more (the caller re-asks), at most 3
times in a row per key.

Drive path: the shipped ?ui_mock=1 fixtures (sr champ select: five
committed ally champions; sr active match: 10 players), both of which fetch
these two routes for real. /api/state is refused (a quiet stream: no state
tick re-renders the page), time moves with Playwright's clock. Text-first:
hit counts, the card's hidden flag, the chip's state attribute and its win
rate text. No pixels. Synthetic payloads only (RM-906).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SCORE = {
    "ok": True, "score": 54.4, "confidence": "MED", "band": [42.0, 58.0],
    "contributing": 4,
    "layers": [
        {"name": "matchup", "weight": 0.3, "sub_score": 0.5233, "n": 45,
         "trust": 0.9, "contributed": True},
        {"name": "synergy", "weight": 0.2, "sub_score": 0.5, "n": 10,
         "trust": 0.6667, "contributed": True},
        {"name": "damage_balance", "weight": 0.15, "sub_score": 0.59,
         "n": 25, "trust": 0.8333, "contributed": True},
        {"name": "scaling", "weight": 0.1, "sub_score": None, "n": 0,
         "trust": 0.0, "contributed": False},
        {"name": "base_wr", "weight": 0.25, "sub_score": 0.5764, "n": 13,
         "trust": 0.7222, "contributed": True},
    ],
}

_ELO = {
    "ok": True, "team_score": 31.0, "predicted_wr": 0.61,
    "sample": {"min_solo": 42, "min_pair": 8, "min_matchup": 3},
    "top_contributions": [],
}

_PANELS = {
    "score": {
        "query": "/?ui_mock=1&mode=sr#champ-select",
        "api": "draft-score**",
        "body": _SCORE,
        "paint": """() => {
          const h = document.getElementById('csv-draft-score');
          if (!h || h.hidden || h.hasAttribute('aria-busy')) return null;
          const s = h.querySelector('.ds-draft-score');
          return s ? s.textContent.trim() : '';
        }""",
        "want": "54.4",
    },
    "elo": {
        "query": "/?ui_mock=1&mode=sr#active-match",
        "api": "draft-elo**",
        "body": _ELO,
        "paint": """() => {
          const d = document.getElementById('am-draft-elo');
          if (!d || d.dataset.deState !== 'ready') return null;
          const w = d.querySelector('.de-wr');
          return w ? w.textContent.trim() : '';
        }""",
        "want": "61%",
    },
}


def _run(mock_server, pw_browser, panel, first, steps):
    """Open the panel's page with its route answered `first` ("ok" | "fail"
    | "neterr" | "hang") on the first ask and good after, move the clock by
    each step (ms) and read the hit count after each. Returns
    (reads, paint)."""
    spec = _PANELS[panel]
    mock_server._store["data"] = {}
    hits = [0]
    parked = []

    def _answer(route, _request):
        hits[0] += 1
        verdict = first if hits[0] == 1 else "ok"
        if verdict == "hang":
            parked.append(route)  # never fulfilled: a hung request
            return
        if verdict == "neterr":
            route.abort("failed")
            return
        if verdict == "fail":
            route.fulfill(status=503, content_type="application/json",
                          body=json.dumps({"ok": False,
                                           "error": "unavailable"}))
            return
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(spec["body"]))

    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.clock.install()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    # S144-U-659 (RM-1506): an f-string matcher, never a bare subscript;
    # "api" is the tail of the glob "**/api/<tail>".
    page.route(f"**/api/{spec['api']}", _answer)
    page.route("**/api/state", lambda route, _request: route.abort())
    reads = []
    try:
        page.goto(mock_server.url + spec["query"],
                  wait_until="domcontentloaded", timeout=15_000)
        for _ in range(150):
            if hits[0] >= 1:
                break
            page.wait_for_timeout(100)
        page.wait_for_timeout(500)
        reads.append(hits[0])
        for step in steps:
            # 1 s slices, so each timer's promise chain settles before the
            # next one is due.
            for _ in range(step // 1000):
                page.clock.run_for(1000)
                page.wait_for_timeout(20)
            page.wait_for_timeout(500)
            reads.append(hits[0])
        paint = page.evaluate(spec["paint"])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return reads, paint


_CASES = [(p, k) for p in ("score", "elo") for k in ("fail", "neterr", "hang")]


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, case):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if case not in measured:
        panel, first = case
        try:
            measured[case] = _run(mock_server, pw_browser, panel, first,
                                  steps=(5_000, 30_000))
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=[f"{p}-{k}" for p, k in _CASES])
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, case):
    reads, _paint = _get(measured, mock_server, pw_browser, case)
    assert reads[0] == 1, reads
    assert reads[1] == 1, (
        f"{case}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("case", _CASES, ids=[f"{p}-{k}" for p, k in _CASES])
def test_the_key_is_asked_again_and_paints_without_a_draft_change(
        measured, mock_server, pw_browser, case):
    reads, paint = _get(measured, mock_server, pw_browser, case)
    assert reads[2] == 2, (
        f"{case}: expected exactly one re-ask by 35 s: {reads}")
    assert paint == _PANELS[case[0]]["want"], (case, paint)


@pytest.mark.parametrize("panel", ["score", "elo"])
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, panel):
    reads, paint = _run(mock_server, pw_browser, panel, "ok",
                        steps=(25_000,))
    assert reads == [1, 1], reads
    assert paint == _PANELS[panel]["want"], paint
