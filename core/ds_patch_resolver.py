"""Shared fallback for the active Daemon Slayer patch when current.txt is unusable.

``data/daemon_slayer/current.txt`` names the active DS patch directory. Each
reader keeps its own current.txt read (they differ on encoding, BOM and line
handling, and their tests pin that), but when the file is missing or empty
they all fall back HERE instead of to a hard-coded patch string. Before
S144-Q-234 (S144-R-34 (e)) nine sites carried their own ``"16.11.1"`` /
``"16.12.1"`` literal, six to eleven patches behind the live one, and RM-716
(prune old DS patch folders) would have turned each of those into a read of a
deleted directory.

The fallback is the newest numeric patch directory under the DS data root
(numeric order, so ``16.10.1`` outranks ``16.9.1``), optionally only among
directories that hold a named file (``require=``), the pattern
``core/pickban_targets._newest_table_patch`` already used. Only a checkout
with NO numeric patch directory reaches ``LAST_RESORT_PATCH``, and such a
checkout has no patch data to read under any name.

``tests/test_ds_patch_fallback_resolver_s144q234.py`` guards the tree: no
patch-shaped literal in a fallback position outside this module.

Hardened by true-audit s144t549
(``tests/test_ds_patch_resolver_true_audit_s144t549.py``): a patch name is
ASCII digits with no leading zero, so it has exactly one spelling and two
directories never tie on one numeric key; ``require=`` must name one plain
file INSIDE the patch directory; ``fallback_patch(require=)`` still prefers
the newest patch directory of any kind before the last resort; ``patch_key``
refuses a non-patch name; an unopenable root answers None.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

# Project root: core/ -> <repo>
DS_DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"

# Reached only when the DS data root holds no numeric patch directory at all
# (a stripped checkout); the name then points at no data whatever it says.
LAST_RESORT_PATCH = "16.11.1"

# A patch directory name: two or three dot-separated small integers, ASCII
# digits only (``\d`` would admit Arabic-Indic or fullwidth digits, names the
# ``[0-9]`` readers in core/ops_panels and core/patch_impact call invalid) and
# no leading zero (``16.022.1`` would share ``16.22.1``'s key, and the tie
# would go to whichever directory the listing happened to name first).
_PART = r"(?:0|[1-9][0-9]{0,2})"
_PATCH_RE = re.compile(rf"{_PART}\.{_PART}(?:\.{_PART})?")

# Characters that make ``require`` something other than one file name inside
# the patch directory: separators, a drive / stream colon, NUL.
_REQUIRE_BAD = frozenset(("/", "\\", ":", "\x00"))


def is_patch_name(name: object) -> bool:
    """Return True when ``name`` is a patch directory name such as ``16.22.1``."""
    return isinstance(name, str) and _PATCH_RE.fullmatch(name) is not None


def patch_key(name: str) -> tuple[int, ...]:
    """Return the numeric sort key for a patch name (``16.10.1`` > ``16.9.1``).

    Raises:
        ValueError: ``name`` is not a patch name (``is_patch_name``); arbitrary
            dotted text is refused rather than keyed (``int(" 22")`` is 22).

    """
    if not is_patch_name(name):
        msg = f"not a patch name: {name!a:.40}"
        raise ValueError(msg)
    return tuple(int(part) for part in name.split("."))


def _check_require(require: str | None) -> str | None:
    """Return ``require`` when it names one plain file; raise otherwise.

    A path that escapes the patch directory (``../current.txt``, an absolute
    path) names the SAME file beside every patch directory, so every one of
    them would count as holding it.

    Raises:
        TypeError: ``require`` is neither a str nor None.
        ValueError: ``require`` is empty, ``.`` / ``..``, or holds a path
            separator, a drive / stream colon or a NUL.

    """
    if require is None:
        return None
    if not isinstance(require, str):
        msg = "require must be a file name (str) or None"
        raise TypeError(msg)
    if (require in {"", ".", ".."}
            or any(ch in _REQUIRE_BAD for ch in require)):
        msg = f"require must be one plain file name: {require!a:.60}"
        raise ValueError(msg)
    return require


def newest_patch(
    ds_dir: Optional[Path] = None, *, require: Optional[str] = None,
) -> Optional[str]:
    """Return the newest numeric patch directory under ``ds_dir``, or None.

    ``ds_dir`` defaults to ``DS_DATA_DIR`` (read at call time). With
    ``require`` (one plain file name, else ValueError / TypeError), only a
    directory holding that file counts. An unreadable, missing or unopenable
    (NUL in the path) root answers None.
    """
    require = _check_require(require)
    base = DS_DATA_DIR if ds_dir is None else Path(ds_dir)
    try:
        names = [p.name for p in base.iterdir()]
    except (OSError, ValueError):
        return None
    best: Optional[str] = None
    for name in names:
        if not is_patch_name(name):
            continue
        entry = base / name
        found = (entry / require).is_file() if require else entry.is_dir()
        if not found:
            continue
        if best is None or patch_key(name) > patch_key(best):
            best = name
    return best


def fallback_patch(
    ds_dir: Optional[Path] = None, *, require: Optional[str] = None,
) -> str:
    """Return the patch to use when current.txt is missing or empty.

    The newest numeric patch directory holding ``require`` (see
    ``newest_patch``), else the newest numeric patch directory of any kind,
    else ``LAST_RESORT_PATCH`` - so only a root with no numeric patch
    directory at all reaches the last resort.
    """
    return (newest_patch(ds_dir, require=require)
            or (newest_patch(ds_dir) if require is not None else None)
            or LAST_RESORT_PATCH)
