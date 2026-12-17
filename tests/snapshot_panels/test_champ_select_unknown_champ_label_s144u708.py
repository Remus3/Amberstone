"""
tests/snapshot_panels/test_champ_select_unknown_champ_label_s144u708.py
A champion id the local champion index does not hold reads a plain
"Unknown champion" everywhere champ select names it - never the internal
"cid:<n>" token (s144 lane uiux, S144-U-708).

Real path: Riot ships a new champion and a lobby picks it before the local
DDragon mirror (web/data/champions_index.json) is refreshed. renderChampSelectView
(web/js/panels/champ_select.js) only paints once CHAMPS.ready, so this is never
a load race: the id is simply absent from the loaded index.

MEASURED headless before the fix (/?ui_mock=1&mode=<sr|aram|arena>
#champ-select, the mode's champ select fixture with one ally, one enemy (and
in ARAM one bench slot) set to a synthetic id the index lacks):
  - SR / ARAM team cell .csv-team-cell-nm read "cid:<n>" (_csvRenderTeam);
  - the ARAM bench cell's title and aria-label read "Swap to cid:<n>";
  - the Arena duo cell and enemy sub-team cell names, and their portrait
    alts, read "cid:<n>".
The counter list (_csvCounterName) drew the same token for an unknown id
with no served name; it shares the one label.

Contract pinned here, in each mode at the 1920x920 baseline and at 920x1280:
  - no visible text, title, alt or aria-label inside #view-champ-select
    holds "cid:";
  - each unknown cell's name (or, for the icon-only bench cell, its
    title / aria-label) names "Unknown champion", and every shown one is
    whole (scrollWidth <= clientWidth);
  - the control: a known champion beside it still reads its DDragon
    display name.
The synthetic id is not a Riot id of any kind (RM-906): it is a number the
DDragon catalogue does not use.
"""

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_INDEX = Path(__file__).resolve().parents[2] / "web" / "data" / "champions_index.json"
_UNKNOWN_ID = 9999
_LABEL = "Unknown champion"
_VPS = [(1920, 920), (920, 1280)]
_MODES = ["sr", "aram", "arena"]


def _set_row(rows: list, cell_id: int, cid: int) -> None:
    for p in rows:
        if p.get("cellId") == cell_id:
            p["championId"] = cid
            if p.get("champion_locked"):
                p["champion_locked"] = cid
            if p.get("champion_pick_intent"):
                p["champion_pick_intent"] = cid


def _fixture(mode: str) -> dict:
    data = json.loads((_MOCK / f"champ_select_{mode}.json").read_text(encoding="utf-8"))
    cs = data["champ_select"]
    me = cs.get("my_cell_id")
    if mode == "arena":
        mine = next(t for t in cs["arena_teams"] if t["is_me"])
        mate = next(c for c in mine["cells"] if c["cellId"] != me)
        mate["championId"] = _UNKNOWN_ID
        _set_row(cs["my_team"], mate["cellId"], _UNKNOWN_ID)
        foe = next(t for t in cs["arena_teams"] if not t["is_me"])["cells"][0]
        foe["championId"] = _UNKNOWN_ID
        _set_row(cs["their_team"], foe["cellId"], _UNKNOWN_ID)
        return data
    ally = next(p for p in cs["my_team"] if p["cellId"] != me)
    _set_row(cs["my_team"], ally["cellId"], _UNKNOWN_ID)
    _set_row(cs["their_team"], cs["their_team"][0]["cellId"], _UNKNOWN_ID)
    if mode == "aram":
        cs["bench"][0] = _UNKNOWN_ID
    return data


_READ = """(label) => {
  const sec = document.getElementById('view-champ-select');
  const attrs = [];
  sec.querySelectorAll('[title], [alt], [aria-label]').forEach((e) => {
    for (const a of ['title', 'alt', 'aria-label']) {
      const v = e.getAttribute(a);
      if (v != null) attrs.push(a + '=' + v);
    }
  });
  const whole = (n) => ({text: n.textContent.trim(),
                         cut: n.scrollWidth - n.clientWidth,
                         shown: n.getClientRects().length > 0});
  const names = [...sec.querySelectorAll(
    '.csv-team-cell-nm, .csv-duo-cell-name, .csv-arena-cell-name')].map(whole);
  const bench = [...sec.querySelectorAll('.csv-bench-cell')].map((c) => ({
    title: c.getAttribute('title'), aria: c.getAttribute('aria-label')}));
  return {text: sec.innerText, attrs, names, bench};
}"""


def _render(mock_server, pw_browser, mode, vp):
    mock_server._store["data"] = {}
    body = json.dumps(_fixture(mode))
    ctx = pw_browser.new_context(viewport={"width": vp[0], "height": vp[1]})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(f"**/data/ui_mock/champ_select_{mode}.json*",
               lambda r: r.fulfill(status=200, body=body,
                                   content_type="application/json"))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        # The view paints only after CHAMPS.ready; wait until the unknown
        # champion's cell has drawn a name, whatever it reads.
        page.wait_for_function(
            "() => [...document.querySelectorAll('#view-champ-select"
            " .csv-team-cell-nm, #view-champ-select .csv-arena-cell-name')]"
            ".some((n) => /cid:|Unknown champion/.test(n.textContent))",
            timeout=10_000)
        page.evaluate("() => document.fonts.ready")
        got = page.evaluate(_READ, _LABEL)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return got


@pytest.fixture(scope="module")
def rendered():
    return {}


def _get(rendered, mock_server, pw_browser, mode, vp):
    key = (mode, vp)
    if key not in rendered:
        rendered[key] = _render(mock_server, pw_browser, mode, vp)
    return rendered[key]


@pytest.mark.parametrize("vp", _VPS, ids=[f"{w}x{h}" for w, h in _VPS])
@pytest.mark.parametrize("mode", _MODES)
def test_no_cid_token_reaches_a_reader(rendered, mock_server, pw_browser, mode, vp):
    got = _get(rendered, mock_server, pw_browser, mode, vp)
    assert "cid:" not in got["text"], [
        ln for ln in got["text"].splitlines() if "cid:" in ln]
    assert not [a for a in got["attrs"] if "cid:" in a], [
        a for a in got["attrs"] if "cid:" in a]


@pytest.mark.parametrize("vp", _VPS, ids=[f"{w}x{h}" for w, h in _VPS])
@pytest.mark.parametrize("mode", _MODES)
def test_unknown_champion_is_named_whole(rendered, mock_server, pw_browser, mode, vp):
    got = _get(rendered, mock_server, pw_browser, mode, vp)
    unknown = [n for n in got["names"] if n["text"] == _LABEL]
    # SR / ARAM: the enemy team cell (the view draws no ally team-cell list
    # in either mode; an ally's pick is a portrait, and the scan above
    # covers its title / alt). Arena: the duo teammate and one enemy
    # sub-team cell.
    assert len(unknown) == (2 if mode == "arena" else 1), got["names"]
    assert all(n["shown"] and n["cut"] <= 0 for n in unknown), unknown
    if mode == "aram":
        first = got["bench"][0]
        assert first["title"] == f"Swap to {_LABEL}", got["bench"]
        assert first["aria"] == f"Swap to {_LABEL}", got["bench"]


@pytest.mark.parametrize("mode", _MODES)
def test_known_champions_keep_their_display_names(rendered, mock_server, pw_browser, mode):
    got = _get(rendered, mock_server, pw_browser, mode, _VPS[0])
    display = set(json.loads(_INDEX.read_text(encoding="utf-8"))["nameById"].values())
    known = [n["text"] for n in got["names"] if n["shown"] and n["text"] in display]
    assert len(known) >= 2, got["names"]
