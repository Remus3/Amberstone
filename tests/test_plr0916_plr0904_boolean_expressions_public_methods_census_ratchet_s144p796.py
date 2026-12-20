"""S144-P-796 - ruff PLR0916 (too many boolean expressions) and PLR0904 (too many public methods) are pinned.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLR0916,PLR0904`` (both rules are
preview-only, so ``--preview`` is required) over every tracked ``.py`` that is not test code (a ``tests/`` or
``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite. Neither rule had a ratchet (the size
family PLR0911 / PLR0912 / PLR0913 / PLR0914 / PLR0915 / PLR0917 / PLR1702 was pinned in S144-P-787 to S144-P-795).

PLR0916 - 14 findings in 12 files (re-pinned at the s180 repo landing). Each is one ``if`` or ``elif`` whose test holds more than five boolean operands
(the default ``max-bool-expr``). ruff reports the position of the test expression, and its number is the count of
operand leaves of the test with every nested ``and`` / ``or`` flattened (a comparison, a call or a ``not`` is one
leaf), which the test recomputes from the AST and matches on every site: 10 at 6 operands, 3 at 7, 1 at 8 (the
``gated_lx06_events_check.py`` end-of-file cap check); 13 are ``if`` and 1 is ``elif``; 7 are in ``tools/``; none is
in a frozen or packaged-app module. The idiom is a validator or a shape check that rejects on the first bad field in
one condition (a path-traversal screen, an AST call-shape match, a row-shape check); splitting it into named
predicates is a readability choice per site, so the sites are counted, not rewritten.

PLR0904 - 1 finding: ``RoundStore`` in ``tft/rounds/store.py`` with 29 public methods (the default ``max-public-
methods`` is 20). ruff counts every method of the class body whose name does not start with a single underscore, a
dunder included, so the 28 plain names plus ``__init__`` give 29; the test recomputes that from the AST. The class is
a SQLite store facade (open, put_*, export_*, list / get / iter), so its surface is the API and is counted, not split.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW finding is a new defect: simplify it or add a row here
  on purpose.
- ``test_every_finding_matches_the_ast_and_shape_split_holds`` reads the AST at each finding position.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "PLR0916,PLR0904"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count, per rule.
_CENSUS_BOOL = {
    "coaches/adaptation_hint_digest.py": 2,
    "dashboard/_static.py": 1,
    "dashboard/routes_state.py": 1,
    "ops/loop/intents.py": 1,
    "ops/rc_state_validator.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tools/desktop_e2e/harness.py": 1,
    "tools/ds_parity_map.py": 2,
    "tools/gated_g232_layout_diff.py": 1,
    "tools/gated_g717_arena_readback.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/gated_lx07_recap_check.py": 1,
    "tools/recover_match_via_match_v5.py": 1,
    "tools/tft_cv_accuracy.py": 1,
}
_CENSUS_METHODS = {
    "tft/rounds/store.py": 1,
}

# operand count (ruff's own number) -> number of PLR0916 findings.
_BOOL_SIZES = {6: 9, 7: 4, 8: 2, 10: 1}  # s201 landing merge: re-measured on the merged tree (tools/desktop_e2e/harness.py evidence-name guard widened from 7 to 10 operands; same file, same count)


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, str, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _census(code: str) -> dict[str, int]:
    return dict(Counter(rel for c, rel, _, _, _ in _prod_findings() if c == code))


def _leaves(expr: ast.expr) -> int:
    """Operand leaves of a boolean test with every nested and / or flattened."""
    if isinstance(expr, ast.BoolOp):
        return sum(_leaves(v) for v in expr.values)
    return 1


def _if_at(tree: ast.Module, row: int, col: int) -> ast.If:
    hits = [n for n in ast.walk(tree)
            if isinstance(n, ast.If) and n.test.lineno == row and n.test.col_offset == col]
    assert len(hits) == 1, f"no single if test at {row}:{col}"
    return hits[0]


def _class_at(tree: ast.Module, row: int, col: int) -> ast.ClassDef:
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef) and n.lineno == row]
    assert len(hits) == 1, f"no single class at line {row}"
    # ruff reports a class at the start of its statement; this tree has no decorated or indented finding.
    assert hits[0].col_offset == 0 and col == 0
    return hits[0]


def _is_public(name: str) -> bool:
    return not name.startswith("_") or (name.startswith("__") and name.endswith("__"))


def _public_methods(cls: ast.ClassDef) -> list[str]:
    return [m.name for m in cls.body if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)) and _is_public(m.name)]


def test_production_census_matches_exactly():
    assert _census("PLR0916") == _CENSUS_BOOL, (
        "production PLR0916 census moved: a new many-operand condition is a real finding "
        "(name its predicates, or add a row here on purpose), a missing one means the row is stale"
    )
    assert _census("PLR0904") == _CENSUS_METHODS, (
        "production PLR0904 census moved: a new many-method class is a real finding "
        "(split it, or add a row here on purpose), a missing one means the row is stale"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in (*_CENSUS_BOOL, *_CENSUS_METHODS) if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS_BOOL.values()) == 16
    assert len(_CENSUS_BOOL) == 14
    assert sum(_BOOL_SIZES.values()) == 16
    assert sum(_CENSUS_METHODS.values()) == 1


def test_every_finding_matches_the_ast_and_shape_split_holds():
    trees: dict[str, ast.Module] = {}
    sizes: Counter = Counter()
    kinds: Counter = Counter()
    positions = set()
    methods = []
    for code, rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        if code == "PLR0916":
            match = re.fullmatch(r"Too many Boolean expressions \((\d+) > 5\)", message)
            assert match, message
            node = _if_at(trees[rel], row, col)
            assert _leaves(node.test) == int(match.group(1)), (
                f"{rel}:{row} ruff says {match.group(1)}, AST says {_leaves(node.test)}"
            )
            sizes[int(match.group(1))] += 1
            line = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()[node.lineno - 1].lstrip()
            kinds["elif" if line.startswith("elif") else "if"] += 1
            positions.add((rel, row, col))
        else:
            assert code == "PLR0904", code
            match = re.fullmatch(r"Too many public methods \((\d+) > 20\)", message)
            assert match, message
            cls = _class_at(trees[rel], row, col)
            pub = _public_methods(cls)
            assert len(pub) == int(match.group(1)), f"{rel}:{row} ruff says {match.group(1)}, AST says {len(pub)}"
            methods.append((rel, cls.name, len(pub), "__init__" in pub))
    assert dict(sizes) == _BOOL_SIZES
    assert kinds == {"if": 15, "elif": 1}
    assert len(positions) == 16
    assert methods == [("tft/rounds/store.py", "RoundStore", 29, True)]
    assert sum(n for rel, n in _CENSUS_BOOL.items() if rel.startswith(_RESERVED)) == 0
    assert sum(n for rel, n in _CENSUS_BOOL.items() if rel.startswith("tools/")) == 9


def test_probe_is_live():
    nl = chr(10)
    six = nl.join(("def f(a, b, c, d, e, g):", "    if a and b and c and d and e and g:", "        return 1",
                   "    return 0", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=six)] == ["PLR0916"]
    five = six.replace(" and g:", ":")
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=five) == []
    names = [f"m{i}" for i in range(21)]
    body = nl.join(f"    def {n}(self):{nl}        return 1" for n in names)
    many = f"class C:{nl}{body}{nl}"
    found = [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=many)]
    assert found == ["PLR0904"]
    private = many.replace("def m0(", "def _m0(")
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=private) == []
