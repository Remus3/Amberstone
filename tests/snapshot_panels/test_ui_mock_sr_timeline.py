"""
tests/snapshot_panels/test_ui_mock_sr_timeline.py
The SR Post Game Review ui_mock carries the Match-V5 timeline the producer
attaches (session 144, lane uiux, S144-U-531; closes S144-U-509).

THE GAP. /api/last-match gets enriched.timeline from
dashboard/builders_lcu_enrich.py _attach_match_timeline (Match-V5 timeline ->
_enrich_match_timeline, then _fold_at_n_into_roster copies the @10 snapshot
onto every roster row). No last-match ui_mock fixture carried it, so the
Graph tab's GOLD / XP / CS sparklines and objective ribbon, and the LANE
MATCHUP card's Gold @10 / CS @10 rows, were only ever audited in their
pending state.

THE FIX. tests/fixtures/match_v5_timeline_sr_ui_mock.json is a synthetic
Match-V5 timeline: frame timestamps, curve shapes and event times are one
recorded queue-420 patch-16.11 game (rewind_history.db, values only; its
winning side on participants 1-5, its losing side on 6-10, same role slots),
each participant's curves scaled so the last frame lands on the fixture's own
goldEarned, creep score and champLevel. The fixture's enriched block is the
producer's output over it (re-derived by
test_ui_mock_sr_enriched_shape.test_the_enriched_block_is_the_enricher_output).
Event edits so the ribbon agrees with the fixture's team rows: the losing
side's last tower dropped (4 -> 3) and two of the three Void Grubs given to
the ally jungler (a 2 / 1 split, 11 of 85 recorded patch-16 games split the
pit); the fixture's team rows now give the enemy the first dragon, as the
recorded game did. No real match id, puuid or Riot ID (RM-906).

Rendering it found one defect: the ribbon's "Enemy" side label (bare --bad
at 16px on --surface-2) read 3.89-4.45:1 in five themes
(test_pgr_text_contrast.py now measures the ribbon).
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
FIXTURE = ROOT / "web" / "data" / "ui_mock" / "last_match_sr.json"
TIMELINE = ROOT / "tests" / "fixtures" / "match_v5_timeline_sr_ui_mock.json"

# Summoner's Rift total xp to reach each level (index = level).
XP_TO = [0, 0, 280, 660, 1140, 1720, 2400, 3180, 4060, 5040, 6120, 7300,
         8580, 9960, 11440, 13020, 14700, 16480, 18360]


def _level(xp):
    return max(n for n in range(1, 19) if xp >= XP_TO[n])


def _enriched():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["match"]["enriched"]


def _frames():
    tl = json.loads(TIMELINE.read_text(encoding="utf-8"))
    return tl["info"]["frames"]


def test_the_timeline_frames_are_whole_and_monotone():
    frames = _frames()
    e = _enriched()
    stamps = [f["timestamp"] for f in frames]
    assert len(frames) == 32
    assert stamps == sorted(stamps) and stamps[0] == 0
    # The last frame closes the fixture's own game.
    assert stamps[-1] == e["game_duration_s"] * 1000
    prev = None
    for f in frames:
        pf = f["participantFrames"]
        assert sorted(pf, key=int) == [str(p) for p in range(1, 11)]
        for k, v in pf.items():
            assert v["participantId"] == int(k)
            assert v["level"] == _level(v["xp"]), (f["timestamp"], k)
        if prev is None:
            for v in pf.values():
                assert (v["totalGold"], v["xp"], v["level"]) == (500, 0, 1)
                assert v["minionsKilled"] + v["jungleMinionsKilled"] == 0
        else:
            for k, v in pf.items():
                p = prev[k]
                for key in ("totalGold", "xp", "minionsKilled",
                            "jungleMinionsKilled"):
                    assert v[key] >= p[key], (f["timestamp"], k, key)
        prev = pf


def test_the_last_frame_lands_on_the_roster():
    last = _frames()[-1]["participantFrames"]
    for r in _enriched()["roster"]:
        v = last[str(r["participant_id"])]
        assert v["totalGold"] == r["gold"], r["participant_id"]
        assert v["minionsKilled"] + v["jungleMinionsKilled"] == r["cs"]
        assert v["level"] == r["champ_level"], r["participant_id"]


def test_the_final_diffs_are_the_roster_diffs():
    e = _enriched()
    tl = e["timeline"]
    side = {100: 1, 200: -1}
    gold = sum(side[r["team_id"]] * r["gold"] for r in e["roster"])
    cs = sum(side[r["team_id"]] * r["cs"] for r in e["roster"])
    assert (tl["final"]["gold"], tl["final"]["cs"]) == (gold, cs) == (7300, 48)
    assert tl["final"]["xp"] == tl["series"]["xp"][-1] == 1630
    assert len(tl["minutes"]) == len(tl["series"]["gold"]) == 32
    assert tl["duration_s"] == e["game_duration_s"]


def test_the_ribbon_agrees_with_the_team_rows():
    e = _enriched()
    evs = e["timeline"]["events"]
    teams = {t["team_id"]: t for t in e["teams"]}
    side_tid = {"ally": e["team_id"], "enemy": 300 - e["team_id"]}
    assert {ev["team"] for ev in evs} <= set(side_tid)
    counts = {"dragon": "dragon_kills", "baron": "baron_kills",
              "herald": "rift_herald_kills", "grubs": "horde_kills",
              "tower": "tower_kills", "inhibitor": "inhibitor_kills"}
    for kind, col in counts.items():
        for side, tid in side_tid.items():
            n = sum(1 for ev in evs if ev["kind"] == kind and ev["team"] == side)
            assert n == teams[tid][col], (kind, side, n, teams[tid][col])
    firsts = {"first_blood": "first_blood", "tower": "first_tower",
              "dragon": "first_dragon", "baron": "first_baron",
              "inhibitor": "first_inhibitor"}
    for kind, col in firsts.items():
        first = next(ev for ev in evs if ev["kind"] == kind)
        for side, tid in side_tid.items():
            assert teams[tid][col] == (first["team"] == side), (kind, side)
    assert [ev["t_s"] for ev in evs] == sorted(ev["t_s"] for ev in evs)
    assert evs[-1]["t_s"] <= e["game_duration_s"]
    # Patch 16: one pit of three grubs, one Herald.
    assert sum(1 for ev in evs if ev["kind"] == "grubs") == 3
    assert sum(1 for ev in evs if ev["kind"] == "herald") == 1


def test_the_at_n_snapshot_is_folded_onto_the_roster():
    e = _enriched()
    at_n = e["timeline"]["at_n"]
    assert (at_n["target_minute"], at_n["minute"]) == (10, 10)
    ten = next(f for f in _frames() if round(f["timestamp"] / 60000) == 10)
    for r in e["roster"]:
        pid = str(r["participant_id"])
        v = ten["participantFrames"][pid]
        snap = {"gold": v["totalGold"],
                "cs": v["minionsKilled"] + v["jungleMinionsKilled"]}
        assert at_n["by_pid"][pid] == snap, pid
        assert (r["gold_at_n"], r["cs_at_n"], r["at_n_minute"]) == (
            snap["gold"], snap["cs"], 10), pid


_GRAPH = """() => {
  const wrap = document.getElementById("lm-tl-wrap");
  const pending = document.getElementById("lm-chart-pending");
  const charts = Array.from(document.querySelectorAll(
    "#lm-tl-charts > .lm-tl-chart")).map((c) => [
      c.querySelector(".lm-tl-chart-label").textContent.trim(),
      c.querySelector(".lm-tl-chart-final").textContent.trim(),
      c.dataset.lead,
      c.querySelectorAll(".lm-tl-spark-line").length]);
  const items = Array.from(document.querySelectorAll("#lm-tl-ribbon > li"));
  const ev = items.map((li) => [
    li.dataset.team,
    li.querySelector(".lm-tl-ev-clock").textContent.trim(),
    li.querySelector(".lm-tl-ev-label").textContent.trim(),
    li.querySelector(".lm-tl-ev-side").textContent.trim()]);
  const over = items.filter((li) => li.scrollWidth > li.clientWidth).length;
  const fonts = items.flatMap((li) => Array.from(li.children)).map(
    (el) => parseFloat(getComputedStyle(el).fontSize));
  const ribbon = document.getElementById("lm-tl-ribbon").getBoundingClientRect();
  return {
    wrap: !wrap.hidden && wrap.checkVisibility(),
    pending: pending ? pending.checkVisibility() : false,
    charts, ev, over, fonts,
    ribbonW: ribbon.width, ribbonH: ribbon.height,
    page: document.documentElement.scrollWidth - window.innerWidth,
  };
}"""


@pytest.mark.parametrize("height", [1080, 920])
def test_the_graph_tab_draws_the_timeline(mock_server, pw_browser, height):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(
        ignore_https_errors=True, viewport={"width": 1920, "height": height})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#last-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "(() => document.querySelectorAll("
            "'#lm-chart-list > .lm-chart-row').length > 0)()",
            timeout=10_000)
        page.click("#lm-tabbed-section .lm-tab[data-tab='graph']")
        page.wait_for_selector("#lm-tl-ribbon > li.lm-tl-ev", timeout=10_000)
        got = page.evaluate(_GRAPH)
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert got["wrap"] is True and got["pending"] is False, got
    assert got["charts"] == [
        ["GOLD DIFF", "+7.3k", "ally", 1],
        ["XP DIFF", "+1.6k", "ally", 1],
        ["CS DIFF", "+48", "ally", 1],
    ], got["charts"]
    want = [[ev["team"], ev["clock"], ev["label"],
             {"ally": "Ally", "enemy": "Enemy"}[ev["team"]]]
            for ev in _enriched()["timeline"]["events"]]
    # textContent keeps the source case; the side is uppercased by CSS.
    assert got["ev"] == want, got["ev"]
    assert len(want) == 23
    assert want[0] == ["ally", "3:08", "First Blood", "Ally"]
    assert {"Fire Dragon", "Water Dragon", "Chemtech Dragon", "Baron",
            "Rift Herald", "Void Grubs", "Tower", "Inhibitor"} == {
                w[2] for w in want[1:]}
    assert got["over"] == 0 and got["page"] <= 0, got
    assert got["ribbonW"] > 0 and got["ribbonH"] > 0, got
    assert min(got["fonts"]) >= 16, got["fonts"]
