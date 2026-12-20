"""
tests/snapshot_panels/test_ds_knob_rows_honest_and_spoken.py
S144-U-413 (s144 uiux): the fight-model ranked rows - the overlay's own
fight-model pane (#am-pane-ovds, web/js/panels/overlay_ds_controls.js) and
its dashboard twin, the Fight model card (#csv-ds-knobs,
web/js/panels/ds_knobs.js) - paint no false value and speak what their
numbers are.

THE DEFECT (measured headless, /api/ds-knobs stubbed with the route's own
row shape, item_id / name / delta_dps / gold, values from an in-process
_compute for Jinx at level 11):
- a row whose delta_dps is null or not a number painted "+0", a claim that
  the item adds zero DPS, in the good-signal colour;
- a negative delta_dps painted "+-4";
- a row whose gold is null or not a number painted "0g", a free item;
- a row with no name painted its bare id ("3031") and a non-text name
  painted "[object Object]";
- a screen reader heard "Trinity Force +11 3.3kg": no unit for the DPS
  gain, and "kg" for thousands of gold. The rows were plain divs, so the
  ranking was not announced as a list either.

THE FIX. One shared row formatter, knobRowParts in ds_knobs.js, used by
both renderers: a value that is not a finite number paints "-" and is
spoken "not available"; a negative gain paints "-4" ("minus 4 DPS"); a
nameless row reads "Item <id>" or "Unknown item"; the painted delta and
gold are aria-hidden and one visually hidden run speaks them in words
(", plus 11 DPS, 3333 gold"); the rows container is a named list while it
holds rows and loses the role when it holds the empty message.
"""
import json

import pytest

from tests.snapshot_panels._champ_names import wait_for_champ_names
from tests.snapshot_panels._page_rerender import rerender_every_frame
from tests.snapshot_panels.conftest import _WS_STUB

_LIST_NAME = "Items ranked by DPS gain for this fight model"

# Five rows: the route's shape; the first and last are clean values, the
# middle three are the junk the old formatter painted as false claims.
_ROWS = [
    {"item_id": "3078", "name": "Trinity Force", "delta_dps": 11.4,
     "new_dps": 120.1, "gold": 3333, "scorer": "dps"},
    {"item_id": "3508", "name": "Essence Reaver", "delta_dps": -3.6,
     "new_dps": 105.1, "gold": 3050, "scorer": "dps"},
    {"item_id": "3031", "delta_dps": None, "new_dps": None,
     "gold": None, "scorer": "dps"},
    {"name": {"x": 1}, "delta_dps": "abc", "new_dps": 0,
     "gold": "abc", "scorer": "dps"},
    {"item_id": "3134", "name": "Serrated Dirk", "delta_dps": 0.3,
     "new_dps": 109.0, "gold": 1000, "scorer": "dps"},
]
_PAYLOAD = {"ok": True, "champion": "Jinx", "mode": "SR", "level": 11,
            "knobs": {"target_armor": 80, "target_mr": 50, "budget": None},
            "rows": _ROWS}

# Painted (item, delta, gold) per row, then the words a screen reader
# hears for the row (aria-hidden subtrees skipped, whitespace collapsed).
_PAINTED = [
    ["Trinity Force", "+11", "3.3kg"],
    ["Essence Reaver", "-4", "3.0kg"],
    ["Item 3031", "-", "-"],
    ["Unknown item", "-", "-"],
    ["Serrated Dirk", "0", "1.0kg"],
]
_SPOKEN = [
    "Trinity Force , plus 11 DPS, 3333 gold",
    "Essence Reaver , minus 4 DPS, 3050 gold",
    "Item 3031 , DPS gain not available, gold not available",
    "Unknown item , DPS gain not available, gold not available",
    "Serrated Dirk , no DPS gain, 1000 gold",
]

# Rows snapshot: role and name of the container, then per row its role,
# painted cells, spoken words and the delta's colour against a clean row.
_READ = """([rowsSel, rowSel, pre]) => {
  const spoken = (el) => {
    const out = [];
    const walk = (n) => {
      if (n.nodeType === 3) { out.push(n.textContent); return; }
      if (n.nodeType !== 1) return;
      if (n.getAttribute('aria-hidden') === 'true') return;
      if (n.classList.contains(pre + '-sr')) {
        out.push(' ' + n.textContent + ' ');
        return;
      }
      n.childNodes.forEach(walk);
      if (getComputedStyle(n).display === 'block') out.push(' ');
    };
    walk(el);
    return out.join('').replace(/\\s+/g, ' ').trim();
  };
  const box = document.querySelector(rowsSel);
  if (!box) return null;
  const rows = [...box.querySelectorAll(rowSel)];
  return {
    role: box.getAttribute('role'),
    label: box.getAttribute('aria-label'),
    rows: rows.map((r) => ({
      role: r.getAttribute('role'),
      cells: ['item', 'delta', 'gold'].map(
        (c) => r.querySelector('.' + pre + '-' + c).textContent),
      hidden: ['delta', 'gold'].map(
        (c) => r.querySelector('.' + pre + '-' + c)
          .getAttribute('aria-hidden')),
      srBox: (() => {
        const s = r.querySelector('.' + pre + '-sr');
        if (!s) return null;
        const b = s.getBoundingClientRect();
        return [b.width, b.height];
      })(),
      said: spoken(r),
      color: getComputedStyle(r.querySelector('.' + pre + '-delta')).color,
    })),
  };
}"""


_READ_EMPTY = """(sel) => {
  const e = document.querySelector(sel);
  return e && /no items rank/.test(e.textContent)
    ? { role: e.getAttribute('role'), label: e.getAttribute('aria-label') }
    : null;
}"""


def _read_when(page, read, ok, arg):
    # RM-2193: the read that satisfies the wait IS the answer. The page
    # renders its own champion into the dashboard card whenever it likes, so
    # a second read after the wait could find that render still resolving.
    return page.wait_for_function(
        f"(arg) => {{ const got = ({read})(arg);"
        f" return got && ({ok})(got) ? got : null; }}",
        arg=arg, timeout=10_000).json_value()


def _stub(page, payload):
    def _handle(route):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(payload))
    page.route("**/api/ds-knobs*", _handle)


def _open(mock_server, pw_browser, url, payload):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": 1080})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    _stub(page, payload)
    page.goto(mock_server.url + url, wait_until="domcontentloaded",
              timeout=15_000)
    return ctx, page, errors


def _overlay(mock_server, pw_browser, payload):
    ctx, page, errors = _open(
        mock_server, pw_browser, "/?ui_mock=1&mode=sr&overlay=1", payload)
    page.wait_for_function(
        "() => document.body.dataset.shell === 'overlay'", timeout=10_000)
    return ctx, page, errors


# The dashboard card mounts in the visible active-match Builds pane through
# its own renderer with a synthetic locked champion (222 = Jinx), the
# recipe of tests/snapshot_panels/test_ds_knob_inputs_focus_ring.py.
_MOUNT = """async () => {
  const k = await import('/js/panels/ds_knobs.js');
  if (k._resetDsKnobs) k._resetDsKnobs();
  k.renderDsKnobs(document.getElementById('csv-ds-knobs'),
                  { my_champion: 222, queue_id: 420 });
}"""


def _dashboard(mock_server, pw_browser, payload):
    ctx, page, errors = _open(
        mock_server, pw_browser, "/?ui_mock=1&mode=sr#active-match", payload)
    wait_for_champ_names(page, [222])
    rerender_every_frame(page)
    page.evaluate(_MOUNT)
    return ctx, page, errors


_CARDS = {
    "overlay": (_overlay, "#ovds-rows", ".ovds-row", "ovds"),
    "dashboard": (_dashboard, "#dsk-rows", ".dsk-row", "dsk"),
}


@pytest.mark.parametrize("card", sorted(_CARDS))
def test_rows_paint_no_false_value_and_speak_their_units(
        mock_server, pw_browser, card):
    opener, rows_sel, row_sel, pre = _CARDS[card]
    ctx, page, errors = opener(mock_server, pw_browser, _PAYLOAD)
    try:
        got = _read_when(page, _READ, "(g) => g.rows.length === 5",
                         [rows_sel, row_sel, pre])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["role"] == "list", got["role"]
    assert got["label"] == _LIST_NAME, got["label"]
    assert [r["cells"] for r in got["rows"]] == _PAINTED
    assert [r["said"] for r in got["rows"]] == _SPOKEN
    for r in got["rows"]:
        assert r["role"] == "listitem", r
        assert r["hidden"] == ["true", "true"], r
        # Visually hidden: the run takes no painted space.
        assert r["srBox"] is not None and max(r["srBox"]) <= 1, r
    # An absent gain is not painted in the good-signal colour of a real one.
    clean = got["rows"][0]["color"]
    assert got["rows"][2]["color"] != clean, got["rows"][2]
    assert got["rows"][3]["color"] != clean, got["rows"][3]


@pytest.mark.parametrize("card", sorted(_CARDS))
def test_empty_ranking_is_not_announced_as_a_list(
        mock_server, pw_browser, card):
    opener, rows_sel, _row_sel, pre = _CARDS[card]
    payload = dict(_PAYLOAD, rows=[])
    ctx, page, errors = opener(mock_server, pw_browser, payload)
    try:
        got = _read_when(page, _READ_EMPTY, "(g) => true", rows_sel)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got == {"role": None, "label": None}, got
