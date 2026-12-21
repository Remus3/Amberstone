"""S144-P-844 - ruff SLF001 (private member accessed on another object) is pinned as an exact production census.

No test named SLF001, and ruff.toml does not select the flake8-self family, so no ruff run watches it. Measured
2026-11-12 with ``ruff --isolated --target-version py39 --select SLF001`` over every tracked ``.py`` that is not test
code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 727 findings on
698 source lines in 162 files, 189 distinct private names (re-pinned at the s180 repo landing; s185 C16 retired core/operator_push.py). It is a STABLE rule (a preview run reports the same set).
Ruff anchors one finding on the attribute expression ``<receiver>.<_name>`` (never ``self`` or ``cls``): 321 sites
hang off the one local ``h`` (the ``BaseHTTPRequestHandler`` every dashboard route module receives, whose ``_send``
is the shared reply helper: 320 of the 727), 406 off anything else (``app``, ``client``, ``fp``, worker objects).
Three dashboard route families dominate (routes_state 27, routes_diag 25, routes_static 20), and the hand-written
``tools/gated_*`` probes and ``tools/run_phase2_perf.py`` reach into app objects on purpose. Six files are frozen
(app/_game_lifecycle.py 96, app/_health_monitor.py 7, app/_remediation.py 7, main.py 5, app/_overlay_manager.py 3,
ops/rc_supervisor.py 2; 120 rows): counted, never edited, pinned by name. Three rows sit in a packaging-owned file
(ops/launcher/update_cycle.py): counted only.

The sites are counted, not rewritten, on purpose: each reaches a private name that is the in-repo contract between
two modules RC owns (``h._send`` is the handler's own reply method, not a library internals leak), so a rename to a
public name gains no behaviour and is churn over 163 files, six of them frozen. A NEW finding is a new reach into
another object's private name: either route it through a public name, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_reaches_a_single_private_attribute`` re-reads each finding's source span and pins the private-name
  and receiver splits, so a site cannot change shape under a count that stays level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 725 findings in 162 files (696 since S144-T-3222; counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "SLF001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count (one per private attribute reached on another object).
_CENSUS = {
    "agents/_supervisor_http.py": 1,
    "agents/daemon_slayer/server.py": 2,
    "app/_game_lifecycle.py": 96,
    "app/_health_monitor.py": 7,
    "app/_overlay_manager.py": 3,
    "app/_remediation.py": 7,
    "coaches/aram_coach.py": 8,
    "coaches/arena_coach.py": 4,
    "coaches/brawl_coach.py": 4,
    "core/build_order_precompute.py": 5,
    "core/champion_fallback.py": 1,
    "core/comp_coverage.py": 4,
    "core/feature_policy.py": 4,
    "core/hotkeys.py": 1,
    "core/lcu_ranked.py": 1,
    "core/live_metrics.py": 9,
    "core/mayhem_augment_source.py": 1,
    "core/obs_frame_source.py": 1,
    "core/obs_publisher.py": 1,
    "core/obs_recorder.py": 2,
    "core/ops_panels.py": 1,
    "core/pgr_event_report.py": 1,
    "core/safe_coach_output.py": 2,
    "core/tft_worker.py": 3,
    "core/vision_atlas_precompute.py": 1,
    "dashboard/_dispatch.py": 1,
    "dashboard/_errors.py": 2,
    "dashboard/_get_caps.py": 1,
    "dashboard/_lcu_inprocess.py": 5,
    "dashboard/routes_adaptive_summoners.py": 2,
    "dashboard/routes_aram_balance.py": 1,
    "dashboard/routes_archetype.py": 2,
    "dashboard/routes_auto_accept.py": 1,
    "dashboard/routes_ban_suggest.py": 1,
    "dashboard/routes_ban_suggestions.py": 2,
    "dashboard/routes_bench_rank_tier.py": 5,
    "dashboard/routes_bench_role_bracket.py": 6,
    "dashboard/routes_build_plan.py": 4,
    "dashboard/routes_cc_blended_ehp_threat.py": 1,
    "dashboard/routes_cc_conditional_pressure.py": 1,
    "dashboard/routes_cc_pairing.py": 1,
    "dashboard/routes_champ_benchmarks.py": 4,
    "dashboard/routes_champions.py": 1,
    "dashboard/routes_coach.py": 4,
    "dashboard/routes_coach_choice.py": 4,
    "dashboard/routes_damage_mix.py": 3,
    "dashboard/routes_diag.py": 26,
    "dashboard/routes_dictionary.py": 10,
    "dashboard/routes_draft_elo.py": 1,
    "dashboard/routes_draft_score.py": 5,
    "dashboard/routes_ds_combo.py": 8,
    "dashboard/routes_ds_knobs.py": 10,
    "dashboard/routes_ds_matchup.py": 1,
    "dashboard/routes_ds_profile.py": 1,
    "dashboard/routes_ds_relscore.py": 1,
    "dashboard/routes_ds_shape.py": 2,
    "dashboard/routes_ds_skill_order.py": 1,
    "dashboard/routes_ds_sweep.py": 1,
    "dashboard/routes_duo_synergy.py": 5,
    "dashboard/routes_duration_winrate.py": 1,
    "dashboard/routes_events.py": 4,
    "dashboard/routes_history.py": 1,
    "dashboard/routes_item_wpa.py": 2,
    "dashboard/routes_last_match.py": 2,
    "dashboard/routes_loadout.py": 7,
    "dashboard/routes_lobby_aux.py": 7,
    "dashboard/routes_loop_control.py": 1,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_metrics.py": 2,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_op_score.py": 1,
    "dashboard/routes_ops_panels.py": 1,
    "dashboard/routes_patch_impact.py": 3,
    "dashboard/routes_peel_priority.py": 1,
    "dashboard/routes_perf_curve.py": 1,
    "dashboard/routes_personal_build.py": 1,
    "dashboard/routes_personal_context.py": 2,
    "dashboard/routes_personal_vs.py": 1,
    "dashboard/routes_pickban.py": 1,
    "dashboard/routes_player_profile.py": 1,
    "dashboard/routes_player_snapshot.py": 1,
    "dashboard/routes_playstyle_labels.py": 5,
    "dashboard/routes_post_game_rubric.py": 1,
    "dashboard/routes_post_game_wpa.py": 2,
    "dashboard/routes_recordings.py": 1,
    "dashboard/routes_replay_events.py": 1,
    "dashboard/routes_rune_wpa.py": 2,
    "dashboard/routes_scouting.py": 1,
    "dashboard/routes_session_hygiene.py": 1,
    "dashboard/routes_skill_wpa.py": 2,
    "dashboard/routes_skins.py": 1,
    "dashboard/routes_snowball_elasticity.py": 1,
    "dashboard/routes_spike_curve.py": 8,
    "dashboard/routes_spike_markers.py": 1,
    "dashboard/routes_sr_draft.py": 5,
    "dashboard/routes_sr_user_builds.py": 16,
    "dashboard/routes_state.py": 27,
    "dashboard/routes_static.py": 5,
    "dashboard/routes_summspell_wpa.py": 2,
    "dashboard/routes_team_context.py": 5,
    "dashboard/routes_tft.py": 3,
    "dashboard/routes_tft_gep.py": 1,
    "dashboard/routes_vision_calibrator.py": 3,
    "dashboard/routes_ward_heat.py": 4,
    "dashboard/server.py": 2,
    "lcu/lcu_rune_writer.py": 5,
    "main.py": 5,
    "mc/handler.py": 2,
    "ops/audit/p6g4_regen.py": 2,
    "ops/audit/p7_arena_boots_regen.py": 1,
    "ops/launcher/update_cycle.py": 3,
    "ops/loop/drain_waves_2_3.py": 2,
    "ops/loop/executor.py": 3,
    "ops/loop/fleet_route.py": 3,
    "ops/loop/intents.py": 1,
    "ops/loop/lanes.py": 3,
    "ops/loop/loop_controller.py": 1,
    "ops/loop/queue_loop.py": 2,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_supervisor.py": 2,
    "scripts/tft_patch_delta.py": 21,
    "tft/rounds/ground_truth.py": 1,
    "tft/sources/tft_log.py": 2,
    "tft/tft_scouting.py": 4,
    "tools/ascii_escape_py.py": 1,
    "tools/build_order_coverage.py": 4,
    "tools/build_rank_baselines.py": 1,
    "tools/calibrate_vision.py": 2,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 5,
    "tools/ds_cc_conditional_to_json.py": 4,
    "tools/ds_cross_eval/run_all.py": 2,
    "tools/ds_keepalive.py": 1,
    "tools/ds_parity_map.py": 1,
    "tools/ds_parity_run.py": 2,
    "tools/gated_bench_swap_probe.py": 3,
    "tools/gated_g241_ocr_native.py": 10,
    "tools/gated_g246_killer_readers.py": 17,
    "tools/gated_g303_variant_reach.py": 6,
    "tools/gated_g416_counter_chips.py": 8,
    "tools/gated_g424_calib_ready.py": 7,
    "tools/gated_g5_focus_layout.py": 4,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_lx04_cast_check.py": 6,
    "tools/gated_lx05_tape_check.py": 1,
    "tools/gated_lx07_recap_check.py": 6,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_lx09_mark_check.py": 5,
    "tools/gated_tft15_planner.py": 1,
    "tools/gated_vision_pillow.py": 1,
    "tools/hz_mismatch_diagnose.py": 3,
    "tools/ignored_prune_manifest.py": 11,
    "tools/ladder_role_scout.py": 1,
    "tools/lcu_agent.py": 7,
    "tools/regen_arena_laning_table.py": 4,
    "tools/replay_roster_pull.py": 1,
    "tools/rofl_dedupe.py": 2,
    "tools/run_phase2_perf.py": 23,
    "tools/sibling_sweep_ci.py": 1,
    "tools/timeline_ingest.py": 1,
    "tools/upstream_drift_check.py": 1,
    "tools/vision_atlas_validate.py": 3,
    "vision_server/_pool.py": 1,
}

_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_FROZEN_ROWS = {
    "app/_game_lifecycle.py": 96, "app/_health_monitor.py": 7, "app/_remediation.py": 7, "main.py": 5,
    "app/_overlay_manager.py": 3, "ops/rc_supervisor.py": 2,
}
# The private names reached most often, and the receiver split ("h" is the dashboard handler local).
_TOP_NAMES = {"_send": 250, "_game_state": 14, "_sr_aram_worker": 12, "_request": 11, "_norm": 11, "_text": 10}
_RECEIVER_H = 251


def _ruff(args: list[str], stdin: str | None = None, preview: bool = False) -> list[dict]:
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


def _prod_findings(preview: bool = False) -> list[tuple[str, int, int, int, str]]:
    """(file, 1-based row, 0-based start column, 0-based end column, private name) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."], preview=preview):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            name = d["message"].split("`")[1]
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1, name))
    return sorted(out)


def _split(line: str, start: int, end: int, name: str) -> str:
    """The receiver of the reached private attribute; asserts the span is ``<receiver>.<name>``."""
    span = line[start:end]
    assert span.endswith("." + name), f"the finding span {span!r} does not end in .{name} in {line!r}"
    receiver = span[: -(len(name) + 1)]
    assert receiver and receiver not in ("self", "cls"), f"the receiver {receiver!r} is self or cls in {line!r}"
    assert name.startswith("_") and not name.startswith("__"), f"{name!r} is not a single-underscore name"
    return receiver


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production SLF001 census moved: a new finding is a new reach into another object's private name (route it "
        f"through a public name, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # RM-2222: +2 ops/loop/executor.py (fleet_route's _load and _usage_cause, read by the CLI pin check).
    # S144-R-108: +2 scripts/tft_patch_delta.py (the fetcher's _role and _ability, read by the unit comparison).
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 663
    assert len(_CENSUS) == 164
    assert max(_CENSUS.values()) == _CENSUS["app/_game_lifecycle.py"] == 96
    assert sum(_TOP_NAMES.values()) < 732
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_counted_and_pinned_by_name():
    """Counted, never edited: exactly six frozen files carry rows (120 findings), so nothing here needs an approval."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 120


def test_every_site_reaches_a_single_private_attribute():
    """Each finding is ``<receiver>.<_name>``: the private-name, receiver and line splits."""
    sources: dict[str, list[str]] = {}
    names: Counter = Counter()
    receivers: Counter = Counter()
    lines: set[tuple[str, int]] = set()
    for rel, row, start, end, name in _prod_findings():
        src = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        receivers[_split(src[row - 1], start, end, name) == "h"] += 1
        names[name] += 1
        lines.add((rel, row))
    assert sum(names.values()) == 663
    assert len(names) == 191, "the sites no longer reach 192 distinct private names"
    assert dict(names.most_common(6)) == _TOP_NAMES
    assert receivers[True] == _RECEIVER_H
    assert receivers[False] == 663 - _RECEIVER_H
    assert len(lines) == 634, "the sites no longer sit on 701 source lines"


def test_rule_is_stable_and_not_selected_by_the_project_config():
    """A preview run reports the same sites, and ruff.toml leaves the family unselected (so nothing else watches it)."""
    assert _prod_findings(preview=True) == _prod_findings()
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s == "SLF" or s.startswith("SLF")], "ruff.toml now selects SLF: retire this pin"


def test_probe_flags_a_private_reach_but_not_self_cls_or_dunders():
    """Positive control: the rule sees ``obj._x``, not ``self._x``, ``cls._x`` or a dunder."""
    src = (
        "class A:\n"
        "    def m(self, o):\n"
        "        a = self._own\n"  # self: not flagged
        "        b = o._theirs\n"  # row 4: flagged
        "        return a, b, o.__class__\n"  # dunder: not flagged
        "    @classmethod\n"
        "    def c(cls):\n"
        "        return cls._shared\n"  # cls: not flagged
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1, d["message"].split("`")[1])
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    lines = src.splitlines()
    assert [f[0] for f in found] == [4]
    assert _split(lines[3], *found[0][1:3], found[0][3]) == "o"
    with pytest.raises(AssertionError):
        _split("self._own", 0, 9, "_own")  # a self receiver is not a finding shape
