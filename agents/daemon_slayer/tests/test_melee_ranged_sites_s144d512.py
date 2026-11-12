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
"""

import ast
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

# "Rakan 300", "Rakan (300", "Yasuo/Yone/Kayle 175", "Graves (425) / ...".
_PAIR_RE = re.compile(r"\b((?:[A-Z][A-Za-z']+/)*[A-Z][A-Za-z']+)\s+\(?(\d{3})\b")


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
    out = []
    for m in _PAIR_RE.finditer(text):
        names = m.group(1).split("/")
        if all(n in roster for n in names):
            out.extend((n, int(m.group(2))) for n in names)
    return out


def _ar(rec) -> float:
    return float((rec.get("stats") or {}).get("attackrange"))


def _reads_attackrange(node, tainted=frozenset()) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            if sub.value.lower() in ("attackrange", "attack_range"):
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


def _is_direct_read(value) -> bool:
    """True when ``value`` IS an attackrange value (``rec["attackrange"]``,
    ``.get("attackrange", 0) or 0``, ``float(...)`` of one), not a call that
    merely takes one as an argument (``CallContext(..., is_melee=...)``)."""
    if isinstance(value, ast.BoolOp):
        return any(_is_direct_read(v) for v in value.values)
    if isinstance(value, ast.Call):
        func = value.func
        if isinstance(func, ast.Name) and func.id in ("float", "int") and value.args:
            return _is_direct_read(value.args[0])
        if isinstance(func, ast.Attribute) and func.attr == "get" and value.args:
            return _reads_attackrange(value.args[0])
        return False
    if isinstance(value, ast.Subscript):
        return _reads_attackrange(value.slice)
    if isinstance(value, (ast.Name, ast.Attribute)):
        return _reads_attackrange(value)
    return False


def _attackrange_compares(tree):
    """Every Compare that reads an attackrange value, directly or through a
    name assigned from one (``rng = ...get("attackrange")``)."""
    tainted = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Assign, ast.AnnAssign)) and node.value is not None:
            if _is_direct_read(node.value):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                tainted.update(t.id for t in targets if isinstance(t, ast.Name))
    tainted -= _SPLIT_NAMES
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if any(_reads_attackrange(o, frozenset(tainted)) for o in operands):
                found.append(node)
    return found


def _violations(source: str) -> list:
    out = []
    for cmp in _attackrange_compares(ast.parse(source)):
        operands = [cmp.left, *cmp.comparators]
        for o in operands:
            if (
                isinstance(o, ast.Constant)
                and isinstance(o.value, (int, float))
                and not isinstance(o.value, bool)
                and o.value != 0
            ):
                out.append((cmp.lineno, "numeric literal", ast.unparse(cmp)))
        names = {o.id for o in operands if isinstance(o, ast.Name)}
        if names & _SPLIT_NAMES:
            for op in cmp.ops:
                if not isinstance(op, (ast.GtE, ast.Lt)):
                    out.append((cmp.lineno, type(op).__name__, ast.unparse(cmp)))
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
                isinstance(node, ast.Attribute) and node.attr == "is_melee"
                or isinstance(node, ast.Name) and node.id == "MELEE_RANGE_CEILING"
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
