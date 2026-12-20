"""S144-P-754 - ruff ARG004 (unused static-method argument) and S311 (non-cryptographic random) are pinned as exact censuses.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select ARG004,S311`` over every tracked ``.py`` minus
the vendored ``ops/fleet_kit`` and the agent3 suite: 68 findings (re-pinned at the s180 repo landing). Neither rule had a ratchet. Every site is counted, not
rewritten, because the rule's advice does not fit it:

Production (7 sites in 5 files, each a deliberate shape):

- ``app/_loop.py`` ARG004 x1 - ``_on_exception(loop, context)`` is an asyncio exception-handler callback, whose
  ``(loop, context)`` signature is fixed by the event loop. Frozen file, not edited.
- ``coaches/brawl_coach.py`` ARG004 x2 - ``_ds_resolver_mode`` / ``_ds_engine_mode`` keep the parameter the shared
  mode-resolver call sites pass; the Brawl arm is a constant by design (see the comment above them).
- ``tools/champion_loadout_cleanup_pollution_item213.py`` ARG004 x1 - ``_detect_archetype(bp, mode)`` keeps the
  caller-facing signature.
- ``ops/loop/slots.py`` S311 x1 - the retry-backoff jitter; a scheduling spread, never a secret. The file is
  byte-pinned across repos (``SHARED_SHA256``) so it is not edited here.
- ``tools/overlay_legibility_preview.py`` S311 x2 - a SEEDED ``random.Random`` that makes a preview render
  reproducible; reproducibility is the point, cryptographic strength would defeat it.

Test code: seeded fuzz / shuffle corpora (S311) and fake or stub static methods that mirror a real signature (ARG004).

Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
census test, so the table never carries a dead or stale row. A NEW production site cannot enter without a deliberate
edit here, with its reason. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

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

_RULES = "ARG004,S311"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, production file) -> exact finding count; the reason for each row is in the module docstring.
_PROD_CENSUS = {
    ("ARG004", "app/_loop.py"): 1,
    ("ARG004", "coaches/brawl_coach.py"): 2,
    ("ARG004", "tools/champion_loadout_cleanup_pollution_item213.py"): 1,
    ("S311", "ops/loop/slots.py"): 1,
    ("S311", "tools/overlay_legibility_preview.py"): 2,
}

# (rule, test file) -> exact finding count.
_TEST_CENSUS = {
    ("ARG004", "tests/test_drain_waves_2_3_worktree_setup.py"): 2,
    ("ARG004", "tests/test_inbox_tick_v8.py"): 2,
    ("ARG004", "tests/test_live_write_tracer_selftest.py"): 1,
    ("ARG004", "tests/test_loop_control_contention.py"): 6,
    ("ARG004", "tests/test_loop_control_idempotency.py"): 1,
    ("ARG004", "tests/test_loop_status_route.py"): 3,
    ("ARG004", "tests/test_regen_arena_laning_table_true_audit_s144t1383.py"): 1,
    ("ARG004", "tests/test_rm2119_runner_stream_json.py"): 1,
    ("ARG004", "tests/test_rm443_core_loader_retry.py"): 3,
    ("ARG004", "tests/test_rm450_core_residuals.py"): 4,
    ("ARG004", "tests/test_rm838_reply_scrub_ds.py"): 1,
    ("ARG004", "tests/test_tft_live_analysis_lane8_cycle43.py"): 3,
    ("ARG004", "tests/test_tft_live_analysis_rm302_timeout.py"): 2,
    ("S311", "tests/test_carry_share_hardening_s144t597.py"): 2,
    ("S311", "tests/test_comp_coverage.py"): 1,
    ("S311", "tests/test_credential_patterns_left_edge.py"): 1,
    ("S311", "tests/test_credential_patterns_true_audit_s144t819.py"): 1,
    ("S311", "tests/test_gated_g238_top_pick_flip.py"): 1,
    ("S311", "tests/test_input_parser_redos_codeql.py"): 1,
    ("S311", "tests/test_live_item_tape.py"): 1,
    ("S311", "tests/test_math_core_true_audit_s144.py"): 2,
    ("S311", "tests/test_mayhem_augment_source_rm866.py"): 1,
    ("S311", "tests/test_obs_frame_source_true_audit_s144.py"): 1,
    ("S311", "tests/test_progress_reaper_rm816.py"): 1,
    ("S311", "tests/test_prompt_sanitize_audit_s144.py"): 1,
    ("S311", "tests/test_replay_session.py"): 1,
    ("S311", "tests/test_sibling_name_sweep.py"): 1,
    ("S311", "tests/test_stop_claim_gate_alt_scan_s144q04.py"): 1,
    ("S311", "tests/test_stop_claim_gate_git_options_redos.py"): 1,
    ("S311", "tests/test_stop_claim_gate_heredoc_summary_scan_rm829.py"): 1,
    ("S311", "tests/test_stop_claim_gate_option_scan_rm765.py"): 1,
    ("S311", "tests/test_stop_claim_gate_span_scan_rm814.py"): 1,
    ("S311", "tests/test_stop_claim_gate_subagent_evidence_rm687.py"): 1,
    ("S311", "tests/test_survivorship_deflates_separation.py"): 3,
    ("S311", "tests/test_tft_engine_comps.py"): 1,
    ("S311", "tests/test_tft_engine_milestones.py"): 1,
    ("S311", "tests/test_tft_engine_placement_stats_rm893.py"): 1,
    ("S311", "tests/test_tft_rounds_store.py"): 2,
    ("S311", "tests/test_tft_stage_gate_rm615.py"): 1,
    ("S311", "tests/test_tft_setdata_infer_s182.py"): 2,
    ("S311", "tests/test_ui_feedback_true_audit_s144t182.py"): 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULES, *args],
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


def _findings() -> list[tuple[str, str, int]]:
    held = _held()
    return sorted(
        (d["code"], rel, d["location"]["row"])
        for d in _ruff(["."])
        if (rel := relative_posix(Path(d["filename"]).resolve())) in held
    )


def _is_test_code(rel: str) -> bool:
    return rel.startswith("tests/") or "/tests/" in rel or rel.rsplit("/", 1)[-1].startswith("test_")


def test_production_census_is_exact():
    got = Counter((c, rel) for c, rel, _ in _findings() if not _is_test_code(rel))
    assert dict(got) == _PROD_CENSUS, (
        "ARG004 / S311 census in production code moved (a new site needs a reason in the module docstring): "
        f"new or changed {sorted(set(got.items()) ^ set(_PROD_CENSUS.items()))}"
    )


def test_test_code_census_is_exact():
    got = Counter((c, rel) for c, rel, _ in _findings() if _is_test_code(rel))
    assert dict(got) == _TEST_CENSUS, (
        "ARG004 / S311 census in test code moved: "
        f"new or changed {sorted(set(got.items()) ^ set(_TEST_CENSUS.items()))}"
    )


def test_census_files_are_tracked():
    held = _held()
    gone = sorted(rel for _, rel in {**_PROD_CENSUS, **_TEST_CENSUS} if rel not in held)
    assert not gone, f"census rows name files that are no longer tracked: {gone}"


@pytest.mark.parametrize(
    ("source", "code"),
    [
        ("class C:" + chr(10) + "    @staticmethod" + chr(10) + "    def f(unused):" + chr(10) + "        return 1" + chr(10), "ARG004"),
        ("import random" + chr(10) + "x = random.random()" + chr(10), "S311"),
    ],
    ids=["ARG004", "S311"],
)
def test_probe_is_live(source, code):
    """The isolated run reports each shape the ratchet is about, so an empty result is a real scan."""
    found = _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=source)
    assert code in [d["code"] for d in found]
