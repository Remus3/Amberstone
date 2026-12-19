"""
tests/snapshot_panels/test_pgr_winprob_shapes_true_s144u1060.py
S144-U-1060 (s144 uiux): the Post Game Review win probability chart keeps the
shape of its labels, dots and flag marks at every window width.

THE DEFECT. The chart was one viewBox stretched sideways to the card, with its
labels and marks inside. An 11 px label was drawn 32 px wide at 1920 and 3.6 px
wide at 320; a round swing dot was 23 x 8 px at 1920 and 2.6 x 8 at 320.

THE FIX. Only the curve's box stretches. The labels, the dots and the
"you flagged" marks are placed beside it by percentage, so nothing scales them.

Values come from the ui_mock fixture; the flag case adds only the press times.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = (Path(__file__).resolve().parents[2]
         / "web/data/ui_mock/pgr_winprob.json")
_WIDTHS = [1920, 1366, 923, 480, 320]
_FLAGS = [200, 1000, 99999]

# WCAG 1.4.12 text spacing.
_SPACED = ("* { letter-spacing: 0.12em !important;"
           " word-spacing: 0.16em !important; line-height: 1.5 !important; }")

_SETTLE = """async () => {
  await document.fonts.ready;
  for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
}"""

_READ = r"""() => {
  const chart = document.querySelector('#pgr-winprob-mount .pwp-chart');
  chart.scrollIntoView({block: 'center'});
  const svg = chart.querySelector('.pwp-svg');
  const card = chart.closest('.pwp-card').getBoundingClientRect();
  const c = chart.getBoundingClientRect();
  const rel = (r) => [r.left - c.left, r.top - c.top,
                      r.right - c.left, r.bottom - c.top];
  const at = (el, x, y) => {
    const q = new DOMPoint(x, y).matrixTransform(el.getScreenCTM());
    return [q.x - c.left, q.y - c.top];
  };
  const end = (el, n) => at(
    el, el[`x${n}`].baseVal.value, el[`y${n}`].baseVal.value);
  const hit = (x, y) => {
    const el = document.elementFromPoint(x + c.left, y + c.top);
    const t = el && el.closest('.pwp-dot, .pwp-flag-mark');
    return t ? t.querySelector('title').textContent : null;
  };
  const scale = (el) => { const m = el.getScreenCTM(); return [m.a, m.d]; };
  const axes = [...svg.querySelectorAll('.pwp-axis')];
  const line = svg.querySelector('.pwp-line');
  return {
    height: c.height,
    card: rel(card),
    plot: [...end(axes[0], 1), ...end(axes[1], 2)],
    labels: [...svg.querySelectorAll('.pwp-ylab, .pwp-xlab')].map(t => {
      const fs = parseFloat(getComputedStyle(t).fontSize);
      return {text: t.textContent, y: t.classList.contains('pwp-ylab'),
              size: scale(t).map(s => s * fs),
              box: rel(t.getBoundingClientRect())};
    }),
    legend: parseFloat(getComputedStyle(
      document.querySelector('.pwp-legend')).fontSize),
    pts: [...line.points].map(p => at(line, p.x, p.y)),
    strokes: [...svg.querySelectorAll('line, polyline')].map(el => {
      const cs = getComputedStyle(el), w = parseFloat(cs.strokeWidth);
      return {cls: el.getAttribute('class'),
              px: cs.vectorEffect === 'non-scaling-stroke'
                ? [w, w] : scale(el).map(s => s * w)};
    }),
    dots: [...svg.querySelectorAll('.pwp-dot')].map(d => {
      const [x, y] = at(d, d.cx.baseVal.value, d.cy.baseVal.value);
      return {title: d.querySelector('title').textContent, x, y,
              r: scale(d).map(s => s * d.r.baseVal.value), hit: hit(x, y)};
    }),
    flags: [...svg.querySelectorAll('.pwp-flag-mark')].map(g => {
      const ln = g.querySelector('.pwp-flag');
      const head = g.querySelector('.pwp-flag-head');
      const [x, top] = end(ln, 1), [x2, bottom] = end(ln, 2);
      const hs = [...head.points].map(p => at(head, p.x, p.y));
      const xs = hs.map(p => p[0]), ys = hs.map(p => p[1]);
      return {title: g.querySelector('title').textContent, x, x2, top, bottom,
              head: [Math.min(...xs), Math.min(...ys),
                     Math.max(...xs), Math.max(...ys)],
              hits: [-4, 0, 4].map(dx => hit(x + dx, top + 12))};
    }),
    sideways: document.scrollingElement.scrollWidth
      - document.scrollingElement.clientWidth};
}"""


def _mock():
    return json.loads(_MOCK.read_text(encoding="ascii"))


def _read(mock_server, pw_browser, width, *, css=None, flags=None, resize=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        if flags is not None:
            body = _mock()
            body["you_flagged"] = [
                {"game_time_s": t, "clock_s": t} for t in flags]
            page.route("**/data/ui_mock/pgr_winprob.json", lambda r: r.fulfill(
                status=200, content_type="application/json",
                body=json.dumps(body)))
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.click("#lm-tabbed-section .lm-tab[data-tab='ai-analysis']")
        page.wait_for_selector("#pgr-winprob-mount .pwp-svg", timeout=10_000)
        if css:
            page.add_style_tag(content=css)
        page.evaluate(_SETTLE)
        if resize:
            page.set_viewport_size({"width": resize, "height": 920})
            page.evaluate(_SETTLE)
        return page.evaluate(_READ)
    finally:
        ctx.close()


def _crossing(a, b):
    return (min(a[2], b[2]) - max(a[0], b[0]) > 0.5
            and min(a[3], b[3]) - max(a[1], b[1]) > 0.5)


def _check_labels(d, where):
    assert [lab["text"] for lab in d["labels"]] == [
        "100%", "50%", "0%", "0:00", "30:27"], where
    left, up, right, down = d["plot"]
    for lab in d["labels"]:
        for px in lab["size"]:
            assert abs(px - 16) <= 0.1, f"{where}: {lab['text']} is {px:.1f} px"
        box = lab["box"]
        assert box[0] >= d["card"][0] and box[2] <= d["card"][2], (where, lab)
        assert box[3] <= d["height"] + 0.5, f"{where}: {lab} is over the legend"
        if lab["y"]:
            assert box[2] <= left, f"{where}: {lab} is over the plot"
        else:
            assert box[1] >= down, f"{where}: {lab} is over the plot"
    for i, a in enumerate(d["labels"]):
        for b in d["labels"][i + 1:]:
            assert not _crossing(a["box"], b["box"]), f"{where}: {a} over {b}"
    for lab, y in zip(d["labels"][:3], (up, (up + down) / 2, down), strict=True):
        mid = (lab["box"][1] + lab["box"][3]) / 2
        assert abs(mid - y) <= 2, f"{where}: {lab} is off its line at {y}"
    assert d["legend"] == 16
    assert abs(d["height"] - 180) <= 0.5, f"{where}: {d['height']} px tall"
    assert d["sideways"] <= 0, where


def _spot(d, t, prob):
    left, up, right, down = d["plot"]
    last = max(e["game_time"] for e in _mock()["events"])
    return (left + (right - left) * min(t, last) / last,
            down - (down - up) * prob)


@pytest.mark.parametrize("width", _WIDTHS)
def test_labels_are_16_px_and_the_lines_keep_their_width(
        mock_server, pw_browser, width):
    d = _read(mock_server, pw_browser, width)
    _check_labels(d, width)
    assert [s["cls"] for s in d["strokes"]] == [
        "pwp-axis", "pwp-axis", "pwp-baseline", "pwp-line"]
    for s in d["strokes"]:
        want = 3 if s["cls"] == "pwp-line" else 1
        assert all(abs(px - want) <= 0.05 for px in s["px"]), f"{width}: {s}"


@pytest.mark.parametrize("width", _WIDTHS)
def test_dots_are_round_and_stand_on_their_minute_and_value(
        mock_server, pw_browser, width):
    """The operator's side won as team 100, so no value is mirrored."""
    d = _read(mock_server, pw_browser, width)
    tops = _mock()["top_phases"]
    assert len(d["dots"]) == len(tops) == 3
    for dot, row in zip(d["dots"], tops, strict=True):
        assert all(abs(r - 5) <= 0.05 for r in dot["r"]), f"{width}: {dot}"
        x, y = _spot(d, row["game_time"], row["prob_after"])
        assert abs(dot["x"] - x) <= 0.5 and abs(dot["y"] - y) <= 0.5, (dot, x, y)
        mins = f" {row['game_time'] // 60}:{row['game_time'] % 60:02d} "
        assert mins in dot["title"], dot
        assert dot["hit"] == dot["title"], f"{width}: hover finds {dot['hit']}"


@pytest.mark.parametrize("width", [1920, 320])
def test_the_curve_is_drawn_at_its_values(mock_server, pw_browser, width):
    d = _read(mock_server, pw_browser, width)
    evs = sorted(_mock()["events"], key=lambda e: e["game_time"])
    assert len(d["pts"]) == len(evs) > 10
    for (x, y), e in zip(d["pts"], evs, strict=True):
        wx, wy = _spot(d, e["game_time"], e["prob_after"])
        assert abs(wx - x) <= 0.5 and abs(wy - y) <= 0.5, (e, x, y)


@pytest.mark.parametrize("width", _WIDTHS)
def test_flag_marks_keep_their_shape_place_and_hover(
        mock_server, pw_browser, width):
    d = _read(mock_server, pw_browser, width, flags=_FLAGS)
    assert [f["title"] for f in d["flags"]] == [
        "you flagged 3:20", "you flagged 16:40", "you flagged 1666:39"]
    _, up, _, down = d["plot"]
    for flag, t in zip(d["flags"], _FLAGS, strict=True):
        x, _ = _spot(d, t, 0)
        assert abs(flag["x"] - x) <= 0.5 and abs(flag["x2"] - x) <= 0.5, flag
        assert abs(flag["top"] - up) <= 0.5 and abs(flag["bottom"] - down) <= 0.5
        want = [x - 4, up, x + 4, up + 6]
        assert all(abs(a - b) <= 0.5 for a, b in zip(
            flag["head"], want, strict=True)), f"{width}: {flag} {want}"
        assert flag["hits"] == [flag["title"]] * 3, f"{width}: {flag}"
    for s in d["strokes"]:
        if s["cls"] == "pwp-flag":
            assert all(abs(px - 1.5) <= 0.05 for px in s["px"]), f"{width}: {s}"
    # A swing dot stays above the marks.
    assert all(dot["hit"] == dot["title"] for dot in d["dots"]), d["dots"]


@pytest.mark.parametrize("width", [480, 320])
def test_labels_fit_with_wide_text_spacing(mock_server, pw_browser, width):
    _check_labels(_read(mock_server, pw_browser, width, css=_SPACED), width)


def test_a_resize_matches_a_fresh_page(mock_server, pw_browser):
    moved = _read(mock_server, pw_browser, 1920, flags=_FLAGS, resize=480)
    assert moved == _read(mock_server, pw_browser, 480, flags=_FLAGS)


def test_a_screen_reader_meets_no_unnamed_image(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1366, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.click("#lm-tabbed-section .lm-tab[data-tab='ai-analysis']")
        page.wait_for_selector("#pgr-winprob-mount .pwp-svg", timeout=10_000)
        snap = page.locator("#pgr-winprob-mount").aria_snapshot()
    finally:
        ctx.close()
    images = [ln.strip() for ln in snap.splitlines() if ln.strip().startswith("- img")]
    assert images and "win probability over game time" in images[0], snap
    assert all('"' in ln for ln in images), snap
