"""S144-P-819 - ruff RUF031 (parentheses around a tuple used as a subscript, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select RUF031`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
71 findings in 35 files (re-pinned at the s180 repo landing), and no test named the rule. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the parenthesised tuple that is the subscript
index (``d[(a, b)]``). Every site is a ``Subscript`` whose index is a non-empty tuple of plain expressions (no slice
inside): 67 two-element and 4 three-element tuples; 44 sit in a store position (``d[(a, b)] = v``) and 27 in a load
position. None is a frozen file.

The sites are counted, not rewritten, on purpose: ``d[(a, b)]`` and ``d[a, b]`` parse to the same tuple index, so the
rewrite is behaviour-neutral, but it is churn over 35 files with no behaviour gain, and the explicit parentheses are
often a deliberate "this is one key" reading aid at the 2-tuple dict keys. A NEW finding is either a site to write
without the parentheses or a deliberate key-reading aid (add a row here on purpose).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_a_parenthesised_tuple_subscript`` reads each finding's position against the parsed module and
  pins the context and tuple-length split, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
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

_RULES = "RUF031"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/daemon_slayer/cc_conditional.py': 3,
    'core/aram_item_interaction_context.py': 2,
    'core/augment_recommender.py': 2,
    'core/event_callouts.py': 1,
    'core/live_item_tape_store.py': 1,
    'core/opening_tendency.py': 1,
    'core/pro_match_index.py': 1,
    'core/replay_history.py': 1,
    'core/rune_wpa.py': 2,
    'core/skill_wpa.py': 3,
    'core/smoothed_rates_101qq.py': 1,
    'dashboard/routes_team_context.py': 1,
    'docs/_overlap/tally_overlap.py': 1,
    'ops/audit/ds_perm_swarm/win_anchor.py': 1,
    'ops/audit/item_pen_drift_check.py': 3,
    'ops/loop/inbox_tick.py': 1,
    'scripts/audit_api_surface.py': 1,
    'scripts/build_carry_benchmarks.py': 2,
    'tft/cv/ocr_fields.py': 7,
    'tft/engine/comps.py': 1,
    'tft/rounds/store.py': 1,
    'tft/setdata_infer.py': 1,
    'tools/aram_shadow_report.py': 1,
    'tools/ascii_escape_py.py': 3,
    'tools/champ_select_shadow_report.py': 1,
    'tools/det_coach_shadow_report.py': 1,
    'tools/gated_g245_spawn_stream.py': 1,
    'tools/gated_g314_tower_input.py': 1,
    'tools/hz_shadow_report.py': 2,
    'tools/laning_verdict_information_probe.py': 4,
    'tools/macro_response_shadow_report.py': 1,
    'tools/mine_event_patterns.py': 2,
    'tools/objective_playbook_shadow_report.py': 1,
    'tools/ratchet_rules_union.py': 9,
    'tools/sibling_name_sweep.py': 2,
    'tools/tft_cv_accuracy.py': 5,
}

_FROZEN = {"main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
           "ops/rc_dev_runtime.py", "ops/rc_supervisor.py"}


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--preview", "--target-version", "py39", "--no-fix",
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
    """(file, 1-based row, 1-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"]))
    return sorted(out)


def _site(source: str, row: int, col: int) -> tuple[str, int]:
    """(ctx name, tuple length) of the one tuple subscript index starting at the finding position.

    Also asserts the finding sits on an opening parenthesis and the index holds no slice.
    """
    lines = source.split("\n")
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Tuple)):
            continue
        idx = node.slice
        if idx.lineno != row:
            continue
        if len(lines[row - 1].encode("utf-8")[: idx.col_offset].decode("utf-8")) + 1 == col:
            found.append(node)
    assert len(found) == 1, f"row {row}: expected exactly one tuple subscript at column {col}, got {len(found)}"
    node = found[0]
    assert lines[row - 1][col - 1] == "(", f"row {row}: the finding does not start on an opening parenthesis"
    assert node.slice.elts, f"row {row}: an empty tuple index is not a finding"
    assert not any(isinstance(e, ast.Slice) for e in node.slice.elts), f"row {row}: a slice inside the tuple"
    return type(node.ctx).__name__, len(node.slice.elts)


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production RUF031 census moved: a new finding is a subscript to write without the parentheses (or a "
        "deliberate key-reading aid: add a row here on purpose); a missing one means the row is stale. "
        f"actual={dict(actual)}"
    )


def test_census_files_are_tracked_production_code():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 72
    assert len(_CENSUS) == 36
    assert not [rel for rel in _CENSUS if rel in _FROZEN or rel.startswith("app/")], "a frozen file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_a_parenthesised_tuple_subscript():
    """Each finding is a subscript whose index is a parenthesised non-empty tuple, split by context and length."""
    ctx: Counter = Counter()
    length: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        name, n = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        ctx[name] += 1
        length[n] += 1
        checked += 1
    assert checked == 72
    assert dict(ctx) == {"Store": 45, "Load": 27}
    assert dict(length) == {2: 68, 3: 4}


def test_probe_flags_a_parenthesised_tuple_index_only():
    """Positive control: the rule sees ``d[(a, b)]``, skips ``d[a, b]``, a plain index, a slice and a tuple value."""
    src = (
        "d = {}\n"
        "d[(1, 2)] = 3\n"
        "x = d[(1, 2)]\n"
        "y = d[1, 2]\n"
        "z = d[1]\n"
        "w = d[(1)]\n"
        "v = (1, 2)\n"
        "u = [1, 2][(0):1]\n"
    )
    found = [
        (d["location"]["row"], d["location"]["column"])
        for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    ]
    assert found == [(2, 3), (3, 7)]
    assert [_site(src, row, col) for row, col in found] == [("Store", 2), ("Load", 2)]
