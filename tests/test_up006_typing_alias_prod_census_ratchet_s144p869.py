"""S144-P-869 - ruff UP006 (a typing alias such as ``Dict`` where the builtin generic works) is an exact production census.

``ruff.toml`` ignores UP006 ("Dict/List -> dict/list - py39 supports both, cosmetic only") and no test named the rule, so
a new ``typing.Dict`` / ``List`` / ``Tuple`` annotation in production code is invisible. Measured 2026-11-13 with ``ruff
--isolated --target-version py39 --line-length 120 --select UP006`` over every tracked ``.py`` that is not test code (a
``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 1008 findings in 63 files (re-pinned at the s180 repo landing; S144-P-1196 -1; S144-P-1232 -3),
every finding on one physical line (none spans rows) and anchored on the alias name itself. By alias: Dict 485, List 296,
Tuple 219, FrozenSet 5, Deque 2, Set 1. By directory: tools 300, core 287, ops 283, agents 139 (all under
agents/daemon_slayer). Three rows are frozen files (core/game_snapshot.py 36, ops/rc_dev_runtime.py 27,
ops/rc_supervisor.py 15) and four are packaging-owned ops/launcher modules (169 sites): counted, never edited, pinned by
name so a frozen or launcher file gaining or losing a row is a visible edit.

The sites are counted, not rewritten, on purpose: py39 accepts both spellings, the rule is cosmetic, and rewriting 1008
annotations across 63 files would touch frozen and packaging files for no behaviour gain. A NEW finding is a new typing
alias: write the builtin generic (``dict[str, int]``, valid on py39 in an annotation), or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_alias_name`` re-reads each finding's source and pins that the flagged span is the alias name
  the message names, plus the per-alias split, so a site cannot change shape under a count that stays level.
- ``test_rule_is_ignored_in_ruff_toml`` pins that the rule stays unselected, so this is the only place it is watched.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import tomllib
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "UP006"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/daemon_slayer/cc_conditional.py": 34,
    "agents/daemon_slayer/cc_pairing.py": 11,
    "agents/daemon_slayer/cc_pressure.py": 3,
    "agents/daemon_slayer/combo.py": 12,
    "agents/daemon_slayer/dps_sweep.py": 3,
    "agents/daemon_slayer/enemy_runes.py": 1,
    "agents/daemon_slayer/fight_report.py": 19,
    "agents/daemon_slayer/mana_sim.py": 15,
    "agents/daemon_slayer/rune_procs.py": 1,
    "agents/daemon_slayer/scenario_matrix.py": 25,
    "agents/daemon_slayer/spike_markers.py": 14,
    "agents/daemon_slayer/summoners.py": 1,
    "core/aram_balance_context.py": 32,
    "core/aram_item_interaction_context.py": 12,
    "core/aram_tenacity_context.py": 20,
    "core/base_worker.py": 3,
    "core/config_validator.py": 18,
    "core/cost_tracker.py": 3,
    "core/edge_watcher.py": 7,
    "core/enemy_cc_threat_context.py": 2,
    "core/feature_policy.py": 7,
    "core/game_snapshot.py": 36,
    "core/laning_scenario_precompute.py": 27,
    "core/lead_projection.py": 11,
    "core/live_benchmark_band.py": 7,
    "core/live_event_deriver.py": 13,
    "core/live_event_hub.py": 5,
    "core/live_session_recorder.py": 10,
    "core/metrics_cache.py": 17,
    "core/precomputed_build_coach.py": 1,
    "core/precomputed_laning_coach.py": 7,
    "core/prom_metrics.py": 11,
    "core/riot_retry.py": 1,
    "core/self_cast_log.py": 29,
    "core/sr_aram_worker.py": 2,
    "core/tft_stage_gate.py": 2,
    "core/tft_worker.py": 2,
    "core/vision_routing.py": 2,
    "ops/launcher/first_run.py": 15,
    "ops/launcher/service_host.py": 37,
    "ops/launcher/update_cycle.py": 44,
    "ops/launcher/updater.py": 73,
    "ops/rc_dev_runtime.py": 27,
    "ops/rc_incident_log.py": 10,
    "ops/rc_self_monitor.py": 14,
    "ops/rc_state_validator.py": 10,
    "ops/rc_supervisor.py": 15,
    "ops/rc_transactional_deploy.py": 38,
    "tools/build_third_party_notices.py": 86,
    "tools/ci_impact_selector.py": 14,
    "tools/console_flash_attribute.py": 21,
    "tools/console_flash_control.py": 1,
    "tools/gated_lx04_cast_check.py": 15,
    "tools/gated_lx06_events_check.py": 23,
    "tools/inbox_responder_exec.py": 3,
    "tools/inbox_responder_prompt.py": 2,
    "tools/laning_verdict_information_probe.py": 32,
    "tools/replay_build_order_validate.py": 32,
    "tools/replay_laning_verdict_validate.py": 17,
    "tools/replay_matchup_validate.py": 19,
    "tools/replay_pickban_validate.py": 20,
    "tools/replay_session.py": 8,
    "tools/sibling_sweep_ci.py": 6,
}

# Frozen files that carry a row: counted, never edited.
_FROZEN_ROWS = {"core/game_snapshot.py", "ops/rc_dev_runtime.py", "ops/rc_supervisor.py"}

_DIR_TOTALS = {"tools": 299, "core": 287, "ops": 283, "agents": 139}

_ALIAS_SPLIT = {"Dict": 485, "List": 296, "Tuple": 219, "FrozenSet": 5, "Deque": 2, "Set": 1}

_MESSAGE = re.compile(r"^Use `[\w.]+` instead of `(\w+)` for type annotation$")


def _ruff(args: list[str], stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39",
           "--line-length", "120", "--no-fix", "--no-cache", "--output-format", "json",
           "--select", _RULES, *args]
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


def _prod_findings() -> list[tuple[str, dict]]:
    """(file, ruff finding) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d))
    return sorted(out, key=lambda t: (t[0], t[1]["location"]["row"], t[1]["location"]["column"]))


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production UP006 census moved: a new finding is a new typing alias (write the builtin generic, or add a "
        f"row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 1008
    assert len(_CENSUS) == 63
    dirs = Counter(rel.split("/")[0] for rel in _CENSUS)
    assert set(dirs) == set(_DIR_TOTALS)
    totals: Counter = Counter()
    for rel, n in _CENSUS.items():
        totals[rel.split("/")[0]] += n
    assert dict(totals) == _DIR_TOTALS
    assert all(rel.startswith("agents/daemon_slayer/") for rel in _CENSUS if rel.startswith("agents/"))
    assert {rel for rel in _CENSUS if rel in _FROZEN_ROWS} == _FROZEN_ROWS
    assert sum(n for rel, n in _CENSUS.items() if rel in _FROZEN_ROWS) == 78
    assert sum(n for rel, n in _CENSUS.items() if rel.startswith("ops/launcher/")) == 169
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py",
                "app/__init__.py", "app/_loop.py", "app/_health_monitor.py", "app/_remediation.py",
                "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
                "ops/loop/slots.py", "ops/loop/winmutex.py")
    assert not [rel for rel in _CENSUS if rel in reserved], "an unpinned frozen or byte-pinned file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "a vendored kit row"


def test_every_site_is_an_alias_name():
    """Each finding spans exactly the alias its message names; the per-alias split is pinned."""
    split: Counter = Counter()
    cache: dict[str, list[str]] = {}
    for rel, d in _prod_findings():
        m = _MESSAGE.match(d["message"])
        assert m, f"{rel}: unexpected UP006 message {d['message']!r}"
        alias = m.group(1)
        lines = cache.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        row = d["location"]["row"]
        start, end = d["location"]["column"] - 1, d["end_location"]["column"] - 1
        span = lines[row - 1][start:end]
        assert span == alias or span.endswith("." + alias), f"{rel}:{row} flags {span!r}, message names {alias!r}"
        split[alias] += 1
    assert dict(split) == _ALIAS_SPLIT


def test_rule_is_ignored_in_ruff_toml():
    """UP006 stays in the ignore list and the UP family stays selected, so this census is the only watch on it."""
    lint = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))["lint"]
    assert "UP006" in lint["ignore"]
    assert "UP" in lint["select"], "the UP family is the one that would carry UP006 if the ignore were lifted"


def test_probe_flags_typing_aliases_but_not_builtin_generics():
    """Positive control: an alias annotation is flagged, a builtin generic and a plain name are not."""
    src = "\n".join([
        "from typing import Dict, List",
        "a: Dict[str, int] = {}",
        "b: dict[str, int] = {}",
        "def f(x: List[int]) -> list[int]:",
        "    return x",
        "Dict = 1",
    ]) + "\n"
    found = _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)
    assert [(d["location"]["row"], _MESSAGE.match(d["message"]).group(1)) for d in found] == [(2, "Dict"), (4, "List")]
