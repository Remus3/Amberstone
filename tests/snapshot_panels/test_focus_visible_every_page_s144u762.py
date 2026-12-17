"""
tests/snapshot_panels/test_focus_visible_every_page_s144u762.py
Every control a keyboard user can Tab to draws a focus ring a person can see,
on every ui_mock page and in every theme (s144 lane uiux, S144-U-762).

Why a cross-page pin: every missing or broken focus ring this program fixed
was found one control at a time - the Build Insights tabs and sort headers
and the Replay timeline rows and filters (RM-1017, a box-shadow token fed to
`outline:`), the Home history nav and its accent-2 ring, the DS knob inputs,
the champ select lock button - each with its own surface pin. Nothing caught
the NEXT one. S144-U-733 proves every pointer control is reachable from the
keyboard; this file proves that, once reached, the control says so.

Contract, ui_mock, headless Chromium at the 1920x920 baseline, over the
header chrome plus the active view root (#home-overlay for Home, else
#view-<view>). Every displayed, enabled control in the Tab order (a native
control, a link with an href, a summary, or tabindex >= 0), focused with
keyboard modality:
  1. matches :focus-visible;
  2. draws a RING: an outline (style not none, width > 0) or a box-shadow it
     did not have unfocused;
  3. that ring reaches 3:1 against the surface it is drawn on (WCAG 2.2 SC
     1.4.11, non-text contrast): an outer ring against the parent's
     background, an inset ring (box-shadow inset, or a negative
     outline-offset) against the control's own; background colours are
     composited up the ancestor chain until opaque; for a box-shadow the
     best new shadow colour counts.
Transitions and animations are off for the read, so a ring is measured at
its settled value. Colours (oklch included) resolve through a canvas, never
by parsing a grep.

Where: all 28 S144-U-733 pages in the default theme (arcane); the five other
themes (hextech, terminal, ember, bloodmoon, moonlit) on the three pages
carrying each theme's lowest ring margin when measured - Replay (the
replay-match-row), champ select SR (the active build path row) and Home.

Named limits: a ring drawn only on a descendant or an ancestor is not
credited; a background IMAGE under the ring is not sampled (the colour
layers are); whether an outer ring is clipped by an overflow ancestor is
RM-1017's pin, not this one.

Non-vacuity: every page focuses at least one control and the three theme
pages at least three; three positive controls prove the reader fails - an
injected button with `outline: none` and no replacement, the RM-1017 defect
replayed (the --focus-ring box-shadow value fed to `outline:`), and a ring
in the surface's own colour - while the same button with the theme's
--focus-ring box-shadow passes.

Measured on this branch with this reader (s144 cycle 709): 0 controls
without a ring, 0 rings under 3:1, in every theme on all 28 pages. Lowest
ring margins: arcane 4.44:1 (Replay match row), hextech 4.53, terminal 5.35,
ember 5.04, bloodmoon 3.98 (champ select active build path row), moonlit
4.48.
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pointer_controls_keyboard_reach_s144u733 import (
    PAGES as _U733_PAGES,
)

PAGES = [(name, query) for name, query, _ in _U733_PAGES]
OTHER_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit"]
THEME_PAGES = [
    ("replay", "/?ui_mock=1#replay"),
    ("champ-select-sr", "/?ui_mock=1&mode=sr#champ-select"),
    ("home", "/?ui_mock=1#home"),
]
THEME_CASES = [(t, n, q) for t in OTHER_THEMES for n, q in THEME_PAGES]
MIN_RATIO = 3.0

_NO_MOTION = ("*,*::before,*::after{transition:none!important;"
              "animation:none!important}")

# Returns {view, theme, roots, viewRoot, measured, unseen, ringless, faint}.
_MEASURE = """([only, minRatio]) => {
  const FOC = 'a[href],button,input,select,textarea,summary,'
    + '[tabindex]:not([tabindex="-1"])';
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  const rgba = (c) => { cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000';
    cx.fillStyle = c; cx.fillRect(0, 0, 1, 1);
    const d = cx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255]; };
  const over = (t, b) => [0, 1, 2].map((i) => t[i] * t[3] + b[i] * (1 - t[3]))
    .concat([1]);
  const surface = (start) => { const layers = [];
    for (let n = start; n; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0) { layers.push(c); if (c[3] >= 1) break; } }
    let base = [0, 0, 0, 1];
    for (let i = layers.length - 1; i >= 0; i -= 1) base = over(layers[i], base);
    return base; };
  const lum = (c) => { const f = (v) => { v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  // Split a computed box-shadow list on the commas between shadows.
  const shadows = (s) => { if (!s || s === 'none') return [];
    const out = []; let depth = 0, cur = '';
    for (const ch of s) { if (ch === '(') depth += 1;
      if (ch === ')') depth -= 1;
      if (ch === ',' && depth === 0) { out.push(cur.trim()); cur = ''; }
      else cur += ch; }
    if (cur.trim()) out.push(cur.trim()); return out; };
  const colorOf = (sh) => { const m = sh.match(
      /(rgba?\\([^)]*\\)|oklch\\([^)]*\\)|oklab\\([^)]*\\)|color\\([^)]*\\))/);
    return m ? m[1] : null; };
  const shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  const v = document.body.dataset.view;
  const viewRoot = v === 'home' ? document.getElementById('home-overlay')
    : document.getElementById('view-' + v);
  const roots = [document.querySelector('body > header'), viewRoot]
    .filter(Boolean);
  let measured = 0;
  const unseen = [], ringless = [], faint = [];
  const seen = new Set();
  for (const root of roots) {
    for (const e of root.querySelectorAll(only || FOC)) {
      if (seen.has(e)) continue; seen.add(e);
      if (!shown(e) || e.disabled || e.tabIndex < 0) continue;
      // Not [hidden]: an active view section keeps its hidden attribute
      // and is shown by CSS, so shown() is the display test.
      if (e.closest('[inert]')) continue;
      if (document.activeElement && document.activeElement !== document.body)
        document.activeElement.blur();
      const before = new Set(shadows(getComputedStyle(e).boxShadow));
      e.focus({preventScroll: true});
      if (document.activeElement !== e) continue;
      measured += 1;
      const tag = {tag: e.tagName, id: e.id,
        cls: String(e.className).slice(0, 60),
        text: (e.getAttribute('aria-label') || e.textContent || '')
          .replace(/\\s+/g, ' ').trim().slice(0, 40)};
      if (!e.matches(':focus-visible')) { unseen.push(tag); e.blur(); continue; }
      const cs = getComputedStyle(e);
      const rings = [];
      if (cs.outlineStyle !== 'none' && parseFloat(cs.outlineWidth) > 0)
        rings.push({c: cs.outlineColor, inset: parseFloat(cs.outlineOffset)
          <= -parseFloat(cs.outlineWidth)});
      for (const sh of shadows(cs.boxShadow)) {
        if (before.has(sh)) continue;
        const c = colorOf(sh);
        if (c) rings.push({c, inset: /\\binset\\b/.test(sh)});
      }
      if (rings.length === 0) { ringless.push(tag); e.blur(); continue; }
      let best = 0;
      for (const r of rings) {
        const bg = surface(r.inset ? e : e.parentElement);
        best = Math.max(best, ratio(over(rgba(r.c), bg), bg)); }
      if (best < minRatio)
        faint.push(Object.assign({ratio: Math.round(best * 100) / 100}, tag));
      e.blur();
    }
  }
  return {view: v, theme: document.documentElement.dataset.theme || 'hextech',
          roots: roots.length, viewRoot: !!viewRoot, measured, unseen,
          ringless, faint};
}"""


def _open(pw_browser, mock_server, query):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    # Deterministic: no live minimap crop and no vision answer.
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/vision-state*", lambda r: r.fulfill(
        status=503, content_type="application/json", body="{}"))
    page.goto(mock_server.url + query, wait_until="domcontentloaded",
              timeout=15_000)
    want = query.rsplit("#", 1)[1]
    page.wait_for_function(f"() => document.body.dataset.view === '{want}'",
                           timeout=10_000)
    # Let the ui_mock fetches land and the panels fill.
    page.wait_for_timeout(1200)
    page.add_style_tag(content=_NO_MOTION)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")
    return ctx, page


def _measure(page, only=None):
    # Keyboard modality: a key press before the programmatic focus() calls,
    # so Chromium matches :focus-visible as it does after a Tab.
    page.keyboard.press("Shift")
    return page.evaluate(_MEASURE, [only, MIN_RATIO])


def _check(name, m, floor):
    assert m["viewRoot"] and m["roots"] == 2, (name, m)
    assert m["measured"] >= floor, (name, "reader focused too few controls", m)
    assert m["unseen"] == [], (
        f"{name}: focused controls that do not match :focus-visible: "
        f"{m['unseen'][:6]}")
    assert m["ringless"] == [], (
        f"{name}: Tab stops that draw no focus ring: {m['ringless'][:8]}")
    assert m["faint"] == [], (
        f"{name} ({m['theme']}): focus rings under {MIN_RATIO}:1 against "
        f"their surface: {m['faint'][:8]}")


@pytest.mark.parametrize(("name", "query"), PAGES, ids=[p[0] for p in PAGES])
def test_every_tab_stop_draws_a_visible_ring(
        name, query, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, query)
    try:
        m = _measure(page)
    finally:
        page.close()
        ctx.close()
    assert m["theme"] == "arcane", m["theme"]
    _check(name, m, 1)


@pytest.mark.parametrize(("theme", "name", "query"), THEME_CASES,
                         ids=[f"{t}-{n}" for t, n, _ in THEME_CASES])
def test_every_theme_keeps_the_ring_visible(
        theme, name, query, mock_server, pw_browser):
    themed = query.replace("/?", f"/?theme={theme}&", 1)
    ctx, page = _open(pw_browser, mock_server, themed)
    try:
        m = _measure(page)
    finally:
        page.close()
        ctx.close()
    assert m["theme"] == theme, (theme, m["theme"])
    _check(f"{theme}/{name}", m, 3)


# The probe sits on an opaque surface of its own, so the faint case is exact.
_PROBE = (
    "(css) => { const s = document.createElement('style');"
    " s.textContent = css; document.head.appendChild(s);"
    " const w = document.createElement('div');"
    " w.style.background = 'rgb(20, 20, 20)';"
    " const b = document.createElement('button'); b.id = 'u762-probe';"
    " b.textContent = 'probe'; w.appendChild(b);"
    " document.getElementById('view-settings').appendChild(w); }")


@pytest.mark.parametrize(("css", "bucket"), [
    ("#u762-probe:focus-visible{outline:none}", "ringless"),
    ("#u762-probe:focus-visible{outline:var(--focus-ring)}", "ringless"),
    # A ring in the colour of the surface it sits on: 1:1.
    ("#u762-probe:focus-visible{outline:none;"
     "box-shadow:0 0 0 2px rgb(20, 20, 20)}", "faint"),
    ("#u762-probe:focus-visible{outline:none;box-shadow:var(--focus-ring)}",
     None),
], ids=["outline-none", "rm1017-token-as-outline", "surface-coloured-ring",
        "theme-focus-ring"])
def test_reader_flags_a_missing_or_faint_ring(
        css, bucket, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "/?ui_mock=1#settings")
    try:
        page.evaluate(_PROBE, css)
        m = _measure(page, "#u762-probe")
    finally:
        page.close()
        ctx.close()
    assert m["measured"] == 1, m
    assert m["unseen"] == [], m
    for key in ("ringless", "faint"):
        ids = [x["id"] for x in m[key]]
        assert ids == (["u762-probe"] if key == bucket else []), (key, m)
