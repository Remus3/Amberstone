"""S144-D-512..515: the melee / ranged split holds at every site, read from the code.

RM-123 moved one fact - ranged iff base attackrange >= 350 - into the leaf
``agents/daemon_slayer/_melee_ranged.py``. The RM-123 regression pins eight
named champions through the ehp / rank wrappers, and S144-D-85 pins the
leaf's fail-closed contract. Nothing pinned the rest:

- S144-D-512: the "<Champion> <attackrange>" pairs the melee / ranged prose
  cites (leaf docstring, the burst / dps / rank split comments, the
  ``ehp._is_ranged`` and ``reflect_exposure_factor`` docstrings) and the
  leaf's roster claims (the only champions in 250 < ar < 450, the empty
  gaps either side of 350, the longest short-melee, the shortest ranged)
  are re-derived from the CURRENT snapshot, so a patch that moves one of
  them fails here instead of leaving the prose wrong.
- S144-D-513: every predicate agrees with the leaf over the WHOLE roster -
  ``ehp._is_ranged``, ``rank._champion_is_melee``,
  ``engine._aram_champion_is_melee`` and the two inline copies in
  ``dps.compute_dps`` (evaluated from their own AST, so an edit to either
  copy is what gets tested); the four split aliases are assigned FROM the
  leaf constant, not from a literal that happens to equal it.
- S144-D-514: no DS module outside the leaf compares an attackrange read
  against a numeric literal (the pre-RM-123 250 / strict ``> 350`` shapes),
  and a comparison against a split alias uses only ``>=`` (ranged) or ``<``
  (melee). The scanner is proved on synthetic sources first.
- S144-D-515: the ``dps.MELEE_RANGE_CEILING`` comment and the
  ``CallContext.is_melee`` field comment name every default-OFF flag behind
  which ``compute_dps`` consumes the split, derived from the reads in the
  code (they used to say it is read only under ``apply_melee_aa_gate``).
- S144-D-517..521 close the scanner blind spots the cycle 1049 verifier
  named: taint follows any number of hops (plus ``x if c else y`` and the
  walrus) to a fixed point (517); a parameter that a call in the module
  feeds an attackrange read holds one (518); a call to a helper whose own
  return is a read is a read (519); a name bound to a numeric literal is a
  literal unless it is a named non-split floor off the 250 / 350 values
  (520); prose pairs read display and multi-word names (521).
- S144-D-526..528 (the split row of cycle 1051's non-convergence): a
  tuple / list assignment pairs slot by slot (526a); ``-CUT`` reads as
  the literal alias ``CUT``, ``NEG = -CUT`` binds one, and a negated
  split alias is flagged (526b); ``+ALIAS`` / ``--ALIAS`` are the alias
  for the operator check (527); any stack of unary signs reads through
  to the literal or alias under it (528). Per-scope taint (526c) was
  dropped: a def-local rebinding cannot be proved clean with the
  scanner's own taint, so a reused name stays tainted module-wide.
- S144-D-529b / 529c / 530a: a name an assignment binds to a split alias
  (plain, under unary signs, through a tuple slot or another such name)
  is that alias under the product of the signs, so
  ``C = MELEE_RANGE_CEILING`` then ``ar <= C`` fails the operator check
  and ``NEG = -MELEE_RANGE_CEILING`` then ``ar > NEG`` is a negated alias
  (529b); a read combined into a plain name by any augmented operator
  (``r += read``, ``r -= read``, ``r *= read``) taints it (529c, 530a).
- S144-D-530b / 530c: a walrus binds like an assignment, so
  ``(C := MELEE_RANGE_CEILING)`` is a bound alias and ``(CUT := 350)``
  a literal name (530b); int / float literals combined by
  ``+ - * / // %`` fold to their value, so ``ar < 300 + 50`` is a
  numeric literal and ``CUT = 2 * 175`` a literal name, while a fold to
  zero, a division or modulo by zero, or a bool operand is no literal
  (530c). A fold stops ``_FOLD_DEPTH`` (100) operators deep, and a row
  whose compare ``ast.unparse`` cannot render reads ``<unprintable>``
  instead of raising.
  Still blind, by design: the scanner flags ONLY the shapes the taint
  and literal rules above name; every other shape is blind, and the
  examples here are NOT an exhaustive list (S144-D-529). Among others:
  a name bound to arithmetic on a read (``h = rng / 2``; a comparison
  written on ``rng / 2`` itself IS flagged), arithmetic with any name
  in it, a split alias or a literal name included
  (``MELEE_RANGE_CEILING - 1``, ``CUT + 50``), ``**`` and bitwise
  operators (``7 ** 3``, ``350 | 0``), literal arithmetic nested more
  than ``_FOLD_DEPTH`` operators deep, an augmented assignment as a
  binding (it never binds a literal or an alias, and taints only a
  plain-name target: ``CUT = 0`` then ``CUT += 350`` leaves
  ``ar < CUT`` clean, ``self.r += s['attackrange']`` taints nothing),
  a walrus written as a compared operand, which is not read through
  (``ar < (C := 350)`` is clean, though a later ``ar < C`` is flagged),
  a ``for`` or comprehension target bound to a split alias or a
  literal, a split-alias name rebound to a literal, a literal inside a
  call or a conditional expression (``float(350)``,
  ``350 if c else 250``), a parameter no call in the same module feeds,
  a literal parameter default, unpacking anything but a tuple / list
  display written in the same statement, an attribute or imported
  constant, ``*`` / ``**`` feeds, and number-first prose
  ("attackrange 125"). Taint is by name, module-wide, so a reused name
  fails loudly rather than slipping past. The roster parity tests cover
  predicate behaviour regardless.
"""

import ast
import math
import operator
import re
import unittest
from pathlib import Path

from agents.daemon_slayer import _effects_types as effects_types_mod
from agents.daemon_slayer import _melee_ranged as leaf_mod
from agents.daemon_slayer import _passive_reflect_overrides as reflect_mod
from agents.daemon_slayer import burst as burst_mod
from agents.daemon_slayer import dps as dps_mod
from agents.daemon_slayer import ehp as ehp_mod
from agents.daemon_slayer import engine as engine_mod
from agents.daemon_slayer import rank as rank_mod
from agents.daemon_slayer.data_loader import DataSnapshot

_DS_DIR = Path(leaf_mod.__file__).resolve().parent
_SPLIT = leaf_mod.MELEE_RANGED_ATTACKRANGE_SPLIT
_LEAF_CONST = "MELEE_RANGED_ATTACKRANGE_SPLIT"

# module -> the alias name it binds to the leaf split.
_ALIASES = {
    burst_mod: "_RANGED_ATTACK_RANGE",
    dps_mod: "MELEE_RANGE_CEILING",
    ehp_mod: "_RANGED_ATTACKRANGE_THRESHOLD",
    rank_mod: "MELEE_ATTACKRANGE_CEILING",
}
_SPLIT_NAMES = frozenset({_LEAF_CONST, *_ALIASES.values()})

# S144-D-520: a named literal compared against an attackrange read is a
# literal unless it is a DIFFERENT threshold named here. The pre-RM-123 split
# values never qualify, whatever the name.
_NON_SPLIT_FLOORS = {"RANGED_MARKSMAN_RANGE_FLOOR": rank_mod}
_OLD_SPLITS = frozenset({250, 350})


def _src(mod) -> str:
    return Path(mod.__file__).read_text(encoding="utf-8")


def _comment_block_above(text: str, anchor: str) -> str:
    """The contiguous ``#`` comment lines directly above the ``anchor`` line."""
    lines = text.splitlines()
    idx = next(i for i, ln in enumerate(lines) if ln.startswith(anchor))
    block = []
    for ln in reversed(lines[:idx]):
        if not ln.lstrip().startswith("#"):
            break
        block.append(ln)
    return "\n".join(reversed(block))


def _func_doc(mod, name: str) -> str:
    tree = ast.parse(_src(mod))
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return ast.get_docstring(node) or ""
    raise AssertionError(f"{mod.__name__}.{name} not found")


def _pairs(text: str, roster: dict) -> list:
    """Every "<Champion> <nnn>" pair in ``text``. A champion is named by its
    roster key OR its display name (S144-D-521: "Kai'Sa", "Wukong", "Miss
    Fortune", "Dr. Mundo"); a slash list pairs only when it starts at a word
    boundary, so "Foo/Rakan 300" is not read as a Rakan pair."""
    index = {}
    for cid, rec in roster.items():
        index[cid] = cid
        name = (rec or {}).get("name")
        if isinstance(name, str) and name:
            index.setdefault(name, cid)
    alt = "|".join(re.escape(n) for n in sorted(index, key=len, reverse=True))
    pair_re = re.compile(
        rf"(?<![A-Za-z0-9'./])((?:(?:{alt})/)*(?:{alt}))\s+\(?(\d{{3}})\b"
    )
    out = []
    for m in pair_re.finditer(text):
        out.extend((index[n], int(m.group(2))) for n in m.group(1).split("/"))
    return out


def _ar(rec) -> float:
    return float((rec.get("stats") or {}).get("attackrange"))


def _call_name(call):
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _reads_attackrange(node, tainted=frozenset(), readers=frozenset()) -> bool:
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Constant)
            and isinstance(sub.value, str)
            and sub.value.lower() in ("attackrange", "attack_range")
        ):
            return True
        if isinstance(sub, ast.Call) and _call_name(sub) in readers:
            return True
        name = None
        if isinstance(sub, ast.Name):
            name = sub.id
        elif isinstance(sub, ast.Attribute):
            name = sub.attr
        if name is not None:
            low = name.lower()
            if "attackrange" in low or "attack_range" in low:
                return True
            if isinstance(sub, ast.Name) and name in tainted:
                return True
    return False


def _is_direct_read(value, tainted=frozenset(), readers=frozenset()) -> bool:
    """True when ``value`` IS an attackrange value (``rec["attackrange"]``,
    ``.get("attackrange", 0) or 0``, ``float(...)`` of one, a name already
    holding one, a call to a helper returning one), not a call that merely
    takes one as an argument (``CallContext(..., is_melee=...)``)."""
    if isinstance(value, ast.BoolOp):
        return any(_is_direct_read(v, tainted, readers) for v in value.values)
    if isinstance(value, ast.IfExp):
        return any(
            _is_direct_read(v, tainted, readers) for v in (value.body, value.orelse)
        )
    if isinstance(value, ast.NamedExpr):
        return _is_direct_read(value.value, tainted, readers)
    if isinstance(value, ast.Call):
        func = value.func
        if isinstance(func, ast.Name) and func.id in ("float", "int") and value.args:
            return _is_direct_read(value.args[0], tainted, readers)
        if isinstance(func, ast.Attribute) and func.attr == "get" and value.args:
            return _reads_attackrange(value.args[0])
        return _call_name(value) in readers
    if isinstance(value, ast.Subscript):
        return _reads_attackrange(value.slice)
    if isinstance(value, ast.Name):
        return _reads_attackrange(value, tainted)
    if isinstance(value, ast.Attribute):
        return _reads_attackrange(value)
    return False


def _own_returns(fdef):
    """The Return nodes of ``fdef`` itself, not of a nested def or lambda."""
    stack = list(fdef.body)
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Return):
            yield node
        if isinstance(
            node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)
        ):
            continue
        stack.extend(ast.iter_child_nodes(node))


def _assign_pairs(target, value):
    """The (Name target, value) pairs of one assignment (S144-D-526a). A tuple
    / list target pairs slot by slot with a tuple / list value of the same
    length, nested to any depth; a starred slot on either side pairs nothing,
    since its slots no longer line up."""
    if isinstance(target, ast.Name):
        yield target, value
    elif (
        isinstance(target, (ast.Tuple, ast.List))
        and isinstance(value, (ast.Tuple, ast.List))
        and len(target.elts) == len(value.elts)
        and not any(
            isinstance(e, ast.Starred) for e in (*target.elts, *value.elts)
        )
    ):
        for t, v in zip(target.elts, value.elts):
            yield from _assign_pairs(t, v)


def _assignments(node):
    """Every (Name target, value) pair ``node`` binds, if it is an Assign, an
    AnnAssign with a value or a walrus (S144-D-530b)."""
    if isinstance(node, ast.NamedExpr):
        yield node.target, node.value
    elif isinstance(node, ast.Assign):
        for t in node.targets:
            yield from _assign_pairs(t, node.value)
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        yield from _assign_pairs(node.target, node.value)


def _taint(tree):
    """Names holding an attackrange value and helpers returning one, iterated
    to a fixed point (S144-D-517..519): an assignment or walrus from a read
    (slot by slot for a tuple, S144-D-526a), a parameter some call in the
    module feeds a read (by slot or keyword), and a function whose own
    return is a read."""
    defs = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(node.name, []).append(node)
    tainted, readers = set(), set()
    while True:
        before = (len(tainted), len(readers))
        names = frozenset(tainted - _SPLIT_NAMES)
        rd = frozenset(readers)

        def read(v, names=names, rd=rd):
            return _is_direct_read(v, names, rd)

        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                tainted.update(t.id for t, v in _assignments(node) if read(v))
            elif isinstance(node, ast.NamedExpr) and read(node.value):
                tainted.add(node.target.id)
            elif (
                isinstance(node, ast.AugAssign)
                and isinstance(node.target, ast.Name)
                and read(node.value)
            ):
                # S144-D-529c: ``r += s['attackrange']`` leaves a read in r.
                tainted.add(node.target.id)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(r.value is not None and read(r.value) for r in _own_returns(node)):
                    readers.add(node.name)
            elif isinstance(node, ast.Call):
                for fdef in defs.get(_call_name(node), ()):
                    params = [a.arg for a in (*fdef.args.posonlyargs, *fdef.args.args)]
                    if (
                        isinstance(node.func, ast.Attribute)
                        and params[:1] in (["self"], ["cls"])
                    ):
                        params = params[1:]
                    for slot, arg in enumerate(node.args):
                        if isinstance(arg, ast.Starred):
                            break
                        if slot < len(params) and read(arg):
                            tainted.add(params[slot])
                    by_kw = {*params, *(a.arg for a in fdef.args.kwonlyargs)}
                    for kw in node.keywords:
                        if kw.arg in by_kw and read(kw.value):
                            tainted.add(kw.arg)
        tainted -= _SPLIT_NAMES
        if (len(tainted), len(readers)) == before:
            return frozenset(tainted), frozenset(readers)


def _unneg(node):
    """(sign, operand) under any stack of unary ``-`` / ``+`` around ``node``
    (S144-D-526b, S144-D-528: ``--CUT`` is ``CUT``, ``+-CUT`` is ``-CUT``),
    else (1, node)."""
    sign = 1
    while isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        if isinstance(node.op, ast.USub):
            sign = -sign
        node = node.operand
    return sign, node


_FOLD_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}


# A fold stops this many operators deep, well inside the recursion limit
# that both ``_fold`` and ``ast.unparse`` of the flagged compare need.
_FOLD_DEPTH = 100


def _fold(node, depth=0):
    """The value of int / float literals combined by ``+ - * / // %`` under
    any unary signs (S144-D-530c: ``300 + 50``, ``-(100 - 350)``), else None.
    A bool, a name or any other operator folds to None; so does a division
    or modulo by zero, a step that raises ``OverflowError`` (an int too
    large for a float), a NaN result (it never equals itself, so
    ``_literal_names`` would never reach its fixed point) and an operand
    nested more than ``_FOLD_DEPTH`` operators deep. A float step that
    overflows to ``inf`` folds to ``inf``, as an ``inf`` literal is one."""
    if depth > _FOLD_DEPTH:
        return None
    sign, node = _unneg(node)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return sign * node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _FOLD_OPS:
        left = _fold(node.left, depth + 1)
        right = _fold(node.right, depth + 1)
        if left is None or right is None:
            return None
        try:
            value = sign * _FOLD_OPS[type(node.op)](left, right)
        except (ZeroDivisionError, OverflowError):
            return None
        # S144-D-595: NaN folds to None; an int is never NaN (RM-1689 ratchet).
        return None if isinstance(value, float) and math.isnan(value) else value
    return None


def _num_value(node):
    """The value of a non-zero numeric literal under any unary signs (``350``,
    ``-350.0``, ``--350``), folded through literal arithmetic (``_fold``),
    else None."""
    value = _fold(node)
    return None if value is None or value == 0 else value


def _text(node) -> str:
    """``ast.unparse(node)`` for a violation row, or ``<unprintable>`` when
    it raises (an int literal past the int-to-str digit limit, a tree too
    deep to recurse), so the scanner reports the row instead of crashing."""
    try:
        return ast.unparse(node)
    except (ValueError, RecursionError):
        return "<unprintable>"


def _literal_names(tree) -> dict:
    """Name -> every numeric literal it is bound to anywhere in ``tree``,
    through name-to-name aliases (S144-D-520), tuple slots (S144-D-526a) and
    negated aliases (``NEG = -CUT``, S144-D-526b). Split aliases are
    excluded: ``test_aliases_are_the_leaf_constant`` owns them."""
    out = {}
    while True:
        before = sum(len(v) for v in out.values())
        for node in ast.walk(tree):
            for t, v in _assignments(node):
                value = _num_value(v)
                sign, base = _unneg(v)
                values = (
                    {value} if value is not None
                    else {sign * x for x in out.get(base.id, ())}
                    if isinstance(base, ast.Name) else set()
                )
                if values and t.id not in _SPLIT_NAMES:
                    out.setdefault(t.id, set()).update(values)
        if sum(len(v) for v in out.values()) == before:
            return out


def _bound_split_aliases(tree) -> dict:
    """Name -> every sign (+1 / -1) under which it is bound to a split alias
    anywhere in ``tree`` (S144-D-529b): ``C = MELEE_RANGE_CEILING`` binds +1,
    ``NEG = -MELEE_RANGE_CEILING`` binds -1, through tuple slots and
    name-to-name hops. The split aliases themselves are excluded:
    ``test_aliases_are_the_leaf_constant`` owns them."""
    out = {}
    while True:
        before = sum(len(v) for v in out.values())
        for node in ast.walk(tree):
            for t, v in _assignments(node):
                sign, base = _unneg(v)
                if t.id in _SPLIT_NAMES or not isinstance(base, ast.Name):
                    continue
                if base.id in _SPLIT_NAMES:
                    signs = {sign}
                else:
                    signs = {sign * s for s in out.get(base.id, ())}
                if signs:
                    out.setdefault(t.id, set()).update(signs)
        if sum(len(v) for v in out.values()) == before:
            return out


def _attackrange_compares(tree):
    """Every Compare that reads an attackrange value, directly, through a
    name holding one, or through a helper returning one (see ``_taint``)."""
    tainted, readers = _taint(tree)
    return [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Compare)
        and any(
            _reads_attackrange(o, tainted, readers)
            for o in [node.left, *node.comparators]
        )
    ]


def _violations(source: str) -> list:
    out = []
    tree = ast.parse(source)
    literals = _literal_names(tree)
    bound = _bound_split_aliases(tree)
    for cmp in _attackrange_compares(tree):
        operands = [cmp.left, *cmp.comparators]
        # S144-D-529b: a name bound to a split alias is that alias under
        # the product of its signs; checked on top of the rules below.
        bound_signs = set()
        for sign, base in map(_unneg, operands):
            if isinstance(base, ast.Name):
                bound_signs |= {sign * s for s in bound.get(base.id, ())}
        if -1 in bound_signs:
            out.append((cmp.lineno, "negated alias", _text(cmp)))
        for o in operands:
            # S144-D-526b: ``-CUT`` reads as ``CUT``; a negated split alias
            # flips the side, and the canonical shape never negates one.
            sign, base = _unneg(o)
            if _num_value(o) is not None:
                out.append((cmp.lineno, "numeric literal", _text(cmp)))
            elif isinstance(base, ast.Name) and base.id in literals:
                exempt = base.id in _NON_SPLIT_FLOORS and not (
                    {abs(v) for v in literals[base.id]} & _OLD_SPLITS
                )
                if not exempt:
                    out.append((cmp.lineno, "literal alias", _text(cmp)))
            elif sign == -1 and isinstance(base, ast.Name) and base.id in _SPLIT_NAMES:
                out.append((cmp.lineno, "negated alias", _text(cmp)))
        # S144-D-527: ``+ALIAS`` and ``--ALIAS`` are the alias itself, so the
        # operator check reads through them.
        names = {
            base.id for sign, base in map(_unneg, operands)
            if sign == 1 and isinstance(base, ast.Name)
        }
        if names & _SPLIT_NAMES or 1 in bound_signs:
            for op in cmp.ops:
                if not isinstance(op, (ast.GtE, ast.Lt)):
                    out.append((cmp.lineno, type(op).__name__, _text(cmp)))
    return out


class SnapshotCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = DataSnapshot.load()
        cls.roster = cls.snap.champions
        cls.ranges = {cid: _ar(rec) for cid, rec in cls.roster.items()}


class ProseRosterPairsS144D512(SnapshotCase):
    def _sites(self):
        return {
            "_melee_ranged module": _src(leaf_mod),
            "burst split comment": _comment_block_above(
                _src(burst_mod), "_RANGED_ATTACK_RANGE ="
            ),
            "dps split comment": _comment_block_above(
                _src(dps_mod), "MELEE_RANGE_CEILING ="
            ),
            "rank split comment": _comment_block_above(
                _src(rank_mod), "MELEE_ATTACKRANGE_CEILING"
            ),
            "ehp._is_ranged docstring": _func_doc(ehp_mod, "_is_ranged"),
            "reflect_exposure_factor docstring": _func_doc(
                reflect_mod, "reflect_exposure_factor"
            ),
        }

    def test_every_cited_pair_matches_the_snapshot(self):
        # Floor per site = the pairs the prose carries today; a regex that
        # stopped matching would otherwise pass on an empty list.
        floors = {
            "_melee_ranged module": 10,
            "burst split comment": 1,
            "dps split comment": 3,
            "rank split comment": 13,
            "ehp._is_ranged docstring": 8,
            "reflect_exposure_factor docstring": 3,
        }
        for site, text in self._sites().items():
            pairs = _pairs(text, self.roster)
            with self.subTest(site=site):
                self.assertGreaterEqual(len(pairs), floors[site], pairs)
                for name, cited in pairs:
                    self.assertEqual(
                        self.ranges[name], cited,
                        f"{site} cites {name} {cited}; snapshot {self.snap.patch} "
                        f"has {self.ranges[name]}",
                    )

    def test_every_cited_pair_is_on_the_right_side_of_the_split(self):
        for site, text in self._sites().items():
            for name, cited in _pairs(text, self.roster):
                rec = self.roster[name]
                with self.subTest(site=site, champion=name):
                    self.assertEqual(
                        leaf_mod.attackrange_is_ranged(cited),
                        not rank_mod._champion_is_melee(rec),
                    )

    def test_the_250_to_450_band_is_exactly_the_five_named(self):
        band = {c: r for c, r in self.ranges.items() if 250 < r < 450}
        self.assertEqual(
            band,
            {"Rakan": 300.0, "Lillia": 325.0, "Urgot": 350.0,
             "Graves": 425.0, "Yuumi": 425.0},
        )

    def test_nothing_sits_either_side_of_the_split(self):
        gaps = {c: r for c, r in self.ranges.items()
                if 325 < r < 350 or 350 < r < 425}
        self.assertEqual(gaps, {})

    def test_nilah_is_the_longest_short_melee(self):
        short = {c: r for c, r in self.ranges.items() if r < 250}
        top = max(short.values())
        self.assertEqual(top, 225.0)
        self.assertEqual([c for c, r in short.items() if r == top], ["Nilah"])

    def test_urgot_is_the_shortest_ranged(self):
        ranged = {c: r for c, r in self.ranges.items() if r >= _SPLIT}
        low = min(ranged.values())
        self.assertEqual(low, _SPLIT)
        self.assertEqual([c for c, r in ranged.items() if r == low], ["Urgot"])


class RosterParityS144D513(SnapshotCase):
    def test_roster_has_both_sides(self):
        verdicts = [leaf_mod.attackrange_is_ranged(r) for r in self.ranges.values()]
        self.assertGreaterEqual(len(verdicts), 170)
        self.assertIn(True, verdicts)
        self.assertIn(False, verdicts)

    def test_every_predicate_agrees_with_the_leaf(self):
        for cid, rec in self.roster.items():
            want = leaf_mod.attackrange_is_ranged(self.ranges[cid])
            with self.subTest(champion=cid):
                self.assertIs(ehp_mod._is_ranged(rec.get("stats") or {}), want)
                self.assertIs(rank_mod._champion_is_melee(rec), not want)
                self.assertIs(engine_mod._aram_champion_is_melee(rec), not want)

    def _dps_inline_compares(self):
        tree = ast.parse(_src(dps_mod))
        return _attackrange_compares(tree)

    def test_dps_inline_copies_agree_with_the_leaf(self):
        compares = self._dps_inline_compares()
        # Two copies today: the RM-808 (a) Eminence arm and CallContext.is_melee.
        self.assertEqual(len(compares), 2, [ast.unparse(c) for c in compares])
        for cmp in compares:
            self.assertEqual(len(cmp.ops), 1, ast.unparse(cmp))
            ranged_side = isinstance(cmp.ops[0], ast.GtE)
            self.assertTrue(
                ranged_side or isinstance(cmp.ops[0], ast.Lt), ast.unparse(cmp)
            )
            code = compile(ast.Expression(body=cmp), "<dps inline>", "eval")
            for cid, rec in self.roster.items():
                got = eval(  # noqa: S307 - the expression is dps.py's own AST
                    code,
                    {"__builtins__": {}, "float": float,
                     "MELEE_RANGE_CEILING": dps_mod.MELEE_RANGE_CEILING},
                    {"champ": rec},
                )
                want = leaf_mod.attackrange_is_ranged(self.ranges[cid])
                with self.subTest(line=cmp.lineno, champion=cid):
                    self.assertIs(got, want if ranged_side else not want)

    def test_aliases_are_the_leaf_constant(self):
        for mod, alias in _ALIASES.items():
            with self.subTest(alias=f"{mod.__name__}.{alias}"):
                self.assertEqual(getattr(mod, alias), _SPLIT)
                tree = ast.parse(_src(mod))
                values = [
                    n.value for n in tree.body
                    if isinstance(n, (ast.Assign, ast.AnnAssign))
                    and any(
                        isinstance(t, ast.Name) and t.id == alias
                        for t in (n.targets if isinstance(n, ast.Assign) else [n.target])
                    )
                ]
                self.assertEqual(len(values), 1, alias)
                self.assertIsInstance(values[0], ast.Name)
                self.assertEqual(values[0].id, _LEAF_CONST)


class NoLiteralSplitS144D514(unittest.TestCase):
    def test_scanner_catches_the_old_shapes(self):
        bad = {
            "rng = rec['stats']['attackrange']\nx = rng > 250\n": "numeric literal",
            "x = float(s.get('attackrange', 0)) > 350.0\n": "numeric literal",
            "x = float(s.get('attackrange')) > MELEE_RANGE_CEILING\n": "Gt",
            "x = attack_range <= _RANGED_ATTACK_RANGE\n": "LtE",
        }
        for source, kind in bad.items():
            with self.subTest(source=source):
                found = _violations(source)
                self.assertEqual([v[1] for v in found], [kind], found)

    def test_scanner_passes_the_canonical_shapes(self):
        good = [
            "x = float(s.get('attackrange', 0) or 0) >= MELEE_RANGE_CEILING\n",
            "x = float(s.get('attackrange', 0) or 0) < MELEE_RANGE_CEILING\n",
            "rng = s.get('attackrange')\nx = rng is None\n",
            "rng = s.get('attackrange', 0) or 0\nx = float(rng) >= SOME_FLOOR\n",
            "x = float(s.get('attackrange', 0)) > 0\n",
        ]
        for source in good:
            with self.subTest(source=source):
                self.assertEqual(_violations(source), [])

    def test_no_module_outside_the_leaf_hardcodes_the_split(self):
        modules = sorted(p for p in _DS_DIR.glob("*.py") if p.name != "_melee_ranged.py")
        self.assertGreater(len(modules), 100)
        seen = 0
        bad = []
        for path in modules:
            tree = ast.parse(path.read_text(encoding="utf-8"))
            seen += len(_attackrange_compares(tree))
            bad.extend(
                (path.name, *v) for v in _violations(path.read_text(encoding="utf-8"))
            )
        # The scan must actually see the attackrange compares that exist
        # (dps x2, rank marksman floor, engine None check) or it proves nothing.
        self.assertGreaterEqual(seen, 4)
        self.assertEqual(bad, [])


class ScannerBlindSpotsS144D517(unittest.TestCase):
    """S144-D-517..521: the cycle 1049 verifier's scanner blind spots."""

    def _assert_flags(self, bad):
        for source, kinds in bad.items():
            with self.subTest(source=source):
                found = _violations(source)
                self.assertEqual([v[1] for v in found], kinds, found)

    def test_s144d517_taint_follows_every_hop(self):
        self._assert_flags({
            "rng = s.get('attackrange')\nr = float(rng)\nx = r < 350\n":
                ["numeric literal"],
            "a = s['attackrange']\nb = a\nc = float(b or 0)\nx = c > 250\n":
                ["numeric literal"],
            "r = s.get('attackrange') if s else 0\nx = r < 350\n":
                ["numeric literal"],
            "if (r := float(s.get('attackrange'))) is not None:\n"
            "    x = r < 350\n": ["numeric literal"],
            "rng = s.get('attackrange')\nr = float(rng)\n"
            "x = r <= MELEE_RANGE_CEILING\n": ["LtE"],
        })

    def test_s144d518_a_parameter_fed_an_attackrange_is_one(self):
        self._assert_flags({
            "def f(v):\n    return v < 350\ny = f(s.get('attackrange'))\n":
                ["numeric literal"],
            "def f(w, v=0):\n    return v >= 250\n"
            "y = f(1, v=float(s['attackrange']))\n": ["numeric literal"],
            "class C:\n    def m(self, v):\n        return v > 350\n"
            "C().m(float(s.get('attackrange', 0) or 0))\n": ["numeric literal"],
            "def f(v):\n    return v < 350\nr = s.get('attackrange')\ny = f(r)\n":
                ["numeric literal"],
        })

    def test_s144d518_an_unfed_parameter_stays_clean(self):
        # Positional slots line up: only the slot fed an attackrange taints.
        source = (
            "def f(n, v):\n    return n > 3 and v >= MELEE_RANGE_CEILING\n"
            "y = f(2, s.get('attackrange'))\n"
        )
        self.assertEqual(_violations(source), [])

    def test_s144d519_a_helper_returning_an_attackrange_is_a_read(self):
        self._assert_flags({
            "def ar(s):\n    return float(s.get('attackrange', 0) or 0)\n"
            "x = ar(s) < 350\n": ["numeric literal"],
            "def ar(s):\n    return s['attackrange']\n"
            "def ar2(s):\n    return ar(s)\nx = float(ar2(s)) >= 250\n":
                ["numeric literal"],
            "class C:\n    def ar(self):\n        return self.stats['attackrange']\n"
            "    def m(self):\n        return self.ar() > MELEE_RANGE_CEILING\n":
                ["Gt"],
        })

    def test_s144d519_a_helper_returning_a_verdict_is_not_a_read(self):
        source = (
            "def ranged(s):\n    return float(s.get('attackrange') or 0) >= "
            "MELEE_RANGE_CEILING\nx = ranged(s) == 350\n"
        )
        self.assertEqual(_violations(source), [])

    def test_s144d520_a_name_bound_to_a_literal_is_a_literal(self):
        self._assert_flags({
            "CUT = 350.0\nx = float(s.get('attackrange')) < CUT\n":
                ["literal alias"],
            "def f(s):\n    cut = 250\n    return s['attackrange'] > cut\n":
                ["literal alias"],
            "A = 350\nB = A\nx = float(s.get('attackrange')) >= B\n":
                ["literal alias"],
            "MY_FLOOR: int = 500\nx = float(s.get('attackrange')) >= MY_FLOOR\n":
                ["literal alias"],
            "RANGED_MARKSMAN_RANGE_FLOOR = 350\n"
            "x = float(s.get('attackrange')) >= RANGED_MARKSMAN_RANGE_FLOOR\n":
                ["literal alias"],
        })

    def test_s144d520_the_named_non_split_floor_passes(self):
        source = (
            "RANGED_MARKSMAN_RANGE_FLOOR: int = 500\n"
            "rng = s.get('attackrange', 0) or 0\n"
            "x = float(rng) >= RANGED_MARKSMAN_RANGE_FLOOR\n"
        )
        self.assertEqual(_violations(source), [])

    def test_s144d520_every_non_split_floor_is_used_and_off_the_split(self):
        used = set()
        for path in sorted(_DS_DIR.glob("*.py")):
            if path.name == "_melee_ranged.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            lits = _literal_names(tree)
            for cmp in _attackrange_compares(tree):
                for o in [cmp.left, *cmp.comparators]:
                    if isinstance(o, ast.Name) and o.id in lits:
                        used.add(o.id)
        self.assertEqual(used, set(_NON_SPLIT_FLOORS))
        for name, mod in _NON_SPLIT_FLOORS.items():
            with self.subTest(floor=name):
                self.assertNotIn(getattr(mod, name), _OLD_SPLITS)
                self.assertNotEqual(getattr(mod, name), _SPLIT)

    def test_s144d521_display_names_and_multiword_names_pair(self):
        roster = {
            "Kaisa": {"name": "Kai'Sa"},
            "MonkeyKing": {"name": "Wukong"},
            "MissFortune": {"name": "Miss Fortune"},
            "DrMundo": {"name": "Dr. Mundo"},
            "Yasuo": {"name": "Yasuo"},
            "Yone": {"name": "Yone"},
            "Rakan": {"name": "Rakan"},
            "Vi": {"name": "Vi"},
            "Viktor": {"name": "Viktor"},
        }
        text = (
            "Kai'Sa 525, Wukong (175, Miss Fortune 550, Dr. Mundo 125, "
            "Yasuo/Yone 175; Foo/Rakan 300; Viktor 525; MonkeyKing 175"
        )
        self.assertEqual(
            _pairs(text, roster),
            [("Kaisa", 525), ("MonkeyKing", 175), ("MissFortune", 550),
             ("DrMundo", 125), ("Yasuo", 175), ("Yone", 175),
             ("Viktor", 525), ("MonkeyKing", 175)],
        )


class ScannerSplitRowS144D526(unittest.TestCase):
    """S144-D-526..528: the split row of the cycle 1051 non-convergence."""

    def _assert_flags(self, bad):
        for source, kinds in bad.items():
            with self.subTest(source=source):
                found = _violations(source)
                self.assertEqual([v[1] for v in found], kinds, found)

    def _assert_clean(self, good):
        for source in good:
            with self.subTest(source=source):
                self.assertEqual(_violations(source), [])

    def test_s144d526a_tuple_unpacking_pairs_each_slot(self):
        self._assert_flags({
            "a, b = s['attackrange'], 1\nx = a < 350\n": ["numeric literal"],
            "[a, (b, c)] = 1, (2, s.get('attackrange'))\nx = c >= 250\n":
                ["numeric literal"],
            "LO, HI = 125, 350\nx = float(s['attackrange']) < HI\n":
                ["literal alias"],
            "a, b = s['attackrange'], 1\nx = a <= MELEE_RANGE_CEILING\n": ["LtE"],
        })

    def test_s144d526a_other_slots_and_unpaired_shapes_stay_clean(self):
        self._assert_clean([
            "a, b = s['attackrange'], 1\nx = b < 350\n",
            "LO, HI = 125, 350\nx = float(s['attackrange']) >= MELEE_RANGE_CEILING"
            "\ny = LO < 2\n",
            "a, *b = s['attackrange'], 1, 2\nx = b < 350\n",
        ])

    def test_s144d526b_a_negated_alias_is_flagged(self):
        self._assert_flags({
            "CUT = 350\nar = s['attackrange']\nx = ar > -CUT\n": ["literal alias"],
            "CUT = 350\nNEG = -CUT\nx = float(s['attackrange']) > NEG\n":
                ["literal alias"],
            "ar = s['attackrange']\nx = -ar <= -MELEE_RANGE_CEILING\n":
                ["negated alias"],
            "x = -float(s['attackrange']) > -_RANGED_ATTACK_RANGE\n":
                ["negated alias"],
        })

    def test_s144d526b_the_negated_non_split_floor_passes(self):
        self._assert_clean([
            "RANGED_MARKSMAN_RANGE_FLOOR = 500\nar = s['attackrange']\n"
            "x = -ar <= -RANGED_MARKSMAN_RANGE_FLOOR\n",
        ])

    def test_s144d527_a_unary_plus_split_alias_is_the_alias(self):
        self._assert_flags({
            "ar = s['attackrange']\nx = ar <= +MELEE_RANGE_CEILING\n": ["LtE"],
            "x = float(s['attackrange']) > --_RANGED_ATTACK_RANGE\n": ["Gt"],
            "ar = s['attackrange']\nx = ar >= +-MELEE_RANGE_CEILING\n":
                ["negated alias"],
        })
        self._assert_clean([
            "ar = s['attackrange']\nx = ar >= +MELEE_RANGE_CEILING\n",
            "ar = s['attackrange']\nx = ar < --MELEE_RANGE_CEILING\n",
        ])

    def test_s144d528_nested_signs_read_through_to_the_literal(self):
        self._assert_flags({
            "ar = s['attackrange']\nx = ar < --350\n": ["numeric literal"],
            "ar = s['attackrange']\nx = ar > +-250.0\n": ["numeric literal"],
            "CUT = 350\nar = s['attackrange']\nx = ar > --CUT\n": ["literal alias"],
            "CUT = 350\nNEG = -(-CUT)\nx = float(s['attackrange']) > NEG\n":
                ["literal alias"],
        })
        self._assert_clean([
            "RANGED_MARKSMAN_RANGE_FLOOR = 500\nar = s['attackrange']\n"
            "x = ar >= --RANGED_MARKSMAN_RANGE_FLOOR\n",
            "ar = s['attackrange']\nx = ar > --0\n",
        ])

    def test_s144d526_a_reused_name_keeps_the_module_wide_verdict(self):
        # S144-D-526c was dropped (cycle 1052 verifier round 1): a def-local
        # rebinding cannot be proved clean with the scanner's own taint, so a
        # name tainted anywhere in the module stays tainted everywhere and
        # fails loudly. These pin that, including the round's counterexamples
        # where the rebinding really does carry the attackrange value.
        # ``r = 5`` also makes ``r`` a literal name, hence the alias row.
        both = ["literal alias", "numeric literal"]
        self._assert_flags({
            "def a(s):\n    r = s['attackrange']\n    return r\n"
            "def b():\n    r = 5\n    return r < 10\n": both,
            "r = s['attackrange']\ndef f():\n    r = 5\n    return r < 350\n": both,
            # closure: no local binding
            "r = s['attackrange']\ndef f():\n    return r < 350\n":
                ["numeric literal"],
            # global
            "r = s['attackrange']\ndef f():\n    global r\n    r = 5\n"
            "    return r < 350\n": both,
            # nonlocal rebinding from a nested def
            "def g(s):\n    r = 5\n    def f():\n        nonlocal r\n"
            "        r = s['attackrange']\n    f()\n    return r < 350\n": both,
            # walrus in a comprehension binds the enclosing def
            "def f(s):\n    r = 5\n    [(r := s['attackrange']) for _ in s]\n"
            "    return r < 350\n": both,
            # a default is evaluated outside the def
            "r = s['attackrange']\ndef f(x=r < 350):\n    r = 5\n": both,
            # a class body
            "r = s['attackrange']\nclass C:\n    r = 5\n    x = r < 350\n": both,
            # the value reaches the rebinding by a path the taint cannot see
            "KEY = 'attackrange'\nr = s['attackrange']\ndef f(s):\n"
            "    r = s[KEY]\n    return r < 350\n": ["numeric literal"],
            "r = s['attackrange']\ndef g(s):\n    return round(s['attackrange'])\n"
            "def f(s):\n    r = g(s)\n    return r < 350\n": ["numeric literal"],
            "r = s['attackrange']\nclass C:\n    def m(self, s):\n"
            "        r = self.val\n        return r < 350\n": ["numeric literal"],
        })


class ScannerAliasBindingS144D529(unittest.TestCase):
    """S144-D-529b / 529c: two blind shapes the cycle 1052 verifier named."""

    _assert_flags = ScannerSplitRowS144D526._assert_flags
    _assert_clean = ScannerSplitRowS144D526._assert_clean

    def test_s144d529b_a_name_bound_to_a_split_alias_is_the_alias(self):
        self._assert_flags({
            "C = MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar <= C\n":
                ["LtE"],
            "A, C = 1, _RANGED_ATTACK_RANGE\nx = float(s['attackrange']) > C\n":
                ["Gt"],
            "C = MELEE_RANGE_CEILING\nD = C\nar = s['attackrange']\nx = ar == D\n":
                ["Eq"],
            "NEG = -MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar > NEG\n":
                ["negated alias"],
            "NEG = -MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar <= -NEG\n":
                ["LtE"],
            "C = MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar >= -C\n":
                ["negated alias"],
        })

    def test_s144d529b_the_canonical_operators_on_a_bound_alias_pass(self):
        self._assert_clean([
            "C = MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar >= C\n",
            "A, C = 1, MELEE_ATTACKRANGE_CEILING\nar = s['attackrange']\n"
            "x = ar < C\n",
            "NEG = -MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar >= -NEG\n",
            "C = MELEE_RANGE_CEILING\nx = C <= 2\n",
        ])

    def test_s144d529c_augmented_assignment_from_a_read_taints(self):
        self._assert_flags({
            # ``r = 0`` binds no literal: zero is never one (``_num_value``).
            "r = 0\nr += s['attackrange']\nx = r < 350\n": ["numeric literal"],
            "def f(s, r):\n    r += float(s.get('attackrange', 0))\n"
            "    return r > MELEE_RANGE_CEILING\n": ["Gt"],
        })
        self._assert_clean([
            "r = 1\nr += s['range']\nx = r < 350\n",
            "def f(s, r):\n    r += s['attackrange']\n    return r >= MELEE_RANGE_CEILING\n",
        ])


class ScannerSplitRowS144D530(unittest.TestCase):
    """S144-D-530a..c: the split row of the cycle 1053 non-convergence."""

    _assert_flags = ScannerSplitRowS144D526._assert_flags
    _assert_clean = ScannerSplitRowS144D526._assert_clean

    def test_s144d530a_every_augmented_operator_from_a_read_taints(self):
        self._assert_flags({
            "r = 0\nr -= s['attackrange']\nx = r < 350\n": ["numeric literal"],
            "r = 0\nr *= s['attackrange']\nx = r < 350\n": ["numeric literal"],
            "r = 0\nr //= float(s['attackrange'])\nx = r > MELEE_RANGE_CEILING\n":
                ["Gt"],
        })

    def test_s144d530a_augmented_assignment_binds_no_literal_or_alias(self):
        self._assert_clean([
            "CUT = 0\nCUT += 350\nar = s['attackrange']\nx = ar < CUT\n",
            "C = 0\nC += MELEE_RANGE_CEILING\nar = s['attackrange']\nx = ar <= C\n",
            "self.r += s['attackrange']\nx = self.r < 350\n",
        ])

    def test_s144d530b_a_walrus_binds_like_an_assignment(self):
        self._assert_flags({
            "if (C := MELEE_RANGE_CEILING):\n    pass\n"
            "ar = s['attackrange']\nx = ar <= C\n": ["LtE"],
            "(NEG := -MELEE_RANGE_CEILING)\nar = s['attackrange']\nx = ar > NEG\n":
                ["negated alias"],
            "ys = [(C := _RANGED_ATTACK_RANGE) for _ in ()]\n"
            "ar = s['attackrange']\nx = ar > C\n": ["Gt"],
            "(CUT := 350)\nar = s['attackrange']\nx = ar < CUT\n": ["literal alias"],
            "(CUT := 350)\nD = CUT\nar = s['attackrange']\nx = ar < D\n":
                ["literal alias"],
        })

    def test_s144d530b_canonical_walrus_shapes_and_blind_spots_stay_clean(self):
        self._assert_clean([
            "(C := MELEE_RANGE_CEILING)\nar = s['attackrange']\nx = ar >= C\n",
            "(F := 0)\nar = s['attackrange']\nx = ar > F\n",
            # Still blind: a walrus inside the compare, a ``for`` target.
            "ar = s['attackrange']\nx = ar < (C := 350)\n",
            "for C in (MELEE_RANGE_CEILING,):\n    pass\n"
            "ar = s['attackrange']\nx = ar <= C\n",
            "for CUT in (350,):\n    pass\nar = s['attackrange']\nx = ar < CUT\n",
            "ys = [C for C in (MELEE_RANGE_CEILING,)]\n"
            "ar = s['attackrange']\nx = ar <= C\n",
            "ar = s['attackrange']\nx = ar <= (C := MELEE_RANGE_CEILING)\n",
        ])

    def test_s144d530c_literal_arithmetic_folds_to_a_literal(self):
        self._assert_flags({
            "ar = s['attackrange']\nx = ar < 300 + 50\n": ["numeric literal"],
            "x = float(s.get('attackrange', 0)) >= 700 / 2\n": ["numeric literal"],
            "x = s['attackrange'] > -(100 - 350)\n": ["numeric literal"],
            "x = s['attackrange'] < 1000 // 4 % 300\n": ["numeric literal"],
            "CUT = 2 * 175\nar = s['attackrange']\nx = ar < CUT\n": ["literal alias"],
            "(CUT := 0 + 250)\nar = s['attackrange']\nx = ar >= CUT\n":
                ["literal alias"],
        })

    def test_s144d530c_zero_folds_and_name_arithmetic_stay_clean(self):
        self._assert_clean([
            "x = s['attackrange'] > 350 - 350\n",
            "x = s['attackrange'] > 1 / 0\n",
            "x = s['attackrange'] > 1 % 0\n",
            "x = s['attackrange'] > True + 349\n",
            # Still blind: arithmetic on any name, ``**`` and bitwise.
            "ar = s['attackrange']\nx = ar < MELEE_RANGE_CEILING - 1\n",
            "CUT = 300\nar = s['attackrange']\nx = ar < CUT + 50\n",
            "x = s['attackrange'] < 7 ** 3\n",
            "x = s['attackrange'] < (350 | 0)\n",
        ])

    def test_s144d530c_a_fold_never_hangs_or_raises(self):
        # The cycle 1054 verifiers' inputs: a NaN fold looped _literal_names
        # forever, a huge int over a float raised, a long chain recursed out
        # of _fold, and a 340..990-term chain as the operand itself folded
        # and then recursed out of ast.unparse.
        chain = " + ".join
        self._assert_clean([
            "CUT = 1e309 - 1e309\nar = s['attackrange']\nx = ar < CUT\n",
            "(CUT := 1e309 % 1)\nar = s['attackrange']\nx = ar < CUT\n",
            "x = s['attackrange'] < 1e309 * 0\n",
            "x = s['attackrange'] < 1" + "0" * 400 + " / 2\n",
            "x = s['attackrange'] < 1" + "0" * 400 + " * 1.5\n",
            "CUT = " + chain(["1"] * 3000) + "\nar = s['attackrange']\n"
            "x = ar < CUT\n",
            "ar = s['attackrange']\nx = ar < " + chain(["1"] * 500) + "\n",
            # One operator past _FOLD_DEPTH folds to None.
            "x = s['attackrange'] < " + chain(["1"] * (_FOLD_DEPTH + 2)) + "\n",
        ])
        self.assertEqual(_FOLD_DEPTH, 100)
        # An infinite literal stays one, as before the fold, and so does a
        # float step that overflows to inf.
        self._assert_flags({
            "x = s['attackrange'] < " + chain(["1"] * (_FOLD_DEPTH + 1)) + "\n":
                ["numeric literal"],
            "x = s['attackrange'] < 1e308 * 10\n": ["numeric literal"],
            "x = s['attackrange'] < 1e309\n": ["numeric literal"],
            "x = s['attackrange'] < 1e309 + 1\n": ["numeric literal"],
        })

    def test_s144d530c_an_unprintable_compare_is_reported_not_raised(self):
        # A hex literal past the int-to-str digit limit made ast.unparse
        # raise ValueError on the flagged compare.
        found = _violations("x = s['attackrange'] < 0x" + "f" * 4000 + " + 1\n")
        self.assertEqual(found, [(1, "numeric literal", "<unprintable>")])
        self.assertEqual(
            _violations("x = s['attackrange'] < 350\n"),
            [(1, "numeric literal", "s['attackrange'] < 350")],
        )


class SplitConsumerCommentsS144D515(unittest.TestCase):
    @staticmethod
    def _gating_flags():
        """The dps tree, every apply_ / assume_ flag gating a read of
        ``.is_melee`` or ``MELEE_RANGE_CEILING`` there, and the reads gated
        by none."""
        tree = ast.parse(_src(dps_mod))
        parent = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parent[child] = node

        def flags_in(expr):
            return {
                s.id for s in ast.walk(expr)
                if isinstance(s, ast.Name) and s.id.startswith(("apply_", "assume_"))
            }

        gated, ungated = set(), []
        for node in ast.walk(tree):
            is_read = (
                (isinstance(node, ast.Attribute) and node.attr == "is_melee")
                or (isinstance(node, ast.Name) and node.id == "MELEE_RANGE_CEILING")
            ) and isinstance(node.ctx, ast.Load)
            if not is_read:
                continue
            found, cur = set(), node
            while cur in parent:
                up = parent[cur]
                if isinstance(up, (ast.If, ast.IfExp, ast.While)) and cur is not up.test:
                    found |= flags_in(up.test)
                if isinstance(up, ast.BoolOp):
                    for value in up.values:
                        found |= flags_in(value)
                cur = up
            if found:
                gated |= found
            else:
                ungated.append(node)
        return tree, gated, ungated

    def test_the_only_ungated_read_builds_call_context(self):
        tree, _, ungated = self._gating_flags()
        self.assertEqual(len(ungated), 1)
        kw = [
            k for k in ast.walk(tree)
            if isinstance(k, ast.keyword) and k.arg == "is_melee"
        ]
        self.assertEqual(len(kw), 1)
        self.assertTrue(any(n is ungated[0] for n in ast.walk(kw[0].value)))

    def test_dps_split_comment_names_every_gating_flag(self):
        _, gated, _ = self._gating_flags()
        self.assertEqual(
            gated, {"apply_melee_aa_gate", "assume_passive_reflect", "assume_takedown"}
        )
        text = _comment_block_above(_src(dps_mod), "MELEE_RANGE_CEILING =")
        flat = " ".join(text.replace("#", " ").split())
        for flag in sorted(gated):
            self.assertIn(flag, flat)
        self.assertNotIn("never read", flat)
        self.assertNotIn("Consumed only when", flat)

    def test_is_melee_field_comment_names_its_consumers(self):
        _, gated, _ = self._gating_flags()
        text = _comment_block_above(_src(effects_types_mod), "    is_melee: bool")
        flat = " ".join(text.replace("#", " ").split())
        # assume_takedown reads the ceiling directly, never the field.
        for flag in sorted(gated - {"assume_takedown"}):
            self.assertIn(flag, flat)
        self.assertNotIn("ONLY when", flat)


if __name__ == "__main__":
    unittest.main()
