"""S144-P-808 - ruff FURB101 (``Path.open()`` followed by a bare ``read()``, preview rule) is pinned as an exact production census.

Measured 2026-11-12 with ``ruff --isolated --preview --target-version py39 --select FURB101`` over every tracked
``.py`` that is not test code (a ``tests/`` or ``*/tests/`` path), minus the vendored ``ops/fleet_kit`` and the agent3
suite: 6 findings in 6 files, one each, and the rule had no ratchet. Ruff anchors a finding on the context expression of
the ``with`` item (the ``Path(...).open(...)`` call). Every site is a one-statement ``with`` block whose only job is to
read the whole file: 4 read text (``encoding="utf-8"``, two of them with ``errors="replace"``) and 2 read bytes
(``"rb"``, the two source-hash readers in the git / pytest hooks); 5 spell the class ``Path`` and 1 ``pathlib.Path``;
4 sit under ``tools/`` and 2 under ``ops/audit/``; none is in a frozen file. The sites are counted, not rewritten:
``Path.read_text`` is an equivalent spelling and the two hook readers load before the rest of the gate, so a drive-by
edit buys nothing.

- Each census row is exact: a count that moves, a file that stops being tracked, or a file that goes clean fails the
  test, so the table never carries a dead or stale row. A NEW whole-file read through ``Path.open`` is a new finding:
  use ``read_text`` / ``read_bytes``, or add a row here on purpose.
- ``test_every_site_is_a_one_statement_with_that_reads_the_whole_file`` reads each finding's ``with`` node by position
  and pins the shape (a single ``read()`` call, no other statement), the read mode and the ``Path`` spelling, so a site
  cannot change kind under a count that happens to stay level.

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

_RULES = "FURB101"
_OUT_OF_SCOPE = ("ops/fleet_kit/", "agents/agent3_testing/suite/")

# repo-relative file -> exact production finding count.
_CENSUS = {
    "ops/audit/p2w5h2_partition.py": 1,
    "ops/audit/p3c24_token_equiv.py": 1,
    "tools/ds_cc_conditional_to_json.py": 1,
    "tools/perseus_sync.py": 1,
    "tools/precommit_gate.py": 1,
    "tools/pytest_guard.py": 1,
}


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
    if rel.startswith("tests/") or "/tests/" in rel or rel.startswith(_OUT_OF_SCOPE):
        return False
    return True


def _held() -> set[str]:
    tracked = {relative_posix(p) for p in repo_files(REPO_ROOT, ("*.py",))}
    held = {t for t in tracked if _is_prod(t)}
    assert len(held) > 300, "the tracked-file walk returned almost nothing for production code"
    return held


def _prod_findings() -> list[tuple[str, int, int, str]]:
    """(file, 1-based row, 0-based column, message) of every production finding."""
    held = _held()
    out = []
    for d in _ruff(["."]):
        rel = relative_posix(Path(d["filename"]).resolve())
        if rel in held:
            out.append((rel, d["location"]["row"], d["location"]["column"] - 1, d["message"]))
    return sorted(out)


def _site(source: str, row: int, col: int) -> tuple[ast.With, ast.Call]:
    """The ``with`` node whose first item's context expression sits at a finding position, and that expression."""
    tree = ast.parse(source)
    found = [n for n in ast.walk(tree)
             if isinstance(n, ast.With) and n.items
             and (n.items[0].context_expr.lineno, n.items[0].context_expr.col_offset) == (row, col)]
    assert len(found) == 1, f"row {row}: expected exactly one with-item at the finding, got {len(found)}"
    expr = found[0].items[0].context_expr
    assert isinstance(expr, ast.Call), f"row {row}: the with-item is not a call"
    return found[0], expr


def _shape(node: ast.With, expr: ast.Call) -> tuple[str, str]:
    """(read mode, Path spelling) of a one-statement whole-file read; asserts the shape on the way."""
    assert len(node.items) == 1 and isinstance(node.items[0].optional_vars, ast.Name), "not a single `as name` item"
    func = expr.func
    assert isinstance(func, ast.Attribute) and func.attr == "open", "the with-item is not `<Path(...)>.open(...)`"
    ctor = func.value
    assert isinstance(ctor, ast.Call), "the receiver is not a Path(...) construction"
    if isinstance(ctor.func, ast.Name):
        spelling = ctor.func.id
    else:
        assert isinstance(ctor.func, ast.Attribute) and isinstance(ctor.func.value, ast.Name)
        spelling = f"{ctor.func.value.id}.{ctor.func.attr}"
    mode = "bytes" if expr.args and isinstance(expr.args[0], ast.Constant) and expr.args[0].value == "rb" else "text"
    handle = node.items[0].optional_vars.id
    reads = [n for n in ast.walk(ast.Module(body=node.body, type_ignores=[]))
             if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "read"
             and isinstance(n.func.value, ast.Name) and n.func.value.id == handle and not n.args and not n.keywords]
    assert len(reads) == 1, f"expected exactly one bare {handle}.read() in the block, got {len(reads)}"
    assert len(node.body) == 1, "the block does more than one statement"
    return mode, spelling


def test_production_census_matches_exactly():
    actual = Counter(rel for rel, _, _, _ in _prod_findings())
    assert dict(actual) == _CENSUS, (
        "production FURB101 census moved: a new whole-file read through Path.open is a real finding (use read_text / "
        f"read_bytes, or add a row here on purpose), a missing one means the row is stale. actual={dict(actual)}"
    )


def test_census_files_are_tracked():
    held = _held()
    missing = sorted(rel for rel in _CENSUS if rel not in held)
    assert not missing, f"census rows name files that are not tracked production code: {missing}"


def test_census_totals():
    """The pinned totals, so a row edited by hand cannot quietly trade one file's count for another's."""
    assert sum(_CENSUS.values()) == 6
    assert len(_CENSUS) == 6
    assert sorted(set(_CENSUS.values())) == [1]
    by_dir = Counter(rel.split("/", 1)[0] for rel in _CENSUS)
    assert dict(by_dir) == {"ops": 2, "tools": 4}
    reserved = ("main.py", "core/log_setup.py", "core/moon_proxy.py", "lcu/lcu_client.py", "core/game_snapshot.py",
                "ops/rc_dev_runtime.py", "ops/rc_supervisor.py")
    assert not [rel for rel in _CENSUS if rel in reserved or rel.startswith("app/")], "a frozen file carries a row"


def test_every_site_is_a_one_statement_with_that_reads_the_whole_file():
    """Each finding is ``with Path(..).open(..) as fh: <one statement using fh.read()>``; the mode and spelling are exact."""
    modes: Counter = Counter()
    spellings: Counter = Counter()
    checked = 0
    for rel, row, col, message in _prod_findings():
        node, expr = _site((REPO_ROOT / rel).read_text(encoding="utf-8"), row, col)
        mode, spelling = _shape(node, expr)
        # ruff's own suggestion must agree with the mode read off the AST.
        assert ("read_bytes" in message) == (mode == "bytes"), f"{rel}:{row} suggestion disagrees with the mode: {message}"
        modes[mode] += 1
        spellings[spelling] += 1
        checked += 1
    assert checked == 6
    assert dict(modes) == {"text": 4, "bytes": 2}, f"the read-mode split moved: {dict(modes)}"
    assert dict(spellings) == {"Path": 5, "pathlib.Path": 1}, f"the Path-spelling split moved: {dict(spellings)}"


def test_probe_flags_a_whole_file_read_but_not_a_partial_or_write_use():
    """Positive control: the rule sees text and binary whole-file reads, and skips a sized read, a write and a loop."""
    src = (
        "from pathlib import Path\n"
        "with Path('a').open(encoding='utf-8') as fh:\n"
        "    a = fh.read()\n"
        "with Path('b').open('rb') as fh:\n"
        "    b = fh.read()\n"
        "with Path('c').open(encoding='utf-8') as fh:\n"
        "    c = fh.read(10)\n"
        "with Path('d').open('w', encoding='utf-8') as fh:\n"
        "    fh.write('x')\n"
        "with Path('e').open(encoding='utf-8') as fh:\n"
        "    e = [line for line in fh]\n"
    )
    found = [(d["location"]["row"], d["location"]["column"] - 1, d["message"])
             for d in _ruff(["--stdin-filename", "probe.py", "-"], stdin=src)]
    assert [row for row, _, _ in found] == [2, 4]
    shapes = [_shape(*_site(src, row, col)) for row, col, _ in found]
    assert shapes == [("text", "Path"), ("bytes", "Path")]
