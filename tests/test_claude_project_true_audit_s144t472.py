"""True-audit s144t472: core/claude_project.py names the SAME directory Claude Code does.

Claude Code's own rule, read from the installed CLI build (2026-11-13) and
re-run under node to produce the vectors below:

    function bX(t){let e=0;for(let n=0;n<t.length;n++)e=(e<<5)-e+t.charCodeAt(n)|0;return e}
    function HL(t){let n=t.replace(/[^a-zA-Z0-9]/g,"-");
      if(n.length<=200)return n;
      return `${n.slice(0,200)}-${Math.abs(bX(t)).toString(36)}`}

Three gaps against it, each a wrong project directory (memory index, perseus
sync and the loop monitor's transcript dir all resolve through here):

* S144-T-1755: a RELATIVE ``gitdir:`` link (git's worktree.useRelativePaths)
  left ``..`` segments in the main checkout path, so its slug carried extra
  dashes and named a directory Claude Code never writes.
* S144-T-1756: a path whose slug is longer than 200 characters is cut to 200
  and suffixed with ``-<base36 hash>`` by Claude Code; RC kept the whole slug.
* S144-T-1757: the JS regex runs over UTF-16 code units, so a character
  outside the Basic Multilingual Plane becomes TWO dashes (and counts twice
  toward the 200 limit and in the hash); RC mapped it to one.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from core import claude_project as cp

# Vectors produced by running Claude Code's HL / bX (quoted above) under node.
_LONG_POSIX = "/home/me/" + "Long Repo Name " * 15
_LONG_POSIX_SLUG = (
    "-home-me-" + "Long-Repo-Name-" * 12 + "Long-Repo-N" + "-mqvjhn")
_EMOJI = "\U0001F600"


def _linked_worktree(tmp_path: Path, link: str, name: str = "wt") -> Path:
    wt = tmp_path / name
    wt.mkdir()
    (wt / ".git").write_text(link, encoding="utf-8")
    return wt


# --------------------------------------------------------------------------
# S144-T-1755 relative gitdir
# --------------------------------------------------------------------------

def test_relative_gitdir_yields_a_normalized_main_checkout(tmp_path: Path) -> None:
    main = tmp_path / "main"
    (main / ".git" / "worktrees" / "wt").mkdir(parents=True)
    wt = _linked_worktree(tmp_path, "gitdir: ../main/.git/worktrees/wt\n")
    got = cp.main_checkout(wt)
    assert got == main
    assert ".." not in got.parts
    home = tmp_path / "home"
    assert cp.project_dir(wt, home) == home / ".claude" / "projects" / cp.project_slug(main)


def test_nested_relative_gitdir_like_git_writes_it(tmp_path: Path) -> None:
    # git 2.48+ worktree.useRelativePaths, worktree two levels below the main.
    main = tmp_path / "repo"
    (main / ".git" / "worktrees" / "lane").mkdir(parents=True)
    wt = main / ".claude" / "worktrees" / "lane"
    wt.mkdir(parents=True)
    (wt / ".git").write_text("gitdir: ../../../.git/worktrees/lane\n", encoding="utf-8")
    assert cp.main_checkout(wt) == main
    assert cp.project_slug(cp.main_checkout(wt)) == cp.project_slug(main)


def test_absolute_gitdir_result_is_unchanged(tmp_path: Path) -> None:
    main = tmp_path / "main"
    wt = _linked_worktree(tmp_path, f"gitdir: {main / '.git' / 'worktrees' / 'a'}\n")
    assert cp.main_checkout(wt) == main


# --------------------------------------------------------------------------
# S144-T-1756 the 200-character cap and hash suffix
# --------------------------------------------------------------------------

def test_long_slug_is_capped_and_hash_suffixed_like_claude_code() -> None:
    assert cp.project_slug(_LONG_POSIX) == _LONG_POSIX_SLUG


@pytest.mark.parametrize(
    "path, slug",
    [
        ("Z" * 200, "Z" * 200),                    # exactly at the cap: untouched
        ("Z" * 201, "Z" * 200 + "-dvfuje"),        # one past: cut + hash
    ],
)
def test_cap_boundary(path: str, slug: str) -> None:
    assert cp.project_slug(path) == slug


def test_hash_matches_the_js_int32_rolling_hash() -> None:
    # bX(_LONG_POSIX) under node: -1375397483 (negative: Math.abs before base36).
    assert cp._js_string_hash(_LONG_POSIX) == -1375397483
    assert cp._js_string_hash("") == 0
    assert cp._js_string_hash("a") == 97


@pytest.mark.parametrize("n, digits", [(0, "0"), (35, "z"), (36, "10"),
                                       (1375397483, "mqvjhn"), (2147483648, "zik0zk")])
def test_base36_matches_number_to_string_36(n: int, digits: str) -> None:
    assert cp._base36(n) == digits


def test_project_dir_uses_the_capped_slug(tmp_path: Path) -> None:
    # project_dir goes through Path, which spells the separator natively (a
    # backslash on Windows, as Claude Code's own cwd does), so the hash suffix
    # is platform-specific; the cap and the prefix are not.
    root = tmp_path / ("Long Repo Name " * 15).strip()
    home = tmp_path / "home"
    got = cp.project_dir(root, home)
    assert got.parent == home / ".claude" / "projects"
    assert got.name == cp.project_slug(root)
    assert len(got.name) > 200
    plain = "".join(c if c.isascii() and c.isalnum() else "-" for c in str(root))
    assert got.name == f"{plain[:200]}-{cp._base36(abs(cp._js_string_hash(str(root))))}"


# --------------------------------------------------------------------------
# S144-T-1757 UTF-16 code units
# --------------------------------------------------------------------------

def test_astral_character_maps_to_two_dashes() -> None:
    assert cp.project_slug("/tmp/caf\u00e9/" + _EMOJI + "x") == "-tmp-caf----x"


def test_astral_characters_count_twice_toward_the_cap() -> None:
    # 1 + 101 * 2 = 203 UTF-16 units: over the cap although only 102 code points.
    path = "/" + _EMOJI * 101
    assert cp.project_slug(path) == "-" * 200 + "-csymf6"


def test_lone_surrogate_never_raises() -> None:
    # Windows file names are UTF-16 and may carry an unpaired surrogate.
    assert cp.project_slug("a\ud800b") == "a-b"
    assert cp._js_string_hash("\ud800") == 0xD800


def test_slug_is_always_ascii_and_within_the_cap() -> None:
    for raw in (_LONG_POSIX, "/" + _EMOJI * 300, "x" * 5000, "\u00e9" * 400):
        out = cp.project_slug(raw)
        assert out.isascii()
        assert len(out) <= 200 + 1 + 7  # base36 of 2**31 is 6 digits; 7 is slack
