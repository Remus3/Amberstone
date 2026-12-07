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
Exit 0 = every step passed; 2 = a rail refused; 1 = any other failure.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent.parent
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from tools.desktop_e2e import harness as hz  # noqa: E402
from tools.desktop_e2e import rails  # noqa: E402
from tools.desktop_e2e.backend import RealBackend  # noqa: E402

EDIT = {"class_name": "Edit"}


def run(h: hz.Harness, be: RealBackend) -> None:
    """Drive the smoke scenario, recording each step on the harness."""
    game = rails.game_running(be.running_process_names())
    if not h.step("preflight_no_game", ok=game is None, game=game or ""):
        return
    rails.check_stop(h.stop_paths)
    h.step("preflight_stop_absent", ok=True)

    w, hgt = h.screenshot_desktop("desktop.png")
    vw, vh = be.virtual_screen_size()
    size = (h.run_dir / "desktop.png").stat().st_size
    h.step("desktop_screenshot", ok=size > 0 and (w, hgt) == (vw, vh),
           width=w, height=hgt, virtual=[vw, vh], bytes=size)

    pid = h.launch(["notepad.exe"])
    win = h.find_window(pid, timeout=15)
    h.step("notepad_window", ok=True, pid=pid, title=win.window_text())

    h.click(win, EDIT)
    line = f"RC smoke {h.run_id}"
    h.type_text(win, line)
    got = h.read_text(win, EDIT)
    h.step("uia_readback", ok=got.strip() == line, expected=line, got=got.strip())

    h.screenshot_window(win, "notepad.png")
    h.close(win)
    h.press_button(win, "Don't Save")
    gone = h.wait_gone(pid, 10)
    h.step("notepad_closed_without_save", ok=gone, pid=pid)


def main() -> int:
    """Run the smoke through a RealBackend and return the process exit code."""
    be = RealBackend()
    h = hz.Harness(be, echo=True)
    code = 0
    try:
        run(h, be)
    except rails.RailViolation as exc:
        h.step("rail_refused", ok=False, rail=type(exc).__name__, reason=str(exc))
        code = 2
    except (OSError, RuntimeError, TimeoutError, AssertionError) as exc:
        h.step("error", ok=False, error=f"{type(exc).__name__}: {exc}")
        code = 1
    report = h.finish(ok=(code == 0))
    left = [p for p in report["owned_pids"] if be.pid_alive(p)]
    sha = (h.run_dir / "report.json.sha256").read_text(encoding="ascii").split()[0]
    sys.stdout.write(f"run_dir={h.run_dir}\n")
    sys.stdout.write(f"report_sha256={sha} ok={report['ok']} owned_left={left}\n")
    if code == 0 and (not report["ok"] or left):
        code = 1
    return code


if __name__ == "__main__":
    sys.exit(main())
