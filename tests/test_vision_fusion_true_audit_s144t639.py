"""Second true-audit pass of core/vision_fusion.py (s144 true-audit cycle 639).

First pass: s144 cycle 192 (tests/test_vision_fusion_hardening_s144t192.py).
Three defects, each reproduced on the HEAD module before the fix:

- S144-T-2616: the B-01 gate let a fractional CV read of a HUD count
  (gold / level / cs) beat a stale Live Client value. A HUD count is a whole
  number - core.vision_routing.DEFAULT_VALIDATORS require an int for gold and
  level - but an escalated Sonnet value reaches fusion unvalidated, so level
  12.5 overrode a stale level 12.
- S144-T-2617: live_stale read anything that was not None / bool / str / a
  real number through bool(), so Decimal("NaN"), b"false", [0] and object()
  read STALE, against the contract ("stale only for True, a non-zero number
  or a true string"), opening the CV-override branch over a fresh Live
  Client value.
- S144-T-2618: a str / bytes confidence went through float(), which reads
  "0_5" as 5.0 (clamped to 1.0), "inf" as 1.0 and b"0.9" as 0.9, so a
  grouping typo became full confidence instead of the default.
"""
from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

import core.vision_fusion as vf
from core.vision_fusion import fuse_reads, is_plausible_cv


def _stable_id(value):
    """A collection id that is the same in every process (xdist-safe)."""
    if isinstance(value, (str, bytes, bytearray, int, float, Decimal, Fraction)):
        return type(value).__name__ + "-" + ascii(value)
    return type(value).__name__


# -- S144-T-2616: a HUD count is a whole number --------------------------------


@pytest.mark.parametrize(
    ("field", "lc", "cv"),
    [("level", 12, 12.5), ("gold", 8703, 8702.5), ("cs", 100, 120.25)],
)
def test_fractional_hud_count_cannot_beat_stale_liveclient(field, lc, cv):
    res = fuse_reads({field: lc}, {field: cv}, live_stale=True)
    assert res[field] == {"value": lc, "source": "liveclient",
                          "confidence": vf.STALE_LIVECLIENT_CONF}
    assert "cv_implausible:" + field in res["_notes"]
    assert "lc_stale:" + field in res["_notes"]


def test_fractional_hud_count_is_implausible_with_and_without_anchor():
    assert is_plausible_cv("level", 17.5) is False
    assert is_plausible_cv("level", 17.5, 17) is False
    assert is_plausible_cv("gold", 8703.5, 8703) is False
    assert is_plausible_cv("cs", 0.5, None) is False


def test_whole_float_hud_count_still_overrides_stale_liveclient():
    # A JSON reply may spell a count 8703.0; that is the HUD value.
    assert is_plausible_cv("gold", 8703.0, 8700) is True
    res = fuse_reads({"gold": 8700}, {"gold": 8703.0}, live_stale=True)
    assert res["gold"]["source"] == "cv"
    assert res["gold"]["value"] == 8703.0
    assert "cv_override_stale:gold" in res["_notes"]


def test_int_hud_count_still_overrides_stale_liveclient():
    res = fuse_reads({"cs": 100}, {"cs": 142}, live_stale=True)
    assert res["cs"]["source"] == "cv"
    assert res["cs"]["value"] == 142


def test_unranged_field_may_be_fractional():
    # The whole-number rule rides on PLAUSIBLE_RANGES (HUD counts) only.
    assert "hp" not in vf.PLAUSIBLE_RANGES
    assert is_plausible_cv("hp", 850.5, 850) is True


def test_fractional_read_on_uncontested_paths_is_unchanged():
    # The gate is applied ONLY to the contested stale-override branch.
    res = fuse_reads({}, {"level": 12.5})
    assert res["level"] == {"value": 12.5, "source": "cv",
                            "confidence": vf.CV_DEFAULT_CONF}
    res = fuse_reads({"level": 12}, {"level": 12.5})
    assert res["level"]["source"] == "liveclient"
    assert res["level"]["confidence"] == vf.LIVECLIENT_CONF


# -- S144-T-2617: live_stale is stale ONLY for a true flag ---------------------


class _NoFloat:
    def __float__(self):
        raise RuntimeError("no float")


class _Floaty:
    def __init__(self, v):
        self._v = v

    def __float__(self):
        return self._v


class _Indexy:
    def __index__(self):
        return 3


@pytest.mark.parametrize(
    "flag",
    [Decimal("NaN"), Decimal("0"), b"false", b"true", bytearray(b"1"), [0],
     ["x"], {"a": 1}, (), object(), _NoFloat(), _Floaty(0.0),
     _Floaty(float("nan")), Decimal("sNaN")],
    ids=_stable_id,
)
def test_non_flag_live_stale_reads_fresh(flag):
    res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=flag)
    assert res["gold"] == {"value": 500, "source": "liveclient",
                           "confidence": vf.LIVECLIENT_CONF}
    assert "lc_exact:gold" in res["_notes"]


@pytest.mark.parametrize(
    "flag",
    [Decimal("1"), Decimal("-2.5"), Decimal("Infinity"), Fraction(1, 2),
     Fraction(10 ** 400, 1), _Floaty(1.0), _Indexy()],
    ids=_stable_id,
)
def test_non_zero_number_live_stale_still_reads_stale(flag):
    res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=flag)
    assert res["gold"]["source"] == "cv"
    assert "cv_override_stale:gold" in res["_notes"]


def test_first_pass_flag_spellings_are_unchanged():
    for flag in ("false", "0", "", "off", 0, 0.0, float("nan"), None, False):
        res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=flag)
        assert res["gold"]["source"] == "liveclient", repr(flag)
    for flag in (True, "true", " YES ", "on", "1", 1, -3, 2.0, float("inf")):
        res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=flag)
        assert res["gold"]["source"] == "cv", repr(flag)


# -- S144-T-2618: a text confidence is a plain ASCII decimal -------------------


@pytest.mark.parametrize(
    "score",
    ["0_5", "0_4", "1_0", "inf", "-inf", "Infinity", "nan", "\u0660.\u0669",
     "\xa00.9", "0.9\u2003", "", "  ", "0x1", "1/2", b"0.9", bytearray(b"0.3"),
     b"0_5"],
    ids=_stable_id,
)
def test_unreadable_text_confidence_is_the_default(score):
    res = fuse_reads({}, {"hp": 5}, cv_confidence={"hp": score})
    assert res["hp"]["confidence"] == vf.CV_DEFAULT_CONF


def test_grouped_low_confidence_cannot_override_stale_liveclient():
    # "0_4" used to read as 4.0 -> 1.0; a measured 0.4 keeps the stale LC read.
    res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=True,
                     cv_confidence={"gold": "0_4"})
    assert res["gold"]["confidence"] == vf.CV_DEFAULT_CONF
    res = fuse_reads({"gold": 500}, {"gold": 520}, live_stale=True,
                     cv_confidence={"gold": "0.4"})
    assert res["gold"]["source"] == "liveclient"
    assert res["gold"]["confidence"] == vf.STALE_LIVECLIENT_CONF


@pytest.mark.parametrize(
    ("score", "want"),
    [("0.9", 0.9), (" 0.9 ", 0.9), ("\t0.25\n", 0.25), ("+0.25", 0.25),
     (".5", 0.5), ("5.", 1.0), ("1e-1", 0.1), ("1E999", 1.0), ("-3", 0.0),
     (Decimal("0.3"), 0.3), (Fraction(1, 4), 0.25), (Decimal("NaN"),
                                                      vf.CV_DEFAULT_CONF)],
    ids=_stable_id,
)
def test_readable_confidence_is_still_read(score, want):
    res = fuse_reads({}, {"hp": 5}, cv_confidence={"hp": score})
    assert res["hp"]["confidence"] == pytest.approx(want)
