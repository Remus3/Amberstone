"""Measure which files a guard opens, for tools/census_pins_for.py (RM-2277).

A guard that opens a file it was never told about can go red from that file. This script makes a scratch worktree of
HEAD, puts one harmless new file of each type in each folder that holds that type (and a new test in each that holds
tests), runs each guard there with an audit hook on ``open`` (child Python processes included), and keeps what was opened
in ``tests/guard_reads.json``. A guard that the new files turn red may stop early, so it is run without them as well:

- ``lists``: file type -> folders in which the guard opened a new file. A new or an edited file there can turn it red;
- ``opens``: the other files it opened, which it was told about. An edit of one can turn it red.

An import is not a read. What pytest and conftest.py open for every test is left out, and so are tests under ``opens``.

    python tests/_guard_read_probe.py [--jobs 2] [GUARD ...]

With no GUARD every file that ``lists_files`` finds is run, which takes about an hour; with some, only their entries
change. Commit the guard first: the worktree holds HEAD. Not seen: a file read by a program that is not Python
(``git grep``) or by a Python started with ``-I``, a guard that opens only files of a certain name, and a verdict on
names alone. Some of the last two have a ``_FOLDER_PINS`` or a ``_PATH_PINS`` row; test_shadow_appenders_lf_s144p190.py
and test_ds_engine_logger_boot_order_s144d59.py have none and are not named (RM-2277).
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import census_pins_for as cpf  # noqa: E402 - the path is set above

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_NEW = "zz_probe_new"
# A test that does nothing: it opens what every run opens.
_NOTHING = f"tests/test_{_NEW}.py"
_IN_TESTS = re.compile(r"(?:^|/)tests/")
_BODIES = {
    ".py": "X = 1\n", ".js": "const x = 1;\n", ".mjs": "const x = 1;\n", ".css": ".x{}\n", ".html": "<p>x</p>\n",
    ".md": "x\n", ".txt": "x\n", ".json": "{}\n", ".yml": "a: 1\n", ".yaml": "a: 1\n", ".toml": "a = 1\n",
    ".ps1": "$x = 1\n", ".bat": "rem x\n", ".cmd": "rem x\n", ".sh": "x=1\n", ".xml": "<x/>\n", ".svg": "<svg/>\n",
    ".png": "x\n", ".webp": "x\n",
}
_DEEPEST = 4  # folders below the root that get a new file
_READS = re.compile(r"read_text|read_bytes|open\(|ast\.parse|_read\(|_text\(")

# Put in front of every Python the guard starts, the guard's own included.
_HOOK = """
import atexit, json, os, sys
_root = os.path.normcase(os.environ["GUARD_READ_ROOT"]) + os.sep
_seen = set()
_SKIP = ("importlib", "linecache.py", "rewrite.py", "tokenize.py")
def _hook(event, args):
    if event != "open" or not isinstance(args[0], (str, bytes)):
        return
    try:
        path = os.path.normcase(os.path.abspath(os.fsdecode(args[0])))
        if not path.startswith(_root) or (isinstance(args[1], str) and args[1][:1] in "wax"):
            return
        frame = sys._getframe(1)
        for _ in range(3):
            if frame is None:
                break
            if any(skip in frame.f_code.co_filename for skip in _SKIP):
                return
            frame = frame.f_back
        _seen.add(path[len(_root):].replace(os.sep, "/"))
    except Exception:
        pass
def _save():
    name = os.path.join(os.environ["GUARD_READ_OUT"], "%d.json" % os.getpid())
    with open(name, "w", encoding="utf-8") as handle:
        json.dump(sorted(_seen), handle)
atexit.register(_save)
sys.addaudithook(_hook)
"""


def _name(node: ast.AST) -> str:
    return getattr(node, "attr", getattr(node, "id", ""))


def _strings(node: ast.AST) -> list[str]:
    return [n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def _call_lists(node: ast.Call) -> bool:
    """Say whether one call lists the files of the tree or of a folder and all below it."""
    name = _name(node.func)
    if name in {"tracked_relpaths", "held"}:
        return True
    if name in {"repo_files", "iter_repo_files"}:
        kinds = [*node.args[1:], *(k.value for k in node.keywords if k.arg == "patterns")]
        found = [value for kind in kinds for value in _strings(kind)]
        whole = not node.args or isinstance(node.args[0], ast.Name)
        return whole and (not found or any(value.endswith((".py", "*")) for value in found))
    on_disk = name == "rglob" or (name in {"glob", "iglob"} and any("**" in value for value in _strings(node))) or (
        name == "walk" and isinstance(node.func, ast.Attribute) and _name(node.func.value) not in {"ast", "gate"})
    # A tree the test made itself is not this one.
    return on_disk and not any(isinstance(n, ast.Name) and n.id.startswith("tmp") for n in ast.walk(node))


def _argv_lists(node: ast.List) -> bool:
    """Say whether a git command line lists the .py files of the whole index."""
    words = _strings(node)
    if "ls-files" not in words:
        return False
    paths = [w for w in words[words.index("ls-files") + 1:] if not w.startswith("-")]
    return not paths or bool({"*.py", "*"} & set(paths)) or any(isinstance(e, ast.Starred) for e in node.elts)


def lists_files(text: str) -> bool:
    """Say whether a guard with source ``text`` reads files and lists them for itself."""
    if not _READS.search(text):
        return False
    return any(
        (isinstance(node, ast.Call) and _call_lists(node)) or (isinstance(node, ast.List) and _argv_lists(node))
        for node in ast.walk(ast.parse(text))
    )


def guards() -> list[Path]:
    """List the guards that have a _SOURCE_PINS row, or list files and are named by no other rule, sorted."""
    other = {path.name for path in cpf.test_scans(REPO_ROOT)} | set(cpf._TREE_PINS)
    return sorted(
        path for sub in cpf.PIN_ROOTS for path in (REPO_ROOT / sub).glob("test_*.py")
        if path.name in cpf._SOURCE_PINS or (
            path.name not in other and not any(token in path.stem for token in cpf._PIN_TOKENS)
            and lists_files(path.read_text(encoding="utf-8")))
    )


def new_files(tracked: list[str]) -> list[str]:
    """Return one new path for each folder and type of file in ``tracked``, and a test where there are tests."""
    near = [Path(rel) for rel in tracked if rel.count("/") <= _DEEPEST and Path(rel).suffix in _BODIES]
    new = {path.with_name(f"{_NEW}{path.suffix}") for path in near}
    new |= {path.with_name(f"test_{_NEW}.py") for path in near if path.match("test_*.py")}
    return sorted(path.as_posix() for path in new)


def _is_new(rel: str) -> bool:
    return Path(rel).stem.removeprefix("test_") == _NEW


def _git(cwd: Path, *args: str, stdin: str | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, input=None if stdin is None else stdin.encode(), check=True,
                          capture_output=True, timeout=600, creationflags=_NO_WINDOW)
    return done.stdout.decode("utf-8")


def _opened(guard: str, tree: Path, work: Path) -> tuple[int, set[str]]:
    """Run one guard in ``tree`` and return its exit code and the files it opened, in lower case."""
    out = Path(tempfile.mkdtemp(dir=work))
    env = {**os.environ, "GUARD_READ_ROOT": str(tree), "GUARD_READ_OUT": str(out), "PYTHONPATH": str(work / "hook")}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", guard],
        cwd=tree, env=env, capture_output=True, timeout=900, check=False, creationflags=_NO_WINDOW)
    return done.returncode, {rel for part in out.glob("*.json") for rel in json.loads(part.read_text(encoding="utf-8"))}


def _measure(guard: str, trees: tuple[Path, Path], work: Path) -> set[str]:
    """Return the files a guard opened, also from the tree without new files if those turn it red."""
    new, clean = trees
    code, seen = _opened(guard, new, work)
    if code == 0:
        return seen
    code, more = _opened(guard, clean, work)
    if code != 0:
        raise RuntimeError(f"{guard}: pytest rc {code} on HEAD; a red guard cannot be measured")
    return seen | more


def compact(seen: set[str], nothing: set[str], tracked: list[str]) -> dict[str, object]:
    """Say where a guard opened new files, and which others it opened."""
    real = {rel.lower(): rel for rel in [*tracked, *new_files(tracked)]}
    own = {real[rel] for rel in seen - nothing if rel in real}
    lists: dict[str, set[str]] = {}
    for rel in own:
        if _is_new(rel):
            lists.setdefault(Path(rel).suffix, set()).add(rel.rpartition("/")[0] or ".")
    # A folder says it for the folders below it.
    kept = {
        kind: sorted(f for f in folders if not any(f.startswith(f"{top}/") for top in folders))
        for kind, folders in sorted(lists.items())
    }
    fixed = sorted(rel for rel in own if not _is_new(rel) and not _IN_TESTS.search(rel) and not cpf.listed(kept, rel))
    return {"lists": kept, "opens": fixed}


def _plant(tree: Path, tracked: list[str]) -> None:
    """Add the new files to ``tree`` and to its index."""
    new = new_files(tracked)
    for rel in new:
        body = "def test_nothing():\n    pass\n" if Path(rel).stem.startswith("test_") else _BODIES[Path(rel).suffix]
        (tree / rel).write_text(body, encoding="utf-8", newline="\n")
    _git(tree, "add", "-f", "--pathspec-from-file=-", stdin="\n".join(new))


def probe(names: list[str], jobs: int) -> dict[str, dict[str, object]]:
    """Run each guard over a scratch worktree of HEAD that holds the new files."""
    with tempfile.TemporaryDirectory(prefix="guard-reads-", ignore_cleanup_errors=True) as folder:
        work = Path(folder).resolve()
        (work / "hook").mkdir()
        (work / "hook" / "sitecustomize.py").write_text(_HOOK, encoding="utf-8", newline="\n")
        trees = (work / "new", work / "old")
        try:
            for tree in trees:
                _git(REPO_ROOT, "worktree", "add", "--detach", "-q", str(tree), "HEAD")
            tracked = _git(trees[0], "ls-files", "-z").split("\0")
            _plant(trees[0], tracked)
            nothing = _measure(_NOTHING, (trees[0], trees[0]), work) - {_NOTHING}
            with ThreadPoolExecutor(jobs) as pool:
                found = pool.map(lambda name: compact(_measure(name, trees, work), nothing, tracked), names)
                return dict(zip(names, found, strict=True))
        finally:
            for tree in trees:
                if tree.is_dir():
                    _git(REPO_ROOT, "worktree", "remove", "--force", str(tree))


def write(reads: dict[str, dict[str, object]], path: Path) -> None:
    """Write the measurement, one guard to a line."""
    lines = [f"{json.dumps(name)}: {json.dumps(row, sort_keys=True)}" for name, row in sorted(reads.items())]
    path.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")


def main() -> int:
    """Measure the named guards, or all of them, and keep the result."""
    parser = argparse.ArgumentParser(description="Measure which files a guard opens.")
    parser.add_argument("guards", nargs="*", help="test files, repo-relative (all that list files)")
    parser.add_argument("--jobs", type=int, default=2)
    args = parser.parse_args()
    store = REPO_ROOT / cpf.READS
    every = {path.relative_to(REPO_ROOT).as_posix() for path in guards()}
    kept = json.loads(store.read_text(encoding="utf-8")) if store.is_file() and args.guards else {}
    kept = {name: row for name, row in kept.items() if name in every}
    write({**kept, **probe(args.guards or sorted(every), args.jobs)}, store)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
