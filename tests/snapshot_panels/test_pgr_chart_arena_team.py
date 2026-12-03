"""
tests/snapshot_panels/test_pgr_chart_arena_team.py.

The Post Game Review team chart compares the operator's Arena team with the
average of the other teams, and draws no Towers row in Arena (session 144,
lane uiux, S144-U-515, closes S144-U-514).

web/js/panels/last_match.js _setChart split the roster on team_id and drew a
"Towers" row whenever a team row carried tower_kills. In Arena that is wrong
twice. Measured read-only over data/rewind_history.db: every one of the 161
map-30 games splits its players into two team_id halves (100 / 200) while
the real teams are the player_subteam_id groups inside them (132 games of 8
duos, 22 of 4 duos, 7 of 6 trios; no subteam spans both halves), and 0 of
the 322 map-30 team rows record a tower kill. The one recorded Arena LCU
detail in data/match_history.db sends the same shape (teamId 100 / 200,
stats.playerSubteamId, stats.subteamPlacement, towerKills 0), but
dashboard/builders_lcu_enrich.py _enrich_from_lcu dropped both subteam
fields, so the live chart compared one half of the lobby with the other and
drew "Towers 0 vs 0". The Arena ui_mock fixture hides the first defect (its
roster uses team_id 100..600, one per duo) but its enemy bar summed the five
other duos (ten players) against the operator's two.

Rule pinned here:
- the enricher carries subteam_id / subteam_placement on every roster row
  (0 outside Arena), appended after "win" so the roster shape stays one
  shape across modes;
- in Arena the operator's team is the rows sharing its subteam_id (team_id
  when no subteam is sent), the enemy bar is the per-team average of the
  other teams, rounded, and the "vs" cell reads "vs avg" with a title that
  names how many teams were averaged;
- map 30 (or, with no map_id, an Arena queue / CHERRY game mode) draws no
  Towers row;
- Summoner's Rift and ARAM keep their summed enemy bar, plain "vs" and the
  Towers row.

Drive path: the SR / ARAM / Arena ui_mock fixtures under web/data/ui_mock/,
rewritten in flight by page.route where a case needs the recorded live shape.
The LCU details below are synthetic (no real id, RM-906).
"""

import json
from pathlib import Path

import pytest

from dashboard.builders_lcu_enrich import _enrich_from_lcu
from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK = ROOT / "web" / "data" / "ui_mock"
SR = MOCK / "last_match_sr.json"
ARAM = MOCK / "last_match_aram.json"
ARENA = MOCK / "last_match_arena.json"

_PUUID = "synthetic-operator"

_CHART = """() => Array.from(
  document.querySelectorAll("#lm-chart-list > .lm-chart-row")
).map((r) => [
  r.querySelector(".lm-chart-label").textContent.trim(),
  r.querySelector(".lm-chart-bar-ally .lm-chart-bar-value").textContent.trim(),
  r.querySelector(".lm-chart-bar-enemy .lm-chart-bar-value").textContent.trim(),
  r.querySelector(".lm-chart-vs").textContent.trim(),
  r.querySelector(".lm-chart-vs").getAttribute("title") || "",
])"""

# 5-phase audit, STRUCTURE / TYPOGRAPHY: the wider "vs avg" cell must not
# squeeze one bar or overflow the row.
_LAYOUT = """() => Array.from(
  document.querySelectorAll("#lm-chart-list > .lm-chart-row")
).map((r) => {
  const w = (sel) => r.querySelector(sel).getBoundingClientRect().width;
  const vs = r.querySelector(".lm-chart-vs");
  return {
    ally: w(".lm-chart-bar-ally"), enemy: w(".lm-chart-bar-enemy"),
    vs: w(".lm-chart-vs"), vsScroll: vs.scrollWidth, vsClient: vs.clientWidth,
    rowScroll: r.scrollWidth, rowClient: r.clientWidth,
    vsFont: parseFloat(getComputedStyle(vs).fontSize),
    labelFont: parseFloat(getComputedStyle(
      r.querySelector(".lm-chart-label")).fontSize),
  };
})"""

_VIEWPORTS = [(1920, 1080), (1920, 920)]


def _identity(payload):
    return payload


def _arena_detail(subteams, per_team, me_subteam):
    """A synthetic LCU game detail of the recorded Arena shape: teamId is a
    100 / 200 half, the real team is stats.playerSubteamId."""
    idents, parts = [], []
    pid = 0
    for sub in range(1, subteams + 1):
        for slot in range(per_team):
            pid += 1
            me = sub == me_subteam and slot == 0
            idents.append({"participantId": pid, "player": {
                "puuid": _PUUID if me else f"synthetic-{pid}",
                "gameName": f"P{pid}", "tagLine": "T1"}})
            parts.append({
                "participantId": pid, "championId": 10 + pid,
                "teamId": 100 if sub <= subteams // 2 else 200,
                "spell1Id": 4, "spell2Id": 7,
                "stats": {"kills": sub, "deaths": 1, "assists": 0,
                          "win": sub == 1, "playerSubteamId": sub,
                          "subteamPlacement": sub},
            })
    return {
        "gameId": 9002, "gameMode": "CHERRY", "queueId": 1750, "mapId": 30,
        "gameDuration": 920, "participantIdentities": idents,
        "participants": parts,
        "teams": [{"teamId": 100, "towerKills": 0},
                  {"teamId": 0, "towerKills": 0}],
    }


def _sr_detail():
    idents, parts = [], []
    for pid in range(1, 11):
        idents.append({"participantId": pid, "player": {
            "puuid": _PUUID if pid == 1 else f"synthetic-{pid}",
            "gameName": f"P{pid}", "tagLine": "T1"}})
        parts.append({"participantId": pid, "championId": 10 + pid,
                      "teamId": 100 if pid <= 5 else 200,
                      "stats": {"kills": 1, "win": pid <= 5}})
    return {"gameId": 9001, "gameMode": "CLASSIC", "queueId": 420,
            "mapId": 11, "participantIdentities": idents,
            "participants": parts, "teams": [{"teamId": 100},
                                             {"teamId": 200}]}


def _pre_subteam_shape(payload):
    """The pre-S144-U-515 payload: one team_id per duo (100..600) and no row
    subteam fields. Since S144-U-526 the Arena mock itself carries the
    recorded live shape (team_id halves, subteam_id on every row)."""
    e = payload["match"]["enriched"]
    for r in e["roster"]:
        r["team_id"] = r.pop("subteam_id") * 100
        r.pop("subteam_placement")
    e["team_id"] = next(r for r in e["roster"] if r["is_me"])["team_id"]
    return payload


def _no_map(payload):
    payload["match"]["enriched"].pop("map_id", None)
    return payload


def _chart(mock_server, pw_browser, mode, fixture, edit, viewport):
    body = json.dumps(edit(json.loads(fixture.read_text(encoding="utf-8"))))
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True,
        viewport={"width": viewport[0], "height": viewport[1]},
    )
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route(
        "**/data/ui_mock/" + fixture.name + "*",
        lambda route: route.fulfill(
            status=200, content_type="application/json", body=body),
    )
    try:
        page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => document.querySelectorAll("
            "'#lm-chart-list > .lm-chart-row').length > 0)()",
            timeout=10_000,
        )
        rows = page.evaluate(_CHART)
        # The Graph tab is hidden by default; open it to measure boxes.
        page.click(".lm-tab[data-tab='graph']")
        page.wait_for_function(
            "(() => { const r = document.querySelector("
            "'#lm-chart-list > .lm-chart-row');"
            " return r && r.getBoundingClientRect().width > 0; })()",
            timeout=10_000,
        )
        _chart.layout = page.evaluate(_LAYOUT)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    return {r[0]: tuple(r[1:]) for r in rows}, [r[0] for r in rows]


def _arena_expected():
    """Ally sums and per-team enemy averages, derived from the fixture."""
    e = json.loads(ARENA.read_text(encoding="utf-8"))["match"]["enriched"]
    me = next(r for r in e["roster"] if r["is_me"])["subteam_id"]
    others = sorted({r["subteam_id"] for r in e["roster"]} - {me})
    out = {}
    for key in ("kills", "deaths", "assists"):
        ally = sum(r[key] for r in e["roster"] if r["subteam_id"] == me)
        rest = sum(r[key] for r in e["roster"] if r["subteam_id"] != me)
        out[key] = (str(ally), str(int(rest / len(others) + 0.5)))
    return out, len(others)


def test_enricher_carries_the_arena_subteam():
    out = _enrich_from_lcu(_arena_detail(8, 2, 3), _PUUID)
    roster = out["roster"]
    assert len(roster) == 16
    assert [r["subteam_id"] for r in roster] == [
        s for s in range(1, 9) for _ in range(2)]
    assert [r["subteam_placement"] for r in roster] == [
        r["subteam_id"] for r in roster]
    me = [r for r in roster if r["is_me"]]
    assert len(me) == 1 and me[0]["subteam_id"] == 3
    assert {r["team_id"] for r in roster} == {100, 200}
    # A trio lobby (7 recorded games) groups the same way.
    trio = _enrich_from_lcu(_arena_detail(6, 3, 2), _PUUID)["roster"]
    assert sum(r["subteam_id"] == 2 for r in trio) == 3


def test_enricher_sends_zero_subteam_outside_arena_and_keeps_order():
    roster = _enrich_from_lcu(_sr_detail(), _PUUID)["roster"]
    assert {(r["subteam_id"], r["subteam_placement"]) for r in roster} == {
        (0, 0)}
    keys = list(roster[0])
    assert keys[-3:] == ["win", "subteam_id", "subteam_placement"]
    arena_keys = list(_enrich_from_lcu(_arena_detail(4, 2, 1),
                                       _PUUID)["roster"][0])
    assert arena_keys == keys


def test_fixture_premises():
    e = json.loads(ARENA.read_text(encoding="utf-8"))["match"]["enriched"]
    assert e["map_id"] == 30 and e["queue_id"] == 1750
    assert all(t["tower_kills"] == 0 for t in e["teams"])
    me = next(r for r in e["roster"] if r["is_me"])
    assert sum(r["subteam_id"] == me["subteam_id"] for r in e["roster"]) == 2
    # The recorded live shape: team_id is the 100 / 200 half (S144-U-526).
    assert {r["team_id"] for r in e["roster"]} == {100, 200}
    assert sum(r["team_id"] == me["team_id"] for r in e["roster"]) == 6
    _, n = _arena_expected()
    assert n == 5
    for f in (SR, ARAM):
        t = json.loads(f.read_text(encoding="utf-8"))["match"]["enriched"]
        assert any(x.get("tower_kills") for x in t["teams"])


@pytest.mark.parametrize("viewport", _VIEWPORTS)
def test_arena_mock_compares_the_team_with_the_lobby_average(
        mock_server, pw_browser, viewport):
    chart, labels = _chart(mock_server, pw_browser, "arena", ARENA,
                           _identity, viewport)
    assert labels == ["Kills", "Deaths", "Assists", "Damage", "Damage Tkn",
                      "Gold"]
    exp, n = _arena_expected()
    assert chart["Kills"][:2] == exp["kills"]
    assert chart["Deaths"][:2] == exp["deaths"]
    assert chart["Assists"][:2] == exp["assists"]
    for label in labels:
        vs, title = chart[label][2:]
        assert vs.lower() == "vs avg", (label, vs)
        assert f"other {n} teams" in title, (label, title)
    layout = _chart.layout
    assert len(layout) == len(labels)
    for box in layout:
        assert box["ally"] > 100 and abs(box["ally"] - box["enemy"]) < 1, box
        assert box["vsScroll"] <= box["vsClient"], box
        assert box["rowScroll"] <= box["rowClient"], box
        assert box["vsFont"] == box["labelFont"] >= 16, box


def test_arena_pre_subteam_payload_groups_by_team_id(mock_server,
                                                    pw_browser):
    chart, labels = _chart(mock_server, pw_browser, "arena", ARENA,
                           _pre_subteam_shape, _VIEWPORTS[0])
    exp, n = _arena_expected()
    assert "Towers" not in labels, labels
    assert chart["Kills"][:2] == exp["kills"]
    assert chart["Deaths"][:2] == exp["deaths"]
    assert f"other {n} teams" in chart["Kills"][3]


def test_arena_without_map_id_draws_no_towers(mock_server, pw_browser):
    chart, labels = _chart(mock_server, pw_browser, "arena", ARENA, _no_map,
                           _VIEWPORTS[0])
    assert "Towers" not in labels, labels
    assert chart["Kills"][2].lower() == "vs avg"


@pytest.mark.parametrize("mode, fixture", [("sr", SR), ("aram", ARAM)])
def test_five_v_five_keeps_summed_enemy_and_towers(mock_server, pw_browser,
                                                   mode, fixture):
    e = json.loads(fixture.read_text(encoding="utf-8"))["match"]["enriched"]
    me = e["team_id"]
    kills = (str(sum(r["kills"] for r in e["roster"] if r["team_id"] == me)),
             str(sum(r["kills"] for r in e["roster"] if r["team_id"] != me)))
    towers = tuple(str(next(t["tower_kills"] for t in e["teams"]
                            if (t["team_id"] == me) is side))
                   for side in (True, False))
    chart, labels = _chart(mock_server, pw_browser, mode, fixture, _identity,
                           _VIEWPORTS[0])
    assert chart["Kills"][:2] == kills
    assert chart["Towers"][:2] == towers
    for label in labels:
        assert chart[label][2:] == ("vs", ""), (label, chart[label])
