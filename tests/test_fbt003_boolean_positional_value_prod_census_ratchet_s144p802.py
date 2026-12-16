"""S144-P-802 - ruff FBT003 (a boolean literal passed positionally in a call) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select FBT003`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 471
findings in 57 files (re-pinned at the s180 repo landing) (the whole tree reports 1781, the rest is test code), and the rule had no ratchet. Ruff anchors a
finding on the boolean ``Constant`` itself, and every one is a positional argument of a ``Call``: 294 ``False`` and 177
``True``; 436 callees are a bare name and 35 an attribute. Two files carry most of it by one idiom each:
``agents/daemon_slayer/server.py`` (203, every one a call of the ``_opt_bool`` request-flag reader with a positional
default) and ``agents/daemon_slayer/cc_output.py`` (71, calls of ``add`` with a trailing boolean); 75 sit in 12 files
under ``tools/``. The sites are counted, not rewritten: moving a default to a keyword across hundreds of call sites in
the DS engine is churn against a hot module with no behaviour change.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW boolean positional argument is a new finding: pass it by
  keyword, or add a row here on purpose.
- ``test_every_site_is_a_boolean_positional_argument`` reads each finding's call node, matches the argument by its
  position and pins the value and callee-shape splits, so a site cannot change kind under a count that happens to stay
  level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s197 true-audit landing to the merged tree: 472 findings in 58 files (counts quoted above are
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

_RULES = "FBT003"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_common.py": 1,
    "agents/daemon_slayer/cc_output.py": 71,
    "agents/daemon_slayer/dsp_live_consumers.py": 2,
    "agents/daemon_slayer/ehp.py": 2,
    "agents/daemon_slayer/server.py": 203,
    "coaches/aram_coach.py": 2,
    "core/aram_comp_verdict.py": 6,
    "core/build_planner_legality.py": 1,
    "core/corpus_hygiene.py": 5,
    "core/disk_guard.py": 2,
    "core/focus_board_live.py": 3,
    "core/game_window.py": 1,
    "core/live_event_deriver.py": 1,
    "core/live_item_tape_store.py": 1,
    "core/math_core.py": 4,
    "core/obs_recorder.py": 3,
    "core/recycle_bin.py": 6,
    "core/screen_grab.py": 1,
    "core/tft_stage_gate.py": 4,
    "core/vision_profiles.py": 1,
    "dashboard/_arm_confirm.py": 9,
    "dashboard/_json_flags.py": 1,
    "dashboard/_liveclient.py": 1,
    "dashboard/routes_archetype.py": 1,
    "dashboard/routes_build_plan.py": 1,
    "dashboard/routes_coach.py": 1,
    "dashboard/routes_loadout.py": 1,
    "dashboard/routes_moon_sync.py": 1,
    "dashboard/routes_sr_draft.py": 3,
    "dashboard/routes_state.py": 1,
    "lib/game_data/sources.py": 3,
    "ops/audit/ds_perm_swarm/dsv5_lean_probe.py": 8,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 6,
    "ops/launcher/updater.py": 2,
    "ops/loop/drain_waves_2_3.py": 4,
    "ops/loop/executor.py": 2,
    "ops/loop/lane_backoff.py": 3,
    "ops/loop/queue_loop.py": 1,
    "ops/loop/slots.py": 1,
    "ops/loop/winmutex.py": 1,
    "ops/rc_supervisor.py": 2,
    "performance_tracker.py": 9,
    "scripts/fetch_cdragon_tft.py": 2,
    "scripts/rewind_scraper.py": 9,
    "tft/tft_prompt.py": 2,
    "tools/bytecode_hygiene.py": 1,
    "tools/console_flash_detector.py": 1,
    "tools/gated_b29_window_parity.py": 1,
    "tools/gated_g505_mode_mods.py": 4,
    "tools/hotfix_zaahen_loadout_item277.py": 2,
    "tools/inbox_responder.py": 6,
    "tools/inbox_responder_runner.py": 2,
    "tools/moon_sync_poller.py": 2,
    "tools/repin_subagent_cli.py": 1,
    "tools/screen_agent.py": 2,
    "tools/sibling_sweep_ci.py": 11,
    "tools/stop_claim_gate.py": 42,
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


def _prod_findings() -> list[tuple[str, int, int]]:
    """(file, 1-based row, 0-based column of the boolean literal) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _site(rel: str, row: int, col: int) -> tuple[ast.Call, ast.Constant]:
    """The call and the boolean constant argument at a finding position."""
    tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
    found = []
    for c in ast.walk(tree):
        if isinstance(c, ast.Call):
            for a in c.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, bool) \
                        and a.lineno == row and a.col_offset == col:
                    found.append((c, a))
    assert len(found) == 1, f"{rel}:{row} expected exactly one boolean positional argument, got {len(found)}"
    return found[0]


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FBT003 census moved: a new boolean positional argument is a real finding (pass it by keyword, "
        f"or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 472
    assert len(_CENSUS) == 58
    assert _CENSUS["agents/daemon_slayer/server.py"] == 203
    assert _CENSUS["agents/daemon_slayer/cc_output.py"] == 71
    tools = {rel: n for rel, n in _CENSUS.items() if rel.startswith("tools/")}
    assert (len(tools), sum(tools.values())) == (12, 75)


def test_every_site_is_a_boolean_positional_argument():
    """Each finding is a bool literal handed positionally to a call; the value and callee splits are exact."""
    values: Counter = Counter()
    shapes: Counter = Counter()
    callees: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        call, arg = _site(rel, row, col)
        values[arg.value] += 1
        shapes[type(call.func).__name__] += 1
        fn = call.func
        callees[fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "?")] += 1
        checked += 1
    assert checked == 472
    assert dict(values) == {False: 295, True: 177}, f"the False / True split moved: {dict(values)}"
    assert dict(shapes) == {"Name": 436, "Attribute": 36}, f"the callee shape split moved: {dict(shapes)}"
    assert callees["_opt_bool"] == 203
    assert callees["add"] == 71


def test_probe_is_live():
    """The isolated run reports a positional bool, not a keyword bool or a non-bool constant."""
    nl = chr(10)
    positional = nl.join(("def f(a, b=None):", "    return a, b", "f(1, True)", "f(1, False)", ""))
    assert sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=positional)) == [
        "FBT003", "FBT003",
    ]
    keyword = nl.join(("def f(a, b=None):", "    return a, b", "f(1, b=True)", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=keyword) == []
    other = nl.join(("def f(a, b=None):", "    return a, b", "f(1, 2)", "f(1, None)", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=other) == []
