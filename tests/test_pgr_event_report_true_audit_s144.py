"""s144 lane 8 true-audit of core/pgr_event_report.py (S144-T-1663..1667).

Synthetic fixtures only (participant seats, no Riot ids). Each test names the
weakness it pins:

  S144-T-1663  render() / cohort_context() raised AttributeError or TypeError
               on a malformed match blob that every core.event_patterns
               criterion already reads as "no data".
  S144-T-1664  cohort_context() found its participant with a bare ``==`` and
               read the role through its own path, so a bool seat (True == 1)
               borrowed seat 1's cohort while every criterion refused it, and
               an unhashable teamPosition raised.
  S144-T-1665  whole-match aggregates (skill_order, objective_participation,
               kill_participation, plate_share) carry no time, but the
               decision view dated them t_ms 0 and printed them as 0m00s
               events, so a highlight window at game start picked them up.
  S144-T-1666  render() ran core.event_patterns.analyse() twice per player.
  S144-T-1667  _decision_history built a skill_level_up entry for every skill
               point and then discarded every one (t_ms None), so the skill
               branch of _fmt_attr was unreachable.
"""
from __future__ import annotations

import pytest

from core import event_patterns as ep
from core import highlight_reel as hr
from core import pgr_event_report as pgr

_POS = ["TOP", "JUNGLE", "MIDDLE", "BOTTOM", "UTILITY"]


def _match(win_team=200):
    return {"info": {"participants": [
        {"participantId": i, "teamId": 100 if i <= 5 else 200,
         "teamPosition": _POS[(i - 1) % 5],
         "win": (100 if i <= 5 else 200) == win_team,
         "timePlayed": 1800, "totalMinionsKilled": 200,
         "neutralMinionsKilled": 0, "goldEarned": 12000,
         "totalDamageDealtToChampions": 21000, "totalDamageTaken": 18000,
         "visionScore": 30, "wardsPlaced": 12, "wardsKilled": 4,
         "timeCCingOthers": 20, "totalHealsOnTeammates": 0,
         "damageDealtToTurrets": 3000, "kills": 5, "deaths": 4, "assists": 9}
        for i in range(1, 11)]}}


def _tl(events):
    return {"info": {"frameInterval": 60000,
                     "frames": [{"timestamp": 0, "participantFrames": {},
                                 "events": events}]}}


def _winner_timeline(pid=7):
    """A winner with purchases, skill points, a kill, a plate and a drake."""
    return _tl([
        {"type": "ITEM_PURCHASED", "timestamp": 30000, "participantId": pid,
         "itemId": 1055},
        {"type": "SKILL_LEVEL_UP", "timestamp": 61000, "participantId": pid,
         "skillSlot": 1},
        {"type": "SKILL_LEVEL_UP", "timestamp": 122000, "participantId": pid,
         "skillSlot": 2},
        {"type": "CHAMPION_KILL", "timestamp": 200000, "killerId": pid,
         "victimId": 2, "assistingParticipantIds": [8],
         "bounty": 300, "shutdownBounty": 0,
         "position": {"x": 1, "y": 1}},
        {"type": "TURRET_PLATE_DESTROYED", "timestamp": 250000,
         "killerId": pid, "teamId": 100},
        {"type": "ELITE_MONSTER_KILL", "timestamp": 300000,
         "killerId": pid, "killerTeamId": 200,
         "assistingParticipantIds": []},
        {"type": "ITEM_PURCHASED", "timestamp": 400000, "participantId": pid,
         "itemId": 3006},
    ])


def _baselines():
    return {"JUNGLE": {"gold_per_min": {
        "n": 40, "mean": 430.0,
        "p10": 200.0, "p25": 300.0, "p50": 450.0,
        "p75": 600.0, "p90": 800.0}}}


# --------------------------------------------- S144-T-1663 malformed blobs

_JUNK_MATCHES = [
    None,
    "match",
    [],
    {"info": "x"},
    {"info": ["x"]},
    {"info": {"participants": "abc"}},
    {"info": {"participants": [None, 3, "p", []]}},
    {"info": {"participants": {"participantId": 2}}},
]


@pytest.mark.parametrize("match", _JUNK_MATCHES)
def test_1663_cohort_context_never_raises_on_a_malformed_match(match):
    ctx = pgr.cohort_context(match, 2, _baselines())
    assert ctx == {"ranked": [], "unavailable": [], "role": ""}


@pytest.mark.parametrize("match", _JUNK_MATCHES)
def test_1663_render_never_raises_on_a_malformed_match(match):
    rep = pgr.render(match, _tl([]), 2, _baselines())
    assert rep["win"] is False and rep["view"] == "cost"
    assert rep["lines"] == [] and rep["role"] == ""
    assert rep["cohort"] == {"ranked": [], "unavailable": [], "role": ""}
    pgr.render_text(rep).encode("ascii")


def test_1663_junk_participant_entries_are_skipped_not_fatal():
    m = _match()
    m["info"]["participants"].insert(0, None)
    m["info"]["participants"].insert(3, "junk")
    ctx = pgr.cohort_context(m, 2, _baselines())
    assert ctx["role"] == "JUNGLE"
    assert {r["metric"] for r in ctx["ranked"]} == {"gold_per_min"}


# ---------------------------------- S144-T-1664 one seat reader, one role

@pytest.mark.parametrize("pid", [True, False, "2", 2.5, None, 0, 11])
def test_1664_a_non_seat_pid_gets_no_cohort(pid):
    # True == 1 used to borrow seat 1's participant through a bare ==.
    ctx = pgr.cohort_context(_match(), pid, _baselines())
    assert ctx == {"ranked": [], "unavailable": [], "role": ""}


def test_1664_a_bool_pid_renders_one_consistent_empty_report():
    rep = pgr.render(_match(win_team=100), _winner_timeline(1), True,
                     _baselines())
    assert rep["role"] == "" and rep["cohort"]["role"] == ""
    assert rep["win"] is False and rep["lines"] == []


def test_1664_an_integral_float_seat_still_reads_like_its_int():
    a = pgr.cohort_context(_match(), 2.0, _baselines())
    b = pgr.cohort_context(_match(), 2, _baselines())
    assert a == b and a["role"] == "JUNGLE"


@pytest.mark.parametrize("pos", [["JUNGLE"], {"a": 1}, 5, None, "", "NOPE"])
def test_1664_a_junk_team_position_reads_as_no_role_not_a_crash(pos):
    m = _match()
    m["info"]["participants"][1]["teamPosition"] = pos
    ctx = pgr.cohort_context(m, 2, _baselines())
    assert ctx["role"] == ""
    # No role, so no cohort table can match: every metric is unavailable.
    assert ctx["ranked"] == [] and "gold_per_min" in ctx["unavailable"]


def test_1664_report_role_and_cohort_role_come_from_one_reader():
    for pid in range(1, 11):
        rep = pgr.render(_match(), _tl([]), pid, None)
        assert rep["role"] == rep["cohort"]["role"] == ep.role_of(_match(),
                                                                  pid)


# -------------------------------------- S144-T-1665 untimed aggregates

def test_1665_the_untimed_set_is_exactly_the_criteria_that_carry_no_time():
    # Pin the premise: each UNTIMED criterion's Finding leaves t_ms at the
    # dataclass default, and each timed decision criterion sets a real one.
    by = {}
    for f in ep.analyse(_match(), _winner_timeline(7), 7):
        by.setdefault(f.criterion, []).append(f)
    for name in pgr.UNTIMED_CRITERIA:
        assert name in pgr.DECISION_CRITERIA
        assert by[name], name
        assert all(f.t_ms == 0 for f in by[name]), name
    assert set(pgr.UNTIMED_CRITERIA) == {
        "skill_order", "objective_participation", "kill_participation",
        "plate_share"}
    for name in set(pgr.DECISION_CRITERIA) - set(pgr.UNTIMED_CRITERIA):
        assert all(f.t_ms > 0 for f in by.get(name, [])), name


def test_1665_aggregate_decision_lines_carry_no_time():
    lines = pgr.decision_pattern(_match(), _winner_timeline(7), 7)
    by = {ln["criterion"]: ln for ln in lines}
    for name in ("skill_order", "objective_participation",
                 "kill_participation", "plate_share"):
        assert by[name]["t_ms"] is None, name
    bought = [ln["t_ms"] for ln in lines if ln["criterion"] == "item_purchased"]
    assert bought == [30000, 400000]


def test_1665_timed_lines_lead_in_order_and_untimed_trail_by_name():
    lines = pgr.decision_pattern(_match(), _winner_timeline(7), 7)
    timed = [ln for ln in lines if ln["t_ms"] is not None]
    untimed = [ln for ln in lines if ln["t_ms"] is None]
    assert lines == timed + untimed
    assert [ln["t_ms"] for ln in timed] == sorted(ln["t_ms"] for ln in timed)
    names = [ln["criterion"] for ln in untimed]
    assert names == sorted(names) and names


def test_1665_render_text_never_dates_an_aggregate_at_game_start():
    text = pgr.render_text(pgr.render(_match(), _winner_timeline(7), 7))
    text.encode("ascii")
    for line in text.splitlines():
        if "skill_order" in line or "plate_share" in line:
            assert " 0m00s" not in line, line
            assert "whole match" in line, line
    assert " 0m30s  item_purchased" in text


def test_1665_a_game_start_highlight_window_does_not_pick_up_aggregates():
    rep = pgr.render(_match(), _winner_timeline(7), 7)
    hits = hr.annotations_for(rep, 0.0, 45.0)
    assert [h["criterion"] for h in hits] == ["item_purchased"]


# ------------------------------------------ S144-T-1666 analyse runs once

def test_1666_render_runs_the_criteria_once_per_player(monkeypatch):
    calls = []
    real = ep.analyse

    def counting(match, timeline, pid):
        calls.append(pid)
        return real(match, timeline, pid)

    monkeypatch.setattr(ep, "analyse", counting)
    pgr.render(_match(), _winner_timeline(7), 7)
    pgr.render(_match(), _winner_timeline(2), 2)
    assert calls == [7, 2]


def test_1666_render_lines_equal_the_public_view_functions():
    m, tl = _match(), _winner_timeline(7)
    assert pgr.render(m, tl, 7)["lines"] == pgr.decision_pattern(m, tl, 7)
    assert pgr.render(m, tl, 2)["lines"] == pgr.cost_attribution(m, tl, 2)


# ---------------------------------- S144-T-1667 history is purchases only

def test_1667_decision_history_holds_only_timed_purchases():
    by = {}
    for f in ep.analyse(_match(), _winner_timeline(7), 7):
        by.setdefault(f.criterion, []).append(f)
    hist = pgr._decision_history(by)
    assert [h["decision"] for h in hist] == ["item_purchased"] * 2
    assert all(isinstance(h["t_ms"], int) for h in hist)


def test_1667_fmt_attr_names_an_unknown_decision_without_a_slot_lookup():
    assert pgr._fmt_attr(None) == "no preceding decision"
    assert pgr._fmt_attr({"decision": "item_purchased", "item_id": 3006,
                          "t_ms": 1000, "gap_ms": 5000}) == \
        "bought 3006 5s earlier"
    assert pgr._fmt_attr({"decision": "ward_placed", "t_ms": 1000,
                          "gap_ms": 2000}) == "ward_placed 2s earlier"
