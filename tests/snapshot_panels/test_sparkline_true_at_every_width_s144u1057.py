"""
tests/snapshot_panels/test_sparkline_true_at_every_width_s144u1057.py
S144-U-1057 (s144 uiux): the Active Match power curve and DPS-scaling charts
look the same after a window resize as on a page opened at that size.

THE DEFECT. Both charts took their viewBox from the width they were first
drawn at and stretch to the pane (preserveAspectRatio="none"). Nothing redraws
them on a resize, so lines, dashes and the peak triangles were squashed to
0.45 of their width going from 1920 to 923 px and stretched to 2.11 going from
480 to 1920 px.

THE FIX. The power curve (spike_curve.js) plots in a fixed-width box that
stretches, with the triangles outside it at a percentage of the width, so they
are never scaled. Lines in both charts keep their width with
vector-effect: non-scaling-stroke.

Synthetic values only: no game, match or player id.
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_curve_draft_elo_land_s144u610 import _CURVE

_SWEEP = {"ok": True, "champion": "Jinx", "axis": "target_armor",
          "points": [{"x": x, "dps": round(812.4 - 2.6 * x, 1)}
                     for x in range(0, 151, 30)]}
_WIDTHS = [1920, 1366, 923, 480]
# (opened at, resized to)
_MOVES = [(1920, 1366), (1920, 923), (1920, 480), (480, 1920), (923, 1366)]

_READY = """() => document.querySelector('#am-spike-curve .spk-ally')
  && document.querySelector('#csv-sugg-ds-sweep .dsw-line')"""

_SETTLE = """async () => {
  await document.fonts.ready;
  for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
}"""

_READ = r"""() => {
  const curve = document.getElementById('am-spike-curve');
  const sweep = document.getElementById('csv-sugg-ds-sweep');
  const box = curve.getBoundingClientRect();
  // Where each plotted point lands on screen, from the card's left / top.
  const onScreen = (el, host) => {
    const h = host.getBoundingClientRect(), m = el.getScreenCTM();
    return Array.from(el.points).map(p => {
      const q = p.matrixTransform(m);
      return [q.x - h.left, q.y - h.top];
    });
  };
  const thin = (el) => {
    const m = el.getScreenCTM();
    return getComputedStyle(el).vectorEffect === 'non-scaling-stroke'
      || Math.abs(m.a / m.d - 1) < 0.02;
  };
  return {
    width: box.width, height: box.height,
    sideways: curve.scrollWidth - curve.clientWidth,
    ally: onScreen(curve.querySelector('.spk-ally'), curve),
    enemy: onScreen(curve.querySelector('.spk-enemy'), curve),
    sweep: onScreen(sweep.querySelector('.dsw-line'), sweep),
    sweepWidth: sweep.querySelector('svg').getBoundingClientRect().width,
    scaled: [...curve.querySelectorAll('line, polyline'),
             ...sweep.querySelectorAll('polyline')]
      .filter(el => !thin(el)).length,
    lines: curve.querySelectorAll('line').length,
    peaks: Array.from(curve.querySelectorAll('polygon')).map(p => {
      const r = p.getBoundingClientRect();
      return {w: r.width, h: r.height, tip: r.left + r.width / 2 - box.left,
              left: r.left - box.left, right: box.right - r.right};
    }),
  };
}"""


def _open(browser, server, width, curve=None):
    server._store["data"] = {}
    ctx = browser.new_context(viewport={"width": width, "height": 900})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    for path, answer in (("/api/spike-curve*", curve or _CURVE),
                         ("/api/ds-sweep*", _SWEEP)):
        _body = json.dumps(answer)

        def _serve(route, _request, body=_body):
            route.fulfill(status=200, content_type="application/json",
                          body=body)
        page.route(f"**{path}", _serve)
    page.goto(server.url + "/?ui_mock=1&mode=sr#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=10_000)
    page.evaluate(_SETTLE)
    return ctx, page


def _shot(page):
    # The chart stands under the build list (S144-U-1110), below the fold.
    # Two equal pages can differ by a sub-pixel after a scroll, so the list is
    # taken away for the picture and the chart needs none.
    page.evaluate("() => { document.getElementById('am-build-body')"
                  ".style.display = 'none'; }")
    page.evaluate(_SETTLE)
    assert page.evaluate(
        "() => { const r = document.getElementById('am-spike-curve')"
        ".getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }")
    return page.locator("#am-spike-curve").screenshot(animations="disabled")


@pytest.fixture(scope="module")
def fresh(mock_server, pw_browser):
    """A page opened at each width: its numbers and its picture."""
    out = {}
    for width in _WIDTHS:
        ctx, page = _open(pw_browser, mock_server, width)
        out[width] = (page.evaluate(_READ), _shot(page))
        ctx.close()
    return out


def _assert_true_shape(m, where):
    assert m["lines"] >= 3, (where, "anchor: no item ticks", m["lines"])
    assert m["scaled"] == 0, (where, f"{m['scaled']} lines change width")
    assert len(m["peaks"]) == 2, (where, m["peaks"])
    for p in m["peaks"]:
        assert 5.5 <= p["w"] <= 7.0, (where, "triangle width", p)
        assert 4.5 <= p["h"] <= 6.0, (where, "triangle height", p)
        assert p["left"] >= 0 and p["right"] >= 0, (where, "cut", p)
    assert m["sideways"] <= 0, (where, m["sideways"])


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_fresh_chart_fills_its_pane(width, fresh):
    m, _ = fresh[width]
    _assert_true_shape(m, width)
    for line in (m["ally"], m["enemy"]):
        assert abs(line[0][0] - 4) < 0.6, (width, line[0])
        assert abs(line[-1][0] - (m["width"] - 4)) < 0.6, (width, line[-1])
    # Each triangle points at its own peak minute.
    for peak, line, minute in zip(
            m["peaks"], (m["ally"], m["enemy"]), (33, 32), strict=True):
        assert abs(peak["tip"] - line[minute][0]) < 0.6, (width, peak)


@pytest.mark.parametrize(("start", "end"), _MOVES)
def test_a_resized_chart_is_the_fresh_chart(
        start, end, fresh, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, start)
    page.set_viewport_size({"width": end, "height": 900})
    page.evaluate(_SETTLE)
    m, shot = page.evaluate(_READ), _shot(page)
    ctx.close()
    want, want_shot = fresh[end]
    assert m["width"] == want["width"] and m["height"] == want["height"]
    _assert_true_shape(m, (start, end))
    for key in ("ally", "enemy", "sweep"):
        for got, exp in zip(m[key], want[key], strict=True):
            # The sweep keeps 4 units of its own drawn width as side room.
            room = 5.0 if key == "sweep" else 0.1
            assert abs(got[0] - exp[0]) <= room, (key, got, exp)
            assert abs(got[1] - exp[1]) <= 0.1, (key, got, exp)
    assert shot == want_shot, (start, end, "the power curve looks different")


@pytest.mark.parametrize("width", [1920, 480])
def test_a_peak_at_either_end_is_whole(width, mock_server, pw_browser):
    ends = {**_CURVE, "peaks": {"ally": 0, "enemy": 40}}
    ctx, page = _open(pw_browser, mock_server, width, ends)
    m = page.evaluate(_READ)
    ctx.close()
    _assert_true_shape(m, width)
    assert abs(m["peaks"][0]["tip"] - 4) < 0.6, m["peaks"]
    assert abs(m["peaks"][1]["tip"] - (m["width"] - 4)) < 0.6, m["peaks"]
