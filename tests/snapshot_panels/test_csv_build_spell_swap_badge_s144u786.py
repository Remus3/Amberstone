"""Pin the Champ Select adaptive-summoner swap badge as a painted box.

tests/snapshot_panels/test_csv_build_spell_swap_badge_s144u786.py
S144-U-786 (s144 uiux), filed by cycle 731 from a source read of
web/css/panels/champ_select_view.css.
Measured on the parent (headless Chromium, /?ui_mock=1&mode=aram
#champ-select, 1920x920, the adaptive-summoners route answering a swap of
the second spell): the swapped spell is `<img class="csv-build-spell
is-swapped">` and its corner badge was `.csv-build-spell.is-swapped::after
{ content: "!" }`. An img is a replaced element: it generates no ::after,
so CDP DOM lists an ::after node on it but DOM.getBoxModel answers "Could
not compute box model": the "!" corner badge the s209 v2 comment promises
never painted. Only the warn ring showed.

Ruling pinned here:
  - a swapped spell icon sits in a `span.csv-build-spell-swap` wrapper,
    and the wrapper carries the badge, so the "!" has a layout box at the
    icon's top-right corner (it overhangs the 20 px icon's top and right
    edges);
  - the badge is decorative: its generated text has an empty alternative
    (`content: "!" / ""`), so the row (role=button, named from its
    content) reads the same as before, with no "!" in its name. The swap
    reason stays in the icon's alt / title;
  - a swapped spell with no icon (the "?" slot) gets the same wrapper and
    badge, and the wrapper stays its 20 px slot;
  - the unswapped spell keeps no badge; the swapped icon keeps its warn
    ring and its 20 px box; a swapped icon that fails to load hides its
    wrapper, so no "!" is left floating over an empty slot;
  - 5-phase audit pins: no page horizontal overflow, zero page errors.
Synthetic fixture values only (RM-906).
"""
from __future__ import annotations

import json

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}
_ROW = "#view-champ-select .csv-build-row:not(.csv-build-row-collapsed)"
# Jinx|aram stores Flash + Mark; the adaptive route swaps Mark for Barrier.
_ADAPT = json.dumps({
    "ok": True, "summoners": [4, 21], "swapped": True,
    "swap_from": "Mark", "reason": "burst threat",
})
_READY = (
    f"(() => {{ const r = document.querySelector('{_ROW}');"
    " return !!r && r.querySelectorAll('.csv-build-spell.is-swapped').length"
    " === 1; })()"
)

_READ = """(sel) => {
  const row = document.querySelector(sel);
  const icons = [...row.querySelectorAll('img.csv-build-spell')];
  const swapped = row.querySelector('.csv-build-spell.is-swapped');
  const box = (el) => {
    const r = el.getBoundingClientRect();
    return {x: r.left, y: r.top, w: r.width, h: r.height};
  };
  const wrap = swapped ? swapped.closest('.csv-build-spell-swap') : null;
  return {
    icons: icons.map((i) => ({
      alt: i.getAttribute('alt'),
      swapped: i.classList.contains('is-swapped'),
      box: box(i),
      border: getComputedStyle(i).borderTopColor,
    })),
    wrapped: !!wrap,
    wrapBox: wrap ? box(wrap) : null,
    plainBorder: getComputedStyle(icons[0]).borderTopColor,
    overflowX: document.documentElement.scrollWidth
      > document.documentElement.clientWidth,
  };
}"""


def _open(pw_browser, mock_server, fail_icons=False, adapt=_ADAPT):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/api/champ-select/adaptive-summoners*",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=adapt),
    )
    if fail_icons:
        page.route("**/icons/spells/**",
                   lambda route: route.fulfill(status=404, body=""))
    page.goto(mock_server.url + "/?ui_mock=1&mode=aram#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_READY, timeout=10_000)
    return ctx, page, errors


def _after_boxes(ctx, page) -> list:
    """Every ::after pseudo-element node CDP reports inside the spell
    column, keyed by the class of the element that generated it, with its
    content box (x, y, w, h) when it has one. A node with no layout box
    (CDP: "Could not compute box model") reads box=False."""
    cdp = ctx.new_cdp_session(page)
    root = cdp.send("DOM.getDocument", {"depth": -1, "pierce": True})["root"]
    found: list = []

    def walk(node, in_spells):
        attrs = node.get("attributes") or []
        cls = ""
        for i in range(0, len(attrs) - 1, 2):
            if attrs[i] == "class":
                cls = attrs[i + 1]
        here = in_spells or "csv-build-spells" in cls.split()
        if here:
            for pe in node.get("pseudoElements") or []:
                if pe.get("pseudoType") != "after":
                    continue
                try:
                    q = cdp.send("DOM.getBoxModel",
                                 {"nodeId": pe["nodeId"]})["model"]["content"]
                except Exception as exc:  # noqa: BLE001 - CDP says "no box"
                    if "box model" not in str(exc):
                        raise
                    found.append({"host": cls, "box": False})
                    continue
                xs, ys = q[0::2], q[1::2]
                found.append({
                    "host": cls, "box": True,
                    "x": min(xs), "y": min(ys),
                    "w": max(xs) - min(xs), "h": max(ys) - min(ys),
                })
        for child in node.get("children") or []:
            walk(child, here)
        for doc in [node.get("contentDocument")] if node.get(
                "contentDocument") else []:
            walk(doc, here)

    walk(root, False)
    return found


def _row_names(ctx, page) -> list:
    cdp = ctx.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    return [
        (n.get("name") or {}).get("value", "")
        for n in nodes
        if (n.get("role") or {}).get("value") == "button"
        and "Lethal Tempo" in (n.get("name") or {}).get("value", "")
    ]


def test_swap_badge_has_a_layout_box_at_the_icon_corner(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_READ, _ROW)
        afters = _after_boxes(ctx, page)
    finally:
        ctx.close()
    assert [i["swapped"] for i in got["icons"]] == [False, True], got
    assert got["wrapped"], "the swapped icon has no badge wrapper"
    painted = [a for a in afters if a["box"]]
    badges = [a for a in painted if "csv-build-spell-swap" in a["host"]]
    assert len(badges) == 1, afters
    b = badges[0]
    icon = got["icons"][1]["box"]
    assert b["w"] > 0 and b["h"] > 0, b
    # Top-right corner: the badge overhangs the icon's top and right edges.
    assert b["y"] < icon["y"], (b, icon)
    assert b["x"] + b["w"] > icon["x"] + icon["w"], (b, icon)
    assert b["x"] > icon["x"], (b, icon)
    # Only the swapped slot paints a badge.
    assert len(painted) == 1, afters
    assert not got["overflowX"]
    assert errors == []


def test_swapped_icon_keeps_ring_and_size_in_its_wrapper(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_READ, _ROW)
    finally:
        ctx.close()
    sw = got["icons"][1]
    assert (sw["box"]["w"], sw["box"]["h"]) == (20, 20), sw
    assert (got["icons"][0]["box"]["w"], got["icons"][0]["box"]["h"]) == (
        20, 20), got
    assert sw["border"] != got["plainBorder"], got
    # The wrapper is exactly the icon's box, so the column keeps its size.
    assert got["wrapBox"]["w"] == sw["box"]["w"], got
    assert got["wrapBox"]["h"] == sw["box"]["h"], got
    assert errors == []


def test_badge_does_not_enter_the_row_name(pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_READ, _ROW)
        names = _row_names(ctx, page)
    finally:
        ctx.close()
    alt = got["icons"][1]["alt"]
    assert alt.startswith("Barrier (swapped from Mark"), alt
    assert names, "no Lethal Tempo row button in the AX tree"
    assert names[0].endswith(alt.strip()), names
    assert "!" not in names[0], names
    assert errors == []


def test_failed_swapped_icon_leaves_no_floating_badge(
        pw_browser, mock_server):
    ctx, page, errors = _open(pw_browser, mock_server, fail_icons=True)
    try:
        page.wait_for_function(
            f"(() => {{ const r = document.querySelector('{_ROW}');"
            " const w = r && r.querySelector('.csv-build-spell-swap');"
            " return !!w && getComputedStyle(w).display === 'none'; })()",
            timeout=10_000,
        )
        afters = _after_boxes(ctx, page)
    finally:
        ctx.close()
    assert [a for a in afters if a["box"]] == [], afters
    assert errors == []


def test_swapped_no_icon_slot_wears_the_badge_too(pw_browser, mock_server):
    adapt = json.dumps({
        "ok": True, "summoners": [4, 99999], "swapped": True,
        "swap_from": "Mark", "reason": "burst threat",
    })
    ctx, page, errors = _open(pw_browser, mock_server, adapt=adapt)
    try:
        got = page.evaluate("""(sel) => {
          const w = document.querySelector(sel + ' .csv-build-spell-swap');
          const s = w && w.querySelector('.csv-build-spell.empty.is-swapped');
          const r = (el) => { const b = el.getBoundingClientRect();
            return [b.width, b.height]; };
          return {wrap: w ? r(w) : null, slot: s ? r(s) : null};
        }""", _ROW)
        afters = _after_boxes(ctx, page)
    finally:
        ctx.close()
    assert got["slot"] == [20, 20], got
    assert got["wrap"] == got["slot"], got
    painted = [a for a in afters if a["box"]]
    assert [a["host"] for a in painted] == ["csv-build-spell-swap"], afters
    assert errors == []
