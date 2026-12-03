"""S144-P-801 - ruff ANN002 and ANN003 (an unannotated ``*args`` / ``**kwargs``) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select ANN002,ANN003`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
130 sites (53 ANN002, 77 ANN003) in 64 files (re-pinned at the s180 repo landing), and neither rule had a ratchet (the special / static / class method
siblings ANN204 and ANN205 / ANN206 are pinned in S144-P-774 and S144-P-760). Ruff anchors a finding on the ``*`` /
``**`` token of the parameter. Every site is the ``*args`` or ``**kwargs`` parameter of a plain sync ``def`` with no
annotation: 112 defs, 94 with one such parameter and 18 with both; 62 sit at module level, 34 directly in a class body,
24 nested in another function and 10 inside a ``try`` / ``except`` fallback. The names are ``args`` (38 of the 53
ANN002) and ``kw`` / ``_kw`` / ``kwargs`` (59 of the 77 ANN003); 34 of the 130 are underscore-private. The idiom is a
pass-through shim, a logger or patch stand-in or a fallback stub where the honest type is ``Any`` (which ANN401 flags
in its turn), and several sites sit in frozen modules (``core/log_setup.py``, ``main.py``). The sites are counted, not
annotated.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW unannotated ``*args`` / ``**kwargs`` is a new finding:
  annotate it, or add a row here on purpose.
- ``test_every_site_is_an_unannotated_star_parameter`` reads each finding's function node, matches the parameter by its
  position (the star token, then the name) and pins the shape and the splits, so a site cannot change kind under a
  count that happens to stay level.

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

_RULES = "ANN002,ANN003"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ("ANN002", "coaches/adaptation_hint_digest.py"): 1,
    ("ANN002", "core/aftergame_summary.py"): 3,
    ("ANN002", "core/aram_deterministic_coach.py"): 1,
    ("ANN002", "core/aram_fight_risk.py"): 1,
    ("ANN002", "core/arena_deterministic_coach.py"): 1,
    ("ANN002", "core/game_window.py"): 2,
    ("ANN002", "core/hud_settings.py"): 1,
    ("ANN002", "core/log_setup.py"): 1,
    ("ANN002", "core/minimap_identity.py"): 1,
    ("ANN002", "core/operator_identity.py"): 1,
    ("ANN002", "core/recycle_bin.py"): 1,
    ("ANN002", "core/replay_camera.py"): 1,
    ("ANN002", "core/safe_coach_output.py"): 1,
    ("ANN002", "dashboard/_handler.py"): 1,
    ("ANN002", "dashboard/routes_tft.py"): 3,
    ("ANN002", "dashboard/server.py"): 1,
    ("ANN002", "lcu/lcu_postgame_collector.py"): 1,
    ("ANN002", "main.py"): 1,
    ("ANN002", "mc/handler.py"): 1,
    ("ANN002", "ops/loop/drain_waves_2_3.py"): 1,
    ("ANN002", "ops/loop/executor.py"): 1,
    ("ANN002", "ops/loop/lane_sync.py"): 1,
    ("ANN002", "ops/loop/loop_controller.py"): 1,
    ("ANN002", "tft/assets/icon_cache.py"): 1,
    ("ANN002", "tft/cv/ocr_fields.py"): 1,
    ("ANN002", "tft/engine/milestones.py"): 1,
    ("ANN002", "tft/tft_placement.py"): 1,
    ("ANN002", "tools/bot_merge_check.py"): 1,
    ("ANN002", "tools/gated_frame_readback.py"): 1,
    ("ANN002", "tools/gated_g238_top_pick_flip.py"): 1,
    ("ANN002", "tools/landing_sampler.py"): 3,
    ("ANN002", "tools/live_write_tracer.py"): 2,
    ("ANN002", "tools/moon_sync_poller.py"): 1,
    ("ANN002", "tools/replay_session.py"): 1,
    ("ANN002", "tools/stop_claim_gate.py"): 4,
    ("ANN002", "tools/truth_gate.py"): 1,
    ("ANN002", "vision_server/_pool.py"): 6,
    ("ANN003", "agents/daemon_slayer/ehp.py"): 1,
    ("ANN003", "agents/daemon_slayer/enemy_runes.py"): 4,
    ("ANN003", "agents/daemon_slayer/rune_procs.py"): 17,
    ("ANN003", "agents/daemon_slayer/summoners.py"): 6,
    ("ANN003", "coaches/adaptation_hint_digest.py"): 1,
    ("ANN003", "core/aftergame_summary.py"): 3,
    ("ANN003", "core/branch_review.py"): 1,
    ("ANN003", "core/hot_reload.py"): 1,
    ("ANN003", "core/log_setup.py"): 1,
    ("ANN003", "core/prom_metrics.py"): 4,
    ("ANN003", "core/replay_camera.py"): 1,
    ("ANN003", "core/safe_coach_output.py"): 1,
    ("ANN003", "core/session_hygiene.py"): 1,
    ("ANN003", "core/vision_fusion.py"): 1,
    ("ANN003", "dashboard/_get_caps.py"): 1,
    ("ANN003", "dashboard/routes_archetype.py"): 1,
    ("ANN003", "dashboard/routes_build_plan.py"): 1,
    ("ANN003", "dashboard/routes_loop_control.py"): 1,
    ("ANN003", "dashboard/routes_spike_markers.py"): 1,
    ("ANN003", "dashboard/routes_tft.py"): 2,
    ("ANN003", "dashboard/server.py"): 1,
    ("ANN003", "main.py"): 1,
    ("ANN003", "ops/loop/executor.py"): 2,
    ("ANN003", "ops/loop/fleet_route.py"): 1,
    ("ANN003", "ops/loop/inbox_tick.py"): 1,
    ("ANN003", "ops/loop/lane_progress.py"): 1,
    ("ANN003", "tft/cv/ocr_fields.py"): 1,
    ("ANN003", "tft/engine/milestones.py"): 1,
    ("ANN003", "tft/rounds/store.py"): 1,
    ("ANN003", "tft/tft_scouting.py"): 2,
    ("ANN003", "tools/backfill_match_ingest_misattribution.py"): 1,
    ("ANN003", "tools/ds_matchdb_mcp_server.py"): 1,
    ("ANN003", "tools/gated_bench_swap_probe.py"): 1,
    ("ANN003", "tools/gated_frame_readback.py"): 1,
    ("ANN003", "tools/gated_g238_top_pick_flip.py"): 1,
    ("ANN003", "tools/gated_g412_capgap_chip.py"): 1,
    ("ANN003", "tools/gated_g413_pulse_ration.py"): 1,
    ("ANN003", "tools/gated_g416_counter_chips.py"): 1,
    ("ANN003", "tools/gated_g417_onhit_render.py"): 1,
    ("ANN003", "tools/gated_g418_jhin_lethality.py"): 1,
    ("ANN003", "tools/live_write_tracer.py"): 2,
    ("ANN003", "tools/moon_sync_poller.py"): 1,
    ("ANN003", "tools/stop_claim_gate.py"): 2,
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


def _prod_findings() -> list[tuple[str, str, int, int]]:
    """(rule, file, 1-based row, 0-based column of the star token) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _star_param(rule: str, rel: str, row: int, col: int) -> tuple[ast.AST, ast.arg, ast.AST]:
    """The def, its star parameter and the def's parent node, found by position.

    ``ast.arg`` starts at the name, after the one (``*``) or two (``**``) star characters ruff anchors on.
    """
    src = (REPO_ROOT / rel).read_text(encoding="utf-8")
    tree = ast.parse(src)
    parent = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    stars = 2 if rule == "ANN003" else 1
    assert src.splitlines()[row - 1][col:col + stars] == "*" * stars, f"{rel}:{row} the finding is not on a star token"
    found = []
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = n.args.kwarg if rule == "ANN003" else n.args.vararg
            if a is not None and a.lineno == row and a.col_offset == col + stars:
                found.append((n, a))
    assert len(found) == 1, f"{rel}:{row} expected exactly one star parameter at the finding position, got {len(found)}"
    return found[0][0], found[0][1], parent[found[0][0]]


def test_production_census_matches_exactly():
    actual = Counter((rule, rel) for rule, rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ANN002 / ANN003 census moved: a new unannotated *args / **kwargs is a real finding (annotate "
        f"it, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted({rel for _, rel in _CENSUS if rel not in held})
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 130
    assert sum(n for (rule, _), n in _CENSUS.items() if rule == "ANN002") == 53
    assert sum(n for (rule, _), n in _CENSUS.items() if rule == "ANN003") == 77
    assert len({rel for _, rel in _CENSUS}) == 64


def test_every_site_is_an_unannotated_star_parameter():
    """Each finding is the unannotated ``*args`` / ``**kwargs`` of a plain sync def; the splits are exact."""
    names: Counter = Counter()
    where: Counter = Counter()
    per_def: Counter = Counter()
    private = 0
    checked = 0
    for rule, rel, row, col in _prod_findings():
        fn, arg, up = _star_param(rule, rel, row, col)
        assert type(fn) is ast.FunctionDef, f"{rel}:{row} is {type(fn).__name__}, not a plain def"
        assert arg.annotation is None, f"{rel}:{row} the star parameter already has an annotation"
        names[(rule, arg.arg)] += 1
        where[type(up).__name__] += 1
        per_def[(rel, fn.lineno)] += 1
        private += arg.arg.startswith("_")
        checked += 1
    assert checked == 130
    assert len(per_def) == 112
    assert Counter(per_def.values()) == {1: 94, 2: 18}, "the one-or-both star parameters split moved"
    assert dict(where) == {"Module": 62, "ClassDef": 34, "FunctionDef": 24, "ExceptHandler": 8, "Try": 2}, (
        f"the def placement split moved: {dict(where)}"
    )
    assert private == 34
    assert names[("ANN002", "args")] == 38
    assert names[("ANN003", "kwargs")] + names[("ANN003", "kw")] + names[("ANN003", "_kw")] == 59


def test_probe_is_live():
    """The isolated run reports an unannotated star parameter, not an annotated one or a plain parameter."""
    nl = chr(10)
    bare = nl.join(("def f(*args, **kwargs):", "    return args, kwargs", ""))
    assert sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=bare)) == [
        "ANN002", "ANN003",
    ]
    annotated = nl.join(("def f(*args: int, **kwargs: int):", "    return args, kwargs", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=annotated) == []
    plain = nl.join(("def f(a, b=1):", "    return a, b", ""))
    assert _ruff(["--stdin-filename", "probe_mod.py", "-"], stdin=plain) == []
