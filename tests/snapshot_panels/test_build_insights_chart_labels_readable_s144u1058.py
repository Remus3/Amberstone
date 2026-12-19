"""
tests/snapshot_panels/test_build_insights_chart_labels_readable_s144u1058.py
S144-U-1058 (s144 uiux): the axis labels of the Build Insights Game Flow and OP
Score charts are 16 px at every window width, and the plot stays tall enough to
read.

THE DEFECT. Each chart was one viewBox stretched to the pane, its labels and
lines with it. The labels were 3.9 px tall in a 320 px window, 7.3 px at 480
and 38.5 px at 1920, beside a 16 px legend; the plot was 52 px tall at 320.

THE FIX. The curve plots in a box that stretches, and the labels stand outside
it at fixed places around it, so nothing scales them. Lines keep their width
with vector-effect: non-scaling-stroke.

Values come from the ui_mock fixtures; the long-label case changes only their
amounts.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web/data/ui_mock"
_TABS = {"flow": "pf", "opscore": "op"}
_WIDTHS = [1920, 1366, 923, 722, 480, 360, 320]

# WCAG 1.4.12 text spacing.
_SPACED = ("* { letter-spacing: 0.12em !important;"
           " word-spacing: 0.16em !important; line-height: 1.5 !important; }")

_SETTLE = """async () => {
  await document.fonts.ready;
  for (let i = 0; i < 3; i++) await new Promise(r => requestAnimationFrame(r));
}"""

_READ = r"""(p) => {
  const svg = document.querySelector(`.${p}-svg`);
  const card = svg.closest(`.${p}-chart`);
  const c = card.getBoundingClientRect();
  const rel = (r) => [r.left - c.left, r.top - c.top,
                      r.right - c.left, r.bottom - c.top];
  const corner = (el, a, b) => {
    const m = el.getScreenCTM(), q = new DOMPoint(
      el[a].baseVal.value, el[b].baseVal.value).matrixTransform(m);
    return [q.x - c.left, q.y - c.top];
  };
  const axes = [...svg.querySelectorAll(`.${p}-axis`)];
  const labels = [...svg.querySelectorAll(`.${p}-ylab, .${p}-xlab`)].map(t => {
    const m = t.getScreenCTM(), fs = parseFloat(getComputedStyle(t).fontSize);
    return {text: t.textContent, y: t.classList.contains(`${p}-ylab`),
            size: [fs * m.a, fs * m.d], box: rel(t.getBoundingClientRect())};
  });
  const lines = [...svg.querySelectorAll('line, polyline')].map(el => {
    const cs = getComputedStyle(el), m = el.getScreenCTM();
    const fixed = cs.vectorEffect === 'non-scaling-stroke';
    const w = parseFloat(cs.strokeWidth);
    return {cls: el.getAttribute('class'),
            px: fixed ? [w, w] : [w * m.a, w * m.d]};
  });
  const win = svg.querySelector(`.${p}-line-win`);
  const ctm = win.getScreenCTM();
  const pts = [...win.points].map(q => {
    const s = q.matrixTransform(ctm);
    return [s.x - c.left, s.y - c.top];
  });
  const doc = document.scrollingElement;
  return {card: [c.width, c.height], labels, lines, pts,
          plot: [...corner(axes[0], 'x1', 'y1'), ...corner(axes[1], 'x2', 'y2')],
          legend: parseFloat(getComputedStyle(
            document.querySelector(`.${p}-legend-item`)).fontSize),
          sideways: doc.scrollWidth - doc.clientWidth};
}"""


def _open(mock_server, pw_browser, width, tab, *, css=None, body=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": width, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    if body is not None:
        page.route("**/data/ui_mock/perf_curve.json", lambda r: r.fulfill(
            status=200, content_type="application/json", body=json.dumps(body)))
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.click(f'#bi-tabs [data-bi-tab="{tab}"]')
    page.wait_for_selector(f".{_TABS[tab]}-svg", timeout=10_000)
    if css:
        page.add_style_tag(content=css)
    page.evaluate(_SETTLE)
    return ctx, page


def _crossing(a, b):
    return (min(a[2], b[2]) - max(a[0], b[0]) > 0.5
            and min(a[3], b[3]) - max(a[1], b[1]) > 0.5)


def _check(d, where):
    assert len(d["labels"]) == 5, f"{where}: {d['labels']}"
    for lab in d["labels"]:
        for px in lab["size"]:
            assert abs(px - 16) <= 0.1, f"{where}: {lab['text']} is {px:.1f} px"
        box = lab["box"]
        assert (box[0] >= 0 and box[1] >= 0 and box[2] <= d["card"][0]
                and box[3] <= d["card"][1]), f"{where}: {lab} leaves the card"
        if lab["y"]:
            assert box[2] <= d["plot"][0], f"{where}: {lab} is over the plot"
        else:
            assert box[1] >= d["plot"][3], f"{where}: {lab} is over the plot"
    for i, a in enumerate(d["labels"]):
        for b in d["labels"][i + 1:]:
            assert not _crossing(a["box"], b["box"]), f"{where}: {a} over {b}"
    assert d["legend"] == 16
    assert d["plot"][3] - d["plot"][1] >= 139, f"{where}: plot {d['plot']}"
    assert d["sideways"] <= 0, where


def _check_lines(d, where):
    assert {ln["cls"].split()[-1].split("-")[-1] for ln in d["lines"]} == {
        "axis", "grid", "loss", "win"}, d["lines"]
    for ln in d["lines"]:
        want = 3 if "-line" in ln["cls"] else 1
        for px in ln["px"]:
            assert abs(px - want) <= 0.05, f"{where}: {ln}"


@pytest.mark.parametrize("tab", _TABS)
@pytest.mark.parametrize("width", _WIDTHS)
def test_labels_are_16_px_whole_and_clear_of_the_plot(
        mock_server, pw_browser, width, tab):
    ctx, page = _open(mock_server, pw_browser, width, tab)
    try:
        d = page.evaluate(_READ, _TABS[tab])
    finally:
        ctx.close()
    _check(d, f"{width} {tab}")
    _check_lines(d, f"{width} {tab}")


@pytest.mark.parametrize("tab", _TABS)
@pytest.mark.parametrize("width", [480, 320])
def test_labels_fit_with_wide_text_spacing(mock_server, pw_browser, width, tab):
    ctx, page = _open(mock_server, pw_browser, width, tab, css=_SPACED)
    try:
        d = page.evaluate(_READ, _TABS[tab])
    finally:
        ctx.close()
    _check(d, f"{width} {tab} spaced")


def test_a_six_character_amount_fits(mock_server, pw_browser):
    body = json.loads((_MOCK / "perf_curve.json").read_text(encoding="ascii"))
    for row in body["minutes"]:
        for k in ("win_avg", "loss_avg"):
            if row[k] is not None:
                row[k] = row[k] * 5
    ctx, page = _open(mock_server, pw_browser, 320, "flow", body=body)
    try:
        d = page.evaluate(_READ, "pf")
    finally:
        ctx.close()
    assert d["labels"][0]["text"] == "125.0k"
    _check(d, "320 flow 125.0k")


@pytest.mark.parametrize("tab", _TABS)
def test_a_resize_matches_a_fresh_page(mock_server, pw_browser, tab):
    ctx, page = _open(mock_server, pw_browser, 1920, tab)
    try:
        page.set_viewport_size({"width": 480, "height": 920})
        page.evaluate(_SETTLE)
        moved = page.evaluate(_READ, _TABS[tab])
    finally:
        ctx.close()
    ctx, page = _open(mock_server, pw_browser, 480, tab)
    try:
        fresh = page.evaluate(_READ, _TABS[tab])
    finally:
        ctx.close()
    assert moved == fresh


@pytest.mark.parametrize("tab", _TABS)
@pytest.mark.parametrize("width", [1920, 320])
def test_the_curve_is_drawn_at_its_values(mock_server, pw_browser, width, tab):
    """Each win point sits where its minute and value fall between the labels."""
    name = "perf_curve.json" if tab == "flow" else "op_score.json"
    rows = json.loads((_MOCK / name).read_text(encoding="ascii"))["minutes"]
    last = max(r["minute"] for r in rows)
    top = 100 if tab == "opscore" else max(
        r[k] for r in rows for k in ("win_avg", "loss_avg") if r[k] is not None)
    ctx, page = _open(mock_server, pw_browser, width, tab)
    try:
        d = page.evaluate(_READ, _TABS[tab])
    finally:
        ctx.close()
    left, up, right, down = d["plot"]
    want = [(left + (right - left) * r["minute"] / last,
             down - (down - up) * r["win_avg"] / top)
            for r in rows if r["win_avg"] is not None]
    assert len(want) == len(d["pts"]) > 10
    for (wx, wy), (x, y) in zip(want, d["pts"], strict=True):
        assert abs(wx - x) <= 0.5 and abs(wy - y) <= 0.5, (wx, wy, x, y)
    mids = {lab["text"]: (lab["box"][1] + lab["box"][3]) / 2
            for lab in d["labels"] if lab["y"]}
    for text, y in zip(mids, (up, (up + down) / 2, down), strict=True):
        assert abs(mids[text] - y) <= 2, f"{text} is off its line: {mids[text]} {y}"


@pytest.mark.parametrize("tab", _TABS)
def test_a_screen_reader_hears_one_image(mock_server, pw_browser, tab):
    """The stretched plot inside the chart is not a second, unnamed image."""
    ctx, page = _open(mock_server, pw_browser, 1366, tab)
    try:
        snap = page.locator(f"#bi-{tab}-mount").aria_snapshot()
    finally:
        ctx.close()
    images = [ln.strip() for ln in snap.splitlines() if ln.strip().startswith("- img")]
    assert len(images) == 1 and "wins vs losses" in images[0], snap
