"""S144-P-868 - ruff E501 (a line over 120 characters) is pinned as an exact production census.

``ruff.toml`` ignores E501 ("line too long - not enforced") and no test named the rule, so a new overlong line in
production code is invisible. Measured 2026-11-13 with ``ruff --isolated --target-version py39 --line-length 120
--select E501`` over every tracked ``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored
``ops/fleet_kit`` and the agent3 suite: 487 findings in 121 files, one message, every finding a single physical line
(none spans rows) and every flagged line pure ASCII, so the character length ruff measures is ``len(line)``. Where the
lines live, by directory: agents 220 (219 under agents/daemon_slayer, 67 of them the generated _effects_data.py table),
tools 86, ops 66, tft 32, coaches 22, scripts 22, core 14, coach_integration 7, the repo root 7 (performance_tracker,
role_profiles, web_dashboard), dashboard 4, docs 3, app 2, lcu 2. What the lines are, read from the token stream: 385
sit inside a string literal (coach prompt text, DS override notes, data rows, long message strings), 61 are whole-line
comments, 40 are code and 1 is code with a trailing comment. Three rows are frozen files (ops/rc_supervisor.py 25,
app/__init__.py 1, app/_state_authority.py 1): counted, never edited, pinned by name so a frozen file gaining or losing
a row is a visible edit. tools/run_packaged_smoke.py is packaging-owned: counted only.

The sites are counted, not wrapped, on purpose: re-flowing 487 lines would churn string literals that are byte-compared
(prompt text, override notes, generated tables) and touch frozen and packaging files, for no behaviour gain, and the
rule is deliberately ignored in ruff.toml. A NEW finding is a new overlong line: wrap it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_overlong_ascii_line`` re-reads each finding's physical line and pins that it is over 120
  characters, plus the string / comment / code split, so a site cannot change shape under a count that stays level.
- ``test_rule_is_ignored_in_ruff_toml`` pins that the rule stays unselected, so this is the only place it is watched.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s181 merge to the merged tree: 491 findings in 123 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
Re-pinned at the s182 merge: ``agents/supervisor.py`` 1 -> 0 (86da0f3c82 retired the cmdkey SMB probe and its overlong
log string; the row went stale on main before the s182 merge), 490 findings in 122 files.

Re-pinned at the s197 true-audit landing to the merged tree: 488 findings in 121 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tokenize
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "E501"
_LIMIT = 120
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/_ability_base_overrides.py": 1,
    "agents/daemon_slayer/_ability_overrides.py": 1,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 1,
    "agents/daemon_slayer/_champion_cc_mitigation_overrides.py": 3,
    "agents/daemon_slayer/_champion_spell_shield_overrides.py": 4,
    "agents/daemon_slayer/_effects_data.py": 67,
    "agents/daemon_slayer/_health_damage_coupling.py": 11,
    "agents/daemon_slayer/_item_ability_haste.py": 2,
    "agents/daemon_slayer/_mana_damage_coupling.py": 1,
    "agents/daemon_slayer/_passive_ally_grant_overrides.py": 11,
    "agents/daemon_slayer/_passive_damage_overrides.py": 25,
    "agents/daemon_slayer/_passive_heal_overrides.py": 20,
    "agents/daemon_slayer/_passive_mitigation_overrides.py": 4,
    "agents/daemon_slayer/_passive_resist_overrides.py": 19,
    "agents/daemon_slayer/_passive_revive_overrides.py": 2,
    "agents/daemon_slayer/_passive_shield_overrides.py": 6,
    "agents/daemon_slayer/_passive_survival_window_overrides.py": 6,
    "agents/daemon_slayer/_rank_mage.py": 1,
    "agents/daemon_slayer/_resist_damage_coupling.py": 6,
    "agents/daemon_slayer/burst.py": 1,
    "agents/daemon_slayer/cli.py": 1,
    "agents/daemon_slayer/dps.py": 2,
    "agents/daemon_slayer/ehp.py": 8,
    "agents/daemon_slayer/scenario_matrix.py": 1,
    "agents/daemon_slayer/server.py": 15,
    "app/__init__.py": 1,
    "app/_state_authority.py": 1,
    "coach_integration/_coach.py": 1,
    "coach_integration/_sr_prompt.py": 5,
    "coaches/adaptation_hint_cli.py": 1,
    "coaches/aram_coach.py": 5,
    "coaches/arena_coach.py": 2,
    "coaches/brawl_coach.py": 7,
    "coaches/sr_draft_profile.py": 5,
    "core/build_order_precompute.py": 1,
    "core/build_order_variants.py": 1,
    "core/build_planner/relax.py": 1,
    "core/coaching_data_lock.py": 2,
    "core/config_validator.py": 1,
    "core/math_core.py": 1,
    "core/minimap_blob_detect.py": 1,
    "core/minimap_identity.py": 1,
    "core/ports.py": 1,
    "core/pro_match_index.py": 1,
    "core/queue_modes.py": 1,
    "core/smoothed_rates_101qq.py": 2,
    "core/zoi_field.py": 1,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_loop_control.py": 1,
    "dashboard/routes_loop_monitor.py": 2,
    "dashboard/routes_loop_status.py": 1,
    "dashboard/routes_tft.py": 1,
    "docs/_rescore/band_recompute.py": 1,
    "docs/_rsc_score/calibrate.py": 1,
    "docs/_rsc_score/calibrate_rep.py": 1,
    "lcu/snapshot_shape.py": 2,
    "ops/audit/ds_perm_swarm/build_kit_axis_item_credit.py": 2,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit.py": 1,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_enchanter.py": 1,
    "ops/audit/ds_perm_swarm/build_survivability_item_credit_tank.py": 1,
    "ops/audit/item_prose_drift_check.py": 3,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 15,
    "ops/audit/p3c24_b1b_sweep.py": 1,
    "ops/loop/done_sentinel.py": 1,
    "ops/loop/loop_controller.py": 3,
    "ops/rc_self_monitor.py": 10,
    "ops/rc_state_validator.py": 4,
    "ops/rc_supervisor.py": 25,
    "performance_tracker.py": 4,
    "scripts/fetch_cdragon_pbe.py": 1,
    "scripts/fetch_external_tft_meta.py": 3,
    "scripts/postmortem_analyze.py": 7,
    "scripts/rewind_catchup.py": 5,
    "scripts/wakeup_prune.py": 3,
    "tft/engine/comps.py": 1,
    "tft/engine/recommend.py": 1,
    "tft/sources/eog_file.py": 1,
    "tft/tft_coach_engine.py": 10,
    "tft/tft_live_analysis.py": 14,
    "tft/tft_ocr_reader.py": 1,
    "tft/tft_prompt.py": 1,
    "tft/tft_state_reader.py": 2,
    "tools/build_third_party_notices.py": 11,
    "tools/champion_loadout_autogen.py": 1,
    "tools/champion_loadout_cleanup_pollution_item213.py": 1,
    "tools/champion_loadout_sweep_item_s8.py": 1,
    "tools/compare_101qq_vs_ddragon.py": 3,
    "tools/console_flash_attribute.py": 1,
    "tools/console_flash_detector.py": 1,
    "tools/daemon_slayer_abilities_extract.py": 3,
    "tools/daemon_slayer_build_orders_generate.py": 2,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/daemon_slayer_cdragon_spell_extract.py": 4,
    "tools/daemon_slayer_extract.py": 4,
    "tools/daemon_slayer_pickban_targets_generate.py": 2,
    "tools/daemon_slayer_wiki_ability_extract.py": 4,
    "tools/daemon_slayer_wiki_stats_extract.py": 6,
    "tools/ds_block_scanner.py": 2,
    "tools/game_data_pipeline.py": 1,
    "tools/gated_g103_cc_pressure.py": 1,
    "tools/gated_tft15_planner.py": 1,
    "tools/hz_shadow_arena_contamination.py": 1,
    "tools/keybind_listener.py": 1,
    "tools/macro_response_shadow_report.py": 1,
    "tools/migrate_abilities_nested_hp_s223.py": 1,
    "tools/moon_sync_poller.py": 1,
    "tools/objective_playbook_shadow_report.py": 1,
    "tools/phase_watcher.py": 1,
    "tools/repair_mojibake.py": 1,
    "tools/repo_insights.py": 14,
    "tools/run_packaged_smoke.py": 1,
    "tools/screen_agent.py": 3,
    "tools/spec_watch.py": 2,
    "tools/stop_claim_gate.py": 2,
    "tools/strip_em_dashes.py": 1,
    "tools/strip_smart_quotes.py": 2,
    "tools/strip_u2500.py": 2,
    "tools/tft_cv_accuracy.py": 1,
    "tools/truth_gate.py": 2,
    "web_dashboard.py": 1,
}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"app/__init__.py", "app/_state_authority.py", "ops/rc_supervisor.py"}

# s201 landing merge: re-measured on the merged tree of the seven s144 lanes
_DIR_TOTALS = {
    "agents": 219, "app": 2, "coach_integration": 6, "coaches": 20, "core": 15, "dashboard": 6, "docs": 3, "lcu": 2,
    "ops": 67, ".": 5, "scripts": 19, "tft": 31, "tools": 88,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
           "--line-length", str(_LIMIT), "--no-fix", "--no-cache", "--output-format", "json",
           "--select", _RULES, *args]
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


def _prod_findings() -> list[tuple[str, int]]:
    """(file, 1-based row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d["location"]["row"]))
    return sorted(out)


def _line_kind(source: str, row: int) -> str:
    """'string' (inside a string token), 'comment' (whole-line), 'trailing' (code plus a comment) or 'code'."""
    line = source.splitlines()[row - 1]
    tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
    if any(t.type == tokenize.STRING and t.start[0] <= row <= t.end[0] for t in tokens):
        return "string"
    if line.lstrip().startswith("#"):
        return "comment"
    if any(t.type == tokenize.COMMENT and t.start[0] == row for t in tokens):
        return "trailing"
    return "code"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E501 census moved: a new finding is a new overlong line (wrap it, or add a row here on "
        f"purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 483
    assert len(_CENSUS) == 120
    dirs = Counter()
    for rel, n in _CENSUS.items():
        dirs[rel.split("/")[0] if "/" in rel else "."] += n
    assert dict(dirs) == _DIR_TOTALS
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("agents/daemon_slayer/")) == 219
    assert _CENSUS["agents/daemon_slayer/_effects_data.py"] == 67
    assert {rel for rel in _CENSUS if rel in _FROZEN_ROWS or rel.startswith("app/")} == _FROZEN_ROWS
    assert _CENSUS["ops/rc_supervisor.py"] == 25
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/loop/slots.py", "ops/loop/winmutex.py")
    assert not [rel for rel in _CENSUS if rel in reserved], "an unpinned frozen or byte-pinned file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith(("ops/fleet_kit/", "ops/launcher/"))], "kit or launcher row"


def test_every_site_is_an_overlong_ascii_line():
    """Each finding is a physical line over 120 characters and pure ASCII; the token-kind split is pinned."""
    kinds: Counter = Counter()
    cache: dict[str, str] = {}
    for rel, row in _prod_findings():
        source = cache.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8"))
        line = source.splitlines()[row - 1]
        assert line.isascii(), f"{rel}:{row} is not ASCII, so len() is not ruff's width"
        assert len(line) > _LIMIT, f"{rel}:{row} is {len(line)} characters, not over {_LIMIT}"
        kinds[_line_kind(source, row)] += 1
    assert dict(kinds) == {"string": 384, "comment": 61, "code": 37, "trailing": 1}


def test_rule_is_ignored_in_ruff_toml():
    """E501 stays in the ignore list and out of the select list, so this census is the only watch on it."""
    lint = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))["lint"]
    assert "E501" in lint["ignore"]
    assert not [s for s in lint["select"] if "E501".startswith(s) and s != "E"]
    assert "E" in lint["select"], "the E family is the one that would carry E501 if the ignore were lifted"


def test_probe_flags_overlong_lines_but_not_the_exempt_ones():
    """Positive control: 121 characters is flagged, 120 is not, a lone URL and a noqa line are exempt."""
    over = 'x = "' + "a" * (_LIMIT + 1 - 6) + '"'
    exact = 'y = "' + "a" * (_LIMIT - 6) + '"'
    url = "# " + "http://example.invalid/" + "a" * _LIMIT
    pragma = 'z = "' + "a" * _LIMIT + '"  # noqa: E501'
    assert (len(over), len(exact)) == (_LIMIT + 1, _LIMIT)
    src = "\n".join([over, exact, "# " + "w " * _LIMIT, url, pragma]) + "\n"
    found = [d["location"]["row"] for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert found == [1, 3]
    assert [_line_kind(src, r) for r in found] == ["string", "comment"]
    assert _line_kind("a = 1  # " + "c" * _LIMIT + "\n", 1) == "trailing"
    assert _line_kind("a = [" + ", ".join(["1"] * _LIMIT) + "]\n", 1) == "code"
