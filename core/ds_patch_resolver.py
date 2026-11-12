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

# A patch directory name: two or three dot-separated small integers.
_PATCH_RE = re.compile(r"\d{1,3}\.\d{1,3}(?:\.\d{1,3})?")


def is_patch_name(name: object) -> bool:
    """Return True when ``name`` is a patch directory name such as ``16.22.1``."""
    return isinstance(name, str) and _PATCH_RE.fullmatch(name) is not None


def patch_key(name: str) -> tuple[int, ...]:
    """Return the numeric sort key for a patch name (``16.10.1`` > ``16.9.1``)."""
    return tuple(int(part) for part in name.split("."))


def newest_patch(
    ds_dir: Optional[Path] = None, *, require: Optional[str] = None,
) -> Optional[str]:
    """Return the newest numeric patch directory under ``ds_dir``, or None.

    ``ds_dir`` defaults to ``DS_DATA_DIR`` (read at call time). With
    ``require``, only a directory holding that file counts. An unreadable or
    missing root answers None.
    """
    base = DS_DATA_DIR if ds_dir is None else Path(ds_dir)
    try:
        names = [p.name for p in base.iterdir()]
    except OSError:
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

    The newest numeric patch directory (see ``newest_patch``), else
    ``LAST_RESORT_PATCH``.
    """
    return newest_patch(ds_dir, require=require) or LAST_RESORT_PATCH
