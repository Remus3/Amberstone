"""
tests/snapshot_panels/test_implicit_scroll_stops_ring_s144u885.py
A box that scrolls with no control inside is a Tab stop in Chromium (keyboard
focusable scrollers). Every such stop on a ui_mock page has a name and draws
a focus ring a person can see (s144 lane uiux, S144-U-885).

Why: tests/snapshot_panels/test_focus_visible_every_page_s144u762.py reads
the explicit Tab stops only (native controls, links, summary, tabindex >= 0)
and skips tabIndex < 0. An implicit scroller reports tabIndex -1 and is still
reached by Tab, so that reader never saw one. S144-U-880 found the Replay
scoreboard by hand. Measured on the prior tree with a real Tab walk over the
28 S144-U-733 pages at 1920x920, 1600x920, 1280x920 and 920x1280:
  - #am-call-body (the Active Match Coach call, role group "Coach call"):
    a stop on SR / ARAM / Arena / complete / Mayhem at 1280 and Mayhem at
    1600, ringed by the UA auto 1px outline in rgb(16, 16, 16), near-black on
    the dark pane;
  - #view-last-match on the TFT Post Game Review (tft, tft_merged) at 1600
    and 1280: the same UA ring, and no name;
  - .am-tft-board-wrap (TFT round, 920x1280) already drew its ring and name.
Nothing at 1920x920.

Contract, ui_mock, headless Chromium, the 28 pages at the four sizes. A
CANDIDATE is a shown, non-inert element in the active view root that scrolls
(overflow auto / scroll with more than 1 px to scroll on that axis), holds no
rendered descendant with tabIndex >= 0, and is not itself an explicit stop
(those are u762's). Each candidate the browser focuses:
  1. has an accessible name (aria-label, or aria-labelledby naming text);
  2. matches :focus-visible under keyboard modality;
  3. draws a ring that reaches 3:1 against its surface - measured by the
     u762 reader itself (its JS, with only the tabIndex < 0 skip lifted), so
     the ring maths is the same by construction.

Non-vacuity: the candidate set at SR 1280 and TFT Post Game Review 1280 is
anchored (#am-call-body, #view-last-match), and a real Tab walk on those two
pages reaches exactly the candidates the reader found and no other non-
explicit stop. On those two the ring is also read PAINTED: Tab-focused, the
pixel 1 px into the ring band at each edge midpoint is the ring colour
(within 16 per channel). That is what caught the Post Game Review's bottom
edge under the footer (an outer ring the computed read passes); the section
lifts over it with z-index (a flex item of body, no position change).
Positive controls: an injected scroller with no ring, one in
the near-black ring Chromium drew before S144-U-1049 made the page dark (its
own ring is light now), and one with no name are flagged; the same scroller named and
drawing the theme's inset --focus-ring passes.

Named limits: as u762 (a ring drawn on an ancestor or descendant is not
credited; background images are not sampled). Whether the browser focuses a
candidate is the browser's call; the Tab walk is the cross-check on two pages,
not on all 112 page-size pairs (about 3.5 min, measured).
"""
import io

import pytest
from PIL import Image

from tests.snapshot_panels.test_focus_visible_every_page_s144u762 import (
    MIN_RATIO,
    PAGES,
    _MEASURE as _U762_MEASURE,
    _open,
)

SIZES = [(1920, 920), (1600, 920), (1280, 920), (920, 1280)]

_SKIP = "|| e.tabIndex < 0) continue;"
_LOOP = "for (const e of root.querySelectorAll(only || FOC)) {"
assert _U762_MEASURE.count(_SKIP) == 1, "u762 reader changed shape"
assert _U762_MEASURE.count(_LOOP) == 1, "u762 reader changed shape"
# The u762 reader with its tabIndex < 0 skip lifted, and the view root itself
# read too (a whole view section can be the scroller).
_RING = _U762_MEASURE.replace(_SKIP, ") continue;").replace(
    _LOOP, "for (const e of [root, ...root.querySelectorAll(only || FOC)]"
    ".filter((x) => x.matches(only || FOC))) {")

# Stamps every candidate with data-u885-stop; returns [{key, named, name}].
_CANDIDATES = """() => {
  const FOC = 'a[href],button,input,select,textarea,summary,'
    + '[tabindex]:not([tabindex="-1"])';
  for (const o of document.querySelectorAll('[data-u885-stop]'))
    o.removeAttribute('data-u885-stop');
  const v = document.body.dataset.view;
  const root = v === 'home' ? document.getElementById('home-overlay')
    : document.getElementById('view-' + v);
  if (!root) return null;
  const out = [];
  for (const e of [root, ...root.querySelectorAll('*')]) {
    const cs = getComputedStyle(e);
    const sx = /(auto|scroll)/.test(cs.overflowX)
      && e.scrollWidth > e.clientWidth + 1;
    const sy = /(auto|scroll)/.test(cs.overflowY)
      && e.scrollHeight > e.clientHeight + 1;
    if (!sx && !sy) continue;
    const r = e.getBoundingClientRect();
    if (cs.display === 'none' || cs.visibility === 'hidden'
        || r.width === 0 || r.height === 0) continue;
    if (e.closest('[inert]') || e.matches(FOC)) continue;
    const inner = [...e.querySelectorAll('*')].some((d) => d.tabIndex >= 0
      && !d.disabled && d.getClientRects().length > 0);
    if (inner) continue;
    if (document.activeElement && document.activeElement !== document.body)
      document.activeElement.blur();
    e.focus({preventScroll: true});
    const focused = document.activeElement === e;
    e.blur();
    if (!focused) continue;
    e.setAttribute('data-u885-stop', '');
    let name = (e.getAttribute('aria-label') || '').trim();
    const ids = (e.getAttribute('aria-labelledby') || '').trim();
    if (!name && ids) name = ids.split(/\\s+/).map((i) => {
      const n = document.getElementById(i);
      return n ? n.textContent : ''; }).join(' ').replace(/\\s+/g, ' ').trim();
    out.push({key: e.id ? '#' + e.id : '.' + String(e.className).trim()
      .split(/\\s+/).join('.'), named: name.length > 0, name});
  }
  return out;
}"""

# The focused element as a key, and whether it is an explicit stop.
_ACTIVE = """() => {
  const FOC = 'a[href],button,input,select,textarea,summary,'
    + '[tabindex]:not([tabindex="-1"])';
  const e = document.activeElement;
  if (!e || e === document.body) return null;
  return {key: e.id ? '#' + e.id : '.' + String(e.className).trim()
    .split(/\\s+/).join('.'), explicit: e.matches(FOC),
    node: e.tagName + '|' + e.id + '|' + e.className + '|'
      + [...e.parentElement.children].indexOf(e)};
}"""


# The focused stop's ring colour (resolved through a canvas) and the four
# edge-midpoint pixels 1 px into its 2 px ring band (top, right, bottom,
# left): outside the border box for an outer ring, inside for an inset one.
_EDGES = """() => {
  const e = document.activeElement;
  const cs = getComputedStyle(e);
  const sh = cs.boxShadow;
  const m = sh.match(/(rgba?\\([^)]*\\)|oklch\\([^)]*\\)|oklab\\([^)]*\\))/);
  const cv = document.createElement('canvas'); cv.width = cv.height = 1;
  const cx = cv.getContext('2d', {willReadFrequently: true});
  cx.fillStyle = m ? m[1] : '#000'; cx.fillRect(0, 0, 1, 1);
  const d = cx.getImageData(0, 0, 1, 1).data;
  const r = e.getBoundingClientRect();
  const inset = /\\binset\\b/.test(sh);
  const midX = Math.floor((r.left + r.right) / 2);
  const midY = Math.floor((r.top + r.bottom) / 2);
  const f = Math.floor;
  const pts = inset
    ? [[midX, f(r.top) + 1], [f(r.right) - 1, midY],
       [midX, f(r.bottom) - 1], [f(r.left) + 1, midY]]
    : [[midX, f(r.top) - 1], [f(r.right) + 1, midY],
       [midX, f(r.bottom) + 1], [f(r.left) - 1, midY]];
  return {shadow: sh, inset, ring: [d[0], d[1], d[2]], pts};
}"""


def _pixels(png, pts):
    img = Image.open(io.BytesIO(png)).convert("RGB")
    return [list(img.getpixel((x, y))) for x, y in pts]


def _resize(page, w, h):
    page.set_viewport_size({"width": w, "height": h})
    page.wait_for_timeout(250)
    page.evaluate("() => new Promise((r) => requestAnimationFrame("
                  "() => requestAnimationFrame(() => r())))")


def _read(page):
    cands = page.evaluate(_CANDIDATES)
    assert cands is not None, "no active view root"
    page.keyboard.press("Shift")
    m = page.evaluate(_RING, ["[data-u885-stop]", MIN_RATIO])
    return cands, m


def _problems(label, cands, m):
    out = []
    for c in cands:
        if not c["named"]:
            out.append(f"{label}: {c['key']} is a Tab stop with no name")
    if m["measured"] != len(cands):
        out.append(f"{label}: ring reader focused {m['measured']} of "
                   f"{len(cands)} stops: {cands}")
    for key in ("unseen", "ringless", "faint"):
        for x in m[key]:
            out.append(f"{label}: {key} {x}")
    return out


@pytest.mark.parametrize(("name", "query"), PAGES, ids=[p[0] for p in PAGES])
def test_every_scroll_stop_is_named_and_ringed(
        name, query, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, query)
    bad = []
    try:
        for w, h in SIZES:
            _resize(page, w, h)
            cands, m = _read(page)
            bad += _problems(f"{name} {w}x{h}", cands, m)
    finally:
        page.close()
        ctx.close()
    assert bad == [], bad


ANCHORS = [
    ("active-match-sr", "/?ui_mock=1&mode=sr#active-match", "#am-call-body",
     "Coach call"),
    ("last-match-tft", "/?ui_mock=1&mode=tft#last-match", "#view-last-match",
     "POST GAME REVIEW"),
]


@pytest.mark.parametrize(("name", "query", "key", "label"), ANCHORS,
                         ids=[a[0] for a in ANCHORS])
def test_reader_finds_the_measured_stops_and_tab_agrees(
        name, query, key, label, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, query)
    try:
        _resize(page, 1280, 920)
        # Walk first: the reader's focus() / blur() calls move Chromium's
        # sequential focus navigation starting point.
        walked, seen = [], set()
        for _ in range(400):
            page.keyboard.press("Tab")
            a = page.evaluate(_ACTIVE)
            if a is None:
                continue
            if a["node"] in seen:
                break
            seen.add(a["node"])
            if not a["explicit"]:
                walked.append(a["key"])
        # Painted, all four edges: with the stop Tab-focused, the pixel 1 px
        # into the ring band at each edge midpoint is the ring colour. An
        # outer ring under a later sibling (the footer under the Post Game
        # Review's bottom edge) passes the computed read and fails here.
        edges = None
        if key in walked:
            for _ in range(400):
                a = page.evaluate(_ACTIVE)
                if a is not None and a["key"] == key:
                    break
                page.keyboard.press("Tab")
            edges = page.evaluate(_EDGES)
            shot = page.screenshot(animations="disabled")
            edges["got"] = _pixels(shot, edges["pts"])
        cands, m = _read(page)
    finally:
        page.close()
        ctx.close()
    assert [c["key"] for c in cands] == [key], cands
    assert cands[0]["name"] == label, cands
    assert sorted(walked) == [key], (
        f"Tab reached non-explicit stops {walked}; the reader found {cands}")
    assert _problems(name, cands, m) == []
    want = edges["ring"]
    for side, px in zip(("top", "right", "bottom", "left"), edges["got"]):
        assert max(abs(a - b) for a, b in zip(px, want)) <= 16, (
            f"{name}: {key} {side} ring edge paints {px}, ring is {want}",
            edges)


# An injected scroller on an opaque surface of its own, in the Settings view.
_PROBE = (
    "([css, named]) => { const s = document.createElement('style');"
    " s.textContent = css; document.head.appendChild(s);"
    " const w = document.createElement('div');"
    " w.style.background = 'rgb(20, 20, 20)'; w.style.padding = '8px';"
    " const b = document.createElement('div'); b.id = 'u885-probe';"
    " b.style.height = '60px'; b.style.overflowY = 'auto';"
    " if (named) b.setAttribute('aria-label', 'Probe');"
    " const t = document.createElement('div'); t.style.height = '400px';"
    " t.textContent = 'tall'; b.appendChild(t); w.appendChild(b);"
    " document.getElementById('view-settings').prepend(w); }")


@pytest.mark.parametrize(("css", "named", "want"), [
    ("#u885-probe:focus-visible{outline:none}", True, "ringless"),
    ("#u885-probe:focus-visible{outline:1px solid rgb(16,16,16)}", True,
     "faint"),
    ("#u885-probe:focus-visible{outline:none;"
     "box-shadow:inset var(--focus-ring)}", False, "unnamed"),
    ("#u885-probe:focus-visible{outline:none;"
     "box-shadow:inset var(--focus-ring)}", True, None),
], ids=["no-ring", "faint-ring", "no-name", "named-theme-ring"])
def test_reader_flags_an_unnamed_or_ringless_scroll_stop(
        css, named, want, mock_server, pw_browser):
    ctx, page = _open(pw_browser, mock_server, "/?ui_mock=1#settings")
    try:
        page.evaluate(_PROBE, [css, named])
        cands, m = _read(page)
    finally:
        page.close()
        ctx.close()
    probe = [c for c in cands if c["key"] == "#u885-probe"]
    assert len(probe) == 1, cands
    msgs = [p for p in _problems("probe", cands, m) if "u885-probe" in p]
    if want is None:
        assert msgs == [], msgs
    elif want == "unnamed":
        assert any("no name" in p for p in msgs), msgs
    else:
        assert any(f"{want} " in p for p in msgs), msgs
