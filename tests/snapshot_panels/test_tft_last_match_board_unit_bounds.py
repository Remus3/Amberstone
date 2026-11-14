"""
tests/snapshot_panels/test_tft_last_match_board_unit_bounds.py
S144-U-452 (s144 uiux): the TFT Post Game Review "Final board" names a
unit's star level and cost only when each is an honest whole number - star
1..4, cost 1..5 - and reads a board row (and the lobby row's unit list)
one unit at a time, skipping a row that is not a unit instead of crashing
the whole review.

WHY. web/js/panels/last_match.js _renderTftLastMatch built each unit's meta
as [u.star ? `${u.star}-star` : "", u.cost ? `${u.cost} cost` : ""], so a
truthy value of any shape was painted: true read "true-star", "3" (a
string) "3-star", 2.5 "2.5-star", 9 "9-star", 12 "12 cost", -1 "-1 cost"
and an object "[object Object] cost". A board row that was null (or any
non-object) threw a TypeError on u.items, so ONE bad row left the whole
TFT review blank (the mount stayed empty); a null item in a unit's item
list and a null unit in a lobby row's units did the same. A unit name that
was not a string painted "[object Object]". S144-U-449 / -450 closed the
same class for the vitals and placements; S144-U-451 closed the
skip-the-bad-row half on the overlay board.

Bounds, as RC already applies them. Cost: tft/tft_placement.py
_history_unit keeps a cost only for rarity 0..4 (cost 1..5), and the
recorded QA corpus (ops/runtime/tft_qa, 534 EOG units) measures price 1..5
and star level 1..3. Star: 1..4, the bound the dashboard board already
applies (web/js/panels/active_match.js _amTftBoard, _amIntIn(u.star, 1, 4))
and the overlay board (web/js/lib/overlay_tft.js intIn(u.star, 1, 4)). A
value must be a JSON number holding a whole number: a numeric string, a
bool, an object or a fraction is no star and no cost. An absent star and
cost read "-" as before. The stored game (both ui_mock fixtures) keeps
every unit's "2-star - 5 cost" meta.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_STOCK = _MOCK / "last_match_tft.json"
_MERGED = _MOCK / "last_match_tft_merged.json"

_READ = """() => {
  const host = document.getElementById('lm-tft');
  const units = [...host.querySelectorAll('.lm-tft-board > li.lm-tft-unit')];
  return {
    units: units.map((li) => ({
      name: li.querySelector('.lm-tft-unit-name').textContent,
      meta: li.querySelector('.lm-tft-unit-meta').textContent,
      items: li.querySelector('.lm-tft-unit-items').textContent,
    })),
    notes: [...host.querySelectorAll('.lm-tft-board > li.lm-tft-note')]
      .map((li) => li.textContent),
    lobby: [...host.querySelectorAll('.lm-tft-lobby > li')].map((li) => li.textContent),
  };
}"""


def _render(mock_server, pw_browser, body, mode="tft"):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    name = "last_match_tft.json" if mode == "tft" else "last_match_tft_merged.json"
    page.route(
        f"**/data/ui_mock/{name}",
        lambda route: route.fulfill(status=200, content_type="application/json",
                                    body=json.dumps(body)),
    )
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "!!document.querySelector('#lm-tft .lm-tft-hero .lm-tft-place')",
            timeout=10_000,
        )
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _stock():
    return json.loads(_STOCK.read_text(encoding="utf-8"))


def _with_unit0(**fields):
    body = _stock()
    body["match"]["board"][0].update(fields)
    return body


@pytest.mark.parametrize(("fixture", "mode"), [(_STOCK, "tft"), (_MERGED, "tft_merged")])
def test_the_stored_board_keeps_every_star_and_cost(mock_server, pw_browser, fixture, mode):
    body = json.loads(fixture.read_text(encoding="utf-8"))
    board = body["match"]["board"]
    out = _render(mock_server, pw_browser, body, mode)
    assert len(out["units"]) == len(board) == 9, out
    for u, row in zip(board, out["units"]):
        assert row["name"] == u["name"], (u, row)
        assert row["meta"] == f"{u['star']}-star - {u['cost']} cost", (u, row)
    assert out["units"][0]["items"] == "Infinity Edge, Last Whisper, Guinsoo's Rageblade"


@pytest.mark.parametrize(("star", "cost", "meta"), [
    (1, 1, "1-star - 1 cost"), (3, 5, "3-star - 5 cost"), (4, 2, "4-star - 2 cost"),
    (None, 4, "4 cost"), (2, None, "2-star"), (None, None, "-"),
])
def test_an_honest_star_and_cost_are_painted(mock_server, pw_browser, star, cost, meta):
    out = _render(mock_server, pw_browser, _with_unit0(star=star, cost=cost))
    assert out["units"][0]["meta"] == meta, (star, cost, out["units"][0])


_JUNK_STAR = [0, 5, 9, -1, 2.5, "3", "abc", True, {"s": 2}, [2]]


@pytest.mark.parametrize("junk", _JUNK_STAR)
def test_a_star_that_is_no_star_is_left_out(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with_unit0(star=junk, cost=5))
    assert out["units"][0]["meta"] == "5 cost", (junk, out["units"][0])


_JUNK_COST = [0, 6, 12, -1, 4.5, "5", "abc", True, {"c": 5}, [5]]


@pytest.mark.parametrize("junk", _JUNK_COST)
def test_a_cost_that_is_no_cost_is_left_out(mock_server, pw_browser, junk):
    out = _render(mock_server, pw_browser, _with_unit0(star=2, cost=junk))
    assert out["units"][0]["meta"] == "2-star", (junk, out["units"][0])


@pytest.mark.parametrize("junk", [None, 7, "Ashe", True, [1, 2]])
def test_a_board_row_that_is_no_unit_is_skipped_not_fatal(mock_server, pw_browser, junk):
    body = _stock()
    board = body["match"]["board"]
    names = [u["name"] for u in board]
    board.insert(3, junk)
    out = _render(mock_server, pw_browser, body)
    assert [r["name"] for r in out["units"]] == names, (junk, out["units"])
    assert out["notes"] == [], out["notes"]


def test_a_board_of_only_junk_rows_says_no_board_recorded(mock_server, pw_browser):
    body = _stock()
    body["match"]["board"] = [None, 3, "x"]
    out = _render(mock_server, pw_browser, body)
    assert out["units"] == [], out
    assert out["notes"] == ["no board recorded"], out


def test_a_unit_name_that_is_no_text_falls_back(mock_server, pw_browser):
    out = _render(mock_server, pw_browser, _with_unit0(name={"n": "Ashe"}))
    assert out["units"][0]["name"] == "DA_18_Ashe", out["units"][0]
    out = _render(mock_server, pw_browser,
                  _with_unit0(name=None, character_id={"id": 1}))
    assert out["units"][0]["name"] == "?", out["units"][0]


def test_an_item_row_that_is_no_item_is_skipped(mock_server, pw_browser):
    body = _stock()
    items = body["match"]["board"][0]["items"]
    items.insert(1, None)
    items.append({"name": {"x": 1}})
    out = _render(mock_server, pw_browser, body)
    assert out["units"][0]["items"] == "Infinity Edge, Last Whisper, Guinsoo's Rageblade", \
        out["units"][0]


def test_a_lobby_unit_that_is_no_unit_is_skipped_not_fatal(mock_server, pw_browser):
    body = json.loads(_MERGED.read_text(encoding="utf-8"))
    units = body["match"]["lobby"][0]["units"]
    first = units[0]["name"]
    units.insert(1, None)
    units.append(5)
    units.append({"name": {"n": "x"}})
    out = _render(mock_server, pw_browser, body, "tft_merged")
    row = out["lobby"][0]
    assert first in row, row
    for bad in ("null", "object", "undefined"):
        assert bad not in row, (bad, row)
    assert len(out["lobby"]) == 8, out["lobby"]
