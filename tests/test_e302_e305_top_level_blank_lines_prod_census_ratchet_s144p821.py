"""S144-P-821 - ruff E302 / E305 (blank lines around top-level definitions, preview rules) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39`` over every tracked ``.py`` that is not test
code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: E302 (a top-level
def / class with fewer than two blank lines before it) 126 findings in 29 files and E305 (a top-level statement with
fewer than two blank lines after a def / class) 82 in 55 files, 208 in total, and neither id was named by any test. Both
are preview-only: the stable rule set reports nothing over the same files, so this is the only place the sites are
watched.

The sites are counted, not rewritten. Some rows sit in frozen files (``main.py``, ``lcu/lcu_client.py``,
``core/moon_proxy.py``): a drive-by whitespace edit there needs operator approval and buys nothing, so the census names
them in ``_FROZEN_ROWS`` on purpose and a frozen file gaining a row is a visible edit to that set. A tree-wide blank
line reflow would also touch about 70 files for no behaviour change.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- The per-site test reads each finding by AST and checks the rule's own shape. E302: the row is the first line (first
  decorator when decorated) of a module-level def / class, and fewer than two blank lines sit above its leading comment
  block. E305: the row is a module-level statement that is not a def / class, the statement before it in the module
  body is a def / class, and fewer than two blank lines sit above its leading comment block. A stray shape (a finding
  the rule no longer means) fails it. The kind split (116 def and 10 class for E302; 66 sites with one blank line and
  16 with none for E305) is pinned too.

A NEW finding is either a whitespace slip to fix or another deliberate layout (add a row here on purpose). Test code is
not pinned. The run uses NO config (``--isolated``).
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

_RULES = "E302,E305"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)

# rule -> repo-relative file -> exact production finding count.
_CENSUS = {
    "E302": {
        "agents/daemon_slayer/_per_spell_cc.py": 1,
        "coach_integration/_coach.py": 1,
        "core/build_planner/scoring.py": 1,
        "core/decision_detector.py": 1,
        "dashboard/routes_loop_monitor.py": 1,
        "lcu/lcu_client.py": 1,
        "lcu/lcu_postgame_collector.py": 8,
        "main.py": 3,
        "modules/cache_engine.py": 4,
        "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 7,
        "ops/audit/lolmath_ds_sweep/gen_md.py": 8,
        "ops/loop/claude_stub.py": 2,
        "ops/loop/done_sentinel.py": 2,
        "ops/loop/executor.py": 1,
        "ops/loop/lanes.py": 1,
        "ops/loop/loop_controller.py": 34,
        "performance_tracker.py": 16,
        "role_profiles.py": 2,
        "scripts/cache_ddragon_assets.py": 2,
        "scripts/rewind_scraper.py": 1,
        "tft/tft_live_analysis.py": 7,
        "tft/tft_state_reader.py": 2,
        "tools/bootstrap_env_check.py": 1,
        "tools/dev_cli.py": 2,
        "tools/hotkey_listener.py": 1,
        "tools/lcu_agent.py": 1,
        "tools/run_phase2_perf.py": 13,
        "tools/run_phase2_smoke.py": 1,
        "tools/screen_agent.py": 1,
    },
    "E305": {
        "agents/daemon_slayer/antitank.py": 1,
        "agents/daemon_slayer/burst.py": 1,
        "coaches/aram_coach.py": 1,
        "core/decision_detector.py": 1,
        "core/ds_calibration.py": 1,
        "core/enemy_aware_stats.py": 1,
        "core/feature_policy.py": 1,
        "core/hz_choice_shadow.py": 1,
        "core/item_wpa.py": 1,
        "core/match_db.py": 1,
        "core/moon_proxy.py": 1,
        "core/opening_tendency.py": 1,
        "core/operator_notify.py": 1,
        "core/prompt_sanitize.py": 2,
        "core/replay_roster.py": 1,
        "core/rune_wpa.py": 1,
        "core/summoner_spell_wpa.py": 1,
        "dashboard/_champ_select_deterministic.py": 1,
        "dashboard/_deterministic_coaching.py": 2,
        "dashboard/_handler.py": 1,
        "dashboard/routes_dictionary.py": 1,
        "dashboard/routes_duo_synergy.py": 1,
        "dashboard/routes_pickban.py": 2,
        "dashboard/routes_vision_calibrator.py": 1,
        "dashboard/view_router_state.py": 1,
        "lcu/lcu_postgame_collector.py": 2,
        "main.py": 2,
        "modules/cache_engine.py": 1,
        "ops/audit/lolmath_ds_sweep/g2_remeasure_probe.py": 4,
        "ops/audit/lolmath_ds_sweep/g7_comp_harness.py": 1,
        "ops/audit/lolmath_ds_sweep/gen_md.py": 4,
        "ops/loop/adjudicator.py": 1,
        "ops/loop/claude_stub.py": 1,
        "ops/loop/done_sentinel.py": 1,
        "ops/loop/interrupt.py": 1,
        "ops/loop/loop_controller.py": 8,
        "performance_tracker.py": 4,
        "scripts/cache_ddragon_assets.py": 1,
        "tft/sources/eog_file.py": 1,
        "tft/tft_live_analysis.py": 2,
        "tft/tft_state_reader.py": 1,
        "tools/champion_loadout_autogen.py": 1,
        "tools/ci_watchdog.py": 1,
        "tools/compare_101qq_vs_ddragon.py": 1,
        "tools/ddragon_mirror_refresh.py": 1,
        "tools/ds_feed_watch.py": 1,
        "tools/gated_live_probe.py": 1,
        "tools/lcu_agent.py": 3,
        "tools/moon_sync_poller.py": 1,
        "tools/probe_101qq_hero_rank_double.py": 1,
        "tools/rc_facts.py": 2,
        "tools/run_phase2_perf.py": 1,
        "tools/run_phase2_smoke.py": 1,
        "tools/screen_agent.py": 1,
        "tools/stop_claim_gate.py": 3,
    },
}

# Census rows that sit in a frozen file (CLAUDE.md frozen list): counted, never edited from a lane.
_FROZEN_ROWS = {
    ("E302", "lcu/lcu_client.py"),
    ("E302", "main.py"),
    ("E305", "core/moon_proxy.py"),
    ("E305", "main.py"),
}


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
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, str, int]]:
    """(rule, file, 1-based row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual: dict[str, dict[str, int]] = {}
    for rule, rel, _ in _prod_findings():
        actual.setdefault(rule, {}).setdefault(rel, 0)
        actual[rule][rel] += 1
    assert actual == _CENSUS, (
        "production E302 / E305 census moved: a new finding is a whitespace slip to fix or another deliberate "
        f"layout (add a row here on purpose), a missing one means the row is stale. actual={actual}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted({rel for rows in _CENSUS.values() for rel in rows if rel not in held})
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sorted(_CENSUS) == ["E302", "E305"]
    assert [sum(rows.values()) for _, rows in sorted(_CENSUS.items())] == [126, 82]
    assert [len(rows) for _, rows in sorted(_CENSUS.items())] == [29, 55]


def test_frozen_rows_are_exactly_the_named_ones():
    """A frozen file gaining (or losing) a census row is a visible edit here, not a silent one."""
    frozen = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
              "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    rows = {(rule, rel) for rule, files in _CENSUS.items() for rel in files
            if rel in frozen or rel.startswith("app/")}
    assert rows == _FROZEN_ROWS


def _blank_run_above_comment_block(lines: list[str], row: int) -> int:
    """Blank lines above the column-zero comment block that directly precedes the 1-based ``row``."""
    i = row - 2
    while i >= 0 and lines[i].startswith("#"):
        i -= 1
    n = 0
    while i >= 0 and not lines[i].strip():
        n += 1
        i -= 1
    return n


def _first_row(node: ast.stmt) -> int:
    decorators = getattr(node, "decorator_list", [])
    return min([node.lineno] + [d.lineno for d in decorators])


def _classify(text: str, rule: str, row: int, lines: list[str]) -> tuple[str, str]:
    """(kind, problem) for one finding; ``problem`` is empty when the site has its rule's own shape."""
    body = ast.parse(text).body
    if rule == "E302":
        hits = [s for s in body if isinstance(s, _DEFS) and _first_row(s) == row]
        if not hits:
            return "", "not the first line of a module-level def / class"
        kind = "class" if isinstance(hits[0], ast.ClassDef) else "def"
        if _blank_run_above_comment_block(lines, row) >= 2:
            return kind, "two blank lines already sit above"
        return kind, ""
    idx = [i for i, s in enumerate(body) if s.lineno == row]
    if not idx or idx[0] == 0:
        return "", "not a module-level statement with a statement before it"
    stmt, prev = body[idx[0]], body[idx[0] - 1]
    kind = str(_blank_run_above_comment_block(lines, row))
    if isinstance(stmt, _DEFS):
        return kind, "the statement is itself a def / class"
    if not isinstance(prev, _DEFS):
        return kind, "the statement before it is not a def / class"
    if _blank_run_above_comment_block(lines, row) >= 2:
        return kind, "two blank lines already sit above"
    return kind, ""


def test_every_site_has_its_rules_own_shape():
    by_file: dict[str, list[tuple[str, int]]] = {}
    for rule, rel, row in _prod_findings():
        by_file.setdefault(rel, []).append((rule, row))
    assert by_file, "no findings at all: the census would pass an empty enumeration"
    bad = []
    kinds: Counter = Counter()
    for rel, sites in sorted(by_file.items()):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        for rule, row in sites:
            kind, problem = _classify(text, rule, row, lines)
            if problem:
                bad.append((rule, rel, row, problem))
            else:
                kinds[(rule, kind)] += 1
    assert not bad, f"sites that do not have their rule's shape: {bad}"
    assert kinds == Counter({("E302", "def"): 116, ("E302", "class"): 10, ("E305", "1"): 66, ("E305", "0"): 16})


def test_rules_are_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    files = sorted({rel for rows in _CENSUS.values() for rel in rows})
    assert _ruff(files, preview=False) == []


def test_probe_flags_each_shape_but_not_the_near_misses():
    """Positive control: both rules see their shapes, and skip the clean ones."""
    src = (
        "import os\n"
        "\n"
        "def a():\n"  # E302: one blank line (row 3)
        "    return os\n"
        "\n"
        "\n"
        "def b():\n"  # clean: two blank lines
        "    return 1\n"
        "X = 1\n"  # E305: no blank line after a def (row 9)
        "\n"
        "\n"
        "def c():\n"  # clean
        "    return 2\n"
        "\n"
        "# a comment block\n"
        "Y = 2\n"  # E305: one blank line above the comment block (row 16)
        "\n"
        "\n"
        "class K:\n"  # clean
        "    def m(self):\n"
        "        return 1\n"
        "\n"
        "    def n(self):\n"  # nested: neither rule applies
        "        return 2\n"
        "Z = 3\n"  # E305: after a class (row 25)
    )
    found = sorted((d["code"], d["location"]["row"]) for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [("E302", 3), ("E305", 9), ("E305", 16), ("E305", 25)]
    assert Counter(code for code, _ in found) == Counter({"E302": 1, "E305": 3})
