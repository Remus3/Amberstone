"""S144-T-839..842: core/raw_documents.py true-audit hardening.

The store keeps the FIRST capture of each (match_id, kind) forever. Findings
pinned here, each red against the pre-audit module:

  * S144-T-839 - an empty or null capture won the first-capture race: a 200
    with ``{}`` (or a ``None`` from a direct caller) was written, every later
    real capture of that game was ignored, and ``load`` of a stored ``None``
    read back exactly like "absent". Now ``None`` / a non-container is
    refused, an empty container writes nothing, and a later real capture
    replaces an already-written empty, null or corrupt row (the backfill of
    the already-bad state).
  * S144-T-840 - ``store`` normalised the match id (strip) but ``load`` and
    ``kinds_for`` did not, so ``load(" 9001 ")`` missed the row ``store``
    wrote for it; ``load`` / ``kinds_for`` silently answered None / [] for an
    unknown kind instead of refusing it like ``store``.
  * S144-T-841 - a bool, float or other non-text id was stringified into a
    second key for the same game ("4242.0" beside "4242", "True").
  * S144-T-842 - a corrupt body made ``decode`` / ``load`` raise any of six
    unrelated types (BadGzipFile, EOFError, zlib.error, UnicodeDecodeError,
    JSONDecodeError, TypeError); it now raises one ``RawDocumentError``
    (a ValueError) chained to the cause.
"""
from __future__ import annotations

import gzip
import sqlite3

import pytest

from core import raw_documents as rd


@pytest.fixture
def conn(tmp_path):
    c = sqlite3.connect(str(tmp_path / "rd.db"))
    rd.ensure_schema(c)
    try:
        yield c
    finally:
        c.close()


def _rows(c):
    return c.execute(
        "SELECT match_id, kind FROM raw_documents ORDER BY match_id, kind"
    ).fetchall()


def _put_raw_body(c, match_id, kind, body, fetched_at="2026-01-01T00:00:00Z"):
    c.execute(
        "INSERT INTO raw_documents (match_id, kind, fetched_at, body)"
        " VALUES (?,?,?,?)", (match_id, kind, fetched_at, body))


# ------------------------------------------------ S144-T-839 empty / null

@pytest.mark.parametrize("empty", [{}, []])
def test_empty_capture_writes_nothing(conn, empty):
    assert rd.store(conn, "M1", "timeline", empty) is False
    assert _rows(conn) == []


@pytest.mark.parametrize("bad", [None, "text", 7, 1.5, True, b"x"])
def test_non_container_document_is_refused(conn, bad):
    with pytest.raises(ValueError):
        rd.store(conn, "M1", "eog", bad)
    assert _rows(conn) == []


def test_empty_capture_does_not_lock_out_the_real_one(conn):
    rd.store(conn, "M1", "timeline", {})
    assert rd.store(conn, "M1", "timeline", {"frames": [1]}) is True
    assert rd.load(conn, "M1", "timeline") == {"frames": [1]}


@pytest.mark.parametrize("stale", [{}, [], None, "text", 7, True])
def test_already_written_empty_row_is_replaced_by_a_real_capture(conn, stale):
    # The already-bad state: a row the pre-audit store wrote for an empty or
    # null capture. A real capture now repairs it in place.
    _put_raw_body(conn, "M1", "timeline", rd.encode(stale))
    assert rd.store(conn, "M1", "timeline", {"frames": [2]},
                    fetched_at="2026-02-02T00:00:00Z") is True
    assert rd.load(conn, "M1", "timeline") == {"frames": [2]}
    got = conn.execute("SELECT fetched_at FROM raw_documents").fetchone()[0]
    assert got == "2026-02-02T00:00:00Z"
    assert len(_rows(conn)) == 1


@pytest.mark.parametrize("junk", [b"", b"not gzip", b"\x1f\x8b\x08\x00trunc",
                                  gzip.compress(b"\xff\xfe", mtime=0),
                                  gzip.compress(b"{not json", mtime=0)])
def test_already_written_corrupt_row_is_replaced_by_a_real_capture(conn, junk):
    _put_raw_body(conn, "M1", "eog", junk)
    assert rd.store(conn, "M1", "eog", {"gameId": 1}) is True
    assert rd.load(conn, "M1", "eog") == {"gameId": 1}


def test_a_real_first_capture_still_wins(conn):
    assert rd.store(conn, "M1", "eog", {"v": 1}) is True
    assert rd.store(conn, "M1", "eog", {"v": 2}) is False
    assert rd.store(conn, "M1", "eog", {}) is False
    assert rd.load(conn, "M1", "eog") == {"v": 1}


def test_a_list_document_is_kept(conn):
    assert rd.store(conn, "M1", "match", [{"a": 1}]) is True
    assert rd.load(conn, "M1", "match") == [{"a": 1}]


# ------------------------------------- S144-T-840 id / kind normalisation

def test_load_and_kinds_for_normalise_the_id_like_store(conn):
    rd.store(conn, " 9001 ", "eog", {"v": 1})
    assert rd.load(conn, " 9001 ", "eog") == {"v": 1}
    assert rd.load(conn, 9001, "eog") == {"v": 1}
    assert rd.kinds_for(conn, "9001 ") == ["eog"]


@pytest.mark.parametrize("kind", ["timline", "", None, 3, "EOG"])
def test_load_refuses_an_unknown_kind(conn, kind):
    with pytest.raises(ValueError):
        rd.load(conn, "M1", kind)


@pytest.mark.parametrize("mid", ["", "   ", None])
def test_load_and_kinds_for_refuse_an_empty_id(conn, mid):
    with pytest.raises(ValueError):
        rd.load(conn, mid, "eog")
    with pytest.raises(ValueError):
        rd.kinds_for(conn, mid)


@pytest.mark.parametrize("kind", [None, 3, ["eog"]])
def test_store_refuses_a_non_text_kind(conn, kind):
    with pytest.raises(ValueError):
        rd.store(conn, "M1", kind, {"v": 1})


# ---------------------------------------------- S144-T-841 id type

@pytest.mark.parametrize("mid", [True, False, 4242.0, b"4242", [4242],
                                 {"id": 1}, 0, -5])
def test_store_refuses_a_non_text_non_positive_int_id(conn, mid):
    with pytest.raises(ValueError):
        rd.store(conn, mid, "eog", {"v": 1})
    assert _rows(conn) == []


def test_int_and_text_ids_name_one_row(conn):
    assert rd.store(conn, 4242, "eog", {"v": 1}) is True
    assert rd.store(conn, "4242", "eog", {"v": 2}) is False
    assert _rows(conn) == [("4242", "eog")]


@pytest.mark.parametrize("bad", [5, b"2026", ["x"]])
def test_store_refuses_a_non_text_fetched_at(conn, bad):
    with pytest.raises(ValueError):
        rd.store(conn, "M1", "eog", {"v": 1}, fetched_at=bad)


# --------------------------------------------- S144-T-842 typed decode error

@pytest.mark.parametrize("junk", [b"", b"not gzip", b"\x1f\x8b\x08\x00trunc",
                                  gzip.compress(b"\xff\xfe", mtime=0),
                                  gzip.compress(b"{not json", mtime=0), None, 12])
def test_decode_of_a_corrupt_body_raises_one_typed_error(junk):
    with pytest.raises(rd.RawDocumentError) as ei:
        rd.decode(junk)
    assert isinstance(ei.value, ValueError)
    assert ei.value.__cause__ is not None


def test_load_of_a_corrupt_row_raises_the_typed_error(conn):
    _put_raw_body(conn, "M1", "eog", b"not gzip")
    with pytest.raises(rd.RawDocumentError):
        rd.load(conn, "M1", "eog")


def test_decode_accepts_memoryview_and_bytearray():
    body = rd.encode({"a": [1, 2]})
    assert rd.decode(memoryview(body)) == {"a": [1, 2]}
    assert rd.decode(bytearray(body)) == {"a": [1, 2]}


class _RacingConn:
    """A connection whose repair read is overtaken by another writer: after
    store() reads the held bad body, a second writer replaces it with a real
    capture before store()'s UPDATE runs."""

    def __init__(self, real):
        self._real = real

    def execute(self, sql, params=()):
        if sql.startswith("SELECT body"):
            row = self._real.execute(sql, params).fetchone()
            self._real.execute(
                "UPDATE raw_documents SET body=? WHERE match_id=? AND kind=?",
                (rd.encode({"other": 1}), params[0], params[1]))

            class _Cur:
                def fetchone(self):
                    return row
            return _Cur()
        return self._real.execute(sql, params)


def test_repair_is_compare_and_swap_on_the_held_bytes(conn):
    _put_raw_body(conn, "M1", "eog", rd.encode({}))
    assert rd.store(_RacingConn(conn), "M1", "eog", {"mine": 1}) is False
    assert rd.load(conn, "M1", "eog") == {"other": 1}


class _EqualsEverything:
    def __eq__(self, other):
        return True

    __hash__ = object.__hash__


def test_a_non_text_kind_that_compares_equal_is_still_refused(conn):
    with pytest.raises(ValueError):
        rd.store(conn, "M1", _EqualsEverything(), {"v": 1})
    with pytest.raises(ValueError):
        rd.load(conn, "M1", _EqualsEverything())


def test_decode_of_a_huge_int_body_refuses_without_allocating():
    # bytes(10 ** 15) would try to allocate a petabyte (MemoryError); the
    # type check refuses before bytes() runs.
    with pytest.raises(rd.RawDocumentError) as ei:
        rd.decode(10 ** 15)
    assert isinstance(ei.value.__cause__, TypeError)


def test_load_of_an_integer_body_row_raises_the_typed_error(conn):
    _put_raw_body(conn, "M1", "eog", 12)
    with pytest.raises(rd.RawDocumentError):
        rd.load(conn, "M1", "eog")
    assert rd.store(conn, "M1", "eog", {"v": 1}) is True
