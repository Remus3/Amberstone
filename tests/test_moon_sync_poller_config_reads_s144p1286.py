"""S144-P-1286: the poller reads its hand-edited host config BOM-tolerant and by shape.

tools/moon_sync_poller.py reads the per-host ops/moon_sync_repos.json (a file
a person copies from the tracked example and edits by hand, or saves with
PowerShell 5.1 `Set-Content -Encoding UTF8`, which prepends a BOM) in two
places:

- _load_repo_roots: the sibling repo list. It runs at IMPORT time
  (DEFAULT_REPOS), so the --ping UserPromptSubmit hook evaluates it too.
- _load_participants: the {root -> CODE} map the status renders by.

Before the fix:
- a BOM config read as ValueError, so the poller silently polled only itself
  and every sibling rendered without its code;
- a config nested past the recursion limit raised RecursionError, and a
  non-list "repos" (a number) raised TypeError, out of _load_repo_roots - at
  import, so the --ping hook exited 1 on every prompt;
- a string "repos" was iterated character by character into one fake root per
  character, and a non-string entry became its own repr as a root.

tools/outbound_reciprocity_check.py and ops/loop/inbox_tick.py (S144-P-1285)
already read this config utf-8-sig.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools import moon_sync_poller as P  # noqa: E402

BOM = b"\xef\xbb\xbf"


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch) -> Path:
    """The config path every reader resolves, under tmp_path; no env override."""
    monkeypatch.delenv("RC_MOON_SYNC_REPOS", raising=False)
    self_root = tmp_path / "self-root"
    self_root.mkdir()
    monkeypatch.setattr(P, "_SELF_REPO", str(self_root))
    path = tmp_path / "moon_sync_repos.json"
    monkeypatch.setattr(P, "_repo_config", lambda: path)
    return path


def _write(path: Path, blob: object, *, bom: bool = False) -> None:
    raw = json.dumps(blob).encode("utf-8")
    path.write_bytes((BOM + raw) if bom else raw)


def _deep(path: Path) -> None:
    path.write_bytes(b"[" * 200000 + b"]" * 200000)


# ---- BOM -------------------------------------------------------------------

def test_bom_config_repo_list_is_read(cfg: Path, tmp_path: Path):
    sib = str(tmp_path / "sib-a")
    _write(cfg, {"repos": [sib]}, bom=True)
    assert P._load_repo_roots() == (P._SELF_REPO, sib)


def test_bom_config_participants_are_read(cfg: Path, tmp_path: Path):
    sib = str(tmp_path / "sib-a")
    _write(cfg, {"participants": {"ZZ": sib}}, bom=True)
    assert P._load_participants().get(P._norm_root(sib)) == "ZZ"


# ---- too deep --------------------------------------------------------------

def test_too_deep_config_reads_as_no_siblings(cfg: Path):
    _deep(cfg)
    assert P._load_repo_roots() == (P._SELF_REPO,)


def test_too_deep_config_reads_as_no_participants(cfg: Path):
    _deep(cfg)
    got = P._load_participants()
    assert P._norm_root(P._SELF_REPO) in got  # only the self default, no raise
    assert len(got) == 1


# ---- shape -----------------------------------------------------------------

def test_numeric_repos_reads_as_no_siblings(cfg: Path):
    _write(cfg, {"repos": 5})
    assert P._load_repo_roots() == (P._SELF_REPO,)


def test_string_repos_is_not_split_into_characters(cfg: Path):
    _write(cfg, {"repos": "abc"})
    assert P._load_repo_roots() == (P._SELF_REPO,)


def test_non_string_repo_entries_are_skipped(cfg: Path, tmp_path: Path):
    sib = str(tmp_path / "sib-a")
    _write(cfg, {"repos": [{"path": "x"}, 7, None, "  ", sib]})
    assert P._load_repo_roots() == (P._SELF_REPO, sib)


# ---- controls (passed before the fix too) ----------------------------------

def test_plain_utf8_config_still_reads(cfg: Path, tmp_path: Path):
    sib = str(tmp_path / "sib-a")
    _write(cfg, {"repos": [sib], "participants": {"ZZ": sib}})
    assert P._load_repo_roots() == (P._SELF_REPO, sib)
    assert P._load_participants().get(P._norm_root(sib)) == "ZZ"


def test_top_level_list_config_reads_as_empty(cfg: Path):
    _write(cfg, [1, 2])
    assert P._load_repo_roots() == (P._SELF_REPO,)
    assert len(P._load_participants()) == 1


def test_absent_config_reads_as_empty(cfg: Path):
    assert not cfg.exists()
    assert P._load_repo_roots() == (P._SELF_REPO,)


def test_env_override_still_wins_over_a_bom_config(cfg: Path, tmp_path: Path, monkeypatch):
    _write(cfg, {"repos": [str(tmp_path / "from-file")]}, bom=True)
    only = str(tmp_path / "override-only")
    monkeypatch.setenv("RC_MOON_SYNC_REPOS", only)
    assert P._load_repo_roots() == (P._SELF_REPO, only)
