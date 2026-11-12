"""S144-D-564..567: the last DS direct-call seams read a non-string ``mode``
as "SR".

Sibling of S144-D-546..549, S144-D-550..556 and S144-D-557..563. Measured at
HEAD before the fix:

  * hybrid.compute_hybrid and onhit_dps.compute_onhit_dps echoed the raw
    mode onto the result: a NaN mode broke strict JSON (``allow_nan=False``),
    a set / bytes mode made json.dumps raise TypeError, and None / int gave
    a result that differed from the SR one;
  * ult_rates.get_ult_casts_per_sec and get_spell_casts_per_sec RAISED
    TypeError on an unhashable mode (a set) and read None / NaN / bytes /
    int through the champion's "global" row instead of its SR row;
  * rank.strip_arena_trinkets RAISED AttributeError (``.upper``) on every
    non-string mode but bytes.

The served routes already refuse a non-string ``mode`` with a 400
(``server._opt_str``, RM-1157); the leak was on the direct-call seam. A
non-string mode - None included - now reads as the default "SR". Every
string mode is unchanged: compute_hybrid and compute_onhit_dps still echo
the caller's raw spelling.

  * S144-D-564: hybrid.compute_hybrid.
  * S144-D-565: onhit_dps.compute_onhit_dps.
  * S144-D-566: ult_rates.get_ult_casts_per_sec and get_spell_casts_per_sec.
  * S144-D-567: rank.strip_arena_trinkets.
"""

from __future__ import annotations

import json

import pytest

from agents.daemon_slayer import hybrid, onhit_dps, rank, ult_rates
from agents.daemon_slayer.data_loader import DataSnapshot

JUNK_MODES = (
    float("nan"), float("inf"), b"SR", {"SR"}, ["SR"], {"SR": 1}, ("SR",),
    5, True, bytearray(b"ARAM"), None,
)
JUNK_IDS = (
    "nan", "inf", "bytes", "set", "list", "dict", "tuple", "int", "bool",
    "bytearray", "none",
)
BUILDS = ((), ("3071", "3047"))


@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


def _results(snap):
    """name -> list of (label, fn(mode)) over every result-returning seam."""
    return {
        "hybrid": [
            (f"{c}/{len(b)}", (lambda m, c=c, b=b: hybrid.compute_hybrid(
                snap, c, 11, b, mode=m)))
            for c in ("Darius", "Garen")
            for b in BUILDS
        ],
        "onhit": [
            (f"{c}/{len(b)}", (lambda m, c=c, b=b: onhit_dps.compute_onhit_dps(
                snap, c, 11, b, mode=m)))
            for c in ("Kaisa", "Varus")
            for b in BUILDS
        ],
    }


def _check_reads_sr(snap, name, mode):
    for label, fn in _results(snap)[name]:
        got = fn(mode)
        ref = fn("SR")
        assert got.mode == "SR", (name, label, mode, got.mode)
        assert got.to_dict() == ref.to_dict(), (name, label, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d564_compute_hybrid_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "hybrid", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d565_compute_onhit_dps_non_string_mode_reads_sr(snap, mode):
    _check_reads_sr(snap, "onhit", mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ("hybrid", "onhit"))
def test_s144d564_result_is_strict_json(snap, name, mode):
    for label, fn in _results(snap)[name]:
        payload = fn(mode).to_dict()
        json.dumps(payload, allow_nan=False)
        assert isinstance(payload["mode"], str), (name, label, mode)


STRING_MODES = ("SR", "ARAM", "aram", "Arena", "")


@pytest.mark.parametrize("raw", STRING_MODES)
@pytest.mark.parametrize("name", ("hybrid", "onhit"))
def test_s144d564_string_mode_echoed_raw(snap, name, raw):
    for label, fn in _results(snap)[name]:
        assert fn(raw).mode == raw, (name, label, raw)


# Champions with a distinct SR row in both cast-rate tables, so reading the
# "global" row instead of the SR row is visible as a different number.
RATE_CHAMPS = ("Jinx", "Annie", "Darius")


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d566_ult_rate_non_string_mode_reads_sr(mode):
    for champ in RATE_CHAMPS:
        got = ult_rates.get_ult_casts_per_sec(champ, mode)
        assert got == ult_rates.get_ult_casts_per_sec(champ, "SR"), (
            champ, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d566_spell_rate_non_string_mode_reads_sr(mode):
    for champ in RATE_CHAMPS:
        for key in ("Q", "W", "E", "R"):
            got = ult_rates.get_spell_casts_per_sec(champ, key, mode)
            want = ult_rates.get_spell_casts_per_sec(champ, key, "SR")
            assert got == want, (champ, key, mode)


def test_s144d566_rate_champs_tell_sr_from_global():
    """Guard the guard: each champion's SR row differs from its global row
    in at least one table, so a mode read as "global" fails the tests above.
    """
    for champ in RATE_CHAMPS:
        sr = [ult_rates.get_spell_casts_per_sec(champ, k, "SR")
              for k in ("Q", "W", "E", "R")]
        glob = [ult_rates.get_spell_casts_per_sec(champ, k, "global")
                for k in ("Q", "W", "E", "R")]
        assert sr != glob, champ
        assert (ult_rates.get_ult_casts_per_sec(champ, "SR")
                != ult_rates.get_ult_casts_per_sec(champ, "global")), champ


@pytest.mark.parametrize("mode", ("SR", "ARAM", "ARENA", "global", "aram", ""))
def test_s144d566_string_mode_lookup_unchanged(mode):
    for champ in RATE_CHAMPS:
        data = ult_rates._load_ult()
        row = data.get("by_champ_mode", {}).get(champ, {})
        got = ult_rates.get_ult_casts_per_sec(champ, mode)
        if row.get(mode) is not None:
            assert got == float(row[mode]), (champ, mode)
        else:
            assert got == ult_rates.get_ult_casts_per_sec(champ, "global")


TRINKET = sorted(rank.ARENA_TRINKET_IDS)[0]
IDS = (TRINKET, "3031")


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d567_strip_arena_trinkets_non_string_mode_reads_sr(mode):
    assert rank.strip_arena_trinkets(IDS, mode) == (IDS, ())


@pytest.mark.parametrize("mode", ("ARENA", "arena", "Arena"))
def test_s144d567_arena_string_still_strips(mode):
    assert rank.strip_arena_trinkets(IDS, mode) == (("3031",), (TRINKET,))


@pytest.mark.parametrize("mode", ("SR", "ARAM", "", "ARENAX"))
def test_s144d567_other_string_modes_keep_every_id(mode):
    assert rank.strip_arena_trinkets(IDS, mode) == (IDS, ())
