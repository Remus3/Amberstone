"""Print the census / ratchet test files a change to the given paths can turn red.

Why (S144-Q-431): census and ratchet tests pin exact per-file finding counts,
so a Tier-1 run of "the touched tests" misses them, and each lane row that
edited tools/stop_claim_gate.py moved pins the merger's gated suite then
found red (q487 repaired ten). Add the files this prints to the Tier-1 run.

A census / ratchet file is a ``test_*.py`` under ``tests/`` or
``agents/daemon_slayer/tests/`` whose stem holds ``census`` or ``ratchet``.
It is selected when:

- NAMED: it carries a touched path as a whole quoted literal
  (``"tools/build_shell.py"``), the row that moves when that file's count moves;
- RULE: the touched path is Python and a ruff code's count in it moved
  against the merge base (``ruff check --isolated --preview --select ALL``,
  plus a ``D203,D213`` pass for the rules ALL drops as incompatible),
  and the file carries that code as a stem token (``test_plr2004_...``) or a
  quoted literal (``"PLR2004"``). A new finding in a file a census does not
  name yet is a new row, which that census refuses.

It errs wide on purpose: an extra file costs seconds, a missed one ships a
red census. Not claimed: a pin computed some other way (a byte size, an AST
shape) without naming the path is not found; the gated suite still runs.

Usage:
    python tools/census_pins_for.py [--base main] [--no-rules] [--why] [PATH ...]

With no PATH, the paths changed since the merge base of ``--base`` and HEAD
(working tree included, untracked files too) are used.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable, Sequence

REPO_ROOT = Path(__file__).resolve().parent.parent
PIN_ROOTS = ("tests", "agents/daemon_slayer/tests")
_PIN_TOKENS = frozenset({"census", "ratchet"})
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# One git or ruff call; the longest (ruff over every touched file) takes seconds.
_RUN_TIMEOUT_S = 600
_GIT = shutil.which("git") or "git"
_RUFF_ARGS = (
    "check", "--isolated", "--preview", "--target-version", "py39",
    "--no-cache", "--exit-zero", "--output-format", "json",
)
# ALL drops one rule of each incompatible pair (D203 / D211, D212 / D213), and
# the repo pins a census on the dropped side too, so a second pass selects them.
_RULE_PASSES = ("ALL", "D203,D213")


def is_pin_file(path: Path) -> bool:
    """Say whether ``path`` is a ``test_*.py`` whose stem says census or ratchet."""
    if path.suffix != ".py" or not path.name.startswith("test_"):
        return False
    return any(token in path.stem for token in _PIN_TOKENS)


def pin_files(root: Path) -> list[Path]:
    """List the census / ratchet test files under the pin roots, sorted."""
    found: list[Path] = []
    for sub in PIN_ROOTS:
        base = root / sub
        if base.is_dir():
            found.extend(p for p in base.glob("test_*.py") if is_pin_file(p))
    return sorted(found)


def _read(path: Path) -> str:
    """Read a file as UTF-8, replacing undecodable bytes."""
    return path.read_text(encoding="utf-8", errors="replace")


def named_pins(rel: str, files: Iterable[Path]) -> list[Path]:
    """Return the files carrying ``rel`` as a whole quoted literal."""
    pattern = re.compile(r"""(["'])""" + re.escape(rel) + r"\1")
    return [path for path in files if pattern.search(_read(path))]


def rule_pins(codes: set[str], files: Iterable[Path]) -> dict[Path, set[str]]:
    """Map each file pinning one of ``codes`` (stem token or quoted) to them."""
    picked: dict[Path, set[str]] = {}
    if not codes:
        return picked
    alternation = "|".join(sorted(map(re.escape, codes)))
    quoted = re.compile(r"""(["'])(""" + alternation + r")\1")
    for path in files:
        hits = {code for code in codes if code.lower() in path.stem.split("_")}
        hits.update(match.group(2) for match in quoted.finditer(_read(path)))
        if hits:
            picked[path] = hits
    return picked


def rule_counts(text: str, rel: str) -> Counter[str]:
    """Count ruff findings per code for ``text`` read as the file ``rel``."""
    if not text:
        return Counter()
    counts: Counter[str] = Counter()
    for rules in _RULE_PASSES:
        argv = [sys.executable, "-m", "ruff", *_RUFF_ARGS, "--select", rules,
                "--stdin-filename", rel, "-"]
        rows = json.loads(_run(argv, Path.cwd(), text) or "[]")
        counts.update(row["code"] for row in rows if row.get("code"))
    return counts


def rule_delta(base_text: str, head_text: str, rel: str) -> set[str]:
    """Return the ruff codes whose count differs between the two texts."""
    before, after = rule_counts(base_text, rel), rule_counts(head_text, rel)
    moved = before.keys() | after.keys()
    return {code for code in moved if before[code] != after[code]}


def _run(argv: list[str], cwd: Path, stdin: str | None = None) -> str:
    """Run ``argv`` in ``cwd`` with no console window and return its stdout.

    Raises:
        RuntimeError: the command exited non-zero.
        subprocess.TimeoutExpired: it ran past _RUN_TIMEOUT_S.

    """
    # Bytes both ways: text-mode input= would hand the child CRLF on Windows.
    proc = subprocess.run(
        argv, cwd=cwd, input=None if stdin is None else stdin.encode("utf-8"),
        capture_output=True, check=False, creationflags=_NO_WINDOW,
        timeout=_RUN_TIMEOUT_S,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", errors="replace").strip()[:300]
        msg = f"{Path(argv[0]).name} failed: rc {proc.returncode}: {detail}"
        raise RuntimeError(msg)
    return proc.stdout.decode("utf-8").replace("\r\n", "\n")


def _git(root: Path, *args: str) -> str:
    """Run git in ``root`` and return stdout."""
    return _run([_GIT, *args], root)


def merge_base(base: str, root: Path) -> str:
    """Return the merge base of ``base`` and HEAD."""
    return _git(root, "merge-base", base, "HEAD").strip()


def changed_paths(base: str, root: Path) -> list[str]:
    """List paths changed since the merge base with ``base``, untracked included."""
    ref = merge_base(base, root)
    diff = _git(root, "diff", "--name-only", "--no-renames", ref)
    untracked = _git(root, "ls-files", "--others", "--exclude-standard")
    return sorted({line for line in (diff + untracked).splitlines() if line})


def _base_text(rel: str, ref: str, root: Path) -> str:
    """Return ``rel`` at ``ref``, or "" where it did not exist."""
    try:
        return _git(root, "show", f"{ref}:{rel}")
    except RuntimeError:
        return ""


def select(
    paths: Sequence[str], *, root: Path, base: str, rules: bool = True,
) -> dict[str, list[str]]:
    """Map each census / ratchet test (repo-relative) to why it was picked."""
    files = pin_files(root)
    reasons: dict[Path, set[str]] = {}
    ref = merge_base(base, root) if rules else base
    for rel in paths:
        for path in named_pins(rel, files):
            reasons.setdefault(path, set()).add(f"named {rel}")
        head = root / rel
        if not rules or not rel.endswith(".py") or not head.is_file():
            continue
        codes = rule_delta(_base_text(rel, ref, root), _read(head), rel)
        for path, hits in rule_pins(codes, files).items():
            why = reasons.setdefault(path, set())
            why.update(f"rule {code} moved in {rel}" for code in hits)
    return {
        path.relative_to(root).as_posix(): sorted(why)
        for path, why in sorted(reasons.items())
    }


def main(argv: Sequence[str] | None = None) -> int:
    """Print the selected test files, one per line."""
    parser = argparse.ArgumentParser(
        description="Census / ratchet tests a change can turn red.",
    )
    parser.add_argument("paths", nargs="*", help="repo-relative paths")
    parser.add_argument("--base", default="main", help="merge-base ref (main)")
    parser.add_argument("--root", default=str(REPO_ROOT), help="repo root")
    parser.add_argument("--no-rules", action="store_true", help="skip the ruff half")
    parser.add_argument("--why", action="store_true", help="append the reasons")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()
    paths = [p.replace("\\", "/") for p in args.paths]
    if not paths:
        paths = changed_paths(args.base, root)
    picked = select(paths, root=root, base=args.base, rules=not args.no_rules)
    # LF only, so `$(python tools/census_pins_for.py)` in Git Bash reads clean paths.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(newline="\n")
    for rel, why in picked.items():
        line = f"{rel}  # {'; '.join(why)}" if args.why else rel
        sys.stdout.write(line + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
