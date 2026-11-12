"""True-audit (s144 cycle 368) of dashboard/routes_cc_pairing.py.

GET /api/cc-pairing. Each class pins one finding, red on the base:

  * S144-T-1171 (closes the S144-T-578 filing): the cache key was the
    SORTED ally tuple, but compute_cc_pairing orders each card's enablers
    by roster order, so a permuted roster inside the TTL was answered with
    the first request's enabler order.
  * S144-T-1172: the TTL ran on time.time, so a wall clock stepped back
    kept an entry fresh past its TTL and an entry stamped in the future was
    served; elapsed_ms could go negative.
  * S144-T-1173: a cache hit was written to the socket while holding
    _CACHE_LOCK, so one slow client stalled every other request.
  * S144-T-1174: an OSError from h._send (client gone) fell into the outer
    catch-all, which answered the same dead connection a second time.
  * S144-T-1175: a compute failure was logged as str(exc) only (no type, no
    traceback), and a failure of the last-resort error reply was swallowed
    without a log line.
  * S144-T-1176: a payload that is not strict JSON (NaN / inf) was sent as a
    bare NaN token the browser's JSON.parse rejects, and cached for 5 min.
  * S144-T-1177: top_n went through int() after str.strip(), so "0_1",
    non-ASCII digits and a Unicode-blank-padded value were read as numbers
    although the contract says non-numeric falls to the default.
"""
from __future__ import annotations

import json
import logging
import pathlib
import time as _real_time

import pytest

from dashboard import routes_cc_pairing as rt

_FIXED_500 = {"ok": False, "error": "cc-pairing failed - see logs"}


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
        self.lock_held_at_send.append(rt._CACHE_LOCK.locked())
        if self._fail > 0:
            self._fail -= 1
            raise self._exc("client went away")
        self.sends.append((status, body))

    def payload(self) -> dict:
        assert len(self.sends) == 1, self.sends
        return json.loads(self.sends[0][1].decode("utf-8"))


def _do(path: str, **kw) -> _H:
    h = _H(path, **kw)
    rt._serve_cc_pairing(h)
    return h


class _Clock:
    """Stand-in for the module's ``time`` namespace."""

    def __init__(self, wall: float = 1.0e9, mono: float = 1000.0,
                 step: float = 0.0):
        self.wall = wall
        self.mono = mono
        self.step = step

    def _tick(self) -> None:
        self.wall += self.step
        self.mono += self.step

    def time(self) -> float:
        self._tick()
        return self.wall

    def monotonic(self) -> float:
        self._tick()
        return self.mono

    def perf_counter(self) -> float:
        self._tick()
        return self.mono


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture(autouse=True)
def _clean_cache():
    rt._reset_caches()
    yield
    rt._reset_caches()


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


# --------------------------------------------------------------- S144-T-1171
class TestRosterOrderIsPartOfTheKey:
    A = "/api/cc-pairing?ally=Sett,Leona,Nautilus"
    B = "/api/cc-pairing?ally=Sett,Nautilus,Leona"

    def _fresh_cards(self, path: str) -> list:
        rt._reset_caches()
        return _do(path).payload()["cards"]

    def test_permuted_roster_gets_its_own_enabler_order(self):
        fresh_b = self._fresh_cards(self.B)
        fresh_a = self._fresh_cards(self.A)
        # Meaningful only if the two rosters really order enablers apart.
        assert fresh_a != fresh_b
        rt._reset_caches()
        _do(self.A)
        body = _do(self.B).payload()
        assert body["cards"] == fresh_b
        assert body["cached"] is False

    def test_same_roster_is_still_a_cache_hit(self):
        _do(self.A)
        assert _do(self.A).payload()["cached"] is True


# --------------------------------------------------------------- S144-T-1172
class TestMonotonicTtl:
    P = "/api/cc-pairing?ally=Sett&top_n=6"

    def test_wall_clock_step_back_does_not_keep_an_entry_fresh(
            self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        assert _do(self.P).payload()["cached"] is False
        # Monotonic time moves past the TTL; the wall clock is stepped back
        # by exactly the time that passed, so it reads the stamp again.
        clock.mono += rt._CACHE_TTL_S + 1.0
        assert _do(self.P).payload()["cached"] is False

    def test_wall_clock_jump_forward_does_not_expire_an_entry(
            self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        _do(self.P)
        clock.mono += 1.0
        clock.wall += 3600.0
        assert _do(self.P).payload()["cached"] is True

    def test_entry_stamped_in_the_future_is_never_served(self, monkeypatch):
        clock = _Clock(wall=1000.0, mono=1000.0)
        monkeypatch.setattr(rt, "time", clock)
        key = (("Sett",), 6)
        rt._CACHE[key] = (5000.0, {"ok": True, "cards": [], "count": 0,
                                   "marker": "FUTURE"})
        body = _do(self.P).payload()
        assert "marker" not in body
        assert body["cached"] is False

    def test_elapsed_ms_is_never_negative(self, monkeypatch):
        clock = _Clock(step=-5.0)
        monkeypatch.setattr(rt, "time", clock)
        for path in (self.P, self.P, "/api/cc-pairing?ally=,"):
            body = _do(path).payload()
            assert body["elapsed_ms"] >= 0, body

    def test_entry_inside_the_ttl_is_a_hit(self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        _do(self.P)
        clock.mono += rt._CACHE_TTL_S - 1.0
        assert _do(self.P).payload()["cached"] is True


# --------------------------------------------------------------- S144-T-1173
class TestNoSendUnderTheLock:
    def test_cache_hit_is_sent_after_the_lock_is_released(self):
        h1 = _do("/api/cc-pairing?ally=Sett,Vex")
        h2 = _do("/api/cc-pairing?ally=Sett,Vex")
        assert h2.payload()["cached"] is True
        assert h1.lock_held_at_send == [False]
        assert h2.lock_held_at_send == [False]


# --------------------------------------------------------------- S144-T-1174
class TestOneAnswerPerRequest:
    @pytest.mark.parametrize("path", [
        "/api/cc-pairing?ally=Sett",                       # 200 computed
        "/api/cc-pairing",                                  # 400 missing ally
        "/api/cc-pairing?ally=,",                           # 200 no_champions
        "/api/cc-pairing?ally=" + ",".join(f"C{i}" for i in range(40)),
    ])
    def test_client_gone_is_not_answered_twice(self, path, cap):
        h = _do(path, fail_sends=1)
        assert h.attempts == 1
        assert h.sends == []

    def test_client_gone_on_a_cache_hit_is_not_answered_twice(self):
        _do("/api/cc-pairing?ally=Sett")
        h = _do("/api/cc-pairing?ally=Sett", fail_sends=1)
        assert h.attempts == 1

    def test_oversized_roster_is_still_the_400(self):
        path = "/api/cc-pairing?ally=" + ",".join(f"C{i}" for i in range(40))
        h = _do(path)
        assert h.sends[0][0] == 400
        assert h.payload()["error"].startswith("ally: ")


# --------------------------------------------------------------- S144-T-1175
class TestFailuresAreLogged:
    def test_compute_failure_logs_type_and_traceback(self, monkeypatch, cap):
        def _boom(*_a):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do("/api/cc-pairing?ally=Sett")
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False, "error": "DS engine compute failed"}
        hits = [r for r in cap.records if "cc-pairing" in r.getMessage()
                and "RuntimeError" in r.getMessage()]
        assert hits, [r.getMessage() for r in cap.records]
        assert any(r.exc_info for r in hits)

    def test_import_failure_is_the_503(self, monkeypatch, cap):
        def _boom(*_a):
            raise ImportError("no engine")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do("/api/cc-pairing?ally=Sett")
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False, "error": "DS engine unavailable"}
        assert any("ImportError" in r.getMessage() for r in cap.records)

    def test_failed_error_reply_is_logged_and_never_resent(
            self, monkeypatch, cap):
        class _PathBoom(_H):
            @property
            def path(self):
                raise RuntimeError("path fault")

            @path.setter
            def path(self, _v):
                pass

        def _send_error_fails(*_a, **_k):
            raise ValueError("envelope fault")

        monkeypatch.setattr(rt, "send_error", _send_error_fails)
        h = _PathBoom("/api/cc-pairing?ally=Sett")
        rt._serve_cc_pairing(h)
        assert h.attempts == 0
        msgs = [r.getMessage() for r in cap.records]
        assert any("cc-pairing" in m and "ValueError" in m for m in msgs), msgs

    def test_unexpected_fault_is_the_fixed_500(self, monkeypatch):
        class _PathBoom(_H):
            @property
            def path(self):
                raise RuntimeError("path fault SECRETMARK")

            @path.setter
            def path(self, _v):
                pass

        h = _PathBoom("/api/cc-pairing?ally=Sett")
        rt._serve_cc_pairing(h)
        assert h.sends[0][0] == 500
        assert h.payload() == _FIXED_500
        assert b"SECRETMARK" not in h.sends[0][1]


# --------------------------------------------------------------- S144-T-1176
def _strict(raw: bytes) -> dict:
    def _bad(tok):
        raise ValueError(f"non-strict token {tok}")
    return json.loads(raw.decode("utf-8"), parse_constant=_bad)


class TestStrictJson:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_strict_payload_is_the_fixed_500_and_not_cached(
            self, monkeypatch, bad):
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "cards": [{"cc_duration_s": bad}], "count": 1})
        h = _do("/api/cc-pairing?ally=Sett")
        assert h.sends[0][0] == 500
        assert _strict(h.sends[0][1]) == _FIXED_500
        assert len(rt._CACHE) == 0
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "cards": [], "count": 0})
        body = _strict(_do("/api/cc-pairing?ally=Sett").sends[0][1])
        assert body["cached"] is False

    def test_real_payload_is_strict_json(self):
        _strict(_do("/api/cc-pairing?ally=Sett,Vex,Leona").sends[0][1])


# --------------------------------------------------------------- S144-T-1177
class TestTopNIsAsciiOnly:
    @pytest.mark.parametrize("raw", [
        "0_1", "1_2", "\u0661", "\u0661\u0662", "\uff11", "\u00b2",
        "1.0", "1e1", "0x2", "--1",
    ])
    def test_non_ascii_or_underscored_numbers_fall_to_default(self, raw):
        assert rt._parse_top_n(raw) == rt._DEFAULT_TOP_N

    @pytest.mark.parametrize("raw,want", [
        ("0", 0), ("1", 1), ("+3", 3), ("12", 12), ("99", 12),
        ("-1", rt._DEFAULT_TOP_N), ("", rt._DEFAULT_TOP_N),
        ("9" * 5000, rt._DEFAULT_TOP_N),
    ])
    def test_ascii_numbers_parse(self, raw, want):
        assert rt._parse_top_n(raw) == want

    def test_route_ignores_underscored_top_n(self):
        default = _do("/api/cc-pairing?ally=Sett,Vex").payload()["count"]
        assert default >= 2
        rt._reset_caches()
        body = _do("/api/cc-pairing?ally=Sett,Vex&top_n=0_1").payload()
        assert body["count"] == default

    def test_route_unicode_blank_padded_top_n_is_not_a_number(self):
        default = _do("/api/cc-pairing?ally=Sett,Vex").payload()["count"]
        rt._reset_caches()
        body = _do("/api/cc-pairing?ally=Sett,Vex&top_n=%E3%80%801").payload()
        assert body["count"] == default

    def test_route_ascii_blank_padded_top_n_still_parses(self):
        body = _do("/api/cc-pairing?ally=Sett,Vex&top_n=+1%09").payload()
        assert body["count"] == 1


def test_this_file_is_ascii_lf():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r\n" not in raw


def test_real_time_module_untouched():
    # The clock stand-ins are fixture-scoped; the module's own namespace is
    # the stdlib one outside them.
    assert rt.time is _real_time
