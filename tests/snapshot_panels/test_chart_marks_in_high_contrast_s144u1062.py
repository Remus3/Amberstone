"""
tests/snapshot_panels/test_chart_marks_in_high_contrast_s144u1062.py
Chart lines, dots and rings are visible in Windows High Contrast (s144 lane
uiux, S144-U-1062).

The browser leaves SVG marks in the theme's colours there while the page turns
black or white. On white the win line of Game Flow and OP Score read 1.99:1,
the win probability curve 2.36:1 and the overlay's drake ring 2.16:1. The axis
lines were under 1.3:1 on white and on black.

Contract: with forced colors on, every SVG mark reaches 3:1 on what is behind
it, in a dark and in a light palette. Wins and losses (solid and dashed), a
swing for us and against us (filled and hollow) and the two teams (solid and
dashed) are told apart without hue, and a legend swatch looks like its line.
With forced colors off nothing changes.
"""
import io

import pytest

from tests.snapshot_panels.test_focus_ring_in_high_contrast_s144u1045 import _SETTLED
from tests.snapshot_panels.test_player_gpi_reference_view import _REF_JS, _stub
from tests.snapshot_panels.test_selected_state_in_high_contrast_s144u1047 import (
    _CASES,
    _bi,
    _click,
    _open,
)
from tests.snapshot_panels.test_sparkline_true_at_every_width_s144u1057 import (
    _open as _open_curves,
)
from tests.snapshot_panels.test_svg_text_in_high_contrast_s144u1061 import (
    _gpi,
    _threats,
)

Image = pytest.importorskip("PIL.Image")

_RADAR = _stub(
    ", reference: REF, this_match: {match_id: 'M999', champion_id: 64,"
    " game_creation_ts: Date.now() - 3 * 3600 * 1000,"
    " axes: REF.axes.map((a) => ({key: a.key, score: a.score + 10, value: 1}))}",
    _REF_JS,
)


def _radar(page):
    page.evaluate("() => { window.__realFetch = window.fetch; }")
    _gpi(page)
    page.evaluate("() => { window.fetch = window.__realFetch; }")
    page.evaluate(_RADAR)
    page.evaluate("""async () => {
      const m = await import('/js/panels/player_gpi.js');
      m._resetPlayerGpi();
      m.showPlayerGpi('sr', 'player-gpi-panel');
    }""")
    page.wait_for_selector("#player-gpi-panel .gpi-match-dot", timeout=10_000)


def _winprob(page):
    """The mock game, with a moment flagged and one swing of each sign."""
    page.click("#lm-tabbed-section .lm-tab[data-tab='ai-analysis']")
    page.evaluate("""async () => {
      const m = await import('/js/panels/pgr_winprob.js');
      const d = await (await fetch('/data/ui_mock/pgr_winprob.json')).json();
      const t = d.events[Math.floor(d.events.length / 2)];
      d.top_phases = [...d.top_phases.slice(0, 4),
        {...t, game_time: t.game_time + 31, wpa: 0}];
      d.you_flagged = [{game_time_s: t.game_time + 60}];
      m.renderWinprob(d, 100);
    }""")
    page.wait_for_selector(".pwp-flag", state="attached", timeout=10_000)


def _planted(page):
    """The rating dial and the damage donut need a live game, so each is drawn
    here by its own panel's code."""
    page.evaluate("""async () => {
      const dial = await import('/js/panels/player_snapshot.js');
      const donut = await import('/js/panels/threat_donut.js');
      const box = document.createElement('div');
      box.id = 'guard-planted';
      box.style.cssText = 'position:fixed;left:0;top:0;z-index:99999;background:Canvas';
      dial.renderPlayerSnapshot(box, {dial: {value: 62, band: 'good', label: 'RATING'}});
      const tile = document.createElement('span');
      tile.className = 'threat-donut';
      tile.append(donut._internal.buildDonutSvg(
        {physical: 0.4, magical: 0.3, true: 0.2, on_hit: 0.1}));
      box.append(tile);
      document.body.append(box);
    }""")


# name: (view, mode, what to open first, {class: how many marks are on screen})
_CHARTS = {
    "flow": ("build-insights", "sr", _bi("flow"),
             {"pf-axis": 2, "pf-grid": 1, "pf-line-win": 1, "pf-line-loss": 1}),
    "opscore": ("build-insights", "sr", _bi("opscore"),
                {"op-axis": 2, "op-grid": 1, "op-line-win": 1, "op-line-loss": 1}),
    "winprob": ("last-match", "sr", _winprob,
                {"pwp-axis": 2, "pwp-baseline": 1, "pwp-line": 1, "pwp-dot-zero": 1,
                 "pwp-flag": 1, "pwp-flag-head": 1}),
    "timeline": ("last-match", "sr", _click("#lm-tab-graph"), {}),
    "crown": ("last-match", "sr", _click("#lm-tab-build"), {}),
    "home": ("home", "sr", None, {"spark-line": 1, "spark-dot": 1}),
    "radar": ("champ-select", "sr", _radar,
              {"gpi-area": 1, "gpi-dot": 8, "gpi-ref-area": 1, "gpi-match-dot": 8,
               "gpi-spoke": 8}),
    "threats": ("active-match", "aram", _threats, {}),
    "overlay": ("active-match", "sr", _threats, {"og-arc": 2, "og-track": 3}),
    "planted": ("home", "sr", _planted, {"ps-dial-track": 1, "ps-dial-fill": 1}),
    "curves": (None, None, None, {"spk-ally": 1, "spk-enemy": 1, "dsw-line": 1}),
}

# A pale tint under a line that is itself checked.
_TINTS = ["pwp-area", "spark-area", "lm-tl-spark-area"]

_READ = r"""(tints) => {
  const cv = document.createElement('canvas').getContext('2d', {willReadFrequently: true});
  const rgba = (c) => {
    cv.clearRect(0, 0, 1, 1);
    cv.fillStyle = c;
    cv.fillRect(0, 0, 1, 1);
    const d = cv.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const lum = (c) => {
    const f = c.slice(0, 3).map((v) => v / 255)
      .map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4));
    return 0.2126 * f[0] + 0.7152 * f[1] + 0.0722 * f[2];
  };
  const named = (n) => {
    const p = document.createElement('i');
    p.style.color = n;
    document.body.append(p);
    const got = rgba(getComputedStyle(p).color);
    p.remove();
    return got;
  };
  const canvas = named('Canvas');
  const behind = (e) => {
    for (let n = e.parentElement; n; n = n.parentElement) {
      const c = rgba(getComputedStyle(n).backgroundColor);
      if (c[3] > 0.99) return c;
    }
    return canvas;
  };
  const out = [];
  for (const e of document.querySelectorAll(
      'svg :is(path, line, polyline, polygon, circle, ellipse, rect)')) {
    const b = e.getBoundingClientRect();
    if (!e.checkVisibility({visibilityProperty: true}) || (b.width < 1 && b.height < 1)) continue;
    const c = getComputedStyle(e), cls = [...e.classList];
    if (cls.some((x) => tints.includes(x))) continue;
    const back = behind(e);
    let opacity = 1;
    for (let n = e; n; n = n.parentElement) opacity *= parseFloat(getComputedStyle(n).opacity);
    let best = 0;
    for (const k of ['stroke', 'fill']) {
      if (c[k] === 'none' || (k === 'fill' && /^(line|polyline)$/.test(e.tagName))) continue;
      if (k === 'stroke' && parseFloat(c.strokeWidth) === 0) continue;
      const ink = rgba(c[k]), a = ink[3] * opacity * parseFloat(c[`${k}Opacity`]);
      const seen = [0, 1, 2].map((i) => ink[i] * a + back[i] * (1 - a));
      const [hi, lo] = [lum(seen), lum(back)].sort((x, y) => y - x);
      best = Math.max(best, (hi + 0.05) / (lo + 0.05));
    }
    if (c.stroke === 'none' && c.fill === 'none') continue;
    const root = e.closest('svg:not(svg svg)');
    out.push({cls, tag: e.tagName, ratio: Math.round(best * 100) / 100,
              host: `${root.getAttribute('class') || ''} in ${root.parentElement.className}`,
              well: e.matches('.threat-donut:not(.threat-donut-empty, .threat-donut-loading)'
                + ' circle:first-child')});
  }
  return {out: out.filter((m) => !m.well), ink: named('CanvasText')};
}"""


def _page(pw_browser, mock_server, chart, forced="active"):
    view, mode, act, want = _CHARTS[chart]
    if chart == "curves":
        ctx, page = _open_curves(pw_browser, mock_server, 1920)
        return ctx, page, want
    case = f"marks-{chart}"
    _CASES[case] = (view, mode, act, [])
    try:
        ctx, page, _ = _open(pw_browser, mock_server, case, forced=forced,
                             extra="&overlay=1" if chart == "overlay" else "")
    finally:
        del _CASES[case]
    return ctx, page, want


def _force(page, palette):
    page.emulate_media(forced_colors="active", color_scheme=palette)
    page.wait_for_function("matchMedia('(forced-colors: active)').matches")
    assert page.evaluate(_SETTLED)


@pytest.mark.parametrize("palette", ["dark", "light"])
@pytest.mark.parametrize("chart", list(_CHARTS))
def test_every_mark_reaches_three_to_one(chart, palette, mock_server, pw_browser):
    ctx, page, want = _page(pw_browser, mock_server, chart)
    try:
        _force(page, palette)
        d = page.evaluate(_READ, _TINTS)
        assert (d["ink"][0] > 128) == (palette == "dark"), d["ink"]
        assert d["out"], "no mark on the page"
        for cls, n in want.items():
            assert sum(cls in m["cls"] for m in d["out"]) == n, (cls, n)
        pale = [m for m in d["out"] if m["ratio"] < 3]
        assert not pale, pale
    finally:
        ctx.close()


_PAINT = """(sels) => Object.fromEntries(sels.map((s) => {
  const e = document.querySelector(s);
  if (!e) return [s, null];
  const c = getComputedStyle(e);
  return [s, {dash: c.strokeDasharray, fill: c.fill, stroke: c.stroke}];
}))"""


@pytest.mark.parametrize(("chart", "solid", "dashed"), [
    ("flow", ".pf-line-win", ".pf-line-loss"),
    ("opscore", ".op-line-win", ".op-line-loss"),
    ("curves", ".spk-ally", ".spk-enemy"),
])
def test_two_lines_differ_without_hue(chart, solid, dashed, mock_server, pw_browser):
    ctx, page, _ = _page(pw_browser, mock_server, chart)
    try:
        _force(page, "light")
        got = page.evaluate(_PAINT, [solid, dashed])
        assert got[solid]["stroke"] == got[dashed]["stroke"]
        assert got[solid]["dash"] == "none"
        assert got[dashed]["dash"] != "none"
    finally:
        ctx.close()


def test_a_swing_for_us_is_filled_and_one_against_us_hollow(mock_server, pw_browser):
    ctx, page, _ = _page(pw_browser, mock_server, "winprob")
    try:
        _force(page, "light")
        got = page.evaluate(_PAINT, [".pwp-dot-pos", ".pwp-dot-neg"])
        assert got[".pwp-dot-pos"]["fill"] == got[".pwp-dot-pos"]["stroke"]
        assert got[".pwp-dot-neg"]["stroke"] == got[".pwp-dot-pos"]["stroke"]
        assert got[".pwp-dot-neg"]["fill"] == "rgb(255, 255, 255)"
    finally:
        ctx.close()


def _swatch(page, item):
    """Dark share of the painted swatch, and how many runs of ink it has."""
    box = page.locator(item).evaluate("""(e) => {
      e.scrollIntoView({block: 'center', behavior: 'instant'});
      const b = e.getBoundingClientRect();
      return {x: b.left, y: b.top, width: 18, height: b.height}; }""")
    im = Image.open(io.BytesIO(page.screenshot(clip=box, animations="disabled"))).convert("L")
    w, h = im.size
    row = max(([im.getpixel((x, y)) < 100 for x in range(w)] for y in range(h)), key=sum)
    runs = sum(1 for i, on in enumerate(row) if on and (i == 0 or not row[i - 1]))
    return sum(row) / w, runs


@pytest.mark.parametrize(("chart", "win", "loss"), [
    ("flow", ".pf-legend-item.pf-win", ".pf-legend-item.pf-loss"),
    ("opscore", ".op-legend-item.op-win", ".op-legend-item.op-loss"),
])
def test_a_legend_swatch_looks_like_its_line(chart, win, loss, mock_server, pw_browser):
    ctx, page, _ = _page(pw_browser, mock_server, chart)
    try:
        _force(page, "light")
        share, runs = _swatch(page, win)
        assert share > 0.9 and runs == 1, (share, runs)
        share, runs = _swatch(page, loss)
        assert 0.4 < share < 0.85 and runs >= 2, (share, runs)
    finally:
        ctx.close()


def test_the_win_probability_swatches_have_an_edge(mock_server, pw_browser):
    ctx, page, _ = _page(pw_browser, mock_server, "winprob")
    try:
        _force(page, "light")
        for item in (".pwp-ally", ".pwp-enemy"):
            got = page.locator(item).evaluate("""(e) => {
              const c = getComputedStyle(e, '::before');
              return [c.outlineStyle, c.outlineWidth, c.outlineColor]; }""")
            assert got == ["solid", "1px", "rgb(0, 0, 0)"], (item, got)
    finally:
        ctx.close()


# chart: {mark: (property, the token its own stylesheet or panel names)}
_NORMAL = {
    "flow": {".pf-line-win": ("stroke", "var(--signal-good)"),
             ".pf-line-loss": ("stroke", "var(--signal-bad)"),
             ".pf-axis": ("stroke", "var(--border-soft)")},
    "opscore": {".op-line-win": ("stroke", "var(--signal-good)"),
                ".op-line-loss": ("stroke", "var(--signal-bad)")},
    "winprob": {".pwp-line": ("stroke", "var(--signal-info)"),
                ".pwp-dot-pos": ("fill", "var(--signal-good)"),
                ".pwp-dot-neg": ("fill", "var(--signal-bad)"),
                ".pwp-flag": ("stroke", "var(--accent-2)")},
    "home": {".spark-line": ("stroke", "var(--accent-2)"),
             ".spark-dot": ("fill", "var(--accent)")},
    "radar": {".gpi-dot": ("fill", "var(--text)"),
              ".gpi-match-dot": ("stroke", "var(--surface)"),
              ".gpi-ring": ("stroke", "var(--border)")},
    "overlay": {".og-baron .og-arc": ("stroke", "rgb(var(--ovx-gold, 200, 170, 110))")},
    "planted": {".ps-dial-track": ("stroke", "var(--border)")},
    "curves": {".spk-ally": ("stroke", "rgb(var(--data-ally))"),
               ".spk-enemy": ("stroke", "rgb(var(--data-enemy))"),
               ".dsw-line": ("stroke", "rgb(var(--data-ally))")},
}


@pytest.mark.parametrize("chart", list(_NORMAL))
def test_nothing_changes_outside_high_contrast(chart, mock_server, pw_browser):
    ctx, page, _ = _page(pw_browser, mock_server, chart, forced="none")
    try:
        bad = page.evaluate("""(marks) => {
          const out = [];
          for (const [sel, [prop, token]] of Object.entries(marks)) {
            const e = document.querySelector(sel);
            if (!e) { out.push([sel, 'missing']); continue; }
            const p = document.createElement('i');
            p.style.color = token;
            e.closest('svg:not(svg svg)').parentElement.append(p);
            const want = getComputedStyle(p).color;
            p.remove();
            const got = getComputedStyle(e)[prop];
            if (got !== want) out.push([sel, got, want]);
          }
          const lines = '.pf-line, .op-line, .spk-ally, .spk-enemy';
          for (const e of document.querySelectorAll(lines)) {
            if (getComputedStyle(e).strokeDasharray !== 'none') out.push([e.className.baseVal, 'dashed']);
          }
          for (const e of document.querySelectorAll('.threat-donut svg')) {
            const c = getComputedStyle(e).backgroundColor;
            if (c !== 'rgba(0, 0, 0, 0)') out.push(['donut', c]);
          }
          return out;
        }""", _NORMAL[chart])
        assert not bad, bad
    finally:
        ctx.close()
