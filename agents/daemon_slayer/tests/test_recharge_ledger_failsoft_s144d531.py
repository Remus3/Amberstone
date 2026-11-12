"""S144-D-531..534 - recharge_ledger.compute_recharge_ledger input hardening.

compute_recharge_ledger documents a fail-soft contract: it "Returns a
'none' ledger ... if no charge data is found or on any error". Measured
before the fix (stub snapshots below, plus the live Vi E record):

* S144-D-531: a window that does not parse as a number ("abc", None, an
  int too large for a float) raised OUT of the function. The outer
  ``except`` called ``_none_ledger(champion, slot, window_s)``, which ran
  ``float(window_s)`` again on the same bad value.
* S144-D-532: a NaN or +inf window, on a real charge slot, returned
  source "none" (the slot read as not charge-bearing) and echoed the
  non-finite window, because ``int(window_s // recharge_s)`` raised
  ValueError into the fail-soft path. -inf already clamped to 0.0 through
  the ``< 0`` branch.
* S144-D-533: a bool rank (True) indexed the arrays as rank 1. A bool is
  not a rank; it now takes the documented error path (the "none" ledger),
  like a float or string rank already did.
* S144-D-534: a CDragon max entry that is not a finite positive number
  leaked into the ledger: 0 or -1 gave a charge slot with zero or
  negative charges at start, NaN or inf gave a non-finite
  total_casts_available. A finite max <= 0 now returns the "none" ledger
  (mana_sim._ammo_slot_state parity: max <= 0 means no charge model at
  that rank, and a positive max that rounds to 0.00 counts as <= 0); a
  NaN / inf / bool max reads as malformed, which the module already maps
  to 1.0. A bool recharge entry (CDragon or wiki) is unusable, like the
  0 / negative entries already were.

Decision (recorded): every window that is not a finite number >= 0 reads
as 0.0, the same "no window" read a negative window already got, and the
slot keeps its real source. +inf reads as 0.0 too: a ledger cannot count
an unbounded number of recharges.
"""
from __future__ import annotations

import math
import unittest

from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.recharge_ledger import (
    RechargeLedger,
    compute_recharge_ledger,
)


class _AmmoSnap:
    """Snapshot stand-in carrying one CDragon ammo record for every slot."""

    def __init__(self, ammo, wiki=None):
        self._ammo = ammo
        self._wiki = wiki

    def spell_ammo(self, champion, slot):
        return self._ammo

    def ability_recharge(self, champion, ability_name):
        return self._wiki


_TWO_CHARGE = {"max": [2, 2, 2], "recharge": [10.0, 10.0, 10.0]}


def _finite_fields(ledger: RechargeLedger) -> list:
    return [
        name for name in (
            "recharge_s", "max_charges", "charges_at_start", "window_s",
            "total_casts_available",
        )
        if not math.isfinite(getattr(ledger, name))
    ]


class BadWindowNeverRaisesTests(unittest.TestCase):
    """S144-D-531: a non-numeric window returns a ledger, never raises."""

    def test_bad_windows(self):
        snap = _AmmoSnap(_TWO_CHARGE)
        for bad in ("abc", None, 10 ** 400, [], {}, object()):
            with self.subTest(window=repr(bad)[:40]):
                led = compute_recharge_ledger(snap, "X", "Q", bad)
                self.assertIsInstance(led, RechargeLedger)
                self.assertEqual(led.window_s, 0.0)
                self.assertEqual(led.source, "cdragon")
                self.assertEqual(led.recharges_in_window, 0)
                self.assertEqual(led.total_casts_available, 2.0)

    def test_bad_window_with_no_charge_data(self):
        snap = _AmmoSnap(None)
        for bad in ("abc", None, 10 ** 400):
            with self.subTest(window=repr(bad)[:40]):
                led = compute_recharge_ledger(snap, "X", "Q", bad)
                self.assertEqual(led.source, "none")
                self.assertEqual(led.window_s, 0.0)

    def test_numeric_string_window_still_parses(self):
        led = compute_recharge_ledger(_AmmoSnap(_TWO_CHARGE), "X", "Q", "30")
        self.assertEqual(led.window_s, 30.0)
        self.assertEqual(led.recharges_in_window, 3)
        self.assertEqual(led.total_casts_available, 5.0)

    def test_snapshot_error_with_bad_window(self):
        class _Boom:
            def spell_ammo(self, champion, slot):
                raise RuntimeError("boom")

        led = compute_recharge_ledger(_Boom(), "X", "Q", "abc")
        self.assertEqual(led.source, "none")
        self.assertEqual(led.window_s, 0.0)


class NonFiniteWindowTests(unittest.TestCase):
    """S144-D-532: NaN / inf windows keep the slot's real source."""

    def test_non_finite_window_reads_as_zero(self):
        snap = _AmmoSnap(_TWO_CHARGE)
        for bad in (math.nan, math.inf, -math.inf, "nan", "inf"):
            with self.subTest(window=repr(bad)):
                led = compute_recharge_ledger(snap, "X", "Q", bad)
                self.assertEqual(led.source, "cdragon")
                self.assertEqual(led.window_s, 0.0)
                self.assertEqual(led.recharges_in_window, 0)
                self.assertEqual(led.total_casts_available, 2.0)
                self.assertEqual(_finite_fields(led), [])

    def test_live_vi_e_nan_window_keeps_source(self):
        snap = DataSnapshot.load()
        led = compute_recharge_ledger(snap, "Vi", "E", math.nan)
        self.assertEqual(led.source, "cdragon")
        self.assertEqual(led.window_s, 0.0)
        self.assertEqual(led.total_casts_available, led.max_charges)
        self.assertGreater(led.max_charges, 0.0)

    def test_bool_window_is_not_a_number(self):
        led = compute_recharge_ledger(_AmmoSnap(_TWO_CHARGE), "X", "Q", True)
        self.assertEqual(led.window_s, 0.0)
        self.assertEqual(led.recharges_in_window, 0)

    def test_finite_windows_unchanged(self):
        snap = _AmmoSnap(_TWO_CHARGE)
        for window, recharges in ((0, 0), (9.999, 0), (10, 1), (35.5, 3)):
            with self.subTest(window=window):
                led = compute_recharge_ledger(snap, "X", "Q", window)
                self.assertEqual(led.window_s, round(float(window), 3))
                self.assertEqual(led.recharges_in_window, recharges)
                self.assertEqual(led.total_casts_available, 2.0 + recharges)


class RankTypeTests(unittest.TestCase):
    """S144-D-533: a rank that is not None or an int takes the error path."""

    def test_bool_rank_is_not_rank_one(self):
        snap = _AmmoSnap({"max": [2, 3, 4], "recharge": [12.0, 11.0, 10.0]})
        for bad in (True, False):
            with self.subTest(rank=bad):
                led = compute_recharge_ledger(snap, "X", "Q", 30.0, rank=bad)
                self.assertEqual(led.source, "none")
                self.assertEqual(led.total_casts_available, 0.0)
                self.assertEqual(led.window_s, 30.0)

    def test_non_int_ranks_take_error_path(self):
        snap = _AmmoSnap({"max": [2, 3, 4], "recharge": [12.0, 11.0, 10.0]})
        for bad in (1.0, 1.5, "1", math.nan):
            with self.subTest(rank=repr(bad)):
                led = compute_recharge_ledger(snap, "X", "Q", 30.0, rank=bad)
                self.assertEqual(led.source, "none")

    def test_int_ranks_unchanged(self):
        snap = _AmmoSnap({"max": [2, 3, 4], "recharge": [12.0, 11.0, 10.0]})
        expect = {0: (12.0, 2.0), 1: (11.0, 3.0), 2: (10.0, 4.0),
                  9: (10.0, 4.0), -1: (10.0, 4.0), None: (10.0, 4.0)}
        for rank, (rec, mx) in expect.items():
            with self.subTest(rank=rank):
                led = compute_recharge_ledger(snap, "X", "Q", 30.0, rank=rank)
                self.assertEqual((led.recharge_s, led.max_charges), (rec, mx))


class MaxEntryTests(unittest.TestCase):
    """S144-D-534: a max entry that is not a finite positive number."""

    def test_non_positive_max_is_no_charge_model(self):
        for bad in (0, -1, 0.0, -2.5, 0.004):
            with self.subTest(max=bad):
                snap = _AmmoSnap({"max": [bad], "recharge": [10.0]})
                led = compute_recharge_ledger(snap, "X", "Q", 30.0)
                self.assertEqual(led.source, "none")
                self.assertEqual(led.total_casts_available, 0.0)
                self.assertEqual(led.window_s, 30.0)

    def test_non_finite_max_reads_as_malformed(self):
        for bad in (math.nan, math.inf, -math.inf, True):
            with self.subTest(max=repr(bad)):
                snap = _AmmoSnap({"max": [bad], "recharge": [10.0]})
                led = compute_recharge_ledger(snap, "X", "Q", 30.0)
                self.assertEqual(led.source, "cdragon")
                self.assertEqual(led.max_charges, 1.0)
                self.assertEqual(led.total_casts_available, 4.0)
                self.assertEqual(_finite_fields(led), [])

    def test_malformed_and_absent_max_unchanged(self):
        for ammo in ({"max": ["x"], "recharge": [10.0]},
                     {"max": [None], "recharge": [10.0]},
                     {"max": [], "recharge": [10.0]},
                     {"recharge": [10.0]}):
            with self.subTest(ammo=ammo):
                led = compute_recharge_ledger(_AmmoSnap(ammo), "X", "Q", 30.0)
                self.assertEqual(led.source, "cdragon")
                self.assertEqual(led.max_charges, 1.0)
                self.assertEqual(led.total_casts_available, 4.0)

    def test_bool_recharge_entry_is_unusable(self):
        for ammo, wiki in (({"max": [2], "recharge": [True]}, None),
                           (None, [True])):
            with self.subTest(ammo=ammo, wiki=wiki):
                led = compute_recharge_ledger(
                    _AmmoSnap(ammo, wiki), "X", "Q", 30.0, ability_name="A",
                )
                self.assertEqual(led.source, "none")

    def test_live_ammo_records_all_finite(self):
        snap = DataSnapshot.load()
        seen = 0
        for champ, rec in snap.cdragon_spell_stats.items():
            for slot in (rec.get("spells") or {}):
                if snap.spell_ammo(champ, slot) is None:
                    continue
                for rank in (None, 0, 1, 2, 3, 4, 5, 6):
                    led = compute_recharge_ledger(snap, champ, slot, 30.0,
                                                  rank=rank)
                    seen += 1
                    with self.subTest(champ=champ, slot=slot, rank=rank):
                        self.assertEqual(_finite_fields(led), [])
                        self.assertGreaterEqual(led.max_charges, 0.0)
                        if led.source != "none":
                            self.assertGreater(led.max_charges, 0.0)
        self.assertGreater(seen, 0)


if __name__ == "__main__":
    unittest.main()
