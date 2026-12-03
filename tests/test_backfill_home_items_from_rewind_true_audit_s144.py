"""s144 true-audit of tools/backfill_home_items_from_rewind.py.

The tool stamps rewind_history.db build items into pre-ingest
match_history rows through a FUZZY (champion, timestamp-window) join, so
its whole safety story is "stamp only when the join is unambiguous". The
audit found ways that story did not hold, plus input, lifetime and CLI
defects:

- S144-T-2053: the join was unique per GAP ROW only. One rewind match could
  be stamped into two gap rows, and into a gap row although another
  match_history row already carries that game's id. A gap row whose own
  game_id names a different game was stamped too ("id_mismatch"); a gap
  row carrying its OWN game id is not a conflict (the live re-run case).
- S144-T-2054: a gap row with a blank champion joined rewind matches whose
  tracked_champion_name is NULL / blank (117 such rewind rows live).
- S144-T-2055: the rewind DB was opened through a raw f"file:{path}?mode=ro"
  URI, so a '#' or '%xx' in the path dropped mode=ro or named a different
  file.
- S144-T-2056: window_s was unvalidated - a negative window silently matched
  nothing, a bool or NaN was accepted.
- S144-T-2057: a dry run opened the live match DB read-write; a failed
  second connect leaked the first; a malformed rewind item id or timestamp
  and any sqlite error escaped the CLI as a traceback.

Synthetic ids only (RM-906). ASCII only.
"""
from __future__ import annotations

import sqlite3
import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

import tools.backfill_home_items_from_rewind as bf  # noqa: E402

_PUUID = "SYNTH-PUUID-1"
_NOW = datetime(2026, 6, 1, 20, 0, 0)
_END_MS = int(_NOW.timestamp() * 1000)
_ITEMS = (1001, 3006, 6655, 3089, 3135, 3157, 3363)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def _make_match_db(path: Path, rows) -> None:
    # rows: (timestamp, mode, champion, raw_data, game_id)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  timestamp TEXT, mode TEXT, champion TEXT,"
            "  raw_data TEXT, game_id INTEGER DEFAULT 0)"
        )
        for ts, mode, champ, raw, gid in rows:
            conn.execute(
                "INSERT INTO matches (timestamp, mode, champion, raw_data,"
                " game_id) VALUES (?,?,?,?,?)", (ts, mode, champ, raw, gid))
        conn.commit()
    finally:
        conn.close()


def _make_rewind_db(path: Path, matches, participants) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute(
            "CREATE TABLE matches ("
            "  match_id TEXT PRIMARY KEY, queue_id INTEGER,"
            "  game_creation_ts INTEGER, game_end_ts INTEGER,"
            "  game_duration_s INTEGER,"
            "  tracked_champion_id INTEGER, tracked_champion_name TEXT)"
        )
        conn.execute(
            "CREATE TABLE participants ("
            "  match_id TEXT, puuid TEXT, champion_id INTEGER,"
            "  champion_name TEXT, win INTEGER,"
            "  item0 INTEGER, item1 INTEGER, item2 INTEGER,"
            "  item3 INTEGER, item4 INTEGER, item5 INTEGER, item6 INTEGER)"
        )
        conn.executemany(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?)", matches)
        conn.executemany(
            "INSERT INTO participants VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            participants)
        conn.commit()
    finally:
        conn.close()


def _one_rewind(path: Path, match_id="NA1_1000000001", champ="Ziggs",
                cid=115, end_ms=_END_MS, items=_ITEMS) -> None:
    _make_rewind_db(
        path,
        matches=[(match_id, 2400, end_ms - 1_200_000, end_ms, 1200, cid,
                  champ)],
        participants=[(match_id, _PUUID, cid, champ or "x", 1, *items)],
    )


def _raw_by_id(db: Path) -> dict:
    conn = sqlite3.connect(str(db))
    try:
        return dict(conn.execute("SELECT id, raw_data FROM matches"))
    finally:
        conn.close()


def _verdicts(report) -> dict:
    return {d["id"]: d["verdict"] for d in report["details"]}


# --- characterization (green on HEAD; pins the contract the fixes keep) ---

def test_single_unambiguous_row_is_stamped(tmp_path):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 1
    assert "rewind_backfill" in _raw_by_id(tmp_path / "m.db")[1]


def test_a_mid_run_failure_stamps_nothing(tmp_path, monkeypatch):
    # All-or-nothing: the commit is after the loop, so a raise from the
    # second stamp leaves the first row unwritten too.
    _make_match_db(tmp_path / "m.db", [
        (_ts(_NOW), "ARAM", "Ziggs", "", 0),
        (_ts(_NOW - timedelta(days=2)), "ARAM", "Lux", "", 0),
    ])
    _make_rewind_db(
        tmp_path / "r.db",
        matches=[
            ("NA1_1000000001", 450, 0, _END_MS, 1, 115, "Ziggs"),
            ("NA1_1000000002", 450, 0,
             _END_MS - 2 * 86_400_000, 1, 99, "Lux"),
        ],
        participants=[
            ("NA1_1000000001", _PUUID, 115, "Ziggs", 1, *_ITEMS),
            ("NA1_1000000002", _PUUID, 99, "Lux", 1, *_ITEMS),
        ],
    )
    import dashboard.routes_last_match as rlm
    real = rlm._stamp_row
    calls = []

    def flaky(*a, **k):
        calls.append(1)
        if len(calls) == 2:
            raise sqlite3.OperationalError("injected")
        return real(*a, **k)

    monkeypatch.setattr(rlm, "_stamp_row", flaky)
    with pytest.raises(sqlite3.OperationalError):
        bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert all(not v for v in _raw_by_id(tmp_path / "m.db").values())


# --- S144-T-2053: the join is one-to-one ---

def test_one_rewind_match_is_never_stamped_into_two_gap_rows(tmp_path):
    _make_match_db(tmp_path / "m.db", [
        (_ts(_NOW), "ARAM", "Ziggs", "", 0),
        (_ts(_NOW + timedelta(minutes=4)), "ARAM", "Ziggs", "", 0),
    ])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 0, rep
    assert rep["contested"] == 2
    assert _verdicts(rep) == {1: "contested", 2: "contested"}
    assert all(not v for v in _raw_by_id(tmp_path / "m.db").values())


def test_a_game_already_on_another_row_is_not_stamped_again(tmp_path):
    _make_match_db(tmp_path / "m.db", [
        (_ts(_NOW), "ARAM", "Ziggs", "", 0),
        # an already-ingested row carrying the same game id
        (_ts(_NOW - timedelta(minutes=1)), "ARAM", "Ziggs",
         '{"lcu_match_detail": {}}', 1000000001),
    ])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 0, rep
    assert rep["already_claimed"] == 1
    assert _verdicts(rep)[1] == "already_claimed"
    assert not _raw_by_id(tmp_path / "m.db")[1]


def test_contested_counts_do_not_hide_an_unrelated_stamp(tmp_path):
    _make_match_db(tmp_path / "m.db", [
        (_ts(_NOW), "ARAM", "Ziggs", "", 0),
        (_ts(_NOW + timedelta(minutes=4)), "ARAM", "Ziggs", "", 0),
        (_ts(_NOW - timedelta(days=2)), "ARAM", "Lux", "", 0),
    ])
    _make_rewind_db(
        tmp_path / "r.db",
        matches=[
            ("NA1_1000000001", 450, 0, _END_MS, 1, 115, "Ziggs"),
            ("NA1_1000000002", 450, 0,
             _END_MS - 2 * 86_400_000, 1, 99, "Lux"),
        ],
        participants=[
            ("NA1_1000000001", _PUUID, 115, "Ziggs", 1, *_ITEMS),
            ("NA1_1000000002", _PUUID, 99, "Lux", 1, *_ITEMS),
        ],
    )
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 1
    assert _verdicts(rep) == {1: "contested", 2: "contested", 3: "stamp"}


# --- S144-T-2054: a blank champion never joins ---

@pytest.mark.parametrize("gap_champ", ["", None, "   "])
@pytest.mark.parametrize("rewind_champ", [None, "", "  "])
def test_a_blank_champion_never_joins(tmp_path, gap_champ, rewind_champ):
    _make_match_db(tmp_path / "m.db",
                   [(_ts(_NOW), "ARAM", gap_champ, "", 0)])
    _one_rewind(tmp_path / "r.db", champ=rewind_champ)
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 0, rep
    assert _verdicts(rep)[1] == "no_champion"
    assert not _raw_by_id(tmp_path / "m.db")[1]


def test_champion_join_ignores_case_and_surrounding_space(tmp_path):
    _make_match_db(tmp_path / "m.db",
                   [(_ts(_NOW), "ARAM", " ziggs ", "", 0)])
    _one_rewind(tmp_path / "r.db", champ="Ziggs")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 1, rep


# --- S144-T-2055: the read-only URI survives URI metacharacters ---

@pytest.mark.parametrize("dirname", ["a#b", "a%41b", "a b"])
def test_rewind_path_with_uri_metacharacters(tmp_path, dirname):
    d = tmp_path / dirname
    d.mkdir()
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(d / "r.db")
    before = sorted(p.name for p in tmp_path.iterdir())
    rep = bf.backfill(tmp_path / "m.db", d / "r.db", dry_run=False)
    assert rep["stamped"] == 1, rep
    assert sorted(p.name for p in tmp_path.iterdir()) == before
    assert sorted(p.name for p in d.iterdir()) == ["r.db"]


def test_rewind_db_is_opened_read_only(tmp_path, monkeypatch):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(tmp_path / "r.db")
    seen = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        seen.append((str(target), k.get("uri", False)))
        return real(target, *a, **k)

    monkeypatch.setattr(bf.sqlite3, "connect", spy)
    bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    rewind = [s for s in seen if "r.db" in s[0]]
    assert rewind and all(u and s.endswith("?mode=ro") for s, u in rewind)
    assert all(s.startswith("file:") for s, _ in rewind)


# --- S144-T-2056: the window is validated ---

@pytest.mark.parametrize("bad", [-1, -0.5, float("nan"), float("inf")])
def test_bad_window_value_is_a_value_error(tmp_path, bad):
    with pytest.raises(ValueError):
        bf.backfill(tmp_path / "m.db", tmp_path / "r.db", window_s=bad)


@pytest.mark.parametrize("bad", [True, "600", None, b"6"])
def test_bad_window_type_is_a_type_error(tmp_path, bad):
    with pytest.raises(TypeError):
        bf.backfill(tmp_path / "m.db", tmp_path / "r.db", window_s=bad)


def test_cli_negative_window_is_a_usage_error(tmp_path, capsys):
    with pytest.raises(SystemExit) as ei:
        bf._main(["--match-db", str(tmp_path / "m.db"),
                  "--rewind-db", str(tmp_path / "r.db"), "--window", "-5"])
    assert ei.value.code == 2


def test_zero_window_is_allowed(tmp_path):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", window_s=0,
                      dry_run=True)
    assert rep["stamped"] == 1


# --- S144-T-2057: dry run is read-only; lifetime; malformed rows; CLI ---

def test_dry_run_opens_the_match_db_read_only(tmp_path, monkeypatch):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(tmp_path / "r.db")
    seen = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        seen.append((str(target), k.get("uri", False)))
        return real(target, *a, **k)

    monkeypatch.setattr(bf.sqlite3, "connect", spy)
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=True)
    assert rep["stamped"] == 1
    match = [s for s in seen if "m.db" in s[0]]
    assert match and all(u and s.endswith("?mode=ro") for s, u in match)


def test_a_failed_match_db_open_closes_the_rewind_connection(
        tmp_path, monkeypatch):
    (tmp_path / "m.db").mkdir()  # exists, but sqlite cannot open it
    _one_rewind(tmp_path / "r.db")
    opened = []
    real = sqlite3.connect

    def spy(target, *a, **k):
        c = real(target, *a, **k)
        opened.append(c)
        return c

    monkeypatch.setattr(bf.sqlite3, "connect", spy)
    with pytest.raises(sqlite3.Error):
        bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert opened
    for c in opened:
        with pytest.raises(sqlite3.ProgrammingError):
            c.execute("SELECT 1")


def test_a_non_integer_item_id_is_no_items_not_a_traceback(tmp_path):
    _make_match_db(tmp_path / "m.db", [
        (_ts(_NOW), "ARAM", "Ziggs", "", 0),
        (_ts(_NOW - timedelta(days=2)), "ARAM", "Lux", "", 0),
    ])
    _make_rewind_db(
        tmp_path / "r.db",
        matches=[
            ("NA1_1000000001", 450, 0, _END_MS, 1, 115, "Ziggs"),
            ("NA1_1000000002", 450, 0,
             _END_MS - 2 * 86_400_000, 1, 99, "Lux"),
        ],
        participants=[
            ("NA1_1000000001", _PUUID, 115, "Ziggs", 1,
             "abc", 3006, 6655, 3089, 3135, 3157, 3363),
            ("NA1_1000000002", _PUUID, 99, "Lux", 1, *_ITEMS),
        ],
    )
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert _verdicts(rep) == {1: "no_items", 2: "stamp"}
    assert rep["stamped"] == 1


@pytest.mark.parametrize("bad", [1.5, -3006, True])
def test_a_fractional_negative_or_bool_item_is_not_truncated(tmp_path, bad):
    assert bf._coerce_item(bad) is None


@pytest.mark.parametrize("ok,want", [(None, 0), (0, 0), (3006, 3006),
                                     (3006.0, 3006)])
def test_item_coercion_keeps_real_ids(ok, want):
    assert bf._coerce_item(ok) == want


def test_a_non_numeric_rewind_timestamp_is_skipped(tmp_path):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _make_rewind_db(
        tmp_path / "r.db",
        matches=[
            ("NA1_1000000001", 450, "soon", "later", 1, 115, "Ziggs"),
            ("NA1_1000000002", 450, 0, _END_MS, 1, 115, "Ziggs"),
        ],
        participants=[
            ("NA1_1000000002", _PUUID, 115, "Ziggs", 1, *_ITEMS),
        ],
    )
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=True)
    assert rep["stamped"] == 1, rep
    assert rep["details"][0]["match_id"] == "NA1_1000000002"


def test_cli_sqlite_error_is_one_line_exit_1(tmp_path, capsys):
    (tmp_path / "m.db").write_bytes(b"this is not a database" * 50)
    _one_rewind(tmp_path / "r.db")
    rc = bf._main(["--match-db", str(tmp_path / "m.db"),
                   "--rewind-db", str(tmp_path / "r.db")])
    out, err = capsys.readouterr()
    assert rc == 1
    assert "Traceback" not in out + err
    assert "ERROR:" in out + err


def test_cli_dry_run_happy_path_exit_0(tmp_path, capsys):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _one_rewind(tmp_path / "r.db")
    rc = bf._main(["--match-db", str(tmp_path / "m.db"),
                   "--rewind-db", str(tmp_path / "r.db")])
    out, _ = capsys.readouterr()
    assert rc == 0
    assert "[DRY-RUN]" in out and "stamped=1" in out
    assert not _raw_by_id(tmp_path / "m.db")[1]


def test_a_gap_row_carrying_its_own_game_id_is_not_self_claimed(tmp_path):
    _make_match_db(tmp_path / "m.db",
                   [(_ts(_NOW), "ARAM", "Ziggs", "", 1000000001)])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 1, rep


def test_a_gap_row_whose_game_id_contradicts_the_join_is_skipped(tmp_path):
    _make_match_db(tmp_path / "m.db",
                   [(_ts(_NOW), "ARAM", "Ziggs", "", 1000000777)])
    _one_rewind(tmp_path / "r.db")
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=False)
    assert rep["stamped"] == 0, rep
    assert rep["id_mismatch"] == 1
    assert _verdicts(rep)[1] == "id_mismatch"
    assert not _raw_by_id(tmp_path / "m.db")[1]


def test_a_non_finite_end_timestamp_falls_back_to_creation(tmp_path):
    _make_match_db(tmp_path / "m.db", [(_ts(_NOW), "ARAM", "Ziggs", "", 0)])
    _make_rewind_db(
        tmp_path / "r.db",
        matches=[("NA1_1000000001", 450, _END_MS, float("inf"), 1, 115,
                  "Ziggs")],
        participants=[("NA1_1000000001", _PUUID, 115, "Ziggs", 1, *_ITEMS)],
    )
    rep = bf.backfill(tmp_path / "m.db", tmp_path / "r.db", dry_run=True)
    assert rep["stamped"] == 1, rep
