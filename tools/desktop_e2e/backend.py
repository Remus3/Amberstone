# arch: tool - desktop E2E real backend (venv only) | section=tools | frozen=no
"""The REAL desktop backend for `harness.Harness` (ADR-019).

Runs only inside the tools venv `<sidecar>/RC/Tools/desktop_e2e_venv`
(`requirements-tools.txt`). The ONLY RC module that imports pywinauto / mss
(guard: `tests/test_desktop_e2e_rails.py`). It never decides policy: every
call reaches it through the rails in `harness.py`.

Vanguard hygiene: windows are found with user32 (EnumWindows /
GetWindowThreadProcessId), never by a UIA walk over every top-level window,
so no accessibility call reaches another process's window; a process handle
(PROCESS_QUERY_LIMITED_INFORMATION) is opened only for a pid this run owns -
the harness checks ownership before it asks for a name. The process list for
the game check is a Toolhelp snapshot, which opens no process handle.
"""
from __future__ import annotations

import contextlib
import ctypes
import math
import re
import subprocess
import time
from collections.abc import Mapping
from ctypes import wintypes
from pathlib import Path

# A window handle is opaque here (a pywinauto WindowSpecification at runtime).
Window = object


def _dpi_aware() -> None:
    """Physical pixels, so UIA rects, mss and the virtual-screen size agree."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except (AttributeError, OSError):
        with contextlib.suppress(AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()


_dpi_aware()

import mss  # noqa: E402
import mss.tools  # noqa: E402
import win32con  # noqa: E402
import win32gui  # noqa: E402
import win32process  # noqa: E402
from pywinauto import Desktop, keyboard  # noqa: E402
from pywinauto.findwindows import ElementNotFoundError  # noqa: E402

CREATE_NO_WINDOW = 0x08000000
_NO_INHERIT = False  # OpenProcess bInheritHandle: child handles are never inherited
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
STILL_ACTIVE = 259
TH32CS_SNAPPROCESS = 0x2
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
_k32.CloseHandle.argtypes = (wintypes.HANDLE,)
_k32.GetExitCodeProcess.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
_k32.QueryFullProcessImageNameW.argtypes = (
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.CreateToolhelp32Snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


_k32.Process32FirstW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_k32.Process32NextW.argtypes = (wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32W))
_INVALID_HANDLE = ctypes.c_void_p(-1).value
# QueryFullProcessImageNameW: first try, then the NT long-path ceiling.
_NAME_BUFFERS = (1024, 32768)
_ERROR_INSUFFICIENT_BUFFER = 122
# How long kill() waits for a started proc to be reaped after each attempt.
_REAP_TIMEOUT = 5.0


def _read_one(el: object, name: str) -> object:
    """Try one UIA text pattern on `el`; return its value or '' on any failure."""
    try:
        if name == "value":
            return el.get_value()
        if name == "text":
            return el.iface_text.DocumentRange.GetText(-1)
        if name == "legacy":
            return el.legacy_properties().get("Value")
        return el.window_text()
    except (OSError, AttributeError, ValueError, RuntimeError):
        # Not every control implements every pattern; the caller tries the next.
        return ""


class RealBackend:
    """pywinauto UIA + mss + user32. Policy-free; `Harness` gates every call."""

    def __init__(self) -> None:
        """Track the processes this backend starts, for ownership and teardown."""
        self._procs: dict[int, subprocess.Popen] = {}

    # -- processes -------------------------------------------------------------
    def launch(self, argv: list[str]) -> int:
        """Start a GUI process (no console, no DETACHED_PROCESS); return its pid.

        CREATE_NO_WINDOW is ignored by a GUI-subsystem image and stops a
        console-subsystem one from flashing a console on the operator's box.
        """
        proc = subprocess.Popen(argv, creationflags=CREATE_NO_WINDOW)
        self._procs[proc.pid] = proc
        return proc.pid

    def process_name(self, pid: int) -> str:
        """Return the image basename of `pid`, or '' if it cannot be read."""
        h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, _NO_INHERIT, int(pid))
        if not h:
            return ""
        try:
            for n in _NAME_BUFFERS:
                buf = ctypes.create_unicode_buffer(n)
                size = wintypes.DWORD(n)
                if _k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    return Path(buf.value).name
                # Only a too-small buffer is worth a second, larger try.
                if ctypes.get_last_error() != _ERROR_INSUFFICIENT_BUFFER:
                    break
            return ""
        finally:
            _k32.CloseHandle(h)

    def running_process_names(self) -> list[str]:
        """Return every running image name via a Toolhelp snapshot."""
        snap = _k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
        if not snap or snap == _INVALID_HANDLE:
            msg = "CreateToolhelp32Snapshot failed"
            raise OSError(msg)
        names: list[str] = []
        try:
            entry = _PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
            ok = _k32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                names.append(entry.szExeFile)
                ok = _k32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            _k32.CloseHandle(snap)
        if not names:
            msg = "process snapshot came back empty"
            raise OSError(msg)
        return names

    def pid_alive(self, pid: int) -> bool:
        """Report whether `pid` is still running."""
        proc = self._procs.get(pid)
        if proc is not None:
            return proc.poll() is None
        h = _k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, _NO_INHERIT, int(pid))
        if not h:
            return False
        try:
            code = wintypes.DWORD()
            if not _k32.GetExitCodeProcess(h, ctypes.byref(code)):
                return True
            return code.value == STILL_ACTIVE
        finally:
            _k32.CloseHandle(h)

    def kill(self, pid: int) -> None:
        """Force-kill one of the run's own pids (taskkill /F, never Stop-Process).

        Never raises: `Harness.finish` calls this during teardown and then
        measures the outcome with `pid_alive`, so a hung or missing taskkill
        must not cost the run its signed report. A pid this backend started is
        also terminated through its own handle if taskkill left it running,
        then reaped so its handle is released.
        """
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["taskkill", "/F", "/PID", str(int(pid))],
                           capture_output=True, creationflags=CREATE_NO_WINDOW,
                           check=False, timeout=15)
        proc = self._procs.get(pid)
        if proc is None:
            return
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_REAP_TIMEOUT)
            return
        with contextlib.suppress(OSError):
            proc.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):
            proc.wait(timeout=_REAP_TIMEOUT)

    # -- windows -------------------------------------------------------------
    @staticmethod
    def _hwnds_of(pid: int) -> list[int]:
        found: list[int] = []

        def _cb(hwnd: int, _arg: object) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                _tid, wpid = win32process.GetWindowThreadProcessId(hwnd)
                if wpid == pid:
                    found.append(hwnd)
            return True

        win32gui.EnumWindows(_cb, None)
        return found

    def find_window(self, pid: int, timeout: float) -> Window:
        """Return a WindowSpecification for the top window of `pid`, or raise.

        `timeout` is finite seconds >= 0 (ValueError otherwise: an infinite one
        polled forever). TimeoutError when no window shows in time, or at once
        when a pid this backend started has already exited.
        """
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or not math.isfinite(timeout) or timeout < 0):
            msg = f"find_window timeout must be finite seconds >= 0, got {timeout!r}"
            raise ValueError(msg)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            proc = self._procs.get(pid)
            if proc is not None and proc.poll() is not None:
                msg = f"pid {pid} exited (rc {proc.poll()}) before showing a window"
                raise TimeoutError(msg)
            hwnds = self._hwnds_of(pid)
            if hwnds:
                # Resolve once now so a dead handle fails here; it still supports
                # child_window and resolves to the wrapper on later use. A window
                # that closed between the enumeration and the resolve is retried.
                spec = Desktop(backend="uia").window(handle=hwnds[0])
                try:
                    spec.wrapper_object()
                except ElementNotFoundError:
                    time.sleep(0.25)
                    continue
                return spec
            time.sleep(0.25)
        msg = f"no visible window for pid {pid} within {timeout}s"
        raise TimeoutError(msg)

    def window_pid(self, win: Window) -> int:
        """Return the owning pid of a window handle."""
        _tid, pid = win32process.GetWindowThreadProcessId(win.handle)
        return int(pid)

    def foreground_pid(self) -> int:
        """Return the pid that owns the current foreground window (0 if none)."""
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd:
            return 0
        _tid, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid)

    def focus(self, win: Window) -> None:
        """Bring a window to the foreground and let it settle."""
        win.set_focus()
        time.sleep(0.2)

    @staticmethod
    def _child(win: Window, spec: Mapping[str, object]) -> Window:
        if not spec:
            return win
        return win.child_window(**dict(spec)).wrapper_object()

    def click(self, win: Window, spec: Mapping[str, object]) -> None:
        """Real-mouse click (SendInput) on a child element of `win`."""
        self._child(win, spec).click_input()

    def press_button(self, win: Window, title: str) -> None:
        """Invoke a titled button via UIA (no real mouse)."""
        # The dialog arrives after WM_CLOSE, owned by the same process; an
        # apostrophe may be typographic, so match any character there.
        rx = "^" + re.escape(title).replace("'", ".") + "$"
        btn = win.child_window(title_re=rx, control_type="Button")
        btn.wait("exists enabled", timeout=10)
        btn.wrapper_object().invoke()

    def type_keys(self, _win: Window, keys: str) -> None:
        """Type already-escaped keys into the foreground via SendInput.

        `_win` is unused: SendInput targets the foreground window, which the
        Harness has already confirmed is the owned window before calling.
        """
        keyboard.send_keys(keys, with_spaces=True, with_newlines=False, pause=0.02)

    def read_text(self, win: Window, spec: Mapping[str, object]) -> str:
        """Read an element's text through the first UIA pattern that returns it."""
        el = self._child(win, spec)
        for name in ("value", "text", "legacy", "window"):
            got = _read_one(el, name)
            if got:
                return str(got)
        return ""

    # -- pixels ------------------------------------------------------------------
    def virtual_screen_size(self) -> tuple[int, int]:
        """Return the virtual desktop size in physical pixels."""
        u32 = ctypes.windll.user32
        return (u32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
                u32.GetSystemMetrics(SM_CYVIRTUALSCREEN))

    def screenshot_desktop(self, path: Path) -> tuple[int, int]:
        """Grab the whole virtual desktop to `path`; return its size."""
        with mss.mss() as sct:
            img = sct.grab(sct.monitors[0])  # [0] = the whole virtual desktop
            mss.tools.to_png(img.rgb, img.size, output=str(path))
            return (img.size.width, img.size.height)

    def screenshot_window(self, win: Window, path: Path) -> None:
        """Grab the rectangle of one window to `path`."""
        r = win.rectangle()
        region = {"left": r.left, "top": r.top,
                  "width": max(1, r.width()), "height": max(1, r.height())}
        with mss.mss() as sct:
            img = sct.grab(region)
            mss.tools.to_png(img.rgb, img.size, output=str(path))

    def close_window(self, win: Window) -> None:
        """Post WM_CLOSE to a window (polite close)."""
        win32gui.PostMessage(win.handle, win32con.WM_CLOSE, 0, 0)
