"""
tests/snapshot_panels/test_home_snapshot_wide_layout_s144u690.py
S144-U-690 (s144 uiux) - on a wide Home the player-snapshot card lays its
dial, stats and tags side by side instead of stretching one column across
the window.

THE DEFECT. MEASURED in headless Chromium under /?ui_mock=1#home on the SR
tab with a graded card and the full home.json fixture, before the fix. The
card (#home-snapshot-card, first child of #home-overlay) is one flex column
at every width, so at 1920x920 it was 528 px tall: a 162 px dial centred in
a 1778 px row, three 587 px mini tiles, four 1778 px bars, the tags, and a
1778 px wide View Profile button. It pushed the rest of Home down, so the
panel's content was 1216 px in an 815 px box (401 px to scroll), although
RM-1433's comment in home.css said the content fits at 1920x920 (it does on
the ALL tab only, where the card is hidden by design).

THE FIX (web/css/panels/home.css): at 1200 px of window and up (Home card
about 1100 px wide or more) the card is a three-column grid - the dial on
the left spanning two rows, the minis over the bars in the middle, the tags
over View Profile on the right, the header across the top. The empty card's
invisible reserve (S144-U-689) takes the same grid, so empty and graded stay
one height. Narrower windows (the 923x1280 companion) keep the one column.
A media query, not a container query: #home-overlay holds the position:fixed
Find Match picker, and a size container on it would risk re-anchoring that.

RULING (remaining scroll accepted). With the card graded the panel still
holds more than one screen at 1920x920 and at 923x1280; it scrolls its own
content (RM-1433's mechanism), the page never scrolls, and the wheel reaches
the last launcher tile. Pinned below.
"""
import json

import pytest

from tests.snapshot_panels.test_home_snapshot_card import _open_home

_GEOM = """
() => {
  const card = document.getElementById('home-snapshot-card');
  const q = (s) => {
    const el = card.querySelector(':scope > ' + s)
      || card.querySelector(':scope > .ps-reserve > ' + s);
    if (!el) return null;
    const b = el.getBoundingClientRect();
    return {top: b.top, bottom: b.bottom, left: b.left, right: b.right,
            w: b.width, h: b.height};
  };
  const cb = card.getBoundingClientRect();
  const outside = [];
  for (const el of card.querySelectorAll('*')) {
    if (!el.getClientRects().length) continue;
    const b = el.getBoundingClientRect();
    if (b.left < cb.left - 0.5 || b.right > cb.right + 0.5
        || b.top < cb.top - 0.5 || b.bottom > cb.bottom + 0.5) {
      outside.push(String(el.className && el.className.baseVal !== undefined
        ? el.className.baseVal : el.className).slice(0, 40));
    }
  }
  return {
    card: {top: cb.top, bottom: cb.bottom, left: cb.left, right: cb.right,
           w: cb.width, h: cb.height},
    scrollW: card.scrollWidth, clientW: card.clientWidth,
    empty: card.classList.contains('ps-is-empty'),
    header: q('.ps-header'), dial: q('.ps-dial'), minis: q('.ps-minis'),
    bars: q('.ps-bars'), tags: q('.ps-tags'), prof: q('.ps-viewprofile'),
    outside: outside.slice(0, 8),
  };
}
"""

_PANEL = """
() => {
  const ov = document.getElementById('home-overlay');
  const r = ov.getBoundingClientRect();
  const cs = getComputedStyle(ov);
  const tiles = Array.from(ov.querySelectorAll('.home-action-tile'))
    .filter((t) => t.getClientRects().length);
  const last = tiles[tiles.length - 1].getBoundingClientRect();
  const bt = parseFloat(cs.borderTopWidth), bb = parseFloat(cs.borderBottomWidth);
  return {
    clientH: ov.clientHeight, scrollH: ov.scrollHeight, scrollTop: ov.scrollTop,
    docTop: document.documentElement.scrollTop, bodyTop: document.body.scrollTop,
    box: {top: r.top + bt, bottom: r.bottom - bb},
    lastTile: {top: last.top, bottom: last.bottom},
  };
}
"""

_EMPTY_MODEL = {"empty": True, "dial": {"label": "No SR games in 24h"}}

_WIDE = [(1920, 920), (1366, 768), (1280, 720)]
_NARROW = [(923, 1280), (1024, 600)]


def _graded(pw_browser, mock_server, w, h):
    ctx, page, errors = _open_home(pw_browser, mock_server, w=w, h=h)
    page.wait_for_selector("#home-snapshot-card .ps-dial-value", timeout=10_000)
    page.wait_for_function(
        "() => document.querySelectorAll('#home-overlay .home-recent-card')"
        ".length > 0 && document.querySelectorAll("
        "'#home-overlay .home-action-tile').length > 0", timeout=10_000)
    return ctx, page, errors


@pytest.mark.parametrize("vp", _WIDE, ids=lambda v: f"{v[0]}x{v[1]}")
def test_wide_card_sets_dial_stats_and_tags_side_by_side(
        mock_server, pw_browser, vp):
    ctx, page, errors = _graded(pw_browser, mock_server, *vp)
    try:
        g = page.evaluate(_GEOM)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    d, mi, ba, ta, pr, hd = (g["dial"], g["minis"], g["bars"], g["tags"],
                             g["prof"], g["header"])
    # Header across the top.
    assert hd["bottom"] <= min(d["top"], mi["top"], ta["top"]) + 0.5, g
    # Card padding 20 px a side, borders 3 px left and 1 px right.
    assert hd["w"] >= g["card"]["w"] - 2 * 20 - 4 - 1, g
    # Dial left; minis over bars in the middle; tags over View Profile right.
    assert d["right"] <= mi["left"] - 8, g
    assert abs(mi["left"] - ba["left"]) <= 0.5, g
    assert mi["bottom"] <= ba["top"], g
    assert mi["right"] <= ta["left"] - 8 and ba["right"] <= pr["left"] - 8, g
    assert ta["bottom"] <= pr["top"], g
    # The dial starts on the minis' row and sits inside the two stat rows.
    assert abs(d["top"] - mi["top"]) <= 0.5, g
    assert d["bottom"] <= ba["bottom"] + 0.5, g
    # View Profile keeps the hit floor and is no longer a full-width bar.
    assert pr["h"] >= 42 - 0.5, g
    assert pr["w"] <= 0.4 * g["card"]["w"], g
    # The bar tracks keep room to read (label 6.5em + value 2.5em + track).
    assert ba["w"] >= 400, g
    # Nothing escapes the card, and the card is far shorter than the
    # 528 px stacked column it was at 1920x920.
    assert g["outside"] == [] and g["scrollW"] <= g["clientW"], g
    assert g["card"]["h"] <= 300, g


@pytest.mark.parametrize("vp", _NARROW, ids=lambda v: f"{v[0]}x{v[1]}")
def test_narrow_card_keeps_one_column(mock_server, pw_browser, vp):
    ctx, page, errors = _graded(pw_browser, mock_server, *vp)
    try:
        g = page.evaluate(_GEOM)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    d, mi, ba, ta, pr = g["dial"], g["minis"], g["bars"], g["tags"], g["prof"]
    assert d["bottom"] <= mi["top"] and mi["bottom"] <= ba["top"], g
    assert ba["bottom"] <= ta["top"] and ta["bottom"] <= pr["top"], g
    assert abs(mi["w"] - ba["w"]) <= 0.5, g
    assert g["outside"] == [] and g["scrollW"] <= g["clientW"], g


@pytest.mark.parametrize("vp", [(1920, 920), (1280, 720), (923, 1280)],
                         ids=lambda v: f"{v[0]}x{v[1]}")
def test_empty_card_takes_the_graded_layout_and_height(
        mock_server, pw_browser, vp):
    ctx, page, errors = _graded(pw_browser, mock_server, *vp)
    try:
        graded = page.evaluate(_GEOM)
        page.route("**/api/player-snapshot*", lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(_EMPTY_MODEL)))
        page.locator('.home-mode-tab[data-hmode="ARAM"]').click()
        page.wait_for_function(
            "() => !!document.querySelector("
            "'#home-snapshot-card.ps-is-empty .ps-empty-msg')", timeout=10_000)
        empty = page.evaluate(_GEOM)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert empty["empty"] and not graded["empty"]
    assert abs(empty["card"]["h"] - graded["card"]["h"]) <= 1, (graded, empty)
    # The reserve's rows sit where the graded rows sit (same grid).
    for k in ("dial", "minis", "bars", "tags", "prof"):
        for edge in ("left", "w"):
            assert abs(empty[k][edge] - graded[k][edge]) <= 1, (k, graded, empty)


@pytest.mark.parametrize("vp", [(1920, 920), (923, 1280)],
                         ids=lambda v: f"{v[0]}x{v[1]}")
def test_graded_home_scrolls_inside_its_panel_to_the_last_tile(
        mock_server, pw_browser, vp):
    """The ruling: with the card graded Home still holds more than one
    screen at both baselines; the panel scrolls, never the page."""
    ctx, page, errors = _graded(pw_browser, mock_server, *vp)
    try:
        st0 = page.evaluate(_PANEL)
        assert st0["scrollH"] > st0["clientH"], (
            f"anchor: {vp} Home now fits with the graded card; retire the "
            f"scroll ruling in the QA ledger and this test: {st0}")
        box = page.evaluate(
            "() => { const b = document.getElementById('home-overlay')"
            ".getBoundingClientRect(); return [b.left + b.width / 2,"
            " b.top + Math.min(b.height / 2, 30)]; }")
        page.mouse.move(*box)
        still, prev = 0, -1
        for _ in range(40):
            top, end = page.evaluate(
                "() => { const o = document.getElementById('home-overlay');"
                " return [o.scrollTop, o.scrollHeight - o.clientHeight]; }")
            if top >= end - 1:
                break
            still = still + 1 if top == prev else 0
            if still >= 3:
                break
            prev = top
            page.mouse.wheel(0, 400)
            page.wait_for_timeout(80)
        st = page.evaluate(_PANEL)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert st["docTop"] == 0 and st["bodyTop"] == 0, st
    assert st["scrollTop"] >= st["scrollH"] - st["clientH"] - 1, st
    lt, bx = st["lastTile"], st["box"]
    assert lt["top"] >= bx["top"] - 0.5 and lt["bottom"] <= bx["bottom"] + 0.5, st
