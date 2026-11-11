"""
tests/snapshot_panels/test_champ_select_pickban_display_names.py
The champ select PICK / BAN recommendations name every champion by its
display name (s144 lane uiux, S144-U-318 slice d), and every string the
pickban-recs route serves is text, never markup.

/api/champ-select/pickban-recs builds its pick, last-in-queue, counter-ban
and struggle-ban rows from participants.champion_name (dashboard/
routes_pickban.py _query_performance_band / _query_last_in_queue /
_query_loss_matchups), which is the Riot championName - an id such as
"MonkeyKing" / "KogMaw" / "FiddleSticks". _csvRenderPickBan printed that
string raw in the PICK cell, the BAN cell, both cell titles and the WHY
THESE line, and interpolated it, the served reason and the cleanse
advisory into innerHTML unescaped.

Contract pinned here, with a synthetic id-shaped pickban-recs payload:
  - a row whose champId the index knows names the index display name, read
    from data/meta/ddragon_champions.json (the pipeline source, not the
    code under test), in the cell, the cell title and the WHY THESE line;
  - a row whose champId the index does not know keeps the served name;
  - with an index that carries no nameById (an old cached copy) a known
    row names the DDragon id (CHAMPS.byId) - never blank, never undefined;
  - a served name, reason or advisory holding markup renders as text: no
    element is created inside the PICK / BAN / WHY THESE sections;
  - ids stay ids: data-pick-id / data-ban-id still carry the champId;
  - at 1366 x 768 the longest names ("Nunu & Willump", "Aurelion Sol") and
    a WHY THESE line led by one are shown whole: the cell name and the
    reason line wrap inside their box instead of an ellipsis cutting them.
"""
import json
from pathlib import Path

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

# Known rows, served as the Riot championName (the id; FiddleSticks is the
# match-v5 casing quirk the DDragon id "Fiddlesticks" does not share).
_PICKS = [(62, "MonkeyKing"), (9, "FiddleSticks"), (136, "AurelionSol")]
_BANS = [(96, "KogMaw"), (421, "RekSai"), (36, "DrMundo")]
# Unknown ids: the served name is all the panel has.
_LAST = (99999, "<i>Nu</i>")
_STRUGGLE = (99998, "A<b>B</b>")
_PICK_REASON = "67% WR - 6 games - <3 losses"
_ADVISORY = "enemy CC heavy (2 champs incl. <u>Leona</u>) - consider Cleanse"


def _recs():
    return {
        "ok": True,
        "performance_picks": [
            {"champId": cid, "champName": nm, "reason": _PICK_REASON}
            for cid, nm in _PICKS],
        "performance_bans": [
            {"champId": cid, "name": nm, "pct": 67, "encounters": 6,
             "losses": 4} for cid, nm in _BANS],
        "last_in_queue": {"champId": _LAST[0], "champName": _LAST[1],
                          "reason": "last played in this queue"},
        "struggle_ban": {"champId": _STRUGGLE[0], "name": _STRUGGLE[1],
                         "pct": 60, "encounters": 5, "losses": 3},
        "cleanse_advisory": _ADVISORY,
    }


def _fixture():
    return json.loads((_MOCK / "champ_select_sr.json")
                      .read_text(encoding="utf-8"))


_READY = (
    "() => document.querySelectorAll("
    "'#csv-picks-target .csv-pb168-pick[data-pick-id]').length === 4"
    " && document.querySelectorAll("
    "'#csv-picks-target .csv-pb168-pick .csv-pb168-icon img').length >= 3"
    " && document.querySelectorAll("
    "'#csv-pickban-body .csv-pb168-ban .csv-pb168-icon img').length === 3")

_READ = r"""() => {
  const cells = (sel) => [...document.querySelectorAll(sel)].map((c) => ({
    id: c.dataset.pickId || c.dataset.banId || null,
    name: (c.querySelector('.csv-pb168-name') || {}).textContent || null,
    title: c.title,
    tags: c.querySelectorAll('.csv-pb168-name *').length,
  }));
  const expl = document.querySelector('#csv-pickban-body .csv-pb168-expl-body');
  return {
    picks: cells('#csv-picks-target .csv-pb168-pick'),
    bans: cells('#csv-pickban-body .csv-pb168-ban'),
    expl: expl ? [...expl.children].map((n) => n.textContent) : null,
    explCut: expl ? [...expl.children].filter((n) =>
      n.scrollWidth > n.clientWidth).map((n) => n.textContent) : null,
    explBody: expl ? expl.scrollHeight - expl.clientHeight : null,
    nameCut: [...document.querySelectorAll(
      '#csv-picks-target .csv-pb168-pick .csv-pb168-name')]
      .filter((n) => n.scrollWidth > n.clientWidth
              || n.scrollHeight > n.clientHeight + 1)
      .map((n) => n.textContent),
    explTags: expl ? expl.querySelectorAll(':scope > * *').length : -1,
    injected: document.querySelectorAll(
      '#csv-picks-target i, #csv-picks-target b, #csv-picks-target u,'
      + ' #csv-pickban-body i, #csv-pickban-body b, #csv-pickban-body u')
      .length,
  };
}"""

_CACHE: dict = {}


def _read(mock_server, pw_browser, legacy, viewport=(1920, 920), recs=None):
    key = (legacy, viewport, recs is not None)
    if key in _CACHE:
        return _CACHE[key]
    body = json.dumps(recs if recs is not None else _recs())
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        viewport={"width": viewport[0], "height": viewport[1]})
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
    doc = _fixture()
    page.route("**/data/ui_mock/champ_select_sr.json*",
               lambda r: r.fulfill(status=200, body=json.dumps(doc),
                                   content_type="application/json"))
    page.route("**/api/champ-select/pickban-recs*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    page.route("**/api/minimap-crop*", lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_READY, timeout=12_000)
        page.wait_for_timeout(300)
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    _CACHE[key] = out
    return out


def _want(cid, legacy):
    dd = _ID_BY_KEY[str(cid)]
    return dd if legacy else _NAME[dd]


def test_the_payload_exercises_names_that_differ():
    """Anchor: no vacuous pass - every known row's served name differs from
    its display name, and the old-index fallback (the DDragon id) differs
    from the served name for the casing-quirk row."""
    for cid, served in _PICKS + _BANS:
        assert _NAME[_ID_BY_KEY[str(cid)]] != served, (cid, served)
    assert _ID_BY_KEY["9"] != "FiddleSticks"
    for cid, _ in (_LAST, _STRUGGLE):
        assert str(cid) not in _INDEX.get("byId", {}), cid


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_pick_cells_name_the_display_name(legacy, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, legacy)
    want = [_want(cid, legacy) for cid, _ in _PICKS] + [_LAST[1]]
    assert [c["name"] for c in out["picks"]] == want, out["picks"]
    assert [c["title"] for c in out["picks"]] == (
        [f"{n} - {_PICK_REASON}" for n in want[:3]]
        + [f"{_LAST[1]} - last played in this queue"]), out["picks"]
    # Ids stay ids.
    assert [c["id"] for c in out["picks"]] == (
        [str(cid) for cid, _ in _PICKS] + [str(_LAST[0])]), out["picks"]


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_ban_cells_name_the_display_name(legacy, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, legacy)
    want = [_want(cid, legacy) for cid, _ in _BANS] + [_STRUGGLE[1]]
    assert [c["name"] for c in out["bans"]] == want, out["bans"]
    assert [c["title"] for c in out["bans"]] == (
        [f"{n} - beats you 67% (4/6)" for n in want[:3]]
        + [f"{_STRUGGLE[1]} - beats you 60% (3/5)"]), out["bans"]
    assert [c["id"] for c in out["bans"]] == (
        [str(cid) for cid, _ in _BANS] + [str(_STRUGGLE[0])]), out["bans"]


@pytest.mark.parametrize("legacy", [False, True], ids=["index", "old-index"])
def test_why_these_names_the_display_name(legacy, mock_server, pw_browser):
    out = _read(mock_server, pw_browser, legacy)
    want = [_want(cid, legacy) for cid, _ in _PICKS]
    assert out["expl"] == (
        [_ADVISORY]
        + [f"{n}: {_PICK_REASON} (performance)" for n in want]
        + [f"{_LAST[1]}: last played in this queue (last in queue)"]
    ), out["expl"]


def test_served_strings_are_text_not_markup(mock_server, pw_browser):
    out = _read(mock_server, pw_browser, False)
    assert out["injected"] == 0, out
    assert out["explTags"] == 0, out
    assert all(c["tags"] == 0 for c in out["picks"] + out["bans"]), out


def _long_recs():
    """Real-shaped rows (routes_pickban.py reason strings) whose display
    names are the longest the pick row meets."""
    doc = _recs()
    doc["performance_picks"] = [
        {"champId": 20, "champName": "Nunu",
         "reason": "67% WR - 6 games - safe pick"},
        {"champId": 136, "champName": "AurelionSol",
         "reason": "60% WR - 5 games - safe pick"},
        {"champId": 36, "champName": "DrMundo",
         "reason": "55% WR - 4 games - safe pick"}]
    doc["last_in_queue"] = {"champId": 59, "champName": "JarvanIV",
                            "reason": "last played in this queue - lost"}
    doc["cleanse_advisory"] = None
    return doc


def test_long_names_and_reasons_show_whole_at_1366(mock_server, pw_browser):
    out = _read(mock_server, pw_browser, False, viewport=(1366, 768),
                recs=_long_recs())
    names = [c["name"] for c in out["picks"]]
    assert names == [_NAME["Nunu"], _NAME["AurelionSol"], _NAME["DrMundo"],
                     _NAME["JarvanIV"]], names
    assert out["nameCut"] == [], out["nameCut"]
    assert len(out["expl"]) == 4, out["expl"]
    assert out["explCut"] == [], out["explCut"]
    assert out["explBody"] == 0, out
