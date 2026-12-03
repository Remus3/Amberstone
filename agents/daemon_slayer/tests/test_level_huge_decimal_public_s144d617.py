"""S144-D-617 - fight_report / self_shred never hang or emit an unprintable level.

Measured at HEAD 936098a13 (cycle 1072 verifier, re-measured cycle 1073):
``compute_self_shred_uplift`` and ``compute_fight_report`` each ran a bare
``int(level)``, so ``Decimal("1e10000000")`` hung building every digit, and
``Decimal("1e5000")`` came back as a 5001-digit ``level``: ``str()`` /
``repr()`` / ``json.dumps`` of the result raise ValueError (Python's 4300-digit
int-string limit), and fight_report's sections failed formatting it.

The rule is S144-D-613's: a Decimal too long for int() reads as its +-inf, so
it answers as +inf (level 18) or -inf (level 1) does. The leaves themselves
are pinned in ``test_level_huge_decimal_s144d613.LEAVES``; this file pins the
two public entry points end to end.
"""

from __future__ import annotations

import json
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from agents.daemon_slayer import fight_report as fr
from agents.daemon_slayer import self_shred as ss
from agents.daemon_slayer.data_loader import DataSnapshot

_REPO_ROOT = Path(__file__).resolve().parents[3]

# Prints the result's level and its JSON length; a hang is caught by the
# parent's timeout, an unprintable level by the child's exit code.
_CHILD = r"""
import json, sys, time
from decimal import Decimal
from agents.daemon_slayer import fight_report as fr, self_shred as ss
which, text = sys.argv[1], sys.argv[2]
t = time.perf_counter()
if which == "self_shred":
    r = ss.compute_self_shred_uplift("Annie", Decimal(text), 50.0, 50.0)
else:
    r = fr.compute_fight_report("Annie", Decimal(text))
secs = time.perf_counter() - t
print(json.dumps([r.level, len(json.dumps(r.to_dict())), secs]))
"""

HUGE = [("1e10000000", 18), ("-1e10000000", 1), ("1e5000", 18),
        ("-7e5000", 1)]


@pytest.mark.parametrize(("text", "want"), HUGE)
@pytest.mark.parametrize("which", ["self_shred", "fight_report"])
def test_huge_decimal_level_reads_its_inf_promptly(which, text, want):
    try:
        done = subprocess.run(
            [sys.executable, "-c", _CHILD, which, text],
            cwd=_REPO_ROOT, capture_output=True, text=True, timeout=60,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"{which}: hung on Decimal({text!r}) (over 60 s)")
    assert done.returncode == 0, done.stderr[-2000:]
    level, json_len, secs = json.loads(done.stdout.strip().splitlines()[-1])
    assert level == want, (which, text, level)
    assert json_len > 0
    # fight_report runs every section; the bound is about the hang, not speed.
    assert secs < 10.0, (which, text, secs)


@pytest.fixture(scope="module")
def snap():
    return DataSnapshot.load()


@pytest.mark.parametrize(("text", "ref"), [("1e5000", 18), ("-1e5000", 1)])
def test_fight_report_huge_decimal_matches_its_inf_report(snap, text, ref):
    """The whole report, notes included, equals the +-inf level's report."""
    got = fr.compute_fight_report("Ahri", level=Decimal(text), snapshot=snap)
    want = fr.compute_fight_report("Ahri", level=ref, snapshot=snap)
    assert got.to_dict() == want.to_dict()
    assert not any("section failed" in n for n in got.notes), got.notes


@pytest.mark.parametrize(("text", "ref"), [("1e5000", 18), ("-1e5000", 1)])
def test_self_shred_huge_decimal_matches_its_inf_result(text, ref):
    got = ss.compute_self_shred_uplift("Corki", Decimal(text), 100.0, 60.0,
                                       500.0, 300.0)
    want = ss.compute_self_shred_uplift("Corki", ref, 100.0, 60.0, 500.0,
                                        300.0)
    assert got.to_dict() == want.to_dict()


@pytest.mark.parametrize("level", [Decimal("1e4299"), 10 ** 400])
def test_below_cap_and_plain_int_keep_the_int_path(level):
    """Below the cap, and for a plain int, the leaf is ``int()`` as before."""
    for fn in (fr._coerce_level, ss._coerce_level):
        assert fn(level) == int(level)


@pytest.mark.parametrize(("level", "want"), [
    (float("inf"), 18), (float("-inf"), 1), (float("nan"), 1), ("junk", 1),
    (None, 1), (0, 1), (-5, 1), (7.9, 7), ("12", 12), (Decimal("17.9"), 17),
])
def test_leaf_keeps_the_prior_inline_answers(level, want):
    """The extracted leaf answers exactly as the inline block it replaced."""
    for fn in (fr._coerce_level, ss._coerce_level):
        got = fn(level)
        assert type(got) is int and got == want, (fn.__module__, level, got)
