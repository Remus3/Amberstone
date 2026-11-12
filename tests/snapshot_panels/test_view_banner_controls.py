"""
tests/snapshot_panels/test_view_banner_controls.py
S144-U-349 (s144 uiux): the view-switch banner's two buttons are named,
reachable-size keyboard controls with the house focus ring.

THE BANNER. web/index.html #view-banner is the auto-promotion banner
web/js/main.js `_viewBannerShow` raises while a manual view is pinned and
an urgent game phase wants the page ("Game in progress - switch to Active
Match?"). It holds two buttons: #view-banner-accept ("Switch") and
#view-banner-dismiss (a multiplication-sign glyph; its click records the
target in `_VIEW.bannerDismissed` and hides the banner, so the page STAYS
on the pinned view).

THE DEFECTS. MEASURED in headless Chromium under /?ui_mock=1, six themes,
1920x920, before the fix (web/css/panels/header.css):
  - the dismiss button's accessible name was the bare word "dismiss",
    which does not say what it dismisses or what happens next;
  - neither button had a :focus-visible rule: a keyboard-focused one drew
    the UA `auto` 1px rgb(16,16,16) ring, effectively none on the dark
    banner (the RM-1210 defect class);
  - the dismiss button was 19x22 and the accept button 82x26, both under
    the 42px --hit-min floor (web/css/tokens.css);
  - the dismiss glyph was a raw U+00D7 byte in web/index.html.

THE FIX. The dismiss button is named "Dismiss, stay on this view" and its
glyph is the `&times;` entity (the same rendered character; the #task-modal
close precedent, S144-U-120). Both buttons are at least --hit-min tall and
the dismiss button at least --hit-min wide; the banner's vertical padding
drops 8px -> 4px so the banner grows only from 43px to 52px. Both draw the
house ring on :focus-visible: 2px solid --accent, offset 1px (3px reach,
inside the banner's 4px padding and its 12px button gap).

WHAT IS MEASURED (computed values and the accessibility tree, never a
grep), every theme, at the 1920x920 baseline and the 923x1280 companion
window. The banner is raised by unhiding it the way `_viewBannerShow` does
(text, accept target, drop `.hidden`); its dismiss click then runs the real
main.js handler:
  - the accessibility tree has exactly one button named "Dismiss, stay on
    this view" and one named "Switch"; the dismiss glyph still renders the
    multiplication sign;
  - both buttons are >= the resolved --hit-min tall, the dismiss button
    >= it wide, and the banner stays inside the viewport and <= 56px tall;
  - keyboard-focused, each matches :focus-visible and computes a solid
    outline >= 2px in the resolved --accent, >= 3:1 (WCAG 1.4.11) against
    the banner background composited over the header it floats on, its
    reach inside the banner's border box and short of the other button;
  - mouse-hovered and unfocused, the dismiss button draws no outline;
  - a click on dismiss hides the banner (the handler is unchanged).
"""

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_VIEWPORTS = [(1920, 920), (923, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VIEWPORTS]
DISMISS_NAME = "Dismiss, stay on this view"

# Raise the banner the way main.js _viewBannerShow does.
_RAISE = """() => {
  document.getElementById('view-banner-text').textContent =
    'Game in progress - switch to Active Match?';
  document.getElementById('view-banner-accept').dataset.target = 'current-match';
  document.getElementById('view-banner').classList.remove('hidden');
  return true;
}"""

_MEASURE = r"""() => {
  const cv = document.createElement('canvas');
  cv.width = 1; cv.height = 1;
  const c2 = cv.getContext('2d', { willReadFrequently: true });
  // Resolve any CSS colour syntax (oklch included) to sRGB + alpha.
  const rgba = (col) => {
    c2.clearRect(0, 0, 1, 1);
    c2.fillStyle = '#000';
    c2.fillStyle = col;
    c2.fillRect(0, 0, 1, 1);
    const d = c2.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const lum = (p) => {
    const ch = p.slice(0, 3).map((v) => {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const ratio = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const banner = document.getElementById('view-banner');
  // The banner's background is translucent: composite it over each
  // ancestor layer down to the first opaque one (the header it floats on).
  const layers = [];
  for (let a = banner; a; a = a.parentElement) {
    const c = rgba(getComputedStyle(a).backgroundColor);
    if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; }
  }
  let base = [0, 0, 0];
  for (let i = layers.length - 1; i >= 0; i--) {
    const c = layers[i];
    base = [0, 1, 2].map((k) => c[k] * c[3] + base[k] * (1 - c[3]));
  }
  const root = getComputedStyle(document.documentElement);
  const accent = rgba(root.getPropertyValue('--accent').trim());
  const probe = document.createElement('div');
  probe.style.height = 'var(--hit-min)';
  document.body.appendChild(probe);
  const hitMin = probe.getBoundingClientRect().height;
  probe.remove();
  const bcs = getComputedStyle(banner);
  const br = banner.getBoundingClientRect();
  const border = parseFloat(bcs.borderTopWidth);
  const ids = ['view-banner-accept', 'view-banner-dismiss'];
  const rects = Object.fromEntries(ids.map((id) =>
    [id, document.getElementById(id).getBoundingClientRect()]));
  const out = {hitMin, banner: {left: br.left, right: br.right, top: br.top,
    bottom: br.bottom, h: br.height}, vw: innerWidth, buttons: {}};
  for (const id of ids) {
    const el = document.getElementById(id);
    if (document.activeElement && document.activeElement.blur) {
      document.activeElement.blur();
    }
    el.focus();
    const cs = getComputedStyle(el);
    const r = el.getBoundingClientRect();
    const reach = parseFloat(cs.outlineOffset) + parseFloat(cs.outlineWidth);
    const other = rects[ids.find((o) => o !== id)];
    const gap = Math.max(other.left - r.right, r.left - other.right);
    const ring = rgba(cs.outlineColor);
    out.buttons[id] = {
      w: r.width, h: r.height,
      focused: document.activeElement === el,
      fv: el.matches(':focus-visible'),
      style: cs.outlineStyle,
      width: parseFloat(cs.outlineWidth),
      reach,
      ring: ring.slice(0, 3).join(','),
      accent: accent.slice(0, 3).join(','),
      contrast: Math.round(ratio(ring, base) * 100) / 100,
      inside: r.top - reach >= br.top + border - 0.5
        && r.bottom + reach <= br.bottom - border + 0.5
        && r.left - reach >= br.left + border - 0.5
        && r.right + reach <= br.right - border + 0.5,
      clearOfOther: gap > reach,
    };
  }
  return out;
}"""

_HOVER = """() => {
  const e = document.getElementById('view-banner-dismiss');
  const cs = getComputedStyle(e);
  return {hov: e.matches(':hover'), focused: document.activeElement === e,
          style: cs.outlineStyle};
}"""


@pytest.mark.parametrize("vp", _VIEWPORTS, ids=_IDS)
@pytest.mark.parametrize("theme", _THEMES)
def test_view_banner_buttons_are_named_sized_and_ringed(theme, vp, mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True, viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#home",
            wait_until="domcontentloaded",
            timeout=15_000,
        )
        page.wait_for_function(
            "() => !!document.getElementById('view-banner-dismiss') && !!document.body.dataset.uiMock",
            timeout=12_000,
        )
        assert page.evaluate("document.documentElement.dataset.theme || 'hextech'") == theme, (
            f"booted on the wrong theme, not {theme}"
        )
        page.add_style_tag(
            content="*, *::before, *::after { transition: none !important; animation: none !important; }"
        )
        page.evaluate("document.fonts.ready.then(() => true)")
        page.evaluate("document.body.classList.remove('cursor-hidden')")
        page.evaluate(_RAISE)
        page.wait_for_selector("#view-banner-dismiss", state="visible", timeout=5_000)
        n_dismiss = page.get_by_role("button", name=DISMISS_NAME, exact=True).count()
        n_switch = page.get_by_role("button", name="Switch", exact=True).count()
        glyph = page.evaluate("document.getElementById('view-banner-dismiss').textContent")
        # Hover first, nothing focused: the pointer path.
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.hover("#view-banner-dismiss")
        hover = page.evaluate(_HOVER)
        # Then keyboard modality, pointer parked off the banner.
        page.mouse.move(2, vp[1] - 2)
        page.keyboard.press("Shift")
        m = page.evaluate(_MEASURE)
        # The dismiss handler is unchanged: a click hides the banner.
        page.click("#view-banner-dismiss")
        hidden = page.evaluate("document.getElementById('view-banner').classList.contains('hidden')")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]

    assert n_dismiss == 1, f"no single button named {DISMISS_NAME!r}: {n_dismiss}"
    assert n_switch == 1, f"no single button named 'Switch': {n_switch}"
    assert glyph == "\u00d7", f"the dismiss glyph changed: {glyph!r}"

    hit = m["hitMin"]
    assert hit >= 42, f"premise: --hit-min resolved to {hit}"
    acc, dis = m["buttons"]["view-banner-accept"], m["buttons"]["view-banner-dismiss"]
    assert acc["h"] >= hit - 0.5, f"Switch is {acc['h']}px tall, under --hit-min {hit}"
    assert dis["h"] >= hit - 0.5 and dis["w"] >= hit - 0.5, f"dismiss is {dis['w']}x{dis['h']}, under --hit-min {hit}"
    b = m["banner"]
    assert b["left"] >= 0 and b["right"] <= m["vw"], f"banner leaves the viewport: {b}"
    assert b["h"] <= 56, f"banner grew to {b['h']}px"

    for key, r in m["buttons"].items():
        assert r["focused"] and r["fv"], f"{key} not keyboard-focused: {r}"
        assert r["style"] == "solid" and r["width"] >= 2, f"{key} draws no house ring: {r}"
        assert r["ring"] == r["accent"], f"{key} ring {r['ring']} is not --accent {r['accent']}"
        assert r["contrast"] >= 3, f"{key} ring {r['contrast']}:1 on the banner, under 3:1"
        assert r["inside"], f"{key} ring reaches past the banner border: {r} {m}"
        assert r["clearOfOther"], f"{key} ring reaches the other button: {r}"

    assert hover["hov"] and not hover["focused"], f"premise: hovered, unfocused: {hover}"
    assert hover["style"] == "none", f"hovered dismiss draws an outline: {hover}"
    assert hidden, "a dismiss click no longer hides the banner"
