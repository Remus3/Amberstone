"""S144-P-841 - ruff UP035 (a deprecated typing import) is pinned as an exact production census.

ruff.toml selects the pyupgrade family (``UP``) and then ignores ``UP035`` with the reason "keep for py39 compat", so
no ruff run watches the rule and no test named it. Measured 2026-11-12 with
``ruff --isolated --target-version py39 --select UP035`` over every tracked ``.py`` that is not test code (a ``tests/``
or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 309 findings in 213 files. It is a
STABLE rule (no ``--preview`` needed). Every file carries exactly ONE flagged statement, a module-level
``from typing import ...`` line, and ruff reports one finding per reason on it: 186 say "Import from
``collections.abc`` instead" (Iterable, Sequence, Mapping, Iterator, Awaitable, MutableMapping, Coroutine,
Generator, Hashable) and 123 say a ``typing`` alias is deprecated (Dict 49, List 39, Tuple 32, Set / FrozenSet /
Deque one each). One of the 213 statements wraps over more than one row (core/config_validator.py, 4 findings).
Four files are frozen (core/game_snapshot.py 2, ops/rc_dev_runtime.py 2, ops/rc_supervisor.py 2, app/_loop.py 1;
7 rows): counted, never edited, pinned by name. Four ops/launcher files (14 findings) are packaging-owned:
counted only.

The sites are counted, not rewritten, on purpose: the project targets py39 and keeps the ``typing`` spellings in one
house style across 213 files, 4 of them frozen, so a tree-wide pyupgrade rewrite buys no behaviour and collides with
every other lane. A NEW finding is a new deprecated typing import: either use the modern spelling
(``ruff check --isolated --target-version py39 --select UP035 --fix <file>``), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_one_typing_import_from`` re-reads each finding's source span and pins the statement class, the
  module, the reason split and the cited names, so a site cannot change shape under a count that happens to stay
  level.

Test code is not pinned. The run uses NO config (``--isolated``), so the ruff.toml ignore cannot hide a finding.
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

_RULES = "UP035"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/db_migrate_kda.py": 1,
    "agents/agent2_backend/migration_rewind.py": 1,
    "agents/agent2_backend/pipeline/orchestrator.py": 1,
    "agents/agent4_coach_mentor/analyzer.py": 1,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 1,
    "agents/agent4_coach_mentor/insight_detector.py": 1,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 1,
    "agents/daemon_slayer/_ability_wiki_form_damage.py": 1,
    "agents/daemon_slayer/_effects_types.py": 1,
    "agents/daemon_slayer/_hsp_amp.py": 1,
    "agents/daemon_slayer/_item_ability_haste.py": 1,
    "agents/daemon_slayer/_item_ally_grant.py": 1,
    "agents/daemon_slayer/_item_bonus_hp_amp.py": 1,
    "agents/daemon_slayer/_item_general_dr.py": 1,
    "agents/daemon_slayer/_item_health_stack.py": 1,
    "agents/daemon_slayer/_item_lowhp_magic_crit.py": 1,
    "agents/daemon_slayer/_item_mana_health.py": 1,
    "agents/daemon_slayer/_item_omnivamp.py": 1,
    "agents/daemon_slayer/_item_proc_heal.py": 1,
    "agents/daemon_slayer/_item_resist_grants.py": 1,
    "agents/daemon_slayer/_item_revive.py": 1,
    "agents/daemon_slayer/_item_spell_shield_overrides.py": 1,
    "agents/daemon_slayer/_item_survival_window.py": 1,
    "agents/daemon_slayer/_item_tenacity.py": 1,
    "agents/daemon_slayer/_kit_penetration.py": 1,
    "agents/daemon_slayer/_rank_mage.py": 1,
    "agents/daemon_slayer/_registries.py": 1,
    "agents/daemon_slayer/_rune_flat_mitigation.py": 1,
    "agents/daemon_slayer/_rune_health_grants.py": 1,
    "agents/daemon_slayer/_rune_hsp_amp.py": 1,
    "agents/daemon_slayer/_rune_offense_grants.py": 1,
    "agents/daemon_slayer/_rune_resist_grants.py": 1,
    "agents/daemon_slayer/_rune_self_heal.py": 1,
    "agents/daemon_slayer/_rune_shield_grants.py": 1,
    "agents/daemon_slayer/_scaling_hsp.py": 1,
    "agents/daemon_slayer/abilities.py": 1,
    "agents/daemon_slayer/ability_dps.py": 1,
    "agents/daemon_slayer/ability_hps.py": 1,
    "agents/daemon_slayer/augment_formula_eval.py": 1,
    "agents/daemon_slayer/augments.py": 1,
    "agents/daemon_slayer/beam.py": 1,
    "agents/daemon_slayer/boot_utility.py": 1,
    "agents/daemon_slayer/burst.py": 1,
    "agents/daemon_slayer/cast_propensity.py": 1,
    "agents/daemon_slayer/cc_conditional.py": 3,
    "agents/daemon_slayer/cc_pairing.py": 3,
    "agents/daemon_slayer/cc_pressure.py": 1,
    "agents/daemon_slayer/combo.py": 4,
    "agents/daemon_slayer/dps.py": 1,
    "agents/daemon_slayer/dps_sweep.py": 2,
    "agents/daemon_slayer/dsp_live_consumers.py": 1,
    "agents/daemon_slayer/effects.py": 1,
    "agents/daemon_slayer/ehp.py": 1,
    "agents/daemon_slayer/enemy_runes.py": 2,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/fight_report.py": 3,
    "agents/daemon_slayer/focus_board.py": 1,
    "agents/daemon_slayer/hps.py": 1,
    "agents/daemon_slayer/hybrid.py": 1,
    "agents/daemon_slayer/mana_sim.py": 3,
    "agents/daemon_slayer/matchup.py": 1,
    "agents/daemon_slayer/mode_variants.py": 1,
    "agents/daemon_slayer/onhit_dps.py": 1,
    "agents/daemon_slayer/rank.py": 1,
    "agents/daemon_slayer/rune_procs.py": 1,
    "agents/daemon_slayer/scenario_matrix.py": 4,
    "agents/daemon_slayer/spike_markers.py": 3,
    "agents/daemon_slayer/summoners.py": 1,
    "agents/daemon_slayer/sustain.py": 1,
    "app/_loop.py": 1,
    "coach_integration/archetype_dispatch.py": 1,
    "coach_integration/enemy_stats.py": 1,
    "coaches/_arena_item_advisor.py": 1,
    "coaches/adaptation_hint_champion.py": 1,
    "coaches/champ_pool_recommender.py": 1,
    "core/aram_balance_context.py": 1,
    "core/aram_item_interaction.py": 1,
    "core/aram_item_interaction_context.py": 2,
    "core/aram_tenacity_context.py": 2,
    "core/archetype_mismatch.py": 1,
    "core/augment_recommender.py": 1,
    "core/base_worker.py": 2,
    "core/build_order.py": 1,
    "core/build_order_precompute.py": 1,
    "core/build_order_variants.py": 1,
    "core/build_planner/relax.py": 1,
    "core/build_planner_legality.py": 1,
    "core/cc_blended_ehp_context.py": 1,
    "core/coach_choices.py": 1,
    "core/config_validator.py": 4,
    "core/cost_tracker.py": 1,
    "core/daemon_slayer_client.py": 1,
    "core/daemon_slayer_resolver.py": 1,
    "core/damage_mix.py": 1,
    "core/data_retention.py": 1,
    "core/death_recap.py": 1,
    "core/decision_detector.py": 1,
    "core/disk_guard.py": 1,
    "core/draft_elo_db.py": 1,
    "core/draft_score.py": 1,
    "core/ds_calibration_agreement.py": 1,
    "core/ds_champion_fight_length.py": 1,
    "core/edge_watcher.py": 3,
    "core/enemy_cc_threat_context.py": 2,
    "core/feature_policy.py": 1,
    "core/focus_board_live.py": 1,
    "core/game_snapshot.py": 2,
    "core/highlight_reel.py": 1,
    "core/hot_reload.py": 1,
    "core/item_wpa.py": 1,
    "core/laning_scenario_precompute.py": 2,
    "core/lead_projection.py": 1,
    "core/live_benchmark_band.py": 2,
    "core/live_event_deriver.py": 4,
    "core/live_event_hub.py": 3,
    "core/live_item_tape.py": 1,
    "core/live_item_tape_store.py": 1,
    "core/live_session_recorder.py": 4,
    "core/math_core.py": 1,
    "core/mayhem_augment_source.py": 1,
    "core/meta_crawl.py": 1,
    "core/metrics_cache.py": 2,
    "core/moment_marks.py": 1,
    "core/objective_playbook.py": 1,
    "core/obs_recorder.py": 1,
    "core/op_score_shape.py": 1,
    "core/opening_tendency.py": 1,
    "core/playstyle_labels.py": 1,
    "core/port_handoff.py": 1,
    "core/post_game_score.py": 1,
    "core/precomputed_anvil_advisor.py": 1,
    "core/precomputed_build_coach.py": 1,
    "core/precomputed_laning_coach.py": 2,
    "core/prom_metrics.py": 3,
    "core/prompt_sanitize.py": 1,
    "core/provider_cascade.py": 1,
    "core/recycle_bin.py": 1,
    "core/resolved_wr.py": 1,
    "core/riot_retry.py": 1,
    "core/self_cast_log.py": 4,
    "core/session_hygiene.py": 1,
    "core/sgp_client.py": 1,
    "core/shaper.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/tft_stage_gate.py": 2,
    "core/tft_worker.py": 1,
    "core/vision_routing.py": 2,
    "core/vision_tesseract.py": 1,
    "core/vod_retention.py": 1,
    "lib/game_data/fetch.py": 1,
    "lib/game_data/sources.py": 1,
    "ops/audit/item_prose_drift_check.py": 1,
    "ops/launcher/first_run.py": 4,
    "ops/launcher/service_host.py": 4,
    "ops/launcher/update_cycle.py": 2,
    "ops/launcher/updater.py": 4,
    "ops/loop/fleet_route.py": 1,
    "ops/loop/headless_env.py": 1,
    "ops/rc_dev_runtime.py": 2,
    "ops/rc_incident_log.py": 1,
    "ops/rc_self_monitor.py": 2,
    "ops/rc_state_validator.py": 1,
    "ops/rc_supervisor.py": 2,
    "ops/rc_transactional_deploy.py": 4,
    "tft/cv/ocr_fields.py": 1,
    "tft/engine/compare.py": 1,
    "tft/engine/comps.py": 1,
    "tft/engine/milestones.py": 1,
    "tft/engine/recommend.py": 1,
    "tft/rounds/accuracy.py": 1,
    "tft/rounds/ground_truth.py": 1,
    "tft/rounds/store.py": 1,
    "tft/tft_roll_odds.py": 1,
    "tools/build_portable.py": 1,
    "tools/build_third_party_notices.py": 4,
    "tools/champion_loadout_autogen.py": 1,
    "tools/ci_impact_selector.py": 3,
    "tools/console_flash_attribute.py": 3,
    "tools/console_flash_control.py": 2,
    "tools/console_flash_detector.py": 1,
    "tools/credential_history_scan.py": 1,
    "tools/daemon_slayer_build_orders_generate.py": 1,
    "tools/daemon_slayer_extract.py": 1,
    "tools/ddragon_mirror_refresh.py": 1,
    "tools/det_coach_shadow_report.py": 1,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_wiki_staleness_check.py": 1,
    "tools/gated_g303_variant_reach.py": 1,
    "tools/gated_g312_aram_debounce_lag.py": 1,
    "tools/gated_g316_shadow_game_id.py": 1,
    "tools/gated_g505_mode_mods.py": 1,
    "tools/gated_g506_debounce_lag.py": 1,
    "tools/gated_g5_focus_layout.py": 1,
    "tools/gated_lx04_cast_check.py": 3,
    "tools/gated_lx06_events_check.py": 3,
    "tools/gated_rm881_duo_lobby.py": 1,
    "tools/gated_tft_qa_summary.py": 1,
    "tools/inbox_responder_exec.py": 2,
    "tools/inbox_responder_procs.py": 1,
    "tools/inbox_responder_prompt.py": 2,
    "tools/inbox_responder_runner.py": 1,
    "tools/inbox_responder_spawn.py": 1,
    "tools/landing_sampler.py": 1,
    "tools/laning_verdict_information_probe.py": 4,
    "tools/outbound_reciprocity_check.py": 1,
    "tools/replay_build_order_validate.py": 4,
    "tools/replay_laning_verdict_validate.py": 4,
    "tools/replay_matchup_validate.py": 4,
    "tools/replay_pickban_validate.py": 4,
    "tools/replay_session.py": 3,
    "tools/sibling_name_sweep.py": 1,
    "tools/sibling_sweep_ci.py": 3,
}

# The frozen files that carry a row (CLAUDE.md "Frozen files"): counted, never edited.
_FROZEN_ROWS = {
    "app/_loop.py": 1, "core/game_snapshot.py": 2, "ops/rc_dev_runtime.py": 2, "ops/rc_supervisor.py": 2,
}

_ALIAS_NAMES = {
    "Dict": 49, "List": 39, "Tuple": 32, "Set": 1, "FrozenSet": 1, "Deque": 1,
}
_ABC_NAMES = {
    "Iterable": 124, "Sequence": 44, "Mapping": 37, "Iterator": 5, "Awaitable": 2, "MutableMapping": 1,
    "Coroutine": 1, "Generator": 1, "Hashable": 1,
}
_ABC_FINDINGS = 186
_ALIAS_FINDINGS = 123
_WRAPPED_STATEMENTS = 1

_ABC_RE = re.compile(r"^Import from `collections\.abc` instead: (.+)$")
_ALIAS_RE = re.compile(r"^`typing\.(\w+)` is deprecated, use `[\w.]+` instead$")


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
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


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
            out.append((rel, d["location"]["row"], d["end_location"]["row"], d["location"]["column"] - 1,
                        d["message"]))
    return sorted(out)


def _span_statement(source: str, first: int, last: int, col: int) -> ast.stmt:
    lines = source.splitlines()
    seg = [lines[first - 1][col:]]
    for line in lines[first:last]:
        seg.append(line[col:] if not line[:col].strip() else line)
    body = ast.parse("\n".join(seg)).body
    assert len(body) == 1, f"the span holds {len(body)} statements, not one"
    return body[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production UP035 census moved: a new finding is a new deprecated typing import (use the modern "
        f"spelling, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    assert sum(_CENSUS.values()) == 309
    assert len(_CENSUS) == 213
    assert _ABC_FINDINGS + _ALIAS_FINDINGS == 309
    assert sum(1 for n in _CENSUS.values() if n == 1) == 163
    assert max(_CENSUS.values()) == 4
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 39
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 72
    assert sum(1 for rel in _CENSUS if rel.startswith("agents/daemon_slayer/")) == 63
    assert sum(1 for rel in _CENSUS if rel.startswith("core/")) == 74
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_frozen_rows_are_exactly_the_named_files():
    frozen = {
        "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
        "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
        "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
    }
    assert {rel: n for rel, n in _CENSUS.items() if rel in frozen} == _FROZEN_ROWS
    assert sum(_FROZEN_ROWS.values()) == 7


def test_every_site_is_one_typing_import_from():
    sources: dict[str, str] = {}
    statements: set[tuple[str, int]] = set()
    wrapped: set[tuple[str, int]] = set()
    abc = alias = 0
    abc_names: Counter = Counter()
    alias_names: Counter = Counter()
    for rel, first, last, col, message in _prod_findings():
        source = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8"))
        node = _span_statement(source, first, last, col)
        assert isinstance(node, ast.ImportFrom), f"{rel}:{first}: the span is not a from-import"
        assert node.module == "typing" and node.level == 0, f"{rel}:{first}: not an absolute typing import"
        assert col == 0, f"{rel}:{first}: the import is not at module level"
        imported = {a.name for a in node.names}
        statements.add((rel, first))
        if last > first:
            wrapped.add((rel, first))
        m_abc, m_alias = _ABC_RE.match(message), _ALIAS_RE.match(message)
        assert bool(m_abc) != bool(m_alias), f"{rel}:{first}: unclassified message {message!r}"
        if m_abc:
            cited = re.findall(r"`(\w+)`", m_abc.group(1))
            assert cited and set(cited) <= imported, f"{rel}:{first}: cited {cited} not in {sorted(imported)}"
            abc += 1
            abc_names.update(cited)
        else:
            name = m_alias.group(1)
            assert name in imported, f"{rel}:{first}: {name} is not imported"
            alias += 1
            alias_names[name] += 1
    assert (abc, alias) == (_ABC_FINDINGS, _ALIAS_FINDINGS)
    assert len(statements) == len(_CENSUS) == 213, "a file carries more than one flagged statement"
    assert len(wrapped) == _WRAPPED_STATEMENTS
    assert dict(alias_names) == _ALIAS_NAMES
    assert sum(_ALIAS_NAMES.values()) == _ALIAS_FINDINGS
    assert dict(abc_names) == _ABC_NAMES


def test_ruff_toml_ignores_the_rule_so_nothing_else_watches_it():
    text = (REPO_ROOT / "ruff.toml").read_text(encoding="utf-8")
    assert re.search(r'^\s*"UP"\s*,', text, re.M), "ruff.toml no longer selects the pyupgrade family"
    assert re.search(r'^\s*"UP035"\s*,', text, re.M), "ruff.toml no longer ignores UP035: retire this census"


def test_probe_flags_a_deprecated_typing_import_but_not_the_modern_spelling():
    src = (
        "from typing import Dict, Iterable\n"  # rows 1: one alias finding + one collections.abc finding
        "from typing import Optional\n"  # not flagged under py39
        "from collections.abc import Iterable as It\n"  # modern spelling: not flagged
        "from typing import (\n"  # rows 4-6: wrapped, one alias finding
        "    List,\n"
        ")\n"
    )
    found = sorted((d["location"]["row"], d["end_location"]["row"], d["message"])
                   for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [
        (1, 1, "Import from `collections.abc` instead: `Iterable`"),
        (1, 1, "`typing.Dict` is deprecated, use `dict` instead"),
        (4, 6, "`typing.List` is deprecated, use `list` instead"),
    ]
    node = _span_statement(src, 4, 6, 0)
    assert isinstance(node, ast.ImportFrom) and [a.name for a in node.names] == ["List"]
