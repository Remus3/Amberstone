"""S144-U-698: the overlay NEXT BUY widget shows the next item's whole name.

The widget (w-nextbuy, #am-next-buy, web/js/panels/next_buy.js) is three
fixed rows - NEXT / GOLD / TRINKET - of a 64 px label column, an 8 px gap
and a value set in bold 17 px with `white-space: nowrap; overflow: hidden;
text-overflow: ellipsis` (web/css/panels/next_buy.css .nb-v). The frame was
widened 210 -> 260 px on 2026-07-23 for "Berserker's Greaves" and
"Farsight Alteration" (about 155 px), which leaves a 170 px value box.

Measured headless at 1920x1080 and at 2560x1440 (ovscale 1.333) under
?ui_mock=1&mode=aram&overlay=1, before this slice: the ARAM fixture's next
item, "Blade of The Ruined King", painted as "Blade of The Rui..."
(scrollWidth 206 against clientWidth 170). Over every item name a Summoner's
Rift or ARAM game can buy (DDragon, data/daemon_slayer/<current>/items.json:
purchasable, in store, no champion or ally lock, on map 11 or 12, base ids
plus the 12xxxx ARAM variants; 215 names), 18 were cut in the harness's
Lato stand-in and 19 in Segoe UI Bold (the CSS stack's Windows fallback),
among them Ionian Boots of Lucidity, Locket of the Iron Solari, Rylai's
Crystal Scepter, Lord Dominik's Regards, Caulfield's Warhammer, Staff of
Flowing Water, Experimental Hexplate and Youmuu's Ghostblade. The widest is
the ARAM "Sword of Blossoming Dawn" at 225.9 px in Segoe UI Bold.

The NEXT row is the widget's whole job: a cut name is the one thing a
player cannot read off the shop at a glance. The fix widened w-nextbuy to
330 px (the overlay's widen-to-fit law, as w-ovds 260 / w-objgauges 288),
a 240 px value box. The rows stay nowrap + ellipsis, so a still longer name
degrades by truncating, never by wrapping.

S144-U-1018 (cycle 949) closed two gaps. (1) The Arena shop was not in the
set, and its "Crown of the Shattered Queen" (444644) was cut: 250.1 px in
Segoe UI Bold against 240. The set is now every name the catalog sells on
map 11, 12 or 30, and the widget is 350 px (a 260 px value box), grown to
the left: x 990..1340, pinned clear of every other default by
tests/test_overlay_default_layout_collision.py. (2) Since RM-2182 the
harness registers its one-width stub font under the name "Segoe UI", so the
"segoe-ui" case here measured the stub twice and the real face never. The
"host" case now opens the page without the stub and checks that the face it
reads has letters of different widths.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from tests.snapshot_panels.test_overlay_view import _open_overlay

_ROOT = Path(__file__).resolve().parents[2]
_ROW = "#am-next-buy .nb-item .nb-v"


def _buyable_names() -> list[str]:
    """Every item name a Summoner's Rift (map 11), ARAM (12) or Arena (30)
    game can buy, from the DDragon catalog data/daemon_slayer/current.txt
    selects."""
    ver = (_ROOT / "data" / "daemon_slayer" / "current.txt").read_text(
        encoding="utf-8").strip()
    data = json.loads(
        (_ROOT / "data" / "daemon_slayer" / ver / "items.json").read_text(
            encoding="utf-8"))["data"]
    names = set()
    for row in data.values():
        gold = row.get("gold") or {}
        maps = row.get("maps") or {}
        if not gold.get("purchasable") or not gold.get("total"):
            continue
        if row.get("inStore", True) is False:
            continue
        if row.get("requiredChampion") or row.get("requiredAlly"):
            continue
        if not any(maps.get(m) for m in ("11", "12", "30")):
            continue
        names.add(row["name"])
    return sorted(names)


def _wait_row(page, text):
    page.wait_for_function(
        "([sel, t]) => { const v = document.querySelector(sel);"
        " return !!v && v.textContent === t; }",
        arg=[_ROW, text], timeout=10_000)


@pytest.mark.parametrize("scale", [None, "1.333"])
def test_the_ui_mock_next_item_shows_its_whole_name(
        mock_server, pw_browser, scale):
    q = "?ui_mock=1&mode=aram&overlay=1"
    if scale:
        q += f"&ovscale={scale}"
    ctx, page, errors = _open_overlay(pw_browser, mock_server, query=q)
    try:
        # Premise: the fixture's next item is the long name that was cut.
        _wait_row(page, "Blade of The Ruined King")
        got = page.evaluate(
            "(sel) => { const v = document.querySelector(sel);"
            " return {sw: v.scrollWidth, cw: v.clientWidth,"
            " to: getComputedStyle(v).textOverflow}; }", _ROW)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    # The ellipsis rule stays: a name past every real one still truncates.
    assert got["to"] == "ellipsis", got
    assert got["sw"] <= got["cw"], (
        f"NEXT row cut: scrollWidth {got['sw']} > clientWidth {got['cw']}")


_FACES = [
    pytest.param("stub", id="stub"),
    # The stub is registered as "Segoe UI" (_webfont_stub.py), so the real
    # face is only read on a page opened without it.
    pytest.param("host", id="host-segoe-ui", marks=pytest.mark.skipif(
        sys.platform != "win32",
        reason="Segoe UI, the first face of the CSS stack, ships with"
               " Windows only")),
]


@pytest.mark.parametrize("mode", ["aram", "arena_live"])
@pytest.mark.parametrize("face", _FACES)
def test_every_buyable_item_name_fits_the_next_row(
        mock_server, pw_browser, face, mode):
    names = _buyable_names()
    # Premise: the catalog read found the three shops, including the widest
    # names measured, so an empty or wrong read cannot pass.
    assert len(names) > 200, len(names)
    for known in ("Sword of Blossoming Dawn", "Blade of The Ruined King",
                  "Crown of the Shattered Queen", "Shield of Molten Stone"):
        assert known in names, known
    browser = pw_browser._browser if face == "host" else pw_browser
    ctx, page, errors = _open_overlay(
        browser, mock_server, query=f"?ui_mock=1&mode={mode}&overlay=1")
    try:
        page.wait_for_function(
            "(sel) => { const v = document.querySelector(sel);"
            " return !!v && v.textContent.trim().length > 1; }",
            arg=_ROW, timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => true)")
        # Each name is drawn in the real NEXT value cell, one at a time, in
        # the same synchronous pass, so no repaint can land in between.
        got = page.evaluate(
            """([sel, names]) => {
              const v = document.querySelector(sel);
              const keep = v.textContent;
              const width = (t) => {
                v.textContent = t;
                const r = document.createRange();
                r.selectNodeContents(v);
                return r.getBoundingClientRect().width;
              };
              const thin = width('iiiiiiii');
              const wide = width('MMMMMMMM');
              const cut = [];
              for (const n of names) {
                const w = width(n);
                if (w > v.clientWidth) {
                  cut.push(n + ' ' + w.toFixed(1) + '/' + v.clientWidth);
                }
              }
              v.textContent = keep;
              return {cut, thin, wide};
            }""", [_ROW, names])
    finally:
        ctx.close()
    assert not errors, errors[:3]
    # Anchor: the stub draws every letter one width, a real face does not.
    if face == "host":
        assert got["wide"] > 2 * got["thin"] > 0, got
    else:
        assert abs(got["wide"] - got["thin"]) < 0.5, got
    assert not got["cut"], (
        f"{len(got['cut'])} item names cut in the NEXT row: {got['cut']}")


def test_next_buy_widget_is_350_px_at_its_default_spot(
        mock_server, pw_browser):
    ctx, page, errors = _open_overlay(
        pw_browser, mock_server, query="?ui_mock=1&mode=aram&overlay=1")
    try:
        _wait_row(page, "Blade of The Ruined King")
        box = page.evaluate(
            "() => { const r = document.querySelector("
            "'.ovx-widget[data-ovx-id=\"w-nextbuy\"]')"
            ".getBoundingClientRect(); return [r.left, r.width]; }")
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert box == [990, 350], box
