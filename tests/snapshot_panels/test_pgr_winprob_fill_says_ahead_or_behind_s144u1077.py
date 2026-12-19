"""
tests/snapshot_panels/test_pgr_winprob_fill_says_ahead_or_behind_s144u1077.py
S144-U-1077 (s144 uiux): the Post Game Review win probability chart tints each
stretch of its fill by the side of 50% it is on, as its legend says.

THE DEFECT. The legend reads "above 50% = ahead" and "below 50% = behind", each
with its colour, but the whole fill took the one colour of the last value. A
lead that was lost was painted as "behind" from the first minute.

THE FIX. The fill is cut at the 50% line: the part above takes the "ahead"
colour, the part below the "behind" colour.

Values come from the ui_mock fixture, whole, cut short or kept to one side.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2]
         / "web/data/ui_mock/pgr_winprob.json")


def _events():
    evs = json.loads(_MOCK.read_text(encoding="ascii"))["events"]
    return sorted(evs, key=lambda e: e["game_time"])


def _up_to_last(behind):
    """The mock game cut at its last moment on the asked side of 50%."""
    evs = _events()
    at = [i for i, e in enumerate(evs) if (e["prob_after"] < 0.5) is behind]
    return evs[:at[-1] + 1]


# name: (events, operator side, the parts the fill must hold)
_CASES = {
    "won as team 100": (_events, 100, {"ahead", "behind"}),
    "lost as team 200": (_events, 200, {"ahead", "behind"}),
    "ends behind": (lambda: _up_to_last(True), 100, {"ahead", "behind"}),
    "ends ahead": (lambda: _up_to_last(True), 200, {"ahead", "behind"}),
    "never behind": (
        lambda: [e for e in _events() if e["prob_after"] > 0.5], 100, {"ahead"}),
    "never ahead": (
        lambda: [e for e in _events() if e["prob_after"] > 0.5], 200, {"behind"}),
    "level": (
        lambda: [{**e, "prob_after": 0.5} for e in _events()], 100, set()),
}

_READ = r"""async ([payload, side]) => {
  const panel = await import('/js/panels/pgr_winprob.js');
  panel.clearWinprob();
  panel.renderWinprob(payload, side);
  const mount = document.getElementById('pgr-winprob-mount');
  const q = (s) => mount.querySelector(s);
  const plot = q('.pwp-plot');
  const swatch = (s) => getComputedStyle(q(s), '::before').backgroundColor;
  const key = {[swatch('.pwp-legend .pwp-ally')]: 'ahead',
               [swatch('.pwp-legend .pwp-enemy')]: 'behind'};
  const fills = [...mount.querySelectorAll('.pwp-area')].map((el) => (
    {el, says: key[getComputedStyle(el).fill] || getComputedStyle(el).fill}));
  const at = (x, y) => {
    const p = plot.createSVGPoint();
    p.x = x; p.y = y;
    return fills.filter((f) => f.el.isPointInFill(p)).map((f) => f.says);
  };
  const mid = q('.pwp-baseline').y1.baseVal.value;
  const pts = [...q('.pwp-line').points].map((p) => [p.x, p.y]);
  const seen = [];
  for (let i = 1; i < pts.length; i++) {
    const [[x0, y0], [x1, y1]] = [pts[i - 1], pts[i]];
    for (const k of [0.1, 0.3, 0.5, 0.7, 0.9]) {
      const x = x0 + (x1 - x0) * k, gap = y0 + (y1 - y0) * k - mid;
      // Rounded to a tenth of a unit, so a sliver says nothing either way.
      if (x1 - x0 < 1 || Math.abs(gap) < 2) continue;
      seen.push({x, want: gap < 0 ? 'ahead' : 'behind',
                 under: at(x, mid + gap / 2), across: at(x, mid - gap / 2)});
    }
  }
  return {seen, says: fills.map((f) => f.says), keys: Object.keys(key).length,
          shown: !mount.hidden};
}"""


@pytest.fixture(scope="module")
def read(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.click("#lm-tabbed-section .lm-tab[data-tab='ai-analysis']")
    page.wait_for_selector("#pgr-winprob-mount .pwp-svg", timeout=10_000)
    yield lambda events, side: page.evaluate(
        _READ, [{"ok": True, "events": events}, side])
    ctx.close()


@pytest.mark.parametrize("case", list(_CASES))
def test_the_fill_says_what_the_legend_says(read, case):
    events, side, parts = _CASES[case]
    got = read(events(), side)
    assert got["shown"] and got["keys"] == 2, got
    assert {s["want"] for s in got["seen"]} == parts, "the case is not the case"
    wrong = [s for s in got["seen"] if s["under"] != [s["want"]]]
    assert not wrong, f"{len(wrong)} of {len(got['seen'])} spots: {wrong[:3]}"
    spill = [s for s in got["seen"] if s["across"]]
    assert not spill, f"fill on the far side of 50%: {spill[:3]}"
    assert sorted(got["says"]) == sorted(parts), got["says"]
