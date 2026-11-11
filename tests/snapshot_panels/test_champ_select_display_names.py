"""
tests/snapshot_panels/test_champ_select_display_names.py
The champ select CELLS name every champion by its display name (s144 lane
uiux, S144-U-318 slice b), not by its DDragon file id.

web/js/panels/champ_select.js wrote `_csChampName(cid)` - the DDragon id
from CHAMPS.byId - as the visible text of every champion cell, so the view
read "LeeSin", "Khazix", "Kaisa", "DrMundo", "MonkeyKing" (Wukong),
"Nunu" (Nunu & Willump). Slice (a) (49871617f) gave the champions index a
nameById map and items_index.js champDisplayName(id); this slice makes the
cells call it.

Contract pinned here (scope: the cells of slice b only; the route-id cards
- win-rate tooltip, best-build head, skill order, comp verdict - are slice
c, Pick & Ban is slice d):
  - every SR / ARAM enemy name cell, every Arena enemy sub-team cell and
    duo cell (text and portrait alt), every ARAM bench cell title and alt,
    and the My Pick hero name, portrait alt and LOCK IN label are the
    DDragon display name of that cell's champion, read from
    data/meta/ddragon_champions.json (the pipeline source), not from the
    code under test;
  - the ids stay ids where they are keys: the bench cell's
    data-bench-name and the team cell's data-cid are unchanged;
  - with an index that carries no nameById (an old cached copy), every
    cell falls back to the DDragon id - never blank, never "undefined";
  - the SR enemy name column is a fixed 90 px, so a long display name
    wraps inside its cell (at most two lines, nothing cut) instead of an
    ellipsis cut; a short name keeps the one-line 40 px row.
"""
import json
import re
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

_READ = r"""() => {
  const sec = document.getElementById('view-champ-select');
  const imgOf = (c) => c.querySelector('img');
  const imgId = (c) => {
    const i = imgOf(c);
    const m = i ? /\/img\/champion\/([^/.]+)\.png/.exec(i.getAttribute('src')) : null;
    return m ? m[1] : null;
  };
  const team = [...sec.querySelectorAll('.csv-team-cell')]
    .filter((li) => li.dataset.cid && li.dataset.cid !== '0')
    .map((li) => ({key: li.dataset.cid,
                   text: li.querySelector('.csv-team-cell-nm').textContent}));
  const arena = [...sec.querySelectorAll('.csv-arena-cell:not(.is-empty)')]
    .map((c) => ({id: imgId(c), alt: (imgOf(c) || {}).alt || null,
                  text: c.querySelector('.csv-arena-cell-name').textContent}));
  const duo = [...sec.querySelectorAll('.csv-duo-cell:not(.is-empty)')]
    .map((c) => ({id: imgId(c), alt: (imgOf(c) || {}).alt || null,
                  text: c.querySelector('.csv-duo-cell-name').textContent}));
  const bench = [...sec.querySelectorAll('.csv-bench-cell')]
    .map((c) => ({key: c.dataset.benchId, title: c.getAttribute('title'),
                  dataName: c.dataset.benchName,
                  alt: (imgOf(c) || {}).alt || null}));
  return {team, arena, duo, bench};
}"""

# Named cells the served fixture draws per mode: the dashboard renders the
# enemy list only (no #csv-allies-list in web/index.html), five cells on SR
# and ARAM; Arena draws ten enemy sub-team cells plus the duo row.
_MIN = {"sr": 5, "aram": 5, "arena": 10}
_TEAM = ("document.querySelectorAll("
         "'.csv-team-cell[data-cid]:not([data-cid=\"0\"])').length >= 5")
_READY = {
    "sr": _TEAM,
    "aram": _TEAM + " && document.querySelectorAll('.csv-bench-cell').length >= 10",
    "arena": "document.querySelectorAll('.csv-arena-cell:not(.is-empty)').length >= 10",
}
_NO_MOTION = (
    "addEventListener('DOMContentLoaded', () => {"
    " const s = document.createElement('style');"
    " s.textContent = '*, *::before, *::after { transition: none"
    " !important; animation: none !important; }';"
    " document.head.appendChild(s); });")

_CACHE: dict = {}


def _fixture(mode):
    return json.loads((_MOCK / f"champ_select_{mode}.json")
                      .read_text(encoding="utf-8"))


def _open(mock_server, pw_browser, mode, vp=(1920, 920), body=None,
          legacy=False):
    """A page on the champ select view; returns (ctx, page, errors)."""
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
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
    if body is not None:
        page.route(f"**/data/ui_mock/champ_select_{mode}.json*",
                   lambda r: r.fulfill(status=200, body=body,
                                       content_type="application/json"))
    page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
              wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _measure(mock_server, pw_browser, mode, legacy=False):
    key = (mode, legacy)
    if key in _CACHE:
        return _CACHE[key]
    ctx, page, errors = _open(mock_server, pw_browser, mode, legacy=legacy)
    try:
        page.wait_for_function(_READY[mode], timeout=10_000)
        page.wait_for_timeout(300)
        out = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors ({mode}): {errors[:3]}"
    _CACHE[key] = out
    return out


def _rows(out):
    """(DDragon id, visible text) for every named cell."""
    rows = [(_ID_BY_KEY[r["key"]], r["text"]) for r in out["team"]]
    rows += [(r["id"], r["text"]) for r in out["arena"] + out["duo"]]
    return rows


def test_fixtures_hold_champions_whose_names_differ():
    """Anchor: the served fixtures must exercise the defect at all."""
    seen = set()
    for m in ("sr", "aram", "arena"):
        doc = (_MOCK / f"champ_select_{m}.json").read_text(encoding="utf-8")
        for k in re.findall(r'"championId":\s*(\d+)', doc):
            cid = _ID_BY_KEY.get(k)
            if cid and _NAME[cid] != cid:
                seen.add(cid)
    assert {"LeeSin", "Khazix", "Kaisa", "DrMundo"} <= seen, seen


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_every_cell_shows_the_display_name(mode, mock_server, pw_browser):
    out = _measure(mock_server, pw_browser, mode)
    rows = _rows(out)
    assert len(rows) >= _MIN[mode], out
    wrong = [(cid, text, _NAME[cid]) for cid, text in rows
             if text != _NAME[cid]]
    assert not wrong, (mode, wrong)
    # At least one cell must actually differ from its id (no vacuous pass).
    assert any(_NAME[cid] != cid for cid, _ in rows), rows
    # The Arena portraits are read by a person too.
    for r in out["arena"] + out["duo"]:
        assert r["alt"] == _NAME[r["id"]], (mode, r)


def test_bench_titles_use_the_display_name_and_keys_stay_ids(
        mock_server, pw_browser):
    out = _measure(mock_server, pw_browser, "aram")
    assert len(out["bench"]) >= 10, out["bench"]
    for b in out["bench"]:
        cid = _ID_BY_KEY[b["key"]]
        assert b["title"] == f"Swap to {_NAME[cid]}", b
        assert b["alt"] == _NAME[cid], b
        assert b["dataName"] == cid, b
    assert any(_NAME[_ID_BY_KEY[b["key"]]] != _ID_BY_KEY[b["key"]]
               for b in out["bench"]), out["bench"]


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_an_index_without_display_names_falls_back_to_the_id(
        mode, mock_server, pw_browser):
    out = _measure(mock_server, pw_browser, mode, legacy=True)
    rows = _rows(out)
    assert len(rows) >= _MIN[mode], out
    for cid, text in rows:
        assert text == cid, (mode, cid, text)
    for r in out["arena"] + out["duo"]:
        assert r["alt"] == r["id"], (mode, r)
    for b in out["bench"]:
        cid = _ID_BY_KEY[b["key"]]
        assert b["title"] == f"Swap to {cid}", b
        assert b["alt"] == cid, b
        assert b["dataName"] == cid, b


@pytest.mark.parametrize("cid,want", [(20, "Nunu & Willump"),
                                      (62, "Wukong")])
def test_lock_button_and_portrait_name_the_display_name(
        cid, want, mock_server, pw_browser):
    """The central pane's hero name, LOCK IN label and portrait alt (the
    hovered pick). Nunu & Willump carries an ampersand, so the label must
    be uppercased BEFORE it is escaped, or the markup reads "&AMP;"."""
    assert _ID_BY_KEY[str(cid)] != want  # the id differs from the name
    doc = _fixture("sr")
    doc["champ_select"]["my_champion"] = cid
    doc["champ_select"]["my_completed"] = False
    for p in doc["champ_select"]["my_team"]:
        if p.get("cellId") == doc["champ_select"]["my_cell_id"]:
            p["championId"] = cid
    ctx, page, errors = _open(mock_server, pw_browser, "sr",
                              body=json.dumps(doc))
    try:
        page.wait_for_selector("#csv-lock-btn", timeout=10_000)
        got = page.evaluate(
            "() => ({btn: document.getElementById('csv-lock-btn').textContent,"
            " hero: document.getElementById('csv-mypick-name').textContent,"
            " heroCut: (() => { const n = document.getElementById("
            "'csv-mypick-name'); return n.scrollWidth - n.clientWidth; })(),"
            " cid: document.getElementById('csv-lock-btn').dataset.cid,"
            " alt: (document.querySelector("
            "'#view-champ-select .csv-card-mypick img') || {}).alt || null})")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["btn"] == "LOCK IN " + want.upper(), got
    assert got["alt"] == want, got
    assert got["hero"] == want, got
    assert got["heroCut"] <= 0, got
    assert got["cid"] == str(cid), got  # the lock still sends the id


# The longest DDragon display names an SR enemy cell can hold; "Nunu" and
# "Renata" fit the fixed 90 px column as ids, but "Nunu & Willump" and
# "Renata Glasc" do not on one line.
_LONG_ENEMIES = [20, 136, 21, 223, 888]

_NAMES = r"""() => [...document.querySelectorAll(
    '#csv-enemies-list .csv-team-cell-nm')].map((n) => {
  const r = n.getBoundingClientRect(), c = n.closest('li').getBoundingClientRect();
  const cs = getComputedStyle(n);
  return {t: n.textContent, cutX: n.scrollWidth - n.clientWidth,
          cutY: n.scrollHeight - n.clientHeight, outR: r.right - c.right,
          outB: r.bottom - c.bottom, outT: c.top - r.top,
          lines: Math.round((r.height - parseFloat(cs.paddingTop)
                             - parseFloat(cs.paddingBottom))
                            / parseFloat(cs.lineHeight)),
          rowH: c.height};
})"""


def _enemy_names(mock_server, pw_browser, vp, long_roster):
    doc = _fixture("sr")
    if long_roster:
        for i, p in enumerate(doc["champ_select"]["their_team"]):
            p["championId"] = _LONG_ENEMIES[i % len(_LONG_ENEMIES)]
    ctx, page, errors = _open(mock_server, pw_browser, "sr", vp=vp,
                              body=json.dumps(doc))
    try:
        page.wait_for_function(_READY["sr"], timeout=10_000)
        page.wait_for_timeout(300)
        rows = page.evaluate(_NAMES)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return rows


@pytest.mark.parametrize("vp", [(1920, 920), (1366, 768), (380, 800)],
                         ids=["1920x920", "1366x768", "380x800"])
def test_long_enemy_names_wrap_whole_inside_the_cell(vp, mock_server,
                                                     pw_browser):
    rows = _enemy_names(mock_server, pw_browser, vp, long_roster=True)
    want = [_NAME[_ID_BY_KEY[str(k)]] for k in _LONG_ENEMIES]
    assert [r["t"] for r in rows] == want, rows
    for r in rows:
        assert r["cutX"] <= 0 and r["cutY"] <= 0, (vp, r)
        assert r["outR"] <= 0.5 and r["outB"] <= 0.5 and r["outT"] <= 0.5, (
            vp, r)
        assert 1 <= r["lines"] <= 2, (vp, r)
    assert any(r["lines"] == 2 for r in rows), rows  # the wrap is exercised


def test_short_enemy_names_keep_the_one_line_row(mock_server, pw_browser):
    rows = _enemy_names(mock_server, pw_browser, (1920, 920),
                        long_roster=False)
    assert len(rows) == 5, rows
    for r in rows:
        assert r["lines"] == 1, r
        assert r["cutX"] <= 0, r
        assert abs(r["rowH"] - 40) < 1, r
