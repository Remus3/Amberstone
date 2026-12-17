"""
tests/snapshot_panels/test_view_sections_named_s144u887.py
Every dashboard view section is a named region: its accessible name is its
own heading (s144 lane uiux, S144-U-887).

Why: S144-U-885 named #view-last-match (aria-labelledby its h2) because the
TFT Post Game Review made the whole section an implicit Tab stop, and a stop
with no name is read as nothing. The other ten view sections carried no name.
None of them is an implicit stop on a ui_mock page today (each holds a
control), but a data state with no control inside would make one an unnamed
stop. And an unnamed <section> is not a landmark at all: Chromium maps it to
a generic node, so the view a screen reader user is in has no region to jump
to. Measured on the prior tree (Chromium AX tree, CDP
Accessibility.getPartialAXTree on the shown view root): ten of the eleven
view sections were role "generic" with an empty name; only #view-last-match
was a "region".

Contract:
  1. static: every <section class="view-section"> in web/index.html carries
     aria-labelledby naming the id of the first <h2> inside that section,
     and that id is unique in the page;
  2. headless Chromium, ui_mock, one page per view (11 views, plus the TFT
     branches of Active Match and Post Game Review): the shown view root's
     AX node is role "region", its name is non-empty, and it equals the AX
     name of the section's own h2; and it is the only view section shown,
     so one view region is in the tree at a time.

Positive control: the same reader, after the section's aria-labelledby is
removed in the page, reports a non-region with an empty name - so the
headless check is not satisfied by any section whatever.

Named limit: the AX name is Chromium's; another engine's name computation is
not read.
"""
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_focus_visible_every_page_s144u762 import _open

ROOT = Path(__file__).resolve().parents[2]
INDEX = ROOT / "web" / "index.html"

VIEWS = [
    ("session", "/?ui_mock=1#session"),
    ("history", "/?ui_mock=1#history"),
    ("lobby", "/?ui_mock=1#lobby"),
    ("champ-select", "/?ui_mock=1&mode=sr#champ-select"),
    ("active-match", "/?ui_mock=1&mode=sr#active-match"),
    ("active-match", "/?ui_mock=1&mode=tft#active-match"),
    ("last-match", "/?ui_mock=1&mode=sr#last-match"),
    ("last-match", "/?ui_mock=1&mode=tft#last-match"),
    ("replay", "/?ui_mock=1#replay"),
    ("build-insights", "/?ui_mock=1#build-insights"),
    ("user-builds", "/?ui_mock=1#user-builds"),
    ("settings", "/?ui_mock=1#settings"),
    ("historical-pgr", "/?ui_mock=1#historical-pgr"),
]

_SECTION_OPEN = re.compile(
    r'<section\b([^>]*\bclass="view-section"[^>]*)>', re.S)


def _sections():
    html = INDEX.read_text(encoding="utf-8")
    opens = list(_SECTION_OPEN.finditer(html))
    out = []
    for i, m in enumerate(opens):
        end = opens[i + 1].start() if i + 1 < len(opens) else len(html)
        attrs = m.group(1)
        sid = re.search(r'\bid="([^"]+)"', attrs).group(1)
        lab = re.search(r'\baria-labelledby="([^"]+)"', attrs)
        h2 = re.search(r'<h2\b([^>]*)>', html[m.end():end])
        h2_id = re.search(r'\bid="([^"]+)"', h2.group(1)) if h2 else None
        out.append((sid, lab.group(1) if lab else None,
                    h2_id.group(1) if h2_id else None))
    return html, out


def test_every_view_section_is_labelled_by_its_own_heading():
    html, secs = _sections()
    # Anchored: the eleven views the menu routes to, not an empty walk.
    assert sorted(s for s, _, _ in secs) == sorted(
        "view-" + v for v in {v for v, _ in VIEWS}), secs
    bad = [(s, lab, h2) for s, lab, h2 in secs if not lab or lab != h2]
    assert bad == [], (
        f"view sections not labelled by their own h2 (section, "
        f"aria-labelledby, h2 id): {bad}")
    for _, lab, _ in secs:
        assert len(re.findall(rf'\bid="{re.escape(lab)}"', html)) == 1, lab


def _ax(page, cdp, selector):
    doc = cdp.send("DOM.getDocument", {"depth": 0})
    nid = cdp.send("DOM.querySelector", {
        "nodeId": doc["root"]["nodeId"], "selector": selector})["nodeId"]
    assert nid, selector
    node = cdp.send("Accessibility.getPartialAXTree", {
        "nodeId": nid, "fetchRelatives": False})["nodes"][0]
    role = (node.get("role") or {}).get("value", "")
    name = (node.get("name") or {}).get("value", "")
    return role, " ".join(str(name).split())


@pytest.mark.parametrize(("view", "query"), VIEWS,
                         ids=[q.split("?", 1)[1] for _, q in VIEWS])
def test_shown_view_section_is_a_region_named_by_its_heading(
        pw_browser, mock_server, view, query):
    ctx, page = _open(pw_browser, mock_server, query)
    try:
        cdp = ctx.new_cdp_session(page)
        sel = f"#view-{view}"
        # The view keeps its hidden attribute; header.css shows it by
        # body[data-view], so "shown" is the computed display.
        assert page.evaluate(
            f"() => getComputedStyle(document.querySelector('{sel}'))"
            ".display !== 'none'"), sel
        # One view region at a time: the others are display none, so out of
        # the AX tree (eleven regions at once would be noise, not a map).
        assert page.evaluate(
            "() => [...document.querySelectorAll('.view-section')].filter("
            "(s) => getComputedStyle(s).display !== 'none').length") == 1
        role, name = _ax(page, cdp, sel)
        _, h2_name = _ax(page, cdp, f"{sel} > .view-section-head h2")
        assert h2_name, (sel, "heading has no name")
        assert (role, name) == ("region", h2_name), (
            f"{sel}: AX role/name {role!r}/{name!r}, want region/"
            f"{h2_name!r}")
    finally:
        ctx.close()


def test_reader_flags_an_unnamed_section(pw_browser, mock_server):
    ctx, page = _open(pw_browser, mock_server, "/?ui_mock=1#settings")
    try:
        cdp = ctx.new_cdp_session(page)
        page.evaluate("() => document.getElementById('view-settings')"
                      ".removeAttribute('aria-labelledby')")
        role, name = _ax(page, cdp, "#view-settings")
        assert role != "region" and name == "", (role, name)
    finally:
        ctx.close()
