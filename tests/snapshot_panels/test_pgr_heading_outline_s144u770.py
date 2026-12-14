"""Pin the SR / ARAM / Arena Post Game Review section heads as real headings.

tests/snapshot_panels/test_pgr_heading_outline_s144u770.py
S144-U-770 (s144 uiux), the SR Post Game Review half of the S144-U-761
FUTURE (the Active Match half is S144-U-769). The section heads inside
#lm-body painted as heading text but were plain boxes: "Phases that
mattered" (div.lm-wpa-head), the three Quick Review column heads
(div.lm-qr-col-head), "Objectives" (div.lm-tl-ribbon-head) and "Decision
branches" (span.lm-br-title). Measured on the parent (headless Chromium,
?ui_mock=1&mode=<sr|aram|arena>#last-match, 1920x920, CDP Accessibility):
the only heading under #view-last-match was the "POST GAME REVIEW" h2, so a
screen reader's heading list could not reach any section of the review
(WCAG 1.3.1, 2.4.6). The TFT Post Game Review already has five h3.

Ruling pinned here:
  - each of those six heads is a real <h3>, one level under the view's h2;
    the class and text are unchanged;
  - no hidden heading: a head whose section is hidden (an empty WPA wrap,
    the Graph tab's ribbon on an inactive tab or in a mode with no
    timeline, an absent branch capture) stays out of the outline because
    its container is display: none, never by an aria trick;
  - the outline follows the selected tab (only the visible tab's heads are
    headings in the accessibility tree);
  - the paint is unchanged: every h3 lays out and computes exactly like the
    div / span it replaced. No CSS change was needed: every head class
    already sets its own font-size and weight, and the universal
    `* { margin: 0 }` in web/css/panels/base.css zeroes the UA h3 margin.
    A head class that stops setting its font-size fails the twin check
    below (measured: 31.59px h3 vs 27px div).
"""
from __future__ import annotations

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

VIEWPORT = {"width": 1920, "height": 920}

# (selector, tag it was before S144-U-770)
_HEADS = [
    (".lm-wpa-head", "div"),
    (".lm-qr-col-head", "div"),
    (".lm-tl-ribbon-head", "div"),
    (".lm-br-title", "span"),
]

_QR = ["What went right", "What went wrong as a team", "What you fail most at"]
_PGR = (2, "POST GAME REVIEW")
_BR = (3, "Decision branches")

# The visible outline per mode and selected tab, from the ?ui_mock=1
# fixtures (the WPA wrap is empty there; the timeline ribbon is SR only).
_OUTLINE = {
    "ai-analysis": lambda mode: [_PGR] + [(3, q) for q in _QR] + [_BR],
    "graph": lambda mode: (
        [_PGR, (3, "Objectives"), _BR] if mode == "sr" else [_PGR, _BR]),
    "build": lambda mode: [_PGR, _BR],
}

_TAGS = """(sels) => sels.map((s) => [...document.querySelectorAll(
  '#view-last-match ' + s)].map((el) => el.tagName.toLowerCase()))"""

# Lay a twin of each head out in its own parent with the tag it had before
# S144-U-770, then compare box and computed paint properties.
_TWIN = """([sel, oldTag]) => {
  const props = ['display', 'font-size', 'font-weight', 'font-family',
    'line-height', 'letter-spacing', 'text-transform', 'color',
    'margin-top', 'margin-right', 'margin-bottom', 'margin-left',
    'padding-top', 'padding-bottom', 'border-top-width'];
  const out = [];
  for (const el of document.querySelectorAll('#view-last-match ' + sel)) {
    if (el.offsetParent === null) continue;
    const twin = document.createElement(oldTag);
    twin.className = el.className;
    twin.textContent = el.textContent;
    el.parentNode.insertBefore(twin, el);
    const a = getComputedStyle(el), b = getComputedStyle(twin);
    const ra = el.getBoundingClientRect(), rb = twin.getBoundingClientRect();
    const diff = props.filter((p) => a.getPropertyValue(p) !== b.getPropertyValue(p))
      .map((p) => [p, a.getPropertyValue(p), b.getPropertyValue(p)]);
    if (Math.abs(ra.width - rb.width) > 0.5) diff.push(['width', ra.width, rb.width]);
    if (Math.abs(ra.height - rb.height) > 0.5) diff.push(['height', ra.height, rb.height]);
    out.push([el.textContent.trim(), diff]);
    twin.remove();
  }
  return out;
}"""


def _open(pw_browser, mock_server, mode="sr"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport=VIEWPORT)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const t = document.getElementById('lm-mode-tag');"
        " return t && t.textContent.trim() !== '-'; })()",
        timeout=10_000)
    # The Quick Review columns and the branch capture fill after the meta
    # tag; wait for both so the outline is the settled one.
    page.wait_for_function(
        "(() => { const b = document.getElementById('lm-branch-review');"
        " const q = document.querySelector('#lm-qr-right li');"
        " return b && !b.hidden && q && !/loading/.test(q.textContent); })()",
        timeout=10_000)
    return ctx, page, errors


def _ax_outline(ctx, page):
    """Chromium's own accessibility tree under #view-last-match: every
    non-ignored heading as (level, name), in tree order."""
    cdp = ctx.new_cdp_session(page)
    obj = cdp.send("Runtime.evaluate", {
        "expression": "document.getElementById('view-last-match')",
    })["result"]
    nodes = cdp.send("Accessibility.getPartialAXTree", {
        "objectId": obj["objectId"], "fetchRelatives": False,
    })["nodes"]
    root = nodes[0]["nodeId"] if nodes else None
    full = cdp.send("Accessibility.getFullAXTree")["nodes"]
    by_id = {n["nodeId"]: n for n in full}
    heads: list[tuple[int, str]] = []

    def level(n):
        for p in n.get("properties") or []:
            if p.get("name") == "level":
                return int((p.get("value") or {}).get("value") or 0)
        return 0

    def walk(nid):
        n = by_id.get(nid)
        if n is None:
            return
        if not n.get("ignored") and (n.get("role") or {}).get("value") == "heading":
            heads.append((level(n),
                          ((n.get("name") or {}).get("value") or "").strip()))
        for c in n.get("childIds") or []:
            walk(c)

    if root is not None:
        walk(root)
    cdp.detach()
    return heads


def _fold(outline):
    # Chromium names a heading by its RENDERED text, so text-transform:
    # uppercase reaches the name; compare case-insensitively.
    return [(lvl, name.casefold()) for lvl, name in outline]


def test_every_section_head_is_an_h3(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        tags = page.evaluate(_TAGS, [s for s, _ in _HEADS])
    finally:
        ctx.close()
    assert errors == [], errors
    assert tags == [["h3"], ["h3", "h3", "h3"], ["h3"], ["h3"]], tags


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
@pytest.mark.parametrize("tab", ["ai-analysis", "graph", "build"])
def test_outline_follows_the_selected_tab(mock_server, pw_browser, mode, tab):
    ctx, page, errors = _open(pw_browser, mock_server, mode)
    try:
        page.click(f"#lm-tabbed-section .lm-tab[data-tab='{tab}']")
        outline = _ax_outline(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    assert _fold(outline) == _fold(_OUTLINE[tab](mode)), outline


def test_phases_head_joins_the_outline_when_its_section_shows(
        mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        hidden_outline = _ax_outline(ctx, page)
        page.evaluate(
            "document.getElementById('lm-wpa-wrap').hidden = false")
        shown_outline = _ax_outline(ctx, page)
    finally:
        ctx.close()
    assert errors == [], errors
    phases = (3, "phases that mattered")
    assert phases not in _fold(hidden_outline), hidden_outline
    assert _fold(shown_outline) == [
        (2, "post game review"), phases,
        *[(3, q.casefold()) for q in _QR], (3, "decision branches"),
    ], shown_outline


@pytest.mark.parametrize("tab", ["ai-analysis", "graph"])
def test_each_h3_paints_like_the_box_it_replaced(mock_server, pw_browser, tab):
    ctx, page, errors = _open(pw_browser, mock_server, "sr")
    try:
        page.click(f"#lm-tabbed-section .lm-tab[data-tab='{tab}']")
        page.evaluate(
            "document.getElementById('lm-wpa-wrap').hidden = false")
        results = [r for sel_tag in _HEADS
                   for r in page.evaluate(_TWIN, list(sel_tag))]
    finally:
        ctx.close()
    assert errors == [], errors
    names = [name for name, _diff in results]
    expected = {
        "ai-analysis": ["Phases that mattered", *_QR, "Decision branches"],
        "graph": ["Objectives", "Decision branches"],
    }[tab]
    assert names == expected, names
    assert all(diff == [] for _name, diff in results), results
