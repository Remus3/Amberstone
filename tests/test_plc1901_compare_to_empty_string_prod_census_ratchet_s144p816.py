"""S144-P-816 - ruff PLC1901 (a comparison with an empty string literal, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select PLC1901`` over every tracked ``.py``
that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
51 findings in 38 files (re-pinned at the s181 merge), and no test named the rule. The rule is preview-only: the stable rule set reports nothing, so
this is the only place the sites are watched. Ruff anchors a finding on the ``""`` literal itself. Every site is a
single-operator comparison whose right-hand side is the empty string literal: 38 ``==`` and 12 ``!=``; the compare sits
inside a boolean operator in 31 cases, an ``if`` test in 13, a ``return`` in 3, and an ``IfExp`` arm, a comprehension
filter and a dict value in one each.

The sites are counted, not rewritten, on purpose: ``x == ""`` and ``not x`` are the same test only when ``x`` is always a
``str``. Where the operand can also be ``None``, ``0``, ``False`` or an empty container (a request parameter, a parsed
config value, a JSON field) the explicit comparison names the one value that is meant, and the rewrite would widen the match
at a site whose type was never measured. Churn across 37 files with that risk and no behaviour change is not worth the
cleaner spelling. A NEW finding is a comparison to document and keep (add a row here on purpose) or one whose operand is
provably a ``str`` (write it as truthiness instead).

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_empty_string_compare`` reads each finding's literal by position and pins its shape (a
  single-operator ``Compare`` whose right-hand side is that literal) and the per-file split between ``==`` and ``!=``,
  so a site cannot change operator under a count that happens to stay level.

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

_RULES = "PLC1901"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    'agents/_supervisor_http.py': 1,
    'agents/daemon_slayer/ability_hps.py': 1,
    'agents/daemon_slayer/server.py': 2,
    'coaches/adaptation_hint_temporal.py': 1,
    'core/anthropic_key.py': 1,
    'core/aram_fight_risk.py': 1,
    'core/benchmarks.py': 1,
    'core/carry_benchmarks.py': 1,
    'core/coaching_timestamps.py': 1,
    'core/config_validator.py': 1,
    'core/hot_reload.py': 1,
    'core/http_host_gate.py': 1,
    'core/lcu_ranked.py': 1,
    'core/lead_projection.py': 1,
    'core/league_settings.py': 1,
    'core/metrics_cache.py': 1,
    'core/operator_notify.py': 1,
    'core/pickban_targets.py': 1,
    'core/riot_api_cache.py': 1,
    'core/rofl_stats_backfill.py': 1,
    'dashboard/routes_ds_statcheck.py': 2,
    'dashboard/routes_last_match.py': 1,
    'dashboard/routes_recordings.py': 5,
    'dashboard/view_router_state.py': 1,
    'lcu/lcu_rune_writer.py': 1,
    'lib/scrapers/_base.py': 1,
    'ops/launcher/updater.py': 1,
    'ops/loop/adjudicator.py': 1,
    'scripts/wakeup_prune.py': 1,
    'tft/cv/profile.py': 1,
    'tft/setdata_infer.py': 1,
    'tft/tft_placement.py': 1,
    'tools/backfill_match_ingest_misattribution.py': 1,
    'tools/build_third_party_notices.py': 2,
    'tools/gated_g316_shadow_game_id.py': 1,
    'tools/gated_g412_capgap_chip.py': 1,
    'tools/gated_lx06_events_check.py': 1,
    'tools/md_guard_selector.py': 5,
    'tools/stop_claim_gate.py': 3,
    'tools/truth_gate.py': 1,
    'vision_server/_inference.py': 1,
}

# repo-relative file -> sites split by operator: "Eq" is ``== ""``, "NotEq" is ``!= ""``.
_OPS = {
    "agents/_supervisor_http.py": {"Eq": 1},
    "agents/daemon_slayer/ability_hps.py": {"Eq": 1},
    "agents/daemon_slayer/server.py": {"Eq": 2},
    "coaches/adaptation_hint_temporal.py": {"Eq": 1},
    "core/anthropic_key.py": {"Eq": 1},
    "core/aram_fight_risk.py": {"NotEq": 1},
    "core/benchmarks.py": {"NotEq": 1},
    "core/carry_benchmarks.py": {"NotEq": 1},
    "core/coaching_timestamps.py": {"Eq": 1},
    "core/config_validator.py": {"Eq": 1},
    "core/hot_reload.py": {"Eq": 1},
    "core/http_host_gate.py": {"Eq": 1},
    "core/lcu_ranked.py": {"Eq": 1},
    "core/lead_projection.py": {"Eq": 1},
    "core/league_settings.py": {"Eq": 1},
    "core/metrics_cache.py": {"Eq": 1},
    "core/operator_notify.py": {"Eq": 1},
    "core/pickban_targets.py": {"Eq": 1},
    "core/riot_api_cache.py": {"NotEq": 1},
    "core/rofl_stats_backfill.py": {"NotEq": 1},
    "dashboard/routes_ds_statcheck.py": {"Eq": 2},
    "dashboard/routes_last_match.py": {"Eq": 1},
    "dashboard/routes_recordings.py": {"Eq": 3, "NotEq": 2},
    "dashboard/view_router_state.py": {"Eq": 1},
    "lcu/lcu_rune_writer.py": {"Eq": 1},
    "lib/scrapers/_base.py": {"Eq": 1},
    "ops/launcher/updater.py": {"Eq": 1},
    "ops/loop/adjudicator.py": {"Eq": 1},
    "scripts/wakeup_prune.py": {"Eq": 1},
    "tft/cv/profile.py": {"Eq": 1},
    "tft/tft_placement.py": {"NotEq": 1},
    "tools/backfill_match_ingest_misattribution.py": {"Eq": 1},
    "tools/build_third_party_notices.py": {"Eq": 1, "NotEq": 1},
    "tools/gated_g316_shadow_game_id.py": {"Eq": 1},
    "tft/setdata_infer.py": {"Eq": 1},
    "tools/gated_g412_capgap_chip.py": {"NotEq": 1},
    "tools/gated_lx06_events_check.py": {"Eq": 1},
    "tools/md_guard_selector.py": {"Eq": 3, "NotEq": 2},
    "tools/stop_claim_gate.py": {"Eq": 2, "NotEq": 1},
    "tools/truth_gate.py": {"Eq": 1},
    "vision_server/_inference.py": {"Eq": 1},
}

# Parent node of the compare, over all sites.
_PARENTS = {"BoolOp": 35, "If": 13, "Return": 3, "IfExp": 1, "comprehension": 1, "Dict": 1}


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
    """(file, 1-based row, 0-based column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1))
    return sorted(out)


def _site(source: str, row: int, col: int) -> tuple[str, str]:
    """(operator name, parent node name) of the single-operator compare whose right-hand ``""`` sits at a finding position."""
    tree = ast.parse(source)
    parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = [
        n for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and n.value == "" and (n.lineno, n.col_offset) == (row, col)
    ]
    assert len(found) == 1, f"row {row}: expected exactly one empty-string literal at the finding, got {len(found)}"
    cmp = parents[found[0]]
    assert isinstance(cmp, ast.Compare), f"row {row}: the literal is not a compare operand"
    assert len(cmp.ops) == 1 and cmp.comparators[0] is found[0], f"row {row}: not a single-operator compare to the literal"
    assert isinstance(cmp.ops[0], (ast.Eq, ast.NotEq)), f"row {row}: operator is not == / !="
    return type(cmp.ops[0]).__name__, type(parents[cmp]).__name__


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production PLC1901 census moved: a new finding is a comparison to document and keep (add a row here on "
        "purpose) or one whose operand is provably a str (write it as truthiness); a missing one means the row is "
        f"stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    # s201 landing merge: re-measured on the merged tree of the seven s144 lanes
    assert sum(_CENSUS.values()) == 54
    assert len(_CENSUS) == 41
    assert set(_OPS) == set(_CENSUS)
    assert all(sum(ops.values()) == _CENSUS[rel] for rel, ops in _OPS.items())
    assert sum(o.get("Eq", 0) for o in _OPS.values()) == 41
    assert sum(o.get("NotEq", 0) for o in _OPS.values()) == 13
    assert sum(_PARENTS.values()) == 54
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_an_empty_string_compare():
    """Each finding is a single-operator compare to ``""``, split per file by operator and overall by parent node."""
    ops: dict[str, Counter] = {}
    parents: Counter = Counter()
    checked = 0
    for rel, row, col in _prod_findings():
        op, parent = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        ops.setdefault(rel, Counter())[op] += 1
        parents[parent] += 1
        checked += 1
    assert checked == 54
    assert {rel: dict(c) for rel, c in ops.items()} == _OPS
    assert dict(parents) == _PARENTS


def test_probe_flags_an_empty_string_compare_but_not_truthiness_or_other_literals():
    """Positive control: the rule sees ``== ""`` and ``!= ""``, skips truthiness and a non-empty literal."""
    src = (
        "def f(a, b, c, d):\n"
        '    if a == "":\n'
        "        return 1\n"
        '    if b != "":\n'
        "        return 2\n"
        "    if not c:\n"
        "        return 3\n"
        '    return d == "x"\n'
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _ in found] == [2, 4]
    assert [_site(src, *pos) for pos in found] == [("Eq", "If"), ("NotEq", "If")]
