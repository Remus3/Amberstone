"""Pin the Post Game Review ALLY / ENEMY rosters as named groups.

tests/snapshot_panels/test_pgr_roster_group_names_s144u772.py
S144-U-772 (s144 uiux), filed by cycle 718. The Build tab's two roster
columns (live #lm-tc-table and the archive #hpgr-tc-table) carry their side
only as a painted label, span.lm-tc-group-label "ALLY" / "ENEMY", beside the
side's result pill. Measured on the parent (headless Chromium, CDP
Accessibility, 1920x920): each .lm-tc-group was an unnamed generic box and
each ul.lm-tc-list an unnamed list, so a screen reader entering either list
heard "list, 5 items" with no word for whose side it was (WCAG 1.3.1).

Ruling pinned here (group naming, not headings):
  - each .lm-tc-group is role="group", aria-labelledby its own label span
    (ids lm-tc-<side>-label / hpgr-tc-<side>-label), so the group's name is
    the visible label word and the result pill, MVP card and list are all
    inside it;
  - not headings: the S144-U-770 outline holds topic heads (h3 under the
    POST GAME REVIEW h2); ALLY / ENEMY are positional column labels in a
    flex row with the result pill, the archive view has no h3 at all, and
    the S144-U-750 / S144-U-769 precedent names a widget column as a group;
  - the name is the label alone, never the result word: the pill is read
    in order inside the group, and its ::before triangle glyph would leak
    into a name built from it;
  - paint unchanged: role and aria-labelledby only, no CSS selects either.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_roster_reflow import (
    _open_archive, _open_live,
)

ROOT = Path(__file__).resolve().parent.parent.parent
INDEX = ROOT / "web" / "index.html"
VIEWPORT = {"width": 1920, "height": 920}

_CASES = [("live", "sr"), ("live", "aram"), ("live", "arena"),
          ("archive", "sr"), ("archive", "arena")]

_STATIC = """() => [...document.querySelectorAll(
  '#lm-tc-table .lm-tc-group, #hpgr-tc-table .lm-tc-group')].map((g) => {
  const ids = (g.getAttribute('aria-labelledby') || '').split(/\\s+/)
    .filter(Boolean);
  return {
    side: g.dataset.side,
    role: g.getAttribute('role'),
    ids,
    owned: ids.map((id) => {
      const el = document.getElementById(id);
      return el ? [g.contains(el), el.className, el.textContent.trim()]
                : null;
    }),
  };
})"""


def _ax_groups(ctx, page, table_id):
    """Chromium's accessibility tree under the roster table: every
    non-ignored group as (name, [list item counts of the lists inside])."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": f"document.getElementById('{table_id}')",
    })["result"]
    part = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"]
    root = part[0]["nodeId"] if part else None
    full = cdp.send("Accessibility.getFullAXTree")["nodes"]
    cdp.detach()
    by_id = {n["nodeId"]: n for n in full}

    def role(n):
        return (n.get("role") or {}).get("value")

    def lists_in(nid, out):
        n = by_id.get(nid)
        if n is None:
            return out
        if not n.get("ignored") and role(n) == "list":
            out.append(sum(1 for c in n.get("childIds") or []
                           if role(by_id.get(c, {})) == "listitem"))
        for c in n.get("childIds") or []:
            lists_in(c, out)
        return out

    groups: list[tuple[str, list[int]]] = []

    def walk(nid):
        n = by_id.get(nid)
        if n is None:
            return
        if not n.get("ignored") and role(n) == "group":
            name = ((n.get("name") or {}).get("value") or "").strip()
            groups.append((name, lists_in(nid, [])))
            return
        for c in n.get("childIds") or []:
            walk(c)

    if root is not None:
        walk(root)
    return groups


@pytest.fixture(scope="module", params=_CASES,
                ids=[f"{v}-{m}" for (v, m) in _CASES])
def measured(request, mock_server, pw_browser):
    view, mode = request.param
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        opener = _open_live if view == "live" else _open_archive
        _view_id, table_id = opener(page, mock_server.url, mode)
        static = page.evaluate(_STATIC)
        groups = _ax_groups(ctx, page, table_id)
        results = page.evaluate(
            "(t) => [...document.querySelectorAll("
            "'#' + t + ' .lm-tc-group-result')].map((e) => e.textContent"
            ".trim())", table_id)
    finally:
        page.close()
        ctx.close()
    return view, mode, static, groups, results, errors


def test_markup_names_each_roster_group_by_its_label():
    """Static half: the four roster groups in web/index.html (live + archive)
    carry role=group and point at their own label span."""
    html = INDEX.read_text(encoding="utf-8")
    for prefix in ("lm", "hpgr"):
        for side, word in (("ally", "ALLY"), ("enemy", "ENEMY")):
            label = (f'<span class="lm-tc-group-label" '
                     f'id="{prefix}-tc-{side}-label">{word}</span>')
            assert html.count(label) == 1, label
            assert html.count(
                f'aria-labelledby="{prefix}-tc-{side}-label"') == 1, (
                prefix, side)


def test_each_group_is_named_by_its_own_label(measured):
    view, mode, static, _groups, _results, errors = measured
    assert errors == [], errors
    # Both tables are in the document whichever view is open.
    assert [g["side"] for g in static] == ["ally", "enemy"] * 2, static
    for i, g in enumerate(static):
        prefix = "lm" if i < 2 else "hpgr"
        assert g["role"] == "group", g
        assert g["ids"] == [f"{prefix}-tc-{g['side']}-label"], g
        assert g["owned"] == [[True, "lm-tc-group-label",
                               g["side"].upper()]], g


def test_accessibility_tree_names_both_sides(measured):
    view, mode, _static, groups, results, errors = measured
    assert errors == [], errors
    # Anchor: the rosters really rendered (an empty table would pass the
    # name check vacuously) and the result pills carry a word.
    assert [name.casefold() for name, _ in groups] == ["ally", "enemy"], (
        view, mode, groups)
    for name, lists in groups:
        assert len(lists) == 1 and lists[0] >= 1, (view, mode, name, lists)
    # The name is the label alone: never the result word.
    for (name, _lists), result in zip(groups, results):
        assert result and result != "-", (view, mode, results)
        assert result.casefold() not in name.casefold(), (name, result)
