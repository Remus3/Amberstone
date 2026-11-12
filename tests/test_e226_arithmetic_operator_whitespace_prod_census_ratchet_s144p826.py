"""S144-P-826 - ruff E226 (no whitespace around an arithmetic operator, a preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select E226`` over every tracked ``.py`` that
is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: 141
findings in 27 files, and no test named the rule. It is preview-only: the stable rule set reports nothing, so this is the
only place the sites are watched. Ruff anchors a finding on the operator token itself. Every site is one of five
operators written with a non-space character directly on both sides: ``*`` (59), ``+`` (30), ``/`` (25), ``//`` (18) and
``-`` (9), each a binary use (an operand character before it, an operand or opening character after it). Nine of the files
are under tools/ and four under scripts/. No frozen file carries a row.

The sites are counted, not rewritten, on purpose: ``a*b`` and ``a * b`` parse identically, so the rewrite gains no
behaviour and is churn over 27 files (performance_tracker.py alone holds 29 sites and several files are DS extractors
another lane may be changing). The rule exists in pycodestyle's default-ignore list for the same reason: it is a taste
rule. A NEW finding is a new unspaced operator: either space it, or add a row here on purpose.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- ``test_every_site_is_an_unspaced_binary_operator`` re-reads each finding's source span and pins the operator split, so a
  site cannot change shape under a count that happens to stay level.

Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import json
import re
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

_RULES = "E226"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "agents/agent2_backend/backfill_kda.py": 1,
    "agents/agent2_backend/migration_rewind.py": 1,
    "coach_integration/_coach.py": 1,
    "coaches/adaptation_hint_champion.py": 11,
    "coaches/adaptation_hint_cli.py": 11,
    "coaches/adaptation_hint_digest.py": 10,
    "coaches/replay_coach.py": 3,
    "core/config_validator.py": 1,
    "dashboard/builders_last_match.py": 3,
    "game_reader/snapshot_normalizer.py": 2,
    "performance_tracker.py": 29,
    "scripts/build_champ_kda.py": 2,
    "scripts/retrofill_match_metrics.py": 6,
    "scripts/rewind_catchup.py": 2,
    "scripts/rewind_scraper.py": 9,
    "tft/tft_coach_engine.py": 4,
    "tft/tft_live_analysis.py": 16,
    "tft/tft_state_reader.py": 2,
    "tools/daemon_slayer_cdragon_ratio_extract.py": 1,
    "tools/daemon_slayer_cdragon_spell_extract.py": 1,
    "tools/daemon_slayer_wiki_stats_extract.py": 1,
    "tools/ds_block_scanner.py": 3,
    "tools/ds_form_index_prefilter.py": 1,
    "tools/ds_max_priority_prefilter.py": 1,
    "tools/ds_unmapped_key_prefilter.py": 1,
    "tools/repo_insights.py": 2,
    "tools/run_phase2_perf.py": 16,
}

_OPERATORS = {"*": 59, "+": 30, "/": 25, "//": 18, "-": 9}
_BEFORE = re.compile(r"[\w)\]}\"']")  # an operand ends here: a name, number, closing bracket or quote
_AFTER = re.compile(r"[\w(\[{\"'\-+~.]")  # an operand starts here (the second -+~ is a unary sign)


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


def _prod_findings() -> list[tuple[str, int, int, int]]:
    """(file, 1-based row, 0-based start column, 0-based end column) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            assert d["location"]["row"] == d["end_location"]["row"], "a finding spans more than one line"
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1))
    return sorted(out)


def _operator(source: str, row: int, start: int, end: int) -> str:
    """The operator at the finding span; asserts it is an unspaced binary use of one of the five operators."""
    line = source.splitlines()[row - 1]
    span = line[start:end]
    assert span in _OPERATORS, f"row {row}: the finding span {span!r} is not one of the five arithmetic operators"
    before = line[start - 1] if start else ""
    after = line[end] if end < len(line) else ""
    assert _BEFORE.match(before), f"row {row}: {before!r} before {span!r} does not end an operand (a unary or star-arg use)"
    assert _AFTER.match(after), f"row {row}: {after!r} after {span!r} does not start an operand"
    return span


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, *_ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production E226 census moved: a new finding is a new unspaced arithmetic operator (space it, or add a row "
        f"here on purpose); a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 141
    assert len(_CENSUS) == 27
    assert sum(_OPERATORS.values()) == 141
    assert sum(1 for rel in _CENSUS if rel.startswith("tools/")) == 9
    assert sum(1 for rel in _CENSUS if rel.startswith("scripts/")) == 4
    assert max(_CENSUS.values()) == _CENSUS["performance_tracker.py"] == 29
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith(("app/", "ops/rc_"))], "a frozen file carries a row"
    assert not [rel for rel in _CENSUS if rel.startswith("ops/fleet_kit/")], "the vendored kit carries a row"


def test_every_site_is_an_unspaced_binary_operator():
    """Each finding is one of the five operators between two operands with no space; the split is pinned."""
    ops: Counter = Counter()
    for rel, row, start, end in _prod_findings():
        ops[_operator((REPO_ROOT / rel).read_text(encoding="utf-8"), row, start, end)] += 1
    assert dict(ops) == _OPERATORS


def test_rule_is_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    assert _ruff(sorted(_CENSUS), preview=False) == []


def test_probe_flags_unspaced_binary_operators_but_not_the_near_misses():
    """Positive control: the rule sees each unspaced operator, not spaced, unary, star-arg or power uses."""
    src = (
        "a = b = 1\n"
        "x = a*b\n"  # row 2: flagged
        "x = a+b\n"  # row 3: flagged
        "x = a-b\n"  # row 4: flagged
        "x = a/b\n"  # row 5: flagged
        "x = a//b\n"  # row 6: flagged
        "x = a * b\n"  # spaced: not flagged
        "x = -a\n"  # unary: not flagged
        "x = a**b\n"  # power: not flagged
        "print(*[a, b])\n"  # star-arg: not flagged
        "x = f'{a*b}'\n"  # row 11: flagged inside an f-string replacement field
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["end_location"]["column"] - 1)
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [f[0] for f in found] == [2, 3, 4, 5, 6, 11]
    assert [_operator(src, *f) for f in found] == ["*", "+", "-", "/", "//", "*"]
    with pytest.raises(AssertionError):
        _operator("x = -a\n", 1, 4, 5)  # a unary minus would fail the shape test
