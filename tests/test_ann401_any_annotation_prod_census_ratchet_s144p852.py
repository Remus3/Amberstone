"""S144-P-852 - ruff ANN401 (a function parameter or return annotated ``Any``) is pinned as an exact production census.

Measured 2026-11-13 with ``ruff --isolated --target-version py39 --select ANN401`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
917 findings in 182 files (re-pinned at the s181 merge; one rule, so one row per file). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-annotations family never runs for this rule; its siblings ANN201 (S144-P-849), ANN202 (S144-P-851), ANN204
(S144-P-774), ANN205 / ANN206 (S144-P-760) and ANN002 / ANN003 (S144-P-801) each have a census, ANN401 had none. It is
a stable rule (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- Ruff anchors one finding on the ``Any`` annotation expression itself, on one line. 887 are the bare name ``Any``,
  4 are ``Optional[Any]`` and 2 are ``Any | None``.
- 777 annotate a plain positional-or-keyword parameter, 29 a keyword-only one, 18 a ``**kwargs`` and 5 a ``*args``
  parameter, and 64 annotate a return value (``-> Any``). No site annotates a positional-only parameter.
- 2 sit in an ``async def``, 75 in a method, 20 in a nested function and 13 in a decorated function; 593 sit in a
  function with a leading-underscore name.
- Frozen files carry rows (``app/_loop.py`` 1, ``ops/rc_supervisor.py`` 1): counted, never edited, pinned by name.
  The two cross-repo byte-pinned files carry no row. The packaging-owned ``ops/launcher`` tree carries four files
  (``first_run.py`` 6, ``service_host.py`` 12, ``update_cycle.py`` 13, ``updater.py`` 10): counted only.
- ``tft/tft_scouting.py`` (27), ``tft/engine/comps.py`` (22), ``core/death_recap.py`` (21),
  ``core/focus_board_live.py`` (20), ``tools/ds_patch_diff.py`` (18), ``core/obs_recorder.py`` (16) and ``lib/ingest_receipt.py`` (16) carry the most.

The sites are counted, not rewritten, on purpose: ``Any`` is the honest annotation for the JSON-shaped dicts, Live
Client payloads and duck-typed collaborators these helpers take, the repo does not run a type checker over production
code, and swapping in a narrower type is a signature claim that has to be exactly right at each of 893 places (a wrong
annotation is worse than ``Any``). A NEW finding is a new ``Any`` annotation: narrow it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_annotation_shape`` re-reads every finding against the parsed source (the span is the
  annotation of exactly one parameter or return of one function, and is spelled ``Any``, ``Optional[Any]`` or
  ``Any | None``) and pins the parameter-kind, spelling, async, method, nested, private-name and decorated splits, so a
  site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 919 findings in 183 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import ast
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

_RULE = "ANN401"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 7,
    "agents/agent0_gatekeeper/evaluator.py": 3,
    "agents/agent1_lead/scheduler.py": 5,
    "agents/agent2_backend/file_ingest.py": 2,
    "agents/agent2_backend/game_ingest.py": 9,
    "agents/agent2_backend/ws_server.py": 4,
    "agents/agent4_coach_mentor/advisory_sweeper.py": 4,
    "agents/agent4_coach_mentor/analyzer.py": 8,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 5,
    "agents/agent4_coach_mentor/insight_detector.py": 6,
    "agents/agent4_coach_mentor/ui_applier.py": 1,
    "agents/agent7_context/input_parser.py": 6,
    "agents/agent7_context/ui_feedback.py": 4,
    "agents/agent7_context/warm_session.py": 2,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 2,
    "agents/daemon_slayer/abilities.py": 1,
    "agents/daemon_slayer/data_loader.py": 7,
    "agents/daemon_slayer/dsp_live_consumers.py": 6,
    "agents/daemon_slayer/enemy_runes.py": 3,
    "agents/daemon_slayer/focus_board.py": 5,
    "agents/daemon_slayer/mode_variants.py": 4,
    "agents/daemon_slayer/server.py": 12,
    "agents/supervisor.py": 1,
    "app/_loop.py": 1,
    "coaches/adaptation_hint_temporal.py": 7,
    "coaches/champ_pool_recommender.py": 6,
    "coaches/champ_select_coach.py": 2,
    "coaches/experimental_builder.py": 6,
    "coaches/replay_coach.py": 2,
    "coaches/sr_draft_profile.py": 13,
    "coaches/sr_user_builds.py": 1,
    "core/anthropic_client.py": 4,
    "core/aram_balance_context.py": 4,
    "core/aram_tenacity_context.py": 3,
    "core/base_worker.py": 3,
    "core/build_planner/champ_kit_data.py": 3,
    "core/build_planner/relax.py": 5,
    "core/coach_output.py": 4,
    "core/coach_trace.py": 6,
    "core/coaching_payload.py": 2,
    "core/coaching_timestamps.py": 2,
    "core/comp_coverage.py": 15,
    "core/config_validator.py": 3,
    "core/corpus_hygiene.py": 6,
    "core/cost_tracker.py": 4,
    "core/death_recap.py": 21,
    "core/disk_guard.py": 3,
    "core/edge_watcher.py": 1,
    "core/feature_policy.py": 2,
    "core/focus_board_live.py": 20,
    "core/highlight_reel.py": 9,
    "core/lcu_events.py": 3,
    "core/lcu_mastery.py": 4,
    "core/lcu_ranked.py": 7,
    "core/live_event_deriver.py": 6,
    "core/live_event_hub.py": 3,
    "core/live_item_tape.py": 5,
    "core/live_item_tape_store.py": 9,
    "core/live_session_recorder.py": 11,
    "core/liveclient_cache.py": 2,
    "core/log_retention.py": 6,
    "core/match_metrics.py": 4,
    "core/math_core.py": 5,
    "core/mayhem_detect.py": 4,
    "core/meta_crawl.py": 2,
    "core/metric_streamer.py": 2,
    "core/metrics_cache.py": 1,
    "core/moment_marks.py": 12,
    "core/obs_recorder.py": 16,
    "core/ops_panels.py": 1,
    "core/polled_json.py": 1,
    "core/precomputed_replay_narrative.py": 7,
    "core/provider_cascade.py": 5,
    "core/raw_documents.py": 11,
    "core/relay_age.py": 2,
    "core/resolved_wr.py": 12,
    "core/riot_api.py": 1,
    "core/riot_api_cache.py": 1,
    "core/riot_retry.py": 2,
    "core/self_cast_log.py": 10,
    "core/sgp_client.py": 1,
    "core/sr_aram_worker.py": 3,
    "core/vod_alignment.py": 5,
    "core/ward_cue.py": 2,
    "dashboard/_adaptation_latch.py": 9,
    "dashboard/_arm_confirm.py": 5,
    "dashboard/_idempotency.py": 2,
    "dashboard/routes_ds_statcheck.py": 4,
    "dashboard/routes_scouting.py": 4,
    "dashboard/routes_sr_user_builds.py": 2,
    "dashboard/routes_team_context.py": 3,
    "dashboard/routes_tft.py": 15,
    "dashboard/view_router_state.py": 2,
    "lib/ddragon/fetch.py": 4,
    "lib/game_data/build.py": 1,
    "lib/game_data/fetch.py": 3,
    "lib/game_data/replay.py": 1,
    "lib/game_data/sources.py": 4,
    "lib/http/client.py": 5,
    "lib/ingest_receipt.py": 16,
    "lib/rewind_live_writer.py": 14,
    "lib/scrapers/_base.py": 2,
    "lib/wiki_consent.py": 3,
    "ops/launcher/first_run.py": 6,
    "ops/launcher/service_host.py": 12,
    "ops/launcher/update_cycle.py": 13,
    "ops/launcher/updater.py": 10,
    "ops/rc_incident_log.py": 1,
    "ops/rc_self_monitor.py": 1,
    "ops/rc_state_validator.py": 5,
    "ops/rc_supervisor.py": 1,
    "ops/rc_transactional_deploy.py": 8,
    "oss/win32_atomic_io/src/win32_atomic_io/_atomic.py": 1,
    "tft/engine/compare.py": 6,
    "tft/engine/comps.py": 22,
    "tft/engine/milestones.py": 13,
    "tft/engine/recommend.py": 15,
    "tft/local_player.py": 13,
    "tft/rounds/accuracy.py": 1,
    "tft/rounds/ground_truth.py": 2,
    "tft/rounds/store.py": 2,
    "tft/setdata_infer.py": 9,
    "tft/tft_placement.py": 1,
    "tft/tft_roll_odds.py": 4,
    "tft/tft_scouting.py": 27,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 8,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 3,
    "tools/daemon_slayer_cdragon_spell_extract.py": 6,
    "tools/daemon_slayer_extract.py": 12,
    "tools/daemon_slayer_wiki_ability_extract.py": 4,
    "tools/daemon_slayer_wiki_stats_extract.py": 7,
    "tools/ddragon_mirror_refresh.py": 4,
    "tools/ds_parity_run.py": 2,
    "tools/ds_patch_diff.py": 18,
    "tools/ds_wiki_staleness_check.py": 3,
    "tools/gated_ds_flag_eyeball.py": 3,
    "tools/gated_g236_loadout_push.py": 2,
    "tools/gated_g237_lband_shadow.py": 3,
    "tools/gated_g238_top_pick_flip.py": 4,
    "tools/gated_g239_wave_clock.py": 3,
    "tools/gated_g240_ratio_spot.py": 12,
    "tools/gated_g242_zoi_check.py": 2,
    "tools/gated_g245_spawn_stream.py": 4,
    "tools/gated_g246_killer_readers.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 4,
    "tools/gated_g313_mayhem_aug.py": 4,
    "tools/gated_g314_tower_input.py": 4,
    "tools/gated_g412_capgap_chip.py": 4,
    "tools/gated_g416_counter_chips.py": 4,
    "tools/gated_g417_onhit_render.py": 3,
    "tools/gated_g418_jhin_lethality.py": 1,
    "tools/gated_g419_cache_freeze.py": 4,
    "tools/gated_g423_base_capture.py": 3,
    "tools/gated_g424_calib_ready.py": 4,
    "tools/gated_g426_pgr_edge.py": 4,
    "tools/gated_g505_mode_mods.py": 3,
    "tools/gated_g506_debounce_lag.py": 9,
    "tools/gated_g5_focus_layout.py": 5,
    "tools/gated_g704_st_census.py": 3,
    "tools/gated_g714_hp_curve.py": 5,
    "tools/gated_g715_crit_share.py": 1,
    "tools/gated_g717_arena_readback.py": 2,
    "tools/gated_lx01_draft_check.py": 3,
    "tools/gated_lx02_payload_check.py": 5,
    "tools/gated_lx03_session_check.py": 1,
    "tools/gated_lx04_cast_check.py": 1,
    "tools/gated_lx05_tape_check.py": 1,
    "tools/gated_lx06_events_check.py": 2,
    "tools/gated_lx07_recap_check.py": 2,
    "tools/gated_lx08_ranks_check.py": 1,
    "tools/gated_lx09_mark_check.py": 1,
    "tools/gated_rm881_duo_lobby.py": 1,
    "tools/gated_tft15_planner.py": 4,
    "tools/gated_tft_live_keys.py": 2,
    "tools/gated_tft_lt02r.py": 6,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/gated_y01_chain_report.py": 1,
    "tools/inbox_responder_exec.py": 1,
    "tools/inbox_responder_spawn.py": 1,
    "tools/replay_session.py": 5,
    "tools/sibling_name_sweep.py": 4,
    "tools/spec_watch.py": 4,
}

# Exact shape splits over the 917 sites.
_KINDS = {"plain": 800, "kwonly": 32, "kwarg": 18, "vararg": 5, "return": 64}
_SPANS = {"Any": 913, "Optional[Any]": 4, "Any | None": 2}
_ASYNC = 2
_METHODS = 76
_NESTED = 21
_PRIVATE_NAME = 612
_DECORATED = 13

# The frozen rows (counted, never edited) and the cross-repo byte-pinned rows (counted, never edited).
_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}
_FROZEN_ROWS = {"app/_loop.py": 1, "ops/rc_supervisor.py": 1}
_BYTE_PINNED = {"ops/loop/slots.py", "ops/loop/winmutex.py"}
_LAUNCHER_ROWS = {
    "ops/launcher/first_run.py": 6, "ops/launcher/service_host.py": 12, "ops/launcher/update_cycle.py": 13,
    "ops/launcher/updater.py": 10,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", _RULE, *args]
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


def _prod_diagnostics() -> list[tuple[str, dict]]:
    """(file, raw ruff diagnostic) of every production finding, sorted by file and position."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def _inside_function(fn: ast.AST) -> bool:
    """True when any ancestor of ``fn`` is a function."""
    node = getattr(fn, "_rc_parent", None)
    while node is not None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return True
        node = getattr(node, "_rc_parent", None)
    return False


def _owner_of(tree: ast.Module, row: int, col0: int) -> tuple[ast.AST, str]:
    """The one function whose parameter or return annotation starts at (row, col0), and the kind of that slot."""
    hits = []
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        ret = fn.returns
        if ret is not None and ret.lineno == row and ret.col_offset == col0:
            hits.append((fn, "return"))
        args = fn.args
        slots = (
            [(a, "posonly") for a in args.posonlyargs] + [(a, "plain") for a in args.args]
            + [(a, "kwonly") for a in args.kwonlyargs] + [(args.vararg, "vararg"), (args.kwarg, "kwarg")]
        )
        for a, kind in slots:
            ann = getattr(a, "annotation", None)
            if ann is not None and ann.lineno == row and ann.col_offset == col0:
                hits.append((fn, kind))
    assert len(hits) == 1, f"line {row} col {col0}: expected exactly one annotated slot, got {len(hits)}"
    return hits[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of ``Any`` annotations moved: a new finding is a new ``Any`` parameter or return "
        f"(narrow it, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 919
    assert len(_CENSUS) == 183
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert all(n >= 1 for n in _CENSUS.values())


def test_frozen_launcher_and_byte_pinned_rows():
    """Frozen and launcher files are counted by name and never edited; the byte-pinned pair carries no row."""
    assert {rel: n for rel, n in _CENSUS.items() if rel in _FROZEN} == _FROZEN_ROWS
    assert not sorted(rel for rel in _CENSUS if rel in _BYTE_PINNED), "a byte-pinned file now carries a row"
    assert {rel: n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")} == _LAUNCHER_ROWS


def test_every_site_is_the_pinned_annotation_shape():
    """Each finding is exactly one ``Any`` annotation on one line; the shape splits are exact."""
    trees: dict[str, tuple[ast.Module, list[str]]] = {}
    kinds: Counter = Counter()
    spans: Counter = Counter()
    n_async = n_method = n_nested = n_private = n_deco = total = 0
    for rel, d in _prod_diagnostics():
        total += 1
        start, end = d["location"], d["end_location"]
        assert start["row"] == end["row"], f"{rel}:{start['row']} the finding spans lines"
        if rel not in trees:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(text)
            for parent in ast.walk(tree):
                for child in ast.iter_child_nodes(parent):
                    child._rc_parent = parent
            trees[rel] = (tree, text.splitlines())
        tree, lines = trees[rel]
        span = lines[start["row"] - 1][start["column"] - 1:end["column"] - 1]
        fn, kind = _owner_of(tree, start["row"], start["column"] - 1)
        assert span in _SPANS, f"{rel}:{start['row']} unexpected annotation spelling {span!r}"
        spans[span] += 1
        kinds[kind] += 1
        n_async += isinstance(fn, ast.AsyncFunctionDef)
        n_method += isinstance(fn._rc_parent, ast.ClassDef)
        n_nested += _inside_function(fn)
        n_private += fn.name.startswith("_")
        n_deco += bool(fn.decorator_list)
    assert total == 919
    assert dict(kinds) == _KINDS
    assert dict(spans) == _SPANS
    assert n_async == _ASYNC
    assert n_method == _METHODS
    assert n_nested == _NESTED
    assert n_private == _PRIVATE_NAME
    assert n_deco == _DECORATED


def test_the_ann401_rule_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s == "ANN" or s.startswith("ANN4")], (
        "ANN401 is selected: retire this census for the rule gate"
    )


def test_census_files_report_the_same_total_directly():
    """A run over just the census files (no walk, no filter) reports the pinned total."""
    found = _ruff(sorted(_CENSUS))
    assert len(found) == 919


def test_probe_flags_any_annotations_but_not_the_near_misses():
    """Positive control: the rule sees ``Any`` in a parameter or return, and nothing narrower."""
    src = (
        "from typing import Any, Optional\n"
        "def a(x: Any) -> int:\n"  # ANN401 (parameter)
        "    return 1\n"
        "def b(x: int) -> Any:\n"  # ANN401 (return)
        "    return x\n"
        "def c(*args: Any, **kwargs: Any) -> int:\n"  # ANN401 x2
        "    return 1\n"
        "def d(x: int, y: object, z: dict) -> int:\n"  # clean: object and dict are not Any
        "    return 1\n"
        "def e(x: Optional[int]) -> int:\n"  # clean
        "    return 1\n"
        "def f(x) -> int:\n"  # clean here: ANN001 covers the missing annotation
        "    return 1\n"
    )
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert sorted(d["location"]["row"] for d in found) == [2, 4, 6, 6]
