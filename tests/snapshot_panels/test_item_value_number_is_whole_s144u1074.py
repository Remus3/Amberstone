"""
tests/snapshot_panels/test_item_value_number_is_whole_s144u1074.py
S144-U-1074 (s144 uiux): the item value number under the Active Match map is
the whole lead, and a level board is nobody's lead.

THE DEFECT. map_state.js renderItemValueDiff caps the lead at 10,000 to scale
the bar, and wrote the capped figure as the number too. Every bigger lead read
"+10,000" or "-10,000". MEASURED on the stored matches, from the items held at
the end of the game: 49 of 516 ranked solo games end more than 10,000 apart,
the widest 14,833. A level board (every game starts with one) read "+0" in the
green of a lead.

THE FIX. Only the bar is capped. A level board reads "0" in plain text at the
same size, with no fill.

Expected figures come from web/data/items_costs.json, so a price change does
not break this file. Names are synthetic, item ids are real.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_ds_cards_muted_text_contrast import _HELPERS
from tests.snapshot_panels.test_ds_matchup_text_contrast import _ratio

_ROOT = Path(__file__).resolve().parents[2]
_COSTS = json.loads(
    (_ROOT / "web" / "data" / "items_costs.json").read_text(encoding="utf-8")
)["byId"]
_THEMES = ["hextech", "terminal", "ember", "bloodmoon", "moonlit", "arcane"]
_VIEWPORTS = [(1920, 920), (923, 1280)]
_SHEET = "*, *::before, *::after { transition: none !important; }"
_CAP = 10_000

_BIG = [3031, 3006, 3074, 3157]
_SMALL = [3031]

# name -> (item ids on my team, item ids on theirs)
_BOARDS = {
    "far_ahead": (_BIG, []),
    "far_behind": ([], _BIG),
    "ahead": (_SMALL, []),
    "behind": ([], _SMALL),
    "level": (_SMALL, _SMALL),
    "empty": ([], []),
}


def _worth(ids):
    return sum(_COSTS[str(i)] for i in ids)


def _lead(name):
    mine, theirs = _BOARDS[name]
    return _worth(mine) - _worth(theirs)


# Renders each board and reads it in the same turn: the page's own fallback
# poll clears the live block between turns (test_item_value_bar_relocated.py).
_READ = """async (boards) => {
  const find = (s) => performance.getEntriesByType('resource')
    .map((e) => e.name).find((n) => n.includes(s));
  const urls = ['/panels/map_state.js', '/lib/state.js', '/lib/items_index.js']
    .map(find);
  if (urls.some((u) => !u)) return {err: 'module not loaded', urls};
  const [ms, st, ix] = await Promise.all(urls.map((u) => import(u)));
  for (let i = 0; i < 200 && !ix.ITEM_COSTS.ready; i++) {
    await new Promise((r) => setTimeout(r, 25));
  }
  if (!ix.ITEM_COSTS.ready) return {err: 'item costs never loaded'};
  await document.fonts.ready;
""" + _HELPERS + """
  const row = (name, team, ids) => ({
    summonerName: name, riotIdGameName: name, championName: 'X', team,
    level: 11, items: ids.map((id, slot) => ({itemID: id, slot})),
    scores: {kills: 0, deaths: 0, assists: 0},
  });
  const out = {};
  for (const [name, [mine, theirs]] of boards) {
    document.body.dataset.mode = 'sr';
    st.state.latest = {...(st.state.latest || {}), liveclient: {
      allPlayers: [row('You', 'ORDER', mine), row('Foe1', 'CHAOS', theirs)],
      activePlayer: {summonerName: 'You', riotIdGameName: 'You'}}};
    ms.renderItemValueDiff({});
    const wrap = document.getElementById('gold-diff');
    const val = document.getElementById('gold-diff-val');
    const fill = document.getElementById('gold-diff-fill');
    const cs = getComputedStyle(val);
    const bg = surface(val);
    const t = fill.parentElement.getBoundingClientRect();
    const f = fill.getBoundingClientRect();
    const v = val.getBoundingClientRect();
    const w = wrap.getBoundingClientRect();
    out[name] = {
      shown: wrap.checkVisibility(), text: val.textContent,
      size: cs.fontSize, weight: cs.fontWeight, color: cs.color,
      fg: bg ? over(rgba(cs.color), bg) : null, bg,
      from: (f.left - t.left) / t.width, to: (f.right - t.left) / t.width,
      height: w.height, inside: v.left >= w.left && v.right <= w.right,
      overflow: document.documentElement.scrollWidth - innerWidth,
    };
  }
  return out;
}"""


@pytest.fixture(scope="module")
def reads():
    return {}


def _read(reads, mock_server, pw_browser, theme="hextech", vp=_VIEWPORTS[0]):
    if (theme, vp) in reads:
        return reads[theme, vp]
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(
            mock_server.url + f"/?ui_mock=1&mode=sr&theme={theme}#active-match",
            wait_until="domcontentloaded", timeout=15_000,
        )
        page.wait_for_function(
            "() => document.body.dataset.view === 'active-match'", timeout=10_000
        )
        page.add_style_tag(content=_SHEET)
        got = page.evaluate(_READ, [[k, list(v)] for k, v in _BOARDS.items()])
    finally:
        ctx.close()
    assert "err" not in got, got
    assert not errors, errors[:3]
    assert all(r["shown"] for r in got.values()), got
    reads[theme, vp] = got
    return got


def test_the_boards_cover_both_sides_of_the_cap():
    assert _lead("far_ahead") > _CAP and _lead("far_behind") < -_CAP
    assert 0 < _lead("ahead") < _CAP and -_CAP < _lead("behind") < 0
    assert _lead("level") == 0 and _lead("empty") == 0


@pytest.mark.parametrize("board", ["far_ahead", "far_behind", "ahead", "behind"])
@pytest.mark.parametrize("vp", _VIEWPORTS, ids=["1920x920", "923x1280"])
def test_the_number_is_the_whole_lead(vp, board, reads, mock_server, pw_browser):
    got = _read(reads, mock_server, pw_browser, vp=vp)[board]
    assert got["text"] == f"{_lead(board):+,}", got
    assert got["inside"] and got["overflow"] <= 0, got


@pytest.mark.parametrize(("board", "start", "end"), [
    ("far_ahead", 0.5, 1.0),
    ("far_behind", 0.0, 0.5),
    ("ahead", 0.5, 0.5 + _lead("ahead") / _CAP / 2),
    ("behind", 0.5 + _lead("behind") / _CAP / 2, 0.5),
    ("level", 0.5, 0.5),
    ("empty", 0.5, 0.5),
])
def test_the_bar_runs_from_the_middle_and_stops_at_the_end(
    board, start, end, reads, mock_server, pw_browser
):
    got = _read(reads, mock_server, pw_browser)[board]
    assert got["from"] == pytest.approx(start, abs=0.01), got
    assert got["to"] == pytest.approx(end, abs=0.01), got


@pytest.mark.parametrize("theme", _THEMES)
def test_a_level_board_is_nobodys_lead(theme, reads, mock_server, pw_browser):
    got = _read(reads, mock_server, pw_browser, theme=theme)
    for board in ("level", "empty"):
        r = got[board]
        assert r["text"] == "0", r
        assert r["color"] not in (got["ahead"]["color"], got["behind"]["color"]), r
        # Same size and weight as a lead, so the row does not move at the
        # first purchase.
        for key in ("size", "weight", "height"):
            assert r[key] == got["ahead"][key], (key, r, got["ahead"])
        assert r["bg"] is not None, r
        assert _ratio(r["fg"], r["bg"]) >= 4.5, (theme, r)
