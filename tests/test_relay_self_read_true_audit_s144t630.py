"""s144 true-audit cycle 630 - vision_server/_relay.py second pass.

First pass: lane 8 cycle 25 (tests/test_relay_lane8_cycle25.py). This pass
pins four weaknesses of the 1-PC :2999 self-read and the liveclient cache:

- S144-T-2581: the self-read read Riot's :2999 body with an unbounded
  ``r.read()``. The relay agent reading the same endpoint caps it at
  10 MiB (tools/liveclient_relay.py MAX_PAYLOAD_BYTES, S144-T-2348) and the
  upload route caps the same body at 10 MiB (vision_server/_http.py
  MAX_BODY_BYTES); the in-process sibling had no cap.
- S144-T-2582: the 1.0 s timeout bounds each socket operation, not the read,
  so a body that keeps trickling held the caller for as long as it trickled.
- S144-T-2583: a self-read that started before an agent push landed wrote
  over that newer push afterwards, with the older pre-fetch timestamp.
- S144-T-2584: an empty JSON object was cached with a fresh timestamp. GET
  /latest-liveclient serves an empty ``data`` as 404 "no_liveclient_yet", so
  the cache held nothing usable while its fresh ts suppressed the self-heal,
  the same class cycle 25 closed for a truthy non-object.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

import pytest

from tests._module_view import bind_urlopen
from vision_server import _http, _relay


class _FakeResponse:
    """A urlopen() result serving ``body`` in ``chunk``-sized reads."""

    def __init__(self, body, chunk=None, on_read=None):
        self._body = body
        self._pos = 0
        self._chunk = chunk
        self._on_read = on_read
        self.amts = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, amt=None):
        self.amts.append(amt)
        if self._on_read is not None:
            self._on_read()
        size = len(self._body) - self._pos if amt is None or amt < 0 else amt
        if self._chunk is not None:
            size = min(size, self._chunk)
        out = self._body[self._pos:self._pos + size]
        self._pos += len(out)
        return out


@pytest.fixture
def relay(monkeypatch):
    _relay._reset_self_read_state()
    monkeypatch.setattr(_relay, "GAME_HOST", "127.0.0.1")
    yield _relay
    _relay._reset_self_read_state()


def _serve(monkeypatch, resp):
    def _urlopen(req, context=None, timeout=None):
        return resp
    bind_urlopen(monkeypatch, _relay, _urlopen)


# -- characterization (green before the change) -----------------------------
class TestSelfReadCharacterization:
    def test_small_object_body_is_parsed(self, relay, monkeypatch):
        _serve(monkeypatch, _FakeResponse(b'{"gameData": {"gameTime": 3.5}}'))
        assert relay._fetch_liveclient_direct() == {"gameData": {"gameTime": 3.5}}

    @pytest.mark.parametrize("body", [b"[1, 2]", b'"x"', b"5", b"null", b"{bad"])
    def test_non_object_or_bad_json_is_none(self, relay, monkeypatch, body):
        _serve(monkeypatch, _FakeResponse(body))
        assert relay._fetch_liveclient_direct() is None

    def test_connection_refused_is_none(self, relay, monkeypatch):
        def _urlopen(req, context=None, timeout=None):
            raise urllib.error.URLError(ConnectionRefusedError(10061, "refused"))
        bind_urlopen(monkeypatch, _relay, _urlopen)
        assert relay._fetch_liveclient_direct() is None

    def test_http_404_is_none(self, relay, monkeypatch):
        def _urlopen(req, context=None, timeout=None):
            raise urllib.error.HTTPError(relay._LIVE_API_URL, 404, "nf", {}, None)
        bind_urlopen(monkeypatch, _relay, _urlopen)
        assert relay._fetch_liveclient_direct() is None

    def test_non_empty_upload_is_cached(self, relay):
        out = relay.handle_upload_liveclient(b'{"gameData": {"gameTime": 1}}')
        assert out["ok"] is True
        assert relay.get_latest_liveclient()["data"] == {"gameData": {"gameTime": 1}}


# -- S144-T-2581: the :2999 body is read under a cap -------------------------
class TestSelfReadByteCap:
    def test_cap_matches_the_upload_route_and_the_relay_agent(self, relay):
        assert relay._SELF_READ_MAX_BYTES == _http.MAX_BODY_BYTES == 10 * 1024 * 1024

    def test_body_over_the_cap_is_refused(self, relay, monkeypatch):
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", 64)
        body = json.dumps({"pad": "x" * 100}).encode()
        _serve(monkeypatch, _FakeResponse(body))
        assert relay._fetch_liveclient_direct() is None

    def test_body_at_the_cap_is_accepted(self, relay, monkeypatch):
        body = json.dumps({"pad": "x" * 100}).encode()
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", len(body))
        _serve(monkeypatch, _FakeResponse(body, chunk=7))
        assert relay._fetch_liveclient_direct() == {"pad": "x" * 100}

    def test_one_byte_over_the_cap_is_refused(self, relay, monkeypatch):
        body = json.dumps({"pad": "x" * 100}).encode()
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", len(body) - 1)
        _serve(monkeypatch, _FakeResponse(body, chunk=7))
        assert relay._fetch_liveclient_direct() is None

    def test_no_read_is_unbounded(self, relay, monkeypatch):
        resp = _FakeResponse(b'{"gameData": {}}', chunk=4)
        _serve(monkeypatch, resp)
        relay._fetch_liveclient_direct()
        assert resp.amts
        assert all(isinstance(a, int) and 0 < a <= relay._SELF_READ_MAX_BYTES + 1
                   for a in resp.amts), resp.amts

    def test_never_reads_past_cap_plus_one(self, relay, monkeypatch):
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", 10)
        resp = _FakeResponse(b"{" + b" " * 1000 + b"}")
        _serve(monkeypatch, resp)
        assert relay._fetch_liveclient_direct() is None
        assert resp._pos <= 11

    def test_over_cap_refusal_is_logged(self, relay, monkeypatch, caplog):
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", 8)
        _serve(monkeypatch, _FakeResponse(b'{"a": "0123456789"}'))
        with caplog.at_level("WARNING", logger=relay.log.name):
            assert relay._fetch_liveclient_direct() is None
        assert any("self-read" in r.getMessage() for r in caplog.records)

    def test_refusal_log_is_throttled(self, relay, monkeypatch, caplog):
        state = {"mono": 500.0}
        real_time = _relay.time.time

        class _Clock:
            @staticmethod
            def time():
                return real_time()

            @staticmethod
            def monotonic():
                return state["mono"]

        monkeypatch.setattr(_relay, "time", _Clock)
        monkeypatch.setattr(relay, "_SELF_READ_MAX_BYTES", 8)

        def _refused():
            _serve(monkeypatch, _FakeResponse(b'{"a": "0123456789"}'))
            assert relay._fetch_liveclient_direct() is None

        def _count():
            return sum("self-read" in r.getMessage() for r in caplog.records)

        with caplog.at_level("WARNING", logger=relay.log.name):
            _refused()
            state["mono"] += 1.5
            _refused()
            assert _count() == 1
            state["mono"] += relay._REFUSAL_LOG_EVERY_S
            _refused()
            assert _count() == 2


# -- S144-T-2582: the read has a whole-body deadline -------------------------
class TestSelfReadDeadline:
    def _clock(self, monkeypatch, step):
        state = {"mono": 1000.0}
        real_time = _relay.time.time

        class _Clock:
            @staticmethod
            def time():
                return real_time()

            @staticmethod
            def monotonic():
                return state["mono"]

        monkeypatch.setattr(_relay, "time", _Clock)

        def _tick():
            state["mono"] += step
        return _tick

    def test_trickling_body_is_abandoned_at_the_deadline(self, relay, monkeypatch):
        tick = self._clock(monkeypatch, step=0.5)
        body = b'{"pad": "' + b"x" * 400 + b'"}'
        resp = _FakeResponse(body, chunk=1, on_read=tick)
        _serve(monkeypatch, resp)
        assert relay._fetch_liveclient_direct() is None
        # Stopped near the deadline, not after the 400-byte trickle.
        assert len(resp.amts) <= int(relay._SELF_READ_DEADLINE_S / 0.5) + 2

    def test_slow_single_read_past_the_deadline_is_refused(self, relay, monkeypatch, caplog):
        tick = self._clock(monkeypatch, step=relay._SELF_READ_DEADLINE_S + 1.0)
        resp = _FakeResponse(b'{"gameData": {}}', on_read=tick)
        _serve(monkeypatch, resp)
        with caplog.at_level("WARNING", logger=relay.log.name):
            assert relay._fetch_liveclient_direct() is None
        assert any("self-read" in r.getMessage() for r in caplog.records)

    def test_body_inside_the_deadline_is_accepted(self, relay, monkeypatch):
        tick = self._clock(monkeypatch, step=0.01)
        resp = _FakeResponse(b'{"gameData": {"gameTime": 2}}', chunk=8, on_read=tick)
        _serve(monkeypatch, resp)
        assert relay._fetch_liveclient_direct() == {"gameData": {"gameTime": 2}}

    def test_deadline_is_bounded_and_above_the_socket_timeout(self, relay):
        assert relay._SELF_READ_TIMEOUT_S < relay._SELF_READ_DEADLINE_S <= 3.0


# -- S144-T-2583: a self-read never overwrites a newer push ------------------
class TestSelfReadDoesNotOverwriteNewerPush:
    def test_push_landing_during_the_fetch_wins(self, relay, monkeypatch):
        pushed = {"gameData": {"gameTime": 99}}

        def _fetch():
            # The agent push lands while the :2999 read is in flight.
            assert relay.handle_upload_liveclient(json.dumps(pushed).encode())["ok"]
            return {"gameData": {"gameTime": 1}}

        monkeypatch.setattr(relay, "_fetch_liveclient_direct", _fetch)
        out = relay._maybe_self_read()
        cached = relay.get_latest_liveclient()
        assert cached["data"] == pushed
        assert cached["source"] == "agent_push"
        assert out is not None and out["data"] == pushed

    def test_cache_ts_never_moves_backward(self, relay, monkeypatch):
        holder = {}

        def _fetch():
            holder["ack"] = relay.handle_upload_liveclient(b'{"gameData": {"g": 1}}')
            return {"gameData": {"g": 0}}

        monkeypatch.setattr(relay, "_fetch_liveclient_direct", _fetch)
        relay._maybe_self_read()
        with relay._liveclient_lock:
            ts = relay._liveclient["ts"]
        assert ts == holder["ack"]["ts"]

    def test_an_overlapping_newer_self_read_is_not_overwritten(self, relay, monkeypatch):
        # Two self-reads overlap when a fetch outlives the 1.5 s throttle: the
        # one that started first must not overwrite the one that finished first.
        depth = {"n": 0}

        def _fetch():
            depth["n"] += 1
            if depth["n"] == 1:
                with relay._self_read_lock:
                    relay._last_self_read_attempt = float("-inf")
                assert relay._maybe_self_read()["data"] == {"g": "inner"}
                return {"g": "outer"}
            return {"g": "inner"}

        monkeypatch.setattr(relay, "_fetch_liveclient_direct", _fetch)
        relay._maybe_self_read()
        assert relay.get_latest_liveclient()["data"] == {"g": "inner"}

    def test_self_read_without_a_racing_push_still_populates(self, relay, monkeypatch):
        monkeypatch.setattr(relay, "_fetch_liveclient_direct",
                            lambda: {"gameData": {"gameTime": 7}})
        out = relay._maybe_self_read()
        assert out["data"] == {"gameData": {"gameTime": 7}}
        assert out["source"] == "self_read"

    def test_self_read_after_an_earlier_push_still_populates(self, relay, monkeypatch):
        relay.handle_upload_liveclient(b'{"gameData": {"gameTime": 1}}')
        monkeypatch.setattr(relay, "_fetch_liveclient_direct",
                            lambda: {"gameData": {"gameTime": 8}})
        out = relay._maybe_self_read()
        assert out["data"] == {"gameData": {"gameTime": 8}}
        assert relay.get_latest_liveclient()["source"] == "self_read"


# -- S144-T-2584: an empty object never suppresses the self-heal -------------
class TestEmptyObjectIsNotASnapshot:
    def test_empty_object_upload_is_refused(self, relay):
        assert relay.handle_upload_liveclient(b"{}") == {"error": "bad_body"}

    def test_empty_object_upload_keeps_the_last_good_snapshot(self, relay, monkeypatch):
        monkeypatch.setattr(relay, "_fetch_liveclient_direct", lambda: None)
        relay.handle_upload_liveclient(b'{"gameData": {"gameTime": 4}}')
        relay.handle_upload_liveclient(b" {} ")
        assert relay.get_latest_liveclient()["data"] == {"gameData": {"gameTime": 4}}

    def test_empty_object_upload_does_not_suppress_the_self_read(self, relay, monkeypatch):
        calls = []

        def _fetch():
            calls.append(1)
            return {"gameData": {"gameTime": 5}}

        monkeypatch.setattr(relay, "_fetch_liveclient_direct", _fetch)
        relay.handle_upload_liveclient(b"{}")
        out = relay.get_latest_liveclient()
        assert calls == [1]
        assert out["data"] == {"gameData": {"gameTime": 5}}

    def test_empty_object_from_2999_is_not_cached(self, relay, monkeypatch):
        _serve(monkeypatch, _FakeResponse(b"{}"))
        assert relay._fetch_liveclient_direct() is None

    def test_empty_object_refusal_is_counted(self, relay):
        from vision_server import _stats as stats_mod
        with stats_mod._stats_lock:
            before = stats_mod._stats["liveclient_upload"].get("errors", 0)
        relay.handle_upload_liveclient(b"{}")
        with stats_mod._stats_lock:
            after = stats_mod._stats["liveclient_upload"].get("errors", 0)
        assert after == before + 1
