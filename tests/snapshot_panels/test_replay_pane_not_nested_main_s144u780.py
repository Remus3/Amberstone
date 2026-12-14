"""Pin the Replay detail pane as a named region, not a second <main>.

tests/snapshot_panels/test_replay_pane_not_nested_main_s144u780.py
S144-U-780 (s144 uiux), the FUTURE row filed by S144-U-776 (cycle 723).
Measured on the parent (headless Chromium, CDP Accessibility, 1920x920,
/?ui_mock=1#replay):
  - web/index.html held TWO <main> elements: the top-level "Coaching
    panels" <main> (a child of <body>) and <main class="replay-main-pane">
    inside section#view-replay. HTML allows one <main> without the hidden
    attribute, and a <main> may not descend from <section> (it is not
    "hierarchically correct"), so the markup was non-conforming;
  - in the Replay view that second <main> was the page's only exposed
    main landmark, and it was UNNAMED, so moving by landmark said "main"
    with no word for the selected match it holds;
  - header.css had to hide every <main> in the Replay view and then
    un-hide this one (`body[data-view="replay"] main.replay-main-pane`),
    a rule that existed only because of the tag.

Ruling pinned here:
  - the pane is a <div class="replay-main-pane"> with role=region and
    aria-label "Selected match" (the pane beside the RECENT MATCHES list
    shows the match picked from it), so landmark navigation keeps a stop
    there, now named, and the document has exactly one <main>, a child of
    <body> (since S144-U-785 (b) that main is #view-content, which holds
    the Replay view, so the view exposes one main landmark);
  - the header.css un-hide is gone (it matches nothing); the pane still
    computes display:flex in the Replay view and still fills the grid's
    second column (paint unchanged: every box in #view-replay measured the
    same before and after, see the QA ledger entry).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from tests import _css_split
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
VIEWPORT = {"width": 1920, "height": 920}
_NAME = "Selected match"


def _ax(ctx, page, expr):
    """(role, name) of Chromium's node for expr, or None when ignored."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {"expression": expr})["result"]
    assert obj.get("objectId"), f"no element for {expr}"
    node = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"][0]
    cdp.detach()
    if node.get("ignored"):
        return None
    return ((node.get("role") or {}).get("value"),
            ((node.get("name") or {}).get("value") or "").strip())


def _landmarks(ctx, page):
    """Every unignored landmark role in the full accessibility tree."""
    cdp = ctx.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    cdp.detach()
    out = []
    for n in nodes:
        if n.get("ignored"):
            continue
        role = (n.get("role") or {}).get("value")
        if role in ("main", "region", "complementary", "navigation",
                    "banner", "contentinfo"):
            out.append((role, ((n.get("name") or {}).get("value") or "").strip()))
    return out


@pytest.fixture
def replay(pw_browser, mock_server):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/?ui_mock=1#replay",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#replay-match-list .replay-match-row",
                           timeout=10_000)
    page.wait_for_timeout(150)
    yield ctx, page
    ctx.close()
    assert not errors, f"page errors: {errors}"


def test_document_has_one_main_and_it_is_a_child_of_body(replay):
    _ctx, page = replay
    got = page.evaluate("""() => {
      const ms = Array.from(document.querySelectorAll('main'));
      return ms.map(m => [m.parentElement && m.parentElement.tagName,
                          m.id]);
    }""")
    # S144-U-785 (b): the one <main> is #view-content (it was the coaching
    # grid, hidden in every view, when this pin was written).
    assert got == [["BODY", "view-content"]], got


def test_pane_is_a_div_region_named_selected_match(replay):
    ctx, page = replay
    s = page.evaluate("""() => {
      const p = document.querySelector('#view-replay .replay-main-pane');
      return p && [p.tagName, p.getAttribute('role'),
                   p.getAttribute('aria-label')];
    }""")
    assert s == ["DIV", "region", _NAME], s
    got = _ax(ctx, page,
              "document.querySelector('#view-replay .replay-main-pane')")
    assert got == ("region", _NAME), got


def test_replay_view_exposes_one_main_and_one_named_pane_region(replay):
    ctx, page = replay
    marks = _landmarks(ctx, page)
    # S144-U-785 (b): the view sits in main#view-content, the page's one
    # main landmark; the pane inside it is a region, never a second main.
    assert [m for m in marks if m[0] == "main"] == [("main", "")], marks
    assert marks.count(("region", _NAME)) == 1, marks


def test_pane_still_flex_and_fills_the_second_grid_column(replay):
    _ctx, page = replay
    g = page.evaluate("""() => {
      const b = document.getElementById('replay-body');
      const l = b.querySelector('.replay-list-pane');
      const p = b.querySelector('.replay-main-pane');
      const br = b.getBoundingClientRect(), lr = l.getBoundingClientRect(),
            pr = p.getBoundingClientRect();
      return {disp: getComputedStyle(p).display,
              dir: getComputedStyle(p).flexDirection,
              gap: parseFloat(getComputedStyle(b).columnGap),
              bL: br.left, bR: br.right, bT: br.top, bB: br.bottom,
              lR: lr.right, pL: pr.left, pR: pr.right, pT: pr.top,
              pB: pr.bottom};
    }""")
    assert g["disp"] == "flex" and g["dir"] == "column", g
    assert abs(g["pR"] - g["bR"]) < 1, g
    assert abs(g["pL"] - (g["lR"] + g["gap"])) < 1, g
    assert abs(g["pT"] - g["bT"]) < 1 and abs(g["pB"] - g["bB"]) < 1, g
    assert g["pR"] - g["pL"] > 1000, g


def test_header_css_carries_no_main_un_hide_for_the_pane():
    # Read through the split helper (docs/WEB_CSS_SPLIT_PLAN.md rule 5):
    # once a header.css slice lands, an absence check on header.css alone
    # would pass while the rule came back in a landed piece.
    css = _css_split.family_text("web/css/panels/header.css")
    assert "main.replay-main-pane" not in css
