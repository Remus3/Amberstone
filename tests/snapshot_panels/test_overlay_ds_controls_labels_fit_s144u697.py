"""S144-U-697: every control in the overlay DS controls pane shows its whole label.

The pane (w-ovds, #am-pane-ovds) was laid out for the old 460 px dock and
then rode the default 210 px widget frame (overlay.css `--ovx-w`), which
leaves 164 px of interior. Measured headless at 1920x1080 and at 2560x1440
(ovscale 1.333) under ?ui_mock=1&mode=<m>&overlay=1, before this slice:

- the Coach / Build / Threat panel-set buttons are 52 px wide (38 px of
  content) but their bold 16 px labels need 40 - 49 px, so "Coach" and
  "Threat" ran into the next button and past the frame (scrollWidth 57
  against clientWidth 50);
- "Show dashboard" sits in a 79 px half-row button (61 px of content), and
  the word "dashboard" alone needs about 82 px, so it ran past the button
  (scrollWidth 90 against 77); "Re-arrange" broke at its hyphen;
- the four fight-model knob inputs are 78 px wide (60 px of content), so a
  resolved placeholder such as "auto 245" (the route's own target armor)
  was cut after its first digit.

The scan in S144-U-696 reads element BOXES, so it cannot see a label that
overflows a box that itself fits. These pins read the rendered text: a
button's scrollWidth against its clientWidth, the width a select takes to
show each of its options against the width it has, and an input's value or
placeholder width (canvas measureText in the input's own computed font)
against its content box.

The fix widens w-ovds to 260 px (the overlay's widen-to-fit law, as
w-nextbuy 350 / w-stats 240 / w-objgauges 288). The default box x 490..750
stays left of w-choices (x 760); tests/test_overlay_default_layout_collision
.py pins the box.
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

# The route's shape (dashboard/routes_ds_knobs.py). Resolved targets are the
# widest the auto path paints: three-digit armor and MR.
_PAYLOAD = {
    "ok": True, "champion": "Jinx", "mode": "SR", "level": 16,
    "knobs": {"target_armor": 245, "target_mr": 120, "budget": None},
    "rows": [
        {"item_id": "3036", "name": "Lord Dominik's Regards",
         "delta_dps": 61.2, "new_dps": 940.5, "gold": 3100, "scorer": "dps"},
        {"item_id": "3031", "name": "Infinity Edge", "delta_dps": 48.0,
         "new_dps": 927.3, "gold": 3450, "scorer": "dps"},
    ],
}

_LABELS = ["Coach", "Build", "Threat", "Interact now", "Re-arrange",
           "Show dashboard", "Reset item status"]

_READ = r"""
() => {
  const w = document.querySelector('.ovx-widget[data-ovx-id="w-ovds"]');
  const ctx = document.createElement('canvas').getContext('2d');
  const px = (v) => parseFloat(v) || 0;
  const out = [];
  for (const el of w.querySelectorAll('button, select, input')) {
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(el);
    const kind = el.tagName === 'INPUT' ? el.type : el.tagName.toLowerCase();
    const row = {kind, id: el.id, label: (el.textContent || '').trim(),
                 sw: el.scrollWidth, cw: el.clientWidth, width: r.width};
    if (kind === 'number' || kind === 'text') {
      // Not cs.font: the shorthand serialises to '' when a longhand it
      // cannot express is set (font-variant-numeric: tabular-nums here),
      // and the canvas would silently measure in its 10px default.
      ctx.font = [cs.fontStyle, cs.fontWeight, cs.fontSize,
                  cs.fontFamily].join(' ');
      const txt = el.value || el.placeholder || '';
      const ls = px(cs.letterSpacing) * txt.length;
      row.label = txt;
      row.text = ctx.measureText(txt).width + ls;
      // offsetWidth, not the rect: under the ovscale body zoom the rect is
      // in zoomed px while the computed font size and padding are not.
      // Not clientWidth either: Chromium 160 (Playwright 1.66.0) reports an
      // <input>'s clientWidth as its CONTENT box (a div, button or select
      // keeps the padding box), so subtracting the padding again cut the
      // 85 px box to 69 and failed a 70 px "auto 245" that fits. The
      // border-box width less borders and padding is the content box
      // under every Chromium.
      row.box = el.offsetWidth - px(cs.borderLeftWidth)
        - px(cs.borderRightWidth) - px(cs.paddingLeft) - px(cs.paddingRight);
    }
    if (kind === 'select') {
      // Not scrollWidth: by Chromium 159 a select's equals its clientWidth
      // however long its text is (40 px select: 54 on 147, 38 on 160). A
      // copy holding one option at its natural width, arrow and padding
      // included, says what that option needs under every Chromium.
      row.box = el.offsetWidth;
      row.needs = [...el.options].map((o) => {
        const copy = el.cloneNode(false);
        copy.append(o.cloneNode(true));
        for (const [k, v] of [['position', 'absolute'],
          ['width', 'max-content'], ['min-width', '0'],
          ['max-width', 'none']]) copy.style.setProperty(k, v, 'important');
        el.after(copy);
        const w = copy.offsetWidth;
        copy.remove();
        return [o.textContent.trim(), w];
      });
    }
    out.push(row);
  }
  const wr = w.getBoundingClientRect();
  return {rows: out, width: wr.width, left: wr.left};
}
"""


def _cut_labels(rows):
    """One line per control whose text needs more room than it has."""
    cut = []
    for r in rows:
        if r["kind"] == "button" and r["sw"] > r["cw"] + 0.5:
            cut.append(f"button {r['label'] or r['id']!r}: "
                       f"scrollWidth {r['sw']} > clientWidth {r['cw']}")
        cut += [f"select {r['id']} {text!r}: needs {need} px > {r['box']} px"
                for text, need in r.get("needs", ()) if need > r["box"] + 0.5]
        if "text" in r and r["text"] > r["box"] + 0.5:
            cut.append(f"input {r['id']} {r['label']!r}: text "
                       f"{r['text']:.1f} px > content {r['box']:.1f} px")
    return cut


def _open(pw_browser, mock_server, mode, vw, vh, scale):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": vw, "height": vh})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/ds-knobs*", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps(_PAYLOAD)))
    q = f"?ui_mock=1&mode={mode}&overlay=1"
    if scale:
        q += f"&ovscale={scale}"
    page.goto(mock_server.url + "/" + q, wait_until="domcontentloaded",
              timeout=15_000)
    page.wait_for_function(
        "() => document.body.dataset.shell === 'overlay'", timeout=10_000)
    # The resolved placeholders land with the route's answer (the rows
    # paint in the same pass), so wait for both before reading.
    page.wait_for_selector("#ovds-rows .ovds-row", state="attached",
                           timeout=10_000)
    page.wait_for_function(
        "() => (document.querySelector('#ovds-armor') || {}).placeholder"
        " === 'auto 245'", timeout=10_000)
    return ctx, page, errors


@pytest.mark.parametrize(("mode", "vw", "vh", "scale"), [
    ("sr", 1920, 1080, None),
    ("aram", 1920, 1080, None),
    ("arena_live", 1920, 1080, None),
    ("sr", 2560, 1440, "1.333"),
])
def test_every_ds_control_shows_its_whole_label(
        mock_server, pw_browser, mode, vw, vh, scale):
    ctx, page, errors = _open(pw_browser, mock_server, mode, vw, vh, scale)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    rows = got["rows"]
    # Premise: every labelled control and all four knob inputs are on
    # screen, so a scan that found nothing cannot pass.
    labels = [r["label"] for r in rows if r["kind"] == "button"]
    assert labels == _LABELS, labels
    knobs = {r["id"]: r for r in rows if r["kind"] == "number"}
    assert {"ovds-armor", "ovds-mr", "ovds-budget", "ovds-flen"} <= set(knobs)
    assert knobs["ovds-armor"]["label"] == "auto 245", knobs["ovds-armor"]
    assert knobs["ovds-mr"]["label"] == "auto 120", knobs["ovds-mr"]
    selects = {r["id"]: r["needs"] for r in rows if r["kind"] == "select"}
    assert {k: len(v) for k, v in selects.items()} == {
        "ovset-rank-tier": 11, "ovset-role": 6}, selects
    cut = _cut_labels(rows)
    assert not cut, f"labels cut in w-ovds ({mode} {vw}): {cut}"


def test_a_select_too_narrow_for_its_options_is_reported(
        mock_server, pw_browser):
    """RM-2226: the scan sees a cut select on every Chromium. By Chromium
    159 a select's scrollWidth equals its clientWidth however long its text
    is, so reading that pair passed a 40 px select that cuts every option."""
    ctx, page, errors = _open(pw_browser, mock_server, "sr", 1920, 1080, None)
    try:
        page.add_style_tag(content=(
            ".ovset-sel > select { width: 40px !important;"
            " min-width: 0 !important; }"))
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    boxes = {r["id"]: r["width"] for r in got["rows"] if r["kind"] == "select"}
    assert boxes == {"ovset-rank-tier": 40, "ovset-role": 40}, boxes
    cut = [c for c in _cut_labels(got["rows"]) if c.startswith("select ")]
    # Every option, not only the selected one: a person can pick any of them.
    assert len(cut) == 11 + 6, cut


def test_ds_controls_pane_is_260_px_and_stays_left_of_the_choices_cue(
        mock_server, pw_browser):
    """The default box: x 490, 260 px wide (design px at 1920x1080), so
    its right edge (750) clears the A/B choices cue at x 760."""
    ctx, page, errors = _open(pw_browser, mock_server, "sr", 1920, 1080, None)
    try:
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert got["width"] == 260, got["width"]
    assert got["left"] == 490, got["left"]
    assert got["left"] + got["width"] < 760
