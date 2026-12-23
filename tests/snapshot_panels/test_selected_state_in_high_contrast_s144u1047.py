"""
tests/snapshot_panels/test_selected_state_in_high_contrast_s144u1047.py
The picked tab, row or cell is visible in Windows High Contrast (s144 lane
uiux, S144-U-1047).

Most picked states here are a fill, a border hue or a box-shadow. High
Contrast (forced-colors: active) paints every fill and border in the same
system colours and drops every box-shadow, so the picked control looked like
its neighbours.

Contract: with forced colors on, every picked control on screen draws a double
line inside its edge, in the system text colour, or in Highlight while it has
keyboard focus. No control that is not picked draws one, and no word sits
under it. With forced colors off nothing changes.
"""
import io
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_focus_ring_in_high_contrast_s144u1045 import _SETTLED

Image = pytest.importorskip("PIL.Image")

_ROOT = Path(__file__).resolve().parents[2]
_RUNES = _ROOT / "data" / "meta" / "ddragon_runes.json"

# Picked by ARIA, or by a class where a control can lack an ARIA state. The
# overlay launcher rows are left out: they paint "[x]" / "[ ]" in words.
_PICKED = (
    '[aria-selected="true"], [aria-pressed="true"]:not(.ovx-menu-toggle),'
    ' [aria-current]:not([aria-current="false"]),'
    ' .csv-summspell-cell.is-selected, .csv-build-row.selected,'
    ' .csv-build-path-row.is-active, .csv-augment-slot.is-active,'
    ' .cs-build-row.selected, .lobby-member-row.is-selected,'
    ' .lv-mc-row.is-selected, .ub-rp-rune.selected')


def _editor(page):
    page.fill("#ub-champion-input", "Tristana")
    page.dispatch_event("#ub-champion-input", "change")
    page.wait_for_selector(".ub-build-row", timeout=10_000)
    page.click("#ub-add-btn")
    page.click("#ub-rp-tabs > button[data-tree='Precision']")
    page.click("#ub-rp-sec-trees > button[data-tree='Sorcery']")
    page.click("#ub-rp-primary-rows .ub-rp-rune >> nth=0")


def _click(*selectors):
    def go(page):
        for s in selectors:
            page.click(s)
    return go


def _bi(tab):
    return _click(f"#bi-tabs .bi-tab[data-bi-tab='{tab}']")


# name: (view, mode, what to open first, controls that must be picked)
_CASES = {
    "home": ("home", "sr", None, [".home-mode-tab"]),
    "view-menu": ("home", "sr", _click("#view-trigger"), [".view-menu-item"]),
    "lobby": ("lobby", "sr", _click(".lobby-member-row[data-member-idx]"),
              [".lv-mc-tab", ".lobby-member-row"]),
    "lobby-modes": ("lobby", "sr", _click("#lv-mode-trigger"), [".lq-mode-item"]),
    "lobby-lanes": ("lobby", "sr", _click("#lv-lane-primary"), [".lobby-lane-popup-cell"]),
    "champ-select": ("champ-select", "sr", _click(".csv-summspell-edit"),
                     [".csv-build-row", ".csv-build-path-row", ".csv-summspell-cell"]),
    "champ-select-arena": ("champ-select", "arena", None, [".csv-augment-slot"]),
    "tft-comps": ("active-match", "tft", None, [".tcb-pick"]),
    "last-match": ("last-match", "sr", None, [".lm-tab"]),
    "history": ("history", "sr", _click(".history-session-row >> nth=0",
                                        ".history-filter-grade >> nth=0"),
                [".view-tab", ".history-filter-rbtn", ".history-filter-grade",
                 ".history-session-row"]),
    "user-builds": ("user-builds", "sr", _editor,
                    [".ub-rp-tab", ".ub-rp-sec-tab", ".ub-rp-rune", ".ub-sp-slot"]),
    "bi-items": ("build-insights", "sr", None, [".bi-tab"]),
    "bi-duration": ("build-insights", "sr", _bi("duration"), [".bi-tab", ".dw-mode-btn"]),
    "bi-opscore": ("build-insights", "sr", _bi("opscore"), [".bi-tab", ".op-mode-btn"]),
    "bi-bench": ("build-insights", "sr", _bi("bench"), [".bi-tab", ".cb-mode-btn"]),
    "settings": ("settings", "sr", None, [".pv-tab"]),
}

_LIST = """(sel) => {
  const vis = (e) => e.checkVisibility({opacityProperty: true, visibilityProperty: true})
    && e.getBoundingClientRect().width > 0;
  const out = [];
  let i = 0;
  for (const e of document.querySelectorAll(sel)) {
    if (!vis(e)) continue;
    e.dataset.guardPick = String(i++);
    out.push({who: e.tagName.toLowerCase() + '#' + e.id + '.' + e.className,
              classes: [...e.classList]});
  }
  return out;
}"""

_READ = """async (i) => {
  const e = document.querySelector(`[data-guard-pick="${i}"]`);
  e.scrollIntoView({block: 'center', inline: 'center', behavior: 'instant'});
  const raf = () => new Promise((r) => requestAnimationFrame(r));
  await raf(); await raf();
  const c = getComputedStyle(e), b = e.getBoundingClientRect();
  const ink = (name) => {
    const p = document.createElement('i');
    p.style.color = name;
    document.body.append(p);
    const got = getComputedStyle(p).color.match(/[0-9.]+/g).slice(0, 3).map(Number);
    p.remove();
    return got;
  };
  const band = parseFloat(c.outlineWidth);
  const under = [];
  const w = document.createTreeWalker(e, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    if (!n.data.trim() || !n.parentElement.checkVisibility()) continue;
    const r = document.createRange();
    r.selectNodeContents(n);
    for (const t of r.getClientRects()) {
      if (t.width < 2) continue;
      // Sideways by the glyph box; up and down by the middle of the line,
      // because a line box is taller than its letters.
      const mid = (t.top + t.bottom) / 2, half = parseFloat(getComputedStyle(n.parentElement).fontSize) * 0.36;
      if (t.left < b.left + band - 0.5 || t.right > b.right - band + 0.5
          || mid - half < b.top + band - 0.5 || mid + half > b.bottom - band + 0.5) {
        under.push([n.data.trim().slice(0, 24), t.left - b.left, b.right - t.right,
                    mid - half - b.top, b.bottom - mid - half]);
      }
    }
  }
  const top = document.elementFromPoint(b.left + b.width / 2, b.top + b.height / 2);
  return {covered: !top || !(e.contains(top) || top.contains(e)),
          borders: {top: parseFloat(c.borderTopWidth), bottom: parseFloat(c.borderBottomWidth),
                    left: parseFloat(c.borderLeftWidth), right: parseFloat(c.borderRightWidth)},
          style: c.outlineStyle, width: band, offset: parseFloat(c.outlineOffset), under,
          text: ink('CanvasText'), focus: ink('Highlight'),
          x: b.left, y: b.top, w: b.width, h: b.height, vw: innerWidth, vh: innerHeight};
}"""


def _open(pw_browser, mock_server, case, forced="active", extra=""):
    view, mode, act, want = _CASES[case]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920},
                                 forced_colors=forced, color_scheme="dark",
                                 reduced_motion="reduce")
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    runes = _RUNES.read_bytes()
    page.route("**/api/dictionary/runes", lambda r: r.fulfill(
        status=200, content_type="application/json", body=runes))
    page.route("**/api/lcu-cmd*", lambda r: r.fulfill(
        status=200, content_type="application/json", body='{"ok": false}'))
    page.goto(f"{mock_server.url}/?ui_mock=1&mode={mode}{extra}#{view}",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("(v) => document.body.dataset.view === v",
                           arg=view, timeout=10_000)
    assert page.evaluate(_SETTLED), f"{case} never settled"
    if act:
        act(page)
        assert page.evaluate(_SETTLED), f"{case} never settled after its clicks"
    return ctx, page, want


def _unmarked_edges(page, f, ink):
    """The edges that do not show line, gap, line in `ink`, with the shares
    read. Only the middle quarter is read, because some corners are round, and
    from 2 px outside, because a control can sit on a fraction of a pixel."""
    pad, depth = 2, 10
    x0, y0 = int(f["x"]) - pad, int(f["y"]) - pad
    x1, y1 = int(f["x"] + f["w"]) + pad + 1, int(f["y"] + f["h"]) + pad + 1
    cx0, cy0 = max(0, x0), max(0, y0)
    shot = page.screenshot(animations="disabled", clip={"x": cx0, "y": cy0, "width": min(f["vw"], x1) - cx0,
                                 "height": min(f["vh"], y1) - cy0})
    im = Image.open(io.BytesIO(shot)).convert("RGB")
    dx, dy = x0 - cx0, y0 - cy0
    w, h = x1 - x0, y1 - y0

    def hit(x, y):
        x, y = x + dx, y + dy
        return (0 <= x < im.width and 0 <= y < im.height
                and all(abs(a - b) <= 60 for a, b in zip(im.getpixel((x, y)), ink, strict=True)))

    cols, rows = range(w * 3 // 8, w - w * 3 // 8), range(h * 3 // 8, h - h * 3 // 8)
    at = range(depth)
    share = {
        "top": [sum(hit(i, d) for i in cols) / len(cols) for d in at],
        "bottom": [sum(hit(i, h - 1 - d) for i in cols) / len(cols) for d in at],
        "left": [sum(hit(d, i) for i in rows) / len(rows) for d in at],
        "right": [sum(hit(w - 1 - d, i) for i in rows) / len(rows) for d in at],
    }

    def marked(edge, s):
        if f["borders"][edge] >= 3:  # a wide border of its own fills the gap
            return any(min(s[i:i + 5]) >= 0.9 for i in range(depth - 4))
        return any(s[i] >= 0.9 and s[j] <= 0.5 and s[k] >= 0.9
                   for i in at for j in range(i + 1, depth)
                   for k in range(j + 1, min(depth, i + 6)))

    return {k: [round(v, 2) for v in s] for k, s in share.items() if not marked(k, s)}


@pytest.mark.parametrize("case", list(_CASES))
def test_every_picked_control_draws_its_mark(case, mock_server, pw_browser):
    ctx, page, want = _open(pw_browser, mock_server, case)
    try:
        page.evaluate("document.activeElement && document.activeElement.blur()")
        picked = page.evaluate(_LIST, _PICKED)
        have = {c for p in picked for c in p["classes"]}
        missing = [w for w in want if w[1:] not in have]
        assert not missing, f"nothing picked for {missing}: {picked}"
        bad = []
        for i, p in enumerate(picked):
            f = page.evaluate(_READ, i)
            if (f["style"], f["width"], f["offset"]) != ("double", 5, -5):
                bad.append((p["who"], f["style"], f["width"], f["offset"]))
                continue
            if f["under"]:
                bad.append((p["who"], "words under the mark", f["under"]))
            if f["covered"] and not any(w[1:] in p["classes"] for w in want):
                continue  # behind the open menu
            edges = _unmarked_edges(page, f, f["text"])
            if edges:
                bad.append((p["who"], edges))
        assert not bad, f"{len(bad)} of {len(picked)}: {bad}"
        stray = page.evaluate("""() => [...document.querySelectorAll('body *')]
          .filter((e) => !e.dataset.guardPick && e.checkVisibility()
            && getComputedStyle(e).outlineStyle === 'double')
          .map((e) => e.tagName + '.' + e.className)""")
        assert not stray, stray
    finally:
        ctx.close()


@pytest.mark.parametrize("case", ["home", "bi-items", "history"])
def test_a_picked_control_with_focus_keeps_the_mark_in_highlight(
        case, mock_server, pw_browser):
    ctx, page, want = _open(pw_browser, mock_server, case)
    try:
        page.keyboard.press("Shift")
        page.evaluate("""(sel) => document.querySelector(sel).focus()""",
                      f'{want[0]}:is([aria-selected="true"], [aria-pressed="true"])')
        page.evaluate("document.activeElement.dataset.guardPick = 'f'")
        f = page.evaluate(_READ, "f")
        assert (f["style"], f["width"]) == ("double", 5)
        assert f["text"] != f["focus"]
        edges = _unmarked_edges(page, f, f["focus"])
        assert not edges, edges
    finally:
        ctx.close()


def test_nothing_changes_outside_high_contrast(mock_server, pw_browser):
    ctx, page, _ = _open(pw_browser, mock_server, "history", forced="none")
    try:
        picked = page.evaluate(_LIST, _PICKED)
        assert len(picked) >= 3
        page.evaluate("document.activeElement.blur()")
        assert {page.evaluate(_READ, i)["style"] for i in range(len(picked))} <= {"none", "solid"}
    finally:
        ctx.close()


# A class the CSS styles as a state that is not a pick, and why.
_NOT_A_PICK = {
    "ib-aug-reco-block": "a panel that is live, not one of several",
    "bi-seg": "a confidence bar's segment", "pbw-seg": "a confidence bar's segment",
    "lm-tab-panel": "the pane the picked tab shows",
    "voice-toggle": "its text names the state, with two different speaker marks",
    "lq-auto-accept": "its second line says On or Off",
    "csv-pb-pick-icon": "no script writes it", "csv-pb-ban": "no script writes it",
    "history-match-row": "no script marks one as picked",
}
# Classes whose script also writes aria-selected / -pressed / -current.
_SAID_IN_ARIA = {
    "bi-tab", "cb-mode-btn", "csv-pb168-cell", "csv-pb168-pick", "csv-pb168-ban",
    "csv-rune-side-opt", "csv-augment-option", "dw-mode-btn", "view-menu-item",
    "view-tab", "lobby-lane-popup-cell", "lq-mode-item", "lv-mc-tab",
    "history-session-row", "history-filter-rbtn",
    "history-filter-grade", "ub-sp-slot", "ub-rp-tab", "ub-rp-sec-tab",
    "home-mode-tab", "lm-tab", "op-mode-btn", "ovset-seg-btn", "pf-mode-btn",
    "pf-metric-btn", "replay-match-row",
}


def test_every_picked_class_in_the_css_is_accounted_for():
    """A new picked state has to be said in ARIA or named in the rule."""
    state = re.compile(
        r"\.([a-z][\w-]*)(?:\[[^\]]*\])?\.(?:is-(?:active|selected|on|current)|active|selected)\b")
    seen = set()
    for path in sorted((_ROOT / "web" / "css").rglob("*.css")):
        text = re.sub(r"/\*.*?\*/", " ", path.read_text(encoding="utf-8"), flags=re.S)
        seen |= set(state.findall(text))
    assert len(seen) > 30
    named = set(re.findall(r"\.([\w-]+)\.(?:is-\w+|selected)", _PICKED))
    assert seen - named - _SAID_IN_ARIA - set(_NOT_A_PICK) == set()
