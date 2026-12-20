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
S144-Q-524: every step waits for the answer it asked for, not a fixed time,
the "held" cases keep each answer back 1500 ms, and one forced render inside
the back-off must ask nothing.
"""
import contextlib
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    close_watched,
    render_champ_select,
    settle_answers,
)
from tests.snapshot_panels.conftest import _WS_STUB

_HOLD_MS = 1500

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


def _render_elo(page):
    """Make Active Match draw the chip once more from the payload it has, the
    way a landed champion index does (the listener draws in this call)."""
    page.evaluate(
        "document.dispatchEvent(new CustomEvent('rc:champs-ready'))")


_PANELS = {
    "score": {
        "query": "/?ui_mock=1&mode=sr#champ-select",
        "api": "draft-score**",
        "body": _SCORE,
        "render": render_champ_select,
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
        "render": _render_elo,
        "paint": """() => {
          const d = document.getElementById('am-draft-elo');
          if (!d || d.dataset.deState !== 'ready') return null;
          const w = d.querySelector('.de-wr');
          return w ? w.textContent.trim() : '';
        }""",
        "want": "61%",
    },
}


@contextlib.contextmanager
def _open(mock_server, pw_browser, panel, answer, hold_ms):
    """The panel's page with its route's nth ask answered by answer(n) ->
    "ok" | "fail" | "neterr" | "hang", every answer but a hung one kept back
    hold_ms, once the first ask is settled. Yields (page, hits, settle,
    advance): advance(ms) moves the clock and waits for the answers."""
    spec = _PANELS[panel]
    part = f"/api/{spec['api'][:-2]}"
    mock_server._store["data"] = {}
    hits = [0]
    parked = {}

    def _answer(route, _request):
        hits[0] += 1
        verdict = answer(hits[0])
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
                      body=json.dumps(spec["body"]))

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

    def _settle(quiet_ms=100):
        settle_answers(page, part, parked, quiet_ms)

    def _advance(ms):
        # 1 s slices, so each timer's promise chain settles before the next
        # one is due.
        for _ in range(ms // 1000):
            page.clock.run_for(1000)
            _settle(quiet_ms=20)
        _settle()

    try:
        page.goto(mock_server.url + spec["query"],
                  wait_until="domcontentloaded", timeout=15_000)
        for _ in range(150):
            if hits[0] >= 1:
                break
            page.wait_for_timeout(100)
        _settle()
        yield page, hits, _settle, _advance
    finally:
        close_watched(ctx, page, list(parked.values()))
    assert not errors, errors[:3]


def _run(mock_server, pw_browser, panel, first, steps, hold_ms=0):
    """Answer the panel's first ask `first` and every later one good, move
    the clock by each step (ms), render once more after the first, and read
    the hit count after each. Returns (reads, paint)."""
    spec = _PANELS[panel]
    with _open(mock_server, pw_browser, panel,
               lambda n: first if n == 1 else "ok", hold_ms) as opened:
        page, hits, settle, advance = opened
        reads = [hits[0]]
        for step in steps:
            advance(step)
            if not reads[1:]:
                spec["render"](page)
                settle()
            reads.append(hits[0])
        return reads, page.evaluate(spec["paint"])


_CASES = [(p, k, h) for p in ("score", "elo") for k in ("fail", "neterr", "hang")
          for h in (0, _HOLD_MS)]
_CASE_IDS = [f"{p}-{k}-held" if h else f"{p}-{k}" for p, k, h in _CASES]


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, case):
    # One page load per case, kept even when it raised, so a red case costs
    # one load, not one per test.
    if case not in measured:
        panel, first, hold_ms = case
        try:
            measured[case] = _run(mock_server, pw_browser, panel, first,
                                  steps=(5_000, 30_000), hold_ms=hold_ms)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=_CASE_IDS)
def test_a_failed_or_hung_first_answer_is_held_off(
        measured, mock_server, pw_browser, case):
    reads, _paint = _get(measured, mock_server, pw_browser, case)
    assert reads[0] == 1, reads
    assert reads[1] == 1, (
        f"{case}: asked again inside the 15 s window: {reads}")


@pytest.mark.parametrize("case", _CASES, ids=_CASE_IDS)
def test_the_key_is_asked_again_and_paints_without_a_draft_change(
        measured, mock_server, pw_browser, case):
    reads, paint = _get(measured, mock_server, pw_browser, case)
    assert reads[2] == 2, (
        f"{case}: expected exactly one re-ask by 35 s: {reads}")
    assert paint == _PANELS[case[0]]["want"], (case, paint)


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
def test_a_failed_score_ask_nudges_its_own_caller_once(
        mock_server, pw_browser, hold_ms):
    """Champ select also renders again for its other panels, so the score
    cases above pass with this card's own nudge taken out. Here the caller
    is the test and the draft is one the page never asks for."""
    nudges = "window.__s144q524Nudges"
    with _open(mock_server, pw_browser, "score",
               lambda n: "ok" if n == 1 else "fail", hold_ms) as opened:
        page, hits, settle, advance = opened
        page.evaluate("""async () => {
          const m = await import('/js/panels/draft_score.js');
          window.__s144q524Nudges = 0;
          m.fetchDraftScore([1, 2, 3, 4, 5], null, null,
                            () => { window.__s144q524Nudges += 1; });
        }""")
        settle()
        reads = [(hits[0], page.evaluate(nudges))]
        for ms in (5_000, 15_000, 20_000):
            advance(ms)
            reads.append((hits[0], page.evaluate(nudges)))
    assert reads == [(2, 0), (2, 0), (2, 1), (2, 1)], reads


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
@pytest.mark.parametrize("panel", ["score", "elo"])
def test_a_healthy_route_is_asked_once_and_paints(
        mock_server, pw_browser, panel, hold_ms):
    reads, paint = _run(mock_server, pw_browser, panel, "ok",
                        steps=(25_000,), hold_ms=hold_ms)
    assert reads == [1, 1], reads
    assert paint == _PANELS[panel]["want"], paint
