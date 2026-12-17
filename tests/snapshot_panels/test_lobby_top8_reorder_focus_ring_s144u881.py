"""
tests/snapshot_panels/test_lobby_top8_reorder_focus_ring_s144u881.py
The Lobby MY TOP 8 "Move <name> up / down" chevrons draw a focus ring a
keyboard user can see, in every theme and at every window width, and the
ring never paints over the next control (s144 lane uiux, S144-U-881).

THE DEFECT. `.lv-top8-reorder-btn` (web/css/panels/header.css) carried no
:focus-visible rule, so a keyboard-focused chevron fell back to the
user-agent ring. MEASURED at lane/uiux 9ed0ffdb4e, headless Chromium,
/?ui_mock=1#lobby, theme arcane, 1920x920: 12 of 12 enabled chevrons
computed `outline-style: auto` and measured 1.46 to 1.67:1 on the row
(tests/snapshot_panels/test_focus_visible_every_page_s144u762.py
::test_every_tab_stop_draws_a_visible_ring[lobby] red). It went unseen
until S144-U-800 made the ui_mock Lobby paint the fixture's top8 rows; the
row's invite / remove buttons got their ring in RM-1249, the chevrons in
the same row did not.

THE FIX. The row's own ring, `outline: 2px solid var(--accent)`,
`outline-offset: 1px` (the .lv-member-action precedent, RM-1249). At 840px
and under the chevrons stack 2px apart (S144-U-806), so an outer ring
(reach 3px) would paint over the other chevron: there the ring is drawn
INSET (`outline-offset: -2px`, reach 0), measured against the chevron's
own background.

WHAT IS MEASURED (computed values, never a grep), anchored on the
lobby.json fixture's top8 rows (2 chevrons each, the first up and the
last down disabled):
  - every enabled chevron, focused with keyboard modality, matches
    :focus-visible and computes a solid outline >= 2px in the resolved
    --accent (not the UA `auto` ring);
  - the ring is >= 3:1 against the surface it is painted on (the u762
    reader: an outer ring against the parent's composited background, an
    inset ring against the control's own), in every :root[data-theme]
    block of web/css/themes.css and in the hextech :root default, at the
    1920x920 baseline and at 840 (lowest MEASURED at the fix: 4.53:1,
    arcane, outer ring on the row at 1920; 6.12:1, arcane, inset ring on
    the chevron at 840);
  - the ring's reach (offset + width, 0 when inset) stays under the gap
    to every other button in its row, and no overflow box clips it, at
    widths from 1920 down to 360.
Synthetic Riot IDs only (RM-906).
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_focus_visible_every_page_s144u762 import (
    _MEASURE,
    MIN_RATIO,
)
from tests.snapshot_panels.test_home_history_nav_focus_ring import _themes

_SEL = "#lv-top8-list .lv-top8-reorder-btn"
_N_TOP8 = len(
    json.loads(
        (Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock" / "lobby.json").read_text(encoding="utf-8")
    )["top8"]
)
# Two chevrons a row; the first row's up and the last row's down are off.
N_ENABLED = 2 * _N_TOP8 - 2

_VPS = [(1920, 920), (1366, 768), (842, 900), (840, 900), (480, 800), (360, 740)]

# Per enabled chevron: focus state, outline, reach, the smallest gap to any
# other button in its row, and the overflow boxes that would clip the ring.
_GEOM_JS = r"""
(sel) => {
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgb = (c) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000';
    cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    return Array.from(cx.getImageData(0, 0, 1, 1).data).join(','); };
  const accent = rgb(getComputedStyle(document.documentElement)
    .getPropertyValue('--accent').trim());
  const out = [];
  for (const el of document.querySelectorAll(sel)) {
    const r0 = el.getBoundingClientRect();
    if (!r0.width || !r0.height || el.disabled) continue;
    if (document.activeElement && document.activeElement.blur)
      document.activeElement.blur();
    el.focus();
    const r = el.getBoundingClientRect();
    const cs = getComputedStyle(el);
    const width = parseFloat(cs.outlineWidth) || 0;
    const offset = parseFloat(cs.outlineOffset) || 0;
    const reach = Math.max(0, offset + width);
    let gap = Infinity;
    const row = el.closest('.lv-top8-row');
    for (const o of row.querySelectorAll('button')) {
      if (o === el) continue;
      const q = o.getBoundingClientRect();
      if (!q.width || !q.height) continue;
      const dx = Math.max(q.left - r.right, r.left - q.right, 0);
      const dy = Math.max(q.top - r.bottom, r.top - q.bottom, 0);
      gap = Math.min(gap, Math.max(dx, dy));
    }
    const clippedBy = [];
    for (let a = el.parentElement; a; a = a.parentElement) {
      const s = getComputedStyle(a);
      if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
      const ar = a.getBoundingClientRect();
      if (r.left - reach < ar.left - 0.5 || r.right + reach > ar.right + 0.5
          || r.top - reach < ar.top - 0.5
          || r.bottom + reach > ar.bottom + 0.5)
        clippedBy.push(a.id || String(a.className).slice(0, 40));
    }
    out.push({label: el.getAttribute('aria-label') || '',
      focused: document.activeElement === el,
      fv: el.matches(':focus-visible'), style: cs.outlineStyle, width,
      offset, reach, gap: gap === Infinity ? -1 : Math.round(gap * 100) / 100,
      ring: rgb(cs.outlineColor), accent, clippedBy});
  }
  if (document.activeElement && document.activeElement.blur)
    document.activeElement.blur();
  return out;
}
"""


def _open(pw_browser, mock_server, size):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": size[0], "height": size[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#lobby", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        f"document.body.dataset.view === 'lobby' && document.querySelectorAll('{_SEL}').length >= {2 * _N_TOP8}",
        timeout=10_000,
    )
    page.evaluate(
        "document.fonts.ready.then(() => new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok))))"
    )
    # The chevrons transition colour; a theme flip then a read would
    # straddle it (RM-1132).
    page.add_style_tag(content="*, *::before, *::after { transition: none !important; animation: none !important; }")
    page.keyboard.press("Shift")  # keyboard modality for :focus-visible
    return ctx, page, errors


def _ring_rows(page):
    page.keyboard.press("Shift")
    return page.evaluate(_GEOM_JS, _SEL)


def _assert_ring(rows, what):
    assert _N_TOP8 >= 2, "lobby.json top8 anchor"
    assert len(rows) == N_ENABLED, f"{what}: {len(rows)} chevrons, {rows}"
    bad = [
        r
        for r in rows
        if not (r["focused"] and r["fv"] and r["style"] == "solid" and r["width"] >= 2 and r["ring"] == r["accent"])
    ]
    assert not bad, f"{what}: chevron without the 2px --accent ring: {bad[:3]}"


@pytest.mark.parametrize("size", _VPS, ids=[f"{w}x{h}" for w, h in _VPS])
def test_chevron_ring_is_the_accent_and_never_reaches_a_neighbour(size, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, size)
    try:
        rows = _ring_rows(page)
    finally:
        page.close()
        ctx.close()
    what = f"{size[0]}x{size[1]}"
    _assert_ring(rows, what)
    gaps = [r["gap"] for r in rows]
    assert all(g >= 0 for g in gaps), f"{what}: row neighbour anchor {rows}"
    crowd = [r for r in rows if r["reach"] >= r["gap"]]
    assert not crowd, f"{what}: ring reaches the next button: {crowd[:3]}"
    clipped = [r for r in rows if r["clippedBy"]]
    assert not clipped, f"{what}: ring clipped by an overflow box: {clipped[:3]}"
    assert not errors, f"{what}: JS errors {errors[:3]}"


@pytest.mark.parametrize("size", [(1920, 920), (840, 900)], ids=["1920x920", "840x900"])
def test_chevron_ring_reaches_3_to_1_in_every_theme(size, mock_server, pw_browser):
    themes = _themes()
    assert len(themes) >= 5, f"theme scan anchor: {themes}"
    # "hextech" is the base.css :root default: no data-theme attribute
    # (main.js), so it is read with the attribute removed.
    assert "hextech" not in themes, themes
    themes = [*themes, "hextech"]
    ctx, page, errors = _open(pw_browser, mock_server, size)
    failures, seen = [], set()
    try:
        for t in themes:
            page.evaluate(
                "(t) => t === 'hextech'"
                " ? document.documentElement"
                ".removeAttribute('data-theme')"
                " : document.documentElement"
                ".setAttribute('data-theme', t)",
                t,
            )
            _assert_ring(_ring_rows(page), f"{t} {size}")
            page.keyboard.press("Shift")
            m = page.evaluate(_MEASURE, [_SEL, MIN_RATIO])
            seen.add(m["theme"])
            assert m["measured"] == N_ENABLED, (t, m)
            if m["unseen"] or m["ringless"] or m["faint"]:
                failures.append((t, m["unseen"][:2], m["ringless"][:2], m["faint"][:3]))
    finally:
        page.close()
        ctx.close()
    assert seen == set(themes), f"theme flip inert: {seen}"
    assert not failures, f"{size}: chevron ring under {MIN_RATIO}:1: {failures}"
    assert not errors, f"JS errors {errors[:3]}"
