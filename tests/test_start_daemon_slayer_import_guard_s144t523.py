"""
tests/test_start_daemon_slayer_import_guard_s144t523.py.

True-audit lane, s144 cycle 523 (closes the S144-T-2041 filing from cycle
522): tools/start_daemon_slayer.py is the script RC's DsWatchdog starts
windowless as DS's own child (core/daemon_slayer_client.py _spawn_child,
stdout and stderr both DEVNULL), so its startup log is the ONLY trace a
failed start leaves.

S144-T-2041  The launcher imported agents.daemon_slayer.server at its top
             level, before any logger existed. That import pulls in the whole
             DS engine (abilities, dps, beam, ehp, ...), so one ImportError,
             SyntaxError or import-time raise anywhere in the engine killed
             the child with no line in any log, and the watchdog respawned it
             into the same silent death. Now the import failure is kept,
             main() logs it with its traceback and exits 1 without probing or
             serving, and DEFAULT_HOST / DEFAULT_PORT fall back to constants
             pinned equal to the server's.
S144-T-2043  The module docstring called the launcher a "wrapper around
             agents.daemon_slayer.cli serve"; it calls
             agents.daemon_slayer.server.serve_forever directly and never
             touches the CLI.
"""
from __future__ import annotations

import importlib.abc
import importlib.util
import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
_SRV = "agents.daemon_slayer.server"


def _load(name: str = "start_daemon_slayer_s144t523"):
    # The module chdirs to the project root at import; restore cwd.
    cwd = Path.cwd()
    try:
        spec = importlib.util.spec_from_file_location(
            name, _ROOT / "tools" / "start_daemon_slayer.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        os.chdir(cwd)


SDS = _load()


def _never_serve(**_kw):
    raise AssertionError("serve() must not run when the server import failed")


def _free_handoff():
    from core.port_handoff import FREE, Handoff
    return Handoff(FREE, 0.0)


class _RaisingFinder(importlib.abc.MetaPathFinder):
    """Make the import of ``_SRV`` raise ``exc`` (an engine module that
    fails at import time - a syntax error mid-edit, a bad top-level call)."""

    def __init__(self, exc: BaseException) -> None:
        self.exc = exc

    def find_spec(self, fullname, path=None, target=None):
        if fullname == _SRV:
            raise self.exc
        return None


@pytest.fixture
def broken_server_import(monkeypatch):
    """Load a fresh launcher whose server import raises ModuleNotFoundError.

    A None entry in sys.modules makes ``from agents.daemon_slayer.server
    import ...`` raise ModuleNotFoundError, the ImportError subclass a
    missing dependency raises; monkeypatch restores the real module after.
    """
    monkeypatch.setitem(sys.modules, _SRV, None)
    return _load("start_daemon_slayer_s144t523_broken")


def _load_with_raising_import(monkeypatch, exc: BaseException):
    monkeypatch.delitem(sys.modules, _SRV, raising=False)
    finder = _RaisingFinder(exc)
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])
    return _load("start_daemon_slayer_s144t523_raising")


# -- S144-T-2041: the import failure never escapes the module import --------

def test_server_import_failure_does_not_escape_the_import(broken_server_import):
    # Before the fix the exec_module in the fixture itself raised.
    assert broken_server_import.serve_forever is None
    assert broken_server_import._SERVER_IMPORT_ERROR


def test_non_import_error_at_engine_import_is_kept_too(monkeypatch):
    # The realistic failure is not a missing module but an engine module
    # that raises while importing: a SyntaxError from a half-made edit.
    mod = _load_with_raising_import(
        monkeypatch, SyntaxError("invalid syntax (dps.py, line 12)"))
    assert mod.serve_forever is None
    assert "SyntaxError" in mod._SERVER_IMPORT_ERROR
    assert "dps.py, line 12" in mod._SERVER_IMPORT_ERROR


def test_runtime_error_at_engine_import_is_kept(monkeypatch):
    mod = _load_with_raising_import(
        monkeypatch, RuntimeError("snapshot registry corrupt"))
    assert mod.serve_forever is None
    lines: list[str] = []
    assert mod.main(log=lines.append, window_s=0, poll_s=0) == 1
    text = "\n".join(lines)
    assert "server module import failed" in text
    assert "RuntimeError: snapshot registry corrupt" in text


def test_healthy_import_keeps_the_real_server():
    from agents.daemon_slayer import server as srv
    assert SDS._SERVER_IMPORT_ERROR is None
    assert SDS.serve_forever is srv.serve_forever


# -- S144-T-2041: main() logs it, exits 1, never probes or serves ----------

def test_server_import_failure_is_logged_and_exits_1(broken_server_import,
                                                     monkeypatch):
    probed: list[tuple] = []

    def no_probe(*a, **_kw):
        probed.append(a)
        raise AssertionError("no preflight without a server to start")

    monkeypatch.setattr(broken_server_import, "await_port", no_probe)
    lines: list[str] = []
    code = broken_server_import.main(log=lines.append, window_s=0, poll_s=0)
    assert code == 1
    assert probed == []
    text = "\n".join(lines)
    assert "server module import failed" in text
    assert "ModuleNotFoundError" in text
    assert "None in sys.modules" in text
    assert "not started (exit 1)" in text
    assert "UNHANDLED EXCEPTION" not in text


def test_server_import_failure_reaches_the_real_log_file(
        broken_server_import, tmp_path, monkeypatch):
    # Default logger, sys.stderr None as under pythonw: the line must land
    # in the startup log file, the only trace the child leaves.
    mod = broken_server_import
    monkeypatch.setattr(mod, "_LOG_FILE", tmp_path / "logs" / "ds.log")
    monkeypatch.setattr(mod, "_FALLBACK_LOG_FILE", tmp_path / "pd" / "ds.log")
    monkeypatch.setattr(mod, "await_port",
                        lambda *a, **k: pytest.fail("probed"))
    monkeypatch.setattr(sys, "stderr", None)
    assert mod.main(window_s=0, poll_s=0) == 1
    body = mod._LOG_FILE.read_text(encoding="utf-8")
    assert "server module import failed" in body
    assert "ModuleNotFoundError" in body
    assert not (tmp_path / "pd" / "ds.log").exists()


def test_injected_serve_still_runs_when_the_import_failed(broken_server_import,
                                                         monkeypatch):
    # holder_is_ds needs only core.port_handoff, so a caller that supplies
    # its own serve does not need the server module; only the DEFAULT serve
    # depends on it.
    monkeypatch.setattr(broken_server_import, "await_port",
                        lambda *a, **k: _free_handoff())
    served: list[dict] = []

    def serve(**kw):
        served.append(kw)
        return 0

    assert broken_server_import.main(serve=serve, log=lambda _m: None) == 0
    assert served == [{"host": "127.0.0.1", "port": 8860}]


def test_injected_serve_none_with_healthy_import_is_not_an_import_error(
        monkeypatch):
    # The import-failure branch is keyed on the recorded failure, not on a
    # None serve alone: with a healthy import, serve=None reaches the
    # existing crash path and is logged as such.
    monkeypatch.setattr(SDS, "await_port", lambda *a, **k: _free_handoff())
    lines: list[str] = []
    assert SDS.main(serve=None, log=lines.append) == 1
    text = "\n".join(lines)
    assert "server module import failed" not in text
    assert "UNHANDLED EXCEPTION" in text


def test_fallback_host_and_port_match_the_server():
    # The fallback constants used when the import fails must equal the
    # server's own, or a broken import would log and probe the wrong port.
    from agents.daemon_slayer import server as srv
    assert (SDS._DEFAULT_HOST, SDS._DEFAULT_PORT) == (
        srv.DEFAULT_HOST, srv.DEFAULT_PORT)
    assert (SDS.DEFAULT_HOST, SDS.DEFAULT_PORT) == (
        srv.DEFAULT_HOST, srv.DEFAULT_PORT)


def test_broken_import_uses_the_fallback_host_and_port(broken_server_import):
    assert (broken_server_import.DEFAULT_HOST,
            broken_server_import.DEFAULT_PORT) == ("127.0.0.1", 8860)


# -- S144-T-2043: the docstring names what main() really calls --------------

def test_docstring_names_serve_forever_not_the_cli():
    doc = SDS.__doc__ or ""
    assert "Wrapper around ``agents.daemon_slayer.cli serve``" not in doc
    assert "serve_forever" in doc
    from agents.daemon_slayer import server as srv
    import inspect
    assert inspect.signature(SDS.main).parameters["serve"].default is (
        srv.serve_forever)
