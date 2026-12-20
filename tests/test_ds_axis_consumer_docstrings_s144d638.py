"""S144-D-638..641: DS scorer docstrings name the modules that really read them.

Eleven per-champion axis scorers said they were "inert until a caller invokes"
their route and that a live surface was "the separate Phase-D step", long after
dashboard and core modules called them in process. Two neighbours had the same
drift: ``core/ds_capability_gap.py`` and ``mana_sim.py``. The reader sets here
come from the AST of every tracked production module, so wiring or unwiring a
reader turns the matching docstring red.
"""
from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

import pytest

from tests._repo_walk import relative_posix, repo_files

_ROOT = Path(__file__).resolve().parent.parent
_ENGINE = "agents/daemon_slayer"

_AXES = (
    "allyamp", "antitank", "cc_output", "extendedduel", "mobility", "objdamage",
    "scaling", "sustain", "threatrange", "waveclear", "zonecontrol",
)
# function -> the module that defines it; its own route table is not a reader
_DEFINED_IN = {f"compute_{axis}": f"{_ENGINE}/{axis}.py" for axis in _AXES} | {
    "build_capability_gap": "core/ds_capability_gap.py",
    "compute_mana_bounded_combo": f"{_ENGINE}/mana_sim.py",
    "ally_flat_hp_grant": f"{_ENGINE}/_passive_ally_grant_overrides.py",
}
_STALE = re.compile(
    r"inert until|default inert|Phase-D (?:step|consumer reads)|no surface yet"
    r"|NOT wired into any live scorer"
)


def _is_production(rel: str) -> bool:
    return not (rel.startswith(("tools/", "ops/audit/")) or "tests/" in rel or rel == f"{_ENGINE}/server.py")


@functools.cache
def _readers() -> dict[str, frozenset[str]]:
    """Function -> the production modules whose code calls it (prose is not code)."""
    out: dict[str, set[str]] = {name: set() for name in _DEFINED_IN}
    for path in repo_files():
        rel = relative_posix(path)
        if not _is_production(rel):
            continue
        source = path.read_text(encoding="utf-8-sig")
        if not any(name in source for name in _DEFINED_IN):
            continue
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, ast.Call):
                continue
            called = getattr(node.func, "attr", None) or getattr(node.func, "id", None)
            if called in out and rel != _DEFINED_IN[called]:
                out[called].add(rel)
    return {name: frozenset(found) for name, found in out.items()}


def _doc(rel: str) -> str:
    tree = ast.parse((_ROOT / rel).read_text(encoding="utf-8"))
    return " ".join((ast.get_docstring(tree) or "").split())


def _named(rel: str, lead: str) -> set[str]:
    clauses = re.findall(re.escape(lead) + r" ((?:``[\w/]+\.py``(?:, | and )?)+)", _doc(rel))
    assert len(clauses) == 1, (rel, clauses)
    return set(re.findall(r"``([\w/]+\.py)``", clauses[0]))


@pytest.mark.parametrize("axis", _AXES)
def test_axis_docstring_names_exactly_its_in_process_readers(axis: str) -> None:
    readers = _readers()[f"compute_{axis}"]
    assert readers, axis
    assert _named(f"{_ENGINE}/{axis}.py", "Read in process by") == readers


@pytest.mark.parametrize(
    "rel", [*(f"{_ENGINE}/{axis}.py" for axis in _AXES), f"{_ENGINE}/mana_sim.py", "core/ds_capability_gap.py"],
)
def test_no_read_module_calls_itself_unread(rel: str) -> None:
    assert _STALE.findall(_doc(rel)) == []


def test_capability_gap_docstring_names_its_callers() -> None:
    readers = _readers()["build_capability_gap"]
    assert readers
    assert _named("core/ds_capability_gap.py", "Called by") == readers


def test_mana_sim_docstring_names_its_readers() -> None:
    readers = _readers()["compute_mana_bounded_combo"]
    assert readers
    assert _named(f"{_ENGINE}/mana_sim.py", "Read in process by") == readers


def test_allyamp_names_the_one_feeder_of_the_flat_hp_seam() -> None:
    assert _readers()["ally_flat_hp_grant"] == {f"{_ENGINE}/dsp_live_consumers.py"}
    assert (
        "fed only by ``dsp_live_consumers.ally_protected_ehp`` (the ``/ally-protected-ehp`` route)"
        in _doc(f"{_ENGINE}/allyamp.py")
    )
