"""Shared internals for the ``coaches.adaptation_hint`` concern modules.

Acyclic foundation: this module imports nothing from the facade or any
concern submodule, so the dependency graph stays a DAG
(``_adaptation_common`` <- every concern module <- the facade).

Payload-boundary slice of the former monolithic
``coaches.adaptation_hint`` (AUTONOMOUS_AUDIT spec 4.C, 2026-05-18).
Holds the bits every concern needs: the supported-mode set, the per-mode
DB-path resolver, the threshold constants, the logger, and the
session-default timestamp helper.

``DB_DIR`` is the canonical default, but the test suite monkeypatches
``coaches.adaptation_hint.DB_DIR`` (round14/16/18/23/.../38). ``_db``
therefore resolves the directory off the *facade* at call time so that
contract is preserved post-split with zero test changes.

Contracts (s144 lane-8 audit, S144-T-2375..2378):

* ``_db`` never raises. A facade ``DB_DIR`` that is a ``str`` or an
  ``os.PathLike`` resolves like a Path; anything else (None, a number,
  bytes) is "no DB" (it raised TypeError at ``base / ...`` out of every
  caller). Only a regular file is a DB - a directory named
  ``<mode>.db`` is "no DB", not a path that ``sqlite3.connect`` fails on.
* ``_start_of_today_iso`` returns the UTC instant of the most recent
  local midnight, stamped "+00:00" - the same form every stored
  ``started_at`` carries (``game_ingest._parse_iso_or_now``), so a
  string compare against the mode DBs is an instant compare. It used to
  return local midnight with the local offset ("...T00:00:00-06:00"),
  which a string compare read as the WALL clock, so "today" admitted the
  previous evening's games on a UTC-minus box. The offset is the one in
  force AT midnight, not now, so a DST change day is not an hour off.
"""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

logger = logging.getLogger("coaches.adaptation_hint")

# coaches/_adaptation_common.py is one level under the project root -
# identical resolution to the pre-split coaches/adaptation_hint.py.
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
# RM-170: env-overridable so a test can point the mode DBs at a tmp dir.
# Default unchanged. All five modules that define this path read the SAME
# var, so an override cannot split schema-init from ingest.
DB_DIR = Path(os.environ.get("RC_PHASE3_DB_DIR") or (_PROJECT_ROOT / "data" / "db"))

from lib.modes import PHASE3_MODES as SUPPORTED_MODES

# How many top counter-matchups to surface.
_DEFAULT_TOP_COUNTERS = 3
# Matchup must have at least this sample size to be considered for a hint.
_MIN_SAMPLE = 5
# Only flag a matchup when it meaningfully deviates from baseline.
_MIN_ABSOLUTE_DELTA = 0.15


def _base_dir() -> Path | None:
    # The mode-DB directory: the facade's ``DB_DIR`` when it is imported.
    # A str or os.PathLike value is coerced to a Path; any other value
    # (None, a number, bytes, a PathLike whose ``__fspath__`` is not
    # text) is None.
    base = DB_DIR
    # The test suite does `monkeypatch.setattr(coaches.adaptation_hint,
    # "DB_DIR", tmp_path)` (and one direct `ah.DB_DIR = ...`). Resolve the
    # base directory off the already-imported facade at call time so that
    # patch contract still redirects every concern submodule. Never
    # imports anything here (sys.modules lookup only) - no circular-import
    # risk, no import-lock contention, and it never raises.
    _facade = sys.modules.get("coaches.adaptation_hint")
    if _facade is not None:
        base = getattr(_facade, "DB_DIR", DB_DIR)
    if isinstance(base, Path):
        return base
    if isinstance(base, (str, os.PathLike)):
        try:
            text = os.fspath(base)
        except TypeError:
            return None
        if isinstance(text, str):
            return Path(text)
    return None


def _db(mode: str) -> Path | None:
    """Return the mode's SQLite file when it exists as a regular file, else None."""
    if not isinstance(mode, str) or mode not in SUPPORTED_MODES:
        return None
    base = _base_dir()
    if base is None:
        return None
    # s185 C31b (CodeQL py/path-injection 127): ``mode`` can arrive from an
    # HTTP query (agents/_supervisor_http.py). The allow-list above already
    # refuses anything else; this is defence in depth in the form CodeQL
    # models as a sanitiser - a normalised path checked with startswith on
    # the normalised root plus a separator. abspath (not realpath) keeps
    # the returned path equal to ``base / f"{mode}.db"`` for every allowed
    # mode and an absolute base (no 8.3 or symlink expansion).
    # s187: a backslash or a colon is refused LEXICALLY on every OS. On
    # POSIX neither is a separator or a drive, so "..\\x" and "C:\\x" read
    # as plain relative names (Linux CI run 48458353952); on Windows
    # "C:aram" joins onto the DB dir's own drive. No real mode carries either.
    if any(c in mode for c in "\x00\\:"):
        return None
    root = os.path.abspath(base)
    prefix = root if root.endswith(os.sep) else root + os.sep
    candidate = os.path.abspath(os.path.join(root, f"{mode}.db"))
    if not candidate.startswith(prefix):
        return None
    p = Path(candidate)
    # is_file, not exists: a directory named <mode>.db is not a DB.
    # Path.is_file returns False on an OSError / ValueError (3.14).
    return p if p.is_file() else None


def _start_of_today_iso(now: datetime | None = None) -> str:
    """UTC instant of the most recent local midnight, ISO-8601 "+00:00" -
    the default ``since`` of session_summary / session_games and the
    CLI's ``--since today``."""
    # ``now`` (a test seam) is the local wall clock: naive means the OS
    # zone; an aware value keeps its own tzinfo, whose offset is taken AT
    # midnight (a fixed-offset tzinfo keeps that one offset).
    from datetime import datetime, timezone
    if now is None:
        now = datetime.now(timezone.utc).astimezone().replace(tzinfo=None)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if midnight.tzinfo is None:
        # The OS rules for the midnight wall clock, not now's offset.
        midnight = midnight.astimezone()
    return midnight.astimezone(timezone.utc).isoformat()
