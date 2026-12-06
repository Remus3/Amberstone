"""s144 true-audit cycle 467 - tools/console_flash_detector.py says when it could not watch.

The detector's whole value is that an empty capture means a quiet machine. Four ways it could
produce an empty-looking capture that was not one (S144-T-1730..1733):

* S144-T-1730: ``--seconds nan`` / ``-5`` wrote START + END with rc 0 and no capture window, the
  shape of a watched quiet machine; ``inf`` never ended. A non-finite or negative duration is now
  refused with rc 2 before the log is opened or the hook installed.
* S144-T-1731: the "message-pump-stalled" HOOK LOST line could never be written: it fired when a
  heartbeat saw zero pumps, but the heartbeat runs inside the pump loop, so it always saw at
  least one. A heartbeat that arrives a full heartbeat period late now writes it.
* S144-T-1732: an exception inside the ctypes WinEvent callback (a failing log write, a lookup
  raising) is swallowed by ctypes - under pythonw its stderr is None - so the event vanished
  with nothing in the log. It is now counted, the first one is written as HOOK LOST, and END
  carries the count.
* S144-T-1733: the log is an append stream; a capture killed mid-line left a partial last line,
  and the next run's START was glued onto it, so the attributor never saw that START.
"""
from __future__ import annotations

import ctypes
import math
import sys

import pytest

from tools import console_flash_attribute as attr
from tools import console_flash_detector as det

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="the detector is Windows-only")


class _Clock:
    """Fake ``time`` for the detector: sleep() advances monotonic()."""

    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        self.t += seconds


class _FakeUser32:
    def __init__(self, clock, *, hook=4242, on_peek=None):
        self._clock = clock
        self._hook = hook
        self._on_peek = on_peek
        self.callback = None
        self.unhooked: list[object] = []
        self.peeks = 0

    def SetWinEventHook(self, _lo, _hi, _mod, proc, *_a):  # noqa: N802 - mirrors the Win32 name
        # Rebuild a callable from the real function pointer the detector registered, so a
        # call below goes through the ctypes thunk exactly as a real WinEvent delivery does.
        self.callback = det._WINEVENTPROC(proc.value)
        return self._hook

    def PeekMessageW(self, *_a):  # noqa: N802
        self.peeks += 1
        if self._on_peek is not None:
            self._on_peek(self)
        return 0

    def TranslateMessage(self, *_a):  # noqa: N802
        return 0

    def DispatchMessageW(self, *_a):  # noqa: N802
        return 0

    def UnhookWinEvent(self, hook):  # noqa: N802
        self.unhooked.append(hook)
        return 1


def _install(monkeypatch, *, on_peek=None, image=lambda pid: "cmd.exe", hook=4242):
    clock = _Clock()
    monkeypatch.setattr(det, "time", clock)
    monkeypatch.setattr(det, "PUMP_SLEEP_SECONDS", 1.0)
    user32 = _FakeUser32(clock, hook=hook, on_peek=on_peek)
    built: list[object] = []

    class _FakeWin32:
        def __init__(self):
            built.append(self)
            self.user32 = user32

        def class_name(self, _hwnd):
            return "ConsoleWindowClass"

        def pid_of(self, _hwnd):
            return 4321

        def image_basename(self, pid):
            return image(pid)

    monkeypatch.setattr(det, "_Win32", _FakeWin32)
    return clock, user32, built


def _lines(path):
    return path.read_bytes().decode("ascii").splitlines()


# -- S144-T-1730: the duration is validated before anything is opened ------------------------


@pytest.mark.parametrize("seconds", [math.nan, math.inf, -math.inf, -5.0, -0.001])
def test_bad_duration_is_refused_before_the_log_or_the_hook(tmp_path, monkeypatch, seconds):
    _clock, user32, built = _install(monkeypatch)
    out = tmp_path / "cap.log"
    assert det.run(seconds, out) == 2
    assert not out.exists(), "a refused duration must not leave a START/END that reads as a quiet machine"
    assert built == [] and user32.unhooked == []


@pytest.mark.parametrize("raw", ["nan", "inf", "-5"])
def test_cli_bad_duration_exits_2(tmp_path, monkeypatch, raw):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    assert det.main(["--seconds", raw, "--out", str(out)]) == 2
    assert not out.exists()


@pytest.mark.parametrize("seconds", [True, "90", None])
def test_non_number_duration_is_refused(tmp_path, monkeypatch, seconds):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    assert det.run(seconds, out) == 2
    assert not out.exists()


def test_zero_and_positive_durations_still_run(tmp_path, monkeypatch):
    _install(monkeypatch)
    for seconds, name in ((0.0, "zero.log"), (5, "five.log")):
        out = tmp_path / name
        assert det.run(seconds, out) == 0
        lines = _lines(out)
        assert lines[0].startswith("START ") and lines[-1].startswith("END ")


# -- S144-T-1731: a stalled pump is reported, a healthy one is not ----------------------------


def test_a_heartbeat_a_full_period_late_writes_pump_stalled(tmp_path, monkeypatch):
    def _stall_once(user32):
        if user32.peeks == 3:
            # A callback blocking the pump thread for 100 s (a slow lookup, a debugger, a
            # suspended process): the next heartbeat lands 70 s past its due time.
            user32._clock.t += 100.0

    _install(monkeypatch, on_peek=_stall_once)
    out = tmp_path / "cap.log"
    assert det.run(200.0, out) == 0
    lines = _lines(out)
    stalled = [ln for ln in lines if ln.startswith("HOOK LOST") and "message-pump-stalled" in ln]
    assert len(stalled) == 1, lines
    assert "late_s=" in stalled[0]
    # The attributor surfaces it: HOOK lines are listed in its report.
    report = attr.attribute(attr.parse_capture("\n".join(lines)))
    assert any("message-pump-stalled" in h for h in report.hook_lost)


def test_a_healthy_pump_writes_heartbeats_and_no_hook_lost(tmp_path, monkeypatch):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    assert det.run(100.0, out) == 0
    lines = _lines(out)
    assert sum(ln.startswith("HEARTBEAT ") for ln in lines) == 3
    assert not [ln for ln in lines if ln.startswith("HOOK LOST")], lines


# -- S144-T-1732: a callback error is counted and written, never swallowed --------------------


def _fire(user32):
    if user32.peeks in (2, 3, 4):
        user32.callback(4242, det.EVENT_OBJECT_SHOW, 0x1234, det.OBJID_WINDOW, 0, 0, 0)


def test_callback_events_are_logged_through_the_real_thunk(tmp_path, monkeypatch):
    _install(monkeypatch, on_peek=_fire)
    out = tmp_path / "cap.log"
    assert det.run(10.0, out) == 0
    lines = _lines(out)
    events = [ln for ln in lines if ln.startswith("EVENT ")]
    assert len(events) == 3 and "pid=4321 exe=cmd.exe cls=ConsoleWindowClass" in events[0]
    assert lines[-1].startswith("END ") and " events=3 " in lines[-1] + " "
    assert " errors=0" in lines[-1]


def test_a_raising_lookup_inside_the_callback_is_counted_and_written(tmp_path, monkeypatch):
    def _boom(_pid):
        raise ctypes.ArgumentError("lookup failed (injected)")

    _install(monkeypatch, on_peek=_fire, image=_boom)
    unraisable: list[object] = []
    monkeypatch.setattr(sys, "unraisablehook", unraisable.append)
    out = tmp_path / "cap.log"
    assert det.run(10.0, out) == 0
    lines = _lines(out)
    assert unraisable == [], "an exception escaped the ctypes callback and was swallowed"
    lost = [ln for ln in lines if ln.startswith("HOOK LOST") and "callback-error" in ln]
    # The first error is written as it happens; the END summary carries the total.
    assert len(lost) == 2, lines
    assert "type=ArgumentError" in lost[0]
    assert "errors=3" in lost[-1]
    assert "lookup failed" not in "\n".join(lines), "the message is not logged, only the type"
    assert " errors=3" in lines[-1] and lines[-1].startswith("END ")


def test_a_failing_event_write_is_counted_and_the_capture_continues(tmp_path, monkeypatch):
    real_write = det._Stream.write

    def _write(self, line):
        if line.startswith("EVENT "):
            raise OSError("disk full (injected)")
        real_write(self, line)

    monkeypatch.setattr(det._Stream, "write", _write)
    _install(monkeypatch, on_peek=_fire)
    unraisable: list[object] = []
    monkeypatch.setattr(sys, "unraisablehook", unraisable.append)
    out = tmp_path / "cap.log"
    assert det.run(10.0, out) == 0
    lines = _lines(out)
    assert unraisable == []
    assert any("callback-error" in ln and "type=OSError" in ln for ln in lines), lines
    assert lines[-1].startswith("END ") and " errors=3" in lines[-1]


def test_one_error_writes_no_duplicate_summary(tmp_path, monkeypatch):
    calls = {"n": 0}

    def _once(_pid):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("first lookup only")
        return "cmd.exe"

    _install(monkeypatch, on_peek=_fire, image=_once)
    out = tmp_path / "cap.log"
    assert det.run(10.0, out) == 0
    lines = _lines(out)
    assert sum("callback-error" in ln for ln in lines) == 1, lines
    assert " errors=1" in lines[-1]


# -- S144-T-1733: a cut last line never swallows the next START -------------------------------


def test_a_partial_last_line_does_not_glue_the_next_start(tmp_path, monkeypatch):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    # A previous capture (dated 2020 so it cannot collide with this run's real clock) killed
    # mid-way through an EVENT line.
    out.write_bytes(b"START ts=2020-01-01T10:00:00.000000Z seconds=90 pid=1 out=cap.log\n"
                    b"EVENT ts=2020-01-01T10:00:01.000000Z event=0x8002 hwnd=0x0000")
    assert det.run(0.0, out) == 0
    lines = _lines(out)
    assert lines[1] == "EVENT ts=2020-01-01T10:00:01.000000Z event=0x8002 hwnd=0x0000"
    assert lines[2].startswith("START ts=") and "out=cap.log" in lines[2]
    assert out.read_bytes().count(b"\r") == 0
    # The attributor takes the LAST START: it must be this run's, not the 2020 one.
    cap = attr.parse_capture(out.read_text(encoding="ascii"))
    assert cap.detector_start is not None and cap.detector_start.year != 2020


def test_a_complete_last_line_gets_no_blank_line(tmp_path, monkeypatch):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    out.write_bytes(b"END ts=2026-11-14T10:00:00.000000Z events=0 pumps=0\n")
    assert det.run(0.0, out) == 0
    raw = out.read_bytes()
    assert b"\n\n" not in raw
    assert raw.splitlines()[1].startswith(b"START ")


def test_an_empty_file_gets_no_leading_newline(tmp_path, monkeypatch):
    _install(monkeypatch)
    out = tmp_path / "cap.log"
    out.write_bytes(b"")
    assert det.run(0.0, out) == 0
    assert out.read_bytes().startswith(b"START ")
