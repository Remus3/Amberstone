"""
tests/snapshot_panels/test_history_filter_toggle_focus_state.py
S144-U-346 (s144 uiux) - the History filter toggles (All / W / L and the
S - F grade chips) show keyboard focus in their ACTIVE state and announce
that state.

THE DEFECT. web/css/panels/header.css gives each toggle the house focus
ring (`:focus-visible { outline: 2px solid var(--accent); outline-offset:
1px }`), but the `.history-filter-rbtn.active` and
`.history-filter-grade.active` rules come later at the same specificity and
set the `outline` shorthand to the 1px ACTIVE marker, so on an active toggle
the focus ring was replaced by the marker it already showed. MEASURED
headless under /?ui_mock=1#history at 1920x920 before the fix: a focused
active toggle computed a 1px outline (the "All" default and every active
grade chip in --accent, an active W / L in --good / --bad), so focusing the
"All" toggle - the active control a keyboard user reaches first in the
group - changed one pixel of outline offset and nothing else. The toggles
also carried no aria-pressed, so which result / grade filter was on reached
assistive tech nowhere (the .active fill and outline are visual only).

THE FIX. A later `.history-filter-rbtn.active:focus-visible,
.history-filter-grade.active:focus-visible` rule restores the house ring
(2px solid --accent, offset 1px) over the marker; the index.html markup
starts every toggle with aria-pressed ("All" true) and the main.js click
handlers move aria-pressed with .active.

WHAT IS MEASURED (headless Chromium, computed values, never a grep; at the
1920x920 baseline and at 923x1280, where the filter bar wraps, with no
horizontal overflow at either):
  - every toggle, active and inactive, focused from the keyboard, matches
    :focus-visible and computes a solid outline >= 2px in the resolved
    --accent, >= 3:1 against the first opaque ancestor (the PAIR is
    stated), unclipped, its reach (offset + width) inside the gap to the
    nearest filter-bar control;
  - a focused ACTIVE toggle draws a ring that differs from its unfocused
    active marker (a wider outline);
  - aria-pressed equals the .active state on load and after every
    keyboard activation of both groups;
  - the ring holds in every theme of web/css/themes.css.
"""

import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent

RESULT = "#history-filter-result .history-filter-rbtn"
GRADE = ".history-filter-grades .history-filter-grade"
TOGGLES = f"{RESULT}, {GRADE}"
N_RESULT = 3
N_GRADE = 6


def _themes():
    # "hextech" is the DEFAULT palette at :root (web/css/themes.css header);
    # no [data-theme="hextech"] block exists, so stamping it selects :root.
    text = (ROOT / "web" / "css" / "themes.css").read_text(encoding="utf-8")
    found = set(re.findall(r':root\[data-theme="([a-z0-9_-]+)"\]', text))
    return ["hextech"] + sorted(found - {"hextech"})


_THEMES = _themes()

# Reads one control's outline, the surface it paints on, its reach against
# the nearest filter-bar control and any clipping ancestor. Colours are
# resolved through a canvas, so oklch / color-mix tokens compare as sRGB.
_READ_JS = r"""
(el) => {
  const cv = document.createElement('canvas');
  cv.width = 1; cv.height = 1;
  const c2 = cv.getContext('2d', { willReadFrequently: true });
  const rgba = (col) => {
    c2.clearRect(0, 0, 1, 1);
    c2.fillStyle = '#000';
    c2.fillStyle = col;
    c2.fillRect(0, 0, 1, 1);
    const d = c2.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3]];
  };
  const lum = (p) => {
    const ch = p.slice(0, 3).map((v) => {
      v /= 255;
      return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2];
  };
  const ratio = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const accent = rgba(getComputedStyle(document.documentElement)
    .getPropertyValue('--accent').trim());
  const r = el.getBoundingClientRect();
  const cs = getComputedStyle(el);
  const ring = rgba(cs.outlineColor);
  let surface = null, surfaceOf = '';
  for (let a = el.parentElement; a; a = a.parentElement) {
    const bg = rgba(getComputedStyle(a).backgroundColor);
    if (bg[3] === 255) {
      surface = bg; surfaceOf = a.id || String(a.className); break;
    }
  }
  if (!surface) surface = [0, 0, 0, 255];
  const width = cs.outlineStyle === 'none' ? 0 : parseFloat(cs.outlineWidth);
  const reach = parseFloat(cs.outlineOffset) + width;
  const clippedBy = [];
  for (let a = el.parentElement; a; a = a.parentElement) {
    const s = getComputedStyle(a);
    if (s.overflowX === 'visible' && s.overflowY === 'visible') continue;
    const ar = a.getBoundingClientRect();
    if (r.left - reach < ar.left - 0.5 || r.right + reach > ar.right + 0.5
        || r.top - reach < ar.top - 0.5
        || r.bottom + reach > ar.bottom + 0.5) {
      clippedBy.push(a.id || String(a.className));
    }
  }
  let gap = Infinity;
  const others = document.querySelectorAll(
    '#history-filter-bar select, #history-filter-bar button');
  for (const o of others) {
    if (o === el) continue;
    const q = o.getBoundingClientRect();
    if (!q.width || !q.height) continue;
    const dx = Math.max(q.left - r.right, r.left - q.right, 0);
    const dy = Math.max(q.top - r.bottom, r.top - q.bottom, 0);
    gap = Math.min(gap, Math.max(dx, dy));
  }
  return {
    key: el.dataset.grade || ('result:' + (el.dataset.result || 'all')),
    active: el.classList.contains('active'),
    pressed: el.getAttribute('aria-pressed'),
    focused: document.activeElement === el,
    fv: el.matches(':focus-visible'),
    style: cs.outlineStyle,
    width,
    offset: parseFloat(cs.outlineOffset),
    reach,
    gap: gap === Infinity ? -1 : Math.round(gap * 100) / 100,
    ring: ring.join(','),
    accent: accent.join(','),
    surfaceOf,
    contrast: Math.round(ratio(ring, surface) * 100) / 100,
    clippedBy,
  };
}
"""

_STATES_JS = r"""
(sel) => Array.from(document.querySelectorAll(sel)).map((el) => ({
  key: el.dataset.grade || ('result:' + (el.dataset.result || 'all')),
  active: el.classList.contains('active'),
  pressed: el.getAttribute('aria-pressed'),
}))
"""


def _open(pw_browser, mock_server, size=(1920, 920)):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": size[0], "height": size[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1#history", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'history'", timeout=10_000)
        page.wait_for_selector("#history-session-list .history-session-row", timeout=10_000)
        page.evaluate("document.fonts.ready.then(() => true)")
        # Colours transition on these toggles; a theme flip or a state flip
        # followed by a read must not straddle it (RM-1132).
        page.add_style_tag(
            content=("*, *::before, *::after { transition: none !important; animation: none !important; }")
        )
        page.mouse.move(0, 0)
        page.keyboard.press("Shift")  # keyboard modality for :focus-visible
    except Exception:
        page.close()
        ctx.close()
        raise
    return ctx, page, errors


def _focus(page, el):
    el.evaluate(
        "(e) => { if (document.activeElement"
        " && document.activeElement.blur)"
        " document.activeElement.blur(); e.focus(); }"
    )


def _read(page, el):
    return el.evaluate(_READ_JS)


def _blurred(page, el):
    el.evaluate("(e) => e.blur()")
    return _read(page, el)


def _measure_all(page):
    """Every toggle focused inactive, then made active from the keyboard
    (Enter on the focused toggle) and read focused and blurred."""
    out = []
    for sel, n in ((RESULT, N_RESULT), (GRADE, N_GRADE)):
        els = page.query_selector_all(sel)
        assert len(els) == n, f"{sel}: expected {n} toggles, got {len(els)}"
        for el in els:
            if el.evaluate("(e) => e.classList.contains('active')"):
                # Only the result group starts with an active toggle ("All");
                # make another one active so this one reads inactive first.
                other = page.query_selector(f"{RESULT}[data-result='win']")
                _focus(page, other)
                page.keyboard.press("Enter")
            _focus(page, el)
            idle = _read(page, el)
            page.keyboard.press("Enter")
            on = _read(page, el)
            on_blur = _blurred(page, el)
            out.append({"idle": idle, "on": on, "on_blur": on_blur})
            if sel == GRADE:
                _focus(page, el)
                page.keyboard.press("Enter")  # chip back off
    # Leave the page in its load state: "All" active, no grade.
    _focus(page, page.query_selector(f"{RESULT}[data-result='']"))
    page.keyboard.press("Enter")
    return out


def _ring_failures(r):
    bad = []
    if not (r["focused"] and r["fv"]):
        bad.append("not keyboard-focused")
    if r["style"] != "solid" or r["width"] < 2:
        bad.append(f"outline {r['style']} {r['width']}px, not a 2px ring")
    if r["ring"] != r["accent"]:
        bad.append(f"ring rgb({r['ring']}) is not --accent rgb({r['accent']})")
    if r["contrast"] < 3.0:
        bad.append(f"ring {r['contrast']}:1 on {r['surfaceOf']}")
    if r["clippedBy"]:
        bad.append(f"clipped by {r['clippedBy']}")
    if r["gap"] >= 0 and r["reach"] >= r["gap"]:
        bad.append(f"reach {r['reach']} >= gap {r['gap']}")
    return bad


# The design baseline and the companion width, where the filter bar wraps
# (the ring's reach is checked against the wrapped neighbours too).
_SIZES = {"1920x920": (1920, 920), "923x1280": (923, 1280)}


@pytest.fixture(scope="module", params=sorted(_SIZES))
def default_theme(request, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _SIZES[request.param])
    try:
        loaded = {
            "result": page.evaluate(_STATES_JS, RESULT),
            "grade": page.evaluate(_STATES_JS, GRADE),
        }
        rows = _measure_all(page)
        after = page.evaluate(_STATES_JS, TOGGLES)
        overflow = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return {"loaded": loaded, "rows": rows, "after": after, "overflow": overflow}


def test_no_horizontal_overflow(default_theme):
    assert default_theme["overflow"] <= 0, default_theme["overflow"]


def test_an_inactive_toggle_draws_the_house_ring(default_theme):
    rows = default_theme["rows"]
    assert len(rows) == N_RESULT + N_GRADE, rows
    bad = {r["idle"]["key"]: _ring_failures(r["idle"]) for r in rows}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, f"inactive toggle focus ring: {bad}"
    assert not any(r["idle"]["active"] for r in rows), rows


def test_a_focused_active_toggle_draws_the_house_ring(default_theme):
    rows = default_theme["rows"]
    assert all(r["on"]["active"] for r in rows), [r["on"] for r in rows]
    bad = {r["on"]["key"]: _ring_failures(r["on"]) for r in rows}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, f"active toggle focus ring: {bad}"


def test_focus_on_an_active_toggle_is_visible_over_its_marker(default_theme):
    """The unfocused active marker stays (the state encoding), and focus
    must change it visibly: a wider outline that reaches further out."""
    bad = []
    for r in default_theme["rows"]:
        on, rest = r["on"], r["on_blur"]
        if not rest["active"] or rest["focused"]:
            bad.append((rest["key"], "blur lost the active state", rest))
            continue
        if not (rest["style"] == "solid" and rest["width"] >= 1):
            bad.append((rest["key"], "active marker outline gone", rest))
        if not (on["width"] > rest["width"] and on["reach"] > rest["reach"]):
            bad.append(
                (
                    on["key"],
                    f"focused {on['width']}px reach {on['reach']} vs marker {rest['width']}px reach {rest['reach']}",
                )
            )
    assert not bad, f"focus invisible on an active toggle: {bad}"


def test_aria_pressed_follows_the_active_state(default_theme):
    loaded = default_theme["loaded"]
    assert [s["key"] for s in loaded["result"]] == ["result:all", "result:win", "result:loss"], loaded
    assert [s["key"] for s in loaded["grade"]] == list("SABCDF"), loaded
    # Load state: "All" on, W / L / every grade off.
    want = {"result:all": "true"}
    for s in loaded["result"] + loaded["grade"]:
        exp = want.get(s["key"], "false")
        assert s["pressed"] == exp, (s, exp)
        assert (s["pressed"] == "true") == s["active"], s
    # Every keyboard activation of both groups: pressed tracks .active.
    for r in default_theme["rows"]:
        for phase in ("idle", "on", "on_blur"):
            s = r[phase]
            assert s["pressed"] == ("true" if s["active"] else "false"), (phase, s)
    # Back at the load state after the walk.
    after = {s["key"]: s for s in default_theme["after"]}
    assert after["result:all"]["pressed"] == "true", after
    assert all(after[k]["pressed"] == "false" for k in after if k != "result:all"), after


# One active toggle of each marker colour: "All" (--accent marker), W
# (--good), L (--bad) and a grade chip (--accent).
_THEMED = (
    f"{RESULT}[data-result='']",
    f"{RESULT}[data-result='win']",
    f"{RESULT}[data-result='loss']",
    f"{GRADE}[data-grade='S']",
)


@pytest.fixture(scope="module")
def themed(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    out = {}
    try:
        for t in _THEMES:
            page.evaluate("(t) => document.documentElement.setAttribute('data-theme', t)", t)
            page.keyboard.press("Shift")
            rows = []
            for sel in _THEMED:
                el = page.query_selector(sel)
                _focus(page, el)
                if not el.evaluate("(e) => e.classList.contains('active')"):
                    page.keyboard.press("Enter")
                rows.append(_read(page, el))
            # Grade chip back off, "All" back on: the next theme starts at
            # the load state.
            _focus(page, page.query_selector(_THEMED[3]))
            page.keyboard.press("Enter")
            _focus(page, page.query_selector(_THEMED[0]))
            page.keyboard.press("Enter")
            out[t] = rows
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


def test_theme_scan_anchor(themed):
    assert len(_THEMES) >= 6, _THEMES
    # The theme flip must really repaint, or every theme measures one palette.
    accents = {themed[t][0]["accent"] for t in _THEMES}
    assert len(accents) >= 3, f"theme flip inert: {accents}"


@pytest.mark.parametrize("theme", _THEMES)
def test_the_active_ring_holds_in_every_theme(theme, themed):
    rows = themed[theme]
    assert len(rows) == len(_THEMED), rows
    assert all(r["active"] for r in rows), rows
    bad = {r["key"]: _ring_failures(r) for r in rows}
    bad = {k: v for k, v in bad.items() if v}
    assert not bad, f"{theme}: active toggle focus ring: {bad}"
