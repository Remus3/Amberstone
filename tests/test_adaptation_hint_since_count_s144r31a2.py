"""S144-R-31 (a2): a non-positive or out-of-range ``--since`` count is refused.

Measured before the fix (research cycle 181, re-measured by this slice):
``coaches/adaptation_hint_cli.py`` ``_parse_since`` ran ``int(s[:-1])`` on
an ``Nh`` / ``Nd`` spec with no sign check, so ``--since=-5h`` became a bound
five hours in the FUTURE and every query answered silently empty, against
its own docstring ("N is a positive int"). Argparse already refuses the
spaced form ``--since -5h``; the ``=`` form got through. The same unchecked
count reached ``timedelta`` / ``datetime`` arithmetic, so a huge count
(``--since=1000000d``) raised ``OverflowError`` - a CLI traceback, and a
generic 500 from the :8890 routes.

Decision (the acceptance lets the slice pick raise or clamp): RAISE. A
clamp to "now" would still answer silently empty. ``_parse_since`` raises
``ValueError`` with one fixed message (the spec is never echoed);
``main()`` prints one line to stderr and exits 2 before any query runs.

Same-root siblings: the six :8890 routes in ``agents/_supervisor_http.py``
that call ``_parse_since`` on a ``?since=`` query value (``/api/session``,
``/api/session-games``, ``/api/time-of-day``, ``/api/day-of-week``,
``/api/duration``, ``/api/digest``). Each now answers 400 with a fixed
body and never calls its analysis function; before, a negative count got a
silent empty 200 and a huge one the dispatch guard's 500.
"""
from __future__ import annotations

import datetime as _dt
import json
import logging
import socket
import types

import pytest

import agents._supervisor_http as http_mod
import coaches.adaptation_hint as facade
import coaches.adaptation_hint_cli as cli
from agents._supervisor_common import log as sup_log
from coaches._adaptation_common import _start_of_today_iso

_HOST = "127.0.0.1"

_BAD_SPECS = ("-5h", "-2d", "0h", "0d", "-0h", " -5H ",
              "1000000000000h", "1000000d", "99999999999999999999d")


# -- _parse_since ------------------------------------------------------------

@pytest.mark.parametrize("spec", _BAD_SPECS)
def test_parse_since_refuses_non_positive_or_out_of_range_count(spec):
    with pytest.raises(ValueError) as ei:
        cli._parse_since(spec)
    msg = str(ei.value)
    assert msg == cli._SINCE_COUNT_ERROR
    assert spec.strip() not in msg


def test_parse_since_keeps_its_valid_outputs():
    now = _dt.datetime.now().astimezone()
    assert cli._parse_since("today") == _start_of_today_iso()
    assert cli._parse_since("") == _start_of_today_iso()
    h = now - _dt.datetime.fromisoformat(cli._parse_since("24h"))
    assert 23 * 3600 < h.total_seconds() < 25 * 3600
    d = now - _dt.datetime.fromisoformat(cli._parse_since("7d"))
    assert 6.5 * 86400 < d.total_seconds() < 7.5 * 86400
    raw = "2026-04-15T10:00:00+00:00"
    assert cli._parse_since(raw) == raw


def test_facade_reexports_the_same_function():
    assert facade._parse_since is cli._parse_since


# -- main() --------------------------------------------------------------------

def _refuse(*_a, **_kw):
    raise AssertionError("query ran on a refused --since")


@pytest.mark.parametrize("action", ["--session", "--games", "--hourly",
                                    "--weekday", "--duration", "--digest"])
@pytest.mark.parametrize("spec", ["-5h", "0d", "1000000d"])
def test_main_exits_2_with_one_line_and_runs_no_query(
        monkeypatch, capsys, action, spec):
    for name in ("session_summary", "session_games", "time_of_day_analysis",
                 "day_of_week_analysis", "duration_analysis",
                 "coaching_digest"):
        monkeypatch.setattr(cli, name, _refuse)
    rc = cli.main([action, f"--since={spec}"])
    out, err = capsys.readouterr()
    assert rc == 2
    assert out == ""
    lines = err.strip().splitlines()
    assert len(lines) == 1
    assert cli._SINCE_COUNT_ERROR in lines[0]


def test_main_still_runs_a_valid_since(monkeypatch, capsys):
    seen: list[str] = []

    def _summary(since_iso):
        seen.append(since_iso)
        return {"since": since_iso}

    monkeypatch.setattr(cli, "session_summary", _summary)
    rc = cli.main(["--session", "--since=24h", "--format", "json"])
    out, err = capsys.readouterr()
    assert rc == 0
    assert err == ""
    assert len(seen) == 1
    assert json.loads(out) == {"since": seen[0]}
    _dt.datetime.fromisoformat(seen[0])


# -- the :8890 routes ------------------------------------------------------------

_ROUTES = (
    ("/api/session", "session_summary"),
    ("/api/session-games", "session_games"),
    ("/api/time-of-day", "time_of_day_analysis"),
    ("/api/day-of-week", "day_of_week_analysis"),
    ("/api/duration", "duration_analysis"),
    ("/api/digest", "coaching_digest"),
)


class _Cap(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def cap():
    """Keep the supervisor logger off its real handlers (the live log)."""
    saved = (list(sup_log.handlers), list(sup_log.filters),
             sup_log.propagate, sup_log.level)
    c = _Cap()
    sup_log.handlers = [c]
    sup_log.filters = []
    sup_log.propagate = False
    sup_log.setLevel(logging.DEBUG)
    try:
        yield c
    finally:
        sup_log.handlers, sup_log.filters, sup_log.propagate = saved[:3]
        sup_log.setLevel(saved[3])


@pytest.fixture
def served(monkeypatch, tmp_path, cap):
    root = tmp_path / "webroot"
    root.mkdir()
    monkeypatch.setattr(http_mod, "WEB_ROOT", root)
    monkeypatch.setattr(http_mod, "spawn_ephemeral_llm", _refuse)
    calls: list[tuple[str, object]] = []

    def _stub(name):
        def _fn(*args, **kwargs):
            since = kwargs.get("since_iso", args[0] if args else None)
            calls.append((name, since))
            return [] if name == "session_games" else {"stub": name}
        return _fn

    for _path, name in _ROUTES:
        monkeypatch.setattr(facade, name, _stub(name))
    srv = http_mod.start_web_server(
        port=0, supervisor=types.SimpleNamespace(scheduler=None,
                                                 warm_agent7=None))
    try:
        yield srv, calls
    finally:
        srv.shutdown()
        srv.server_close()


def _get(srv, path: str) -> tuple[int | None, bytes]:
    port = srv.server_address[1]
    raw = (f"GET {path} HTTP/1.0\r\nHost: {_HOST}:{port}\r\n\r\n"
           ).encode("latin-1")
    buf = b""
    with socket.create_connection((_HOST, port), timeout=10) as s:
        s.sendall(raw)
        while True:
            try:
                chunk = s.recv(65536)
            except (ConnectionResetError, ConnectionAbortedError):
                break
            if not chunk:
                break
            buf += chunk
    status = int(buf.split(b" ", 2)[1]) if buf.startswith(b"HTTP/") else None
    body = buf.split(b"\r\n\r\n", 1)[1] if b"\r\n\r\n" in buf else b""
    return status, body


@pytest.mark.parametrize("path,name", _ROUTES)
@pytest.mark.parametrize("spec", ["-5h", "0d", "1000000d"])
def test_route_answers_400_and_runs_no_query(served, path, name, spec):
    srv, calls = served
    status, body = _get(srv, f"{path}?since={spec}")
    assert status == 400
    assert json.loads(body) == {"error": http_mod._SINCE_INVALID_ERROR}
    assert spec.encode() not in body
    assert calls == []


@pytest.mark.parametrize("path,name", _ROUTES)
def test_route_still_serves_a_valid_since(served, path, name):
    srv, calls = served
    status, _body = _get(srv, f"{path}?since=24h")
    assert status == 200
    assert len(calls) == 1
    assert calls[0][0] == name
    _dt.datetime.fromisoformat(str(calls[0][1]))
