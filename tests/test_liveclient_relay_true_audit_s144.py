"""s144 true-audit of tools/liveclient_relay.py (S144-T-2347..2353).

The relay is started by the rc-shell service host under pythonw (stdout on
DEVNULL) with restart=always, so a crash at import is a silent restart loop
and a per-tick error is the only signal in logs/liveclient_relay.log. Each
class below pins one finding: it failed against the pre-audit relay.
"""
from __future__ import annotations

import http.server
import json
import logging
import threading
import urllib.error

import pytest

import tools.liveclient_relay as relay
from tests._module_view import bind_urlopen

class _NoLiveUpload:
    def open(self, *a, **k):
        raise AssertionError("a test reached the real upload opener")


@pytest.fixture(autouse=True)
def _no_live_upload(monkeypatch):
    """No test may POST to the live :8889 vision server."""
    monkeypatch.setattr(relay, "_DIRECT", _NoLiveUpload())


@pytest.fixture
def no_env_token(monkeypatch):
    monkeypatch.delenv("RC_VISION_TOKEN", raising=False)


def _files(monkeypatch, tmp_path, *contents: bytes):
    paths = []
    for i, data in enumerate(contents):
        p = tmp_path / f"tok{i}.txt"
        p.write_bytes(data)
        paths.append(p)
    monkeypatch.setattr(relay, "_token_candidates", lambda: list(paths))
    return paths


class TestTokenResolver:
    """S144-T-2347: a token source that cannot be sent is skipped, never raised."""

    def test_empty_file_does_not_raise_and_next_file_is_used(
            self, monkeypatch, tmp_path, no_env_token):
        _files(monkeypatch, tmp_path, b"", b"tok-second\n")
        assert relay._resolve_auth_token() == "tok-second"

    def test_non_utf8_file_is_skipped(self, monkeypatch, tmp_path, no_env_token, caplog):
        _files(monkeypatch, tmp_path, b"\xff\xfe\x00bad", b"tok-ok")
        with caplog.at_level(logging.WARNING, logger="liveclient_relay"):
            assert relay._resolve_auth_token() == "tok-ok"
        assert "unreadable" in caplog.text

    def test_bom_is_not_part_of_the_token(self, monkeypatch, tmp_path, no_env_token):
        _files(monkeypatch, tmp_path, b"\xef\xbb\xbfabc123\r\n")
        assert relay._resolve_auth_token() == "abc123"

    def test_blank_env_falls_through_to_the_file(self, monkeypatch, tmp_path):
        monkeypatch.setenv("RC_VISION_TOKEN", "   ")
        _files(monkeypatch, tmp_path, b"from-file\n")
        assert relay._resolve_auth_token() == "from-file"

    def test_unsendable_token_is_ignored_and_never_logged(
            self, monkeypatch, tmp_path, caplog):
        monkeypatch.setenv("RC_VISION_TOKEN", "sec ret\x07val")
        _files(monkeypatch, tmp_path, "caf\u00e9-secret\n".encode())
        with caplog.at_level(logging.WARNING, logger="liveclient_relay"):
            assert relay._resolve_auth_token() == ""
        assert "secret" not in caplog.text
        assert "ret" not in caplog.text.replace("RC_VISION_TOKEN", "")

    def test_valid_env_still_wins(self, monkeypatch, tmp_path):
        monkeypatch.setenv("RC_VISION_TOKEN", "  env-tok  ")
        _files(monkeypatch, tmp_path, b"file-tok")
        assert relay._resolve_auth_token() == "env-tok"

    def test_missing_file_is_not_an_error(self, monkeypatch, tmp_path, no_env_token):
        monkeypatch.setattr(relay, "_token_candidates",
                            lambda: [tmp_path / "absent.txt", tmp_path])
        assert relay._resolve_auth_token() == ""


class TestPayload:
    """S144-T-2348: only a bounded JSON object is uploaded."""

    @pytest.mark.parametrize(("body", "why"), [
        (b"not json", "not JSON"),
        (b"[1, 2]", "not a JSON object"),
        (b"null", "not a JSON object"),
        (b"[" * 100000 + b"]" * 100000, "not JSON"),
        (b"\xff\xfe\x00", "not JSON"),
    ])
    def test_junk_is_refused(self, body, why):
        assert why in relay._payload_problem(body)

    def test_oversized_is_refused(self, monkeypatch):
        monkeypatch.setattr(relay, "MAX_PAYLOAD_BYTES", 8)
        assert "over 8 bytes" in relay._payload_problem(b'{"a": "123456"}')

    def test_object_is_accepted(self):
        assert relay._payload_problem(b'{"activePlayer": {}}') is None

    def test_try_one_reads_bounded_and_refuses_a_list(self, monkeypatch):
        reads = []

        class _Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n=-1):
                reads.append(n)
                return b"[]"

        bind_urlopen(monkeypatch, relay, lambda *a, **k: _Resp())
        payload, status = relay._try_one("http://127.0.0.1:2999/x")
        assert payload is None
        assert status == "payload is not a JSON object"
        assert reads == [relay.MAX_PAYLOAD_BYTES + 1]


class _Reply:
    def __init__(self, body: bytes):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.body if n < 0 else self.body[:n]


class TestUploadAck:
    """S144-T-2348: a 200 that is not {"ok": true} is a failed upload."""

    @pytest.fixture
    def reply(self, monkeypatch):
        def _set(body: bytes):
            monkeypatch.setattr(relay._DIRECT, "open", lambda *a, **k: _Reply(body))
        return _set

    def test_ok_reply_returns(self, reply):
        reply(b'{"ok": true, "size": 2, "ts": 1.0}')
        relay.upload(b"{}")

    def test_server_error_token_raises(self, reply):
        reply(b'{"error": "bad_body"}')
        with pytest.raises(relay._UploadRejectedError, match=r"^bad_body$"):
            relay.upload(b"{}")

    @pytest.mark.parametrize("body", [
        b"", b"<html>", b'{"ok": 1}', b"[true]",
        b'{"error": "Traceback (most recent call last): secret"}',
    ])
    def test_unreadable_or_odd_reply_is_not_echoed(self, reply, body):
        reply(body)
        with pytest.raises(relay._UploadRejectedError, match=r"^unreadable reply$"):
            relay.upload(b"{}")


class _Sink(http.server.BaseHTTPRequestHandler):
    hits: list = []

    def do_POST(self):  # noqa: N802 - stdlib handler name
        n = int(self.headers.get("Content-Length") or 0)
        self.rfile.read(n)
        type(self).hits.append((self.path, self.headers.get("X-RC-Token")))
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


def _serve(handler):
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


class TestUploadSkipsProxy:
    """S144-T-2350: the token-bearing POST never goes through a proxy."""

    def test_http_proxy_env_does_not_see_the_upload(self, monkeypatch):
        class Target(_Sink):
            hits = []

        class Proxy(_Sink):
            hits = []

        target, proxy = _serve(Target), _serve(Proxy)
        try:
            monkeypatch.setenv("HTTP_PROXY", f"http://127.0.0.1:{proxy.server_port}")
            monkeypatch.delenv("NO_PROXY", raising=False)
            monkeypatch.delenv("no_proxy", raising=False)
            monkeypatch.setenv(
                "RC_VISION_UPLOAD_URL",
                f"http://127.0.0.1:{target.server_port}/upload-liveclient")
            monkeypatch.setattr(relay._token, "value", "tok-x")
            # Built AFTER the proxy env is set: a default opener reads it then.
            monkeypatch.setattr(relay, "_DIRECT", relay._build_direct_opener())
            relay.upload(b"{}")
        finally:
            target.shutdown()
            proxy.shutdown()
            target.server_close()
            proxy.server_close()
        assert Proxy.hits == []
        assert Target.hits == [("/upload-liveclient", "tok-x")]


@pytest.fixture
def fresh_state(monkeypatch):
    monkeypatch.setattr(relay, "_upload_log", relay._FailureLog("upload"))
    monkeypatch.setattr(relay, "_token", relay._Token("old-tok"))
    monkeypatch.setattr(relay, "fetch_live", lambda: b'{"a": 1}')


def _http_error(code):
    return urllib.error.HTTPError("http://x", code, "Unauthorized", {}, None)


class TestTickLogging:
    """S144-T-2351: a repeated upload failure is one ERROR, then DEBUG."""

    def test_repeat_failure_logs_one_error_then_recovery(
            self, monkeypatch, caplog, fresh_state):
        def boom(_data):
            raise ConnectionRefusedError(10061, "refused")

        monkeypatch.setattr(relay, "upload", boom)
        with caplog.at_level(logging.DEBUG, logger="liveclient_relay"):
            for _ in range(5):
                relay._tick()
            errors = [r for r in caplog.records if r.levelno == logging.ERROR]
            assert len(errors) == 1
            assert "ConnectionRefusedError" in errors[0].getMessage()
            monkeypatch.setattr(relay, "upload", lambda _d: None)
            relay._tick()
        assert any(r.levelno == logging.INFO and "recovered" in r.getMessage()
                   for r in caplog.records)

    def test_changed_failure_logs_again(self, monkeypatch, caplog, fresh_state):
        excs = iter([_http_error(503), _http_error(503),
                     relay._UploadRejectedError("bad_body")])

        def boom(_data):
            raise next(excs)

        monkeypatch.setattr(relay, "upload", boom)
        with caplog.at_level(logging.ERROR, logger="liveclient_relay"):
            for _ in range(3):
                relay._tick()
        msgs = [r.getMessage() for r in caplog.records]
        assert len(msgs) == 2
        assert "rejected by the vision server: bad_body" in msgs[1]

    def test_tick_never_raises(self, monkeypatch, fresh_state):
        def boom(_data):
            raise RuntimeError("x")

        monkeypatch.setattr(relay, "upload", boom)
        assert relay._tick() <= relay.INTERVAL


class TestTokenRereadOn401:
    """S144-T-2349: a 401 re-reads the token, at most once per REREAD_S."""

    def test_401_picks_up_a_rotated_token(self, monkeypatch, fresh_state):
        reads = []

        def resolve():
            reads.append(1)
            return "new-tok"

        def deny(_data):
            raise _http_error(401)

        monkeypatch.setattr(relay, "_resolve_auth_token", resolve)
        monkeypatch.setattr(relay, "upload", deny)
        relay._tick()
        assert relay._token.value == "new-tok"
        relay._tick()
        relay._tick()
        assert len(reads) == 1

    def test_non_401_does_not_reread(self, monkeypatch, fresh_state):
        monkeypatch.setattr(relay, "_resolve_auth_token", lambda: "new-tok")

        def deny(_data):
            raise _http_error(503)

        monkeypatch.setattr(relay, "upload", deny)
        relay._tick()
        assert relay._token.value == "old-tok"

    def test_blank_reread_keeps_the_old_token(self, monkeypatch):
        tok = relay._Token("old-tok")
        monkeypatch.setattr(relay, "_resolve_auth_token", lambda: "")
        assert tok.after_401(100.0) is False
        assert tok.value == "old-tok"


class TestPacing:
    """S144-T-2353: a backward clock step never stretches the sleep."""

    def test_backward_monotonic_step_caps_at_interval(self, monkeypatch, fresh_state):
        clock = iter([1000.0, 0.0, 0.0, 0.0])
        monkeypatch.setattr(relay.time, "monotonic", lambda: next(clock))
        monkeypatch.setattr(relay, "upload", lambda _d: None)
        assert relay._tick() == relay.INTERVAL

    def test_paced_on_monotonic_not_wall_clock(self, monkeypatch, fresh_state):
        monkeypatch.setattr(relay.time, "time", lambda: pytest.fail("wall clock read"))
        monkeypatch.setattr(relay, "upload", lambda _d: None)
        assert 0.1 <= relay._tick() <= relay.INTERVAL

    def test_loop_runs_bounded_ticks(self, monkeypatch, fresh_state):
        slept = []
        monkeypatch.setattr(relay.time, "sleep", slept.append)
        monkeypatch.setattr(relay, "upload", lambda _d: None)
        relay.loop(ticks=3)
        assert len(slept) == 3


class TestUploadTarget:
    """S144-T-2352: a blank override is the default; a junk one stops start."""

    @pytest.mark.parametrize("val", ["", "   "])
    def test_blank_override_is_default(self, monkeypatch, val):
        monkeypatch.setenv("RC_VISION_UPLOAD_URL", val)
        assert relay._upload_url() == "http://127.0.0.1:8889/upload-liveclient"

    @pytest.mark.parametrize("url", [
        "file:///srv/x", "ftp://127.0.0.1/x", "http://", "127.0.0.1:8889",
        "http://[::1/x",
        # s197: a bad port failed on every tick instead of once at start.
        "http://127.0.0.1:abc/x", "http://127.0.0.1:99999/x", "http://127.0.0.1:0/x",
        # s197: the upload carries the vision token, so loopback only.
        "http://192.0.2.5:8889/x", "https://rc-host:8889/x",
        "http://u@127.0.0.1:8889/x",
    ])
    def test_junk_target_is_a_problem(self, url):
        assert relay._upload_url_problem(url)

    @pytest.mark.parametrize("url", [
        "http://127.0.0.1:8889/upload-liveclient", "https://localhost:8889/x",
        "http://[::1]:8889/x", "http://127.0.0.1/x",
    ])
    def test_good_target_is_fine(self, url):
        assert relay._upload_url_problem(url) is None

    @pytest.mark.parametrize("url", [
        "file:///srv/x", "http://127.0.0.1:abc/x", "http://192.0.2.5:8889/x",
    ])
    def test_main_refuses_junk_target(self, monkeypatch, url):
        monkeypatch.setattr(relay, "_token", relay._Token("tok"))
        monkeypatch.setenv("RC_VISION_UPLOAD_URL", url)
        monkeypatch.setattr(relay, "loop", lambda: pytest.fail("loop started"))
        with pytest.raises(SystemExit) as exc:
            relay.main()
        assert exc.value.code == 2

    def test_main_refuses_no_token(self, monkeypatch):
        monkeypatch.setattr(relay, "_token", relay._Token(""))
        monkeypatch.setattr(relay, "loop", lambda: pytest.fail("loop started"))
        with pytest.raises(SystemExit) as exc:
            relay.main()
        assert exc.value.code == 2


def test_module_reply_json_contract_matches_server():
    """The ack shape the relay accepts is the one handle_upload_liveclient returns."""
    from vision_server import _relay as server
    reply = server.handle_upload_liveclient(json.dumps({"a": 1}).encode())
    assert reply.get("ok") is True
    bad = server.handle_upload_liveclient(b"[1]")
    assert relay._REPLY_TOKEN_RE.fullmatch(bad["error"])
