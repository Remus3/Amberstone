"""Shared staleness check for caches of Daemon Slayer patch data.

Many RC modules read a file under ``data/daemon_slayer/<patch>/`` (the patch
``current.txt`` names), cache the parsed result in a module global and keep
it. ``tools/daemon_slayer_extract.py`` rewrites ``current.txt`` from another
process, so a cache filled once and kept for the process lifetime serves the
old patch's data until RC restarts (S144-R-34 (f), S144-Q-235, S144-Q-236).

A loader that adopts this records ``(patch, obj)`` when it builds its cache
and asks ``still_current`` before serving it. The cache stays in the loader's
own module global (tests inject and inspect it there); the record pairs the
patch with the object's identity, so an object assigned from outside the
loader is served as set. A loader sets its global and its record together,
under its own lock where it has one, so a concurrent build cannot leave the
record naming an object the global no longer holds.

ASCII only - use " - " for a clause break (repo hard rule).
"""
from __future__ import annotations

from typing import Callable, Optional

# (patch the object was built from, the object built)
Built = Optional[tuple[str, object]]


def still_current(
    cached: object,
    built: Built,
    read_patch: Callable[[], Optional[str]],
) -> bool:
    """Return True when ``cached`` may be served without a rebuild.

    ``built`` is the ``(patch, object)`` pair the loader recorded at its last
    build, or None. ``cached`` is served when it is not the object the loader
    built (an object assigned from outside, the test seam; the pointer is not
    read then), when ``read_patch()`` names the patch it was built from, or
    when the pointer cannot be read (``read_patch`` answers None or a blank,
    or raises OSError / ValueError): a broken pointer never blanks a working
    cache. Only an object this loader built from another patch is stale, and
    a None ``cached`` is never current.
    """
    if cached is None:
        return False
    if built is None or built[1] is not cached:
        return True
    try:
        patch = read_patch()
    except (OSError, ValueError):
        return True
    if not patch:
        return True
    return patch == built[0]
