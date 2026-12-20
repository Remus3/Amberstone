"""S144-T-3371: no CV laning override while the player is dead (HP 0).

The Live Client reads HP 0 until respawn. "Disengage", "shove" and "back off"
are all orders a dead player cannot follow, so the static chips stay.
"""
from __future__ import annotations

import pytest

from core import laning_cv_overrides as cvo
from core.coach_choices import CoachChoice
from dashboard import _deterministic_coaching as dc

_VISIBLE = {"champion": "Zed", "is_dead": False, "respawn_in_s": None,
            "visible": True, "missing_for_s": None}
_DEAD = {**_VISIBLE, "is_dead": True, "respawn_in_s": 18.0, "visible": False}
_MISSING = {**_VISIBLE, "visible": False, "missing_for_s": 9.0}


@pytest.mark.parametrize("hp", [0, 0.0, -0.0, "0", -0.1])
@pytest.mark.parametrize("status", [{}, _VISIBLE, _DEAD, _MISSING])
@pytest.mark.parametrize("verdict", ["all_in", "trade", "hold"])
def test_dead_player_gets_no_override(hp: object, status: dict, verdict: str) -> None:
    assert cvo.cv_override(status, hp, verdict) is None


@pytest.mark.parametrize(("status", "kind"), [
    (_VISIBLE, "low_hp"), (_DEAD, "enemy_dead"), (_MISSING, "enemy_missing"),
])
def test_a_sliver_of_hp_is_alive(status: dict, kind: str) -> None:
    got = cvo.cv_override(status, 0.001, "trade")
    assert got is not None
    assert got["kind"] == kind


@pytest.mark.parametrize("hp", [None, "junk", float("nan"), True, False])
@pytest.mark.parametrize(("status", "kind"), [
    (_DEAD, "enemy_dead"), (_MISSING, "enemy_missing"),
])
def test_unknown_hp_is_not_death(hp: object, status: dict, kind: str) -> None:
    got = cvo.cv_override(status, hp, "trade")
    assert got is not None
    assert got["kind"] == kind


@pytest.mark.parametrize("status", [_VISIBLE, _DEAD, _MISSING])
def test_served_chips_stay_static_while_dead(status: dict) -> None:
    """From the dashboard's own liveclient summary down to the served chips."""
    hp = dc._hp_fraction({}, {"hp": 0, "hp_max": 1800})
    assert hp == 0.0
    base = [CoachChoice(key="A", label="Trade now"),
            CoachChoice(key="B", label="Farm safe")]
    out = cvo.apply_cv_to_choices(base, "Zed", hp, base_verdict="trade",
                                  vision_state={"enemies": {"Zed": status}})
    assert out is base
