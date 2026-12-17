"""core/coach_trace.py says who calls record_enemy_target (S144-P-1213).

The DSV5 comp-conditioned enemy max-HP seam (RC_COMP_HP_LEAN, LEDGER 592)
added ``coach_trace.record_enemy_target`` as its "deterministic-verification
plumb": a ``kind: enemy_target`` trace record carrying base vs applied max HP,
``hp_scale`` and ``tanky_count``. Its docstring said the record lets "a test -
or the ops trace tab - confirm exactly which modifier was applied", and
docs/LIVE_GAME_GATED_SYNC.md tells a live eyeball to inspect the modifier
through it.

Measured at the lane base: the commit that added it never wired it into
``coach_integration/enemy_stats.py`` (where ``hp_scale`` is applied), and no
production module has referenced the name since, so a live run writes no
``enemy_target`` record and the ops trace tab has none to show. Only tests
call it. The applied modifier IS readable on the ``EnemyStats`` that
``compute_enemy_stats`` returns.

These tests pin the docstring's account of its callers to the set of
production modules that reference ``record_enemy_target`` (derived from the
tracked tree, so the day a caller lands the docstring has to name it), and
pin the fields the docstring points a reader at instead.
"""
from __future__ import annotations

import ast
import dataclasses

from coach_integration import enemy_stats
from core import coach_trace
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_NAME = "record_enemy_target"
_OWNER_REL = "core/coach_trace.py"
_NO_CALLER = "No production code calls it"
_OLD_CLAIM = "or the ops trace tab"
_POINTED_FIELDS = ("hp_scale", "tanky_count", "max_hp")


def _is_test_path(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel


def _production_callers() -> list[str]:
    """Non-test modules that reference the name, plus the owner module when it
    calls the function itself (its own def does not count)."""
    callers = []
    scanned = 0
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if _is_test_path(rel):
            continue
        scanned += 1
        text = path.read_text(encoding="utf-8", errors="replace")
        if _NAME not in text:
            continue
        if rel != _OWNER_REL:
            callers.append(rel)
            continue
        for node in ast.walk(ast.parse(text)):
            func = node.func if isinstance(node, ast.Call) else None
            if (isinstance(func, ast.Name) and func.id == _NAME) or (
                    isinstance(func, ast.Attribute) and func.attr == _NAME):
                callers.append(rel)
                break
    # Anchor: an empty walk would read as "no caller" and pass vacuously.
    assert scanned > 500, scanned
    return sorted(set(callers))


def _docstring_problems(doc: str, callers: list[str]) -> list[str]:
    """What the docstring gets wrong about who calls the function."""
    flat = " ".join(doc.split())
    problems = []
    if callers:
        problems += [f"caller {c} not named in the docstring" for c in callers
                     if c not in flat]
        if _NO_CALLER in flat:
            problems.append(f"docstring says {_NO_CALLER!r} but {callers} call it")
    else:
        if _NO_CALLER not in flat:
            problems.append(f"docstring does not say {_NO_CALLER!r}")
        if _OLD_CLAIM in flat:
            problems.append(f"docstring still offers the trace tab ({_OLD_CLAIM!r})"
                            " with no record ever written")
    return problems


def test_the_docstring_says_who_calls_record_enemy_target():
    callers = _production_callers()
    problems = _docstring_problems(coach_trace.record_enemy_target.__doc__ or "",
                                   callers)
    assert not problems, problems


def test_the_fields_the_docstring_points_at_exist_on_enemy_stats():
    flat = " ".join((coach_trace.record_enemy_target.__doc__ or "").split())
    names = {f.name for f in dataclasses.fields(enemy_stats.EnemyStats)}
    for field in _POINTED_FIELDS:
        assert field in names, field
        assert f"``{field}``" in flat, field
    assert "compute_enemy_stats" in flat
    assert callable(enemy_stats.compute_enemy_stats)


def test_the_seam_reports_its_modifier_without_the_trace():
    """The docstring's alternative is real: compute_enemy_stats itself hands
    back the applied scale and tank count with the seam on."""
    comp = ["Malphite", "Ornn", "Sion"]
    on = enemy_stats.compute_enemy_stats("sr", level=11, enemy_champions=comp,
                                         comp_hp_lean=True)
    off = enemy_stats.compute_enemy_stats("sr", level=11, comp_hp_lean=False)
    assert off.hp_scale == 1.0
    assert on.tanky_count >= 2
    assert on.hp_scale > 1.0
    assert on.max_hp > off.max_hp


def test_positive_control_the_checker_flags_both_wrong_shapes():
    old_doc = ("Recording base_max_hp lets a test - or the ops trace tab - "
               "confirm exactly which modifier was applied for a given comp.")
    flagged = _docstring_problems(old_doc, [])
    assert any(_NO_CALLER in p for p in flagged), flagged
    assert any(_OLD_CLAIM in p for p in flagged), flagged

    new_doc = coach_trace.record_enemy_target.__doc__ or ""
    # A module the new docstring does not name (it does name enemy_stats.py,
    # as the place the call was never wired).
    fake = ["dashboard/_liveclient.py"]
    assert fake[0] not in new_doc
    flagged = _docstring_problems(new_doc, fake)
    assert any("not named" in p for p in flagged), flagged
    assert any(_NO_CALLER in p for p in flagged), flagged
    named = new_doc.replace(_NO_CALLER, "") + " " + fake[0]
    assert _docstring_problems(named, fake) == []
