# arch: s182 - the supervisor never probes cmdkey; cross-machine dispatch is retired (ADR-011, d026) | section=tests | frozen=no
"""Auditor proposal l01 (20261206-030029): cross-machine dispatch is retired.

``Supervisor().cross_machine_enabled`` is False without any cmdkey probe, the
startup path never calls ``smb_credential_present``, and an agent-2 push op is
refused unconditionally in ``_dispatch_loop``. s202: the probe and its target
constant had no caller left, so both are gone and no code may name them again.
"""
from __future__ import annotations

import ast
import inspect
import textwrap

import pytest

import agents._supervisor_common as common_mod
import agents.supervisor as sup_mod
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_RETIRED = ("smb_credential_present", "SMB_TARGET")
_THIS = "tests/test_supervisor_cross_machine_retired_d026_s182.py"


def _calls(fn) -> set[str]:
    tree = ast.parse(textwrap.dedent(inspect.getsource(fn)))
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            names.add(f.id if isinstance(f, ast.Name) else getattr(f, "attr", ""))
    return names


def test_cross_machine_disabled_by_default_without_a_probe():
    sup = sup_mod.Supervisor()
    assert sup.cross_machine_enabled is False


def test_startup_does_not_probe_cmdkey():
    assert "smb_credential_present" not in _calls(sup_mod.Supervisor.start)


def test_dispatch_refuses_agent2_push_unconditionally():
    src = inspect.getsource(sup_mod.Supervisor._dispatch_loop)
    assert "cross_machine_enabled" not in src
    assert "cross-machine push retired" in src


@pytest.mark.parametrize("name", _RETIRED)
def test_the_dead_export_is_gone(name):
    assert not hasattr(common_mod, name)
    assert not hasattr(sup_mod, name)
    assert name not in sup_mod.__all__


def test_no_code_names_the_dead_export():
    """A half removal (2026-12-20) left one reader and stopped the supervisor
    from importing; a name in any Python file would do that again."""
    scanned, hits = 0, []
    for path in repo_files():
        rel = relative_posix(path)
        if rel == _THIS:
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        hits += [f"{rel}: {name}" for name in _RETIRED if name in text]
    assert (REPO_ROOT / _THIS).is_file()
    assert scanned > 500, f"walk collapsed: {scanned} files scanned"
    assert hits == []
