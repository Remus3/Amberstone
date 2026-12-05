"""
tests/snapshot_panels/test_champ_select_arena_empty_icon_s144u700.py
S144-U-700 (s144 uiux): in the Arena champ select, an enemy sub-team's
unpicked slot draws its "?" placeholder centred in the 32 px icon box and
whole, and a picked slot's portrait fills that box with nothing clipped.
Rendered by web/js/panels/champ_select.js _csvRenderEnemiesArena
(`<div class="csv-arena-cell-icon">?</div>`), styled by
web/css/panels/champ_select_view.css `.csv-arena-cell-icon`.

MEASURED headless before the fix (/?ui_mock=1&mode=arena#champ-select,
the served fixture: 5 enemy sub-teams of 2 picks each, padded to 3 cells,
so 5 empty slots), the same at 1920x920, 1366x640 and 920x1280:
- the "?" inherited the champ-select column's 27 px with a 32.4 px line
  box, in a block box whose content area is 30 x 30, so it sat in the
  top-left corner (glyph box x 1 - 14.5, y 0 - 33 of 32) and its line box
  was clipped (scrollHeight 32 > clientHeight 30);
- every picked portrait sat on an inline baseline, so the box scrolled
  37 px of content in 30 (the strut's descender gap, clipped).
The sibling me + teammates placeholder (.csv-duo-cell-icon) already
centres its "?" with display:flex, so the two halves of one pane drew the
same empty state two ways.

RULING: the icon box centres its content (flex, both axes), the "?"
takes --fs-sm (18 px, on the v2.1 scale, above the --fs-xs floor) at
line-height 1 so it fits the 30 px content box, and it keeps the
S144-U-271 colour (it inherits the empty cell's --text-dim, the same tone
as the slot's "-" name). Fixture values are the served ui_mock file; no
game data.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1366, 640), (920, 1280), (380, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "champ_select_arena.json")

_READ = """() => {
  const out = [];
  for (const icon of document.querySelectorAll(
      '#csv-enemies-list .csv-arena-cell-icon')) {
    const cell = icon.closest('.csv-arena-cell');
    const r = icon.getBoundingClientRect();
    const cs = getComputedStyle(icon);
    // The content box (inside the 1 px border).
    const cx = r.left + icon.clientLeft, cy = r.top + icon.clientTop;
    const box = {l: cx, t: cy, w: icon.clientWidth, h: icon.clientHeight};
    let glyph = null;
    const txt = [...icon.childNodes].filter(
      (n) => n.nodeType === 3 && n.textContent.trim());
    if (txt.length) {
      const rng = document.createRange();
      rng.selectNodeContents(txt[0]);
      const g = rng.getBoundingClientRect();
      glyph = {l: g.left, t: g.top, w: g.width, h: g.height};
    }
    const img = icon.querySelector('img');
    let im = null;
    if (img && getComputedStyle(img).display !== 'none') {
      const g = img.getBoundingClientRect();
      im = {l: g.left, t: g.top, w: g.width, h: g.height};
    }
    const name = cell.querySelector('.csv-arena-cell-name');
    out.push({
      empty: cell.classList.contains('is-empty'),
      text: icon.textContent.trim(),
      fs: parseFloat(cs.fontSize), color: cs.color,
      nameText: name ? name.textContent : null,
      nameColor: name ? getComputedStyle(name).color : null,
      sw: icon.scrollWidth, cw: icon.clientWidth,
      sh: icon.scrollHeight, ch: icon.clientHeight,
      box, glyph, img: im,
    });
  }
  return out;
}"""


def _served_empty_slots():
    cs = json.loads(_FIXTURE.read_text(encoding="utf-8"))["champ_select"]
    others = [t for t in cs["arena_teams"] if not t["is_me"]][:5]
    filled = sum(1 for t in others for c in t["cells"][:3]
                 if c.get("championId"))
    return 5 * 3 - filled


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, vp):
    if vp in measured:
        return measured[vp]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#csv-enemies-list .csv-arena-cell').length === 15",
            timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    measured[vp] = got
    return got


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_empty_slot_question_mark_is_centred_and_whole(
        measured, mock_server, pw_browser, vp):
    got = _get(measured, mock_server, pw_browser, vp)
    empty = [c for c in got if c["empty"]]
    # Anchor: the served fixture's empty slots painted (an empty read
    # would pass), each a "?" icon over a "-" name.
    want = _served_empty_slots()
    assert want == 5, want
    assert len(empty) == want, got
    for c in empty:
        assert c["text"] == "?" and c["nameText"] == "-", (vp, c)
        assert c["glyph"] is not None, (vp, c)
        b, g = c["box"], c["glyph"]
        assert b["w"] == 30 and b["h"] == 30, (vp, c)
        # Whole: nothing scrolls inside the clipping box.
        assert c["sh"] <= c["ch"] and c["sw"] <= c["cw"], (vp, c)
        # Centred on both axes, within 1 px.
        dx = (g["l"] + g["w"] / 2) - (b["l"] + b["w"] / 2)
        dy = (g["t"] + g["h"] / 2) - (b["t"] + b["h"] / 2)
        assert abs(dx) <= 1 and abs(dy) <= 1, (vp, round(dx, 2),
                                               round(dy, 2), c)
        # The glyph box sits inside the content box.
        assert g["t"] >= b["t"] - 0.5, (vp, c)
        assert g["t"] + g["h"] <= b["t"] + b["h"] + 0.5, (vp, c)


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_empty_slot_question_mark_size_and_tone(
        measured, mock_server, pw_browser, vp):
    # TYPOGRAPHY: --fs-sm (18 px), above the 16 px --fs-xs floor; the
    # S144-U-271 tone holds (the "?" is the slot's "-" name colour,
    # --text-dim).
    got = _get(measured, mock_server, pw_browser, vp)
    empty = [c for c in got if c["empty"]]
    assert empty, got
    for c in empty:
        assert c["fs"] == 18, (vp, c)
        assert c["color"] == c["nameColor"], (vp, c)


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_picked_portrait_fills_the_icon_box(
        measured, mock_server, pw_browser, vp):
    got = _get(measured, mock_server, pw_browser, vp)
    picked = [c for c in got if not c["empty"]]
    assert len(picked) == 15 - _served_empty_slots(), got
    for c in picked:
        # Nothing scrolls (37 in 30 before: the inline strut's gap).
        assert c["sh"] <= c["ch"] and c["sw"] <= c["cw"], (vp, c)
        im, b = c["img"], c["box"]
        if im is None:
            continue
        for k in ("l", "t", "w", "h"):
            assert abs(im[k] - b[k]) <= 0.5, (vp, k, c)
