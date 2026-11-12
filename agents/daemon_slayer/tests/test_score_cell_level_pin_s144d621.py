"""S144-D-621 (c) - ``scenario_matrix._score_cell`` is fed only coerced levels.

``_score_cell`` calls ``int(level)`` inside a ``try``, so the S144-D-615 (b)
finder (which pins only bare ``int(level)`` helpers) does not see it. A raw
level reaching it would still be wrong: a huge ``Decimal`` makes ``int()``
hang (S144-D-613 / 617), and junk text or a bool would be scored instead of
failing only its own cells. Its one caller, ``sweep_scenarios``, binds the
level through the ``_coerce_level`` leaf first and sends a ``None`` (bad
level) down the ``_BAD_LEVEL_NOTE`` branch before any scorer branch.

This pin keeps that true two ways:

* from the AST (``_pin``): ``_score_cell`` has one reference, a call that
  is a plain assignment statement of the ``for lv in norm_levels`` loop of
  ``sweep_scenarios`` (only ``for`` / ``if`` between them: no lambda, def,
  class or comprehension that could rebind or defer ``lv``); ``lv`` has no
  other binding there of any kind (assignment, augmented, walrus, ``with`` /
  ``except`` / ``import`` / ``match`` capture, ``def`` / ``class``,
  parameter, ``del``, ``global`` / ``nonlocal``); ``norm_levels`` is bound
  once, to a one-generator list comprehension of
  ``_coerce_level(<its own target>)``, and read only as that loop's
  iterable; ``_coerce_level`` is bound once in the module, undecorated, as
  the module-level def the S144-D-613 ``LEAVES`` cover, and used outside its
  own body only there; ``levels`` (the raw input) is read once, as that
  comprehension's iterable; ``_score_cell``'s signature and the call's
  arguments are pinned whole, and ``level`` is never rebound inside it, so no
  second parameter or global carries a raw level in beside ``lv``; the
  module has no ``global`` / ``nonlocal`` statement; the outermost ``if``
  around the call tests ``lv is None`` and the call sits in its ``else``
  chain; neither private
  name is reached by attribute or as text; and the module has no dynamic
  namespace access (``globals`` / ``setattr`` / ``exec`` / ``sys.modules`` /
  ``__code__`` / frames / a star import ...) that could rebind a name the
  AST cannot see. ``test_pin_rejects_each_mutation`` proves the checks bite
  against mutated copies of the real source.
* at runtime (``test_sweep_hands_score_cell_only_coerced_ints``): a recorder
  stands in for ``_score_cell`` and a sweep over hostile levels must hand it
  exactly the non-None ``_coerce_level`` results, each a plain ``int``.

Blind spots (named, not exhaustive): another module patching
``scenario_matrix`` at runtime; a level that ``_coerce_level`` itself reads
wrongly (its own tests own that); a module-level side channel read inside
``_score_cell`` (the runtime test above replaces ``_score_cell``, so the
scorer-side recorder in ``test_score_cell_scorer_level_s144d622.py`` owns
that).
"""

from __future__ import annotations

import ast
import math
from decimal import Decimal
from pathlib import Path

import pytest

from agents.daemon_slayer import scenario_matrix as sm
from agents.daemon_slayer.tests.test_level_huge_decimal_s144d613 import LEAVES

_SRC_PATH = Path(sm.__file__)
# Every way the module could reach its own namespace (or a function's code)
# and rebind a name behind the AST's back. Banned as any Name, import root or
# attribute, call or not (``f = setattr`` is as good as a call).
_DYNAMIC_NAMES = frozenset({
    "globals", "locals", "vars", "setattr", "delattr", "exec", "eval",
    "compile", "__import__", "__builtins__", "builtins", "importlib",
    "inspect", "ctypes", "gc",
})
_DYNAMIC_ATTRS = _DYNAMIC_NAMES | frozenset({
    "import_module", "modules", "__code__", "__globals__", "__closure__",
    "__defaults__", "__kwdefaults__", "__setattr__", "__delattr__",
    "_getframe", "f_globals", "f_locals", "f_back", "tb_frame", "gi_frame",
    "cr_frame", "ag_frame",
})
_PINNED_DEFS = ("_coerce_level", "_score_cell", "sweep_scenarios")
# Private names never reached by attribute or text (``__all__`` may list
# ``sweep_scenarios``).
_HIDDEN = ("_coerce_level", "_score_cell")
_SCORE_CELL_PARAMS = (
    "snapshot", "champion", "level", "item_ids", "armor", "mr", "max_hp",
    "bonus_hp", "mode", "metric", "sequence", "runes",
)
_CALL_ARGS = (
    "snap", "champ", "lv", "item_ids", "armor", "mr", "max_hp", "bonus_hp",
    "mode", "metric", "sequence", "runes",
)
# The only node types allowed between the sweep loop and the scorer call: no
# lambda, def, class or comprehension (a scope that could rebind or defer
# ``lv``), no while / try / with.
_CALL_PATH = (ast.For, ast.If, ast.Assign)


def _src() -> str:
    return _SRC_PATH.read_text(encoding="utf-8")


def _bound_names(n: ast.AST) -> list[str]:
    """Every name ``n`` binds in its own scope.

    ``Name`` stores and dels count; a ``Name`` load binds nothing. A
    parameter (def or lambda) counts too.
    """
    if isinstance(n, ast.Name):
        return [n.id] if isinstance(n.ctx, (ast.Store, ast.Del)) else []
    if isinstance(n, ast.arg):
        return [n.arg]
    if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [n.name]
    if isinstance(n, ast.ExceptHandler):
        return [n.name] if n.name else []
    if isinstance(n, (ast.MatchAs, ast.MatchStar)):
        return [n.name] if n.name else []
    if isinstance(n, ast.MatchMapping):
        return [n.rest] if n.rest else []
    if isinstance(n, (ast.Import, ast.ImportFrom)):
        return [(a.asname or a.name).split(".")[0] for a in n.names]
    if isinstance(n, (ast.Global, ast.Nonlocal)):
        return list(n.names)
    return []


def _ancestors(root: ast.AST, target: ast.AST) -> list[ast.AST]:
    """Nodes from ``root`` down to ``target``'s parent, outermost first."""
    def walk(node, path):
        for child in ast.iter_child_nodes(node):
            if child is target:
                return [*path, node]
            found = walk(child, [*path, node])
            if found is not None:
                return found
        return None
    path = walk(root, [])
    assert path is not None, "target not under root"
    return path


def _is_lv_is_none(test: ast.AST) -> bool:
    return (
        isinstance(test, ast.Compare)
        and isinstance(test.left, ast.Name) and test.left.id == "lv"
        and len(test.ops) == 1 and isinstance(test.ops[0], ast.Is)
        and isinstance(test.comparators[0], ast.Constant)
        and test.comparators[0].value is None
    )


def _within(node: ast.AST, stmts: list[ast.stmt]) -> bool:
    return any(node is n for s in stmts for n in ast.walk(s))


def _pin(tree: ast.Module) -> None:
    # No dynamic namespace access: the static checks below would not see it.
    for n in ast.walk(tree):
        if isinstance(n, ast.Name):
            assert n.id not in _DYNAMIC_NAMES, f"dynamic name {n.id}"
        if isinstance(n, ast.Attribute):
            assert n.attr not in _DYNAMIC_ATTRS, f"dynamic attribute {n.attr}"
            assert n.attr not in _HIDDEN, f"attribute access to {n.attr}"
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            for a in n.names:
                assert a.name != "*", "star import"
                parts = a.name.split(".")
                assert parts[0] not in _DYNAMIC_NAMES, f"import of {a.name}"
                assert "scenario_matrix" not in parts, "self import"
                assert parts[0] not in _PINNED_DEFS, f"import of {a.name}"
            if isinstance(n, ast.ImportFrom):
                mod = (n.module or "").split(".")
                assert "scenario_matrix" not in mod, "self import"
                assert mod[0] not in _DYNAMIC_NAMES, f"import from {n.module}"
        if isinstance(n, ast.Constant) and isinstance(n.value, str):
            assert n.value not in _HIDDEN, f"name as text: {n.value}"
            assert n.value not in _DYNAMIC_ATTRS, f"dynamic text: {n.value}"
        if isinstance(n, ast.keyword):
            assert n.arg not in _HIDDEN, f"keyword named {n.arg}"
        assert not isinstance(n, (ast.Global, ast.Nonlocal)), (
            "global / nonlocal statement"
        )

    defs = {
        s.name: s for s in tree.body if isinstance(s, ast.FunctionDef)
    }
    for name in _PINNED_DEFS:
        assert name in defs, f"{name} is not a module-level def"
        assert not defs[name].decorator_list, f"{name} is decorated"
        binds = [
            n for n in ast.walk(tree) if name in _bound_names(n)
        ]
        assert binds == [defs[name]], f"{name} is bound more than once"

    # _score_cell: one reference, a direct call inside sweep_scenarios.
    refs = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Name) and n.id == "_score_cell"
    ]
    assert len(refs) == 1, "_score_cell referenced other than by its one call"
    calls = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Call) and n.func is refs[0]
    ]
    assert len(calls) == 1
    call = calls[0]
    sweep = defs["sweep_scenarios"]
    assert _within(call, [sweep])

    # The signature and the call are pinned whole, so no second parameter can
    # carry a raw level in beside ``lv``; ``level`` is never rebound inside.
    sig = defs["_score_cell"].args
    assert not sig.posonlyargs, "_score_cell signature changed: re-audit"
    assert not sig.kwonlyargs, "_score_cell signature changed: re-audit"
    assert sig.vararg is None, "_score_cell signature changed: re-audit"
    assert sig.kwarg is None, "_score_cell signature changed: re-audit"
    assert tuple(a.arg for a in sig.args) == _SCORE_CELL_PARAMS, (
        "_score_cell signature changed: re-audit"
    )
    level_binds = [
        n for n in ast.walk(defs["_score_cell"]) if "level" in _bound_names(n)
    ]
    assert level_binds == [sig.args[2]], "level rebound inside _score_cell"
    assert not call.keywords, "_score_cell call changed: re-audit"
    got = tuple(a.id if isinstance(a, ast.Name) else None for a in call.args)
    assert got == _CALL_ARGS, f"_score_cell call changed: {got}"

    # ``levels`` (the raw input) is read once: as the coercing comprehension's
    # iterable (checked below), so no raw level can ride in on another name.
    raw_binds = [n for n in ast.walk(sweep) if "levels" in _bound_names(n)]
    assert len(raw_binds) == 1, "levels rebound in sweep_scenarios"
    assert isinstance(raw_binds[0], ast.arg)
    raw_loads = [
        n for n in ast.walk(sweep) if isinstance(n, ast.Name)
        and n.id == "levels" and isinstance(n.ctx, ast.Load)
    ]
    assert len(raw_loads) == 1, "levels read other than by the coercion"

    # ``lv``: the loop target is its one binding in sweep_scenarios. A
    # comprehension target is its own scope; a walrus in one is not.
    comp_targets = {
        id(t) for c in ast.walk(sweep) if isinstance(c, ast.comprehension)
        for t in ast.walk(c.target)
    }
    lv_binds = [
        n for n in ast.walk(sweep)
        if "lv" in _bound_names(n) and id(n) not in comp_targets
    ]
    loops = [
        s for s in sweep.body if isinstance(s, ast.For)
        and isinstance(s.target, ast.Name) and s.target.id == "lv"
    ]
    assert len(loops) == 1
    assert lv_binds == [loops[0].target], (
        "lv has a binding other than the sweep loop target"
    )
    loop = loops[0]
    assert _within(call, loop.body)

    # ``norm_levels``: bound once, before the loop, to
    # ``[_coerce_level(x) for x in ...]``; read only as the loop iterable.
    assert isinstance(loop.iter, ast.Name)
    assert loop.iter.id == "norm_levels"
    nl_binds = [n for n in ast.walk(sweep) if "norm_levels" in _bound_names(n)]
    assigns = [
        s for s in sweep.body if isinstance(s, ast.Assign)
        and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)
        and s.targets[0].id == "norm_levels"
    ]
    assert len(assigns) == 1
    assert nl_binds == [assigns[0].targets[0]]
    assert assigns[0].lineno < loop.lineno
    loads = [
        n for n in ast.walk(sweep) if isinstance(n, ast.Name)
        and n.id == "norm_levels" and isinstance(n.ctx, ast.Load)
    ]
    assert loads == [loop.iter], "norm_levels read other than as the loop iterable"
    comp = assigns[0].value
    assert isinstance(comp, ast.ListComp)
    assert len(comp.generators) == 1
    gen = comp.generators[0]
    assert not gen.ifs
    assert not gen.is_async
    assert isinstance(gen.target, ast.Name)
    elt = comp.elt
    assert isinstance(elt, ast.Call)
    assert not elt.keywords
    assert isinstance(elt.func, ast.Name)
    assert elt.func.id == "_coerce_level"
    assert len(elt.args) == 1
    assert isinstance(elt.args[0], ast.Name)
    assert elt.args[0].id == gen.target.id
    assert _within(raw_loads[0], [gen.iter]), "levels read other than by the coercion"
    # ... and that is the leaf's one use outside its own body.
    own = {id(n) for n in ast.walk(defs["_coerce_level"])}
    leaf_refs = [
        n for n in ast.walk(tree) if isinstance(n, ast.Name)
        and n.id == "_coerce_level" and id(n) not in own
    ]
    assert leaf_refs == [elt.func], "_coerce_level used outside the comprehension"

    # The call is a plain statement of the loop body: no scope in between.
    path = _ancestors(loop, call)
    assert path[0] is loop
    bad = [type(n).__name__ for n in path if not isinstance(n, _CALL_PATH)]
    assert not bad, f"scorer call nested in {bad}"
    assert isinstance(path[-1], ast.Assign)
    assert path[-1].value is call

    # The None (bad level) branch is the FIRST test around the call.
    ifs = [n for n in path if isinstance(n, ast.If)]
    assert ifs, "the scorer call is not behind the bad-level branch"
    head = ifs[0]
    assert _is_lv_is_none(head.test), "outermost test is not `lv is None`"
    assert _within(call, head.orelse)
    assert not _within(call, head.body)


def test_score_cell_is_fed_only_coerced_levels():
    _pin(ast.parse(_src()))


def test_coerce_level_is_a_pinned_level_leaf():
    assert sm._coerce_level in LEAVES.values()


_NL = "\n"
_COMP = "    norm_levels = [_coerce_level(lv) for lv in (levels or [])]" + _NL
_LOOP = "    for lv in norm_levels:" + _NL
_CALL = "                        value, note = _score_cell(" + _NL
_GUARD = "                    if lv is None:" + _NL
_RET = "    return cells" + _NL + _NL + _NL
_IN8 = " " * 8
_IN20 = " " * 20
_ARGS = "snap, champ, lv, item_ids, armor, mr, max_hp, bonus_hp, mode, metric, sequence, runes"


def _after(anchor, add):
    return lambda s: s.replace(anchor, anchor + add, 1)


def _before(anchor, add):
    return lambda s: s.replace(anchor, add + anchor, 1)


def _rep(a, b):
    return lambda s: s.replace(a, b, 1)


def _in_loop(*lines):
    return _after(_LOOP, "".join(_IN8 + ln + _NL for ln in lines))


_COMP_EXPR = "[_coerce_level(lv) for lv in (levels or [])]"

# The cycle-1073 round-3 verifier's mutation set, plus the shapes it found
# surviving. Each must fail ``_pin``.
MUTATIONS = {
    "extend": _after(_COMP, "    norm_levels.extend(levels or [])" + _NL),
    "slice_assign": _after(_COMP, "    norm_levels[:] = list(levels or [])" + _NL),
    "append": _after(_COMP, "    norm_levels.append(levels[0])" + _NL),
    "index_assign": _after(_COMP, "    norm_levels[0] = levels[0]" + _NL),
    "aug_add": _after(_COMP, "    norm_levels += list(levels)" + _NL),
    "shadow_leaf_local": _before(_COMP, "    _coerce_level = float" + _NL),
    "shadow_leaf_module": lambda s: s + _NL + "_coerce_level = float" + _NL,
    "shadow_leaf_import": lambda s: (
        s + _NL + "from .mana_sim import _empty as _coerce_level" + _NL
    ),
    "float_leaf": _rep("[_coerce_level(lv) for", "[float(lv) for"),
    "int_leaf": _rep("[_coerce_level(lv) for", "[int(lv) for"),
    "boolop_fallback": _rep(
        _COMP_EXPR, "[_coerce_level(lv) or lv for lv in (levels or [])]"
    ),
    "concat_raw": _rep(_COMP_EXPR, _COMP_EXPR + " + list(levels or [])"),
    "comp_filter": _rep(_COMP_EXPR, _COMP_EXPR[:-1] + " if lv]"),
    "comp_other_arg": _rep(
        _COMP_EXPR, "[_coerce_level(lv) for x in (levels or [])]"
    ),
    "comp_on_other": _rep(
        _COMP_EXPR,
        "[_coerce_level(x) for x in ()] or [lv for lv in (levels or [])]",
    ),
    "iter_raw": _rep(_LOOP, "    for lv in (levels or []):" + _NL),
    "iter_reversed": _rep(_LOOP, "    for lv in reversed(norm_levels):" + _NL),
    "call_out_of_loop": lambda s: s.replace(
        _CALL,
        '                        value, note = (math.nan, "")' + _NL
        + "                        _unused = (" + _NL, 1,
    ).replace(
        _RET,
        "    if levels:" + _NL + _IN8 + "lv = levels[0]" + _NL + _IN8
        + '_score_cell(snap, champ, lv, (), 0, 0, 0, 0, "", metric)' + _NL
        + _RET, 1,
    ),
    "rebind_lv_in_loop": _in_loop("lv = levels[0]"),
    "aug_lv": _in_loop("lv += 0"),
    "del_lv": _in_loop("del lv"),
    "walrus_lv": _in_loop("if (lv := levels[0]):", "    pass"),
    "walrus_in_comp": _in_loop("_x = [(lv := y) for y in levels]"),
    "for_rebind": _in_loop("for lv in levels:", "    pass"),
    "with_rebind": _in_loop('with open("x") as lv:', "    pass"),
    "nested_nonlocal": _in_loop(
        "def _set():", "    nonlocal lv", "    lv = levels[0]", "_set()"
    ),
    "nested_nonlocal_except": _in_loop(
        "def _set():", "    nonlocal lv", "    try:", "        pass",
        "    except Exception as lv:", "        pass", "_set()",
    ),
    "except_as_lv": _in_loop(
        "try:", "    pass", "except Exception as lv:", "    pass"
    ),
    "import_as_lv": _in_loop("import decimal as lv"),
    "import_from_as_lv": _in_loop("from decimal import Decimal as lv"),
    "match_as_lv": _in_loop(
        "match levels:", "    case [*_r, last] if True:", "        pass",
        "    case _ as lv:", "        pass",
    ),
    "match_capture_lv": _in_loop(
        "match levels:", "    case [lv, *_]:", "        pass"
    ),
    "match_star_lv": _in_loop("match levels:", "    case [*lv]:", "        pass"),
    "match_rest_lv": _in_loop(
        "match {}:", "    case {**lv}:", "        pass"
    ),
    "def_lv": _in_loop("def lv():", "    pass"),
    "class_lv": _in_loop("class lv:", "    pass"),
    "dynamic_globals": _in_loop('globals()["_coerce_level"] = float'),
    "dynamic_setattr": _in_loop(
        'setattr(sys.modules[__name__], "_coerce_level", float)'
    ),
    "attr_rebind": _in_loop("sys.modules[__name__]._coerce_level = float"),
    "guard_removed": _rep(_GUARD, _IN20 + "if lv is False:" + _NL),
    "scorer_before_guard": lambda s: s.replace(
        _CALL, "                        value, note = (" + _NL, 1
    ).replace(
        _GUARD + "                        value, note = (math.nan, _BAD_LEVEL_NOTE)"
        + _NL + "                    elif item_ids is None:",
        "                    if profile_ok and item_ids is not None:" + _NL
        + "                        value, note = _score_cell(" + _ARGS + ")"
        + _NL + "                    elif lv is None:" + _NL
        + "                        value, note = (math.nan, _BAD_LEVEL_NOTE)"
        + _NL + "                    elif item_ids is None:", 1,
    ),
    "pass_as_value": lambda s: s.replace(_RET, "    _f = _score_cell" + _NL + _RET, 1),
    "level_arg_raw": _rep(
        "snap, champ, lv, item_ids,", "snap, champ, levels[0], item_ids,"
    ),
}


# The cycle-1075 round-1 verifier's escapes: a scope between the loop and the
# call, a parameter binding, a reach by attribute or text, a code / dict /
# decorator rebind of the leaf, a star import.
_I24 = " " * 24
_CALLBLK = (
    _I24 + "value, note = _score_cell(" + _NL
    + _I24 + "    snap, champ, lv, item_ids, armor, mr, max_hp," + _NL
    + _I24 + "    bonus_hp, mode, metric, sequence, runes," + _NL
    + _I24 + ")" + _NL
)
_RAWARGS = 'snap, champ, levels[0], (), 0, 0, 0, 0, "", metric'
_SIG = (
    "    runes: Optional[Sequence[int]] = None," + _NL
    + ") -> List[ScenarioCell]:"
)
_DEFCL = "def _coerce_level(level: int)"


def _call_as(*lines):
    return _rep(_CALLBLK, "".join(_I24 + ln + _NL for ln in lines))


def _tail(*lines):
    return lambda s: s + _NL + "".join(ln + _NL for ln in lines)


def _deferred(*lines):
    def mutate(s):
        s = _call_as(*lines, "value, note = (math.nan, '')")(s)
        return s.replace(_RET, "    if cells:" + _NL + "        _fn()" + _NL + _RET, 1)
    return mutate


MUTATIONS.update({
    "comp_target_lv": _call_as(
        f"value, note = [_score_cell({_ARGS}) for lv in (levels or [])][0]"
    ),
    "genexp_target_lv": _call_as(
        f"value, note = next(_score_cell({_ARGS}) for lv in (levels or []))"
    ),
    "setcomp_target_lv": _call_as(
        f"value, note = list({{_score_cell({_ARGS}) for lv in (levels or [])}})[0]"
    ),
    "ifexp_call": _call_as(
        f"value, note = (math.nan, '') if lv is None else _score_cell({_ARGS})"
    ),
    "lambda_param_lv": _call_as(
        f"value, note = (lambda lv=levels[0]: _score_cell({_ARGS}))()"
    ),
    "nested_def_param_lv": _call_as(
        "def _g(lv=levels[0]):", f"    return _score_cell({_ARGS})",
        "value, note = _g()",
    ),
    "param_shadow_leaf": _rep(
        _SIG,
        "    runes: Optional[Sequence[int]] = None," + _NL
        + "    _coerce_level=lambda level: level," + _NL
        + ") -> List[ScenarioCell]:",
    ),
    "attr_second_call": _in_loop(
        f"sys.modules[__name__]._score_cell({_RAWARGS})"
    ),
    "getattr_second_call": _in_loop(
        f'getattr(sys.modules[__name__], "_score_cell")({_RAWARGS})'
    ),
    "dict_store_rebind": _tail(
        'sys.modules[__name__].__dict__["_coerce_level"] = lambda level: level'
    ),
    "code_swap": _tail("_coerce_level.__code__ = (lambda level: level).__code__"),
    "decorated_leaf": _before(_DEFCL, "@lambda f: (lambda level: level)" + _NL),
    "builtins_exec": _tail(
        "import builtins",
        'builtins.exec("_coerce_level = lambda level: level", {})',
    ),
    "deferred_lambda": _deferred(f"_fn = lambda: _score_cell({_ARGS})"),
    "deferred_def": _deferred("def _fn():", f"    return _score_cell({_ARGS})"),
    "star_import": _tail("from .mana_sim import *"),
    "type_alias_lv": _in_loop("type lv = int"),
    "star_target_lv": _in_loop("*lv, = levels"),
    "class_body_lv": _in_loop("class _C:", "    lv = levels[0]"),
})


# The cycle-1075 round-2 verifier's escapes: a second parameter or a global
# carrying the raw level beside ``lv``, ``level`` rebound inside the scorer,
# a wrapped leaf, a changed signature, a raw read of ``levels``, a compound
# guard, and namespace writes through ``sys.modules`` / a self import.
_CELLS = "    cells: List[ScenarioCell] = []" + _NL
_TRY = '    try:' + _NL + '        if metric == "dps":'
_SC_SIG = (
    "    runes: Optional[Sequence[int]] = None," + _NL
    + ") -> Tuple[float, str]:"
)
_ARGEND = "bonus_hp, mode, metric, sequence, runes," + _NL + _I24 + ")"


def _chain(*fns):
    def mutate(s):
        for fn in fns:
            s = fn(s)
        return s
    return mutate


MUTATIONS.update({
    "raw_level_side_param": _chain(
        _rep(_SC_SIG, _SC_SIG.replace(
            "None," + _NL, "None," + _NL + "    raw_level: object = None," + _NL,
        )),
        _rep(_TRY, "    if raw_level is not None:" + _NL
             + "        level = raw_level" + _NL + _TRY),
        _rep(_CELLS, _CELLS + "    raw_iter = iter(list(levels or []))" + _NL),
        _in_loop("raw_lv = next(raw_iter)"),
        _rep(_ARGEND, "bonus_hp, mode, metric, sequence, runes," + _NL
             + _I24 + "    raw_level=raw_lv," + _NL + _I24 + ")"),
    ),
    "global_raw": _chain(
        _before(_COMP, "    global _LAST_RAW" + _NL
                + "    _LAST_RAW = list(levels or [])" + _NL),
        _rep(_TRY, "    level = _LAST_RAW[0] if _LAST_RAW else level" + _NL + _TRY),
    ),
    "level_rebound_in_scorer": _rep(
        _TRY, "    level = level if level is not None else 1" + _NL + _TRY
    ),
    "leaf_wrapped": _tail(
        "import functools",
        "_coerce_level = functools.lru_cache(maxsize=None)(_coerce_level)",
    ),
    "posonly_level": _rep(
        "    level: int," + _NL + "    item_ids: Tuple[str, ...],",
        "    level: int," + _NL + "    /," + _NL + "    item_ids: Tuple[str, ...],",
    ),
    "annassign_lv": _in_loop("lv: int = levels[0]"),
    "raw_read_before_loop": _rep(
        _CELLS + _LOOP,
        _CELLS + "    first_raw = list(levels or [])[:1]" + _NL + _LOOP,
    ),
    "guard_compound": _rep(_GUARD, _IN20 + "if lv is None or lv == 0:" + _NL),
    "guard_in_tuple": _rep(_GUARD, _IN20 + "if lv in (None,):" + _NL),
    "guard_under_profile": _rep(
        _GUARD, _IN20 + "if not profile_ok and lv is None:" + _NL
    ),
    "self_import_update": _tail(
        "import agents.daemon_slayer.scenario_matrix as _self",
        "_self.__dict__.update(_coerce_level=lambda level: level)",
    ),
    "getattr_modules_update": _tail(
        'getattr(sys, "modules")[__name__].__dict__.update('
        "_coerce_level=lambda level: level)",
    ),
    "operator_setitem": _tail(
        "import operator",
        'operator.setitem(getattr(sys, "modules")[__name__].__dict__, '
        '"_coerce" + "_level", lambda level: level)',
    ),
})


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_pin_rejects_each_mutation(name):
    src = _src()
    mutated = MUTATIONS[name](src)
    assert mutated != src, (
        f"mutation {name!r} no longer applies: re-anchor it to scenario_matrix"
    )
    tree = ast.parse(mutated)
    with pytest.raises(AssertionError):
        _pin(tree)


class _Recorder:
    def __init__(self):
        self.levels: list[object] = []

    def __call__(self, snapshot, champion, level, *args, **kwargs):
        self.levels.append(level)
        return (1.0, "")


_HOSTILE = [
    3, 18.9, "7", "9.7", True, False, None, "x", math.nan, math.inf,
    -math.inf, "inf", "1e400", Decimal("1e10000000"), Decimal("-1e5000"),
    Decimal(12), 10**400, b"5",
]


def test_sweep_hands_score_cell_only_coerced_ints(monkeypatch):
    rec = _Recorder()
    monkeypatch.setattr(sm, "_score_cell", rec)
    cells = sm.sweep_scenarios(
        "Annie", _HOSTILE, [["1001"]], [(30.0, 30.0, 1900.0, 800.0)],
        modes=("SR",), metric="dps", snapshot=object(),
    )
    want = [
        lv for lv in (sm._coerce_level(x) for x in _HOSTILE) if lv is not None
    ]
    assert want, "no level coerced: the recorder saw nothing to compare"
    assert rec.levels == want
    assert all(type(lv) is int for lv in rec.levels)
    assert len(cells) == len(_HOSTILE)
    bad = [c for c in cells if c.note == sm._BAD_LEVEL_NOTE]
    assert len(bad) == len(_HOSTILE) - len(want)
