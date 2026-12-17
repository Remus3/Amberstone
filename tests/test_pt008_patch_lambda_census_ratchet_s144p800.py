"""S144-P-800 - ruff PT008 (patching with a ``lambda`` instead of ``return_value=``) is pinned as an exact per-file census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select PT008`` over every tracked ``.py`` minus the
vendored ``ops/fleet_kit`` and the agent3 suite: 114 findings in 52 files, ALL of them test code (the one outside
``tests/`` is in ``agents/daemon_slayer/tests``). PT008 had no ratchet and no row named it. Production code carries
zero (a ``mock.patch`` call is test machinery), and that is asserted separately so it can never be diluted by the
test census.

Each finding is reported at the callee of a ``patch`` / ``patch.object`` call that is handed a ``lambda`` as the
replacement. The sites are counted, not rewritten: ``return_value=`` would swap the plain function for a ``MagicMock`` (truthy,
accepts any attribute and any call shape), and a lambda that takes ``*a, **k`` or builds a fresh value per call has no
``return_value=`` spelling at all. Rewriting 114 sites across 52 files is a behaviour change in test doubles, not a
cleanup. A NEW lambda patch cannot enter unless this census is
edited on purpose.

Each row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the census, so
the table never carries a dead or stale row (the baseline only shrinks). The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 119 findings in 53 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# test file -> exact PT008 finding count.
_CENSUS = {
    "agents/daemon_slayer/tests/test_mana_coupling_transport_rm118.py": 1,
    "tests/conftest.py": 2,
    "tests/fu02_team_context/test_fanout.py": 5,
    "tests/preflip_mode/test_body_data_mode_no_flap.py": 1,
    "tests/preflip_mode/test_state_builder_preflip.py": 2,
    "tests/rc2_l3/test_lcu_inprocess_true_audit_s144.py": 1,
    "tests/snapshot_regressions/test_app_authority.py": 1,
    "tests/test_aram_brawl_vision_relay_rm869.py": 1,
    "tests/test_aram_mayhem_augment_reco_rm860.py": 5,
    "tests/test_aram_shadow_enemy_less_rm852.py": 1,
    "tests/test_aram_state_debounce.py": 1,
    "tests/test_aram_vision_cadence_fastpoll.py": 4,
    "tests/test_arena_state_debounce.py": 1,
    "tests/test_augment_external_source.py": 6,
    "tests/test_augment_recommender.py": 13,
    "tests/test_b4_live_directive_suppression.py": 1,
    "tests/test_build_orders_generate.py": 4,
    "tests/test_carry_coherence_rerank.py": 3,
    "tests/test_champ_select_deterministic_true_audit_s144.py": 1,
    "tests/test_cherry_augments_patch_stamp.py": 1,
    "tests/test_comp_coverage.py": 1,
    "tests/test_comp_coverage_hardening_s144t693.py": 2,
    "tests/test_health_all_rc_fatal_s144u843.py": 1,
    "tests/test_health_all_unknown_y13.py": 1,
    "tests/test_health_all_vision_key_s144u842.py": 1,
    "tests/test_http_client_response_size_cap.py": 1,
    "tests/test_item_wpa_audit_s144.py": 1,
    "tests/test_lcu_rune_writer_backoff_rm297c.py": 5,
    "tests/test_liveclient_cache_envelope_validation.py": 1,
    "tests/test_loop_adjudicate_robustness.py": 3,
    "tests/test_loop_adjudicator.py": 1,
    "tests/test_p2w1_dash_c.py": 1,
    "tests/test_p2w1_dash_e.py": 2,
    "tests/test_rc_supervisor_phase3_watcher.py": 3,
    "tests/test_rewind_duplicate_children.py": 4,
    "tests/test_rewind_timeline_429_retry.py": 3,
    "tests/test_riot_api_negative_cache_rm163.py": 2,
    "tests/test_riot_api_rate_limit_outcome.py": 4,
    "tests/test_rm875_apply_mode_modifiers_archetype_dispatch.py": 2,
    "tests/test_rm875_ds_calibration_rerun_inputs.py": 1,
    "tests/test_role_bracket_bench_true_audit_s144.py": 1,
    "tests/test_routes_duo_synergy_true_audit_s144t601.py": 3,
    "tests/test_routes_spike_markers_true_audit_s144t341.py": 5,
    "tests/test_routes_team_context_true_audit_s144.py": 2,
    "tests/test_screen_read.py": 1,
    "tests/test_state_builder_archetype_nudge.py": 3,
    "tests/test_state_builder_archetype_pick.py": 1,
    "tests/test_state_builder_cleared_at.py": 1,
    "tests/test_state_builder_latency_rc2.py": 2,
    "tests/test_tft_board_panel_s134.py": 1,
    "tests/test_tft_context.py": 1,
    "tests/test_tft_standalone_client_s134.py": 2,
    "tests/test_vision_watchdog_rm735.py": 1,
    "tests/test_wr_denominator_consistency.py": 1,
    "tests/test_ws3_ws4_shadow_test_leak_rm872.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", "PT008", *args],
        cwd=REPO_ROOT, capture_output=True, text=True, timeout=300, input=stdin, check=False, **kwargs,
    )
    # ruff exits 1 when it reports anything; 2 is a real failure.
    assert proc.returncode in (0, 1), proc.stderr[-400:]
    return json.loads(proc.stdout)


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if not t.startswith(_OUT_OF_SCOPE)}
    assert len(held) > 500, "the tracked-file walk returned almost nothing"
    return held


def _raw() -> list[tuple[str, dict]]:
    held = _held()
    return [
        (rel, d)
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    ]


def _findings() -> list[str]:
    return sorted(rel for rel, _ in _raw())


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_census_is_exact():
    got = dict(Counter(_findings()))
    assert got == _CENSUS, (
        "PT008 census moved (a new patch should not hand a lambda as the replacement): "
        f"new or changed {sorted(set(got.items()) ^ set(_CENSUS.items()))}"
    )


def test_production_code_has_zero_pt008():
    assert [rel for rel in _findings() if not _is_test_code(rel)] == []


def test_census_files_are_tracked_test_code():
    held = _held()
    gone = sorted(rel for rel in _CENSUS if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"
    assert [rel for rel in _CENSUS if not _is_test_code(rel)] == []


def test_census_total_is_pinned():
    assert sum(_CENSUS.values()) == 121
    assert len(_CENSUS) == 55


def test_every_site_is_a_call_with_a_lambda_argument():
    """Each finding sits on the callee of a Call that is handed an ``ast.Lambda`` (positional or keyword)."""
    bad = []
    trees: dict[str, ast.Module] = {}
    for rel, d in _raw():
        tree = trees.setdefault(rel, ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8")))
        row, col = d["location"]["row"], d["location"]["column"] - 1
        calls = [
            n for n in ast.walk(tree)
            if isinstance(n, ast.Call) and (n.func.lineno, n.func.col_offset) == (row, col)
        ]
        ok = any(
            isinstance(a, ast.Lambda) for c in calls for a in (*c.args, *(k.value for k in c.keywords))
        )
        if not ok:
            bad.append((rel, row))
    assert bad == []


def test_probe_is_live():
    """The isolated run reports the shape the ratchet is about, so an empty result is a real scan."""
    source = (
        "from unittest import mock" + chr(10)
        + "def test_x():" + chr(10)
        + "    with mock.patch('os.getcwd', lambda: 'x'):" + chr(10)
        + "        pass" + chr(10)
    )
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=source)
    assert [d["code"] for d in found] == ["PT008"]
