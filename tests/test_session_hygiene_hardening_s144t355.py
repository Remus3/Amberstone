"""s144 true-audit cycle 355 - core/session_hygiene.py hardening.

Closes the core half of S144-T-73 (the route half shipped in cycle 84) and
the S144-T-249 sibling of the raw-path URI seam. One test group per finding:

  F1 (S144-T-1086) the read-only db URI is built from the raw path, so a
     '#', '?' or '%' in a checkout path opens the wrong file.
  F2 (S144-T-1087) queue_ids are bound with int(q): a str is filtered one
     character at a time, a bool / float is silently coerced, an over-range
     int raises OverflowError and a non-number raises ValueError / TypeError
     past the "never raises" catch; an explicit empty or over-long filter
     reads as an empty corpus.
  F3 (S144-T-1088) a db that cannot be read (corrupt, no matches table,
     locked) answers ok=True, n=0 - byte-identical to an empty corpus - and
     the route caches that "no games" answer for 5 minutes.
  F4 (S144-T-1089) one junk stored row (text, inf or out-of-range timestamp,
     a game ending before it started) raises out of the whole computation.
  F5 (S144-T-1090) an unknown result (NULL tracked_win) is counted as a loss
     and a remake enters every WR bucket - the RM-610 resolved-WR rule every
     other personal-WR builder follows.
  F6 (S144-T-1091) a bad now_ms / tz / conn argument raises.

Every fixture is a synthetic tmp_path db; ids and timestamps are synthetic.
"""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest

from core import session_hygiene as sh
from core.smoothed_rates import laplace_rate
from dashboard import routes_session_hygiene as route

_HOUR_MS = 3600 * 1000
_DAY_MS = 24 * _HOUR_MS
FIXED_TZ = timezone(timedelta(hours=5))
_ANCHOR = int(datetime(2024, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
_GAME_MS = 20 * 60 * 1000

_SCHEMA = (
    "CREATE TABLE matches ("
    "game_creation_ts, game_end_ts, game_duration_s,"
    "tracked_win, tracked_champion_id, queue_id)"
)


def _db(path: Path, rows) -> Path:
    """rows: (creation, end, win, champ[, queue[, duration_s]]). The columns
    carry NO type affinity so a test can store text / REAL junk as-is."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.execute(_SCHEMA)
    for r in rows:
        creation, end, win, champ = r[0], r[1], r[2], r[3]
        queue = r[4] if len(r) > 4 else 450
        dur = r[5] if len(r) > 5 else 1200
        conn.execute("INSERT INTO matches VALUES (?,?,?,?,?,?)",
                     (creation, end, dur, win, champ, queue))
    conn.commit()
    conn.close()
    return path


def _game(i: int, win, champ=1, queue=450, dur_s=1200):
    start = _ANCHOR + i * _DAY_MS
    return (start, start + _GAME_MS, win, champ, queue, dur_s)


def _run(db, **kw):
    kw.setdefault("now_ms", _ANCHOR + 100 * _DAY_MS)
    kw.setdefault("tz", FIXED_TZ)
    return sh.compute_session_hygiene(db_path=db, **kw)


# ------------------------------------------------------------------ F1

# ("?" is not a legal Windows file-name character, so it is not a case
# here; as_uri() percent-encodes it like "#" on every other OS.)
@pytest.mark.parametrize("dirname", ["a#b", "a%23b", "a%b", "a b"])
def test_f1_special_characters_in_the_db_path_open_that_file(tmp_path,
                                                             dirname):
    db = _db(tmp_path / dirname / "hist.db", [_game(0, 1), _game(1, 0)])
    out = _run(db)
    assert out["ok"] is True
    assert out["n"] == 2


def test_f1_a_relative_db_path_is_resolved(tmp_path, monkeypatch):
    _db(tmp_path / "rel" / "hist.db", [_game(0, 1)])
    monkeypatch.chdir(tmp_path)
    out = _run(Path("rel") / "hist.db")
    assert out["ok"] is True
    assert out["n"] == 1


def test_f1_open_never_writes_the_db(tmp_path):
    db = _db(tmp_path / "hist.db", [_game(0, 1)])
    before = db.read_bytes()
    _run(db)
    assert db.read_bytes() == before
    assert not (tmp_path / "hist.db-journal").exists()


# ------------------------------------------------------------------ F2

def _two_queue_db(tmp_path):
    return _db(tmp_path / "q.db", [_game(0, 1, queue=450),
                                   _game(1, 0, queue=420),
                                   _game(2, 1, queue=420)])


def test_f2_valid_filter_still_filters(tmp_path):
    db = _two_queue_db(tmp_path)
    assert _run(db, queue_ids=[420])["n"] == 2
    assert _run(db, queue_ids=(450, 420))["n"] == 3
    assert _run(db, queue_ids=iter([450]))["n"] == 1


def test_f2_duplicate_ids_are_one_filter(tmp_path):
    db = _two_queue_db(tmp_path)
    assert _run(db, queue_ids=[420, 420, 420])["n"] == 2


def test_f2_queue_zero_is_valid(tmp_path):
    db = _db(tmp_path / "z.db", [_game(0, 1, queue=0)])
    assert _run(db, queue_ids=[0])["n"] == 1


@pytest.mark.parametrize("bad", [
    "450",            # a str is iterable: it was filtered as [4, 5, 0]
    b"450",
    [True],           # bool is an int subclass: True bound as queue 1
    [450.0],
    [450.7],          # silently truncated to 450
    ["450"],
    [None],
    [-1],
    [2 ** 63],        # OverflowError at bind, past the sqlite3.Error catch
    [10 ** 20],
    [object()],
    450,              # not iterable at all
    {"450": 1},       # a mapping iterates its keys
    [],               # explicit empty filter: matched nothing, read as 0 games
    list(range(65)),  # more ids than any queue set; long lists hit SQLite's
                      # variable limit, which became a silent empty corpus
])
def test_f2_bad_queue_filter_is_a_degraded_payload_never_a_raise(
        tmp_path, bad):
    db = _two_queue_db(tmp_path)
    out = _run(db, queue_ids=bad)
    assert out["ok"] is False
    assert out["source"] == "invalid_argument"
    assert out["error"] == "queue_ids"


def test_f2_sixty_four_distinct_ids_are_accepted(tmp_path):
    db = _two_queue_db(tmp_path)
    out = _run(db, queue_ids=list(range(400, 464)))
    assert out["ok"] is True
    assert out["n"] == 3


def test_f2_a_long_iterable_is_read_only_up_to_the_cap(tmp_path):
    # Stands in for an endless iterable without risking the box's memory:
    # the generator counts how far it was read. The old code read it all.
    seen = []

    def gen():
        for _ in range(5_000):
            seen.append(1)
            yield 450

    db = _two_queue_db(tmp_path)
    out = _run(db, queue_ids=gen())
    # 450 repeated would dedupe to one id, but the read is capped: more
    # entries than the cap are refused before any de-duplication.
    assert out["ok"] is False
    assert out["error"] == "queue_ids"
    assert len(seen) <= sh.MAX_QUEUE_IDS + 1


# ------------------------------------------------------------------ F3

def test_f3_missing_matches_table_is_unavailable_not_empty(tmp_path):
    db = tmp_path / "nomatches.db"
    conn = sqlite3.connect(str(db))
    conn.execute("CREATE TABLE other (x)")
    conn.commit()
    conn.close()
    out = _run(db)
    assert out["ok"] is False
    assert out["source"] == "unavailable"


def test_f3_corrupt_file_is_unavailable(tmp_path):
    db = tmp_path / "corrupt.db"
    db.write_bytes(b"this is not a sqlite database" * 64)
    out = _run(db)
    assert out["ok"] is False
    assert out["source"] == "unavailable"


def test_f3_directory_path_is_unavailable(tmp_path):
    d = tmp_path / "adir.db"
    d.mkdir()
    out = _run(d)
    assert out["ok"] is False
    assert out["source"] == "unavailable"


def test_f3_degraded_payload_never_carries_raw_error_text(tmp_path, caplog):
    db = tmp_path / "nomatches.db"
    sqlite3.connect(str(db)).close()
    with caplog.at_level(logging.WARNING, logger="rc.session_hygiene"):
        out = _run(db)
    assert out["ok"] is False
    blob = json.dumps(out)
    assert "no such table" not in blob
    assert "no such table" in caplog.text  # the raw text is logged instead


def test_f3_absent_db_is_still_an_ok_empty_corpus(tmp_path):
    out = _run(tmp_path / "nope.db")
    assert out["ok"] is True
    assert out["n"] == 0
    assert out["source"] == "absent"


def test_f3_readable_db_reports_source_db(tmp_path):
    db = _db(tmp_path / "ok.db", [_game(0, 1)])
    out = _run(db)
    assert out["source"] == "db"


def test_f3_closed_injected_connection_is_unavailable(tmp_path):
    db = _db(tmp_path / "ok.db", [_game(0, 1)])
    conn = sqlite3.connect(str(db))
    conn.close()
    out = sh.compute_session_hygiene(now_ms=_ANCHOR + _DAY_MS, tz=FIXED_TZ,
                                     conn=conn)
    assert out["ok"] is False
    assert out["source"] == "unavailable"


def test_f3_injected_connection_is_never_closed(tmp_path):
    db = _db(tmp_path / "ok.db", [_game(0, 1)])
    conn = sqlite3.connect(str(db))
    try:
        out = sh.compute_session_hygiene(now_ms=_ANCHOR + _DAY_MS,
                                         tz=FIXED_TZ, conn=conn)
        assert out["n"] == 1
        conn.execute("SELECT 1")  # still open
    finally:
        conn.close()


class _H:
    def __init__(self):
        self.path = "/api/session-hygiene"
        self.sent_status = None
        self.sent_body = b""

    def _send(self, status, body, ctype):
        self.sent_status = status
        self.sent_body = body


@pytest.fixture
def _route_cache():
    route._reset_caches()
    yield
    route._reset_caches()


@pytest.mark.usefixtures("_route_cache")
def test_f3_route_never_caches_a_degraded_payload(monkeypatch):
    calls = []

    def fake(queue_ids=None):
        calls.append(queue_ids)
        return {"ok": False, "source": "unavailable",
                "error": "history unavailable"}

    monkeypatch.setattr(route.session_hygiene, "compute_session_hygiene",
                        fake)
    h1 = _H()
    route._serve_session_hygiene(h1)
    h2 = _H()
    route._serve_session_hygiene(h2)
    assert len(calls) == 2
    assert route._CACHE == {}
    assert h1.sent_status == 503
    body = json.loads(h1.sent_body)
    assert body["ok"] is False
    assert body["cached"] is False


@pytest.mark.usefixtures("_route_cache")
def test_f3_route_still_caches_an_ok_payload(monkeypatch):
    calls = []

    def fake(queue_ids=None):
        calls.append(queue_ids)
        return {"ok": True, "n": 0, "source": "absent"}

    monkeypatch.setattr(route.session_hygiene, "compute_session_hygiene",
                        fake)
    route._serve_session_hygiene(_H())
    h = _H()
    route._serve_session_hygiene(h)
    assert len(calls) == 1
    assert h.sent_status == 200
    assert json.loads(h.sent_body)["cached"] is True


# ------------------------------------------------------------------ F4

@pytest.mark.parametrize("creation,end", [
    ("abc", "def"),
    (b"\x00\x01", b"\x02"),
    (float("inf"), float("inf")),
    (1e300, 1e300 + 1),
    (2 ** 62, 2 ** 62 + 1),       # year far past 9999: fromtimestamp raised
    (-5_000, 1_000),              # negative: OSError on Windows localtime
    (_ANCHOR + 5_000, _ANCHOR),   # ends before it starts
])
def test_f4_one_junk_row_is_skipped_never_raises(tmp_path, creation, end):
    db = _db(tmp_path / "junk.db", [_game(0, 1), _game(1, 0),
                                    (creation, end, 1, 7)])
    out = _run(db)
    assert out["ok"] is True
    assert out["n"] == 2
    assert out["rows_skipped"] == 1


def test_f4_integral_real_timestamps_are_accepted(tmp_path):
    g = _game(0, 1)
    db = _db(tmp_path / "real.db", [(float(g[0]), float(g[1]), 1, 1)])
    assert _run(db)["n"] == 1


def test_f4_clean_corpus_skips_nothing(tmp_path):
    db = _db(tmp_path / "clean.db", [_game(0, 1), _game(1, 0)])
    assert _run(db)["rows_skipped"] == 0


# ------------------------------------------------------------------ F5

def test_f5_unknown_result_is_not_a_loss(tmp_path):
    rows = [_game(i, 1) for i in range(3)] + [_game(3, None),
                                              _game(4, "junk")]
    db = _db(tmp_path / "unk.db", rows)
    out = _run(db)
    assert out["n"] == 3
    assert out["overall_wins"] == 3
    assert out["overall_wr"] == round(laplace_rate(3, 3), 4)
    assert out["unresolved"] == 2


def test_f5_remake_leaves_every_wr_bucket(tmp_path):
    rows = [_game(0, 1), _game(1, 0), _game(2, 0, dur_s=200)]
    db = _db(tmp_path / "remake.db", rows)
    out = _run(db)
    assert out["n"] == 2
    assert out["overall_wins"] == 1
    assert out["unresolved"] == 1
    total = sum(b["games"] for b in out["wr_by_hour"])
    assert total == 2
    assert sum(b["games"] for b in out["wr_by_weekday"]) == 2


def test_f5_unresolved_game_still_counts_for_session_shape(tmp_path):
    # Three games back to back: a win, a remake, a loss. The remake still
    # took a slot in the session, so the loss is game #3.
    start = _ANCHOR
    rows = [
        (start, start + _GAME_MS, 1, 1, 450, 1200),
        (start + _GAME_MS + 60_000, start + 2 * _GAME_MS, 0, 1, 450, 200),
        (start + 2 * _GAME_MS + 60_000, start + 3 * _GAME_MS, 0, 1, 450,
         1200),
    ]
    db = _db(tmp_path / "shape.db", rows)
    out = _run(db, now_ms=start + 3 * _GAME_MS + 60_000)
    det = out["session_detection"]
    assert det["session_count"] == 1
    assert det["current_session_games"] == 3
    pos = {b["position"]: b["games"] for b in out["wr_by_session_position"]}
    assert pos[1] == 1
    assert pos[2] == 0      # the remake is not a WR sample
    assert pos[3] == 1


def test_f5_unresolved_game_neither_extends_nor_breaks_a_loss_run(tmp_path):
    start = _ANCHOR
    step = _GAME_MS + 60_000
    wins = [0, 0, None, 0]
    rows = [(start + i * step, start + i * step + _GAME_MS, w, 1)
            for i, w in enumerate(wins)]
    db = _db(tmp_path / "run.db", rows)
    out = _run(db, now_ms=rows[-1][1] + 60_000)
    flags = out["readiness"]["flags"]
    streak = [f for f in flags if f["flag"] == "loss_streak"]
    assert len(streak) == 1
    assert streak[0]["note"].startswith("3 straight losses")


# ------------------------------------------------------------------ F6

@pytest.mark.parametrize("bad", [
    float("nan"), float("inf"), "abc", "1704067200000", True, -1,
    10 ** 30, 2 ** 62, [1],
])
def test_f6_bad_now_ms_is_a_degraded_payload(tmp_path, bad):
    db = _db(tmp_path / "n.db", [_game(0, 1)])
    out = _run(db, now_ms=bad)
    assert out["ok"] is False
    assert out["source"] == "invalid_argument"
    assert out["error"] == "now_ms"


def test_f6_float_now_ms_is_accepted(tmp_path):
    db = _db(tmp_path / "n.db", [_game(0, 1)])
    out = _run(db, now_ms=float(_ANCHOR + 2 * _DAY_MS) + 0.5)
    assert out["ok"] is True
    assert out["now_ms"] == _ANCHOR + 2 * _DAY_MS


class _BrokenTz(tzinfo):
    def utcoffset(self, dt):
        raise RuntimeError("boom")

    def dst(self, dt):
        return None


@pytest.mark.parametrize("bad", ["UTC", 5, tzinfo(), _BrokenTz()])
def test_f6_bad_tz_is_a_degraded_payload(tmp_path, bad):
    db = _db(tmp_path / "t.db", [_game(0, 1)])
    out = _run(db, tz=bad)
    assert out["ok"] is False
    assert out["source"] == "invalid_argument"
    assert out["error"] == "tz"


@pytest.mark.parametrize("bad", ["conn", 5, object()])
def test_f6_bad_conn_is_a_degraded_payload(bad):
    out = sh.compute_session_hygiene(now_ms=_ANCHOR, tz=FIXED_TZ, conn=bad)
    assert out["ok"] is False
    assert out["error"] == "conn"


@pytest.mark.parametrize("bad", [None, 5, object()])
def test_f6_bad_db_path_is_a_degraded_payload(bad):
    out = sh.compute_session_hygiene(db_path=bad, now_ms=_ANCHOR,
                                     tz=FIXED_TZ)
    assert out["ok"] is False
    assert out["error"] == "db_path"


def test_f6_nul_in_db_path_never_raises():
    # No file can carry a NUL, so it reads as an absent db (Path.exists()
    # is False), never a ValueError out of the open.
    out = sh.compute_session_hygiene(db_path="a\x00b.db", now_ms=_ANCHOR,
                                     tz=FIXED_TZ)
    assert out["ok"] is True
    assert out["source"] == "absent"


def test_degraded_payload_is_strict_json():
    out = sh.compute_session_hygiene(now_ms=float("nan"), tz=FIXED_TZ)
    json.dumps(out, allow_nan=False)
