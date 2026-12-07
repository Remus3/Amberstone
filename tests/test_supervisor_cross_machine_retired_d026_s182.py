# arch: s182 - the supervisor never probes cmdkey; cross-machine dispatch is retired (ADR-011, d026) | section=tests | frozen=no
"""Auditor proposal l01 (20261206-030029): cross-machine dispatch is retired.

``Supervisor().cross_machine_enabled`` is False without any cmdkey probe, the
startup path never calls ``smb_credential_present``, and an agent-2 push op is
refused unconditionally in ``_dispatch_loop``.
"""
from __future__ import annotations

import ast
import inspect
import textwrap

import agents.supervisor as sup_mod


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
