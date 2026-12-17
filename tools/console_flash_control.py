"""The positive control for the console-flash capture. SPAWNS UNFLAGGED ON PURPOSE.

READ THIS BEFORE "FIXING" THE MISSING creationflags BELOW. Spawns 1 and 2 omit
CREATE_NO_WINDOW deliberately. This module is the only place in the tree that
does, and it is therefore deliberately absent from both SCHEDULED_SPAWNERS and
HOOK_SPAWNERS in tests/test_no_console_flash_scheduled_tools.py - adding it
there would make the guard red on a file whose whole job is to produce the
symptom the guard exists to prevent.

WHY A CONTROL IS NEEDED AT ALL. A capture that sees no console window has two
readings that look identical in the log: the machine was quiet, or the detector
could not see what was there. Only a spawn KNOWN to allocate a console
discriminates between them. So this runs, under pythonw (a parent with no
console of its own):

  1. cmd.exe /c exit      unflagged  -> must produce a console EVENT
  2. git.exe --version    unflagged  -> must produce a console EVENT
                                        (git.exe is PE subsystem 3, CONSOLE -
                                        measured on all three copies)
  3. cmd.exe /c exit      FLAGGED    -> must produce a START line and NO EVENT

then sleeps past one heartbeat so the attributor can prove the detector was
still alive after the last spawn. Step 3 is the half that makes absence
provable: a START with no EVENT says "spawned and did not show a window", which
a missing line alone never says.

IF 1 OR 2 PRODUCES NO EVENT the detector, not the machine, is the thing that
failed, and the console-flash attribution that rests on it is withdrawn.

A CONTROL THAT PROVED NOTHING SAYS SO (s144 true-audit, S144-T-1735..1740).
Exit codes: 0 = every arm spawned and exited inside its bound; 1 = the log was
written but at least one arm was skipped (CONTROL-SKIP) or outlived its bound
(CONTROL-TIMEOUT, the child killed and reaped with a bound), so the control is
incomplete; 2 = nothing was spawned (not Windows, a settle that is not a finite
number >= 0, or a log path the OS refuses). Where CREATE_NO_WINDOW is absent
the flagged arm is a CONTROL-SKIP, never an unflagged spawn logged flagged=1.
The log is an append stream: a run killed mid-line is closed with a LF before
the next CONTROL-START, so the attributor never loses that line.

Output is basenames and ids only, under the gitignored ops/runtime/console_flash/
(the ops/runtime/ rule in .gitignore). No command line is ever written - a command line names the
account home directory and neighbouring project directories on this box.

Usage:
  pythonw.exe tools/console_flash_control.py
"""
from __future__ import annotations

import argparse
import math
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DIR = ROOT / "ops" / "runtime" / "console_flash"

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

#: Long enough that a 30 s heartbeat lands after the last spawn.
SETTLE_SECONDS = 35.0

#: Each arm's child must exit inside this; past it the child is killed.
SPAWN_WAIT_SECONDS = 30
#: Bound on the reap after a kill, so a child that ignores it cannot hang the run.
REAP_WAIT_SECONDS = 5
#: Gap between arms, so each console event lands in its own window of the log.
GAP_SECONDS = 1.0

#: (sequence, flagged, argv). Order matters: unflagged first, so a capture that
#: dies early still carries the arm that proves the detector works.
CONTROL_SPAWNS = (
    (1, False, ["cmd.exe", "/c", "exit"]),
    (2, False, ["git.exe", "--version"]),
    (3, True, ["cmd.exe", "/c", "exit"]),
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _say(message: str) -> None:
    """One stderr line; under pythonw sys.stderr is None and the line is dropped."""
    stream = sys.stderr
    if stream is not None:
        stream.write(message + "\n")


def _valid_settle(settle: object) -> bool:
    """A settle is a finite real number >= 0 (bool is not a number here)."""
    if isinstance(settle, bool) or not isinstance(settle, (int, float)):
        return False
    return math.isfinite(settle) and settle >= 0


def _ends_mid_line(path: Path) -> bool:
    """True when `path` is non-empty and its last byte is not LF.

    An unreadable tail reads False: the run still writes its lines, and only
    the cut-line repair is lost."""
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                return False
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b"\n"
    except OSError:
        return False


def _reap(proc) -> bool:
    """Kill a child that outlived its bound; True when it was reaped in time."""
    try:
        proc.kill()
    except OSError:
        pass  # already gone; the bounded wait below says whether it was reaped
    try:
        proc.wait(timeout=REAP_WAIT_SECONDS)
    except subprocess.TimeoutExpired:
        return False
    return True


def run(out_path: Path, settle: float = SETTLE_SECONDS) -> int:
    """Run the three arms, append their lines to `out_path`, then hold for `settle`.

    Returns 0 for a complete control, 1 for an incomplete one and 2, having
    spawned nothing, for an invalid settle or a log the OS refuses."""
    if not _valid_settle(settle):
        _say(f"console_flash_control: --settle must be a finite number >= 0, got {settle!r}")
        return 2
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fh = out_path.open("a", encoding="ascii", errors="replace", newline="\n")
    except OSError as exc:
        _say(f"console_flash_control: cannot open {out_path.name}: {type(exc).__name__}")
        return 2
    lines: List[str] = []
    skipped = 0
    timeouts = 0
    with fh:
        if _ends_mid_line(out_path):
            # A previous run was killed mid-line; close that line so this run's
            # CONTROL-START starts a line of its own.
            fh.write("\n")
        fh.write(f"CONTROL-START ts={_now()} pid={os.getpid()} out={out_path.name}\n")
        fh.flush()
        for seq, flagged, argv in CONTROL_SPAWNS:
            name = Path(argv[0]).name
            kwargs = {}
            if flagged:
                if not _NO_WINDOW:
                    # Spawning it anyway would be an unflagged spawn logged
                    # flagged=1 - a false proof of absence.
                    fh.write(f"CONTROL-SKIP ts={_now()} seq={seq} name={name} reason=no-CREATE_NO_WINDOW\n")
                    fh.flush()
                    skipped += 1
                    continue
                kwargs["creationflags"] = _NO_WINDOW
            try:
                proc = subprocess.Popen(  # noqa: S603 - fixed argv, control arm
                    argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    **kwargs)
            except OSError as exc:
                fh.write(f"CONTROL-SKIP ts={_now()} seq={seq} name={name} reason={type(exc).__name__}\n")
                fh.flush()
                skipped += 1
                continue
            line = f"CONTROL ts={_now()} seq={seq} flagged={int(flagged)} name={name} pid={proc.pid}"
            fh.write(line + "\n")
            fh.flush()
            lines.append(line)
            try:
                proc.wait(timeout=SPAWN_WAIT_SECONDS)
            except subprocess.TimeoutExpired:
                reaped = _reap(proc)
                fh.write(f"CONTROL-TIMEOUT ts={_now()} seq={seq} name={name} pid={proc.pid} reaped={int(reaped)}\n")
                fh.flush()
                timeouts += 1
            time.sleep(GAP_SECONDS)
        fh.write(f"CONTROL-END ts={_now()} spawned={len(lines)} skipped={skipped} timeouts={timeouts}\n")
        fh.flush()
    # Outlive the next detector heartbeat so "still alive afterwards" is in the
    # log rather than in someone's memory of having watched.
    time.sleep(settle)
    return 1 if (skipped or timeouts) else 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="deliberate unflagged spawns - the console-flash positive control")
    parser.add_argument("--out", type=Path, default=None,
                        help="control log path (default ops/runtime/console_flash/)")
    parser.add_argument("--settle", type=float, default=SETTLE_SECONDS,
                        help="seconds to stay alive after the last spawn (finite, >= 0)")
    args = parser.parse_args(list(argv) if argv is not None else None)
    if sys.platform != "win32":
        _say("console_flash_control runs on Windows only")
        return 2
    return run(args.out or (DEFAULT_DIR / "console_flash_control.log"), args.settle)


if __name__ == "__main__":
    raise SystemExit(main())
