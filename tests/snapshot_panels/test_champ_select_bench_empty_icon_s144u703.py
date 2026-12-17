"""
tests/snapshot_panels/test_champ_select_bench_empty_icon_s144u703.py
S144-U-703 (s144 uiux): in the ARAM champ select bench strip ("Bench .
click to swap" under MY PICK), a bench champion with no portrait URL draws
its "?" placeholder centred in the 48 px icon box and whole, in the same
tone as the other empty champion slots of the page; a cell with a portrait
still fills its box. Rendered by web/js/panels/champ_select.js
_csvRenderBench (`<div class="csv-bench-cell-icon">?</div>` when
_csChampImg returns ""), styled by web/css/panels/champ_select_view.css
`.csv-bench-cell-icon`.

The "?" path is reached when the bench carries a champion id the champion
index does not know (a champion newer than the cached DDragon index, or an
index that has not loaded): _csChampImg returns "" and the cell draws "?".
The served fixture's ten bench ids are all known, so this pin routes the
served fixture with two of them replaced by SYNTHETIC unknown ids (990001,
990002 - no real champion carries them); every other value is the served
ui_mock file. No game data.

MEASURED headless before the fix (/?ui_mock=1&mode=aram#champ-select):
see the S144-U-703 entry in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md.

RULING: the icon box centres its content (flex, both axes, the
.csv-duo-cell-icon / S144-U-700 .csv-arena-cell-icon precedent), the "?"
takes --fs-md (22 px, on the v2.1 scale; about half the 46 px content
box, the duo placeholder's 29 in 62 ratio) at line-height 1, and
--text-dim, the S144-U-271 / RM-1197 empty-slot tone.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio

_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _ROOT / "web" / "data" / "ui_mock" / "champ_select_aram.json"
_UNKNOWN = (990001, 990002)
_UNKNOWN_AT = (2, 7)
_VPS = [(1920, 920), (1366, 640), (920, 1280)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")

_READ = """() => {
  const probe = document.createElement('div');
  probe.style.color = 'var(--text-dim)';
  document.body.appendChild(probe);
  const dim = getComputedStyle(probe).color;
  probe.remove();
  const out = [];
  for (const icon of document.querySelectorAll(
      '#view-champ-select .csv-bench-cell-icon')) {
    const cell = icon.closest('.csv-bench-cell');
    const r = icon.getBoundingClientRect();
    const cs = getComputedStyle(icon);
    const box = {l: r.left + icon.clientLeft, t: r.top + icon.clientTop,
                 w: icon.clientWidth, h: icon.clientHeight};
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
    out.push({
      id: cell.dataset.benchId, text: icon.textContent.trim(),
      fs: parseFloat(cs.fontSize), color: cs.color, dim,
      sw: icon.scrollWidth, cw: icon.clientWidth,
      sh: icon.scrollHeight, ch: icon.clientHeight,
      box, glyph, img: im,
    });
  }
  return out;
}"""


def _doc():
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    bench = list(doc["champ_select"]["bench"])
    for i, cid in zip(_UNKNOWN_AT, _UNKNOWN):
        bench[i] = cid
    doc["champ_select"]["bench"] = bench
    return doc


@pytest.fixture(scope="module")
def measured():
    return {}


_CONTRAST = """async () => {
  await document.fonts.ready;
""" + _HELPERS + """
  const out = [];
  for (const icon of document.querySelectorAll(
      '#view-champ-select .csv-bench-cell-icon')) {
    if (icon.textContent.trim() !== '?') continue;
    let o = 1;
    for (let n = icon; n; n = n.parentElement)
      o *= parseFloat(getComputedStyle(n).opacity);
    const s = surface(icon);
    out.push([icon.closest('.csv-bench-cell').dataset.benchId,
              s ? over(rgba(getComputedStyle(icon).color), s) : null, s, o,
              parseFloat(getComputedStyle(icon).fontSize)]);
  }
  return out;
}"""


def _get(measured, mock_server, pw_browser, vp, theme=None):
    key = (vp, theme)
    if key in measured:
        return measured[key]
    body = json.dumps(_doc())
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/champ_select_aram.json*",
        lambda r: r.fulfill(status=200, body=body,
                            content_type="application/json"),
    )
    page.route("**/api/lcu-cmd*",
               lambda r: r.fulfill(status=200, body='{"ok": true}',
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        qs = f"&theme={theme}" if theme else ""
        page.goto(mock_server.url
                  + f"/?ui_mock=1&mode=aram{qs}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => document.querySelectorAll("
            "'#view-champ-select .csv-bench-cell').length === 10",
            timeout=12_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        page.wait_for_timeout(200)
        if theme:
            assert page.evaluate(
                "document.documentElement.dataset.theme || 'hextech'"
            ) == theme, f"booted on the wrong theme, not {theme}"
        got = page.evaluate(_CONTRAST if theme else _READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    measured[key] = got
    return got


def test_fixture_anchor():
    """The served bench is ten known ids; the pin swaps in two unknowns."""
    served = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    bench = served["champ_select"]["bench"]
    assert len(bench) == 10 and all(int(c) > 0 for c in bench), bench
    assert not set(_UNKNOWN) & {int(c) for c in bench}
    dd = json.loads((_ROOT / "data" / "meta" / "ddragon_champions.json")
                    .read_text(encoding="utf-8"))["data"]
    keys = {int(v["key"]) for v in dd.values()}
    assert not set(_UNKNOWN) & keys


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_unknown_bench_champ_question_mark_is_centred_and_whole(
        measured, mock_server, pw_browser, vp):
    got = _get(measured, mock_server, pw_browser, vp)
    empty = [c for c in got if c["text"] == "?"]
    # Anchor: exactly the two synthetic ids painted "?" (an empty read
    # would pass).
    assert sorted(c["id"] for c in empty) == sorted(
        str(c) for c in _UNKNOWN), got
    for c in empty:
        assert c["glyph"] is not None and c["img"] is None, (vp, c)
        b, g = c["box"], c["glyph"]
        assert b["w"] == 46 and b["h"] == 46, (vp, c)
        # Whole: nothing scrolls inside the clipping box.
        assert c["sh"] <= c["ch"] and c["sw"] <= c["cw"], (vp, c)
        # Centred on both axes, within 1 px.
        dx = (g["l"] + g["w"] / 2) - (b["l"] + b["w"] / 2)
        dy = (g["t"] + g["h"] / 2) - (b["t"] + b["h"] / 2)
        assert abs(dx) <= 1 and abs(dy) <= 1, (vp, round(dx, 2),
                                               round(dy, 2), c)
        assert g["t"] >= b["t"] - 0.5, (vp, c)
        assert g["t"] + g["h"] <= b["t"] + b["h"] + 0.5, (vp, c)


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_unknown_bench_champ_question_mark_size_and_tone(
        measured, mock_server, pw_browser, vp):
    # TYPOGRAPHY: --fs-md (22 px), above the 16 px --fs-xs floor; tone
    # --text-dim (the S144-U-271 / RM-1197 empty-slot tone).
    got = _get(measured, mock_server, pw_browser, vp)
    empty = [c for c in got if c["text"] == "?"]
    assert len(empty) == len(_UNKNOWN), got
    for c in empty:
        assert c["fs"] == 22, (vp, c)
        assert c["color"] == c["dim"], (vp, c)


@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_known_bench_portrait_fills_the_icon_box(
        measured, mock_server, pw_browser, vp):
    got = _get(measured, mock_server, pw_browser, vp)
    known = [c for c in got if c["text"] != "?"]
    assert len(known) == 10 - len(_UNKNOWN), got
    painted = 0
    for c in known:
        assert c["sh"] <= c["ch"] and c["sw"] <= c["cw"], (vp, c)
        im, b = c["img"], c["box"]
        if im is None:
            continue
        painted += 1
        for k in ("l", "t", "w", "h"):
            assert abs(im[k] - b[k]) <= 0.5, (vp, k, c)
    # The portrait branch is exercised (the mock serves a 1 px image).
    assert painted == len(known), (vp, known)


@pytest.mark.parametrize("theme", _THEMES)
def test_unknown_bench_champ_question_mark_reaches_aa_on_its_surface(
        measured, mock_server, pw_browser, theme):
    # The pair, not the token: the --text-dim "?" over the resolved
    # --surface-3 icon fill, at opacity 1, on every theme (WCAG 1.4.3,
    # 4.5:1 under 24 px).
    rows = _get(measured, mock_server, pw_browser, (1920, 920), theme)
    assert sorted(r[0] for r in rows) == sorted(str(c) for c in _UNKNOWN), rows
    for cid, fg, bg, opacity, size in rows:
        assert opacity == 1, (theme, cid, opacity)
        assert fg and bg, (theme, cid, "no resolved surface")
        assert size < 24, (theme, cid, size)
        r = _ratio(fg, bg)
        assert r >= 4.5, (theme, cid, round(r, 2))
