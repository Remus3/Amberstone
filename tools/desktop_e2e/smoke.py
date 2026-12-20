# arch: tool - desktop E2E smoke (Notepad UIA) | section=tools | frozen=no
"""Desktop E2E smoke test, run only with the tools venv (ADR-019).

Command (one line):
    python ops/fleet_kit/fleet_suite_gate.py run --exclusive --owner <id> --
    <venv>/Scripts/python.exe tools/desktop_e2e/smoke.py

Steps: preflight (no game running, STOP absent), whole-desktop screenshot
(dims == virtual screen), launch Notepad, click its edit area, type one ASCII
line, read it back through UIA, window screenshot, WM_CLOSE, answer the save
prompt with Don't Save, assert the run's Notepad pid is gone. Evidence and
report.json (sha256 of every file) under `<sidecar>/RC/Walk/<run id>/`.
Exit 0 = every step passed; 2 = a rail refused (a STOP file, or a game running
at preflight or later); 1 = any other failure. Whatever fails, the run's own
processes are torn down and report.json is written before the exit; a Ctrl-C
is torn down the same way and then re-raised. A failure that leaves no run to
tear down (no tools venv, an evidence root that cannot be made) or a teardown
that itself fails is one stderr line and exit 1, never a traceback.

The GUI backend (pywinauto, mss, pywin32) is imported inside `main()` only, so
this module imports under the plain interpreter and the normal suite tests it
with a fake backend.
"""
from __future__ import annotations

import contextlib
import sys
from pathlib import Path
from typing import TYPE_CHECKING

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.desktop_e2e import harness as hz  # noqa: E402
from tools.desktop_e2e import rails  # noqa: E402

if TYPE_CHECKING:
    from collections.abc import Sequence

EDIT = {"class_name": "Edit"}


def _window_title(win: object) -> str:
    """Return the title of a real-backend window (a pywinauto spec)."""
    return str(win.window_text())


def run(h: hz.Harness, be: object) -> None:
    """Drive the smoke scenario, recording each step on the harness."""
    names = be.running_process_names()
    game = rails.game_running(names)
    h.step("preflight_no_game", ok=game is None, game=game or "")
    # Rail a/b: a live game is a refusal (GameRunning, exit 2), not a smoke
    # failure, and nothing is started.
    rails.assert_no_game(names)
    rails.check_stop(h.stop_paths)
    h.step("preflight_stop_absent", ok=True)

    w, hgt = h.screenshot_desktop("desktop.png")
    vw, vh = be.virtual_screen_size()
    size = (h.run_dir / "desktop.png").stat().st_size
    h.step("desktop_screenshot", ok=size > 0 and (w, hgt) == (vw, vh),
           width=w, height=hgt, virtual=[vw, vh], bytes=size)

    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid, timeout=15)
    h.step("notepad_window", ok=True, pid=pid, title=_window_title(win))

    h.click(win, EDIT)
    line = f"RC smoke {h.run_id}"
    h.type_text(win, line)
    # The harness passes a None read-back through; it is a failed step.
    got = str(h.read_text(win, EDIT) or "").strip()
    h.step("uia_readback", ok=got == line, expected=line, got=got)

    h.screenshot_window(win, "notepad.png")
    h.close(win)
    h.press_button(win, "Don't Save")
    gone = h.wait_gone(pid, 10)
    h.step("notepad_closed_without_save", ok=gone, pid=pid)


def _note(h: hz.Harness, name: str, **detail: object) -> None:
    """Record a failure step; a log write that fails must not skip teardown."""
    with contextlib.suppress(Exception):
        h.step(name, ok=False, **detail)


def _fail(text: str) -> int:
    sys.stderr.write(f"desktop smoke: {text}\n")
    sys.stderr.flush()
    return 1


def _real_backend() -> object | None:
    """Return a RealBackend, or None (after one stderr line) without the venv."""
    try:
        from tools.desktop_e2e.backend import RealBackend  # noqa: PLC0415
    except ImportError as exc:
        _fail(f"the GUI backend did not import ({type(exc).__name__}: {exc}); "
              "run this with the tools venv's python (ADR-019)")
        return None
    return RealBackend()


def _drive(h: hz.Harness, be: object) -> tuple[int, KeyboardInterrupt | None]:
    """Run the scenario; return (exit code, a Ctrl-C to re-raise or None)."""
    try:
        run(h, be)
    except rails.RailViolation as exc:
        _note(h, "rail_refused", rail=type(exc).__name__, reason=str(exc))
        return 2, None
    except Exception as exc:  # noqa: BLE001 - every failure must reach the teardown
        # pywinauto's ElementNotFoundError and pywintypes.error are not
        # OSErrors, and a harness ValueError is not either: a narrow tuple let
        # them skip finish(), leaving the run's Notepad open and no report.
        _note(h, "error", error=f"{type(exc).__name__}: {exc}")
        return 1, None
    except KeyboardInterrupt as exc:
        _note(h, "interrupted", error="KeyboardInterrupt")
        return 1, exc
    return 0, None


def main(*, backend: object | None = None, evidence_root: Path | None = None,
         stop_paths: Sequence[Path] | None = None) -> int:
    """Run the smoke (RealBackend unless one is given); return the exit code."""
    be = backend if backend is not None else _real_backend()
    if be is None:
        return 1
    try:
        h = hz.Harness(be, echo=True, evidence_root=evidence_root,
                       stop_paths=stop_paths)
    except (OSError, ValueError) as exc:
        return _fail(f"could not open the run folder ({type(exc).__name__}: "
                     f"{exc}); nothing was started")
    code, interrupted = _drive(h, be)
    try:
        report = h.finish(ok=(code == 0))
        left = [p for p in report["owned_pids"] if be.pid_alive(p)]
        sha = (h.run_dir / "report.json.sha256").read_text(
            encoding="ascii").split()[0]
    except Exception as exc:  # noqa: BLE001 - one line, never a traceback
        code = _fail(f"teardown or report failed ({type(exc).__name__}: {exc}); "
                     f"owned pids {list(h.owned)} may still be running; "
                     f"run dir {h.run_dir}")
        report, left = None, []
    if interrupted is not None:
        raise interrupted
    if report is None:
        return code
    sys.stdout.write(f"run_dir={h.run_dir}\n")
    sys.stdout.write(f"report_sha256={sha} ok={report['ok']} owned_left={left}\n")
    if code == 0 and (not report["ok"] or left):
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
