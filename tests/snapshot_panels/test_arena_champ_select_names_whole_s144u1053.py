"""
tests/snapshot_panels/test_arena_champ_select_names_whole_s144u1053.py
A champion name in the Arena champ select is never split inside a word (s144
lane uiux, S144-U-1053).

S144-U-308 stopped cutting these names by letting them break anywhere, so in a
1366 px window an enemy cell read "Blitzcran" over "k", beside an empty third
cell of the same width. In a narrow window the duo row's "waiting..." and the
longer names broke the same way.

Contract, at every width and with the reader's own wider text spacing (WCAG
1.4.12): no word of a name is split, every word is inside its own cell, every
cell is inside its row, no two cells overlap, and the page never scrolls
sideways. A row whose three names fit side by side stays one line.

The long rosters are synthetic: DDragon champion ids only, no real match.
"""
import copy
import json
from functools import partial

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_champ_select_arena_names_whole_text import _FIXTURE
from tests.snapshot_panels.test_user_builds_names_whole_s144u1050 import _SPACING

_WIDTHS = (1920, 1366, 1280, 1201, 923, 721, 720, 480, 360, 320)
# Six teams of three, the five enemy ones first: the longest single words, two
# two-word names, and short names that fit on one line anywhere.
_LONG = ((9, 74, 53), (82, 23, 136), (21, 223, 89), (99, 254, 222), (62, 36, 200),
         (74, 9, 53))
_WANT = {"served": {"Blitzcrank", "Thresh", "Kha'Zix", "waiting...", "Jinx"},
         "long": {"Fiddlesticks", "Heimerdinger", "Blitzcrank", "Mordekaiser",
                  "Tryndamere", "Aurelion", "Fortune"}}


def _body(state):
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    if state == "served":
        return json.dumps(doc)
    cs = doc["champ_select"]
    shape = cs["their_team"][0]
    teams, rows, cell = [], [], 0
    for i, ids in enumerate(_LONG):
        cells = []
        for k, cid in enumerate(ids):
            locked = (i + k) % 2 == 0
            row = copy.deepcopy(shape)
            row.update(cellId=cell, championId=cid,
                       champion_locked=cid if locked else 0,
                       champion_pick_intent=0 if locked else cid,
                       summonerName="SampleSummonerNam")
            rows.append(row)
            cells.append({"cellId": cell, "championId": cid})
            cell += 1
        teams.append({"id": i + 1, "name": f"TEAM {i + 1}", "is_me": i == 5,
                      "cells": cells})
    cs.update(arena_teams=teams, their_team=rows[:15], my_team=rows[15:],
              my_champion=74)
    return json.dumps(doc)


_READ = r"""() => {
  const box = (e) => { const r = e.getBoundingClientRect();
    return {l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width}; };
  const bad = [], words = [], rows = [];
  for (const row of document.querySelectorAll(
      '#view-champ-select .csv-duo-row, #view-champ-select .csv-arena-team-row')) {
    const rb = box(row), seen = [];
    for (const cell of row.children) {
      const cb = box(cell);
      if (cb.l < rb.l - 0.5 || cb.r > rb.r + 0.5) bad.push('a cell leaves its row');
      for (const o of seen) {
        if (cb.l < o.r - 0.5 && o.l < cb.r - 0.5 && cb.t < o.b - 0.5 && o.t < cb.b - 0.5) {
          bad.push('two cells overlap');
        }
      }
      seen.push(cb);
      for (const e of cell.querySelectorAll(
          '.csv-arena-cell-name, .csv-duo-cell-name, .csv-arena-cell-lock')) {
        const trail = parseFloat(getComputedStyle(e).letterSpacing) || 0;
        for (const m of e.textContent.matchAll(/\S+/g)) {
          const r = document.createRange();
          r.setStart(e.firstChild, m.index);
          r.setEnd(e.firstChild, m.index + m[0].length);
          const lines = [...r.getClientRects()];
          words.push(m[0]);
          if (lines.length !== 1) bad.push(m[0] + ': split');
          for (const q of lines) {
            if (q.left < cb.l - 0.5 || q.right - trail > cb.r + 0.5
                || q.top < cb.t - 2 || q.bottom > cb.b + 2) bad.push(m[0] + ': leaves its cell');
          }
        }
      }
    }
    rows.push({duo: row.matches('.csv-duo-row'), w: rb.w,
               names: [...row.children].map((c) =>
                 c.querySelector('[class$="-cell-name"]').textContent),
               widths: seen.map((c) => c.w),
               lines: new Set(seen.map((c) => Math.round(c.t))).size});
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
    """One page per roster, resized by each case; no case changes its data."""
    ctxs, out = [], {}
    mock_server._store["data"] = {}
    for state in ("served", "long"):
        ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        ctxs.append(ctx)
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.route("**/data/ui_mock/champ_select_arena.json*",
                   partial(_serve, _body(state)))
        page.goto(f"{mock_server.url}/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(want) => { const t = [...document.querySelectorAll("
            "'#view-champ-select .csv-arena-cell-name,"
            " #view-champ-select .csv-duo-cell-name')].map((e) => e.textContent)"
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
@pytest.mark.parametrize("state", ["served", "long"])
def test_no_name_is_split_or_leaves_its_cell(pages, state, width, spacing):
    got = _read(pages[state], width, spacing)
    assert len(got["rows"]) == 6, got["rows"]
    assert _WANT[state] <= set(got["words"]), got["words"]
    assert not got["bad"], got["bad"]
    assert got["wide"] <= 0, got["wide"]


@pytest.mark.parametrize("state", ["served", "long"])
def test_the_baseline_keeps_three_equal_cells_on_one_line(pages, state):
    got = _read(pages[state], 1920, "normal")
    for r in got["rows"]:
        assert r["lines"] == 1, r
        assert max(r["widths"]) - min(r["widths"]) <= 1, r


@pytest.mark.parametrize("width", _WIDTHS)
def test_a_served_row_with_an_empty_slot_stays_one_line(pages, width):
    # Two names and the "-" slot: the long name takes the slot's spare width.
    got = _read(pages["served"], width, "normal")
    for r in got["rows"]:
        if width >= 480:
            assert r["lines"] == 1, r


@pytest.mark.parametrize("spacing", ["normal", "wide"])
def test_a_long_summoner_name_keeps_the_duo_cells_in_their_row(
        mock_server, pw_browser, spacing):
    # S144-U-1055: the pane draws at most 22 characters of a summoner name. With
    # wide spacing the three cells ran 95 px past their row at 721 px.
    doc = json.loads(_body("long"))
    for team in doc["champ_select"]["arena_teams"]:
        for cell in team["cells"]:
            cell["summonerName"] = "SampleSummonerNameLong"
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.route("**/data/ui_mock/champ_select_arena.json*",
                   partial(_serve, json.dumps(doc)))
        page.goto(f"{mock_server.url}/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "() => [...document.querySelectorAll('#view-champ-select"
            " .csv-duo-cell-summ')].filter((e) => e.textContent ==="
            " 'SampleSummonerNameLong').length === 3", timeout=10_000)
        page.add_style_tag(content=_SPACING)
        page.evaluate("() => { window._wide = document.head.lastElementChild; }")
        for width in (*_WIDTHS, 800, 760):
            got = _read(page, width, spacing)
            assert not got["bad"], (width, got["bad"])
            duo = [r for r in got["rows"] if r["duo"]]
            assert len(duo) == 1, (width, got["rows"])
            if width > 720:
                assert duo[0]["lines"] == 1, (width, duo)
                assert max(duo[0]["widths"]) - min(duo[0]["widths"]) <= 1, (width, duo)
            assert got["wide"] <= 0, (width, got["wide"])
    finally:
        ctx.close()
