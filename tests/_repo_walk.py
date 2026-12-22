"""Shared repo-root enumeration for tests/ guards that sweep the whole tree.

Why this module exists
----------------------
Ten guards under ``tests/`` walk the REPO ROOT rather than a subdirectory, and
each one grew its own skip set by hand. Measured 2026-09-07 the sets disagree:
four of the ten skip ``_archive``/``.git``/``node_modules`` but NOT ``.claude``,
and none of those four skip ``python-embed`` (1842 .py files on disk, ZERO of
them tracked) or ``moon_sync_inbox`` (51 .py files, gitignored, sibling-repo
mail). A guard whose needle happens not to appear in vendored bytes is green by
luck, not by construction - and the day a worktree, an embedded interpreter or
an inbound payload does carry the needle, the guard fires on code the repo does
not own.

Ground truth for "what is a worktree here", probed rather than assumed
---------------------------------------------------------------------
``git worktree list`` puts every live lane worktree OUTSIDE the checkout, under
``C:/example-worktrees/rc-lane-<name>`` (plus ``C:/example-worktrees/rm343-base``), so the
common case does NOT nest. But ``.claude/worktrees/`` exists in the repo root
(empty at probe time) and is the in-tree convention, and
``moon_sync_inbox/from-CS-verbatim/.claude`` is a nested sibling-repo payload.
Both nest, so both are excluded by segment name here.

Relative, never absolute
------------------------
Segment matching runs against the path RELATIVE to ``root``. Matching absolute
parts is a live trap: when the checkout ITSELF lives under
``.claude/worktrees/<id>/`` every file has ``.claude`` in ``p.parts`` and the
walker returns nothing - which reads exactly like a clean tree. The comment above the
``_repo_walk.repo_files`` call in ``tests/test_target_state_caller_p1l4.py`` records
that same trap.

Empty is never clean
--------------------
An empty enumeration and a spotless repo produce the identical verdict in every
guard that consumes this module, so the walker refuses to be silently vacuous:
``self_check()`` proves it still reaches known files, and
``tests/test_repo_walk.py`` runs it. Call ``self_check()`` from any guard that
wants the proof inline.

Tracked-set primary, directory skips as backstop
------------------------------------------------
``git ls-files`` is the authority - "not tracked by git" already removes
``python-embed``, ``moon_sync_inbox``, ``_scratch``, ``__pycache__``, every
nested worktree's ignored files and most build output. The explicit
``EXCLUDED_DIRS`` set is kept anyway so the walker still behaves sanely when git
is absent, the checkout is not a work tree, or the call fails - see
``tracked_relpaths()``, which returns ``None`` rather than an empty set on
failure so a git error can never masquerade as "nothing is tracked".

Scoped, never rglob-then-filter
-------------------------------
The first version did ``base.rglob(pattern)`` and post-filtered every hit.
``rglob`` never prunes, so each call descended every excluded tree on disk
before throwing the hits away - measured 2026-09-19 on Legion at 22500
``os.scandir`` calls and 5.08 s per call for 2479 yielded files, 16760 of those
calls under ``.claude/worktrees`` (40 agent worktrees) and 1008 under
``ops/runtime/responder_export``. Sixteen guards paid that per call. Now the
tracked path iterates the INDEX and stats each entry (no directory is
enumerated at all), and the git-absent path is an ``os.walk`` that prunes
``EXCLUDED_DIRS`` at directory level. ``tests/test_repo_walk.py`` records
``os.scandir`` during both walks to prove neither enters a scratch tree, and
checks the tracked path equals ``{index and on disk and not excluded}``.

Answers remembered inside one run, and when they are thrown away
---------------------------------------------------------------
``Path.resolve`` opens the file, so it costs about 0.3 ms on Windows, and the
census guards ask for the same few thousand files about six million times in one
whole run. ``relative_posix`` and ``repo_files`` therefore remember answers, for
this checkout only: the root is compared as exact text with ``REPO_ROOT``, so a
temporary root, another worktree or a relative path is always worked out afresh.

- Only short strings and the file list are kept, never the text or the syntax
  tree of a file.
- ``relative_posix`` remembers a path only when resolving it gave back the same
  text, so a link, another letter case, a short 8.3 name or a ``..`` is never
  remembered.
- Each answer is stored with a stamp (identity and change time) of every
  directory from the root down to the file, and the stamps are read again on
  every call. Creating, deleting, renaming or relinking an entry changes the
  stamp of the directory that holds it, so the old answer is dropped. The change
  time is a clock with a coarse tick, so nothing is remembered while a directory
  changed less than ``_SETTLE_NS`` ago.
- Not seen: a change after which somebody sets the directory's time back.
"""

from __future__ import annotations

import fnmatch
import os
import stat
import subprocess
import time
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator, NamedTuple, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent

# Path SEGMENT names, matched against the path relative to the walk root.
EXCLUDED_DIRS = frozenset({
    # version control + agent scaffolding
    ".git",
    ".claude",
    "worktrees",
    "rc-worktrees",
    # dated / archived artifacts (docs/_archive and any sibling _archive)
    "_archive",
    # third-party and vendored trees
    "node_modules",
    "python-embed",
    "moon_sync_inbox",
    # caches and virtualenvs
    "__pycache__",
    ".venv",
    "venv",
    ".pytest_cache",
    ".ruff_cache",
    # runtime exports: the inbox responder writes a full COPY OF THE REPO to
    # ops/runtime/responder_export/<sha>/, gitignored and untracked. The
    # tracked-set filter already removes it, so this entry only matters on the
    # fallback path (git absent or the index read failing) - which is exactly
    # the path RM-394's five red guards were on. One entry here, in the one
    # shared list, is the alternative to five per-guard hand-lists.
    "responder_export",
    # scratch + build output
    "_scratch",
    "build",
    "dist",
})


def is_excluded(rel: Path | str) -> bool:
    """True when a repo-relative path sits under an excluded directory.

    ``rel`` must be RELATIVE to the walk root; passing an absolute path is the
    trap described in this module's docstring.
    """
    parts = Path(rel).parts if not isinstance(rel, str) else tuple(
        rel.replace("\\", "/").split("/"))
    return any(part in EXCLUDED_DIRS for part in parts)


@lru_cache(maxsize=8)
def tracked_relpaths(root: str = "") -> Optional[frozenset[str]]:
    """Every path in the git INDEX for ``root``, as forward-slash relatives.

    Returns ``None`` - not an empty set - when git is unavailable or the call
    fails. Callers must treat ``None`` as "no tracked filter available" and fall
    back to the directory skips; an empty frozenset would filter EVERYTHING out
    and present as a clean tree.
    """
    base = Path(root) if root else REPO_ROOT
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=str(base),
            capture_output=True,
            encoding=None,
            timeout=120,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.decode("utf-8", errors="replace")
    entries = {part for part in raw.split("\0") if part}
    if not entries:
        return None
    return frozenset(entries)


def _name_matches(name: str, pattern: str) -> bool:
    """Basename glob match with the platform's case rule.

    ``fnmatch.fnmatch`` normcases both sides, so it is case-insensitive on
    Windows and case-sensitive on POSIX - the same default ``Path.rglob`` used
    before the walk was scoped, which keeps the yielded set identical.
    """
    return fnmatch.fnmatch(name, pattern)


def _walk_pruned(base: Path) -> Iterator[tuple[Path, str]]:
    """Every regular file under ``base`` as ``(dir, name)``, never entering an
    excluded directory. Symlinked directories are listed but not followed, and
    unreadable directories are skipped - both match the rglob defaults.
    """
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in EXCLUDED_DIRS]
        here = Path(dirpath)
        for name in filenames:
            yield here, name


def iter_repo_files(
    root: Path | str = REPO_ROOT,
    patterns: Iterable[str] = ("*.py",),
    tracked_only: bool = True,
) -> Iterator[Path]:
    """Yield absolute paths under ``root`` matching any of ``patterns``.

    Excludes ``EXCLUDED_DIRS`` always, and untracked files when ``tracked_only``
    and the git index is readable. Order is stable (sorted per pattern) and no
    path is yielded twice even when two patterns overlap.

    Excluded directories are never DESCENDED: with a readable index the index
    itself is the candidate list and no directory is enumerated at all; without
    one, ``os.walk`` prunes at directory level. ``patterns`` are basename globs
    (``*.py``, ``test_*.py``), as every consumer passes.
    """
    patterns = tuple(patterns)
    for pattern in patterns:
        # Basename globs only. A pattern with a directory component or `**`
        # would match NOTHING against a basename and yield an empty walk that
        # reads as clean - the exact vacuity this module exists to prevent.
        if "/" in pattern or "\\" in pattern or "**" in pattern:
            raise ValueError(
                f"iter_repo_files takes basename globs only, got {pattern!r}"
            )
    base = Path(root).resolve()
    tracked = tracked_relpaths(str(base)) if tracked_only else None
    if tracked is not None:
        candidates: list[Path] = [
            base / rel for rel in tracked if not is_excluded(rel)
        ]
    else:
        candidates = [
            here / name for here, name in _walk_pruned(base)
            if not is_excluded((here / name).relative_to(base))
        ]
    seen: set[Path] = set()
    for pattern in patterns:
        matches = sorted(p for p in candidates if _name_matches(p.name, pattern))
        for path in matches:
            if path in seen or not path.is_file():
                continue
            seen.add(path)
            yield path


def repo_files(
    root: Path | str = REPO_ROOT,
    patterns: Iterable[str] = ("*.py",),
    tracked_only: bool = True,
) -> list[Path]:
    """``iter_repo_files`` as a sorted list (a new list on every call)."""
    patterns = tuple(patterns)
    if not tracked_only or str(root) != _ROOT_TEXT:
        return sorted(iter_repo_files(root, patterns, tracked_only))
    # The index is read once per run by `tracked_relpaths` itself; keeping the
    # object here means a cleared or replaced index drops the list too.
    tracked = tracked_relpaths(_ROOT_TEXT)
    known = _LISTINGS.get(patterns)
    if (known is not None and known.tracked is tracked
            and known.excluded is EXCLUDED_DIRS
            and _stamps(known.dirs) == known.stamps):
        return list(known.files)
    _LISTINGS.pop(patterns, None)
    if tracked is None:
        return sorted(iter_repo_files(root, patterns, tracked_only))
    dirs = _dirs_of(rel for rel in tracked if not is_excluded(rel) and any(
        _name_matches(rel.rsplit("/", 1)[-1], pattern) for pattern in patterns))
    now = time.time_ns()
    stamps = _stamps(dirs)
    files = sorted(iter_repo_files(root, patterns, tracked_only))
    # A link can lose its target without its own directory changing.
    if _settled(stamps, now) and not any(p.is_symlink() for p in files):
        _LISTINGS[patterns] = _Listing(
            tracked, EXCLUDED_DIRS, dirs, stamps, tuple(files))
    return files


def relative_posix(path: Path | str, root: Path | str = REPO_ROOT) -> str:
    """Forward-slash repo-relative path, for offender messages.

    Raises ``ValueError`` when the resolved path is outside the resolved root.
    """
    text = str(path)
    if str(root) != _ROOT_TEXT or not text.startswith(_ROOT_PREFIX):
        return _resolve_relative(path, root)
    folder, _, name = text.rpartition(os.sep)
    known = _FOLDERS.get(folder)
    if known is not None:
        if _stamps(known.dirs) == known.stamps:
            answer = known.answers.get(name)
            if answer is not None:
                return answer
        else:
            del _FOLDERS[folder]
            known = None
    if known is None:
        dirs = _dirs_of([text[len(_ROOT_PREFIX):].replace(os.sep, "/")])
        now = time.time_ns()
        stamps = _stamps(dirs)
        known = _Folder(dirs, stamps, {})
        if None not in stamps and _settled(stamps, now):
            _FOLDERS[folder] = known
    answer = _resolve_relative(path, root)
    if _ROOT_PREFIX + answer.replace("/", os.sep) == text:
        known.answers[name] = answer
    return answer


def _resolve_relative(path: Path | str, root: Path | str) -> str:
    return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()


# --- answers remembered for REPO_ROOT (rules: module docstring) ---------------

_ROOT_TEXT = str(REPO_ROOT)
_ROOT_PREFIX = _ROOT_TEXT.rstrip(os.sep) + os.sep
# Longer than the coarsest directory clock in use (FAT: 2 s).
_SETTLE_NS = 3_000_000_000

# (device, inode, change time, metadata time); None when it is not a directory.
_Stamp = Optional[tuple[int, int, int, int]]


class _Listing(NamedTuple):
    tracked: frozenset[str]
    excluded: frozenset[str]
    dirs: tuple[Path, ...]
    stamps: tuple[_Stamp, ...]
    files: tuple[Path, ...]


class _Folder(NamedTuple):
    dirs: tuple[Path, ...]
    stamps: tuple[_Stamp, ...]
    answers: dict[str, str]


_LISTINGS: dict[tuple[str, ...], _Listing] = {}
_FOLDERS: dict[str, _Folder] = {}


def _stamp(folder: Path) -> _Stamp:
    try:
        st = folder.stat()
    except OSError:
        return None
    if not stat.S_ISDIR(st.st_mode):
        return None
    return st.st_dev, st.st_ino, st.st_mtime_ns, st.st_ctime_ns


def _stamps(dirs: Iterable[Path]) -> tuple[_Stamp, ...]:
    return tuple([_stamp(d) for d in dirs])


def _settled(stamps: Iterable[_Stamp], now: int) -> bool:
    return all(st is None or max(st[2], st[3]) < now - _SETTLE_NS for st in stamps)


def _dirs_of(rels: Iterable[str]) -> tuple[Path, ...]:
    """The root and every directory on the way to each repo-relative path."""
    found = {""}
    for rel in rels:
        folder = rel.rpartition("/")[0]
        while folder not in found:
            found.add(folder)
            folder = folder.rpartition("/")[0]
    return tuple(Path(_ROOT_PREFIX + folder) for folder in sorted(found))


# Files every healthy checkout carries, used to prove the walker is not vacuous.
# Long-lived TRACKED paths only: a file that is merely on disk (a brand-new,
# unstaged module - this one included, until it is committed) is invisible to
# `git ls-files` and would make the anchor check fail for the wrong reason.
_ANCHORS = (
    "web_dashboard.py",
    "conftest.py",
    "core/build_order.py",
)


def self_check(root: Path | str = REPO_ROOT) -> None:
    """Raise unless the walker actually reaches known files.

    An empty listing and a clean tree are the same output to every consumer, so
    this is the whole reason the module exists. Guards may call it directly;
    ``tests/test_repo_walk.py`` calls it too.
    """
    base = Path(root).resolve()
    found = {relative_posix(p, base) for p in iter_repo_files(base, ("*.py",))}
    if len(found) < 100:
        raise AssertionError(
            "tests/_repo_walk enumeration collapsed: only "
            f"{len(found)} tracked .py under {base}. A vacuous walker makes "
            "every consuming guard pass for the wrong reason - fix the walker, "
            "do not relax this bound."
        )
    missing = [a for a in _ANCHORS if a not in found]
    if missing:
        raise AssertionError(
            "tests/_repo_walk enumeration is missing anchor file(s) "
            f"{missing} under {base}. Either EXCLUDED_DIRS grew too broad or "
            "the git index read failed open."
        )
