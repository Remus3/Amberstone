"""
tests/snapshot_panels/test_spike_curve_revalidate_land_s144u614.py
S144-U-614 (s144 uiux): the Active Match power-curve sparkline repaints the
moment a stale-while-revalidate answer lands, without waiting for another
state envelope.

THE DEFECT. web/js/panels/spike_curve.js getCachedSpikeCurve serves a reply
older than its 5-minute TTL (no flash to the placeholder) and starts a
background revalidation, but that revalidation called
fetchSpikeCurve(..., null). The fresh answer sat in the cache and painted
nothing until a later render tick asked again (the SSE stream gate drops an
identical envelope; a quiet stream or the ui_mock page sends none), so the
sparkline kept drawing the old lineup curve. S144-U-610 wired the cold
fetch's onLand; the revalidation was the one fetch left without it (named
in the S144-U-613 cycle report as the next candidate).

THE FIX. getCachedSpikeCurve takes an optional onLand and hands it to the
revalidation fetch; active_match.js passes the same replay
(_amCurveReplay) it already gives the cold fetch.

Headless: the sr ui_mock fixture (10 players). No state tick follows the
fixture's render (the WS is stubbed, the mock SSE sends one envelope and the
/api/state poll is refused). The page clock (Date.now) is shifted by an
init-script offset. Answer A paints first; the clock then moves past the
TTL and one rc:champs-ready replay re-runs the strip, which serves A stale
and asks again. That second answer (B, a different curve) is HELD until the
strip has stayed unchanged for a while, then released.
"""
import json
import time
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_JS = _REPO / "web" / "js" / "panels" / "active_match.js"
_SPK = _REPO / "web" / "js" / "panels" / "spike_curve.js"

_STEADY_MS = 2500
# spike_curve.js _CURVE_TTL_MS is 5 minutes; shift a little past it.
_SHIFT_MS = 5 * 60 * 1000 + 5_000
_QUERY = "/?ui_mock=1&mode=sr#active-match"


def _curve(base_ally, slope_ally, base_enemy, slope_enemy, peaks):
    # The /api/spike-curve success shape (dashboard/routes_spike_curve.py:
    # 41 per-minute points per team, peaks = first minute past 85 percent).
    return {
        "ok": True,
        "mode": "SR",
        "ally": [{"minute": m, "power": round(base_ally + slope_ally * m, 4)}
                 for m in range(41)],
        "enemy": [{"minute": m,
                   "power": round(base_enemy + slope_enemy * m, 4)}
                  for m in range(41)],
        "peaks": peaks,
    }


_CURVE_A = _curve(10.0, 2.2, 14.0, 1.6, {"ally": 33, "enemy": 32})
# B crosses A: the enemy now out-scales the ally side, so both polylines
# and both peak triangles move.
_CURVE_B = _curve(18.0, 1.1, 8.0, 2.6, {"ally": 30, "enemy": 35})

_CLOCK = """
(() => {
  const real = Date.now.bind(Date);
  window.__rcNowShift = 0;
  Date.now = () => real() + window.__rcNowShift;
})();
"""

_READ = """() => {
  const c = document.getElementById('am-spike-curve');
  const pts = (cls) => {
    const el = c ? c.querySelector('polyline.' + cls) : null;
    return el ? (el.getAttribute('points') || '') : '';
  };
  return {
    state: c ? (c.dataset.spkState || '') : null,
    display: c ? c.style.display : null,
    ally: pts('spk-ally'),
    enemy: pts('spk-enemy'),
  };
}"""

_SIG = """() => {
  const c = document.getElementById('am-spike-curve');
  return c ? c.innerHTML : '';
}"""


def _steady(page, deadline):
    last, since = page.evaluate(_SIG), time.monotonic()
    while (time.monotonic() - since) * 1000 < _STEADY_MS:
        assert time.monotonic() < deadline, "the strip never went steady"
        page.wait_for_timeout(250)
        cur = page.evaluate(_SIG)
        if cur != last:
            last, since = cur, time.monotonic()


@pytest.fixture(scope="module")
def measured(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_CLOCK)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    held: list = []
    asked = {"curve": 0}

    def _spike(route, _request):
        asked["curve"] += 1
        if asked["curve"] == 1:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_CURVE_A))
        else:
            held.append(route)

    # String-glob matcher, one call (RM-1506).
    page.route("**/api/spike-curve*", _spike)
    # A quiet stream: the HTTP fallback poll would re-run renderActiveMatch
    # every 2 s from 4 s on and hide the gap behind one envelope's lag.
    page.route("**/api/state", lambda route, _request: route.abort())
    out = {}
    try:
        t0 = time.monotonic()
        page.goto(mock_server.url + _QUERY, wait_until="domcontentloaded",
                  timeout=15_000)
        page.wait_for_function(
            "() => { const c = document.getElementById('am-spike-curve');"
            " return !!c && c.dataset.spkState === 'ready'; }",
            timeout=12_000,
        )
        _steady(page, t0 + 20)
        out["a"] = page.evaluate(_READ)
        out["asked_a"] = asked["curve"]
        # Past the TTL, then one replay of the strip: it serves A stale and
        # revalidates (the held request).
        page.evaluate(f"() => {{ window.__rcNowShift = {_SHIFT_MS}; }}")
        page.evaluate(
            "() => document.dispatchEvent(new CustomEvent('rc:champs-ready'))")
        _steady(page, t0 + 30)
        out["stale"] = page.evaluate(_READ)
        out["asked_stale"] = asked["curve"]
        out["held"] = len(held)
        for route in held:
            route.fulfill(status=200, content_type="application/json",
                          body=json.dumps(_CURVE_B))
        try:
            page.wait_for_function(
                "(a) => { const c = document.getElementById('am-spike-curve');"
                " const p = c && c.querySelector('polyline.spk-ally');"
                " return !!p && p.getAttribute('points') !== a; }",
                arg=out["a"]["ally"], timeout=6_000,
            )
        except Exception:  # noqa: BLE001 - read below; the tests judge it
            pass
        page.wait_for_timeout(300)
        out["after"] = page.evaluate(_READ)
        out["asked_after"] = asked["curve"]
        # B rendered directly, as the reference markup of a fresh paint.
        out["b_ref"] = page.evaluate(
            """(b) => import('/js/panels/spike_curve.js').then((m) => {
              const el = document.createElement('div');
              el.id = 'am-spike-curve-ref';
              el.style.width = document.getElementById('am-spike-curve')
                .clientWidth + 'px';
              document.body.appendChild(el);
              m.renderSpikeCurve(el, b.ally, b.enemy, b.peaks, null, {});
              const pts = (cls) => {
                const p = el.querySelector('polyline.' + cls);
                return p ? (p.getAttribute('points') || '') : '';
              };
              const r = { ally: pts('spk-ally'), enemy: pts('spk-enemy') };
              el.remove();
              return r;
            })""",
            _CURVE_B,
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def test_premise_answer_a_painted_then_the_stale_hit_asked_again(measured):
    a = measured["a"]
    assert measured["asked_a"] == 1, measured
    assert a["state"] == "ready", a
    assert a["display"] != "none", a
    assert a["ally"] and a["enemy"], a
    # The stale hit kept A on screen (no flash) and revalidated once; that
    # request is held, so nothing has repainted yet.
    stale = measured["stale"]
    assert measured["asked_stale"] == 2, measured
    assert measured["held"] == 1, measured
    assert stale == a, (stale, a)


def test_premise_b_draws_a_different_curve(measured):
    ref = measured["b_ref"]
    assert ref["ally"] and ref["enemy"], ref
    assert ref["ally"] != measured["a"]["ally"], ref
    assert ref["enemy"] != measured["a"]["enemy"], ref


def test_the_revalidated_answer_paints_without_another_tick(measured):
    after = measured["after"]
    ref = measured["b_ref"]
    assert after["state"] == "ready", after
    assert after["ally"] != measured["a"]["ally"], (
        "the stale curve A is still drawn after the fresh answer landed")
    # The x scale reads the mount width; the reference mount copies it.
    assert after["ally"] == ref["ally"], (after, ref)
    assert after["enemy"] == ref["enemy"], (after, ref)
    # The landing repainted; it did not ask again.
    assert measured["asked_after"] == 2, measured


def test_source_the_revalidation_carries_the_callers_on_land():
    spk = _SPK.read_text(encoding="utf-8")
    assert ("export function getCachedSpikeCurve("
            "allyIds, enemyIds, mode, onLand)") in spk
    assert "fetchSpikeCurve(allyIds, enemyIds, mode, null)" not in spk
    js = _JS.read_text(encoding="utf-8")
    assert ("getCachedSpikeCurve(allyIds, enemyIds, spkMode, "
            "_amCurveReplay)") in js
