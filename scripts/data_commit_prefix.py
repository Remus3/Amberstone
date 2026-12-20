"""W50-RC-1 (RM-2202): the data-only commit prefix rule, as NON-blocking commit-msg warnings.

Grammar: a data refresh commits as `chore(data): <patch> <description>` (patch N.N or N.N.N),
one commit per patch, and that commit touches only `data/` paths. `chore(data)` is used
because it already passes scripts/precommit_msg_check.py (`data` is not a commit type).

Warnings (codes are stable; tests/test_w50_rc1_data_prefix_rule.py pins them):
- W-PATCH: a `chore(data)` subject without a patch id.
- W-CODE: a `chore(data)` commit touching a path outside `data/`.
- W-UNPREFIXED: every staged path is under `data/` but the subject is not `chore(data)`.
- W-MIXED: a non-prefixed commit adding MIXED_DATA_ADD_LIMIT or more lines under `data/`
  next to other paths (split the data into its own commit).
- W-DUP: a `chore(data)` commit for a patch that already has one in recent history.

Called by scripts/precommit_msg_check.py main() after the subject passes. It never changes
the exit code and fails open on any error: a lane commit is never blocked by it.

Staged paths are read with `git diff --numstat -z`: without -z git C-quotes a path
holding a tab, a double quote, a backslash or a control character even under
core.quotepath=false, and a quoted `"data/..."` path would read as code (S144-T-2837).
A patch id is ASCII digits only (S144-T-2840).
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

DATA_PREFIX = "data/"
MIXED_DATA_ADD_LIMIT = 10000
PRIOR_SUBJECT_WINDOW = 400
NUMSTAT_FIELDS = 3
SHOWN_PATHS = 3

_DATA_SUBJECT_RE = re.compile(r"^chore\(data\)!?:\s*(\S.*)?$")
_PATCH_RE = re.compile(r"^(\d+\.\d+(?:\.\d+)?)\b", re.ASCII)
_USE = "chore(data): <patch> <description>"
_SKIP_PREFIXES = ("Merge ", "Revert ", "Reapply ", "fixup!", "squash!", "amend!", "merge")


def is_data_path(path: str) -> bool:
    """Return True when `path` (repo-relative, forward slashes) is under data/."""
    return path.startswith(DATA_PREFIX)


def is_data_subject(subject: str) -> bool:
    """Return True when `subject` uses the data-only prefix `chore(data):`."""
    return _DATA_SUBJECT_RE.match(subject) is not None


def data_patch(subject: str) -> str:
    """Return the patch id of a `chore(data):` subject, or '' when it has none."""
    m = _DATA_SUBJECT_RE.match(subject)
    rest = (m.group(1) or "") if m else ""
    p = _PATCH_RE.match(rest)
    return p.group(1) if p else ""


def parse_numstat(text: str) -> list[tuple[str, int]]:
    """Parse `git diff --numstat` output into (path, added) rows; binary rows count 0."""
    # Reads NUL-terminated records (`-z`, the form staged_rows asks for, where a path is
    # verbatim and may hold a tab) or, for text without a NUL, one record per line.
    rows: list[tuple[str, int]] = []
    records = text.split("\0") if "\0" in text else text.splitlines()
    for record in records:
        parts = record.split("\t", NUMSTAT_FIELDS - 1)
        if len(parts) != NUMSTAT_FIELDS:
            continue
        added = int(parts[0]) if parts[0].isascii() and parts[0].isdigit() else 0
        rows.append((parts[2], added))
    return rows


def _rule_for_prefixed(subject: str, code_paths: list[str], prior: list[str]) -> list[str]:
    """Warnings for a `chore(data):` subject."""
    out: list[str] = []
    patch = data_patch(subject)
    if not patch:
        out.append(f"W-PATCH: a chore(data) subject names its patch: {_USE}")
    if code_paths:
        shown = ", ".join(code_paths[:SHOWN_PATHS])
        out.append(f"W-CODE: a chore(data) commit touches only data/ paths; also staged: {shown}")
    if patch and any(is_data_subject(s) and data_patch(s) == patch for s in prior):
        out.append(f"W-DUP: patch {patch} already has a chore(data) commit; one per patch")
    return out


def data_prefix_warnings(
    subject: str, rows: list[tuple[str, int]], prior_subjects: tuple[str, ...] | list[str] = (),
) -> list[str]:
    """Return the warnings for one commit: its subject, staged (path, added) rows and prior subjects."""
    if subject.startswith(_SKIP_PREFIXES):
        return []
    data_rows = [(p, a) for p, a in rows if is_data_path(p)]
    code_paths = [p for p, _ in rows if not is_data_path(p)]
    if is_data_subject(subject):
        return _rule_for_prefixed(subject, code_paths, list(prior_subjects))
    if data_rows and not code_paths:
        return [f"W-UNPREFIXED: every staged path is under data/; use {_USE}"]
    data_added = sum(a for _, a in data_rows)
    if code_paths and data_added >= MIXED_DATA_ADD_LIMIT:
        msg = f"W-MIXED: {data_added} lines added under data/ beside code; commit them alone as {_USE}"
        return [msg]
    return []


def _git_out(cwd: Path, *args: str) -> str:
    """Run git in `cwd`; return stdout, or '' on any failure (a non-zero exit included)."""
    exe = shutil.which("git")
    if exe is None:
        return ""
    try:
        res = subprocess.run(
            [exe, "-c", "core.quotepath=false", *args], cwd=str(cwd), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=30, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except (subprocess.SubprocessError, OSError):
        return ""
    if res.returncode != 0:
        return ""
    return res.stdout or ""


def staged_rows(cwd: Path) -> list[tuple[str, int]]:
    """Return the staged (path, added) rows of the commit being made in `cwd`."""
    return parse_numstat(_git_out(cwd, "diff", "--cached", "--numstat", "--no-renames", "-z"))


def prior_subjects(cwd: Path) -> list[str]:
    """Return the last PRIOR_SUBJECT_WINDOW commit subjects reachable from HEAD in `cwd`."""
    text = _git_out(cwd, "log", f"-n{PRIOR_SUBJECT_WINDOW}", "--format=%s")
    return [s for s in text.splitlines() if s]


def warn(subject: str, cwd: Path | None = None) -> None:
    """Write the rule's warnings for `subject` to stderr; never raise, never block."""
    try:
        here = cwd or Path.cwd()
        stream = sys.stderr
        if stream is None:  # a pythonw parent has no stderr; nothing to warn to (S144-T-2838)
            return
        warnings = data_prefix_warnings(subject, staged_rows(here), prior_subjects(here))
        for w in warnings:
            stream.write(f"commit-msg: data-prefix warning (not blocking) {w}\n")
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        return
