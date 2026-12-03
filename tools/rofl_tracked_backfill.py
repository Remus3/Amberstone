"""CLI to recover "Unknown / 0-0-0" match rows from local .rofl sidecars.

The offending rows are NOT missing - they exist in rewind_history.db with the
correct queue_id/game_mode (from Match-V5) but tracked_* NULL, so the dashboard
renders the operator's champion as "Unknown" and the KDA as "0-0-0". This tool
extracts the Layer-1 stats sidecars from the archived replays, then fills
matches.tracked_* on every existing NULL-tracked row whose sidecar carries an
operator account. queue_id/game_mode are never touched.

It is a thin wrapper over core.rofl_stats_backfill.backfill_tracked_summary; all
the join rules (file->row by match_id, player->operator by RIOT ID never puuid,
champion id never invented) live there.

Usage:
    python tools/rofl_tracked_backfill.py                 # dry-run (default)
    python tools/rofl_tracked_backfill.py --commit        # write the UPDATEs
    python tools/rofl_tracked_backfill.py --no-extract    # skip re-extraction
    python tools/rofl_tracked_backfill.py --archive DIR --db PATH

--dry-run is the DEFAULT: the DATABASE is not written unless --commit is passed.
The extraction step is not part of that promise: unless --no-extract is given
it writes missing stats sidecars into <archive>/stats (derived, idempotent
files; never the DB). --dry-run and --commit together are a usage error, and so
is an empty --db or --archive, which must never fall back to the live default.

Every printed line is 7-bit printable ASCII: match ids, champion names, file
names and failure reasons come from replay bytes RC did not author, so a
control character is escaped (it cannot forge an output line or reach the
terminal as an escape sequence) and a non-ASCII character is escaped (a cp1252
stdout cannot raise after the commit has already landed).

Exit codes: 0 success (dry-run or committed); 1 db absent, or a sqlite / OS
error (one ERROR line on stderr, no traceback); 2 a usage error (argparse)
OR a run that completed but dropped input - an unusable sidecar or a replay
that failed to extract - which is named in the output.
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import rofl_archive  # noqa: E402
from core import rofl_stats_backfill  # noqa: E402

_DEFAULT_DB = Path(__file__).resolve().parent.parent / "data" / "rewind_history.db"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DROPPED_INPUT = 2


def _ascii(text) -> str:
    """Return *text* as 7-bit printable ASCII, escaping everything else.

    Printable ASCII (0x20-0x7E) passes through unchanged, so a Windows path
    keeps its backslashes; every other character becomes a Python-style
    escape (\\x1b, \\n, \\u2019, ...).
    """
    out = []
    for ch in str(text):
        code = ord(ch)
        if 0x20 <= code < 0x7F:
            out.append(ch)
        elif code <= 0xFF:
            out.append(f"\\x{code:02x}")
        elif code <= 0xFFFF:
            out.append(f"\\u{code:04x}")
        else:
            out.append(f"\\U{code:08x}")
    return "".join(out)


def _say(text, *, err: bool = False) -> None:
    """Print one sanitized line to stdout (or stderr)."""
    print(_ascii(text), file=sys.stderr if err else sys.stdout)


def _non_blank_path(value: str) -> Path:
    """argparse type: a path that is not empty or whitespace-only.

    A blank value (an unset shell variable, say) must be a usage error, never a
    silent fall back to the live default database or archive.
    """
    if not value.strip():
        raise argparse.ArgumentTypeError("must not be empty")
    return Path(value)


def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Backfill tracked_* on Unknown/0-0-0 rows from .rofl sidecars."
    )
    ap.add_argument("--archive", default=None, type=_non_blank_path,
                    help="archive dir holding the .rofl files + stats/ sidecars")
    ap.add_argument("--db", default=None, type=_non_blank_path,
                    help="rewind_history.db path")
    ap.add_argument("--no-extract", action="store_true",
                    help="do not (re-)extract sidecars first; use what is on disk")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--commit", action="store_true",
                      help="write the UPDATEs (default is a dry-run that "
                           "writes nothing to the DB)")
    mode.add_argument("--dry-run", action="store_true",
                      help="explicit dry-run; the default already is one")
    return ap


def _run(args) -> int:
    archive = args.archive if args.archive is not None else rofl_archive.default_archive_dir()
    db_path = args.db if args.db is not None else _DEFAULT_DB
    stats_dir = archive / "stats"

    if not db_path.is_file():
        _say(f"db absent: {db_path}", err=True)
        return EXIT_ERROR

    extract_failed: list = []
    if not args.no_extract:
        ex = rofl_archive.extract_archive(archive)
        extract_failed = list(ex.failed)
        _say(f"extract: extracted={len(ex.extracted)} skipped={len(ex.skipped)} "
             f"failed={len(extract_failed)} -> {stats_dir}")
        # A replay that cannot be extracted is dropped input, exactly like an
        # unusable sidecar: say which, and do not exit 0.
        for match_id in extract_failed:
            _say(f"  ! replay failed to extract {match_id}")

    if not stats_dir.is_dir():
        _say(f"no sidecars to read: {stats_dir}")
        return EXIT_DROPPED_INPUT if extract_failed else EXIT_OK

    sidecars = sorted(stats_dir.glob("*.json"))
    _say(f"sidecars: {len(sidecars)} under {stats_dir}")

    dry_run = not args.commit
    report = rofl_stats_backfill.backfill_tracked_summary(
        db_path, sidecars, dry_run=dry_run
    )

    mode = "DRY-RUN (nothing written; pass --commit to write)" if dry_run else "COMMITTED"
    _say(f"mode: {mode}")
    _say(f"updated={len(report['updated'])} "
         f"skipped_no_operator={len(report['skipped_no_operator'])} "
         f"skipped_already_filled={len(report['skipped_already_filled'])} "
         f"net_new={len(report['net_new'])} "
         f"unresolved_champions={len(report['unresolved_champions'])} "
         f"failed={len(report['failed'])}")
    for match_id in report["updated"]:
        _say(f"  v {match_id}")
    for entry in report["unresolved_champions"]:
        _say(f"  ? unresolved champion {entry}")
    for match_id in report["net_new"]:
        _say(f"  + net-new (not in DB; use the INSERT path) {match_id}")
    # An unreadable sidecar is skipped rather than raised, so it has to be
    # SAID: a silent skip would be a worse failure than the crash it replaced.
    for path, reason in report["failed"]:
        _say(f"  ! unusable sidecar {Path(path).name}: {reason}")
    if report["failed"] or extract_failed:
        return EXIT_DROPPED_INPUT
    return EXIT_OK


def main(argv=None) -> int:
    args = _build_parser().parse_args(argv)
    try:
        return _run(args)
    except (sqlite3.Error, OSError) as exc:
        # The expected environmental failures: a file at --db that is not a
        # database, a locked DB, an unreadable archive. backfill_tracked_summary
        # closes its connection in a finally and commits only at its end, so a
        # failure inside it writes nothing. Anything else is a bug and raises.
        _say(f"ERROR: {type(exc).__name__}: {exc}", err=True)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
