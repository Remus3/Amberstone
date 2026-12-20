"""
tests/snapshot_panels/test_ds_knob_rows_repaint_signature.py
S144-U-414 (s144 uiux): the fight-model ranked rows - the overlay's own
fight-model pane (#am-pane-ovds, web/js/panels/overlay_ds_controls.js) and
its dashboard twin, the Fight model card (#csv-ds-knobs,
web/js/panels/ds_knobs.js) - repaint when a refreshed ranking changes
anything a row paints or speaks.

THE DEFECT (measured headless, /api/ds-knobs stubbed with the route's own
row shape): both renderers skip the rows paint when a paint-skip signature
is unchanged, and that signature keyed each row on item_id plus the
ROUNDED gain only (`${r.item_id}:${Math.round(+r.delta_dps || 0)}`). A
refresh (the 5-minute cache expiring, or another fetch landing) that
changed only
- a row's gold (3333 -> 3000), or
- a row's name (a nameless "Item 3134" -> "Serrated Dirk"), or
- a gain from not-a-number to a number that rounds to 0 (null -> 0.2:
  "-" / "DPS gain not available" -> "0" / "no DPS gain"; null and 0 both
  keyed as 0)
kept the stale row on screen and in the screen reader's list.

THE FIX. One shared key, knobRowsSig in ds_knobs.js, used by both
signatures: it keys each row on what knobRowParts (S144-U-413) paints and
speaks - name, painted gain, painted gold and the spoken run - so any
painted or spoken change repaints and an unchanged ranking still does not.

Also pinned (cycle-411 verifier note 2): a list with rows that refreshes to
an empty ranking on the SAME page drops its list role and name.

S144-Q-524: the refresh waits for the answers it asked for, not a fixed time,
and also runs with each answer kept back 1500 ms ("held").
"""
import json

import pytest

from tests.snapshot_panels._answer_watch import (
    WATCH_ANSWERS,
    settle_answers,
)
from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels.conftest import _WS_STUB

_HOLD_MS = 1500

_LIST_NAME = "Items ranked by DPS gain for this fight model"

# Route row shape (item_id / name / delta_dps / new_dps / gold / scorer);
# values from the U-413 fixture (in-process _compute, Jinx level 11).
_ROWS_A = [
    {"item_id": "3078", "name": "Trinity Force", "delta_dps": 11.4,
     "new_dps": 120.1, "gold": 3333, "scorer": "dps"},
    {"item_id": "3508", "name": "Essence Reaver", "delta_dps": None,
     "new_dps": None, "gold": 3050, "scorer": "dps"},
    {"item_id": "3134", "delta_dps": 0.3, "new_dps": 109.0,
     "gold": 1000, "scorer": "dps"},
]
# Each row changes ONE painted thing the old signature did not key on.
_ROWS_B = [
    dict(_ROWS_A[0], gold=3000),
    dict(_ROWS_A[1], delta_dps=0.2, new_dps=105.3),
    dict(_ROWS_A[2], name="Serrated Dirk"),
]
_KNOBS = {"target_armor": 80, "target_mr": 50, "budget": None}


def _payload(rows):
    return {"ok": True, "champion": "Jinx", "mode": "SR", "level": 11,
            "knobs": _KNOBS, "rows": rows}


_PAINTED_A = [
    ["Trinity Force", "+11", "3.3kg"],
    ["Essence Reaver", "-", "3.0kg"],
    ["Item 3134", "0", "1.0kg"],
]
_PAINTED_B = [
    ["Trinity Force", "+11", "3.0kg"],
    ["Essence Reaver", "0", "3.0kg"],
    ["Serrated Dirk", "0", "1.0kg"],
]
_SAID_B = [
    ", plus 11 DPS, 3000 gold",
    ", no DPS gain, 3050 gold",
    ", no DPS gain, 1000 gold",
]

# Date.now runs through an offset the test moves past the 5-minute client
# cache (ds_knobs.js _DSK_TTL_MS), so the SAME cache key refetches - the
# path a real refresh takes. Timers keep the real clock.
_NOW_SHIFT = """(() => {
  const real = Date.now.bind(Date);
  window.__rcNowOff = 0;
  Date.now = () => real() + window.__rcNowOff;
})();"""

_READ = """([rowsSel, rowSel, pre]) => {
  const box = document.querySelector(rowsSel);
  if (!box) return null;
  return {
    role: box.getAttribute('role'),
    label: box.getAttribute('aria-label'),
    empty: !!box.querySelector('.' + pre + '-empty'),
    cells: [...box.querySelectorAll(rowSel)].map((r) =>
      ['item', 'delta', 'gold'].map(
        (c) => r.querySelector('.' + pre + '-' + c).textContent)),
    said: [...box.querySelectorAll(rowSel)].map(
      (r) => r.querySelector('.' + pre + '-sr').textContent),
  };
}"""


def _open(mock_server, pw_browser, url, state):
    """state: calls (asks so far), payload (the answer) and hold_ms (how
    long each answer is kept back)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(WATCH_ANSWERS)
    page.add_init_script(_NOW_SHIFT)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))

    def _handle(route):
        state["calls"] += 1
        body = json.dumps(state["payload"])
        if state["hold_ms"]:
            page.wait_for_timeout(state["hold_ms"])
        route.fulfill(status=200, content_type="application/json",
                      body=body)
    page.route("**/api/ds-knobs*", _handle)
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


# Re-run each card's renderer with the inputs it first painted from, so
# the refetch uses the SAME cache key.
_RERENDER_OVERLAY = """async () => {
  const am = await import('/js/panels/active_match.js');
  const d = await (await fetch(am.amMockFixtureUrl('?mode=sr'),
                               { cache: 'no-store' })).json();
  const o = await import('/js/panels/overlay_ds_controls.js');
  o.renderOverlayDsControls(d.coach || {}, { mode: d.mode || 'sr' });
}"""

_CS = "{ my_champion: 222, queue_id: 420 }"
_RERENDER_DASHBOARD = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  k.renderDsKnobs(document.getElementById('csv-ds-knobs'), __CS__);
}""".replace("__CS__", _CS)
_MOUNT = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  if (k._resetDsKnobs) k._resetDsKnobs();
  k.renderDsKnobs(document.getElementById('csv-ds-knobs'), __CS__);
}""".replace("__CS__", _CS)


def _overlay(mock_server, pw_browser, state):
    ctx, page, errors = _open(
        mock_server, pw_browser, "/?ui_mock=1&mode=sr&overlay=1", state)
    page.wait_for_function(
        "() => document.body.dataset.shell === 'overlay'", timeout=10_000)
    return ctx, page, errors


# The dashboard card mounts in the visible active-match Builds pane through
# its own renderer with a synthetic locked champion (222 = Jinx), the
# recipe of tests/snapshot_panels/test_ds_knob_rows_honest_and_spoken.py.
def _dashboard(mock_server, pw_browser, state):
    ctx, page, errors = _open(
        mock_server, pw_browser, "/?ui_mock=1&mode=sr#active-match", state)
    wait_for_champ_names(page, [222])
    page.evaluate(_MOUNT)
    return ctx, page, errors


_CARDS = {
    "overlay": (_overlay, _RERENDER_OVERLAY, "#ovds-rows", ".ovds-row",
                "ovds"),
    "dashboard": (_dashboard, _RERENDER_DASHBOARD, "#dsk-rows", ".dsk-row",
                  "dsk"),
}


def _refresh(page, rerender, state, payload, minutes):
    """Serve `payload`, move the clock past the cache, re-render."""
    # A request still open is not asked again.
    settle_answers(page, "/api/ds-knobs")
    before = state["calls"]
    state["payload"] = payload
    page.evaluate(f"() => {{ window.__rcNowOff = {minutes} * 60 * 1000; }}")
    page.evaluate(rerender)
    deadline = 50
    while state["calls"] == before and deadline:
        page.wait_for_timeout(100)
        deadline -= 1
    assert state["calls"] > before, "the refresh never refetched"
    # The onLand re-render runs right after the response is parsed.
    settle_answers(page, "/api/ds-knobs")


@pytest.mark.parametrize("hold_ms", [0, _HOLD_MS], ids=["at_once", "held"])
@pytest.mark.parametrize("card", sorted(_CARDS))
def test_a_refreshed_ranking_repaints_what_changed(
        mock_server, pw_browser, card, hold_ms):
    opener, rerender, rows_sel, row_sel, pre = _CARDS[card]
    state = {"calls": 0, "payload": _payload(_ROWS_A), "hold_ms": hold_ms}
    ctx, page, errors = opener(mock_server, pw_browser, state)
    try:
        page.wait_for_function(
            "(s) => document.querySelectorAll(s).length === 3",
            arg=f"{rows_sel} {row_sel}", timeout=10_000)
        first = page.evaluate(_READ, [rows_sel, row_sel, pre])
        _refresh(page, rerender, state, _payload(_ROWS_B), 6)
        second = page.evaluate(_READ, [rows_sel, row_sel, pre])
        _refresh(page, rerender, state, _payload([]), 12)
        third = page.evaluate(_READ, [rows_sel, row_sel, pre])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert first["cells"] == _PAINTED_A, first
    # The stale-row defect: before the fix `second` still equals `first`.
    assert second["cells"] == _PAINTED_B, second
    assert second["said"] == _SAID_B, second
    assert second["role"] == "list", second
    assert second["label"] == _LIST_NAME, second
    # A list with rows that refreshes to an empty ranking drops the role.
    assert third["empty"] is True, third
    assert third["cells"] == [], third
    assert third["role"] is None, third
    assert third["label"] is None, third


# Signature pairs: each changes ONE painted or spoken part of a row, so
# each must change the key; the control changes only fields no row paints.
_ROW = {"item_id": "3078", "name": "Trinity Force", "delta_dps": 11.4,
        "new_dps": 120.1, "gold": 3333, "scorer": "dps"}
_PAIRS = {
    "name": (_ROW, dict(_ROW, name="Kraken Slayer")),
    "nameless": (_ROW, {k: v for k, v in _ROW.items() if k != "name"}),
    "gold": (_ROW, dict(_ROW, gold=3000)),
    "gold_absent": (_ROW, dict(_ROW, gold=None)),
    "gain_null_to_zero": (dict(_ROW, delta_dps=None),
                          dict(_ROW, delta_dps=0.2)),
    "gain_junk_to_zero": (dict(_ROW, delta_dps="abc"),
                          dict(_ROW, delta_dps=0)),
}
_CONTROL = (_ROW, dict(_ROW, new_dps=99.0, scorer="dps2"))
_SIG = """async ([mod, a, b]) => {
  const m = await import(mod);
  const sig = (rows) => mod.includes('overlay')
    ? m.__test._signature({ ok: true, knobs: {}, rows }, {})
    : m.__test._signature({ ok: true, knobs: {}, rows });
  return [sig(a), sig(b)];
}"""
_MODS = {
    "overlay": "/js/panels/overlay_ds_controls.js",
    "dashboard": "/js/panels/ds_knobs.js",
}


@pytest.fixture(scope="module")
def sig_page(mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(ignore_https_errors=True)
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr",
              wait_until="domcontentloaded", timeout=15_000)
    yield page
    page.close()
    ctx.close()


@pytest.mark.parametrize("card", sorted(_MODS))
@pytest.mark.parametrize("kind", [*sorted(_PAIRS), "control"])
def test_the_rows_signature_keys_on_what_a_row_paints(sig_page, card, kind):
    a, b = _CONTROL if kind == "control" else _PAIRS[kind]
    got = sig_page.evaluate(_SIG, [_MODS[card], [a], [b]])
    if kind == "control":
        assert got[0] == got[1], got
    else:
        assert got[0] != got[1], (kind, got)
