"""True-audit (s144 cycle 371) of dashboard/routes_cc_blended_ehp_threat.py.

GET /api/cc-blended-ehp-threat. Each class pins one finding, red on the
base:

  * S144-T-1195: the TTL ran on time.time, so a wall clock stepped back
    kept an entry fresh past its TTL and an entry stamped in the future was
    served; elapsed_ms could go negative.
  * S144-T-1196: a cache hit was written to the socket while holding
    _CACHE_LOCK, so one slow client stalled every other request.
  * S144-T-1197: an OSError from h._send (client gone) fell into the outer
    catch-all, which answered the same dead connection a second time - on
    every path, the missing-param 400, the RM-299b oversized 400 and the
    no_champions 200 included.
  * S144-T-1198: a compute failure was logged as str(exc) only (no type, no
    traceback), and a failure of the last-resort error reply was swallowed
    without a log line.
  * S144-T-1199: a payload that is not strict JSON (NaN / inf) was sent as a
    bare NaN token the browser's JSON.parse rejects, and cached for 5 min.
  * S144-T-1200: mode went through str.strip() and str.upper(), so a
    Unicode-blank-padded value ("\\u00a0SR") and a non-ASCII spelling that
    upper-cases into a valid mode ("k\\u0131w\\u0131" -> "KIWI") were taken
    as that mode instead of falling to the ARAM default.
  * S144-T-1201: a champion the DS snapshot carries whose compute_ehp RAISED
    was skipped exactly like an unknown (typo) champion, so it left its
    side's average; a side whose every champion failed read as an empty
    side (ratio 1.0, "warn") and every champion failing read as
    "no_champions" - an engine fault shown as a verdict and cached for
    5 min. An engine value that is not a finite non-negative real (a str,
    a bool, NaN, inf, a negative) was coerced or averaged. All are now the
    503, never cached; an unknown champion is still skipped.

Also pinned (characterization, green on the base and after): the sorted
cache key is SAFE here - each side is a mean of per-champion values plus one
CC total shared by the whole side, and sum() of floats is compensated on
Python 3.12+, so a permuted roster computes the same body the cache serves
it; an engine value that is a list raised TypeError into the 503 on the base
already.
"""
from __future__ import annotations

import json
import logging
import pathlib
import time as _real_time
from types import SimpleNamespace

import pytest

from agents.daemon_slayer import ehp as _ehp
from dashboard import routes_cc_blended_ehp_threat as rt

_FIXED_500 = {"ok": False,
              "error": "cc-blended-ehp-threat failed - see logs"}
_P = "/api/cc-blended-ehp-threat"
_REAL = _P + "?ally=Annie,Galio&enemy=Aatrox,Garen"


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
    rt._serve_cc_blended_ehp_threat(h)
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


def _fake_engine(monkeypatch, table: dict, cc: dict | None = None):
    """compute_ehp + snapshot stand-ins.

    ``table`` maps a champion the fake snapshot CARRIES to its
    cc_blended_ehp value, or to an exception it raises. A champion absent
    from ``table`` is unknown: the fake raises KeyError like the real
    ``DataSnapshot.champion``. ``cc`` maps a champion to its
    enemy_cc_pressure_s (default 2.0).
    """
    cc = cc or {}
    snap = SimpleNamespace(champions={k: {} for k in table}, patch="t")

    def _fake(snapshot, champion, level=1, item_ids=(), mode="SR",
              enemy_ad_share=0.5, enemy_ap_share=0.5, enemy_champions=(),
              **_kw):
        if champion not in table:
            raise KeyError(f"Unknown champion id: {champion!r}")
        v = table[champion]
        if isinstance(v, BaseException):
            raise v
        return SimpleNamespace(cc_blended_ehp=v,
                               enemy_cc_pressure_s=cc.get(champion, 2.0))

    monkeypatch.setattr(_ehp, "compute_ehp", _fake)
    monkeypatch.setattr(rt, "_load_snapshot", lambda: snap)


def _strip_volatile(body: dict) -> dict:
    return {k: v for k, v in body.items() if k not in ("cached", "elapsed_ms")}


# --------------------------------------------------------------- S144-T-1195
class TestMonotonicTtl:
    P = _P + "?ally=Annie&enemy=Leona&mode=ARAM"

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
        key = rt._cache_key(["Annie"], ["Leona"], "ARAM")
        rt._CACHE[key] = (5000.0, {"ok": True, "marker": "FUTURE"})
        body = _do(self.P).payload()
        assert "marker" not in body
        assert body["cached"] is False

    @pytest.mark.parametrize("path", [
        _P + "?ally=Annie&enemy=Leona",
        _P + "?ally=,&enemy=",
    ])
    def test_elapsed_ms_is_never_negative(self, monkeypatch, path):
        clock = _Clock(step=-5.0)
        monkeypatch.setattr(rt, "time", clock)
        for _ in range(2):
            body = _do(path).payload()
            assert body["elapsed_ms"] >= 0, body

    def test_entry_inside_the_ttl_is_a_hit(self, monkeypatch):
        clock = _Clock()
        monkeypatch.setattr(rt, "time", clock)
        _do(self.P)
        clock.mono += rt._CACHE_TTL_S - 1.0
        assert _do(self.P).payload()["cached"] is True


# --------------------------------------------------------------- S144-T-1196
class TestNoSendUnderTheLock:
    def test_cache_hit_is_sent_after_the_lock_is_released(self):
        h1 = _do(_REAL)
        h2 = _do(_REAL)
        assert h2.payload()["cached"] is True
        assert h1.lock_held_at_send == [False]
        assert h2.lock_held_at_send == [False]


# --------------------------------------------------------------- S144-T-1197
_OVERSIZED = _P + "?ally=" + ",".join(f"C{i}" for i in range(40)) + "&enemy=X"


class TestOneAnswerPerRequest:
    @pytest.mark.parametrize("path", [
        _P + "?ally=Annie&enemy=Leona",           # 200 computed
        _P + "?ally=,&enemy=",                    # no_champions
        _P + "?ally=Annie",                       # missing enemy 400
        _OVERSIZED,                               # RM-299b 400
    ])
    def test_client_gone_is_not_answered_twice(self, path, cap):
        h = _do(path, fail_sends=1)
        assert h.attempts == 1
        assert h.sends == []

    def test_client_gone_on_a_cache_hit_is_not_answered_twice(self):
        _do(_P + "?ally=Annie&enemy=Leona")
        h = _do(_P + "?ally=Annie&enemy=Leona", fail_sends=1)
        assert h.attempts == 1

    def test_client_gone_on_the_503_is_not_answered_twice(self, monkeypatch):
        def _boom(*_a):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do(_P + "?ally=Annie&enemy=Leona", fail_sends=1)
        assert h.attempts == 1

    def test_oversized_roster_is_still_the_400(self):
        h = _do(_OVERSIZED)
        assert h.sends[0][0] == 400
        assert h.payload()["error"].startswith("ally: ")

    def test_missing_param_is_still_the_400(self):
        h = _do(_P + "?enemy=Leona")
        assert h.sends[0][0] == 400
        assert h.payload() == {"ok": False,
                               "error": "ally and enemy params required"}


# --------------------------------------------------------------- S144-T-1198
class TestFailuresAreLogged:
    def test_compute_failure_logs_type_and_traceback(self, monkeypatch, cap):
        def _boom(*_a):
            raise RuntimeError("synthetic")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do(_P + "?ally=Annie&enemy=Leona")
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False,
                               "error": "DS engine compute failed"}
        hits = [r for r in cap.records
                if "cc-blended-ehp-threat" in r.getMessage()
                and "RuntimeError" in r.getMessage()]
        assert hits, [r.getMessage() for r in cap.records]
        assert any(r.exc_info for r in hits)
        assert len(rt._CACHE) == 0

    def test_import_failure_is_the_503(self, monkeypatch, cap):
        def _boom(*_a):
            raise ImportError("no engine")

        monkeypatch.setattr(rt, "_compute", _boom)
        h = _do(_P + "?ally=Annie&enemy=Leona")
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
        h = _PathBoom(_P + "?ally=Annie&enemy=Leona")
        rt._serve_cc_blended_ehp_threat(h)
        assert h.attempts == 0
        msgs = [r.getMessage() for r in cap.records]
        assert any("cc-blended-ehp-threat" in m and "ValueError" in m
                   for m in msgs), msgs

    def test_unexpected_fault_is_the_fixed_500(self):
        class _PathBoom(_H):
            @property
            def path(self):
                raise RuntimeError("path fault SECRETMARK")

            @path.setter
            def path(self, _v):
                pass

        h = _PathBoom(_P + "?ally=Annie&enemy=Leona")
        rt._serve_cc_blended_ehp_threat(h)
        assert h.sends[0][0] == 500
        assert h.payload() == _FIXED_500
        assert b"SECRETMARK" not in h.sends[0][1]


# --------------------------------------------------------------- S144-T-1199
def _strict(raw: bytes) -> dict:
    def _bad(tok):
        raise ValueError(f"non-strict token {tok}")
    return json.loads(raw.decode("utf-8"), parse_constant=_bad)


class TestStrictJson:
    @pytest.mark.parametrize("bad", [float("nan"), float("inf")])
    def test_non_strict_payload_is_the_fixed_500_and_not_cached(
            self, monkeypatch, bad):
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "ratio": bad, "tier": "warn"})
        h = _do(_P + "?ally=Annie&enemy=Leona")
        assert h.sends[0][0] == 500
        assert _strict(h.sends[0][1]) == _FIXED_500
        assert len(rt._CACHE) == 0
        monkeypatch.setattr(rt, "_compute", lambda *_a: {
            "ok": True, "ratio": 1.0, "tier": "warn"})
        body = _strict(_do(_P + "?ally=Annie&enemy=Leona").sends[0][1])
        assert body["cached"] is False

    def test_real_payload_is_strict_json(self):
        _strict(_do(_REAL).sends[0][1])


# --------------------------------------------------------------- S144-T-1200
class TestModeIsAsciiOnly:
    @pytest.mark.parametrize("raw", [
        "%C2%A0SR",              # NBSP padded
        "SR%C2%A0",
        "%E3%80%80KIWI",         # ideographic space padded
        "k%C4%B1w%C4%B1",        # dotless i upper-cases to I -> KIWI
        "%C5%BFr",               # long s upper-cases to S -> SR
        "%C4%B1%C5%BFR",         # non-ASCII spelling, not a mode at all
    ])
    def test_non_ascii_mode_falls_to_default(self, raw):
        body = _do(_P + f"?ally=Annie&enemy=Leona&mode={raw}").payload()
        assert body["mode"] == rt._DEFAULT_MODE == "ARAM"

    @pytest.mark.parametrize("raw,want", [
        ("sr", "SR"), ("Kiwi", "KIWI"), ("%20arena%09", "ARENA"),
        ("brawl", "BRAWL"), ("", "ARAM"), ("nope", "ARAM"),
    ])
    def test_ascii_modes_parse(self, raw, want):
        body = _do(_P + f"?ally=Annie&enemy=Leona&mode={raw}").payload()
        assert body["mode"] == want

    def test_absent_mode_is_the_default(self):
        assert _do(_P + "?ally=Annie&enemy=Leona").payload()["mode"] == "ARAM"


# --------------------------------------------------------------- S144-T-1201
class TestEngineFaultIsNotAVerdict:
    P = _P + "?ally=Aa,Bb&enemy=Cc,Dd"

    def test_whole_enemy_side_failing_is_the_503_not_even(
            self, monkeypatch, cap):
        boom = RuntimeError("snapshot load failed")
        _fake_engine(monkeypatch, {"Aa": 2000.0, "Bb": 1000.0,
                                   "Cc": boom, "Dd": boom})
        h = _do(self.P)
        assert h.sends[0][0] == 503
        assert h.payload() == {"ok": False,
                               "error": "DS engine compute failed"}
        assert len(rt._CACHE) == 0
        assert any("RuntimeError" in r.getMessage() and r.exc_info
                   for r in cap.records)

    def test_whole_ally_side_failing_is_the_503(self, monkeypatch):
        boom = ValueError("registry")
        _fake_engine(monkeypatch, {"Aa": boom, "Bb": boom,
                                   "Cc": 2000.0, "Dd": 1000.0})
        h = _do(self.P)
        assert h.sends[0][0] == 503
        assert len(rt._CACHE) == 0

    def test_one_failing_champion_is_the_503_not_a_smaller_average(
            self, monkeypatch):
        _fake_engine(monkeypatch, {"Aa": 2000.0, "Bb": ValueError("x"),
                                   "Cc": 1000.0, "Dd": 1000.0})
        assert _do(self.P).sends[0][0] == 503

    def test_every_champion_failing_is_the_503_not_no_champions(
            self, monkeypatch):
        boom = RuntimeError("x")
        _fake_engine(monkeypatch, {"Aa": boom, "Bb": boom,
                                   "Cc": boom, "Dd": boom})
        assert _do(self.P).sends[0][0] == 503

    def test_known_champion_key_error_is_the_503(self, monkeypatch):
        # A KeyError for a champion the snapshot DOES carry (e.g. an
        # abilities-snapshot miss) is an engine fault, not a caller typo.
        _fake_engine(monkeypatch, {"Aa": KeyError("abilities"), "Bb": 1.0,
                                   "Cc": 1.0, "Dd": 1.0})
        assert _do(self.P).sends[0][0] == 503

    @pytest.mark.parametrize("bad", [
        "1500", True, float("nan"), float("inf"), -1.0, [1.0],
    ])
    def test_ehp_not_a_finite_non_negative_real_is_the_503(
            self, monkeypatch, bad):
        _fake_engine(monkeypatch, {"Aa": bad, "Bb": 1000.0,
                                   "Cc": 1000.0, "Dd": 1000.0})
        h = _do(self.P)
        assert h.sends[0][0] == 503
        assert len(rt._CACHE) == 0

    @pytest.mark.parametrize("bad", ["2", True, float("nan"), -0.5])
    def test_cc_seconds_not_a_finite_non_negative_real_is_the_503(
            self, monkeypatch, bad):
        _fake_engine(monkeypatch, {"Aa": 1000.0, "Bb": 1000.0,
                                   "Cc": 1000.0, "Dd": 1000.0},
                     cc={"Aa": bad})
        h = _do(self.P)
        assert h.sends[0][0] == 503
        assert len(rt._CACHE) == 0

    @pytest.mark.parametrize("ok_value,want", [(None, 500.0), (0, 500.0),
                                               (3000, 2000.0),
                                               (1500.5, 1250.25)])
    def test_valid_engine_values_still_score(self, monkeypatch, ok_value,
                                             want):
        _fake_engine(monkeypatch, {"Aa": ok_value, "Bb": 1000.0,
                                   "Cc": 1000.0, "Dd": 1000.0})
        body = _do(self.P).payload()
        assert body["ok"] is True
        assert body["ally_avg_cc_blended_ehp"] == want

    def test_unknown_champion_is_still_skipped(self, monkeypatch):
        _fake_engine(monkeypatch, {"Aa": 2000.0, "Cc": 1000.0})
        body = _do(_P + "?ally=Aa,NotAChamp&enemy=Cc").payload()
        assert body["ok"] is True
        assert body["ally_avg_cc_blended_ehp"] == 2000.0
        assert body["ratio"] == 2.0

    def test_all_unknown_is_still_no_champions(self, monkeypatch):
        _fake_engine(monkeypatch, {"Aa": 2000.0})
        body = _do(_P + "?ally=Zz&enemy=Yy").payload()
        assert body == {"ok": False, "mode": "ARAM",
                        "reason": "no_champions", "cached": False,
                        "elapsed_ms": body["elapsed_ms"]}

    def test_real_unknown_champion_is_still_skipped(self):
        solo = _do(_P + "?ally=Annie&enemy=Aatrox").payload()
        rt._reset_caches()
        mixed = _do(_P + "?ally=Annie,NotAChamp&enemy=Aatrox").payload()
        assert _strip_volatile(mixed) == _strip_volatile(solo)


# ------------------------------------------------------- characterization
class TestOrderIndependentBody:
    A = _P + "?ally=Aa,Bb,Cc&enemy=Dd"
    B = _P + "?ally=Cc,Bb,Aa&enemy=Dd"

    def test_permuted_roster_computes_the_same_body(self, monkeypatch):
        _fake_engine(monkeypatch, {"Aa": 0.1, "Bb": 0.2, "Cc": 0.3,
                                   "Dd": 0.6})
        fresh_a = _strip_volatile(_do(self.A).payload())
        rt._reset_caches()
        fresh_b = _strip_volatile(_do(self.B).payload())
        assert fresh_a == fresh_b
        rt._reset_caches()
        _do(self.A)
        hit = _do(self.B).payload()
        assert hit["cached"] is True
        assert _strip_volatile(hit) == fresh_b

    def test_real_permuted_roster_computes_the_same_body(self):
        a = _strip_volatile(_do(
            _P + "?ally=Annie,Galio,Leona&enemy=Aatrox,Garen").payload())
        rt._reset_caches()
        b = _strip_volatile(_do(
            _P + "?ally=Leona,Annie,Galio&enemy=Garen,Aatrox").payload())
        assert a == b


def test_this_file_is_ascii_lf():
    raw = pathlib.Path(__file__).read_bytes()
    assert all(b < 0x80 for b in raw)
    assert b"\r\n" not in raw


def test_real_time_module_untouched():
    assert rt.time is _real_time
