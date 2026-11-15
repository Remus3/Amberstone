"""Claude Code's per-project directory for THIS checkout, resolved at run time.

Claude Code keeps a project's transcripts and memory under
``<home>/.claude/projects/<slug>``. The slug is Claude Code's own rule, read
from the installed CLI build (2026-11-13) and mirrored here exactly:

* every UTF-16 code unit of the absolute path outside ``[A-Za-z0-9]`` becomes
  ``-`` (the JS regex runs per code unit, so a character outside the Basic
  Multilingual Plane, an emoji say, becomes TWO dashes);
* a slug longer than 200 units is cut to 200 and suffixed with ``-`` plus the
  base-36 absolute value of a 32-bit rolling hash (``h = h*31 + unit``,
  wrapped to a signed int32) taken over the ORIGINAL path's code units.

Baking a slug literal into a tracked file publishes the machine's checkout
path, and it goes stale the day the checkout moves (it did: the C: -> E: move
left three readers pointing at a slug that no longer received writes).

A linked worktree resolves to its MAIN checkout, because the memory and the
operator's transcripts live under the main checkout's slug, not under the
throwaway worktree path an agent happens to run from. A relative ``gitdir:``
link (git's ``worktree.useRelativePaths``) is joined to the worktree and its
``..`` segments collapsed lexically, so the slug never carries them.

Pure helpers, stdlib only, no I/O beyond reading one ``.git`` link file.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional, Union

PathLike = Union[str, Path]

REPO_ROOT = Path(__file__).resolve().parent.parent

# Claude Code's cap on a sanitized project name before it hashes the rest.
_MAX_SLUG = 200
_BASE36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _utf16_units(text: str) -> list[int]:
    """``text`` as JavaScript sees it: UTF-16 code units.

    ``surrogatepass`` keeps a lone surrogate (legal in a Windows file name) as
    the one unit JS would hold, instead of raising.
    """
    data = text.encode("utf-16-le", "surrogatepass")
    return [int.from_bytes(data[i:i + 2], "little") for i in range(0, len(data), 2)]


def _is_ascii_alnum(unit: int) -> bool:
    return 48 <= unit <= 57 or 65 <= unit <= 90 or 97 <= unit <= 122


def _js_string_hash(text: str) -> int:
    """Claude Code's ``(h << 5) - h + charCodeAt(i) | 0`` over ``text``, as a signed int32."""
    h = 0
    for unit in _utf16_units(text):
        h = (h * 31 + unit) & 0xFFFFFFFF
    return h - 0x100000000 if h >= 0x80000000 else h


def _base36(n: int) -> str:
    """``Number.prototype.toString(36)`` for a non-negative integer."""
    if n < 0:
        raise ValueError("base36 of a negative number")
    digits = []
    while True:
        n, rem = divmod(n, 36)
        digits.append(_BASE36[rem])
        if n == 0:
            return "".join(reversed(digits))


def project_slug(path: PathLike) -> str:
    """Claude Code's directory name for a project rooted at ``path``."""
    text = str(path)
    slug = "".join(chr(u) if _is_ascii_alnum(u) else "-" for u in _utf16_units(text))
    if len(slug) <= _MAX_SLUG:
        return slug
    return f"{slug[:_MAX_SLUG]}-{_base36(abs(_js_string_hash(text)))}"


def main_checkout(root: Optional[PathLike] = None) -> Path:
    """The main working tree for ``root`` (default: this checkout).

    A linked worktree has a ``.git`` FILE reading ``gitdir: <main>/.git/worktrees/<name>``
    (absolute, or relative to the worktree); anything else (a main checkout,
    an unreadable or unexpected link) is returned unchanged. Never raises:
    every caller resolves at import time with no handler of its own
    (``DEFAULT_TRANSCRIPT_DIR`` in dashboard/routes_loop_monitor.py, the
    ``_claude_project_dir`` import of tools/drift_guard.py, ``MEMDIR`` in
    tools/perseus_sync.py) or as a config default (the ``transcript_dir``
    default in ops/loop/loop_controller.py).
    """
    base = Path(root) if root is not None else REPO_ROOT
    dotgit = base / ".git"
    if not dotgit.is_file():
        return base
    try:
        line = dotgit.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        # Git writes the link as UTF-8. A link that cannot be read, or that is
        # not UTF-8, is an unreadable link: this checkout stands for itself.
        return base
    if not line.startswith("gitdir:"):
        return base
    target = line[len("gitdir:"):].strip()
    if not target:
        return base
    gitdir = Path(target)
    if not gitdir.is_absolute():
        # Lexical, not resolve(): no filesystem I/O, and a relative link's
        # ".." must not survive into the slug (it would name a directory
        # Claude Code never writes).
        gitdir = Path(os.path.normpath(base / gitdir))
    if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
        return gitdir.parent.parent.parent
    return base


def project_dir(root: Optional[PathLike] = None, home: Optional[PathLike] = None) -> Path:
    """``<home>/.claude/projects/<slug of the main checkout>``."""
    home_dir = Path(home) if home is not None else Path.home()
    return home_dir / ".claude" / "projects" / project_slug(main_checkout(root))
