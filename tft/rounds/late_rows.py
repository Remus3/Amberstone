"""Bring over the rows an older build wrote to its store after that was moved (RM-2269)."""
# tft/rounds/location.py moves a store once. The note kept in the moved store
# says which store it came from and what every match looked like then, so a
# later look at the old place can tell a match that only the old build went on
# with from one that both sides changed. The first is brought over whole. The
# second is left as it is here, because rows of two recordings do not mix.
# The note is written in the transaction that brings the rows.
from __future__ import annotations

import hashlib
import json
from collections import namedtuple
from typing import TYPE_CHECKING

from tft.rounds import schema as rs

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Sequence

NOTE_KEY = "moved_from"

#: What the store here holds of the one in the old place. origin: that store's
#: own created_at, so a new file there has another. stamp: the sizes and times of
#: its files when they were last brought over. matches: {match_id: digest of its
#: rows at that time}.
Note = namedtuple("Note", "origin stamp matches")

#: What one merge did. clashes: matches changed on both sides, or held by a store
#: of another schema version.
Merged = namedtuple("Merged", "brought clashes origin")

#: {table: its columns}, without `id`: a row number of one file, given out again on insert
_COLUMNS = {table: ", ".join(c for c in rs.COLUMNS[table] if c != "id")
            for table in rs.TABLE_NAMES if "match_id" in rs.COLUMNS[table]}


def _meta(conn: sqlite3.Connection, key: str) -> str | None:
    if not conn.execute("SELECT 1 FROM main.sqlite_master WHERE name = 'schema_meta'").fetchone():
        return None
    row = conn.execute("SELECT value FROM main.schema_meta WHERE key = ?", (key,)).fetchone()
    return None if row is None else row[0]


def digests(conn: sqlite3.Connection) -> dict:
    """Return {match_id: digest of all its rows, in any order} of a store."""
    if _meta(conn, "schema_version") is None:
        return {}  # it holds no table yet
    rows: dict = {}
    for table, cols in _COLUMNS.items():
        for mid, *row in conn.execute(f"SELECT match_id, {cols} FROM main.{table}"):
            rows.setdefault(mid, []).append(f"{table}{row!r}")
    return {mid: hashlib.sha256("\n".join(sorted(r)).encode("utf-8")).hexdigest()[:32]
            for mid, r in rows.items()}


def read_note(conn: sqlite3.Connection) -> Note | None:
    """Return the note of a store that was moved here, or None."""
    raw = _meta(conn, NOTE_KEY)
    return None if raw is None else Note(**json.loads(raw))


def write_note(conn: sqlite3.Connection, note: Note) -> None:
    """Keep the note in the store itself."""
    conn.execute("INSERT INTO schema_meta (key, value) VALUES (?, ?) "
                 "ON CONFLICT (key) DO UPDATE SET value = excluded.value",
                 (NOTE_KEY, json.dumps(note._asdict())))


def note_move(conn: sqlite3.Connection, stamp: Sequence) -> None:
    """Write the first note, into the copy that is about to become the store here."""
    if _meta(conn, "schema_version") is not None:  # else it holds no table yet
        write_note(conn, Note(_meta(conn, "created_at"), list(stamp), digests(conn)))
        conn.commit()


def _bring_match(conn: sqlite3.Connection, match_id: str) -> None:
    for table, cols in _COLUMNS.items():
        conn.execute(f"DELETE FROM main.{table} WHERE match_id = ?", (match_id,))
        conn.execute(f"INSERT INTO main.{table} ({cols}) SELECT {cols} "
                     f"FROM late.{table} WHERE match_id = ?", (match_id,))


def merge(conn: sqlite3.Connection, late: sqlite3.Connection, note: Note, stamp: Sequence) -> Merged:
    """Bring what `late`, a copy of the old store, has gained into the store of `conn`."""
    # `conn` is in autocommit mode, and closing it without the COMMIT undoes all of it
    theirs, origin = digests(late), _meta(late, "created_at")
    known = dict(note.matches) if origin == note.origin else {}
    (_seq, _name, file), *_rest = late.execute("PRAGMA database_list").fetchall()
    conn.execute("ATTACH ? AS late", (file,))
    conn.execute("BEGIN IMMEDIATE")
    ours = digests(conn)
    same_version = _meta(late, "schema_version") == _meta(conn, "schema_version")
    brought = clashes = 0
    for mid, digest in theirs.items():
        if digest not in {known.get(mid), ours.get(mid)}:
            if not same_version or ours.get(mid) != known.get(mid):
                clashes += 1
                continue
            _bring_match(conn, mid)
            brought += 1
        known[mid] = digest
    # with a clash left over the next start has to look, and report it, again
    write_note(conn, Note(origin, note.stamp if clashes else list(stamp), known))
    conn.execute("COMMIT")
    return Merged(brought, clashes, origin)
