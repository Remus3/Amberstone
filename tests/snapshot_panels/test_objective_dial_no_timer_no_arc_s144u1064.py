"""
tests/snapshot_panels/test_objective_dial_no_timer_no_arc_s144u1064.py
An overlay objective dial with no timer paints an empty ring (s144 lane uiux,
S144-U-1064).

The arc of a "-" dial had a zero-length dash, and round line ends paint a dot
there: a coloured spot at 12 o'clock, as if a timer had just started.

Contract: a dial whose centre reads "-" holds no arc, and hiding every arc
changes no pixel of it, in the normal theme and in High Contrast. A dial that
counts down or is up keeps its arc. The arc comes and goes with the timer.
"""
import pytest

from tests.snapshot_panels.test_objective_gauges_floor_sig_s144u616 import (
    _FIRE_TAKE,
    _RENDER,
    _open,
)
from tests.snapshot_panels.test_objective_gauges_names_s144u740 import _soul

_C = 226.19

# name: (game clock, events, {dial: (centre, arc length or None for no arc)})
_TICKS = {
    "no elder yet": (360, _FIRE_TAKE, {
        "drake": ("4:00", 0.2 * _C), "baron": ("14:00", 0.3 * _C), "elder": ("-", None)}),
    "soul": (1700, _soul(1600), {
        "drake": ("-", None), "baron": ("UP", _C), "elder": ("4:20", _C * 100 / 360)}),
    "no event data": (400, None, {
        "drake": ("-", None), "baron": ("13:20", _C / 3), "elder": ("-", None)}),
    # A junk take time gives an ETA past 99:59, which the dial prints as "-".
    "junk take time": (360, [{"name": "baron", "killer_team": "ally", "down_at_s": 1e9}], {
        "drake": ("UP", _C), "baron": ("-", None), "elder": ("-", None)}),
}

_READ = """() => Object.fromEntries(
  [...document.querySelectorAll('#am-obj-gauges .og-dial')].map((d) => {
    const arcs = [...d.querySelectorAll('.og-arc')];
    return [d.dataset.obj, {
      eta: d.querySelector('.og-eta').textContent,
      tracks: d.querySelectorAll('.og-track').length,
      arcs: arcs.map((a) => parseFloat(a.getAttribute('stroke-dasharray'))),
      cap: arcs.map((a) => getComputedStyle(a).strokeLinecap),
    }];
  }))"""


def _shots(page, dials):
    # RM-2287: hiding an arc is a 0.01 ms transition under reduced motion; the
    # shot is of the dial once it has ended.
    return {k: page.locator(f"#am-obj-gauges .og-dial[data-obj={k}]").screenshot(
                animations="disabled")
            for k in dials}


@pytest.mark.parametrize(("forced", "palette"), [
    ("none", "dark"), ("active", "dark"), ("active", "light")])
def test_a_dial_without_a_timer_paints_no_arc(forced, palette, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        page.emulate_media(forced_colors=forced, color_scheme=palette,
                           reduced_motion="reduce")
        for name, (gt, events, want) in _TICKS.items():
            page.evaluate(_RENDER, [gt, events])
            got = page.evaluate(_READ)
            assert {k: v["eta"] for k, v in got.items()} == {
                k: eta for k, (eta, _) in want.items()}, name
            painted = _shots(page, want)
            page.evaluate("""() => document.querySelectorAll('#am-obj-gauges .og-arc')
              .forEach((a) => { a.style.visibility = 'hidden'; })""")
            bare = _shots(page, want)
            for k, (_, length) in want.items():
                assert got[k]["tracks"] == 1, (name, k)
                if length is None:
                    assert painted[k] == bare[k], f"{name}: {k} paints an arc"
                    assert got[k]["arcs"] == [], (name, k)
                else:
                    assert painted[k] != bare[k], f"{name}: {k} lost its arc"
                    assert got[k]["arcs"] == [pytest.approx(length, abs=0.06)], (name, k)
                    assert got[k]["cap"] == ["round"], (name, k)
        assert not errors, errors
    finally:
        ctx.close()


def test_the_arc_comes_and_goes_with_the_timer(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        for tick, drake, elder in (("no elder yet", 1, 0), ("soul", 0, 1),
                                   ("no elder yet", 1, 0)):
            gt, events, _ = _TICKS[tick]
            page.evaluate(_RENDER, [gt, events])
            got = page.evaluate(_READ)
            assert len(got["drake"]["arcs"]) == drake, tick
            assert len(got["elder"]["arcs"]) == elder, tick
        assert not errors, errors
    finally:
        ctx.close()
