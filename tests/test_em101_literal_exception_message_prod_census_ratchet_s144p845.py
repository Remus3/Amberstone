"""S144-P-845 - ruff EM101 (a string literal passed straight to an exception) is pinned as an exact production census.

ruff.toml selects only E, F, I, UP, B and BLE, so the flake8-errmsg family (``EM``) is never run and no test named
EM101. Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select EM101`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
507 findings in 186 files (re-pinned at the s180 repo landing). It is a STABLE rule (a ``--preview`` run reports the same 507). Ruff anchors one finding on
the string literal itself. Every site is the FIRST argument of the call in a ``raise Name(...)`` statement (501 name a
bare class, 6 an attribute such as ``mod.Error``), 484 on one line and 23 a string that spans lines. 75 distinct
exception names carry them, ValueError 168 and SystemExit 47 the two largest, then RuntimeError 22, InputError 21,
TypeError 17 and _FallbackError 16. One frozen file carries a row (lcu/lcu_client.py 1): counted, never edited,
pinned by name. Four ops/launcher files (51 findings: updater.py 29, service_host.py 19, update_cycle.py 2,
first_run.py 1) are packaging-owned: counted only.

The sites are counted, not rewritten, on purpose: ``raise E("msg")`` and ``msg = "msg"; raise E(msg)`` build the same
exception and the same traceback text; the rule exists to keep a traceback from echoing the source line twice, which
buys no behaviour here and would touch 185 files, one frozen. A NEW finding is a new literal-message raise: either
assign the message to a variable first, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_first_argument_of_a_raise_call`` re-reads each finding's source span, finds the enclosing
  ``raise Name(...)`` by position and pins the exception-name split, the line-span split and the callee shape, so a
  site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml select list cannot hide a finding.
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

_RULES = "EM101"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 1,
    "agents/_supervisor_ephemeral.py": 3,
    "agents/_supervisor_http.py": 2,
    "agents/agent2_backend/pipeline/orchestrator.py": 7,
    "agents/agent7_context/input_parser.py": 6,
    "agents/agent7_context/ui_feedback.py": 1,
    "agents/agent7_context/warm_session.py": 3,
    "agents/daemon_slayer/_effects_types.py": 2,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/cc_conditional.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/daemon_slayer/hps.py": 1,
    "agents/daemon_slayer/server.py": 1,
    "agents/supervisor.py": 1,
    "coaches/rune_pages.py": 4,
    "coaches/sr_draft_profile.py": 2,
    "coaches/sr_user_builds.py": 5,
    "core/aram_comp_verdict.py": 3,
    "core/aram_item_interaction.py": 3,
    "core/augment_external_source.py": 3,
    "core/auto_accept_pref.py": 1,
    "core/base_worker.py": 1,
    "core/build_planner/planner.py": 1,
    "core/build_planner/relax.py": 9,
    "core/build_planner/replan.py": 1,
    "core/claude_project.py": 1,
    "core/coaching_timestamps.py": 1,
    "core/comp_coverage.py": 2,
    "core/damage_mix.py": 2,
    "core/disk_guard.py": 1,
    "core/draft_elo_db.py": 3,
    "core/ds_calibration.py": 1,
    "core/ds_onhit_ap_roster.py": 1,
    "core/ds_support_route_overrides.py": 1,
    "core/failed_load_gate.py": 1,
    "core/hot_reload.py": 1,
    "core/http_head_deadline.py": 1,
    "core/hud_settings.py": 1,
    "core/item_wpa.py": 1,
    "core/lcu_events.py": 2,
    "core/lcu_mastery.py": 2,
    "core/lcu_pool.py": 2,
    "core/league_settings.py": 1,
    "core/live_metrics.py": 2,
    "core/live_session_recorder.py": 2,
    "core/math_core.py": 5,
    "core/moment_marks.py": 1,
    "core/post_game_score.py": 2,
    "core/pro_match_index.py": 1,
    "core/provider_cascade.py": 2,
    "core/rank_tier_source.py": 2,
    "core/raw_documents.py": 5,
    "core/replay_analysis.py": 2,
    "core/replay_camera.py": 6,
    "core/replay_history.py": 2,
    "core/riot_retry.py": 2,
    "core/rofl_stats_backfill.py": 1,
    "core/rune_wpa.py": 1,
    "core/sgp_client.py": 1,
    "core/skill_wpa.py": 1,
    "core/summoner_spell_wpa.py": 1,
    "core/synergy_external_source.py": 2,
    "dashboard/_deterministic_coaching.py": 3,
    "dashboard/_handler.py": 1,
    "dashboard/_idempotency.py": 3,
    "dashboard/_writers.py": 1,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_dictionary.py": 5,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 2,
    "dashboard/routes_duo_synergy.py": 1,
    "dashboard/routes_scouting.py": 1,
    "dashboard/server.py": 1,
    "docs/_rescore/aggregation_sweep.py": 2,
    "docs/_rescore/band_recompute.py": 2,
    "docs/_rsc_score/calibrate.py": 1,
    "docs/_rsc_score/calibrate_rep.py": 1,
    "lcu/lcu_client.py": 1,
    "lcu/lcu_rune_writer.py": 3,
    "lib/ddragon/fetch.py": 1,
    "lib/game_data/build.py": 1,
    "lib/game_data/lua_text.py": 2,
    "lib/game_data/sources.py": 4,
    "lib/modes.py": 4,
    "lib/scrapers/_base.py": 5,
    "mc/handler.py": 1,
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 19,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 29,
    "ops/loop/adjudicator.py": 1,
    "ops/loop/claude_stub.py": 1,
    "ops/loop/done_sentinel.py": 1,
    "ops/loop/drain_waves_2_3.py": 1,
    "ops/loop/fleet_route.py": 9,
    "ops/loop/intents.py": 3,
    "ops/loop/interrupt.py": 1,
    "ops/loop/lane_launcher.py": 4,
    "ops/loop/lanes.py": 2,
    "ops/loop/scratch_root.py": 1,
    "ops/loop/steer.py": 2,
    "ops/phase3_setup.py": 2,
    "ops/rc_transactional_deploy.py": 12,
    "scripts/build_spell_cast_rates.py": 2,
    "scripts/champion_drift_alerts.py": 5,
    "scripts/discover_champion_codes.py": 2,
    "scripts/fetch_cdragon_tft.py": 2,
    "scripts/fetch_external_tft_meta.py": 2,
    "scripts/precommit_pycompile.py": 5,
    "scripts/repair_tft_match_rows.py": 1,
    "scripts/rewind_catchup.py": 1,
    "scripts/tft_patch_delta.py": 1,
    "scripts/validate_build_data.py": 1,
    "tft/assets/icon_cache.py": 1,
    "tft/cv/profile.py": 7,
    "tft/rounds/store.py": 6,
    "tft/sources/tft_log.py": 1,
    "tft/tft_placement.py": 1,
    "tft/tft_roll_odds.py": 1,
    "tools/_perseus_rpc.py": 5,
    "tools/atlas_fonts.py": 11,
    "tools/backup_irreplaceable.py": 1,
    "tools/build_portable.py": 1,
    "tools/build_third_party_notices.py": 5,
    "tools/bytecode_hygiene.py": 3,
    "tools/ci_impact_selector.py": 1,
    "tools/cost_health_watchdog.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 17,
    "tools/daemon_slayer_cdragon_spell_extract.py": 1,
    "tools/daemon_slayer_extract.py": 7,
    "tools/daemon_slayer_wiki_ability_extract.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/ds_allyamp_build.py": 3,
    "tools/ds_antitank_build.py": 3,
    "tools/ds_cc_conditional_to_json.py": 1,
    "tools/ds_cc_output_build.py": 3,
    "tools/ds_cross_eval/probe_champion.py": 1,
    "tools/ds_extendedduel_build.py": 3,
    "tools/ds_mobility_build.py": 3,
    "tools/ds_objdamage_build.py": 3,
    "tools/ds_scaling_build.py": 4,
    "tools/ds_sustain_build.py": 3,
    "tools/ds_threatrange_build.py": 3,
    "tools/ds_waveclear_build.py": 4,
    "tools/ds_zonecontrol_build.py": 3,
    "tools/gated_ds_flag_eyeball.py": 1,
    "tools/gated_g101_cs_cards.py": 4,
    "tools/gated_g103_cc_pressure.py": 1,
    "tools/gated_g232_layout_diff.py": 6,
    "tools/gated_g237_lband_shadow.py": 1,
    "tools/gated_g238_top_pick_flip.py": 3,
    "tools/gated_g239_wave_clock.py": 3,
    "tools/gated_g240_ratio_spot.py": 5,
    "tools/gated_g245_spawn_stream.py": 1,
    "tools/gated_g311_cc_blended_chip.py": 1,
    "tools/gated_g419_cache_freeze.py": 5,
    "tools/gated_g423_base_capture.py": 1,
    "tools/gated_g424_calib_ready.py": 1,
    "tools/gated_lx01_draft_check.py": 1,
    "tools/gated_lx05_tape_check.py": 2,
    "tools/gated_lx07_recap_check.py": 1,
    "tools/gated_lx11_minimap_check.py": 11,
    "tools/inbox_responder_export.py": 5,
    "tools/inbox_responder_prompt.py": 3,
    "tools/inbox_responder_runner.py": 1,
    "tools/md_guard_selector.py": 1,
    "tools/moon_sync_poller.py": 2,
    "tools/overlay_live_frame_probe.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/rc_facts.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/repin_subagent_cli.py": 1,
    "tools/replay_session.py": 1,
    "tools/rm_id_registry.py": 1,
    "tools/rofl_tracked_backfill.py": 1,
    "tools/screen_agent.py": 3,
    "tools/shadow_archive_split.py": 12,
    "tools/sibling_name_sweep.py": 2,
    "tools/slot_bucket_audit.py": 1,
    "tools/spec_watch.py": 1,
    "tools/stop_claim_gate.py": 8,
    "tools/tft_cv_accuracy.py": 1,
    "tools/upstream_drift_check.py": 7,
    "vision_server/_config.py": 1,
    "vision_server/_inference.py": 1,
    "vision_server/_pool.py": 1,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "lcu/lcu_client.py": 1,
}

# Packaging-owned files (ops/launcher/**): counted only.
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 1,
    "ops/launcher/service_host.py": 19,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 29,
}

_TOP_EXCEPTIONS = {"ValueError": 169, "SystemExit": 47, "RuntimeError": 22, "InputError": 21, "_FallbackError": 16,
                   "TypeError": 17}
_DISTINCT_EXCEPTIONS = 75
_MULTI_LINE_STRINGS = 23
_ATTRIBUTE_CALLEES = 6


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULES, *args]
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


def _prod_findings() -> list[tuple[str, int, int, int]]:
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _raise_for_span(tree: ast.AST, lines: list[str], row: int, col: int) -> ast.Raise:
    """The ``raise Name("...")`` whose first argument starts at the (row, char column) of a finding."""
    byte_col = len(lines[row - 1][:col].encode("utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) and node.exc.args:
            arg = node.exc.args[0]
            if (isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                    and arg.lineno == row and arg.col_offset == byte_col):
                hits.append(node)
    assert len(hits) == 1, f"row {row}: {len(hits)} raise calls start a string literal there"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production EM101 census moved: a new finding is a new literal-message raise (assign the message to a "
        f"variable first, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 508
    assert len(_CENSUS) == 187
    assert sum(1 for n in _CENSUS.values() if n == 1) == 93
    assert max(_CENSUS.values()) == 29
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 65
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 196
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 45
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("core/")) == 88
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/")) == 91
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_and_packaging_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS
    assert sum(_LAUNCHER_ROWS.values()) == 51


def test_every_site_is_the_first_argument_of_a_raise_call():
    parsed: dict[str, tuple[ast.AST, list[str]]] = {}
    names: Counter = Counter()
    multi = attribute = 0
    for rel, first, last, col in _prod_findings():
        if rel not in parsed:
            source = (REPO_ROOT / rel).read_text(encoding="utf-8")
            parsed[rel] = (ast.parse(source), source.splitlines())
        tree, lines = parsed[rel]
        node = _raise_for_span(tree, lines, first, col)
        func = node.exc.func
        assert isinstance(func, (ast.Name, ast.Attribute)), f"{rel}:{first}: unexpected callee {type(func).__name__}"
        if isinstance(func, ast.Attribute):
            attribute += 1
            names[func.attr] += 1
        else:
            names[func.id] += 1
        if last > first:
            multi += 1
    assert sum(names.values()) == 508
    assert len(names) == _DISTINCT_EXCEPTIONS
    assert {k: names[k] for k in _TOP_EXCEPTIONS} == _TOP_EXCEPTIONS
    assert [n for _, n in names.most_common(6)] == sorted(_TOP_EXCEPTIONS.values(), reverse=True)
    assert multi == _MULTI_LINE_STRINGS
    assert attribute == _ATTRIBUTE_CALLEES


def test_ruff_toml_never_selects_the_errmsg_family():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"E"\s*,', text, re.M), "ruff.toml no longer selects the pycodestyle family"
    assert not re.search(r'^\s*"(EM|EM101|ALL)"\s*,', text, re.M), (
        "ruff.toml now selects EM101: ruff watches the rule itself, retire this census"
    )


def test_probe_flags_a_literal_message_but_not_a_variable_or_a_formatted_one():
    src = (
        'raise ValueError("bad")\n'  # row 1: flagged
        'raise mod.Error("bad")\n'  # row 2: flagged, attribute callee
        'msg = "bad"\n'
        "raise ValueError(msg)\n"  # variable: not flagged
        'raise ValueError("a"\n'  # rows 5-6: the literal spans two lines
        '    "b")\n'
        'raise ValueError(f"bad {msg}")\n'  # f-string is EM102, not EM101
    )
    found = sorted((d["location"]["row"], d["end_location"]["row"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [(1, 1), (2, 2), (5, 6)]
    tree = ast.parse(src)
    lines = src.splitlines()
    assert _raise_for_span(tree, lines, 1, 17).exc.func.id == "ValueError"
    assert _raise_for_span(tree, lines, 2, 16).exc.func.attr == "Error"
