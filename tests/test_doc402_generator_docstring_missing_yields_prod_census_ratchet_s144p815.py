"""S144-P-815 - ruff DOC402 (a generator whose docstring has no ``Yields`` section, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select DOC402`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
40 findings in 34 files (re-pinned at the s180 repo landing), and the rule had no ratchet. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the function's DOCSTRING statement (the first
statement of the body), not on the ``def``. Every site is a function whose own scope (nested functions, lambdas and
classes excluded) holds a ``yield`` / ``yield from`` and whose docstring has no Google-style ``Yields:`` section: 31 plain
generators and 9 ``@contextmanager`` generators (3 spelled ``contextmanager``, 6 ``contextlib.contextmanager``).

The sites are counted, not rewritten, on purpose: each docstring already states what the generator yields in a prose
sentence (or its name says it: ``iter_*``, ``_name_keys``); a ``Yields:`` block per site is churn with no behaviour
change. Two rows (``ops/loop/slots.py``, ``ops/loop/winmutex.py``) sit in the cross-repo byte-identical pair pinned by
``SHARED_SHA256``, so those docstrings cannot be edited from this tree at all; they are pinned by name so the pair
gaining or losing a row is a visible edit. A NEW finding is a generator that should say what it yields (document it) or
another deliberate prose docstring (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_documented_generator`` reads each finding's function by the docstring position and pins its
  shape (a docstring first statement, a yield in the function's own scope, no ``Yields`` section line) and the per-file
  split between plain generators and decorated (context manager) ones, so a site cannot change kind under a count that
  happens to stay level.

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

_RULES = "DOC402"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent1_lead/scheduler.py": 2,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 1,
    "agents/daemon_slayer/abilities.py": 1,
    "core/branch_review.py": 1,
    "core/build_order_precompute.py": 1,
    "core/build_planner/champ_kit_data.py": 1,
    "core/build_planner/kit_synergy.py": 1,
    "core/champion_movespeed.py": 1,
    "core/cost_tracker.py": 1,
    "core/live_benchmark_band.py": 1,
    "core/meta_crawl.py": 1,
    "core/minimap_identity.py": 1,
    "core/patch_impact.py": 1,
    "core/pickban_targets.py": 1,
    "core/riot_api.py": 2,
    "core/sgp_client.py": 1,
    "core/vision_template_match.py": 1,
    "dashboard/routes_diag.py": 1,
    "lib/game_data/lua_text.py": 1,
    "modules/cache_engine.py": 1,
    "ops/loop/executor.py": 1,
    "ops/loop/slots.py": 1,
    "ops/loop/usage_cause.py": 1,
    "ops/loop/winmutex.py": 1,
    "scripts/repair_tft_match_rows.py": 1,
    "tools/aram_raw_replay.py": 1,
    "tools/credential_history_scan.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/det_coach_shadow_report.py": 1,
    "tools/gated_g714_hp_curve.py": 1,
    "tools/sibling_name_sweep.py": 2,
    "tools/stop_claim_gate.py": 3,
    "tools/unresolved_token_scan.py": 1,  # S144-P-1104: a dead generator def dropped
    "vision_server/_reap.py": 1,
}

# repo-relative file -> sites split by kind: "gen" = undecorated generator, "cm" = decorated (contextmanager).
_KINDS = {
    "agents/agent1_lead/scheduler.py": {"cm": 2},
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": {"gen": 1},
    "agents/daemon_slayer/abilities.py": {"gen": 1},
    "core/branch_review.py": {"gen": 1},
    "core/build_order_precompute.py": {"gen": 1},
    "core/build_planner/champ_kit_data.py": {"gen": 1},
    "core/build_planner/kit_synergy.py": {"gen": 1},
    "core/champion_movespeed.py": {"gen": 1},
    "core/cost_tracker.py": {"cm": 1},
    "core/live_benchmark_band.py": {"gen": 1},
    "core/meta_crawl.py": {"gen": 1},
    "core/minimap_identity.py": {"gen": 1},
    "core/patch_impact.py": {"gen": 1},
    "core/pickban_targets.py": {"gen": 1},
    "core/riot_api.py": {"cm": 2},
    "core/sgp_client.py": {"gen": 1},
    "core/vision_template_match.py": {"gen": 1},
    "dashboard/routes_diag.py": {"gen": 1},
    "lib/game_data/lua_text.py": {"gen": 1},
    "modules/cache_engine.py": {"cm": 1},
    "ops/loop/executor.py": {"gen": 1},
    "ops/loop/slots.py": {"cm": 1},
    "ops/loop/usage_cause.py": {"gen": 1},
    "ops/loop/winmutex.py": {"cm": 1},
    "scripts/repair_tft_match_rows.py": {"cm": 1},
    "tools/aram_raw_replay.py": {"gen": 1},
    "tools/credential_history_scan.py": {"gen": 1},
    "tools/daemon_slayer_extract.py": {"gen": 1},
    "tools/det_coach_shadow_report.py": {"gen": 1},
    "tools/gated_g714_hp_curve.py": {"gen": 1},
    "tools/sibling_name_sweep.py": {"gen": 2},
    "tools/stop_claim_gate.py": {"gen": 3},
    "tools/unresolved_token_scan.py": {"gen": 1},
    "vision_server/_reap.py": {"gen": 1},
}

_SHARED_PAIR = ("ops/loop/slots.py", "ops/loop/winmutex.py")
_YIELDS_SECTION = re.compile(r"^\s*Yields:?\s*$", re.MULTILINE)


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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _own_yields(func: ast.AST) -> int:
    """Count ``yield`` / ``yield from`` in the function's own scope (nested scopes are not the function's)."""
    count = 0
    stack = list(ast.iter_child_nodes(func))
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)):
            continue
        if isinstance(node, (ast.Yield, ast.YieldFrom)):
            count += 1
        stack.extend(ast.iter_child_nodes(node))
    return count


def _site(source: str, row: int, col: int) -> str:
    """Kind ("gen" or "cm") of the generator whose docstring statement sits at a finding position."""
    tree = ast.parse(source)
    found = [
        n for n in ast.walk(tree)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.body
        and isinstance(n.body[0], ast.Expr) and (n.body[0].lineno, n.body[0].col_offset) == (row, col)
    ]
    assert len(found) == 1, f"row {row}: expected exactly one function docstring at the finding, got {len(found)}"
    node = found[0]
    doc = ast.get_docstring(node)
    assert doc, f"row {row}: the first statement is not a docstring"
    assert _own_yields(node) >= 1, f"row {row}: {node.name} has no yield in its own scope"
    assert not _YIELDS_SECTION.search(doc), f"row {row}: {node.name} already has a Yields section"
    return "cm" if node.decorator_list else "gen"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production DOC402 census moved: a new finding is a generator that should say what it yields (document it) "
        f"or another deliberate prose docstring (add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 39
    assert len(_CENSUS) == 34
    assert sorted(set(_CENSUS.values())) == [1, 2, 3]
    assert set(_KINDS) == set(_CENSUS)
    assert all(sum(kinds.values()) == _CENSUS[rel] for rel, kinds in _KINDS.items())
    assert sum(k.get("gen", 0) for k in _KINDS.values()) == 30
    assert sum(k.get("cm", 0) for k in _KINDS.values()) == 9
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"
    assert [rel for rel in _CENSUS if rel in _SHARED_PAIR] == list(_SHARED_PAIR), "the byte-pinned pair moved"


def test_every_site_is_a_documented_generator():
    """Each finding is a docstring-first generator with no Yields section, split per file as pinned."""
    kinds: dict[str, Counter] = {}
    checked = 0
    for rel, row, col in _prod_findings():
        kind = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        kinds.setdefault(rel, Counter())[kind] += 1
        checked += 1
    assert checked == 39
    assert {rel: dict(c) for rel, c in kinds.items()} == _KINDS


def test_probe_flags_an_undocumented_generator_but_not_a_documented_or_plain_function():
    """Positive control: the rule sees a prose-only generator, skips a ``Yields:`` one, a plain function and a nested yield."""
    src = (
        "def gen():\n"
        '    """Yield the numbers."""\n'
        "    yield 1\n"
        "\n"
        "def documented():\n"
        '    """Numbers.\n'
        "\n"
        "    Yields:\n"
        "        int: a number.\n"
        '    """\n'
        "    yield 1\n"
        "\n"
        "def plain():\n"
        '    """Return the numbers."""\n'
        "    return 1\n"
        "\n"
        "def outer():\n"
        '    """Return a generator factory."""\n'
        "    def inner():\n"
        "        yield 1\n"
        "    return inner\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _ in found] == [2]
    assert _site(src, *found[0]) == "gen"
