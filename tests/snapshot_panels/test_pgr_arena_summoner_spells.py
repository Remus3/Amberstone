"""
tests/snapshot_panels/test_pgr_arena_summoner_spells.py.

The Post Game Review draws an Arena game's summoner spells (session 144,
lane uiux, S144-U-533; the spell and rune half of S144-U-527).

THE DEFECT. Every recorded Arena participant in rewind_history.db (2414
rows over map 30, read-only) casts the two CHERRY spells, 2201 (Flee,
SummonerCherryHold) and 2202 (Flash, SummonerCherryFlash), in either order,
and carries no runes (keystone, both styles and every perk 0). The three
hand-kept spell maps the page reads had neither id:
  - web/js/lib/summoner_spells.js SUM_SPELLS / SUM_NAMES (the LOADOUT card,
    web/js/panels/pgr_loadout.js), so a real Arena card lost its whole
    Spells row although both icons ship in data/icons/spells/;
  - web/js/panels/last_match.js and web/js/panels/historical_pgr.js
    SUMMONER_SPELL_BY_ID (the Team Comp roster), so every Arena roster row
    drew two blank spell boxes.
The roster maps also sent id 55 to "SummonerSmiteSweep", a key no tracked
DDragon summoner.json carries (55 is Summoner_UltBookSmitePlaceholder), so
that icon could only fail on the mirror and the CDN alike.
The ui_mock Arena fixture hid all of it: it gave every player Flash / Heal
(4 / 7) and the operator an SR rune page.

Rule pinned here:
- every id in the three maps resolves to the DDragon key (and, for
  SUM_NAMES, the DDragon name) of data/meta/ddragon_summoner_spells.json,
  and 2201 / 2202 are in all three;
- every SUM_SPELLS slug has its icon in data/icons/spells/;
- the Arena mock carries the recorded values: each row one of the two
  recorded CHERRY orders, the operator no runes;
- rendered from that mock (live view and archive view, 1920x1080 and
  1920x920): the LOADOUT card's Spells row draws Flash and Flee in the
  fixture's order, and every Team Comp roster row draws both CHERRY spell
  icons, no blank spell box.
Drive path: test_pgr_team_comp_arena_subteam.py's _open. Synthetic names
only (RM-906).
"""

import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import (
    ARENA, _identity, _open,
)
from tests.snapshot_panels.test_ui_mock_arena_enriched_shape import (
    ROOT, _enriched,
)

DDRAGON = ROOT / "data" / "meta" / "ddragon_summoner_spells.json"
SPELL_ICONS = ROOT / "data" / "icons" / "spells"
LIB = ROOT / "web" / "js" / "lib" / "summoner_spells.js"
PANELS = [ROOT / "web" / "js" / "panels" / "last_match.js",
          ROOT / "web" / "js" / "panels" / "historical_pgr.js"]

CHERRY = {2201: ("SummonerCherryHold", "Flee"),
          2202: ("SummonerCherryFlash", "Flash")}
RECORDED_ORDERS = {(2202, 2201), (2201, 2202)}

_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _ddragon():
    data = json.loads(DDRAGON.read_text(encoding="utf-8"))["data"]
    return {int(v["key"]): (k, v["name"]) for k, v in data.items()}


def _js_map(text, name):
    """Parse `const|export const <name> = { id: "value", ... };`."""
    m = re.search(r"const\s+" + name + r"\s*=\s*\{(.*?)\};", text, re.S)
    assert m, name
    body = re.sub(r"//[^\n]*", "", m.group(1))
    pairs = re.findall(r"(\d+)\s*:\s*\"([^\"]*)\"", body)
    assert pairs, name
    return {int(k): v for k, v in pairs}


def _lib_rows(text):
    """The lib's (id -> slug, id -> name) maps; reads the one-row-per-spell table.

    Main's summoner_spells.js keeps one `[id, "Slug", "Name"]` row per spell in
    `_SPELLS` (SUM_SPELLS / SUM_NAMES are derived from it); the older shape was
    two literal maps, still read here when present.
    """
    m = re.search(r"const\s+_SPELLS\s*=\s*\[(.*?)\n\];", text, re.S)
    if m is None:
        return _js_map(text, "SUM_SPELLS"), _js_map(text, "SUM_NAMES")
    body = re.sub(r"//[^\n]*", "", m.group(1))
    rows = re.findall(r"\[\s*(\d+)\s*,\s*\"([^\"]*)\"\s*,\s*\"([^\"]*)\"\s*\]", body)
    assert rows, "_SPELLS"
    return ({int(i): slug for i, slug, _n in rows},
            {int(i): name for i, _s, name in rows})


def test_every_spell_map_entry_is_the_ddragon_key():
    dd = _ddragon()
    assert dd[2201] == CHERRY[2201] and dd[2202] == CHERRY[2202]
    lib = LIB.read_text(encoding="utf-8")
    lib_spells, names = _lib_rows(lib)
    maps = {"SUM_SPELLS": lib_spells}
    for path in PANELS:
        maps[path.name] = _js_map(path.read_text(encoding="utf-8"),
                                  "SUMMONER_SPELL_BY_ID")
    for label, mp in maps.items():
        for sid, key in mp.items():
            assert sid in dd and dd[sid][0] == key, (label, sid, key)
        assert {2201, 2202} <= set(mp), label
    assert set(names) == set(maps["SUM_SPELLS"])
    for sid, name in names.items():
        if sid in (54, 55):
            # DDragon names the Ultimate Spellbook slots "Placeholder"; the lib
            # renames them on purpose (see its _SPELLS comment).
            continue
        assert dd[sid][1] == name, (sid, name)


def test_every_loadout_spell_slug_ships_its_icon():
    slugs = _lib_rows(LIB.read_text(encoding="utf-8"))[0].values()
    for slug in slugs:
        assert (SPELL_ICONS / f"{slug}.png").is_file(), slug


def test_arena_mock_carries_the_recorded_spells_and_no_runes():
    e = _enriched()
    assert (e["spell1_id"], e["spell2_id"]) in RECORDED_ORDERS
    for r in e["roster"]:
        assert (r["summoner1"], r["summoner2"]) in RECORDED_ORDERS, r
    # Both recorded orders appear in the lobby (1293 / 1121 recorded).
    assert {(r["summoner1"], r["summoner2"])
            for r in e["roster"]} == RECORDED_ORDERS
    me = next(r for r in e["roster"] if r["is_me"])
    assert (me["summoner1"], me["summoner2"]) == (e["spell1_id"],
                                                  e["spell2_id"])
    runes = e["runes"]
    assert runes["keystone"] == 0 and runes["primary_style"] == 0
    assert runes["sub_style"] == 0
    assert runes["primary"] == [0, 0, 0, 0]
    assert runes["secondary"] == [0, 0]


_READ = """(p) => {
  const imgs = (sel) => Array.from(document.querySelectorAll(sel));
  const loadout = imgs('#pgr-loadout-mount .pld-row-spells .pld-spell')
    .map((i) => ({alt: i.alt, title: i.title,
                  src: new URL(i.src).pathname,
                  shown: i.complete && i.naturalWidth > 0
                    && getComputedStyle(i).display !== 'none'}));
  const rows = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-row')).map((row) => ({
      empty: row.querySelectorAll('.lm-tc-summ-empty').length,
      spells: Array.from(row.querySelectorAll('img.lm-tc-summ'))
        .map((i) => new URL(i.src).pathname.split('/').pop()),
    }));
  const host = document.getElementById('pgr-loadout-mount');
  const card = host ? host.querySelector('.pld-card') : null;
  const table = document.getElementById(p + '-tc-table');
  const box = (n) => {
    const r = n.getBoundingClientRect();
    return [Math.round(r.width), Math.round(r.height)];
  };
  return {loadout, rows,
          pageOver: document.documentElement.scrollWidth
            - document.documentElement.clientWidth,
          cardOver: card ? card.scrollWidth - card.clientWidth : null,
          tableOver: table.scrollWidth - table.clientWidth,
          spellBoxes: imgs('#pgr-loadout-mount .pld-spell').map(box),
          summBoxes: imgs('#' + p + '-tc-table .lm-tc-summ').map(box),
          rowOver: Array.from(document.querySelectorAll(
            '#' + p + '-tc-table .lm-tc-row')).filter(
            (r) => r.scrollWidth > r.clientWidth + 1).length,
          loadoutHidden: host ? host.hidden : null,
          labels: imgs('#pgr-loadout-mount .pld-label')
            .map((n) => n.textContent.trim())};
}"""


def _render(mock_server, pw_browser, view, viewport):
    body = json.dumps(_identity(json.loads(ARENA.read_text(
        encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": viewport[0], "height": viewport[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        prefix = _open(page, mock_server.url, view, "arena", ARENA, body)
        if view == "live":
            page.wait_for_function(
                "document.querySelectorAll("
                "'#pgr-loadout-mount .pld-row-spells .pld-spell').length"
                " >= 1 && Array.from(document.querySelectorAll("
                "'#pgr-loadout-mount .pld-spell')).every((i) => i.complete)",
                timeout=10_000)
        out = page.evaluate(_READ, prefix)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return out


def _icon(sid):
    return CHERRY[sid][0] + ".png"


@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_live_loadout_card_draws_the_arena_spells(mock_server, pw_browser,
                                                  viewport):
    out = _render(mock_server, pw_browser, "live", viewport)
    e = _enriched()
    want = [e["spell1_id"], e["spell2_id"]]
    assert out["loadoutHidden"] is False
    assert "Spells" in out["labels"], out["labels"]
    assert [s["alt"] for s in out["loadout"]] == [CHERRY[s][1] for s in want]
    assert [s["title"] for s in out["loadout"]] == [
        CHERRY[s][1] for s in want]
    assert [s["src"] for s in out["loadout"]] == [
        "/icons/spells/" + _icon(s) for s in want]
    assert all(s["shown"] for s in out["loadout"]), out["loadout"]
    # 5-phase audit STRUCTURE: the card and the page do not overflow, and
    # the two spell icons draw at one authored, non-zero size.
    assert out["pageOver"] <= 0 and out["cardOver"] <= 0, out
    assert len(set(map(tuple, out["spellBoxes"]))) == 1, out["spellBoxes"]
    assert min(out["spellBoxes"][0]) > 0, out["spellBoxes"]


@pytest.mark.parametrize("view", ["live", "archive"])
@pytest.mark.parametrize("viewport", _VIEWPORTS,
                         ids=[f"{w}x{h}" for w, h in _VIEWPORTS])
def test_every_arena_roster_row_draws_both_spells(mock_server, pw_browser,
                                                  view, viewport):
    out = _render(mock_server, pw_browser, view, viewport)
    rows = out["rows"]
    assert len(rows) == 12, rows
    for r in rows:
        assert r["empty"] == 0, r
        assert sorted(r["spells"]) == sorted(_icon(s) for s in CHERRY), r
    # The rows keep each player's own order (both orders are in the lobby).
    by_order = {tuple(r["spells"]) for r in rows}
    assert by_order == {tuple(_icon(s) for s in o) for o in RECORDED_ORDERS}
    # 5-phase audit STRUCTURE: 24 spell icons of one non-zero size, no row
    # and no table wider than its box.
    assert len(out["summBoxes"]) == 24, out["summBoxes"]
    assert len(set(map(tuple, out["summBoxes"]))) == 1, out["summBoxes"]
    assert min(out["summBoxes"][0]) > 0, out["summBoxes"]
    assert out["rowOver"] == 0 and out["tableOver"] <= 0, out
