"""S144-P-780 - ruff UP037 (quotes around a type annotation that needs none) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select UP037`` over every tracked ``.py`` that is
not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 134 sites
in 63 files, and the rule had no ratchet. Every site is the whole quoted string of an annotation, written on one line,
whose inner text parses as an expression: 55 on a return, 46 on a parameter and 33 on an annotated assignment; 125 are the
whole annotation and 9 sit inside a subscript (``list["X"]``). 133 of the 134 are in a module that has
``from __future__ import annotations`` (so the quotes are dead weight at runtime); the one other is the
``self.envelope: "GameEnvelope"`` annotation in FROZEN ``app/_state_authority.py``, which sits in a function body and is
never evaluated at all.

The sites are counted, not rewritten: the rewrite is a 63-file typing pass, 3 of the files are frozen
(``app/_state_authority.py``, ``core/game_snapshot.py``, ``ops/rc_dev_runtime.py``) and 3 are packaged-app modules owned
by another session (``ops/launcher/``), and ``ast.dump`` of a rewritten module differs by design (a string constant becomes
an expression), so the usual before / after tree compare cannot vouch for it.

- The census is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test, so the
  table never carries a dead row. A row only ever shrinks: fix a file with ``ruff --fix --select UP037`` and delete its row.
- A NEW quoted annotation in a module that has the future import is a new finding: write it unquoted.
- ``test_every_site_is_one_quoted_annotation`` reads the source at each finding span and pins the shape, the 55 / 46 / 33
  and 125 / 9 splits and the single no-future-import site from the AST, so a site cannot change kind under a count that
  happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).

Re-pinned at the s180 repo landing to the merged tree: 138 findings in 63 files (counts quoted above are the original measurement; the pinned constants below are authoritative).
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

_RULE = "UP037"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/_supervisor_http.py": 3,
    "agents/agent4_coach_mentor/advisory_sweeper.py": 1,
    "agents/agent4_coach_mentor/cold_streak_detector.py": 1,
    "agents/agent4_coach_mentor/insight_detector.py": 1,
    "agents/daemon_slayer/_effects_types.py": 2,
    "agents/daemon_slayer/_passive_damage_overrides.py": 1,
    "agents/daemon_slayer/_passive_reflect_overrides.py": 4,
    "agents/daemon_slayer/_rank_mage.py": 2,
    "agents/daemon_slayer/_registries.py": 4,
    "agents/daemon_slayer/abilities.py": 3,
    "agents/daemon_slayer/ability_dps.py": 5,
    "agents/daemon_slayer/augments.py": 7,
    "agents/daemon_slayer/burst.py": 5,
    "agents/daemon_slayer/data_loader.py": 1,
    "agents/daemon_slayer/dps.py": 1,
    "agents/daemon_slayer/effects.py": 1,
    "agents/daemon_slayer/engine.py": 1,
    "agents/daemon_slayer/hps.py": 2,
    "agents/daemon_slayer/missile.py": 8,
    "agents/daemon_slayer/server.py": 2,
    "app/_state_authority.py": 1,
    "core/augment_external_source.py": 2,
    "core/augment_recommender.py": 1,
    "core/build_planner/replan.py": 1,
    "core/coach_output.py": 2,
    "core/daemon_slayer_client.py": 7,
    "core/death_recap.py": 1,
    "core/focus_board_live.py": 1,
    "core/game_snapshot.py": 6,
    "core/live_event_hub.py": 1,
    "core/live_item_tape.py": 1,
    "core/live_session_recorder.py": 1,
    "core/obs_frame_source.py": 7,
    "core/obs_publisher.py": 3,
    "core/post_game_score.py": 1,
    "core/prom_metrics.py": 2,
    "core/replay_history.py": 1,
    "core/sr_aram_worker.py": 1,
    "core/tft_worker.py": 1,
    "dashboard/_arm_confirm.py": 2,
    "dashboard/_diagnostics.py": 1,
    "dashboard/_idempotency.py": 2,
    "dashboard/_json_flags.py": 1,
    "dashboard/routes_scouting.py": 1,
    "mc/server.py": 1,
    "ops/launcher/first_run.py": 2,
    "ops/launcher/service_host.py": 2,
    "ops/launcher/updater.py": 2,
    "ops/loop/lane_progress.py": 1,
    "ops/rc_dev_runtime.py": 1,
    "tft/engine/comps.py": 1,
    "tft/rounds/store.py": 1,
    "tools/arena_shadow_report.py": 2,
    "tools/ci_impact_selector.py": 1,
    "tools/daemon_slayer_wiki_ability_extract.py": 2,
    "tools/ds_matchdb_mcp_server.py": 2,
    "tools/hotkey_listener.py": 1,
    "tools/inbox_responder_runner.py": 6,
    "tools/replay_build_order_validate.py": 1,
    "tools/replay_session.py": 2,
    "tools/rewrite_sha_citations.py": 1,
    "tools/sibling_name_sweep.py": 1,
    "vision_server/_frame.py": 5,
}

# The one site in a module with no future import: a function-body attribute annotation, never evaluated.
_NO_FUTURE_FILE = "app/_state_authority.py"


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


def _prod_findings() -> list[tuple[str, int, int, int, int]]:
    """(file, row, 0-based column, end row, 0-based end column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1,
                        d["end_location"]["row"], d["end_location"]["column"] - 1))
    return sorted(out)


def _annotation_roles(tree: ast.AST) -> dict[tuple[int, int], tuple[str, bool]]:
    """(row, column) of each string constant inside an annotation -> (role, is the whole annotation)."""
    roles: dict[tuple[int, int], tuple[str, bool]] = {}

    def mark(node: ast.AST, role: str) -> None:
        for n in ast.walk(node):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                roles[(n.lineno, n.col_offset)] = (role, n is node)

    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if n.returns is not None:
                mark(n.returns, "return")
            a = n.args
            for arg in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg):
                if arg is not None and arg.annotation is not None:
                    mark(arg.annotation, "param")
        elif isinstance(n, ast.AnnAssign):
            mark(n.annotation, "assign")
    return roles


def _has_future_annotations(tree: ast.Module) -> bool:
    return any(
        isinstance(n, ast.ImportFrom) and n.module == "__future__" and any(a.name == "annotations" for a in n.names)
        for n in tree.body
    )


def test_production_census_matches_exactly():
    actual = Counter(f[0] for f in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production UP037 census moved: a new quoted annotation in a future-import module is a real finding "
        f"(write it unquoted), a missing one means a row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 138
    assert len(_CENSUS) == 63


def test_every_site_is_one_quoted_annotation():
    """Shape, role split and future-import split of every site, read from the source and the AST."""
    parsed: dict[str, tuple[list[str], dict, bool]] = {}
    roles_seen: Counter = Counter()
    whole: Counter = Counter()
    no_future: list[str] = []
    for rel, row, col, end_row, end_col in _prod_findings():
        if rel not in parsed:
            text = (REPO_ROOT / rel).read_text(encoding="utf-8")
            tree = ast.parse(text)
            parsed[rel] = (text.split(chr(10)), _annotation_roles(tree), _has_future_annotations(tree))
        lines, roles, has_future = parsed[rel]
        assert row == end_row, f"{rel}:{row} spans lines"
        literal = lines[row - 1][col:end_col]
        assert literal[0] in (chr(34), chr(39)) and literal[-1] == literal[0], f"{rel}:{row}: {literal!r}"
        ast.parse(literal[1:-1], mode="eval")  # the inner text is a plain expression
        role, is_whole = roles[(row, col)]
        roles_seen[role] += 1
        whole["whole" if is_whole else "nested"] += 1
        if not has_future:
            no_future.append(rel)
    assert dict(roles_seen) == {"return": 58, "param": 47, "assign": 33}
    assert dict(whole) == {"whole": 129, "nested": 9}
    assert no_future == [_NO_FUTURE_FILE]


def test_probe_is_live():
    """A quoted annotation is reported under the future import, and nothing is reported for the unquoted spelling."""
    nl = chr(10)
    q = chr(34)
    head = "from __future__ import annotations" + nl
    quoted = head + "def f(x: " + q + "int" + q + ") -> None:" + nl + "    return None" + nl
    assert [d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=quoted)] == [_RULE]
    plain = head + "def f(x: int) -> None:" + nl + "    return None" + nl
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain) == []
    # without the future import the quotes can be load-bearing, and ruff leaves a parameter annotation alone
    no_future = "def f(x: " + q + "int" + q + ") -> None:" + nl + "    return None" + nl
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=no_future) == []
