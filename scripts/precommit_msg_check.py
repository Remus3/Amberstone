"""
scripts/precommit_msg_check.py - commit-msg hook (Conventional Commits).

# arch: phase 7 (2026-05-09) - make Conventional Commits subject lines mechanical

Validates the staged commit's subject line against the Conventional Commits
shape: `<type>(<scope>)?!?: <description>`. The repo already follows this
convention by hand (see `git log` - every commit since s125 matches);
this hook prevents drift.

The hook only inspects the SUBJECT. Body and trailers are unrestricted.
After the subject passes, scripts/data_commit_prefix.py (W50-RC-1, RM-2202)
prints warn-only data-prefix notes; it never changes the exit code.
Auto-generated subjects (Merge / Revert / fixup! / squash! / Reapply / amend!)
are skipped, with one exception below.

The subject is the one GIT RECORDS (`git log --format=%s`), measured against
real git (S144-T true-audit, tests/test_precommit_msg_check_true_audit_s144.py):
lines split on LF only; a line is blank when nothing but ASCII space, tab or
CR is left (git keeps a form-feed or a U+00A0 line as text); leading blank
lines are dropped; the subject is the whole first paragraph joined with
single spaces.
A `#` line is the one thing the hook cannot read for certain: git drops it as
a comment when an editor is used, but `git commit -F` (every RC commit) cleans
up in `whitespace` mode and KEEPS it. So a first line starting with `#` is
refused - it would be the recorded subject under `-F` - while a `#` line under
a valid first line is dropped as an editor comment (the subject's start, and so
the type check, is the same in both modes).

Merge template (MAIN PUBREPO order 1b, 2026-10-15): a merge commit's subject
reads `merge: <topic>` (an item id may sit in the scope, `merge(RM-123): ...`)
and carries no agent worktree name; branch, slice and session detail go in the
body. So `merge` is a type, and a MERGE subject - the `merge:` type or git's own
`Merge branch '...'` / `Merge remote-tracking branch '...'` text - that names an
agent worktree branch (`worktree-agent-<id>`, `agent-<8+ hex>`) is refused. A
git-generated merge of any other branch still passes through unparsed. The
template and the merge recipe live in `.github/CONTRIBUTING.md`.

Bypass with `--no-verify` if absolutely necessary; please don't make a habit
of it.
"""
from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

TYPES = (
    "feat",
    "fix",
    "docs",
    "style",
    "refactor",
    "perf",
    "test",
    "build",
    "ci",
    "chore",
    "revert",
    "merge",
)

# <type>(<optional scope>)<optional !>: <space><non-space>...
SUBJECT_RE = re.compile(
    rf"^(?:{'|'.join(TYPES)})(?:\([\w./\- ]+\))?!?:\s+\S",
)

# A merge subject: the template's `merge` type, or git's generated `Merge ...`.
MERGE_SUBJECT_RE = re.compile(r"^(?:merge(?:\([^)]*\))?!?:|Merge )")

# An agent worktree branch name. `worktree-agent-` is unmistakable at any
# length; a bare `agent-` needs 8+ hex chars so prose such as `agent-dispatch`
# or `agent-abc1` is not caught. Bounded so `subagent-...` does not match.
AGENT_BRANCH_RE = re.compile(
    r"(?<![\w-])(?:worktree-agent-[\w-]+|agent-[0-9a-fA-F]{8,}(?![\w]))",
)

MERGE_TEMPLATE_DOC = ".github/CONTRIBUTING.md"

AGENT_MERGE_ERROR = (
    "merge subject names an agent worktree branch; use the merge template: "
    "subject `merge: <topic>` (an item id may sit in the scope, "
    "`merge(RM-123): <topic>`), branch / slice / session detail in the body - "
    f"see {MERGE_TEMPLATE_DOC} (Commit messages)"
)

COMMENT_FIRST_ERROR = (
    "the first line starts with '#': `git commit -F` keeps it as the subject "
    "(an editor would drop it as a comment); put the subject on the first line"
)

SKIP_PREFIXES = (
    "Merge ",
    "Revert ",
    "Reapply ",
    "fixup!",
    "squash!",
    "amend!",
)

SOFT_LINE_LIMIT = 100


def validate(subject: str) -> tuple[bool, str | None]:
    """Return (ok, error_message). error_message is None on success."""
    if not subject.strip():
        return False, "empty subject line"
    if subject.startswith("#"):
        return False, COMMENT_FIRST_ERROR
    if MERGE_SUBJECT_RE.match(subject) and AGENT_BRANCH_RE.search(subject):
        return False, AGENT_MERGE_ERROR
    if any(subject.startswith(p) for p in SKIP_PREFIXES):
        return True, None
    if not SUBJECT_RE.match(subject):
        return False, "subject does not match <type>(<scope>)?: <description>"
    return True, None


# git trims only these at a line end (its own isspace: no form feed, no
# vertical tab, no U+00A0 - unlike str.strip()).
_GIT_TRAILING_SPACE = " \t\r"


def subject_of(text: str) -> str:
    """Return the subject git records for message `text` (see the module doc).

    A first line starting with `#` is returned as is, so validate() refuses
    it; a `#` line inside the paragraph below it is dropped as a comment.
    """
    lines = [line.rstrip(_GIT_TRAILING_SPACE) for line in text.split("\n")]
    start = 0
    while start < len(lines) and not lines[start]:
        start += 1
    if start == len(lines):
        return ""
    paragraph = [lines[start]]
    for line in lines[start + 1 :]:
        if not line:
            break
        if line.startswith("#"):
            continue
        paragraph.append(line)
    return " ".join(paragraph)


def _read_subject(msg_file: Path) -> str:
    raw = msg_file.read_text(encoding="utf-8", errors="replace")
    return subject_of(raw)


def main() -> int:
    if len(sys.argv) < 2:
        print("commit-msg: missing path argument", file=sys.stderr)
        return 1
    msg_file = Path(sys.argv[1])
    try:
        subject = _read_subject(msg_file)
    except FileNotFoundError:
        print(f"commit-msg: file not found: {msg_file}", file=sys.stderr)
        return 1
    except OSError as exc:
        # A directory or an unreadable file: one clean line, never a traceback.
        print(
            f"commit-msg: cannot read {msg_file}: {exc.strerror or type(exc).__name__}",
            file=sys.stderr,
        )
        return 1
    ok, err = validate(subject)
    if not ok:
        example = (
            "merge(RM-123): stop-claim gate gaps"
            if MERGE_SUBJECT_RE.match(subject)
            else "feat(coaching): add Smite tier override"
        )
        print(
            "commit-msg: subject line rejected.\n"
            f"  reason:   {err}\n"
            f"  got:      {subject!r}\n"
            "  expected: <type>(<scope>)?: <description>\n"
            f"  types:    {', '.join(TYPES)}\n"
            f"  example:  {example}\n"
            "Bypass with --no-verify if absolutely necessary.",
            file=sys.stderr,
        )
        return 1

    if len(subject) > SOFT_LINE_LIMIT:
        # Warn-only: don't block, just nudge.
        print(
            f"commit-msg: subject is {len(subject)} chars (>{SOFT_LINE_LIMIT}); "
            "consider tightening.",
            file=sys.stderr,
        )

    _data_prefix_warn(subject)
    return 0


def _data_prefix_warn(subject: str) -> None:
    """W50-RC-1 (RM-2202): warn-only data-prefix rule; fails open, never changes the exit code."""
    path = Path(__file__).resolve().parent / "data_commit_prefix.py"
    spec = importlib.util.spec_from_file_location("data_commit_prefix", path)
    if spec is None or spec.loader is None or not path.is_file():
        return  # an older lane tree may lack the module
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
        mod.warn(subject)
    except Exception:  # noqa: BLE001 - optional warn-only module; any failure fails open, exit code unchanged
        return


if __name__ == "__main__":
    sys.exit(main())
