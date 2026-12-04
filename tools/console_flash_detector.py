"""Event-driven console-window detector. Run under pythonw, join with the attributor.

WHY EVENT-DRIVEN AND NOT A POLL. A console flash on this box lives about 20-40
ms. A 250 ms EnumWindows poll came back CLEAN while the flash was real (measured
2026-08-01); polling had to drop to 8 ms to catch it, and at that cadence a
single ``Get-CimInstance`` lookup inside the loop - about 65 ms, measured
2026-09-14 - blinds the sampler for longer than a window exists, exactly when
one exists. So this detector does no lookup inside its hot path at all: it
subscribes to SetWinEventHook for EVENT_OBJECT_CREATE..EVENT_OBJECT_SHOW,
out-of-context, all processes, and STAMPS EVERY LINE AT RECEIPT BEFORE ANY
LOOKUP. The pid / class / image-name resolution happens after the stamp, so a
slow resolve can lose a detail but can never move a timestamp.

WHAT IT PROVES ABOUT ITSELF. Absence of events is only evidence if the detector
was alive, and on 2026-09-14 a 63-byte sampler log with no END was read as a
quiet machine. So this one writes START, a HEARTBEAT every 30 s carrying the
message-pump counter and the measured pumps per second, ``HOOK LOST`` if
SetWinEventHook returns 0, if a heartbeat lands a full period late (the pump
thread was blocked, so events were not being delivered), or if the event
callback raised, and END. The attributor turns a heartbeat gap over 90 s into a
DEAD-WINDOW span rather than into silence, and lists every HOOK LOST line.

A CALLBACK ERROR IS NEVER SWALLOWED. ctypes catches an exception that escapes a
WINFUNCTYPE callback and hands it to sys.unraisablehook, which under pythonw
writes to a None stderr: the event would vanish with nothing in the log. So the
callback counts every error, writes the first one as ``HOOK LOST
reason=callback-error`` (exception TYPE only, never its message), and HEARTBEAT
and END carry ``errors=<n>``; END is preceded by a summary HOOK LOST line when
there was more than one.

A BAD DURATION IS REFUSED, NOT RUN. ``--seconds nan`` or a negative value used
to write START and END with rc 0 and no capture window - the exact shape of a
watched quiet machine - and ``inf`` never ended. A duration that is not a finite
number >= 0 now returns 2 before the log is opened or the hook installed. 0 is
kept as a hook-install probe (START, END, no window).

EXPECT TWO EVENTS PER CONSOLE SPAWN, not one. Measured 2026-09-15: one
unflagged cmd.exe produced EVENT_OBJECT_CREATE against the conhost pid and
EVENT_OBJECT_SHOW against the console program's own pid, on the same hwnd,
about 17 ms apart. A 40 ms poll sees one of them. That is the same source at
higher resolution, not two sources - do not read the count as a flash rate.

The log is an APPEND STREAM, deliberately not an atomic whole-file write: a
capture that is killed mid-run must still carry everything it saw up to the
kill, and a session-launched capture dies with the session (measured, run 3 on
2026-09-14). A kill can cut the last line short, so a stream opened on a file
whose last byte is not LF writes one LF first; otherwise the next START would
be glued onto the cut line and the attributor would never see it. Output lands under the gitignored ops/runtime/console_flash/
(the ops/runtime/ rule in .gitignore) and carries basenames only - never a command line, which would
publish the account home directory and neighbouring project names.

Usage:
  pythonw.exe tools/console_flash_detector.py --seconds 90
  python.exe  tools/console_flash_detector.py --seconds 90 --out capture.log
"""
from __future__ import annotations

import argparse
import ctypes
import math
import os
import sys
import time
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "ops" / "runtime" / "console_flash"

EVENT_OBJECT_CREATE = 0x8000
EVENT_OBJECT_SHOW = 0x8002
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
OBJID_WINDOW = 0
PM_REMOVE = 0x0001
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

#: The two window classes a flashing console can wear on Windows 10/11: the
#: classic conhost window and the Windows Terminal hosting window.
CONSOLE_CLASSES = ("ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS")

HEARTBEAT_SECONDS = 30.0
PUMP_SLEEP_SECONDS = 0.005


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _ends_mid_line(path: Path) -> bool:
    """True when `path` is non-empty and its last byte is not LF."""
    with path.open("rb") as fh:
        fh.seek(0, os.SEEK_END)
        if fh.tell() == 0:
            return False
        fh.seek(-1, os.SEEK_END)
        return fh.read(1) != b"\n"


def _valid_seconds(seconds: object) -> bool:
    """A capture duration is a finite real number >= 0 (bool is not a number here)."""
    if isinstance(seconds, bool) or not isinstance(seconds, (int, float)):
        return False
    return math.isfinite(seconds) and seconds >= 0


class _Stream:
    """Append-only line writer. Flushed per line so a kill loses nothing."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        self._fh = path.open("a", encoding="ascii", errors="replace", newline="\n")
        try:
            if _ends_mid_line(path):
                # A previous capture was killed mid-line; close that line so this
                # run's START starts a line of its own.
                self._fh.write("\n")
                self._fh.flush()
        except BaseException:
            self._fh.close()
            raise

    def write(self, line: str) -> None:
        self._fh.write(line.rstrip("\n") + "\n")
        self._fh.flush()

    def close(self) -> None:
        self._fh.close()


class _Win32:
    """The handful of user32/kernel32 entry points this needs, typed."""

    def __init__(self) -> None:
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self.user32.SetWinEventHook.restype = wintypes.HANDLE
        self.user32.SetWinEventHook.argtypes = [
            wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE,
            ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
        ]
        self.user32.UnhookWinEvent.argtypes = [wintypes.HANDLE]
        self.user32.GetClassNameW.argtypes = [
            wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.user32.GetWindowThreadProcessId.argtypes = [
            wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.kernel32.OpenProcess.restype = wintypes.HANDLE
        self.kernel32.OpenProcess.argtypes = [
            wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        self.kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.kernel32.QueryFullProcessImageNameW.argtypes = [
            wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
            ctypes.POINTER(wintypes.DWORD)]

    def class_name(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        self.user32.GetClassNameW(wintypes.HWND(hwnd), buf, 256)
        return buf.value

    def pid_of(self, hwnd: int) -> int:
        pid = wintypes.DWORD(0)
        self.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        return int(pid.value)

    def image_basename(self, pid: int) -> str:
        if not pid:
            return "?"
        handle = self.kernel32.OpenProcess(
            PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return "?"
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(size.value)
            if not self.kernel32.QueryFullProcessImageNameW(
                    handle, 0, buf, ctypes.byref(size)):
                return "?"
            # BASENAME ONLY. The full image path names the account home
            # directory on this box, and a capture is a tracked-file hazard.
            return Path(buf.value).name or "?"
        finally:
            self.kernel32.CloseHandle(handle)


_WINEVENTPROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD,
) if sys.platform == "win32" else None


def _say(text: str) -> None:
    """Print to stderr when there is one (pythonw has none)."""
    if sys.stderr is not None:
        sys.stderr.write(text + "\n")


def run(seconds: float, out_path: Path) -> int:
    """Capture for `seconds`, writing the event stream to `out_path`.

    The log stream is opened here and closed here, whatever `_capture` does:
    a raise from the Win32 binding, the hook install or any log write used to
    strand the open handle (S144-P-356).

    Returns 2, having written nothing, for a non-Windows host or a duration
    that is not a finite number >= 0 (S144-T-1730)."""
    if sys.platform != "win32":
        _say("console_flash_detector runs on Windows only")
        return 2
    if not _valid_seconds(seconds):
        _say(f"console_flash_detector: --seconds must be a finite number >= 0, got {seconds!r}")
        return 2

    stream = _Stream(out_path)
    try:
        return _capture(seconds, out_path, stream)
    finally:
        stream.close()


def _capture(seconds: float, out_path: Path, stream: _Stream) -> int:
    """The hook, the message pump and the log lines; the caller owns `stream`."""
    api = _Win32()
    counters = {"events": 0, "pumps": 0, "errors": 0}

    def _record(stamp, event, hwnd, id_object):
        if id_object != OBJID_WINDOW or not hwnd:
            return
        handle = int(hwnd)
        cls = api.class_name(handle)
        if cls not in CONSOLE_CLASSES:
            return
        pid = api.pid_of(handle)
        exe = api.image_basename(pid)
        counters["events"] += 1
        stream.write(
            f"EVENT ts={stamp} event=0x{event:04x} hwnd=0x{handle:08x} pid={pid} exe={exe} cls={cls}")

    def _on_event(_hook, event, hwnd, id_object, _id_child, _thread, _ms):
        try:
            # STAMP FIRST. Everything after this line is a lookup that can be slow.
            stamp = _now()
            _record(stamp, event, hwnd, id_object)
        except Exception as exc:  # noqa: BLE001 - ctypes swallows anything that escapes a callback
            counters["errors"] += 1
            if counters["errors"] == 1:
                _write_quietly(
                    stream,
                    f"HOOK LOST ts={_now()} reason=callback-error type={type(exc).__name__} errors=1")

    callback = _WINEVENTPROC(_on_event)
    # START goes out BEFORE the hook is installed: a failing log write must not
    # leave a live hook behind with nothing to unhook it.
    stream.write(f"START ts={_now()} seconds={seconds:.0f} pid={os.getpid()} out={out_path.name}")
    hook = api.user32.SetWinEventHook(
        EVENT_OBJECT_CREATE, EVENT_OBJECT_SHOW, None,
        ctypes.cast(callback, ctypes.c_void_p), 0, 0,
        WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)

    if not hook:
        stream.write(f"HOOK LOST ts={_now()} reason=SetWinEventHook-returned-0")
        stream.write(f"END ts={_now()} events=0 pumps=0 errors=0")
        return 1

    msg = wintypes.MSG()
    started = time.monotonic()
    deadline = started + seconds
    next_beat = started + HEARTBEAT_SECONDS
    last_beat_at = started
    last_beat_pumps = 0
    try:
        while time.monotonic() < deadline:
            while api.user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_REMOVE):
                api.user32.TranslateMessage(ctypes.byref(msg))
                api.user32.DispatchMessageW(ctypes.byref(msg))
            counters["pumps"] += 1
            time.sleep(PUMP_SLEEP_SECONDS)
            now = time.monotonic()
            if now >= next_beat:
                turned = counters["pumps"] - last_beat_pumps
                rate = turned / max(now - last_beat_at, 1e-6)
                stream.write(
                    "HEARTBEAT ts={} pumps={} pumps_per_second={:.1f} events={} errors={}".format(
                        _now(), counters["pumps"], rate, counters["events"], counters["errors"]))
                # The heartbeat runs on the pump thread, so it can never see a
                # pump count of zero (the old `turned == 0` test was dead): a
                # stall shows as a heartbeat that is LATE. A full period late
                # means no message was pumped - no event delivered - for that
                # long (S144-T-1731).
                late = now - next_beat
                if late >= HEARTBEAT_SECONDS:
                    stream.write(
                        f"HOOK LOST ts={_now()} reason=message-pump-stalled late_s={late:.1f}")
                last_beat_at = now
                last_beat_pumps = counters["pumps"]
                next_beat = now + HEARTBEAT_SECONDS
    except KeyboardInterrupt:
        stream.write(f"HOOK LOST ts={_now()} reason=interrupted")
    finally:
        api.user32.UnhookWinEvent(hook)
        if counters["errors"] > 1:
            stream.write(
                f"HOOK LOST ts={_now()} reason=callback-error errors={counters['errors']}")
        stream.write("END ts={} events={} pumps={} errors={}".format(
            _now(), counters["events"], counters["pumps"], counters["errors"]))
    return 0


def _write_quietly(stream: _Stream, line: str) -> None:
    """Best-effort write from inside the WinEvent callback, where a raise is lost anyway."""
    try:
        stream.write(line)
    except (OSError, ValueError):
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="log every console window that appears, stamped at receipt")
    parser.add_argument("--seconds", type=float, default=90.0,
                        help="capture duration (default 90)")
    parser.add_argument("--out", type=Path, default=None,
                        help="capture log path (default ops/runtime/console_flash/)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    out = args.out or (DEFAULT_DIR / "console_flash_detector.log")
    return run(args.seconds, out)


if __name__ == "__main__":
    raise SystemExit(main())
