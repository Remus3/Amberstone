"""Focus board (RM-841) - per-enemy TTK both ways, kill order, danger list.

Asserts COMPUTED quantities against the live snapshot rather than pinning
patch-fragile numbers: every TTK is recomputed in the test from the same
primitives the module composes (``matchup._defensive_stats``,
``dps.compute_dps``, ``ability_dps.compute_ability_dps``,
``ehp._aram_damage_taken``), and every cross-row claim is a direction (more
armour -> slower kill, one more ally -> faster kill), never a cross-item
magnitude.

Champions and item ids are resolved against the snapshot once
(``SnapshotFixtureTests``) so a drifted id fails loudly instead of turning
every other test vacuous.
"""

from __future__ import annotations

import json
import math
import unittest
from pathlib import Path

from agents.daemon_slayer import focus_board as _focus_board_module
from agents.daemon_slayer.ability_dps import compute_ability_dps
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps
from agents.daemon_slayer.ehp import _aram_damage_taken
from agents.daemon_slayer.focus_board import (
    FocusBoard,
    FocusRow,
    compute_focus_board,
)
from agents.daemon_slayer.matchup import _defensive_stats

_LEVEL = 11

# Real SR item ids (verified against the snapshot by SnapshotFixtureTests).
_JINX = ("Jinx", _LEVEL, ("6672", "3031", "3006"))          # Kraken / IE / Zerks
_LUX_ME = ("Lux", _LEVEL, ("6655", "3089", "3020"))          # Luden / Rabadon / Sorcs
_THORNMAIL = "3075"

_COMP = (
    ("Malphite", _LEVEL, ("3075", "3068", "3047")),  # Thornmail / Sunfire / Steelcaps
    ("Lux", _LEVEL, ("6655", "3089", "3020")),       # Luden / Rabadon / Sorcs
    ("Zed", _LEVEL, ("3142", "3814", "3158")),       # Youmuu / EoN / Lucidity
    ("Leona", _LEVEL, ("3143", "3111")),             # Randuin / Mercs
    ("Darius", _LEVEL, ("3071", "3047", "3742")),    # Cleaver / Steelcaps / DMP
)
_ALLY = ("Orianna", _LEVEL, ("6655", "3020"))


def _sustained(snap, fighter, target, mode="SR", apply_mode_modifiers=False):
    """Recompute AA + ability DPS of ``fighter`` into ``target``'s defences."""
    cid, lvl, items = fighter
    t_cid, t_lvl, t_items = target
    armor, mr, hp, bonus = _defensive_stats(
        snap, t_cid, t_lvl, list(t_items), mode,
        apply_mode_modifiers=apply_mode_modifiers,
    )
    kw = dict(
        mode=mode, target_armor=armor, target_mr=mr, target_max_hp=hp,
        target_bonus_hp=bonus, apply_mode_modifiers=apply_mode_modifiers,
    )
    aa = compute_dps(snap, cid, lvl, list(items), **kw).weighted_dps
    ab = compute_ability_dps(snap, cid, lvl, list(items), **kw).total_ability_dps
    return aa, ab, hp


class _Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.snap = DataSnapshot.load()

    def _board(self, me, enemies, **kw) -> FocusBoard:
        return compute_focus_board(self.snap, me, enemies, **kw)

    def _row(self, board: FocusBoard, champion_id: str) -> FocusRow:
        for r in board.rows:
            if r.champion_id == champion_id:
                return r
        raise self.failureException(f"no row for {champion_id}: {[r.champion_id for r in board.rows]}")


class SnapshotFixtureTests(_Base):
    def test_fixture_champions_and_items_resolve(self) -> None:
        fighters = (_JINX, _LUX_ME, _ALLY) + _COMP
        for cid, _lvl, items in fighters:
            with self.subTest(champion=cid):
                self.assertIn(cid, self.snap.champions)
                for iid in items:
                    self.assertIn(iid, self.snap.items, f"{cid} item {iid}")
        self.assertIn(_THORNMAIL, self.snap.items)


class TtkArithmeticTests(_Base):
    def test_my_ttk_is_effective_hp_over_sustained_dps(self) -> None:
        board = self._board(_JINX, _COMP[:1])
        row = self._row(board, "Malphite")
        aa, ab, hp = _sustained(self.snap, _JINX, _COMP[0])
        self.assertGreater(aa + ab, 0.0)
        # SR: no damage-taken multiplier, so effective HP is the resolved max HP.
        self.assertAlmostEqual(row.target_max_hp, hp, places=6)
        self.assertAlmostEqual(row.target_effective_hp, hp, places=6)
        self.assertAlmostEqual(row.my_dps, aa + ab, places=6)
        self.assertAlmostEqual(row.my_ttk_s, hp / (aa + ab), places=6)

    def test_their_ttk_on_me_is_my_effective_hp_over_their_dps(self) -> None:
        board = self._board(_JINX, _COMP[:1])
        row = self._row(board, "Malphite")
        aa, ab, my_hp = _sustained(self.snap, _COMP[0], _JINX)
        self.assertAlmostEqual(board.my_max_hp, my_hp, places=6)
        self.assertAlmostEqual(board.my_effective_hp, my_hp, places=6)
        self.assertAlmostEqual(row.their_dps_on_me, aa + ab, places=6)
        self.assertAlmostEqual(row.their_ttk_on_me_s, my_hp / (aa + ab), places=6)

    def test_focus_value_is_their_dps_over_team_ttk(self) -> None:
        board = self._board(_JINX, _COMP)
        for row in board.rows:
            with self.subTest(enemy=row.champion_id):
                self.assertAlmostEqual(
                    row.focus_value, row.their_dps_on_me / row.team_ttk_s, places=9,
                )


class AbilityDpsIncludedTests(_Base):
    def test_lux_my_dps_exceeds_auto_attack_dps(self) -> None:
        # compute_dps is auto-attack DPS only (dps.py docstring); a mage's
        # sustained damage must add ability DPS or mages rank wrong.
        board = self._board(_LUX_ME, _COMP[:1])
        row = self._row(board, "Malphite")
        aa, ab, _hp = _sustained(self.snap, _LUX_ME, _COMP[0])
        self.assertGreater(ab, 0.0)
        self.assertGreater(row.my_dps, aa)
        self.assertAlmostEqual(row.my_dps, aa + ab, places=6)


class ArmorRaisesTtkTests(_Base):
    def test_thornmail_raises_jinx_ttk_on_malphite(self) -> None:
        bare = self._board(_JINX, [("Malphite", _LEVEL, ())])
        armored = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL,))])
        t_bare = self._row(bare, "Malphite").my_ttk_s
        t_arm = self._row(armored, "Malphite").my_ttk_s
        self.assertTrue(math.isfinite(t_bare) and math.isfinite(t_arm))
        self.assertGreater(t_arm, t_bare)


class TeamTtkTests(_Base):
    def test_solo_team_ttk_equals_my_ttk(self) -> None:
        board = self._board(_JINX, _COMP)
        for row in board.rows:
            with self.subTest(enemy=row.champion_id):
                self.assertAlmostEqual(row.team_dps, row.my_dps, places=9)
                self.assertAlmostEqual(row.team_ttk_s, row.my_ttk_s, places=9)

    def test_adding_an_ally_lowers_team_ttk_below_my_ttk(self) -> None:
        board = self._board(_JINX, _COMP, allies=[_ALLY])
        self.assertEqual(board.allies, ("Orianna",))
        for row in board.rows:
            with self.subTest(enemy=row.champion_id):
                self.assertGreater(row.team_dps, row.my_dps)
                self.assertLess(row.team_ttk_s, row.my_ttk_s)
                aa, ab, _hp = _sustained(
                    self.snap, _ALLY, (row.champion_id, row.level, row.item_ids),
                )
                self.assertAlmostEqual(row.team_dps, row.my_dps + aa + ab, places=6)


class OrderingTests(_Base):
    def test_kill_order_sorted_by_focus_value_desc(self) -> None:
        board = self._board(_JINX, _COMP, allies=[_ALLY])
        self.assertEqual(len(board.rows), len(_COMP))
        by_id = {r.champion_id: r for r in board.rows}
        self.assertEqual(sorted(board.kill_order), sorted(by_id))
        values = [by_id[c].focus_value for c in board.kill_order]
        self.assertEqual(values, sorted(values, reverse=True))
        # Non-vacuous: the comp must actually spread on the axis.
        self.assertGreater(max(values), min(values))

    def test_danger_order_sorted_by_their_ttk_on_me_asc(self) -> None:
        board = self._board(_JINX, _COMP)
        by_id = {r.champion_id: r for r in board.rows}
        self.assertEqual(sorted(board.danger_order), sorted(by_id))
        ttks = [by_id[c].their_ttk_on_me_s for c in board.danger_order]
        self.assertEqual(ttks, sorted(ttks))
        self.assertGreater(max(ttks), min(ttks))


class ComboLethalTests(_Base):
    def test_combo_lethal_pct_in_unit_interval_for_every_row(self) -> None:
        cases = (
            (_JINX, _COMP),
            (_LUX_ME, _COMP),
            # A fed level-18 assassin into level-1 squishies saturates the cap.
            (("Zed", 18, ("3142", "3814", "6694", "3071")),
             [("Lux", 1, ()), ("Jinx", 1, ())]),
        )
        saw_cap = False
        for me, enemies in cases:
            board = self._board(me, enemies)
            self.assertEqual(len(board.rows), len(enemies))
            for row in board.rows:
                with self.subTest(me=me[0], enemy=row.champion_id):
                    self.assertGreaterEqual(row.combo_lethal_hp_pct, 0.0)
                    self.assertLessEqual(row.combo_lethal_hp_pct, 1.0)
                    expected = min(1.0, row.my_burst / row.target_effective_hp)
                    self.assertAlmostEqual(row.combo_lethal_hp_pct, expected, places=9)
                    if row.combo_lethal_hp_pct == 1.0:
                        saw_cap = True
        self.assertTrue(saw_cap, "no case reached the 1.0 cap - cap branch untested")


class RobustnessTests(_Base):
    def test_unknown_enemy_is_a_note_not_an_exception(self) -> None:
        board = self._board(_JINX, [("NotAChampion", _LEVEL, ()), _COMP[0]])
        self.assertEqual([r.champion_id for r in board.rows], ["Malphite"])
        self.assertTrue(any("NotAChampion" in n for n in board.notes), board.notes)
        self.assertNotIn("NotAChampion", board.kill_order)
        self.assertNotIn("NotAChampion", board.danger_order)

    def test_unknown_me_yields_empty_board_with_note(self) -> None:
        board = self._board(("NotAChampion", _LEVEL, ()), _COMP)
        self.assertEqual(board.rows, ())
        self.assertEqual(board.kill_order, ())
        self.assertEqual(board.danger_order, ())
        self.assertTrue(any("NotAChampion" in n for n in board.notes), board.notes)

    def test_unknown_ally_is_skipped_with_note(self) -> None:
        board = self._board(_JINX, _COMP[:1], allies=[("NotAChampion", _LEVEL, ())])
        self.assertEqual(board.allies, ())
        row = self._row(board, "Malphite")
        self.assertAlmostEqual(row.team_ttk_s, row.my_ttk_s, places=9)
        self.assertTrue(any("NotAChampion" in n for n in board.notes), board.notes)

    def test_unknown_item_is_dropped_with_note(self) -> None:
        clean = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL,))])
        noisy = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL, "999999"))])
        self.assertAlmostEqual(
            self._row(noisy, "Malphite").my_ttk_s,
            self._row(clean, "Malphite").my_ttk_s,
            places=9,
        )
        self.assertTrue(any("999999" in n for n in noisy.notes), noisy.notes)

    def test_malformed_fighter_is_a_note(self) -> None:
        board = self._board(_JINX, [("Malphite",), None, _COMP[1]])
        self.assertEqual([r.champion_id for r in board.rows], ["Lux"])
        malformed = [n for n in board.notes if "malformed" in n]
        self.assertEqual(len(malformed), 2, board.notes)

    def test_notes_state_full_hp_assumption(self) -> None:
        board = self._board(_JINX, _COMP[:1])
        self.assertTrue(any("full HP" in n for n in board.notes), board.notes)

    def test_to_dict_is_strict_json(self) -> None:
        board = self._board(_JINX, _COMP, allies=[_ALLY])
        doc = json.loads(json.dumps(board.to_dict(), allow_nan=False))
        self.assertEqual(len(doc["rows"]), len(_COMP))
        self.assertEqual(doc["kill_order"], list(board.kill_order))


class InputBoundaryTests(_Base):
    """The public boundary normalises hostile input instead of raising.

    Regression for the verifier's refutation of "never raises": an infinite
    level raised OverflowError out of ``int()``, and a non-iterable
    ``enemies`` / ``allies`` raised TypeError outside any guard.
    """

    def test_infinite_level_is_a_note_not_an_exception(self) -> None:
        board = self._board(_JINX, [("Zed", float("inf"), ()), _COMP[0]])
        self.assertEqual([r.champion_id for r in board.rows], ["Malphite"])
        self.assertTrue(
            any("Zed" in n and "not finite" in n for n in board.notes), board.notes,
        )
        me_inf = self._board(("Jinx", float("-inf"), ()), _COMP)
        self.assertEqual(me_inf.rows, ())
        self.assertTrue(any("not finite" in n for n in me_inf.notes), me_inf.notes)

    def test_nan_level_is_a_note_not_an_exception(self) -> None:
        board = self._board(_JINX, [("Zed", float("nan"), ()), _COMP[0]])
        self.assertEqual([r.champion_id for r in board.rows], ["Malphite"])
        self.assertTrue(
            any("Zed" in n and "not finite" in n for n in board.notes), board.notes,
        )

    def test_overflowing_and_non_numeric_levels_are_notes(self) -> None:
        # S144-D-611 (adjudicated): 10**400 is a finite level, so it clamps to
        # 18 with a note like 10**300 does; it was skipped. Non-numbers are
        # still skipped with a note.
        board = self._board(
            _JINX,
            [("Zed", 10 ** 400, ()), ("Lux", "eleven", ()), ("Leona", True, ()),
             _COMP[0]],
        )
        self.assertEqual(
            sorted(r.champion_id for r in board.rows), ["Malphite", "Zed"],
        )
        self.assertEqual(self._row(board, "Zed").level, 18)
        self.assertTrue(
            any("Zed" in n and "clamped to 18" in n for n in board.notes),
            board.notes,
        )
        for cid in ("Lux", "Leona"):
            with self.subTest(champion=cid):
                self.assertTrue(
                    any(cid in n and "level" in n and "skipped" in n
                        for n in board.notes),
                    board.notes,
                )

    def test_negative_level_is_clamped_with_note(self) -> None:
        neg = self._board(_JINX, [("Zed", -3, ())])
        one = self._board(_JINX, [("Zed", 1, ())])
        row = self._row(neg, "Zed")
        self.assertEqual(row.level, 1)
        self.assertAlmostEqual(row.my_ttk_s, self._row(one, "Zed").my_ttk_s, places=9)
        self.assertTrue(
            any("Zed" in n and "clamped to 1" in n for n in neg.notes), neg.notes,
        )
        high = self._row(self._board(_JINX, [("Zed", 99, ())]), "Zed")
        self.assertEqual(high.level, 18)

    def test_non_iterable_enemies_is_a_note_and_an_empty_board(self) -> None:
        board = self._board(_JINX, 5)
        self.assertEqual(board.rows, ())
        self.assertEqual(board.kill_order, ())
        self.assertEqual(board.danger_order, ())
        self.assertEqual(board.me, "Jinx")
        self.assertTrue(any("enemies" in n for n in board.notes), board.notes)

    def test_non_iterable_allies_is_a_note_and_no_allies(self) -> None:
        board = self._board(_JINX, _COMP[:1], allies=5)
        self.assertEqual(board.allies, ())
        row = self._row(board, "Malphite")
        self.assertAlmostEqual(row.team_ttk_s, row.my_ttk_s, places=9)
        self.assertTrue(any("allies" in n for n in board.notes), board.notes)

    def test_none_enemies_is_a_note_and_an_empty_board(self) -> None:
        board = self._board(_JINX, None)
        self.assertEqual(board.rows, ())
        self.assertEqual(board.kill_order, ())
        self.assertTrue(any("enemies" in n for n in board.notes), board.notes)

    def test_string_enemies_is_not_iterated_char_by_char(self) -> None:
        board = self._board(_JINX, "Zed")
        self.assertEqual(board.rows, ())
        self.assertTrue(any("enemies" in n for n in board.notes), board.notes)


class ModeReachesBothSidesTests(_Base):
    def test_aram_mode_moves_both_directions(self) -> None:
        # Jinx aramDamageDealt 0.9 / aramDamageTaken 1.05; Lux 0.9 / 1.1.
        jinx = self.snap.champions["Jinx"]["lolmath"]["aram_modifiers"]
        lux = self.snap.champions["Lux"]["lolmath"]["aram_modifiers"]
        self.assertNotEqual(float(jinx["aramDamageDealt"]), 1.0)
        self.assertNotEqual(float(lux["aramDamageTaken"]), 1.0)
        enemy = [_COMP[1]]
        sr = self._row(self._board(_JINX, enemy, mode="SR"), "Lux")
        aram_board = self._board(_JINX, enemy, mode="ARAM")
        aram = self._row(aram_board, "Lux")
        # My side: Jinx's dealt multiplier reaches my DPS.
        self.assertNotAlmostEqual(aram.my_dps, sr.my_dps, places=6)
        # Their side: Lux's dealt multiplier reaches their DPS on me.
        self.assertNotAlmostEqual(aram.their_dps_on_me, sr.their_dps_on_me, places=6)
        # Damage-taken lands on both effective HP pools.
        taken_lux = _aram_damage_taken(self.snap, "Lux", "ARAM")
        taken_jinx = _aram_damage_taken(self.snap, "Jinx", "ARAM")
        self.assertAlmostEqual(
            aram.target_effective_hp, aram.target_max_hp / taken_lux, places=6,
        )
        self.assertAlmostEqual(
            aram_board.my_effective_hp, aram_board.my_max_hp / taken_jinx, places=6,
        )
        aa, ab, _hp = _sustained(self.snap, _JINX, _COMP[1], mode="ARAM")
        self.assertAlmostEqual(
            aram.my_ttk_s, (aram.target_max_hp / taken_lux) / (aa + ab), places=6,
        )
        # Lowercase mode folds to the same board.
        lower = self._row(self._board(_JINX, enemy, mode="aram"), "Lux")
        self.assertAlmostEqual(lower.my_ttk_s, aram.my_ttk_s, places=9)

    def test_arena_flag_reaches_my_side(self) -> None:
        # Jinx carries a wiki ARENA addend axis (dam_lvl / hp_lvl); Malphite
        # carries none, so only MY side can move.
        self.assertTrue(self.snap.mode_modifier("Jinx", "ARENA"))
        self.assertFalse(self.snap.mode_modifier("Malphite", "ARENA"))
        enemy = [("Malphite", _LEVEL, ())]
        off_b = self._board(_JINX, enemy, mode="ARENA")
        on_b = self._board(_JINX, enemy, mode="ARENA", apply_mode_modifiers=True)
        off, on = self._row(off_b, "Malphite"), self._row(on_b, "Malphite")
        self.assertNotAlmostEqual(on.my_dps, off.my_dps, places=6)
        self.assertNotAlmostEqual(on_b.my_max_hp, off_b.my_max_hp, places=6)
        self.assertAlmostEqual(on.target_max_hp, off.target_max_hp, places=9)
        self.assertTrue(on_b.apply_mode_modifiers)
        self.assertFalse(off_b.apply_mode_modifiers)

    def test_arena_flag_reaches_enemy_side(self) -> None:
        enemy = [("Jinx", _LEVEL, ("6672", "3031"))]
        me = ("Malphite", _LEVEL, ("3075",))
        off = self._row(self._board(me, enemy, mode="ARENA"), "Jinx")
        on = self._row(
            self._board(me, enemy, mode="ARENA", apply_mode_modifiers=True), "Jinx",
        )
        # Jinx's hp_lvl addend reaches her HP pool; dam_lvl reaches her DPS on me.
        self.assertNotAlmostEqual(on.target_max_hp, off.target_max_hp, places=6)
        self.assertNotAlmostEqual(on.their_dps_on_me, off.their_dps_on_me, places=6)
        self.assertNotAlmostEqual(on.my_ttk_s, off.my_ttk_s, places=6)

    def test_flag_is_inert_without_an_axis(self) -> None:
        # Neither champion carries an ARENA axis: on == off, so the moves above
        # are the flag's doing, not noise.
        enemy = [("Leona", _LEVEL, ("3143",))]
        me = ("Malphite", _LEVEL, ("3075",))
        self.assertFalse(self.snap.mode_modifier("Leona", "ARENA"))
        off = self._row(self._board(me, enemy, mode="ARENA"), "Leona")
        on = self._row(
            self._board(me, enemy, mode="ARENA", apply_mode_modifiers=True), "Leona",
        )
        for attr in ("my_dps", "their_dps_on_me", "target_max_hp", "my_burst"):
            with self.subTest(attr=attr):
                self.assertAlmostEqual(getattr(on, attr), getattr(off, attr), places=9)

    def test_flag_reaches_wiki_damage_taken_in_urf(self) -> None:
        # Darius URF dmg_taken 0.85 (wiki sidecar, flag-gated like ehp.py).
        mm = self.snap.mode_modifier("Darius", "URF")
        self.assertIsInstance(mm, dict)
        self.assertIn("dmg_taken", mm)
        me = ("Darius", _LEVEL, ("3071",))
        enemy = [("Zed", _LEVEL, ("3142",))]
        off_b = self._board(me, enemy, mode="URF")
        on_b = self._board(me, enemy, mode="URF", apply_mode_modifiers=True)
        self.assertAlmostEqual(off_b.my_effective_hp, off_b.my_max_hp, places=9)
        self.assertAlmostEqual(
            on_b.my_effective_hp, on_b.my_max_hp / float(mm["dmg_taken"]), places=6,
        )
        self.assertNotAlmostEqual(
            self._row(on_b, "Zed").their_ttk_on_me_s,
            self._row(off_b, "Zed").their_ttk_on_me_s,
            places=6,
        )


class EchoedIdBoundTests(_Base):
    """RM-960: a note never carries a caller-typed id raw or unbounded.

    Ids reach the notes from the caller (an RM-843 route body, a live
    inventory), so a control character or a megabyte id must not ride into a
    reply verbatim - the RM-838 (d) rule for engine text, applied to echoes.
    """

    _NOTE_CAP = 240

    def test_unknown_item_id_control_characters_are_escaped(self) -> None:
        board = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL, "99\x00\n<x>"))])
        hit = [n for n in board.notes if "dropped unknown item" in n]
        self.assertEqual(len(hit), 1, board.notes)
        self.assertNotIn("\x00", hit[0])
        self.assertNotIn("\n", hit[0])
        self.assertIn("99\\x00\\n<x>", hit[0])

    def test_long_unknown_champion_id_is_truncated(self) -> None:
        board = self._board(_JINX, [("Z" * 10_000, _LEVEL, ()), _COMP[0]])
        self.assertEqual([r.champion_id for r in board.rows], ["Malphite"])
        hit = [n for n in board.notes if "unknown champion id" in n]
        self.assertEqual(len(hit), 1, board.notes)
        self.assertLessEqual(len(hit[0]), self._NOTE_CAP, hit[0][:300])
        self.assertIn("ZZZZ", hit[0])

    def test_long_unknown_item_id_is_truncated(self) -> None:
        board = self._board(_JINX, [("Malphite", _LEVEL, ("9" * 10_000,))])
        hit = [n for n in board.notes if "dropped unknown item" in n]
        self.assertEqual(len(hit), 1, board.notes)
        self.assertLessEqual(len(hit[0]), self._NOTE_CAP, hit[0][:300])

    def test_many_unknown_item_ids_are_counted_not_listed(self) -> None:
        junk = tuple(str(900000 + i) for i in range(1000))
        board = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL, *junk))])
        hit = [n for n in board.notes if "dropped unknown item" in n]
        self.assertEqual(len(hit), 1, board.notes)
        self.assertLessEqual(len(hit[0]), self._NOTE_CAP, hit[0][:300])
        self.assertIn("900000", hit[0])
        self.assertIn("+995 more", hit[0])
        clean = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL,))])
        self.assertAlmostEqual(
            self._row(board, "Malphite").my_ttk_s,
            self._row(clean, "Malphite").my_ttk_s,
            places=9,
        )

    def test_every_note_is_bounded_under_hostile_ids(self) -> None:
        board = self._board(
            ("Q" * 5000, _LEVEL, ()),
            [("R" * 5000, _LEVEL, ())],
            allies=[("S" * 5000, _LEVEL, ())],
        )
        self.assertEqual(board.rows, ())
        for note in board.notes:
            self.assertLessEqual(len(note), self._NOTE_CAP, note[:300])


class HugeNumberInputTests(_Base):
    """RM-961 (a)(b): a huge number neither raises nor rides into a note.

    (a) ``str()`` of an int past ``sys.get_int_max_str_digits()`` raises
    ValueError, which the item loop did not catch, so ``compute_focus_board``
    raised - against its "Never raises". (b) the clamp note printed the
    truncated level in full: ``1e300`` gave a 301-digit level in the note.
    """

    _NOTE_CAP = 240
    _HUGE = 10 ** 5000

    def test_huge_int_item_id_is_dropped_not_raised(self) -> None:
        board = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL, self._HUGE))])
        clean = self._board(_JINX, [("Malphite", _LEVEL, (_THORNMAIL,))])
        self.assertAlmostEqual(
            self._row(board, "Malphite").my_ttk_s,
            self._row(clean, "Malphite").my_ttk_s,
            places=9,
        )
        hit = [n for n in board.notes if "dropped unknown item" in n]
        self.assertEqual(len(hit), 1, board.notes)
        self.assertLessEqual(len(hit[0]), self._NOTE_CAP, hit[0][:300])

    def test_huge_int_scalar_item_ids_is_dropped_not_raised(self) -> None:
        board = self._board(_JINX, [("Malphite", _LEVEL, self._HUGE)])
        self.assertEqual(self._row(board, "Malphite").item_ids, ())
        self.assertTrue(
            any("dropped unknown item" in n for n in board.notes), board.notes,
        )

    def test_huge_int_item_id_for_me_still_builds_the_board(self) -> None:
        board = self._board(("Jinx", _LEVEL, ("6672", self._HUGE)), _COMP[:1])
        self.assertEqual(board.me, "Jinx")
        self.assertEqual([r.champion_id for r in board.rows], ["Malphite"])

    def test_huge_level_clamp_note_is_bounded(self) -> None:
        for level in (1e300, -1e300, 10 ** 300):
            with self.subTest(level=f"{level:.3g}"):
                board = self._board(_JINX, [("Zed", level, ())])
                row = self._row(board, "Zed")
                self.assertIn(row.level, (1, 18))
                hit = [n for n in board.notes if "Zed" in n and "clamped to" in n]
                self.assertEqual(len(hit), 1, [n[:300] for n in board.notes])
                for note in board.notes:
                    self.assertLessEqual(len(note), self._NOTE_CAP, note[:300])

    def test_small_out_of_range_level_note_text_is_unchanged(self) -> None:
        board = self._board(_JINX, [("Zed", 25, ()), ("Lux", -3, ())])
        self.assertIn("enemy 0 Zed: level 25 outside 1-18, clamped to 18", board.notes)
        self.assertIn("enemy 1 Lux: level -3 outside 1-18, clamped to 1", board.notes)


class DeferredNoteTests(unittest.TestCase):
    """RM-993: the module's DEFERRED note names only what is still owed.

    It listed the live adapter (with "per-enemy level is missing") and the
    shadow ``target_priority`` wiring as deferred after RM-844 / RM-854
    shipped both in ``core/focus_board_live.py`` and
    ``core/arena_coach_shadow.py``, and the adapter reads the level from
    ``allPlayers``. The route half is checked both ways so the note has to
    move when RM-843 registers a focus-board route.
    """

    _REPO = Path(__file__).resolve().parents[3]

    def _deferred(self) -> str:
        doc = _focus_board_module.__doc__ or ""
        self.assertIn("\nDEFERRED (", doc)
        note = doc.split("\nDEFERRED (", 1)[1].split("\nSHIPPED ", 1)[0]
        self.assertGreater(len(note.strip()), 20, note)
        return " ".join(note.split())

    def test_shipped_live_adapter_is_not_listed_as_deferred(self) -> None:
        self.assertTrue((self._REPO / "core" / "focus_board_live.py").is_file())
        note = self._deferred()
        self.assertNotIn("live adapter (", note)
        self.assertNotIn("level is missing", note)

    def test_shipped_shadow_wiring_is_not_listed_as_deferred(self) -> None:
        shadow = self._REPO / "core" / "arena_coach_shadow.py"
        self.assertIn("focus_board_live", shadow.read_text(encoding="utf-8"))
        self.assertNotIn("shadow ``target_priority`` wiring", self._deferred())

    def test_route_is_listed_iff_no_focus_board_route_is_registered(self) -> None:
        from agents.daemon_slayer import server

        routed = any("focus-board" in path for path in server._POST_ROUTES)
        self.assertEqual("``/focus-board`` route" in self._deferred(), not routed)


if __name__ == "__main__":
    unittest.main()
