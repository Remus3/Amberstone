"""
tests/snapshot_panels/test_ds_profile_mock_is_the_route_payload.py
S144-U-574 (s144 uiux): the DS profile mock is what GET /api/ds-profile
returns for the SR mock's own champion, and the card reads the engine's
detail tokens as words.

WHY. web/data/ui_mock/ds_profile.json is the fixture the DS profile card's
tests paint (ds_profile.test.mjs, tests/test_ds_profile_panel_dom.py), but it
was not a measurement: a "Vayne" profile with Scaling 9.1 / 90 HIGH, Range
"long-range artillery poke" with is_artillery true and free-text details no
route can send. Measured read-only through the route itself
(dashboard/routes_ds_profile._serve_ds_profile with a stub handler, caches
reset) for champion 222, the champion the SR Active Match mock plays
(active_match_sr.json) and the SR champ-select mock locks
(champ_select_sr.json): Jinx, Mobility 29 LOW ms_steroid, Sustain 0, Scaling
39 MED, Waveclear 42 MED FULL_AOE, Range 100 HIGH artillery, Zone 24 trap,
Objective 52 MED sustained_dps, Duel 0. The fixture is that payload in the
route's key order (elapsed_ms 0).

The measured payload exposed two render defects. (1) The card painted the
route's detail verbatim, and the route's detail is the engine's own token:
over all 173 registered champions every Waveclear detail is an upper-case
snake token (MULTI_HIT, FULL_AOE, AOE_DOT, SINGLE_TARGET, CLEAVE_AA) and
every Objective detail a lower-case one (sustained_dps, monster_bonus, ...),
so every card read "FULL_AOE" / "sustained_dps". (2) The flag marker repeats
the detail when they name the same thing: 43 champions read "artillery
ARTILLERY", 10 "terrain TERRAIN", 55 "ramp RAMPS", and every Scaling row
read "scales up UP" / "falls off DOWN" / "even FLAT" (the route derives
that phrase from the same trajectory). Now a token detail reads
as words (a measured map for the ones the plain rule gets wrong, else lower
case with spaces) and a marker that restates its detail is not drawn.
Free-text details (spaces or digits) are drawn as before.

Drive path: /?ui_mock=1&mode=sr#active-match (the card's real mount in the
Active Match Builds / DS pane) with /api/ds-profile answered by the fixture.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parents[2]
UI_MOCK = ROOT / "web" / "data" / "ui_mock"
FIXTURE = UI_MOCK / "ds_profile.json"

_AXIS_ORDER = [
    ("mobility", "Mobility"), ("sustain", "Sustain"), ("scaling", "Scaling"),
    ("waveclear", "Waveclear"), ("threatrange", "Range"),
    ("zonecontrol", "Zone"), ("objdamage", "Objective"),
    ("extendedduel", "Duel"),
]
_EXTRA_KEY = {
    "scaling": ["slope", "trajectory"], "waveclear": ["ranged_shove"],
    "threatrange": ["is_artillery"], "zonecontrol": ["controls_terrain"],
    "objdamage": ["pressures_structures"], "extendedduel": ["ramps"],
}

# Every detail token the route sent over all 173 registered champions,
# measured 2026-11-15 (two champions answer no_profile), with the words the
# card now reads for each.
_MEASURED_TOKENS = {
    "ms_steroid": "move speed boost", "dash": "dash", "leap": "leap",
    "blink": "blink", "untarget_reposition": "untargetable reposition",
    "omnivamp": "omnivamp", "regen": "regen", "spellvamp": "spell vamp",
    "lifesteal": "life steal", "drain": "drain",
    "scales up": "scales up", "falls off": "falls off", "even": "even",
    "MULTI_HIT": "multi-hit", "FULL_AOE": "full AoE",
    "AOE_DOT": "AoE over time", "SINGLE_TARGET": "single target",
    "CLEAVE_AA": "cleave autos",
    "short": "short", "long": "long", "global": "global",
    "artillery": "artillery", "medium": "medium", "melee": "melee",
    "field": "field", "summon": "summon", "terrain": "terrain",
    "displace": "displace", "trap": "trap",
    "sustained_dps": "sustained DPS", "summon_dps": "summon DPS",
    "monster_bonus": "monster bonus", "burst_secure": "burst secure",
    "structure_bonus": "structure bonus",
    "ramp": "ramp", "reset": "reset", "endure": "endure",
    "duelheal": "duel heal", "-": "-",
}

# What the card reads for the fixture, row by row: label, value, detail,
# marker (None = no marker drawn).
_EXPECTED_ROWS = [
    ("Mobility", 29, "move speed boost", None, "dsp-tier-low"),
    ("Sustain", 0, "-", None, "dsp-tier-low"),
    ("Scaling", 39, "scales up", None, "dsp-tier-med"),
    ("Waveclear", 42, "full AoE", "ranged", "dsp-tier-med"),
    ("Range", 100, "artillery", None, "dsp-tier-high"),
    ("Zone", 24, "trap", None, "dsp-tier-low"),
    ("Objective", 52, "sustained DPS", "towers", "dsp-tier-med"),
    ("Duel", 0, "-", None, "dsp-tier-low"),
]


def _fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _mock_champion() -> tuple[str, int]:
    am = json.loads((UI_MOCK / "active_match_sr.json").read_text("utf-8"))
    cs = json.loads((UI_MOCK / "champ_select_sr.json").read_text("utf-8"))
    lc = am["liveclient"]
    name = lc["activePlayer"]["riotIdGameName"]
    mine = [p["championName"] for p in lc["allPlayers"]
            if p.get("riotIdGameName") == name]
    return mine[0], int(cs["champ_select"]["my_champion"])


def test_the_fixture_is_the_route_payload_shape():
    fx = _fixture()
    assert list(fx) == ["ok", "champion", "mode", "axes", "cached",
                        "elapsed_ms"]
    assert fx["ok"] is True and fx["mode"] == "SR"
    assert fx["cached"] is False and fx["elapsed_ms"] == 0
    assert [(a["key"], a["label"]) for a in fx["axes"]] == _AXIS_ORDER
    for a in fx["axes"]:
        assert list(a) == (["key", "label", "score", "pct", "tier", "detail"]
                           + _EXTRA_KEY.get(a["key"], []))
        assert a["score"] == round(a["score"], 2)
        assert isinstance(a["pct"], int) and 0 <= a["pct"] <= 100
        want = ("HIGH" if a["pct"] >= 66 else
                "MED" if a["pct"] >= 33 else "LOW")
        assert a["tier"] == want
        assert a["detail"] in _MEASURED_TOKENS
        for k in _EXTRA_KEY.get(a["key"], []):
            if k not in ("slope", "trajectory"):
                assert isinstance(a[k], bool)


def test_the_fixture_is_the_mock_champion_measured():
    fx = _fixture()
    name, key = _mock_champion()
    assert (name, key) == ("Jinx", 222)
    assert fx["champion"] == name
    got = {a["key"]: (a["score"], a["pct"], a["tier"], a["detail"])
           for a in fx["axes"]}
    assert got == {
        "mobility": (2.17, 29, "LOW", "ms_steroid"),
        "sustain": (0.0, 0, "LOW", "-"),
        "scaling": (0.72, 39, "MED", "scales up"),
        "waveclear": (0.89, 42, "MED", "FULL_AOE"),
        "threatrange": (2.38, 100, "HIGH", "artillery"),
        "zonecontrol": (0.32, 24, "LOW", "trap"),
        "objdamage": (0.66, 52, "MED", "sustained_dps"),
        "extendedduel": (0.0, 0, "LOW", "-"),
    }
    axes = {a["key"]: a for a in fx["axes"]}
    assert (axes["scaling"]["slope"], axes["scaling"]["trajectory"]) == (
        0.72, "UP")
    assert axes["waveclear"]["ranged_shove"] is True
    assert axes["threatrange"]["is_artillery"] is True
    assert axes["zonecontrol"]["controls_terrain"] is False
    assert axes["objdamage"]["pressures_structures"] is True
    assert axes["extendedduel"]["ramps"] is False


_READ_CARD = """() => {
  const el = document.getElementById('csv-sugg-ds-profile');
  const fs = (n) => parseFloat(getComputedStyle(n).fontSize);
  const rows = [...el.querySelectorAll('.dsp-row')].map((r) => {
    const d = r.querySelector('.dsp-detail');
    const m = d.querySelector('.dsp-traj, .dsp-shove, .dsp-flag');
    const own = [...d.childNodes].filter((n) => n.nodeType === 3)
      .map((n) => n.textContent).join('').trim();
    const fill = r.querySelector('.dsp-fill');
    return {
      label: r.querySelector('.dsp-label').textContent.trim(),
      val: r.querySelector('.dsp-val').textContent.trim(),
      detail: own,
      marker: m ? m.textContent.trim() : null,
      cls: [...r.classList].filter((c) => c.startsWith('dsp-tier-'))[0],
      fill: fill.style.width,
      minFs: Math.min(...[...r.querySelectorAll('span')]
        .filter((s) => s.textContent.trim()).map(fs)),
    };
  });
  const box = el.getBoundingClientRect();
  return {
    hidden: el.hidden, display: getComputedStyle(el).display,
    head: [...el.querySelectorAll('.dsp-head > span')]
      .map((n) => n.textContent.trim()),
    headFs: Math.min(fs(el.querySelector('.dsp-head-title')),
                     fs(el.querySelector('.dsp-head-sub'))),
    rows, width: box.width,
    overflowX: document.documentElement.scrollWidth
      - document.documentElement.clientWidth,
    rowOverflow: [...el.querySelectorAll('.dsp-row')]
      .some((r) => r.scrollWidth > r.clientWidth + 1),
  };
}"""


@pytest.mark.parametrize("height", [920, 1080])
def test_the_active_match_card_reads_the_measured_profile(
        mock_server, pw_browser, height):
    mock_server._store["data"] = {}
    body = FIXTURE.read_text(encoding="utf-8")
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    asked: list[str] = []

    def _profile(route):
        asked.append(route.request.url)
        route.fulfill(status=200, content_type="application/json", body=body)

    page.route("**/api/ds-profile**", _profile)
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            """() => { const el = document.getElementById(
                 'csv-sugg-ds-profile');
               return el && !el.hidden
                 && el.querySelectorAll('.dsp-row').length > 0; }""",
            timeout=15_000)
        card = page.evaluate(_READ_CARD)
    finally:
        ctx.close()
    assert asked and all("champion=Jinx" in u and "mode=SR" in u
                         for u in asked)
    assert card["hidden"] is False and card["display"] != "none"
    assert card["head"] == ["DS profile", "Jinx"]
    got = [(r["label"], int(r["val"]), r["detail"], r["marker"], r["cls"])
           for r in card["rows"]]
    assert got == _EXPECTED_ROWS
    for r, (_, pct, _, _, _) in zip(card["rows"], _EXPECTED_ROWS):
        assert r["fill"] == f"{pct}%"
        assert r["minFs"] >= 16
        assert "_" not in r["detail"]
    assert card["headFs"] >= 16
    assert card["width"] > 0
    assert card["overflowX"] <= 0
    assert card["rowOverflow"] is False
    assert errors == []


_VIEW = """async (cases) => {
  const pr = await import('/js/panels/ds_profile.js');
  return cases.map(([key, detail, flag]) => {
    const axis = {key, label: 'X', pct: 50, tier: 'MED', detail};
    if (flag) axis[flag] = true;
    if (key === 'scaling') axis.trajectory =
      {'scales up': 'UP', 'falls off': 'DOWN', even: 'EVEN'}[detail]
      || 'DOWN';
    const v = pr.dsProfileView({ok: true, champion: 'Jinx', axes: [axis]});
    const r = v.rows[0];
    return [r.detail, r.marker ? r.marker.word : null];
  });
}"""


def test_every_measured_token_reads_as_words_and_no_marker_repeats_it(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        tokens = list(_MEASURED_TOKENS)
        words = page.evaluate(_VIEW, [["mobility", t, None] for t in tokens])
        flags = page.evaluate(_VIEW, [
            ["threatrange", "artillery", "is_artillery"],
            ["zonecontrol", "terrain", "controls_terrain"],
            ["extendedduel", "ramp", "ramps"],
            ["scaling", "scales up", None],
            ["scaling", "falls off", None],
            ["scaling", "even", None],
            ["scaling", "late spike", None],
            ["threatrange", "long", "is_artillery"],
            ["zonecontrol", "field", "controls_terrain"],
            ["extendedduel", "duelheal", "ramps"],
            ["objdamage", "structure_bonus", "pressures_structures"],
            ["waveclear", "FULL_AOE", "ranged_shove"],
            ["threatrange", "rockets", "is_artillery"],
            ["mobility", "Q tumble", None],
            ["mobility", "1 dash", None],
        ])
    finally:
        ctx.close()
    assert [w for w, _ in words] == [_MEASURED_TOKENS[t] for t in tokens]
    assert flags == [
        ["artillery", None], ["terrain", None], ["ramp", None],
        ["scales up", None], ["falls off", None], ["even", None],
        ["late spike", "down"],
        ["long", "artillery"], ["field", "terrain"], ["duel heal", "ramps"],
        ["structure bonus", "towers"], ["full AoE", "ranged"],
        ["rockets", "artillery"], ["Q tumble", None], ["1 dash", None],
    ]
