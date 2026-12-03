"""S144-P-850 - ruff DTZ005 and DTZ007 (naive datetime) are pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --target-version py39 --select DTZ005,DTZ007`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite:
43 findings in 31 (rule, file) rows over 26 files (re-pinned at the s180 repo landing). ``ruff.toml`` selects only E, F, I, UP, B and BLE, so the
flake8-datetimez family never runs and no test named either rule. Both are stable rules (no preview flag is needed).

What the sites are, so a reader does not have to re-derive them:

- DTZ005 (35 sites) is a call to ``datetime.now()`` with no argument, always on one line. The value is the host's LOCAL
  wall clock on purpose: log-file stamps, backup and report file names, ``YYYY-MM-DD`` day keys that match the local
  ``logs/YYYY-MM-DD.log`` names, and ``generated_at`` fields. Spelling: 30 ``datetime.now()``, 4
  ``datetime.datetime.now()`` and 1 ``_dt.datetime.now()``.
- DTZ007 (8 sites) is a ``datetime.strptime`` of a format with no ``%z``, i.e. a naive parse of a local stamp that RC
  itself wrote in local time; the ``.timestamp()`` that follows reads it back as local time, the same clock. Spelling:
  7 ``datetime.strptime`` and 1 ``_dt.datetime.strptime``.
- No site sits in a frozen file or in the packaging-owned ``ops/launcher`` tree.

The sites are counted, not rewritten, on purpose: a stored stamp and its reader agree on local time today, and moving
either half to UTC changes every persisted ``YYYY-MM-DD HH:MM`` row and every day key already on disk, with no
behaviour gain on a single-host install. A NEW finding is a new naive clock read: use an aware time, or add a row here
on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_the_pinned_call_shape`` re-reads the span of every finding and checks the callee spelling and, for
  DTZ005, that the call takes no argument, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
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

_RULES = "DTZ005,DTZ007"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ("DTZ005", "coach_integration/_coach.py"): 1,
    ("DTZ005", "core/match_db.py"): 1,
    ("DTZ005", "dashboard/builders.py"): 2,
    ("DTZ005", "dashboard/builders_home.py"): 5,
    ("DTZ005", "dashboard/routes_last_match.py"): 1,
    ("DTZ005", "mission_control.py"): 1,
    ("DTZ005", "ops/audit/p0_inventory.py"): 1,
    ("DTZ005", "ops/loop/inbox_tick.py"): 2,
    ("DTZ005", "ops/migrate/e_move_helpers.py"): 1,
    ("DTZ005", "ops/rc_transactional_deploy.py"): 1,
    ("DTZ005", "performance_tracker.py"): 2,
    ("DTZ005", "scripts/champion_drift_alerts.py"): 1,
    ("DTZ005", "scripts/db_size_monitor.py"): 1,
    ("DTZ005", "scripts/repair_tft_match_rows.py"): 3,
    ("DTZ005", "tft/placement_aggregator.py"): 1,
    ("DTZ005", "tools/gated_g312_aram_debounce_lag.py"): 1,
    ("DTZ005", "tools/gated_g506_debounce_lag.py"): 1,
    ("DTZ005", "tools/inbox_responder_runner.py"): 3,
    ("DTZ005", "tools/regen_ranged_marksman_builds_item213.py"): 1,
    ("DTZ005", "tools/repo_insights.py"): 2,
    ("DTZ005", "tools/rofl_dedupe.py"): 1,
    ("DTZ005", "tools/start_daemon_slayer.py"): 1,
    ("DTZ005", "tools/start_ds_matchdb_mcp.py"): 1,
    ("DTZ007", "dashboard/builders.py"): 1,
    ("DTZ007", "dashboard/routes_last_match.py"): 1,
    ("DTZ007", "performance_tracker.py"): 1,
    ("DTZ007", "scripts/repair_tft_match_rows.py"): 1,
    ("DTZ007", "tools/backfill_home_items_from_rewind.py"): 1,
    ("DTZ007", "tools/gated_g236_loadout_push.py"): 1,
    ("DTZ007", "tools/gated_g506_debounce_lag.py"): 1,
    ("DTZ007", "tools/recover_match_via_match_v5.py"): 1,
}

# Per-rule totals.
_RULE_TOTALS = {"DTZ005": 35, "DTZ007": 8}

# (rule, callee spelling) -> exact production site count; the callee is the span text up to the opening parenthesis.
_CALLEES = {
    ("DTZ005", "datetime.now"): 30,
    ("DTZ005", "datetime.datetime.now"): 4,
    ("DTZ005", "_dt.datetime.now"): 1,
    ("DTZ007", "datetime.strptime"): 7,
    ("DTZ007", "_dt.datetime.strptime"): 1,
}

# The files whose sites use the dotted or aliased spelling (every other row uses the bare ``datetime.`` form).
_NON_BARE_FILES = {
    "mission_control.py", "ops/audit/p0_inventory.py", "tools/rofl_dedupe.py", "tools/start_daemon_slayer.py",
    "tools/start_ds_matchdb_mcp.py", "tools/recover_match_via_match_v5.py",
}

_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}


def _ruff(args: list[str], stdin: str | None = None, rules: str = _RULES) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", rules, *args]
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


def _prod_diagnostics() -> list[tuple[str, str, dict]]:
    """(rule, file, raw ruff diagnostic) of every production finding, sorted by rule, file and position."""
    held = _held()
    out = []
    for d in _ruff(["."], rules=_RULES):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d))
    return sorted(out, key=lambda t: (t[0], t[1], t[2]["location"]["row"], t[2]["location"]["column"]))


def test_production_census_matches_exactly():
    actual = Counter((code, rel) for code, rel, _ in _prod_diagnostics())
    assert dict(actual) == _CENSUS, (
        "production census of naive datetime reads moved: a new finding is a new naive clock read (use an aware time, "
        f"or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for _, rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one rule's count for another's."""
    assert sum(_CENSUS.values()) == 43
    assert len(_CENSUS) == 31
    assert sum(_RULE_TOTALS.values()) == 43
    assert set(_RULE_TOTALS) == set(_RULES.split(","))
    by_rule: Counter = Counter()
    for (code, _), n in _CENSUS.items():
        by_rule[code] += n
    assert dict(by_rule) == _RULE_TOTALS
    assert sum(_CALLEES.values()) == 43
    assert not [rel for _, rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert len({rel for _, rel in _CENSUS}) == 26


def test_no_row_sits_in_a_frozen_or_launcher_file():
    """Nothing here is a frozen or packaging-owned file, so a lane may fix any row; a row that lands there fails."""
    assert not sorted(rel for _, rel in _CENSUS if rel in _FROZEN)
    assert not sorted(rel for _, rel in _CENSUS if rel.startswith("ops/launcher/"))


def test_every_site_is_the_pinned_call_shape():
    """Each finding is a one-line call with the pinned callee; DTZ005 takes no argument at all."""
    sources: dict[str, list[str]] = {}
    callees: Counter = Counter()
    non_bare: set[str] = set()
    for code, rel, d in _prod_diagnostics():
        start, end = d["location"], d["end_location"]
        assert start["row"] == end["row"], f"{rel}:{start['row']} the finding spans lines"
        src = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        span = src[start["row"] - 1][start["column"] - 1:end["column"] - 1]
        callee = span.split("(", 1)[0]
        callees[(code, callee)] += 1
        if callee not in ("datetime.now", "datetime.strptime"):
            non_bare.add(rel)
        if code == "DTZ005":
            assert span == callee + "()", f"{rel}:{start['row']} DTZ005 call takes an argument: {span!r}"
        else:
            assert span.endswith(")") and "%z" not in span, f"{rel}:{start['row']} DTZ007 span {span!r}"
    assert dict(callees) == _CALLEES
    assert non_bare == _NON_BARE_FILES


def test_the_flake8_datetimez_family_stays_unselected():
    """Pinned as a census BECAUSE ruff.toml never selects it; if it is selected, ruff itself enforces the rule."""
    cfg = tomllib.loads((REPO_ROOT / "ruff.toml").read_text(encoding="utf-8"))
    selected = cfg["lint"]["select"]
    assert not [s for s in selected if s.startswith("DTZ")], "DTZ is selected: retire this census for the rule gate"


def test_census_files_report_the_same_totals_directly():
    """A run over just the census files (no walk, no filter) reports the pinned per-rule totals."""
    files = sorted({rel for _, rel in _CENSUS})
    found = Counter(d["code"] for d in _ruff(files, rules=_RULES))
    assert dict(found) == _RULE_TOTALS


def test_probe_flags_each_pattern_but_not_the_near_misses():
    """Positive control: the rules see the naive reads, not the aware spellings."""
    src = (
        "import datetime as dt\n"
        "from datetime import datetime, timezone\n"
        "\n"
        "a = datetime.now()\n"  # DTZ005
        "b = dt.datetime.now()\n"  # DTZ005
        "c = datetime.now(timezone.utc)\n"  # clean: aware
        "d = datetime.strptime('2026-01-01', '%Y-%m-%d')\n"  # DTZ007
        "e = datetime.strptime('2026-01-01 +0000', '%Y-%m-%d %z')\n"  # clean: carries a zone
        "f = datetime.fromtimestamp(0, tz=timezone.utc)\n"  # clean
    )
    found = Counter(d["code"] for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src, rules=_RULES))
    assert found["DTZ005"] == 2
    assert found["DTZ007"] == 1
