"""S144-T-1142..1149 - agents/agent2_backend/backfill_kda.py hardening.

The one-shot rewind -> mode-DB KDA backfill, measured on the old module
(Python 3.14, SQLite 3.50):

- S144-T-1142: the candidate query picks a row when ANY of kills / deaths /
  assists is NULL, then the UPDATE overwrote ALL three, so a populated value
  was replaced by the rewind value, or by NULL when the rewind cell was NULL
  (the docstring promised populated values are never overwritten). The
  UPDATE also did not re-check the row, so a value written by a live writer
  between the SELECT and the UPDATE was overwritten too.
- S144-T-1143: rewind cells were written verbatim: TEXT, a negative, a
  fractional or infinite REAL and a BLOB all landed in the INTEGER columns.
- S144-T-1144: --dry-run ran ensure_kda_columns (an ALTER TABLE) and opened
  the mode DB read-write, so a "dry" run changed the schema.
- S144-T-1145: one mode raising (no _migration_state table, a corrupt file)
  aborted every later mode, and main() returned 0 / a traceback.
- S144-T-1146: the mode DB was opened with a plain sqlite3.connect after the
  exists() check (a file that vanished in between was re-created empty), and
  the rewind URI was not percent-encoded (a '#' or '%' in the path broke it).
- S144-T-1147: "updated" counted rows the UPDATE did not change (a partial
  rewind triple re-counted on every re-run) and "candidates" counted join
  rows, not mode rows.
- S144-T-1148: modes=[] backfilled EVERY mode, a str was split into letters
  and a repeated mode ran twice.
- S144-T-1149: a mode row linked to two rewind refs with different KDA took
  whichever came last.

Characterization (unchanged): a NULL rewind match_id never matches a ref
spelled "None" (the IN list cannot match NULL), a missing mode DB is skipped
and not created, and a ref list longer than BATCH_SIZE is fetched in batches.
"""
from __future__ import annotations

import contextlib
import hashlib
import sqlite3
from pathlib import Path, PurePosixPath, PureWindowsPath

import pytest

import agents.agent2_backend.backfill_kda as bk
import agents.agent2_backend.db_schema as dbs

SOURCE = "rewind_migration"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    mdb = tmp_path / "mdb"
    mdb.mkdir()
    monkeypatch.setattr(dbs, "DB_DIR", mdb)
    monkeypatch.setattr(bk, "REWIND_DB", tmp_path / "rewind.db")
    return tmp_path


def _add_row(mode: str, kda: tuple, refs: tuple[str, ...]) -> int:
    path = dbs.db_path(mode)
    if not path.exists():
        dbs.init_mode(mode)
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        cur = conn.execute(
            "INSERT INTO matches (started_at, champion, ally_champions,"
            " enemy_champions, source, kills, deaths, assists)"
            " VALUES ('2026-01-01T00:00:00+00:00', 'Ahri', '[]', '[]', ?, ?, ?, ?)",
            (SOURCE, *kda),
        )
        local_id = cur.lastrowid
        for ref in refs:
            conn.execute(
                "INSERT INTO _migration_state (source, source_ref, local_match_id,"
                " migrated_at) VALUES (?, ?, ?, '2026-01-01T00:00:00Z')",
                (SOURCE, ref, local_id),
            )
    return local_id


def _kda(mode: str, local_id: int) -> tuple:
    with contextlib.closing(sqlite3.connect(dbs.db_path(mode))) as conn:
        return conn.execute(
            "SELECT kills, deaths, assists FROM matches WHERE match_id = ?",
            (local_id,),
        ).fetchone()


def _kda_types(mode: str, local_id: int) -> tuple:
    with contextlib.closing(sqlite3.connect(dbs.db_path(mode))) as conn:
        return conn.execute(
            "SELECT typeof(kills), typeof(deaths), typeof(assists)"
            " FROM matches WHERE match_id = ?",
            (local_id,),
        ).fetchone()


def _rewind(path: Path, entries: list[tuple]) -> None:
    # No declared column types: every value is stored exactly as given.
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(
            "CREATE TABLE matches (match_id, tracked_kills, tracked_deaths,"
            " tracked_assists)"
        )
        conn.executemany("INSERT INTO matches VALUES (?, ?, ?, ?)", entries)


# -- S144-T-1142: never overwrite a populated value -------------------------

def test_partial_row_keeps_its_populated_values(env: Path) -> None:
    local = _add_row("aram", (5, None, 3), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 9, 4, 8)])
    summary = bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (5, 4, 3)
    assert summary["per_mode"]["aram"]["updated"] == 1


def test_null_rewind_cell_never_erases_a_value(env: Path) -> None:
    local = _add_row("aram", (5, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", None, 2, None)])
    bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (5, 2, None)


def test_value_written_after_the_select_is_not_overwritten(
    env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 9, 4, 8)])
    real_fetch = bk._fetch_kda_for_refs

    def fetch_then_live_write(rewind, refs):
        out = real_fetch(rewind, refs)
        # A live writer fills kills between the candidate SELECT and the UPDATE.
        with contextlib.closing(sqlite3.connect(dbs.db_path("aram"))) as conn, conn:
            conn.execute("UPDATE matches SET kills = 42 WHERE match_id = ?", (local,))
        return out

    monkeypatch.setattr(bk, "_fetch_kda_for_refs", fetch_then_live_write)
    bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (42, 4, 8)


# -- S144-T-1143: only non-negative whole numbers are written ---------------

@pytest.mark.parametrize(
    "junk",
    ["abc", -1, 2.5, float("inf"), float("-inf"), b"\x07", -3.0],
    ids=["text", "negative", "fraction", "inf", "neg-inf", "blob", "neg-float"],
)
def test_junk_rewind_value_is_not_written(env: Path, junk) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", junk, 2, 3)])
    summary = bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (None, 2, 3)
    assert summary["per_mode"]["aram"]["updated"] == 1


def test_whole_float_is_written_as_an_integer(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 7.0, 0, 3)])
    bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (7, 0, 3)
    assert _kda_types("aram", local) == ("integer", "integer", "integer")


def test_all_junk_triple_is_skipped_and_not_missing(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", "x", -1, b"")])
    summary = bk.backfill_all(modes=["aram"])
    per = summary["per_mode"]["aram"]
    assert (per["candidates"], per["updated"], per["missing_in_rewind"]) == (1, 0, 0)
    assert _kda("aram", local) == (None, None, None)


# -- S144-T-1144: a dry run never writes ------------------------------------

def _old_schema_db(path: Path) -> None:
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE matches (match_id INTEGER PRIMARY KEY, champion TEXT)")
        conn.execute(
            "CREATE TABLE _migration_state (source TEXT NOT NULL, source_ref TEXT"
            " NOT NULL, local_match_id INTEGER NOT NULL, migrated_at TEXT NOT NULL,"
            " PRIMARY KEY (source, source_ref))"
        )
        conn.execute("INSERT INTO matches VALUES (1, 'Ahri')")
        conn.execute(
            "INSERT INTO _migration_state VALUES (?, 'NA1_1', 1, '2026-01-01T00:00:00Z')",
            (SOURCE,),
        )


def test_dry_run_never_adds_the_kda_columns(env: Path) -> None:
    path = dbs.db_path("aram")
    _old_schema_db(path)
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all(dry_run=True, modes=["aram"])
    with contextlib.closing(sqlite3.connect(path)) as conn:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(matches)")}
    assert cols == {"match_id", "champion"}
    per = summary["per_mode"]["aram"]
    assert per["skipped"] is True and per["dry_run"] is True
    assert "error" not in per


def test_dry_run_never_calls_the_migration(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])

    def boom(_path):
        raise AssertionError("dry run ran the schema migration")

    monkeypatch.setattr(bk, "ensure_kda_columns", boom)
    monkeypatch.setattr(bk, "_rw_uri", boom)
    summary = bk.backfill_all(dry_run=True, modes=["aram"])
    assert summary["per_mode"]["aram"]["would_update"] == 1


def test_dry_run_leaves_the_database_bytes_unchanged(env: Path) -> None:
    local = _add_row("aram", (None, 1, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 4, 5, 6)])
    path = dbs.db_path("aram")
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    summary = bk.backfill_all(dry_run=True, modes=["aram"])
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert summary["per_mode"]["aram"]["would_update"] == 1
    assert _kda("aram", local) == (None, 1, None)


# -- S144-T-1145: one failing mode never stops the others -------------------

def test_corrupt_first_mode_does_not_stop_later_modes(env: Path) -> None:
    dbs.db_path("sr_draft").write_bytes(b"this is not a sqlite database" * 64)
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all()
    assert summary["per_mode"]["sr_draft"]["error"] == "DatabaseError"
    assert summary["per_mode"]["aram"]["updated"] == 1
    assert summary["failed"] == ["sr_draft"]
    assert summary["total_updated"] == 1
    assert _kda("aram", local) == (1, 2, 3)


def test_mode_without_migration_table_is_a_contained_error(env: Path) -> None:
    path = dbs.db_path("sr_ranked")
    with contextlib.closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("CREATE TABLE matches (match_id INTEGER PRIMARY KEY, kills, deaths, assists)")
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all()
    assert summary["per_mode"]["sr_ranked"]["error"] == "OperationalError"
    assert _kda("aram", local) == (1, 2, 3)


def test_main_exit_codes(env: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    assert bk.main(["--mode", "aram"]) == 0
    dbs.db_path("arena").write_bytes(b"not a database" * 64)
    assert bk.main(["--mode", "arena"]) == 1
    capsys.readouterr()


def test_main_missing_rewind_is_exit_1_without_traceback(
    env: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert bk.main([]) == 1
    err = capsys.readouterr().err
    assert "rewind DB missing" in err
    assert "Traceback" not in err


# -- S144-T-1146: never re-create a vanished DB; a URI-safe rewind path -----

def test_vanished_mode_db_is_not_recreated(env: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    path = dbs.db_path("aram")

    def vanish(p):
        for suffix in ("", "-wal", "-shm"):
            Path(str(p) + suffix).unlink(missing_ok=True)
        return {}

    monkeypatch.setattr(bk, "ensure_kda_columns", vanish)
    summary = bk.backfill_all(modes=["aram"])
    assert summary["per_mode"]["aram"]["error"] == "OperationalError"
    assert not path.exists()


@pytest.mark.parametrize("folder", ["a%20b", "x#y", "p%3Fmode=rwc"])
def test_rewind_path_with_uri_metacharacters(
    env: Path, monkeypatch: pytest.MonkeyPatch, folder: str
) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    rdir = env / folder
    rdir.mkdir()
    _rewind(rdir / "rewind.db", [("NA1_1", 1, 2, 3)])
    monkeypatch.setattr(bk, "REWIND_DB", rdir / "rewind.db")
    bk.backfill_all(modes=["aram"])
    assert _kda("aram", local) == (1, 2, 3)


@pytest.mark.parametrize("unc_fallback", [False, True], ids=["uri", "unc-fallback"])
def test_rewind_is_opened_read_only(
    env: Path, monkeypatch: pytest.MonkeyPatch, unc_fallback: bool
) -> None:
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    if unc_fallback:
        # The plain-connect path a UNC rewind path takes.
        monkeypatch.setattr(bk, "_ro_uri", lambda _path: None)
    conn = bk._open_rewind()
    try:
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM matches")
    finally:
        conn.close()


@pytest.mark.parametrize(
    "path",
    [PureWindowsPath(r"\\server\share\x.db"), PurePosixPath("//server/share/x.db")],
    ids=["backslash", "slash"],
)
def test_unc_path_gets_no_uri(path) -> None:
    assert bk._ro_uri(path) is None
    assert bk._rw_uri(path) is None


def test_local_uri_is_percent_encoded_and_never_creates(tmp_path: Path) -> None:
    uri = bk._rw_uri(tmp_path / "a#b%c" / "x.db")
    assert uri.startswith("file:") and uri.endswith("?mode=rw")
    assert "#" not in uri and "%25" in uri and "%23" in uri
    assert bk._ro_uri(tmp_path / "x.db").endswith("?mode=ro")


# -- S144-T-1147: counts describe real changes ------------------------------

def test_rerun_of_a_partial_triple_reports_no_update(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", None, 2, None)])
    first = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    second = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    assert first["updated"] == 1
    assert (second["candidates"], second["updated"]) == (1, 0)
    dry = bk.backfill_all(dry_run=True, modes=["aram"])["per_mode"]["aram"]
    assert dry["would_update"] == 0
    assert _kda("aram", local) == (None, 2, None)


def test_candidates_count_mode_rows_not_join_rows(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1", "NA1_2"))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3), ("NA1_2", 1, 2, 3)])
    per = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    assert (per["candidates"], per["updated"]) == (1, 1)
    assert _kda("aram", local) == (1, 2, 3)


# -- S144-T-1148: the modes argument ----------------------------------------

def test_modes_as_a_single_string(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all(modes="aram")
    assert list(summary["per_mode"]) == ["aram"]
    assert _kda("aram", local) == (1, 2, 3)


def test_empty_modes_backfills_nothing(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all(modes=[])
    assert summary["per_mode"] == {}
    assert summary["total_updated"] == 0
    assert _kda("aram", local) == (None, None, None)


def test_repeated_mode_runs_once(env: Path) -> None:
    _add_row("aram", (None, None, None), ("NA1_1",))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    summary = bk.backfill_all(modes=["aram", "aram"])
    assert summary["per_mode"]["aram"]["updated"] == 1
    assert summary["total_updated"] == 1


def test_unknown_mode_raises_before_the_rewind_is_opened(env: Path) -> None:
    # The rewind DB does not exist: a ValueError (not FileNotFoundError)
    # proves the modes were validated first.
    with pytest.raises(ValueError):
        bk.backfill_all(modes=["aram", "nope"])


# -- S144-T-1149: ambiguous or unnamed rewind rows --------------------------

def test_conflicting_refs_are_not_written(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("NA1_1", "NA1_2"))
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3), ("NA1_2", 9, 9, 9)])
    per = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    assert per["conflicting"] == 1
    assert per["updated"] == 0
    assert _kda("aram", local) == (None, None, None)


def test_null_rewind_match_id_matches_nothing(env: Path) -> None:
    local = _add_row("aram", (None, None, None), ("None",))
    _rewind(env / "rewind.db", [(None, 1, 2, 3)])
    per = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    assert per["missing_in_rewind"] == 1
    assert _kda("aram", local) == (None, None, None)


# -- characterization: unchanged behaviour ----------------------------------

def test_missing_mode_db_is_skipped(env: Path) -> None:
    _rewind(env / "rewind.db", [("NA1_1", 1, 2, 3)])
    per = bk.backfill_all(modes=["brawl"])["per_mode"]["brawl"]
    assert per == {"mode": "brawl", "skipped": True, "reason": "DB missing"}
    assert not dbs.db_path("brawl").exists()


def test_large_ref_list_crosses_the_batch_size(env: Path) -> None:
    n = bk.BATCH_SIZE + 7
    ids = [_add_row("aram", (None, None, None), (f"NA1_{i}",)) for i in range(n)]
    _rewind(env / "rewind.db", [(f"NA1_{i}", i, 1, 2) for i in range(n)])
    per = bk.backfill_all(modes=["aram"])["per_mode"]["aram"]
    assert (per["candidates"], per["updated"]) == (n, n)
    assert _kda("aram", ids[-1]) == (n - 1, 1, 2)
