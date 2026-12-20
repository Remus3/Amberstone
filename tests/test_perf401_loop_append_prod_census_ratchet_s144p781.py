"""S144-P-781 - ruff PERF401 (a ``for`` loop that only appends to a list) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PERF401`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 147
sites in 107 files (re-pinned at the s180 repo landing; S144-T-2198 cleared one), and the rule had no ratchet. Every site is a ``for`` loop whose body is one ``<list>.append(...)``
expression statement, either bare or under one or more ``if`` guards; ruff suggests ``list.extend`` when the list
may already hold items (122 sites) and a list comprehension when it was just created (25). The four shapes:

- 97 bare appends that ruff would turn into ``list.extend`` (no ``if`` guard).
- 25 guarded appends that ruff would turn into ``list.extend``.
- 10 bare appends that ruff would turn into a list comprehension.
- 15 guarded appends that ruff would turn into a list comprehension.

A comprehension is not always faster or clearer than the loop it replaces, and a 107-file pass would change
no behaviour, so the sites are counted, not rewritten. The census includes packaged-app build scripts
(``tools/build_portable.py``, ``tools/build_python_embed.py``); they are counted here, never edited by this slice.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW production loop-append is a new finding: write the
  comprehension / ``extend``, or add a row here on purpose.
- ``test_every_site_is_a_loop_append_and_shape_split_holds`` reads the AST at each finding position and pins the shape
  (an ``ast.Call`` of ``.append`` that is a whole expression statement directly in a ``for`` body, through zero or more
  ``if`` guards) and the 97 / 25 / 10 / 15 split, so a site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 146 findings in 106 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative). S144-P-1271 cleared one bare
comprehension site in ops/loop/loop_controller.py (``_format_directive_chain``): 145 findings in 106 files.
"""
from __future__ import annotations

import ast
import importlib.util
import json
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

_RULE = "PERF401"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_EXTEND = "Use `list.extend` to create a transformed list"
_COMPREHENSION = "Use a list comprehension to create a transformed list"

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent4_coach_mentor/insight_detector.py": 1,
    "agents/daemon_slayer/_rank_mage.py": 1,
    "agents/daemon_slayer/ability_dps.py": 2,
    "agents/daemon_slayer/ability_hps.py": 2,
    "agents/daemon_slayer/beam.py": 1,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/dps.py": 2,
    "agents/daemon_slayer/ehp.py": 2,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/hps.py": 3,
    "agents/daemon_slayer/hybrid.py": 2,
    "agents/daemon_slayer/mana_sim.py": 1,
    "agents/daemon_slayer/onhit_dps.py": 2,
    "agents/daemon_slayer/rank.py": 1,
    "agents/daemon_slayer/spike_markers.py": 2,
    "coaches/adaptation_hint_cli.py": 2,
    "coaches/brawl_coach.py": 1,
    "composition_advisor.py": 1,
    "core/augment_shadow.py": 1,
    "core/live_benchmark_band_shadow.py": 1,
    "core/live_event_hub.py": 1,
    "core/log_rotation.py": 1,
    "core/log_scrub.py": 1,
    "core/pgr_event_report.py": 3,
    "core/player_gpi.py": 1,
    "core/replay_history.py": 2,
    "core/summoner_spell_wpa.py": 1,
    "dashboard/_champ_select_deterministic.py": 1,
    "dashboard/routes_duo_synergy.py": 2,
    "dashboard/routes_tft.py": 2,
    "docs/_overlap/tally_overlap.py": 3,
    "docs/_rsc_score/calibrate.py": 3,
    "mc/server.py": 1,
    "ops/audit/ds_perm_swarm/run_harness.py": 2,
    "ops/loop/executor.py": 1,
    "ops/loop/inbox_tick.py": 1,
    "ops/loop/interrupt.py": 1,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/repo_review.py": 2,
    "scripts/patch_champion.py": 1,
    "scripts/rewind_catchup.py": 1,
    "scripts/rewind_scraper.py": 1,
    "tft/tft_placement.py": 1,
    "tft/tft_scouting.py": 1,
    "tools/aram_raw_replay.py": 1,
    "tools/build_order_coverage.py": 1,
    "tools/build_portable.py": 2,
    "tools/build_python_embed.py": 1,
    "tools/build_rank_baselines.py": 1,
    "tools/build_third_party_notices.py": 1,
    "tools/console_flash_attribute.py": 2,
    "tools/credential_patterns.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/ds_allyamp_build.py": 1,
    "tools/ds_antitank_build.py": 1,
    "tools/ds_calibration_report.py": 1,
    "tools/ds_cc_conditional_to_json.py": 2,
    "tools/ds_cross_eval/aggregate.py": 3,
    "tools/ds_extendedduel_build.py": 1,
    "tools/ds_mobility_build.py": 1,
    "tools/ds_objdamage_build.py": 1,
    "tools/ds_patch_diff.py": 1,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_sustain_build.py": 1,
    "tools/ds_threatrange_build.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_zonecontrol_build.py": 1,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_ds_flag_eyeball.py": 1,
    "tools/gated_g237_lband_shadow.py": 1,
    "tools/gated_g303_variant_reach.py": 2,
    "tools/gated_g417_onhit_render.py": 1,
    "tools/gated_g418_jhin_lethality.py": 2,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_g714_hp_curve.py": 1,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_lx02_payload_check.py": 1,
    "tools/gated_lx07_recap_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 1,
    "tools/gated_tft_live_keys.py": 2,
    "tools/gated_tft_lt02r.py": 3,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/gated_tls_2999_probe.py": 1,
    "tools/gated_vision_pillow.py": 2,
    "tools/gen_archmap.py": 1,
    "tools/hz_mismatch_diagnose.py": 1,
    "tools/lcu_agent.py": 1,
    "tools/lcu_push_watcher.py": 1,
    "tools/match_monitor.py": 1,
    "tools/moon_sync_poller.py": 1,
    "tools/outbound_reciprocity_check.py": 2,
    "tools/overlay_legibility_preview.py": 1,
    "tools/p3_ascii_sweep.py": 1,
    "tools/probe_101qq_hero_rank_double.py": 1,
    "tools/progress_watch.py": 2,
    "tools/pytest_guard.py": 1,
    "tools/rc_facts.py": 1,
    "tools/rm_id_registry.py": 1,
    "tools/stop_claim_gate.py": 3,
    "tools/validate_loadouts.py": 1,
    "tools/vision_atlas_validate.py": 3,
    "tools/web_ascii_sweep.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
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


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _loop_append_at(tree: ast.Module, row: int, col: int) -> tuple[bool, bool]:
    """(is a bare ``.append`` statement in a for body, is under an ``if`` guard) for the call at (row, col)."""
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    hits = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and n.lineno == row and n.col_offset == col]
    assert len(hits) == 1, f"no single call at {row}:{col}"
    call = hits[0]
    is_append = isinstance(call.func, ast.Attribute) and call.func.attr == "append"
    stmt = parents[call]
    if not (is_append and isinstance(stmt, ast.Expr)):
        return False, False
    node, guarded = parents[stmt], False
    while isinstance(node, ast.If):
        guarded = True
        node = parents[node]
    return isinstance(node, ast.For), guarded


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PERF401 census moved: a new loop-append is a real finding "
        f"(write the comprehension or extend, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # S144-T-2868: -1 row, tools/credential_history_scan.py run_push now extends.
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 143
    assert len(_CENSUS) == 104


def test_every_site_is_a_loop_append_and_shape_split_holds():
    """Each finding is a bare ``.append`` statement in a ``for`` body; the extend / comprehension x guard split holds."""
    trees: dict[str, ast.Module] = {}
    split: Counter = Counter()
    for rel, row, col, message in _prod_findings():
        if rel not in trees:
            trees[rel] = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        in_loop, guarded = _loop_append_at(trees[rel], row, col)
        assert in_loop, f"{rel}:{row}:{col} is not a bare .append statement in a for body"
        assert message in (_EXTEND, _COMPREHENSION), message
        split[(message == _EXTEND, guarded)] += 1
    assert sum(split.values()) == 143
    assert split == {(True, False): 95, (True, True): 23, (False, False): 10, (False, True): 15}


def test_probe_is_live():
    """The isolated run reports a loop-append and nothing for the comprehension that replaces it."""
    nl = chr(10)
    loop = nl.join(("def f(xs):", "    out = []", "    for x in xs:", "        out.append(x + 1)", "    return out", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=loop)] == ["PERF401"]
    comp = nl.join(("def f(xs):", "    return [x + 1 for x in xs]", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=comp) == []
