"""s144 true-audit cycle 358: ``vision_server/_http.py``, the :8889 handler.

Exercised against the REAL ``Handler`` on an ephemeral loopback port, with the
sync inbox pointed at ``tmp_path`` (``_http.SYNC_DIR`` is monkeypatched) and
the monitor page path pointed there too, so nothing reaches the checkout.

Findings pinned here (S144-T-1106..1115):

1106  A chunked POST or PUT carries no Content-Length, so the body was never
      read: POST /lcu-cmd queued ``{}`` as a command and PUT TRUNCATED the
      target file to zero bytes. The dashboard closed the same hole in 2026-08
      (``dashboard/_handler.py`` do_POST, 411, EVERY Transfer-Encoding line).
1107  An EMPTY POST /lcu-cmd body was parsed as ``{}`` and queued.
1108  A ``cmd`` that is not a str (list, dict) was queued; the RC-LCUAgent
      tests ``cmd.get("cmd") in LATENCY_SENSITIVE_CMDS`` (a set) OUTSIDE its
      per-command try, so an unhashable value raised out of the drain loop:
      the bad command and every LATER command of that drained batch were
      lost (earlier ones had already run).
1109  /lcu-cmd-done recorded a result under any JSON id (None, "7", True,
      1.5); none of those can ever be looked up by the int-only GET.
1110  A non-ASCII X-RC-Token made ``hmac.compare_digest`` raise TypeError: no
      reply at all instead of a 401.
1111  /lcu-cmd-result read ``int()`` of the id, so "1_0" asked for 10 and
      "+7" / "-7" were ids; a bad id after a good one was skipped.
1112  PUT took any final path segment as the file name: "" / "." wrote to the
      inbox DIRECTORY (500), "x.txt:ads" wrote an NTFS alternate stream, a
      reserved device name wrote to the device, "x." lost its dot, and a
      query string became part of the name.
1113  PUT wrote the inbox file and the monitor page in place; both are read by
      other parties mid-write.
1114  /sync/list, /sync/get and every other GET raised out of do_GET on an
      OSError or an unexpected error, so the client got a dropped connection
      and no reply.
1115  Content-Length went through int(): "+2" and "1_0" (10 bytes) were
      lengths, and two disagreeing Content-Length lines used the first.
"""
from __future__ import annotations

import json
import socket
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from vision_server import _http, _relay
from vision_server._config import AUTH_HEADER, AUTH_TOKEN

_TOK = AUTH_HEADER.encode() + b": " + AUTH_TOKEN.encode() + b"\r\n"


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    d = tmp_path / "inbox"
    d.mkdir()
    monkeypatch.setattr(_http, "SYNC_DIR", d)
    monkeypatch.setattr(_http, "MONITOR_HTML_PATH", tmp_path / "moon_monitor.html")
    return d


class _KeepAliveHandler(_http.Handler):
    """The real Handler speaking HTTP/1.1, to pin the close-on-refusal
    defense in depth (the shipped Handler is HTTP/1.0 and closes anyway)."""

    protocol_version = "HTTP/1.1"


@pytest.fixture
def server(inbox):
    yield from _serve(_http.Handler)


@pytest.fixture
def server_http11(inbox):
    yield from _serve(_KeepAliveHandler)


def _serve(handler_cls):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    with _relay._lcu_cmd_lock:
        _relay._lcu_cmd_queue.clear()
        _relay._lcu_cmd_results.clear()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)
        with _relay._lcu_cmd_lock:
            _relay._lcu_cmd_queue.clear()
            _relay._lcu_cmd_results.clear()


def _raw(port: int, data: bytes, timeout: float = 6.0) -> bytes:
    """Send hand-built bytes; return everything the server sends back."""
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    out = b""
    try:
        s.sendall(data)
        s.settimeout(timeout)
        while True:
            try:
                chunk = s.recv(65536)
            except (socket.timeout, ConnectionError):
                break
            if not chunk:
                break
            out += chunk
    finally:
        s.close()
    return out


def _status(resp: bytes) -> int | None:
    line = resp.split(b"\r\n", 1)[0].split()
    return int(line[1]) if len(line) >= 2 and line[1].isdigit() else None


def _body(resp: bytes) -> bytes:
    return resp.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in resp else b""


def _req(port, path, body=None, method=None, headers=None):
    h = {AUTH_HEADER: AUTH_TOKEN}
    h.update(headers or {})
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=body, headers=h,
        method=method or ("POST" if body is not None else "GET"))
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, resp.read(), resp.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read(), e.headers


# -- 1106 chunked bodies ------------------------------------------------------

def test_chunked_post_lcu_cmd_is_411_and_queues_nothing(server):
    resp = _raw(server,
                b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                b"10\r\n{\"cmd\": \"x\"}   \r\n0\r\n\r\n")
    assert _status(resp) == 411
    assert json.loads(_body(resp)) == {"error": "length required"}
    assert len(_relay._lcu_cmd_queue) == 0


def test_chunked_hidden_behind_a_first_identity_line_is_411(server):
    # Message.get returns only the FIRST of a repeated header.
    resp = _raw(server,
                b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + b"Transfer-Encoding: identity\r\n"
                b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                b"0\r\n\r\n")
    assert _status(resp) == 411
    assert len(_relay._lcu_cmd_queue) == 0


def test_chunked_put_is_411_and_does_not_truncate(server, inbox):
    target = inbox / "note.md"
    target.write_bytes(b"keep me")
    resp = _raw(server,
                b"PUT /note.md HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + b"Transfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
                b"3\r\nnew\r\n0\r\n\r\n")
    assert _status(resp) == 411
    assert target.read_bytes() == b"keep me"


# -- 1115 Content-Length grammar, and refusals close the connection -----------

@pytest.mark.parametrize("cl_lines", [
    b"Content-Length: +2\r\n",
    b"Content-Length: 1_0\r\n",
    b"Content-Length: 0x2\r\n",
    b"Content-Length: 2\r\nContent-Length: 3\r\n",
])
def test_content_length_must_be_plain_digits_and_agree(server, cl_lines):
    resp = _raw(server,
                b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + cl_lines + b"Connection: close\r\n\r\n{}       ")
    assert _status(resp) == 400
    assert json.loads(_body(resp)) == {"error": "bad content-length"}
    assert len(_relay._lcu_cmd_queue) == 0


def test_repeated_equal_content_length_is_accepted(server):
    body = b'{"cmd": "x"}'
    n = str(len(body)).encode()
    resp = _raw(server,
                b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + b"Content-Length: " + n + b"\r\nContent-Length: " + n
                + b"\r\nConnection: close\r\n\r\n" + body)
    assert _status(resp) == 200
    assert len(_relay._lcu_cmd_queue) == 1


@pytest.mark.parametrize("srv_fixture", ["server", "server_http11"])
def test_refused_post_does_not_run_its_body_as_a_second_request(request,
                                                                srv_fixture):
    # The shipped Handler is HTTP/1.0, so the connection ends after one reply
    # anyway. Under HTTP/1.1 keep-alive the unread body of a 401 would be
    # parsed as the NEXT request; here that body is a well-formed, authorised
    # /lcu-cmd, and it must never be queued (_refuse_unread closes).
    server = request.getfixturevalue(srv_fixture)
    inner = b'{"cmd": "smuggled"}'
    smuggled = (b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n" + _TOK
                + b"Content-Length: " + str(len(inner)).encode()
                + b"\r\n\r\n" + inner)
    resp = _raw(server,
                b"POST /lcu-cmd HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + AUTH_HEADER.encode() + b": wrong\r\n"
                + b"Content-Length: " + str(len(smuggled)).encode()
                + b"\r\n\r\n" + smuggled)
    assert _status(resp) == 401
    assert resp.count(b"HTTP/1.") == 1
    assert len(_relay._lcu_cmd_queue) == 0


# -- 1107 / 1108 /lcu-cmd body shape -------------------------------------------

def test_empty_lcu_cmd_body_is_400_and_queues_nothing(server):
    status, body, _ = _req(server, "/lcu-cmd", b"")
    assert status == 400
    assert json.loads(body) == {"error": "body must be a JSON object"}
    assert len(_relay._lcu_cmd_queue) == 0


@pytest.mark.parametrize("cmd", [[1], {"a": 1}, 5, None, True])
def test_non_str_cmd_is_400_and_queues_nothing(server, cmd):
    status, body, _ = _req(server, "/lcu-cmd", json.dumps({"cmd": cmd}).encode())
    assert status == 400
    assert json.loads(body) == {"error": "cmd must be a string"}
    assert len(_relay._lcu_cmd_queue) == 0


def test_str_cmd_is_queued_verbatim(server):
    status, body, _ = _req(server, "/lcu-cmd", b'{"cmd": "accept_ready"}')
    assert status == 200
    assert isinstance(json.loads(body)["id"], int)
    assert [i["cmd"] for i in _relay._lcu_cmd_queue] == [{"cmd": "accept_ready"}]


# -- 1109 /lcu-cmd-done id -----------------------------------------------------

@pytest.mark.parametrize("payload", [
    {"result": {"ok": 1}},
    {"id": None, "result": 1},
    {"id": "7", "result": 1},
    {"id": True, "result": 1},
    {"id": 1.5, "result": 1},
    {"id": [1], "result": 1},
    {"id": 0, "result": 1},
    {"id": -3, "result": 1},
    {},
])
def test_lcu_cmd_done_needs_a_positive_int_id(server, payload):
    status, body, _ = _req(server, "/lcu-cmd-done", json.dumps(payload).encode())
    assert status == 400
    assert json.loads(body) == {"error": "id must be a positive integer"}
    assert _relay._lcu_cmd_results == {}


def test_empty_lcu_cmd_done_body_is_400(server):
    status, _, _ = _req(server, "/lcu-cmd-done", b"")
    assert status == 400
    assert _relay._lcu_cmd_results == {}


def test_lcu_cmd_done_round_trip(server):
    status, _, _ = _req(server, "/lcu-cmd-done", b'{"id": 7, "result": {"ok": 1}}')
    assert status == 200
    status, body, _ = _req(server, "/lcu-cmd-result?id=7")
    assert status == 200
    assert json.loads(body)["result"] == {"ok": 1}


# -- 1110 non-ASCII token -----------------------------------------------------

@pytest.mark.parametrize("request_line", [b"GET /sync/list", b"POST /lcu-cmd",
                                          b"PUT /x.md"])
def test_non_ascii_token_is_401_not_a_dropped_connection(server, request_line):
    resp = _raw(server,
                request_line + b" HTTP/1.1\r\nHost: 127.0.0.1\r\n"
                + AUTH_HEADER.encode() + b": \xe9" + AUTH_TOKEN.encode()
                + b"\r\nContent-Length: 2\r\nConnection: close\r\n\r\n{}")
    assert _status(resp) == 401
    assert len(_relay._lcu_cmd_queue) == 0


def test_correct_token_still_passes(server):
    status, _, _ = _req(server, "/sync/list")
    assert status == 200


# -- 1111 /lcu-cmd-result id ---------------------------------------------------

@pytest.mark.parametrize("query", ["id=1_0", "id=%2B7", "id=+7", "id=-7",
                                   "id=", "id=x&id=7", "id=7&id=8",
                                   "id=" + "9" * 19, "x=7"])
def test_lcu_cmd_result_id_must_be_plain_digits(server, query):
    with _relay._lcu_cmd_lock:
        for k in (7, 8, 10):
            _relay._lcu_cmd_results[k] = {"result": {"k": k}, "ts": 1.0}
    status, body, _ = _req(server, "/lcu-cmd-result?" + query)
    assert status == 400
    assert json.loads(body) == {"error": "id required"}


def test_lcu_cmd_result_plain_id_and_pending(server):
    with _relay._lcu_cmd_lock:
        _relay._lcu_cmd_results[10] = {"result": {"k": 10}, "ts": 1.0}
    status, body, _ = _req(server, "/lcu-cmd-result?id=10")
    assert status == 200 and json.loads(body)["result"] == {"k": 10}
    status, body, _ = _req(server, "/lcu-cmd-result?id=11")
    assert status == 404 and json.loads(body) == {"error": "pending"}
    status, _, _ = _req(server, "/lcu-cmd-result")
    assert status == 400


# -- 1112 / 1113 PUT name and write --------------------------------------------

@pytest.mark.parametrize("path", ["/", "/.", "/..", "/x.txt:ads", "/nul.txt",
                                  "/NUL", "/x.", "/.hidden",
                                  "/a%20b.md", "/" + "a" * 200])
def test_put_refuses_an_unsafe_file_name(server, inbox, path):
    status, body, _ = _req(server, path, b"payload", method="PUT")
    assert status == 400
    assert json.loads(body) == {"error": "bad file name"}
    assert sorted(p.name for p in inbox.iterdir()) == []


# The other device names are pinned on the helper, never sent over PUT: the
# pre-fix handler would have OPENED the device (COM1 can block).
@pytest.mark.parametrize("name", ["CON", "con.txt", "Aux.md", "prn", "com1.md",
                                  "COM9", "lpt1.log", "LPT9", "conin$",
                                  "CONOUT$.txt", "nul.tar.gz", "clock$"])
def test_put_name_helper_refuses_device_names(name):
    assert _http._put_file_name("/" + name) is None


@pytest.mark.parametrize("path,name", [
    ("/x.md", "x.md"), ("/a/b/c-1_2.txt", "c-1_2.txt"),
    ("/moon_monitor.html?x=1", "moon_monitor.html"), ("/com10.md", "com10.md"),
    ("/console.md", "console.md"), ("/2026-09-06-1918-from-X-note.md",
                                    "2026-09-06-1918-from-X-note.md"),
])
def test_put_name_helper_keeps_ordinary_names(path, name):
    assert _http._put_file_name(path) == name


def test_put_drops_the_query_string_from_the_name(server, inbox):
    status, _, _ = _req(server, "/notes/x.md?v=1", b"payload", method="PUT")
    assert status == 200
    assert sorted(p.name for p in inbox.iterdir()) == ["x.md"]
    assert (inbox / "x.md").read_bytes() == b"payload"


def test_put_writes_through_the_atomic_writer(server, inbox, monkeypatch):
    calls = []
    real = _http.atomic_write_bytes

    def spy(path, data):
        calls.append(Path(path))
        real(path, data)

    monkeypatch.setattr(_http, "atomic_write_bytes", spy)
    status, _, _ = _req(server, "/moon_monitor.html", b"<p>m</p>", method="PUT")
    assert status == 200
    assert calls == [_http.MONITOR_HTML_PATH, inbox / "moon_monitor.html"]
    assert _http.MONITOR_HTML_PATH.read_bytes() == b"<p>m</p>"
    assert (inbox / "moon_monitor.html").read_bytes() == b"<p>m</p>"
    assert sorted(p.name for p in inbox.iterdir()) == ["moon_monitor.html"]


def test_put_overwrites_an_existing_note_byte_exact(server, inbox):
    (inbox / "n.md").write_bytes(b"old")
    status, _, _ = _req(server, "/n.md", b"a\nb\n", method="PUT")
    assert status == 200
    assert (inbox / "n.md").read_bytes() == b"a\nb\n"


# -- 1114 GET failures answer -------------------------------------------------

def test_sync_list_on_a_missing_inbox_is_500_not_a_drop(server, tmp_path,
                                                        monkeypatch):
    monkeypatch.setattr(_http, "SYNC_DIR", tmp_path / "absent")
    status, body, _ = _req(server, "/sync/list")
    assert status == 500
    assert json.loads(body) == {"error": "internal error"}


def test_sync_get_read_error_is_500_not_a_drop(server, inbox, monkeypatch):
    (inbox / "locked.md").write_bytes(b"x")
    real = Path.read_bytes

    def boom(self):
        if self.name == "locked.md":
            raise PermissionError(13, "denied <repo>/secret/layout")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", boom)
    status, body, _ = _req(server, "/sync/get/locked.md")
    assert status == 500
    assert json.loads(body) == {"error": "internal error"}
    assert b"secret" not in body


def test_sync_get_names_its_content_type(server, inbox):
    (inbox / "a.md").write_bytes(b"hello")
    status, body, headers = _req(server, "/sync/get/a.md")
    assert status == 200 and body == b"hello"
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["X-Content-Type-Options"] == "nosniff"


def test_unexpected_get_error_is_a_500_without_its_text(server, monkeypatch):
    def boom():
        raise RuntimeError("internal-detail-xyz")

    monkeypatch.setattr(_http, "get_latest_liveclient", boom)
    status, body, _ = _req(server, "/latest-liveclient")
    assert status == 500
    assert json.loads(body) == {"error": "internal error"}
    assert b"internal-detail-xyz" not in body


def test_a_500_log_line_cannot_be_forged_by_the_error_text(server, monkeypatch,
                                                           caplog):
    def boom():
        raise RuntimeError("detail\nFORGED [ERROR] line")

    monkeypatch.setattr(_http, "get_latest_liveclient", boom)
    with caplog.at_level("ERROR", logger="moon_vision"):
        status, _, _ = _req(server, "/latest-liveclient")
    assert status == 500
    msgs = [r.getMessage() for r in caplog.records if r.name == "moon_vision"]
    assert any("FORGED" in m for m in msgs)
    assert not any("\n" in m for m in msgs)


def test_health_still_public_and_unknown_still_404(server):
    req = urllib.request.Request(f"http://127.0.0.1:{server}/health")
    with urllib.request.urlopen(req, timeout=10) as resp:
        assert resp.status == 200
        assert json.loads(resp.read())["alive"] is True
    status, body, _ = _req(server, "/nope")
    assert status == 404 and json.loads(body) == {"error": "unknown"}
