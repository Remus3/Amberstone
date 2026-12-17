"""
tests/snapshot_panels/test_home_view_heading_s144u761.py
S144-U-761 (s144 uiux): Home names itself with a heading, as every other
view does.

THE DEFECT. Every view section in web/index.html opens with an <h2> title
(Pre-Game Lobby, Champ Select, ACTIVE MATCH, POST GAME REVIEW, SESSION,
HISTORY, USER BUILDS, BUILD INSIGHTS, SETTINGS, REPLAY). Home is not a view
section: it is #home-overlay, and it carried no heading at all. MEASURED
headless under /?ui_mock=1&mode=sr#home at 1920x920 before the fix: the
CDP accessibility tree exposed ZERO heading nodes on Home, so a screen
reader's heading list (the H key, the rotor) was empty on the landing view,
while every other view listed its title (WCAG 1.3.1, 2.4.6).

THE FIX. #home-overlay's first child is <h2 id="home-title">Home</h2>,
visually hidden (web/css/panels/home.css .home-sr-title: absolute, 1 px,
clipped), so the painted Home is unchanged: Home's design has no title bar,
and an absolute 1 px node takes no flex slot and no flex gap.

WHAT IS MEASURED (headless Chromium, the CDP accessibility tree and
computed geometry, never a grep):
  - on Home the first exposed heading is level 2 named "Home";
  - the heading paints nothing and moves nothing, at 1920x920 and at the
    923x1280 companion width: it is a clipped 1x1 box, and removing it
    leaves every other child of the panel, and the panel's scroll height,
    exactly where they were;
  - off Home (display:none, aria-hidden) the Home heading is not exposed,
    and that view's own title is;
  - every view in web/js/lib/state.js VIEW_IDS exposes a level-2 heading.
"""
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent

_STATE_JS = (ROOT / "web" / "js" / "lib" / "state.js").read_text(
    encoding="utf-8")
_VIEW_BLOCK = re.search(
    r"export const VIEW_IDS = \[(.*?)\];", _STATE_JS, re.S)
assert _VIEW_BLOCK, "VIEW_IDS not found in web/js/lib/state.js"
VIEW_IDS = re.findall(r'"([a-z-]+)"', _VIEW_BLOCK.group(1))
# Anchor: an empty or truncated parse would make the per-view test vacuous.
assert "home" in VIEW_IDS and len(VIEW_IDS) >= 12, VIEW_IDS


def _open(pw_browser, mock_server, view, viewport=(1920, 920)):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(
        mock_server.url + f"/?ui_mock=1&mode=sr#{view}",
        wait_until="domcontentloaded",
        timeout=15_000,
    )
    page.wait_for_function(
        f"document.body.dataset.view === '{view}'", timeout=10_000
    )
    return ctx, page, errors


def _close(ctx, page, errors):
    page.close()
    ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"


def _ax_headings(page):
    """Every heading the accessibility tree exposes (not ignored), in
    document order, as (level, name)."""
    cdp = page.context.new_cdp_session(page)
    try:
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
    finally:
        cdp.detach()
    out = []
    for n in nodes:
        if n.get("ignored"):
            continue
        if (n.get("role") or {}).get("value") != "heading":
            continue
        level = None
        for p in n.get("properties", []):
            if p.get("name") == "level":
                level = (p.get("value") or {}).get("value")
        name = ((n.get("name") or {}).get("value") or "").strip()
        out.append((level, name))
    return out


def test_home_names_itself_with_a_level_two_heading(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "home")
    try:
        page.wait_for_function(
            "getComputedStyle(document.getElementById('home-overlay'))"
            ".display !== 'none' && document.getElementById('home-overlay')"
            ".getAttribute('aria-hidden') === 'false'",
            timeout=10_000,
        )
        heads = _ax_headings(page)
        assert heads, "Home exposes no heading at all"
        assert heads[0] == (2, "Home"), heads
        assert heads.count((2, "Home")) == 1, heads
        # It is the panel's own heading, its first child.
        first = page.evaluate(
            "() => { const f = document.getElementById('home-overlay')"
            ".firstElementChild; return [f.tagName, f.id, f.textContent]; }"
        )
        assert first == ["H2", "home-title", "Home"], first
    finally:
        _close(ctx, page, errors)


_GEOM_JS = """() => {
  const o = document.getElementById('home-overlay');
  const kids = () => [...o.children].filter(k => k.id !== 'home-title')
    .map(k => { const r = k.getBoundingClientRect();
      return [k.id || k.className, r.x, r.y, r.width, r.height]; });
  const h = document.getElementById('home-title');
  const r = h.getBoundingClientRect();
  const cs = getComputedStyle(h);
  const before = {kids: kids(), sh: o.scrollHeight, ow: o.offsetWidth};
  const box = {w: r.width, h: r.height, position: cs.position,
               clipPath: cs.clipPath, overflow: cs.overflow};
  h.remove();
  void o.offsetHeight;
  const after = {kids: kids(), sh: o.scrollHeight, ow: o.offsetWidth};
  o.insertBefore(h, o.firstChild);
  return {before, after, box};
}"""


# The design baseline (1920x1080 with Chrome chrome) and the companion width.
@pytest.mark.parametrize("viewport", [(1920, 920), (923, 1280)])
def test_home_heading_paints_nothing_and_moves_nothing(
        viewport, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "home", viewport)
    try:
        page.wait_for_function(
            "document.querySelectorAll('#home-overlay > *').length > 3",
            timeout=10_000,
        )
        page.evaluate("document.fonts.ready")
        g = page.evaluate(_GEOM_JS)
        box = g["box"]
        assert box["w"] <= 1 and box["h"] <= 1, box
        assert box["position"] == "absolute", box
        assert box["clipPath"] != "none", box
        assert box["overflow"] == "hidden", box
        # Anchor: the comparison covers real, laid-out children.
        laid = [k for k in g["before"]["kids"] if k[3] > 0 and k[4] > 0]
        assert len(laid) >= 2, g["before"]
        assert g["before"] == g["after"], g
    finally:
        _close(ctx, page, errors)


def test_home_heading_is_not_exposed_off_home(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "history")
    try:
        page.wait_for_function(
            "getComputedStyle(document.getElementById('home-overlay'))"
            ".display === 'none'",
            timeout=10_000,
        )
        heads = _ax_headings(page)
        assert (2, "Home") not in heads, heads
        assert (2, "HISTORY") in heads, heads
    finally:
        _close(ctx, page, errors)


@pytest.mark.parametrize("view", VIEW_IDS)
def test_every_view_exposes_a_level_two_heading(view, mock_server,
                                                 pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, view)
    try:
        page.wait_for_timeout(300)
        heads = _ax_headings(page)
        assert any(lv == 2 and name for lv, name in heads), (view, heads)
    finally:
        _close(ctx, page, errors)
