"""s144 true-audit cycle 383 - agents/_supervisor_common.py (S144-T-1270..1273).

The Phase 3 supervisor's leaf module: the singleton lock, the port / bind
readers and the decisions-file check run on every supervisor start.

S144-T-1270 - ``_pid_alive`` failed OPEN and could crash:
  * a sentinel naming a pid outside the C int range (``99999999999``) made
    ``os.kill`` raise ``OverflowError``, which ``except (OSError, ...)`` does
    not catch, so ``acquire_lock`` crashed on every start until someone
    deleted the file (measured on Python 3.14, Windows);
  * on Windows ``os.kill(pid, 0)`` raises WinError 87 for a live pid too
    (measured from a CREATE_NO_WINDOW child, the service host's case), so the
    answer came from a ``tasklist`` spawn; when that spawn failed or hit its
    5 s timeout the pid read DEAD, and ``acquire_lock`` reclaimed a LIVE
    supervisor's claim - two supervisors. The spawn also blocked the asyncio
    heartbeat for up to 5 s from ``_check_sentinel_conflict``.
  Windows now asks OpenProcess / GetExitCodeProcess (the ``ops/loop/slots.py``
  ``pid_alive`` rule: a pid it cannot query is ALIVE), never ``os.kill``.

S144-T-1271 - ``_env_port`` returned any int: ``70000`` reached ``bind`` as an
  ``OverflowError`` (not the OSError the preflight catches) and ``0`` passed
  the preflight and bound a random port. Out of 1..65535 now falls back.

S144-T-1272 - ``_env_bind_host`` accepted IPv6 literals, but the :8890
  ThreadingTCPServer and the preflight probe are AF_INET, so ``::1`` failed
  both and the supervisor aborted with a false "port already in use". Only
  IPv4 literals are accepted now; anything else is loopback as before.

S144-T-1273 - ``_verify_decisions_version`` promised a RuntimeError (the one
  ``_run`` logs cleanly) but a JSON list raised AttributeError, undecodable
  bytes raised UnicodeDecodeError, a deeply nested document raised
  RecursionError and an unreadable path raised a raw OSError. A UTF-8 BOM
  stays refused: lib/modes.py reads the same file as strict UTF-8.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
from pathlib import Path

import pytest

from agents import _supervisor_common as common
from tests._module_view import bind_module_view, bind_subprocess

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_HUGE_PID = 99_999_999_999  # synthetic: outside every OS's pid range


def _dead_pid() -> int:
    """The pid of a child that has exited and been reaped."""
    child = subprocess.Popen([sys.executable, "-c", "pass"], creationflags=_NO_WINDOW)
    child.wait(timeout=60)
    return child.pid


# ---------------------------------------------------------------------------
# S144-T-1270: _pid_alive
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("pid", [0, -1, _HUGE_PID, 2**32 + 5])
def test_pid_alive_out_of_range_pid_is_dead_not_a_crash(pid):
    assert common._pid_alive(pid) is False


def test_pid_alive_this_process_is_alive():
    assert common._pid_alive(os.getpid()) is True


def test_pid_alive_reaped_child_is_dead():
    assert common._pid_alive(_dead_pid()) is False


@pytest.fixture
def state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    st = tmp_path / "state"
    st.mkdir()
    monkeypatch.setattr(common, "STATE_DIR", st)
    monkeypatch.setattr(common, "LOCKFILE", st / "lockfile")
    monkeypatch.setattr(common, "_LOCK_OWNER_PID", None)
    monkeypatch.setattr(common, "_LOCK_OWNER_SENTINEL", None)
    return st


def test_acquire_lock_reclaims_a_sentinel_naming_an_impossible_pid(state):
    sentinel = state / "lockfile.sentinel"
    sentinel.write_bytes(str(_HUGE_PID).encode("ascii"))
    assert common.acquire_lock() is True
    assert sentinel.read_bytes() == str(os.getpid()).encode("ascii")
    assert json.loads((state / "lockfile").read_text(encoding="utf-8"))["pid"] == os.getpid()


def test_sentinel_conflict_with_an_impossible_pid_is_reported_not_raised(state, monkeypatch):
    sentinel = state / "lockfile.sentinel"
    sentinel.write_bytes(str(_HUGE_PID).encode("ascii"))
    monkeypatch.setattr(common, "_SENTINEL_CONFLICTS", 0)
    monkeypatch.setattr(common, "_SENTINEL_CONFLICT_PID", None)
    monkeypatch.setattr(common, "_SENTINEL_CONFLICT_LOGGED_AT", 0.0)
    assert common._check_sentinel_conflict(sentinel) is True
    assert common._SENTINEL_CONFLICT_PID == _HUGE_PID


@pytest.mark.skipif(sys.platform != "win32", reason="the os.kill / tasklist fallback is the Windows path")
def test_windows_live_pid_never_reads_dead_when_the_spawned_probe_fails(monkeypatch):
    """The measured fail-open: os.kill raises WinError 87 for a live pid
    (no-console child) and the tasklist probe times out - the live pid read
    dead. The answer must come from neither."""
    def _kill(_pid, _sig):
        raise OSError(22, "The parameter is incorrect", None, 87)

    def _check_output(*_a, **_kw):
        raise subprocess.TimeoutExpired(cmd="tasklist", timeout=5)

    bind_module_view(monkeypatch, common, "os", kill=_kill)
    bind_subprocess(monkeypatch, common, check_output=_check_output)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                             creationflags=_NO_WINDOW)
    try:
        assert common._pid_alive(child.pid) is True
    finally:
        child.kill()
        child.wait(timeout=60)


class _FakeK32:
    """OpenProcess / GetExitCodeProcess / CloseHandle stand-ins."""

    def __init__(self, handle: int, exit_code: int = 259, query_ok: bool = True):
        self.handle = handle
        self.exit_code = exit_code
        self.query_ok = query_ok
        self.opened: list[tuple] = []
        self.closed: list[int] = []

    def OpenProcess(self, access, inherit, pid):  # noqa: N802 - Win32 name
        self.opened.append((access, inherit, pid))
        return self.handle

    def GetExitCodeProcess(self, handle, code_ref):  # noqa: N802 - Win32 name
        if not self.query_ok:
            return 0
        code_ref._obj.value = self.exit_code
        return 1

    def CloseHandle(self, handle):  # noqa: N802 - Win32 name
        self.closed.append(handle)
        return 1


def _bind_api(monkeypatch, k32: _FakeK32, last_error: int = 0) -> None:
    monkeypatch.setattr(common, "_win_api", lambda: (k32, lambda: last_error))


@pytest.mark.parametrize(("last_error", "expected"), [
    (87, False),   # ERROR_INVALID_PARAMETER: no such process
    (5, True),     # ERROR_ACCESS_DENIED: it exists, we cannot open it
    (0, True),     # anything else unknown: conservative
])
def test_win_pid_alive_open_failure(monkeypatch, last_error, expected):
    k32 = _FakeK32(handle=0)
    _bind_api(monkeypatch, k32, last_error)
    assert common._win_pid_alive(4242) is expected
    assert k32.opened == [(common._PROCESS_QUERY_LIMITED_INFORMATION, False, 4242)]
    assert k32.closed == []


@pytest.mark.parametrize(("exit_code", "query_ok", "expected"), [
    (259, True, True),    # STILL_ACTIVE
    (0, True, False),     # exited
    (1, True, False),     # exited with a code
    (0, False, True),     # GetExitCodeProcess failed: unknown = alive
])
def test_win_pid_alive_exit_code(monkeypatch, exit_code, query_ok, expected):
    k32 = _FakeK32(handle=77, exit_code=exit_code, query_ok=query_ok)
    _bind_api(monkeypatch, k32)
    assert common._win_pid_alive(4242) is expected
    assert k32.closed == [77]


def test_win_pid_alive_closes_the_handle_when_the_query_raises(monkeypatch):
    k32 = _FakeK32(handle=78)

    def _boom(*_a):
        raise OSError("query failed")

    k32.GetExitCodeProcess = _boom
    _bind_api(monkeypatch, k32)
    with pytest.raises(OSError, match="query failed"):
        common._win_pid_alive(4242)
    assert k32.closed == [78]


def test_win_pid_alive_api_unavailable_is_alive(monkeypatch):
    def _no_api():
        raise OSError("no kernel32")

    monkeypatch.setattr(common, "_win_api", _no_api)
    assert common._win_pid_alive(4242) is True


def test_pid_alive_dispatches_windows_to_the_api_not_os_kill(monkeypatch):
    k32 = _FakeK32(handle=79, exit_code=259)
    _bind_api(monkeypatch, k32)

    def _kill(_pid, _sig):
        raise AssertionError("os.kill must not be the Windows liveness probe")

    bind_module_view(monkeypatch, common, "os", kill=_kill)
    bind_module_view(monkeypatch, common, "sys", platform="win32")
    assert common._pid_alive(4242) is True
    assert k32.closed == [79]


# ---------------------------------------------------------------------------
# S144-T-1271: _env_port
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("raw", "expected"), [
    ("0", 1234),
    ("-1", 1234),
    ("65536", 1234),
    ("70000", 1234),
    ("abc", 1234),
    ("", 1234),
    ("1", 1),
    ("65535", 65535),
    (" 8890 ", 8890),
])
def test_env_port_accepts_only_a_bindable_port(monkeypatch, raw, expected):
    monkeypatch.setenv("RC_TEST_PORT_S144T1271", raw)
    assert common._env_port("RC_TEST_PORT_S144T1271", 1234) == expected


def test_env_port_unset_is_the_default(monkeypatch):
    monkeypatch.delenv("RC_TEST_PORT_S144T1271", raising=False)
    assert common._env_port("RC_TEST_PORT_S144T1271", 8890) == 8890


# ---------------------------------------------------------------------------
# S144-T-1272: _env_bind_host
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["::1", "::", "fe80::1", "::ffff:127.0.0.1"])
def test_bind_host_refuses_ipv6_literals(monkeypatch, raw):
    monkeypatch.setenv("RC_TEST_BIND_S144T1272", raw)
    assert common._env_bind_host("RC_TEST_BIND_S144T1272") == "127.0.0.1"


@pytest.mark.parametrize("raw", ["127.0.0.1", " 127.0.0.1 ", "::1"])
def test_every_accepted_bind_host_is_af_inet_bindable(monkeypatch, raw):
    """What the reader returns, the AF_INET servers can bind."""
    monkeypatch.setenv("RC_TEST_BIND_S144T1272", raw)
    host = common._env_bind_host("RC_TEST_BIND_S144T1272")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((host, 0))
    finally:
        sock.close()


# ---------------------------------------------------------------------------
# S144-T-1273: _verify_decisions_version
# ---------------------------------------------------------------------------

def _decisions(state: Path) -> Path:
    return state / "resolved_decisions.json"


def _good_doc() -> bytes:
    return json.dumps({"version": common.EXPECTED_DECISIONS_VERSION}).encode("utf-8")


def test_decisions_valid_file_passes(state):
    _decisions(state).write_bytes(_good_doc())
    common._verify_decisions_version()


def test_decisions_utf8_bom_is_refused_like_lib_modes(state):
    """lib/modes.py reads the same file as strict UTF-8 at import, so a BOM
    copy is refused there whatever this check says; the two readers agree."""
    _decisions(state).write_bytes(b"\xef\xbb\xbf" + _good_doc())
    with pytest.raises(RuntimeError, match="malformed JSON"):
        common._verify_decisions_version()


@pytest.mark.parametrize(("body", "needle"), [
    (b"[1, 2]", "not a JSON object"),
    (b'"phase3-1.1"', "not a JSON object"),
    (b"\xff\xfe{}", "not valid UTF-8"),
    (b"[" * 100_000, "malformed JSON"),
    (b"{not json", "malformed JSON"),
    (json.dumps({"version": "phase3-0.9"}).encode("utf-8"), "version mismatch"),
    (b"{}", "version mismatch"),
])
def test_decisions_bad_file_raises_runtimeerror(state, body, needle):
    _decisions(state).write_bytes(body)
    with pytest.raises(RuntimeError, match=needle):
        common._verify_decisions_version()


def test_decisions_missing_raises_runtimeerror(state):
    with pytest.raises(RuntimeError, match="missing"):
        common._verify_decisions_version()


def test_decisions_unreadable_path_raises_runtimeerror(state):
    _decisions(state).mkdir()  # a directory where the file should be
    with pytest.raises(RuntimeError, match="cannot be read"):
        common._verify_decisions_version()


def test_fake_k32_reference_shape():
    """The fake writes through ``byref`` the way the real code passes it."""
    import ctypes
    k32 = _FakeK32(handle=1, exit_code=7)
    code = ctypes.c_ulong()
    assert k32.GetExitCodeProcess(1, ctypes.byref(code)) == 1
    assert code.value == 7
