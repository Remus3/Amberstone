"""
tests/snapshot_panels/test_overlay_coach_cues_clear_ds_controls_s144u1023.py
The A/B choices and the macro lead pill never paint on the DS Controls pane on
an overlay field smaller than the 1920x1080 design field (s144 lane uiux,
S144-U-1023).

Why: S144-U-820 slides a middle-third default left by half of what the field
is short, so w-choices (x 760) and w-lead (x 786) keep their offset from the
field's centre. w-ovds (x 490..750) is near third and stays put, so the slide
ran both cues into it. Measured headless before the fix with the cues painted,
w-choices over w-ovds: 50 px wide at 1440x900, 96 at 1366x768 and 150 at
1280x720 and 1280x1024, each 194 - 221 px tall. The S144-U-820 guard reads
displayed widgets only, and these two paint only on coach data no ui_mock
fixture carries.

When it shows: champ select, where the phase table (lib/overlay_phase.js
PHASE_WIDGETS) places both w-choices and w-ovds and the B4 gate lets choices
paint. The lead pill is live-only by phase and blanked by a live feed, so it
paints only while neither the phase nor the feed is known.

The fix: registry `minX`, the x an unmoved default never slides under. Both
cues stop at 760, 10 px right of w-ovds.

w-choices then crosses w-nextbuy's column on a small field. They never paint
together: next buy needs a live feed, and a live feed blanks the coach cues
(test_next_buy_and_the_coach_cues_never_share_the_screen).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_overlay_coach_widgets_contrast import (
    _CALLOUTS,
    _CHOICES,
    _LEAD,
)
from tests.snapshot_panels.test_overlay_league_defaults_on_small_field_s144u820 import (
    NARROW_OVERLAP_OK,
    SMALL,
    _overlap,
    _registry,
)

COACH_CUES = ("w-choices", "w-callouts", "w-lead")

# Render the three coach cues with no live feed, stamp the phase through the
# app's own function, place the field and read every painted box, all in one
# turn: the app's fallback poll repaints the cues away between turns (RM-2129).
_PAINT = """async (a) => {
  const C = await import('/js/panels/callouts.js');
  const K = await import('/js/panels/coach_choices.js');
  const P = await import('/js/lib/overlay_phase.js');
  const L = await import('/js/lib/overlay_layout.js');
  const st = {mode_key: a.mode, lead_projection: a.lead, callouts: a.callouts,
              coach: {choices: a.choices}, lcu: {phase: a.phase}};
  P.stampOverlayPhase(document, st);
  C.renderLead(st);
  C.renderCallouts(st);
  K.renderCoachChoices(st);
  L.placeOverlayField();
  const z = parseFloat(getComputedStyle(document.body).zoom) || 1;
  const out = {phase: document.body.dataset.ovxPhase, iw: innerWidth,
               ih: innerHeight, fw: innerWidth / z, z, w: {}};
  for (const el of document.querySelectorAll('[data-ovx-id]')) {
    const id = el.dataset.ovxId;
    if (id.startsWith('w-tft') || id === 'w-mmrect') continue;
    const r = el.getBoundingClientRect();
    if (!el.checkVisibility() || !(r.width > 0 && r.height > 0)) continue;
    out.w[id] = {l: r.left, t: r.top, r: r.right, b: r.bottom};
  }
  return out;
}"""


def _open(pw_browser, mock_server, size, mode, layout=None):
    w, h, q = size
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": w, "height": h})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if layout is not None:
        page.add_init_script("localStorage.setItem('rc-overlay-layout', "
                             + json.dumps(json.dumps(layout)) + ");")
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}&overlay=1{q}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')", timeout=15_000)
    page.wait_for_selector("#am-statspanel", state="visible", timeout=10_000)
    return ctx, page


def _paint(page, mode, phase):
    return page.evaluate(_PAINT, {
        "mode": mode, "phase": phase, "lead": _LEAD["behind"],
        "callouts": _CALLOUTS, "choices": _CHOICES})


def _hits(boxes, only=None):
    ids = sorted(boxes)
    return [(a, b) for i, a in enumerate(ids) for b in ids[i + 1:]
            if (only is None or a in only or b in only)
            and _overlap(boxes[a], boxes[b])]


_ID = "{0[0]}x{0[1]}".format


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
@pytest.mark.parametrize("size", SMALL, ids=_ID)
def test_champ_select_widgets_never_overlap_on_a_small_field(
        size, mode, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, size, mode)
    try:
        res = _paint(page, mode, "ChampSelect")
    finally:
        ctx.close()
    boxes = res["w"]
    assert res["phase"] == "champ-select", res
    assert {"w-choices", "w-ovds", "w-build", "w-call"} <= set(boxes), res
    assert not {"w-nextbuy", "w-callouts", "w-lead"} & set(boxes), res
    hits = _hits(boxes)
    if res["fw"] < 1700:
        hits = [p for p in hits if p not in NARROW_OVERLAP_OK]
    assert hits == [], f"overlapping: {hits} {boxes}"
    off = {k: v for k, v in boxes.items() if v["l"] < -0.5 or v["t"] < -0.5
           or v["r"] > res["iw"] + 0.5 or v["b"] > res["ih"] + 0.5}
    assert off == {}, f"off the window: {off}"


@pytest.mark.parametrize("size", SMALL, ids=_ID)
def test_no_coach_cue_paints_on_another_panel_before_the_phase_is_known(
        size, mock_server, pw_browser):
    """All three cues painted; next buy is left out (see the module docstring)."""
    ctx, page = _open(pw_browser, mock_server, size, "sr")
    try:
        res = _paint(page, "sr", "")
    finally:
        ctx.close()
    boxes = {k: v for k, v in res["w"].items() if k != "w-nextbuy"}
    assert set(COACH_CUES) | {"w-ovds", "w-stats"} <= set(boxes), res
    assert _hits(boxes, COACH_CUES) == [], boxes


def test_the_cues_stop_right_of_ds_controls_and_stay_put_at_design(
        mock_server, pw_browser):
    """The floor is the DS Controls edge; at the design size nothing moves."""
    reg = _registry()
    edge = reg["w-ovds"]["x"] + reg["w-ovds"]["w"]
    for size, want in (((1280, 720, "&ovscale=0.8"), dict.fromkeys(COACH_CUES[::2], edge + 10)),
                       ((1920, 1080, ""), {k: reg[k]["x"] for k in COACH_CUES})):
        ctx, page = _open(pw_browser, mock_server, size, "sr")
        try:
            res = _paint(page, "sr", "")
        finally:
            ctx.close()
        got = {k: res["w"][k]["l"] / res["z"] for k in want}
        assert got == pytest.approx(want, abs=0.6), size


def test_an_operator_drop_left_of_the_floor_is_kept(mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, SMALL[0], "sr",
                      {"w-choices": {"x": 500, "y": 300}})
    try:
        res = _paint(page, "sr", "ChampSelect")
    finally:
        ctx.close()
    assert res["w"]["w-choices"]["l"] / res["z"] == pytest.approx(500, abs=0.6)


def test_next_buy_and_the_coach_cues_never_share_the_screen(
        mock_server, pw_browser):
    """One state in, through the real renderers: a live feed paints next buy and
    blanks the coach cues, no feed does the reverse."""
    ctx, page = _open(pw_browser, mock_server, SMALL[1], "sr")
    try:
        got = page.evaluate("""async (a) => {
          const C = await import('/js/panels/callouts.js');
          const K = await import('/js/panels/coach_choices.js');
          const N = await import('/js/panels/next_buy.js');
          const fx = await (await fetch('/data/ui_mock/active_match_sr.json')).json();
          const read = (lc) => {
            const st = {mode_key: 'sr', lead_projection: a.lead, callouts: a.callouts,
                        coach: {choices: a.choices}, liveclient: lc};
            C.renderLead(st); C.renderCallouts(st); K.renderCoachChoices(st);
            N.renderNextBuy({liveclient: lc});
            const on = (id) => !document.getElementById(id).hidden;
            return {cues: ['rn-lead', 'rn-callouts', 'rn-choices'].filter(on),
                    next: on('am-next-buy')};
          };
          return {none: read({}), live: read((fx.state || fx).liveclient)};
        }""", {"lead": _LEAD["behind"], "callouts": _CALLOUTS, "choices": _CHOICES})
    finally:
        ctx.close()
    assert got["none"] == {"cues": ["rn-lead", "rn-callouts", "rn-choices"],
                           "next": False}
    assert got["live"] == {"cues": [], "next": True}
