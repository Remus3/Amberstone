"""S144-P-775 - ruff E114 / E116 (comment indentation, preview rules) are pinned as exact production censuses.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39`` over every tracked ``.py`` that is not test
code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3 suite: E114 (comment
indented by a non-multiple of four) 9 findings in 3 files, E116 (comment indented where no block opens) 16 findings in
6 files, 25 in total, and neither rule had a ratchet (no test named either id). Both rules are preview-only: the stable
rule set reports nothing over the same files, so this is the only place the sites are watched.

Every site has one shape: a comment-only line that CONTINUES the trailing comment of the code line above it, indented to
line the continuation up under the first comment's text (a column table of constants, or a field list with a long note).
Ruff sees a comment line indented at the top level and reports E116 on every such line, plus E114 when the aligned column
is not a multiple of four. The sites are counted, not rewritten: moving the continuation to column zero (or hoisting the
note above the constant) would be churn on 16 distinct lines in 6 files (9 of them carry both findings) for no behaviour change.

- E114 / E116 findings sit at the same file+row pairs where the alignment is off a multiple of four, so the two tables
  overlap on purpose (``core/build_order.py``, ``modes/shared_vision.py``, ``tools/cost_health_watchdog.py``).
- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row.
- The per-site test reads each finding by position with ``tokenize``: it is a comment-only line, indented, and the
  nearest preceding non-comment line is a code line that carries a trailing comment of its own, so a stray indented
  comment (a real misindent, a commented-out block) fails it.

A NEW finding is either a misindented comment to fix or another deliberate aligned continuation (add a row here on
purpose). Test code is not pinned. The run uses NO config (``--isolated``).
"""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import tokenize
from collections import Counter
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("ruff") is None,
    reason="ruff is not importable by this interpreter",
)

_RULES = "E114,E116"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# rule -> repo-relative file -> exact production finding count.
_CENSUS = {
    "E114": {
        "core/build_order.py": 1,
        "modes/shared_vision.py": 1,
        "tools/cost_health_watchdog.py": 7,
    },
    "E116": {
        "core/build_order.py": 1,
        "core/minimap_identity.py": 1,
        "core/rank_tier_bench.py": 1,
        "game_reader/poller.py": 5,
        "modes/shared_vision.py": 1,
        "tools/cost_health_watchdog.py": 7,
    },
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
        "production E114 / E116 census moved: a new finding is a misindented comment to fix or another deliberate "
        f"aligned continuation (add a row here on purpose), a missing one means the row is stale. actual={actual}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted({rel for rows in _CENSUS.values() for rel in rows if rel not in held})
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sorted(_CENSUS) == ["E114", "E116"]
    assert [sum(rows.values()) for _, rows in sorted(_CENSUS.items())] == [9, 16]
    assert [len(rows) for _, rows in sorted(_CENSUS.items())] == [3, 6]
    # E114 sites are a subset of the files that carry E116 sites (a mis-multiple column is also an unexpected one).
    assert set(_CENSUS["E114"]) <= set(_CENSUS["E116"])
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    files = [rel for rows in _CENSUS.values() for rel in rows]
    assert not [rel for rel in files if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def _comment_rows_and_trailing_rows(text: str) -> tuple[set[int], set[int]]:
    """Rows holding a comment-only line, and rows holding code with a trailing comment."""
    own, trailing = set(), set()
    code_rows: set[int] = set()
    comments: list[tuple[int, int]] = []
    skip = {tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER, tokenize.COMMENT}
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type == tokenize.COMMENT:
            comments.append((tok.start[0], tok.start[1]))
        elif tok.type not in skip:
            for r in range(tok.start[0], tok.end[0] + 1):
                code_rows.add(r)
    for row, _ in comments:
        (trailing if row in code_rows else own).add(row)
    return own, trailing


def test_every_site_is_an_aligned_continuation_of_a_trailing_comment():
    """Each finding row is an indented comment-only line whose nearest non-comment predecessor carries a trailing comment."""
    by_file: dict[str, list[int]] = {}
    for _, rel, row in _prod_findings():
        by_file.setdefault(rel, []).append(row)
    assert by_file, "no findings at all: the census would pass an empty enumeration"
    bad = []
    for rel, rows in sorted(by_file.items()):
        text = (REPO_ROOT / rel).read_text(encoding="utf-8")
        lines = text.splitlines()
        own, trailing = _comment_rows_and_trailing_rows(text)
        for row in sorted(set(rows)):
            line = lines[row - 1]
            if row not in own or not line.startswith(" "):
                bad.append((rel, row, "not an indented comment-only line"))
                continue
            prev = row - 1
            while prev in own:  # earlier lines of the same continuation
                prev -= 1
            if prev not in trailing:
                bad.append((rel, row, "no trailing comment above the continuation"))
    assert not bad, f"sites that are not aligned continuations of a trailing comment: {bad}"


def test_rules_are_preview_only():
    """The stable rule set reports nothing over the same files, so a preview-off run would see no site."""
    files = sorted({rel for rows in _CENSUS.values() for rel in rows})
    assert _ruff(files, preview=False) == []


def test_probe_flags_an_aligned_continuation_but_not_a_clean_or_top_level_comment():
    """Positive control: both rules see their shapes, and skip the near misses."""
    src = (
        "X = 1  # a\n"
        "   # cont\n"
        "Y = 2\n"
        "    # four\n"
        "\n"
        "\n"
        "def f():\n"
        "    z = 1  # t\n"
        "      # cont\n"
        "    # clean, indented like the block\n"
        "    return z\n"
        "\n"
        "\n"
        "# top level\n"
    )
    found = sorted((d["code"], d["location"]["row"]) for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src))
    assert found == [("E114", 2), ("E114", 9), ("E116", 2), ("E116", 4), ("E116", 9)]
    assert Counter(code for code, _ in found) == Counter({"E114": 2, "E116": 3})
