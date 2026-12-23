"""
tests/snapshot_panels/test_svg_text_in_high_contrast_s144u1061.py
The words drawn inside a chart are readable in Windows High Contrast (s144
lane uiux, S144-U-1061).

The browser repaints HTML text in the system text colour there, but leaves SVG
text alone. The chart labels kept the theme's dim fill while the page turned
white: 2.34:1 on three charts, 1.20:1 on the skill radar, and 2.03:1 on the "?"
of an empty threat ring (1.00:1, white on white, in the overlay).

Contract: with forced colors on, every SVG word is painted in the system text
colour, in a dark and in a light palette. With forced colors off each keeps
the fill its own panel gives it.
"""
import io

import pytest

from tests.snapshot_panels.test_focus_ring_in_high_contrast_s144u1045 import _SETTLED
from tests.snapshot_panels.test_player_gpi_view import _GPI_STUB
from tests.snapshot_panels.test_selected_state_in_high_contrast_s144u1047 import (
    _CASES,
    _bi,
    _click,
    _open,
)

Image = pytest.importorskip("PIL.Image")


def _gpi(page):
    """No ui_mock page shows the radar, so it is drawn from the stub profile."""
    page.evaluate(_GPI_STUB)
    page.evaluate("""async () => {
      let mount = document.getElementById('player-gpi-panel');
      if (!mount) {
        mount = document.createElement('section');
        mount.id = 'player-gpi-panel';
        mount.className = 'player-gpi';
        document.querySelector(
          '#view-champ-select .csv-card-suggestions .csv-card-body').append(mount);
      }
      const m = await import('/js/panels/player_gpi.js');
      m._resetPlayerGpi();
      m.showPlayerGpi('sr', 'player-gpi-panel');
    }""")
    page.wait_for_selector("#player-gpi-panel .gpi-axis-score", timeout=10_000)


def _threats(page):
    """The "?" tiles stand once every damage-mix fetch has failed. The overlay
    leaves the strip out of a short window, so this one is 1080 px tall."""
    page.set_viewport_size({"width": 1920, "height": 1080})
    page.wait_for_function("""() => {
      const up = (s) => [...document.querySelectorAll(s)]
        .filter((e) => e.checkVisibility()).length;
      return up('.threat-donut-empty text') === 5 && !up('.threat-donut-loading');
    }""", timeout=10_000)


# name: (view, mode, what to open first, {class: how many are on screen})
_CHARTS = {
    "flow": ("build-insights", "sr", _bi("flow"), {"pf-ylab": 3, "pf-xlab": 2}),
    "opscore": ("build-insights", "sr", _bi("opscore"), {"op-ylab": 3, "op-xlab": 2}),
    "winprob": ("last-match", "sr",
                _click("#lm-tabbed-section .lm-tab[data-tab='ai-analysis']"),
                {"pwp-ylab": 3, "pwp-xlab": 2}),
    "threats": ("active-match", "aram", _threats, {"threat-donut-sigil": 5}),
    "overlay-threats": ("active-match", "sr", _threats, {"threat-donut-sigil": 5}),
    "radar": ("champ-select", "sr", _gpi, {"gpi-axis-label": 8, "gpi-axis-score": 8}),
}

_READ = r"""() => {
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
  const page = named('Canvas');
  const out = [];
  for (const t of document.querySelectorAll('svg text')) {
    const b = t.getBoundingClientRect();
    if (!t.checkVisibility({visibilityProperty: true}) || b.width < 1) continue;
    const c = getComputedStyle(t), ink = rgba(c.fill);
    let shown = ink[3] * parseFloat(c.fillOpacity);
    for (let n = t; n; n = n.parentElement) shown *= parseFloat(getComputedStyle(n).opacity);
    const seen = [0, 1, 2].map((i) => ink[i] * shown + page[i] * (1 - shown));
    const [hi, lo] = [lum(seen), lum(page)].sort((x, y) => y - x);
    out.push({cls: t.classList[0], text: t.textContent, fill: ink,
              ratio: (hi + 0.05) / (lo + 0.05)});
  }
  return {out, ink: named('CanvasText')};
}"""


def _page(pw_browser, mock_server, chart, forced):
    view, mode, act, want = _CHARTS[chart]
    case = f"svgtext-{chart}"
    _CASES[case] = (view, mode, act, [])
    try:
        ctx, page, _ = _open(pw_browser, mock_server, case, forced=forced,
                             extra="&overlay=1" if chart.startswith("overlay") else "")
    finally:
        del _CASES[case]
    return ctx, page, want


def _count(words):
    got = {}
    for w in words:
        got[w["cls"]] = got.get(w["cls"], 0) + 1
    return got


@pytest.mark.parametrize("palette", ["dark", "light"])
@pytest.mark.parametrize("chart", list(_CHARTS))
def test_every_chart_word_is_system_text(chart, palette, mock_server, pw_browser):
    ctx, page, want = _page(pw_browser, mock_server, chart, "active")
    try:
        page.emulate_media(forced_colors="active", color_scheme=palette)
        assert page.evaluate(_SETTLED)
        d = page.evaluate(_READ)
        # The palette really changed, so "light" does not test the dark one twice.
        assert (d["ink"][0] > 128) == (palette == "dark"), d["ink"]
        assert _count(d["out"]) == want
        bad = [w for w in d["out"] if w["fill"] != d["ink"] or w["ratio"] < 4.5]
        assert not bad, bad
    finally:
        ctx.close()


@pytest.mark.parametrize("chart", ["flow", "opscore", "winprob", "radar"])
def test_the_words_come_out_dark_on_a_light_page(chart, mock_server, pw_browser):
    """Read from the painted pixels: the letters' cores are black on white."""
    ctx, page, want = _page(pw_browser, mock_server, chart, "active")
    try:
        page.emulate_media(forced_colors="active", color_scheme="light")
        assert page.evaluate(_SETTLED)
        for cls in want:
            word = page.locator(f"svg text.{cls}").first
            word.scroll_into_view_if_needed()
            im = Image.open(io.BytesIO(page.screenshot(
                clip=word.bounding_box(), animations="disabled")))
            low, high = im.convert("L").getextrema()
            assert low < 60 and high > 240, (cls, low, high)
    finally:
        ctx.close()


@pytest.mark.parametrize("chart", list(_CHARTS))
def test_nothing_changes_outside_high_contrast(chart, mock_server, pw_browser):
    """Each word keeps the token its own stylesheet names."""
    ctx, page, want = _page(pw_browser, mock_server, chart, "none")
    try:
        token = {"radar": "var(--text)",
                 "overlay-threats": "rgba(var(--ovx-text), 0.75)"}.get(chart, "var(--text-dim)")
        got = page.evaluate("""([classes, token]) => {
          const p = document.createElement('i');
          p.style.color = token;
          document.body.append(p);
          const want = getComputedStyle(p).color;
          p.remove();
          return classes.flatMap((c) => [...document.querySelectorAll(`svg text.${c}`)])
            .map((t) => [getComputedStyle(t).fill, want]);
        }""", [list(want), token])
        assert len(got) >= sum(want.values())
        assert [g for g in got if g[0] != g[1]] == []
    finally:
        ctx.close()
