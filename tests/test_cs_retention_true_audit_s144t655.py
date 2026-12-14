"""s144 true-audit second pass (cycle 655) of dashboard/_cs_retention.py.

First pass: tests/test_cs_retention_true_audit_s144.py (cycle 64, F1..F6).

F7  _CLEAR_PHASES did not cover the LCU gameflow vocabulary. Two documented
    phases that are NOT the champ-select -> game transition held a retained
    champ_select for its whole 120 s window:

    - "CheckedIntoTournament" is the Clash pre-champ-select lobby, the same
      class as "Lobby" / "Matchmaking". A champ-select kept from the
      previous queue was re-spliced into that snapshot, and because
      dashboard/_state_builder._preflip_mode_from_lcu reads champ_select
      BEFORE lobby, the dashboard pre-flipped to the OLD queue's mode (an
      ARAM champ-select over a Clash SR lobby read as "aram").
    - "FailedToLaunch" means the game that champ-select led to will not run;
      the retained champ-select describes a game that is not happening.

    Every documented phase is now named on exactly one side: clear, or hold
    (the transition phases ChampSelect / GameStart / InProgress / Reconnect).
"""
from __future__ import annotations

import unittest

from dashboard import _cs_retention
from dashboard._cs_retention import apply_cs_retention, reset_cs_retention
from dashboard._state_builder import _preflip_mode_from_lcu

# The LCU gameflow-phase vocabulary, as censused by
# tests/test_rc_facts_lcu_phase_rm462.py and tests/test_view_router_js_parity.py.
_DOCUMENTED = (
    "None", "Lobby", "Matchmaking", "CheckedIntoTournament", "ReadyCheck",
    "ChampSelect", "GameStart", "FailedToLaunch", "InProgress", "Reconnect",
    "WaitingForStats", "PreEndOfGame", "EndOfGame", "TerminatedInError",
)
# The champ-select -> game transition: a lost champ_select is bridged here.
_HOLD = frozenset({"ChampSelect", "GameStart", "InProgress", "Reconnect"})


def _seed(now=1000.0, queue_id=2400):
    apply_cs_retention(
        {"phase": "ChampSelect",
         "champ_select": {"queue_id": queue_id, "bench": [1, 2]}},
        now=now)


class _Base(unittest.TestCase):
    def setUp(self):
        reset_cs_retention()

    def tearDown(self):
        reset_cs_retention()


class F7PhaseVocabularyTests(_Base):
    def test_every_documented_phase_is_clear_or_hold(self):
        for phase in _DOCUMENTED:
            with self.subTest(phase=phase):
                self.assertNotEqual(
                    phase in _cs_retention._CLEAR_PHASES, phase in _HOLD)

    def test_clear_phases_are_documented_phases(self):
        self.assertLessEqual(_cs_retention._CLEAR_PHASES, set(_DOCUMENTED))

    def test_checked_into_tournament_clears(self):
        _seed()
        out = apply_cs_retention({"phase": "CheckedIntoTournament"},
                                 now=1002.0)
        self.assertNotIn("champ_select", out)
        # Cleared, not just skipped: a later hold phase has nothing to splice.
        out2 = apply_cs_retention({"phase": "GameStart"}, now=1003.0)
        self.assertNotIn("champ_select", out2)

    def test_failed_to_launch_clears(self):
        _seed()
        out = apply_cs_retention({"phase": "FailedToLaunch"}, now=1002.0)
        self.assertNotIn("champ_select", out)
        out2 = apply_cs_retention({"phase": "InProgress"}, now=1003.0)
        self.assertNotIn("champ_select", out2)

    def test_hold_phases_still_retain(self):
        for phase in sorted(_HOLD):
            with self.subTest(phase=phase):
                reset_cs_retention()
                _seed()
                out = apply_cs_retention({"phase": phase}, now=1002.0)
                self.assertTrue(out["champ_select"]["_retained"])
                self.assertEqual(out["champ_select"]["queue_id"], 2400)

    def test_clash_lobby_preflips_to_its_own_queue_not_the_kept_one(self):
        # An ARAM Mayhem champ-select (2400) is kept, then the client sits in
        # a Clash check-in lobby on an SR queue (700). The pre-flip must read
        # the lobby, not the kept ARAM champ-select.
        _seed(queue_id=2400)
        snap = apply_cs_retention(
            {"phase": "CheckedIntoTournament",
             "lobby": {"queue_id": 700, "is_custom": False}},
            now=1002.0)
        self.assertNotEqual(_preflip_mode_from_lcu(snap), "aram")


if __name__ == "__main__":
    unittest.main()
