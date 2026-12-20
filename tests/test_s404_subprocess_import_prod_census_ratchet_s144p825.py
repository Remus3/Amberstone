"""S144-P-825 - ruff S404 (``import subprocess``, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select S404`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 83
findings in 82 files, and no test named the rule. The rule is preview-only: the stable rule set reports nothing (ruff
warns that the selection has no effect), so this is the only place the sites are watched. Ruff anchors a finding on the
imported name inside an ``import`` statement: the ``subprocess`` alias, with its ``as`` clause when it has one. Every
site is exactly that shape: 81 plain ``import subprocess`` and 2 ``import subprocess as <name>`` (both in
tools/bootstrap_env_check.py, the one file with two findings); 79 sit at module level and 4 inside a function body; 49 are
under tools/. The rule also flags ``from subprocess import ...``, but no production site is one (the shape test refuses it). Two rows are frozen files
(ops/rc_dev_runtime.py and ops/rc_supervisor.py): counted, never edited, pinned by name so a frozen file gaining or losing
a row is a visible edit.

The sites are counted, not rewritten, on purpose: the rule only says "the module can run a shell", which is the point of
every file listed, and the real risk is the call (the S603 census already watches those). Removing an import is not an
option and a ``noqa`` on 83 lines is churn, so a NEW finding is a new file that spawns a process: add a row here on
purpose, after checking that its calls take a list and no ``shell=True``.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_subprocess_import`` re-reads each finding's source span and pins that it is the ``subprocess``
  alias of an ``ast.Import`` (never a ``from`` import), plus the alias / scope split, so a site cannot change shape under
  a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 86 findings in 85 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_RULES = "S404"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_common.py': 1,
    'agents/_supervisor_ephemeral.py': 1,
    'agents/supervisor.py': 1,
    'coaches/voice_coach.py': 1,
    'core/daemon_slayer_client.py': 1,
    'core/data_retention.py': 1,
    'core/highlight_reel.py': 1,
    'core/operator_notify.py': 1,
    'dashboard/_vision_watchdog.py': 1,
    'dashboard/routes_loop_status.py': 1,
    'game_reader/poller.py': 1,
    'ops/audit/p0_inventory.py': 1,
    'ops/audit/p3c23_token_equiv.py': 1,
    'ops/audit/p3c24_token_equiv.py': 1,
    'ops/launcher/service_host.py': 1,
    'ops/loop/claude_stub.py': 1,
    'ops/loop/done_sentinel.py': 1,
    'ops/loop/drain_waves_2_3.py': 1,
    'ops/loop/executor.py': 1,
    'ops/loop/fleet_route.py': 1,
    'ops/loop/interrupt.py': 1,
    'ops/loop/lane_backoff.py': 1,
    'ops/loop/lane_launcher.py': 1,
    'ops/loop/lane_status_landdue.py': 1,
    'ops/loop/loop_controller.py': 1,
    'ops/loop/proc_tree.py': 1,
    'ops/loop/queue_loop.py': 1,
    'ops/loop/repo_review.py': 1,
    'ops/migrate/e_move_helpers.py': 1,
    'ops/rc_dev_runtime.py': 1,
    'ops/rc_supervisor.py': 1,
    'scripts/audit_api_surface.py': 1,
    'scripts/data_commit_prefix.py': 1,
    'scripts/install_hooks.py': 1,
    'scripts/precommit_pycompile.py': 1,
    'tft/cv/ocr_fields.py': 1,
    'tools/ascii_escape_py.py': 1,
    'tools/bootstrap_env_check.py': 2,
    'tools/bot_merge_check.py': 1,
    'tools/build_icons.py': 1,
    'tools/build_installer.py': 1,
    'tools/build_portable.py': 1,
    'tools/build_python_embed.py': 1,
    'tools/build_rank_baselines.py': 1,
    'tools/build_shell.py': 1,
    'tools/bytecode_hygiene.py': 1,
    'tools/census_pins_for.py': 1,
    'tools/ci_impact_selector.py': 1,
    'tools/ci_watchdog.py': 1,
    'tools/citation_audit.py': 1,
    'tools/claude_quota_watch.py': 1,
    'tools/console_flash_control.py': 1,
    'tools/credential_history_scan.py': 1,
    'tools/dependabot_lock_check.py': 1,
    'tools/desktop_e2e/backend.py': 1,
    'tools/dev_cli.py': 1,
    'tools/drift_guard.py': 1,
    'tools/ds_feed_index.py': 1,
    'tools/ds_keepalive.py': 1,
    'tools/edit_lint_check.py': 1,
    'tools/freeze_witness.py': 1,
    'tools/gated_b29_window_parity.py': 1,
    'tools/gated_g601_shell_fresh.py': 1,
    'tools/gated_lx11_minimap_check.py': 1,
    'tools/gated_tft_live_keys.py': 1,
    'tools/gen_archmap.py': 1,
    'tools/ignored_prune_manifest.py': 1,
    'tools/inbox_responder_procs.py': 1,
    'tools/landing_sampler.py': 1,
    'tools/md_guard_selector.py': 1,
    'tools/p3_ascii_census.py': 1,
    'tools/package_portable.py': 1,
    'tools/perf/fake_game_loop.py': 1,
    'tools/perf/release_qa.py': 1,
    'tools/perseus_recall.py': 1,
    'tools/perseus_sync.py': 1,
    'tools/precommit_gate.py': 1,
    'tools/ratchet_rules_union.py': 1,
    'tools/rc_facts.py': 1,
    'tools/repair_mojibake.py': 1,
    'tools/repin_subagent_cli.py': 1,
    'tools/replay_chain_watch.py': 1,
    'tools/repo_insights.py': 1,
    'tools/rewrite_sha_citations.py': 1,
    'tools/run_packaged_smoke.py': 1,
    'tools/scheduled_boot_verify.py': 1,
    'tools/sibling_name_sweep.py': 1,
    'tools/sibling_sweep_ci.py': 1,
    'tools/strip_em_dashes.py': 1,
    'tools/strip_smart_quotes.py': 1,
    'tools/timeline_ingest.py': 1,
    'tools/truth_gate.py': 1,
    'tools/upstream_drift_check.py': 1,
}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"ops/rc_dev_runtime.py", "ops/rc_supervisor.py"}


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True) -> list[dict]:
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


def _prod_findings() -> list[tuple[str, int, int, int]]:
    """(file, 1-based row, 0-based start column, 0-based end column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1))
    return sorted(out)


def _classify(source: str, row: int, start: int, end: int) -> tuple[str, str]:
    """('plain' | 'alias', 'module' | 'nested') of the ``import subprocess`` that owns the finding; asserts its shape."""
    tree = ast.parse(source)
    owners = [n for n in ast.walk(tree) if isinstance(n, ast.Import) and n.lineno <= row <= n.end_lineno]
    assert len(owners) == 1, f"row {row}: expected exactly one import statement, got {len(owners)}"
    node = owners[0]
    span = source.splitlines()[row - 1][start:end]
    parts = span.split()
    assert parts and parts[0] == "subprocess", f"row {row}: the finding span {span!r} does not start at subprocess"
    aliases = [a for a in node.names if a.name == "subprocess"]
    assert len(aliases) == 1, f"row {row}: the import statement does not name subprocess exactly once"
    if aliases[0].asname is None:
        assert parts == ["subprocess"], f"row {row}: unexpected span {span!r}"
        kind = "plain"
    else:
        assert parts == ["subprocess", "as", aliases[0].asname], f"row {row}: unexpected span {span!r}"
        kind = "alias"
    return kind, "module" if node in tree.body else "nested"


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production S404 census moved: a new finding is a new file that spawns a process (add a row here on purpose, "
        f"after checking its calls take a list and no shell=True); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 94  # s185 C47: C45b +1 build_shell, C46 +2 tools/perf; s194 W50-RC-1 +1; S144-Q-431, S144-Q-541 +1 each
    assert len(_CENSUS) == 93
    assert {rel for rel, n in _CENSUS.items() if n > 1} == {"tools/bootstrap_env_check.py"}
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 57  # S144-Q-431 +1 census_pins_for; S144-Q-541 +1 dependabot_lock_check
    assert {rel for rel in _CENSUS if rel in _FROZEN_ROWS} == _FROZEN_ROWS
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "an unpinned frozen file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_a_subprocess_import():
    """Each finding is the ``subprocess`` alias of an ``ast.Import``; the alias and scope splits are pinned."""
    kinds: Counter = Counter()
    for rel, row, start, end in _prod_findings():
        kinds[_classify((REPO_ROOT / rel).read_text(encoding="utf-8"), row, start, end)] += 1
    assert dict(kinds) == {("plain", "module"): 90, ("plain", "nested"): 2, ("alias", "nested"): 2}


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_each_import_shape_but_not_the_near_misses():
    """Positive control: the rule sees plain / aliased / nested subprocess imports and a from-import, not a lookalike."""
    src = (
        "import os\n"
        "import subprocess\n"  # row 2: plain, module level
        "import subprocess as sp\n"  # row 3: aliased
        "from subprocess import run\n"  # a from-import: not flagged
        "import subprocess_tools\n"  # a different module
        "\n"
        "def f():\n"
        "    import subprocess\n"  # row 8: nested
        "    return os, sp, run, subprocess_tools\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [f[0] for f in found] == [2, 3, 4, 8]
    assert [_classify(src, *f) for f in (found[0], found[1], found[3])] == [
        ("plain", "module"), ("alias", "module"), ("plain", "nested"),
    ]
    with pytest.raises(AssertionError):
        _classify(src, *found[2])  # the from-import is not an ast.Import: a production one would fail the shape test
