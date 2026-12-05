"""Second lane 8 true-audit pass of ``core/http_host_gate.py`` (s144 cycle 622).

The first pass (cycle 69) audited what the gate does AFTER it refuses. This
pass read the three readers that turn header and config TEXT into the values
the gate compares, against the module's own contract. Each defect below was
measured on HEAD by calling the real function:

S144-T-2559  ``host_header_hostname`` ran ``str.strip()`` on the Host value.
    That trims every Unicode whitespace character, and header values are
    latin-1 decoded, so U+0085 (NEL), U+00A0 (NBSP), VT, FF and the ASCII
    separators U+001C..U+001F were eaten: ``"\\x1clocalhost"`` and
    ``"localhost\\x85"`` read as ``localhost`` and passed the gate, and a
    value made only of them read as an EMPTY Host (passed as Host-less).
    The docstring promises that whitespace and control bytes never reach a
    comparison. RFC 9110 5.6.3 trims OWS = SP / HTAB only, which is what
    the :8888 plain-HTTP 301 reader (``dashboard.server._redirect_host``)
    already does, so the gate and the 301 disagreed on one value. A non-str
    value raised instead of reading as malformed.
S144-T-2560  a configured name (or RC_ALLOWED_HOSTS extra) holding the KELVIN
    SIGN (U+212A) lower-cased onto ASCII ``k`` and put a name the config does
    not spell on the allowlist. Main has since retired configured names (the
    gate is loopback only, s185 C15), so the reader this fixed is gone; the
    two outcome tests stay: such a value never opens the gate.
S144-T-2561  ``_drain_small_body`` read the refused request's
    Content-Length with ``int()``, which accepts ``1_0``, ``+5`` and
    U+0085 / U+00A0 padding, so a malformed Content-Length drove a body
    drain as if it were a byte count (RFC 9110 8.6: ``1*DIGIT``). Only an
    ASCII-digit value, OWS-trimmed, is now a count.

Every name is a placeholder; the allowlist is injected and the live
per-host config is never read.
"""
from __future__ import annotations

import http.client
import io
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from core import http_host_gate as gate

_HOST = "127.0.0.1"

# Non-OWS whitespace a latin-1 decoded header value can carry, which
# str.strip() trims: VT, FF, the four ASCII separators, NEL, NBSP.
_NON_OWS_PAD = ["\x0b", "\x0c", "\x1c", "\x1d", "\x1e", "\x1f", "\x85", "\xa0"]


@pytest.fixture(autouse=True)
def injected_allowlist(monkeypatch):
    names = gate.build_allowed_host_names(cfg={}, env="rc-host")
    monkeypatch.setattr(gate, "_allowed_names_cache", names)
    return names


# -- characterization (green at HEAD) -------------------------------------------

@pytest.mark.parametrize(("value", "want"), [
    (" localhost ", "localhost"),
    ("\tlocalhost:8888\t", "localhost"),
    ("LOCALHOST:8888", "localhost"),
    ("RC-Host.", "rc-host"),
    ("[::1]:8888", "::1"),
    ("127.0.0.1:8888", "127.0.0.1"),
    ("::1", "::1"),
    ("", ""),
    ("  \t ", ""),
])
def test_char_host_value_parses(value, want):
    assert gate.host_header_hostname(value) == want


@pytest.mark.parametrize("value", [
    "loca lhost", "loca\xa0lhost", "localhost:8x", "user@localhost",
    "localhost/x", "[::1", "[::1]x", "loca\x00lhost",
])
def test_char_inner_junk_is_malformed(value):
    assert gate.host_header_hostname(value) is None


# -- S144-T-2559: Host OWS is SP / HTAB only ------------------------------------

@pytest.mark.parametrize("pad", _NON_OWS_PAD)
def test_t2559_non_ows_leading_pad_is_malformed(pad):
    assert gate.host_header_hostname(pad + "localhost") is None


@pytest.mark.parametrize("pad", _NON_OWS_PAD)
def test_t2559_non_ows_trailing_pad_is_malformed(pad):
    assert gate.host_header_hostname("127.0.0.1" + pad) is None


@pytest.mark.parametrize("pad", _NON_OWS_PAD)
def test_t2559_non_ows_only_value_is_not_an_absent_host(pad):
    # HEAD read it as '' - an absent Host, which the gate passes.
    assert gate.host_header_hostname(pad * 3) is None


@pytest.mark.parametrize("value", [None, 7, b"localhost", ["localhost"]])
def test_t2559_non_str_value_is_malformed(value):
    assert gate.host_header_hostname(value) is None


def test_t2559_gate_and_301_reader_agree_on_padding():
    from dashboard.server import _redirect_host
    for pad in _NON_OWS_PAD:
        value = pad + "localhost"
        redirect_reads = _redirect_host(value.encode("latin-1"))
        gate_reads = gate.host_header_hostname(value)
        assert redirect_reads is None
        assert gate_reads is None


# -- S144-T-2559 end to end, through a real handler -------------------------------

class _OkHandler(gate.HostAllowlistMixin, BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args):
        pass

    def do_GET(self):
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture
def port():
    srv = ThreadingHTTPServer((_HOST, 0), _OkHandler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield srv.server_address[1]
    finally:
        srv.shutdown()
        srv.server_close()


def _status(port_no: int, host_value: bytes) -> bytes:
    head = b"GET / HTTP/1.0\r\nHost: " + host_value + b"\r\n\r\n"
    with socket.create_connection((_HOST, port_no), timeout=5.0) as s:
        s.sendall(head)
        chunks = []
        while True:
            try:
                data = s.recv(65536)
            except (ConnectionResetError, ConnectionAbortedError):
                break
            if not data:
                break
            chunks.append(data)
    return b"".join(chunks).split(b"\r\n", 1)[0]


def test_char_e2e_clean_host_is_served(port):
    assert b" 200 " in _status(port, b"localhost") + b" "


def test_char_e2e_foreign_host_is_421(port):
    assert b" 421 " in _status(port, b"rebind.example") + b" "


@pytest.mark.parametrize("pad", [b"\x1c", b"\x85", b"\xa0", b"\x0b"])
def test_t2559_e2e_padded_loopback_host_is_421(port, pad):
    assert b" 421 " in _status(port, pad + b"localhost") + b" "


def test_t2559_e2e_separator_only_host_is_421(port):
    assert b" 421 " in _status(port, b"\x1f\x1f") + b" "


# -- S144-T-2560: a junk configured name never opens the gate -------------------

def test_t2560_kelvin_env_extra_does_not_allow_kelvin():
    names = gate.build_allowed_host_names(cfg={}, env="\u212aelvin")
    assert "kelvin" not in names
    assert not any(not n.isascii() for n in names)


def test_t2560_kelvin_host_value_is_refused_end_to_end_of_the_parse(monkeypatch):
    # A configured junk name must not open the gate for the ASCII spelling.
    names = gate.build_allowed_host_names(cfg={}, env="\u212aelvin")
    monkeypatch.setattr(gate, "_allowed_names_cache", names)
    assert gate.is_allowed_host(gate.host_header_hostname("kelvin")) is False


# -- S144-T-2561: the drain reads only an ASCII-digit Content-Length --------------

class _DrainStub:
    def __init__(self, content_length: str | None, body: bytes):
        msg = http.client.HTTPMessage()
        if content_length is not None:
            msg["Content-Length"] = content_length
        self.headers = msg
        self.rfile = io.BytesIO(body)
        self.connection = None


def _drained(content_length, body=b"x" * 64) -> int:
    stub = _DrainStub(content_length, body)
    gate.HostAllowlistMixin._drain_small_body(stub)
    return stub.rfile.tell()


@pytest.mark.parametrize(("value", "want"), [
    ("10", 10), (" 10\t", 10), ("0", 0), (None, 0), ("-3", 0),
    (str(gate._HOST_REFUSAL_DRAIN_CAP + 1), 0), ("", 0), ("ten", 0),
])
def test_char_drain_counts(value, want):
    assert _drained(value) == want


@pytest.mark.parametrize("value", ["1_0", "+5", "\x8510", "\xa010\xa0", "10\x0b"])
def test_t2561_malformed_content_length_drives_no_drain(value):
    assert _drained(value) == 0


def test_char_drain_survives_a_content_length_past_the_int_digit_limit():
    # int() refuses a str past sys.get_int_max_str_digits() (4300) with a
    # ValueError; the drain must stay quiet rather than raise.
    assert _drained("9" * 5000) == 0


def test_t2561_non_str_header_value_drives_no_drain():
    stub = _DrainStub(None, b"x" * 8)
    stub.headers = {"Content-Length": 5}
    gate.HostAllowlistMixin._drain_small_body(stub)
    assert stub.rfile.tell() == 0
