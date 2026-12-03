"""S144-P-806 - ruff ISC004 (unparenthesized implicit string concatenation in a collection) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select ISC004`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 164
findings in 69 files, and the rule had no ratchet (``test_isc001_same_line_concat_ratchet_s144p507`` names it only to say
its roughly 150 hits are deliberate wraps and not the same-line missing-comma bug that ISC001 holds at two). Every
finding is ONE list or tuple element that is a multi-line run of adjacent string literals with no ``+`` and no
parentheses: 110 sit in a list and 54 in a tuple; 112 contain an f-string piece (a JoinedStr) and 52 are plain
literals (a Constant). 106 are in 47 files under ``tools/``. The idiom is a wrapped help / message / report line kept
inside a collection, so the sites are counted, not rewritten (wrapping 164 elements in parentheses is churn with no
behaviour change). None is in a frozen file.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW unparenthesized implicit concatenation in a list or tuple
  is a new finding: parenthesize it (or join it with ``+``) so a dropped comma cannot silently fuse two elements, or add
  a row here on purpose.
- ``test_every_site_is_a_multiline_literal_run_in_a_list_or_tuple`` reads each finding's node by position, requires a
  string node that spans lines and whose parent is a List or Tuple, and pins the parent and node-kind splits, so a
  site cannot change kind under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 170 findings in 72 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_RULES = "ISC004"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_FROZEN = frozenset({
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
})

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_ephemeral.py": 3,
    "agents/daemon_slayer/_ability_wiki_damage_registry.py": 2,
    "agents/daemon_slayer/burst.py": 2,
    "agents/daemon_slayer/focus_board.py": 3,
    "coaches/adaptation_hint_champion.py": 1,
    "coaches/voice_coach.py": 1,
    "core/config_validator.py": 2,
    "core/focus_board_live.py": 2,
    "core/ops_panels.py": 2,
    "core/pgr_event_report.py": 1,
    "core/precomputed_replay_narrative.py": 5,
    "core/vod_retention.py": 3,
    "dashboard/routes_last_match.py": 1,
    "dashboard/routes_session_hygiene.py": 1,
    "dashboard/routes_vision_calibrator.py": 1,
    "docs/_rsc_score/tally_ab.py": 6,
    "ops/audit/ds_perm_swarm/dsp10_pass2_verify.py": 1,
    "ops/audit/ds_perm_swarm/rf4_verify.py": 1,
    "ops/audit/ds_perm_swarm/run_consolidate.py": 1,
    "ops/audit/lolmath_ds_sweep/gen_md.py": 11,
    "ops/loop/executor.py": 1,
    "ops/loop/repo_review.py": 7,
    "tools/aram_raw_replay.py": 4,
    "tools/backfill_match_ingest_misattribution.py": 7,
    "tools/build_order_coverage.py": 2,
    "tools/build_portable.py": 3,
    "tools/build_rank_baselines.py": 1,
    "tools/champ_select_shadow_report.py": 4,
    "tools/ci_watchdog.py": 2,
    "tools/credential_patterns.py": 2,
    "tools/ds_allyamp_build.py": 1,
    "tools/ds_antitank_build.py": 1,
    "tools/ds_calibration_report.py": 5,
    "tools/ds_extendedduel_build.py": 1,
    "tools/ds_feed_watch.py": 1,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_objdamage_build.py": 1,
    "tools/ds_scaling_build.py": 1,
    "tools/ds_threatrange_build.py": 1,
    "tools/ds_waveclear_build.py": 1,
    "tools/ds_zonecontrol_build.py": 1,
    "tools/gated_g246_killer_readers.py": 2,
    "tools/gated_g416_counter_chips.py": 1,
    "tools/gated_g419_cache_freeze.py": 1,
    "tools/gated_g5_focus_layout.py": 1,
    "tools/gated_g704_st_census.py": 1,
    "tools/gated_g714_hp_curve.py": 2,
    "tools/gated_g715_crit_share.py": 3,
    "tools/gated_lx02_payload_check.py": 1,
    "tools/gated_lx03_session_check.py": 3,
    "tools/gated_lx04_cast_check.py": 3,
    "tools/gated_lx05_tape_check.py": 3,
    "tools/gated_lx06_events_check.py": 4,
    "tools/gated_lx07_recap_check.py": 2,
    "tools/gated_lx08_ranks_check.py": 3,
    "tools/gated_lx09_mark_check.py": 5,
    "tools/gated_rm881_duo_lobby.py": 2,
    "tools/gated_tft_live_keys.py": 1,
    "tools/gated_tft_lt02r.py": 1,
    "tools/gated_tft_qa_summary.py": 3,
    "tools/gated_tls_2999_probe.py": 3,
    "tools/gated_y01_chain_report.py": 1,
    "tools/lcu_push_watcher.py": 1,
    "tools/ocr_shadow_report.py": 1,
    "tools/outbound_reciprocity_check.py": 1,
    "tools/progress_watch.py": 2,
    "tools/rc_facts.py": 8,
    "tools/replay_laning_verdict_validate.py": 3,
    "tools/repo_insights.py": 7,
    "tools/scheduled_boot_verify.py": 1,
    "tools/stop_claim_gate.py": 1,
    "tools/timeline_ingest.py": 1,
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


def _is_prod(rel: str) -> bool:
    return not (rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE))


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int, int]]:
    """(file, 1-based row, 1-based column, 1-based end row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"], d["end_location"]["row"]))
    return sorted(out)


def _node(rel: str, row: int, col: int) -> tuple[ast.AST, ast.AST]:
    """The one string node that starts at a finding position, with its parent."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parents = {}
    for parent in ast.walk(tree):
        for child in ast.iter_child_nodes(parent):
            parents[child] = parent
    found = [n for n in ast.walk(tree)
             if isinstance(n, (ast.Constant, ast.JoinedStr)) and n.lineno == row and n.col_offset + 1 == col
             and (isinstance(n, ast.JoinedStr) or isinstance(n.value, str))
             and not isinstance(parents.get(n), ast.JoinedStr)]  # a JoinedStr's first piece shares its start
    assert len(found) == 1, f"{rel}:{row}:{col} expected exactly one string node at the finding, got {len(found)}"
    return found[0], parents[found[0]]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ISC004 census moved: a new implicit concatenation in a list or tuple is a real finding "
        f"(parenthesize it, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 170
    assert len(_CENSUS) == 72
    assert max(_CENSUS.values()) == 11
    assert _CENSUS["ops/audit/lolmath_ds_sweep/gen_md.py"] == 11
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("tools/")) == 112
    assert len([rel for rel in _CENSUS if rel.startswith("tools/")]) == 50
    assert not [rel for rel in _CENSUS if rel in _FROZEN]


def test_every_site_is_a_multiline_literal_run_in_a_list_or_tuple():
    """Each finding is one multi-line string element of a List or Tuple; the parent and node-kind splits are exact."""
    parents: Counter = Counter()
    kinds: Counter = Counter()
    checked = 0
    for rel, row, col, end_row in _prod_findings():
        node, parent = _node(rel, row, col)
        assert node.end_lineno == end_row and end_row > row, f"{rel}:{row} is not a multi-line run of literals"
        assert isinstance(parent, (ast.List, ast.Tuple)), f"{rel}:{row} the parent is {type(parent).__name__}"
        assert node in parent.elts, f"{rel}:{row} the run is not a direct element of its collection"
        parents[type(parent).__name__] += 1
        kinds[type(node).__name__] += 1
        checked += 1
    assert checked == 170
    assert dict(parents) == {"List": 116, "Tuple": 54}, f"the parent split moved: {dict(parents)}"
    assert dict(kinds) == {"JoinedStr": 118, "Constant": 52}, f"the node-kind split moved: {dict(kinds)}"


def test_probe_is_live():
    """The isolated run reports an unparenthesized run in a list, not a parenthesized one or a comma-split pair."""
    nl = chr(10)
    bare = nl.join(("X = [", '    "a"', '    "b",', '    "c",', "]", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)] == ["ISC004"]
    wrapped = nl.join(("X = [", '    ("a"', '     "b"),', '    "c",', "]", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=wrapped) == []
    split = nl.join(("X = [", '    "a",', '    "b",', "]", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=split) == []
