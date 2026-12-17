"""s144 true-audit cycle 624: every client-sized value a log line of the
:8890 Phase 3 supervisor server (agents/_supervisor_http.py) carries is
bounded, and a repeated Origin / Referer / Host shows every line.

Measured on HEAD through a real loopback server before the fix (the
supervisor log is a 3 MB rotating file with 3 backups, so a few hundred such
requests flush its whole history):

- S144-T-2565: the ``_route_post`` cross-origin reject line logged the path,
  Origin, Referer and Host with no bound (a 20000-character Origin wrote a
  20121-character line) and only the FIRST line of a repeated header, so a
  same-host Origin followed by the foreign one that caused the refusal was
  logged as the same-host value alone.
- S144-T-2566: ``log_message`` (INFO, every request) logged the request line
  whole: a 60000-character target wrote a 60044-character line.
- S144-T-2567: ``_guarded_dispatch`` logged the path and the exception text
  whole (a 60000-character path plus a 30000-character message wrote a
  90090-character line), and ``_send_error`` logged the cause whole: POST
  /api/analyze with a 200000-character ``mode`` reaches
  ``Analyzer(mode)``'s ``ValueError(f"unsupported mode: {mode}")``.

Every server case runs the production ``_WebServer`` + ``_QuietHandler`` on
an ephemeral loopback port; the supervisor logger's real handlers are
swapped for a capturing one, so nothing reaches the live supervisor.log.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import types
from pathlib import Path

import pytest

import agents._supervisor_http as http_mod
from agents._supervisor_common import log as sup_log
from agents._supervisor_http import _QuietHandler, _WebServer

_HOST = "127.0.0.1"
_CLOSED = (ConnectionResetError, ConnectionAbortedError)
# The row's acceptance: a refused request with a 20000-character Origin
# logs a line under 2000 characters.
_LINE_BOUND = 2000
_CUT = "chars cut]"


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)

    def at(self, level: int) -> list[str]:
        return [r.getMessage() for r in self.records if r.levelno == level]

    def all(self) -> list[str]:
        return [r.getMessage() for r in self.records]


@pytest.fixture
def cap():
    c = _Cap()
    saved = (list(sup_log.handlers), list(sup_log.filters),
             sup_log.propagate, sup_log.level)
    sup_log.handlers = [c]
    sup_log.filters = []
    sup_log.propagate = False
    sup_log.setLevel(logging.DEBUG)
    try:
        yield c
    finally:
        sup_log.handlers, sup_log.filters, sup_log.propagate = saved[:3]
        sup_log.setLevel(saved[3])


@pytest.fixture(autouse=True)
def no_real_work(monkeypatch):
    """No case may start an LLM spawn or a real analysis."""
    import agents.agent4_coach_mentor as mentor

    def _refuse(*_a, **_kw):
        raise AssertionError("real work dispatched (s144t624 test)")

    monkeypatch.setattr(http_mod, "spawn_ephemeral_llm", _refuse)
    monkeypatch.setattr(mentor, "analyze_all", _refuse)
    monkeypatch.setattr(mentor, "analyze_mode", _refuse)


class _Supervisor:
    def __init__(self) -> None:
        self.scheduler = types.SimpleNamespace()
        self.warm_agent7 = None


@pytest.fixture
def served(tmp_path: Path):
    root = tmp_path / "webroot"
    root.mkdir()
    (root / "ok.txt").write_bytes(b"public\n")
    srv = _WebServer((_HOST, 0),
                     lambda *a, **kw: _QuietHandler(*a, directory=str(root), **kw))
    srv.supervisor = _Supervisor()
    serve = threading.Thread(target=srv.serve_forever, daemon=True,
                             name="s144t624-serve")
    serve.start()
    try:
        yield srv
    finally:
        stopper = threading.Thread(target=srv.shutdown, daemon=True)
        stopper.start()
        stopper.join(timeout=2)
        srv.server_close()
        serve.join(timeout=2)


def _raw(srv, method: str, target: str, headers: list[tuple[str, str]],
         body: bytes = b"") -> int | None:
    """One raw HTTP/1.0 request with headers in the given order (repeats
    allowed). Returns the status, or None when no reply came."""
    port = srv.server_address[1]
    lines = [f"{method} {target} HTTP/1.0"]
    lines += [f"{k}: {v}" for k, v in headers]
    if method == "POST":
        lines.append(f"Content-Length: {len(body)}")
    head = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
    buf = b""
    with socket.create_connection((_HOST, port), timeout=10) as s:
        s.sendall(head + body)
        while True:
            try:
                chunk = s.recv(65536)
            except _CLOSED:
                break
            if not chunk:
                break
            buf += chunk
    if not buf.startswith(b"HTTP/"):
        return None
    return int(buf.split(b"\r\n", 1)[0].split(b" ")[1])


def _host(srv) -> tuple[str, str]:
    return ("Host", f"{_HOST}:{srv.server_address[1]}")


def _rejects(cap: _Cap) -> list[str]:
    return [m for m in cap.at(logging.WARNING) if "cross-origin reject" in m]


# -- characterization: ordinary values log exactly as before (green at HEAD) --

def test_char_short_reject_line_format_is_unchanged(served, cap):
    status = _raw(served, "POST", "/api/input",
                  [_host(served), ("Origin", "http://evil.example")])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    port = served.server_address[1]
    assert lines[0] == (
        "web POST cross-origin reject peer=127.0.0.1 path=/api/input "
        f"origin=http://evil.example referer=None host=127.0.0.1:{port}")


def test_char_access_line_format_is_unchanged(served, cap):
    assert _raw(served, "GET", "/ok.txt", [_host(served)]) == 200
    assert 'web 127.0.0.1 - "GET /ok.txt HTTP/1.0" 200 -' in cap.at(logging.INFO)


def test_char_short_send_error_cause_is_unchanged(served, cap, monkeypatch):
    import agents.agent4_coach_mentor as mentor

    def _unsupported(mode):
        raise ValueError(f"unsupported mode: {mode}")

    monkeypatch.setattr(mentor, "analyze_mode", _unsupported)
    body = json.dumps({"mode": "zzz"}).encode()
    assert _raw(served, "POST", "/api/analyze", [_host(served)], body) == 400
    assert ("invalid analyze request (check 'mode'): "
            "ValueError: unsupported mode: zzz") in cap.at(logging.WARNING)


def test_char_the_real_analyzer_echoes_the_mode_into_its_error():
    """Why S144-T-2567 is reachable: the real Analyzer puts the client's
    whole ``mode`` into the ValueError ``_send_error`` logs."""
    from agents.agent4_coach_mentor.analyzer import Analyzer
    with pytest.raises(ValueError, match=r"unsupported mode: q{5000}") as info:
        Analyzer("q" * 5000)
    assert len(str(info.value)) > 5000


def test_char_guarded_dispatch_short_line_is_unchanged(served, cap, monkeypatch):
    def _boom(self):
        raise ValueError("short cause")

    monkeypatch.setattr(_QuietHandler, "_handle_activity", _boom)
    assert _raw(served, "GET", "/api/activity?x=1", [_host(served)]) == 500
    warns = cap.at(logging.WARNING)
    assert len(warns) == 1, warns
    assert warns[0] == ("web GET /api/activity: uncaught handler failure "
                        "peer=127.0.0.1 started=False: ValueError: short cause")


# -- S144-T-2565: the cross-origin reject line ----------------------------------

def test_reject_line_with_a_huge_origin_is_bounded(served, cap):
    origin = "http://evil.example/" + "A" * 20000
    status = _raw(served, "POST", "/api/input",
                  [_host(served), ("Origin", origin)])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert len(lines[0]) < _LINE_BOUND, len(lines[0])
    assert _CUT in lines[0]
    assert "origin=http://evil.example/AAAA" in lines[0]


def test_reject_line_with_a_huge_referer_is_bounded(served, cap):
    referer = "http://evil.example/" + "R" * 20000
    status = _raw(served, "POST", "/api/input",
                  [_host(served), ("Referer", referer)])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert len(lines[0]) < _LINE_BOUND, len(lines[0])
    assert "referer=http://evil.example/RRRR" in lines[0]


def test_reject_line_with_a_huge_path_is_bounded(served, cap):
    status = _raw(served, "POST", "/api/input?q=" + "B" * 60000,
                  [_host(served), ("Origin", "http://evil.example")])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert len(lines[0]) < _LINE_BOUND, len(lines[0])
    assert "path=/api/input?q=BBBB" in lines[0]
    assert "origin=http://evil.example " in lines[0]


def test_reject_line_shows_every_origin_line(served, cap):
    port = served.server_address[1]
    status = _raw(served, "POST", "/api/input",
                  [_host(served), ("Origin", f"http://127.0.0.1:{port}"),
                   ("Origin", "http://evil.example")])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert "evil.example" in lines[0], (
        "the foreign Origin line that caused the refusal is not logged")
    assert f"http://127.0.0.1:{port}" in lines[0]


def test_reject_line_caps_how_many_header_lines_it_shows(served, cap):
    origins = [("Origin", f"http://evil{i}.example") for i in range(6)]
    status = _raw(served, "POST", "/api/input", [_host(served), *origins])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert "evil3.example" in lines[0]
    assert "evil4.example" not in lines[0]
    assert "+2 more lines" in lines[0]


def test_reject_line_with_many_huge_origin_lines_is_bounded(served, cap):
    origins = [("Origin", f"http://evil{i}.example/" + "Z" * 9000)
               for i in range(6)]
    status = _raw(served, "POST", "/api/input", [_host(served), *origins])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert len(lines[0]) < _LINE_BOUND, len(lines[0])
    assert "+2 more lines" in lines[0]


# -- S144-T-2566: the access line -------------------------------------------------

def test_access_line_for_a_huge_target_is_bounded(served, cap):
    status = _raw(served, "GET", "/nofile" + "C" * 60000, [_host(served)])
    assert status == 404
    infos = cap.at(logging.INFO)
    hits = [m for m in infos if "/nofileCCCC" in m]
    assert hits, infos
    for m in cap.all():
        assert len(m) < _LINE_BOUND, len(m)
    assert any(_CUT in m for m in hits)


def test_access_line_of_a_refused_post_is_bounded(served, cap):
    status = _raw(served, "POST", "/api/input?q=" + "B" * 60000,
                  [_host(served), ("Origin", "http://evil.example")])
    assert status == 403
    for m in cap.all():
        assert len(m) < _LINE_BOUND, len(m)


def test_access_line_still_escapes_control_characters(served, cap):
    # The RM-228 scrub survives the cut: the escape is applied after it.
    status = _raw(served, "GET", "/x\x1b[31m" + "D" * 5000, [_host(served)])
    assert status == 404
    for m in cap.all():
        assert "\x1b" not in m
        assert len(m) < _LINE_BOUND, len(m)


# -- S144-T-2567: the dispatch guard and _send_error ------------------------------

def test_guarded_dispatch_line_is_bounded(served, cap, monkeypatch):
    def _boom(self):
        raise ValueError("D" * 30000)

    monkeypatch.setattr(_QuietHandler, "_handle_activity", _boom)
    status = _raw(served, "GET", "/api/activity" + "E" * 60000, [_host(served)])
    assert status == 500
    warns = cap.at(logging.WARNING)
    assert len(warns) == 1, warns
    assert len(warns[0]) < _LINE_BOUND, len(warns[0])
    assert warns[0].count(_CUT) == 2, warns[0][-200:]
    assert "ValueError: DDDD" in warns[0]
    for m in cap.all():
        assert len(m) < _LINE_BOUND, len(m)


def test_send_error_cause_from_a_huge_mode_is_bounded(served, cap, monkeypatch):
    import agents.agent4_coach_mentor as mentor
    from agents.agent4_coach_mentor.analyzer import Analyzer

    # The real Analyzer's own refusal, with no database or analysis reached.
    monkeypatch.setattr(mentor, "analyze_mode", lambda mode: Analyzer(mode))
    body = json.dumps({"mode": "m" * 200000}).encode()
    status = _raw(served, "POST", "/api/analyze", [_host(served)], body)
    assert status == 400
    warns = cap.at(logging.WARNING)
    assert len(warns) == 1, warns
    assert len(warns[0]) < _LINE_BOUND, len(warns[0])
    assert warns[0].startswith("invalid analyze request (check 'mode'): "
                               "ValueError: unsupported mode: mmmm")
    assert _CUT in warns[0]


# -- the helpers' contract ------------------------------------------------------

def test_log_clip_contract():
    from agents._supervisor_http import _log_clip
    assert _log_clip("") == ""
    assert _log_clip("short") == "short"
    assert _log_clip("a\x1bb") == "a\\x1bb"
    assert _log_clip("x" * 10, 10) == "x" * 10
    assert _log_clip("x" * 11, 10) == "x" * 10 + "[... 1 chars cut]"
    # Cut BEFORE the scrub: a value of control bytes stays bounded.
    clipped = _log_clip("\x1b" * 10000, 10)
    assert clipped == "\\x1b" * 10 + "[... 9990 chars cut]"


def test_log_clip_default_cap_is_256():
    from agents._supervisor_http import _log_clip
    assert _log_clip("y" * 256) == "y" * 256
    assert _log_clip("y" * 257) == "y" * 256 + "[... 1 chars cut]"


def test_log_header_lines_contract():
    from agents._supervisor_http import _log_header_lines
    assert _log_header_lines(None) == "None"
    assert _log_header_lines([]) == "None"
    assert _log_header_lines(["http://a.example"]) == "http://a.example"
    assert _log_header_lines(["a", "b"]) == "['a', 'b']"
    six = [f"v{i}" for i in range(6)]
    assert _log_header_lines(six) == "['v0', 'v1', 'v2', 'v3'] (+2 more lines)"
    one_long = _log_header_lines(["q" * 1000])
    assert one_long == "q" * 256 + "[... 744 chars cut]"
    many_long = _log_header_lines(["w" * 5000] * 4)
    assert len(many_long) < 1100, len(many_long)
    assert many_long.endswith("chars cut]")
    assert _log_header_lines(["a\x1b", "b"]) == "['a\\\\x1b', 'b']"


def test_log_header_lines_one_long_line_does_not_hide_the_next():
    # Each line is pre-cut, so a long first line cannot push the second
    # out of the cut repr.
    from agents._supervisor_http import _log_header_lines
    text = _log_header_lines(["a" * 5000, "http://evil.example"])
    assert "'http://evil.example'" in text, text[-120:]


def test_reject_line_shows_every_referer_line(served, cap):
    port = served.server_address[1]
    status = _raw(served, "POST", "/api/input",
                  [_host(served), ("Referer", f"http://127.0.0.1:{port}/x"),
                   ("Referer", "http://evil.example/y")])
    assert status == 403
    lines = _rejects(cap)
    assert len(lines) == 1, lines
    assert "evil.example/y" in lines[0], lines[0]
    assert "origin=None" in lines[0]
