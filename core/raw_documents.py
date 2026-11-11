"""RM-611 (X-11, external reference E): retained raw League documents.

The post-game collector (lcu/lcu_postgame_collector.py) already fetches three
documents per game - the end-of-game stats block, the match-history game
entry (fallback path) and the LCU timeline - and used to discard each one
after parsing. This module keeps them, gzipped, so a display field that turns
out to be wrongly extracted is fixed by re-running a versioned extractor over
the retained bytes instead of by a hand-written backfill.

Storage: one additive table ``raw_documents`` in the DB the collector already
writes (data/postgame_stats.db, gitignored by ``**/*.db``). Raw documents
name nine other players, so they never leave that gitignored path.

One row per (match_id, kind). The first REAL capture wins: a finished game's
documents do not change, and keeping the first copy makes a repeat capture
(history fallback after an EOG save, a re-trigger) a no-op. An empty capture
(``{}`` / ``[]``) is not a capture - it writes nothing - and a row that holds
an empty, null, scalar or undecodable body (written before S144-T-839, or damaged on
disk) is replaced by the next real capture, so a bad first copy can never
lock the real document out.

Every function takes the match id the same way (a non-empty text id,
whitespace-stripped, or a positive int) and refuses an unknown kind, so a
caller cannot write a row under one spelling and miss it under another.
"""
from __future__ import annotations

import gzip
import json
import sqlite3
import time
import zlib
from typing import Any

KINDS = ("eog", "match", "timeline")

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS raw_documents (
    match_id    TEXT NOT NULL,
    kind        TEXT NOT NULL,
    fetched_at  TEXT NOT NULL,
    body        BLOB NOT NULL,
    PRIMARY KEY (match_id, kind)
)
"""


class RawDocumentError(ValueError):
    """A stored body that is not gzipped UTF-8 JSON (S144-T-842)."""


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.execute(SCHEMA_SQL)


def _norm_match_id(match_id: Any) -> str:
    """The one spelling of a match id every function keys on (S144-T-840/841).

    Text is stripped; an int must be positive. A bool, float, bytes or any
    other type is refused rather than stringified into a second key for the
    same game ("4242.0" beside "4242").
    """
    if isinstance(match_id, bool):
        raise ValueError("raw_documents: match_id must be text or an int,"
                         " not bool")
    if isinstance(match_id, int):
        if match_id <= 0:
            raise ValueError("raw_documents: match_id must be positive")
        return str(match_id)
    if not isinstance(match_id, str):
        raise ValueError("raw_documents: match_id must be text or an int,"
                         f" not {type(match_id).__name__}")
    match_id = match_id.strip()
    if not match_id:
        raise ValueError("raw_documents: empty match_id")
    return match_id


def _check_kind(kind: Any) -> str:
    if not isinstance(kind, str) or kind not in KINDS:
        raise ValueError(f"raw_documents: unknown kind {kind!r}")
    return kind


def encode(doc: Any) -> bytes:
    """Compact JSON, gzip with mtime=0 so equal documents give equal bytes."""
    raw = json.dumps(doc, separators=(",", ":"), sort_keys=True,
                     default=str).encode("utf-8")
    return gzip.compress(raw, mtime=0)


def decode(body: Any) -> Any:
    """Inverse of ``encode``. A body that is not gzipped UTF-8 JSON raises
    ``RawDocumentError`` (a ValueError) chained to the underlying cause."""
    if not isinstance(body, (bytes, bytearray, memoryview)):
        # Refused before bytes(): bytes(n) of an int body allocates n bytes.
        raise RawDocumentError(
            "raw_documents: undecodable body (TypeError)") from TypeError(
                f"body is {type(body).__name__}, not bytes")
    try:
        return json.loads(gzip.decompress(bytes(body)).decode("utf-8"))
    except (OSError, EOFError, zlib.error, ValueError, TypeError) as exc:
        raise RawDocumentError(
            f"raw_documents: undecodable body ({type(exc).__name__})"
        ) from exc


def _is_replaceable(body: Any) -> bool:
    """True when a stored body is not a real capture: corrupt, or anything
    but a non-empty JSON object or array (empty, null, a bare scalar)."""
    try:
        held = decode(body)
    except RawDocumentError:
        return True
    return not (isinstance(held, (dict, list)) and held)


def store(conn: sqlite3.Connection, match_id: Any, kind: str, doc: Any,
          fetched_at: str | None = None) -> bool:
    """Insert one document. Returns True when a row was written (a new row,
    or a real capture replacing an empty / null / corrupt one), False when an
    empty document was offered or a real copy was already held. A ``doc``
    that is not a JSON object or array raises ValueError. The caller
    commits."""
    match_id = _norm_match_id(match_id)
    kind = _check_kind(kind)
    if not isinstance(doc, (dict, list)):
        raise ValueError("raw_documents: document must be a JSON object or"
                         f" array, not {type(doc).__name__}")
    if not doc:
        return False
    if fetched_at is None:
        fetched_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    elif not isinstance(fetched_at, str):
        raise ValueError("raw_documents: fetched_at must be text")
    body = sqlite3.Binary(encode(doc))
    cur = conn.execute(
        "INSERT OR IGNORE INTO raw_documents (match_id, kind, fetched_at, body)"
        " VALUES (?,?,?,?)",
        (match_id, kind, fetched_at, body))
    if cur.rowcount == 1:
        return True
    row = conn.execute(
        "SELECT body FROM raw_documents WHERE match_id=? AND kind=?",
        (match_id, kind)).fetchone()
    if row is None or not _is_replaceable(row[0]):
        return False
    # Compare-and-swap on the held bytes: a concurrent writer that already
    # replaced the bad row wins, and this call reports nothing written.
    cur = conn.execute(
        "UPDATE raw_documents SET fetched_at=?, body=?"
        " WHERE match_id=? AND kind=? AND body=?",
        (fetched_at, body, match_id, kind, row[0]))
    return cur.rowcount == 1


def load(conn: sqlite3.Connection, match_id: Any, kind: str) -> Any | None:
    """The held document, or None when no row exists. A corrupt body raises
    ``RawDocumentError``."""
    row = conn.execute(
        "SELECT body FROM raw_documents WHERE match_id=? AND kind=?",
        (_norm_match_id(match_id), _check_kind(kind))).fetchone()
    return decode(row[0]) if row else None


def kinds_for(conn: sqlite3.Connection, match_id: Any) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT kind FROM raw_documents WHERE match_id=? ORDER BY kind",
        (_norm_match_id(match_id),))]
