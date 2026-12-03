"""S144-P-838 - twelve single-digit ruff rules are pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select ...`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite. Twelve
rules each report between one and three sites, 20 findings in total, and no test named any of them: F841 (2),
PLR0124 (2), RUF059 (2), C420 (3), RET504 (3), SIM114 (2), PLW0602 (1), PLC3002 (1), PERF402 (1), FLY002 (1), C416 (1)
and E271 (1). Nineteen are reported by the stable rule set; E271 is preview-only.

What the sites are, so a reader does not have to re-derive them:

- F841 (core/log_setup.py, lcu/lcu_client.py) are real dead local assignments, and BOTH files are frozen: counted,
  never edited, pinned by name.
- PLR0124 (core/zoi_influence.py, two sites) is the deliberate ``x != x`` / ``x == x`` NaN test; rewriting it to
  ``math.isnan`` is a style choice, not a fix.
- app/_game_lifecycle.py (C420, RUF059) and app/_loop.py (PLW0602) are frozen files, counted and never edited.
- ops/launcher/updater.py, tools/build_portable.py and tools/run_packaged_smoke.py are owned by the packaging work
  (SIM114, C416, E271): counted only, a rewrite waits for that work to land.

The sites are counted, not rewritten, on purpose: every one is a readability or style opinion over a path that
already behaves correctly, and a quarter of them (5 of 20) sit in frozen files. A NEW finding is a new instance of one of the
twelve patterns: fix it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_sits_on_its_pinned_source_fragment`` re-reads the first source line of every finding and checks it
  against a pinned fragment, so a site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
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

_RULES = "F841,PLR0124,RUF059,PLW0602,PLC3002,C416,PERF402,FLY002,E271,SIM114,RET504,C420"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")
_PREVIEW_ONLY = {"E271"}

# (rule, repo-relative file) -> exact production finding count.
_CENSUS = {
    ("C416", "tools/build_portable.py"): 1,
    ("C420", "agents/daemon_slayer/dps.py"): 1,
    ("C420", "agents/daemon_slayer/ult_rates.py"): 1,
    ("C420", "app/_game_lifecycle.py"): 1,
    ("E271", "tools/run_packaged_smoke.py"): 1,
    ("F841", "core/log_setup.py"): 1,
    ("F841", "lcu/lcu_client.py"): 1,
    ("FLY002", "docs/_rescore/tally.py"): 1,
    ("PERF402", "agents/daemon_slayer/combo.py"): 1,
    ("PLC3002", "agents/daemon_slayer/_effects_data.py"): 1,
    ("PLR0124", "core/zoi_influence.py"): 2,
    ("PLW0602", "app/_loop.py"): 1,
    ("RET504", "agents/daemon_slayer/matchup.py"): 1,
    ("RET504", "agents/daemon_slayer/rank.py"): 1,
    ("RET504", "agents/daemon_slayer/server.py"): 1,
    ("RUF059", "app/_game_lifecycle.py"): 1,
    ("RUF059", "docs/_rescore/aggregation_sweep.py"): 1,
    ("SIM114", "agents/daemon_slayer/_effects_types.py"): 1,
    ("SIM114", "ops/launcher/updater.py"): 1,
}

# Per-rule totals.
_RULE_TOTALS = {
    "C416": 1, "C420": 3, "E271": 1, "F841": 2, "FLY002": 1, "PERF402": 1, "PLC3002": 1, "PLR0124": 2,
    "PLW0602": 1, "RET504": 3, "RUF059": 2, "SIM114": 2,
}

# (rule, file) -> source fragments that must each appear on the FIRST line of one finding, in file order.
_FRAGMENTS = {
    ("C416", "tools/build_portable.py"): ["{k: v for k, v in sorted(boot_hits.items())}"],
    ("C420", "agents/daemon_slayer/dps.py"): ["{p: fallback_dps for p in PHASES}"],
    ("C420", "agents/daemon_slayer/ult_rates.py"): ["{k: 0.0 for k in _SPELL_KEYS}"],
    ("C420", "app/_game_lifecycle.py"): ['d = {f: "" for f in ("action"'],
    ("E271", "tools/run_packaged_smoke.py"): ["shell_dir = Path(args.shell_dir) if args.shell_dir else  "],
    ("F841", "core/log_setup.py"): ["level = logging.DEBUG if debug else logging.INFO"],
    ("F841", "lcu/lcu_client.py"): ['action_type = my_pick.get("assignedPosition", "")'],
    ("FLY002", "docs/_rescore/tally.py"): ['"\\t".join(["chunk1", "chunk2"'],
    ("PERF402", "agents/daemon_slayer/combo.py"): ["notes.append(n)"],
    ("PLC3002", "agents/daemon_slayer/_effects_data.py"): ["bonus_damage=lambda c: ("],
    ("PLR0124", "core/zoi_influence.py"): ["if f != f or f in", "power == power"],
    ("PLW0602", "app/_loop.py"): ["global _INSTANCE"],
    ("RET504", "agents/daemon_slayer/matchup.py"): ["return burst"],
    ("RET504", "agents/daemon_slayer/rank.py"): ["return out"],
    ("RET504", "agents/daemon_slayer/server.py"): ["return srv"],
    ("RUF059", "app/_game_lifecycle.py"): ["g, n = save_rating("],
    ("RUF059", "docs/_rescore/aggregation_sweep.py"): ["vals, counts, n, ties = sweep_percentage("],
    ("SIM114", "agents/daemon_slayer/_effects_types.py"): ["if self.level_lerp_low == self.level_lerp_high:"],
    ("SIM114", "ops/launcher/updater.py"): ["if negate:"],
}

_FROZEN = {
    "main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
    "ops/rc_dev_runtime.py", "ops/rc_supervisor.py", "app/__init__.py", "app/_loop.py", "app/_health_monitor.py",
    "app/_remediation.py", "app/_state_authority.py", "app/_overlay_manager.py", "app/_game_lifecycle.py",
}


def _ruff(args: list[str], stdin: str | None = None, preview: bool = True, rules: str = _RULES) -> list[dict]:
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
    cmd = [sys.executable, "-m", "ruff", "check", "--isolated", "--target-version", "py39", "--no-fix",
           "--no-cache", "--output-format", "json", "--select", rules, *args]
    if preview:
        cmd.insert(5, "--preview")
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


def _prod_findings() -> list[tuple[str, str, int]]:
    """(rule, file, 1-based first row) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."], rules=_RULES):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((d["code"], rel, d["location"]["row"]))
    return sorted(out, key=lambda t: (t[0], t[1], t[2]))


def test_production_census_matches_exactly():
    actual = Counter((code, rel) for code, rel, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production census of the twelve single-digit rules moved: a new finding is a new instance of one of the "
        f"patterns (fix it, or add a row here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for _, rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one rule's count for another's."""
    assert sum(_CENSUS.values()) == 20
    assert len(_CENSUS) == 19
    assert sum(_RULE_TOTALS.values()) == 20
    assert set(_RULE_TOTALS) == set(_RULES.split(","))
    by_rule: Counter = Counter()
    for (code, _), n in _CENSUS.items():
        by_rule[code] += n
    assert dict(by_rule) == _RULE_TOTALS
    assert not [rel for _, rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"
    assert set(_FRAGMENTS) == set(_CENSUS)
    assert sum(len(v) for v in _FRAGMENTS.values()) == 20


def test_frozen_rows_are_counted_never_edited():
    """Five rows sit in four frozen files: pinned by name here so a lane never edits them for this census."""
    frozen_rows = sorted((code, rel) for code, rel in _CENSUS if rel in _FROZEN)
    assert frozen_rows == [
        ("C420", "app/_game_lifecycle.py"),
        ("F841", "core/log_setup.py"),
        ("F841", "lcu/lcu_client.py"),
        ("PLW0602", "app/_loop.py"),
        ("RUF059", "app/_game_lifecycle.py"),
    ]


def test_every_site_sits_on_its_pinned_source_fragment():
    """Each finding's first source line carries the pinned fragment: the site cannot change shape under a flat count."""
    sources: dict[str, list[str]] = {}
    seen: dict[tuple[str, str], list[str]] = {}
    for code, rel, row in _prod_findings():
        src = sources.setdefault(rel, (REPO_ROOT / rel).read_text(encoding="utf-8").splitlines())
        seen.setdefault((code, rel), []).append(src[row - 1])
    assert set(seen) == set(_FRAGMENTS)
    for key, lines in seen.items():
        expected = _FRAGMENTS[key]
        assert len(lines) == len(expected), key
        for line, fragment in zip(lines, expected):
            assert fragment in line, f"{key}: the finding line {line!r} no longer carries {fragment!r}"


def test_only_e271_is_preview_only():
    """The stable rule set reports every pinned rule except E271, so a preview-off run sees all of them but that one."""
    files = sorted({rel for _, rel in _CENSUS})
    stable_rules = ",".join(sorted(set(_RULES.split(",")) - _PREVIEW_ONLY))
    stable = Counter(d["code"] for d in _ruff(files, preview=False, rules=stable_rules))
    assert dict(stable) == {c: n for c, n in _RULE_TOTALS.items() if c not in _PREVIEW_ONLY}


def test_probe_flags_each_pattern_but_not_the_near_misses():
    """Positive control: the rules see the patterns, not the clean spellings."""
    src = (
        "def f(items, x):\n"
        "    unused = 1\n"  # F841
        "    out = []\n"
        "    for i in items:\n"
        "        out.append(i)\n"  # PERF402
        "    r = {k: 0 for k in items}\n"  # C420
        "    if x != x:\n"  # PLR0124
        "        pass\n"
        "    y = list(items)\n"
        "    return out, r, y\n"
        "\n"
        "def g(items):\n"
        "    z = len(items)\n"
        "    return z\n"  # RET504
        "\n"
        "def h(items):\n"
        "    total = 0\n"
        "    for i in items:\n"
        "        total += i\n"  # clean: an accumulator, not an append loop
        "    return total + 1\n"
    )
    found = Counter(d["code"] for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src, rules=_RULES))
    assert found["F841"] == 1
    assert found["PERF402"] == 1
    assert found["C420"] == 1
    assert found["PLR0124"] == 1
    assert found["RET504"] == 1
