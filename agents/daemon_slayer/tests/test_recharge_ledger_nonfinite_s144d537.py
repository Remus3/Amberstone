"""S144-D-537..540 - recharge_ledger never puts a non-finite number in a
ledger, and /v2/fight-report's recharge section stays strict JSON.

Measured before the fix (stub snapshots below):

* S144-D-537: a recharge entry of +inf (a float, the string "inf" or
  "Infinity", or a wiki recharge_ranks entry) gave a charge ledger with
  ``recharge_s=inf``. fight_report copies ``recharge_s`` into
  ``recharge_slots``, and the DS server's encoder runs json.dumps with the
  default allow_nan=True, so the reply carried a bare ``Infinity`` token
  (invalid JSON). NaN and -inf entries already read as "none", but only
  because ``int(window // nan)`` raised into the fail-soft path; a positive
  entry that rounds to 0.000 likewise only reached "none" through a
  ZeroDivisionError. Each is now an explicit "none" read.
* S144-D-538: a finite window so large that ``window // recharge``
  overflows a float (1e308 s at a 0.001 s recharge) raised OverflowError
  into the fail-soft path, so a real charge slot read as source "none".
* S144-D-539: a finite max near the float ceiling plus a large recharge
  count summed to ``total_casts_available=inf``.

Decision (recorded; the S144-D-532 rule): a window whose recharge count, or
whose total, a float cannot hold is an uncountable window, read exactly like
an inf window: window 0.0, zero recharges, the slot keeps its source, max
and recharge. A non-finite recharge entry has no recharge cadence, so it is
the "none" ledger, like the 0 / negative / NaN entries already were.

* S144-D-540: the served boundary. compute_fight_report over a snapshot whose
  ammo carries the shapes above serialises with allow_nan=False.
"""
from __future__ import annotations

import json
import logging
import math
import unittest

import pytest

from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.fight_report import compute_fight_report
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


_LEDGER_FLOATS = (
    "recharge_s", "max_charges", "charges_at_start", "window_s",
    "total_casts_available",
)


def _nonfinite(ledger: RechargeLedger) -> list:
    return [n for n in _LEDGER_FLOATS if not math.isfinite(getattr(ledger, n))]


def _json_strict(ledger: RechargeLedger) -> str:
    return json.dumps(ledger.__dict__, allow_nan=False)


class NonFiniteRechargeEntryTests(unittest.TestCase):
    """S144-D-537: a non-finite recharge entry is the "none" ledger."""

    def _assert_none(self, led: RechargeLedger) -> None:
        self.assertEqual(led.source, "none")
        self.assertEqual(led.recharge_s, 0.0)
        self.assertEqual(led.max_charges, 0.0)
        self.assertEqual(led.total_casts_available, 0.0)
        self.assertEqual(_nonfinite(led), [])
        _json_strict(led)

    def test_cdragon_nonfinite_entries(self):
        for bad in (math.inf, "inf", "Infinity", "+inf", -math.inf,
                    math.nan, "nan"):
            with self.subTest(entry=repr(bad)):
                snap = _AmmoSnap({"max": [2], "recharge": [bad]})
                self._assert_none(compute_recharge_ledger(snap, "X", "Q", 10.0))

    def test_wiki_nonfinite_entries(self):
        for bad in (math.inf, "inf", -math.inf, math.nan):
            with self.subTest(entry=repr(bad)):
                snap = _AmmoSnap(None, wiki=[bad])
                self._assert_none(compute_recharge_ledger(
                    snap, "X", "Q", 10.0, ability_name="A"))

    def test_entry_rounding_to_zero_is_none(self):
        snap = _AmmoSnap({"max": [2], "recharge": [0.0004]})
        self._assert_none(compute_recharge_ledger(snap, "X", "Q", 10.0))

    def test_inf_at_one_rank_does_not_spoil_another(self):
        snap = _AmmoSnap({"max": [2, 2], "recharge": [12.0, math.inf]})
        good = compute_recharge_ledger(snap, "X", "Q", 25.0, rank=0)
        self.assertEqual(good.source, "cdragon")
        self.assertEqual(good.recharge_s, 12.0)
        self.assertEqual(good.recharges_in_window, 2)
        self.assertEqual(good.total_casts_available, 4.0)
        self._assert_none(compute_recharge_ledger(snap, "X", "Q", 25.0, rank=1))


class UncountableWindowTests(unittest.TestCase):
    """S144-D-538 / S144-D-539: an overflowing count keeps the slot."""

    def test_window_whose_count_overflows_keeps_source(self):
        snap = _AmmoSnap({"max": [2], "recharge": [0.001]})
        led = compute_recharge_ledger(snap, "X", "Q", 1e308)
        self.assertEqual(led.source, "cdragon")
        self.assertEqual(led.recharge_s, 0.001)
        self.assertEqual(led.max_charges, 2.0)
        self.assertEqual(led.charges_at_start, 2.0)
        self.assertEqual(led.window_s, 0.0)
        self.assertEqual(led.recharges_in_window, 0)
        self.assertEqual(led.total_casts_available, 2.0)
        self.assertEqual(_nonfinite(led), [])
        _json_strict(led)

    def test_matches_the_inf_window_read(self):
        snap = _AmmoSnap({"max": [2], "recharge": [0.001]})
        self.assertEqual(
            compute_recharge_ledger(snap, "X", "Q", 1e308),
            compute_recharge_ledger(snap, "X", "Q", math.inf),
        )

    def test_total_that_overflows_keeps_source(self):
        snap = _AmmoSnap({"max": [1.7e308], "recharge": [1.0]})
        led = compute_recharge_ledger(snap, "X", "Q", 1e308)
        self.assertEqual(led.source, "cdragon")
        self.assertEqual(led.max_charges, 1.7e308)
        self.assertEqual(led.window_s, 0.0)
        self.assertEqual(led.recharges_in_window, 0)
        self.assertEqual(led.total_casts_available, 1.7e308)
        self.assertEqual(_nonfinite(led), [])
        _json_strict(led)

    def test_large_but_countable_window_unchanged(self):
        snap = _AmmoSnap({"max": [2], "recharge": [10.0]})
        led = compute_recharge_ledger(snap, "X", "Q", 1e300)
        self.assertEqual(led.source, "cdragon")
        self.assertEqual(led.window_s, 1e300)
        self.assertEqual(led.recharges_in_window, int(1e300 // 10.0))
        self.assertTrue(math.isfinite(led.total_casts_available))
        self.assertGreater(led.total_casts_available, 1e298)


class LiveSlotsUnchangedTests(unittest.TestCase):
    """Valid live input is unchanged: every live ammo slot stays finite."""

    @classmethod
    def setUpClass(cls):
        cls.snap = DataSnapshot.load()

    def test_live_ammo_slots(self):
        seen = 0
        for champ, rec in self.snap.cdragon_spell_stats.items():
            for slot, spell in (rec.get("spells") or {}).items():
                if not (spell or {}).get("ammo"):
                    continue
                for window in (0.0, 10.0, 30.5):
                    led = compute_recharge_ledger(self.snap, champ, slot, window)
                    with self.subTest(champ=champ, slot=slot, window=window):
                        self.assertEqual(_nonfinite(led), [])
                        _json_strict(led)
                        if led.source != "none":
                            self.assertEqual(led.window_s, window)
                            self.assertEqual(
                                led.recharges_in_window,
                                int(window // led.recharge_s))
                seen += 1
        self.assertGreater(seen, 10)


# ------------------------------------------------- S144-D-540 served boundary
@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


@pytest.fixture(autouse=True)
def _quiet_logs():
    logging.disable(logging.CRITICAL)
    yield
    logging.disable(logging.NOTSET)


@pytest.mark.parametrize(("ammo", "window", "kept"), [
    pytest.param({"max": [2], "recharge": [math.inf]}, 10.0, False,
                 id="inf_recharge"),
    pytest.param({"max": [2], "recharge": ["Infinity"]}, 10.0, False,
                 id="inf_string_recharge"),
    pytest.param({"max": [2], "recharge": [0.001]}, 1e308, True,
                 id="count_overflows"),
    pytest.param({"max": [1.7e308], "recharge": [1.0]}, 1e308, True,
                 id="total_overflows"),
])
def test_fight_report_recharge_section_is_strict_json(
        snap, monkeypatch, ammo, window, kept):
    monkeypatch.setattr(DataSnapshot, "spell_ammo",
                        lambda self, champ_id, slot: ammo)
    report = compute_fight_report("Corki", 16, snapshot=snap,
                                  recharge_window_s=window)
    json.dumps(report.to_dict()["recharge_slots"], allow_nan=False)
    assert bool(report.recharge_slots) is kept
    for row in report.recharge_slots:
        assert row["source"] == "cdragon"
        assert all(math.isfinite(row[k]) for k in
                   ("recharge_s", "max_charges", "total_casts_available"))
