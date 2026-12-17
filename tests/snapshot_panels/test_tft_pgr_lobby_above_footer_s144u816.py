"""
tests/snapshot_panels/test_tft_pgr_lobby_above_footer_s144u816.py
S144-U-816 (s144 lane uiux, cycle 762): at the 1920x920 baseline the TFT
Post Game Review (#lm-tft, web/js/panels/last_match.js _renderTftLastMatch)
shows every Lobby row without a scroll: the last row ends above the footer,
and the Last Match view does not scroll.

MEASURED before the fix (headless Chromium, 1920x920, snapshot harness mock
server, ?ui_mock=1&mode=tft and &mode=tft_merged): the view's scroll box is
55..878 (the footer owns 878..920) and holds 867 px of content in 821, so
the 7th place row (867..886) was cut by the footer edge and the 8th
(888..907) sat wholly under it. The S144-U-293 pin measured the last row
against window.innerHeight (920), not against the box that clips it, so it
read "ends at 907 of 920" and passed.

A keyboard walk found it: Chromium makes a scrollable box a Tab stop, so
the overflowing view itself took focus as an unnamed stop between the card
and the footer. A view that fits takes no such stop.

Fix (web/css/panels/last_match.css): from 1440 px wide the Lobby list is
two columns, placements 1-4 down the left and 5-8 down the right
(grid-auto-flow: column). The DOM order stays 1st..8th, so a screen reader
and a copy read the standings in order. Below 1440 it stays one column
(the view scrolls there anyway). Rows still wrap rather than cut.

Pinned per payload (the recorded end-of-game card and the merged card):
  - at 1920x920 and 1920x1080 the view's scrollHeight fits its clientHeight
    and the last lobby row ends at or above the footer's top;
  - the lobby reads 1st..8th in DOM order, the first four in the left
    column and the last four in the right, each column top-aligned;
  - no lobby row is cut (scrollWidth <= clientWidth);
  - 25 Tab presses from the top never focus #view-last-match;
  - at 1280x720 the list is one column (the breakpoint holds).
"""
import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_SHEET = "*, *::before, *::after { transition: none !important; }"

_MEASURE = """async () => {
  await document.fonts.ready;
  const v = document.getElementById('view-last-match');
  const f = document.querySelector('body > footer') || document.querySelector('footer');
  const rows = [...document.querySelectorAll('#lm-tft .lm-tft-lobby > li')];
  return {
    sh: v.scrollHeight, ch: v.clientHeight,
    footerTop: f ? f.getBoundingClientRect().top : null,
    rows: rows.map((li) => {
      const r = li.getBoundingClientRect();
      return {text: li.textContent.trim(), left: Math.round(r.left),
              top: Math.round(r.top), bottom: r.bottom,
              cut: li.scrollWidth - li.clientWidth};
    }),
  };
}"""


def _open(mock_server, pw_browser, mode, vp):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport=vp)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "(() => { const h = document.getElementById('lm-tft');"
        " return !!(h && !h.hidden && h.querySelector('.lm-tft-place')"
        " && h.querySelectorAll('.lm-tft-lobby > li').length >= 8); })()",
        timeout=10_000,
    )
    page.add_style_tag(content=_SHEET)
    return ctx, page, errors


_ORD = ["1st", "2nd", "3rd", "4th", "5th", "6th", "7th", "8th"]


@pytest.mark.parametrize("mode", ["tft", "tft_merged"])
@pytest.mark.parametrize("h", [920, 1080])
def test_every_lobby_row_shows_above_the_footer_without_a_scroll(
        mode, h, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, mode,
                              {"width": 1920, "height": h})
    try:
        got = page.evaluate(_MEASURE)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    rows = got["rows"]
    assert [r["text"][:3] for r in rows] == _ORD, [r["text"] for r in rows]
    assert got["footerTop"] is not None
    assert got["sh"] <= got["ch"], (
        f"{mode} {h}: the view scrolls {got['sh'] - got['ch']} px")
    assert rows[-1]["bottom"] <= got["footerTop"], (
        f"{mode} {h}: the last lobby row ends at {rows[-1]['bottom']}, "
        f"below the footer top {got['footerTop']}")
    assert all(r["bottom"] <= got["footerTop"] for r in rows), rows
    assert [r for r in rows if r["cut"] > 0] == [], rows
    # Two columns, column-major: 1st-4th left, 5th-8th right, same tops.
    left, right = rows[:4], rows[4:]
    assert len({r["left"] for r in left}) == 1, left
    assert len({r["left"] for r in right}) == 1, right
    assert right[0]["left"] > left[0]["left"], rows
    assert left[0]["top"] == right[0]["top"], rows


@pytest.mark.parametrize("mode", ["tft", "tft_merged"])
def test_the_fitting_view_takes_no_tab_stop(mode, mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, mode,
                              {"width": 1920, "height": 920})
    try:
        stops = []
        page.mouse.click(5, 5)
        for _ in range(25):
            page.keyboard.press("Tab")
            stops.append(page.evaluate(
                "() => { const a = document.activeElement;"
                " return a ? (a.id || a.tagName) : ''; }"))
    finally:
        ctx.close()
    assert not errors, errors[:3]
    # Anchor: the walk did move through real controls.
    assert len(set(stops)) >= 3, stops
    assert "view-last-match" not in stops, stops


def test_one_column_below_the_breakpoint(mock_server, pw_browser):
    ctx, page, errors = _open(mock_server, pw_browser, "tft",
                              {"width": 1280, "height": 720})
    try:
        got = page.evaluate(_MEASURE)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    rows = got["rows"]
    assert [r["text"][:3] for r in rows] == _ORD, [r["text"] for r in rows]
    assert len({r["left"] for r in rows}) == 1, rows
    assert [r["top"] for r in rows] == sorted(r["top"] for r in rows), rows
    assert [r for r in rows if r["cut"] > 0] == [], rows
