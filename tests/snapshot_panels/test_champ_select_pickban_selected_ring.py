"""
tests/snapshot_panels/test_champ_select_pickban_selected_ring.py
A chosen PICK / BAN recommendation cell draws its whole pick / ban ring
(s144 lane uiux, S144-U-339).

MEASURED headless before the fix (/?ui_mock=1&mode=sr#champ-select, the
champ_select_sr fixture plus the pickban-recs payload of
test_champ_select_pickban_display_names.py, 1920x920 / 1366x768 /
1280x720): a chosen cell (.csv-pb168-cell.is-selected) drew its ring as an
OUTER box-shadow, 0 0 0 2px var(--good) (var(--bad) on a ban), but the
cells sit flush against an overflow: hidden ancestor (the picks card body;
#csv-pickban-body for the bans): at every size every pick cell's bottom edge
is 0 px from the clip, and in both rows the first cell's left edge and the
last cell's right edge are 0 px from it. So the 2 px ring lost its bottom on
every chosen pick and its left (first cell) or right (last cell) side in
both rows - a chosen TOP pick showed a ring on two sides only.

Fix (web/css/panels/champ_select_view.css): the chosen ring is drawn INSET,
inset 0 0 0 2px var(--good) / var(--bad), inside the cell's own border box
(the inset focus ring's RM-971 / S144-U-320 precedent, the .csv-team-cell
is-banning / is-picking inset rings beside it), so no ancestor clip can cut
it; the border keeps the token colour. A focused chosen cell draws the
inset system focus ring over an inset 4 px ring, so 2 px of the pick / ban
colour still shows inside the focus ring.

Contract pinned here:
  - a chosen pick (outside a ban round) and a chosen ban (in a ban round),
    first and last cell, at all three sizes: box-shadow is the resolved
    inset ring of its token, no outer shadow, border colour the token;
  - the chosen cell's border box sits wholly inside every clipping
    ancestor, so the ring inside it is drawn whole;
  - anchor (no vacuous pass): at least one measured cell sits within 2 px
    of a clip edge, so an outer 2 px ring there WOULD be cut;
  - a focused chosen cell's shadow is the inset focus ring over the 4 px
    inset token ring.
"""

import re

import pytest

from tests.snapshot_panels.test_champ_select_pickban_keyboard import (
    _BAN,
    _INSET_RING,
    _PICK,
    _close,
    _focus,
    _open,
)

_SIZES = [(1920, 920), (1366, 768), (1280, 720)]

# The chosen cell's shadow, border colour and its distance (px) to the
# tightest clip box of its clipping ancestors on each side, plus the
# shadows the contract wants, resolved by this engine.
_READ = r"""(args) => {
  const [sel, token] = args;
  const want = (v) => {
    const p = document.createElement('div');
    p.style.boxShadow = v;
    document.body.appendChild(p);
    const s = getComputedStyle(p).boxShadow;
    p.remove();
    return s;
  };
  const col = (v) => {
    const p = document.createElement('div');
    p.style.color = v;
    document.body.appendChild(p);
    const s = getComputedStyle(p).color;
    p.remove();
    return s;
  };
  const c = document.querySelector(sel + '.is-selected');
  if (!c) return null;
  const cs = getComputedStyle(c);
  const r = c.getBoundingClientRect();
  let L = -1e9, T = -1e9, R = 1e9, B = 1e9, clips = 0;
  for (let n = c.parentElement; n; n = n.parentElement) {
    const ns = getComputedStyle(n);
    if (ns.overflowX === 'visible' && ns.overflowY === 'visible') continue;
    clips += 1;
    // The padding box from the fractional rect (clientWidth rounds to a
    // whole px): the rect less the borders and any scrollbar.
    const q = n.getBoundingClientRect();
    const bl = parseFloat(ns.borderLeftWidth), br = parseFloat(ns.borderRightWidth);
    const bt = parseFloat(ns.borderTopWidth), bb = parseFloat(ns.borderBottomWidth);
    const sx = Math.max(0, n.offsetWidth - n.clientWidth - bl - br);
    const sy = Math.max(0, n.offsetHeight - n.clientHeight - bt - bb);
    L = Math.max(L, q.left + bl); T = Math.max(T, q.top + bt);
    R = Math.min(R, q.right - br - sx); B = Math.min(B, q.bottom - bb - sy);
  }
  return {
    id: c.dataset.pickId || c.dataset.banId,
    hovered: c.matches(':hover'),
    shadow: cs.boxShadow,
    border: [cs.borderTopColor, cs.borderRightColor,
             cs.borderBottomColor, cs.borderLeftColor],
    token: col(`var(${token})`),
    ring: want(`inset 0 0 0 2px var(${token})`),
    focused: want(`inset var(--focus-ring), inset 0 0 0 4px var(${token})`),
    clips,
    gap: [r.left - L, r.top - T, R - r.right, B - r.bottom],
  };
}"""

_KINDS = {
    "pick": (_PICK, False, "--good"),
    "ban": (_BAN, True, "--bad"),
}


def _choose(page, sel, nth):
    page.click(f"{sel}:nth-child({nth})")
    page.mouse.move(1, 1)
    page.wait_for_timeout(50)


def _measure(mock_server, pw_browser, kind):
    sel, ban_round, token = _KINDS[kind]
    out = []
    ctx, page, errors, _ = _open(mock_server, pw_browser, ban_round=ban_round)
    try:
        for size in _SIZES:
            page.set_viewport_size({"width": size[0], "height": size[1]})
            page.wait_for_timeout(100)
            for nth in (1, 4):
                _choose(page, sel, nth)
                got = page.evaluate(_READ, [sel, token])
                out.append((size, nth, got))
    finally:
        _close(ctx, page, errors)
    return out


def _outer(shadow):
    """How far (px) the shadow paints outside the border box: the widest
    non-inset layer's offset + blur + spread; 0 when every layer is inset."""
    if shadow in ("", "none"):
        return 0.0
    out = 0.0
    for layer in re.split(r",\s*(?=(?:rgba?|oklch|oklab|color)\()", shadow):
        if layer.rstrip().endswith("inset"):
            continue
        px = [float(v) for v in re.findall(r"(-?[\d.]+)px", layer)]
        px += [0.0] * (4 - len(px))
        out = max(out, max(abs(px[0]), abs(px[1])) + px[2] + px[3])
    return out


_CACHE: dict = {}


def _rows(mock_server, pw_browser, kind):
    if kind not in _CACHE:
        _CACHE[kind] = _measure(mock_server, pw_browser, kind)
    return _CACHE[kind]


@pytest.mark.parametrize("kind", list(_KINDS))
def test_chosen_cell_draws_an_inset_token_ring(kind, mock_server, pw_browser):
    for size, nth, got in _rows(mock_server, pw_browser, kind):
        assert got is not None, (kind, size, nth, "no chosen cell")
        assert got["hovered"] is False, (kind, size, nth)
        assert got["shadow"] == got["ring"], (kind, size, nth, got["shadow"], got["ring"])
        # No outer shadow: every layer of the shadow list is inset.
        assert _outer(got["shadow"]) == 0.0, got["shadow"]
        assert got["border"] == [got["token"]] * 4, (kind, size, nth, got["border"])


@pytest.mark.parametrize("kind", list(_KINDS))
def test_chosen_ring_sits_inside_every_clip(kind, mock_server, pw_browser):
    rows = _rows(mock_server, pw_browser, kind)
    for size, nth, got in rows:
        assert got["clips"] >= 1, (kind, size, nth, "no clipping ancestor")
        # The ring, and anything else the shadow paints, fits inside the
        # tightest clip on every side.
        need = _outer(got["shadow"])
        assert min(got["gap"]) >= need - 0.01, (kind, size, nth, got["gap"], got["shadow"])
    # Anchor: the cells really do sit at a clip edge, so an outer ring
    # would be cut somewhere - the inset ring is load-bearing.
    assert min(min(g["gap"]) for _, _, g in rows) < 2, rows


def test_focused_chosen_cell_keeps_the_token_ring_inside_the_focus_ring(mock_server, pw_browser):
    ctx, page, errors, _ = _open(mock_server, pw_browser)
    try:
        ring = page.evaluate(_INSET_RING)
        sel = f"{_PICK}:nth-child(1)"
        _focus(page, sel)
        page.keyboard.press("Enter")
        got = page.evaluate(_READ, [_PICK, "--good"])
    finally:
        _close(ctx, page, errors)
    assert ring.startswith("inset") or " inset" in ring, ring
    assert got is not None and got["id"], got
    assert got["shadow"] == got["focused"], (got["shadow"], got["focused"])
    assert got["shadow"].startswith(ring), (got["shadow"], ring)
