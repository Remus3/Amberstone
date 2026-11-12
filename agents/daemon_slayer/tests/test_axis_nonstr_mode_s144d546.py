"""S144-D-546..549: the DS axis scorers read a non-string ``mode`` as "SR".

Sibling of S144-D-127 (a non-string champion reads blank). Every axis
scorer set ``safe_mode = mode if mode else "SR"``, so any TRUTHY non-string
mode was copied verbatim onto the result:

  * a NaN / inf mode made ``to_dict()`` non-strict JSON (``allow_nan=False``
    raised ValueError; the DS encoder would have sent a bare NaN token);
  * a bytes or set mode made ``to_dict()`` raise TypeError in json.dumps;
  * a list / dict / int / bool mode came back as the result's ``mode`` -
    a field typed ``str`` that every route serves.

The served routes already refuse a non-string ``mode`` body key with a 400
(``server._opt_str`` -> ``_reject_non_str``, RM-1157), so the leak was on
the direct-call seam (boot_utility, ehp, core/cc_*_context call these
functions with a mode they were handed). A non-string mode now reads as
the default "SR", the same as a blank / None mode. Every string mode is
byte-identical.

  * S144-D-546: mobility, scaling, waveclear, extendedduel.
  * S144-D-547: allyamp, antitank, cc_output, objdamage.
  * S144-D-548: sustain, threatrange, zonecontrol, cc_pressure.
  * S144-D-549: strict-JSON boundary over every result, and the route-side
    refusal pinned.
"""

from __future__ import annotations

import dataclasses
import importlib
import json

import pytest

from agents.daemon_slayer import server

SLICE_546 = ("mobility", "scaling", "waveclear", "extendedduel")
SLICE_547 = ("allyamp", "antitank", "cc_output", "objdamage")
SLICE_548 = ("sustain", "threatrange", "zonecontrol", "cc_pressure")
ALL_SCORERS = SLICE_546 + SLICE_547 + SLICE_548

JUNK_MODES = (
    float("nan"), float("inf"), float("-inf"), b"SR", {"SR"}, ["SR"],
    {"SR": 1}, ("SR",), 5, 5.5, True, bytearray(b"ARAM"),
)
JUNK_IDS = (
    "nan", "inf", "-inf", "bytes", "set", "list", "dict", "tuple", "int",
    "float", "bool", "bytearray",
)
CHAMPIONS = ("Annie", "Malphite", "Jinx", "Zed", "NotAChampion", None)


def _scorer(name):
    mod = importlib.import_module(f"agents.daemon_slayer.{name}")
    return getattr(mod, f"compute_{name}")


def _payload(result) -> dict:
    to_dict = getattr(result, "to_dict", None)
    if callable(to_dict):
        return to_dict()
    # cc_pressure's result carries no to_dict; its consumers read fields.
    return dataclasses.asdict(result)


def _check_junk_mode_reads_sr(name, mode):
    fn = _scorer(name)
    for champ in CHAMPIONS:
        got = fn(champ, mode)
        ref = fn(champ, "SR")
        assert got.mode == "SR", (name, champ, mode)
        assert got == ref, (name, champ, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", SLICE_546)
def test_s144d546_non_string_mode_reads_sr(name, mode):
    _check_junk_mode_reads_sr(name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", SLICE_547)
def test_s144d547_non_string_mode_reads_sr(name, mode):
    _check_junk_mode_reads_sr(name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", SLICE_548)
def test_s144d548_non_string_mode_reads_sr(name, mode):
    _check_junk_mode_reads_sr(name, mode)


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d548_cc_pressure_conditional_non_string_mode(mode):
    from agents.daemon_slayer import cc_pressure

    for champ in ("Maokai", "Annie", None):
        got = cc_pressure.compute_cc_pressure(
            champ, mode, include_conditional=True)
        ref = cc_pressure.compute_cc_pressure(
            champ, "SR", include_conditional=True)
        assert got.mode == "SR"
        assert got == ref


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
def test_s144d547_antitank_stats_path_non_string_mode(mode):
    from agents.daemon_slayer import antitank

    got = antitank.compute_antitank("Annie", mode, level=18)
    ref = antitank.compute_antitank("Annie", "SR", level=18)
    assert got.mode == "SR"
    assert got == ref


@pytest.mark.parametrize("mode", JUNK_MODES, ids=JUNK_IDS)
@pytest.mark.parametrize("name", ALL_SCORERS)
def test_s144d549_result_is_strict_json(name, mode):
    fn = _scorer(name)
    for champ in CHAMPIONS:
        body = json.dumps(_payload(fn(champ, mode)), allow_nan=False)
        assert json.loads(body)["mode"] == "SR"


@pytest.mark.parametrize("name", ALL_SCORERS)
def test_s144d549_string_modes_unchanged(name):
    fn = _scorer(name)
    for mode in ("SR", "ARAM", "KIWI", "aram", "ARENA", "CHERRY", " ", "x"):
        for champ in CHAMPIONS:
            got = fn(champ, mode)
            assert got.mode == mode
            json.dumps(_payload(got), allow_nan=False)
    for blank in ("", None):
        assert fn("Annie", blank).mode == "SR"
        assert fn("Annie", blank) == fn("Annie", "SR")


def test_s144d549_cc_pressure_string_aram_still_reads_tenacity():
    from agents.daemon_slayer import cc_pressure

    # The ARAM gate reads the raw mode; the result carries it unchanged.
    for mode in ("ARAM", "KIWI", "aram"):
        assert cc_pressure.compute_cc_pressure("Annie", mode).mode == mode


@pytest.mark.parametrize("mode", [5, 5.5, ["ARAM"], {"ARAM": 1}, True],
                         ids=["int", "float", "list", "dict", "bool"])
def test_s144d549_route_refuses_non_string_mode(mode):
    with pytest.raises(server._ApiError) as info:
        server._opt_str({"mode": mode}, "mode", "SR")
    assert info.value.status == 400
    assert "mode" in str(info.value)
