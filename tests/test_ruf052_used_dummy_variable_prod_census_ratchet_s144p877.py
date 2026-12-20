"""S144-P-877 - ruff RUF052 (a local "dummy" variable that is in fact used, a preview rule) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --preview --target-version py39 --select RUF052`` (ruff 0.17.3, the CI pin)
over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 678 findings in 86 files (re-pinned at the s180 repo landing), and no test named the rule (``ruff.toml`` does not
select it and the stable rule set reports nothing for it). Every finding is one "Local dummy variable `_x` is
accessed" message anchored on the BINDING of a leading-underscore name inside a function (not on the read). The shapes,
read from the AST:

- 597 findings sit on an assignment-target ``ast.Name`` (a plain assignment, a loop or ``with`` target, a tuple
  unpack); 80 sit on the name of an ``except ... as _x`` handler, and those 80 are 40 handlers reported twice each.
  The 677 findings are therefore 637 distinct positions (597 reported once, 40 reported twice).
- every anchor's span is exactly the name; the name is never ``_`` or a dunder; the name is read (a Load) somewhere
  in the function that binds it, which is the rule's own condition.
- 558 distinct (file, name) pairs: the same few names recur (``_e`` and ``_exc`` for exceptions, ``_key``, ``_sched``).
- 41 findings are in frozen or packaged-app modules (``app/``, ``main.py``, ``core/log_setup.py``,
  ``core/moon_proxy.py``, ``lcu/lcu_client.py``, ``ops/rc_dev_runtime.py``, ``ops/rc_supervisor.py``), so a tree-wide
  rename would reach them; the sites are counted, not rewritten.

The idiom is deliberate: an underscore prefix is how this tree keeps a local from shadowing a module-level name or a
builtin (``_e`` for an exception, ``_key`` for a loop variable, ``_exc``), and renaming 638 bindings would touch frozen
modules and hundreds of unrelated lines for no behaviour gain, so the sites are counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW read of an underscore local is a new finding: rename the
  variable, or add a row here on purpose.
- ``test_every_finding_sits_on_a_binding_that_is_read`` reads the AST at each finding position.
- The rule is preview-only: ``test_rule_is_preview_only`` fails if a stable ruff starts reporting it, so a promoted
  rule is re-measured instead of silently double-counted.

Test code is not pinned. The run uses NO config (``--isolated``). Run it under the CI ruff (0.17.3); a different ruff
may count differently (S144-P-874 measured the same trap for E272).

Re-pinned at the s197 true-audit landing to the merged tree: 673 findings in 85 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULES = "RUF052"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_RESERVED = ("ops/launcher/", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/", "lcu/lcu_client.py",
             "main.py", "core/log_setup.py", "core/moon_proxy.py", "core/game_snapshot.py")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_champion_cc_mitigation_overrides.py": 1,
    "agents/daemon_slayer/_champion_spell_shield_overrides.py": 1,
    "agents/daemon_slayer/_passive_ally_grant_overrides.py": 3,
    "agents/daemon_slayer/_passive_resist_overrides.py": 1,
    "agents/daemon_slayer/_passive_survival_window_overrides.py": 1,
    "agents/daemon_slayer/_rank_mage.py": 3,
    "agents/daemon_slayer/ability_dps.py": 14,
    "agents/daemon_slayer/ability_hps.py": 4,
    "agents/daemon_slayer/burst.py": 36,
    "agents/daemon_slayer/combo.py": 1,
    "agents/daemon_slayer/dps.py": 35,
    "agents/daemon_slayer/ehp.py": 28,
    "agents/daemon_slayer/hybrid.py": 9,
    "agents/daemon_slayer/rank.py": 4,
    "agents/supervisor.py": 5,
    "app/__init__.py": 1,
    "app/_game_lifecycle.py": 18,
    "coach_integration/_coach.py": 49,
    "coach_integration/_sr_prompt.py": 3,
    "coach_integration/archetype_dispatch.py": 5,
    "coaches/_adaptation_common.py": 1,
    "coaches/_base_coach.py": 17,
    "coaches/adaptation_hint_cli.py": 4,
    "coaches/aram_coach.py": 53,
    "coaches/arena_coach.py": 20,
    "coaches/brawl_coach.py": 22,
    "coaches/loadout_resolver.py": 3,
    "coaches/tft_coach.py": 3,
    "core/archetype_picks.py": 2,
    "core/cost_tracker.py": 2,
    "core/daemon_slayer_client.py": 21,
    "core/event_callouts.py": 2,
    "core/feature_policy.py": 2,
    "core/liveclient_cache.py": 2,
    "core/log_setup.py": 3,
    "core/match_db.py": 2,
    "core/metrics_cache.py": 2,
    "core/moon_proxy.py": 3,
    "core/obs_publisher.py": 1,
    "core/resource_manager.py": 1,
    "core/smoothed_rates_101qq.py": 1,
    "core/sr_aram_worker.py": 2,
    "core/tft_worker.py": 4,
    "core/vision_routing.py": 1,
    "core/vision_tracker.py": 1,
    "dashboard/_deterministic_coaching.py": 1,
    "dashboard/_handler.py": 1,
    "dashboard/_liveclient.py": 4,
    "dashboard/_state_builder.py": 10,
    "dashboard/builders_last_match.py": 1,
    "dashboard/builders_lcu_enrich.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_diag.py": 1,
    "dashboard/routes_state.py": 8,
    "dashboard/routes_static.py": 1,
    "game_reader/snapshot_normalizer.py": 11,
    "lcu/champ_select_shape.py": 4,
    "lcu/lcu_client.py": 2,
    "lcu/lcu_postgame_collector.py": 1,
    "lcu/lcu_rune_writer.py": 2,
    "lcu/snapshot_shape.py": 6,
    "main.py": 11,
    "modes/shared_vision.py": 5,
    "ops/rc_dev_runtime.py": 1,
    "ops/rc_self_monitor.py": 8,
    "ops/rc_supervisor.py": 2,
    "ops/rc_transactional_deploy.py": 1,
    "performance_tracker.py": 39,
    "scripts/data_pipeline.py": 1,
    "tft/tft_coach_engine.py": 59,
    "tft/tft_live_analysis.py": 28,
    "tft/tft_vision_reader.py": 2,
    "tools/calibrate_vision.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 1,
    "tools/lcu_agent.py": 2,
    "tools/phase_watcher.py": 1,
    "tools/rc_facts.py": 5,
    "tools/repair_mojibake.py": 3,
    "tools/replay_laning_verdict_validate.py": 3,
    "tools/run_phase2_perf.py": 2,
    "tools/screen_agent.py": 1,
    "tools/strip_smart_quotes.py": 3,
    "vision_server/_inference.py": 10,
}

# Measured from the AST (see the module docstring): anchor kind, distinct positions and their multiplicity.
# S144-P-1244: -3 more (core/config_validator.py _KNOWN_MODES, _KNOWN_FEATURES, _VALID_DECISIONS hoisted).
# s144 true-audit cycle 827: -1 (vision_server/_inference.py _raw_txt).
# S144-R-99: tft/tft_coach_engine.py (the level clamp moved out of _parse_response, the round sanitiser removed): -18.
# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_KINDS = {"assign": 567, "except": 74}
_POSITIONS = 604
_MULTIPLICITY = {1: 567, 2: 37}
_DISTINCT_NAMES = 530

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_MESSAGE = re.compile(r"Local dummy variable `(_[^`]+)` is accessed")


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
    if preview:
        cmd.insert(5, "--preview")
    proc = subprocess.run(
        cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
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


def _prod_findings() -> list[tuple[str, int, int, int, str]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], d
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1,
                        d["message"]))
    return sorted(out)


def _anchor(tree: ast.Module, lines: list[str], row: int, col: int, end: int, name: str) -> tuple[ast.AST, str]:
    """The binding the finding sits on: an assignment-target Name, or an ``except ... as name`` handler."""
    assert lines[row - 1][col:end] == name, f"line {row} does not hold {name} at {col}:{end}"
    names = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == name and n.lineno == row
             and n.col_offset == col]
    if names:
        assert len(names) == 1 and isinstance(names[0].ctx, ast.Store), f"line {row}: {name} is not a binding"
        return names[0], "assign"
    handlers = [n for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler) and n.name == name
                and n.lineno == row]
    assert len(handlers) == 1, f"line {row}: {name} is neither a Store target nor one except handler name"
    return handlers[0], "except"


def _scope_of(tree: ast.Module, node: ast.AST) -> ast.AST:
    parents = {id(c): p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    cur = parents.get(id(node))
    while cur is not None and not isinstance(cur, _FUNCS):
        cur = parents.get(id(cur))
    assert cur is not None, "a finding outside any function"
    return cur


def _is_read_in(scope: ast.AST, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name and isinstance(n.ctx, ast.Load) for n in ast.walk(scope))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production RUF052 census moved: a new read of an underscore local is a real finding "
        "(rename the variable, or add a row here on purpose), "
        f"a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 641
    assert len(_CENSUS) == 83
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith(_RESERVED)) == 41


def _measure() -> tuple[Counter, Counter, set]:
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    kinds: Counter = Counter()
    per_position: Counter = Counter()
    names = set()
    for rel, row, col, end, message in _prod_findings():
        match = _MESSAGE.fullmatch(message)
        assert match, message
        name = match.group(1)
        assert name != "_" and not (name.startswith("__") and name.endswith("__")), name
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            trees[rel] = (ast.parse(text), text.splitlines())
        tree, lines = trees[rel]
        node, kind = _anchor(tree, lines, row, col, end, name)
        assert _is_read_in(_scope_of(tree, node), name), f"{rel}:{row} {name} is never read in its function"
        kinds[kind] += 1
        per_position[(rel, row, col)] += 1
        names.add((rel, name))
    return kinds, per_position, names


def test_every_finding_sits_on_a_binding_that_is_read():
    kinds, per_position, names = _measure()
    assert dict(kinds) == _KINDS
    assert len(per_position) == _POSITIONS
    assert Counter(per_position.values()) == _MULTIPLICITY
    assert len(names) == _DISTINCT_NAMES


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_a_read_of_an_underscore_local_but_not_the_near_misses():
    """Positive control: a ``_x`` local that is read is flagged (on its binding); ``_``, a dunder, a plain name and an
    underscore name that is never read are not."""
    src = (
        "def f(items):\n"
        "    _key = len(items)\n"  # row 2: flagged (the binding of a name that is read below)
        "    return _key + 1\n"
        "def g(items):\n"
        "    _unused = len(items)\n"  # never read: not flagged
        "    return items\n"
        "def h(items):\n"
        "    _ = len(items)\n"
        "    __x__ = 1\n"
        "    return _, __x__\n"  # `_` and a dunder: not flagged
        "def k(items):\n"
        "    key = len(items)\n"
        "    return key\n"  # plain name: not flagged
    )
    found = [(d["location"]["row"], d["message"]) for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src)]
    assert found == [(2, "Local dummy variable `_key` is accessed")]
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=src, preview=False) == []
