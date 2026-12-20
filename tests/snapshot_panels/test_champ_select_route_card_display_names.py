"""
tests/snapshot_panels/test_champ_select_route_card_display_names.py
The champ select ROUTE CARDS name every champion by its display name (s144
lane uiux, S144-U-318 slice c), not by the id a route echoes back.

Slice (b) (48f9fc61a) moved the champ select cells onto
items_index.js champDisplayName(id). Four cards still printed an id-shaped
champion string that came back from a route or the engine:
  - the enemy win-rate slot tooltip ("your record vs ...") preferred
    /api/personal-vs `champ_name`, which is participants.champion_name (the
    Riot championName, an id such as "Khazix" / "Kaisa");
  - the "Your best build" head printed /api/personal-build `champion`, the
    id the champ select sent (routes_personal_build echoes champ_raw);
  - the "Skill order" subtitle printed /api/ds-skill-order `champion`, the
    same echoed id;
  - the ARAM COMP VERDICT read "SWAP -> <swap_to>", where swap_to is a bench
    entry the champ select sent as an id (aram_team_analyzer only accepts a
    swap target that is on that bench).

Contract pinned here, each with an id-shaped synthetic route payload:
  - every enemy win-rate tooltip (a record and a no-games answer) names the
    cell's display name, read from data/meta/ddragon_champions.json (the
    pipeline source), not from the code under test;
  - the best-build head and the skill order subtitle name the locked
    champion's display name;
  - the comp verdict reads "SWAP -> <display name>" while the swap
    highlight still lands on the bench cell whose data-bench-name is the id;
  - the verdict's swap target and reason are text, never markup;
  - with an index that carries no nameById (an old cached copy), every one
    of these falls back to the DDragon id - never blank, never "undefined".
"""
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_DD = json.loads((_ROOT / "data" / "meta" / "ddragon_champions.json")
                 .read_text(encoding="utf-8"))["data"]
_NAME = {cid: info["name"] for cid, info in _DD.items()}
_ID_BY_KEY = {str(info["key"]): cid for cid, info in _DD.items()}
_INDEX = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                    .read_text(encoding="utf-8"))
_MOCK = _ROOT / "web" / "data" / "ui_mock"

_NO_MOTION = (
    "addEventListener('DOMContentLoaded', () => {"
    " const s = document.createElement('style');"
    " s.textContent = '*, *::before, *::after { transition: none"
    " !important; animation: none !important; }';"
    " document.head.appendChild(s); });")

# The locked pick: Wukong, whose DDragon id is MonkeyKing.
_MY = 62
_WR_DAYS = 30


def _fixture(mode):
    return json.loads((_MOCK / f"champ_select_{mode}.json")
                      .read_text(encoding="utf-8"))


def _q(route, key):
    return (parse_qs(urlparse(route.request.url).query).get(key) or [""])[0]


def _json(route, doc):
    route.fulfill(status=200, body=json.dumps(doc),
                  content_type="application/json")


def _personal_vs(sample_n):
    """/api/personal-vs answer whose champ_name is the id, as the route's
    participants.champion_name read gives it."""
    def handler(route):
        cid = int(_q(route, "champ_id") or 0)
        _json(route, {
            "ok": True, "champ_id": cid,
            "champ_name": _ID_BY_KEY.get(str(cid), ""),
            "sample_n": sample_n, "wins": 3 if sample_n else 0,
            "losses": 1 if sample_n else 0, "wr_pct": 75 if sample_n else 0,
            "days": _WR_DAYS, "recent": [],
        })
    return handler


def _personal_build(route):
    # routes_personal_build echoes the champion it was sent (champ_raw).
    _json(route, {
        "champion": _q(route, "champion"), "champion_id": _MY, "mode": "sr",
        "games": 24, "win_rate": 0.5, "baseline_win_rate": 0.5,
        "confidence": "ok",
        "items": [{"item_id": 3071, "name": "Black Cleaver", "games": 12,
                   "wins": 7, "win_rate": 0.58, "adj_win_rate": 0.56,
                   "lift": 0.06, "is_boots": False}],
        "most_common_build": [3071],
    })


def _skill_order(route):
    # routes_ds_skill_order echoes the champion it was sent.
    _json(route, {
        "ok": True, "champion": _q(route, "champion"), "mode": "SR",
        "skill_order": ["Q", "E", "W", "Q", "Q", "R"],
        "max_order": ["Q", "E", "W"], "max_order_str": "Q > E > W",
        "ult_levels": [6, 11, 16],
    })


def _open(mock_server, pw_browser, mode, body, legacy=False, sample_n=4):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_NO_MOTION)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if legacy:
        old = json.dumps({k: v for k, v in _INDEX.items() if k != "nameById"})
        page.route("**/data/champions_index.json*",
                   lambda r: r.fulfill(status=200, body=old,
                                       content_type="application/json"))
    page.route(f"**/data/ui_mock/champ_select_{mode}.json*",
               lambda r: r.fulfill(status=200, body=json.dumps(body),
                                   content_type="application/json"))
    page.route("**/api/personal-vs*", _personal_vs(sample_n))
    page.route("**/api/personal-build*", _personal_build)
    page.route("**/api/ds-skill-order*", _skill_order)
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _sr_doc():
    doc = _fixture("sr")
    cs = doc["champ_select"]
    cs["my_champion"] = _MY
    for p in cs["my_team"]:
        if p.get("cellId") == cs["my_cell_id"]:
            p["championId"] = _MY
    return doc


_SR_READY = (
    "() => [...document.querySelectorAll('.csv-enemy-wr-slot[data-champ-id]')]"
    ".length >= 5 && [...document.querySelectorAll("
    "'.csv-enemy-wr-slot[data-champ-id]')].every((n) => n.title)"
    " && !document.getElementById('csv-personal-build').hidden"
    " && !document.getElementById('csv-sugg-ds-skill-order').hidden"
    " && !document.querySelector('#csv-personal-build[aria-busy],"
    " #csv-sugg-ds-skill-order[aria-busy]')")

_SR_READ = r"""() => ({
  wr: [...document.querySelectorAll('.csv-enemy-wr-slot[data-champ-id]')]
        .map((n) => ({key: n.dataset.champId, title: n.title})),
  pbw: (document.querySelector('#csv-personal-build .pbw-head-sub') || {})
        .textContent || null,
  dsso: (document.querySelector('#csv-sugg-ds-skill-order .dsso-head-sub')
         || {}).textContent || null,
})"""

_CACHE: dict = {}


def _sr(mock_server, pw_browser, legacy=False, sample_n=4):
    key = ("sr", legacy, sample_n)
    if key in _CACHE:
        return _CACHE[key]
    ctx, page, errors = _open(mock_server, pw_browser, "sr", _sr_doc(),
                              legacy=legacy, sample_n=sample_n)
    try:
        page.wait_for_function(_SR_READY, timeout=12_000)
        page.wait_for_timeout(200)
        out = page.evaluate(_SR_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    _CACHE[key] = out
    return out


def _want(cid, legacy):
    return cid if legacy else _NAME[cid]


def test_the_fixture_and_pick_exercise_names_that_differ():
    """Anchor: no vacuous pass - the locked pick and at least two enemies
    have a display name that is not their id."""
    assert _NAME[_ID_BY_KEY[str(_MY)]] != _ID_BY_KEY[str(_MY)]
    enemies = [_ID_BY_KEY[str(p["championId"])]
               for p in _fixture("sr")["champ_select"]["their_team"]]
    assert sum(_NAME[c] != c for c in enemies) >= 2, enemies


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_win_rate_tooltip_names_the_cell_champion(legacy, mock_server,
                                                  pw_browser):
    out = _sr(mock_server, pw_browser, legacy=legacy)
    assert len(out["wr"]) >= 5, out
    for r in out["wr"]:
        name = _want(_ID_BY_KEY[r["key"]], legacy)
        assert r["title"] == (f"your record vs {name} - last {_WR_DAYS}d"
                              " (3W 1L)"), r


def test_no_games_tooltip_names_the_cell_champion(mock_server, pw_browser):
    out = _sr(mock_server, pw_browser, sample_n=0)
    assert len(out["wr"]) >= 5, out
    for r in out["wr"]:
        name = _NAME[_ID_BY_KEY[r["key"]]]
        assert r["title"] == f"no games vs {name} in last {_WR_DAYS}d", r


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_best_build_and_skill_order_name_the_locked_pick(legacy, mock_server,
                                                         pw_browser):
    out = _sr(mock_server, pw_browser, legacy=legacy)
    name = _want(_ID_BY_KEY[str(_MY)], legacy)
    assert out["pbw"] is not None and out["pbw"].startswith(
        f"{name}: items you win with"), out["pbw"]
    assert out["dsso"] == name, out["dsso"]


_ARAM_READ = r"""() => ({
  rec: (document.querySelector('.csv-bench-verdict-rec') || {}).textContent
       || null,
  recTags: document.querySelectorAll('.csv-bench-verdict-rec *').length,
  reason: (document.querySelector('.csv-bench-verdict-reason') || {})
          .textContent || null,
  reasonTags: document.querySelectorAll('.csv-bench-verdict-reason *').length,
  swap: [...document.querySelectorAll('.csv-bench-cell.is-verdict-swap')]
        .map((c) => c.dataset.benchName),
})"""


def _aram(mock_server, pw_browser, swap_to, reason, legacy=False):
    doc = _fixture("aram")
    doc["aram_comp_verdict"]["swap_to"] = swap_to
    doc["aram_comp_verdict"]["reason"] = reason
    ctx, page, errors = _open(mock_server, pw_browser, "aram", doc,
                              legacy=legacy)
    try:
        page.wait_for_function(
            "() => !!document.querySelector('.csv-bench-verdict-rec')"
            " && document.querySelectorAll('.csv-bench-cell').length >= 10",
            timeout=12_000)
        page.wait_for_timeout(200)
        out = page.evaluate(_ARAM_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    return out


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_comp_verdict_swap_names_the_display_name(legacy, mock_server,
                                                  pw_browser):
    # The bench carries MissFortune (21); the engine names a swap target by
    # the bench entry the champ select sent, i.e. the id.
    bench = [_ID_BY_KEY[str(c)]
             for c in _fixture("aram")["champ_select"]["bench"]]
    assert "MissFortune" in bench and _NAME["MissFortune"] != "MissFortune"
    out = _aram(mock_server, pw_browser, "MissFortune", "Needs a carry.",
                legacy=legacy)
    assert out["rec"] == "SWAP -> " + _want("MissFortune", legacy), out
    # The highlight still matches on the id.
    assert out["swap"] == ["MissFortune"], out


def test_comp_verdict_strings_are_text_not_markup(mock_server, pw_browser):
    out = _aram(mock_server, pw_browser, "<i>Ashe</i>",
                "<b>engage</b> & peel")
    assert out["rec"] == "SWAP -> <i>Ashe</i>", out
    assert out["recTags"] == 0, out
    assert out["reason"] == "<b>engage</b> & peel", out
    assert out["reasonTags"] == 0, out
