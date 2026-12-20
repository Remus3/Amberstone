"""S144-U-1017: the in-game TFT Comp Book card never cuts a unit or trait name.

tests/snapshot_panels/test_overlay_tft_compbook_whole_names_s144u1017.py

The pick card says which board to build, but its Start, Final and trait lines
were line-clamped, so the units past the clamp were gone behind an ellipsis.
The card is click-through in a game, so the title that held the rest could not
be opened. The slot cannot grow: TFT's trait panel, shop and the screen edge
box it in (tests/test_overlay_tft_layout.py).

Now a name is whole or it is counted: a line that has no room for every name
drops whole names and ends in "+N". Start and the traits hold to one line each
while Final takes the height the card has left; room still spare after that
gives Start, then the traits, their names back. Final first drops the units the
card already names (the Start line, the carry), so a unit the card names
nowhere is the last to go. The numbers are in
docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1017.

The comps are the ones the engine builds from the tracked set-18 data, the
tracked fixture book, and the s182 C5 worst-case book.
"""
from __future__ import annotations

import json
import re
from collections import Counter

import pytest

from tests.snapshot_panels.conftest import WEB_DIR
from tests.snapshot_panels.test_overlay_tft_compbook_carry_s144u837 import _SCALES, _open
from tests.snapshot_panels.test_tft_overlay_active_match import _PLANNER, _worst_book
from tft.engine import compbook, comps

_SET18 = WEB_DIR.parent / "data" / "meta" / "tft_set18_cdragon.json"
_MOCK = json.loads((WEB_DIR / "data" / "ui_mock" / "tft_compbook.json").read_text(encoding="utf-8"))
_MORE = re.compile(r"^(?P<names>.*?)(?: \+(?P<n>\d+))?$")


def _books() -> dict:
    sd = comps.SetData.from_cdragon(json.loads(_SET18.read_text(encoding="utf-8")))
    solver = compbook._solver_rows(sd, None)
    worst = []
    for src in ("pinned", "own_thin"):
        row = _worst_book(src)["book"]["comps"][0]
        worst.append({**row, "comp_id": f"worst-{src}"})
    return {"set18": solver, "mock": _MOCK["book"]["comps"], "worst": worst}


_BOOKS = _books()
# Anchors: an empty book would make every check below vacuous.
assert len(_BOOKS["set18"]) == 8 and len(_BOOKS["mock"]) == 7 and len(_BOOKS["worst"]) == 2

# The painted text of one line: text nodes that are drawn (not the 1x1 clipped
# screen-reader spans), and how far their ink runs past any box that clips it.
_READ = """(sel) => {
  const w = document.querySelector(sel), card = w.querySelector('.ovc-card');
  const line = (q) => {
    const el = card.querySelector(q);
    const it = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let text = '', cut = 0, heard = '', bottom = 0;
    const tops = new Set();
    for (let t; (t = it.nextNode());) {
      if (!t.data) continue;
      if (!t.parentElement.closest('[aria-hidden="true"]')) heard += t.data;
      if (t.parentElement.closest('.ovc-sr')) continue;
      text += t.data;
      const r = document.createRange();
      r.selectNodeContents(t);
      for (const b of r.getClientRects()) {
        tops.add(Math.round(b.top));
        bottom = Math.max(bottom, b.bottom);
        for (let n = t.parentElement; n && w.contains(n); n = n.parentElement) {
          if (getComputedStyle(n).overflow === 'visible') continue;
          const q2 = n.getBoundingClientRect();
          cut = Math.max(cut, b.right - q2.right, b.bottom - q2.bottom);
        }
      }
    }
    return { text, heard, cut, lines: tops.size, title: el.getAttribute('title'),
             fs: parseFloat(getComputedStyle(el).fontSize) };
  };
  return {
    start: line('[data-stage="early"]'), final: line('[data-stage="late"]'),
    traits: line('.ovc-traits'),
    clipX: w.scrollWidth - w.clientWidth, clipY: w.scrollHeight - w.clientHeight,
  };
}"""

_PICK = """([sel, id]) => {
  const root = document.documentElement.classList;
  root.add('rc-shell-active');
  return new Promise((ok) => {
    const go = () => {
      const row = document.querySelector(`${sel} .ovc-row[data-comp-id="${id}"]`);
      if (!row) return requestAnimationFrame(go);
      if (row.getAttribute('aria-pressed') !== 'true') row.click();
      root.remove('rc-shell-active');
      ok();
    };
    go();
  });
}"""

_PAINTED = """([sel, full]) => {
  const c = document.querySelector(sel + ' .ovc-card');
  return !!c && !c.hidden && c.querySelector('[data-stage="late"]').getAttribute('title') === full;
}"""


def _names(comp, stage):
    return [comp["units"][a]["name"] for a in comp["boards"][stage]]


def _traits(comp):
    return [f"{t['trait']} {t['count']}" for t in comp["trait_targets"]]


def _split(text):
    m = _MORE.match(text)
    return [n for n in m["names"].split(", ") if n], int(m["n"] or 0)


@pytest.fixture(scope="module")
def readings():
    """Cache one page's readings per book and scale."""
    return {}


def _read(cache, pw_browser, mock_server, scale, name):
    if (scale, name) in cache:
        return cache[scale, name]
    rows = _BOOKS[name]
    ctx, page, errors = _open(pw_browser, mock_server, scale, {
        "ok": True, "status": "ready", "set_id": 18, "live": False, "frozen": False,
        "book": {"set_id": 18, "version": "u1017", "selected_comp_id": rows[0]["comp_id"],
                 "comps": rows}})
    out = {}
    try:
        for row in rows:
            page.evaluate(_PICK, [_PLANNER, row["comp_id"]])
            page.wait_for_function(
                _PAINTED, arg=[_PLANNER, ", ".join(_names(row, "late"))], timeout=10_000)
            # one frame: the fit runs before the paint that shows the pick
            page.evaluate("() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))")
            out[row["comp_id"]] = (row, page.evaluate(_READ, _PLANNER))
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert len(out) == len(rows)
    cache[scale, name] = out
    return out


_CASES = [pytest.param(s, b, id=f"{b}-{s}") for b in sorted(_BOOKS) for s in sorted(_SCALES)]


@pytest.mark.parametrize(("scale", "book"), _CASES)
def test_every_name_is_whole_or_counted(readings, pw_browser, mock_server, scale, book):
    bad = []
    for cid, (row, m) in _read(readings, pw_browser, mock_server, scale, book).items():
        want = {"start": _names(row, "early"), "final": _names(row, "late"), "traits": _traits(row)}
        for key, names in want.items():
            full = names or ["-"]  # nothing to name reads as the "-" placeholder
            got = m[key]
            if got["cut"] > 1:
                bad.append(f"{cid} {key}: {got['text']!r} is cut by {got['cut']:.0f} px")
            shown, more = _split(got["text"])
            if Counter(shown) - Counter(full):
                bad.append(f"{cid} {key}: {got['text']!r} shows a name the comp does not have")
            if len(shown) + more != len(full):
                bad.append(f"{cid} {key}: {len(shown)} names and +{more} for {len(full)}")
            if not shown:
                bad.append(f"{cid} {key}: no name at all")
            if any(n not in got["heard"] for n in full) or "+" in got["heard"]:
                bad.append(f"{cid} {key}: a screen reader hears {got['heard']!r}")
            if got["title"] != ", ".join(full):
                bad.append(f"{cid} {key}: the title reads {got['title']!r}")
            if got["fs"] < 13:
                bad.append(f"{cid} {key}: {got['fs']} px type")
        if m["clipX"] > 0 or m["clipY"] > 0:
            bad.append(f"{cid}: the planner clips {m['clipX']} / {m['clipY']} px")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize(("scale", "book"), _CASES)
def test_final_first_drops_the_units_the_card_already_names(
        readings, pw_browser, mock_server, scale, book):
    bad = []
    for cid, (row, m) in _read(readings, pw_browser, mock_server, scale, book).items():
        final, _ = _split(m["final"]["text"])
        start, _ = _split(m["start"]["text"])
        named = {*start, row["carry"]["name"]}
        dropped = Counter(_names(row, "late")) - Counter(final)
        nowhere = [n for n in dropped if n not in named]
        if nowhere and named & set(final):
            bad.append(f"{cid}: {nowhere} dropped while {sorted(named & set(final))} is named twice")
        for key in ("start", "traits"):
            counted = _split(m[key]["text"])[1]
            if m[key]["lines"] > 1 and (counted or dropped):
                bad.append(f"{cid}: {key} takes {m[key]['lines']} lines while names are dropped")
        if dropped and m["final"]["lines"] < 2:
            bad.append(f"{cid}: Final gives up names on one line")
    assert not bad, "\n".join(bad)


@pytest.mark.parametrize("scale", sorted(_SCALES))
def test_the_engine_built_boards_are_named_whole(readings, pw_browser, mock_server, scale):
    """No unit of the eight set-18 comps is left to a "+N", on Start or Final."""
    short = {cid: (m["start"]["text"], m["final"]["text"])
             for cid, (_r, m) in _read(readings, pw_browser, mock_server, scale, "set18").items()
             if _split(m["start"]["text"])[1] or _split(m["final"]["text"])[1]}
    assert not short, short


def test_a_pick_that_does_not_change_is_not_written_again(pw_browser, mock_server):
    """The fit writes once per pick: later state ticks leave the lines alone."""
    ctx, page, errors = _open(pw_browser, mock_server, "1080p", _worst_book("own_thin"))
    try:
        n = page.evaluate("""async (sel) => {
          const { renderTftOverlay } = await import('/js/lib/overlay_tft.js');
          const raf = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
          const card = document.querySelector(sel + ' .ovc-card');
          await raf();
          let n = 0;
          const o = new MutationObserver((l) => { n += l.length; });
          o.observe(card, { childList: true, subtree: true, characterData: true, attributes: true });
          for (let i = 0; i < 3; i += 1) { renderTftOverlay({ mode_key: 'tft' }); await raf(); }
          const quiet = n, live = !card.closest('[hidden]');
          // control: a tick does repaint the card - it puts a changed name back
          const name = card.querySelector('.ovc-carry-name'), real = name.textContent;
          name.textContent = 'changed';
          renderTftOverlay({ mode_key: 'tft' });
          await raf();
          return { quiet, live, control: n, back: name.textContent === real };
        }""", _PLANNER)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    assert n["live"] and n["back"] and n["control"] > n["quiet"], n
    assert n["quiet"] == 0, n
