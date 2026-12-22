"""
tests/snapshot_panels/test_pgr_build_wpa_trinket_slot.py
S144-U-534 (s144 uiux): the Post Game Review "YOUR BUILD - GRADED BY YOUR
CAREER" strip grades the six build slots only; the trinket slot (item6)
never draws a cell, in every mode, in real headless Chromium.

WHY. web/js/panels/pgr_build_wpa.js _strH dropped a final item only when
its id was in _SKIP_ITEM_IDS = {0, 3340, 3363, 3364, 3330}, the Summoner's
Rift trinkets. The slot-6 item of the other modes is not in that set:
every recorded map-30 participant in rewind_history.db (read-only) holds
3348 Arcane Sweeper (DDragon tags Trinket, maps 30 only) in item6 (2408 of
2414 rows, the other 6 hold 3330), and the map-12 rows hold 2052 Poro-Snax
there (16251 rows) - the ARAM ui_mock already carries it. So every ARAM
and Arena review drew a seventh "no data" career cell for an item nobody
builds. The ui_mock Arena fixture hid the Arena half: item6 0 on every
player.

Now the strip reads the build slots item0..item5 by POSITION (the
producer, dashboard/builders_lcu_enrich.py, writes item0..item6 in order)
and still drops an id in _SKIP_ITEM_IDS anywhere in them; the Arena mock
carries the recorded 3348 in every player's item6.

Drive path: /?ui_mock=1&mode=<m>#last-match with the committed fixtures.
Career WPA routes answer an empty list (every cell is "no data"); icon
requests are answered by the harness stand-in, so each cell keeps its local
/data/ddragon/<ver>/img/item/<id>.png src. No game, match or player id is
used.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_ROOT = Path(__file__).resolve().parents[2]
_MOCK = _ROOT / "web" / "data" / "ui_mock"
_DDRAGON_ITEMS = _ROOT / "data" / "meta" / "ddragon_items.json"
_WPA = "pgr-build-wpa-mount"

# mode query -> (fixture, the recorded slot-6 item of that mode)
_MODES = {
    "sr": ("last_match_sr.json", 3340),
    "aram": ("last_match_aram.json", 2052),
    "arena": ("last_match_arena.json", 3348),
    "brawl": ("last_match_brawl.json", 3340),
}
_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _fixture(mode):
    return json.loads((_MOCK / _MODES[mode][0]).read_text(encoding="utf-8"))


def _ddragon():
    return json.loads(_DDRAGON_ITEMS.read_text(encoding="utf-8"))["data"]


def test_premise_the_slot_six_items_are_not_build_items():
    items = _ddragon()
    sweeper = items["3348"]
    assert sweeper["name"] == "Arcane Sweeper"
    assert "Trinket" in sweeper["tags"]
    assert sweeper["maps"]["30"] is True and sweeper["maps"]["11"] is False
    assert items["2052"]["name"] == "Poro-Snax"
    assert items["2052"]["maps"]["12"] is True
    for iid in ("3340", "3363", "3364", "3330"):
        assert "Trinket" in items[iid]["tags"], iid


def test_every_mock_carries_its_mode_trinket_in_item6():
    for mode, (_, trinket) in _MODES.items():
        en = _fixture(mode)["match"]["enriched"]
        assert len(en["items"]) == 7, mode
        assert en["items"][6] == trinket, mode
        assert trinket not in en["items"][:6], mode


def test_the_arena_mock_carries_arcane_sweeper_on_every_player():
    en = _fixture("arena")["match"]["enriched"]
    assert len(en["roster"]) == 12
    for row in en["roster"]:
        assert len(row["items"]) == 7
        assert row["items"][6] == 3348, row.get("participant_id")
        assert 3348 not in row["items"][:6]


_READ = """(id) => {
  const host = document.getElementById(id);
  const row = host.querySelector('.pbw-item-row');
  const cells = row ? [...row.querySelectorAll('.pbw-item')] : [];
  const ids = cells.map((c) => {
    const img = c.querySelector('img');
    const m = img ? /\\/img\\/item\\/(\\d+)\\.png/.exec(
      img.getAttribute('src') || '') : null;
    return m ? Number(m[1]) : null;
  });
  const card = host.querySelector('.pbw-card');
  const label = row ? row.querySelector('.pbw-strip-label') : null;
  const chips = cells.map((c) => {
    const ch = c.querySelector('.pbw-chip');
    return ch ? ch.textContent.trim() : null;
  });
  return {
    hidden: host.hidden,
    ids,
    chips,
    label: label ? label.textContent.trim() : null,
    labelFs: label ? parseFloat(getComputedStyle(label).fontSize) : 0,
    cardOver: card ? card.scrollWidth - card.clientWidth : null,
    rowOver: row ? row.scrollWidth - row.clientWidth : null,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""


def _render(mock_server, pw_browser, mode, vw, vh):
    ctx = pw_browser.new_context(viewport={"width": vw, "height": vh})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    def _empty_wpa(r):
        r.fulfill(status=200, content_type="application/json",
                  body='{"ok": true, "items": []}')

    page.route("**/api/item-wpa*", _empty_wpa)
    page.route("**/api/skill-wpa*", _empty_wpa)
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(id) => { const h = document.getElementById(id);"
            " return h && !h.hidden && !h.hasAttribute('aria-busy')"
            " && !!h.querySelector('.pbw-card'); }",
            arg=_WPA, timeout=10_000)
        page.wait_for_timeout(300)
        out = page.evaluate(_READ, _WPA)
    finally:
        page.close()
        ctx.close()
    return out, errors


@pytest.mark.parametrize("vw,vh", _VIEWPORTS)
@pytest.mark.parametrize("mode", list(_MODES))
def test_the_strip_grades_the_six_build_slots_only(
        mode, vw, vh, mock_server, pw_browser):
    en = _fixture(mode)["match"]["enriched"]
    want = [i for i in en["items"][:6] if i]
    out, errors = _render(mock_server, pw_browser, mode, vw, vh)
    assert errors == []
    assert out["hidden"] is False
    assert out["label"] == "Items"
    assert out["ids"] == want, (mode, out["ids"])
    assert _MODES[mode][1] not in out["ids"]
    assert out["chips"] == ["no data"] * len(want)
    assert out["labelFs"] >= 16
    assert out["cardOver"] == 0
    assert out["rowOver"] == 0
    assert out["page"] == 0


_UNIT = """async () => {
  const w = await import('/js/panels/pgr_build_wpa.js');
  const ids = (items) => {
    const html = w.__test._strH(
      { champion: 'Ahri', enriched: { items, champion_id: 103 } }, {}, {});
    // the src attribute only (the onerror CDN fallback repeats the id)
    return [...html.matchAll(/ src="[^"]*\\/img\\/item\\/(\\d+)\\.png"/g)]
      .map((m) => Number(m[1]));
  };
  return {
    // slot 6 is the trinket slot whatever id it holds
    sweeper: ids([3031, 3072, 0, 0, 0, 0, 3348]),
    poro: ids([3094, 3006, 0, 0, 0, 0, 2052]),
    anySlot6: ids([3031, 3072, 0, 0, 0, 0, 3026]),
    // a short payload keeps every build slot it has
    short: ids([3031, 3072, 3046]),
    // an SR trinket id is still dropped wherever it sits
    srIdInBuild: ids([3340, 3031, 3364, 0, 0, 0, 0]),
    empty: w.__test._strH({ enriched: { items: [0, 0, 0, 0, 0, 0, 3348] } },
                          {}, {}),
  };
}"""


def test_the_slot_rule_is_positional(mock_server, pw_browser):
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        out = page.evaluate(_UNIT)
    finally:
        page.close()
        ctx.close()
    assert out["sweeper"] == [3031, 3072]
    assert out["poro"] == [3094, 3006]
    assert out["anySlot6"] == [3031, 3072]
    assert out["short"] == [3031, 3072, 3046]
    assert out["srIdInBuild"] == [3031]
    # no build item and no champion: the strip stays hidden
    assert out["empty"] == ""


def test_the_source_reads_the_build_slots_by_position():
    src = (_ROOT / "web" / "js" / "panels" / "pgr_build_wpa.js").read_text(
        encoding="utf-8")
    assert re.search(r"_BUILD_SLOTS\s*=\s*6\b", src)
    assert ".slice(0, _BUILD_SLOTS)" in src


# The Team Comp roster (live and archive views) draws item6 in its trinket
# cell; with the re-rooted Arena mock every row now shows Arcane Sweeper
# where it drew a dashed empty box, in the same authored box.
_TC_READ = """(p) => {
  const rows = Array.from(document.querySelectorAll(
    '#' + p + '-tc-table .lm-tc-row'));
  const box = (n) => {
    const r = n.getBoundingClientRect();
    return [Math.round(r.width), Math.round(r.height)];
  };
  const table = document.getElementById(p + '-tc-table');
  return {
    rows: rows.map((row) => {
      const t = row.querySelector('.lm-tc-item-trinket');
      const other = row.querySelector('.lm-tc-item:not(.lm-tc-item-trinket)');
      return {
        tag: t ? t.tagName : null,
        empty: t ? t.classList.contains('lm-tc-item-empty') : null,
        src: t && t.tagName === 'IMG' ? t.getAttribute('src') : null,
        box: t ? box(t) : null,
        otherBox: other ? box(other) : null,
        over: row.scrollWidth > row.clientWidth + 1,
      };
    }),
    tableOver: table.scrollWidth - table.clientWidth,
    page: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
  };
}"""


@pytest.mark.parametrize("vw,vh", _VIEWPORTS)
@pytest.mark.parametrize("view", ["live", "archive"])
def test_the_arena_team_comp_draws_the_recorded_trinket(
        view, vw, vh, mock_server, pw_browser):
    from tests.snapshot_panels.test_pgr_team_comp_arena_subteam import (
        ARENA, _identity, _open,
    )
    body = json.dumps(_identity(json.loads(ARENA.read_text(
        encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": vw, "height": vh})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("https://ddragon.leagueoflegends.com/**",
               lambda r: r.fulfill(status=404, body=""))
    try:
        prefix = _open(page, mock_server.url, view, "arena", ARENA, body)
        out = page.evaluate(_TC_READ, prefix)
    finally:
        page.close()
        ctx.close()
    assert errors == []
    assert len(out["rows"]) == 12
    for row in out["rows"]:
        assert row["tag"] == "IMG" and row["empty"] is False, row
        assert re.search(r"/img/item/3348\.png$", row["src"]), row
        assert row["box"] == row["otherBox"], row
        assert row["over"] is False
    assert out["tableOver"] == 0
    assert out["page"] == 0
