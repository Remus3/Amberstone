"""
tests/snapshot_panels/test_tft_compbook_hide_selected_s144u861.py
S144-U-861 (s144 uiux): on the DASHBOARD TFT Comp Book
(web/js/panels/tft_comps.js) the "Hide" toggle on the PICKED row hides its
details, and a row the player hid never comes back open on its own.

The picked row opens by itself (s182 C5 S5) and its toggle reads "Hide".
Before this fix a press on that "Hide" only put the row in the
hand-expanded set: the row stayed open (the pick keeps it open), so the
button did nothing, and the row then stayed open after the pick moved on
or was cleared, although the player had asked to hide it.

THE STEPS (headless Chromium, ?ui_mock=1&mode=tft_round#active-match,
1920x920 design viewport, keyboard only: focus + Enter, so no pointer
rests on the card): the page paints the fixture's pick op-ahri-line.
  1. Hide on the picked row, then Details on it again.
  2. Hide on the picked row, then pick the lobby comp l-a41c09d7e2: the
     card equals a fresh paint of that pick.
  3. Hide on the picked row, then Clear selection: the card equals a fresh
     paint with no pick; then pick op-ahri-line again: it opens (a pick
     opens its row) and the card equals a fresh paint of that pick.
  4. A row the player expanded by hand (Details on the lobby comp) stays
     open while another comp is picked (unchanged behaviour, pinned); once
     it is picked and hidden, it stays hidden when the pick moves on.
The mock path applies a pick locally (tft_comps.js _pick, ctl.mock).
"""
import json
from pathlib import Path

import pytest

import tests.snapshot_panels.test_tft_compbook_pick_switch_s144u859 as u859

_REPO = Path(__file__).resolve().parents[2]
_BOOK = json.loads((_REPO / "web/data/ui_mock/tft_compbook.json").read_text(encoding="utf-8"))
_CARD = u859._CARD
_IDS = [c["comp_id"] for c in _BOOK["book"]["comps"]]
_LABEL = {c["comp_id"]: c["label"] for c in _BOOK["book"]["comps"]}
_OP = "op-ahri-line"
_LOBBY = "l-a41c09d7e2"
_OTHER = "s-92d4a6c801"

assert _BOOK["book"]["selected_comp_id"] == _OP
assert len({_OP, _LOBBY, _OTHER}) == 3 and {_OP, _LOBBY, _OTHER} <= set(_IDS)

_ROW = """([sel, id]) => {
  const li = document.querySelector(sel + " .tcb-row[data-comp-id='" + id + "']");
  const t = li.querySelector('.tcb-toggle');
  return {
    selected: li.getAttribute('data-selected') === '1',
    open: li.getAttribute('data-open'),
    detailShown: !li.querySelector('.tcb-detail').hidden,
    detailDisplay: getComputedStyle(li.querySelector('.tcb-detail')).display,
    snipDisplay: getComputedStyle(li.querySelector('.tcb-snip')).display,
    snipShown: !li.querySelector('.tcb-snip').hidden,
    toggleText: t.textContent,
    expanded: t.getAttribute('aria-expanded'),
    label: t.getAttribute('aria-label'),
    focused: document.activeElement === t,
  };
}"""


def _row(page, cid):
    return page.evaluate(_ROW, [_CARD, cid])


def _toggle(page, cid, want_open):
    page.locator(f"{_CARD} .tcb-toggle[data-toggle-id='{cid}']").focus()
    page.keyboard.press("Enter")
    try:
        page.wait_for_function(
            "([sel, id, w]) => { const li = document.querySelector("
            "sel + \" .tcb-row[data-comp-id='\" + id + \"']\");"
            " return li.getAttribute('data-open') === w; }",
            arg=[_CARD, cid, "1" if want_open else "0"], timeout=2_000)
    except Exception:  # noqa: BLE001 - the read below states what is wrong
        pass
    page.wait_for_timeout(120)


def _is_open(row, cid):
    want = {
        "open": "1", "detailShown": True, "snipShown": False,
        "toggleText": "Hide", "expanded": "true",
        "label": "Hide details for " + _LABEL[cid],
    }
    return {k: row[k] for k in want} == want


def _is_shut(row, cid):
    want = {
        "open": "0", "detailShown": False, "snipShown": True,
        "toggleText": "Details", "expanded": "false",
        "label": "Show details for " + _LABEL[cid],
    }
    # computed, not only the attribute: the [hidden] rule must win
    # (web/css/panels/tft_comps.css .tcb-detail[hidden])
    return ({k: row[k] for k in want} == want
            and row["detailDisplay"] == "none" and row["snipDisplay"] != "none")


@pytest.fixture(scope="module")
def walked(mock_server, pw_browser):
    errors: list[str] = []
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    out = {}
    try:
        for pick in (_OP, _LOBBY, None):
            page = u859._open(ctx, mock_server, pick, errors)
            out[("fresh", pick)] = u859._read(page)
            page.close()

        page = u859._open(ctx, mock_server, _OP, errors)
        out["start"] = _row(page, _OP)
        _toggle(page, _OP, False)
        out["hidden"] = _row(page, _OP)
        _toggle(page, _OP, True)
        out["reshown"] = _row(page, _OP)
        _toggle(page, _OP, False)
        u859._press(page, u859._pick_btn(_LOBBY), _LOBBY)
        out["switched"] = u859._read(page)
        page.close()

        page = u859._open(ctx, mock_server, _OP, errors)
        _toggle(page, _OP, False)
        u859._press(page, ".tcb-clear", None)
        out["cleared"] = u859._read(page)
        out["cleared_row"] = _row(page, _OP)
        u859._press(page, u859._pick_btn(_OP), _OP)
        out["repicked"] = u859._read(page)
        out["repicked_row"] = _row(page, _OP)
        page.close()

        page = u859._open(ctx, mock_server, _OP, errors)
        _toggle(page, _LOBBY, True)
        u859._press(page, u859._pick_btn(_OTHER), _OTHER)
        out["hand_kept"] = {c: _row(page, c) for c in (_LOBBY, _OTHER, _OP)}
        u859._press(page, u859._pick_btn(_LOBBY), _LOBBY)
        _toggle(page, _LOBBY, False)
        out["hand_hidden"] = _row(page, _LOBBY)
        u859._press(page, u859._pick_btn(_OTHER), _OTHER)
        out["hand_moved"] = {c: _row(page, c) for c in (_LOBBY, _OTHER)}
        page.close()
    finally:
        ctx.close()
    assert not errors, f"page errors: {errors[:3]}"
    return out


def test_the_picked_row_starts_open(walked):
    assert walked["start"]["selected"] and _is_open(walked["start"], _OP), walked["start"]


def test_hide_on_the_picked_row_hides_its_details(walked):
    row = walked["hidden"]
    assert _is_shut(row, _OP), row
    # still the pick, and focus stays on the pressed toggle
    assert row["selected"] and row["focused"], row


def test_details_on_the_hidden_pick_shows_them_again(walked):
    row = walked["reshown"]
    assert _is_open(row, _OP) and row["selected"] and row["focused"], row


def _same_card(got, fresh):
    assert got["order"] == fresh["order"], (got["order"], fresh["order"])
    assert got["visible"] == fresh["visible"], (got["visible"], fresh["visible"])
    assert got["ax"] == fresh["ax"], (got["ax"], fresh["ax"])
    diff = [(a, b) for a, b in zip(got["nodes"], fresh["nodes"]) if a != b]
    assert len(got["nodes"]) == len(fresh["nodes"]) and not diff, diff[:5]


def test_a_hidden_pick_stays_hidden_when_the_pick_moves_on(walked):
    _same_card(walked["switched"], walked[("fresh", _LOBBY)])


def test_a_hidden_pick_stays_hidden_when_the_pick_is_cleared(walked):
    assert _is_shut(walked["cleared_row"], _OP), walked["cleared_row"]
    _same_card(walked["cleared"], walked[("fresh", None)])


def test_picking_the_hidden_comp_again_opens_it(walked):
    assert _is_open(walked["repicked_row"], _OP), walked["repicked_row"]
    _same_card(walked["repicked"], walked[("fresh", _OP)])


def test_a_hand_expanded_row_stays_open_while_another_is_picked(walked):
    rows = walked["hand_kept"]
    assert not rows[_LOBBY]["selected"] and _is_open(rows[_LOBBY], _LOBBY), rows[_LOBBY]
    assert rows[_OTHER]["selected"] and _is_open(rows[_OTHER], _OTHER), rows[_OTHER]
    assert not rows[_OP]["selected"] and _is_shut(rows[_OP], _OP), rows[_OP]


def test_a_hand_expanded_pick_once_hidden_stays_hidden(walked):
    assert walked["hand_hidden"]["selected"], walked["hand_hidden"]
    assert _is_shut(walked["hand_hidden"], _LOBBY), walked["hand_hidden"]
    rows = walked["hand_moved"]
    assert _is_shut(rows[_LOBBY], _LOBBY), rows[_LOBBY]
    assert _is_open(rows[_OTHER], _OTHER), rows[_OTHER]
