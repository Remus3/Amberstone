"""S144-U-769: every Active Match pane says what it is, without a hidden heading.

tests/snapshot_panels/test_active_match_pane_names_s144u769.py

THE RULING (the S144-U-761 FUTURE: "hidden pane headings versus leaving the
outline at the view title"). WP-A6 removed the CALL / FIGHT MODEL / MAP pane
heads on purpose (data-ink; tests/test_overlay_a6_pane_headers_removed.py),
and on the overlay each pane is a floating widget, not a section of a
document. So the heading outline stays at the view title (the <h2> ACTIVE
MATCH) and no hidden <h3> is added. Each pane instead says what it is the way
the BUILD pane already does (S144-U-750, `role="group" aria-label="Build"`)
and the overlay Coach Call body does (S144-U-744, group "Coach call"): as a
named group, so a screen reader entering a pane hears its name.

THE DEFECT (measured on the parent from Chromium's own accessibility tree,
CDP Accessibility, ?ui_mock=1&mode=sr at 1920x1080):
  - dashboard: the CALL body and the MAP pane were unnamed generics, so the
    only named pane in the view was Build; the call lines and the map read as
    loose content after "ACTIVE MATCH";
  - overlay: the DS controls widget (#am-pane-ovds) was an unnamed generic
    holding the OVERLAY settings group and the Fight model group.

THE CONTRACT pinned here, on the dashboard AND the overlay:
  - every displayed .am-pane, or its .am-pane-body, is a named group, and the
    names are, in pane order, "Coach call", "Build", "Map" (dashboard) and
    "Coach call", "Build", "DS controls" (overlay; the map pane is hidden there);
  - the names are the overlay layout's own widget labels in sentence case
    (web/js/lib/overlay_layout.js: "Coach Call", "Build", "DS Controls") and
    the removed WP-A6 head word for the map, so a pane is called the same
    thing in the launcher menu and in the pane;
  - no heading is added: the only heading inside the view is its own title
    on the dashboard, and none on the overlay;
  - nothing paints: no pane head is added back.
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.test_overlay_call_lines_spoken_s144u744 import _open
from tests.snapshot_panels.test_overlay_launcher_menu_names_s144u738 import _ax

_WANT = {
    False: ["Coach call", "Build", "Map"],
    True: ["Coach call", "Build", "DS controls"],
}

# Every displayed pane, in DOM order: the node that should carry the pane's
# name (the pane itself, else its body), tagged with a probe id so the CDP
# read can address it, plus whether a pane head paints.
_TAG = """
() => {
  const vis = (el) => !!el && el.getClientRects().length > 0
    && getComputedStyle(el).visibility !== 'hidden';
  const out = [];
  document.querySelectorAll('#view-active-match .am-pane').forEach((p, i) => {
    if (!vis(p)) return;
    p.dataset.u769 = 'pane' + i;
    const body = p.querySelector(':scope > .am-pane-body');
    if (body) body.dataset.u769 = 'body' + i;
    const head = p.querySelector(':scope > .am-pane-head');
    out.push({i, cls: p.className, hasBody: !!body,
              headShown: vis(head)});
  });
  return out;
}
"""


def _named(page, cdp, sel):
    nodes = _ax(page, cdp, sel)
    if nodes and nodes[0]["role"] == "group" and (nodes[0]["name"] or "").strip():
        return nodes[0]["name"]
    return None


def _headings_in_view(cdp):
    """Heading names Chromium exposes inside #view-active-match."""
    obj = cdp.send("Runtime.evaluate", {
        "expression": "document.getElementById('view-active-match')",
    })["result"]
    nodes = cdp.send("Accessibility.queryAXTree", {
        "objectId": obj["objectId"], "role": "heading",
    })["nodes"]
    return [(n.get("name") or {}).get("value") for n in nodes
            if not n.get("ignored")]


def _read(pw_browser, mock_server, overlay):
    ctx, page, errors = _open(pw_browser, mock_server, {}, overlay=overlay)
    try:
        if overlay:
            page.wait_for_function(
                "!document.getElementById('am-pane-ovds').hidden", timeout=10_000)
        panes = page.evaluate(_TAG)
        cdp = ctx.new_cdp_session(page)
        names = []
        for p in panes:
            name = _named(page, cdp, f"[data-u769='pane{p['i']}']")
            if name is None and p["hasBody"]:
                name = _named(page, cdp, f"[data-u769='body{p['i']}']")
            names.append((p["cls"], name))
        heads = _headings_in_view(cdp)
    finally:
        ctx.close()
    return panes, names, heads, errors


@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_every_active_match_pane_is_a_named_group(mock_server, pw_browser, overlay):
    panes, names, heads, errors = _read(pw_browser, mock_server, overlay)
    assert not errors, f"JS errors: {errors[:3]}"
    # Anchor: an empty pane list would pass any per-pane check.
    assert len(panes) == 3, f"expected three displayed panes: {panes}"
    unnamed = [cls for cls, name in names if name is None]
    assert not unnamed, f"a displayed pane says nothing about what it is: {unnamed}"
    assert [n for _, n in names] == _WANT[overlay], names


@pytest.mark.parametrize("overlay", [False, True], ids=["dashboard", "overlay"])
def test_pane_names_add_no_heading_and_paint_nothing(mock_server, pw_browser, overlay):
    panes, _names, heads, errors = _read(pw_browser, mock_server, overlay)
    assert not errors, f"JS errors: {errors[:3]}"
    assert len(panes) == 3, panes
    # The outline stays at the view title: no hidden pane heading.
    assert heads == ([] if overlay else ["ACTIVE MATCH"]), heads
    # Only the BUILD pane head paints, and only on the dashboard (the overlay
    # strips it, data-ink); no WP-A6 head came back.
    shown = [p["cls"] for p in panes if p["headShown"]]
    want = [] if overlay else [c for c in (p["cls"] for p in panes)
                               if "am-pane-build" in c]
    assert shown == want, shown
