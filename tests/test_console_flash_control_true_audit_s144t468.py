"""s144 true-audit cycle 468 - tools/console_flash_control.py says when the control proved nothing.

The positive control is the arm that tells a quiet machine from a blind detector. Every way it
could end without proving that, while reading as a completed control (S144-T-1735..1740):

* S144-T-1735: ``--settle nan`` / ``-1`` / ``inf`` ran every spawn and then died in
  ``time.sleep`` with a traceback (lost under pythonw), so the "detector still alive after the
  last spawn" window was never held. A non-finite or negative settle is now refused with rc 2
  before the log is opened or anything is spawned.
* S144-T-1736: a spawn that outlived ``proc.wait(timeout=30)`` raised ``TimeoutExpired`` out of
  ``run``: the child was never killed, the remaining arms never ran and ``CONTROL-END`` was never
  written. It is now killed and reaped (bounded), a ``CONTROL-TIMEOUT`` line names it, and the
  remaining arms still run.
* S144-T-1737: ``run`` returned 0 whatever happened, so a control with a skipped or timed-out
  arm (``spawned=0`` included) read as a good control to any caller. It now returns 1 unless
  every arm spawned and exited, and ``CONTROL-END`` carries the skipped / timeout counts.
* S144-T-1738: the log is an append stream; a run killed mid-line left a partial last line and
  the next run's ``CONTROL-START`` was glued onto it. A LF is now written first.
* S144-T-1739: a log path the OS refuses (a directory, a blocked parent) raised a traceback; it
  is now rc 2 with one stderr line, and nothing is spawned.
* S144-T-1740: where ``CREATE_NO_WINDOW`` is unavailable the "flagged" arm spawned UNFLAGGED and
  was logged ``flagged=1`` - a false proof-of-absence. It is now a ``CONTROL-SKIP`` instead.
"""
from __future__ import annotations

import io
import subprocess
import types
from pathlib import Path

import pytest

from tools import console_flash_attribute as attr
from tools import console_flash_control as ctl

_NO_WINDOW = 0x08000000


class _Proc:
    """A fake child: ``hang`` waits raise TimeoutExpired; kill makes the next wait return."""

    _next_pid = 5000

    def __init__(self, argv, hang_waits: int = 0, kill_raises: bool = False) -> None:
        _Proc._next_pid += 1
        self.pid = _Proc._next_pid
        self.argv = argv
        self.hang_waits = hang_waits
        self.kill_raises = kill_raises
        self.killed = 0
        self.waits: list[object] = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if self.hang_waits > 0:
            self.hang_waits -= 1
            raise subprocess.TimeoutExpired(self.argv, timeout)
        return 0

    def kill(self) -> None:
        self.killed += 1
        if self.kill_raises:
            raise OSError("gone")


class _Harness:
    """Replaces the module's ``subprocess`` and ``time`` names, never the real modules."""

    def __init__(self, monkeypatch, *, hang=None, fail=None, kill_raises=False,
                 no_window=_NO_WINDOW) -> None:
        self.calls: list[tuple[list[str], dict]] = []
        self.procs: list[_Proc] = []
        self.sleeps: list[float] = []
        hang = hang or {}
        fail = fail or {}

        def popen(argv, **kwargs):
            seq = len(self.calls) + 1
            self.calls.append((list(argv), dict(kwargs)))
            if seq in fail:
                raise fail[seq]
            proc = _Proc(argv, hang.get(seq, 0), kill_raises)
            self.procs.append(proc)
            return proc

        fake_sub = types.SimpleNamespace(
            Popen=popen, DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)
        monkeypatch.setattr(ctl, "subprocess", fake_sub)
        monkeypatch.setattr(ctl, "time", types.SimpleNamespace(sleep=self.sleeps.append))
        monkeypatch.setattr(ctl, "_NO_WINDOW", no_window)


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("ascii").split("\n")


def _only(path: Path, prefix: str) -> str:
    """The one line of `path` starting with `prefix` (asserts there is exactly one)."""
    found = [ln for ln in _lines(path) if ln.startswith(prefix)]
    assert len(found) == 1, found
    return found[0]


# --- characterization: what the control did before the audit, still pinned ---------------------

def test_three_arms_in_order_with_the_flag_only_on_the_last(tmp_path, monkeypatch):
    h = _Harness(monkeypatch)
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=35.0) == 0
    assert [c[0] for c in h.calls] == [
        ["cmd.exe", "/c", "exit"], ["git.exe", "--version"], ["cmd.exe", "/c", "exit"]]
    assert "creationflags" not in h.calls[0][1]
    assert "creationflags" not in h.calls[1][1]
    assert h.calls[2][1]["creationflags"] == _NO_WINDOW
    for _argv, kwargs in h.calls:
        assert kwargs["stdout"] is subprocess.DEVNULL and kwargs["stderr"] is subprocess.DEVNULL
    # each arm waited with the 30 s bound; the settle is the last sleep
    assert [p.waits for p in h.procs] == [[30], [30], [30]]
    assert h.sleeps[-1] == 35.0


def test_log_shape_is_basenames_and_parses_as_three_controls(tmp_path, monkeypatch):
    _Harness(monkeypatch)
    out = tmp_path / "ctl.log"
    ctl.run(out, settle=0.0)
    raw = out.read_bytes()
    assert b"\r" not in raw and raw.endswith(b"\n")
    text = raw.decode("ascii")
    assert str(tmp_path) not in text
    assert text.startswith("CONTROL-START ts=") and f" out={out.name}\n" in text
    assert "CONTROL-END ts=" in text and " spawned=3 " in text
    cap = attr.parse_capture(text)
    assert [(c.seq, c.flagged, c.name) for c in cap.controls] == [
        (1, False, "cmd.exe"), (2, False, "git.exe"), (3, True, "cmd.exe")]


def test_main_off_windows_is_rc2(monkeypatch, tmp_path):
    _Harness(monkeypatch)
    monkeypatch.setattr(ctl.sys, "platform", "linux")
    monkeypatch.setattr(ctl.sys, "stderr", io.StringIO())
    assert ctl.main(["--out", str(tmp_path / "x.log")]) == 2
    assert not (tmp_path / "x.log").exists()


# --- S144-T-1735: settle validation -------------------------------------------------------------

@pytest.mark.parametrize("settle", [float("nan"), -1.0, float("inf"), float("-inf"), True, "5"])
def test_invalid_settle_is_rc2_and_writes_and_spawns_nothing(tmp_path, monkeypatch, settle):
    h = _Harness(monkeypatch)
    err = io.StringIO()
    monkeypatch.setattr(ctl.sys, "stderr", err)
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=settle) == 2
    assert not out.exists()
    assert h.calls == [] and h.sleeps == []
    assert "settle" in err.getvalue()


def test_main_refuses_a_nan_settle(tmp_path, monkeypatch):
    h = _Harness(monkeypatch)
    monkeypatch.setattr(ctl.sys, "platform", "win32")
    monkeypatch.setattr(ctl.sys, "stderr", io.StringIO())
    assert ctl.main(["--out", str(tmp_path / "x.log"), "--settle", "nan"]) == 2
    assert h.calls == [] and not (tmp_path / "x.log").exists()


def test_zero_settle_is_allowed(tmp_path, monkeypatch):
    h = _Harness(monkeypatch)
    assert ctl.run(tmp_path / "ctl.log", settle=0) == 0
    assert h.sleeps[-1] == 0


def test_invalid_settle_under_pythonw_has_no_stderr_and_still_returns(tmp_path, monkeypatch):
    _Harness(monkeypatch)
    monkeypatch.setattr(ctl.sys, "stderr", None)
    assert ctl.run(tmp_path / "ctl.log", settle=float("nan")) == 2


# --- S144-T-1736: a hung spawn ------------------------------------------------------------------

def test_a_hung_spawn_is_killed_named_and_the_other_arms_still_run(tmp_path, monkeypatch):
    h = _Harness(monkeypatch, hang={1: 1})
    out = tmp_path / "ctl.log"
    rc = ctl.run(out, settle=0.0)
    assert len(h.calls) == 3, "the arms after a hung spawn must still run"
    first = h.procs[0]
    assert first.killed == 1
    assert len(first.waits) == 2 and first.waits[1] is not None, "the reap must be bounded"
    lines = _lines(out)
    timeouts = [ln for ln in lines if ln.startswith("CONTROL-TIMEOUT ")]
    assert len(timeouts) == 1
    assert " seq=1 " in timeouts[0] and f" pid={first.pid}" in timeouts[0]
    assert " name=cmd.exe" in timeouts[0] and " reaped=1" in timeouts[0]
    end = [ln for ln in lines if ln.startswith("CONTROL-END ")]
    assert len(end) == 1 and " timeouts=1" in end[0]
    assert rc == 1


def test_a_child_that_survives_kill_is_reported_unreaped(tmp_path, monkeypatch):
    h = _Harness(monkeypatch, hang={2: 2}, kill_raises=True)
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=0.0) == 1
    assert len(h.calls) == 3
    timeouts = [ln for ln in _lines(out) if ln.startswith("CONTROL-TIMEOUT ")]
    assert len(timeouts) == 1 and " seq=2 " in timeouts[0] and " reaped=0" in timeouts[0]


# --- S144-T-1737: an incomplete control is not rc 0 ---------------------------------------------

def test_a_skipped_arm_makes_the_control_rc1(tmp_path, monkeypatch):
    h = _Harness(monkeypatch, fail={2: FileNotFoundError("no git")})
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=0.0) == 1
    assert len(h.calls) == 3
    text = out.read_text(encoding="ascii")
    assert "CONTROL-SKIP " in text and " seq=2 " in text and "reason=FileNotFoundError" in text
    end = _only(out, "CONTROL-END ")
    assert " spawned=2 " in end and " skipped=1 " in end


def test_nothing_spawned_is_rc1(tmp_path, monkeypatch):
    _Harness(monkeypatch, fail={1: OSError("x"), 2: OSError("x"), 3: OSError("x")})
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=0.0) == 1
    end = _only(out, "CONTROL-END ")
    assert " spawned=0 " in end and " skipped=3 " in end


# --- S144-T-1738: append after a cut line -------------------------------------------------------

def test_a_cut_last_line_never_swallows_the_next_control_start(tmp_path, monkeypatch):
    _Harness(monkeypatch)
    out = tmp_path / "ctl.log"
    out.write_bytes(b"CONTROL ts=2026-09-15T22:29:10.000000Z seq=1 flagged=0 na")
    assert ctl.run(out, settle=0.0) == 0
    lines = _lines(out)
    assert lines[0].endswith(" na")
    assert lines[1].startswith("CONTROL-START ts=")
    cap = attr.parse_capture(out.read_text(encoding="ascii"))
    assert [c.seq for c in cap.controls] == [1, 2, 3]


def test_an_lf_terminated_log_gets_no_blank_line(tmp_path, monkeypatch):
    _Harness(monkeypatch)
    out = tmp_path / "ctl.log"
    out.write_bytes(b"CONTROL-END ts=x spawned=3\n")
    ctl.run(out, settle=0.0)
    assert _lines(out)[1].startswith("CONTROL-START ")


# --- S144-T-1739: an unopenable log -------------------------------------------------------------

def test_a_directory_at_the_log_path_is_rc2_and_spawns_nothing(tmp_path, monkeypatch):
    h = _Harness(monkeypatch)
    err = io.StringIO()
    monkeypatch.setattr(ctl.sys, "stderr", err)
    out = tmp_path / "ctl.log"
    out.mkdir()
    assert ctl.run(out, settle=0.0) == 2
    assert h.calls == [] and h.sleeps == []
    msg = err.getvalue()
    assert "ctl.log" in msg and str(tmp_path) not in msg


def test_a_file_where_the_parent_dir_should_be_is_rc2(tmp_path, monkeypatch):
    h = _Harness(monkeypatch)
    monkeypatch.setattr(ctl.sys, "stderr", None)
    (tmp_path / "blocker").write_text("x", encoding="ascii")
    assert ctl.run(tmp_path / "blocker" / "ctl.log", settle=0.0) == 2
    assert h.calls == []


# --- S144-T-1740: no CREATE_NO_WINDOW, no "flagged" claim ---------------------------------------

def test_flagged_arm_without_create_no_window_is_a_skip_not_a_false_flagged_line(
        tmp_path, monkeypatch):
    h = _Harness(monkeypatch, no_window=0)
    out = tmp_path / "ctl.log"
    assert ctl.run(out, settle=0.0) == 1
    assert len(h.calls) == 2, "the flagged arm must not spawn unflagged"
    text = out.read_text(encoding="ascii")
    assert "flagged=1" not in text
    skip = [ln for ln in _lines(out) if ln.startswith("CONTROL-SKIP ")]
    assert len(skip) == 1 and " seq=3 " in skip[0] and "reason=no-CREATE_NO_WINDOW" in skip[0]
