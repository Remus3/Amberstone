"""S144-P-769 - ruff TRY301 (a raise inside a try body that its own handler catches) is pinned as an exact production census.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select TRY301`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 84 sites
in 51 files (re-pinned at the s180 repo landing), and the rule had no ratchet. Every site is a ``raise`` of a named exception that sits in the body of its
innermost enclosing ``try`` (never in a handler, ``else`` or ``finally``), and that ``try`` has handlers: 70 have one
handler, 8 have two and 6 have three. The raised types are 34 ``ValueError``, 9 ``RuntimeError``, 7 ``OSError``, 7
``TypeError`` and a tail of module-local error classes plus SystemExit, sqlite3.DatabaseError and FileExistsError. Most are a validation step whose failure is meant to reach the
same handler as the call beside it (one degraded-result path), and some sit in frozen modules, so the sites are
counted, not rewritten.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW raise-inside-try is a new finding: hoist the check out
  of the try, or add a row here on purpose.
- ``test_every_site_is_a_raise_in_a_handled_try_body`` reads each finding's raise node and pins the shape (the raise is
  in the innermost try's body, that try has a handler, and the handler-count split), so a site cannot change kind
  under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 83 findings in 50 files (counts quoted above are
earlier measurements; the pinned constants below are authoritative).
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

_RULE = "TRY301"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_minimap_bbox.py": 1,
    "agents/_supervisor_ephemeral.py": 1,
    "agents/daemon_slayer/fight_report.py": 1,
    "agents/supervisor.py": 2,
    "coaches/_arena_item_advisor.py": 1,
    "coaches/sr_user_builds.py": 1,
    "core/aram_comp_verdict.py": 2,
    "core/augment_external_source.py": 3,
    "core/comp_coverage.py": 1,
    "core/highlight_reel.py": 3,
    "core/live_event_hub.py": 1,
    "core/live_metrics.py": 2,
    "core/minimap_identity.py": 1,
    "core/rank_tier_source.py": 1,
    "core/replay_history.py": 3,
    "core/sgp_client.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/synergy_external_source.py": 2,
    "core/vision_template_match.py": 2,
    "dashboard/_deterministic_coaching.py": 3,
    "dashboard/_idempotency.py": 1,
    "dashboard/_state_builder.py": 1,
    "item_advisor.py": 1,
    "lcu/lcu_rune_writer.py": 3,
    "ops/launcher/service_host.py": 1,
    "ops/loop/fleet_route.py": 2,
    "ops/loop/lane_launcher.py": 2,
    "ops/loop/lanes.py": 1,
    "ops/loop/proc_tree.py": 1,
    "ops/rc_supervisor.py": 1,
    "ops/rc_transactional_deploy.py": 3,
    "scripts/build_spell_cast_rates.py": 2,
    "scripts/repair_tft_match_rows.py": 1,
    "scripts/tft_patch_delta.py": 1,
    "tft/rounds/store.py": 1,
    "tools/backfill_match_ingest_misattribution.py": 2,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 4,
    "tools/gated_g232_layout_diff.py": 2,
    "tools/gated_g239_wave_clock.py": 1,
    "tools/gated_lx11_minimap_check.py": 2,
    "tools/moon_sync_poller.py": 2,
    "tools/progress_watch.py": 1,
    "tools/rc_facts.py": 1,
    "tools/regen_ranged_marksman_builds_item213.py": 1,
    "tools/run_phase2_perf.py": 1,
    "tools/screen_agent.py": 1,
    "tools/slot_bucket_audit.py": 1,
    "tools/spec_watch.py": 1,
    "tools/upstream_drift_check.py": 7,
    "vision_server/_inference.py": 1,
}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", _RULE, *args],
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _raise_and_try(rel: str, row: int, col: int) -> tuple[ast.Raise, ast.Try, bool]:
    """The raise node at the finding position, its innermost enclosing try, and whether the raise is in its body."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [n for n in ast.walk(tree) if isinstance(n, ast.Raise) and (n.lineno, n.col_offset) == (row, col)]
    assert len(found) == 1, f"{rel}:{row} expected exactly one raise at the finding position, got {len(found)}"
    node = found[0]
    while node in parent:
        up = parent[node]
        if isinstance(up, ast.Try):
            return found[0], up, node in up.body
        node = up
    raise AssertionError(f"{rel}:{row} the raise is not under a try")


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production TRY301 census moved: a new raise inside a try body is a real finding (hoist the check out of "
        f"the try, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 83
    assert len(_CENSUS) == 50


def test_every_site_is_a_raise_in_a_handled_try_body():
    """Each finding raises a named exception in the body of its innermost try, which has at least one handler."""
    handlers: Counter = Counter()
    raised: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        node, tr, in_body = _raise_and_try(rel, row, col)
        assert node.exc is not None, f"{rel}:{row} a bare re-raise is not a TRY301 site"
        assert in_body, f"{rel}:{row} the raise is not in the try body (handler, else or finally)"
        assert tr.handlers, f"{rel}:{row} the enclosing try has no handler"
        handlers[len(tr.handlers)] += 1
        exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
        raised[ast.unparse(exc)] += 1
        checked += 1
    assert checked == 83
    assert dict(handlers) == {1: 68, 2: 8, 3: 7}, f"the handler-count split moved: {dict(handlers)}"
    named = {k: raised[k] for k in ("ValueError", "RuntimeError", "OSError", "TypeError")}
    assert named == {"ValueError": 33, "RuntimeError": 9, "OSError": 7, "TypeError": 7}, f"the raised-type split moved: {named}"


def test_probe_is_live():
    """The isolated run reports a raise in a handled try body, not one in a handler or outside any try."""
    nl = chr(10)
    inside = nl.join(("def f(x):", "    try:", "        if x < 0:", "            raise ValueError('bad')",
                      "        return x", "    except ValueError:", "        return 0", ""))
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=inside)] == ["TRY301"]
    in_handler = nl.join(("def f(x):", "    try:", "        return int(x)", "    except ValueError:",
                          "        raise RuntimeError('bad')", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=in_handler) == []
    outside = nl.join(("def f(x):", "    if x < 0:", "        raise ValueError('bad')", "    return x", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=outside) == []
