"""
tests/snapshot_panels/test_bars_and_marks_in_high_contrast_s144u1048.py
Bars, segments, pips and dots are visible in Windows High Contrast (s144 lane
uiux, S144-U-1048).

They are drawn by a background fill alone. High Contrast (forced-colors:
active) paints every background in the page's own colour, so a bar's fill
looked like its track, a lit segment like an unlit one, and a dot was gone.

Contract: with forced colors on, a fill or a lit part is solid system text
colour, its track or an unlit part is an empty outline, and a mark whose hue
is its meaning keeps that hue. With forced colors off nothing changes.
"""
import io
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.test_selected_state_in_high_contrast_s144u1047 import (
    _CASES as _PICK_CASES,
)
from tests.snapshot_panels.test_selected_state_in_high_contrast_s144u1047 import (
    _bi,
    _click,
    _open,
)

Image = pytest.importorskip("PIL.Image")

_ROOT = Path(__file__).resolve().parents[2]

# Solid in the system text colour.
_SOLID = (
    ".pbw-bar-fill", ".pbw-usual-pip", ".pbw-seg.is-on", ".bi-seg.is-on",
    ".dw-fill", ".se-fill", ".dsp-fill", ".dsr-bar-fill", ".ps-bar-fill",
    ".ds-layer-fill", ".sh-tilt-fill", ".am-tft-lob-fill", ".gold-diff-fill",
    ".gold-diff-center", ".dsm-swing-marker", ".dsm-swing-mid",
    ".csv-tdmg-seg-ad", ".plc-bar-mine", ".lm-chart-bar-fill",
    ".home-wl-pip.is-win", ".home-recent-stripe.win", ".lv-top8-dot-on",
    ".rc-band-dot.filled",
)
# An empty outline: a track with no border of its own, or an unlit part.
_HOLLOW = (
    ".pbw-bar", ".dsp-track", ".am-tft-lob-bar", ".ps-bar-track", ".plc-bar",
    ".gold-diff-track", ".dsm-swing-track", ".bi-seg", ".pbw-seg",
    ".rc-band-dot", ".home-recent-stripe.loss",
)
# The hue is the meaning, or matches a chart line: it keeps its own colour.
_HUED = (".health-dot.green", ".health-dot.yellow", ".health-dot.red",
         ".ar-rar.gold", ".gpi-match-swatch")

_CASES = {
    **_PICK_CASES,
    **{f"bi-{t}": ("build-insights", "sr", _bi(t), [])
       for t in ("skills", "runes", "spells", "snowball", "flow")},
    **{f"am-{m}": ("active-match", m, None, [])
       for m in ("sr", "aram", "arena", "brawl", "complete")},
    **{f"cs-{m}": ("champ-select", m, None, []) for m in ("aram", "tft")},
    **{f"lm-{m}": ("last-match", m, None, []) for m in ("aram", "arena", "tft")},
    "lm-graph": ("last-match", "sr", _click("#lm-tab-graph"), []),
    "lm-build": ("last-match", "sr", _click("#lm-tab-build"), []),
    "replay": ("replay", "sr", None, []),
    "ov-sr": ("active-match", "sr", None, []),
    "ov-tft": ("active-match", "tft", None, []),
}

# Wordless marks that stay as they are, and why.
_EXCUSED = {
    "app-tooltip": "an empty box until it has words",
    "keybinds-toast": "an empty box until it has words",
    "draft-elo-chip": "an empty box until it has words",
    "view-menu-divider": "a decorative rule between two groups",
    "pld-sep": "a decorative rule between two groups",
    "plc-bar-opp": "the empty rest of the bar, inside its track's outline",
    "lv-mc-icon": "the well behind an icon that did not load; the name is beside it",
}


def _case(pw_browser, mock_server, case, forced):
    _PICK_CASES.setdefault(case, _CASES[case])
    return _open(pw_browser, mock_server, case, forced=forced,
                 extra="&overlay=1" if case.startswith("ov-") else "")[:2]


_MARKS = """(tag) => {
  const alpha = (c) => {
    const m = c.match(/[\\d.]+%?/g) || [];
    if (c.includes('/')) return parseFloat(m[m.length - 1]);
    return c.startsWith('rgba') ? parseFloat(m[3]) : 1;
  };
  const paints = (c) => alpha(c.backgroundColor) > 0.03 || c.backgroundImage !== 'none';
  const edge = (c) => (parseFloat(c.borderTopWidth) > 0 && c.borderTopStyle !== 'none')
    || (parseFloat(c.outlineWidth) > 0 && c.outlineStyle !== 'none');
  const rgb = (c) => (c.match(/[\\d.]+/g) || []).slice(0, 3).join();
  const behind = (e) => {
    for (let n = e; n; n = n.parentElement) {
      const c = getComputedStyle(n).backgroundColor;
      if (alpha(c) > 0.5) return rgb(c);
    }
    return rgb(getComputedStyle(document.documentElement).backgroundColor);
  };
  const out = [];
  let i = 0;
  const add = (e, pseudo, under) => {
    const c = getComputedStyle(e, pseudo);
    if (pseudo && (c.content === 'none' || c.content === 'normal' || c.display === 'none')) return;
    const id = `${e.dataset.mark}${pseudo || ''}`;
    out.push({id, classes: [...e.classList], who: e.tagName + '.' + e.className + (pseudo || ''),
      paints: paints(c), edge: edge(c),
      shows: edge(c) || (alpha(c.backgroundColor) > 0.5 && rgb(c.backgroundColor) !== under)
        || c.backgroundImage.includes('url(')});
  };
  for (const e of document.querySelectorAll('body *')) {
    if (tag) e.dataset.mark = String(i++);
    if (e.dataset.mark === undefined || e.closest('svg')) continue;
    const b = e.getBoundingClientRect();
    if (b.width < 1 || b.height < 1 || !e.checkVisibility({visibilityProperty: true})) continue;
    if (/^(IMG|INPUT|CANVAS|SELECT|TEXTAREA|IFRAME|VIDEO)$/.test(e.tagName)) continue;
    if (!e.textContent.trim() && !e.querySelector('img,svg,canvas,input,video')) {
      add(e, null, behind(e.parentElement));
    }
    for (const p of ['::before', '::after']) {
      if (/^["']?["']?$/.test(getComputedStyle(e, p).content)) add(e, p, behind(e));
    }
  }
  return out;
}"""


@pytest.mark.parametrize("case", list(_CASES))
def test_no_wordless_mark_is_lost(case, mock_server, pw_browser):
    """A mark painted with forced colors off is still seen with them on."""
    ctx, page = _case(pw_browser, mock_server, case, "none")
    try:
        page.add_style_tag(content="*, ::before, ::after { transition: none !important; }")
        before = {m["id"]: m for m in page.evaluate(_MARKS, True) if m["paints"]}
        assert before, "no mark on the page"
        page.emulate_media(forced_colors="active")
        page.wait_for_function("matchMedia('(forced-colors: active)').matches")
        lost = sorted({m["who"] for m in page.evaluate(_MARKS, False)
                       if m["id"] in before and not m["shows"]
                       and not set(m["classes"]) & set(_EXCUSED)})
        assert not lost, lost
    finally:
        ctx.close()


_PARTS = """(sel) => {
  const n = [...document.querySelectorAll(sel)].find((e) => e.checkVisibility()
    && e.getBoundingClientRect().width > 3);
  if (!n) return null;
  n.scrollIntoView({block: 'center', behavior: 'instant'});
  const ink = (name) => {
    const p = document.createElement('i');
    p.style.color = name;
    document.body.append(p);
    const got = getComputedStyle(p).color.match(/[0-9.]+/g).slice(0, 3).map(Number);
    p.remove();
    return got;
  };
  const b = n.getBoundingClientRect();
  return {x: b.left, y: b.top, w: b.width, h: b.height,
          text: ink('CanvasText'), page: ink('Canvas')};
}"""


def _share(page, sel):
    """(share of text colour, share of page colour) inside the part's middle."""
    f = page.evaluate(_PARTS, sel)
    assert f, f"{sel} is not on the page"
    f = page.evaluate(_PARTS, sel)  # again, now that it is scrolled into view
    inset = 1 if f["w"] < 12 else 2
    clip = {"x": f["x"] + inset, "y": f["y"] + inset,
            "width": max(1, f["w"] - 2 * inset), "height": max(1, f["h"] - 2 * inset)}
    im = Image.open(io.BytesIO(page.screenshot(clip=clip, animations="disabled"))).convert("RGB")
    w, h = im.size
    pts = [im.getpixel((x, h // 2)) for x in range(w // 4, max(w // 4 + 1, w * 3 // 4))]

    def near(ink):
        return sum(all(abs(a - b) <= 40 for a, b in zip(p, ink, strict=True)) for p in pts) / len(pts)

    return near(f["text"]), near(f["page"])


# case -> (parts painted solid, parts painted empty)
_PAINTED = {
    "champ-select": ([".pbw-bar-fill"], []),
    "bi-skills": ([".bi-seg.is-on"], [".bi-seg:not(.is-on)"]),
    "bi-duration": ([".dw-fill"], []),
    "bi-snowball": ([".se-fill"], []),
    "lm-build": ([".plc-bar-mine"], [".plc-bar-opp"]),
    "home": ([".home-wl-pip.is-win", ".home-recent-stripe.win"],
             [".home-wl-pip.is-loss", ".home-recent-stripe.loss"]),
    "lobby": ([".lv-top8-dot-on"], [".lv-top8-dot-off"]),
}


@pytest.mark.parametrize("case", list(_PAINTED))
def test_lit_and_unlit_parts_differ_on_screen(case, mock_server, pw_browser):
    solid, hollow = _PAINTED[case]
    ctx, page = _case(pw_browser, mock_server, case, "active")
    try:
        for sel in solid:
            text, _ = _share(page, sel)
            assert text >= 0.9, (sel, text)
        for sel in hollow:
            text, blank = _share(page, sel)
            assert blank >= 0.9 and text <= 0.1, (sel, text, blank)
    finally:
        ctx.close()


def test_a_number_on_a_chart_bar_is_readable(mock_server, pw_browser):
    """The Graph tab prints each value on top of its bar's fill."""
    ctx, page = _case(pw_browser, mock_server, "lm-graph", "active")
    try:
        bars = [b for b in page.query_selector_all(".lm-chart-bar")
                if b.query_selector(".lm-chart-bar-fill").bounding_box()["width"] > 60]
        assert len(bars) >= 4
        for bar in bars:
            clip = bar.evaluate("""(e) => {
              e.scrollIntoView({block: 'center', behavior: 'instant'});
              const r = document.createRange();
              r.selectNodeContents(e.querySelector('.lm-chart-bar-value'));
              const b = r.getBoundingClientRect();
              return {x: b.left, y: b.top, width: b.width, height: b.height}; }""")
            im = Image.open(io.BytesIO(page.screenshot(clip=clip, animations="disabled"))).convert("L")
            px = list(im.tobytes())
            dark, light = sum(p < 60 for p in px) / len(px), sum(p > 195 for p in px) / len(px)
            assert min(dark, light) >= 0.08, (clip, dark, light)
    finally:
        ctx.close()


_PLANT = """(sels) => {
  const host = document.createElement('div');
  document.body.append(host);
  const out = {};
  for (const s of sels) {
    const e = document.createElement('span');
    e.className = s.split('.').filter(Boolean).join(' ');
    e.style.cssText = 'display:block;width:20px;height:10px;transition:none';
    host.append(e);
    const c = getComputedStyle(e);
    out[s] = {bg: c.backgroundColor, opacity: c.opacity, adjust: c.forcedColorAdjust,
              outline: [c.outlineStyle, c.outlineWidth, c.outlineOffset]};
  }
  host.style.color = 'CanvasText';
  const text = getComputedStyle(host).color;
  host.remove();
  return {out, text};
}"""


def test_every_named_part_gets_its_paint(mock_server, pw_browser):
    """Read on a planted element, because some parts need a live game."""
    ctx, page = _case(pw_browser, mock_server, "home", "active")
    try:
        got = page.evaluate(_PLANT, list(_SOLID + _HOLLOW + _HUED))
        out, text = got["out"], got["text"]
        bad = [(s, out[s]) for s in _SOLID if (out[s]["bg"], out[s]["opacity"]) != (text, "1")]
        bad += [(s, out[s]) for s in _HOLLOW
                if out[s]["outline"] != ["solid", "1px", "-1px"] or out[s]["bg"] == text
                or out[s]["opacity"] != "1"]
        bad += [(s, out[s]) for s in _HUED
                if out[s]["adjust"] != "none" or out[s]["outline"][0] != "solid"
                or out[s]["bg"] == text]
        assert not bad, bad
    finally:
        ctx.close()


def test_nothing_changes_outside_high_contrast(mock_server, pw_browser):
    ctx, page = _case(pw_browser, mock_server, "home", "none")
    try:
        out = page.evaluate(_PLANT, list(_SOLID + _HOLLOW + _HUED))["out"]
        assert {v["outline"][0] for v in out.values()} == {"none"}
        assert {v["adjust"] for v in out.values()} == {"auto"}
        assert out[".pbw-seg"]["opacity"] == "0.4"
    finally:
        ctx.close()


# A class with a mark's name that the rule does not need, and why.
_NOT_NEEDED = {
    "csv-tdmg-seg-ap": "the empty rest of the AD bar",
    "plc-bar-opp": "the empty rest of the bar",
    "lv-top8-dot-off": "already an empty ring",
    "hx-bar-fill": "no script writes it", "lm-rubric-bar-fill": "no script writes it",
    "tcb-seg": "words", "ovset-seg-btn": "a button with words",
    "bm-pip": "words", "lv-top8-rank-pip": "words", "lobby-member-pip": "words",
    "lobby-member-pip-you": "words", "lobby-member-pip-leader": "words",
    "lobby-member-pip-peak": "words", "lobby-member-pip-role": "words",
    "replay-video-marker": "a button with words and a border",
    "gpi-ref-swatch": "a dashed border",
}


def test_every_mark_class_in_the_css_is_accounted_for():
    """A new fill, segment, pip, dot, stripe or swatch has to be in the rule."""
    name = re.compile(r"\.([a-z][\w-]*(?:fill|seg|pip|dot|swatch|stripe|marker)(?:-[a-z]+)?)(?![\w-])")
    seen = set()
    for path in sorted((_ROOT / "web" / "css").rglob("*.css")):
        text = re.sub(r"/\*.*?\*/", " ", path.read_text(encoding="utf-8"), flags=re.S)
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if re.search(r"background(?:-color|-image)?\s*:", body):
                seen |= set(name.findall(sel))
    assert len(seen) > 25
    named = {c for s in _SOLID + _HOLLOW + _HUED for c in s.split(".")[1:]}
    assert seen - named - set(_NOT_NEEDED) == set()
