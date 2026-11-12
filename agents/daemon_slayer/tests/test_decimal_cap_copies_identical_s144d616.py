"""S144-D-616 - the per-module ``_decimal_past_int_cap`` copies never drift.

S144-D-613 gave each of 17 DS level-leaf modules (19 since S144-D-617) its own local copy of
``_decimal_past_int_cap`` (the registries stay import-pure, so there is no
shared helper), and S144-D-615 had to change all 17 in step. Nothing pinned
that: a fix landing in 16 copies would leave one leaf hanging while every
leaf test that does not reach that module stays green. This guard reads the
package AST and asserts:

* every module holding a S144-D-613 leaf defines the helper, and no other
  module does;
* every copy is the same code (AST-equal, docstring included);
* every copy's module binds ``_INT_DIGITS_CAP`` to
  ``sys.int_info.default_max_str_digits`` at module level.
"""

from __future__ import annotations

import ast
from pathlib import Path

from agents.daemon_slayer.tests.test_level_huge_decimal_s144d613 import LEAVES

_PKG = Path(__file__).resolve().parents[1]
_NAME = "_decimal_past_int_cap"


def _leaf_modules() -> set[str]:
    mods = set()
    for fn in LEAVES.values():
        mod = getattr(fn, "__module__", "")
        if mod.startswith("agents.daemon_slayer.") and ".tests." not in mod:
            mods.add(mod.rsplit(".", 1)[-1])
    # The two LEAVES entries that are not module functions (a bound method,
    # a lambda over ``stacks_at_level``) live in these modules.
    mods.update({"_passive_as_lock_overrides", "_rune_health_grants"})
    return mods


def _copies() -> dict[str, ast.FunctionDef]:
    out = {}
    for path in sorted(_PKG.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in tree.body:
            if isinstance(node, ast.FunctionDef) and node.name == _NAME:
                out[path.stem] = node
    return out


def _cap_bound(path: Path) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    want = "sys.int_info.default_max_str_digits"
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == "_INT_DIGITS_CAP"
            and ast.unparse(node.value) == want
        ):
            return True
    return False


def test_helper_lives_in_exactly_the_leaf_modules():
    leaf_mods = _leaf_modules()
    assert len(leaf_mods) == 19, sorted(leaf_mods)
    assert set(_copies()) == leaf_mods


def test_every_copy_is_the_same_code():
    dumps = {mod: ast.dump(fn) for mod, fn in _copies().items()}
    assert len(dumps) == 19
    first = next(iter(dumps.values()))
    drifted = sorted(mod for mod, d in dumps.items() if d != first)
    assert drifted == [], drifted


def test_every_copy_reads_the_int_string_cap():
    missing = sorted(
        mod for mod in _copies() if not _cap_bound(_PKG / f"{mod}.py")
    )
    assert missing == [], missing


def test_drift_is_detected():
    """The equality check is not vacuous: one changed constant is caught."""
    copies = _copies()
    mod = min(copies)  # S144-D-620: FURB192 ratchet
    tree = ast.parse(ast.unparse(copies[mod]))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == "inf":
            node.value = "nan"
            break
    else:
        raise AssertionError("no 'inf' constant in the helper")
    other = ast.parse(ast.unparse(copies[sorted(copies)[1]])).body[0]
    assert ast.dump(tree.body[0]) != ast.dump(other)
