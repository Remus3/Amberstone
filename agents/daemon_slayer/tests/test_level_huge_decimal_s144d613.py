"""S144-D-613 - DS level leaves never hang on a huge-exponent Decimal.

Measured at HEAD 68df11699 (cycle 1070 probe, each call in a subprocess with an
8 s timeout): every DS level leaf except ``focus_board`` hung on
``Decimal("1e10000000")``. Each one calls ``int(level)``, and ``int()`` of a
Decimal builds every digit of the result; the cost is quadratic in the
exponent (measured this cycle: 1e100000 0.14 s, 1e300000 1.3 s, 1e1000000
14.4 s).

The rule: an exact, finite, nonzero ``Decimal`` whose ``int()`` would pass
Python's default int-string limit (``sys.int_info.default_max_str_digits``,
4300 digits) reads as the float it spells, +-inf - exactly as a digit string
that long already does (``int()`` refuses the text, ``float()`` reads inf;
S144-D-607). So each leaf answers it as it answers +-inf. Every other input is
unchanged: a Decimal of 4300 digits or fewer, a zero Decimal of any exponent,
ints, floats and text. S144-D-615 extended the rule to a Decimal subclass that
keeps ``Decimal.__int__``. S144-D-617 added the ``fight_report`` and
``self_shred`` leaves: their public entry points hung on ``Decimal("1e10000000")``
and turned ``Decimal("1e5000")`` into a 5001-digit level no ``str()`` can print.
"""

from __future__ import annotations

import json
import math
import subprocess
import sys
import time
from decimal import Decimal, localcontext
from pathlib import Path

import pytest

from agents.daemon_slayer import _item_ally_grant as iag
from agents.daemon_slayer import _item_health_stack as ihs
from agents.daemon_slayer import _item_resist_grants as irg
from agents.daemon_slayer import _lifeline_target_shield as lts
from agents.daemon_slayer import _passive_as_lock_overrides as pal
from agents.daemon_slayer import _passive_damage_overrides as pdo
from agents.daemon_slayer import _rune_flat_mitigation as rfm
from agents.daemon_slayer import _rune_health_grants as rhg
from agents.daemon_slayer import _rune_resist_grants as rrg
from agents.daemon_slayer import _rune_shield_grants as rsg
from agents.daemon_slayer import combo
from agents.daemon_slayer import enemy_runes as er
from agents.daemon_slayer import fight_report as fr
from agents.daemon_slayer import mana_sim
from agents.daemon_slayer import rune_procs as rp
from agents.daemon_slayer import scenario_matrix as sm
from agents.daemon_slayer import self_shred as ss
from agents.daemon_slayer import spike_markers as spk
from agents.daemon_slayer import summoners as su

_REPO_ROOT = Path(__file__).resolve().parents[3]
_STACKS = tuple(float(i) for i in range(1, 19))

LEAVES = {
    "enemy_runes": er._clamp_level,
    "rune_procs": rp._clamp_level,
    "summoners": su._clamp_level,
    "spike_markers": spk._clamp_level,
    "_rune_resist_grants": rrg._clamp_level,
    "_rune_shield_grants": rsg._clamp_level,
    "_item_ally_grant": iag._clamp_level,
    "_rune_flat_mitigation": rfm._clamp_level,
    "_passive_damage_overrides": pdo._level_int,
    "_item_health_stack": ihs._level_int,
    "_item_resist_grants": irg._level_int,
    "_lifeline_target_shield": lts._level_int,
    "combo": combo._coerce_level,
    "mana_sim": mana_sim._coerce_level,
    "scenario_matrix": sm._coerce_level,
    "as_lock": pal._AS_LOCK_OVERRIDES["Jhin"].level_ad_fraction,
    "stacks_at_level": lambda level: rhg.stacks_at_level(_STACKS, level),
    # S144-D-617: the fight_report / self_shred public entry points' leaves.
    "fight_report": fr._coerce_level,
    "self_shred": ss._coerce_level,
}

# The child builds the same table by name, so a hang is caught by its timeout
# instead of wedging this process.
_CHILD = r"""
import json, sys, time
from decimal import Decimal
from agents.daemon_slayer import (
    _item_ally_grant as iag, _item_health_stack as ihs,
    _item_resist_grants as irg, _lifeline_target_shield as lts,
    _passive_as_lock_overrides as pal, _passive_damage_overrides as pdo,
    _rune_flat_mitigation as rfm, _rune_health_grants as rhg,
    _rune_resist_grants as rrg, _rune_shield_grants as rsg, combo,
    enemy_runes as er, mana_sim, rune_procs as rp, scenario_matrix as sm,
    spike_markers as spk, summoners as su, fight_report as fr,
    self_shred as ss,
)
stacks = tuple(float(i) for i in range(1, 19))
table = {
    "enemy_runes": er._clamp_level, "rune_procs": rp._clamp_level,
    "summoners": su._clamp_level, "spike_markers": spk._clamp_level,
    "_rune_resist_grants": rrg._clamp_level,
    "_rune_shield_grants": rsg._clamp_level,
    "_item_ally_grant": iag._clamp_level,
    "_rune_flat_mitigation": rfm._clamp_level,
    "_passive_damage_overrides": pdo._level_int,
    "_item_health_stack": ihs._level_int,
    "_item_resist_grants": irg._level_int,
    "_lifeline_target_shield": lts._level_int,
    "combo": combo._coerce_level, "mana_sim": mana_sim._coerce_level,
    "scenario_matrix": sm._coerce_level,
    "as_lock": pal._AS_LOCK_OVERRIDES["Jhin"].level_ad_fraction,
    "stacks_at_level": lambda level: rhg.stacks_at_level(stacks, level),
    "fight_report": fr._coerce_level, "self_shred": ss._coerce_level,
}
fn = table[sys.argv[1]]
out = []
for text in sys.argv[2:]:
    t = time.perf_counter()
    r = fn(Decimal(text))
    out.append([text, repr(r), time.perf_counter() - t])
print(json.dumps(out))
"""

HUGE = ["1e10000000", "-1e10000000", "1e999999999", "-1.5e999999999"]


def _same(a, b) -> bool:
    """Equal and the same type; never repr(), which refuses a 4301-digit int."""
    return type(a) is type(b) and a == b


def _inf_answer(fn, text: str):
    return fn(-math.inf if text.startswith("-") else math.inf)


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_huge_decimal_returns_promptly_as_its_inf(key):
    """The hang repro: each leaf answers a huge Decimal within the timeout."""
    try:
        done = subprocess.run(
            [sys.executable, "-c", _CHILD, key, *HUGE],
            cwd=_REPO_ROOT, capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{key}: hung on a huge-exponent Decimal (over 60 s)")
    assert done.returncode == 0, done.stderr[-2000:]
    rows = json.loads(done.stdout.strip().splitlines()[-1])
    fn = LEAVES[key]
    for text, got, secs in rows:
        assert got == repr(_inf_answer(fn, text)), (key, text, got)
        assert secs < 1.0, (key, text, secs)


# Just past the cap: int() is still cheap here, so these run in-process.
PAST_CAP = ["1e4300", "-1e4300", "9.99e4300", "123456789e4400", "-7e5000"]


@pytest.mark.parametrize("text", PAST_CAP)
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_decimal_past_int_digit_cap_reads_its_inf(key, text):
    fn = LEAVES[key]
    assert _same(fn(Decimal(text)), _inf_answer(fn, text))


def test_cap_is_python_default_int_string_limit():
    """The cap is the 4300-digit limit Python's int() applies to text."""
    assert sys.int_info.default_max_str_digits == 4300
    assert Decimal("1e4299").adjusted() == 4299  # 4300 digits: below the cap
    assert Decimal("1e4300").adjusted() == 4300  # 4301 digits: past it


# Below the cap, zero, subclass: the int path stays exactly as it was.
AT_OR_BELOW_CAP = ["1e4299", "-1e4299", "9.9e4299", "1e400", "-1e400",
                   "1e308", "17.9", "-3.5", "0", "18"]


class _DecSub(Decimal):
    pass


@pytest.mark.parametrize("text", AT_OR_BELOW_CAP)
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_decimal_at_or_below_cap_reads_as_before(key, text):
    """Each leaf reads such a Decimal as its truncated int, as before."""
    fn = LEAVES[key]
    d = Decimal(text)
    assert _same(fn(d), fn(int(d)))


@pytest.mark.parametrize("text", ["0e10000000", "-0e10000000", "0e4300",
                                  "1e-10000000", "-1e-10000000"])
@pytest.mark.parametrize("key", sorted(LEAVES))
def test_zero_and_tiny_decimal_read_as_before(key, text):
    """A zero Decimal has a huge adjusted() but int() 0; a tiny one int() 0."""
    fn = LEAVES[key]
    t = time.perf_counter()
    got = fn(Decimal(text))
    assert time.perf_counter() - t < 1.0
    assert _same(got, fn(0))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_plain_decimal_subclass_reads_its_inf(key):
    """S144-D-615: a subclass keeping ``Decimal.__int__`` reads as a Decimal.

    It read as ``int()`` of it (and hung at a huge exponent); the subclass
    cases, an own-``__int__`` subclass included, live in
    ``test_level_decimal_subclass_s144d615.py``.
    """
    fn = LEAVES[key]
    assert _same(fn(_DecSub("1e4400")), fn(math.inf))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_non_finite_decimal_reads_as_before(key):
    fn = LEAVES[key]
    assert _same(fn(Decimal("Infinity")), fn(math.inf))
    assert _same(fn(Decimal("-Infinity")), fn(-math.inf))
    assert _same(fn(Decimal("NaN")), fn(math.nan))


@pytest.mark.parametrize("key", sorted(LEAVES))
def test_classification_ignores_the_decimal_context(key):
    """No Decimal context rounding or trap is consulted."""
    fn = LEAVES[key]
    want = fn(-math.inf)
    with localcontext() as ctx:
        ctx.prec = 1
        ctx.Emax = 10
        ctx.Emin = -10
        for sig in ctx.traps:
            ctx.traps[sig] = True
        assert _same(fn(Decimal("-1e4300")), want)
