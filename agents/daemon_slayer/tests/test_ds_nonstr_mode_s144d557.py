"""S144-D-557, S144-D-559..562: the remaining DS entry points read a
non-string ``mode`` as "SR".

Sibling of S144-D-546..549 (axis scorers) and S144-D-550..556 (combo, hps,
ability, burst, dps, ehp, rank, beam). Measured at HEAD before the fix:

  * hybrid.rank_items_by_hybrid, onhit_dps.rank_items_by_onhit and
    _rank_mage.rank_items_by_ability_dps RAISED AttributeError (``.upper``)
    on every non-string mode but bytes; a bytes mode left ``mode=b'SR'`` on
    the result, so json.dumps raised TypeError;
  * engine.build_champion (``mode = canonical_mode(mode)``, which passes a
    non-string through untouched) and fight_report.compute_fight_report
    echoed the raw mode onto the result: a NaN mode broke strict JSON
    (``allow_nan=False``), a set / bytes mode made json.dumps raise
    TypeError, and None / int differed from the SR result;
    mana_sim.compute_mana_bounded_combo did the same.

The served routes already refuse a non-string ``mode`` with a 400
(``server._opt_str``, RM-1157); the leak was on the direct-call seam. A
non-string mode - None included - now reads as the default "SR". Every
string mode is unchanged: the three rankers, fight_report and mana_sim echo
the caller's raw spelling (they never fold ``mode``, RM-329 S6), and
build_champion still folds it with canonical_mode (RM-325).

  * S144-D-557: hybrid.rank_items_by_hybrid.
  * S144-D-559: onhit_dps.rank_items_by_onhit.
  * S144-D-560: _rank_mage.rank_items_by_ability_dps.
  * S144-D-561: engine.build_champion.
  * S144-D-562: fight_report.compute_fight_report, strict JSON over every
    result, and string modes pinned.
  * S144-D-563: mana_sim.compute_mana_bounded_combo (found by this batch's
    sibling sweep: it echoed the raw mode the same way as fight_report).
"""

from __future__ import annotations

import dataclasses
import json

import pytest

from agents.daemon_slayer import (
    _rank_mage,
    engine,
    fight_report,
    hybrid,
    mana_sim,
    onhit_dps,
)
from agents.daemon_slayer.data_loader import DataSnapshot

JUNK_MODES = (
    float("nan"), float("inf"), b"SR", {"SR"}, ["SR"], {"SR": 1}, ("SR",),
    5, True, bytearray(b"ARAM"), None,
)
JUNK_IDS = (
    "nan", "inf", "bytes", "set", "list", "dict", "tuple", "int", "bool",
    "bytearray", "none",
)


@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


def _payload(result) -> dict:
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    return dataclasses.asdict(result)


def _scorers(snap):
    """Name -> list of (label, fn(mode)) covering every entry point."""
    return {
        "hybrid": [
            (c, (lambda m, c=c: hybrid.rank_items_by_hybrid(
                snap, c, 11, mode=m)))
            for c in ("Darius", "Garen")
        ],
        "onhit": [
            (c, (lambda m, c=c: onhit_dps.rank_items_by_onhit(
                snap, c, 11, mode=m)))
            for c in ("Kaisa", "Varus")
        ],
        "mage": [
            (c, (lambda m, c=c: _rank_mage.rank_items_by_ability_dps(
                snap, c, 11, mode=m)))
            for c in ("Annie", "Lux")
        ],
        "engine": [
            (f"{c}/{len(i)}", (lambda m, c=c, i=i: engine.build_champion(
                snap, c, 11, i, mode=m)))
            for c in ("Jinx", "Malphite")
            for i in ((), ("3031", "3006"))
        ],
        "fight": [
            (c, (lambda m, c=c: fight_report.compute_fight_report(
                c, 11, mode=m, snapshot=snap)))
            for c in ("Annie", "Jinx")
        ],
        "mana": [
            (c or "blank", (lambda m, c=c: mana_sim.compute_mana_bounded_combo(
                c, 11, mode=m, snapshot=snap)))
            for c in ("Annie", "Ryze", "")
        ],
    }


ALL_NAMES = ("hybrid", "onhit", "mage", "engine", "fight", "mana")


def _check_reads_sr(snap, name, mode):
    for label, fn in _scorers(snap)[name]:
        got = fn(mode)
        ref = fn("SR")
        assert got.mode == "SR", (name, label, mode, got.mode)
        assert _payload(got) == _payload(ref), (name, label, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d557_hybrid_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "hybrid", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d559_onhit_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "onhit", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d560_mage_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "mage", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d561_engine_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "engine", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d562_fight_report_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "fight", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d563_mana_sim_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "mana", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ALL_NAMES)
def test_s144d562_result_is_strict_json(snap, name, mode):
    for label, fn in _scorers(snap)[name]:
        payload = _payload(fn(mode))
        json.dumps(payload, allow_nan=False)
        assert isinstance(payload["mode"], str), (name, label, mode)


# The three rankers, fight_report and mana_sim echo the caller's raw spelling
# (the rankers never fold ``mode``, RM-329 S6); build_champion folds it
# (RM-325).
STRING_MODES = {
    "SR": ("SR", "SR"),
    "ARAM": ("ARAM", "ARAM"),
    "aram": ("aram", "ARAM"),
    "Arena": ("Arena", "ARENA"),
    "blank": ("", ""),
}


@pytest.mark.parametrize("key", sorted(STRING_MODES))
@pytest.mark.parametrize("name", ALL_NAMES)
def test_s144d562_string_mode_unchanged(snap, name, key):
    raw, folded = STRING_MODES[key]
    want = folded if name == "engine" else raw
    for label, fn in _scorers(snap)[name]:
        assert fn(raw).mode == want, (name, label, raw)
