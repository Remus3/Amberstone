"""True-audit (s144 cycle 369) of dashboard/routes_peel_priority.py.

GET /api/peel-priority. Each class pins one finding, red on the base:

  * S144-T-1179: the TTL ran on time.time, so a wall clock stepped back
    kept an entry fresh past its TTL and an entry stamped in the future was
    served; elapsed_ms could go negative.
  * S144-T-1180: a cache hit was written to the socket while holding
    _CACHE_LOCK, so one slow client stalled every other request.
  * S144-T-1181: an OSError from h._send (client gone) fell into the outer
    catch-all, which answered the same dead connection a second time - on
    every path, the no_live_roster / no_champions 200s and the RM-299b
    oversized 400 included.
  * S144-T-1182: a compute failure was logged as str(exc) only (no type, no
    traceback), a failure of the last-resort error reply was swallowed
    without a log line, and a live-roster read failure was logged without
    its type.
  * S144-T-1183: a payload that is not strict JSON (NaN / inf) was sent as a
    bare NaN token the browser's JSON.parse rejects, and cached for 5 min.
  * S144-T-1184: mode went through str.strip() and str.upper(), so a
    Unicode-blank-padded value ("\\u00a0ARAM") and a non-ASCII spelling
    that upper-cases into a valid mode ("k\\u0131w\\u0131" -> "KIWI") were
    taken as that mode instead of falling to the SR default.
  * S144-T-1185: the live roster dropped EVERY ally whose name equals the
    operator's champion, so in One For All (five copies of one champion)
    the whole team vanished and the route answered no_live_roster.
  * S144-T-1186: a wrong-shape Live Client summary (ally_team a string, a
    dict, or entries that are not strings) was iterated as-is, so a string
    roster became one ally per CHARACTER and a non-string entry was
    stringified into a fake champion id.

Also pinned (characterization, green on the base and after): the sorted
cache key is SAFE here, unlike cc-pairing's S144-T-1171 - the response is
fully re-sorted by score and name, so a permuted roster's computed body is
identical to the cached one.
"""
from __future__ import annotations

import json
import logging
import pathlib
import time as _real_time
from unittest import mock

import pytest

from dashboard import routes_peel_priority as rt

_FIXED_500 = {"ok": False, "error": "peel-priority failed - see logs"}
_SUMMARY = "dashboard._liveclient.liveclient_summary"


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
    rt._serve_peel_priority(h)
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


def _strip_volatile(body: dict) -> dict:
    return {k: v for k, v in body.items() if k not in ("cached", "elapsed_ms")}


# ------------------------------------------------------- characterization
class TestSortedKeyIsSafeHere:
    A = "/api/peel-priority?ally=Lulu,Taric,Soraka,Janna"
    B = "/api/peel-priority?ally=Janna,Soraka,Taric,Lulu"

    def test_permuted_roster_computes_the_same_body(self):
        fresh_a = _strip_volatile(_do(self.A).payload())
        rt._reset_caches()
        fresh_b = _strip_volatile(_do(self.B).payload())
        assert fresh_a == fresh_b
        rt._reset_caches()
        _do(self.A)
        hit = _do(self.B).payload()
        assert hit["cached"] is True
        assert _strip_volatile(hit) == fresh_b


# --------------------------------------------------------------- S144-T-1179
class TestMonotonicTtl:
    P = "/api/peel-priority?ally=Lulu&mode=SR"

    def test_wall_clock_step_back_does_not_keep_an_entry_fresh(
            self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        assert _do(self.P).payload()["cached"] is False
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
        key = rt._cache_key(["Lulu"], "SR")
        rt._CACHE[key] = (5000.0, {"ok": True, "ranked": [],
                                   "marker": "FUTURE"})
        body = _do(self.P).payload()
        assert "marker" not in body
        assert body["cached"] is False

    @pytest.mark.parametrize("path", [
        "/api/peel-priority?ally=Lulu",
        "/api/peel-priority?ally=,",
    ])
    def test_elapsed_ms_is_never_negative(self, monkeypatch, path):
        clock = _Clock(step=-5.0)
        monkeypatch.setattr(rt, "time", clock)
        for _ in range(2):
            body = _do(path).payload()
            assert body["elapsed_ms"] >= 0, body

    def test_no_live_roster_elapsed_ms_is_never_negative(self, monkeypatch):
        clock = _Clock(step=-5.0)
        monkeypatch.setattr(rt, "time", clock)
        monkeypatch.setattr(rt, "_live_ally_roster", list)
        body = _do("/api/peel-priority").payload()
        assert body["reason"] == "no_live_roster"
        assert body["elapsed_ms"] >= 0, body

    def test_entry_inside_the_ttl_is_a_hit(self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        _do(self.P)
        clock.mono += rt._CACHE_TTL_S - 1.0
        assert _do(self.P).payload()["cached"] is True


# --------------------------------------------------------------- S144-T-1180
class TestNoSendUnderTheLock:
    def test_cache_hit_is_sent_after_the_lock_is_released(self):
        h1 = _do("/api/peel-priority?ally=Lulu,Taric")
        h2 = _do("/api/peel-priority?ally=Lulu,Taric")
        assert h2.payload()["cached"] is True
        assert h1.lock_held_at_send == [False]
        assert h2.lock_held_at_send == [False]


# --------------------------------------------------------------- S144-T-1181
class TestOneAnswerPerRequest:
    @pytest.mark.parametrize("path", [
        "/api/peel-priority?ally=Lulu",                       # 200 computed
        "/api/peel-priority?ally=,",                          # no_champions
        "/api/peel-priority?ally=" + ",".join(f"C{i}" for i in range(40)),
    ])
    def test_client_gone_is_not_answered_twice(self, path, cap):
        h = _do(path, fail_sends=1)
        assert h.attempts == 1
        assert h.sends == []

    def test_client_gone_on_no_live_roster_is_not_answered_twice(
            self, monkeypatch):
        monkeypatch.setattr(rt, "_live_ally_roster", list)
        h = _do("/api/peel-priority", fail_sends=1)
        assert h.attempts == 1

    def test_client_gone_on_a_cache_hit_is_not_answered_twice(self):
        _do("/api/peel-priority?ally=Lulu")
        h = _do("/api/peel-priority?ally=Lulu", fail_sends=1)
        assert h.attempts == 1

    def test_client_gone_on_the_503_is_not_answered_twice(self, monkeypatch):
        def _boom(*_a):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do("/api/peel-priority?ally=Lulu", fail_sends=1)
        assert h.attempts == 1

    def test_oversized_roster_is_still_the_400(self):
        path = "/api/peel-priority?ally=" + ",".join(
            f"C{i}" for i in range(40))
        h = _do(path)
        assert h.sends[0][0] == 400
        assert h.payload()["error"].startswith("ally: ")


# --------------------------------------------------------------- S144-T-1182
class TestFailuresAreLogged:
    def test_compute_failure_logs_type_and_traceback(self, monkeypatch, cap):
        def _boom(*_a):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do("/api/peel-priority?ally=Lulu")
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False,
                               "error": "DS engine compute failed"}
        hits = [r for r in cap.records if "peel-priority" in r.getMessage()
                and "RuntimeError" in r.getMessage()]
        assert hits, [r.getMessage() for r in cap.records]
        assert any(r.exc_info for r in hits)
        assert len(rt._CACHE) == 0

    def test_import_failure_is_the_503(self, monkeypatch, cap):
        def _boom(*_a):
            raise ImportError("no engine")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do("/api/peel-priority?ally=Lulu")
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
        h = _PathBoom("/api/peel-priority?ally=Lulu")
        rt._serve_peel_priority(h)
        assert h.attempts == 0
        msgs = [r.getMessage() for r in cap.records]
        assert any("peel-priority" in m and "ValueError" in m
                   for m in msgs), msgs

    def test_unexpected_fault_is_the_fixed_500(self):
        class _PathBoom(_H):
            @property
            def path(self):
                raise RuntimeError("path fault SECRETMARK")

            @path.setter
            def path(self, _v):
                pass

        h = _PathBoom("/api/peel-priority?ally=Lulu")
        rt._serve_peel_priority(h)
        assert h.sends[0][0] == 500
        assert h.payload() == _FIXED_500
        assert b"SECRETMARK" not in h.sends[0][1]

    def test_live_roster_failure_logs_its_type(self, cap):
        def _boom():
            raise KeyError("summary fault")

        with mock.patch(_SUMMARY, _boom):
            assert rt._live_ally_roster() == []
        msgs = [r.getMessage() for r in cap.records]
        assert any("peel-priority" in m and "KeyError" in m
                   for m in msgs), msgs


# --------------------------------------------------------------- S144-T-1183
def _strict(raw: bytes) -> dict:
    def _bad(tok):
        raise ValueError(f"non-strict token {tok}")
    return json.loads(raw.decode("utf-8"), parse_constant=_bad)


class TestStrictJson:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_strict_payload_is_the_fixed_500_and_not_cached(
            self, monkeypatch, bad):
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "ranked": [{"allyamp_score": bad}]})
        h = _do("/api/peel-priority?ally=Lulu")
        assert h.sends[0][0] == 500
        assert _strict(h.sends[0][1]) == _FIXED_500
        assert len(rt._CACHE) == 0
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "ranked": []})
        body = _strict(_do("/api/peel-priority?ally=Lulu").sends[0][1])
        assert body["cached"] is False

    def test_real_payload_is_strict_json(self):
        _strict(_do("/api/peel-priority?ally=Lulu,Taric,Vayne").sends[0][1])


# --------------------------------------------------------------- S144-T-1184
class TestModeIsAsciiOnly:
    @pytest.mark.parametrize("raw", [
        "%C2%A0ARAM",            # NBSP padded
        "ARAM%C2%A0",
        "%E3%80%80ARAM",         # ideographic space padded
        "k%C4%B1w%C4%B1",        # dotless i upper-cases to I -> KIWI
        "%C5%BFr",               # long s upper-cases to S -> SR spelled
        "%C4%B1%C5%BFR",         # non-ASCII spelling, not a mode at all
    ])
    def test_non_ascii_mode_falls_to_default(self, raw):
        body = _do(f"/api/peel-priority?ally=Lulu&mode={raw}").payload()
        assert body["mode"] == rt._DEFAULT_MODE

    @pytest.mark.parametrize("raw,want", [
        ("aram", "ARAM"), ("Kiwi", "KIWI"), ("%20arena%09", "ARENA"),
        ("brawl", "BRAWL"), ("", "SR"), ("nope", "SR"),
    ])
    def test_ascii_modes_parse(self, raw, want):
        body = _do(f"/api/peel-priority?ally=Lulu&mode={raw}").payload()
        assert body["mode"] == want


# --------------------------------------------------------------- S144-T-1185
class TestSelfDropIsOnce:
    def test_one_for_all_keeps_the_teammates(self):
        fake = {"ally_team": ["Lulu"] * 5, "champion": "Lulu"}
        with mock.patch(_SUMMARY, return_value=fake):
            assert rt._live_ally_roster() == ["Lulu"] * 4

    def test_one_for_all_route_is_not_no_live_roster(self):
        fake = {"ally_team": ["Taric"] * 5, "champion": "Taric"}
        with mock.patch(_SUMMARY, return_value=fake):
            body = _do("/api/peel-priority").payload()
        assert body["ok"] is True
        assert body["source"] == "live"
        assert len(body["ranked"]) == 4

    def test_self_alone_is_still_no_live_roster(self):
        fake = {"ally_team": ["Lulu"], "champion": "Lulu"}
        with mock.patch(_SUMMARY, return_value=fake):
            body = _do("/api/peel-priority").payload()
        assert body["reason"] == "no_live_roster"

    def test_missing_self_drops_nobody(self):
        fake = {"ally_team": ["Lulu", "Taric"]}
        with mock.patch(_SUMMARY, return_value=fake):
            assert rt._live_ally_roster() == ["Lulu", "Taric"]


# --------------------------------------------------------------- S144-T-1186
class TestWrongShapeSummary:
    @pytest.mark.parametrize("fake", [
        {"ally_team": "Lulu", "champion": "Vayne"},
        {"ally_team": {"Lulu": 1}, "champion": "Vayne"},
        {"ally_team": 5, "champion": "Vayne"},
        ["Lulu", "Taric"],
        "Lulu",
        None,
    ])
    def test_wrong_shape_reads_as_no_roster(self, fake):
        with mock.patch(_SUMMARY, return_value=fake):
            assert rt._live_ally_roster() == []

    def test_non_string_entries_are_skipped(self):
        fake = {"ally_team": ["Lulu", 7, None, "", ["Taric"], "Janna"],
                "champion": "Vayne"}
        with mock.patch(_SUMMARY, return_value=fake):
            assert rt._live_ally_roster() == ["Lulu", "Janna"]

    def test_non_string_self_drops_nobody(self):
        fake = {"ally_team": ["Lulu", "Janna"], "champion": 7}
        with mock.patch(_SUMMARY, return_value=fake):
            assert rt._live_ally_roster() == ["Lulu", "Janna"]


def test_this_file_is_ascii_lf():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r\n" not in raw


def test_real_time_module_untouched():
    assert rt.time is _real_time
