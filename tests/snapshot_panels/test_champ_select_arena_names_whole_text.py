"""
tests/snapshot_panels/test_champ_select_arena_names_whole_text.py
S144-U-308 (s144 uiux): the Arena champ select shows every champion name
whole at every window size - the enemy sub-team cells (#csv-enemies-list
.csv-arena-cell-name, web/js/panels/champ_select.js _csvRenderEnemiesArena)
and the me + teammates duo row (.csv-duo-cell-name, _csvArenaPaneHtml) -
wrapping inside the cell instead of ellipsising with no title. Styled in
web/css/panels/champ_select_view.css.

MEASURED headless before the fix (/?ui_mock=1&mode=arena#champ-select, the
served fixture, 10 enemy champions):
- 1366x768: 6 of 10 enemy names cut, "LeeSin" / "Darius" / "Khazix" /
  "Thresh" 4 px, "DrMundo" 10 px, "Blitzcrank" 30 px.
- 1280x720: 9 of 10 cut, 6 - 39 px ("Lux" alone fit).
- 380x800: "Blitzcrank" 16 px and the empty teammate's "waiting..." 22 px.
- 1920x920, 1100x800, 920x1280 and 720x900 cut nothing.
No name carries a title, so a cut letter could not be read at all.
A second defect under it: the cell grid is "36px 1fr auto" but its children
are icon, lock mark, name, so the (usually empty) lock mark took the 1fr
track - 79 px of nothing at the baseline - and the name the auto track.

RULING: the name takes the flexible track (the mark moves after it and
drops out when it is empty) and wraps (white-space normal, overflow-wrap
anywhere), the S144-U-305 / S144-U-306 / S144-U-307 precedent. The 13 px
documented exception (item 178) stays; at 13 px a two-line name fits the
32 px icon's height, so a wrap does not grow the dense column.

The long roster is synthetic (DDragon catalogue champion ids, no game
data): the longest DDragon names, some locked so the lock mark is drawn.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_VPS = [(1920, 920), (1366, 768), (1280, 720), (1100, 800), (920, 1280),
        (720, 900), (380, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_SHEET = ("*, *::before, *::after { transition: none !important;"
          " animation: none !important; }")
_FIXTURE = (Path(__file__).resolve().parents[2]
            / "web" / "data" / "ui_mock" / "champ_select_arena.json")


_LOCKED: set[int] = set()


def _cell(cid, cell_id, locked=False):
    # S144-U-475: a sub-team cell is what lcu/champ_select_shape.py
    # arena_teams sends ({cellId, championId} only); its lock lives in the
    # my_team / their_team row with the same cellId (_long_fixture).
    if locked:
        _LOCKED.add(cell_id)
    return {"cellId": cell_id, "championId": cid}


# Enemy sub-teams of the longest DDragon champion names; three are locked
# so the "[lock]" mark shares the cell with a long name.
_LONG_TEAMS = [
    {"id": 1, "name": "TEAM 1", "is_me": False,
     "cells": [_cell(9, 0, True), _cell(21, 1)]},
    {"id": 2, "name": "TEAM 2", "is_me": False,
     "cells": [_cell(136, 2), _cell(62, 3, True)]},
    {"id": 3, "name": "MY TEAM", "is_me": True,
     "cells": [_cell(222, 4), _cell(74, 5, True)]},
    {"id": 4, "name": "TEAM 4", "is_me": False,
     "cells": [_cell(223, 6), _cell(82, 7)]},
    {"id": 5, "name": "TEAM 5", "is_me": False,
     "cells": [_cell(23, 8, True), _cell(53, 9)]},
    {"id": 6, "name": "TEAM 6", "is_me": False,
     "cells": [_cell(36, 10), _cell(200, 11)]},
]
# S144-U-318 (b): the cells name the DDragon display name, not the id
# ("LeeSin" -> "Lee Sin", "MonkeyKing" -> "Wukong"), so the long roster
# now carries spaces and apostrophes and still has to fit whole.
_ENEMIES = {
    "served": ["Garen", "Lee Sin", "Darius", "Lux", "Kha'Zix", "Yasuo",
               "Kai'Sa", "Thresh", "Blitzcrank", "Dr. Mundo"],
    "long": ["Fiddlesticks", "Miss Fortune", "Aurelion Sol", "Wukong",
             "Tahm Kench", "Mordekaiser", "Tryndamere", "Blitzcrank",
             "Dr. Mundo", "Bel'Veth"],
}
_DUO = {"served": ["Jinx", "Lulu", "waiting..."],
        "long": ["Jinx", "Heimerdinger", "waiting..."]}

_READ = """() => {
  const sec = document.getElementById('view-champ-select');
  const box = (e) => e.getBoundingClientRect();
  const name = (n, cellSel) => {
    const c = n.closest(cellSel);
    const r = box(n), cr = box(c);
    const cs = getComputedStyle(n);
    const icon = c.querySelector('.csv-arena-cell-icon, .csv-duo-cell-icon');
    const mark = c.querySelector('.csv-arena-cell-mark');
    // An unlocked pick draws no mark element (S144-U-308).
    return {
      text: n.textContent, cutX: n.scrollWidth - n.clientWidth,
      cutY: n.scrollHeight - n.clientHeight,
      inL: r.left - cr.left, inR: cr.right - r.right,
      inB: cr.bottom - r.bottom,
      lines: Math.round(r.height / parseFloat(cs.lineHeight)),
      fs: parseFloat(cs.fontSize), empty: c.classList.contains('is-empty'),
      afterIcon: icon ? r.left - box(icon).right : null,
      mark: mark ? {left: box(mark).left - r.right, top: box(mark).top - r.bottom,
                    sameLine: box(mark).top < r.bottom && box(mark).bottom > r.top,
                    inR: cr.right - box(mark).right, inB: cr.bottom - box(mark).bottom,
                    text: mark.textContent.trim()} : null,
      cellH: cr.height, iconH: icon ? box(icon).height : 0,
      team: c.closest('.csv-arena-team') ? [...document.querySelectorAll(
        '#csv-enemies-list .csv-arena-team')].indexOf(
        c.closest('.csv-arena-team')) : -1,
    };
  };
  return {
    enemies: [...sec.querySelectorAll('#csv-enemies-list .csv-arena-cell-name')]
      .map((n) => name(n, '.csv-arena-cell')),
    duo: [...sec.querySelectorAll('.csv-duo-row .csv-duo-cell-name')]
      .map((n) => name(n, '.csv-duo-cell')),
    pageOverflow: document.documentElement.scrollWidth - window.innerWidth,
    listBottom: box(document.getElementById('csv-enemies-list')).bottom,
    vh: window.innerHeight,
  };
}"""


def _long_fixture():
    doc = json.loads(_FIXTURE.read_text(encoding="utf-8"))
    cs = doc["champ_select"]
    cs["arena_teams"] = _LONG_TEAMS
    # Each team row names its cell's champion, with the shaper's lock /
    # hover keys (_team_picks: champion_locked 0 until the pick locks).
    rows = {p["cellId"]: p for p in cs["my_team"] + cs["their_team"]}
    for t in _LONG_TEAMS:
        for c in t["cells"]:
            p, cid = rows[c["cellId"]], c["championId"]
            locked = c["cellId"] in _LOCKED
            p["championId"] = cid
            p["champion_locked"] = cid if locked else 0
            p["champion_pick_intent"] = 0 if locked else cid
    return json.dumps(doc)


def _served_locked_enemies():
    cs = json.loads(_FIXTURE.read_text(encoding="utf-8"))["champ_select"]
    rows = {p["cellId"]: p for p in cs["my_team"] + cs["their_team"]}
    return sum(1 for t in cs["arena_teams"] if not t["is_me"]
               for c in t["cells"]
               if rows[c["cellId"]]["champion_locked"] == c["championId"])


def _measure(mock_server, pw_browser, vp, state):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if state == "long":
        body = _long_fixture()
        page.route("**/data/ui_mock/champ_select_arena.json*",
                   lambda r: r.fulfill(status=200, body=body,
                                       content_type="application/json"))
    want = len(_ENEMIES[state])
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=arena#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(n) => [...document.querySelectorAll("
            "'#csv-enemies-list .csv-arena-cell:not(.is-empty)"
            " .csv-arena-cell-name')].filter((e) => e.textContent !== '-'"
            " && !e.textContent.startsWith('cid:')).length === n"
            " && document.querySelector('.csv-duo-row .csv-duo-cell-name')",
            arg=want, timeout=10_000)
        page.add_style_tag(content=_SHEET)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def measured():
    return {}


def _get(measured, mock_server, pw_browser, vp, state):
    key = (vp, state)
    if key not in measured:
        measured[key] = _measure(mock_server, pw_browser, vp, state)
    return measured[key]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_arena_names_are_whole(measured, mock_server, pw_browser, vp, state):
    got = _get(measured, mock_server, pw_browser, vp, state)
    # Anchors: this roster painted (an empty read would pass).
    filled = [n["text"] for n in got["enemies"] if not n["empty"]]
    assert filled == _ENEMIES[state], filled
    assert [n["text"] for n in got["duo"]] == _DUO[state], got["duo"]
    names = got["enemies"] + got["duo"]
    cut = [(n["text"], n["cutX"], n["cutY"]) for n in names
           if n["cutX"] > 0 or n["cutY"] > 0]
    assert not cut, (vp, state, cut)
    out = [(n["text"], round(n["inL"], 1), round(n["inR"], 1),
            round(n["inB"], 1)) for n in names
           if min(n["inL"], n["inR"], n["inB"]) < -0.5]
    assert not out, (vp, state, out)
    assert got["pageOverflow"] <= 0, got["pageOverflow"]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_arena_cell_name_takes_the_flexible_track(
        measured, mock_server, pw_browser, vp, state):
    # STRUCTURE: the name starts one 6 px gap after the icon track (36 px
    # track, 32 px icon, so 10 px after the icon's own box). A locked pick
    # draws its "[lock]" mark after the name - beside it when both fit,
    # under it when not, never over it and never past the cell; an
    # unlocked pick draws no mark at all.
    got = _get(measured, mock_server, pw_browser, vp, state)
    for n in got["enemies"]:
        assert 9.5 <= n["afterIcon"] <= 10.5, (vp, state, n)
        m = n["mark"]
        if m is None:
            continue
        assert m["text"] == "[lock]", (vp, state, n)
        if m["sameLine"]:
            assert m["left"] >= 5.5, (vp, state, n)
        else:
            assert m["top"] >= -0.5, (vp, state, n)
        assert m["inR"] >= -0.5 and m["inB"] >= -0.5, (vp, state, n)
    # S144-U-475: the served fixture's ten enemy picks are all locked in
    # their their_team rows, so all ten draw the mark (0 before, when the
    # lock was read from a `completed` key the shaper never sends there).
    marks = sum(1 for n in got["enemies"] if n["mark"])
    want = 3 if state == "long" else _served_locked_enemies()
    assert want == (3 if state == "long" else 10), want
    assert marks == want, got["enemies"]


@pytest.mark.parametrize("state", ["served", "long"])
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_arena_cell_stays_dense(measured, mock_server, pw_browser, vp, state):
    # The item 178 13 px exception holds and a name wraps to at most two
    # lines. Two lines fit beside the 32 px icon, so a sub-team row with no
    # dropped lock mark keeps its 42 px cells, as before; a row where a
    # locked cell's mark drops under its name grows by that one mark line
    # (the row's cells share one height). S144-U-475: the served fixture's
    # ten locked enemy picks now draw their marks, which drop under the
    # name at 1366 / 1280 / 380 (one at 1920); the per-row cap above holds
    # them, and at the 1920x920 baseline the whole enemy column still ends
    # inside the viewport (measured 578 of 920 px).
    got = _get(measured, mock_server, pw_browser, vp, state)
    dropped = {n["team"] for n in got["enemies"]
               if n["mark"] and not n["mark"]["sameLine"]}
    for n in got["enemies"]:
        assert n["fs"] == 13, n
        assert n["lines"] <= 2, (vp, state, n)
        cap = 42.5 + (20 if n["team"] in dropped else 0)
        assert n["cellH"] <= cap, (vp, state, n)
    if vp == (1920, 920):
        assert got["listBottom"] <= got["vh"], (state, got["listBottom"])
