"""Pin ONE main landmark per dashboard view and in the overlay shell.

tests/snapshot_panels/test_one_main_landmark_s144u785b.py
S144-U-785 slices (b) + (c) (s144 uiux), filed by cycle 731; slice (a)
(cycle 733) re-keyed every stylesheet rule from the `main` type selector to
the `.coaching-grid` class, so the tag could move with no style change.

Measured on the parent (headless Chromium, CDP Accessibility, 1920x920,
/?ui_mock=1):
  - the only <main> was the top-level "Coaching panels" grid, and
    header.css hides it (display:none) in all 12 VIEW_IDS, so no view
    exposed a main landmark at all: "skip to main" / landmark navigation
    had no stop on the content the operator is looking at;
  - every view section sits in div#view-content, outside any main.

Ruling pinned here:
  - #view-content is the document's one <main> (a child of <body>), opened
    above the Home overlay, so it holds the Home overlay, the coach
    decisions, the coaching grid and every view section: the visible view
    is inside the main landmark in every VIEW_ID;
  - the coaching grid is a <div class="coaching-grid" role="region"
    aria-label="Coaching panels">: it keeps its name (a generic div may not
    carry one) and, where it renders (the overlay shell), a named region;
  - no layout change: #view-content still computes display:contents and
    the grid keeps display:none in every view (its own computed-style pins
    live in test_coaching_grid_class_key_s144u785.py).
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
INDEX = ROOT / "web" / "index.html"


def _view_ids():
    text = (ROOT / "web" / "js" / "lib" / "state.js").read_text(
        encoding="utf-8")
    m = re.search(r"export const VIEW_IDS = \[(.*?)\];", text, re.S)
    assert m, "VIEW_IDS not found in web/js/lib/state.js"
    return re.findall(r'"([a-z0-9-]+)"', m.group(1))


_VIEW_IDS = _view_ids()


def _markup():
    return re.sub(r"<!--.*?-->", " ", INDEX.read_text(encoding="utf-8"),
                  flags=re.S)


def _main_landmarks(ctx, page):
    """(role, name) of every unignored main node in the full AX tree."""
    cdp = ctx.new_cdp_session(page)
    nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    cdp.detach()
    out = []
    for n in nodes:
        if n.get("ignored"):
            continue
        if (n.get("role") or {}).get("value") == "main":
            out.append(((n.get("name") or {}).get("value") or "").strip())
    return out


_DOM = """() => {
  const ms = Array.from(document.querySelectorAll('main'));
  const vc = document.getElementById('view-content');
  const g = document.querySelector('.coaching-grid');
  const shown = Array.from(
    document.querySelectorAll('#home-overlay, .view-section'))
    .filter((s) => s.getClientRects().length).map((s) => s.id);
  return {
    mains: ms.map((m) => [m.id, m.parentElement && m.parentElement.tagName]),
    vcDisplay: vc && getComputedStyle(vc).display,
    grid: g && [g.tagName, g.getAttribute('role'),
                g.getAttribute('aria-label'), getComputedStyle(g).display],
    shown,
    shownInMain: shown.every((id) =>
      !!document.getElementById(id).closest('main#view-content')),
    gridInMain: !!(g && g.closest('main#view-content')),
  };
}"""


def test_index_carries_one_main_and_it_is_view_content():
    html = _markup()
    tags = re.findall(r"<main\b[^>]*>", html)
    assert len(tags) == 1, tags
    assert 'id="view-content"' in tags[0], tags[0]
    assert html.count("</main>") == 1


def test_index_grid_is_a_named_region_div():
    html = _markup()
    tags = re.findall(r'<(\w+)\b[^>]*\bclass="coaching-grid"[^>]*>', html)
    assert tags == ["div"], tags
    tag = re.search(r'<div\b[^>]*\bclass="coaching-grid"[^>]*>', html)[0]
    assert 'role="region"' in tag, tag
    assert 'aria-label="Coaching panels"' in tag, tag


@pytest.fixture(scope="module")
def per_view(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    out = {}
    try:
        page.goto(mock_server.url + "/?ui_mock=1#home",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'",
                               timeout=10_000)
        for v in _VIEW_IDS:
            page.evaluate("(v) => { document.body.dataset.view = v; }", v)
            page.wait_for_timeout(60)
            dom = page.evaluate(_DOM)
            dom["ax"] = _main_landmarks(ctx, page)
            out[v] = dom
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


def test_view_list_anchor():
    assert len(_VIEW_IDS) >= 12, _VIEW_IDS
    assert "home" in _VIEW_IDS and "replay" in _VIEW_IDS


@pytest.mark.parametrize("view", _VIEW_IDS)
def test_every_view_exposes_exactly_one_main_landmark(view, per_view):
    got = per_view[view]
    assert got["mains"] == [["view-content", "BODY"]], (view, got)
    assert len(got["ax"]) == 1, (view, got)


@pytest.mark.parametrize("view", _VIEW_IDS)
def test_every_view_keeps_the_layout(view, per_view):
    got = per_view[view]
    assert got["vcDisplay"] == "contents", (view, got)
    assert got["grid"] == ["DIV", "region", "Coaching panels", "none"], (
        view, got)
    # The visible view, where there is one, sits in the main.
    assert got["shownInMain"], (view, got)
    assert got["gridInMain"], (view, got)


def test_home_shows_its_section_inside_the_main(per_view):
    # Anchor: the inside-the-main check above ran on a real visible section,
    # not on an empty list.
    assert per_view["home"]["shown"] == ["home-overlay"], per_view["home"]
    assert per_view["lobby"]["shown"] == ["view-lobby"], per_view["lobby"]


@pytest.fixture(scope="module")
def overlay(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.body.dataset.shell === 'overlay'", timeout=10_000)
        page.wait_for_timeout(300)
        dom = page.evaluate(_DOM)
        dom["ax"] = _main_landmarks(ctx, page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return dom


def test_overlay_shell_exposes_exactly_one_main_landmark(overlay):
    assert overlay["mains"] == [["view-content", "BODY"]], overlay
    assert len(overlay["ax"]) == 1, overlay
    # The grid still renders in the overlay shell (it holds the #right-now
    # widget mounts), now as a block div, exactly as the <main> computed.
    assert overlay["grid"] == ["DIV", "region", "Coaching panels",
                               "block"], overlay
    assert overlay["shown"] == ["view-active-match"], overlay
    assert overlay["shownInMain"], overlay
