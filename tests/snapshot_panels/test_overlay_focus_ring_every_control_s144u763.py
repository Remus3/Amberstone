"""
tests/snapshot_panels/test_overlay_focus_ring_every_control_s144u763.py
Every control a keyboard user can Tab to on the in-game overlay draws a focus
ring a person can see over the game, in every theme (s144 lane uiux,
S144-U-763).

Why: S144-U-762 pinned the ring on every ui_mock DASHBOARD page; the overlay
(?overlay=1) is the other keyboard surface (S144-U-736..739 made its launcher
menu and DS controls pane keyboard-operable) and nothing pinned that a
control, once reached, says so. Measured before the fix (s144 cycle 710,
arcane, SR with the launcher menu open): of 63 Tab stops, 13 drew no ring at
all - the overlay opacity and menu sliders' `outline: none`, the Coach /
Build / Threat set buttons, the four action buttons and the auto-passive and
fight-model number inputs, whose only cue was a 1px border tint - and 50 drew
only the browser's default ring, which computes to near-black (1.15 - 1.24:1
on the dark overlay field): every launcher menu row and slider and every
overlay settings checkbox. The dashboard twin of the knob half was RM-1141.

Contract, headless Chromium at 1920x1080, the real overlay page fed one live
envelope per game family (SR, ARAM, Arena, Mayhem from the ui_mock Active
Match fixtures, TFT from the recorded overlay feed), the launcher menu open
(the tap the rc-shell delivers). Every displayed, enabled control in the Tab
order (a native control, a link with an href, a summary, or tabindex >= 0),
focused with keyboard modality:
  1. matches :focus-visible;
  2. draws a RING: an outline (style not none, width > 0, not the UA `auto`
     ring, whose colour the page does not control) or a box-shadow it did not
     have unfocused;
  3. that ring reaches 3:1 (WCAG 2.2 SC 1.4.11) over ANY game pixel: the
     ring over the backgrounds it sits on (an outer ring on its parent's, an
     inset ring on the control's own, composited up the ancestor chain until
     opaque), with the opacity of the control and its ancestors folded in,
     over a game pixel G in {0, 64, 128, 192, 255}, against the same chain
     without the ring - the S144-U-275 method the overlay contrast pins use;
  4. an outer ring is not cut off: with the control scrolled into view as a
     Tab does, the control's box grown by the ring's reach stays inside the
     padding box of every ancestor that clips on that axis.
Transitions and animations are off for the read; colours resolve through a
canvas (oklch included), never a grep.

Where: all six themes x all five families (30 loads).

Named limits: a ring drawn only on a descendant or an ancestor is not
credited; a ring overpainted by a LATER sibling's background is not detected
(the launcher menu rows take the inset ring for that reason); the idle
recede (body[data-rc-idle], widget opacity 0.85) is not applied, because a
keyboard user is acting and the overlay is live.

Non-vacuity: each League family focuses at least 50 controls and TFT at least
10 (the launcher menu); four positive controls on an injected overlay button
prove the reader fails - no ring, the UA `auto` ring, a ring in the surface's
own colour, an outer ring an overflow: hidden parent cuts off - while the same
button with the theme's --focus-ring box-shadow passes.

Measured on this branch after the fix (s144 cycle 710): 0 controls without a
ring, 0 rings under 3:1 over any game pixel, 0 clipped, in all six themes on
all five families.
"""
import json
import pathlib

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = pathlib.Path(__file__).resolve().parents[2]
_UI_MOCK = _ROOT / "web" / "data" / "ui_mock"
_FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"

LEAGUE = {"sr": "active_match_sr", "aram": "active_match_aram",
          "arena": "active_match_arena", "mayhem": "active_match_aram_mayhem"}
FAMILIES = [*LEAGUE, "tft"]
THEMES = ["arcane", "hextech", "terminal", "ember", "bloodmoon", "moonlit"]
FLOOR = {**{f: 50 for f in LEAGUE}, "tft": 10}
MIN_RATIO = 3.0
GAME = [0, 64, 128, 192, 255]

_NO_MOTION = ("*,*::before,*::after{transition:none!important;"
              "animation:none!important}")

# Returns {theme, measured, unseen, ringless, faint, clipped}.
_MEASURE = """([only, minRatio, game]) => {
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
  // A native range / checkbox / radio (appearance not none) computes the UA
  // white field background but never paints it: measured, s144 cycle 710,
  // the corners of a launcher-menu slider render the menu's own colour.
  const painted = (n) => !(n.tagName === 'INPUT'
    && /^(range|checkbox|radio)$/.test(n.type)
    && getComputedStyle(n).appearance !== 'none');
  const layersOf = (start) => { const out = [];
    for (let n = start; n; n = n.parentElement) {
      if (!painted(n)) continue;
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0) { out.push(c); if (c[3] >= 1) break; } }
    return out; };
  const opacityOf = (start) => { let o = 1;
    for (let n = start; n; n = n.parentElement)
      o *= parseFloat(getComputedStyle(n).opacity);
    return o; };
  const lum = (c) => { const f = (v) => { v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
  const ratio = (a, b) => { const x = lum(a), y = lum(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  // Worst ring-vs-surface ratio over the game pixels.
  const worst = (ring, layers, op) => { let w = 99;
    for (const g of game) { const pix = [g, g, g, 1];
      let bg = pix;
      for (let i = layers.length - 1; i >= 0; i -= 1) bg = over(layers[i], bg);
      const fg = over(ring, bg);
      w = Math.min(w, ratio(over([fg[0], fg[1], fg[2], op], pix),
                            over([bg[0], bg[1], bg[2], op], pix))); }
    return w; };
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
  // The reach of an outer box-shadow: |offset| + blur + spread, per side.
  const reachOf = (sh) => { const rest = sh.replace(/(rgba?|oklch|oklab|color)\\([^)]*\\)/, '');
    const px = (rest.match(/-?[\\d.]+px/g) || []).map(parseFloat);
    const [x = 0, y = 0, blur = 0, spread = 0] = px;
    return Math.max(Math.abs(x), Math.abs(y)) + blur + spread; };
  const shown = (e) => { const cs = getComputedStyle(e);
    const r = e.getBoundingClientRect();
    return cs.display !== 'none' && cs.visibility !== 'hidden'
      && r.width > 0 && r.height > 0; };
  // An ancestor that clips on an axis cuts an outer ring of REACH px off.
  const cut = (e, reach) => { const r = e.getBoundingClientRect();
    for (let n = e.parentElement; n && n !== document.documentElement;
         n = n.parentElement) {
      const cs = getComputedStyle(n);
      const cx2 = cs.overflowX !== 'visible', cy2 = cs.overflowY !== 'visible';
      if (!cx2 && !cy2) continue;
      const b = n.getBoundingClientRect();
      const left = b.left + n.clientLeft, top = b.top + n.clientTop;
      const right = left + n.clientWidth, bottom = top + n.clientHeight;
      const eps = 0.5;
      if (cx2 && (r.left - reach < left - eps || r.right + reach > right + eps))
        return (n.id || n.className || n.tagName) + ' x';
      if (cy2 && (r.top - reach < top - eps || r.bottom + reach > bottom + eps))
        return (n.id || n.className || n.tagName) + ' y';
    }
    return null; };
  let measured = 0;
  const unseen = [], ringless = [], faint = [], clipped = [];
  for (const e of document.body.querySelectorAll(only || FOC)) {
    if (!shown(e) || e.disabled || e.tabIndex < 0) continue;
    if (e.closest('[inert]')) continue;
    if (document.activeElement && document.activeElement !== document.body)
      document.activeElement.blur();
    const before = new Set(shadows(getComputedStyle(e).boxShadow));
    e.focus();
    if (document.activeElement !== e) continue;
    e.scrollIntoView({block: 'nearest', inline: 'nearest'});
    measured += 1;
    const tag = {tag: e.tagName, id: e.id,
      cls: String(e.className).slice(0, 60),
      text: (e.getAttribute('aria-label') || e.textContent || '')
        .replace(/\\s+/g, ' ').trim().slice(0, 40)};
    if (!e.matches(':focus-visible')) { unseen.push(tag); e.blur(); continue; }
    const cs = getComputedStyle(e);
    const rings = [];
    if (cs.outlineStyle !== 'none' && cs.outlineStyle !== 'auto'
        && parseFloat(cs.outlineWidth) > 0) {
      const w = parseFloat(cs.outlineWidth), off = parseFloat(cs.outlineOffset);
      rings.push({c: cs.outlineColor, inset: off <= -w,
                  reach: Math.max(0, off + w)}); }
    for (const sh of shadows(cs.boxShadow)) {
      if (before.has(sh)) continue;
      const c = colorOf(sh);
      if (c) { const inset = /\\binset\\b/.test(sh);
        rings.push({c, inset, reach: inset ? 0 : reachOf(sh)}); }
    }
    if (rings.length === 0) { ringless.push(tag); e.blur(); continue; }
    let best = 0, bestRing = rings[0];
    for (const r of rings) {
      const start = r.inset ? e : e.parentElement;
      const w = worst(rgba(r.c), layersOf(start), opacityOf(e));
      if (w > best) { best = w; bestRing = r; } }
    if (best < minRatio)
      faint.push(Object.assign({ratio: Math.round(best * 100) / 100}, tag));
    if (!bestRing.inset && bestRing.reach > 0) {
      const by = cut(e, bestRing.reach);
      if (by) clipped.push(Object.assign({by}, tag)); }
    e.blur();
  }
  return {theme: document.documentElement.dataset.theme || 'hextech',
          measured, unseen, ringless, faint, clipped};
}"""


def _envelope(family):
    if family == "tft":
        return json.loads((_FIXTURES / "tft_overlay_feed.json")
                          .read_text(encoding="utf-8"))
    d = json.loads((_UI_MOCK / f"{LEAGUE[family]}.json")
                   .read_text(encoding="utf-8"))
    return {"mode_key": d["mode"], "coach": d["coach"],
            "liveclient": d["liveclient"], "lcu": {"phase": "InProgress"}}


_LIVE = {f: "() => { const s = document.getElementById('am-sub');"
            " return !!s && s.textContent.indexOf('InProgress') >= 0; }"
         for f in LEAGUE}
_LIVE["tft"] = ("() => { const h = document.getElementById('ovt-hud');"
                " return !!h && !h.hidden; }")
_TAP_LAUNCHER = """() => { const el = document.querySelector('#w-launcher');
  if (!el) return false;
  const o = {clientX: 30, clientY: 30, pointerId: 1, bubbles: true,
             cancelable: true};
  el.dispatchEvent(new PointerEvent('pointerdown', o));
  el.dispatchEvent(new PointerEvent('pointerup', o)); return true; }"""
_MENU_OPEN = ("() => !!document.querySelector("
              "'#ovx-launcher-menu.ovx-menu-open .ovx-menu-row')")


def _open(pw_browser, mock_server, family, theme):
    env = _envelope(family)
    mock_server._store["data"] = env

    def stream(route):
        route.fulfill(status=200,
                      headers={"Content-Type": "text/event-stream",
                               "Cache-Control": "no-cache"},
                      body=f"retry: 500\ndata: {json.dumps(env)}\n\n")

    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/state-stream*", stream)
    page.goto(f"{mock_server.url}/?overlay=1&theme={theme}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "() => document.body.classList.contains('ovx-ready')",
        timeout=15_000)
    page.wait_for_function(_LIVE[family], timeout=15_000)
    page.add_style_tag(content=_NO_MOTION)
    assert page.evaluate(_TAP_LAUNCHER), "the launcher must mount"
    page.wait_for_function(_MENU_OPEN, timeout=5_000)
    page.mouse.move(0, 0)
    return ctx, page, errors


def _measure(page, only=None):
    # Keyboard modality: a key press before the programmatic focus() calls,
    # so Chromium matches :focus-visible as it does after a Tab.
    page.keyboard.press("Shift")
    return page.evaluate(_MEASURE, [only, MIN_RATIO, GAME])


CASES = [(t, f) for t in THEMES for f in FAMILIES]


@pytest.mark.parametrize(("theme", "family"), CASES,
                         ids=[f"{t}-{f}" for t, f in CASES])
def test_every_overlay_tab_stop_draws_a_ring_seen_over_the_game(
        theme, family, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, family, theme)
    try:
        m = _measure(page)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    name = f"{theme}/{family}"
    assert m["theme"] == theme, (name, m["theme"])
    assert m["measured"] >= FLOOR[family], (
        name, "reader focused too few controls", m["measured"])
    assert m["unseen"] == [], (
        f"{name}: focused controls that do not match :focus-visible: "
        f"{m['unseen'][:6]}")
    assert m["ringless"] == [], (
        f"{name}: overlay Tab stops that draw no focus ring of their own: "
        f"{m['ringless'][:8]}")
    assert m["faint"] == [], (
        f"{name}: overlay focus rings under {MIN_RATIO}:1 over some game "
        f"pixel: {m['faint'][:8]}")
    assert m["clipped"] == [], (
        f"{name}: overlay focus rings cut off by a clipping ancestor: "
        f"{m['clipped'][:8]}")


# The probe sits in a fixed host with an opaque surface of its own, so the
# faint case is exact; the clip host is overflow: hidden and flush.
_PROBE = (
    "([css, flush]) => { const s = document.createElement('style');"
    " s.textContent = css; document.head.appendChild(s);"
    " const w = document.createElement('div');"
    " w.style.cssText = 'position:fixed;left:700px;top:500px;z-index:99;'"
    "   + 'background:rgb(20, 20, 20);'"
    "   + (flush ? 'overflow:hidden;padding:0' : 'padding:8px');"
    " const b = document.createElement('button'); b.id = 'u763-probe';"
    " b.textContent = 'probe'; b.style.display = 'block';"
    " w.appendChild(b); document.body.appendChild(w); }")


@pytest.mark.parametrize(("css", "flush", "bucket"), [
    ("#u763-probe:focus-visible{outline:none}", False, "ringless"),
    ("#u763-probe:focus-visible{outline:auto}", False, "ringless"),
    ("#u763-probe:focus-visible{outline:none;"
     "box-shadow:0 0 0 2px rgb(20, 20, 20)}", False, "faint"),
    ("#u763-probe:focus-visible{outline:none;box-shadow:var(--focus-ring)}",
     True, "clipped"),
    ("#u763-probe:focus-visible{outline:none;box-shadow:var(--focus-ring)}",
     False, None),
], ids=["outline-none", "ua-auto-ring", "surface-coloured-ring",
        "clipped-outer-ring", "theme-focus-ring"])
def test_reader_flags_a_missing_faint_or_clipped_ring(
        css, flush, bucket, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, "sr", "arcane")
    try:
        page.evaluate(_PROBE, [css, flush])
        m = _measure(page, "#u763-probe")
    finally:
        page.close()
        ctx.close()
    assert m["measured"] == 1, m
    assert m["unseen"] == [], m
    for key in ("ringless", "faint", "clipped"):
        ids = [x["id"] for x in m[key]]
        assert ids == (["u763-probe"] if key == bucket else []), (key, m)
