"""
tests/snapshot_panels/test_build_insights_spell_mode_label.py
S144-U-560 (s144 uiux cycle 521): the Build Insights Spells tab mock is what
GET /api/summspell-wpa?min_n=20 really returns, and a spell DDragon lists for
one game mode only carries that mode after its name.

WHY. web/js/panels/build_insights.js asks /api/summspell-wpa?min_n=<n> with
no queue_id and no patch, so the producer (core/summoner_spell_wpa.py) pools
every recorded mode. web/data/ui_mock/summspell_wpa.json claimed
patch "16.10.1" / queue 420 and carried eight invented Summoner's Rift rows
(Ghost first at n 64, +7.73pp). MEASURED (s144 uiux cycle 521, read-only,
data/rewind_history.db + data/post_game_wpa_model.json v1 / 800 samples):
that filter returns ZERO rows (the build segment of a game_version is never
"1"), and the request the page sends returns the fifteen rows pinned below,
among them Arena's Flash (2202) beside Summoner's Rift's Flash (4) and the
Ultimate Spellbook placeholders (54, 55). DDragon names 2202 "Flash", so the
table drew two indistinguishable "Flash" rows, and its strongest row read
"Placeholder".

Ruling: the fixture carries the measured payload (values only, plus the
mock / note keys every ui_mock fixture carries); a spell whose DDragon
summoner.json `modes` is exactly ["CHERRY"], ["ULTBOOK"] or ["KINGPORO"] reads
"<name> (Arena)" / "(Ultimate Spellbook)" / "(Poro King)" in its row and in
the takeaway rail. Every other spell keeps its bare name.

Drive path: /?ui_mock=1#build-insights, the Spells tab opened through its
real tab button (the recipe of test_build_insights_wpa_spoken).
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_REPO = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO / "web" / "data" / "ui_mock" / "summspell_wpa.json"
_PANEL_JS = _REPO / "web" / "js" / "panels" / "build_insights.js"
_DDRAGON = (_REPO / "data" / "meta_build" / "ddragon" / "16.22.1"
            / "summoner.json")

# The mode tokens a single-mode spell is labelled with.
_MODE_LABEL = {"CHERRY": "Arena", "ULTBOOK": "Ultimate Spellbook",
               "KINGPORO": "Poro King"}

# MEASURED payload rows (spell_id, name, icon, n, observed, expected, wpa,
# wpa_shrunk), in the producer's wpa_shrunk-descending order.
_ROWS = [
    (54, "Placeholder", "Summoner_UltBookPlaceholder", 76, 0.5526, 0.5083,
     0.0443, 0.0416),
    (3, "Exhaust", "SummonerExhaust", 1655, 0.5329, 0.499, 0.0339, 0.0338),
    (21, "Barrier", "SummonerBarrier", 1542, 0.5214, 0.4992, 0.0222, 0.0221),
    (7, "Heal", "SummonerHeal", 1852, 0.5124, 0.5003, 0.0121, 0.012),
    (6, "Ghost", "SummonerHaste", 5322, 0.5075, 0.5015, 0.006, 0.006),
    (11, "Smite", "SummonerSmite", 1364, 0.5022, 0.5001, 0.0021, 0.0021),
    (4, "Flash", "SummonerFlash", 27243, 0.5008, 0.4999, 0.0009, 0.0009),
    (2202, "Flash", "SummonerCherryFlash", 2414, 0.5, 0.5, 0.0, 0.0),
    (2201, "Flee", "SummonerCherryHold", 2414, 0.5, 0.5, 0.0, 0.0),
    (55, "Placeholder and Attack-Smite", "Summoner_UltBookSmitePlaceholder",
     22, 0.5, 0.5, 0.0, 0.0),
    (14, "Ignite", "SummonerDot", 2445, 0.4969, 0.5012, -0.0043, -0.0043),
    (12, "Teleport", "SummonerTeleport", 1857, 0.4927, 0.5019, -0.0092,
     -0.0092),
    (32, "Mark", "SummonerSnowball", 11071, 0.4896, 0.4993, -0.0097,
     -0.0097),
    (1, "Cleanse", "SummonerBoost", 402, 0.4851, 0.4953, -0.0102, -0.0101),
    (13, "Clarity", "SummonerMana", 1101, 0.485, 0.5022, -0.0172, -0.0171),
]
_KEYS = ("spell_id", "name", "icon", "n", "observed_winrate",
         "expected_winrate", "wpa", "wpa_shrunk")

_LABELS = [
    "Placeholder (Ultimate Spellbook)", "Exhaust", "Barrier", "Heal", "Ghost",
    "Smite", "Flash", "Flash (Arena)", "Flee (Arena)",
    "Placeholder and Attack-Smite (Ultimate Spellbook)", "Ignite",
    "Teleport", "Mark", "Cleanse", "Clarity",
]

_READ = """() => {
  const mount = document.getElementById('bi-spell-table-mount');
  const rail = document.getElementById('bi-summary-spells');
  const rows = [...mount.querySelectorAll('tbody tr')].map((tr) => {
    const cell = tr.querySelector('td.bi-c-spell');
    const name = cell.querySelector('.bi-spell-name');
    const img = cell.querySelector('img.bi-spell-icon');
    return {
      name: name.textContent,
      size: parseFloat(getComputedStyle(name).fontSize),
      src: img ? img.getAttribute('src') : null,
      cellOver: cell.scrollWidth - cell.clientWidth,
      nameOver: name.scrollWidth - name.clientWidth,
      controls: cell.querySelectorAll('a,button,input,select,[tabindex]')
        .length,
    };
  });
  const movers = rail ? [...rail.querySelectorAll('.bi-sum-name span')]
    .map((s) => s.textContent) : [];
  const tbl = mount.querySelector('table.bi-table');
  return {
    rows, movers,
    pageOver: document.documentElement.scrollWidth
              - document.documentElement.clientWidth,
    tableOver: tbl ? tbl.scrollWidth - tbl.parentElement.clientWidth : null,
  };
}"""


def _ddragon_spells():
    data = json.loads(_DDRAGON.read_text(encoding="utf-8"))["data"]
    return {int(v["key"]): v for v in data.values()}


def _open(mock_server, pw_browser, width, height, body=None):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": width, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if body is not None:
        page.route(
            "**/data/ui_mock/summspell_wpa.json",
            lambda route: route.fulfill(status=200,
                                        content_type="application/json",
                                        body=json.dumps(body)),
        )
    page.goto(mock_server.url + "/?ui_mock=1#build-insights",
              wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_selector("#bi-tabs .bi-tab[data-bi-tab='spells']",
                           timeout=10_000)
    page.click("#bi-tabs .bi-tab[data-bi-tab='spells']")
    page.wait_for_selector("#bi-spell-table-mount tbody tr", timeout=10_000)
    return ctx, page, errors


def test_premise_ddragon_names_two_spells_flash():
    spells = _ddragon_spells()
    assert spells[4]["name"] == spells[2202]["name"] == "Flash"
    assert spells[2202]["modes"] == ["CHERRY"]
    assert spells[54]["modes"] == ["ULTBOOK"]
    assert "CHERRY" not in spells[4]["modes"]


def test_the_fixture_is_the_measured_pooled_payload():
    doc = json.loads(_FIXTURE.read_text(encoding="ascii"))
    assert doc["ok"] is True
    assert doc["patch"] is None and doc["queue_id"] is None
    assert doc["min_n"] == 20
    assert doc["model"] == "trained" and doc["cached"] is False
    assert isinstance(doc["elapsed_ms"], int)
    assert doc["mock"] is True and "S144-U-560" in doc["note"]
    assert set(doc) == {"mock", "note", "ok", "patch", "queue_id", "min_n",
                        "items", "model", "elapsed_ms", "cached"}
    assert [tuple(r[k] for k in _KEYS) for r in doc["items"]] == _ROWS
    assert all(set(r) == set(_KEYS) for r in doc["items"])


def test_every_mode_only_spell_in_the_panel_map_is_ddragon_single_mode():
    src = _PANEL_JS.read_text(encoding="ascii")
    block = re.search(r"const _SPELL_MODE_ONLY = \{(.*?)\};", src, re.S)
    assert block, "_SPELL_MODE_ONLY not found"
    pairs = re.findall(r"(\d+): '([^']+)'", block.group(1))
    assert pairs
    spells = _ddragon_spells()
    want = {sid: _MODE_LABEL[s["modes"][0]] for sid, s in spells.items()
            if len(s.get("modes") or []) == 1
            and s["modes"][0] in _MODE_LABEL}
    assert {int(k): v for k, v in pairs} == want


@pytest.mark.parametrize("size", [(1920, 1080), (1920, 920)],
                         ids=["1920x1080", "1920x920"])
def test_the_spells_tab_tells_the_two_flash_rows_apart(mock_server,
                                                       pw_browser, size):
    ctx, page, errors = _open(mock_server, pw_browser, *size)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    names = [row["name"] for row in r["rows"]]
    assert names == _LABELS
    assert len(set(names)) == len(names)
    assert [row["src"] for row in r["rows"]] == [
        f"/icons/spells/{icon}.png" for _sid, _n, icon, *_ in _ROWS]
    assert r["movers"] == ["Placeholder (Ultimate Spellbook)", "Clarity"]
    for row in r["rows"]:
        assert row["size"] >= 16, row
        assert row["cellOver"] <= 0 and row["nameOver"] <= 0, row
        assert row["controls"] == 0, row
    assert r["pageOver"] <= 0 and r["tableOver"] <= 0, r
    assert not errors, errors[:3]


def test_every_ddragon_spell_reads_its_mode_only_when_single_mode(
        mock_server, pw_browser):
    spells = _ddragon_spells()
    ids = sorted(spells)
    body = {"ok": True, "patch": None, "queue_id": None, "min_n": 0,
            "items": [
                {"spell_id": sid, "name": spells[sid]["name"],
                 "icon": spells[sid]["id"], "n": 100,
                 "observed_winrate": 0.5, "expected_winrate": 0.5,
                 "wpa": -i / 1000.0, "wpa_shrunk": -i / 1000.0}
                for i, sid in enumerate(ids)]}
    ctx, page, errors = _open(mock_server, pw_browser, 1920, 920, body=body)
    try:
        r = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    want = []
    for sid in ids:
        modes = spells[sid].get("modes") or []
        name = spells[sid]["name"]
        if len(modes) == 1 and modes[0] in _MODE_LABEL:
            name = f"{name} ({_MODE_LABEL[modes[0]]})"
        want.append(name)
    assert [row["name"] for row in r["rows"]] == want
    assert not errors, errors[:3]
