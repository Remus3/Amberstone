"""S144-D-550..556: the DS combo, hps, ability_hps, ability_dps, burst, dps,
ehp, rank and beam entry points read a non-string ``mode`` as "SR".

Sibling of S144-D-546..549 (the twelve axis scorers). These modules either
copied the caller's mode verbatim onto the result (combo) or folded it
through ``canonical_mode``, which passes every non-string through untouched
(every other entry point here). Measured at HEAD before the fix:

  * a NaN mode left ``mode=nan`` on the result, so strict JSON
    (``allow_nan=False``) raised ValueError;
  * a bytes / set mode made ``to_dict()`` / ``asdict`` + json.dumps raise
    TypeError;
  * a set / list mode RAISED TypeError (unhashable dict key) inside
    compute_ability_hps / compute_ability_dps / compute_burst_damage /
    compute_dps / compute_dps_curve, and every non-string mode but bytes
    RAISED AttributeError (``.upper``) inside rank_items_by_hps,
    rank_items_by_burst, rank_items_by_ehp and rank_items;
  * a non-string mode also SCORED WRONG: no measured cast rate exists for
    it, so ability casts fell to the global fallback cadence and the
    results carried a "mode=None - modifier table not plugged in" note.

The served routes already refuse a non-string ``mode`` with a 400
(``server._opt_str``, RM-1157); the leak was on the direct-call seam
(fight_report, focus_board, hybrid, onhit_dps, core/damage_mix,
core/laning_scenario_precompute, dashboard/routes_spike_curve). A
non-string mode - None included - now reads as the default "SR". Every
string mode, the blank string included, is unchanged.

  * S144-D-550: combo.compute_combo.
  * S144-D-551: hps.compute_hps and hps.rank_items_by_hps.
  * S144-D-552: ability_hps.compute_ability_hps and
    ability_dps.compute_ability_dps.
  * S144-D-553: strict JSON over every result, and string modes pinned.
  * S144-D-554: burst.compute_burst_damage and burst.rank_items_by_burst.
  * S144-D-555: dps.compute_dps, dps.compute_dps_curve and rank.rank_items.
  * S144-D-556: ehp.compute_ehp, ehp.rank_items_by_ehp and
    beam.beam_search_build.
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from agents.daemon_slayer import (
    ability_dps,
    ability_hps,
    beam,
    burst,
    combo,
    dps,
    ehp,
    hps,
    rank,
)
from agents.daemon_slayer.data_loader import DataSnapshot

JUNK_MODES = (
    float("nan"), float("inf"), float("-inf"), b"SR", {"SR"}, ["SR"],
    {"SR": 1}, ("SR",), 5, 5.5, True, bytearray(b"ARAM"), None,
)
JUNK_IDS = (
    "nan", "inf", "-inf", "bytes", "set", "list", "dict", "tuple", "int",
    "float", "bool", "bytearray", "none",
)
CHAMPIONS = ("Annie", "Soraka", "Jinx", "Lulu")
COMBO_CHAMPIONS = CHAMPIONS + ("NotAChampion", "")
SEQUENCES = (("Q", "W", "AA", "E", "R"), None)


@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


class _Curve:
    """compute_dps_curve returns a list of points that carry no mode."""

    def __init__(self, points):
        self.mode = "SR"
        self.points = [p.to_dict() for p in points]

    def to_dict(self) -> dict:
        return {"mode": self.mode, "points": self.points}


def _payload(result) -> dict:
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return dataclasses.asdict(result)


def _scorers(snap):
    """name -> list of (label, fn(mode)) covering every entry point."""
    out = {
        "combo": [
            (f"{c}/{s}", (lambda m, c=c, s=s: combo.compute_combo(
                c, 11, sequence=s, mode=m, snapshot=snap)))
            for c in COMBO_CHAMPIONS for s in SEQUENCES
        ],
        "hps": [
            (c, (lambda m, c=c: hps.compute_hps(snap, c, 11, mode=m)))
            for c in CHAMPIONS
        ],
        "hps_rank": [
            (c, (lambda m, c=c: hps.rank_items_by_hps(snap, c, 11, mode=m)))
            for c in ("Soraka", "Lulu")
        ],
        "ability_hps": [
            (c, (lambda m, c=c: ability_hps.compute_ability_hps(
                snap, c, 11, mode=m)))
            for c in CHAMPIONS
        ],
        "ability_dps": [
            (c, (lambda m, c=c: ability_dps.compute_ability_dps(
                snap, c, 11, mode=m)))
            for c in CHAMPIONS
        ],
        "burst": [
            (c, (lambda m, c=c: burst.compute_burst_damage(
                snap, c, 11, mode=m)))
            for c in ("Annie", "Zed")
        ],
        "burst_rank": [
            ("Annie", lambda m: burst.rank_items_by_burst(
                snap, "Annie", 11, mode=m)),
        ],
        "dps": [
            (c, (lambda m, c=c: dps.compute_dps(snap, c, 11, mode=m)))
            for c in ("Jinx", "Annie")
        ],
        "dps_curve": [
            ("Jinx", lambda m: _Curve(dps.compute_dps_curve(
                snap, "Jinx", mode=m))),
        ],
        "rank": [
            ("Jinx", lambda m: rank.rank_items(snap, "Jinx", 11, mode=m)),
        ],
        "ehp": [
            (c, (lambda m, c=c: ehp.compute_ehp(snap, c, 11, mode=m)))
            for c in ("Malphite", "Soraka")
        ],
        "ehp_rank": [
            ("Malphite", lambda m: ehp.rank_items_by_ehp(
                snap, "Malphite", 11, mode=m)),
        ],
        "beam": [
            ("Jinx", lambda m: beam.beam_search_build(
                snap, "Jinx", 11, mode=m)),
        ],
    }
    return out


def _check_reads_sr(snap, name, mode):
    for label, fn in _scorers(snap)[name]:
        got = fn(mode)
        ref = fn("SR")
        assert got.mode == "SR", (name, label, mode, got.mode)
        assert _payload(got) == _payload(ref), (name, label, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d550_combo_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "combo", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("hps", "hps_rank"))
def test_s144d551_hps_non_string_mode_reads_sr(snap, name, mode):
    _check_reads_sr(snap, name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("ability_hps", "ability_dps"))
def test_s144d552_ability_non_string_mode_reads_sr(snap, name, mode):
    _check_reads_sr(snap, name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("burst", "burst_rank"))
def test_s144d554_burst_non_string_mode_reads_sr(snap, name, mode):
    _check_reads_sr(snap, name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("dps", "dps_curve", "rank"))
def test_s144d555_dps_non_string_mode_reads_sr(snap, name, mode):
    _check_reads_sr(snap, name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("ehp", "ehp_rank", "beam"))
def test_s144d556_ehp_beam_non_string_mode_reads_sr(snap, name, mode):
    _check_reads_sr(snap, name, mode)


ALL_NAMES = (
    "combo", "hps", "hps_rank", "ability_hps", "ability_dps", "burst",
    "burst_rank", "dps", "dps_curve", "rank", "ehp", "ehp_rank", "beam",
)
# compute_dps_curve's points carry no mode, so a string-mode pin has
# nothing to read there; its fold is pinned by the reads-SR test above.
MODE_NAMES = tuple(n for n in ALL_NAMES if n != "dps_curve")


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ALL_NAMES)
def test_s144d553_result_is_strict_json(snap, name, mode):
    for label, fn in _scorers(snap)[name]:
        payload = _payload(fn(mode))
        json.dumps(payload, allow_nan=False)
        assert isinstance(payload["mode"], str), (name, label, mode)


# combo copies the caller's string verbatim (the burst walker folds it
# below); the other four fold it with canonical_mode (RM-325).
STRING_MODES = {
    "SR": ("SR", "SR"),
    "ARAM": ("ARAM", "ARAM"),
    "aram": ("aram", "ARAM"),
    "Arena": ("Arena", "ARENA"),
    "blank": ("", ""),
}


@pytest.mark.parametrize("key", sorted(STRING_MODES))
@pytest.mark.parametrize("name", MODE_NAMES)
def test_s144d553_string_mode_unchanged(snap, name, key):
    combo_mode, folded = STRING_MODES[key]
    raw = combo_mode
    want = combo_mode if name == "combo" else folded
    for label, fn in _scorers(snap)[name]:
        assert fn(raw).mode == want, (name, label, raw)


def test_s144d553_none_mode_takes_measured_sr_cadence(snap):
    # Guards the scoring half: before the fix a None mode took the global
    # fallback cast cadence, so Annie's ability DPS moved. Reading it as SR
    # must give the measured-rate answer, not a lookalike.
    got = ability_dps.compute_ability_dps(snap, "Annie", 11, mode=None)
    ref = ability_dps.compute_ability_dps(snap, "Annie", 11, mode="SR")
    assert got.total_ability_dps == ref.total_ability_dps
    assert not any("modifier table not plugged in" in n for n in got.notes)
