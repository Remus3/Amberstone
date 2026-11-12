"""
tests/snapshot_panels/test_view_banner_clears_header.py
S144-U-356 (s144 uiux): the raised view-switch banner covers no header
control; it hangs below the header bar.

THE BANNER. web/index.html #view-banner is the auto-promotion banner
web/js/main.js `_viewBannerShow` raises while a manual view is pinned and an
urgent game phase wants the page ("Game in progress - switch to Active
Match?"). It is a child of .header-row-1.

THE DEFECT (S144-U-355 FUTURE). web/css/panels/header.css placed the banner
position: fixed at top: 12px, left: 50%, so its 52px box sat ON the header
row, centred. MEASURED on the prior tree (headless Chromium, ?ui_mock=1
&mode=sr, the longest sentence): at the 923x1280 companion window it covered
#view-trigger (x 16-481) and the heartbeat pill on Home, and the trigger,
zone, game-time, CS, vision and heartbeat pills on Active Match; at 1280x800
it covered the trigger; even at the 1920x920 baseline it covered the
game-time, CS and vision pills on Active Match - the in-game numbers, on the
surface raised DURING a game.

THE FIX. The banner is position: absolute in .header-row-1 (already the
positioned anchor of that row) at top: calc(100% + 8px), so it hangs 8px
under that row - 3px under the header's bottom edge, past its 5px padding -
whatever the row's wrapped height (header 53px at 1920, 106px at 923 on
Active Match), still centred on the row.

WHAT IS MEASURED (geometry and hit tests, never a grep), at 1920x920,
1280x800, 923x1280 and 700x900, on Home and Active Match: the banner
intersects no rendered header-row-1 child; its top is at or below the
header's bottom; it stays inside the viewport; the Switch and dismiss
buttons and #view-trigger are each the topmost element at their own centre
(nothing paints over them); and with the view menu open over the banner the
menu's first item is still topmost at its centre (the menu, opened on
purpose, stays above the banner).
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VIEWPORTS = [(1920, 920), (1280, 800), (923, 1280), (700, 900)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
_VIEWS = ["home", "active-match"]

# The longest sentence _viewResolveAndApply writes (VIEW_LABELS names).
_TEXT = "Game in progress - switch to Post Game Review?"

_MEASURE = r"""(text) => {
  document.getElementById('view-banner-text').textContent = text;
  document.getElementById('view-banner-accept').dataset.target = 'last-match';
  const banner = document.getElementById('view-banner');
  banner.classList.remove('hidden');
  const rect = (el) => {
    const r = el.getBoundingClientRect();
    return {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height};
  };
  const topmostAtCentre = (el) => {
    const r = el.getBoundingClientRect();
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    return !!hit && (hit === el || el.contains(hit));
  };
  const br = rect(banner);
  const covered = [];
  const controls = [];
  for (const el of document.querySelectorAll('body > header .header-row-1 > *')) {
    if (el === banner) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = rect(el);
    if (!r.w || !r.h) continue;
    controls.push(el.id || el.className);
    const ix = Math.min(r.r, br.r) - Math.max(r.l, br.l);
    const iy = Math.min(r.b, br.b) - Math.max(r.t, br.t);
    if (ix > 0 && iy > 0) covered.push({el: el.id || el.className, rect: r});
  }
  const header = document.querySelector('body > header');
  return {
    banner: br, header: rect(header), covered, controls,
    vw: innerWidth, vh: innerHeight,
    acceptTop: topmostAtCentre(document.getElementById('view-banner-accept')),
    dismissTop: topmostAtCentre(document.getElementById('view-banner-dismiss')),
    triggerTop: topmostAtCentre(document.getElementById('view-trigger')),
  };
}"""

_MENU = r"""() => {
  const menu = document.getElementById('view-menu');
  if (!menu || menu.classList.contains('hidden')) return {open: false};
  const item = menu.querySelector('.view-menu-item');
  const r = item.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
  return {open: true, itemTop: !!hit && (hit === item || item.contains(hit))};
}"""


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
@pytest.mark.parametrize("view", _VIEWS)
def test_view_banner_covers_no_header_control(view, vp, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr#{view}",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "() => !!document.getElementById('view-banner-accept') && !!document.body.dataset.uiMock",
            timeout=12_000,
        )
        page.wait_for_function(f"() => document.body.dataset.view === '{view}'", timeout=12_000)
        page.add_style_tag(
            content="*, *::before, *::after { transition: none !important; animation: none !important; }"
        )
        page.evaluate("document.fonts.ready.then(() => true)")
        m = page.evaluate(_MEASURE, _TEXT)
        page.click("#view-trigger")
        page.wait_for_function(
            "() => !document.getElementById('view-menu').classList.contains('hidden')",
            timeout=5_000,
        )
        menu = page.evaluate(_MENU)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    assert "view-trigger" in m["controls"], f"premise: #view-trigger not rendered at {vp} on {view}: {m}"
    assert not m["covered"], f"banner covers header controls at {vp} on {view}: {m['covered']} banner={m['banner']}"
    b, h = m["banner"], m["header"]
    assert b["t"] >= h["b"] - 0.5, f"banner top {b['t']} is above the header bottom {h['b']} at {vp} on {view}"
    assert b["l"] >= 0 and b["r"] <= m["vw"], f"banner leaves the viewport at {vp} on {view}: {b}"
    assert b["b"] <= m["vh"], f"banner below the viewport at {vp} on {view}: {b}"
    assert m["acceptTop"], f"Switch is painted over at {vp} on {view}"
    assert m["dismissTop"], f"dismiss is painted over at {vp} on {view}"
    assert m["triggerTop"], f"#view-trigger is painted over at {vp} on {view}"
    assert menu["open"], f"premise: the view menu did not open at {vp} on {view}"
    assert menu["itemTop"], f"the open view menu's first item is under the banner at {vp} on {view}"


_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]

_FILL = r"""() => {
  const banner = document.getElementById('view-banner');
  banner.classList.remove('hidden');
  // Alpha of a computed colour: rgb() / rgba() and the modern functional
  // forms (oklch(L C H / A)); no alpha component means opaque.
  const alpha = (c) => {
    const m = c.match(/^[a-z]+\(([^)]*)\)$/);
    if (!m) return null;
    const body = m[1].trim();
    if (body.includes('/')) return parseFloat(body.split('/')[1]);
    const parts = body.split(/[\s,]+/).filter(Boolean);
    return parts.length > 3 ? parseFloat(parts[3]) : 1;
  };
  const cs = getComputedStyle(banner);
  const header = getComputedStyle(document.querySelector('body > header'));
  return {
    bg: cs.backgroundColor, bgAlpha: alpha(cs.backgroundColor),
    image: cs.backgroundImage, headerBg: header.backgroundColor,
  };
}"""


@pytest.mark.parametrize("theme", _THEMES)
def test_view_banner_fill_is_opaque_over_page_content(theme, mock_server, pw_browser):
    # The banner now hangs over page content, and its --gold-soft fill is an
    # 18% tint: its bottom layer must be an opaque colour, the header's own
    # fill (the surface the tint composited on when the banner sat on the
    # header row), so the composite is unchanged and nothing shows through.
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#home",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "() => !!document.getElementById('view-banner') && !!document.body.dataset.uiMock",
            timeout=12_000,
        )
        assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme, (
            f"booted on the wrong theme, not {theme}"
        )
        f = page.evaluate(_FILL)
    finally:
        page.close()
        ctx.close()
    assert f["bgAlpha"] == 1, f"banner bottom fill is not opaque on {theme}: {f}"
    assert f["bg"] == f["headerBg"], f"banner bottom fill {f['bg']} is not the header fill {f['headerBg']} on {theme}"
    assert "gradient" in f["image"], f"banner lost its --gold-soft tint layer on {theme}: {f}"
