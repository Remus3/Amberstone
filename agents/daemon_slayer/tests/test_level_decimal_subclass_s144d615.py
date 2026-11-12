"""S144-D-615 (a) - a plain Decimal subclass never hangs a DS level leaf.

S144-D-613 taught the 17 DS level leaves to read an exact Decimal too long
for ``int()`` as its +-inf, but skipped every Decimal SUBCLASS on purpose, so
``class D(Decimal): pass; leaf(D("1e10000000"))`` still hung in ``int()``
(measured at HEAD 79223f8c5, cycle 1072: each leaf past the 8 s child
timeout).

The rule now: a Decimal subclass that does not define its own ``__int__``
(so ``int()`` would run ``Decimal.__int__`` and build every digit) is
classified exactly like an exact Decimal, through the UNBOUND Decimal methods
(``Decimal.is_finite(level)`` and so on), so an overridden ``is_finite`` /
``adjusted`` / ``is_signed`` / ``is_zero`` is never read. A subclass that
defines ``__int__`` keeps HEAD's ``int()`` path, as does any object that only
claims to be a Decimal through ``__class__``.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

import pytest

from agents.daemon_slayer.tests.test_level_huge_decimal_s144d613 import LEAVES

_REPO_ROOT = Path(__file__).resolve().parents[3]

_CHILD = r"""
import json, sys, time
from decimal import Decimal
from agents.daemon_slayer.tests.test_level_huge_decimal_s144d613 import LEAVES


class _Sub(Decimal):
    pass


fn = LEAVES[sys.argv[1]]
out = []
for text in sys.argv[2:]:
    t = time.perf_counter()
    r = fn(_Sub(text))
    out.append([text, repr(r), time.perf_counter() - t])
print(json.dumps(out))
"""

HUGE = ["1e10000000", "-1e10000000", "1e999999999", "-1.5e999999999"]


class _Sub(Decimal):
    pass


class _Liar(Decimal):
    """Every classifying method lies; ``__int__`` is Decimal's own."""

    def is_finite(self):  # noqa: D102
        return False

    def is_zero(self):  # noqa: D102
        return True

    def adjusted(self):  # noqa: D102
        return 0

    def is_signed(self):  # noqa: D102
        return not Decimal.is_signed(self)


class _OwnInt(Decimal):
    """Defines ``__int__``: ``int()`` never builds the digits, so HEAD stands."""

    def __int__(self):
        return 7


class _ClaimsDecimal:
    """``isinstance(x, Decimal)`` is True through ``__class__``; it is not one."""

    @property
    def __class__(self):  # noqa: D102
        return Decimal

    def __int__(self):
        return 9

    def __float__(self):
        return 9.0


def _same(a, b) -> bool:
    """Equal and the same type; never repr(), which refuses a 4301-digit int."""
    return type(a) is type(b) and a == b


def _inf_answer(fn, text: str):
    return fn(-math.inf if text.startswith("-") else math.inf)


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_huge_subclass_returns_promptly_as_its_inf(key):
    """The hang repro: each leaf answers a huge plain subclass promptly."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _CHILD, key, *HUGE],
            cwd=_REPO_ROOT, capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{key}: hung on a huge-exponent Decimal subclass (over 60 s)")
    assert done.returncode == 0, done.stderr[-2000:]
    rows = json.loads(done.stdout.strip().splitlines()[-1])
    fn = LEAVES[key]
    for text, got, secs in rows:
        assert got == repr(_inf_answer(fn, text)), (key, text, got)
        assert secs < 1.0, (key, text, secs)


PAST_CAP = ["1e4300", "-1e4300", "9.99e4300", "-7e5000"]


@pytest.mark.parametrize("text", PAST_CAP)
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_subclass_past_cap_reads_its_inf(key, text):
    fn = LEAVES[key]
    assert _same(fn(_Sub(text)), _inf_answer(fn, text))


@pytest.mark.parametrize("text", PAST_CAP)
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_lying_classifier_methods_are_never_read(key, text):
    """Unbound Decimal methods classify, so the overrides change nothing."""
    fn = LEAVES[key]
    t = time.perf_counter()
    got = fn(_Liar(text))
    assert time.perf_counter() - t < 1.0
    assert _same(got, _inf_answer(fn, text))


@pytest.mark.parametrize("text", ["1e4299", "-9.9e4299", "1e400", "17.9",
                                  "-3.5", "0", "18", "0e10000000",
                                  "1e-10000000"])
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_subclass_at_or_below_cap_reads_as_before(key, text):
    """Below the cap, zero and tiny: the truncated int, as for a Decimal."""
    fn = LEAVES[key]
    t = time.perf_counter()
    got = fn(_Sub(text))
    assert time.perf_counter() - t < 1.0
    assert _same(got, fn(int(Decimal(text))))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_non_finite_subclass_reads_as_before(key):
    fn = LEAVES[key]
    assert _same(fn(_Sub("Infinity")), fn(math.inf))
    assert _same(fn(_Sub("-Infinity")), fn(-math.inf))
    assert _same(fn(_Sub("NaN")), fn(math.nan))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_subclass_with_own_int_keeps_the_int_path(key):
    """A subclass defining ``__int__`` reads as its own int, as at HEAD."""
    fn = LEAVES[key]
    assert _same(fn(_OwnInt("1e4400")), fn(7))


class _IntMixin:
    def __int__(self):
        return 6


class _MixedInt(_IntMixin, Decimal):
    """``__int__`` comes from a mixin ahead of Decimal in the MRO."""


class _MetaRaise(type):
    """Reading ``__int__`` off the class raises; ``int()`` never does that."""

    def __getattribute__(cls, name):
        if name == "__int__":
            raise RuntimeError("metaclass hook was consulted")
        return type.__getattribute__(cls, name)


class _HookedPlain(Decimal, metaclass=_MetaRaise):
    pass


class _MetaProp(type):
    """The class attribute claims Decimal's ``__int__``; the slot is its own."""

    @property
    def __int__(cls):
        return Decimal.__int__


class _SpoofedOwnInt(Decimal, metaclass=_MetaProp):
    def __int__(self):
        return 3


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_mixin_int_keeps_the_int_path(key):
    fn = LEAVES[key]
    assert _same(fn(_MixedInt("1e4400")), fn(6))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_metaclass_hook_is_never_consulted(key):
    """A raising metaclass ``__getattribute__`` neither raises nor misreads."""
    fn = LEAVES[key]
    assert _same(fn(_HookedPlain("5")), fn(5))
    assert _same(fn(_HookedPlain("1e4400")), fn(math.inf))
    assert _same(fn(_HookedPlain("-1e4400")), fn(-math.inf))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_metaclass_property_cannot_hide_an_own_int(key):
    fn = LEAVES[key]
    assert _same(fn(_SpoofedOwnInt("1e4400")), fn(3))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_object_claiming_decimal_keeps_the_int_path(key):
    """``isinstance`` would believe ``__class__``; the classifier must not."""
    fake = _ClaimsDecimal()
    assert isinstance(fake, Decimal)
    fn = LEAVES[key]
    assert _same(fn(fake), fn(9))
