"""S144-Q-239 - the ruff the tests run is the ruff CI pins, and the one the ratchets were measured against.

Filed as "eight preview-only rules are selected by isolated ratchets without --preview" after
``tests/test_pt018_ruf036_prod_ratchet_s144p175.py`` (RUF036) and the bug-class bundle probes (p321 LOG004,
PLE0304, PLR1708, RUF068; p328 RUF063; p330 FURB164, RUF071) failed on 2026-11-12. Measured the same day, the
premise was wrong: those eight rules are STABLE in ruff 0.17.2 (all 161 bundle and p175 probes fire with no
``--preview``) and preview-only in ruff 0.15.22. The interpreter's ruff had been reinstalled as 0.15.22 at
17:21 local by an install from outside this tree (nothing tracked pins 0.15.22), while
``.github/ci/requirements-ci.txt`` pins 0.17.3 and ``tests/_ruff_version.py`` records ``MEASURED_RUFF`` (0, 17).
Adding ``--preview`` would have changed what every other rule in those selections reports, so the ratchets stay
as written. The real defect: a ruff that is not the measured one read back only as eight unexplained
``set() == {'RUF036'}`` probe failures (plus the RM-1657 ratchets' own per-file asserts).

This guard says it in one line: the running ruff's (major, minor) equals the CI pin's, and ``MEASURED_RUFF``
equals it too, so a local downgrade, or a CI bump without a re-measure, fails here with the fix spelled out.
"""
from __future__ import annotations

import importlib.util
import re

import pytest

from tests._repo_walk import REPO_ROOT
from tests._ruff_version import MEASURED_RUFF, ruff_minor

_CI_REQUIREMENTS = REPO_ROOT / ".github" / "ci" / "requirements-ci.txt"
_PIN = re.compile(r"^ruff==(\d+)\.(\d+)\.(\d+)(?=[\s\\]|$)", re.MULTILINE)


def _pins(text: str) -> list[tuple[int, int, int]]:
    """Every ``ruff==X.Y.Z`` requirement line (column 0, so a comment or ``ruff-lsp`` never counts)."""
    return [(int(a), int(b), int(c)) for a, b, c in _PIN.findall(text)]


def _ci_pin() -> tuple[int, int, int]:
    pins = _pins(_CI_REQUIREMENTS.read_text(encoding="utf-8"))
    assert len(pins) == 1, f"expected exactly one ruff pin in {_CI_REQUIREMENTS.name}, found {pins}"
    return pins[0]


def _mismatch(running: tuple[int, int], pin: tuple[int, int, int]) -> str | None:
    """None when the running ruff is the pinned minor; else the one-line diagnosis and fix."""
    if tuple(running) == pin[:2]:
        return None
    want = ".".join(map(str, pin))
    return (f"the running ruff is {running[0]}.{running[1]}, CI pins {want}: rules that are stable in one and "
            f"preview-only in the other read as silent probe failures (S144-Q-239). Restore it with "
            f"`python -m pip install ruff=={want}`, or re-measure the ratchets and move the pin and MEASURED_RUFF.")


def test_ci_pins_exactly_one_ruff():
    pin = _ci_pin()
    assert pin >= (0, 17, 0), pin


def test_measured_ruff_is_the_ci_pin():
    pin = _ci_pin()
    assert tuple(MEASURED_RUFF) == pin[:2], (
        f"tests/_ruff_version.py MEASURED_RUFF {MEASURED_RUFF} is not the CI pin {pin}: re-measure (RM-1657)")


@pytest.mark.skipif(importlib.util.find_spec("ruff") is None, reason="ruff is not importable by this interpreter")
def test_running_ruff_is_the_ci_pin():
    problem = _mismatch(ruff_minor(), _ci_pin())
    assert problem is None, problem


@pytest.mark.parametrize(("text", "expected"), [
    ("ruff==0.17.3 \\\n    --hash=sha256:00\n", [(0, 17, 3)]),
    ("ruff==0.17.3\n", [(0, 17, 3)]),
    ("ruff==0.17.3", [(0, 17, 3)]),
    ("    # via ruff==0.1.0\n# ruff==0.2.0\n", []),
    ("ruff-lsp==1.0.0\nruffus==2.8.4\n", []),
    ("ruff==0.17.3rc1\n", []),
    ("ruff==0.17.3\nruff==0.15.22\n", [(0, 17, 3), (0, 15, 22)]),
])
def test_pin_parser(text, expected):
    assert _pins(text) == expected


def test_mismatch_names_both_versions_and_the_fix():
    msg = _mismatch((0, 15), (0, 17, 3))
    assert msg is not None
    assert "0.15" in msg
    assert "ruff==0.17.3" in msg
    assert "S144-Q-239" in msg


@pytest.mark.parametrize("running", [(0, 17), [0, 17]])
def test_same_minor_is_not_a_mismatch(running):
    assert _mismatch(running, (0, 17, 3)) is None


@pytest.mark.parametrize("running", [(0, 16), (0, 18), (1, 17)])
def test_other_minor_or_major_is_a_mismatch(running):
    assert _mismatch(running, (0, 17, 3)) is not None
