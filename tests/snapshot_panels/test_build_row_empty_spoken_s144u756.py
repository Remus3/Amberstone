"""S144-U-756: an empty build row says it holds no items.

tests/snapshot_panels/test_build_row_empty_spoken_s144u756.py

S144-U-750 made each Active Match build row (web/js/panels/active_match.js
_renderAmBuildBody; "Daemon Slayer", "Meta Build", "Ultimate Build") one
group named by its label, with the painted label aria-hidden. A row whose
source is empty (the Meta / Ultimate order not landed yet, /api/build-order
or DS :8860 down, a finished build, or a Daemon Slayer row under six items
with no pick) paints a blank strip that holds the 46 px row height
(build_module.css `.bm-row .bm-strip:empty`, no reflow on absence). Measured
on the parent from Chromium's own accessibility tree (CDP Accessibility) on
the ?ui_mock=1 SR page, overlay and dashboard: the Meta Build and Ultimate
Build groups were named groups with NOTHING in them, so a screen reader said
"Meta Build, group" and stopped - empty, loading and broken read the same.

The contract pinned here, overlay and dashboard:
- an empty row's group holds one text, "No items", and nothing else;
- the words are drawn nowhere (a 1 px clipped box out of flow), and the
  blank strip is still :empty, so the 46 px reserve rule still holds it and
  nothing below moves;
- a row with items says no such words (the note follows the row's state:
  a Meta order that lands drops it from Meta, the empty Ultimate keeps it);
- a Daemon Slayer row that says "All six item slots full" says only that;
- an empty Daemon Slayer row under six items (no pick) says "No items".
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.test_overlay_call_lines_spoken_s144u744 import _open
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax
from tests.snapshot_panels.test_ui_mock_active_match_complete import (
    _open as _open_complete,
)

_NOTE = "No items"
_FULL = "All six item slots full"
_ROWS = {"live": ".bm-live", "meta": ".bm-meta", "ult": ".bm-ult"}

# Synthetic Meta answer: real item ids, none of them a Daemon Slayer pick.
_META_BODY = {"ok": True, "order": [
    {"item_id": 3085, "name": "Runaan's Hurricane"},
    {"item_id": 3033, "name": "Mortal Reminder"},
]}

_GEOM = """
(sel) => {
  const row = document.querySelector('#am-build-body .bm-module > .bm-row' + sel);
  const strip = row.querySelector(':scope > .bm-strip');
  const out = {
    stripEmpty: strip.matches(':empty'),
    stripH: strip.getBoundingClientRect().height,
    icons: strip.querySelectorAll('[data-radial-item], img').length,
    notes: [],
  };
  // Every node under the row that carries text and is not the painted label
  // or the strip: the visually hidden note, if any.
  row.querySelectorAll(':scope > :not(.bm-row-label):not(.bm-strip)').forEach((n) => {
    const r = n.getBoundingClientRect();
    const cs = getComputedStyle(n);
    out.notes.push({
      text: n.textContent, area: r.width * r.height,
      position: cs.position, clip: cs.clipPath,
    });
  });
  return out;
}
"""


def _row_texts(page, cdp, key):
    sel = "#am-build-body .bm-module > .bm-row" + _ROWS[key]
    group = _ax(page, cdp, sel)
    texts = [t["name"] for t in _ax(page, cdp, sel, role="StaticText")]
    return group, texts


def _assert_note_drawn_nowhere(geom):
    assert len(geom["notes"]) == 1, geom
    note = geom["notes"][0]
    assert note["text"] == _NOTE, geom
    assert note["position"] == "absolute", geom
    assert note["area"] <= 1, geom
    assert note["clip"] != "none", geom
    # The blank strip still matches the 46 px reserve rule.
    assert geom["stripEmpty"] is True, geom
    assert geom["stripH"] >= 46, geom


@pytest.mark.parametrize("overlay", [True, False], ids=["overlay", "dashboard"])
def test_empty_meta_and_ultimate_rows_say_no_items(
        mock_server, pw_browser, overlay):
    ctx, page, errors = _open(pw_browser, mock_server, {}, overlay=overlay)
    try:
        page.wait_for_selector(
            "#am-build-body .bm-live [role='button']", timeout=10_000)
        cdp = ctx.new_cdp_session(page)
        live_group, live_texts = _row_texts(page, cdp, "live")
        meta_group, meta_texts = _row_texts(page, cdp, "meta")
        ult_group, ult_texts = _row_texts(page, cdp, "ult")
        meta_geom = page.evaluate(_GEOM, _ROWS["meta"])
        ult_geom = page.evaluate(_GEOM, _ROWS["ult"])
        live_geom = page.evaluate(_GEOM, _ROWS["live"])
    finally:
        ctx.close()

    # Positive control: the Daemon Slayer row holds its wired item buttons,
    # so it says no "No items".
    assert live_group[0]["name"] == "Daemon Slayer", live_group
    assert live_geom["icons"] >= 1, live_geom
    assert _NOTE not in live_texts, live_texts
    assert live_geom["notes"] == [], live_geom

    for name, group, texts, geom in (
            ("Meta Build", meta_group, meta_texts, meta_geom),
            ("Ultimate Build", ult_group, ult_texts, ult_geom)):
        assert group and group[0]["role"] == "group", group
        assert group[0]["name"] == name, group
        assert geom["icons"] == 0, geom
        assert texts == [_NOTE], (
            f"the empty {name} row is a named group with nothing in it: "
            f"{texts}")
        _assert_note_drawn_nowhere(geom)
    assert errors == [], errors


@pytest.mark.parametrize("overlay", [True, False], ids=["overlay", "dashboard"])
def test_a_landed_meta_order_drops_the_note_and_the_empty_ultimate_keeps_it(
        mock_server, pw_browser, overlay):
    # Answer the Meta order (not the from-scratch level 18 Ultimate order)
    # before the page asks for it.
    orig_new_context = pw_browser.new_context

    def _ctx_with_meta(*a, **k):
        c = orig_new_context(*a, **k)

        def _order(route):
            b = json.loads(route.request.post_data or "{}")
            if b.get("level") == 18 and b.get("items") == []:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps({"ok": True, "order": []}))
            else:
                route.fulfill(status=200, content_type="application/json",
                              body=json.dumps(_META_BODY))
        c.route(on_path("/api/build-order"), _order)
        return c

    class _Browser:
        new_context = staticmethod(_ctx_with_meta)

    ctx, page, errors = _open(_Browser, mock_server, {}, overlay=overlay)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#am-build-body .bm-meta img').length >= 2",
            timeout=15_000)
        cdp = ctx.new_cdp_session(page)
        _, meta_texts = _row_texts(page, cdp, "meta")
        _, ult_texts = _row_texts(page, cdp, "ult")
        meta_geom = page.evaluate(_GEOM, _ROWS["meta"])
        ult_geom = page.evaluate(_GEOM, _ROWS["ult"])
    finally:
        ctx.close()

    assert meta_geom["icons"] >= 2, meta_geom
    assert _NOTE not in meta_texts, meta_texts
    assert meta_geom["notes"] == [], meta_geom
    assert ult_texts == [_NOTE], ult_texts
    _assert_note_drawn_nowhere(ult_geom)
    assert errors == [], errors


@pytest.mark.parametrize("overlay", [True, False], ids=["overlay", "dashboard"])
def test_empty_daemon_slayer_row_under_six_items_says_no_items(
        mock_server, pw_browser, overlay):
    ctx, page, errors = _open(
        pw_browser, mock_server, {"daemon_slayer_picks": []}, overlay=overlay)
    try:
        page.wait_for_selector("#am-build-body .bm-module > .bm-live",
                               timeout=10_000)
        cdp = ctx.new_cdp_session(page)
        _, live_texts = _row_texts(page, cdp, "live")
        live_geom = page.evaluate(_GEOM, _ROWS["live"])
    finally:
        ctx.close()

    assert live_geom["icons"] == 0, live_geom
    assert live_texts == [_NOTE], live_texts
    _assert_note_drawn_nowhere(live_geom)
    assert errors == [], errors


@pytest.mark.parametrize("overlay", ["", "&overlay=1"], ids=["dashboard", "overlay"])
def test_full_inventory_row_says_only_its_line(mock_server, pw_browser, overlay):
    ctx, page, errors = _open_complete(pw_browser, mock_server, "complete",
                                       overlay)
    try:
        cdp = ctx.new_cdp_session(page)
        _, live_texts = _row_texts(page, cdp, "live")
        live_geom = page.evaluate(_GEOM, _ROWS["live"])
    finally:
        page.close()
        ctx.close()

    assert live_texts == [_FULL], live_texts
    assert live_geom["notes"] == [], live_geom
    assert errors == [], errors
