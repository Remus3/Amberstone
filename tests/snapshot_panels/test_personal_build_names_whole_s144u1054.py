"""
tests/snapshot_panels/test_personal_build_names_whole_s144u1054.py
An item name in the champ select personal build card is never split inside a
word (s144 lane uiux, S144-U-1054).

S144-U-305 stopped cutting these names by letting them break anywhere, and the
bar, the lift and the games kept their place beside them. In a 320 px window
that left a name 38 px, so "Infinity" was drawn in three pieces.

Contract, at every width and with the reader's own wider text spacing (WCAG
1.4.12): no word of an item name is split, every part of a row stays inside the
row, no part covers another, and the bars are one width on one x in every row.
Where the card has room, a row is one line: name, bar, lift, games.

The payloads are synthetic: DDragon item names only, no real match.
"""
import json
from functools import partial

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_personal_build_whole_text import (
    _LONG,
    _item,
)
from tests.snapshot_panels.test_user_builds_names_whole_s144u1050 import _SPACING

_WIDTHS = (1920, 1366, 1330, 1300, 1280, 1201, 923, 480, 400, 360, 320)
# The longest single words an item in the shop has, with up to four-digit games.
_LONGEST = dict(_LONG, games=4240, most_common_build=[2520, 3175], items=[
    _item(2520, "Bastionbreaker", 4128, 0.07),
    _item(3175, "Spellslinger's Shoes", 131, -0.12, boots=True),
    _item(3072, "Bloodthirster", 9, 0.0),
])
_STATES = {"served": None, "long": _LONG, "longest": _LONGEST}
_WANT = {"served": {"Infinity", "Firecannon", "Berserker's"},
         "long": {"Bloodthirster", "Mercurial", "Dominik's"},
         "longest": {"Bastionbreaker", "Spellslinger's", "Bloodthirster"}}

_READ = r"""() => {
  const card = document.getElementById('csv-personal-build');
  const bad = [], words = [], rows = [];
  for (const row of card.querySelectorAll('.pbw-row')) {
    const rb = row.getBoundingClientRect(), seen = [];
    for (const part of row.children) {
      const b = part.getBoundingClientRect();
      if (b.left < rb.left - 0.5 || b.right > rb.right + 0.5
          || b.top < rb.top - 0.5 || b.bottom > rb.bottom + 0.5) {
        bad.push(part.className + ': leaves its row');
      }
      for (const o of seen) {
        if (b.left < o.right - 0.5 && o.left < b.right - 0.5
            && b.top < o.bottom - 0.5 && o.top < b.bottom - 0.5) {
          bad.push(part.className + ': covers another part');
        }
      }
      seen.push(b);
    }
    const name = row.querySelector('.pbw-row-name'), node = name.firstChild;
    const nb = name.getBoundingClientRect();
    const trail = parseFloat(getComputedStyle(name).letterSpacing) || 0;
    for (const m of node.data.matchAll(/\S+/g)) {
      const r = document.createRange();
      r.setStart(node, m.index);
      r.setEnd(node, m.index + m[0].length);
      const lines = [...r.getClientRects()];
      words.push(m[0]);
      if (lines.length !== 1) bad.push(m[0] + ': split');
      if (lines.some((q) => q.right - trail > nb.right + 0.5)) {
        bad.push(m[0] + ': leaves its name');
      }
    }
    const bar = row.querySelector('.pbw-bar').getBoundingClientRect();
    const lift = row.querySelector('.pbw-lift').getBoundingClientRect();
    rows.push({bar: [Math.round(bar.left), Math.round(bar.width)],
               lift: Math.round(lift.left), oneLine: bar.top < nb.bottom});
  }
  const v = document.getElementById('view-champ-select');
  return {bad: [...new Set(bad)], words, rows,
          wide: Math.max(document.documentElement.scrollWidth - innerWidth,
                         v.scrollWidth - v.clientWidth)};
}"""


def _serve(body, route):
    route.fulfill(status=200, content_type="application/json", body=body)


@pytest.fixture(scope="module")
def pages(mock_server, pw_browser):
    """One page per payload, resized by each case; no case changes its data."""
    ctxs, out = [], {}
    mock_server._store["data"] = {}
    for state, payload in _STATES.items():
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        ctxs.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        # Served on the card's own route, so a later render paints it again.
        if payload:
            page.route("**/api/personal-build*",
                       partial(_serve, json.dumps(payload)))
        page.goto(f"{mock_server.url}/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(want) => { const t = [...document.querySelectorAll("
            "'#csv-personal-build .pbw-row-name')].map((e) => e.textContent)"
            ".join(' '); return want.every((w) => t.includes(w)); }",
            arg=sorted(_WANT[state]), timeout=10_000)
        page.add_style_tag(content="* { transition: none !important; }")
        page.add_style_tag(content=_SPACING)
        page.evaluate("() => { window._wide = document.head.lastElementChild; }")
        out[state] = page
    yield out
    for ctx in ctxs:
        ctx.close()


def _read(page, width, spacing):
    page.set_viewport_size({"width": width, "height": 920})
    page.evaluate("(off) => { window._wide.disabled = off; }", spacing == "normal")
    page.evaluate("() => document.fonts.ready.then(() => new Promise((ok) =>"
                  " requestAnimationFrame(() => requestAnimationFrame(ok))))")
    return page.evaluate(_READ)


@pytest.mark.parametrize("spacing", ["normal", "wide"])
@pytest.mark.parametrize("width", _WIDTHS)
@pytest.mark.parametrize("state", sorted(_STATES))
def test_no_item_name_is_split(pages, state, width, spacing):
    got = _read(pages[state], width, spacing)
    assert _WANT[state] <= set(got["words"]), got["words"]
    assert not got["bad"], got["bad"]
    assert len({tuple(r["bar"]) for r in got["rows"]}) == 1, got["rows"]
    assert got["rows"][0]["bar"][1] == 72, got["rows"]
    assert len({r["lift"] for r in got["rows"]}) == 1, got["rows"]
    # All rows take the same shape, so the card reads as one list.
    assert len({r["oneLine"] for r in got["rows"]}) == 1, got["rows"]
    assert got["wide"] <= 0, got["wide"]


@pytest.mark.parametrize("state", sorted(_STATES))
def test_a_row_is_one_line_where_the_card_has_room(pages, state):
    for width in (1920, 1366, 923):
        got = _read(pages[state], width, "normal")
        assert all(r["oneLine"] for r in got["rows"]), (width, got["rows"])
