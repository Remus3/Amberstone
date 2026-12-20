"""S144-U-696: every overlay widget keeps its content inside its own frame.

Each .ovx-widget is a fixed-width box (overlay.css `width: var(--ovx-w)`) with
`overflow-x: hidden`, so content wider than the box is cut at the frame, not
scrolled. Measured headless at 1920x1080 under ?ui_mock=1&mode=<m>&overlay=1
before this slice:

- w-ovds (the DS controls pane, 210 px): each "Benchmark rank" / "Compare
  role" row is 164 px wide but held label + 8 px gap + a select that may not
  shrink (82.5 + 8 + 144 and 66.7 + 8 + 132), so both selects ran 70 / 43 px
  past the row and the frame cut off their right edge and dropdown arrow, in
  every League mode.
- w-objgauges (288 px): three 88 px dials + 2 x 8 px gaps need 280 px of
  content, but 288 minus the 2 x 1 px frame and 2 x 8 px padding leaves 270,
  so the ELDER dial ran 10 px past the content box (2 px under the frame) and
  the row sat 10 px right of centre (sr / complete fixtures).

The pins drive the same overlay path as test_overlay_view.py (_open_overlay,
empty SSE state, the ui_mock active-match fixture).
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels._mock_mode import mode_state, wait_for_mode
from tests.snapshot_panels.test_overlay_view import _open_overlay

# Every element of a visible widget, except the frame's own absolutely
# positioned chrome (drag handle, hotkey hint) and 1 px screen-reader-only
# text, must lie inside the widget's content box (frame + padding removed).
_OVERHANG_JS = r"""
() => {
  const out = [];
  for (const w of document.querySelectorAll('.ovx-widget')) {
    const r = w.getBoundingClientRect();
    const cs = getComputedStyle(w);
    if (!r.width || !r.height || cs.display === 'none'
        || cs.visibility === 'hidden') continue;
    const cl = r.left + parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft);
    const cr = r.right - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight);
    const chrome = [...w.children].filter(c => {
      const p = getComputedStyle(c).position;
      return p === 'absolute' || p === 'fixed';
    });
    for (const el of w.querySelectorAll('*')) {
      if (chrome.some(c => c === el || c.contains(el))) continue;
      const er = el.getBoundingClientRect();
      if (er.width <= 1 || er.height <= 1) continue;
      if (er.right > cr + 0.5 || er.left < cl - 0.5) {
        out.push([w.dataset.ovxId, el.tagName, String(el.className),
                  +(er.left - cl).toFixed(1), +(er.right - cr).toFixed(1)]);
      }
    }
  }
  return out;
}
"""


def _visible_widget_ids(page):
    return page.evaluate(
        "() => [...document.querySelectorAll('.ovx-widget')].filter(w => {"
        " const r = w.getBoundingClientRect(); const cs = getComputedStyle(w);"
        " return r.width && r.height && cs.display !== 'none'"
        " && cs.visibility !== 'hidden'; }).map(w => w.dataset.ovxId)"
    )


@pytest.mark.parametrize("mode", ["sr", "aram", "arena_live", "complete"])
def test_no_widget_content_overhangs_its_frame(mock_server, pw_browser, mode):
    ctx, page, errors = _open_overlay(
        pw_browser, mock_server, query=f"?ui_mock=1&mode={mode}&overlay=1",
        state=mode_state(mode))
    try:
        wait_for_mode(page, mode)
        page.wait_for_selector("#ovset-rank-tier", state="attached",
                               timeout=10_000)
        ids = _visible_widget_ids(page)
        # Premise: the two widgets this slice fixes are on screen in the modes
        # that draw them (gauges are SR-only), so an empty scan cannot pass.
        assert "w-ovds" in ids, ids
        if mode in ("sr", "complete"):
            page.wait_for_function(
                "() => document.querySelectorAll('#am-obj-gauges .og-dial')"
                ".length === 3", timeout=10_000)
            assert "w-objgauges" in _visible_widget_ids(page)
        bad = page.evaluate(_OVERHANG_JS)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert bad == [], f"content past its widget's content box ({mode}): {bad[:8]}"


def test_ds_controls_selects_show_their_widest_option(mock_server, pw_browser):
    """Each settings select sits under its caption, spans the row, keeps the
    --hit-min floor and is at least as wide as its own widest option (the
    width the browser gives it unconstrained), so no option is cut."""
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    try:
        page.wait_for_selector("#ovset-rank-tier", state="attached",
                               timeout=10_000)
        rows = page.evaluate(r"""
() => [...document.querySelectorAll('#am-pane-ovds .ovset-sel')].map(lab => {
  const sp = lab.querySelector('span');
  const sel = lab.querySelector('select');
  const probe = sel.cloneNode(true);
  probe.style.cssText = 'position:absolute;visibility:hidden;width:auto;'
    + 'min-width:0;max-width:none';
  document.body.appendChild(probe);
  const natural = probe.getBoundingClientRect().width;
  probe.remove();
  const s = sp.getBoundingClientRect(), b = sel.getBoundingClientRect(),
        l = lab.getBoundingClientRect();
  const lh = parseFloat(getComputedStyle(sp).lineHeight);
  return {id: sel.id, text: sp.textContent, spanTop: s.top,
          spanBottom: s.bottom, spanH: s.height, lineH: lh,
          selTop: b.top, selLeft: b.left, selRight: b.right, selW: b.width,
          selH: b.height, natural, rowLeft: l.left, rowRight: l.right,
          hitMin: parseFloat(getComputedStyle(document.documentElement)
                  .getPropertyValue('--hit-min')) || 42};
})
""")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert [r["id"] for r in rows] == ["ovset-rank-tier", "ovset-role"], rows
    for r in rows:
        assert r["selW"] >= r["natural"] - 0.5, (
            f"{r['id']} {r['selW']} px narrower than its widest option "
            f"({r['natural']} px)")
        assert r["selH"] >= r["hitMin"] - 0.5, r
        assert r["spanBottom"] <= r["selTop"] + 0.5, (
            f"{r['text']!r} caption is not above its select: {r}")
        assert r["spanH"] <= r["lineH"] * 1.5, (
            f"{r['text']!r} caption wraps: {r['spanH']} px")
        assert abs(r["selLeft"] - r["rowLeft"]) <= 0.5, r
        assert abs(r["selRight"] - r["rowRight"]) <= 0.5, r


def test_ds_controls_pane_does_not_scroll_with_the_empty_fight_model(
        mock_server, pw_browser):
    """The stacked captions add height; the pane still fits its --ovx-maxh
    cap with the fight model empty, so no scrollbar appears for it."""
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    try:
        page.wait_for_selector("#ovds-rows .ovds-empty", state="attached",
                               timeout=10_000)
        sh, ch = page.eval_on_selector(
            '[data-ovx-id="w-ovds"]', "w => [w.scrollHeight, w.clientHeight]")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert sh <= ch, f"w-ovds scrolls: scrollHeight {sh} > clientHeight {ch}"


def test_objective_gauges_row_is_centred_in_its_frame(mock_server, pw_browser):
    """The three 88 px dials sit inside the content box with equal insets."""
    ctx, page, errors = _open_overlay(pw_browser, mock_server)
    try:
        page.wait_for_function(
            "() => document.querySelectorAll('#am-obj-gauges .og-dial')"
            ".length === 3", timeout=10_000)
        g = page.eval_on_selector("#am-obj-gauges", r"""
w => {
  const r = w.getBoundingClientRect(), cs = getComputedStyle(w);
  const cl = r.left + parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft);
  const cr = r.right - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight);
  const d = [...w.querySelectorAll('.og-dial')].map(e => e.getBoundingClientRect());
  return {widths: d.map(x => x.width), left: d[0].left - cl,
          right: cr - d[2].right};
}
""")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert g["widths"] == [88, 88, 88], g
    assert g["left"] >= -0.5 and g["right"] >= -0.5, g
    assert abs(g["left"] - g["right"]) <= 1, g
