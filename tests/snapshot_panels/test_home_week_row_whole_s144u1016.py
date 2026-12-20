"""S144-U-1016: a Home THIS WEEK row shows every value whole at every width.

tests/snapshot_panels/test_home_week_row_whole_s144u1016.py

The row's columns were fixed: 100 px for the champion wherever the card was at
its narrowest (two-column Home under about 1700 px) and 72 px for the games.
"Nunu & Willump" ended in "..." with no title, and the last letter of
"12 games" was painted over by the KDA pill, at the 1920 baseline too. The
numbers are in docs/qa/UI_UX_PROGRAM_QA_2026-07-22.md under S144-U-1016.

The "long" state is synthetic. Its totals sit at the bounds one player's real
weeks reach: 12 games on a champion, three-digit kills and assists, 296 CS a
game.
"""

from __future__ import annotations

import copy
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, WEB_DIR

_VPS = [(1920, 920), (1600, 900), (1366, 768), (1280, 720), (1201, 800),
        (1100, 800), (923, 1280), (801, 900), (800, 900), (721, 900),
        (640, 900), (480, 900), (320, 800)]
_IDS = [f"{w}x{h}" for w, h in _VPS]
_STATES = ("served", "long")
# The week list turns from one shared grid into wrapping rows at this width.
_WRAPS_AT = 800
_HOME = json.loads((WEB_DIR / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
_LONG = copy.deepcopy(_HOME)
for _row, _new in zip(_LONG["this_week"], (
        {"champion": "Nunu & Willump", "games": 12, "kills": 123, "deaths": 74,
         "assists": 107, "avg_kda": 3.11, "cs_total": 3552, "cs_per_min": 9.5},
        {"champion": "Heimerdinger", "games": 10, "kills": 107, "deaths": 69,
         "assists": 104, "avg_kda": 3.06, "cs_total": 2960, "cs_per_min": 8.8},
        {"champion": "Jinx", "games": 3, "kills": 9, "deaths": 4,
         "assists": 8, "avg_kda": 4.25, "cs_total": 0, "cs_per_min": 0.0}), strict=True):
    _row.update(_new)
_DATA = {"served": _HOME, "long": _LONG}

_READ = """() => {
  const cells = ['name', 'games', 'kda', 'cs'].map((k) => '.home-week-bar-' + k)
    .concat('.home-recent-grade-badge');
  const list = document.querySelector('#home-week-list');
  return {
    over: document.documentElement.scrollWidth - innerWidth,
    list: list.getBoundingClientRect().toJSON(),
    rows: [...list.querySelectorAll('.home-week-bar-row')].map((row) => ({
      box: row.getBoundingClientRect().toJSON(),
      cells: cells.map((sel) => {
        const e = row.querySelector(sel);
        const r = document.createRange();
        r.selectNodeContents(e);
        return { sel, text: e.textContent, box: e.getBoundingClientRect().toJSON(),
                 ink: r.getBoundingClientRect().toJSON() };
      }),
    })),
  };
}"""


@pytest.fixture(scope="module")
def measured():
    """Cache one reading per size and state, so the tests share page loads."""
    return {}


def _get(cache, mock_server, pw_browser, vp, state):
    if (vp, state) in cache:
        return cache[vp, state]
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    ctx.set_default_timeout(15_000)
    errors: list[str] = []
    body = json.dumps(_DATA[state])
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.route("**/data/ui_mock/home.json*", lambda r: r.fulfill(
            status=200, content_type="application/json", body=body))
        page.goto(f"{mock_server.url}/?ui_mock=1#home", wait_until="domcontentloaded")
        page.wait_for_selector(".home-week-bar-row")
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ)
    finally:
        ctx.close()
    assert not errors, errors[:3]
    want = [r["champion"] for r in _DATA[state]["this_week"]]
    assert [r["cells"][0]["text"] for r in got["rows"]] == want
    cache[vp, state] = got
    return got


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", _VPS, ids=_IDS)
def test_every_value_is_whole_and_clear_of_its_neighbours(measured, mock_server, pw_browser, vp, state):
    got = _get(measured, mock_server, pw_browser, vp, state)
    bad = []
    for row in got["rows"]:
        cells = [c for c in row["cells"] if c["text"]]
        for c in cells:
            if c["ink"]["right"] > c["box"]["right"] + 0.5:
                bad.append(f"{c['text']!r} is {c['ink']['right'] - c['box']['right']:.0f} px wider than its cell")
            if c["box"]["right"] > row["box"]["right"] + 0.5:
                bad.append(f"{c['text']!r} leaves its row")
        for i, a in enumerate(cells):
            for b in cells[i + 1:]:
                x = min(a["box"]["right"], b["box"]["right"]) - max(a["box"]["left"], b["box"]["left"])
                y = min(a["box"]["bottom"], b["box"]["bottom"]) - max(a["box"]["top"], b["box"]["top"])
                if x > 0.5 and y > 0.5:
                    bad.append(f"{a['text']!r} and {b['text']!r} overlap")
    assert not bad, bad
    assert got["over"] <= 0, f"the page scrolls sideways by {got['over']} px"


@pytest.mark.parametrize("state", _STATES)
@pytest.mark.parametrize("vp", [v for v in _VPS if v[0] > _WRAPS_AT],
                         ids=[i for v, i in zip(_VPS, _IDS, strict=True) if v[0] > _WRAPS_AT])
def test_columns_line_up_from_row_to_row(measured, mock_server, pw_browser, vp, state):
    """A value wider than its column widens it for all three rows, on one line."""
    got = _get(measured, mock_server, pw_browser, vp, state)
    for i in range(5):
        lefts = [r["cells"][i]["box"]["left"] for r in got["rows"]]
        assert max(lefts) - min(lefts) <= 0.5, (vp, state, i, lefts)
    for r in got["rows"]:
        assert r["box"]["width"] == pytest.approx(got["list"]["width"], abs=0.5)
        mids = [(c["box"]["top"] + c["box"]["bottom"]) / 2 for c in r["cells"]]
        assert max(mids) - min(mids) <= 2, (vp, state, mids)


def test_the_no_games_line_spans_the_card(mock_server, pw_browser):
    """The empty line is a plain child of the list, so it must not sit in one column."""
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    body = json.dumps({**_HOME, "this_week": []})
    try:
        page = ctx.new_page()
        page.add_init_script(_WS_STUB)
        page.route("**/data/ui_mock/home.json*", lambda r: r.fulfill(
            status=200, content_type="application/json", body=body))
        page.goto(f"{mock_server.url}/?ui_mock=1#home", wait_until="domcontentloaded")
        page.wait_for_function(
            "document.querySelector('#home-week-list')?.textContent.trim() === 'no games this week'",
            timeout=15_000)
        wide = page.evaluate(
            "[document.querySelector('#home-week-list'), document.querySelector('#home-week-list > *')]"
            ".map((e) => e.getBoundingClientRect().width)")
    finally:
        ctx.close()
    assert wide[1] == pytest.approx(wide[0], abs=0.5), wide
