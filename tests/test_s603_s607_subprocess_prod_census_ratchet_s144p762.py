"""S144-P-762 - ruff S603 and S607 (subprocess calls) are pinned as exact production censuses, S607 by executable vocabulary.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select S603,S607`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 105
S603 sites and 73 S607 sites in 116 (rule, file) rows (re-pinned at the s180 repo landing). S602 / S604 / S605 / S606 are already held at zero
(S602 by ``test_unsafe_call_census_s144p316.py``, S604 / S606 by the bug-class bundles, S605 by
``test_arg003_s605_d402_zero_ratchet_s144p639.py``); S603 and S607 had no ratchet.

- S603 (``subprocess`` call, "check for untrusted input"): ruff reports it on a call whose argv is not an all-literal
  list (a variable, an f-string or a spliced element), so the 105 sites are calls that build part of their argv at run
  time. The test reads each site's own call node and fails on ``shell=`` anything but a literal ``False`` (one site,
  ``tools/dev_cli.py``, states it; S602 is held at zero elsewhere). The rule's advice (validate the input) is a
  per-site review, not a rewrite, so the sites are counted, not changed; a new one is a new finding.
- S607 (partial executable path): the first argv element of every one of the 73 sites is a bare name from a small
  closed vocabulary - ``git`` (48), ``powershell.exe`` (7), ``taskkill`` (6), ``powershell`` (4), ``tasklist`` (2),
  ``schtasks`` (2), ``cmdkey`` (1), ``wmic`` (1), ``cmd`` (1), ``gh`` (1) - all resolved through PATH on purpose (RC
  runs on one Windows box where these live in System32 or the git / gh installs; a full path would hard-code a
  machine path, which this repo never writes). ``test_s607_executable_vocabulary_is_closed`` pins the counts, so a new
  tool name, or a computed first element, is a new finding: justify it and add it here.

Test code is not pinned. Each census row is exact: a count that moves, a file that stops being tracked, or a file that
goes clean fails the test, so the table never carries a dead or stale row. The run uses NO config (``--isolated``).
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

_RULES = "S603,S607"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ('S603', 'agents/_supervisor_common.py'): 1,
    ('S603', 'coaches/voice_coach.py'): 1,
    ('S603', 'core/daemon_slayer_client.py'): 2,
    ('S603', 'core/data_retention.py'): 1,
    ('S603', 'core/operator_notify.py'): 1,
    ('S603', 'dashboard/_vision_watchdog.py'): 3,
    ('S603', 'dashboard/routes_loop_status.py'): 1,
    ('S603', 'ops/audit/p0_inventory.py'): 1,
    ('S603', 'ops/audit/p3c23_token_equiv.py'): 1,
    ('S603', 'ops/audit/p3c24_token_equiv.py'): 1,
    ('S603', 'ops/loop/claude_stub.py'): 1,
    ('S603', 'ops/loop/done_sentinel.py'): 1,
    ('S603', 'ops/loop/drain_waves_2_3.py'): 1,
    ('S603', 'ops/loop/executor.py'): 4,
    ('S603', 'ops/loop/interrupt.py'): 1,
    ('S603', 'ops/loop/lane_launcher.py'): 3,
    ('S603', 'ops/loop/loop_controller.py'): 2,
    ('S603', 'ops/loop/proc_tree.py'): 1,
    ('S603', 'ops/loop/queue_loop.py'): 3,
    ('S603', 'ops/loop/repo_review.py'): 1,
    ('S603', 'ops/migrate/e_move_helpers.py'): 1,
    ('S603', 'ops/rc_dev_runtime.py'): 2,
    ('S603', 'ops/rc_supervisor.py'): 5,
    ('S603', 'scripts/audit_api_surface.py'): 1,
    ('S603', 'scripts/data_commit_prefix.py'): 1,
    ('S603', 'scripts/install_hooks.py'): 2,
    ('S603', 'scripts/precommit_pycompile.py'): 1,
    ('S603', 'tft/cv/ocr_fields.py'): 1,
    ('S603', 'tools/bootstrap_env_check.py'): 2,
    ('S603', 'tools/bot_merge_check.py'): 1,
    ('S603', 'tools/build_installer.py'): 1,
    ('S603', 'tools/build_portable.py'): 1,
    ('S603', 'tools/build_python_embed.py'): 1,
    ('S603', 'tools/build_shell.py'): 3,
    ('S603', 'tools/bytecode_hygiene.py'): 1,
    ('S603', 'tools/census_pins_for.py'): 1,
    ('S603', 'tools/ci_impact_selector.py'): 3,
    ('S603', 'tools/ci_watchdog.py'): 1,
    ('S603', 'tools/claude_quota_watch.py'): 1,
    ('S603', 'tools/credential_history_scan.py'): 1,
    ('S603', 'tools/dependabot_lock_check.py'): 1,
    ('S603', 'tools/desktop_e2e/backend.py'): 2,
    ('S603', 'tools/dev_cli.py'): 2,
    ('S603', 'tools/drift_guard.py'): 2,
    ('S603', 'tools/ds_feed_index.py'): 1,
    ('S603', 'tools/edit_lint_check.py'): 1,
    ('S603', 'tools/freeze_witness.py'): 1,
    ('S603', 'tools/gated_b29_window_parity.py'): 1,
    ('S603', 'tools/gated_lx11_minimap_check.py'): 1,
    ('S603', 'tools/gen_archmap.py'): 1,
    ('S603', 'tools/ignored_prune_manifest.py'): 1,
    ('S603', 'tools/inbox_responder_procs.py'): 2,
    ('S603', 'tools/landing_sampler.py'): 2,
    ('S603', 'tools/md_guard_selector.py'): 1,
    ('S603', 'tools/p3_ascii_census.py'): 1,
    ('S603', 'tools/package_portable.py'): 1,
    ('S603', 'tools/perf/fake_game_loop.py'): 1,
    ('S603', 'tools/perf/release_qa.py'): 1,
    ('S603', 'tools/perseus_recall.py'): 1,
    ('S603', 'tools/perseus_sync.py'): 2,
    ('S603', 'tools/precommit_gate.py'): 3,
    ('S603', 'tools/ratchet_rules_union.py'): 1,
    ('S603', 'tools/rc_facts.py'): 3,
    ('S603', 'tools/replay_chain_watch.py'): 2,
    ('S603', 'tools/repo_insights.py'): 1,
    ('S603', 'tools/rewrite_sha_citations.py'): 1,
    ('S603', 'tools/run_packaged_smoke.py'): 7,
    ('S603', 'tools/sibling_name_sweep.py'): 3,
    ('S603', 'tools/sibling_sweep_ci.py'): 1,
    ('S603', 'tools/truth_gate.py'): 3,
    ('S603', 'tools/upstream_drift_check.py'): 1,
    ('S607', 'agents/_supervisor_common.py'): 1,
    ('S607', 'coaches/voice_coach.py'): 2,
    ('S607', 'core/daemon_slayer_client.py'): 1,
    ('S607', 'core/data_retention.py'): 1,
    ('S607', 'core/operator_notify.py'): 1,
    ('S607', 'dashboard/_vision_watchdog.py'): 1,
    ('S607', 'dashboard/routes_loop_status.py'): 1,
    ('S607', 'game_reader/poller.py'): 1,
    ('S607', 'ops/audit/p0_inventory.py'): 1,
    ('S607', 'ops/audit/p3c23_token_equiv.py'): 2,
    ('S607', 'ops/audit/p3c24_token_equiv.py'): 1,
    ('S607', 'ops/loop/claude_stub.py'): 1,
    ('S607', 'ops/loop/done_sentinel.py'): 1,
    ('S607', 'ops/loop/drain_waves_2_3.py'): 1,
    ('S607', 'ops/loop/executor.py'): 4,
    ('S607', 'ops/loop/interrupt.py'): 1,
    ('S607', 'ops/loop/lane_launcher.py'): 2,
    ('S607', 'ops/loop/loop_controller.py'): 2,
    ('S607', 'ops/loop/queue_loop.py'): 2,
    ('S607', 'ops/loop/repo_review.py'): 2,
    ('S607', 'ops/rc_dev_runtime.py'): 1,
    ('S607', 'ops/rc_supervisor.py'): 3,
    ('S607', 'scripts/audit_api_surface.py'): 1,
    ('S607', 'scripts/install_hooks.py'): 2,
    ('S607', 'scripts/precommit_pycompile.py'): 1,
    ('S607', 'tools/ascii_escape_py.py'): 1,
    ('S607', 'tools/bot_merge_check.py'): 1,
    ('S607', 'tools/build_rank_baselines.py'): 1,
    ('S607', 'tools/bytecode_hygiene.py'): 1,
    ('S607', 'tools/citation_audit.py'): 1,
    ('S607', 'tools/credential_history_scan.py'): 2,
    ('S607', 'tools/dependabot_lock_check.py'): 1,
    ('S607', 'tools/desktop_e2e/backend.py'): 1,
    ('S607', 'tools/dev_cli.py'): 1,
    ('S607', 'tools/drift_guard.py'): 2,
    ('S607', 'tools/ds_feed_index.py'): 1,
    ('S607', 'tools/freeze_witness.py'): 1,
    ('S607', 'tools/gated_tft_live_keys.py'): 1,
    ('S607', 'tools/gen_archmap.py'): 1,
    ('S607', 'tools/ignored_prune_manifest.py'): 1,
    ('S607', 'tools/inbox_responder_procs.py'): 1,
    ('S607', 'tools/landing_sampler.py'): 1,
    ('S607', 'tools/p3_ascii_census.py'): 1,
    ('S607', 'tools/rc_facts.py'): 3,
    ('S607', 'tools/repair_mojibake.py'): 1,
    ('S607', 'tools/replay_chain_watch.py'): 1,
    ('S607', 'tools/repo_insights.py'): 1,
    ('S607', 'tools/rewrite_sha_citations.py'): 1,
    ('S607', 'tools/scheduled_boot_verify.py'): 1,
    ('S607', 'tools/sibling_name_sweep.py'): 3,
    ('S607', 'tools/strip_em_dashes.py'): 1,
    ('S607', 'tools/strip_smart_quotes.py'): 1,
    ('S607', 'tools/timeline_ingest.py'): 1,
    ('S607', 'tools/truth_gate.py'): 3,
}

_S607_VOCABULARY = {
    "git": 49,
    "powershell.exe": 7,
    "taskkill": 7,
    "powershell": 4,
    "tasklist": 1,
    "schtasks": 2,
    "cmdkey": 1,
    "wmic": 1,
    "cmd": 1,
    "gh": 1,
}


def _ruff(args: list[str], select: str, stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", select, *args],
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


def _prod_findings() -> list[tuple[str, str, int, int]]:
    """(code, file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."], _RULES):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _tree(rel: str) -> ast.AST:
    return ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))


def test_production_census_matches_exactly():
    actual = Counter((code, rel) for code, rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S603 / S607 census moved: a new subprocess call is a real finding (justify it, or add a row "
        f"here), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted({rel for _, rel in _CENSUS if rel not in held})
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The two rules' totals, so a row edited by hand cannot quietly trade one rule's count for the other's."""
    per_rule = Counter()
    for (code, _), n in _CENSUS.items():
        per_rule[code] += n
    assert dict(per_rule) == {"S603": 114, "S607": 74}  # S144-Q-431 +1 S603 (census_pins_for); S144-Q-541 +1 each (dependabot_lock_check)
    assert len(_CENSUS) == 125


def test_s603_sites_never_ask_for_a_shell():
    """Every S603 call node is found, and none passes ``shell=`` other than a literal ``False``."""
    checked = 0
    for code, rel, row, col in _prod_findings():
        if code != "S603":
            continue
        calls = [n for n in ast.walk(_tree(rel))
                 if isinstance(n, ast.Call) and (n.lineno, n.col_offset) == (row, col)]
        assert calls, f"{rel}:{row} no call node at the finding position"
        for call in calls:
            for kw in call.keywords:
                if kw.arg == "shell":
                    assert isinstance(kw.value, ast.Constant) and kw.value.value is False, (
                        f"{rel}:{row} passes shell= other than a literal False"
                    )
        checked += 1
    assert checked == 114


def test_s607_executable_vocabulary_is_closed():
    """The first argv element of every S607 site is a literal bare name from the closed vocabulary."""
    names: Counter = Counter()
    for code, rel, row, col in _prod_findings():
        if code != "S607":
            continue
        nodes = [n for n in ast.walk(_tree(rel))
                 if isinstance(n, (ast.List, ast.Tuple)) and (n.lineno, n.col_offset) == (row, col)]
        assert nodes, f"{rel}:{row} the finding is not on a list or tuple argv literal"
        first = nodes[0].elts[0] if nodes[0].elts else None
        assert isinstance(first, ast.Constant) and isinstance(first.value, str), (
            f"{rel}:{row} the executable is computed, not a literal name"
        )
        names[first.value] += 1
    assert dict(names) == _S607_VOCABULARY


def test_probe_is_live():
    """The isolated run reports each shape the ratchet is about, so an empty tree result is a real scan."""
    probe = chr(10).join(("import subprocess", 'subprocess.run(["git", arg], check=False)', ""))
    codes = sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], _RULES, stdin=probe))
    assert codes == ["S603", "S607"]
    literal = chr(10).join(("import subprocess", 'subprocess.run(["git", "status"], check=False)', ""))
    codes = [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], _RULES, stdin=literal)]
    assert codes == ["S607"], "an all-literal argv is S607 only; S603 needs a run-time element"
