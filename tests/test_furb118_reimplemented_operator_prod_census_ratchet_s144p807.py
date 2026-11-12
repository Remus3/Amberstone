"""S144-P-807 - ruff FURB118 (a lambda or def that reimplements an ``operator`` function, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select FURB118`` over every tracked
``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3
suite: 108 findings in 65 files, and the rule had no ratchet. Ruff anchors a finding on the ``lambda`` keyword or on the
``def`` NAME. 105 are a ``lambda`` and 3 a one-return ``def``. 101 want ``operator.itemgetter`` (a subscript or a tuple of
subscripts) and 7 want a comparison operator (``eq``, ``ne``, ``lt``, ``le``, ``gt``, ``ge``, ``contains``, one each).
Of the 105 lambdas, 72 are the ``key=`` of a ``sorted`` / ``sort`` / ``max`` / ``min`` call, 18 are an element of a tuple
and 15 a value in a dict (a table of comparison functions). 20 sit in 16 files under ``tools/``; none is in a frozen
file. The sites are counted, not rewritten: swapping a lambda for ``operator.itemgetter(0)`` is not a behaviour change,
and 108 import edits across the tree are churn with a regression risk for no gain.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW reimplemented operator is a new finding: use the
  ``operator`` function, or add a row here on purpose.
- ``test_every_site_is_a_lambda_or_def_with_the_pinned_splits`` reads each finding's node by position and pins the node
  kind, the operator wanted and the lambda's parent, so a site cannot change kind under a count that happens to stay
  level.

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

_RULES = "FURB118"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent2_backend/win_reconcile.py": 1,
    "agents/daemon_slayer/beam.py": 2,
    "agents/daemon_slayer/cc_conditional.py": 1,
    "coaches/adaptation_hint_aggregates.py": 2,
    "coaches/champ_pool_recommender.py": 1,
    "core/augment_external_source.py": 1,
    "core/build_planner/relax.py": 7,
    "core/build_planner/replan.py": 1,
    "core/champ_select_advisor_deterministic.py": 1,
    "core/defensive_picks.py": 1,
    "core/ds_calibration_agreement.py": 1,
    "core/item_wpa.py": 1,
    "core/lcu_mastery.py": 1,
    "core/liveclient_coerce.py": 1,
    "core/minimap_blob_detect.py": 1,
    "core/moment_marks.py": 1,
    "core/opening_tendency.py": 1,
    "core/pgr_event_report.py": 2,
    "core/player_gpi.py": 8,
    "core/precomputed_replay_narrative.py": 1,
    "core/rune_wpa.py": 1,
    "core/skill_wpa.py": 1,
    "core/summoner_spell_wpa.py": 1,
    "core/vision_atlas_precompute.py": 1,
    "dashboard/_state_builder.py": 1,
    "dashboard/_static.py": 1,
    "dashboard/builders_lcu_enrich.py": 1,
    "dashboard/routes_adaptive_summoners.py": 1,
    "dashboard/routes_loop_monitor.py": 3,
    "docs/_overlap/tally_overlap.py": 2,
    "docs/_rsc_score/calibrate.py": 9,
    "docs/_rsc_score/calibrate_rep.py": 9,
    "item_advisor.py": 1,
    "lib/game_data/build.py": 1,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 2,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit.py": 1,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py": 1,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py": 1,
    "ops/audit/ds_perm_swarm/run_harness.py": 1,
    "ops/audit/opponent_prior_gonogo.py": 1,
    "ops/loop/repo_review.py": 2,
    "scripts/audit_api_surface.py": 1,
    "scripts/champion_drift_alerts.py": 1,
    "scripts/fetch_cdragon_tft.py": 1,
    "scripts/repair_tft_match_rows.py": 1,
    "tft/cv/ocr_fields.py": 1,
    "tft/engine/comps.py": 3,
    "tft/engine/milestones.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tools/daemon_slayer_pickban_targets_generate.py": 2,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/ds_cc_conditional_to_json.py": 2,
    "tools/ds_cross_eval/probe_champion.py": 1,
    "tools/ds_execute_prefilter.py": 1,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_windup_offset_compare.py": 1,
    "tools/gated_g240_ratio_spot.py": 1,
    "tools/gated_g245_spawn_stream.py": 2,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_lx06_events_check.py": 1,
    "tools/gated_y01_chain_report.py": 1,
    "tools/mine_event_patterns.py": 1,
    "tools/stop_claim_gate.py": 2,
    "tools/tft_cv_accuracy.py": 1,
    "tools/vision_atlas_validate.py": 1,
}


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
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _operator(message: str) -> str:
    match = re.search(r"operator\.(\w+)", message)
    assert match, f"no operator name in {message!r}"
    return match.group(1)


def _site(source: str, row: int, col: int) -> tuple[ast.AST, ast.AST]:
    """The lambda / def node at a finding position, and its parent."""
    tree = ast.parse(source)
    parent = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parent[child] = node
    # Ruff anchors a lambda on the ``lambda`` keyword but a def on its NAME, four columns after ``def``.
    found = [n for n in ast.walk(tree)
             if n.__class__ in (ast.Lambda, ast.FunctionDef) and n.lineno == row
             and n.col_offset + (4 if isinstance(n, ast.FunctionDef) else 0) == col]
    assert len(found) == 1, f"row {row}: expected exactly one lambda / def at the finding, got {len(found)}"
    return found[0], parent[found[0]]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FURB118 census moved: a new reimplemented operator is a real finding (use the operator "
        f"function, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 108
    assert len(_CENSUS) == 65
    assert _CENSUS["core/player_gpi.py"] == 8
    tools = {rel: n for rel, n in _CENSUS.items() if rel.startswith("tools/")}
    assert (len(tools), sum(tools.values())) == (16, 20)
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_every_site_is_a_lambda_or_def_with_the_pinned_splits():
    """Each finding is a lambda or a one-return def; the node-kind, operator and lambda-parent splits are exact."""
    kinds: Counter = Counter()
    wanted: Counter = Counter()
    parents: Counter = Counter()
    checked = 0
    for rel, row, col, message in _prod_findings():
        node, par = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        kinds[type(node).__name__] += 1
        wanted[_operator(message)] += 1
        if isinstance(node, ast.Lambda):
            parents["key_keyword" if isinstance(par, ast.keyword) and par.arg == "key" else type(par).__name__] += 1
        else:
            assert len(node.body) == 1 and isinstance(node.body[0], ast.Return), f"{rel}:{row} is not a one-return def"
        checked += 1
    assert checked == 108
    assert dict(kinds) == {"Lambda": 105, "FunctionDef": 3}, f"the node-kind split moved: {dict(kinds)}"
    assert dict(wanted) == {"itemgetter": 101, "eq": 1, "ne": 1, "lt": 1, "le": 1, "gt": 1, "ge": 1, "contains": 1}, (
        f"the operator split moved: {dict(wanted)}"
    )
    assert dict(parents) == {"key_keyword": 72, "Tuple": 18, "Dict": 15}, f"the lambda-parent split moved: {dict(parents)}"


def test_probe_flags_a_lambda_and_a_def_but_not_a_non_operator_body():
    """Positive control: the rule sees a subscript lambda, a compare lambda and a def, and skips arithmetic and calls."""
    src = (
        "rows = [(1, 2)]\n"
        "a = sorted(rows, key=lambda r: r[0])\n"
        "b = (lambda x, y: x == y)\n"
        "c = sorted(rows, key=lambda r: r[0] + 1)\n"
        "d = sorted(rows, key=lambda r: len(r))\n"
        "def pick(r):\n"
        "    return r[1]\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["message"])
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [(row, _operator(msg)) for row, _, msg in found] == [(2, "itemgetter"), (3, "eq"), (6, "itemgetter")]
    kinds = [type(_site(src, row, col)[0]).__name__ for row, col, _ in found]
    assert kinds == ["Lambda", "Lambda", "FunctionDef"]
