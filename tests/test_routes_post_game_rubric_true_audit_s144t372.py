"""True-audit (s144 cycle 372) of dashboard/routes_post_game_rubric.py.

GET /api/post-game-rubric?match_id=<id>. Each class pins one finding, red
on the base:

  * S144-T-1204: the response cache was keyed on match_id alone, but the
    graded row is chosen by the operator PUUIDs read from state.json, so
    after state.json named another account the previous account's grade was
    served for up to 5 min.
  * S144-T-1205: the cache had no lock although the dashboard serves each
    request on its own thread, so the eviction's sorted() over _CACHE.items()
    could meet a concurrent insert ("dictionary changed size during
    iteration", a 500); eviction dropped 64 entries at once, fresh ones
    included, and never dropped an expired one on write.
  * S144-T-1206: an entry stamped in the future (now - stamp < 0) was served.
  * S144-T-1207: elapsed_ms was measured on time.time, so a wall-clock step
    made it negative.
  * S144-T-1208: an OSError from h._send (client gone) fell into the outer
    catch-all, which answered the same dead connection a second time on
    every path; the catch-all logged str(exc) only (no type, no traceback,
    not scrubbed) and a failure of its own reply was swallowed silently.
  * S144-T-1209: one corrupt cell in the operator's row or the match's
    duration (junk TEXT, numeric TEXT with a fraction, REAL inf) raised out of
    int() and turned the whole grade into a 500, although compute_role_grade
    is fail-soft per stat.
  * S144-T-1210: a sqlite3 failure (a file that is not a database, a schema
    without the participants table, the db removed between exists() and
    connect) was the generic 500, not the documented 503 for an unusable
    rewind_history.db.
  * S144-T-1211: the read-only URI was an f-string over the raw path, so a
    '#' in the checkout path cut the path at the fragment, dropped
    ?mode=ro and CREATED a stray empty database file, and a '%41' was
    percent-decoded into another path; both requests were a 500.
  * S144-T-1212: a payload that is not strict JSON (NaN / inf) was sent as
    a bare NaN token the browser's JSON.parse rejects, and cached for 5 min.

Characterized (green before and after): every previously working cell value
(int, finite REAL, integer TEXT, NULL) grades exactly as before; the 400 /
404 / 503 / 200 bodies and the fixed 500 body are unchanged.
"""
from __future__ import annotations

import json
import logging
import pathlib
import sqlite3
import time as _real_time

import pytest

from dashboard import routes_post_game_rubric as rt
from tests._module_view import bind_module_view

_P = "/api/post-game-rubric?match_id="
_FIXED_500 = {"ok": False, "error": "internal error - see logs"}


class _H:
    def __init__(self, path: str, fail_sends: int = 0,
                 exc: type[BaseException] = ConnectionAbortedError):
        self.path = path
        self.sends: list[tuple[int, bytes]] = []
        self.attempts = 0
        self.lock_held_at_send: list[bool] = []
        self._fail = fail_sends
        self._exc = exc

    def _send(self, status, body, ctype, cache_control=None):
        self.attempts += 1
        lock = getattr(rt, "_CACHE_LOCK", None)
        self.lock_held_at_send.append(bool(lock is not None and lock.locked()))
        if self._fail > 0:
            self._fail -= 1
            raise self._exc("client went away")
        self.sends.append((status, body))

    def payload(self) -> dict:
        assert len(self.sends) == 1, self.sends
        return json.loads(self.sends[0][1].decode("utf-8"))


class _Clock:
    """Stand-in for the module's ``time`` namespace."""

    def __init__(self, wall: float = 1.0e9, mono: float = 1000.0,
                 wall_step: float = 0.0):
        self.wall = wall
        self.mono = mono
        self.wall_step = wall_step

    def time(self) -> float:
        self.wall += self.wall_step
        return self.wall

    def monotonic(self) -> float:
        return self.mono

    def perf_counter(self) -> float:
        return self.mono


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture(autouse=True)
def _clean_cache():
    rt._CACHE.clear()
    yield
    rt._CACHE.clear()


@pytest.fixture
def cap():
    handler = _Cap()
    lg = logging.getLogger("rc.web_dashboard")
    lg.addHandler(handler)
    old = lg.level
    lg.setLevel(logging.DEBUG)
    yield handler
    lg.removeHandler(handler)
    lg.setLevel(old)


_SCHEMA = """
    CREATE TABLE matches (match_id TEXT PRIMARY KEY, game_duration_s INTEGER);
    CREATE TABLE participants (
        id INTEGER PRIMARY KEY AUTOINCREMENT, match_id TEXT, puuid TEXT,
        team_position TEXT, kills INTEGER, deaths INTEGER, assists INTEGER,
        total_minions_killed INTEGER, neutral_minions_killed INTEGER,
        vision_score INTEGER, total_damage_dealt_to_champs INTEGER);
"""

_ROW = {"team_position": "BOTTOM", "kills": 8, "deaths": 3, "assists": 10,
        "total_minions_killed": 180, "neutral_minions_killed": 0,
        "vision_score": 18, "total_damage_dealt_to_champs": 22000}


def _seed(db: pathlib.Path, rows: dict[str, dict] | None = None,
          match_id: str = "M1", duration=1800) -> None:
    rows = rows if rows is not None else {"OPER": {}}
    conn = sqlite3.connect(str(db))
    conn.executescript(_SCHEMA)
    conn.execute("INSERT INTO matches VALUES (?, ?)", (match_id, duration))
    for puuid, over in rows.items():
        r = dict(_ROW, **over)
        conn.execute(
            "INSERT INTO participants(match_id, puuid, team_position, kills, "
            "deaths, assists, total_minions_killed, neutral_minions_killed, "
            "vision_score, total_damage_dealt_to_champs) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            (match_id, puuid, r["team_position"], r["kills"], r["deaths"],
             r["assists"], r["total_minions_killed"],
             r["neutral_minions_killed"], r["vision_score"],
             r["total_damage_dealt_to_champs"]))
    conn.commit()
    conn.close()


def _state(path: pathlib.Path, puuid: str = "OPER") -> None:
    path.write_text(json.dumps({"puuid": puuid}), encoding="utf-8")


@pytest.fixture
def env(tmp_path, monkeypatch):
    db = tmp_path / "rewind_history.db"
    state = tmp_path / "state.json"
    _seed(db)
    _state(state)
    monkeypatch.setattr(rt, "_REWIND_DB", db)
    monkeypatch.setattr(rt, "_STATE_JSON", state)
    return tmp_path


def _do(path: str, **kw) -> _H:
    h = _H(path, **kw)
    rt._serve_post_game_rubric(h)
    return h


def _strict(raw: bytes) -> dict:
    def _bad(tok):
        raise ValueError(f"non-strict token {tok}")
    return json.loads(raw.decode("utf-8"), parse_constant=_bad)


# --------------------------------------------------------------- S144-T-1204
class TestCacheKeyCarriesTheOperator:
    def test_switched_account_is_graded_not_served_from_cache(
            self, tmp_path, monkeypatch):
        db = tmp_path / "rh.db"
        state = tmp_path / "state.json"
        _seed(db, {"ACCT_A": {"team_position": "BOTTOM"},
                   "ACCT_B": {"team_position": "MIDDLE"}})
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        _state(state, "ACCT_A")
        assert _do(_P + "M1").payload()["role"] == "ADC"
        _state(state, "ACCT_B")
        second = _do(_P + "M1").payload()
        assert second["role"] == "MID"
        assert second["cached"] is False

    def test_switched_stale_puuid_is_graded_not_served_from_cache(
            self, tmp_path, monkeypatch):
        db = tmp_path / "rh.db"
        state = tmp_path / "state.json"
        _seed(db, {"ACCT_A": {"team_position": "BOTTOM"},
                   "ACCT_B": {"team_position": "MIDDLE"}})
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        state.write_text(json.dumps({"puuid": "ROTATED", "stale_puuid": "ACCT_A"}),
                         encoding="utf-8")
        assert _do(_P + "M1").payload()["role"] == "ADC"
        state.write_text(json.dumps({"puuid": "ROTATED", "stale_puuid": "ACCT_B"}),
                         encoding="utf-8")
        second = _do(_P + "M1").payload()
        assert second["role"] == "MID"
        assert second["cached"] is False

    def test_same_operator_still_hits_the_cache(self, env):
        _do(_P + "M1")
        assert _do(_P + "M1").payload()["cached"] is True


# --------------------------------------------------------------- S144-T-1205
class _SpyDict(dict):
    """A dict that records whether the cache lock is held on each access."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.unlocked: list[str] = []

    def _check(self, op: str) -> None:
        lock = getattr(rt, "_CACHE_LOCK", None)
        if lock is None or not lock.locked():
            self.unlocked.append(op)

    def get(self, *a, **k):
        self._check("get")
        return super().get(*a, **k)

    def __setitem__(self, k, v):
        self._check("set")
        super().__setitem__(k, v)

    def pop(self, *a, **k):
        self._check("pop")
        return super().pop(*a, **k)

    def items(self):
        self._check("items")
        return super().items()


class TestCacheIsLocked:
    def test_every_cache_access_holds_the_lock(self, env, monkeypatch):
        spy = _SpyDict()
        monkeypatch.setattr(rt, "_CACHE", spy)
        _do(_P + "M1")
        _do(_P + "M1")
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        for i in range(rt._CACHE_MAX + 5):
            rt._cache_put(("k", i), {"v": i})
        rt._cache_get(("k", 0))
        assert spy.unlocked == []

    def test_cache_hit_is_sent_after_the_lock_is_released(self, env):
        h1 = _do(_P + "M1")
        h2 = _do(_P + "M1")
        assert h2.payload()["cached"] is True
        assert h1.lock_held_at_send == [False]
        assert h2.lock_held_at_send == [False]

    def test_bounded_keeping_the_newest(self, monkeypatch):
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        n = rt._CACHE_MAX + 44
        for i in range(n):
            clock.mono += 0.001
            rt._cache_put(("k", i), {"v": i})
        assert len(rt._CACHE) == rt._CACHE_MAX
        assert ("k", n - 1) in rt._CACHE
        assert ("k", 0) not in rt._CACHE

    def test_expired_entries_are_dropped_on_write(self, monkeypatch):
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        rt._cache_put("old", {"v": 1})
        clock.mono += rt._CACHE_TTL_S + 1.0
        rt._cache_put("new", {"v": 2})
        assert "old" not in rt._CACHE
        assert "new" in rt._CACHE


# --------------------------------------------------------------- S144-T-1206
class TestFutureStampIsNotServed:
    def test_entry_stamped_in_the_future_is_never_served(self, monkeypatch):
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        rt._cache_put("m", {"v": 1})
        clock.mono = 9_000.0
        assert rt._cache_get("m") is None

    def test_entry_inside_the_ttl_is_a_hit(self, monkeypatch):
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        rt._cache_put("m", {"v": 1})
        clock.mono += rt._CACHE_TTL_S - 1.0
        assert rt._cache_get("m") == {"v": 1}

    def test_entry_at_the_ttl_is_expired(self, monkeypatch):
        clock = _Clock(mono=10_000.0)
        monkeypatch.setattr(rt, "time", clock)
        rt._cache_put("m", {"v": 1})
        clock.mono += rt._CACHE_TTL_S + 0.5
        assert rt._cache_get("m") is None


# --------------------------------------------------------------- S144-T-1207
class TestElapsedMsIsNeverNegative:
    def test_wall_clock_step_back_on_a_miss(self, env, monkeypatch):
        monkeypatch.setattr(rt, "time", _Clock(wall_step=-5.0))
        assert _do(_P + "M1").payload()["elapsed_ms"] >= 0

    def test_wall_clock_step_back_on_a_hit(self, env, monkeypatch):
        _do(_P + "M1")
        monkeypatch.setattr(rt, "time", _Clock(wall_step=-5.0, mono=_real_time.monotonic()))
        body = _do(_P + "M1").payload()
        assert body["cached"] is True
        assert body["elapsed_ms"] >= 0


# --------------------------------------------------------------- S144-T-1208
class TestOneAnswerPerRequest:
    @pytest.mark.parametrize("path", [
        _P + "M1",                                  # 200 computed
        "/api/post-game-rubric",                    # 400
        _P + "NOPE",                                # 404
    ])
    def test_client_gone_is_not_answered_twice(self, env, path, cap):
        h = _do(path, fail_sends=1)
        assert h.attempts == 1
        assert h.sends == []

    def test_client_gone_on_a_cache_hit_is_not_answered_twice(self, env):
        _do(_P + "M1")
        h = _do(_P + "M1", fail_sends=1)
        assert h.attempts == 1

    def test_client_gone_on_the_503_is_not_answered_twice(
            self, tmp_path, monkeypatch):
        monkeypatch.setattr(rt, "_REWIND_DB", tmp_path / "absent.db")
        h = _do(_P + "M1", fail_sends=1)
        assert h.attempts == 1

    def test_unexpected_fault_is_logged_with_type_and_traceback(
            self, env, monkeypatch, cap):
        def _boom():
            raise RuntimeError("synthetic SECRETMARK")

        monkeypatch.setattr(rt, "_load_operator_puuid", _boom)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 500
        assert h.payload() == _FIXED_500
        assert b"SECRETMARK" not in h.sends[0][1]
        hits = [r for r in cap.records if "RuntimeError" in r.getMessage()]
        assert hits, [r.getMessage() for r in cap.records]
        assert any(r.exc_info for r in hits)

    def test_failed_error_reply_is_logged_and_never_resent(
            self, env, monkeypatch, cap):
        def _boom():
            raise RuntimeError("synthetic")

        def _send_error_fails(*_a, **_k):
            raise ValueError("envelope fault")

        monkeypatch.setattr(rt, "_load_operator_puuid", _boom)
        monkeypatch.setattr(rt, "send_error", _send_error_fails)
        h = _do(_P + "M1")
        assert h.attempts == 0
        msgs = [r.getMessage() for r in cap.records]
        assert any("post-game-rubric" in m and "ValueError" in m
                   for m in msgs), msgs


# --------------------------------------------------------------- S144-T-1209
class TestCorruptCellIsFailSoft:
    @pytest.mark.parametrize(("column", "value"), [
        ("kills", "abc"),
        ("assists", "12.5"),
        ("deaths", float("inf")),
        ("vision_score", float("-inf")),
        ("total_minions_killed", "1e999"),
        ("total_damage_dealt_to_champs", "n/a"),
    ])
    def test_one_corrupt_participant_cell_still_grades(
            self, tmp_path, monkeypatch, column, value):
        db = tmp_path / "rh.db"
        state = tmp_path / "state.json"
        _seed(db, {"OPER": {column: value}})
        _state(state)
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 200
        assert h.payload()["ok"] is True

    @pytest.mark.parametrize("duration", ["1800.5", "junk", float("inf")])
    def test_corrupt_duration_still_grades(self, tmp_path, monkeypatch,
                                           duration):
        db = tmp_path / "rh.db"
        state = tmp_path / "state.json"
        _seed(db, duration=duration)
        _state(state)
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 200

    def test_corrupt_cell_grades_like_a_zero(self, tmp_path, monkeypatch):
        db_bad = tmp_path / "bad.db"
        db_zero = tmp_path / "zero.db"
        state = tmp_path / "state.json"
        _seed(db_bad, {"OPER": {"kills": "abc"}})
        _seed(db_zero, {"OPER": {"kills": 0}})
        _state(state)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        monkeypatch.setattr(rt, "_REWIND_DB", db_bad)
        bad = _do(_P + "M1").payload()
        rt._CACHE.clear()
        monkeypatch.setattr(rt, "_REWIND_DB", db_zero)
        zero = _do(_P + "M1").payload()
        for k in ("role", "total_score", "components", "percentile_grade"):
            assert bad[k] == zero[k], k

    @pytest.mark.parametrize(("value", "same_as"), [
        (12, 12), ("12", 12), (" 12 ", 12), (12.7, 12), (None, 0), ("", 0),
    ])
    def test_working_values_grade_exactly_as_before(
            self, tmp_path, monkeypatch, value, same_as):
        db_a = tmp_path / "a.db"
        db_b = tmp_path / "b.db"
        state = tmp_path / "state.json"
        _seed(db_a, {"OPER": {"kills": value}})
        _seed(db_b, {"OPER": {"kills": same_as}})
        _state(state)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        monkeypatch.setattr(rt, "_REWIND_DB", db_a)
        a = _do(_P + "M1").payload()
        rt._CACHE.clear()
        monkeypatch.setattr(rt, "_REWIND_DB", db_b)
        b = _do(_P + "M1").payload()
        assert a["total_score"] == b["total_score"]
        assert a["components"] == b["components"]

    @pytest.mark.parametrize(("value", "want"), [
        (7, 7), (7.9, 7), ("7", 7), ("7.9", 7), (b"7", 7), (None, 0),
        ("", 0), (0, 0), ("abc", 0), (float("inf"), 0), (float("nan"), 0),
        ("1e999", 0), (-3, -3), (2 ** 70, 2 ** 70), (2 ** 70 + 1, 2 ** 70 + 1),
        (str(2 ** 63 - 1), 2 ** 63 - 1),
    ])
    def test_count_helper(self, value, want):
        got = rt._count(value)
        assert got == want
        assert type(got) is int


# --------------------------------------------------------------- S144-T-1210
class TestSqliteFailureIsThe503:
    def test_file_that_is_not_a_database(self, tmp_path, monkeypatch, cap):
        db = tmp_path / "rh.db"
        db.write_bytes(b"this is not a sqlite file at all" * 64)
        state = tmp_path / "state.json"
        _state(state)
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False,
                               "error": "rewind_history.db unavailable"}
        assert any("DatabaseError" in r.getMessage() for r in cap.records)

    def test_schema_without_participants(self, tmp_path, monkeypatch):
        db = tmp_path / "rh.db"
        conn = sqlite3.connect(str(db))
        conn.executescript(
            "CREATE TABLE matches (match_id TEXT, game_duration_s INTEGER);"
            "INSERT INTO matches VALUES ('M1', 1800);")
        conn.commit()
        conn.close()
        state = tmp_path / "state.json"
        _state(state)
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 503

    def test_db_gone_after_the_exists_check(self, env, monkeypatch):
        real = rt._REWIND_DB

        class _Gone(type(real)):
            def exists(self, *a, **k):
                return True

        monkeypatch.setattr(rt, "_REWIND_DB", _Gone(real.parent / "gone.db"))
        h = _do(_P + "M1")
        assert h.sends[0][0] == 503
        assert not (real.parent / "gone.db").exists()

    def test_sqlite_503_is_not_cached(self, tmp_path, monkeypatch):
        db = tmp_path / "rh.db"
        db.write_bytes(b"x" * 512)
        state = tmp_path / "state.json"
        _state(state)
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        _do(_P + "M1")
        assert len(rt._CACHE) == 0


# --------------------------------------------------------------- S144-T-1211
class TestUriIsPercentEncoded:
    @pytest.mark.parametrize("dirname", ["a#b", "x%41y", "s p"])
    def test_special_character_in_the_path_still_reads_the_db(
            self, tmp_path, monkeypatch, dirname):
        d = tmp_path / dirname
        d.mkdir()
        db = d / "rewind_history.db"
        _seed(db)
        state = tmp_path / "state.json"
        _state(state)
        before = sorted(p.name for p in tmp_path.iterdir())
        monkeypatch.setattr(rt, "_REWIND_DB", db)
        monkeypatch.setattr(rt, "_STATE_JSON", state)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 200, h.sends
        assert h.payload()["role"] == "ADC"
        assert sorted(p.name for p in tmp_path.iterdir()) == before

    def test_connection_is_read_only(self, env, monkeypatch):
        seen = []
        real_connect = sqlite3.connect

        def _spy(database, *a, **k):
            seen.append((database, k.get("uri")))
            return real_connect(database, *a, **k)

        bind_module_view(monkeypatch, rt, "sqlite3", connect=_spy)
        _do(_P + "M1")
        assert seen, "no connection opened"
        for database, uri in seen:
            assert uri is True
            assert str(database).startswith("file:")
            assert str(database).endswith("?mode=ro")


# --------------------------------------------------------------- S144-T-1212
class TestStrictJson:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_strict_payload_is_the_fixed_500_and_not_cached(
            self, env, monkeypatch, bad):
        real = rt.compute_role_grade

        def _nan(stats, role):
            out = real(stats, role)
            out["total_score"] = bad
            return out

        monkeypatch.setattr(rt, "compute_role_grade", _nan)
        h = _do(_P + "M1")
        assert h.sends[0][0] == 500
        assert _strict(h.sends[0][1]) == _FIXED_500
        assert len(rt._CACHE) == 0

    def test_real_payload_is_strict_json(self, env):
        h = _do(_P + "M1")
        body = _strict(h.sends[0][1])
        assert body["ok"] is True


# ------------------------------------------------------------ characterized
class TestBodiesUnchanged:
    def test_200_shape(self, env):
        body = _do(_P + "M1").payload()
        assert set(body) == {"ok", "match_id", "role", "total_score",
                             "components", "percentile_grade",
                             "weights_used", "elapsed_ms", "cached"}
        assert body["match_id"] == "M1"
        assert body["cached"] is False

    def test_404_bodies(self, env, tmp_path):
        assert _do(_P + "NOPE").payload() == {
            "ok": False, "error": "match_id not found", "match_id": "NOPE"}
        _state(tmp_path / "state.json", "SOMEONE_ELSE")
        assert _do(_P + "M1").payload() == {
            "ok": False, "error": "operator participant row not found",
            "match_id": "M1"}

    def test_400_and_503_bodies(self, env, tmp_path, monkeypatch):
        assert _do(_P).payload() == {"ok": False, "error": "match_id required"}
        (tmp_path / "state.json").write_text("{}", encoding="utf-8")
        assert _do(_P + "M1").payload() == {
            "ok": False, "error": "rewind_catchup state missing"}
        monkeypatch.setattr(rt, "_REWIND_DB", tmp_path / "absent.db")
        assert _do(_P + "M1").payload() == {
            "ok": False, "error": "rewind_history.db missing"}


def test_this_file_is_ascii_lf():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r\n" not in raw


def test_real_time_module_untouched():
    assert rt.time is _real_time
