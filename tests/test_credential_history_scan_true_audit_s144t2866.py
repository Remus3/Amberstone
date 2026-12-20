"""tools/credential_history_scan.py first true-audit pass (S144-T-2866..2870).

Each test pins one way an ADDED credential got past the pre-push gate, or one
way the scan ended in a traceback instead of the FAULT contract:

- S144-T-2866: an added line whose content starts with ``++ `` prints as
  ``+++ ...`` under ``-U0`` and was read as a file header, which blanked the
  path and dropped every later added line of that file.
- S144-T-2867: a path git C-quotes (a non-ASCII name under the default
  core.quotePath, a tab, a double quote) prints ``+++ "b/..."`` and the whole
  file went unscanned; so did every file when the user config sets
  diff.noprefix or diff.mnemonicPrefix.
- S144-T-2868: added text over the per-file cap was cut and the tail was
  never scanned or counted.
- S144-T-2869: a short ``cat-file --batch`` read (git died mid-blob) or a
  header naming another object was scanned as if whole.
- S144-T-2870: a baseline file of the wrong JSON shape ended the --all audit
  in a traceback (exit 1) instead of FAULT (exit 3).

Every credential-shaped literal is ASSEMBLED AT RUNTIME so this file never
carries one.
"""
from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest

from tests._module_view import bind_subprocess
from tools import credential_history_scan as chs

_NW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
FAKE_KEY = "sk-" + "ant-" + "Q7" * 12  # anthropic shape, assembled


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True,
                          text=True, check=True, creationflags=_NW).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "r"
    r.mkdir()
    _git(r, "init", "-q")
    _git(r, "config", "user.email", "t@example.invalid")
    _git(r, "config", "user.name", "t")
    _git(r, "config", "core.autocrlf", "false")
    (r / "a.py").write_text("x = 1\n", encoding="ascii")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "base")
    return r


def _commit_bytes(r: Path, name: str, body: bytes) -> None:
    (r / name).write_bytes(body)
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "c")


def _push_rc(repo: Path, base: str) -> int:
    return chs.run_push([["HEAD", "--not", base]], root=repo,
                        leak_values=(), checkout_paths=())


# S144-T-2866 ---------------------------------------------------------------

def test_content_line_starting_with_plus_plus_space_does_not_hide_the_file(repo):
    base = _git(repo, "rev-parse", "HEAD")
    body = f'++ b/decoy\nKEY = "{FAKE_KEY}"\n'.encode("ascii")
    _commit_bytes(repo, "cfg.py", body)
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert found, "no added lines parsed at all"
    (key, lines), = found.items()
    assert key[1] == "cfg.py"
    assert lines == ["++ b/decoy", f'KEY = "{FAKE_KEY}"']
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_plus_plus_line_cannot_redirect_lines_to_an_exempt_path(repo):
    base = _git(repo, "rev-parse", "HEAD")
    body = f'++ b/tests/fixture.py\nKEY = "{FAKE_KEY}"\n'.encode("ascii")
    _commit_bytes(repo, "cfg.py", body)
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert {k[1] for k in found} == {"cfg.py"}


# S144-T-2867 ---------------------------------------------------------------

def test_non_ascii_path_is_scanned(repo):
    base = _git(repo, "rev-parse", "HEAD")
    _commit_bytes(repo, "donn\u00e9es.py", f'KEY = "{FAKE_KEY}"\n'.encode("ascii"))
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert {k[1] for k in found} == {"donn\u00e9es.py"}
    assert _push_rc(repo, base) == chs.EXIT_HALT


@pytest.mark.parametrize(("key", "value"), [("diff.noprefix", "true"),
                                            ("diff.mnemonicPrefix", "true")])
def test_user_diff_prefix_config_does_not_blind_the_scan(repo, key, value):
    _git(repo, "config", key, value)
    base = _git(repo, "rev-parse", "HEAD")
    _commit_bytes(repo, "cfg.py", f'KEY = "{FAKE_KEY}"\n'.encode("ascii"))
    found = chs.added_lines(["HEAD", "--not", base], root=repo)
    assert {k[1] for k in found} == {"cfg.py"}
    assert _push_rc(repo, base) == chs.EXIT_HALT


@pytest.mark.parametrize(("quoted", "plain"), [
    ('"b/tab\\there.py"', "tab\there.py"),
    ('"b/q\\"uote.py"', 'q"uote.py'),
    ('"b/back\\\\slash.py"', "back\\slash.py"),
    ('"b/donn\\303\\251es.py"', "donn\u00e9es.py"),
    ("b/plain.py", "plain.py"),
    ("/dev/null", ""),
])
def test_diff_target_path_is_unquoted(quoted, plain):
    assert chs._diff_target_path(quoted) == plain


def test_unparseable_target_is_scanned_not_dropped():
    # A target that is neither b/<path> nor a quoted b/<path> still scans:
    # it gets a non-empty, non-exempt label.
    label = chs._diff_target_path("weird")
    assert label
    assert not label.startswith("tests/")


# S144-T-2868 ---------------------------------------------------------------

def test_added_text_past_the_cap_is_still_scanned(repo, monkeypatch):
    monkeypatch.setattr(chs, "PUSH_MAX_BLOB_BYTES", 200)
    base = _git(repo, "rev-parse", "HEAD")
    filler = "".join(f"x{i} = {i}\n" for i in range(100))
    body = filler + f'KEY = "{FAKE_KEY}"\n'
    _commit_bytes(repo, "cfg.py", body.encode("ascii"))
    assert _push_rc(repo, base) == chs.EXIT_HALT


def test_leak_past_the_cap_is_still_a_halt_at_its_true_line(repo, monkeypatch,
                                                            capsys):
    monkeypatch.setattr(chs, "PUSH_MAX_BLOB_BYTES", 200)
    base = _git(repo, "rev-parse", "HEAD")
    filler = "".join(f"x{i} = {i}\n" for i in range(100))
    lan = ".".join(["10", "20", "30", "40"])  # private LAN, assembled
    _commit_bytes(repo, "cfg.py", (filler + f'HOST = "{lan}"\n').encode("ascii"))
    assert _push_rc(repo, base) == chs.EXIT_HALT
    assert "added-line#101 " in capsys.readouterr().err


def test_chunked_scan_reports_the_true_line_number():
    lines = [f"x{i} = {i}" for i in range(100)] + [f'KEY = "{FAKE_KEY}"']
    findings = chs._scan_added(lines, cap=200)
    assert [f.line_no for f in findings] == [101]


# S144-T-2869 ---------------------------------------------------------------

class _FakeProc:
    def __init__(self, out: bytes):
        self.stdin = io.BytesIO()
        self.stdout = io.BytesIO(out)
        self.returncode = 0

    def poll(self):
        return 0

    def kill(self):
        pass

    def wait(self, timeout=None):
        return 0


def _fake_popen(out: bytes):
    def _popen(*_a, **_k):
        return _FakeProc(out)
    return _popen


def test_short_blob_read_is_a_fault(monkeypatch):
    sha = "a" * 40
    bind_subprocess(monkeypatch, chs, Popen=_fake_popen(f"{sha} blob 50\n".encode() + b"short"))
    with pytest.raises(chs.GitFault):
        list(chs._read_blobs([sha]))


def test_header_naming_another_object_is_a_fault(monkeypatch):
    sha, other = "a" * 40, "b" * 40
    bind_subprocess(monkeypatch, chs, Popen=_fake_popen(f"{other} blob 3\nabc\n".encode()))
    with pytest.raises(chs.GitFault):
        list(chs._read_blobs([sha]))


def test_whole_blob_read_is_returned(monkeypatch):
    sha = "a" * 40
    bind_subprocess(monkeypatch, chs, Popen=_fake_popen(f"{sha} blob 3\nabc\n".encode()))
    assert list(chs._read_blobs([sha])) == [(sha, b"abc")]


# S144-T-2870 ---------------------------------------------------------------

@pytest.mark.parametrize("doc", [
    [], 5, None, "x", {"accepted": 5}, {"accepted": [5]},
    {"accepted": [{"blob": "a"}]}, {"accepted": [{"blob": 1, "class": "c"}]},
])
def test_wrong_shape_baseline_is_a_value_error(tmp_path, doc):
    p = tmp_path / "b.json"
    p.write_text(json.dumps(doc), encoding="ascii")
    with pytest.raises(ValueError, match="baseline is not"):
        chs.load_baseline(p)


def test_wrong_shape_baseline_makes_all_scan_a_fault(repo, tmp_path):
    p = tmp_path / "b.json"
    p.write_text("[]", encoding="ascii")
    assert chs.run([["--all"]], root=repo, baseline_path=p) == chs.EXIT_FAULT


def test_good_baseline_still_loads(tmp_path):
    p = tmp_path / "b.json"
    p.write_text(json.dumps({"accepted": [{"blob": "a" * 40, "class": "c"}]}),
                 encoding="ascii")
    assert chs.load_baseline(p) == {("a" * 40, "c")}
