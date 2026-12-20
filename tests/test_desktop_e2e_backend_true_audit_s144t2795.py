"""True-audit pins for tools/desktop_e2e/backend.py (S144-T-2795..2799).

The real backend imports pywinauto / mss / pywin32, which live only in the
tools venv (ADR-019). These tests install FAKE stand-ins in sys.modules for the
duration of one test, import the backend fresh, swap its kernel32 binding for a
fake and never touch a real window, process or screen. Every fake module is
removed again afterwards, so the "the suite never imports pywinauto or mss"
guard in tests/test_desktop_e2e_rails.py still holds for the rest of the run.

- S144-T-2795: kill() never raises (a hung or missing taskkill used to escape
  Harness.finish() and lose the signed report) and reaps / force-terminates a
  pid this backend started.
- S144-T-2796: find_window() fails fast when the owned process has already
  exited, instead of sleeping out the whole timeout.
- S144-T-2797: find_window() retries a window that vanished between the
  enumeration and the UIA resolve, and refuses a non-finite or negative timeout
  (an infinite one used to poll forever).
- S144-T-2798: launch() starts the child with CREATE_NO_WINDOW, as its
  docstring always claimed.
- S144-T-2799: process_name() retries with a full-length buffer, so an image
  path longer than the first buffer no longer reads as '' (an unreadable name
  is never denied by rails.assert_not_denied).
"""
from __future__ import annotations

import ctypes
import importlib
import subprocess
import sys
import types

import pytest

from tests._module_view import bind_subprocess

_MOD = "tools.desktop_e2e.backend"


class _ElementNotFoundError(Exception):
    """Stand-in for pywinauto.findwindows.ElementNotFoundError."""


def _fake_modules() -> dict[str, types.ModuleType]:
    mss = types.ModuleType("mss")
    mss_tools = types.ModuleType("mss.tools")
    mss.tools = mss_tools
    win32con = types.ModuleType("win32con")
    win32con.WM_CLOSE = 0x10
    win32gui = types.ModuleType("win32gui")
    win32gui.enum = []
    win32gui.EnumWindows = lambda cb, arg: [cb(h, arg) for h in list(win32gui.enum)]
    win32gui.IsWindowVisible = lambda h: True
    win32process = types.ModuleType("win32process")
    win32process.GetWindowThreadProcessId = lambda h: (1, h // 10)
    pywinauto = types.ModuleType("pywinauto")
    pywinauto.Desktop = None  # set per test
    pywinauto.keyboard = types.SimpleNamespace(send_keys=lambda *a, **k: None)
    findwindows = types.ModuleType("pywinauto.findwindows")
    findwindows.ElementNotFoundError = _ElementNotFoundError
    pywinauto.findwindows = findwindows
    return {"mss": mss, "mss.tools": mss_tools, "win32con": win32con,
            "win32gui": win32gui, "win32process": win32process,
            "pywinauto": pywinauto, "pywinauto.findwindows": findwindows}


@pytest.fixture
def be(monkeypatch):
    """Import the backend against fake GUI modules; undo every trace afterwards."""
    if sys.platform != "win32":
        pytest.skip("the backend binds kernel32 at import")
    fakes = _fake_modules()
    for name, mod in fakes.items():
        monkeypatch.setitem(sys.modules, name, mod)
    monkeypatch.delitem(sys.modules, _MOD, raising=False)
    mod = importlib.import_module(_MOD)
    yield mod, fakes
    sys.modules.pop(_MOD, None)


class _Proc:
    def __init__(self, pid=4321, rc=None):
        self.pid = pid
        self.rc = rc
        self.killed = False
        self.waited = []

    def poll(self):
        return self.rc

    def kill(self):
        self.killed = True
        self.rc = 1

    def wait(self, timeout=None):
        self.waited.append(timeout)
        if self.rc is None:
            raise subprocess.TimeoutExpired("x", timeout)
        return self.rc


# -- S144-T-2795: kill never raises ------------------------------------------
@pytest.mark.parametrize("exc", [subprocess.TimeoutExpired("taskkill", 15),
                                 FileNotFoundError("taskkill")])
def test_kill_swallows_a_hung_or_missing_taskkill_for_an_unowned_pid(be, monkeypatch, exc):
    mod, _ = be

    def boom(*a, **k):
        raise exc

    bind_subprocess(monkeypatch, mod, run=boom)
    mod.RealBackend().kill(999)  # must not raise


def test_kill_force_terminates_and_reaps_a_started_proc_taskkill_missed(be, monkeypatch):
    mod, _ = be
    calls = []

    def hung(argv, **k):
        calls.append(argv)
        raise subprocess.TimeoutExpired("taskkill", 15)

    bind_subprocess(monkeypatch, mod, run=hung)
    rb = mod.RealBackend()
    proc = _Proc()
    rb._procs[proc.pid] = proc
    rb.kill(proc.pid)
    assert calls and calls[0][:3] == ["taskkill", "/F", "/PID"]
    assert proc.killed, "a pid this run started must be terminated directly"
    assert proc.waited, "the started proc must be reaped"
    assert rb.pid_alive(proc.pid) is False


def test_kill_reaps_a_started_proc_taskkill_did_end(be, monkeypatch):
    mod, _ = be
    proc = _Proc()

    def ok(argv, **k):
        proc.rc = 1
        return subprocess.CompletedProcess(argv, 0)

    bind_subprocess(monkeypatch, mod, run=ok)
    rb = mod.RealBackend()
    rb._procs[proc.pid] = proc
    rb.kill(proc.pid)
    assert not proc.killed
    assert proc.waited


# -- S144-T-2796 / 2797: find_window ------------------------------------------
def test_find_window_fails_fast_when_the_started_proc_already_exited(be, monkeypatch):
    mod, _ = be
    rb = mod.RealBackend()
    rb._procs[55] = _Proc(pid=55, rc=3)
    slept = []
    monkeypatch.setattr(mod.time, "sleep", lambda s: slept.append(s))
    with pytest.raises(TimeoutError, match="exited"):
        rb.find_window(55, 30.0)
    assert sum(slept) < 1.0, slept


@pytest.mark.parametrize("bad", [float("inf"), float("nan"), -1.0, True, "5"])
def test_find_window_refuses_a_bad_timeout(be, bad):
    mod, _ = be
    with pytest.raises(ValueError, match="timeout"):
        mod.RealBackend().find_window(55, bad)


def test_find_window_retries_a_window_that_vanished_before_resolve(be, monkeypatch):
    mod, fakes = be
    fakes["win32gui"].enum = [550]  # pid 55 owns hwnd 550 (fake: hwnd // 10)
    tries = []

    class _Spec:
        def __init__(self, handle):
            self.handle = handle

        def wrapper_object(self):
            tries.append(self.handle)
            if len(tries) == 1:
                raise _ElementNotFoundError("gone")
            return self

    class _Desktop:
        def __init__(self, backend):
            assert backend == "uia"

        def window(self, handle):
            return _Spec(handle)

    monkeypatch.setattr(mod, "Desktop", _Desktop)
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    rb = mod.RealBackend()
    rb._procs[55] = _Proc(pid=55, rc=None)
    spec = rb.find_window(55, 5.0)
    assert spec.handle == 550
    assert len(tries) == 2


def test_find_window_still_times_out_with_no_window(be, monkeypatch):
    mod, _ = be
    clock = iter(range(1000))
    monkeypatch.setattr(mod.time, "monotonic", lambda: float(next(clock)))
    monkeypatch.setattr(mod.time, "sleep", lambda s: None)
    rb = mod.RealBackend()
    rb._procs[55] = _Proc(pid=55, rc=None)
    with pytest.raises(TimeoutError, match="no visible window"):
        rb.find_window(55, 3.0)


# -- S144-T-2798: launch flags -------------------------------------------------
def test_launch_uses_create_no_window(be, monkeypatch):
    mod, _ = be
    seen = {}

    class _Popen:
        def __init__(self, argv, **kw):
            seen.update(kw)
            self.pid = 77

    bind_subprocess(monkeypatch, mod, Popen=_Popen)
    rb = mod.RealBackend()
    assert rb.launch(["notepad.exe"]) == 77
    assert seen.get("creationflags") == mod.CREATE_NO_WINDOW == 0x08000000
    assert 77 in rb._procs


# -- S144-T-2799: process_name long path --------------------------------------
class _FakeK32:
    def __init__(self, path):
        self.path = path
        self.sizes = []
        self.closed = []

    def OpenProcess(self, access, inherit, pid):
        return 1234

    def CloseHandle(self, h):
        self.closed.append(h)
        return 1

    def QueryFullProcessImageNameW(self, h, flags, buf, size_ref):
        size = ctypes.cast(size_ref, ctypes.POINTER(ctypes.c_ulong)).contents
        self.sizes.append(size.value)
        if len(self.path) + 1 > size.value:
            ctypes.set_last_error(122)  # ERROR_INSUFFICIENT_BUFFER
            return 0
        ctypes.memmove(buf, ctypes.create_unicode_buffer(self.path),
                       (len(self.path) + 1) * ctypes.sizeof(ctypes.c_wchar))
        size.value = len(self.path)
        return 1


def test_process_name_reads_a_path_longer_than_the_first_buffer(be, monkeypatch):
    mod, _ = be
    path = "root\\" + "\\".join(["d" * 200] * 8) + "\\LeagueClientUx.exe"
    assert len(path) > 1024
    fake = _FakeK32(path)
    monkeypatch.setattr(mod, "_k32", fake)
    assert mod.RealBackend().process_name(4) == "LeagueClientUx.exe"
    assert fake.closed == [1234]


def test_process_name_short_path_and_unreadable(be, monkeypatch):
    mod, _ = be
    fake = _FakeK32("root\\x\\notepad.exe")
    monkeypatch.setattr(mod, "_k32", fake)
    assert mod.RealBackend().process_name(4) == "notepad.exe"
    assert fake.sizes == [1024]

    class _Denied(_FakeK32):
        def OpenProcess(self, *a):
            return 0

    monkeypatch.setattr(mod, "_k32", _Denied("x"))
    assert mod.RealBackend().process_name(4) == ""


def test_fake_modules_do_not_leak_past_a_test():
    for name in ("pywinauto", "mss", _MOD):
        mod = sys.modules.get(name)
        assert mod is None or getattr(mod, "__file__", None) is not None, name
