"""S144-P-760 - ruff ANN205, ANN206 (a missing return annotation on a static / class method) and ICN001 (``datetime`` imported under a name other than ``dt``) are pinned as exact production censuses.

Measured 2026-11-11 with ``ruff --isolated --target-version py39 --select ANN205,ANN206,ICN001`` over every tracked
``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3
suite: 9 ANN205 sites in 5 files, 2 ANN206 sites in 2 files and 32 ICN001 sites in 32 files (re-pinned at the s180 repo landing). None of the three had a ratchet.

- ANN205 / ANN206: the missing-return-annotation rules for static and class methods; the other annotation rules are not pinned
  here. Each site is a ``@staticmethod`` / ``@classmethod`` helper
  with no return annotation (``test_ann_sites_are_static_or_class_methods`` reads the decorator). Annotating them is a
  typing pass over eleven helpers, not a defect, so they are counted, not annotated. ``app/__init__.py`` (a
  frozen file) is one of the sites and is never edited by a lane.
- ICN001: the module imports ``datetime`` (``import datetime`` or ``import datetime as _dt``) and uses it as
  ``datetime.<name>`` / ``_dt.<name>`` (``datetime`` in 30 files, ``date`` alone in ``lib/wiki_consent.py`` and
  ``tools/lane_usage_median.py``). Renaming to ``dt`` would touch every use in 32 modules for no behaviour, so it
  is counted, not renamed. ``tools/build_portable.py`` is one of the rows and is lane-excluded (packaged app).

A NEW site is a new finding: annotate it, import it conventionally, or add a justified row here. Each census row is
exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the test, so the table never
carries a dead or stale row. The run uses NO config (``--isolated``). Test code is not pinned.
"""
from __future__ import annotations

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

_RULES = "ANN205,ANN206,ICN001"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ("ANN205", "app/__init__.py"): 1,
    ("ICN001", "core/draft_meta_freshness.py"): 1,
    ("ANN205", "game_reader/snapshot_normalizer.py"): 3,
    ("ICN001", "lib/wiki_consent.py"): 1,
    ("ICN001", "mission_control.py"): 1,
    ("ICN001", "ops/audit/p0_inventory.py"): 1,
    ("ICN001", "ops/loop/lane_backoff.py"): 1,
    ("ICN001", "ops/loop/lane_model_log.py"): 1,
    ("ICN001", "ops/loop/lane_run_ledger.py"): 1,
    ("ICN001", "ops/loop/lane_status_landdue.py"): 1,
    ("ICN001", "ops/loop/lanes.py"): 1,
    ("ANN206", "ops/loop/proc_tree.py"): 1,
    ("ICN001", "scripts/fetch_cdragon_tft.py"): 1,
    ("ICN001", "scripts/postmortem_analyze.py"): 1,
    ("ANN206", "tft/assets/icon_cache.py"): 1,
    ("ICN001", "tft/assets/icon_cache.py"): 1,
    ("ANN205", "tft/rounds/store.py"): 1,
    ("ICN001", "tft/sources/tft_log.py"): 1,
    ("ANN205", "tft/tft_coach_engine.py"): 1,
    ("ANN205", "tft/tft_live_analysis.py"): 3,
    ("ICN001", "tools/backfill_match_ingest_misattribution.py"): 1,
    ("ICN001", "tools/bot_merge_check.py"): 1,
    ("ICN001", "tools/build_installer.py"): 1,
    ("ICN001", "tools/build_portable.py"): 1,
    ("ICN001", "tools/build_python_embed.py"): 1,
    ("ICN001", "tools/champion_loadout_validate_meta.py"): 1,
    ("ICN001", "tools/gated_lx06_events_check.py"): 1,
    ("ICN001", "tools/lane_usage_median.py"): 1,
    ("ICN001", "tools/laning_verdict_information_probe.py"): 1,
    ("ICN001", "tools/package_portable.py"): 1,
    ("ICN001", "tools/recover_match_via_match_v5.py"): 1,
    ("ICN001", "tools/repin_subagent_cli.py"): 1,
    ("ICN001", "tools/replay_build_order_validate.py"): 1,
    ("ICN001", "tools/replay_laning_verdict_validate.py"): 1,
    ("ICN001", "tools/replay_matchup_validate.py"): 1,
    ("ICN001", "tools/replay_pickban_validate.py"): 1,
    ("ICN001", "tools/rofl_dedupe.py"): 1,
    ("ICN001", "tools/start_daemon_slayer.py"): 1,
    ("ICN001", "tools/start_ds_matchdb_mcp.py"): 1,
}

def _ruff(args: list[str], select: str, stdin: str | None = None) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    proc = subprocess.run(
        [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
         "--no-cache", "--output-format", "json", "--select", select, *args],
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


def _prod_findings() -> list[tuple[str, str, int]]:
    held = _held()
    out = []
    for d in _ruff(["."], _RULES):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out)


def test_production_census_matches_exactly():
    actual = Counter((code, rel) for code, rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production ANN205 / ANN206 / ICN001 census moved: a new site is a real finding (annotate it, import it conventionally, or add "
        f"a justified row), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for _, rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The three rules' totals, so a row edited by hand cannot quietly trade one rule's count for another's."""
    per_rule = Counter()
    for (code, _), n in _CENSUS.items():
        per_rule[code] += n
    assert dict(per_rule) == {"ANN205": 9, "ANN206": 2, "ICN001": 32}


def test_ann_sites_are_static_or_class_methods():
    """Every ANN205 / ANN206 site sits on a ``def`` directly under a staticmethod / classmethod decorator."""
    sites = [(code, rel, row) for code, rel, row in _prod_findings() if code.startswith("ANN20")]
    assert len(sites) == 11
    decorator = {"ANN205": "@staticmethod", "ANN206": "@classmethod"}
    for code, rel, row in sites:
        lines = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()
        window = [ln.strip() for ln in lines[max(0, row - 4):row]]
        assert decorator[code] in window, f"{rel}:{row} {code} is not under {decorator[code]}"


def test_icn001_sites_import_datetime():
    """Every ICN001 site is an ``import datetime`` (optionally ``as _dt``) line."""
    sites = [(rel, row) for code, rel, row in _prod_findings() if code == "ICN001"]
    assert len(sites) == 32
    for rel, row in sites:
        line = (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines()[row - 1]
        assert line.lstrip().startswith(("import datetime", "from datetime import")), f"{rel}:{row}: {line!r}"


def test_probe_is_live():
    """The isolated run reports each shape the ratchet is about, so an empty tree result is a real scan."""
    ann = chr(10).join((
        "class A:",
        "    @staticmethod",
        "    def f(x):",
        "        return x",
        "    @classmethod",
        "    def g(cls):",
        "        return cls",
        "",
    ))
    got = sorted(d["code"] for d in _ruff(["--stdin-filename", "probe_mod.py", "-"], "ANN205,ANN206", stdin=ann))
    assert got == ["ANN205", "ANN206"]
    icn = _ruff(["--stdin-filename", "probe_mod.py", "-"], "ICN001", stdin="import datetime" + chr(10))
    assert [d["code"] for d in icn] == ["ICN001"]
