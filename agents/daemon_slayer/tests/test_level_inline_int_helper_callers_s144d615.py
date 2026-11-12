"""S144-D-615 (b) - an inline ``int(level)`` helper only ever sees a coerced level.

Audit (cycle 1072, HEAD 79223f8c5): seven private DS value helpers index a
per-level tuple with a bare ``int(level)`` (no ``try``), and ``mana_sim._empty``
builds its result with one, so a raw level - NaN, +-inf, junk text, a huge
Decimal - would raise or hang there. Every in-package caller passes a level its
own function first bound through one of the S144-D-613 level leaves
(``_level_int`` / ``_clamp_level`` / ``_coerce_level``), so no raw level
reaches them today and no helper needed a change.

This guard keeps it that way, from the AST, not from prose:

* the set of inline helpers is pinned, so a new one fails until its callers are
  audited and it is added here;
* every call of one passes, as its level argument, an int literal or a local
  name (``int()`` of one allowed) whose every binding in the calling function
  is a call to a level leaf that ``test_level_huge_decimal_s144d613.LEAVES``
  covers, bound at the function's top level before the call;
* a helper is never referenced except as a direct call, and never called
  from module level or a lambda with anything but an int literal;
* each helper has at least one checked call, so an empty scan cannot pass.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from agents.daemon_slayer.tests.test_level_huge_decimal_s144d613 import LEAVES

_PKG = Path(__file__).resolve().parents[1]
_PKG_DOTTED = "agents.daemon_slayer."

INLINE_HELPERS = frozenset({
    ("_passive_health_overrides", "_hp_per_stack_at_level"),
    ("_passive_health_overrides", "_stacks_at_level"),
    ("_passive_mitigation_overrides", "_value_at_level"),
    ("_passive_resist_overrides", "_value_at_level"),
    ("_passive_revive_overrides", "_fraction_at_level"),
    ("_passive_revive_overrides", "_egg_value_at_level"),
    ("_rune_flat_mitigation", "_value_at_level"),
    ("mana_sim", "_empty"),
})

_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _safe_coercers() -> frozenset[tuple[str, str]]:
    """The (module, name) of every module-level leaf the S144-D-613 test pins."""
    out = set()
    for fn in LEAVES.values():
        qual = getattr(fn, "__qualname__", "")
        if "." in qual or "<lambda>" in qual:
            continue
        out.add((fn.__module__.rsplit(".", 1)[-1], fn.__name__))
    return frozenset(out)


def _modules() -> dict[str, ast.Module]:
    return {
        p.stem: ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        for p in sorted(_PKG.glob("*.py"))
    }


def _is_level_name(name: str) -> bool:
    return name in ("level", "lvl") or name.endswith("_level")


def _is_int_of(node: ast.AST, name: str) -> bool:
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "int"
        and len(node.args) == 1
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == name
    )


def _unguarded_int_lines(fn: ast.AST, name: str) -> list[int]:
    """Lines where ``int(<name>)`` runs outside every ``try`` body in ``fn``."""
    guarded: set[int] = set()
    for node in ast.walk(fn):
        if isinstance(node, ast.Try):
            for stmt in node.body:
                guarded.update(id(n) for n in ast.walk(stmt))
    return sorted(
        n.lineno for n in ast.walk(fn)
        if _is_int_of(n, name) and id(n) not in guarded
    )


def _stored_names(fn: ast.AST) -> set[str]:
    """Every name ``fn`` (or anything nested in it) binds."""
    out = set()
    for n in ast.walk(fn):
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
            out.add(n.id)
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            if n is not fn:
                out.add(n.name)
        elif isinstance(n, (ast.Import, ast.ImportFrom)):
            out.update((a.asname or a.name).split(".")[0] for a in n.names)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
    return out


def _bound_by_safe_leaf(
    name: str, fn: ast.AST, names, safe, before_line: int
) -> bool:
    """Every store of ``name`` in ``fn`` is ``name = <safe leaf>(...)``, and one
    such store is a top-level statement of ``fn`` before ``before_line``.

    A store of any other shape (augmented, loop or ``with`` target, walrus,
    tuple unpacking, a non-leaf call) fails, as does a binding only inside a
    branch, or a leaf name ``fn`` itself rebinds.
    """
    if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return False
    local = _stored_names(fn)
    stores = sum(
        1 for n in ast.walk(fn)
        if isinstance(n, ast.Name) and n.id == name
        and isinstance(n.ctx, ast.Store)
    )

    def _safe_assign(node: ast.AST) -> bool:
        return (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id == name
            and isinstance(node.value, ast.Call)
            and isinstance(node.value.func, ast.Name)
            and node.value.func.id not in local
            and names.get(node.value.func.id) in safe
        )

    good = sum(1 for n in ast.walk(fn) if _safe_assign(n))
    dominating = [n.lineno for n in fn.body if _safe_assign(n)]
    return (
        good > 0 and good == stores
        and bool(dominating) and min(dominating) < before_line
    )


def _resolve(mod: str, tree: ast.Module) -> dict[str, tuple[str, str]]:
    """Name -> (defining module, name): own defs, package imports; a name the
    module also assigns resolves to nothing safe."""
    names = {
        n.name: (mod, n.name) for n in tree.body if isinstance(n, ast.FunctionDef)
    }
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or not node.module:
            continue
        if node.level == 1:
            src = node.module
        elif node.level == 0 and node.module.startswith(_PKG_DOTTED):
            src = node.module[len(_PKG_DOTTED):]
        else:
            continue
        for alias in node.names:
            names[alias.asname or alias.name] = (src.split(".")[-1], alias.name)
    for node in tree.body:
        for n in ast.walk(node) if isinstance(
            node, (ast.Assign, ast.AnnAssign, ast.AugAssign)
        ) else ():
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                names[n.id] = (mod, f"<assigned {n.id}>")
    return names


def find_inline_helpers(mods: dict[str, ast.Module], safe) -> dict:
    """Module-level functions that ``int()`` a RAW level parameter.

    -> {(module, function): parameter}. The S144-D-613 leaves themselves are
    excluded (their own tests cover them), and so is a function that first
    rebinds the parameter through one.
    """
    found = {}
    for mod, tree in mods.items():
        names = _resolve(mod, tree)
        for node in tree.body:
            if not isinstance(node, ast.FunctionDef) or (mod, node.name) in safe:
                continue
            a = node.args
            for p in [x.arg for x in a.posonlyargs + a.args + a.kwonlyargs]:
                if not _is_level_name(p):
                    continue
                lines = _unguarded_int_lines(node, p)
                if lines and not _bound_by_safe_leaf(p, node, names, safe, lines[0]):
                    found[(mod, node.name)] = p
    return found


def _arg_is_coerced(
    arg: ast.AST, call: ast.Call, scope: ast.AST, names, safe
) -> bool:
    """An int literal, or a name (``int()`` of one allowed) a safe leaf bound."""
    if (
        isinstance(arg, ast.Call)
        and isinstance(arg.func, ast.Name)
        and arg.func.id == "int"
        and len(arg.args) == 1
        and not arg.keywords
    ):
        arg = arg.args[0]
    if isinstance(arg, ast.Constant) and type(arg.value) is int:
        return True
    if not isinstance(arg, ast.Name):
        return False
    return _bound_by_safe_leaf(arg.id, scope, names, safe, call.lineno)


def _param_list(mods, target) -> list[str]:
    mod, fname = target
    for node in mods[mod].body:
        if isinstance(node, ast.FunctionDef) and node.name == fname:
            a = node.args
            return [x.arg for x in a.posonlyargs + a.args]
    raise AssertionError(f"helper {target} not found")


def scan(mods: dict[str, ast.Module], helpers: dict, safe):
    """(bad sites, checked-call count per helper). ``helpers``: helper -> param."""
    params_of = {h: _param_list(mods, h) for h in helpers}
    helper_names = {fname for _m, fname in helpers}
    bad, seen = [], dict.fromkeys(helpers, 0)
    for mod, tree in mods.items():
        names = _resolve(mod, tree)
        parent: dict[int, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parent[id(child)] = node

        def _scope(node, parent=parent):
            cur = parent.get(id(node))
            while cur is not None and not isinstance(cur, _SCOPES):
                cur = parent.get(id(cur))
            return cur

        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr in helper_names:
                bad.append((mod, "?", node.lineno, "attribute reference"))
                continue
            if not (isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)):
                continue
            target = names.get(node.id)
            if target not in helpers:
                continue
            call = parent.get(id(node))
            scope = _scope(node)
            where = getattr(scope, "name", "<module>" if scope is None else "<lambda>")
            if not (isinstance(call, ast.Call) and call.func is node):
                bad.append((mod, where, node.lineno, "referenced as a value"))
                continue
            if (mod, where) == target:
                continue
            arg = None
            for kw in call.keywords:
                if kw.arg == helpers[target]:
                    arg = kw.value
            idx = params_of[target].index(helpers[target])
            if arg is None and idx < len(call.args):
                arg = call.args[idx]
            if arg is None or not _arg_is_coerced(arg, call, scope, names, safe):
                bad.append((mod, where, call.lineno,
                            ast.unparse(arg) if arg is not None else "missing"))
            else:
                seen[target] += 1
    return bad, seen


def _helpers() -> dict:
    return find_inline_helpers(_modules(), _safe_coercers())


def test_safe_coercer_set_is_derived_and_nonempty():
    safe = _safe_coercers()
    assert ("_passive_damage_overrides", "_level_int") in safe
    assert ("_rune_flat_mitigation", "_clamp_level") in safe
    assert len(safe) >= 10


def test_inline_int_level_helpers_are_the_audited_set():
    """A new bare ``int(level)`` helper fails here until its callers are audited."""
    assert set(_helpers()) == set(INLINE_HELPERS)


def test_every_caller_passes_a_coerced_level():
    bad, seen = scan(_modules(), _helpers(), _safe_coercers())
    assert bad == []
    assert all(n > 0 for n in seen.values()), seen


_RAW = '''
from ._passive_resist_overrides import _value_at_level
from ._passive_damage_overrides import _level_int
from agents.daemon_slayer._passive_mitigation_overrides import _value_at_level as _abs_v


def raw_param(level):
    return _value_at_level((1.0,), level, True)


def raw_expr(level):
    return _value_at_level((1.0,), level + 1, True)


def rebound(level):
    lvl = _level_int(level)
    lvl = level
    return _value_at_level((1.0,), lvl, True)


def unsafe_coercer(level):
    lvl = int(level)
    return _value_at_level((1.0,), lvl, True)


def augmented(level):
    lvl = _level_int(level)
    lvl += 1
    return _value_at_level((1.0,), lvl, True)


def keyword(level):
    return _value_at_level((1.0,), level=level, level_scaled=True)


def branch_only(level, x):
    if x:
        level = _level_int(level)
    return _value_at_level((1.0,), level, True)


def after_call(level):
    out = _value_at_level((1.0,), level, True)
    level = _level_int(level)
    return out


def walrus(level):
    lvl = _level_int(level)
    if (lvl := level):
        pass
    return _value_at_level((1.0,), lvl, True)


def absolute_import(level):
    return _abs_v((1.0,), level, True)


def local_alias(level):
    f = _value_at_level
    return f((1.0,), _level_int(level), True)


def shadowed_leaf(level):
    _level_int = float
    lvl = _level_int(level)
    return _value_at_level((1.0,), lvl, True)


def lambda_reuse(level):
    level = _level_int(level)
    g = lambda level: _value_at_level((1.0,), level, True)  # noqa: E731
    return g(level)


top_lambda = lambda level: _value_at_level((1.0,), level, True)  # noqa: E731
MODULE_LEVEL = _value_at_level((1.0,), LEVEL, True)


def good(level):
    lvl = _level_int(level)
    return _value_at_level((1.0,), lvl, True) + _value_at_level((1.0,), 3, True)


def good_param(level):
    level = _level_int(level)
    return _value_at_level((1.0,), int(level), True)
'''

_BAD_CALLERS = ["raw_param", "raw_expr", "rebound", "unsafe_coercer",
                "augmented", "keyword", "branch_only", "after_call", "walrus",
                "absolute_import", "local_alias", "shadowed_leaf",
                "<lambda>", "<module>"]


def _fixture_scan():
    mods = _modules()
    mods["_fixture_raw"] = ast.parse(_RAW)
    bad, _seen = scan(mods, _helpers(), _safe_coercers())
    return [b for b in bad if b[0] == "_fixture_raw"]


@pytest.mark.parametrize("caller", _BAD_CALLERS)
def test_scanner_flags_each_raw_level_shape(caller):
    """The guard is not vacuous: each uncoerced shape is reported."""
    bad = _fixture_scan()
    assert [b for b in bad if b[1] == caller], bad


def test_lambda_reuse_is_flagged_inside_its_lambda():
    """The coerced outer ``level`` does not cover the lambda's own ``level``."""
    bad = _fixture_scan()
    lines = {b[2] for b in bad if b[1] == "<lambda>"}
    assert len(lines) == 2, bad  # lambda_reuse's and the module-level one


def test_scanner_accepts_the_coerced_shapes():
    bad = _fixture_scan()
    assert not [b for b in bad if b[1] in ("good", "good_param")], bad


def test_finder_flags_a_new_bare_int_helper_but_not_a_guarded_one():
    src = (
        "from ._passive_damage_overrides import _level_int\n"
        "\n"
        "def bare(val, level):\n"
        "    return val[int(level) - 1]\n"
        "\n"
        "def bare_named(val, champ_level):\n"
        "    return val[int(champ_level) - 1]\n"
        "\n"
        "def guarded(val, level):\n"
        "    try:\n"
        "        return val[int(level) - 1]\n"
        "    except Exception:\n"
        "        return 0.0\n"
        "\n"
        "def rebound_first(val, level):\n"
        "    level = _level_int(level)\n"
        "    return val[int(level) - 1]\n"
        "\n"
        "def rebound_late(val, level):\n"
        "    x = val[int(level) - 1]\n"
        "    level = _level_int(level)\n"
        "    return x\n"
    )
    found = find_inline_helpers({"_fixture": ast.parse(src)}, _safe_coercers())
    assert found == {
        ("_fixture", "bare"): "level",
        ("_fixture", "bare_named"): "champ_level",
        ("_fixture", "rebound_late"): "level",
    }
