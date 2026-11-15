"""
tests/test_precommit_msg_check_true_audit_s144.py - lane 8 true-audit of
scripts/precommit_msg_check.py (S144-T, cycle 461).

The commit-msg hook must validate the subject GIT WILL RECORD, not a line of
its own choosing. Measured against real git (2.x) with `git commit -F`, the
path every RC commit takes (CLAUDE.md hard rule):

- `-F` without `-e` cleans up in `whitespace` mode, so a `#` line is KEPT:
  "# x\\n\\nfix(x): ok" commits the subject "# x" while the hook skipped the
  line and passed "fix(x): ok" (a Conventional Commits bypass).
- git splits lines on "\\n" only and trims only ASCII " \\t\\r" at a line end;
  str.splitlines() / str.strip() also split on "\\f" and treat U+00A0 as
  blank, so "\\f\\nfix(x): ok" and "\\u00a0\\nfix(x): ok" passed while git
  recorded the subjects "\\f fix(x): ok" and "\\u00a0 fix(x): ok".
- git's subject (%s) is the whole first PARAGRAPH joined with spaces, so
  "merge: topic\\nworktree-agent-abc" records "merge: topic worktree-agent-abc"
  - a merge subject naming an agent branch - while the hook read only line 1.
- a message path that is a directory raised a traceback out of read_text.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

_REPO = Path(__file__).resolve().parent.parent
_SCRIPT = _REPO / "scripts" / "precommit_msg_check.py"


def _load():
    spec = importlib.util.spec_from_file_location("precommit_msg_check_ta", _SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


CM = _load()
_HAVE_GIT = shutil.which("git") is not None
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_GIT_REDIRECTS = (
    "GIT_DIR",
    "GIT_WORK_TREE",
    "GIT_INDEX_FILE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_NAMESPACE",
    "GIT_PREFIX",
)


class _TmpDir(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="rc_msgcheck_ta_"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.msg = self.tmp / "COMMIT_EDITMSG"

    def _write(self, text: str) -> Path:
        self.msg.write_bytes(text.encode("utf-8"))
        return self.msg

    def _main(self, path: Path) -> tuple[int, str]:
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["precommit_msg_check.py", str(path)]):
            with contextlib.redirect_stderr(err):
                rc = CM.main()
        return rc, err.getvalue()


class SubjectModelTests(_TmpDir):
    """_read_subject returns what git records as %s."""

    def test_leading_hash_line_is_the_subject_not_skipped(self) -> None:
        self._write("# leading hash\n\nfix(x): ok\n")
        self.assertEqual(CM._read_subject(self.msg), "# leading hash")

    def test_form_feed_line_is_not_blank(self) -> None:
        self._write("\f\nfix(x): ok\n")
        self.assertEqual(CM._read_subject(self.msg), "\f fix(x): ok")

    def test_nbsp_line_is_not_blank(self) -> None:
        self._write("\u00a0\nfix(x): ok\n")
        self.assertEqual(CM._read_subject(self.msg), "\u00a0 fix(x): ok")

    def test_first_paragraph_is_joined(self) -> None:
        self._write("fix(x): a\nsecond line\n\nbody\n")
        self.assertEqual(CM._read_subject(self.msg), "fix(x): a second line")

    def test_ascii_blank_lines_and_trailing_space_trimmed(self) -> None:
        self._write("\n \t\n\r\nfix(x): a \t\r\nb\r\n\r\nbody\r\n")
        self.assertEqual(CM._read_subject(self.msg), "fix(x): a b")

    def test_comment_continuation_lines_dropped(self) -> None:
        # The editor template: the subject on line 1, git's comment block
        # directly under it. Strip mode drops it; the subject start is the
        # same in either cleanup mode, so the check holds both ways.
        self._write("fix(x): a\n# Please enter the commit message.\n#\n")
        self.assertEqual(CM._read_subject(self.msg), "fix(x): a")


class RefusalTests(_TmpDir):
    def test_leading_hash_line_refused_with_its_own_reason(self) -> None:
        rc, err = self._main(self._write("# leading hash\n\nfix(x): ok\n"))
        self.assertEqual(rc, 1, err)
        self.assertIn("starts with '#'", err)

    def test_validate_names_the_hash_reason(self) -> None:
        ok, err = CM.validate("# x")
        self.assertFalse(ok)
        self.assertIn("starts with '#'", err)

    def test_only_comment_lines_refused(self) -> None:
        rc, _ = self._main(self._write("# a\n# b\n"))
        self.assertEqual(rc, 1)

    def test_form_feed_blank_line_refused(self) -> None:
        rc, err = self._main(self._write("\f\nfix(x): ok\n"))
        self.assertEqual(rc, 1, err)

    def test_nbsp_blank_line_refused(self) -> None:
        rc, err = self._main(self._write("\u00a0\nfix(x): ok\n"))
        self.assertEqual(rc, 1, err)

    def test_agent_branch_on_a_continuation_line_refused(self) -> None:
        rc, err = self._main(self._write("merge: topic\nworktree-agent-abc\n\nbody\n"))
        self.assertEqual(rc, 1, err)
        self.assertIn("agent worktree branch", err)

    def test_agent_branch_in_the_body_still_allowed(self) -> None:
        rc, err = self._main(self._write("merge: topic\n\nfrom worktree-agent-abc\n"))
        self.assertEqual(rc, 0, err)

    def test_long_warning_counts_the_joined_subject(self) -> None:
        rc, err = self._main(self._write("fix(x): " + "a" * 60 + "\n" + "b" * 60 + "\n"))
        self.assertEqual(rc, 0, err)
        self.assertIn("consider tightening", err)

    def test_editor_buffer_with_comment_block_accepted(self) -> None:
        rc, err = self._main(self._write("fix(x): a\n# Please enter the commit message.\n#\n"))
        self.assertEqual(rc, 0, err)
        self.assertEqual(err, "")

    def test_crlf_message_accepted(self) -> None:
        rc, err = self._main(self._write("fix(x): ok\r\n\r\nbody\r\n"))
        self.assertEqual(rc, 0, err)


class UnreadableInputTests(_TmpDir):
    def test_directory_path_is_a_clean_refusal(self) -> None:
        rc, err = self._main(self.tmp)
        self.assertEqual(rc, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("cannot read", err)

    def test_missing_path_is_a_clean_refusal(self) -> None:
        rc, err = self._main(self.tmp / "absent")
        self.assertEqual(rc, 1)
        self.assertIn("file not found", err)

    def test_missing_argument(self) -> None:
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["precommit_msg_check.py"]):
            with contextlib.redirect_stderr(err):
                rc = CM.main()
        self.assertEqual(rc, 1)
        self.assertIn("missing path argument", err.getvalue())


@unittest.skipUnless(_HAVE_GIT, "git not on PATH")
class GitParityTests(unittest.TestCase):
    """The model is pinned against real git, not against this file's reading."""

    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="rc_msgcheck_git_"))
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        env = {k: v for k, v in os.environ.items() if k not in _GIT_REDIRECTS}
        env["GIT_CONFIG_GLOBAL"] = str(self.root / "no-global-gitconfig")
        env["GIT_CONFIG_SYSTEM"] = str(self.root / "no-system-gitconfig")
        env["RC_MSGCHECK_PY"] = sys.executable.replace("\\", "/")
        self.env = env
        self.repo = self.root / "repo"
        self._run("git", "init", "-q", str(self.repo))
        for key, value in (
            ("user.name", "msgcheck test"),
            ("user.email", "msgcheck@example.invalid"),
            ("commit.gpgsign", "false"),
        ):
            self._git("config", key, value)
        hooks = self.root / "hooks"
        hooks.mkdir()
        hook = hooks / "commit-msg"
        script = str(_SCRIPT).replace("\\", "/")
        hook.write_bytes(f'#!/bin/sh\nexec "$RC_MSGCHECK_PY" "{script}" "$1"\n'.encode("ascii"))
        hook.chmod(0o755)
        self.hooks = hooks
        self.empty_hooks = self.root / "no-hooks"
        self.empty_hooks.mkdir()

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            list(args), capture_output=True, env=self.env, check=False, creationflags=_NO_WINDOW
        )

    def _git(self, *args: str) -> subprocess.CompletedProcess:
        return self._run("git", "-C", str(self.repo), *args)

    def _commit(self, text: str, hooks: Path) -> subprocess.CompletedProcess:
        msg = self.root / "msg.txt"
        msg.write_bytes(text.encode("utf-8"))
        return self._git(
            "-c", f"core.hooksPath={hooks}", "commit", "-q", "--allow-empty", "-F", str(msg)
        )

    def _head(self) -> str:
        return self._git("rev-parse", "-q", "--verify", "HEAD").stdout.decode().strip()

    def test_read_subject_matches_git_percent_s(self) -> None:
        cases = (
            "fix(x): a\nsecond line\n\nbody\n",
            "\n \t\n\r\nfix(x): a \t\r\nb\r\n\r\nbody\r\n",
            "\f\nfix(x): ok\n",
            "\u00a0\nfix(x): ok\n",
            "# leading hash\n\nfix(x): ok\n",
            "merge: topic\nworktree-agent-abc\n",
        )
        for text in cases:
            with self.subTest(text=text):
                proc = self._commit(text, self.empty_hooks)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                recorded = self._git("log", "-1", "--format=%s").stdout.decode("utf-8")
                msg = self.root / "msg.txt"
                self.assertEqual(CM._read_subject(msg), recorded.rstrip("\n"))

    def test_hook_refuses_a_leading_hash_subject_under_dash_f(self) -> None:
        good = self._commit("fix(x): positive control\n", self.hooks)
        self.assertEqual(good.returncode, 0, good.stderr)
        before = self._head()
        # The hook really fires: a plainly bad subject is refused.
        fired = self._commit("wibble: not a type\n", self.hooks)
        self.assertNotEqual(fired.returncode, 0, "the commit-msg hook did not run")
        self.assertEqual(self._head(), before)
        bad = self._commit("# leading hash\n\nfix(x): ok\n", self.hooks)
        self.assertNotEqual(bad.returncode, 0, "a '#' subject landed")
        self.assertEqual(self._head(), before)


if __name__ == "__main__":
    unittest.main()
