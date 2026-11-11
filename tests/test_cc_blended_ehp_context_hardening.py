"""Hardening pins for core.cc_blended_ehp_context (s144 true-audit, S144-T-62).

The ARAM, Arena, Brawl and SR coach prompts pass the Live Client roster,
whose ``championName`` is a DISPLAY name ("Wukong", "Cho'Gath"), while the
unconditional per-spell CC registry keys on canonical DDragon ids
("MonkeyKing", "Chogath"). Before this pass five registered champions
rendered nothing from a live roster. The renderer also raised out of the
prompt build on a non-number kwarg, rendered "nan%" / "--50%" on a
non-finite or negative one, accepted a whitespace or non-str mode, read a
padded name as unknown, iterated a bare string per character, summed a
bool / str / infinite engine value, and swallowed an engine failure
without a log line.

Every test here names the defect it pins; the engine is stubbed except in
the display-name parity test, which reads the real registry.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from unittest.mock import patch

import pytest

import core.cc_blended_ehp_context as mod
from core.cc_blended_ehp_context import cc_blended_ehp_impact_line

_PATCH_TARGET = "core.cc_blended_ehp_context.compute_cc_pressure"


@dataclass(frozen=True)
class _Res:
    total_cc_seconds: object = 0.0


def _spy_table(table: dict, seen: list):
    def _stub(champion, mode="SR"):
        seen.append((champion, mode))
        return _Res(table.get(champion, 0.0))

    return _stub


# ---------------------------------------------------------------- F1 names

# (canonical id, Live Client display name) for every unconditional-CC
# champion whose display name differs from its id, measured against the
# 16.22.1 DDragon roster this cycle.
_DISPLAY_PAIRS = (
    ("AurelionSol", "Aurelion Sol"),
    ("Chogath", "Cho'Gath"),
    ("KSante", "K'Sante"),
    ("MonkeyKing", "Wukong"),
    ("XinZhao", "Xin Zhao"),
)


@pytest.mark.parametrize(("cid", "display"), _DISPLAY_PAIRS)
def test_display_name_renders_same_line_as_canonical_id(cid, display):
    by_id = cc_blended_ehp_impact_line([cid], "ARAM")
    assert by_id, f"{cid} carries no registered CC any more - re-measure"
    assert cc_blended_ehp_impact_line([display], "ARAM") == by_id


def test_wukong_and_chogath_contribute_from_a_live_roster():
    by_id = cc_blended_ehp_impact_line(["MonkeyKing", "Chogath"], "SR")
    assert by_id
    assert cc_blended_ehp_impact_line(["Wukong", "Cho'Gath"], "SR") == by_id


def test_display_name_reaches_engine_as_canonical_id():
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"MonkeyKing": 1.5}, seen)):
        line = cc_blended_ehp_impact_line(["  Wukong "], "SR")
    assert [s[0] for s in seen] == ["MonkeyKing"]
    assert line.startswith("Enemy CC pressure: 1.5s")


def test_resolver_failure_falls_back_to_the_name(caplog):
    seen: list = []

    def _boom(_name):
        raise RuntimeError("resolver down")

    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, seen)), patch(
        "core.archetype_picks.canonical_champion_id", _boom
    ), caplog.at_level(logging.DEBUG, logger=mod.__name__):
        line = cc_blended_ehp_impact_line(["Morgana"], "SR")
    assert [s[0] for s in seen] == ["Morgana"]
    assert "3.0s" in line
    assert any("Morgana" in r.getMessage() for r in caplog.records)


@pytest.mark.parametrize("junk", [None, "", 5])
def test_resolver_junk_answer_falls_back_to_the_name(junk):
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, seen)), patch(
        "core.archetype_picks.canonical_champion_id", lambda _n: junk
    ):
        cc_blended_ehp_impact_line(["Morgana"], "SR")
    assert [s[0] for s in seen] == ["Morgana"]


def test_one_for_all_duplicates_still_sum():
    # ONEFORALL routes to the Brawl coach: five enemies of ONE champion
    # each carry the CC, so a roster is never de-duplicated.
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"MonkeyKing": 1.0}, seen)):
        line = cc_blended_ehp_impact_line(["Wukong"] * 3, "SR")
    assert len(seen) == 3
    assert line.startswith("Enemy CC pressure: 3.0s")


# --------------------------------------------------------- F2 roster shape


@pytest.mark.parametrize(
    "roster",
    ["Morgana", b"Morgana", {"Morgana": 1}, {"Morgana"},
     (n for n in ["Morgana"]), 5],
)
def test_only_a_list_or_tuple_roster_is_read(roster):
    seen: list = []
    table = {"Morgana": 3.0, "M": 9.0, "o": 9.0, "a": 9.0}
    with patch(_PATCH_TARGET, _spy_table(table, seen)):
        assert cc_blended_ehp_impact_line(roster, "SR") == ""
    assert seen == []


def test_non_string_entries_never_reach_engine():
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, seen)):
        line = cc_blended_ehp_impact_line(
            [5, None, b"Morgana", ["Morgana"], True, "", "   ", "Morgana"],
            "SR",
        )
    assert [s[0] for s in seen] == ["Morgana"]
    assert "3.0s" in line


def test_oversized_name_never_reaches_engine():
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({}, seen)):
        assert cc_blended_ehp_impact_line(["X" * 200], "SR") == ""
    assert seen == []


def test_roster_read_is_bounded():
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 0.1}, seen)):
        cc_blended_ehp_impact_line(["Morgana"] * 500, "SR")
    assert len(seen) == mod._MAX_ENEMIES
    assert mod._MAX_ENEMIES >= 14  # Arena: 7 enemy duos


# ----------------------------------------------------------------- F3 mode


@pytest.mark.parametrize("mode", ["   ", "\t", 5, ["ARAM"], b"ARAM", True])
def test_blank_or_non_string_mode_is_empty_without_engine(mode):
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, seen)):
        assert cc_blended_ehp_impact_line(["Morgana"], mode) == ""
    assert seen == []


def test_padded_mode_reaches_engine_stripped():
    seen: list = []
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, seen)):
        cc_blended_ehp_impact_line(["Morgana"], "  ARAM ")
    assert seen == [("Morgana", "ARAM")]


# ---------------------------------------------------------- F4 tuning kwargs


@pytest.mark.parametrize(
    "window", [math.nan, math.inf, -math.inf, "6", None, True, False, -0.0]
)
def test_unusable_fight_window_is_empty_never_raises(window):
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, [])):
        assert cc_blended_ehp_impact_line(
            ["Morgana"], "SR", fight_window_s=window
        ) == ""


@pytest.mark.parametrize(
    "factor", [math.nan, math.inf, None, "0.5", True, -0.1, -1.0, 1.5]
)
def test_unusable_effectiveness_factor_is_empty_never_raises(factor):
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, [])):
        assert cc_blended_ehp_impact_line(
            ["Morgana"], "SR", cc_effectiveness_factor=factor
        ) == ""


def test_integer_kwargs_still_render():
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 1.4}, [])):
        line = cc_blended_ehp_impact_line(
            ["Morgana"], "SR", fight_window_s=7, cc_effectiveness_factor=1
        )
    assert line == (
        "Enemy CC pressure: 1.4s over 7s fight = 20% saturation, "
        "blended-EHP impact -20%"
    )


# ------------------------------------------------------- F5 engine values


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, True, "1.5"])
def test_unusable_engine_value_is_skipped(bad):
    with patch(_PATCH_TARGET, _spy_table({"Bad": bad, "Morgana": 3.0}, [])):
        assert cc_blended_ehp_impact_line(["Bad"], "SR") == ""
        line = cc_blended_ehp_impact_line(["Bad", "Morgana"], "SR")
    assert line.startswith("Enemy CC pressure: 3.0s")
    assert "nan" not in line
    assert "inf" not in line


def test_overflowing_sum_is_empty_not_inf():
    with patch(_PATCH_TARGET, _spy_table({"Big": 1e308}, [])):
        assert cc_blended_ehp_impact_line(["Big", "Big"], "SR") == ""


def test_engine_failure_is_logged_and_skipped(caplog):
    def _stub(champion, mode="SR"):
        if champion == "Boom":
            raise KeyError("registry row")
        return _Res(3.0)

    with patch(_PATCH_TARGET, _stub), caplog.at_level(
        logging.DEBUG, logger=mod.__name__
    ):
        line = cc_blended_ehp_impact_line(["Boom", "Morgana"], "SR")
    assert "3.0s" in line
    assert any("Boom" in r.getMessage() for r in caplog.records)


def test_line_has_no_double_minus_or_non_finite_text():
    with patch(_PATCH_TARGET, _spy_table({"Morgana": 3.0}, [])):
        line = cc_blended_ehp_impact_line(
            ["Morgana"], "SR", cc_effectiveness_factor=0.0
        )
    assert "--" not in line
    assert line.endswith("blended-EHP impact -0%")
