"""
tests/snapshot_panels/test_tft_compbook_pick_switch_s144u859.py
S144-U-859 (s144 uiux): an in-page pick switch on the DASHBOARD TFT Comp
Book (web/js/panels/tft_comps.js) leaves the whole card exactly as a fresh
paint of the new pick would. The dashboard twin of S144-U-857 (the in-game
card).

The card keys its rows by comp_id, builds each once and paints it in place;
a pick moves the picked row to the top with insertBefore and collapses the
old pick. Nothing pinned that the in-place paint after a switch carries no
leftover of the old pick: a "Selected" word, an aria-pressed, an open detail,
a Hide toggle, a tab stop, the Clear button's state, or the row order.

THE SWITCH (headless Chromium, ?ui_mock=1&mode=tft_round#active-match,
1920x920 design viewport): the page paints the fixture's pick op-ahri-line;
the test picks the lobby comp l-a41c09d7e2 (a mid-list row) by keyboard
(focus + Enter, so no pointer rests on the card and the app tooltip lifts
no title), then picks op-ahri-line back, then presses Clear selection, then
picks the lobby comp and presses its own Selected button to drop it. The
mock path applies a pick locally (tft_comps.js _pick, ctl.mock).

WHAT IS MEASURED: after each step, every node of the card (tag, class, leaf
text, hidden, and the attributes a screen reader, the roving tab order or
the app tooltip reads), the row order, the card's visible text and its
accessibility tree equal a fresh page painted with that pick (or none). The
one id that legitimately differs, each row's source-words span id (a
document counter, so it depends on build order), is compared by what it
points at: the row's own words span.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_CARD = "#view-active-match section.tft-compbook"
_IDS = [c["comp_id"] for c in _BOOK["book"]["comps"]]
_OP = "op-ahri-line"
_LOBBY = "l-a41c09d7e2"

# Anchors: the fixture's own pick leads, and the lobby comp sits mid-list.
assert _BOOK["book"]["selected_comp_id"] == _OP
assert 0 < _IDS.index(_LOBBY) < len(_IDS) - 1

# tabindex is read apart (see _READ): the roving pair follows keyboard focus.
_ATTRS = [
    "hidden", "title", "data-tt", "aria-label", "aria-pressed",
    "aria-expanded", "aria-disabled", "aria-busy", "aria-hidden",
    "aria-describedby", "data-selected", "data-open", "data-active",
    "data-state", "data-phase", "data-src", "data-untested",
]

_READ = """([sel, attrs]) => {
  const card = document.querySelector(sel);
  const nodes = [card, ...card.querySelectorAll('*')].map((e) => {
    const o = {tag: e.tagName, cls: e.className};
    if (!e.children.length) o.text = e.textContent;
    for (const a of attrs) {
      if (!e.hasAttribute(a)) continue;
      let v = e.getAttribute(a);
      if (a === 'aria-describedby') {
        // the id is a build-order counter: compare what it names instead
        const t = document.getElementById(v);
        const li = e.closest('li');
        v = t && li && t.closest('li') === li && t.classList.contains('tcb-src-sr')
          ? 'own-row-words' : 'OTHER:' + v;
      }
      o[a] = v;
    }
    return o;
  });
  // The roving tab stop: the rows whose controls are tabbable, and the row
  // holding keyboard focus (if any). Read apart from the paint, because a
  // focused row control names the roving row (tft_comps.js _applyRoving).
  const rowOf = (e) => { const li = e && e.closest && e.closest('.tcb-row');
    return li && card.contains(li) ? li.dataset.compId : null; };
  const tabbable = [...card.querySelectorAll('.tcb-row')]
    .filter((li) => [...li.querySelectorAll('button')]
      .every((b) => b.getAttribute('tabindex') === '0'))
    .map((li) => li.dataset.compId);
  const loose = [...card.querySelectorAll('.tcb-row button')]
    .filter((b) => !['0', '-1'].includes(b.getAttribute('tabindex'))).length;
  return {
    tabbable, loose, focusRow: rowOf(document.activeElement),
    rows: [...card.querySelectorAll('.tcb-row')].map((li) => ({
      id: li.dataset.compId,
      selected: li.getAttribute('data-selected') === '1',
      pressed: li.querySelector('.tcb-pick').getAttribute('aria-pressed'),
      pickText: li.querySelector('.tcb-pick').textContent,
      toggleText: li.querySelector('.tcb-toggle').textContent,
      detailShown: !li.querySelector('.tcb-detail').hidden,
      snipShown: !li.querySelector('.tcb-snip').hidden,
    })),
    clearDisabled: card.querySelector('.tcb-clear').getAttribute('aria-disabled'),
    order: [...card.querySelectorAll('.tcb-row')].map((r) => r.dataset.compId),
    visible: card.innerText,
    nodes,
  };
}"""

_ROWS_UP = (
    "(sel) => { const c = document.querySelector(sel);"
    " return !!c && c.getAttribute('data-state') === 'ready'; }"
)


def _open(ctx, mock_server, pick, errors):
    book = json.loads(json.dumps(_BOOK))
    book["book"]["selected_comp_id"] = pick
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/tft_compbook.json",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(book)),
    )
    page.goto(mock_server.url + "/?ui_mock=1&mode=tft_round#active-match",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(_ROWS_UP, arg=_CARD, timeout=10_000)
    page.wait_for_timeout(120)
    return page


def _read(page):
    got = page.evaluate(_READ, [_CARD, _ATTRS])
    got["ax"] = page.locator(_CARD).aria_snapshot()
    return got


def _press(page, selector, want_pick):
    # Keyboard only (focus + Enter): no pointer rests on the card, so the
    # app tooltip lifts no title into data-tt (S144-U-851), which a fresh
    # page never has.
    page.locator(f"{_CARD} {selector}").focus()
    page.keyboard.press("Enter")
    page.wait_for_function(
        "([sel, id]) => { const c = document.querySelector(sel);"
        " if (c.getAttribute('aria-busy') !== 'false') return false;"
        " const s = c.querySelector('.tcb-row[data-selected=\"1\"]');"
        " return id === null ? !s : !!s && s.dataset.compId === id"
        "   && c.querySelector('.tcb-row').dataset.compId === id; }",
        arg=[_CARD, want_pick], timeout=5_000)
    page.wait_for_timeout(120)


def _pick_btn(cid):
    return f".tcb-pick[data-comp-id='{cid}']"


@pytest.fixture(scope="module")
def painted(mock_server, pw_browser):
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    out = {}
    try:
        for pick in (_OP, _LOBBY, None):
            page = _open(ctx, mock_server, pick, errors)
            out[("fresh", pick)] = _read(page)
            page.close()
        page = _open(ctx, mock_server, _OP, errors)
        out[("start", _OP)] = _read(page)
        _press(page, _pick_btn(_LOBBY), _LOBBY)
        out[("to-lobby", _LOBBY)] = _read(page)
        _press(page, _pick_btn(_OP), _OP)
        out[("back", _OP)] = _read(page)
        _press(page, ".tcb-clear", None)
        out[("cleared", None)] = _read(page)
        _press(page, _pick_btn(_LOBBY), _LOBBY)
        _press(page, _pick_btn(_LOBBY), None)
        out[("deselected", None)] = _read(page)
        page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return out


def test_fresh_pages_lead_with_their_pick(painted):
    assert painted[("fresh", _OP)]["order"][0] == _OP
    lobby = painted[("fresh", _LOBBY)]["order"]
    assert lobby[0] == _LOBBY and sorted(lobby) == sorted(_IDS), lobby
    assert painted[("fresh", None)]["order"] == _IDS
    assert painted[("start", _OP)] == painted[("fresh", _OP)]
    for pick in (_OP, _LOBBY, None):
        got = painted[("fresh", pick)]
        assert got["focusRow"] is None and got["loose"] == 0, got["focusRow"]
        assert got["tabbable"] == [got["order"][0]], got["tabbable"]


@pytest.mark.parametrize(("step", "pick"), [
    ("to-lobby", _LOBBY),
    ("back", _OP),
    ("cleared", None),
    ("deselected", None),
])
def test_switched_card_equals_a_fresh_paint(painted, step, pick):
    sw, fresh = painted[(step, pick)], painted[("fresh", pick)]
    assert sw["order"] == fresh["order"], (sw["order"], fresh["order"])
    assert sw["visible"] == fresh["visible"], (sw["visible"], fresh["visible"])
    assert sw["ax"] == fresh["ax"], (sw["ax"], fresh["ax"])
    diff = [(a, b) for a, b in zip(sw["nodes"], fresh["nodes"]) if a != b]
    assert len(sw["nodes"]) == len(fresh["nodes"]) and not diff, diff[:5]
    # one tab stop pair: the focused row's, else the first row's, as fresh
    assert sw["loose"] == 0, sw["loose"]
    want = [sw["focusRow"]] if sw["focusRow"] else fresh["tabbable"]
    assert sw["tabbable"] == want, (sw["tabbable"], want)


def test_focus_follows_the_pressed_control(painted):
    # Enter on a row's pick keeps focus on that pick wherever the row moves.
    assert painted[("to-lobby", _LOBBY)]["focusRow"] == _LOBBY
    assert painted[("back", _OP)]["focusRow"] == _OP
    assert painted[("cleared", None)]["focusRow"] is None
    assert painted[("deselected", None)]["focusRow"] == _LOBBY


def test_every_row_describes_by_its_own_words(painted):
    for key, got in painted.items():
        bad = [n for n in got["nodes"]
               if "aria-describedby" in n and n["aria-describedby"] != "own-row-words"]
        assert not bad, (key, bad[:3])


@pytest.mark.parametrize("key", [
    ("fresh", _OP), ("fresh", _LOBBY), ("fresh", None),
    ("to-lobby", _LOBBY), ("back", _OP), ("cleared", None), ("deselected", None),
], ids=lambda k: f"{k[0]}-{k[1] or 'none'}")
def test_only_the_pick_is_selected_and_open(painted, key):
    # Absolute, not only against a fresh page: a paint bug shared by both
    # pages (every detail always open, say) still fails here. No row is
    # expanded by hand in this file, so open == selected.
    got, pick = painted[key], key[1]
    for r in got["rows"]:
        mine = r["id"] == pick
        assert r["selected"] is mine and r["pressed"] == ("true" if mine else "false"), r
        assert r["pickText"] == ("Selected" if mine else "Select"), r
        assert r["detailShown"] is mine and r["snipShown"] is not mine, r
        assert r["toggleText"] == ("Hide" if mine else "Details"), r
    assert got["clearDisabled"] == ("true" if pick is None else "false"), got["clearDisabled"]
