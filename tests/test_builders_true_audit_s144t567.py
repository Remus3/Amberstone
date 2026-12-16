"""s144 true-audit cycle 567: dashboard/builders.py (History / session /
diagnostics builders).

Findings, each pinned by a test below that failed before the fix:

- S144-T-2258: `_load_match_rows` coerced every count cell with a bare
  `int(cell or 0)` inside a handler that caught only `sqlite3.Error`. One
  match_history.db cell holding non-numeric TEXT ("abc", "12.5"), a REAL
  Infinity or a BLOB raised ValueError / OverflowError / TypeError out of
  the loader, so ONE junk row 500ed /api/history and /api/session/summary.
  A negative count went through as negative (a negative duration shifts the
  session gap rule). Counts now read through builders_home._num, floored at 0.
- S144-T-2259: a BLOB in a text cell (mode / champion / grade / kda / label /
  timestamp) reached json.dumps as bytes (TypeError, 500), and a NULL kda
  with NULL counts rendered "None/None/None". Text cells read through
  builders_home._text; the kda fallback is built from the coerced counts.
- S144-T-2260: `_build_history` compared each row's timestamp to a str
  cutoff, so a NULL timestamp raised TypeError for the 14d / season /
  prior_season scopes. A non-str timestamp now reads as "" (outside every
  dated window, still listed under "all").
- S144-T-2261: the season block wrote `round(float(AVG(...)), 2)` and the
  raw favorite cell: an Infinity stat made avg_kda inf (the route's strict
  encoder then 500ed the whole History body) and a BLOB champion name was
  bytes (TypeError). Both now read as the default.
- S144-T-2262: the diagnostics Live Client probe asked `http://` of Riot's
  HTTPS-only :2999, so the row read "unreachable ... - normal if no game"
  even mid-game. It now asks https with the RC no-verify client context
  (core.tls_policy, TLSv1_2 floor), like every other :2999 reader.
- S144-T-2263: the "RC supervisor" row read `bool(health["alive"])`, so a
  "false" string or a 1 read as a live supervisor, and pid / mode /
  reload_ok went into the detail line raw (any length, any glyph). `ok`
  now needs a real True; each field is printable ASCII, capped.
- S144-T-2264: the log tail read the WHOLE day log into memory on every
  rebuild and served lines of any length. It now reads at most
  _LOG_TAIL_MAX_BYTES from the end, drops the partial first line, and caps
  each line at _LOG_LINE_MAX_CHARS.

Every db is a throwaway file under tmp_path; nothing live is read.
"""
from __future__ import annotations

import json
import sqlite3
import ssl
import urllib.error
from datetime import datetime
from pathlib import Path

import pytest

from dashboard import _context
from dashboard import builders
from tests._module_view import bind_urlopen

_GOOD = {
    "timestamp": "2026-06-19 23:00:00", "mode": "ARAM", "champion": "Lux",
    "grade": "A", "kda": "5/3/7", "dur": 1500, "k": 5, "d": 3, "a": 7,
    "label": "", "raw_data": "",
}


def _evict(db_path: Path) -> None:
    cached = getattr(_context.DB_CONN_LOCAL, "conns", {}).pop(
        str(db_path), None)
    if cached is not None:
        cached.close()


@pytest.fixture
def app_dir(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(builders, "_APP_DIR", tmp_path)
    yield tmp_path
    _evict(tmp_path / "data" / "match_history.db")
    _evict(tmp_path / "data" / "rewind_history.db")


def _make_mh(app: Path, rows: list[dict]) -> None:
    conn = sqlite3.connect(str(app / "data" / "match_history.db"))
    conn.execute(
        "CREATE TABLE matches (id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " timestamp TEXT, mode TEXT, champion TEXT, grade TEXT,"
        " game_time_s INTEGER, kills INTEGER, deaths INTEGER,"
        " assists INTEGER, kda_str TEXT, label TEXT, raw_data TEXT)")
    for row in rows:
        r = {**_GOOD, **row}
        conn.execute(
            "INSERT INTO matches (timestamp, mode, champion, grade,"
            " game_time_s, kills, deaths, assists, kda_str, label, raw_data)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (r["timestamp"], r["mode"], r["champion"], r["grade"], r["dur"],
             r["k"], r["d"], r["a"], r["kda"], r["label"], r["raw_data"]))
    conn.commit()
    conn.close()


def _make_rewind(app: Path, rows: list[tuple]) -> None:
    """Insert ``rows`` of (champion, win, kills, deaths, assists)."""
    conn = sqlite3.connect(str(app / "data" / "rewind_history.db"))
    conn.execute(
        "CREATE TABLE matches (match_id TEXT, game_creation_ts INTEGER,"
        " tracked_champion_name TEXT, tracked_win INTEGER,"
        " tracked_kills REAL, tracked_deaths REAL, tracked_assists REAL)")
    for i, (champ, win, k, d, a) in enumerate(rows):
        conn.execute(
            "INSERT INTO matches VALUES (?,?,?,?,?,?,?)",
            (f"SYN_{1000 + i}", 1_700_000_000_000 + i, champ, win, k, d, a))
    conn.commit()
    conn.close()


def _strict(obj) -> str:
    return json.dumps(obj, allow_nan=False)


# -- S144-T-2258: junk count cells ---------------------------------------

@pytest.mark.parametrize(("field", "value"), [
    ("dur", "abc"),
    ("k", "abc"),
    ("d", float("inf")),
    ("a", b"\x00\x01"),
    ("dur", "1e999"),
])
def test_one_junk_count_cell_does_not_raise_out_of_the_loader(
        app_dir, field, value):
    _make_mh(app_dir, [
        {"timestamp": "2026-06-19 23:00:00"},
        {"timestamp": "2026-06-19 22:00:00", field: value},
    ])
    rows = builders._load_match_rows()
    assert len(rows) == 2
    junk = rows[1]
    key = {"dur": "duration_s", "k": "kills", "d": "deaths",
           "a": "assists"}[field]
    assert junk[key] == 0
    assert rows[0]["kills"] == 5 and rows[0]["duration_s"] == 1500
    _strict(rows)


def test_fractional_text_count_reads_as_its_integer_part(app_dir):
    _make_mh(app_dir, [{"k": "12.5", "dur": " 1834.0 "}])
    row = builders._load_match_rows()[0]
    assert row["kills"] == 12
    assert row["duration_s"] == 1834


def test_negative_counts_floor_at_zero(app_dir):
    _make_mh(app_dir, [{"k": -3, "dur": -500}])
    row = builders._load_match_rows()[0]
    assert row["kills"] == 0
    assert row["duration_s"] == 0


def test_history_and_session_survive_a_junk_count_row(app_dir):
    _make_mh(app_dir, [
        {"timestamp": "2026-06-19 23:00:00"},
        {"timestamp": "2026-06-19 22:00:00", "dur": "abc", "k": "x"},
    ])
    _strict(builders._build_history("all"))
    _strict(builders._build_session_summary())


# -- S144-T-2259: junk text cells ----------------------------------------

def test_blob_text_cells_read_as_their_defaults(app_dir):
    _make_mh(app_dir, [{
        "mode": b"AR", "champion": b"Lux", "grade": b"A", "kda": b"1/2/3",
        "label": b"x", "timestamp": "2026-06-19 23:00:00",
    }])
    row = builders._load_match_rows()[0]
    assert row["mode"] == "?"
    assert row["champion"] == "?"
    assert row["grade"] == "-"
    assert row["label"] == ""
    assert row["kda"] == "5/3/7"
    _strict(row)


def test_null_kda_and_counts_render_zeros_not_none(app_dir):
    _make_mh(app_dir, [{"kda": None, "k": None, "d": None, "a": None}])
    row = builders._load_match_rows()[0]
    assert row["kda"] == "0/0/0"


def test_good_row_is_unchanged(app_dir):
    _make_mh(app_dir, [{}])
    row = builders._load_match_rows()[0]
    assert {k: row[k] for k in (
        "timestamp", "mode", "champion", "grade", "kda", "duration_s",
        "kills", "deaths", "assists", "label")} == {
        "timestamp": "2026-06-19 23:00:00", "mode": "ARAM",
        "champion": "Lux", "grade": "A", "kda": "5/3/7",
        "duration_s": 1500, "kills": 5, "deaths": 3, "assists": 7,
        "label": ""}


# -- S144-T-2260: NULL / BLOB timestamp ----------------------------------

@pytest.mark.parametrize("scope", ["14d", "season", "prior_season", "all"])
@pytest.mark.parametrize("ts", [None, b"2026-06-19 23:00:00"])
def test_non_str_timestamp_never_raises_in_a_dated_scope(app_dir, scope, ts):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    _make_mh(app_dir, [{"timestamp": now}, {"timestamp": ts}])
    out = builders._build_history(scope)
    _strict(out)
    listed = [m["timestamp"] for s in out["sessions"] for m in s["matches"]]
    if scope == "all":
        assert "" in listed
    else:
        assert "" not in listed


def test_ts_to_epoch_reads_junk_as_zero():
    assert builders._ts_to_epoch(None) == 0
    assert builders._ts_to_epoch(b"2026-06-19 23:00:00") == 0
    assert builders._ts_to_epoch("garbage") == 0
    # Year 1 is before the local epoch: OSError / OverflowError on
    # Windows, a negative int elsewhere. Either way it never raises.
    assert isinstance(builders._ts_to_epoch("0001-01-01 00:00:00"), int)
    assert builders._ts_to_epoch("2026-06-19 23:00:00") > 0


# -- S144-T-2261: season block --------------------------------------------

def test_season_block_reads_infinity_and_blob_as_defaults(app_dir):
    _make_mh(app_dir, [{}])
    _make_rewind(app_dir, [
        (b"Lux", 1, float("inf"), 1.0, 1.0),
        (b"Lux", 0, 1.0, 1.0, 1.0),
    ])
    out = builders._build_history("all")
    _strict(out)
    season = out["season_stats"]
    assert season["avg_kda"] == 0.0
    assert season["favorite"] == "-"
    assert season["total"] == 2


def test_season_block_good_values_unchanged(app_dir):
    _make_mh(app_dir, [{}])
    _make_rewind(app_dir, [("Lux", 1, 5.0, 3.0, 7.0), ("Lux", 0, 2.0, 0.0, 4.0)])
    season = builders._build_history("all")["season_stats"]
    assert season["favorite"] == "Lux"
    assert season["avg_kda"] == round((12 / 3 + 6) / 2, 2)


# -- diagnostics helpers ---------------------------------------------------

class _Resp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _diag(monkeypatch, tmp_path, health, fake=None):
    monkeypatch.setattr(builders, "_read_json", lambda _rel: dict(health))
    monkeypatch.setattr(builders, "_live_metrics_enabled", lambda: False)
    monkeypatch.setattr(builders, "_APP_DIR", tmp_path)
    # The log tail reads under the WA9 state root (core/runtime_paths.py).
    monkeypatch.setenv("RC_STATE_ROOT", str(tmp_path))

    def _refuse(*_a, **_k):
        raise urllib.error.URLError("stubbed")

    bind_urlopen(monkeypatch, builders, fake or _refuse)
    return builders._build_diagnostics()


# -- S144-T-2262: Live Client probe scheme ----------------------------------

def test_live_client_probe_asks_https_with_a_noverify_context(
        monkeypatch, tmp_path):
    calls: list[tuple[str, object]] = []

    def _fake(url, *_a, **kw):
        calls.append((url, kw.get("context")))
        return _Resp()

    out = _diag(monkeypatch, tmp_path, {"alive": True}, _fake)
    live = [(u, c) for u, c in calls if ":2999/" in u]
    assert len(live) == 1
    url, ctx = live[0]
    assert url.startswith("https://"), url
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_NONE
    assert ctx.check_hostname is False
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2
    row = next(c for c in out["connections"] if c["name"] == "Live Client API")
    assert row["ok"] is True
    vision = [u for u, _c in calls if ":8889/" in u]
    assert vision == ["http://127.0.0.1:8889/health"]


# -- S144-T-2263: supervisor row -------------------------------------------

@pytest.mark.parametrize(("alive", "ok"), [
    (True, True), ("false", False), ("true", False), (1, False),
    (None, False), (False, False),
])
def test_supervisor_ok_needs_a_real_true(monkeypatch, tmp_path, alive, ok):
    out = _diag(monkeypatch, tmp_path, {"alive": alive})
    assert out["connections"][0]["ok"] is ok


def test_supervisor_detail_fields_are_printable_ascii_and_capped(
        monkeypatch, tmp_path):
    junk = chr(0xE9) + "\n\x1b[31m" + "9" * 5000
    out = _diag(monkeypatch, tmp_path,
                {"alive": True, "pid": junk, "mode": ["x"] * 400,
                 "last_reload_ok": junk})
    detail = out["connections"][0]["detail"]
    assert detail.isascii()
    assert detail.isprintable()
    assert len(detail) <= 3 * builders._DETAIL_FIELD_MAX + 40
    assert detail.startswith("pid [31m999")


def test_supervisor_detail_good_values_unchanged(monkeypatch, tmp_path):
    out = _diag(monkeypatch, tmp_path,
                {"alive": True, "pid": 4242, "mode": "dev",
                 "last_reload_ok": True})
    assert out["connections"][0]["detail"] == (
        "pid 4242 - mode dev - reload_ok True")


# -- S144-T-2264: bounded log tail -------------------------------------------

def _write_log(app: Path, body: bytes) -> None:
    (app / "logs").mkdir(exist_ok=True)
    name = f"{datetime.now().strftime('%Y-%m-%d')}.log"
    (app / "logs" / name).write_bytes(body)


def test_log_tail_reads_at_most_the_byte_cap(monkeypatch, tmp_path):
    lines = [f"line-{i:03d} xxxxxxxxxx" for i in range(100)]  # 19 B + LF
    _write_log(tmp_path, ("\n".join(lines) + "\n").encode("ascii"))
    monkeypatch.setattr(builders, "_LOG_TAIL_MAX_BYTES", 230)
    tail = _diag(monkeypatch, tmp_path, {})["log_tail"]
    # The last 230 of 2000 bytes start 10 bytes into line 88: that partial
    # line is dropped and the 11 whole 20-byte lines after it are kept.
    assert tail == lines[-11:]


def test_log_tail_small_file_is_the_last_forty_lines(monkeypatch, tmp_path):
    lines = [f"entry {i}" for i in range(55)]
    _write_log(tmp_path, ("\r\n".join(lines) + "\r\n").encode("ascii"))
    tail = _diag(monkeypatch, tmp_path, {})["log_tail"]
    assert tail == lines[-40:]


def test_log_tail_caps_each_line(monkeypatch, tmp_path):
    _write_log(tmp_path, b"short\n" + b"y" * 5000 + b"\n")
    tail = _diag(monkeypatch, tmp_path, {})["log_tail"]
    assert tail[0] == "short"
    assert tail[1] == "y" * builders._LOG_LINE_MAX_CHARS


def test_log_tail_non_utf8_bytes_are_replaced(monkeypatch, tmp_path):
    _write_log(tmp_path, b"ok\n\xff\xfe bad\n")
    tail = _diag(monkeypatch, tmp_path, {})["log_tail"]
    assert tail == ["ok", chr(0xFFFD) * 2 + " bad"]


def test_no_log_file_is_an_empty_tail(monkeypatch, tmp_path):
    assert _diag(monkeypatch, tmp_path, {})["log_tail"] == []
