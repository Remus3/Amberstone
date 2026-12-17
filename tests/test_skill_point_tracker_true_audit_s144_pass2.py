# arch: s144 true-audit pass 2 - core/skill_point_tracker.py | section=tests | frozen=no
r"""s144 lane 8 (true-audit), second pass over `core/skill_point_tracker.py`.

The first pass (tests/test_skill_point_tracker_true_audit_s144.py, K1-K7)
hardened the wire input and the toast producer against a poisoned stamp.
`step` itself still trusted the carried state. Measured on the pre-fix
module by calling the real functions:

  S144-T-2676  `step` raised on a malformed carried state: TypeError on a
      `since` stamp that is not a number ("x" - the very state the first
      pass made `skill_point_callout` survive), TypeError on a str `level`,
      TypeError on `since=None`, and AttributeError on a state that is not a
      TrackerState at all (None, {}). `skill_point_callout` raised
      AttributeError on None / {}. Now a malformed state reads as unseen:
      the tick reseeds silently (first sight is state), and the callout is
      None.
  S144-T-2677  A padded or whitespace-only champion str (" ", "\t",
      " Annie", "Annie ") was a DIFFERENT champion from the stored one, so a
      single junk tick read as a new game: every held point was restamped
      at that tick (the hold clock restarted, the nag reset) and the next
      clean tick reset it again. `kit_rules(" Jayce ")` read the standard
      kit. Now the name is stripped; whitespace-only is unknown and keeps
      the stored champion.
  S144-T-2678  The same champion spelled by two sources ("Lee Sin" from the
      display name, "LeeSin" from the Match-V5 / DDragon key; "Kai'Sa" /
      "KaiSa"; "Dr. Mundo" / "DrMundo") read as a champion change and reset
      the held points. Identity now compares the normalised key that
      `kit_rules` already used for the kit lookup.

Synthetic, name-scrubbed fixtures only.
"""
from __future__ import annotations

import pytest

from core import skill_point_tracker as spt


def _rd(level, q=0, w=0, e=0, r=0):
    return spt.read_skill_snapshot(
        {"level": level, "ability_ranks": {"q": q, "w": w, "e": e, "r": r}})


def _held(champion="Annie"):
    """A tracker holding one spendable point stamped at game time 50.0."""
    st, _ = spt.step(spt.TrackerState(), _rd(1, q=1), 1.0, champion)
    st, ev = spt.step(st, _rd(2, q=1), 50.0, champion)
    assert [e["kind"] for e in ev] == ["skill_point"] and st.since == (50.0,)
    return st


# ------------------------------------------------- S144-T-2676 carried state

_BAD_STATES = [
    None,
    {},
    "state",
    spt.TrackerState(seen=True, level=2, since=("x",), champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=(None,), champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=(True,), champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=(float("nan"),),
                     champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=(1e300,), champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=None, champion="Annie"),
    spt.TrackerState(seen=True, level=2, since="ab", champion="Annie"),
    spt.TrackerState(seen=True, level="2", since=(), champion="Annie"),
    spt.TrackerState(seen=True, level=2.0, since=(), champion="Annie"),
    spt.TrackerState(seen=True, level=None, since=(), champion="Annie"),
    spt.TrackerState(seen=True, level=10**400, since=(), champion="Annie"),
    spt.TrackerState(seen=True, level=2, since=(), champion=["Annie"]),
    spt.TrackerState(seen=True, level=2, since=tuple([1.0] * 500),
                     champion="Annie"),
]


@pytest.mark.parametrize("bad", _BAD_STATES)
def test_step_on_a_malformed_state_reseeds_instead_of_raising(bad):
    # Level 2 with Q 1 holds one spendable point. A malformed state reads
    # as unseen, so this is first sight: state, not an event.
    st, ev = spt.step(bad, _rd(2, q=1), 60.0, "Annie")
    assert ev == []
    assert st == spt.TrackerState(seen=True, level=2, since=(60.0,),
                                  champion="Annie")


@pytest.mark.parametrize("bad", _BAD_STATES)
def test_callout_on_a_malformed_state_is_none(bad):
    assert spt.skill_point_callout(bad, 10_000.0) is None


def test_reseeded_state_then_tracks_normally():
    st, _ = spt.step(None, _rd(2, q=1), 60.0, "Annie")
    st, ev = spt.step(st, _rd(2, q=2), 70.0, "Annie")
    assert [e["kind"] for e in ev] == ["skill_spent"]
    assert ev[0]["held_for"] == 10.0


def test_a_good_state_is_untouched():
    # Positive control: a valid carried state (list-free tuple of floats,
    # int level) keeps its stamps; int stamps are a valid clock too.
    st = spt.TrackerState(seen=True, level=2, since=(50,), champion="Annie")
    st2, ev = spt.step(st, _rd(2, q=2), 60.0, "Annie")
    assert [e["kind"] for e in ev] == ["skill_spent"]
    assert ev[0]["held_for"] == 10.0
    assert spt.skill_point_callout(st, 50 + spt.NAG_AFTER_S) is not None
    assert spt.step(spt.TrackerState(), _rd(2, q=1), 1.0, "Annie")[0].since \
        == (1.0,)


# ------------------------------------------- S144-T-2677 padded champion str

@pytest.mark.parametrize("junk", [" ", "\t", "\n", "   "])
def test_whitespace_champion_keeps_the_stored_champion(junk):
    st = _held()
    st2, ev = spt.step(st, _rd(2, q=1), 60.0, junk)
    assert ev == [] and st2.since == (50.0,) and st2.champion == "Annie"


@pytest.mark.parametrize("padded", [" Annie", "Annie ", "\tAnnie\n"])
def test_padded_champion_is_the_same_champion(padded):
    st = _held()
    st2, ev = spt.step(st, _rd(2, q=1), 60.0, padded)
    assert ev == [] and st2.since == (50.0,) and st2.champion == "Annie"
    co = spt.skill_point_callout(st2, 50.0 + spt.NAG_AFTER_S)
    assert co is not None


def test_padded_champion_reads_its_own_kit():
    assert spt.kit_rules(" Jayce ") is spt.SPECIAL_KITS["Jayce"]
    assert spt.kit_rules("\tAphelios\n").supported is False
    assert spt.kit_rules("   ") is spt.STANDARD


def test_a_padded_first_sight_stores_the_stripped_name():
    st, _ = spt.step(spt.TrackerState(), _rd(1, q=1), 1.0, " Annie ")
    assert st.champion == "Annie"


# --------------------------------------- S144-T-2678 one champion, two names

@pytest.mark.parametrize(("first", "second"), [
    ("Lee Sin", "LeeSin"),
    ("Kai'Sa", "KaiSa"),
    ("Dr. Mundo", "DrMundo"),
    ("Cho'Gath", "Chogath"),
])
def test_two_spellings_of_one_champion_are_not_a_new_game(first, second):
    st = _held(first)
    st2, ev = spt.step(st, _rd(2, q=1), 60.0, second)
    assert ev == [] and st2.since == (50.0,)
    st3, ev = spt.step(st2, _rd(2, q=2), 70.0, second)
    assert [e["kind"] for e in ev] == ["skill_spent"]
    assert ev[0]["held_for"] == 20.0


def test_a_different_champion_is_still_a_new_game():
    # Negative control: normalisation must not merge two real champions.
    st = _held("Annie")
    st2, ev = spt.step(st, _rd(2, q=1), 60.0, "Ahri")
    assert ev == [] and st2.champion == "Ahri" and st2.since == (60.0,)
