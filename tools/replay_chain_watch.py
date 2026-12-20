"""Session-independent watchdog for the replay ingest chain.

    python tools/replay_chain_watch.py            # one pass, safe to re-run
    python tools/replay_chain_watch.py --status   # report only, change nothing

WHY THIS EXISTS. The long ingests (timeline_ingest, build_rank_baselines) are
detached processes and survive a closed session, but the FOLLOW-UPS were
session-held: re-enabling RC-ReplayRosterPull and running the pattern miner.
If the session ends first, those never happen - and the roster task staying
Disabled is not cosmetic. `/replays` serves only the 5 most recent retained
files per account with NO fetch-by-match-id route, so any game that rotates out
while the task is off is lost permanently. Measured twice on 2026-07-26: two
specifically requested matches had already rotated out and were unrecoverable.

Run as a scheduled task so the OS owns it, not a chat session. Idempotent by
construction: it re-enables an already-enabled task never, and only mines when
the corpus has grown since the last mine.

Exit code: 0 when the pass did its work or had none, 1 when something went wrong
(a probe with no usable answer, a re-enable that did not take, a miner that
failed). The task runs under pythonw.exe, so that code is the only thing it
leaves behind. An ingest can run under either interpreter, so both are asked for.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core import replay_roster as rr                          # noqa: E402

ROOT = Path(__file__).parent.parent
TASK = "RC-ReplayRosterPull"
RATES = ROOT / "data" / "event_pattern_rates.json"
BUSY_PATTERNS = ("timeline_ingest", "build_rank_baselines",
                 "replay_roster_pull", "ladder_role_scout")
# The states a task that still fires can be in; anything else is no answer.
LIVE_STATES = ("Ready", "Running", "Queued")


# CREATE_NO_WINDOW: this module runs under a pythonw.exe-hosted scheduled task
# (RC-ReplayChainWatch, every 15 min). pythonw suppresses ITS OWN console but not
# a child's, so without this each powershell child allocates a console that
# flashes onscreen - three per run, since _ps() has three call sites. Same guard
# and same reason as ``_run`` in tools/ci_watchdog.py.
_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def _ps(cmd: str) -> str:
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                             capture_output=True, text=True, errors="replace", timeout=60,
                             check=False, creationflags=_NO_WINDOW)
        return (out.stdout or "").strip()
    except Exception as exc:  # noqa: BLE001 - a probe must never abort the watch
        return f"<error {exc}>"


def busy() -> list | None:
    """Which ingest processes still hold the Riot rate budget; None when unknown."""
    # One ingest that was seen is an answer. With none seen, a probe that failed
    # means one may be running unseen, and that is not the same as none.
    running = []
    unknown = False
    for pat in BUSY_PATTERNS:
        # Stop: a failed query would otherwise count no rows and print 0.
        n = _ps("(Get-CimInstance Win32_Process -Filter "
                "\"Name='python.exe' OR Name='pythonw.exe'\" -ErrorAction Stop | "
                f"Where-Object {{ $_.CommandLine -like '*{pat}*' }} | "
                "Measure-Object).Count")
        if not n.isdigit():
            unknown = True
        elif int(n) > 0:
            running.append(pat)
    return None if unknown and not running else running


def task_state() -> str:
    return _ps(f"(Get-ScheduledTask -TaskName '{TASK}').State")


def timelines_count() -> int:
    d = rr.default_corpus_root() / "timelines"
    return len(list(d.glob("*.json"))) if d.exists() else 0


def needs_mine() -> bool:
    """Mine when the corpus has grown since the last rates file was written."""
    if not RATES.exists():
        return timelines_count() > 0
    try:
        prev = int(json.loads(
            RATES.read_text(encoding="utf-8")).get("matches") or 0)
    except Exception:  # noqa: BLE001
        return True
    return timelines_count() > prev


def _keep_task_enabled(state: str) -> tuple[bool, str]:
    """Re-enable the roster task if it is Disabled. Returns (ok, what happened)."""
    if state in LIVE_STATES:
        return True, f"{TASK} already {state}"
    if state != "Disabled":
        return False, f"cannot read the state of {TASK}: {state or 'no answer'}"
    _ps(f"Enable-ScheduledTask -TaskName '{TASK}' | Out-Null")
    after = task_state()
    if after in LIVE_STATES:
        return True, f"re-enabled {TASK} -> {after}"
    return False, f"could not re-enable {TASK}: state is {after or 'unknown'}"


def _run_miner() -> tuple[bool, str]:
    """Run the pattern miner once. Returns (ok, the end of its output)."""
    try:
        res = subprocess.run(
            [sys.executable, str(ROOT / "tools" / "mine_event_patterns.py"),
             "--out", str(RATES)],
            capture_output=True, text=True, errors="replace", cwd=str(ROOT), timeout=3600,
            check=False, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"miner did not finish: {exc}"
    tail = "\n".join((res.stdout or "").strip().splitlines()[-12:])
    err = (res.stderr or "").strip()[-500:]
    if res.returncode != 0:
        return False, f"{tail}\nminer failed, exit {res.returncode}: {err}".lstrip()
    return True, tail or err


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Replay chain watchdog.")
    ap.add_argument("--status", action="store_true",
                    help="report only, change nothing")
    args = ap.parse_args(argv)

    running = busy()
    state = task_state()
    n = timelines_count()
    seen = "unknown" if running is None else running or "none"
    print(f"timelines={n} task={TASK}:{state} busy={seen}")

    if args.status:
        return 0

    if running is None:
        print("cannot tell whether an ingest is running - nothing changed")
        return 1
    if running:
        print("ingest still running - nothing to do")
        return 0

    ok, message = _keep_task_enabled(state)
    print(message)

    if needs_mine():
        print("corpus grew since last mine - running miner")
        mined, message = _run_miner()
        ok = ok and mined
        print(message)
    else:
        print("miner up to date")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
