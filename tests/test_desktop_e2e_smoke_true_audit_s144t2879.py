"""First true-audit pass of tools/desktop_e2e/smoke.py (s144 cycle 715).

The smoke is the ADR-019 desktop walk's one scenario: launch Notepad, type a
line, read it back through UIA, close without saving. Its contract (module
docstring): exit 0 = every step passed, 2 = a rail refused, 1 = any other
failure; report.json is always written under the run dir. Each test below pins
one weakness found by the audit (S144-T-2879..2883), driven through a FAKE
backend so the normal suite never imports pywinauto or mss:

- 2879: main() caught only (OSError, RuntimeError, TimeoutError,
  AssertionError). A ValueError from the harness, an AttributeError, a
  pywinauto ElementNotFoundError or a pywintypes.error (neither is an OSError)
  or a Ctrl-C escaped before `finish()`: the Notepad the run started stayed
  open on the operator's desktop and no report.json was written.
- 2880: `finish()` itself raising (a report write, a backend probe) ended the
  run in a traceback, and so did the owned-left probe after it.
- 2881: a game running at preflight was recorded and then exited 1, though a
  live game is rail a/b and the contract says a rail refusal is exit 2.
- 2882: a read-back of None (the harness tolerates it) raised AttributeError on
  `.strip()` instead of failing the uia_readback step.
- 2883: smoke.py imported the GUI backend (pywinauto, mss) at module top, so it
  could not be imported or tested outside the tools venv, and a run under the
  plain interpreter, or an evidence root that could not be created, ended in a
  traceback instead of one stderr line and exit 1.
"""
from __future__ import annotations

import importlib
import json
import sys
import time
from pathlib import Path

import pytest

from tools.desktop_e2e import harness as hz
from tools.desktop_e2e import smoke


class ElementNotFound(Exception):  # noqa: N818 - mirrors pywinauto's name
    """Stands in for pywinauto's ElementNotFoundError (an Exception, not OSError)."""


class Fake:
    """A scripted backend: Notepad-like, closes on "Don't Save"."""

    def __init__(self, *, running=("explorer.exe",), text_override=...,
                 raise_at=None, exc=None):
        self.calls: list[tuple] = []
        self.running = list(running)
        self.alive: set[int] = set()
        self.names: dict[int, str] = {}
        self.foreground = 0
        self.next_pid = 4000
        self.text = ""
        self.text_override = text_override
        self.raise_at = raise_at
        self.exc = exc

    def _maybe_raise(self, where):
        if self.raise_at == where:
            raise self.exc

    def launch(self, argv):
        self._maybe_raise("launch")
        self.next_pid += 1
        pid = self.next_pid
        self.names[pid] = Path(argv[0]).name
        self.alive.add(pid)
        self.foreground = pid
        self.calls.append(("launch", tuple(argv)))
        return pid

    def find_window(self, pid, timeout):
        self._maybe_raise("find_window")
        self.calls.append(("find_window", pid))
        return {"pid": pid}

    def window_pid(self, win):
        return win["pid"]

    def process_name(self, pid):
        return self.names.get(pid, "unknown.exe")

    def running_process_names(self):
        return list(self.running)

    def foreground_pid(self):
        return self.foreground

    def focus(self, win):
        self.calls.append(("focus", win["pid"]))

    def click(self, win, spec):
        self.calls.append(("click", win["pid"]))

    def type_keys(self, win, keys):
        self._maybe_raise("type_keys")
        self.text += keys
        self.calls.append(("type_keys", win["pid"]))

    def read_text(self, win, spec):
        self.calls.append(("read_text", win["pid"]))
        return self.text if self.text_override is ... else self.text_override

    def screenshot_desktop(self, path):
        Path(path).write_bytes(b"\x89PNG fake desktop")
        return (1920, 1080)

    def virtual_screen_size(self):
        return (1920, 1080)

    def screenshot_window(self, win, path):
        Path(path).write_bytes(b"\x89PNG fake window")

    def close_window(self, win):
        self.calls.append(("close_window", win["pid"]))

    def press_button(self, win, title):
        self._maybe_raise("press_button")
        self.calls.append(("press_button", win["pid"], title))
        if title == "Don't Save":
            self.alive.discard(win["pid"])

    def pid_alive(self, pid):
        return pid in self.alive

    def kill(self, pid):
        self.calls.append(("kill", pid))
        self.alive.discard(pid)


def _win_text(win):
    return "Untitled - Notepad"


class _FastClock:
    """The harness's `time`, with a clock that jumps a second per read."""

    def __init__(self):
        self.now = 0.0
        self.strftime = time.strftime
        self.localtime = time.localtime

    def monotonic(self):
        self.now += 1.0
        return self.now

    def sleep(self, _seconds):
        return None


@pytest.fixture(autouse=True)
def _window_text(monkeypatch):
    # The real backend's handle is a pywinauto spec with window_text(); the
    # fake's is a dict, so smoke reads the title through this seam.
    monkeypatch.setattr(smoke, "_window_title", _win_text)
    # finish()'s 10 s polite-close wait, without the 10 s.
    monkeypatch.setattr(hz, "time", _FastClock())


def _run(tmp_path, be, capsys):
    root = tmp_path / "walk"
    code = smoke.main(backend=be, evidence_root=root,
                      stop_paths=[tmp_path / "ctl" / "desktop_e2e.STOP"])
    out = capsys.readouterr()
    runs = [p for p in root.iterdir() if p.is_dir()] if root.is_dir() else []
    report = None
    if len(runs) == 1 and (runs[0] / "report.json").is_file():
        report = json.loads((runs[0] / "report.json").read_text(encoding="ascii"))
    return code, out, report


def _steps(report):
    return {s["step"]: s for s in report["steps"]}


def test_happy_path_exits_zero_with_a_signed_report(tmp_path, capsys):
    be = Fake()
    code, out, report = _run(tmp_path, be, capsys)
    assert code == 0, out
    assert report["ok"] is True
    names = [s["step"] for s in report["steps"]]
    assert names == ["preflight_no_game", "preflight_stop_absent",
                     "desktop_screenshot", "notepad_window", "uia_readback",
                     "notepad_closed_without_save"]
    assert "owned_left=[]" in out.out
    assert not [c for c in be.calls if c[0] == "kill"]


@pytest.mark.parametrize(("where", "exc"), [
    ("press_button", ElementNotFound("no Don't Save button")),
    ("find_window", ValueError("bad timeout")),
    ("type_keys", AttributeError("'NoneType' object has no attribute 'x'")),
])
def test_2879_any_failure_still_tears_down_and_reports(tmp_path, capsys, where, exc):
    be = Fake(raise_at=where, exc=exc)
    code, out, report = _run(tmp_path, be, capsys)
    assert code == 1
    assert report is not None, "finish() never ran - no report.json"
    pid = be.next_pid
    assert ("kill", pid) in be.calls, be.calls  # the run's Notepad is not left open
    assert pid not in be.alive
    err = _steps(report)["error"]
    assert err["ok"] is False
    assert err["error"].startswith(type(exc).__name__)
    assert "Traceback" not in out.err


def test_2879_a_failing_error_step_log_still_reaches_teardown(tmp_path, capsys,
                                                             monkeypatch):
    # The failure step's own log write failing (a full disk) must not skip
    # finish(): the launched Notepad is still killed.
    real_step = hz.Harness.step

    def step(self, name, *, ok, **detail):
        if name == "error":
            raise OSError("log write failed")
        return real_step(self, name, ok=ok, **detail)

    monkeypatch.setattr(hz.Harness, "step", step)
    be = Fake(raise_at="press_button", exc=ElementNotFound("no button"))
    code, _, report = _run(tmp_path, be, capsys)
    assert code == 1
    assert ("kill", be.next_pid) in be.calls
    assert report is not None and report["ok"] is False


def test_2879_ctrl_c_tears_down_then_propagates(tmp_path, capsys):
    be = Fake(raise_at="type_keys", exc=KeyboardInterrupt())
    root = tmp_path / "walk"
    with pytest.raises(KeyboardInterrupt):
        smoke.main(backend=be, evidence_root=root,
                   stop_paths=[tmp_path / "ctl" / "desktop_e2e.STOP"])
    pid = be.next_pid
    assert ("kill", pid) in be.calls
    (run_dir,) = [p for p in root.iterdir() if p.is_dir()]
    report = json.loads((run_dir / "report.json").read_text(encoding="ascii"))
    assert report["ok"] is False
    assert _steps(report)["interrupted"]["ok"] is False


def test_2880_a_failing_teardown_is_one_stderr_line_and_exit_1(tmp_path, capsys,
                                                                 monkeypatch):
    def boom(self, *, ok, close_timeout=10.0):
        raise OSError("disk full")
    monkeypatch.setattr(hz.Harness, "finish", boom)
    be = Fake()
    code, out, _ = _run(tmp_path, be, capsys)
    assert code == 1
    lines = [ln for ln in out.err.splitlines() if ln.strip()]
    assert len(lines) == 1, out.err
    assert "OSError" in lines[0] and str(be.next_pid) in lines[0]
    assert "Traceback" not in out.err


def test_2880_a_raising_owned_left_probe_is_exit_1(tmp_path, capsys):
    class Flaky(Fake):
        finished = False

        def pid_alive(self, pid):
            if self.finished:
                raise RuntimeError("probe failed")
            return super().pid_alive(pid)

    be = Flaky()
    real_finish = hz.Harness.finish

    def finish_then_flip(self, **kw):
        rep = real_finish(self, **kw)
        be.finished = True
        return rep

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hz.Harness, "finish", finish_then_flip)
        code, out, _ = _run(tmp_path, be, capsys)
    assert code == 1
    assert "Traceback" not in out.err
    assert "RuntimeError" in out.err


def test_2881_a_live_game_at_preflight_is_a_rail_refusal_exit_2(tmp_path, capsys):
    be = Fake(running=("explorer.exe", "League of Legends.exe"))
    code, _, report = _run(tmp_path, be, capsys)
    assert code == 2
    st = _steps(report)
    assert st["preflight_no_game"]["ok"] is False
    assert st["rail_refused"]["rail"] == "GameRunning"
    assert not [c for c in be.calls if c[0] == "launch"]  # nothing was started


def test_a_stop_file_at_preflight_is_exit_2(tmp_path, capsys):
    stop = tmp_path / "ctl" / "desktop_e2e.STOP"
    stop.parent.mkdir(parents=True)
    stop.write_text("stop\n", encoding="ascii")
    be = Fake()
    code, _, report = _run(tmp_path, be, capsys)
    assert code == 2
    assert _steps(report)["rail_refused"]["rail"] == "KillSwitchEngaged"
    assert not [c for c in be.calls if c[0] == "launch"]


def test_2882_a_none_readback_fails_the_step_not_the_run(tmp_path, capsys):
    be = Fake(text_override=None)
    code, _, report = _run(tmp_path, be, capsys)
    assert code == 1
    st = _steps(report)
    assert st["uia_readback"]["ok"] is False
    assert st["uia_readback"]["got"] == ""
    assert "error" not in st  # no AttributeError swallowed as a generic error
    assert st["notepad_closed_without_save"]["ok"] is True


def test_2883_importing_smoke_pulls_in_no_gui_module():
    before = {m for m in ("pywinauto", "mss", "win32gui") if m in sys.modules}
    importlib.reload(smoke)
    after = {m for m in ("pywinauto", "mss", "win32gui") if m in sys.modules}
    assert after <= before, sorted(after - before)


def test_2883_no_tools_venv_is_one_stderr_line_and_exit_1(tmp_path, capsys,
                                                         monkeypatch):
    # A None entry in sys.modules makes `import` raise ImportError, which is
    # what the plain interpreter (no pywinauto / mss) gives the real backend.
    monkeypatch.setitem(sys.modules, "tools.desktop_e2e.backend", None)
    code = smoke.main(evidence_root=tmp_path / "walk",
                      stop_paths=[tmp_path / "STOP"])
    err = capsys.readouterr().err
    assert code == 1
    lines = [ln for ln in err.splitlines() if ln.strip()]
    assert len(lines) == 1 and "tools venv" in lines[0], err
    assert not (tmp_path / "walk").exists()


def test_2883_an_uncreatable_evidence_root_is_exit_1_before_any_launch(tmp_path,
                                                                       capsys):
    blocker = tmp_path / "walk"
    blocker.write_text("a file, not a dir\n", encoding="ascii")
    be = Fake()
    code = smoke.main(backend=be, evidence_root=blocker,
                      stop_paths=[tmp_path / "STOP"])
    err = capsys.readouterr().err
    assert code == 1
    assert len([ln for ln in err.splitlines() if ln.strip()]) == 1, err
    assert "Traceback" not in err
    assert be.calls == []
