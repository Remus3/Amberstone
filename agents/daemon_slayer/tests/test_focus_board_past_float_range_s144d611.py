"""S144-D-611 / S144-D-612 (b) - focus_board clamps a finite level past the float range.

Measured at HEAD 9652181b3: ``focus_board._parse_level`` SKIPPED a finite level
past the float range (10**400, -(10**400), Fraction(10**400, 3), Decimal("1e400"))
as "not a usable number" / "not finite" while it clamps 10**300 to 18 and -5 to
1 with a note - not monotone. Ruling (adjudicated, option A): a finite level
clamps with a note; a non-finite level (inf, nan, the text "1e400") is still
skipped with a note, focus_board's own boundary policy.

S144-D-612 (b): the cycle-1069 fix called ``int()`` on the past-range value and
hung on Decimal("1e10000000") (a ten-million-digit integer). The past-range
decision is now an exact type-native comparison with no ``int()`` of a Decimal
or Fraction, so a huge exponent answers at once; a value whose ``__float__``
lies (or any type that is not int / Fraction / Decimal) keeps HEAD's skip note.
"""

from __future__ import annotations

import time
from decimal import Decimal, localcontext
from fractions import Fraction

import pytest

from agents.daemon_slayer import focus_board as fb


@pytest.mark.parametrize(("value", "want"), [
    (10**400, 18),
    (-(10**400), 1),
    (Fraction(10**400, 3), 18),
    (Decimal("1e400"), 18),
    (Decimal("-1e400"), 1),
], ids=["int", "neg-int", "fraction", "decimal", "neg-decimal"])
def test_focus_board_clamps_a_finite_level_past_the_float_range(value, want):
    got, notes = fb._parse_level(value, "Zed")
    assert type(got) is int
    assert got == want
    assert len(notes) == 1
    assert "Zed" in notes[0]
    assert f"clamped to {want}" in notes[0]
    assert len(notes[0]) < 120  # never the 401-digit int (RM-961 (b))


@pytest.mark.parametrize("value", [
    float("inf"), float("-inf"), float("nan"), Decimal("Infinity"),
    Decimal("NaN"), "inf", "1e400", "nan",
], ids=lambda v: repr(v)[:14])
def test_focus_board_still_skips_a_non_finite_level(value):
    got, notes = fb._parse_level(value, "Zed")
    assert got is None
    assert len(notes) == 1
    assert "skipped" in notes[0]


@pytest.mark.parametrize(("value", "want", "n_notes"), [
    (10**300, 18, 1), (1e300, 18, 1), (-5, 1, 1), (9, 9, 0), (9.5, 9, 1),
    ("12", 12, 0),
], ids=lambda v: repr(v)[:14])
def test_focus_board_in_float_range_levels_are_unchanged(value, want, n_notes):
    got, notes = fb._parse_level(value, "Zed")
    assert got == want
    assert len(notes) == n_notes


def test_focus_board_level_policy_is_monotone():
    values = [-(10**400), -(10**300), -5, 1, 9, 18, 99, 10**300, 10**400]
    got = [fb._parse_level(v, "Zed")[0] for v in values]
    assert None not in got
    assert got == sorted(got)


class _IntInfFloat(int):
    def __float__(self):
        return float("inf")


class _InfFloatSmallInt:
    def __float__(self):
        return float("inf")

    def __int__(self):
        return 5


class _OverflowStrHugeInt(str):
    __slots__ = ()

    def __float__(self):
        raise OverflowError("hostile")

    def __int__(self):
        return 10**400


class _OverflowFloatRaisingInt:
    def __float__(self):
        raise OverflowError("hostile")

    def __int__(self):
        raise RuntimeError("hostile")


@pytest.mark.parametrize(("value", "note"), [
    (_IntInfFloat(9), "Zed: level is not finite - skipped"),
    (_InfFloatSmallInt(), "Zed: level is not finite - skipped"),
    (_OverflowStrHugeInt("9"), "Zed: level is not a usable number - skipped"),
    (_OverflowFloatRaisingInt(), "Zed: level is not a usable number - skipped"),
], ids=lambda v: type(v).__name__ if not isinstance(v, str) else "note")
def test_focus_board_lying_float_keeps_its_skip_note(value, note):
    assert fb._parse_level(value, "Zed") == (None, [note])


# ------------------------- S144-D-612 (b): a huge exponent answers at once


@pytest.mark.parametrize(("value", "want"), [
    (Decimal("1e10000000"), 18),
    (Decimal("-1e10000000"), 1),
    (Decimal("1e999999999"), 18),
    (Decimal("-1e999999999"), 1),
    (Fraction(10**400, 3), 18),
    (Fraction(-(10**400), 7), 1),
], ids=["dec-1e7", "neg-dec-1e7", "dec-max-exp", "neg-dec-max-exp", "frac",
        "neg-frac"])
def test_focus_board_huge_exponent_clamps_without_materialising(value, want):
    start = time.perf_counter()
    got, notes = fb._parse_level(value, "Zed")
    elapsed = time.perf_counter() - start
    assert (got, len(notes)) == (want, 1)
    assert f"clamped to {want}" in notes[0]
    assert elapsed < 0.5, elapsed  # generous; the int() path never returned


def test_focus_board_past_range_decimal_ignores_the_decimal_context():
    # A tight context (low Emax, every trap set) must not change the answer:
    # the decision uses copy_abs / is_signed / exact compare, never rounding.
    with localcontext() as ctx:
        ctx.Emax = 10
        ctx.Emin = -10
        ctx.prec = 3
        for sig in list(ctx.traps):
            ctx.traps[sig] = True
        assert fb._parse_level(Decimal("1e400"), "Zed")[0] == 18
        assert fb._parse_level(Decimal("-1e400"), "Zed")[0] == 1


class _DecSub(Decimal):
    pass


class _FracSub(Fraction):
    pass


@pytest.mark.parametrize(("value", "note"), [
    (Decimal("sNaN"), "Zed: level is not a usable number - skipped"),
    (Decimal("-Infinity"), "Zed: level is not finite - skipped"),
    (_DecSub("1e400"), "Zed: level is not finite - skipped"),
    (_FracSub(10**400, 3), "Zed: level is not a usable number - skipped"),
    ("1e400", "Zed: level is not finite - skipped"),
    (b"1e400", "Zed: level is not finite - skipped"),
], ids=["snan", "neg-inf-dec", "dec-subclass", "frac-subclass", "text",
        "bytes"])
def test_focus_board_non_exact_past_range_keeps_its_skip_note(value, note):
    assert fb._parse_level(value, "Zed") == (None, [note])


def test_focus_board_past_range_note_prints_no_digits_of_the_value():
    _, notes = fb._parse_level(Decimal("1e10000000"), "Zed")
    assert notes == [
        "Zed: level past the float range is outside 1-18, clamped to 18"
    ]
