"""claude_quota_watch.py - weekly-quota handoff watcher (personal tooling).

Reads teamclaude's account-wide weekly usage (unified7d, via /api/oauth/usage -
NOT proxy traffic, so it sees the MSIX GUI usage even though the GUI bypasses
the proxy). When primary account A crosses the threshold, fires ONE Windows
toast telling the operator to switch the GUI login to account B, and records
the weekly-reset stamp so it does not re-toast for the same window.

Run by scheduled task RC-ClaudeQuotaWatch (see docs/OPERATIONS.md).
"""
from __future__ import annotations

import json
import math
import os
import subprocess
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import operator_notify, polled_json  # noqa: E402 - needs the repo root on sys.path

# Account identities are OPERATOR data, not repo data: they differ per install
# and one of them is a personal address, so they are read from the environment
# rather than baked in. Unset -> the watcher no-ops instead of toasting about
# somebody else's account.
ACCT_A = os.environ.get("RC_CLAUDE_ACCT_A", "")   # primary (Max)
ACCT_B = os.environ.get("RC_CLAUDE_ACCT_B", "")   # failover
THRESHOLD = 0.90                        # weekly fraction that triggers handoff
# Resolve the teamclaude shim under THIS account's home, never a hardcoded one:
# a command naming another account's home silently does not run, and a watcher
# that does not run reports nothing.
TC = os.environ.get("RC_TEAMCLAUDE_CMD") or str(
    Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    / "npm"
    / "teamclaude.cmd"
)
STATE = Path.home() / ".config" / "claude_quota_watch_state.json"

# MEASURED 2026-08-01: this script is the console flash on Legion.
#
# It runs from RC-ClaudeQuotaWatch under pythonw.exe, which has NO console of
# its own, on an INTERACTIVE logon type (so it has a desktop), repeating every
# two hours. Spawning a console-subsystem child from a parent with no console
# makes Windows allocate a NEW console window for the child - and `TC` is a
# .cmd shim, so the child is cmd.exe. `-WindowStyle Hidden` does NOT prevent
# this: it governs the PowerShell host window, not console allocation.
#
# Proven rather than reasoned: spawning this exact command from pythonw twice,
# once unflagged and once with the flag, while polling EnumWindows at 8ms -
# unflagged produced a visible ConsoleWindowClass window, flagged produced
# none. A 250ms poll MISSES it, which is why the first watch came back clean.
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)


def _load_state() -> dict:
    # A too-deep record raises RecursionError, not ValueError (CPython 3.14), and
    # a record that is not an object would break state.get below: both read as
    # no state, as an unreadable file always has (S144-P-1303).
    try:
        state = json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return state if isinstance(state, dict) else {}


# The `teamclaude status --json` reply is read through the two helpers below:
# every shape surprise in it, like a missing account or quota, reads as None.
# This runs under pythonw from a scheduled task, where a traceback is silent
# and the run is simply lost (S144-P-1303).
def _account_a(data: object) -> dict | None:
    """Return account A's row of the reply, or None."""
    accounts = data.get("accounts", []) if isinstance(data, dict) else None
    if not isinstance(accounts, list):
        return None
    for acct in accounts:
        if not isinstance(acct, dict):
            continue
        org = acct.get("orgName", "")
        if acct.get("name") == ACCT_A or (isinstance(org, str) and org.startswith(ACCT_A)):
            return acct
    return None


def _primary_quota(data: object) -> tuple[float, object] | None:
    """Return (unified7d, unified7dReset) of account A, or None."""
    acct = _account_a(data)
    q = (acct.get("quota") or {}) if acct is not None else None
    wk = q.get("unified7d") if isinstance(q, dict) else None
    if isinstance(wk, bool) or not isinstance(wk, (int, float)):
        return None
    try:
        wk = float(wk)
    except OverflowError:  # an int past the float range is no fraction
        return None
    if not math.isfinite(wk * 100):  # round() of an infinite percent raises
        return None
    return wk, q.get("unified7dReset")


def main() -> None:
    # Without a configured primary there is nothing to watch, and an empty
    # ACCT_A would make the `startswith` below match the FIRST account listed.
    if not ACCT_A:
        return
    try:
        out = subprocess.run([TC, "status", "--json"], capture_output=True,
                             text=True, errors="replace", timeout=30,
                             creationflags=CREATE_NO_WINDOW, check=False).stdout
        data = json.loads(out)
    except (OSError, ValueError, RecursionError, subprocess.SubprocessError):
        return

    quota = _primary_quota(data)
    if quota is None:
        return
    wk, reset = quota

    state = _load_state()
    if wk >= THRESHOLD and state.get("alerted_reset") != reset:
        pct = round(wk * 100)
        # Y-02: escaped toast, jsonl floor if it fails. The Windows Terminal
        # AppId is the one this watcher always toasted under; kept as-is.
        operator_notify.notify(
            "Claude weekly quota HIGH",
            f"Account A ({ACCT_A}) at {pct}% weekly. Switch the Claude desktop "
            f"login to Account B ({ACCT_B}).",
            priority="high", tags=("claude-quota",),
            app_id=operator_notify.WINDOWS_TERMINAL_APP_ID,
        )
        state["alerted_reset"] = reset
        _save_state(state)


# The toast has already fired, so an unrecorded reset means the next run toasts
# again, as an unreadable state file always has. A traceback here would be
# silent under pythonw. OSError covers a .config path that is a file or a locked
# state file; RecursionError covers a state record nested deep enough to load
# but not to dump (CPython 3.14, S144-P-1305).
def _save_state(state: dict) -> None:
    """Record the state atomically; a write fault leaves it unrecorded."""
    try:
        polled_json.atomic_write_text(STATE, json.dumps(state))
    except (OSError, ValueError, RecursionError):
        return


if __name__ == "__main__":
    main()
