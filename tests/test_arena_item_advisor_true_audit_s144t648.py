"""coaches/_arena_item_advisor.py - true-audit lane, s144 cycle 648 (second pass).

First pass: s144 cycle 164 (tests/test_arena_item_advisor_true_audit_s144t164.py).
The head of the advisor's list is the Arena deterministic block's anvil
headline (core/arena_deterministic_coach.py _anvil_line reads
build_remaining[0]), so a needless reorder changes the live advice.

  S144-T-2643 a pivot fires even when a counter item already sits in the
             top two: _push_to_front skipped the in-top-two match and moved
             the NEXT match to the front, demoting the curated first item
             (15 live arena entries, e.g. Kai'Sa: Kraken Slayer at 2nd and
             Terminus later, so 2+ tanks put Terminus ahead of Reaper's Toll)
  S144-T-2644 the anti-heal substitution matched the build entry by exact
             string only, so a case / spelling variant of Lord Dominik's
             Regards got no Grievous Wounds swap
"""
from __future__ import annotations

import pytest

from coaches import _arena_item_advisor as aia

_CHAMP = "Testchamp"
_TANKS = ["Malphite", "Ornn"]
_HEALERS = ["Aatrox", "Soraka"]


@pytest.fixture
def db(monkeypatch):
    """Synthetic, already-loaded caches: (arena, aram, tags)."""
    arena: dict = {}
    aram: dict = {}
    tags: dict = {"Malphite": ["Tank"], "Ornn": ["Tank"]}
    monkeypatch.setattr(aia, "_arena_builds_cache", arena)
    monkeypatch.setattr(aia, "_aram_builds_cache", aram)
    monkeypatch.setattr(aia, "_tags_cache", tags)
    monkeypatch.setattr(aia, "_WARNED_LOAD_PATHS", set())
    return arena, aram, tags


@pytest.fixture
def cold(monkeypatch):
    """Cold caches over the REAL tracked data files."""
    for attr in ("_arena_builds_cache", "_aram_builds_cache", "_tags_cache"):
        monkeypatch.setattr(aia, attr, None)
    monkeypatch.setattr(aia, "_WARNED_LOAD_PATHS", set())


def _run(champ=_CHAMP, owned=(), opps=()):
    return aia.recompute_arena_build(champ, owned, 0, opps, 100)


# -- S144-T-2643: a counter already in the top two is left alone ------------

@pytest.mark.parametrize("build", [
    ["Terminus", "A Item", "B Item", "Void Staff"],
    ["A Item", "Terminus", "B Item", "Void Staff"],
], ids=["counter-first", "counter-second"])
def test_s144t2643_anti_tank_in_top_two_keeps_curated_order(db, build):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": list(build)}
    assert _run(opps=_TANKS) == build


@pytest.mark.parametrize("build", [
    ["Morellonomicon", "A Item", "B Item", "Thornmail"],
    ["A Item", "Morellonomicon", "B Item", "Thornmail"],
], ids=["counter-first", "counter-second"])
def test_s144t2643_anti_heal_in_top_two_keeps_curated_order(db, build):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": list(build)}
    assert _run(opps=_HEALERS) == build


def test_s144t2643_counter_outside_top_two_still_pushed(db):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": [
        "A Item", "B Item", "C Item", "Terminus", "Void Staff"]}
    assert _run(opps=_TANKS) == [
        "Terminus", "A Item", "B Item", "C Item", "Void Staff"]


def test_s144t2643_helper_is_a_no_op_with_a_match_in_the_window():
    build = ["x", "match-1", "y", "match-2"]
    aia._push_to_front(build, lambda s: s.startswith("match"), max_pos=2)
    assert build == ["x", "match-1", "y", "match-2"]


def test_s144t2643_helper_honours_max_pos():
    build = ["x", "y", "match-1", "match-2"]
    aia._push_to_front(build, lambda s: s.startswith("match"), max_pos=3)
    assert build == ["x", "y", "match-1", "match-2"]
    aia._push_to_front(build, lambda s: s.startswith("match"), max_pos=2)
    assert build == ["match-1", "x", "y", "match-2"]


def test_s144t2643_both_pivots_in_one_lobby(db):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": [
        "A Item", "B Item", "C Item", "Void Staff", "Morellonomicon"]}
    out = _run(opps=_TANKS + _HEALERS)
    assert out == ["Morellonomicon", "Void Staff", "A Item", "B Item",
                   "C Item"]


def test_s144t2643_live_kaisa_vs_two_tanks_keeps_reapers_toll_first(
        cold, monkeypatch):
    path, _src = aia._resolve_build_path("Kai'Sa")
    if not path or not any(aia._is_anti_tank(i) for i in path[:2]):
        pytest.skip("live Kai'Sa arena entry changed shape")
    monkeypatch.setattr(aia, "_load_tags",
                        lambda: {"Malphite": ["Tank"], "Ornn": ["Tank"]})
    out = aia.recompute_arena_build("Kai'Sa", [], 0, _TANKS, 100)
    assert out == path[:6]


def test_s144t2643_live_entries_never_reordered_with_counter_in_top_two(
        cold, monkeypatch):
    """Every live arena entry with an anti-tank item in its top two comes
    back in curated order against two tanks (15 entries when measured)."""
    monkeypatch.setattr(aia, "_load_tags",
                        lambda: {"Malphite": ["Tank"], "Ornn": ["Tank"]})
    checked = 0
    for champ, entry in aia._load_arena_builds().items():
        if champ.startswith("_") or not isinstance(entry, dict):
            continue
        path = aia._build_list(entry.get("ideal_core_priority"))
        if not any(aia._is_anti_tank(i) for i in path[:2]):
            continue
        checked += 1
        assert aia.recompute_arena_build(champ, [], 0, _TANKS, 100) == \
            path[:6], champ
    assert checked >= 1


# -- S144-T-2644: substitution by item identity, not exact string -----------

@pytest.mark.parametrize("ldr", [
    "Lord Dominik's Regards", "lord dominik's regards",
    "Lord Dominik's Regards (vs armor stackers)", "  LORD DOMINIK'S REGARDS ",
])
def test_s144t2644_substitution_matches_name_variants(db, ldr):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": [
        "Hamstringer", "Bloodthirster", "Kraken Slayer", ldr]}
    out = _run(opps=_HEALERS)
    assert out == ["Mortal Reminder", "Hamstringer", "Bloodthirster",
                   "Kraken Slayer"]


def test_s144t2644_unrelated_dominik_word_is_not_substituted(db):
    arena, _, _ = db
    arena[_CHAMP] = {"ideal_core_priority": [
        "Hamstringer", "Bloodthirster", "Regards Of Lord"]}
    assert _run(opps=_HEALERS) == [
        "Hamstringer", "Bloodthirster", "Regards Of Lord"]


def test_s144t2644_substitution_helper_returns_false_without_a_match():
    build = ["A Item", "B Item"]
    assert aia._substitute_in_build(
        build, {"Lord Dominik's Regards": "Mortal Reminder"}) is False
    assert build == ["A Item", "B Item"]


def test_s144t2644_identity_mapping_is_a_no_op():
    build = ["Mortal Reminder"]
    assert aia._substitute_in_build(
        build, {"mortal reminder": "Mortal Reminder"}) is False
    assert build == ["Mortal Reminder"]
