"""
tests/snapshot_panels/test_curve_draft_elo_land_s144u610.py
S144-U-610 (s144 uiux): the Active Match power-curve sparkline and the
draft-elo chip paint the moment their answer lands, and the moment the
champion index lands, without waiting for another state envelope.

THE DEFECT. web/js/panels/active_match.js _renderSpikeCurveFromCtx and
_renderDraftEloFromCtx fetched their answers with onLand=null
(fetchSpikeCurve(..., null), fetchDraftElo(..., null, null)), so a landed
/api/spike-curve or /api/draft-elo answer sat in the cache and painted
nothing until a later, CHANGED state envelope re-ran renderActiveMatch (the
SSE stream gate drops an identical one; a quiet stream or the ui_mock page
sends none). Both strips also bail to the empty shell while the champion
index (CHAMPS.byId, /data/champions_index.json, announced by
rc:champs-ready) has not landed, and active_match.js had no rc:champs-ready
listener, so a render that beat the index kept the empty shell the same way.
Named as S144-U-609 FUTURE (b).

THE FIX. active_match.js keeps each strip's newest ctx, re-runs the strip
render from it on rc:champs-ready (wired once) and passes that replay as the
fetch's onLand.

Headless: the sr ui_mock fixture (10 players, Jinx on ORDER). No state tick
follows the fixture's render (the WS is stubbed, the mock SSE sends one
envelope and the /api/state poll is refused). Case "answers": the two
answers are HELD until both strips have stayed unchanged for a while, then
released. Case "champs": the champion index is HELD the same way while the
answers are served at once.
"""
import json
import time
from pathlib import Path

import pytest

from tests._timing_budget import fleet_test_guard
from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"

_STEADY_MS = 2500
_RELEASE_BY_S = 12.0

# The /api/spike-curve success shape (dashboard/routes_spike_curve.py: 41
# per-minute points per team, peaks = first minute past 85 percent of max).
_CURVE = {
    "ok": True,
    "mode": "SR",
    "ally": [{"minute": m, "power": round(10.0 + 2.2 * m, 4)}
             for m in range(41)],
    "enemy": [{"minute": m, "power": round(14.0 + 1.6 * m, 4)}
              for m in range(41)],
    "peaks": {"ally": 33, "enemy": 32},
}

# The /api/draft-elo ?breakdown=1 success shape
# (dashboard/routes_draft_elo.py), trimmed to the keys draft_elo.js reads.
_ELO = {
    "ok": True,
    "team_score": 31.0,
    "predicted_wr": 0.61,
    "sample": {"min_solo": 42, "min_pair": 8, "min_matchup": 3},
    "top_contributions": [],
}

# HELD = which requests wait for the release; the rest are answered at once.
_CASES = [
    ("answers", ("curve", "elo")),
    ("champs", ("champs",)),
]
_IDS = [c[0] for c in _CASES]
_QUERY = "/?ui_mock=1&mode=sr#active-match"

_READ = """() => {
  const c = document.getElementById('am-spike-curve');
  const d = document.getElementById('am-draft-elo');
  return {
    curve: c ? (c.dataset.spkState || '') : null,
    curveLines: c ? c.querySelectorAll('polyline.spk-ally, polyline.spk-enemy').length : 0,
    curveDisplay: c ? c.style.display : null,
    elo: d ? (d.dataset.deState || '') : null,
    eloWr: d ? ((d.querySelector('.de-wr') || {}).textContent || '') : '',
    eloDisplay: d ? d.style.display : null,
  };
}"""

_SIG = """() => {
  const c = document.getElementById('am-spike-curve');
  const d = document.getElementById('am-draft-elo');
  return (c ? c.innerHTML : '') + '|' + (d ? d.innerHTML : '');
}"""

_BOTH_READY = """() => {
  const c = document.getElementById('am-spike-curve');
  const d = document.getElementById('am-draft-elo');
  return !!c && !!d && c.dataset.spkState === 'ready'
    && d.dataset.deState === 'ready';
}"""


@pytest.fixture(scope="module")
def measured():
    return {}


def _measure(mock_server, pw_browser, case):
    _name, hold = case
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: list = []
    asked = {"curve": 0, "elo": 0, "champs": 0}

    def _answer(kind, body):
        def _h(route, _request):
            asked[kind] += 1
            if kind in hold:
                held.append((route, body))
            elif body is None:
                route.continue_()
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(body))
        return _h

    # String-glob matchers, one call each (RM-1506).
    page.route("**/api/spike-curve*", _answer("curve", _CURVE))
    page.route("**/api/draft-elo*", _answer("elo", _ELO))
    page.route("**/data/champions_index.json*", _answer("champs", None))
    # A quiet stream: the HTTP fallback poll would re-run renderActiveMatch
    # every 2 s from 4 s on and hide the gap behind one envelope's lag.
    page.route("**/api/state", lambda route, _request: route.abort())
    out = {}
    try:
        t0 = time.monotonic()
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').dataset.amState"
            " === 'live'",
            timeout=10_000,
        )
        last, since = page.evaluate(_SIG), time.monotonic()
        while (time.monotonic() - since) * 1000 < _STEADY_MS:
            assert time.monotonic() - t0 < min(
                    fleet_test_guard.budget(_RELEASE_BY_S - 1), _RELEASE_BY_S - 1), (
                "the strips never went steady before the release deadline")
            page.wait_for_timeout(250)
            cur = page.evaluate(_SIG)
            if cur != last:
                last, since = cur, time.monotonic()
        out["held"] = len(held)
        out["asked_before"] = dict(asked)
        out["champs_ready_before"] = page.evaluate(
            "() => import('/js/lib/items_index.js')"
            ".then((m) => !!m.CHAMPS.ready)")
        out["before"] = page.evaluate(_READ)
        out["released_at_s"] = time.monotonic() - t0
        for route, body in held:
            if body is None:
                route.continue_()
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(body))
        try:
            page.wait_for_function(_BOTH_READY, timeout=6_000)
        except Exception:  # noqa: BLE001 - read below; the tests judge it
            pass
        page.wait_for_timeout(300)
        out["champs_ready_after"] = page.evaluate(
            "() => import('/js/lib/items_index.js')"
            ".then((m) => !!m.CHAMPS.ready)")
        out["asked_after"] = dict(asked)
        out["after"] = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _get(measured, mock_server, pw_browser, case):
    # A failed measurement is kept too, so a red case costs one page load,
    # not one wait per test.
    if case not in measured:
        try:
            measured[case] = _measure(mock_server, pw_browser, case)
        except Exception as exc:  # noqa: BLE001 - re-raised per test below
            measured[case] = exc
    if isinstance(measured[case], Exception):
        raise measured[case]
    return measured[case]


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_premise_the_strips_rendered_before_the_release(
        case, measured, mock_server, pw_browser):
    name, hold = case
    got = _get(measured, mock_server, pw_browser, case)
    assert got["released_at_s"] < _RELEASE_BY_S, got["released_at_s"]
    before = got["before"]
    # Both strips are shown in sr and drew their empty shell, not nothing.
    assert before["curve"] == "empty", before
    assert before["elo"] == "empty", before
    assert before["curveDisplay"] != "none", before
    assert before["eloDisplay"] != "none", before
    if name == "answers":
        # Never vacuous: both answers were asked for and are held.
        assert got["champs_ready_before"] is True, got
        assert got["asked_before"]["curve"] >= 1, got
        assert got["asked_before"]["elo"] >= 1, got
        assert got["held"] == got["asked_before"]["curve"] + got[
            "asked_before"]["elo"], got
    else:
        # The index was asked for and held; with no index no lineup
        # resolves, so neither answer was asked for yet.
        assert got["champs_ready_before"] is False, got
        assert got["asked_before"]["champs"] >= 1, got
        assert got["held"] >= 1, got
        assert got["asked_before"]["curve"] == 0, got
        assert got["asked_before"]["elo"] == 0, got


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_curve_paints_once_its_inputs_land(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    after = got["after"]
    assert got["champs_ready_after"] is True, got
    assert got["asked_after"]["curve"] >= 1, got
    assert after["curve"] == "ready", after
    assert after["curveLines"] == 2, after


@pytest.mark.parametrize("case", _CASES, ids=_IDS)
def test_the_draft_elo_chip_paints_once_its_inputs_land(
        case, measured, mock_server, pw_browser):
    got = _get(measured, mock_server, pw_browser, case)
    after = got["after"]
    assert got["asked_after"]["elo"] >= 1, got
    assert after["elo"] == "ready", after
    assert after["eloWr"] == "61%", after


def test_source_active_match_listens_for_the_champion_index():
    js = _JS.read_text(encoding="utf-8")
    assert 'addEventListener("rc:champs-ready"' in js
