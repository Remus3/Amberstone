"""s185 C31b: CodeQL py/path-injection 118 / 119 / 120-125 and the :8889 CORS
grant, against the REAL ``vision_server._http.Handler`` on an ephemeral
loopback port (inbox and monitor page monkeypatched into ``tmp_path``).

* GET /sync/get and PUT now go through ``_http._inbox_file`` - realpath +
  startswith on the realpath'd root plus a separator, the containment form
  CodeQL models as a sanitiser. ``..`` (both separators), rooted, absolute,
  drive-qualified, UNC and NUL names are refused (ValueError, which the
  routes turn into the same 404 / 400 as before); a plain inbox name works
  exactly as before.
* A UNC name is refused LEXICALLY, before any realpath call (realpath of a
  UNC path opens it, i.e. an SMB connection to the named host).
* No reply carries ``Access-Control-Allow-Origin`` any more (it was ``*``):
  no browser page calls :8889 cross-origin.
"""
from __future__ import annotations

import os
import socket
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from vision_server import _http
from vision_server._config import AUTH_HEADER, AUTH_TOKEN

_TOK = AUTH_HEADER.encode() + b": " + AUTH_TOKEN.encode() + b"\r\n"


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    d = tmp_path / "inbox"
    d.mkdir()
    (d / "note.txt").write_bytes(b"inside")
    (tmp_path / "secret.txt").write_bytes(b"outside")
    monkeypatch.setattr(_http, "SYNC_DIR", d)
    monkeypatch.setattr(_http, "MONITOR_HTML_PATH", tmp_path / "moon_monitor.html")
    return d


@pytest.fixture
def port(inbox):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _http.Handler)
    srv.daemon_threads = True
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=5)


def _raw(port: int, data: bytes, timeout: float = 6.0) -> bytes:
    s = socket.create_connection(("127.0.0.1", port), timeout=timeout)
    out = b""
    try:
        s.sendall(data)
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


def _get(port: int, target: bytes, extra: bytes = b"") -> bytes:
    return _raw(port, b"GET " + target + b" HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                + _TOK + extra + b"\r\n")


def _status(resp: bytes) -> int | None:
    line = resp.split(b"\r\n", 1)[0].split()
    return int(line[1]) if len(line) >= 2 and line[1].isdigit() else None


def _head(resp: bytes) -> bytes:
    return resp.split(b"\r\n\r\n", 1)[0].lower()


def _body(resp: bytes) -> bytes:
    return resp.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in resp else b""


# -- _inbox_file, the unit ----------------------------------------------------

def test_inbox_file_admits_a_plain_name(inbox):
    got = _http._inbox_file(inbox, "note.txt")
    assert Path(got).samefile(inbox / "note.txt")


@pytest.mark.parametrize("name", [
    "../secret.txt",
    "..\\secret.txt",
    "a/../../secret.txt",
    "..",
    ".",
    "",
    "/etc/passwd",
    "\\Windows\\win.ini",
    "C:/Windows/win.ini",
    "C:\\Windows\\win.ini",
    "C:secret.txt",
    "\\\\server\\share\\x.txt",
    "//server/share/x.txt",
    "note\x00.txt",
])
def test_inbox_file_refuses_every_escape(inbox, name):
    with pytest.raises(ValueError, match="escapes the inbox"):
        _http._inbox_file(inbox, name)


# s187: Linux CI (run 48458353952) admitted "..\\secret.txt",
# "C:/Windows/win.ini", "C:\\Windows\\win.ini" and "C:secret.txt": on POSIX a
# backslash is not a separator and "C:" is not a drive. _inbox_file now
# refuses a backslash or a colon anywhere in the name on EVERY OS (PUT names
# already match _PUT_NAME_RE; Windows forbids both in a file name; a colon
# is also an NTFS alternate-data-stream selector). These names stay INSIDE
# the inbox on Windows, so they were red on Windows before the rule landed.
@pytest.mark.parametrize("name", ["sub\\note.txt", "note.txt:ads", "x:note.txt"])
def test_inbox_file_refuses_backslash_and_colon_on_every_os(inbox, name):
    (inbox / "sub").mkdir(exist_ok=True)
    (inbox / "sub" / "note.txt").write_bytes(b"inside")
    with pytest.raises(ValueError, match="escapes the inbox"):
        _http._inbox_file(inbox, name)


def test_inbox_file_refuses_an_absolute_path_into_the_parent(inbox, tmp_path):
    with pytest.raises(ValueError, match="escapes the inbox"):
        _http._inbox_file(inbox, str(tmp_path / "secret.txt"))


@pytest.mark.parametrize("name", ["\\\\evil-host\\share\\x", "//evil-host/share/x"])
def test_unc_is_refused_before_any_realpath_call(inbox, monkeypatch, name):
    seen: list[str] = []
    real = os.path.realpath

    def spy(p, *a, **k):
        seen.append(str(p))
        return real(p, *a, **k)

    monkeypatch.setattr(os.path, "realpath", spy)
    with pytest.raises(ValueError, match="escapes the inbox"):
        _http._inbox_file(inbox, name)
    assert seen == []


def test_a_symlink_out_of_the_inbox_is_refused(inbox, tmp_path):
    link = inbox / "link.txt"
    try:
        link.symlink_to(tmp_path / "secret.txt")
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation not permitted here")
    with pytest.raises(ValueError, match="escapes the inbox"):
        _http._inbox_file(inbox, "link.txt")


# -- GET /sync/get ------------------------------------------------------------

def test_sync_get_plain_name_still_served(port):
    resp = _get(port, b"/sync/get/note.txt")
    assert _status(resp) == 200
    assert _body(resp) == b"inside"


@pytest.mark.parametrize("target", [
    b"/sync/get/../secret.txt",
    b"/sync/get/..\\secret.txt",
    b"/sync/get/x/../../secret.txt",
    b"/sync/get//etc/passwd",
    b"/sync/get/C:/Windows/win.ini",
    b"/sync/get/\\\\server\\share\\x.txt",
])
def test_sync_get_escape_is_a_plain_404(port, target):
    resp = _get(port, target)
    assert _status(resp) == 404
    assert b"outside" not in resp


def test_sync_get_absolute_parent_path_is_404(port, tmp_path):
    target = ("/sync/get/" + str(tmp_path / "secret.txt").replace("\\", "/")).encode()
    resp = _get(port, target)
    assert _status(resp) == 404
    assert b"outside" not in resp


# -- PUT ----------------------------------------------------------------------

def _put(port: int, target: bytes, data: bytes) -> bytes:
    return _raw(port, b"PUT " + target + b" HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                + _TOK + b"Content-Length: " + str(len(data)).encode()
                + b"\r\n\r\n" + data)


def test_put_plain_name_still_written(port, inbox):
    resp = _put(port, b"/new_note.txt", b"hello")
    assert _status(resp) == 200
    assert (inbox / "new_note.txt").read_bytes() == b"hello"


@pytest.mark.parametrize("escape", ["../escape.txt", "..\\escape.txt",
                                    "\\\\server\\share\\escape.txt"])
def test_put_guard_holds_even_if_the_name_check_is_bypassed(
        port, inbox, tmp_path, monkeypatch, escape):
    # Defence in depth: pretend _put_file_name let an escape through; the
    # inbox containment guard still refuses it and writes nothing.
    monkeypatch.setattr(_http, "_put_file_name", lambda _p: escape)
    resp = _put(port, b"/whatever.txt", b"pwned")
    assert _status(resp) == 400
    assert not (tmp_path / "escape.txt").exists()
    assert sorted(p.name for p in inbox.iterdir()) == ["note.txt"]


# -- CORS ---------------------------------------------------------------------

@pytest.mark.parametrize("origin", [b"https://127.0.0.1:8888",
                                    b"https://localhost:8888",
                                    b"https://evil.example"])
def test_no_reply_grants_cross_origin_reads(port, origin):
    for target in (b"/health", b"/sync/list", b"/sync/get/note.txt",
                   b"/nope"):
        resp = _get(port, target, b"Origin: " + origin + b"\r\n")
        assert _status(resp) is not None
        assert b"access-control-allow-origin" not in _head(resp), target


def test_options_preflight_grants_nothing(port):
    resp = _raw(port, b"OPTIONS /sync/list HTTP/1.0\r\nHost: 127.0.0.1\r\n"
                b"Origin: https://evil.example\r\n"
                b"Access-Control-Request-Method: GET\r\n"
                b"Access-Control-Request-Headers: x-rc-token\r\n\r\n")
    assert _status(resp) == 204
    head = _head(resp)
    assert b"access-control-allow-origin" not in head
    assert b"access-control-allow-headers" not in head
