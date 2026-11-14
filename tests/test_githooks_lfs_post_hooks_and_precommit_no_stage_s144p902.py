"""Guard (S144-P-902): the three Git LFS post-* hooks and the pre-commit no-staging rule.

`.githooks/` is the authoritative gate and `core.hooksPath` points at it, so a
hook that is not in that directory is inert. Four hooks belong to Git LFS:
post-checkout, post-commit, post-merge (the three pinned here) and pre-push
(pinned by tests/test_sibling_name_sweep.py and tests/test_fleet_kit_v13_identity.py,
because it also carries the identity and sweep gates). The history in the hook
headers records the failure this guards: the post-commit file existed, so the
orphan check passed by NAME, but its body was an unrelated mirror and it never
called `git lfs post-commit`. No test read the bodies, so a hook that kept its
name and lost its LFS call, or was copied from a sibling and kept the sibling's
subcommand, would pass every existing guard.

Pinned per LFS post hook (read from the tracked blob, not the checkout):
- the file starts `#!/bin/sh`;
- the LAST command line is exactly `git lfs <its own name> "$@"` (the name
  is the file name, so a copy of post-merge saved as post-commit fails);
- a `command -v git-lfs` presence check comes BEFORE that call and exits 2;
- the error text names its own file ("deleting the '<name>' file"), because
  the message tells the user which file to delete.

Pinned for pre-commit: its header says "No step here may stage files - a hook
that mutates the index after the gate has run ships content the gate never
saw". No non-comment line may run a command that changes the index or the
working tree (git add, rm, mv, reset, checkout, stash, apply, update-index,
restore, commit).

And the reason the four hooks exist stays true: `.gitattributes` still carries
at least one `filter=lfs` rule, so the hooks are not dead weight.

Blind spots, stated: the e2e behaviour of an LFS hook needs git-lfs on PATH and
real LFS content (tests/test_git_hook_gate_e2e.py leaves post-checkout out for
that reason), so this reads text only; `command -v` could be satisfied by a
look-alike line that never exits, which the shape check cannot tell from a real
guard (it only requires the `exit 2` on the same line). The staging scan reads
git subcommands that start a command (line start or after ; & | or an open
paren): `then git add`, `do git add`, `{ git add`, `git --git-dir=x add` and a
script that stages by itself (gen_archmap.py without --check) escape it.
"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LFS_POST_HOOKS = ("post-checkout", "post-commit", "post-merge")
PRESENCE_CHECK = "command -v git-lfs >/dev/null 2>&1"
INDEX_OR_TREE_CHANGERS = (
    "add", "rm", "mv", "reset", "checkout", "stash", "apply", "update-index",
    "restore", "commit", "clean", "merge", "rebase", "cherry-pick",
)


def _tracked_blob(rel: str) -> str:
    """The committed bytes of `rel` as text (the index, not the working tree)."""
    return subprocess.run(
        ["git", "show", f":{rel}"], cwd=ROOT, capture_output=True,
        text=True, check=True, encoding="utf-8",
    ).stdout


def _code_lines(text: str) -> list[str]:
    """Non-blank, non-comment lines, stripped. The shebang is a comment here."""
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.strip().startswith("#")]


def lfs_hook_problems(name: str, text: str) -> list[str]:
    """Every way `text` fails to be a correct LFS `name` hook (empty = correct)."""
    problems: list[str] = []
    if not text.startswith("#!/bin/sh\n"):
        problems.append("does not start with '#!/bin/sh'")
    code = _code_lines(text)
    expected_last = f'git lfs {name} "$@"'
    if not code or code[-1] != expected_last:
        got = code[-1] if code else "(no code)"
        problems.append(f"last command is {got!r}, want {expected_last!r}")
    checks = [i for i, ln in enumerate(code) if ln.startswith(PRESENCE_CHECK)]
    if len(checks) != 1:
        problems.append(f"{len(checks)} git-lfs presence checks, want exactly 1")
    else:
        line = code[checks[0]]
        if "exit 2" not in line:
            problems.append("the presence check does not exit 2")
        if f"deleting the '{name}' file" not in line:
            problems.append(f"the presence check message does not name '{name}'")
        if code and code[-1] == expected_last and checks[0] != len(code) - 2:
            problems.append("the presence check is not the line before the LFS call")
    return problems


def staging_commands(text: str) -> list[str]:
    """Non-comment lines that run a git subcommand which changes index or tree."""
    pattern = re.compile(
        r"(?:^|[;&|(])\s*git\s+(?:-[A-Za-z]\s+\S+\s+)*("
        + "|".join(INDEX_OR_TREE_CHANGERS) + r")\b")
    return [ln for ln in _code_lines(text) if pattern.search(ln)]


@pytest.mark.parametrize("name", LFS_POST_HOOKS)
def test_lfs_post_hook_is_a_correct_lfs_hook(name: str) -> None:
    text = _tracked_blob(f".githooks/{name}")
    assert lfs_hook_problems(name, text) == []


def test_the_pinned_hooks_are_all_tracked() -> None:
    out = subprocess.run(["git", "ls-files", "--", ".githooks/"], cwd=ROOT,
                         capture_output=True, text=True, check=True).stdout.split()
    for name in LFS_POST_HOOKS:
        assert f".githooks/{name}" in out, name


def test_pre_commit_stages_nothing() -> None:
    text = _tracked_blob(".githooks/pre-commit")
    assert "No step here may stage files" in text, "the rule's header text moved"
    assert len(_code_lines(text)) >= 8, "pre-commit lost its steps"
    assert staging_commands(text) == []


def test_the_repo_still_has_an_lfs_rule() -> None:
    attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
    rules = [ln for ln in attrs if "filter=lfs" in ln and not ln.lstrip().startswith("#")]
    assert rules, "no filter=lfs rule left: the four LFS hooks are dead weight"


GOOD = (
    "#!/bin/sh\n# header\n"
    "command -v git-lfs >/dev/null 2>&1 || { printf >&2 \"x deleting the 'post-merge' "
    "file in the hooks directory\"; exit 2; }\n"
    "git lfs post-merge \"$@\"\n"
)


def test_probe_accepts_the_known_good_shape() -> None:
    assert lfs_hook_problems("post-merge", GOOD) == []


@pytest.mark.parametrize(("label", "name", "text", "needle"), [
    ("copied under another name", "post-commit", GOOD, "last command"),
    ("no shebang", "post-merge", GOOD.replace("#!/bin/sh\n", "", 1), "#!/bin/sh"),
    ("no lfs call", "post-merge", GOOD.replace('git lfs post-merge "$@"\n', ""), "last command"),
    ("wrong subcommand", "post-merge", GOOD.replace("lfs post-merge", "lfs post-commit"), "last command"),
    ("no presence check", "post-merge",
     "#!/bin/sh\ngit lfs post-merge \"$@\"\n", "presence checks"),
    ("check does not exit 2", "post-merge", GOOD.replace("exit 2", "exit 0"), "exit 2"),
    ("message names a sibling", "post-merge", GOOD.replace("'post-merge' file", "'post-commit' file"),
     "does not name"),
])
def test_probe_rejects_each_broken_shape(label: str, name: str, text: str,
                                         needle: str) -> None:
    problems = lfs_hook_problems(name, text)
    assert problems, label
    assert any(needle in p for p in problems), (label, problems)


def test_probe_rejects_a_line_between_check_and_call() -> None:
    text = GOOD.replace('git lfs post-merge "$@"', 'echo hi\ngit lfs post-merge "$@"')
    assert any("line before" in p for p in lfs_hook_problems("post-merge", text))


def test_staging_scanner_flags_and_ignores_correctly() -> None:
    assert staging_commands("#!/bin/sh\ngit add -A\n") == ["git add -A"]
    assert staging_commands("git -C x stash push\n") == ["git -C x stash push"]
    assert staging_commands("git update-index --refresh\n") == ["git update-index --refresh"]
    assert staging_commands("# git add is forbidden here\n") == []
    # a quoted word is not a command: pre-commit step 1 pipes `echo "git commit"` to the gate
    assert staging_commands('echo "git commit" | "$PY" gate.py\n') == []
    assert staging_commands("make && git add x\n") == ["make && git add x"]
    assert staging_commands("git rev-parse --show-toplevel\n") == []
    assert staging_commands('"$PY" "$ROOT/tools/gen_archmap.py" --check\n') == []
