# arch: live RC health + topology probe | section=tools | frozen=no
"""rc_facts.py - print live ground truth for the RC stack.

Designed to be invoked as a Claude Code SessionStart hook on Legion.
Output (markdown to stdout) is injected as additional context, so the
session starts with current state instead of relying on possibly-stale
memory entries.

Probes (measured ~0.6 s total on Legion 2026-10-22; capped at PROBE_BUDGET_S):
  - Legion: health.json (pid, alive, mode), /api/health/all (rc_version,
    DS health), listener ports
    8888/8889, RC scheduled tasks state, last boot, and the rc-shell service
    host (ops/runtime/launcher_status.json) that owns the RC services since
    the 2026-10-31 launcher cutover (docs/PACKAGING_PLAN.md section 5).
  - Legion-local agents: /api/state's lcu block freshness (proves the
    relocated LCU agent is posting) + the Live Client relay age.
  - Anomaly summary: anything unexpected, listed first.

The live probes run concurrently under ONE deadline (see _run_probes): a
probe that does not finish in time is reported UNMEASURED, never as down and
never silently as healthy.

Cheap and idempotent. Caller (the hook) gets stdout; non-zero exit just
means "couldn't probe" and is non-blocking.

Run manually any time:  $env:LOCALAPPDATA/Programs/Python/Python314/python.exe tools/rc_facts.py
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import ssl
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent

# Where `core` is imported from. Separate from _ROOT on purpose: tests point
# _ROOT at a tmp tree for the runtime files, and the writer must still find the
# repo's own core/polled_json.py.
_CODE_ROOT = _ROOT


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    """RM-258: every writer here goes through core.polled_json (per-writer
    scratch name, fsync, bounded WinError 5 retry, scratch removed on failure,
    bytes verbatim so no CRLF). Imported lazily: this module is a hook run as a
    script with tools/ as sys.path[0], and nothing may run at import. A missing
    core is raised as OSError so each caller's existing fail-open path holds."""
    if str(_CODE_ROOT) not in sys.path:
        sys.path.insert(0, str(_CODE_ROOT))
    try:
        from core.polled_json import atomic_write_bytes
    except ImportError as exc:
        raise OSError(f"core.polled_json unavailable: {exc}") from exc
    atomic_write_bytes(path, data)


# Captured at MODULE scope, deliberately. The import happens at process start,
# so this measures the same window the harness's hook timeout does, and a name
# defined only under `__main__` would raise NameError when `_save_reported` is
# reached from an IMPORTED copy of this module (the test path, and the poller
# path) - which the widened except would then swallow into an UNMEASURED line
# for a reason that has nothing to do with the inbox.
_T0 = time.monotonic()

# The SessionStart hook is killed at 8 s by the harness. A hook that prints at
# 7.9 s, records its block as reported, and is killed at 8.0 s has its stdout
# DROPPED - so the record would say "shown" for a block nobody ever saw, and
# every later prompt in that session would subtract it. That is the one
# whole-session suppression this design forbids, and the guard costs one clock
# read. Past the budget: print, record nothing, re-print next fire.
SESSIONSTART_RECORD_BUDGET_S = 6.0

# Newest N full names in the transcript; everything else goes to the report
# file the pointer line names. Capping the LIST, never the banner: the count is
# the part that says whether to go and look.
_INBOX_LIST_CAP = 10

# The ONE could-not-measure state that is recorded. A structurally absent
# directory can hide no mail, so showing it once per session id loses nothing.
# The transient faults (an unreadable seen store, a watcher failure) are NOT
# entries and are never recorded: a blind state that printed once and then went
# quiet reads exactly like a clean inbox.
_INBOX_ABSENT_KEY = "UNMEASURED:inbox-absent"

_REPORTED_MAX_SIDS = 64
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")

# os.walk budget for one subdirectory drop, and the Windows attribute bit that
# marks a junction / symlink / mount point.
_PAYLOAD_WALK_BUDGET = 5000
_FILE_ATTRIBUTE_REPARSE_POINT = 0x400

# SessionStart hook runs under windowless pythonw.exe; a powershell.exe child
# would otherwise get a fresh console allocated - an on-screen + taskbar flash.
# CREATE_NO_WINDOW suppresses it (Windows-only; 0 elsewhere).
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_APP = Path(__file__).resolve().parent.parent
_HEALTH = _APP / "ops" / "runtime" / "health.json"
# FLEET-KIT v7 item 13: the session counter lives in the tracked hand-off's
# `SESSION: <n>` line; main() prints the session-start checklist block FIRST.
_HANDOFF = _ROOT / "RC-NEXT-SESSION.txt"
_LEGION_BASE = "https://127.0.0.1:8888"  # loopback; host names are per-host config
_TIMEOUT = 2.5

_SSL = ssl.create_default_context()
_SSL.check_hostname = False
_SSL.verify_mode = ssl.CERT_NONE

# MAIN FIX 2026-10-21 1254 item #17. The SessionStart hook is killed at 8 s and
# main() prints only at its END, so a kill drops the whole block, checklist
# included. The probes used to run one after another: 2 ports x 3 attempts x
# 1.0 s, 2 HTTP GETs x 2.5 s, the task PowerShell probe 8.0 s and the last-boot
# one 2.0 s - a worst case near 21 s. They now run concurrently, each clamped
# to ONE deadline PROBE_BUDGET_S after main() starts, and main() stops waiting
# PROBE_JOIN_GRACE_S later. 4.5 + 0.25 s leaves the inbox section, the print
# and the SESSIONSTART_RECORD_BUDGET_S record (6.0 s) inside the 8 s kill.
# Measured typical cost on Legion 2026-10-22: tasks 0.58 s, last boot 0.16 s,
# each port and HTTP probe <= 0.02 s.
PROBE_BUDGET_S = 4.5
PROBE_JOIN_GRACE_S = 0.25
# A socket timeout of 0 means NON-BLOCKING, not "no time left", so a clamped
# timeout never drops below this.
_PROBE_MIN_TIMEOUT_S = 0.05
# The deadline lives in the probe's OWN thread (set by _run_probes), so a direct
# call - a test, the poller - keeps every probe's own default timeout.
_probe_ctx = threading.local()


def _probe_timeout(default: float) -> float:
    """DEFAULT, clamped to the running probe's deadline when there is one."""
    deadline = getattr(_probe_ctx, "deadline", None)
    if deadline is None:
        return default
    return max(_PROBE_MIN_TIMEOUT_S, min(default, deadline - time.monotonic()))


def _probe_expired() -> bool:
    deadline = getattr(_probe_ctx, "deadline", None)
    return deadline is not None and time.monotonic() >= deadline


def _run_probes(probes: dict, budget_s: float) -> tuple[dict, list[str]]:
    """Run each zero-argument probe in its own daemon thread under ONE deadline.

    Returns ({name: value} for every probe that returned, [names that did not
    finish by the deadline plus PROBE_JOIN_GRACE_S, or raised]). A late thread
    is abandoned, not killed: it is a daemon, and every probe's own timeout is
    clamped to the same deadline, so its socket or child process ends by then.
    """
    deadline = time.monotonic() + budget_s
    results: dict = {}

    def run(name, fn):
        _probe_ctx.deadline = deadline
        try:
            results[name] = fn()
        except Exception:  # noqa: BLE001 - a probe fault is "unmeasured", never a crash
            pass

    threads = []
    for name, fn in probes.items():
        t = threading.Thread(target=run, args=(name, fn), name=f"rc_facts-probe-{name}",
                             daemon=True)
        t.start()
        threads.append((name, t))
    for _name, t in threads:
        t.join(max(0.0, deadline + PROBE_JOIN_GRACE_S - time.monotonic()))
    got = {name: results[name] for name, t in threads if not t.is_alive() and name in results}
    return got, [name for name, _t in threads if name not in got]


def _http_get_json(url: str, headers: dict | None = None) -> dict | None:
    try:
        req = urllib.request.Request(url, headers=headers or {})
        with urllib.request.urlopen(req, timeout=_probe_timeout(_TIMEOUT), context=_SSL) as r:
            return json.loads(r.read())
    except Exception:  # noqa: BLE001
        return None


def _port_listening(port: int, host: str = "127.0.0.1", attempts: int = 3) -> bool:
    """TCP-connect probe. A bound port can still time out a fast connect when
    its accept loop is briefly busy (a single-threaded server mid-request), so a
    timeout is retried; only a refused connection counts as down immediately.

    Without the retry a busy-but-listening port (e.g. the single-threaded vision
    server on :8889 mid frame-upload) false-alarms as down.

    Under _run_probes each attempt is clamped to the deadline and no attempt
    starts after it (MAIN 1254 #17).
    """
    for _ in range(attempts):
        if _probe_expired():
            break
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(_probe_timeout(1.0))
        try:
            s.connect((host, port))
            return True
        except socket.timeout:
            continue
        except OSError:
            return False
        finally:
            s.close()
    return False


# The projection used to be name / state / last_result and deliberately
# dropped LastRunTime, so no staleness question could even be asked: a task
# that last succeeded in June read exactly like one that succeeded an hour
# ago. LastRunTime answers "how long has this RUNNING instance been running"
# and "how long since it last ran at all"; NextRunTime says whether the
# scheduler still intends to fire it; the trigger class names are what tell a
# DISARMED periodic task apart from a service parked off on purpose.
# time_limit (Settings.ExecutionTimeLimit) and repetition (each trigger's
# Repetition.Interval, ';'-joined, empty for an unrepeated trigger) are raw
# ISO-8601 durations; they size the per-task running grace below.
#
# Every value goes through $( ... ), not `if ... else` as a bare hashtable
# value: the subexpression form parses on every PowerShell this box has, and a
# null DateTime (a task that has never run) would otherwise throw on
# .ToString(). Round-trip 'o' format, so the Python side never has to guess a
# locale.
TASK_PROBE_PS = (
    "Get-ScheduledTask | Where-Object TaskName -like 'RC-*' | "
    "ForEach-Object { $i = Get-ScheduledTaskInfo $_; "
    "@{ name = $_.TaskName; state = [string]$_.State; "
    "last_result = $i.LastTaskResult; "
    "last_run = $(if ($i.LastRunTime) { $i.LastRunTime.ToString('o') }); "
    "next_run = $(if ($i.NextRunTime) { $i.NextRunTime.ToString('o') }); "
    "triggers = (($_.Triggers | ForEach-Object { $_.CimClass.CimClassName }) -join ';'); "
    "time_limit = [string]$_.Settings.ExecutionTimeLimit; "
    "repetition = (($_.Triggers | ForEach-Object { $_.Repetition.Interval }) -join ';'); "
    "actions = (($_.Actions | ForEach-Object { [string]$_.Arguments }) -join ';') "
    "} } | ConvertTo-Json -Compress"
)


def _legion_tasks() -> list[dict] | None:
    """RC-* scheduled tasks via PowerShell, or None when the probe FAILED.

    THE RETURN TYPE IS THE FIX. This used to return [] for a timeout, a
    non-zero exit, empty stdout and unparseable JSON alike, and main() gated
    the whole emitting block on `if tasks:` - so a broken probe printed
    nothing and read identical to "every task healthy". The one mechanism in
    this repo that alerts on task health failed silently.

    None now means "could not measure" and [] means "measured, and Legion
    reports no RC-* tasks". Both are anomalies, and `task_health_lines`
    prints a different line for each, because they have different causes.
    """
    try:
        p = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", TASK_PROBE_PS],
            capture_output=True, timeout=_probe_timeout(8.0), text=True,
            encoding="utf-8", errors="replace", creationflags=_NO_WINDOW, check=False,
        )
        if p.returncode != 0 or not p.stdout.strip():
            return None
        data = json.loads(p.stdout)
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            return None
        return [row for row in data if isinstance(row, dict)]
    except Exception:  # noqa: BLE001
        return None


_SAFE_TASK_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


def _task_events_ps(names: list[str], since_ts: float) -> str:
    """One Get-WinEvent over the Operational log, filtered IN the query (by
    id, time and TaskName) so it reads a handful of records, not the log:
    measured 0.12 s on Legion 2026-10-31 against 0.86 s for an id+time filter
    over 8 days. "No events" is an empty list; any other error exits 3."""
    since = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(since_ts))
    ids = " or ".join(f"EventID={i}" for i in TASK_EVENT_IDS)
    who = " or ".join(f"Data[@Name='TaskName']='\\{n}'" for n in names)
    xpath = (f"*[System[({ids}) and TimeCreated[@SystemTime>='{since}']]]"
             f" and *[EventData[{who}]]")
    return (
        f"$x = '{xpath.replace(chr(39), chr(39) * 2)}'; "
        f"try {{ $ev = @(Get-WinEvent -LogName '{TASK_EVENT_LOG}' -FilterXPath $x "
        "-MaxEvents 500 -ErrorAction Stop) } catch { "
        "if ($_.FullyQualifiedErrorId -like 'NoMatchingEventsFound*') { $ev = @() } "
        "else { exit 3 } }; "
        "ConvertTo-Json -Compress -InputObject @($ev | ForEach-Object { "
        "@{ task = [string]$_.Properties[0].Value; id = $_.Id; "
        "time = $_.TimeCreated.ToString('o'); "
        f"rc = $(if ($_.Id -eq {TS_EVENT_ACTION_COMPLETED} -and $_.Version -ge 1) "
        "{ [int64]$_.Properties[3].Value }) } })"
    )


def _task_events(names, since_ts: float) -> dict[str, list[dict]] | None:
    """{task name: [{"id", "time", "rc"}]} from the Task Scheduler
    Operational log since SINCE_TS, or None when the log could not be read.

    Windowless (CREATE_NO_WINDOW) and clamped to the probe deadline like every
    other probe. A name outside [A-Za-z0-9._-] is never spliced into the
    query; when no name is safe nothing is spawned. Fail soft: None leaves
    every 0x800710E0 row on its old label.
    """
    safe = sorted({n for n in names if isinstance(n, str) and _SAFE_TASK_NAME_RE.match(n)})
    if not safe:
        return {}
    try:
        p = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             _task_events_ps(safe, since_ts)],
            capture_output=True, timeout=_probe_timeout(4.0), text=True,
            encoding="utf-8", errors="replace", creationflags=_NO_WINDOW, check=False,
        )
        if p.returncode != 0 or not p.stdout.strip():
            return None
        data = json.loads(p.stdout)
    except Exception:  # noqa: BLE001 - an unreadable log is "no evidence", never a crash
        return None
    if isinstance(data, dict):
        data = [data]
    if not isinstance(data, list):
        return None
    out: dict[str, list[dict]] = {n: [] for n in safe}
    for rec in data:
        if not isinstance(rec, dict):
            continue
        task = str(rec.get("task") or "").rsplit("\\", 1)[-1]
        eid = _as_int(rec.get("id"))
        if task not in out or eid is None:
            continue
        out[task].append({"id": eid, "time": rec.get("time"), "rc": _as_int(rec.get("rc"))})
    return out


def _legion_tasks_with_events() -> list[dict] | None:
    """_legion_tasks(), plus each 0x800710E0 row's recent Task Scheduler
    events under "events" (s147 F1). The event log is read only when some
    row carries that code and a parseable last_run, so a clean box pays
    nothing; when it cannot be read the rows go out unchanged."""
    tasks = _legion_tasks()
    if not tasks:
        return tasks
    want: dict[str, float] = {}
    for t in tasks:
        if _as_int(t.get("last_result")) != TASK_RESULT_TIMEOUT_KILL:
            continue
        ts = _parse_ts(t.get("last_run"))
        if ts is not None:
            want[str(t.get("name"))] = ts
    if not want or _probe_expired():
        return tasks
    events = _task_events(list(want), min(want.values()) - TASK_INFO_TIME_SLACK_S)
    if events is None:
        return tasks
    for t in tasks:
        name = str(t.get("name"))
        if name in want and name in events:
            t["events"] = events[name]
    return tasks


# ---------------------------------------------------------------------------
# Scheduled-task health
#
# FOUR MEASURED BLIND SPOTS, all closed here. Read the classification table
# before changing a constant: three of the four codes below look like success
# and are not.
#
#   267009 = 0x00041301 SCHED_S_TASK_RUNNING. "Still running, no completed
#     result" - NOT success. The old whitelist accepted it unconditionally, so
#     a periodic task wedged for days reported clean. It is benign ONLY for a
#     long-lived service, where running IS the healthy state.
#   267011 = 0x00041303 SCHED_S_TASK_HAS_NOT_RUN. Nothing has happened yet.
#   267014 = 0x00041306 SCHED_S_TASK_TERMINATED, the shutdown-terminated code
#     the in-process VisionServer popen exit produces. Expected here.
#   2147946720 = 0x800710E0, Win32 4320, "the operator or administrator has
#     refused the request". Read as an ExecutionTimeLimit kill and a FAILURE
#     unless the event log says otherwise. The ONE suppression kept is a
#     currently-Running singleton daemon, where Task Scheduler is correctly
#     refusing a DUPLICATE launch while the boot instance is alive.
#     s147 F1: the code is ALSO what a missed-schedule skip leaves behind.
#     Measured 2026-10-31: after the 19:03:56 reboot three tasks carried it,
#     and the Operational log had event 153 ("did not launch ... missed its
#     schedule") for exactly those three at 19:07:34, two of them under the
#     default PT72H limit that no run came near. StartWhenAvailable off means
#     the scheduler skips the catch-up run. So a NOT-running task with this
#     code is graded from its own attempt's events (timeout_code_verdict):
#     event 111/329, or a run at the limit, is the kill; event 153, or a later
#     clean run, is a MISSED skip; no readable evidence keeps the kill label.

TASK_RESULT_SUCCESS = 0
TASK_RESULT_RUNNING = 267009
TASK_RESULT_NOT_RUN = 267011
TASK_RESULT_TERMINATED = 267014
TASK_RESULT_TIMEOUT_KILL = 2147946720

VERDICT_OK = "OK"
VERDICT_STUCK = "STUCK"
VERDICT_FAILURE = "FAILURE"
VERDICT_UNKNOWN = "UNKNOWN"
# s147 F1: a scheduled run the scheduler skipped (event 153). Still printed,
# because the run did not happen, but never called a kill.
VERDICT_MISSED = "MISSED"

TIMEOUT_KILL_DETAIL = "0x800710E0 (Win32 4320, request refused) - ExecutionTimeLimit kill"
MISSED_RUN_DETAIL = "0x800710E0 (Win32 4320, request refused) - missed-run skip"

# Task Scheduler Operational-log event ids. Source: the
# Microsoft-Windows-TaskScheduler provider manifest, read on Legion
# 2026-10-31 with `(Get-WinEvent -ListProvider Microsoft-Windows-TaskScheduler).Events`:
#   100 "Task Scheduler started "%3" instance of the "%1" task"
#   111 "Task Scheduler terminated "%2" instance of the "%1" task"
#   153 "Task Scheduler did not launch task "%1" as it missed its schedule"
#   201 "Task Scheduler successfully completed task "%1", instance "%2",
#       action "%3" with return code %4" (v1/v2; v0 carries no return code)
#   329 "Task Scheduler terminated "%2" instance of the "%1" task due to
#       exceeding the time allocated for execution"
# Every template's first datum is TaskName, as "\<name>" for a root-folder
# task (all 20 RC-* tasks are in "\", measured the same day).
TASK_EVENT_LOG = "Microsoft-Windows-TaskScheduler/Operational"
TS_EVENT_STARTED = 100
TS_EVENT_TERMINATED = 111
TS_EVENT_MISSED_SCHEDULE = 153
TS_EVENT_ACTION_COMPLETED = 201
TS_EVENT_TIME_LIMIT_TERMINATED = 329
TASK_EVENT_IDS = (
    TS_EVENT_STARTED, TS_EVENT_TERMINATED, TS_EVENT_MISSED_SCHEDULE,
    TS_EVENT_ACTION_COMPLETED, TS_EVENT_TIME_LIMIT_TERMINATED,
)
# Get-ScheduledTaskInfo's LastRunTime / NextRunTime are good to the MINUTE
# only: their seconds field echoes the minutes (measured 2026-10-31: 19:07:07
# for a 19:07:34 event 153; 20:15:15, 20:30:30, 20:54:54). Nothing here shows
# those times finer than _age_phrase's tenth of a day, and an event belongs to
# the reported attempt when it is no older than the run plus this slack.
TASK_INFO_TIME_SLACK_S = 120.0

# Tasks that are SUPPOSED to sit in SCHED_S_TASK_RUNNING forever. Measured on
# Legion 2026-09-29: every one of these is a persistent service, so RUNNING is
# the correct state and flagging it would train the operator to skip the
# banner. Everything NOT in this set is treated as periodic - a task that
# starts, finishes and reports a real result.
LONG_LIVED_SERVICE_TASKS = frozenset({
    "RC-DaemonSlayer",
    # RM-750: long-lived DS restarter loop; a 1-minute repeat + IgnoreNew.
    "RC-DSKeepalive",
    "RC-DS-MatchDB-MCP",
    "RC-HotkeyListener",
    "RC-LCUAgent",
    "RC-LiveClientRelay",
    "RC-LiveFlipWatcher",
    "RC-MissionControl",
    "RC-MoonSyncPoller",
    "RC-Phase3-Supervisor",
    "RC-Supervisor",
    # MAIN PROXY-1 (2026-10-11): launcher waits on the proxy relaunch loop by design.
    "RC-TeamClaudeProxy",
})

# A45d: the ONLOGON-to-launcher cutover (docs/PACKAGING_PLAN.md section 5;
# tools/launcher_cutover.ps1 -Apply, 2026-10-31) UNREGISTERED these, and the
# rc-shell service host (ops/launcher/service_host.py) owns their services
# now. ABSENT is the expected state and reads as such. A REGISTERED one is
# the anomaly whatever its state: a live one is a second starter beside the
# host (two LCU agents, two hotkey listeners), and a disabled RC-DaemonSlayer
# makes DsWatchdog raise instead of starting DS (plan S9). Exactly the
# script's $CoreTasks (pinned by tests/test_rc_facts_launcher_cutover_a45d.py);
# a deliberate -Rollback empties this set in the same commit that records it.
# The names stay in LONG_LIVED_SERVICE_TASKS so classify_task_result still
# grades them for a direct caller; task_health_lines never reaches it.
LAUNCHER_OWNED_TASKS = frozenset({
    "RC-Supervisor",
    "RC-LCUAgent",
    "RC-LiveClientRelay",
    "RC-HotkeyListener",
    "RC-Phase3-Supervisor",
    "RC-DaemonSlayer",
    "RC-DSKeepalive",
})
LAUNCHER_CUTOVER_DATE = "2026-10-31"

# A service whose RUNNING instance started this long ago is wedged, not
# serving. Deliberately generous: this box has seen multi-week uptime, and a
# threshold that fires on ordinary uptime is a threshold that gets ignored.
SERVICE_RUNNING_IMPLAUSIBLE_S = 60 * 86400.0

# A PERIODIC task observed RUNNING is only wedged once its run is older than
# this. Without a grace window any banner probe that lands inside an ordinary
# run reports STUCK: measured 2026-10-03, RC-ReplayRosterPull ran 07:05:05 ->
# ~07:13 and exited 0, yet a probe inside that window read 267009 as STUCK.
# Two hours clears that run 15x over and also exceeds the PT45M
# ExecutionTimeLimit it is registered with. An unknown start time stays STUCK.
# This is now the CAP, not the grace: periodic_running_grace_s() narrows it to
# min(ExecutionTimeLimit, repetition interval, cap), using each bound only when
# the probe reported it. The flat 2h hid a hung RC-ReplayChainWatch (PT15M
# repetition, PT2H limit, measured 2026-10-03) for ~7 missed runs.
PERIODIC_RUNNING_GRACE_S = 2 * 3600.0

_ISO_DURATION_RE = re.compile(
    r"^P(?:(\d+(?:\.\d+)?)W)?(?:(\d+(?:\.\d+)?)D)?"
    r"(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?(?:(\d+(?:\.\d+)?)S)?)?$"
)


def _parse_iso_duration_s(value) -> float | None:
    """Seconds for an ISO-8601 duration like PT2H / PT15M / P1D, else None.

    None covers missing, empty, unparseable AND zero: Task Scheduler writes
    PT0S for "no limit", so a zero must read as unknown, never as a zero-length
    grace that would flag every run.
    """
    if not isinstance(value, str):
        return None
    text = value.strip().upper()
    m = _ISO_DURATION_RE.match(text)
    if not m or text in ("P", "PT") or text.endswith("T"):
        return None
    weeks, days, hours, minutes, seconds = (float(g) if g else 0.0 for g in m.groups())
    total = (((weeks * 7 + days) * 24 + hours) * 60 + minutes) * 60 + seconds
    return total if total > 0 else None


def _min_duration_s(value) -> float | None:
    """Tightest known duration in a ';'-joined string or list, else None."""
    if isinstance(value, str):
        parts = value.split(";")
    elif isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        return None
    known = [s for s in (_parse_iso_duration_s(p) for p in parts) if s is not None]
    return min(known) if known else None


def periodic_running_grace_s(
    time_limit_s: float | None = None,
    repetition_s: float | None = None,
) -> float:
    """min(ExecutionTimeLimit, repetition interval, cap) over the known bounds."""
    bounds = [PERIODIC_RUNNING_GRACE_S]
    for b in (time_limit_s, repetition_s):
        if b is not None and b > 0:
            bounds.append(float(b))
    return min(bounds)

_WEEK_S = 7 * 86400.0

# RC's own log reaper deletes logs/*.log* older than this. MIRRORED, not
# imported: rc_facts runs inside a SessionStart hook and must stay import-light
# (core/log_retention pulls asyncio + threading and starts nothing useful here),
# and tests/test_rc_facts_cli_dispatch.py execs this module's source into a
# synthetic namespace where a package-relative import is fragile. The mirror is
# pinned to the real value by
# tests/test_rc_facts_task_health.py::test_rc_facts_mirrors_the_live_log_retention_default,
# so it cannot drift silently.
# Source: core/log_retention.py _DEFAULT_MAX_AGE_DAYS = 14, glob "*.log*".
LOG_RETENTION_MAX_AGE_DAYS = 14
LOG_RETENTION_MAX_AGE_S = LOG_RETENTION_MAX_AGE_DAYS * 86400.0

# A log-backed signal cannot use the two-interval default: 2 * 7d is EXACTLY
# the reaper cutoff, so the file is deleted on the same day it would first read
# STALE and the detector can only ever report FRESH or UNKNOWN. 10d is one
# missed weekly run plus three days of grace, and is strictly inside retention.
# The strict inequality is the real invariant and is guarded by
# test_log_backed_artifact_window_is_strictly_under_log_retention.
LOG_BACKED_STALE_AFTER_S = 10 * 86400.0

ARTIFACT_FRESH = "FRESH"
ARTIFACT_STALE = "STALE"
ARTIFACT_UNKNOWN = "UNKNOWN"

ARTIFACT_JSON_FIELD = "json_field"
ARTIFACT_JSONL_NEWEST_MATCH = "jsonl_newest_match"
ARTIFACT_NEWEST_GLOB = "newest_glob"


class ArtifactSignal:
    """How to ask "did this task actually PRODUCE anything recently".

    A result code says the process exited; it does not say the work landed.
    Each weekly task here has one measured output whose advance is the real
    evidence. Adding a task means adding a row to TASK_ARTIFACTS, never an
    inline conditional in the banner builder.

    DELIBERATELY NOT A @dataclass. tests/test_rc_facts_cli_dispatch.py execs
    this module's source into a synthetic namespace that is not registered in
    sys.modules, and on Python 3.14 dataclasses resolves annotations through
    `sys.modules[cls.__module__].__dict__` - which is None there, so the
    decorator raises at class-creation time and takes every arm of that file
    down with it. A plain class has no such dependency.
    """

    __slots__ = (
        "field",
        "interval_s",
        "kind",
        "match_field",
        "match_value",
        "path",
        "stale_after_override_s",
    )

    def __init__(
        self,
        kind: str,
        path: str,
        field: str | None = None,
        interval_s: float = _WEEK_S,
        match_field: str | None = None,
        match_value: str | None = None,
        stale_after_override_s: float | None = None,
    ) -> None:
        self.kind = kind
        self.path = path
        self.field = field
        self.interval_s = interval_s
        self.match_field = match_field
        self.match_value = match_value
        self.stale_after_override_s = stale_after_override_s

    def __repr__(self) -> str:
        """Return a short repr naming the signal kind and path."""
        return f"ArtifactSignal(kind={self.kind!r}, path={self.path!r})"

    @property
    def stale_after_s(self) -> float:
        """Two scheduled intervals. One missed run is a blip - a reboot, a
        machine that was off - and firing on it would make the banner noise.
        Two consecutive misses is a pattern.

        OVERRIDABLE because the default is not always REACHABLE. When the
        artifact is itself a file some other sweeper deletes, a window at or
        past that sweeper's cutoff can never fire - the evidence is gone first.
        Such a signal passes an explicit shorter window; see
        LOG_BACKED_STALE_AFTER_S.
        """
        if self.stale_after_override_s is not None:
            return float(self.stale_after_override_s)
        return 2.0 * self.interval_s


# Signals MEASURED against the live artifacts on 2026-09-29. Paths are
# repo-relative and resolved against the root passed in, so a test drives
# tmp_path and never the live tree.
TASK_ARTIFACTS: dict[str, ArtifactSignal] = {
    "RC-PostmortemAnalyze": ArtifactSignal(
        kind=ARTIFACT_JSON_FIELD,
        path="data/coaching/death_patterns.json",
        field="generated_at",
    ),
    "RC-Phase3-PeriodicAudit": ArtifactSignal(
        kind=ARTIFACT_JSONL_NEWEST_MATCH,
        path="agents/state/task_queue.jsonl",
        field="ts",
        match_field="task.op",
        match_value="agent6-full-audit-pass",
    ),
    "RC-RewindCatchup": ArtifactSignal(
        kind=ARTIFACT_JSON_FIELD,
        path="data/rewind_catchup.state.json",
        # READ DEFENSIVELY. When this was written another slice was changing
        # when last_run_at gets written at all, so a missing or unparseable
        # value must report UNKNOWN and say so - never crash, and never be
        # mistaken for fresh.
        field="last_run_at",
    ),
    "RC-WeeklyHygiene": ArtifactSignal(
        kind=ARTIFACT_NEWEST_GLOB,
        path="logs/weekly_hygiene_*.log",
        # WINDOW COLLISION, measured 2026-09-30. tools/weekly_hygiene_run.ps1
        # Tee-Objects this log, so a writer really does exist - but
        # core/log_retention.py deletes logs/*.log* at 14 days, which is
        # EXACTLY 2 * _WEEK_S. With equal windows this signal could only ever
        # read FRESH or UNKNOWN and STALE was unreachable.
        stale_after_override_s=LOG_BACKED_STALE_AFTER_S,
    ),
}

# ACKNOWLEDGED DISARMS. Three headless-claude tasks the operator disabled in
# the 2026-09-11 wrap when the headless loop was stopped. They are NOT
# suppressed: each still prints a line, marked ACKNOWLEDGED, so the disarm and
# its re-arm precondition stay in front of the operator at every session start.
# They are simply not counted as anomalies, because a deliberate state is not a
# fault and three permanent anomalies train the operator to skip the block.
#
# WHY CODE AND NOT A CONFIG FILE. This is not a per-machine tunable; it is a
# record of one dated operator decision with a named re-arm precondition, and
# the citation belongs next to the names in a reviewable diff. A config file
# would be worse three ways: rc_facts runs as a SessionStart hook, so a missing
# or corrupt file would have to fail open, and either direction of failing open
# is wrong (silently re-reporting, or silently suppressing); an untracked or
# gitignored config escapes code review entirely; and the acknowledgement is
# coupled to repo state (ops/loop/control/STOP) rather than to the machine, so
# it should travel with the repo. Re-arming the loop edits this dict in the
# same commit that clears STOP and re-enables the tasks.
#
# Evidence: docs/history_notes.md 2026-09-11 - "Three headless-claude scheduled
# tasks were disabled in the same wrap: RC-CIWatchdog, RC-WeeklyHygiene,
# RC-InboxResponder. Re-arming the loop means clearing STOP and re-enabling
# those three deliberately."
ACKNOWLEDGED_DISARMS: dict[str, str] = {
    "RC-CIWatchdog": (
        "operator 2026-09-11 - headless loop stopped (ops/loop/control/STOP); "
        "re-arm means clearing STOP and re-enabling deliberately"
    ),
    "RC-WeeklyHygiene": (
        "operator 2026-09-11 - headless loop stopped (ops/loop/control/STOP); "
        "re-arm means clearing STOP and re-enabling deliberately"
    ),
    "RC-InboxResponder": (
        "operator 2026-09-11 - headless loop stopped; CLAUDE.md requires it to "
        "stay DISARMED until an expiring agreement record arms it"
    ),
}

# INVERTED POLARITY. For these, DISARMED is the REQUIRED state and finding them
# ENABLED is the anomaly UNLESS a valid, unexpired agreement record arms it.
# CLAUDE.md: "RC-InboxResponder stays DISARMED until an expiring agreement
# record arms it, and an unattended loop must never arm another repo." The
# record is ops/runtime/inbox_responder_agreement.json, and it is judged by the
# RUNNER's own validator (inbox_agreement_state below) - never a second parser.
# Missing, expired, malformed, or a validator that raises: still the anomaly.
DISARM_REQUIRED_TASKS: frozenset[str] = frozenset({"RC-InboxResponder"})


def _inbox_participants(root) -> dict:
    """The runner's participants map, via the runner's own loader."""
    if str(_ROOT) not in sys.path:
        sys.path.insert(0, str(_ROOT))
    from tools.inbox_responder_runner import load_participants

    participants, _dropped = load_participants(Path(root))
    return participants


def inbox_agreement_state(root, now: float) -> tuple[bool, str]:
    """(armed, detail) for the inbox-responder agreement record. FAILS CLOSED.

    Mirrors the runner's two arming gates in the runner's order: the operator
    STOP flag (`is_stopped`, GATE:stop-pre) first, then
    tools/inbox_responder_runner.load_agreement. Both are the runner's own
    functions, so there is no second parser. `armed` is True only when the
    flag is absent and that gate returns a record; `detail` is then
    "expires <iso>", otherwise "stop_flag" or the runner's own refusal detail
    (no_agreement / expired / malformed:<field>). The runner's open-window
    check is scheduling, not arming, and is deliberately not mirrored.
    """
    try:
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        from tools.inbox_responder_runner import is_stopped, load_agreement

        if is_stopped(Path(root)):
            return False, "stop_flag"
        participants = _inbox_participants(root)
        # The runner compares against naive local datetime.now(); match it.
        record, detail = load_agreement(
            Path(root), participants, now=datetime.fromtimestamp(now)
        )
    except Exception as exc:  # noqa: BLE001 - fail closed, never crash the banner
        return False, f"agreement check failed ({type(exc).__name__})"
    if record is None:
        return False, detail or "refused"
    return True, f"expires {record.get('expires')}"


# Item F (2026-10-07): RC-InboxResponder was REPOINTED (not disabled) onto the
# v8 kit tick, ops/loop/inbox_tick.py (FLEET-COMMON 14a: a tree with no lane
# loop keeps one responder). A task whose action runs the tick is judged by the
# tick's OWN validator against the ONE v8 record; any other action keeps the
# legacy runner validator above, so the inverted polarity is unchanged.
INBOX_TICK_REL = Path("ops/loop/inbox_tick.py")
_INBOX_TICK_MOD = "rc_facts_inbox_tick"


def _runs_inbox_tick(task: dict) -> bool:
    return INBOX_TICK_REL.name in str(task.get("actions") or "")


def _load_inbox_tick():
    mod = sys.modules.get(_INBOX_TICK_MOD)
    if mod is not None:
        return mod
    import importlib.util

    spec = importlib.util.spec_from_file_location(_INBOX_TICK_MOD, _ROOT / INBOX_TICK_REL)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[_INBOX_TICK_MOD] = mod
    try:
        spec.loader.exec_module(mod)
    except BaseException:
        sys.modules.pop(_INBOX_TICK_MOD, None)
        raise
    return mod


def inbox_tick_agreement_state(root, now: float) -> tuple[bool, str]:
    """(armed, detail) for the v8 tick's agreement record. FAILS CLOSED.

    The tick's own STOP_REL flag first, then inbox_tick.load_roster +
    inbox_tick.load_agreement - the tick's own functions, no second parser.
    """
    try:
        mod = _load_inbox_tick()
        root = Path(root)
        if (root / mod.STOP_REL).exists():
            return False, "stop_flag"
        participants, retired = mod.load_roster(root)
        record, detail = mod.load_agreement(
            root, participants=participants, retired=retired,
            now=datetime.fromtimestamp(now),
        )
    except Exception as exc:  # noqa: BLE001 - fail closed, never crash the banner
        return False, f"v8 agreement check failed ({type(exc).__name__})"
    if record is None:
        return False, f"v8 {detail or 'refused'}"
    return True, f"v8 record, inbox tick, expires {record.get('expires')}"

# .ToString('o') emits SEVEN fractional digits; datetime.fromisoformat wants at
# most six. Trimming beats a try/except that silently reports UNKNOWN for every
# timestamp the probe itself produced.
_FRACTION_TRIM_RE = re.compile(r"(\.\d{6})\d+")
_NUMERIC_RE = re.compile(r"^-?\d+(\.\d+)?$")


# A JSON integer can be past the float range; that reads as no number.
def _as_float(value: float) -> float | None:
    try:
        return float(value)
    except OverflowError:
        return None


def _parse_ts(value) -> float | None:
    """Epoch seconds from an ISO-8601 string, an epoch number, or None.

    A bare year like "2026" is NOT read as an epoch: the numeric branch only
    accepts values past 1973, which is why the magnitude check is here rather
    than a plain float().
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return _as_float(value)
    if not isinstance(value, str):
        return None
    s = value.strip()
    if not s:
        return None
    if _NUMERIC_RE.match(s):
        try:
            num = float(s)
        except ValueError:
            return None
        return num if num > 1e8 else None
    s = _FRACTION_TRIM_RE.sub(r"\1", s)
    if s.endswith(("Z", "z")):
        s = s[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    try:
        # A naive value is interpreted as local time, which is what Task
        # Scheduler and the repo's own writers emit when they omit an offset.
        return dt.timestamp()
    except (OSError, OverflowError, ValueError):
        return None


def _as_int(value) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip(), 0)
        except ValueError:
            return None
    return None


def _dotted_get(rec: dict, dotted: str | None):
    """`rec["task"]["op"]` from "task.op". Missing at any level is None."""
    if not dotted:
        return None
    cur = rec
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _age_phrase(age_s: float | None) -> str:
    if age_s is None:
        return "age UNKNOWN"
    return f"{age_s / 86400.0:.1f}d ago"


def _artifact_timestamp(signal: ArtifactSignal, root: Path) -> tuple[float | None, str]:
    """(epoch seconds, human detail). A None timestamp means UNKNOWN, and the
    detail then says WHICH of absent / unreadable / field-missing it was."""
    if signal.kind == ARTIFACT_NEWEST_GLOB:
        files = [q for q in root.glob(signal.path) if q.is_file()]
        if not files:
            return None, f"{signal.path}: no file"
        newest = None
        for q in files:
            try:
                mtime = q.stat().st_mtime
            except OSError:
                continue
            if newest is None or mtime > newest:
                newest = mtime
        if newest is None:
            return None, f"{signal.path}: no readable file"
        return newest, signal.path

    target = root / signal.path
    if not target.is_file():
        return None, f"{signal.path}: absent"

    if signal.kind == ARTIFACT_JSON_FIELD:
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError) as exc:
            return None, f"{signal.path}: unreadable ({type(exc).__name__})"
        if not isinstance(data, dict):
            return None, f"{signal.path}: not a JSON object"
        ts = _parse_ts(data.get(signal.field))
        if ts is None:
            return None, f"{signal.path}: {signal.field} missing or unparseable"
        return ts, f"{signal.path}:{signal.field}"

    if signal.kind == ARTIFACT_JSONL_NEWEST_MATCH:
        newest = None
        try:
            with target.open("r", encoding="utf-8", errors="replace") as fh:
                for raw_line in fh:
                    line = raw_line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except (ValueError, RecursionError):
                        continue  # one corrupt line must not blind the whole signal
                    if not isinstance(rec, dict):
                        continue
                    if _dotted_get(rec, signal.match_field) != signal.match_value:
                        continue
                    ts = _parse_ts(rec.get(signal.field))
                    if ts is not None and (newest is None or ts > newest):
                        newest = ts
        except OSError as exc:
            return None, f"{signal.path}: unreadable ({type(exc).__name__})"
        if newest is None:
            return None, (
                f"{signal.path}: no record with "
                f"{signal.match_field}=={signal.match_value}"
            )
        return newest, f"{signal.path}:{signal.match_value}"

    return None, f"{signal.path}: unknown signal kind {signal.kind}"


def artifact_status(
    signal: ArtifactSignal, root, now: float | None = None
) -> tuple[str, float | None, str]:
    """(FRESH | STALE | UNKNOWN, age in seconds or None, detail).

    NEVER RAISES. This runs inside a SessionStart hook, and a hook that throws
    costs the operator the entire banner - including the anomalies it was
    printing correctly.
    """
    now = time.time() if now is None else float(now)
    root = Path(root)
    try:
        ts, detail = _artifact_timestamp(signal, root)
    except Exception as exc:  # noqa: BLE001 - see docstring
        return ARTIFACT_UNKNOWN, None, f"{signal.path}: read failed ({type(exc).__name__})"
    if ts is None:
        return ARTIFACT_UNKNOWN, None, detail
    age = now - ts
    if age > signal.stale_after_s:
        return ARTIFACT_STALE, age, detail
    return ARTIFACT_FRESH, age, detail


def classify_task_result(
    name: str,
    state,
    last_result,
    *,
    ds_alive: bool = False,
    last_run_age_s: float | None = None,
    time_limit_s: float | None = None,
    repetition_s: float | None = None,
    events: list[dict] | None = None,
) -> tuple[str, str]:
    """(verdict, detail) for one task's LastTaskResult. See the code table above.

    EVENTS (s147 F1) is the task's Task Scheduler log as [{"id", "age_s",
    "rc"}], or None when it was not read; only a 0x800710E0 consults it.
    """
    code = _as_int(last_result)
    if code is None:
        return VERDICT_UNKNOWN, "no last_result reported"

    running_now = str(state) in ("Running", "4")
    is_service = name in LONG_LIVED_SERVICE_TASKS

    if code == TASK_RESULT_SUCCESS:
        return VERDICT_OK, "success"
    if code == TASK_RESULT_NOT_RUN:
        return VERDICT_OK, "has not run yet"
    if code == TASK_RESULT_TERMINATED:
        return VERDICT_OK, "shutdown-terminated (expected)"

    if code == TASK_RESULT_RUNNING:
        if is_service:
            if (
                last_run_age_s is not None
                and last_run_age_s > SERVICE_RUNNING_IMPLAUSIBLE_S
            ):
                return VERDICT_STUCK, (
                    f"service RUNNING since {_age_phrase(last_run_age_s)} - "
                    "implausibly long, probably wedged"
                )
            return VERDICT_OK, "long-lived service, RUNNING is the healthy state"
        # A negative age (clock skew, future LastRunTime) is not "recent".
        grace = periodic_running_grace_s(time_limit_s, repetition_s)
        if last_run_age_s is not None and 0.0 <= last_run_age_s <= grace:
            return VERDICT_OK, (
                f"periodic task running now (started {_age_phrase(last_run_age_s)})"
            )
        return VERDICT_STUCK, (
            "periodic task is still RUNNING - it started and never finished "
            f"(last run {_age_phrase(last_run_age_s)}, grace {grace / 60.0:.0f}m)"
        )

    if code == TASK_RESULT_TIMEOUT_KILL:
        if running_now and is_service:
            return VERDICT_OK, "duplicate launch refused while the daemon is up"
        return timeout_code_verdict(events, last_run_age_s, time_limit_s)

    if name == "RC-DaemonSlayer" and code == 1 and ds_alive:
        return VERDICT_OK, "exit 1 but /api/health/all confirms DS alive"
    if name == "RC-CostHealthWatchdog" and code == 1:
        return VERDICT_OK, "exit 1 on a detected cost/health breach, by design"

    return VERDICT_FAILURE, f"last_result={code}"


def timeout_code_verdict(
    events: list[dict] | None,
    last_run_age_s: float | None,
    time_limit_s: float | None,
) -> tuple[str, str]:
    """(verdict, detail) for a NOT-running task whose last result is 0x800710E0.

    Only the events of the reported attempt count: those no older than
    LastRunTime plus TASK_INFO_TIME_SLACK_S (all of them when LastRunTime is
    unknown). In that attempt, in this order:
      1. event 111 or 329 (terminated)                -> FAILURE, kill;
      2. ExecutionTimeLimit set and the newest run (event 100 to the next
         event 201) lasted at least that long          -> FAILURE, kill;
      3. event 153 or a clean event 201 (rc 0), the newer of the two
                                                       -> MISSED, skip;
      4. nothing                                       -> FAILURE, kill.
    A kill always wins, so this never launders a real termination. Events
    None (log unread) or [] is step 4: the old label, fail soft.
    """
    kill = (VERDICT_FAILURE, TIMEOUT_KILL_DETAIL)
    if not events:
        return kill
    attempt = []
    for e in events:
        if not isinstance(e, dict):
            continue
        age, eid = e.get("age_s"), _as_int(e.get("id"))
        if eid is None or isinstance(age, bool) or not isinstance(age, (int, float)):
            continue
        if last_run_age_s is not None and age > last_run_age_s + TASK_INFO_TIME_SLACK_S:
            continue  # an earlier attempt: it explains nothing about this result
        attempt.append((float(age), eid, _as_int(e.get("rc"))))
    if any(eid in (TS_EVENT_TERMINATED, TS_EVENT_TIME_LIMIT_TERMINATED)
           for _age, eid, _rc in attempt):
        return kill
    starts = [age for age, eid, _rc in attempt if eid == TS_EVENT_STARTED]
    if time_limit_s and starts:
        start = min(starts)  # the newest run
        ends = [age for age, eid, _rc in attempt
                if eid == TS_EVENT_ACTION_COMPLETED and age <= start]
        if ends and start - max(ends) >= time_limit_s:
            return kill
    skips = [(age, eid) for age, eid, rc in attempt
             if eid == TS_EVENT_MISSED_SCHEDULE
             or (eid == TS_EVENT_ACTION_COMPLETED and rc == 0)]
    if not skips:
        return kill
    age, eid = min(skips)
    if eid == TS_EVENT_MISSED_SCHEDULE:
        why = f"event 153, missed its schedule, {_age_phrase(age)}"
    else:
        why = f"no termination; a later run completed OK, event 201 rc=0, {_age_phrase(age)}"
    return VERDICT_MISSED, f"{MISSED_RUN_DETAIL} ({why})"


def _event_ages(events, now: float) -> list[dict] | None:
    """A row's raw "events" ({"id", "time", "rc"}) as {"id", "age_s", "rc"}.
    None when the row carries no event data (the log was never read)."""
    if not isinstance(events, list):
        return None
    out = []
    for e in events:
        if not isinstance(e, dict):
            continue
        ts = _parse_ts(e.get("time"))
        eid = _as_int(e.get("id"))
        if ts is None or eid is None:
            continue
        out.append({"id": eid, "age_s": now - ts, "rc": _as_int(e.get("rc"))})
    return out


def _is_periodic_task(name: str, triggers) -> bool:
    """True when this task is supposed to fire on a schedule.

    Trigger class names are the authority (MSFT_TaskWeeklyTrigger and
    friends). When the projection comes back empty - an older probe, a task
    whose triggers could not be read - a name in TASK_ARTIFACTS is
    known-periodic regardless, so the fallback never loses one of the four.
    """
    if isinstance(triggers, str):
        text = triggers
    elif isinstance(triggers, (list, tuple)):
        text = ";".join(str(t) for t in triggers)
    else:
        text = ""
    low = text.lower()
    if "weekly" in low or "daily" in low or "monthly" in low:
        return True
    if low.strip():
        return False
    return name in TASK_ARTIFACTS


def task_health_lines(
    tasks: list[dict] | None,
    *,
    root,
    now: float | None = None,
    ds_alive: bool = False,
) -> tuple[list[str], list[str]]:
    """(banner lines, anomaly lines) for the scheduled-task block.

    ANOMALIES ONLY. This prints at every session start, so a healthy-task roll
    call is exactly the noise that gets the block skipped. A clean run is one
    summary line and nothing else.
    """
    now = time.time() if now is None else float(now)
    root = Path(root)

    if tasks is None:
        return (
            ["- Scheduled tasks: PROBE FAILED - task health UNMEASURED"],
            ["Legion: scheduled-task PROBE FAILED - task health UNMEASURED "
             "(no data from Get-ScheduledTask; this is NOT 'all healthy')"],
        )

    rows = [t for t in tasks if isinstance(t, dict)]
    if not rows:
        return (
            ["- Scheduled tasks: 0 RC-* tasks returned - probe ran, found nothing"],
            ["Legion: scheduled-task probe returned 0 RC-* tasks "
             "(the probe worked; the tasks are gone)"],
        )

    ack_lines: list[str] = []
    detail_lines: list[str] = []
    anomalies: list[str] = []
    seen: set[str] = set()
    # Names whose ROOT CAUSE has already been reported by the state loop. The
    # artifact loop below must not fire a SECOND anomaly for the same task: a
    # task that is Disabled, or armed when it must not be, or failing outright,
    # produces no artifact BECAUSE of that - the stale artifact is the symptom,
    # not an independent finding. RC-WeeklyHygiene used to appear twice at every
    # session start for exactly this reason.
    root_caused: set[str] = set()

    for t in rows:
        name = str(t.get("name") or "?")
        seen.add(name)
        state = t.get("state")
        state_s = str(state)
        ts = _parse_ts(t.get("last_run"))
        last_run_age = None if ts is None else now - ts
        disabled = state_s == "Disabled"
        since = _age_phrase(last_run_age)

        if name in LAUNCHER_OWNED_TASKS:
            # A45d: registered again after the cutover. Not graded further:
            # whatever its state, the registration itself is the finding.
            detail_lines.append(
                f"  - {name}: REGISTERED after the {LAUNCHER_CUTOVER_DATE} launcher "
                f"cutover state={state_s}, last run {since}"
            )
            anomalies.append(
                f"Legion: scheduled task {name} is registered again (state={state_s}) "
                f"after the {LAUNCHER_CUTOVER_DATE} launcher cutover - the rc-shell "
                "shell host owns this service now, so the task is a second starter; "
                "re-run tools/launcher_cutover.ps1 -Apply, or record a deliberate "
                "-Rollback by emptying LAUNCHER_OWNED_TASKS in tools/rc_facts.py"
            )
            root_caused.add(name)
            continue

        if name in DISARM_REQUIRED_TASKS:
            # Polarity inverted: Disabled is correct, armed is the finding.
            if disabled:
                ack_lines.append(
                    f"  - {name}: DISARMED (REQUIRED) - "
                    f"{ACKNOWLEDGED_DISARMS.get(name, 'must stay disabled')}"
                )
                root_caused.add(name)
                continue
            code = _as_int(t.get("last_result"))
            judge = inbox_tick_agreement_state if _runs_inbox_tick(t) else inbox_agreement_state
            armed, why = judge(root, now)
            if armed:
                ack_lines.append(
                    f"  - {name}: ARMED by agreement, {why} "
                    f"(state={state_s}, last_result={code}, last run {since})"
                )
                root_caused.add(name)
                continue
            anomalies.append(
                f"Legion: scheduled task {name} ENABLED but must stay DISARMED "
                f"until an expiring agreement record arms it - agreement {why} "
                f"(state={state_s}, last_result={code}, last run {since})"
            )
            detail_lines.append(
                f"  - {name}: ENABLED but must stay DISARMED state={state_s} - "
                f"agreement {why}, last_result={code}, last run {since}"
            )
            root_caused.add(name)
            continue

        if disabled:
            # NOT suppressed. A Disabled task used to vanish from the banner
            # entirely, which is how RC-WeeklyHygiene sat off for weeks with
            # missed runs and never once appeared. Its stale last_result really
            # is history rather than current health, so the code is not graded -
            # but the DISARM itself is the finding, UNLESS the operator already
            # acknowledged it, in which case it still prints and is not an
            # anomaly.
            if name in ACKNOWLEDGED_DISARMS:
                ack_lines.append(
                    f"  - {name}: DISARMED (ACKNOWLEDGED) - "
                    f"{ACKNOWLEDGED_DISARMS[name]}; last run {since}"
                )
                root_caused.add(name)
            elif _is_periodic_task(name, t.get("triggers")):
                detail_lines.append(
                    f"  - {name}: DISARMED - Disabled with a periodic trigger, "
                    f"last run {since}"
                )
                anomalies.append(
                    f"Legion: scheduled task {name} DISARMED (Disabled but has a "
                    f"periodic trigger; last run {since})"
                )
                root_caused.add(name)
            continue

        # ARMED. An acknowledged disarm acknowledges the DISARM and nothing
        # else, so a re-enabled task is graded exactly like any other - a
        # nonzero LastTaskResult or a stale artifact still reports.
        verdict, detail = classify_task_result(
            name, state, t.get("last_result"),
            ds_alive=ds_alive, last_run_age_s=last_run_age,
            time_limit_s=_parse_iso_duration_s(t.get("time_limit")),
            repetition_s=_min_duration_s(t.get("repetition")),
            events=_event_ages(t.get("events"), now),
        )
        if verdict == VERDICT_OK:
            continue
        detail_lines.append(f"  - {name}: {verdict} state={state_s} - {detail}")
        anomalies.append(f"Legion: scheduled task {name} {verdict} - {detail}")
        root_caused.add(name)

    for tname in sorted(TASK_ARTIFACTS):
        if tname not in seen:
            detail_lines.append(f"  - {tname}: NOT REGISTERED in Task Scheduler")
            anomalies.append(
                f"Legion: weekly task {tname} not registered in Task Scheduler"
            )
            continue
        if tname in root_caused:
            continue
        status, age, detail = artifact_status(TASK_ARTIFACTS[tname], root, now)
        if status == ARTIFACT_FRESH:
            continue
        phrase = _age_phrase(age)
        detail_lines.append(f"  - {tname}: artifact {status} - {detail} ({phrase})")
        anomalies.append(
            f"Legion: {tname} artifact {status} - {detail} ({phrase})"
        )

    head = f"- Scheduled tasks ({len(rows)} RC-*): {len(anomalies)} anomaly(s)"
    n_moved = len(LAUNCHER_OWNED_TASKS - seen)
    if n_moved:
        # A45d: ONE clause for the expected-absent set, never a roll call.
        head += (f", {n_moved} moved to the shell host (absent as expected since "
                 f"the {LAUNCHER_CUTOVER_DATE} cutover)")
    n_armed = sum(1 for ln in ack_lines if ": ARMED by agreement" in ln)
    if len(ack_lines) - n_armed:
        head += f", {len(ack_lines) - n_armed} acknowledged disarm(s)"
    if n_armed:
        head += f", {n_armed} armed by agreement"
    if not anomalies and not ack_lines:
        return [head], []
    # Acknowledged lines print FIRST and print even on a clean run: the whole
    # point is that a deliberate disarm stays visible without being an alarm.
    return [head, *ack_lines, *detail_lines], anomalies


def _last_boot_iso() -> str | None:
    cmd = "(Get-CimInstance Win32_OperatingSystem).LastBootUpTime.ToString('o')"
    try:
        p = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd],
            capture_output=True, timeout=_probe_timeout(2.0), text=True,
            encoding="utf-8", errors="replace", creationflags=_NO_WINDOW, check=False,
        )
        if p.returncode == 0:
            return p.stdout.strip() or None
    except Exception:  # noqa: BLE001
        pass
    return None


def _health_all() -> dict | None:
    return _http_get_json(f"{_LEGION_BASE}/api/health/all")


def _lcu_phase_label(lcu: dict) -> str:
    """Render ``/api/state.lcu.phase`` for the facts block (RM-462).

    RM-382 made both producers emit ``None`` where they used to emit the
    truthy ``"Offline"`` / ``"Unknown"`` sentinels, so ``phase or "?"``
    collapsed both states into ``?``. The client-closed / phase-read-failed
    split uses the same shape derivation as ``renderLcuPanel`` in
    web/legacy_index.html: ``lcu_port`` is stamped only while connected.
    Keeping ``?`` for a snapshot with no phase key at all is this module's own
    choice. The null labels lead with ``-`` (the repo's no-data sentinel), never
    ``None``: ``"None"`` is a REAL LCU phase (logged in, idle) and prints as
    ``phase=None``, so a ``None(...)`` label would collide with it.
    """
    if "phase" not in lcu:
        return "?"
    phase = lcu.get("phase")
    if phase:
        return str(phase)
    return "-(phase-read-failed)" if lcu.get("lcu_port") else "-(client-closed)"


def ds_keepalive_hold_anomalies(root: Path, tasks: list[dict] | None = None) -> list[str]:
    """One anomaly while ops/runtime/DS_KEEPALIVE_STOP holds RC-DSKeepalive.

    legion_off.ps1 writes the flag and legion_on.ps1 removes it; it has no
    expiry, so after an off without an on the keepalive idles for good and a
    crashed or wedged DS stays down whenever RC is down (RM-750).

    A45d: the flag holds nothing when the task probe MEASURED no
    RC-DSKeepalive (never registered on Legion; launcher-owned since the
    cutover), so it is not an anomaly then. An unmeasured probe (None) keeps
    the anomaly: unknown is never read as safe.
    """
    if isinstance(tasks, list) and not any(
            isinstance(t, dict) and t.get("name") == "RC-DSKeepalive" for t in tasks):
        return []
    try:
        held = (Path(root) / "ops" / "runtime" / "DS_KEEPALIVE_STOP").exists()
    except OSError:
        return []
    if not held:
        return []
    return ["Legion: DS keepalive HELD by ops/runtime/DS_KEEPALIVE_STOP - no DS "
            "restarter while RC is down (run tools/legion_on.ps1 or delete the flag)"]


# ---------------------------------------------------------------------------
# The rc-shell service host (A45d, docs/PACKAGING_PLAN.md sections 3.1 + 5).
#
# Since the 2026-10-31 cutover NO task starts RC: rc-shell launched with
# --profile dev spawns ops/launcher/service_host.py, which runs the frozen
# supervisor (-> main.py -> vision + DS through RC's own watchdogs), the LCU
# agent, the Live Client relay, the hotkey listener and (dev) Phase 3 inside
# one job object. Quitting the app stops all of it, and nothing starts it at
# boot or logon, so "RC down" is the correct state whenever the app is not
# running. The host's status file is the one place that says which it is.

LAUNCHER_STATUS_REL = Path("ops") / "runtime" / "launcher_status.json"
# The host rewrites the file at least every 5 s (service_host.py
# STATUS_HEARTBEAT_S); the shell calls it stale past 30 s
# (rc-shell/src/service_status.js DEFAULT_STALE_AFTER_MS). Same window here.
LAUNCHER_STATUS_STALE_S = 30.0
LAUNCHER_STATUS_SKEW_S = 120.0
LAUNCH_HINT = "launch the app: electron.exe . --profile dev from rc-shell"

HOST_LIVE = "live"
HOST_DOWN = "down"
HOST_CRASHED = "crashed"
HOST_UNKNOWN = "unknown"

_HOST_BAD_SERVICE_STATES = ("failed", "blocked", "stale")


def _ascii_field(value, cap: int = 120) -> str:
    """A status-file value as bounded printable ASCII (the file is data)."""
    text = "-" if value is None else str(value)
    text = "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in text)
    return text[:cap]


def rc_version_label(health_all: object, *, measured: bool) -> str:
    """Return the RC line's ``version=`` value, from the ``/api/health/all`` payload.

    ``dashboard/routes_state.py`` ``_serve_health_all`` stamps ``rc_version``;
    the raw health.json never carries it (S144-P-1125). ``unmeasured`` when the
    probe missed the budget, ``?`` when the payload has no version.
    """
    if not measured:
        return "unmeasured"
    value = health_all.get("rc_version") if isinstance(health_all, dict) else None
    return _ascii_field(value, 40) if value else "?"


def read_launcher_status(root) -> tuple[dict | None, str | None]:
    """(doc, None) | (None, None) when there is no file | (None, error name).

    NEVER RAISES. No file = the app was never launched on this checkout.
    """
    path = Path(root) / LAUNCHER_STATUS_REL
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None, None
    except (OSError, ValueError) as exc:  # ValueError: not UTF-8
        return None, type(exc).__name__
    try:
        doc = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        return None, type(exc).__name__
    if not isinstance(doc, dict):
        return None, "not a JSON object"
    return doc, None


def _host_services(doc: dict) -> list[dict]:
    raw = doc.get("services")
    if isinstance(raw, dict):   # the shell also accepts a name-keyed map
        return [dict(v, name=k) for k, v in raw.items() if isinstance(v, dict)]
    if isinstance(raw, list):
        return [s for s in raw if isinstance(s, dict)]
    return []


def shell_host_lines(
    doc: dict | None,
    error: str | None = None,
    *,
    now: float,
    last_boot_ts: float | None = None,
) -> tuple[str, list[str], list[str]]:
    """(HOST_LIVE | HOST_DOWN | HOST_CRASHED | HOST_UNKNOWN, lines, anomalies).

    DOWN is by design and never an anomaly: no status file (never launched),
    a clean quit (state halted), or a stale file older than the last boot.
    CRASHED = stale since the last boot without ever writing halted. UNKNOWN
    (unreadable file or stamp) is loud. LIVE grades the host and its services.
    """
    rel = LAUNCHER_STATUS_REL.as_posix()
    if error is not None:
        why = _ascii_field(error, 60)
        return HOST_UNKNOWN, [f"- Shell host: {rel} unreadable ({why}) - UNMEASURED"], [
            f"Legion: shell host status {rel} unreadable ({why}) - host state UNMEASURED"]
    if doc is None:
        return HOST_DOWN, [
            f"- Shell host: never launched on this checkout (no {rel}); no autostart "
            f"since the {LAUNCHER_CUTOVER_DATE} cutover - {LAUNCH_HINT}"], []

    state = _ascii_field(doc.get("state") or "?", 20)
    mode = _ascii_field(doc.get("mode"), 20)
    reason = _ascii_field(doc.get("reason"), 80)
    updated = _parse_ts(doc.get("updated"))
    if updated is None:
        return HOST_UNKNOWN, [f"- Shell host: {rel} has no readable 'updated' stamp - UNMEASURED"], [
            f"Legion: shell host status {rel} has no readable 'updated' stamp - "
            "host state UNMEASURED"]
    age = now - updated
    summary = (f"pid={_ascii_field(doc.get('host_pid'), 12)} mode={mode} state={state} "
               f"profile={_ascii_field(doc.get('profile'), 20)}, status {age:.0f}s old")

    if state == "halted":
        return HOST_DOWN, [
            f"- Shell host: stopped by a clean quit (reason={reason}; {summary}) - "
            f"{LAUNCH_HINT}"], []
    if not -LAUNCHER_STATUS_SKEW_S <= age <= LAUNCHER_STATUS_STALE_S:
        if last_boot_ts is not None and updated < last_boot_ts:
            return HOST_DOWN, [
                f"- Shell host: not launched since the last boot (last status is from "
                f"before it: {summary}) - {LAUNCH_HINT}"], []
        return HOST_CRASHED, [f"- Shell host: GONE without a clean quit ({summary})"], [
            f"Legion: shell host status stale ({summary}) - the host stopped without "
            f"a clean quit; relaunch the app ({LAUNCH_HINT})"]

    lines = [f"- Shell host: {summary}"]
    anomalies: list[str] = []
    bits = []
    for svc in _host_services(doc):
        name = _ascii_field(svc.get("name") or "?", 40)
        sstate = _ascii_field(svc.get("state") or "?", 20)
        pid = svc.get("pid")
        bits.append(f"{name}={sstate}" + (f"({_ascii_field(pid, 12)})" if pid else ""))
        if mode == "owned" and sstate in _HOST_BAD_SERVICE_STATES:
            anomalies.append(
                f"Legion: shell host service {name} {sstate.upper()} - "
                f"{_ascii_field(svc.get('last_error') or 'no error recorded')}")
    if bits:
        lines.append("  - services: " + " ".join(bits))
    if mode == "attach":
        lines.append("  - attach mode: the host owns nothing - RC was already up outside "
                     "it (the pre-cutover task processes until the next restart, or a "
                     "manual start)")
    if mode == "blocked" or state == "blocked":
        anomalies.append(f"Legion: shell host BLOCKED - started nothing (reason={reason})")
    elif state in ("failed", "stale") and not anomalies:
        anomalies.append(f"Legion: shell host {state.upper()} (mode={mode}, reason={reason})")
    return HOST_LIVE, lines, anomalies


# RM-2107 (S144-G-45): the heartbeat writer (ops/rc_dev_runtime.py, FROZEN)
# ticks every 1s and sets alive=true on each tick, but cannot clear it when the
# box reboots under it, so a dead RC leaves alive=true behind (pid 16164 read
# alive=true for days after the 2026-11-10 reboot). The reader owes the check.
# 120s is far above the 1s cadence, so a slow tick never reads as dead.
HEALTH_STALE_S = 120.0


def _pid_alive(pid: int) -> bool:
    """True if `pid` runs. Delegates to ops/loop/slots.py (import only - that
    file is byte-pinned). An unimportable probe fails OPEN (True) so a broken
    import never invents an outage; the heartbeat age still applies."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if str(_CODE_ROOT) not in sys.path:
        sys.path.insert(0, str(_CODE_ROOT))
    try:
        from ops.loop.slots import pid_alive
    except ImportError:
        return True
    return bool(pid_alive(pid))


def _iso_epoch(ts) -> float | None:
    if not isinstance(ts, str) or not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt.timestamp() if dt.tzinfo is not None else None


def rc_health_alive(health: dict, *, now: float, pid_alive=None,
                    stale_s: float = HEALTH_STALE_S) -> tuple[bool, str]:
    """(alive, why) for a health.json payload. alive only when the file says
    so AND its pid runs AND its heartbeat is fresh; `why` names the refuting
    fact when the file's claim is overruled, else "". A missing or unparseable
    `updated_at` leaves the pid probe as the only check."""
    if not health.get("alive"):
        return False, ""
    pid = health.get("pid")
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False, "health.json says alive=true but carries no pid"
    probe = pid_alive if pid_alive is not None else _pid_alive
    if not probe(pid):
        return False, f"health.json says alive=true but pid {pid} is not running"
    written = _iso_epoch(health.get("updated_at"))
    if written is not None and now - written > stale_s:
        return False, (f"health.json says alive=true but its heartbeat is stale "
                       f"({now - written:.0f}s old)")
    return True, ""


# Raises on any fault, and on a document that is no JSON object.
def _read_json_object(path: Path) -> dict:
    doc = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise TypeError(type(doc).__name__)
    return doc


def main(session: str | None = None) -> int:
    out = []
    out.append("# RC live state (rc_facts.py)\n")
    out.append(f"_probed at {time.strftime('%Y-%m-%d %H:%M:%S')}_\n")

    anomalies: list[str] = []

    # -- Legion ----------------------------------------------------------
    out.append("## Legion (this box; names in ops/local_hosts.json)\n")
    health = {}
    try:
        health = _read_json_object(_HEALTH)
    except Exception:  # noqa: BLE001
        anomalies.append("Legion: ops/runtime/health.json unreadable")
    pid = health.get("pid")
    alive, alive_why = rc_health_alive(health, now=time.time())
    mode = health.get("mode") or "?"
    last_reload_ok = health.get("last_reload_ok")
    # A45d: the "RC is down" family is held here and graded once the shell
    # host and the task list are known (see the decision after the agents).
    rc_down: list[str] = []
    if not alive:
        rc_down.append(f"Legion: RC not alive (pid={pid}"
                       + (f"; {alive_why})" if alive_why else ")"))
    if last_reload_ok is False:
        anomalies.append("Legion: last RC reload failed")
    host_doc, host_err = read_launcher_status(_APP)

    # Every live probe, concurrently, under one deadline (MAIN 1254 #17). A
    # probe that did not finish is UNMEASURED: it raises no "down" anomaly of
    # its own, and one anomaly line names every such probe.
    got, unmeasured = _run_probes({
        "port8888": lambda: _port_listening(8888),
        "port8889": lambda: _port_listening(8889),
        "health_all": _health_all,
        "tasks": _legion_tasks_with_events,
        "last_boot": _last_boot_iso,
        "state": lambda: _http_get_json(f"{_LEGION_BASE}/api/state"),
    }, PROBE_BUDGET_S)
    if unmeasured:
        anomalies.append(f"rc_facts: probe budget {PROBE_BUDGET_S:g}s - unmeasured: "
                         + ", ".join(unmeasured))

    # S144-P-1125: health.json carries no rc_version (its frozen producer never
    # writes one); /api/health/all stamps the running process's version.
    # Appended here, after the probes, still as the section's first line.
    rc_version = rc_version_label(got.get("health_all"),
                                  measured="health_all" not in unmeasured)
    out.append(
        f"- RC: pid={pid} alive={alive} mode={mode} version={rc_version} "
        f"last_reload_ok={last_reload_ok}"
        + (f" ({alive_why})" if alive_why else "")
    )

    # Listener ports
    p_dash = got.get("port8888")
    p_vis = got.get("port8889")

    def _shown(name, value):
        return "unmeasured" if name in unmeasured else value

    out.append(f"- Listeners: :8888 dashboard={_shown('port8888', p_dash)}  "
               f":8889 vision={_shown('port8889', p_vis)}")
    if "port8888" not in unmeasured and not p_dash:
        rc_down.append("Legion: dashboard :8888 not listening")
    if "port8889" not in unmeasured and not p_vis:
        rc_down.append("Legion: vision server :8889 not listening")

    # Fetch /api/health/all once - used for DS health
    health_all = got.get("health_all") or {}

    # DS alive check used to suppress RC-DaemonSlayer task false-positive
    ds_health = health_all.get("daemon_slayer") or {}
    ds_alive = bool(ds_health.get("alive"))

    # Scheduled tasks. All grading lives in task_health_lines: anomalies only,
    # a failed probe is loud, a Disabled periodic task surfaces as DISARMED,
    # and each weekly task is checked against the artifact it is supposed to
    # advance rather than only against its exit code.
    # An unmeasured task probe reaches task_health_lines as None, its own loud
    # "could not measure" path.
    tasks = got.get("tasks")
    task_lines, task_anomalies = task_health_lines(
        tasks, root=_APP, now=time.time(), ds_alive=ds_alive
    )
    out.extend(task_lines)
    anomalies.extend(task_anomalies)

    # Last boot
    lb = got.get("last_boot")
    if lb:
        out.append(f"- Last boot: {lb}")

    # A45d: the rc-shell service host that owns the RC services since the
    # launcher cutover (the old app tasks are gone; see task_health_lines).
    host, host_lines, host_anomalies = shell_host_lines(
        host_doc, host_err, now=time.time(), last_boot_ts=_parse_ts(lb))
    out.extend(host_lines)
    anomalies.extend(host_anomalies)
    host_note_at = len(out)

    # DS server health line (after tasks so it groups with the port listeners block)
    if ds_health:
        ds_status = ds_health.get("status", "?")
        ds_patch = ds_health.get("patch", "?")
        out.append(f"- DS server :8860: {ds_status} patch={ds_patch} alive={ds_alive}")
        if not ds_alive or ds_status != "ok":
            anomalies.append(f"Legion: DS server not healthy (status={ds_status})")

    # RM-750: a forgotten DS keepalive hold (no expiry) silently leaves DS
    # without a restarter whenever RC is down.
    anomalies.extend(ds_keepalive_hold_anomalies(_APP, tasks))

    # -- Legion-local agents (relocated 2026-05-29, ADR-011) -------------
    out.append("\n## Legion-local agents (LCU + Live Client relay)\n")

    # LCU agent freshness via Legion's /api/state
    state = got.get("state") or {}
    lcu = (state or {}).get("lcu") or {}
    lcu_ts = float(lcu.get("ts") or 0)
    lcu_age = int(time.time() - lcu_ts) if lcu_ts else None
    lcu_phase = _lcu_phase_label(lcu)
    if "state" in unmeasured:
        out.append("- LCU agent: unmeasured (probe budget)")
    elif lcu_age is not None:
        out.append(f"- LCU agent: phase={lcu_phase} age={lcu_age}s")
        if lcu_age > 30:
            rc_down.append(f"Legion: LCU agent stale ({lcu_age}s old)")
    else:
        out.append("- LCU agent: NO RECENT POST")
        rc_down.append("Legion: LCU agent not posting")

    # Liveclient block from /api/state
    lc = state.get("liveclient") or {}
    lc_ts = float(lc.get("ts") or 0) if isinstance(lc, dict) else 0
    if "state" in unmeasured:
        out.append("- Liveclient relay: unmeasured (probe budget)")
    elif lc_ts:
        lc_age = int(time.time() - lc_ts)
        out.append(f"- Liveclient relay: age={lc_age}s")
    else:
        out.append("- Liveclient relay: empty (no game in progress)")

    # A45d: RC down is BY DESIGN when nothing is supposed to start it - no
    # live shell host AND a measured task list with no launcher-owned task
    # (no autostart since the cutover). Then the family is ONE line, every
    # item kept verbatim. A live host, a registered app task, an unmeasured
    # task probe or a crashed host keeps each item an anomaly.
    rc_up = alive and bool(p_dash)
    nothing_starts_rc = (
        host == HOST_DOWN and isinstance(tasks, list)
        and not any(isinstance(t, dict) and t.get("name") in LAUNCHER_OWNED_TASKS
                    for t in tasks)
    )
    if rc_down and nothing_starts_rc and not rc_up:
        out.insert(host_note_at, (
            "- RC app: not running - expected, no autostart since the "
            f"{LAUNCHER_CUTOVER_DATE} launcher cutover ({LAUNCH_HINT}). Down: "
            + "; ".join(a.removeprefix("Legion: ") for a in rc_down)))
    else:
        anomalies.extend(rc_down)
        if host == HOST_DOWN and p_dash:
            out.insert(host_note_at, (
                f"  - RC is up outside the shell host (pid={pid}): the pre-cutover "
                "task processes until the next Windows restart, or a manual start - "
                "nothing restarts its agents"))

    # -- Unread cross-repo inbox notes -----------------------------------
    #
    # Design from Sibling-A 2026-09-06, adopted with one change. A note
    # written into moon_sync_inbox/ by a sibling repo used to be discovered
    # only when a human mentioned it - LW confirmed it has no watcher at all,
    # so a note could sit until someone happened to look. SessionStart is ONE
    # delivery point: it costs one directory listing, needs no daemon, cannot
    # flash a console, and survives /clear by construction, because a /clear IS
    # a session start.
    #
    # IT IS NOT SUFFICIENT ON ITS OWN, and an earlier version of this comment
    # called it "the right delivery point" full stop, which reads as an answer
    # to the next reader's question and is why the gap survived. SessionStart
    # fires ONCE. A note landing while a session is live is invisible until the
    # next start, which is the common case on this channel. That half is
    # covered by `report_inbox_only()` on UserPromptSubmit; see its docstring.
    #
    # THE CHANGE FROM LW'S DESIGN: they proposed an mtime WATERMARK. A
    # watermark advances on write, so if this hook runs and the session is
    # cleared or killed before anyone reads the output, the watermark has moved
    # past a note nobody saw - and it is unrecoverable, because "unread" was
    # never a property of the file. A seen SET has no such window: an entry
    # stays unread until its key is recorded, and re-listing a key is
    # idempotent. It also survives clock skew and a copy that preserves
    # timestamps, both of which silently defeat an mtime comparison. That
    # argument is unchanged and still load-bearing.
    #
    # The KEY is no longer the bare filename this comment used to describe. It
    # is (name, content digest) for notes and (name, contents digest) for
    # subdirectory drops, because a name-only key cannot see an edit in place
    # or a retraction. Sibling-E found a paragraph in their own watcher
    # DEFENDING the name key on the grounds that a content hash would hide an
    # edit - exactly inverted, since an edit changes the content and therefore
    # the hash. Their rule is worth carrying: a wrong rationale outlives a
    # wrong line of code, because it answers the question before it is asked.
    #
    # SUBTRACT NOTHING HERE. SessionStart always prints the full block, and
    # only records it. A resume, a compact or a /clear that keeps the same
    # session id therefore re-prints once, by design: the loud direction. The
    # alternative - subtracting the record at session start - delivers an EMPTY
    # block into a fresh context, which is the failure this whole design is
    # against.
    # RM-504: the shared slot bucket is audited HERE, at every session start,
    # because no loop log can see the leak class (the leaking callers never
    # logged). Read-only; anomaly_lines() never raises.
    try:
        if str(_ROOT) not in sys.path:
            sys.path.insert(0, str(_ROOT))
        from tools import slot_bucket_audit as _sba
        anomalies.extend(_sba.anomaly_lines())
    except Exception as exc:  # noqa: BLE001 - a hook must never fail the session start
        anomalies.append(f"slot bucket audit unavailable: {type(exc).__name__}")
    # RM-514: the upstream drift checker's durable alert channel.
    try:
        from tools import upstream_drift_check as _udc
        anomalies.extend(_udc.unacked_alert_lines())
    except Exception as exc:  # noqa: BLE001 - a hook must never fail the session start
        anomalies.append(f"upstream drift alerts unavailable: {type(exc).__name__}")
    block, inbox_anomalies, inbox_keys = _inbox_section(_ROOT, session, subtract=False)
    anomalies.extend(inbox_anomalies)
    if block:
        out.append("")
        out.extend(block)

    # -- Anomaly summary first if any ------------------------------------
    #
    # ORDER: the report file is already written (inside _inbox_section, which
    # records nothing, so a kill after it suppresses nothing and the pointer
    # never names an absent file). Now stdout, then the flush, and only THEN
    # the record. A record written before delivery marks a block reported that
    # a killed hook never delivered.
    # FLEET-KIT v7 item 13: the `Session <n> checklist` block goes out FIRST,
    # ahead of the anomalies. session_start_block never raises.
    # Kit v10 (MAIN 2026-10-08 0839 step 5): it is printed through
    # fleet_checklist.emit() (session_checklist.emit), never a bare write: a
    # cp1252 stdout gets "[ ]" for U+2610 instead of raising, and pythonw (no
    # stdout) prints nothing - emit() then returns None, which counts as NOT
    # delivered exactly as the failed write did before.
    checklist = ""
    _scl = None
    try:
        from tools import session_checklist as _scl
        checklist = _scl.session_start_block(_HANDOFF) + "\n"
    except Exception as exc:  # noqa: BLE001 - a hook must never fail the session start
        checklist = f"Session checklist unavailable: {type(exc).__name__}\n"
    delivered = True
    try:
        if _scl is not None:
            if _scl.emit(checklist) is None:
                raise OSError("session checklist block not delivered")
        else:
            sys.stdout.write(checklist + "\n")
        if anomalies:
            head = "## ! Anomalies\n\n" + "\n".join(f"- {a}" for a in anomalies) + "\n\n"
            sys.stdout.write(head)
        sys.stdout.write("\n".join(out) + "\n")
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 - a hook must never fail the session start
        # NOT `except OSError`: under pythonw.exe sys.stdout can be None, and
        # print/write then raises AttributeError. Nothing is re-printed here
        # either, because when the failure IS stdout a second write raises
        # again and the process exits 1. The invocation log written before this
        # is the evidence the fire happened.
        delivered = False
    if delivered and session is not None and inbox_keys:
        _save_reported(session, inbox_keys)
    return 0


def _entry_name(key: str) -> str:
    """The stable identity inside a watcher key, without its digest.

    Keys are `<name> [<digest>]` for notes and `<name>/ [<n> files, ...]` for
    drops. Stripping the bracketed part is what lets an EDIT (same name, new
    digest) be told apart from a WITHDRAWAL (name gone entirely). Without the
    distinction an edited note would report as both unread and withdrawn.
    """
    return key.rsplit(" [", 1)[0]


def _inbox_withdrawn(names: set[str], seen: set[str]) -> list[str]:
    """Entries acknowledged earlier whose NAME is no longer in the inbox.

    Added 2026-09-07 on Sibling-D's finding, which they raised as a sixth
    property after RC deleted 50 files from four sibling inboxes in a PII
    pullback. Set subtraction the other way (`names - seen`) cannot see a
    deletion at all: a withdrawn note simply stops appearing, so the watcher
    goes quiet at exactly the moment a sibling retracted something.

    LL's sentence is the one worth keeping: on this channel a correction and a
    retraction are the two messages you least want silent.
    """
    live = {_entry_name(k) for k in names}
    return sorted({_entry_name(k) for k in seen} - live)


def _file_digest(p: Path) -> str:
    """sha256 of one file's bytes, or the exception class if unreadable.

    An unreadable file must MOVE the digest rather than vanish from it. If a
    read error contributed nothing, a payload that became unreadable would key
    identical to the one already acknowledged.
    """
    try:
        return hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError as exc:
        return f"UNREADABLE:{type(exc).__name__}"


def _is_reparse_point(p: Path) -> bool:
    """True for a junction, a symlink or a mount point.

    `Path.is_symlink()` alone is not enough on Windows: a DIRECTORY JUNCTION is
    a reparse point that older Python builds do not report as a symlink, and a
    junction is exactly the cheap shape a sender could use to aim this walk
    outside the drop. The attribute bit is the authority; is_symlink is the
    portable half. An lstat failure is not treated as a refusal - the file is
    then handled by `_file_digest`, which records the error class.
    """
    try:
        if p.is_symlink():
            return True
        st = os.lstat(p)
    except OSError:
        return False
    return bool(getattr(st, "st_file_attributes", 0) & _FILE_ATTRIBUTE_REPARSE_POINT)


def _payload_key(p: Path) -> str:
    """Identify a subdirectory payload by a digest over its CONTENTS.

    Rewritten 2026-09-07 after an empirical probe showed both earlier keys
    were content-blind, each in its own way:

      * The original `(N files)` count let a sender REPLACE a file without
        moving the key, so the payload read as already-seen.
      * The MANIFEST key that replaced it only re-read the manifest FILE. A
        payload edited without regenerating its manifest keyed identical -
        measured, not theorised. Trusting a sender's manifest means trusting
        that they remembered to rebuild it, which is exactly the assumption a
        watcher exists to remove.

    So the digest is computed over what is actually on disk. Per Sibling-D's
    OPS-34 design, re-implemented from their prose rather than vendored: one
    line per contained file holding the drop-relative POSIX path, a NUL, then
    that file's sha256; sorted; joined with newlines; hashed once.

    The path is INSIDE each line deliberately. A digest over contents alone
    calls two files that swapped contents unchanged, and a rearranged drop is
    a changed drop.

    A manifest, when present, is reported for human context but is NOT the key.

    THE WALK REFUSES REPARSE POINTS (2026-09-15). `rglob("*")` follows a
    junction, so a sender could aim one at an arbitrary directory and this
    watcher would read and digest whatever is behind it, unbounded, inside a
    hook that must finish in seconds. A refusal is not silent: it contributes
    its own line so the digest MOVES, the same idiom `_file_digest` uses for an
    unreadable file. A payload that GAINS a junction is not equal to the one
    already acknowledged.

    BYTE-STABLE for a plain drop: with no reparse point and at most
    `_PAYLOAD_WALK_BUDGET` files, the lines and their order are identical to
    the previous `rglob` formula, so no already-recorded key shifts.
    """
    entries: list[tuple[str, bytes]] = []
    refused: list[tuple[str, bytes]] = []
    exceeded = False
    for dirpath, dirnames, filenames in os.walk(p):
        d = Path(dirpath)
        keep: list[str] = []
        for name in dirnames:
            child = d / name
            if _is_reparse_point(child):
                rel = child.relative_to(p).as_posix()
                refused.append((child.as_posix(), f"REFUSED:reparse:{rel}\0-".encode()))
            else:
                keep.append(name)
        dirnames[:] = keep
        for name in filenames:
            f = d / name
            if _is_reparse_point(f):
                rel = f.relative_to(p).as_posix()
                refused.append((f.as_posix(), f"REFUSED:reparse:{rel}\0-".encode()))
                continue
            if len(entries) >= _PAYLOAD_WALK_BUDGET:
                exceeded = True
                break
            rel = f.relative_to(p).as_posix()
            entries.append((
                f.as_posix(),
                f"{rel}\0{_file_digest(f)}".encode("utf-8", "surrogateescape"),
            ))
        if exceeded:
            break
    lines = [line for _sort, line in sorted(entries + refused)]
    digest = hashlib.sha256(b"\n".join(lines)).hexdigest()[:12]
    manifest = next(
        (n for n in ("MANIFEST.sha256", "MANIFEST.txt", "manifest.json") if (p / n).is_file()),
        None,
    )
    tail = f", {manifest} present" if manifest else ""
    if exceeded:
        return f"[{_PAYLOAD_WALK_BUDGET}+ files, content {digest}, BUDGET-EXCEEDED{tail}]"
    return f"[{len(entries)} files, content {digest}{tail}]"


def _inbox_entries(inbox: Path) -> set[str]:
    """Every unit of inbound mail, INCLUDING subdirectory payloads.

    WIDENED 2026-09-06 (operator directive: review the inbox AND its
    subdirectories). The original scan was top-level `*.md` only, and it missed
    two whole classes:

      * SUBDIRECTORY payloads. Siblings send verbatim source under
        `from-<CODE>-verbatim/`, which is a convention RC itself introduced -
        and RC's own watcher could not see it. Sibling-E sent 70 files that way
        and RC never reported one of them. RC asked four repos to reciprocate in
        a shape its own watcher was blind to.
      * Top-level files that are not `.md`.

    A directory payload is ONE entry, not N. Listing 70 files as 70 unread notes
    buries the five real notes beside them, and the unit a reader acts on is the
    payload, not each file in it. The entry carries the file count so a payload
    that GROWS is not silently equal to the one already acknowledged.

    `_`-prefixed names stay excluded: those are drafts staged in the inbox.

    NOTES ARE KEYED ON (name, content digest), not on name alone. Measured
    2026-09-07: a name-only key meant a sibling who CORRECTED a note in place
    - which LW has done at least twice, under a "CORRECTION" heading - moved
    nothing the watcher could see, so the correction was never reported. The
    pair makes both edit paths visible: a rename surfaces it, an edit surfaces
    it. Sibling-D credited RC with this design before RC actually had it.
    """
    if not inbox.is_dir():
        return set()
    out: set[str] = set()
    for p in sorted(inbox.iterdir()):
        if p.name.startswith("_"):
            continue
        if p.is_dir():
            out.add(f"{p.name}/ {_payload_key(p)}")
        elif p.is_file():
            out.add(f"{p.name} [{_file_digest(p)[:12]}]")
    return out


def _probe_inbox_listable(inbox: Path) -> None:
    """Raise OSError when `inbox` cannot be listed. Returns None otherwise.

    The ONE listability check shared by all three readers: the acknowledge path
    (`mark_inbox_seen`), the watcher (`_inbox_section`) and the poller
    (`scan_fleet`). It was first written inline in the acknowledge path and
    lifted here; that inline copy is gone, so hardening this helper reaches
    every reader and `tests/test_inbox_ack_refuses.py` pins the wiring. Call it AFTER
    `_inbox_entries`, on an inbox already known to be a directory: an empty
    result from a listing that failed and an empty result from an inbox that is
    really empty look identical, and only this probe tells them apart.

    It exists because both the watcher's withdrawal count and the poller's
    watermark save were protected only by `_inbox_entries` happening to RAISE.
    If that listing ever swallows its error and returns an empty set, the
    watcher reports every acknowledged note WITHDRAWN and the poller saves an
    empty entry over its watermark. `tests/test_inbox_swallowed_listing.py`
    applies that mutant and demands both still refuse.

    TWO PRIMITIVES, ON PURPOSE. `_inbox_entries` lists through `Path.iterdir`,
    so a probe on `Path.iterdir` alone shares that seam: a swallow AT the
    pathlib layer returns an empty listing to both and the probe cannot object.
    Measured on Python 3.14.4 (2026-09-16): `Path.iterdir` IS `os.scandir` plus
    an eager `list`, so calling `os.scandir` directly sits one layer BELOW that
    seam and still sees the raise. The independence is exactly one layer deep,
    and that is the honest claim: a fault swallowed inside `os.scandir` itself,
    or below it in FindFirstFileW, defeats this probe too. `os.access` is NOT a
    substitute - on the same host it returned True for R_OK on a directory
    carrying an explicit deny-list ACE. The `Path.iterdir` pass is kept as well
    so a fault injected at either layer refuses. The scandir handle is closed
    explicitly by the `with`, so a Windows directory handle is never left open.

    ACCEPTED LIMIT (RM-437, decision (a), 2026-09-16). A denial swallowed INSIDE
    the OS listing primitive (`os.scandir`, or `os.listdir` on interpreters
    whose `Path.iterdir` uses it) is NOT detected: probe and listing share that
    one primitive, the probe returns None, and the watcher reports fake
    WITHDRAWN entries while the poller overwrites its watermark. No second
    primitive was added because the fault is only reachable by patching: a real
    ACL denial cannot be produced on the measured host (the process token holds
    SeBackupPrivilege, so a deny-Everyone ACE still lists), and no real OS call
    has been observed to return an empty listing for a denied directory. A
    second check would defend against a lie nothing real tells. The class is
    NOT closed. `tests/test_inbox_swallowed_listing.py` pins the limit as
    asserted-to-still-defeat arms, so a change that closes it turns them red
    and must update that pin and this paragraph together.
    """
    for _probe in inbox.iterdir():
        break
    with os.scandir(inbox) as it:
        next(it, None)


def mark_inbox_seen() -> int:
    """Record every current inbox note as seen. Idempotent.

    Separate from the hook on purpose: the hook REPORTS, the operator (or the
    session, once it has actually read them) ACKNOWLEDGES. Advancing the
    watermark inside the hook is the failure this design avoids - see the note
    in main().

    REFUSES RATHER THAN ERASES when the inbox cannot be enumerated (2026-09-16).
    Until this guard, the function computed `names = ... if inbox.is_dir() else
    []` and then wrote UNCONDITIONALLY, so an ABSENT `moon_sync_inbox/` wrote an
    empty seen set over the live watermark and printed a success line. Measured
    on an isolated copy of the real store: 22503 bytes holding 198 keys became
    18 bytes holding `{"seen": []}`, exit 0, stdout `recorded 0 inbox note(s) as
    seen`.

    THIS IS REACHABLE, NOT THEORETICAL. `moon_sync_inbox/` is GITIGNORED, so it
    is absent in a fresh clone, absent in every worktree, and removable by a
    `git clean -xdf`. RC keeps six long-lived lane worktrees plus agent
    worktrees. Any session that runs the acknowledge path with the directory
    missing destroys the watermark the whole watcher exists to keep.

    THE ASYMMETRY THIS CLOSES. RC's WATCHER (`_inbox_section`) treats an absent
    inbox as a RECORDED FAULT and prints an `UNMEASURED` line for it. The
    acknowledge path treated the IDENTICAL condition as "zero notes". One
    condition, two readings, and the destructive one was the silent one.

    BOTH refusal conditions are probed EXPLICITLY here - absent, and present but
    unlistable. The unlistable case used to be protected only by the fact that
    the unwrapped `iterdir()` in `_inbox_entries` raised before the write, which
    is luck rather than a guard: a later reader who wraps that call in a
    try/except returning an empty set - the shape a sibling tree actually has -
    would silently reintroduce the erasure. The probe below does not depend on
    `_inbox_entries` raising, and `tests/test_inbox_ack_refuses.py` applies that
    exact mutation and demands this function still refuse.

    EXIT 3 is deliberate. 1 is what an uncaught exception (a syntax error in
    this module included) produces and 2 is the conventional CLI-usage code, so
    neither is self-evidencing: a reader seeing 2 cannot tell a deliberate
    refusal from a module that failed to parse. Nothing in the interpreter or
    the stdlib returns 3 on its own, so a 3 from this entry point can only have
    come from the `return 3` below, and the `REFUSED` line on stdout corroborates
    it. An empty inbox that IS listable is still a normal, successful 0.
    """
    inbox = _ROOT / "moon_sync_inbox"
    seen_path = _ROOT / "ops" / "runtime" / "sync_inbox_seen.json"

    if not inbox.is_dir():
        print(
            "REFUSED: moon_sync_inbox/ is absent - not acknowledging anything. "
            f"The seen store at {seen_path} is UNCHANGED. An inbox that is not "
            "there is not an empty inbox, and overwriting the watermark here "
            "would lose every acknowledgement already recorded. The directory "
            "is gitignored, so this is the normal state of a fresh clone or a "
            "worktree - run this from the tree that actually holds the inbox."
        )
        return 3

    try:
        names = sorted(_inbox_entries(inbox))
        # Corroborate listability independently of _inbox_entries, so a future
        # try/except inside it cannot turn this refusal back into an erasure.
        # The SHARED probe, not a private copy: the watcher and the poller call
        # the same helper, so one hardening reaches all three readers.
        _probe_inbox_listable(inbox)
    except OSError as exc:
        print(
            f"REFUSED: moon_sync_inbox/ could not be listed ({type(exc).__name__}"
            f": {exc}) - not acknowledging anything. The seen store at "
            f"{seen_path} is UNCHANGED. An inbox RC cannot read is not an empty "
            "inbox."
        )
        return 3

    _atomic_write_bytes(seen_path, json.dumps({"seen": names}, indent=2).encode("utf-8"))
    print(f"recorded {len(names)} inbox note(s) as seen -> {seen_path}")
    return 0


# ---------------------------------------------------------------------------
# The per-session REPORTED record.
#
# REPORTED IS NOT SEEN, and the distinction is the whole point. `seen` is the
# operator's acknowledgement, written only by --mark-inbox-seen. `reported` is
# "this session has already had these lines put in front of it", written by the
# watcher itself. Collapsing the two is the defect a sibling repo measured in
# its own tree: a subagent's session start marked the operator's queue read.
#
# Keyed per hook-stdin session_id because two SessionStart fires can share a
# second (13 same-second pairs measured on this box since 2026-09-07) and only
# one of them goes on to serve prompts. A single-session file would let the
# twin's block suppress the live session's.
#
# EVICTION CAN ONLY CAUSE A RE-PRINT. The bound drops the oldest sids by "at";
# a dropped sid simply sees its block again. There is no path here that turns
# eviction into silence, and the test says so.


def _reported_path() -> Path:
    return _ROOT / "ops" / "runtime" / "sync_inbox_reported.json"


def _load_reported() -> dict[str, dict]:
    """The record's rows by session id, or {} for anything unreadable. A row
    that is no object is dropped. Fail OPEN: an unreadable record means nothing
    is subtracted, so the block prints again."""
    try:
        data = json.loads(_reported_path().read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    sessions = data.get("sessions") if isinstance(data, dict) else None
    if not isinstance(sessions, dict):
        return {}
    return {sid: row for sid, row in sessions.items() if isinstance(row, dict)}


# The string keys of one record row; anything else in it is dropped.
def _row_keys(row: dict | None) -> set[str]:
    keys = row.get("keys") if row else None
    return {k for k in keys if isinstance(k, str)} if isinstance(keys, list) else set()


def _reported_keys(session: str | None) -> set[str]:
    return _row_keys(_load_reported().get(session)) if session else set()


def _save_reported(session: str, keys: set[str]) -> None:
    """Union `keys` into this session's row. Never raises, never blocks.

    Returns WITHOUT WRITING past `SESSIONSTART_RECORD_BUDGET_S`, so a hook the
    harness is about to kill cannot mark a block reported whose stdout is then
    dropped. Any OSError is swallowed: a failed write means the entries print
    again, which is the safe direction.
    """
    if time.monotonic() - _T0 > SESSIONSTART_RECORD_BUDGET_S:
        return
    try:
        sessions = _load_reported()
        merged = _row_keys(sessions.get(session)) | set(keys)
        sessions[session] = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "keys": sorted(merged),
        }
        if len(sessions) > _REPORTED_MAX_SIDS:
            # Stable on ties: sids written inside the same second evict in
            # insertion order, oldest first.
            ordered = sorted(sessions.items(), key=lambda kv: str(kv[1].get("at") or ""))
            for dead, _row in ordered[: len(sessions) - _REPORTED_MAX_SIDS]:
                sessions.pop(dead, None)
        _atomic_write_bytes(
            _reported_path(),
            json.dumps({"schema": 1, "sessions": sessions}, indent=2).encode("utf-8"),
        )
    except OSError:
        pass  # fail open - the entries re-print next fire


def _ascii(s: str) -> str:
    """Printed names only. Free hardening, not an anti-injection claim: the
    harness sets PYTHONUTF8 already, so this is about the one remaining way a
    name could raise on write and cost the whole block."""
    return s.encode("ascii", "backslashreplace").decode()


def _write_inbox_report(unread: list[str], withdrawn: list[str]) -> bool:
    """Render EVERY unread key and withdrawn name to the gitignored report.

    Written BEFORE stdout on purpose. It records nothing, so a kill after it
    suppresses nothing - and the pointer line that names it is then never a
    pointer to an absent file.

    Rewritten, never appended, and skipped entirely when the bytes already
    match, so an idle session does not touch the file's mtime. Returns False on
    an OSError; the caller then prints an UNMEASURED pointer and does NOT treat
    the entries beyond the cap as shown.
    """
    path = _ROOT / "ops" / "runtime" / "sync_inbox_report.txt"
    body = "".join(f"{_ascii(n)}\n" for n in unread)
    body += "".join(f"WITHDRAWN:{_ascii(n)}\n" for n in withdrawn)
    data = body.encode("ascii")
    try:
        if path.is_file() and path.read_bytes() == data:
            return True
        # Bytes, not text: text mode turns LF into CRLF on Windows, which
        # moves the bytes every run and defeats the unchanged check.
        _atomic_write_bytes(path, data)
        return True
    except OSError:
        return False


def _session_id(payload: dict | None) -> str | None:
    """The hook payload's session_id, or None unless it is plainly a session id.

    Validated before it is ever used as a dict key or a filename component.
    The same field `record_invocation` logs, read the same way.
    """
    sid = payload.get("session_id") if isinstance(payload, dict) else None
    if isinstance(sid, str) and _SESSION_ID_RE.match(sid):
        return sid
    return None


def report_inbox_only(session: str | None = None) -> int:
    """Inbox scan alone, cheap enough to run on EVERY operator message.

    Exists because `SessionStart` fires once and never again. A note that lands
    while a session is live was invisible until the next start, which is the
    common case here: the siblings write into this inbox continuously, and one
    of them measured a drop growing by two files eleven minutes apart inside a
    single session. A watcher that only looks at startup cannot see that, no
    matter how good its key is.

    Wired to `UserPromptSubmit`, so it also re-fires on the first message after
    a `/clear` - a `/clear` starts a fresh context but the operator's first
    message is usually a pasted hand-off prompt, and the inbox must be checked
    against THAT moment rather than against whenever the process happened to
    start.

    SILENT when nothing is unread. A hook that prints on every prompt trains
    the reader to skip it, and this one has to stay worth reading. It also
    never advances the seen watermark: acknowledgement stays a separate,
    deliberate act, which is what keeps a subagent's start from marking the
    operator's queue read (a defect a sibling repo measured in its own tree).

    SUBTRACTS the per-session reported record, which is what keeps it worth
    reading: a new name, a changed digest or a retraction shows once, and the
    same block does not re-print on every prompt for the life of the session.
    With no validated session id it fails OPEN - prints as before, records
    nothing.
    """
    lines, _anomalies, keys = _inbox_section(_ROOT, session)
    if not lines:
        return 0
    delivered = True
    try:
        for line in lines:
            print(line)
        sys.stdout.flush()
    except Exception:  # noqa: BLE001 - a hook must never fail the turn
        # See main(): not OSError, and nothing is re-printed from in here.
        delivered = False
    if delivered and session is not None and keys:
        _save_reported(session, keys)
    return 0


def _inbox_section(
    root: Path, session: str | None, *, subtract: bool = True
) -> tuple[list[str], list[str], set[str]]:
    """The whole watcher, once, for both entry points.

    Returns (block lines, anomaly lines, keys to record). ONE implementation
    because the two callers' copies were near-duplicates edited in lockstep,
    and a golden-output test can only be written against something that does
    not run live probes.

    `subtract=False` is SessionStart: it prints the full block and records it,
    never the other way round.

    WHAT IS AND IS NOT AN ENTRY. An unread note, a changed digest and a
    withdrawal are entries: each is shown once per validated session id. An
    absent moon_sync_inbox/ is the ONE recorded fault - with no directory there
    is nowhere for mail to land, so once per session loses nothing, and when
    the directory comes back its entries print because they were never
    recorded. An unreadable seen store and an unexpected failure are NOT
    entries and are never recorded: they re-print on every fire while the fault
    persists, because a blind state that goes quiet reads as a clean inbox.

    Nothing here executes at import - tools/moon_sync_poller.py and
    tools/inbox_responder_runner.py both import this module, and an import
    fault would take out a restart loop rather than one hook fire.
    """
    def unmeasured(reason: str) -> tuple[list[str], list[str], set[str]]:
        line = f"## Cross-repo inbox - UNMEASURED: {reason}"
        return [line], [f"moon_sync_inbox: UNMEASURED: {reason}"], set()

    try:
        reported = _reported_keys(session) if subtract else set()

        inbox = root / "moon_sync_inbox"
        if not inbox.is_dir():
            if _INBOX_ABSENT_KEY in reported:
                return [], [], set()
            lines, anomalies, _keys = unmeasured("moon_sync_inbox/ absent")
            return lines, anomalies, {_INBOX_ABSENT_KEY}

        seen_path = root / "ops" / "runtime" / "sync_inbox_seen.json"
        try:
            raw = seen_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            # A store that never existed is "nothing acknowledged yet", not a
            # failure to look. Coercing THIS to UNMEASURED would hide a fresh
            # tree's whole inbox behind one line until someone ran the ack.
            seen: set[str] = set()
        except Exception as exc:  # noqa: BLE001
            return unmeasured(f"seen store unreadable ({type(exc).__name__})")
        else:
            try:
                seen = set(json.loads(raw).get("seen", []))
            except Exception as exc:  # noqa: BLE001
                # .get on a valid-JSON non-dict raises AttributeError and set()
                # on a non-iterable raises TypeError. Neither was caught
                # before, so the hook exited 1 and its stdout was dropped.
                return unmeasured(f"seen store unreadable ({type(exc).__name__})")

        try:
            names = _inbox_entries(inbox)
            # Not a recorded fault: an unlistable inbox re-prints every fire,
            # because a blind state that goes quiet reads as a clean inbox.
            _probe_inbox_listable(inbox)
        except OSError as exc:
            return unmeasured(f"moon_sync_inbox/ unlistable ({type(exc).__name__})")
        unread = [k for k in sorted(names - seen) if k not in reported]
        withdrawn = [
            n for n in _inbox_withdrawn(names, seen) if f"WITHDRAWN:{n}" not in reported
        ]
        if not unread and not withdrawn:
            return [], [], set()

        # The report file FIRST, and only under a validated session id: a
        # sid-less run prints today's plain pointer and writes nothing at all.
        report_ok = True
        report_exc = "OSError"
        if session is not None:
            try:
                report_ok = bool(_write_inbox_report(unread, withdrawn))
            except Exception as exc:  # noqa: BLE001
                report_ok = False
                report_exc = type(exc).__name__

        def pointer(total: int) -> str:
            over = total - _INBOX_LIST_CAP
            if session is None:
                return f"- ... and {over} more"
            if not report_ok:
                return f"- ... and {over} more - UNMEASURED: report file unwritable ({report_exc})"
            return f"- ... and {over} more - ops/runtime/sync_inbox_report.txt"

        lines: list[str] = []
        anomalies: list[str] = []
        if unread:
            anomalies.append(
                f"moon_sync_inbox: {len(unread)} unread note(s) from sibling repos")
            lines.append(f"## Cross-repo inbox - {len(unread)} UNREAD")
            lines.extend(f"- {_ascii(n)}" for n in unread[-_INBOX_LIST_CAP:])
            if len(unread) > _INBOX_LIST_CAP:
                lines.append(pointer(len(unread)))
        if withdrawn:
            anomalies.append(
                f"moon_sync_inbox: {len(withdrawn)} entry(s) WITHDRAWN by a sibling")
            lines.append(f"## Cross-repo inbox - {len(withdrawn)} WITHDRAWN since last ack")
            lines.extend(f"- {_ascii(n)}" for n in withdrawn[-_INBOX_LIST_CAP:])
            if len(withdrawn) > _INBOX_LIST_CAP:
                lines.append(pointer(len(withdrawn)))
        lines.append("Read them, then record them as seen:")
        lines.append("  python tools/rc_facts.py --mark-inbox-seen")

        # The pointer IS the showing of the entries beyond the cap - but only
        # when the file it names actually holds them. When the write failed,
        # they were never shown, so they are not recorded and print next fire.
        if report_ok:
            shown_unread, shown_withdrawn = unread, withdrawn
        else:
            shown_unread = unread[-_INBOX_LIST_CAP:]
            shown_withdrawn = withdrawn[-_INBOX_LIST_CAP:]
        keys = set(shown_unread) | {f"WITHDRAWN:{n}" for n in shown_withdrawn}
        return lines, anomalies, keys
    except Exception as exc:  # noqa: BLE001
        return unmeasured(f"watcher failed ({type(exc).__name__})")


# ---------------------------------------------------------------------------
# Hook invocation log
#
# WHY THIS EXISTS, and it is not RC's insight. CS measured on 2026-09-07 that
# its watcher "does not read the hook payload, does not read the `source`
# field, and writes no record of having been invoked", and downgraded its own
# /clear-survival status from UNVERIFIED to UNMEASURABLE AS BUILT. RSC measured
# the same. RC then measured the same about RC and refused a credit CS had
# extended to it: RC had a poller-side PROCESS log (moon_sync_poller.py, a
# different artifact) and no hook invocation record at all.
#
# The generalisation is CS's and it is the load-bearing part: all five repos on
# that channel had been reading hook CONFIGURATION as hook BEHAVIOUR. A
# watcher whose only output is a report to a human cannot be audited by anyone,
# its author included, because firing leaves nothing behind. This makes
# /clear survival a thing the operator MEASURES - clear once, read the file -
# rather than a property argued from a settings file.
#
# KNOWN LIMIT, stated rather than discovered later: the append is atomic (see
# _append_atomic) but the rotation is a read-then-replace, so an append racing
# a rotation can lose a line at the OLDEST end. The question this log answers -
# did it fire since the last /clear - is asked of the NEWEST lines, so the loss
# falls on the boundary that does not carry the answer. ops/loop/winmutex.py
# would close it; a per-prompt hook is the wrong place to take a dependency on
# a cross-repo pinned module, and a mutex wait is a hang risk this must not have.

_LOG_KEEP = 1000
_LOG_TRIM_BYTES = 32768
_FIELD_MAX = 64


def invocation_log_path() -> Path:
    """Where fires are recorded. `RC_HOOK_LOG` redirects it.

    The override exists because a test that spawns this file as a SUBPROCESS
    cannot pass `path=` - it gets the default, and the default was the live
    log. MEASURED: one polluted line per suite run, and those lines were
    indistinguishable from real fires until this was traced. An audit log its
    own test suite writes into is not an audit log.

    RSC reported the identical class an hour earlier, from a fixture that named
    three module defaults by hand and missed the fourth added later. The
    transferable half is theirs: a hand-maintained isolation list fails
    silently the moment someone adds the next default, so the arm below asserts
    the LIVE file is untouched rather than trusting a list.
    """
    override = os.environ.get("RC_HOOK_LOG")
    if override:
        return Path(override)
    return _ROOT / "ops" / "runtime" / "hook_invocations.jsonl"


def skipped_invocation_log_path(log: Path) -> Path:
    """Sidecar for fires `record_invocation` REFUSED (RM-459), beside `log`.

    Derived from the resolved hook log, so `RC_HOOK_LOG` moves it too. It is a
    separate file on purpose: the responder dry cycle reads only the hook log,
    where a null-session marker row would be a violation.
    """
    log = Path(log)
    return log.with_name(log.stem + ".skipped" + log.suffix)


def _hook_source(payload: dict | None) -> str:
    """The payload's `source` field, bounded, defaulting EXPLICITLY.

    Returns the string "unknown" rather than omitting the key, because an
    absent field and an unrecorded one read identically to anyone parsing the
    log later - which is the exact defect the log exists to remove.
    """
    if not isinstance(payload, dict):
        return "unknown"
    raw = payload.get("source")
    if not isinstance(raw, str) or not raw:
        return "unknown"
    return raw[:_FIELD_MAX]


def _read_hook_payload_with_reason(stream=None) -> tuple[dict, str]:
    """Payload plus WHY it is empty when it is.

    Added within an hour of shipping the log, because the log's first real
    fires recorded payload=false and there was no way to tell which of "no
    stdin under pythonw", "a tty", "an empty pipe" or "unparseable bytes"
    caused it. Guessing between those four would have been the identical error
    this log exists to stop - reading configuration as behaviour. The next real
    fire answers it instead.
    """
    try:
        if stream is None:
            stream = sys.stdin
            if stream is None:
                return {}, "none"
            if stream.isatty():
                return {}, "tty"
        raw = stream.read()
        if not raw:
            return {}, "empty"
        data = json.loads(raw)
        return (data, "json") if isinstance(data, dict) else ({}, "notdict")
    except Exception:  # noqa: BLE001 - stdin can fail in ways not worth enumerating
        return {}, "error"


def _ends_mid_line(p: Path) -> bool:
    """Tell whether the log ends in a half-written line. False when it cannot be read."""
    try:
        with p.open("rb") as fh:
            if not fh.seek(0, os.SEEK_END):
                return False
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b"\n"
    except OSError:
        return False


def _append_atomic(p: Path, data: bytes) -> None:
    """Append `data` as one indivisible write, safe across PROCESSES.

    A last line the disk cut short is ended first, by a newline in the SAME
    write, or it would swallow this row (S144-P-1378). Two processes may both
    end it; that leaves a blank line, which every reader skips.

    MEASURED, not assumed: the obvious implementation - os.open with O_APPEND
    then os.write - lost 20 of 64 concurrent appends on this box. Windows' CRT
    implements O_APPEND as seek-to-end THEN write, which is two operations and
    races. POSIX O_APPEND is atomic; Windows' is not, and the difference is
    invisible until you count the lines.

    A thread lock would not have helped either way: every hook fire is its own
    pythonw.exe process, so the contention is cross-process by construction.

    Win32 documents the fix - a handle opened with FILE_APPEND_DATA and NOT
    FILE_WRITE_DATA always appends atomically - so that is the handle used
    here. Non-Windows keeps the POSIX path, where O_APPEND already holds.
    """
    if _ends_mid_line(p):
        data = b"\n" + data
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [
            wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
            wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
        ]
        k32.WriteFile.argtypes = [
            wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD), wintypes.LPVOID,
        ]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]

        _FILE_APPEND_DATA = 0x0004  # deliberately WITHOUT FILE_WRITE_DATA
        _SHARE_ALL = 0x0001 | 0x0002 | 0x0004
        _OPEN_ALWAYS = 4
        _ATTR_NORMAL = 0x80
        _INVALID = wintypes.HANDLE(-1).value

        h = k32.CreateFileW(
            str(p), _FILE_APPEND_DATA, _SHARE_ALL, None, _OPEN_ALWAYS, _ATTR_NORMAL, None
        )
        if not h or h == _INVALID:
            raise OSError(ctypes.get_last_error(), f"CreateFileW failed for {p}")
        try:
            written = wintypes.DWORD(0)
            if not k32.WriteFile(h, data, len(data), ctypes.byref(written), None):
                raise OSError(ctypes.get_last_error(), f"WriteFile failed for {p}")
        finally:
            k32.CloseHandle(h)
        return

    fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _trim_invocation_log(p: Path) -> None:
    """Bound the file, dropping the OLDEST lines.

    Size is checked before the line count so the common case is one stat().
    Dropping the oldest is the point: a rotation keeping the oldest would
    answer "did it fire in April" instead of "did it fire since the /clear".
    """
    try:
        if p.stat().st_size < _LOG_TRIM_BYTES:
            return
        lines = [
            ln for ln in p.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()
        ]
        if len(lines) <= _LOG_KEEP:
            return
        _atomic_write_bytes(p, ("\n".join(lines[-_LOG_KEEP:]) + "\n").encode("utf-8"))
    except Exception:  # noqa: BLE001 - rotation is best-effort; never break a fire
        pass


def _record_skipped_invocation(event: str, path: Path | None, stdin_state: str) -> None:
    """Append one marker row for a refused fire. Carries no `session` key, so it
    cannot be mistaken for a hook row. Never raises."""
    try:
        log = Path(path) if path is not None else invocation_log_path()
        p = skipped_invocation_log_path(log)
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "event": str(event)[:_FIELD_MAX],
            "reason": "tty-no-payload",
            "stdin": str(stdin_state)[:_FIELD_MAX],
            "pid": os.getpid(),
        }
        _append_atomic(p, (json.dumps(rec, separators=(",", ":")) + "\n").encode("utf-8"))
        _trim_invocation_log(p)
    except Exception:  # noqa: BLE001 - a hook must never fail the turn
        pass


def record_invocation(
    event: str,
    payload: dict | None = None,
    path: Path | None = None,
    stdin_state: str = "n/a",
) -> None:
    """Append exactly one line recording that this hook fired.

    Deliberately records NO prompt text and NO paths. The hook payload carries
    the operator's literal prompt and cwd, and this channel pulled a 48-file
    drop for operator PII on 2026-09-06; a log persisting either would be a new
    disclosure surface on every keystroke.

    Never raises. A logger that failed would convert a working hook into a
    broken one, which is strictly worse than having no log at all.
    """
    try:
        has_payload = isinstance(payload, dict) and bool(payload)
        if not has_payload and stdin_state == "tty":
            # RM-451: a hand run, never a hook fire. Claude Code always pipes a
            # JSON payload to a hook; a tty with no payload is someone (an
            # agent's shell tool included - on Windows NUL reports isatty) running
            # this file by hand. Measured 2026-09-16: every null-session row in the
            # live log that carries a stdin field says `tty`, and the five newest
            # were attributed by timestamp to agent shell calls running this file
            # by hand. Such a row is a VIOLATION to the responder dry cycle, so
            # it is not written. The other payload-less states still record:
            # they diagnose a real misfire.
            # RM-459: not a SILENT drop. The refusal leaves a marker in the
            # sidecar, so a real fire that ever arrived this way is still
            # visible after the fact without reddening the dry cycle.
            _record_skipped_invocation(event, path, stdin_state)
            return
        p = Path(path) if path is not None else invocation_log_path()
        declared = payload.get("hook_event_name") if isinstance(payload, dict) else None
        sid = payload.get("session_id") if isinstance(payload, dict) else None
        rec = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "event": str(declared or event)[:_FIELD_MAX],
            "source": _hook_source(payload),
            # Distinguishes a real hook fire from an operator running this file
            # by hand. Both reach this function; only one answers the question.
            "payload": has_payload,
            # Which of none / tty / empty / json / notdict / error produced the
            # payload above. Turns "payload=false" from a dead end into a
            # diagnosis on the next real fire.
            "stdin": str(stdin_state)[:_FIELD_MAX],
            "session": str(sid)[:_FIELD_MAX] if isinstance(sid, str) else None,
            "pid": os.getpid(),
        }
        _append_atomic(p, (json.dumps(rec, separators=(",", ":")) + "\n").encode("utf-8"))
        _trim_invocation_log(p)
    except Exception:  # noqa: BLE001 - narrowing risks missing one and breaking a hook
        pass  # a hook must never fail the turn


# RM-718 (e): how old a scratch file must be before the start-time sweep may
# remove it. A live writer holds its scratch for milliseconds (write, fsync,
# rename); an hour leaves room for a stalled writer and is still far below
# the days a hard-killed writer's orphan otherwise sits there.
SCRATCH_MAX_AGE_S = 3600.0

# `<name>.tmp` (legacy mark_inbox_seen / hook-log trim), `<name>.tmp.<pid>`
# (legacy reported record / inbox report) and core.polled_json's per-writer
# `<name>.<pid>.<8 hex>.tmp`. The destination name is prefixed per target.
_SCRATCH_SUFFIX_RE = r"(?:\.tmp|\.tmp\.\d+|\.\d+\.[0-9a-f]{8}\.tmp)"


def _own_scratch_targets() -> list[Path]:
    """Every file this module writes through a scratch-then-rename: the
    inbox seen store (`mark_inbox_seen`), the reported record
    (`_save_reported`), the inbox report (`_write_inbox_report`) and the hook
    log (`_trim_invocation_log`, wherever `RC_HOOK_LOG` points it)."""
    runtime = _ROOT / "ops" / "runtime"
    return [
        runtime / "sync_inbox_seen.json",
        _reported_path(),
        runtime / "sync_inbox_report.txt",
        invocation_log_path(),
    ]


def sweep_stale_scratch(now: float | None = None) -> int:
    """RM-718 (e): remove THIS module's orphaned scratch files; return how many.

    core.polled_json removes its scratch when a write fails, but a hard kill
    between the scratch write and the rename cannot be caught, and the
    legacy-named leftovers from before RM-258 never age out. Only scratch
    named after one of `_own_scratch_targets()` is a candidate (another
    writer's scratch, e.g. the supervisor's `health.json.<pid>.<hex>.tmp`, is
    that writer's to sweep), only regular files, and only those STRICTLY older
    than `SCRATCH_MAX_AGE_S`, so a concurrent writer's in-flight scratch is
    never pulled from under its rename. Scratch is regenerable by
    construction, so it is unlinked rather than recycled. Never raises: this
    runs inside a hook.
    """
    removed = 0
    try:
        cutoff = (time.time() if now is None else now) - SCRATCH_MAX_AGE_S
        by_dir: dict[Path, list[re.Pattern[str]]] = {}
        for target in _own_scratch_targets():
            pat = re.compile(re.escape(target.name) + _SCRATCH_SUFFIX_RE)
            by_dir.setdefault(target.parent, []).append(pat)
        for folder, pats in by_dir.items():
            try:
                entries = list(folder.iterdir())
            except OSError:
                continue
            for entry in entries:
                if not any(p.fullmatch(entry.name) for p in pats):
                    continue
                try:
                    if not entry.is_file() or entry.stat().st_mtime >= cutoff:
                        continue
                    entry.unlink()
                except OSError:
                    continue
                removed += 1
    except Exception:  # noqa: BLE001 - a hook must never fail the turn
        pass
    return removed


def _cli(argv: list[str]) -> int:
    """Entrypoint dispatch; returns the process exit code.

    Lifted out of the `__main__` block (RM-452) so every branch is reachable
    in-process: tests/test_rc_facts_cli_dispatch.py holds one arm per branch.
    """
    if "--mark-inbox-seen" in argv:
        return mark_inbox_seen()
    # Wired here rather than inside the probe functions so there is exactly one
    # place mapping an entrypoint to a hook event. --mark-inbox-seen records
    # nothing on purpose: it is a deliberate operator act, not a hook firing.
    payload, why = _read_hook_payload_with_reason()
    # No validated session id means fail OPEN: print exactly as before and
    # write nothing, neither the record nor the report file.
    sid = _session_id(payload)
    if "--inbox-only" in argv:
        record_invocation("UserPromptSubmit", payload, stdin_state=why)
        return report_inbox_only(session=sid)
    # RM-718 (e): once per session, never per prompt.
    sweep_stale_scratch()
    record_invocation("SessionStart", payload, stdin_state=why)
    return main(session=sid)


if __name__ == "__main__":
    sys.exit(_cli(sys.argv))
