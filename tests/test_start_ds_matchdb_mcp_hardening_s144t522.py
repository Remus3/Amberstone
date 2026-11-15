"""
tests/test_start_ds_matchdb_mcp_hardening_s144t522.py.

True-audit lane, s144 cycle 522 (closes the S144-T-704 filing from cycle
269): tools/start_ds_matchdb_mcp.py is the boot launcher the
RC-DS-MatchDB-MCP ONLOGON task runs under pythonw (docs/OPERATIONS.md), so
its startup log is the ONLY trace a failed start leaves. Four ways it could
die with no trace:

S144-T-2037  main() wrapped only serve(). A raise from the await_port
             preflight (require_loopback's ValueError for a non-loopback
             host, _require_port's ValueError for a port outside 0..65535)
             escaped main() with nothing logged.
S144-T-2038  _write_log_line opened the log with strict utf-8, so a message
             holding a lone surrogate (an exception text naming an
             undecodable path) raised UnicodeEncodeError - a ValueError, not
             the OSError it caught - out of a logger whose contract is
             "never raises". On main()'s crash path that lost the
             UNHANDLED EXCEPTION line and the exit code 1.
S144-T-2039  The stderr echo caught bare Exception; it now names what a real
             stream raises (AttributeError for sys.stderr None under
             pythonw, OSError, ValueError) and lets a programming error
             surface, after the file line is on disk.
S144-T-2040  The server module was imported at the launcher's top level,
             before any logger existed. Importing it resolves the bearer
             token, and core/vision_token.py raises on a missing token by
             design ("fail loud"); any import error did the same. Under
             pythonw that is a silent death. Now the import failure is kept,
             main() logs it with its traceback and exits 1 without serving.
"""
from __future__ import annotations

import importlib.util
import io
import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRV = "tools.ds_matchdb_mcp_server"


def _load(name: str = "start_ds_matchdb_mcp_s144t522"):
    # The module chdirs to the project root at import; restore cwd.
    cwd = Path.cwd()
    try:
        spec = importlib.util.spec_from_file_location(
            name, _ROOT / "tools" / "start_ds_matchdb_mcp.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.chdir(cwd)


SMM = _load()


@pytest.fixture
def logs(tmp_path, monkeypatch):
    monkeypatch.setattr(SMM, "_LOG_FILE", tmp_path / "logs" / "mcp.log")
    monkeypatch.setattr(SMM, "_FALLBACK_LOG_FILE", tmp_path / "pd" / "mcp.log")
    monkeypatch.setattr(sys, "stderr", io.StringIO())
    return tmp_path


def _never_serve(**_kw):
    raise AssertionError("serve() must not run when the preflight failed")


def _free_handoff():
    from core.port_handoff import FREE, Handoff
    return Handoff(FREE, 0.0)


# -- S144-T-2037: a preflight raise is logged, exit 1, nothing started ------

def test_non_loopback_host_is_logged_and_exits_1():
    lines: list[str] = []
    code = SMM.main(host="192.0.2.5", port=8861, serve=_never_serve,
                    log=lines.append, window_s=0, poll_s=0,
                    holder_live=lambda: False)
    assert code == 1
    text = "\n".join(lines)
    assert "preflight" in text
    assert "ValueError" in text
    assert "non-loopback" in text


def test_out_of_range_port_is_logged_and_exits_1():
    lines: list[str] = []
    code = SMM.main(host="127.0.0.1", port=70000, serve=_never_serve,
                    log=lines.append, window_s=0, poll_s=0,
                    holder_live=lambda: False)
    assert code == 1
    text = "\n".join(lines)
    assert "preflight" in text
    assert "refusing bind port 70000" in text


def test_preflight_oserror_is_logged_and_exits_1(monkeypatch):
    def boom(*_a, **_kw):
        raise OSError(10055, "no buffer space available")

    monkeypatch.setattr(SMM, "await_port", boom)
    lines: list[str] = []
    code = SMM.main(serve=_never_serve, log=lines.append, window_s=0,
                    poll_s=0, holder_live=lambda: False)
    assert code == 1
    text = "\n".join(lines)
    assert "OSError" in text
    assert "no buffer space available" in text


def test_preflight_failure_reaches_the_real_log_file(logs, monkeypatch):
    def boom(*_a, **_kw):
        raise OSError("probe exploded")

    monkeypatch.setattr(SMM, "await_port", boom)
    assert SMM.main(serve=_never_serve, window_s=0, poll_s=0) == 1
    body = SMM._LOG_FILE.read_text(encoding="utf-8")
    assert "probe exploded" in body
    assert "not started (exit 1)" in body


def test_free_port_still_serves_and_returns_its_code(monkeypatch):
    # Characterization: the happy path is unchanged.
    monkeypatch.setattr(SMM, "await_port", lambda *a, **k: _free_handoff())
    lines: list[str] = []
    seen = {}

    def serve(**kw):
        seen.update(kw)
        return 3

    assert SMM.main(host="127.0.0.1", port=8861, serve=serve,
                    log=lines.append) == 3
    assert seen == {"host": "127.0.0.1", "port": 8861}
    assert any("starting serve_forever()" in ln for ln in lines)
    assert any("serve_forever() returned 3" in ln for ln in lines)


# -- S144-T-2038: a non-encodable message is written, never raised ----------

def test_write_log_line_survives_a_lone_surrogate(tmp_path):
    target = tmp_path / "a" / "log.txt"
    assert SMM._write_log_line(target, "x\udcffy\n") is True
    assert target.read_bytes() == b"x\\udcffy\n"


def test_lone_surrogate_message_is_written_not_raised(logs):
    written = SMM._log_startup("bad path data/x/\udcff.json")
    assert written == SMM._LOG_FILE
    body = SMM._LOG_FILE.read_text(encoding="utf-8")
    assert "bad path data/x/\\udcff.json" in body


def test_crash_path_keeps_its_line_and_exit_code(logs, monkeypatch):
    monkeypatch.setattr(SMM, "await_port", lambda *a, **k: _free_handoff())

    def serve(**_kw):
        raise RuntimeError("cannot open \udcff")

    assert SMM.main(serve=serve) == 1
    body = SMM._LOG_FILE.read_text(encoding="utf-8")
    assert "UNHANDLED EXCEPTION (exit 1)" in body
    assert "RuntimeError: cannot open \\udcff" in body


def test_unwritable_primary_falls_back_to_programdata(logs, tmp_path,
                                                      monkeypatch):
    # Characterization: an OSError on the canonical log uses the fallback.
    blocker = tmp_path / "blocked"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    monkeypatch.setattr(SMM, "_LOG_FILE", blocker / "mcp.log")
    assert SMM._log_startup("fallback line") == SMM._FALLBACK_LOG_FILE
    assert "fallback line" in SMM._FALLBACK_LOG_FILE.read_text(encoding="utf-8")


# -- S144-T-2039: the stderr echo names its expected failures ---------------

def test_stderr_none_under_pythonw_is_tolerated(logs, monkeypatch):
    monkeypatch.setattr(sys, "stderr", None)
    assert SMM._log_startup("no console") == SMM._LOG_FILE
    assert "no console" in SMM._LOG_FILE.read_text(encoding="utf-8")


def test_stderr_oserror_is_tolerated(logs, monkeypatch):
    class Broken:
        def write(self, _s):
            raise OSError(22, "invalid handle")

        def flush(self):
            raise OSError(22, "invalid handle")

    monkeypatch.setattr(sys, "stderr", Broken())
    assert SMM._log_startup("bad handle") == SMM._LOG_FILE


def test_stderr_closed_stream_is_tolerated(logs, monkeypatch):
    closed = io.StringIO()
    closed.close()
    monkeypatch.setattr(sys, "stderr", closed)
    assert SMM._log_startup("closed stream") == SMM._LOG_FILE


def test_unexpected_stderr_error_surfaces_after_the_file_line(logs, monkeypatch):
    class Buggy:
        def write(self, _s):
            raise RuntimeError("programming error")

        def flush(self):
            pass

    monkeypatch.setattr(sys, "stderr", Buggy())
    with pytest.raises(RuntimeError, match="programming error"):
        SMM._log_startup("written first")
    # The durable trace was already on disk before the echo failed.
    assert "written first" in SMM._LOG_FILE.read_text(encoding="utf-8")


# -- S144-T-2040: a server-module import failure is logged, exit 1 ----------

@pytest.fixture
def broken_server_import(monkeypatch):
    """Load a fresh launcher whose server import raises ImportError.

    A None entry in sys.modules makes ``from tools.ds_matchdb_mcp_server
    import ...`` raise ModuleNotFoundError, the ImportError subclass a
    missing dependency raises; monkeypatch restores the real module after.
    """
    monkeypatch.setitem(sys.modules, _SRV, None)
    return _load("start_ds_matchdb_mcp_s144t522_broken")


def test_server_import_failure_does_not_escape_the_import(broken_server_import):
    # Before the fix the exec_module in the fixture itself raised.
    assert broken_server_import.serve_forever is None


def test_server_import_failure_is_logged_and_exits_1(broken_server_import):
    lines: list[str] = []
    code = broken_server_import.main(log=lines.append, window_s=0, poll_s=0)
    assert code == 1
    text = "\n".join(lines)
    assert "server module import failed" in text
    assert "ModuleNotFoundError" in text
    assert "None in sys.modules" in text
    assert "not started (exit 1)" in text


def test_server_import_failure_reaches_the_real_log_file(
        broken_server_import, tmp_path, monkeypatch):
    mod = broken_server_import
    monkeypatch.setattr(mod, "_LOG_FILE", tmp_path / "logs" / "mcp.log")
    monkeypatch.setattr(mod, "_FALLBACK_LOG_FILE", tmp_path / "pd" / "mcp.log")
    monkeypatch.setattr(sys, "stderr", None)
    assert mod.main(window_s=0, poll_s=0) == 1
    body = mod._LOG_FILE.read_text(encoding="utf-8")
    assert "server module import failed" in body
    assert "ModuleNotFoundError" in body


def test_server_import_failure_never_probes_or_serves(broken_server_import,
                                                     monkeypatch):
    # serve is injected but holder_live is not: the default liveness probe
    # needs the server module, so nothing may be probed or served.
    probed: list[tuple] = []

    def no_probe(*a, **_kw):
        probed.append(a)
        raise AssertionError("no preflight without a server to start")

    monkeypatch.setattr(broken_server_import, "await_port", no_probe)
    lines: list[str] = []
    assert broken_server_import.main(serve=_never_serve, log=lines.append,
                                     window_s=0, poll_s=0) == 1
    assert probed == []
    assert any("server module import failed" in ln for ln in lines)


def test_injected_serve_still_runs_when_the_import_failed(broken_server_import,
                                                         monkeypatch):
    # A caller that supplies its own serve and holder_live does not need the
    # server module; only the DEFAULTS depend on it.
    monkeypatch.setattr(broken_server_import, "await_port",
                        lambda *a, **k: _free_handoff())
    assert broken_server_import.main(serve=lambda **_kw: 0,
                                     holder_live=lambda: False,
                                     log=lambda _m: None) == 0


def test_fallback_host_and_port_match_the_server():
    # The fallback constants used when the import fails must equal the
    # server's own, or a broken import would log the wrong port.
    from tools import ds_matchdb_mcp_server as srv
    assert (SMM._DEFAULT_HOST, SMM._DEFAULT_PORT) == (srv.HOST, srv.PORT)
    assert (SMM.HOST, SMM.PORT) == (srv.HOST, srv.PORT)
