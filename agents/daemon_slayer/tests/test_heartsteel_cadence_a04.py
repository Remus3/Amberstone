"""Heartsteel damage-half cadence correction (A-04 / RM-99b).

Heartsteel's Colossal Consumption damage half used to carry
``every_n_seconds=3.5`` on BOTH ids (SR 3084 + Arena mirror 223084). That constant
is neither of the two intervals the item's OWN feed data states: the 1-second stack
charge (3 stacks, so a 3-second charge window) or the 30-second PER-TARGET cooldown
that actually gates the empowered attack. ``dps._periodic_proc_dps`` computes
``procs = duration / every_n_seconds``, so a single-target rotation was credited
30 / 3.5 = 8.5714x the real proc count.

SHAPE AS SHIPPED: both ids carry ``every_n_seconds=30.0`` in ``ITEM_EFFECTS``. SR
3084 since 2026-07-24 (operator decision), Arena 223084 since S144-R-178, when the
CommunityDragon item file was found to state 30 seconds on the Arena item itself.
The default-off seam that held the Arena half is retired.

What this file pins:
  * The SR value is 30.0 AND 30.0 is the FEED number - parsed out of the vendored
    Meraki passive text rather than typed here, so a patch that retunes the cooldown
    fails loudly instead of leaving a stale literal in a test. Because the SR
    correction is now the default, this pin is what stops the module from becoming a
    tautology that merely re-asserts whatever the table happens to say.
  * 3.5 is NOT the shipped SR value, so a revert of the table is loud.
  * The AGREEMENT between the item's two halves: R137's
    ``_item_health_stack._ASSUMED_PROCS_BY_LEVEL`` is derived from the per-target
    cooldown and its docstring says so.
  * The measured magnitude, as a COMPUTED ratio at realistic shipped build depth
    (build_orders_*.json prefixes), never at ``item_ids=[]`` - the empty-build probe
    artifact has manufactured false headlines here three times - and never as a
    hardcoded DPS number.
"""
from __future__ import annotations

import dataclasses
import json
import re
import unittest
from pathlib import Path

from agents.daemon_slayer import _item_health_stack
from agents.daemon_slayer._effects_data import ITEM_EFFECTS
from agents.daemon_slayer._effects_types import CallContext
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps

_HEARTSTEEL = "3084"
_HEARTSTEEL_ARENA = "223084"

# The pre-correction constant that neither row may drift back to.
_LEGACY_CADENCE = 3.5

_CTX = CallContext(
    base_ad=100.0, bonus_ad=80.0, level=16, caster_max_hp=3500.0, caster_bonus_hp=1500.0,
)

_DATA_ROOT = Path(__file__).resolve().parents[3] / "data" / "daemon_slayer"

_SNAP: DataSnapshot | None = None


def _snap() -> DataSnapshot:
    global _SNAP
    if _SNAP is None:
        _SNAP = DataSnapshot.load()
    return _SNAP


def _patch_dir() -> Path:
    patch = (_DATA_ROOT / "current.txt").read_text(encoding="utf-8").strip()
    return _DATA_ROOT / patch


def _meraki_items() -> dict:
    body = json.loads((_patch_dir() / "items_meraki.json").read_text(encoding="utf-8"))
    return body["items"]


def _ddragon_items() -> dict:
    body = json.loads((_patch_dir() / "items.json").read_text(encoding="utf-8"))
    return body["data"]


def _feed_per_target_cooldown_s() -> float:
    """Parse the per-target cooldown out of Meraki's OWN 3084 passive text.

    The passive body reads "... (30 second cooldown per target)". Parsing it keeps
    this file's expected value sourced rather than typed, which is the whole reason
    the module still proves something now that the correction is the default.
    """
    passives = _meraki_items()[_HEARTSTEEL]["passives"]
    for p in passives:
        m = re.search(
            r"\((\d+(?:\.\d+)?)\s*second cooldown per target\)",
            str(p.get("effects") or ""),
            re.I,
        )
        if m:
            return float(m.group(1))
    raise AssertionError("Meraki 3084 passive text no longer states a per-target cooldown")


def _cadence_of(effects: dict, item_id: str) -> float:
    procs = effects[item_id].periodics
    assert len(procs) == 1, f"{item_id} no longer has exactly one proc"
    return float(procs[0].every_n_seconds)


def _retimed(item_id: str, seconds: float):
    """The live entry with its seconds-based procs re-timed - formula untouched."""
    entry = ITEM_EFFECTS[item_id]
    return dataclasses.replace(
        entry,
        periodics=tuple(
            dataclasses.replace(p, every_n_seconds=seconds) for p in entry.periodics
        ),
    )


def _proc_stripped(item_id: str):
    return dataclasses.replace(ITEM_EFFECTS[item_id], periodics=())


def _shipped_build(filename: str, champion: str, depth: int = 5) -> list[str]:
    body = json.loads(
        (_patch_dir() / filename).read_text(encoding="utf-8")
    )["build_orders"]
    order = body[champion].get("balanced") or body[champion]["ad_heavy"]
    return list(order[:depth])


def _dps_with_entry(item_id: str, entry, champion: str, items: list[str], mode: str) -> float:
    """weighted_dps with ``item_id``'s effect entry swapped in, then restored.

    ``dps.py`` resolves item effects through the module-level ``ITEM_EFFECTS`` dict
    object, so the measurement swaps that one key in place.
    """
    saved = ITEM_EFFECTS[item_id]
    try:
        ITEM_EFFECTS[item_id] = entry
        res = compute_dps(
            _snap(), champion, 16, item_ids=items, mode=mode,
            target_armor=100.0, target_mr=60.0, target_max_hp=2400.0,
        )
        return float(res.weighted_dps)
    finally:
        ITEM_EFFECTS[item_id] = saved


# ---------------- SR ships the correction, unconditionally ----------------


class ShippedSrCadenceIsTheCorrectedOneTests(unittest.TestCase):
    """Anti-tautology pins for the DEFAULT-ON half.

    The SR correction is now the default, so a test that just reads the table back
    would prove nothing. Every assertion here is anchored to the number parsed out
    of the Meraki feed, or to the explicit statement that the legacy 3.5 is gone.
    """

    def test_sr_table_ships_the_feed_sourced_per_target_cooldown(self) -> None:
        self.assertAlmostEqual(
            _cadence_of(ITEM_EFFECTS, _HEARTSTEEL),
            _feed_per_target_cooldown_s(),
            places=9,
        )

    def test_sr_table_does_not_ship_the_legacy_cadence(self) -> None:
        # A revert of the table entry lands here first.
        self.assertNotAlmostEqual(
            _cadence_of(ITEM_EFFECTS, _HEARTSTEEL), _LEGACY_CADENCE, places=6
        )

    def test_sr_note_advertises_the_feed_cooldown_not_the_legacy_one(self) -> None:
        note = ITEM_EFFECTS[_HEARTSTEEL].note or ""
        self.assertIn(f"{int(_feed_per_target_cooldown_s()):d}s", note)
        self.assertNotIn(str(_LEGACY_CADENCE), note)

    def test_sr_entry_still_carries_exactly_one_seconds_based_proc(self) -> None:
        procs = ITEM_EFFECTS[_HEARTSTEEL].periodics
        self.assertEqual(len(procs), 1)
        self.assertGreater(procs[0].every_n_seconds, 0.0)
        self.assertEqual(procs[0].every_n_attacks, 0)


# ---------------- the two halves ----------------


class BothHalvesAgreeOnPerTargetCooldownTests(unittest.TestCase):
    """R137's EHP half derives its proc curve from the per-target cooldown for BOTH
    ids; the damage half must read the same number."""

    def test_ehp_half_documents_the_same_per_target_cooldown(self) -> None:
        cd = _feed_per_target_cooldown_s()
        doc = _item_health_stack.__doc__ or ""
        self.assertRegex(
            doc,
            rf"{int(cd):d}[ -]second cooldown PER TARGET",
            msg="the R137 EHP half no longer cites the per-target cooldown this "
                "correction is anchored to",
        )

    def test_both_rows_fire_once_per_the_cooldown(self) -> None:
        cd = _feed_per_target_cooldown_s()
        for iid in (_HEARTSTEEL, _HEARTSTEEL_ARENA):
            self.assertAlmostEqual(_cadence_of(ITEM_EFFECTS, iid), cd, places=9, msg=iid)


# ---------------- Arena row, its own numbers (S144-R-178) ----------------


class ArenaRowTests(unittest.TestCase):
    def test_arena_damage_is_125_plus_12_percent_bonus_health(self) -> None:
        (proc,) = ITEM_EFFECTS[_HEARTSTEEL_ARENA].periodics
        self.assertAlmostEqual(proc.bonus_damage(_CTX), 125.0 + 0.12 * 1500.0, places=6)

    def test_arena_health_grant_is_12_percent(self) -> None:
        self.assertEqual(_item_health_stack._ITEM_HEALTH_STACK_PCT[_HEARTSTEEL_ARENA], 0.12)


# ---------------- measured magnitude at REAL build depth ----------------


_SR_CHAMPION = "Aatrox"


class MeasuredMagnitudeAtRealBuildDepthTests(unittest.TestCase):
    """The SHIPPED SR proc term must be the 30-second term, not the 3.5-second one.

    Re-anchored for the default flip: the flag no longer moves SR, so the
    measurement compares the SHIPPED entry against a hypothetical legacy-timed
    entry instead of against a flag state. Measured on a prefix of the SHIPPED SR
    build order (build_orders_sr.json), never at ``item_ids=[]`` - the empty-build
    probe artifact has manufactured false headlines three times. Asserted as a RATIO
    of computed quantities so no DPS literal can go stale.
    """

    def _build(self) -> list[str]:
        """A realistic-depth bruiser build that is GUARANTEED to hold Heartsteel.

        A-04 follow-up (2026-07-24): this used to read the shipped SR build order
        for ``_SR_CHAMPION`` and assert Heartsteel was in it. That assertion was
        self-defeating - the whole point of the cadence correction is that
        Heartsteel largely STOPS being bought (SR occurrences fell 135 -> 6 in the
        post-fix regen, and Aatrox now takes Randuin's 3143 in that slot), so the
        table this test read no longer contains the item it measures. The guard
        fired correctly; the anchor was wrong.

        Anchor instead on the shipped build with Heartsteel SUBSTITUTED into it.
        Depth, champion and the surrounding item stats stay real - which is the
        property that matters, since ``item_ids=[]`` under-ranks amp items and has
        manufactured false headlines three times - while the presence of the item
        under measurement no longer depends on the engine still recommending it.
        """
        items = list(_shipped_build("build_orders_sr.json", _SR_CHAMPION))
        self.assertGreaterEqual(
            len(items), 3, msg=f"shipped {_SR_CHAMPION} SR build is too short to measure"
        )
        if _HEARTSTEEL not in items:
            # Substitute rather than append: keep the slot count (and so the
            # rotation depth) identical to the shipped build.
            items[-1] = _HEARTSTEEL
        self.assertIn(_HEARTSTEEL, items)
        return items

    def _dps(self, entry, items: list[str]) -> float:
        return _dps_with_entry(_HEARTSTEEL, entry, _SR_CHAMPION, items, "SR")

    def _terms(self) -> tuple[float, float]:
        """(shipped proc term, legacy-timed proc term) isolated from item stats."""
        items = self._build()
        dps_none = self._dps(_proc_stripped(_HEARTSTEEL), items)
        dps_shipped = self._dps(ITEM_EFFECTS[_HEARTSTEEL], items)
        dps_legacy = self._dps(_retimed(_HEARTSTEEL, _LEGACY_CADENCE), items)
        return dps_shipped - dps_none, dps_legacy - dps_none

    def test_shipped_dps_equals_the_feed_cadence_dps(self) -> None:
        # Computed, not hardcoded: re-timing the entry to the FEED number must be a
        # no-op on credited DPS, which is what "the correction shipped" means.
        items = self._build()
        shipped = self._dps(ITEM_EFFECTS[_HEARTSTEEL], items)
        feed_timed = self._dps(
            _retimed(_HEARTSTEEL, _feed_per_target_cooldown_s()), items
        )
        self.assertAlmostEqual(shipped, feed_timed, places=9)

    def test_shipped_proc_term_is_the_legacy_term_over_the_cadence_ratio(self) -> None:
        term_shipped, term_legacy = self._terms()
        self.assertGreater(term_shipped, 0.0)
        expected = _feed_per_target_cooldown_s() / _LEGACY_CADENCE
        self.assertAlmostEqual(term_legacy / term_shipped, expected, places=3)

    def test_shipped_proc_term_is_strictly_smaller_than_the_legacy_one(self) -> None:
        term_shipped, term_legacy = self._terms()
        self.assertLess(term_shipped, term_legacy)
