"""Internal: ephemeral `claude` subprocess dispatch for the Phase 3
supervisor (EphemeralStubNotWired / EphemeralSpawnFailed /
_format_task_prompt / spawn_ephemeral_llm).

Behavior-preserving split (s243) of agents/supervisor.py - see that
module's split note. The public surface is re-exported by
agents.supervisor; the facade keeps `import shutil` / `import subprocess`
so `patch("agents.supervisor.shutil"/.subprocess")` still reaches the
calls here (stdlib module singletons).
"""
from __future__ import annotations

import json
import math
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.log_scrub import scrub_controls
from core.polled_json import atomic_write_text

from agents._supervisor_common import (
    AGENT_CHARTERS,
    AGENT_MODELS,
    CLAUDE_CLI,
    DEFAULT_SPAWN_BUDGET_USD,
    DEFAULT_SPAWN_TIMEOUT_SEC,
    LOG_ROOT,
    _PROJECT_ROOT,
    _iso_now,
    _redact_secrets,
    append_agent_log,
    log,
)

if TYPE_CHECKING:
    from agents.agent1_lead.scheduler import QueueTask


class EphemeralStubNotWired(RuntimeError):
    """Retained for backwards-compat and for the explicit no-charter path.

    After the real subprocess spawn landed (2026-04-22), this is only
    raised when the ``claude`` CLI itself is missing from PATH - the
    dispatcher still translates it into ``Scheduler.fail()`` so tasks
    stay visible.
    """


class EphemeralSpawnFailed(RuntimeError):
    """Raised when claude subprocess exits non-zero or times out, when the
    headless route refuses the run, or when the task payload's spawn
    overrides are malformed (S144-T-811 / -812: refused before any spawn)."""


TASK_LOG_MAX_AGE_DAYS = 7

# S144-T-811: the upper bounds a task payload may raise the per-spawn knobs
# to. The payload reaches this module from POST /api/file-task unfiltered
# (agents/_supervisor_http.py _handle_file_task), so without a cap one filed
# task could ask for an unbounded --max-budget-usd. Measured live callers:
# ops/phase3_file_audit.py files 3.00 / 1200 s, agents/agent7_context files
# 0.10-0.15 / 60 s, the defaults are 2.0 / 900 s. 10 USD (5x the default)
# and 3600 s (fleet_route.spawn's own default timeout) leave headroom for all
# of them. A value above a cap is REFUSED, never clamped: a task that asked
# for more than the cap should fail visibly, not run under a quietly
# different limit.
MAX_SPAWN_BUDGET_USD = 10.0
MAX_SPAWN_TIMEOUT_SEC = 3600
# Time a task may take around its spawn: the start, the kill after a timeout
# and the log writes.
RECONCILE_MARGIN_S = 300.0

# The kit passes its prompt on argv; the real task prompt rides stdin, which
# `claude -p "<this>"` reads as the context the instruction refers to.
EPHEMERAL_ARGV_PROMPT = "Complete the task given on stdin, following your charter."


# Env vars removed from the ephemeral spawn's environment (2026-09-29).
#
# MEASURED: ANTHROPIC_API_KEY is set MACHINE-WIDE on Legion. The
# RC-Phase3-Supervisor task ran `pythonw -m agents.supervisor` and inherited
# it; the spawn below used to call subprocess.run() with no env= argument, so
# on Windows the `claude` child inherited the parent's whole environment block
# and picked the key up too. That key is ORG-scoped, not workspace-scoped, and
# the CLI treats it as an auth source that TAKES PRECEDENCE over this box's
# Claude subscription login. Result: every Agent-6 dispatch from 2026-08-02
# onward died exit 1 (last success 2026-07-27, 7 consecutive weekly failures).
#
# Status (2026-10-31 launcher cutover): that measurement is dated, so it is in
# the past tense. The RC-Phase3-Supervisor task is unregistered since (docs/OPERATIONS.md,
# "Moved to the app"); the rc-shell service host runs `-m agents.supervisor`
# now (dev profile only), still under the machine-wide environment, so the
# scrub below is as needed as before.
#
# Each entry is a variable the CLI honours as an auth/endpoint override, so
# leaving any of them in place would re-create the same precedence bug:
#   ANTHROPIC_API_KEY    - the measured culprit; org-scoped key.
#   ANTHROPIC_AUTH_TOKEN - the bearer-token equivalent of the same override.
#   ANTHROPIC_BASE_URL   - redirects the CLI at a gateway/proxy that expects
#                          its own credential, which the subscription login
#                          cannot satisfy.
# They are REMOVED, never set to "": an empty string still reads as "a key is
# configured" on some code paths, and subprocess on Windows rejects None.
#
# SCOPE: the spawn only. os.environ is never mutated and the machine-wide
# variable is never touched - RC's coaches legitimately use ANTHROPIC_API_KEY
# for direct Anthropic API calls and must keep seeing it.
#
# FLEET-KIT-v1 (MAIN order 2026-10-03): the strip now lives in the fleet kit
# (`fleet_headless.child_env`, which removes all three plus the
# CLAUDE_CODE_USE_* provider switches and sets the routed proxy URL). RC's own
# copy (`_SPAWN_ENV_STRIP` / `_build_spawn_env`) was deleted with the move;
# tests/test_supervisor_ephemeral_auth_env.py still pins the property on the
# env the child actually receives.


# Auth failure signatures, matched against the child's combined output.
#
# Without this a dead spawn yields a bare "claude exit 1" and the next person
# spends a session rediscovering the cause - which is exactly what happened
# over seven weekly failures. The needle is a fixed substring and the emitted
# cause is a CONSTANT string, so nothing derived from child output is ever
# interpolated into the message; the existing _redact_secrets calls on the
# real stdout/stderr are left exactly as they were.
_AUTH_FAILURE_SIGNATURES: tuple[tuple[str, str], ...] = (
    (
        "not scoped to a workspace",
        "the spawn presented an org-scoped API key where a workspace-scoped "
        "credential was required - an ANTHROPIC_* auth override reached the "
        "`claude` child instead of this host's subscription login",
    ),
    (
        "connectors are disabled because anthropic_api_key",
        "an ANTHROPIC_* auth source is overriding the Claude subscription "
        "login inside the spawned CLI - it must be stripped from the spawn "
        "environment",
    ),
    (
        "oauth session expired",
        "the Claude subscription OAuth session on this host is expired and "
        "could not be refreshed - the spawn environment is correct but there "
        "is no usable subscription credential; re-login with the `claude` CLI "
        "interactively on this machine",
    ),
)


def _classify_auth_failure(*streams: str) -> str | None:
    """Name the auth cause behind a failed spawn, or None if it is not one.

    Takes the child's raw stdout/stderr and returns one of the constant
    strings above. The child text itself is never returned or embedded.
    """
    haystack = " ".join(s for s in streams if isinstance(s, str)).lower()
    if not haystack:
        return None
    for needle, cause in _AUTH_FAILURE_SIGNATURES:
        if needle in haystack:
            return cause
    return None


def prune_task_logs(log_root: Path = LOG_ROOT,
                    max_age_days: float = TASK_LOG_MAX_AGE_DAYS) -> int:
    """Delete ``task-*.log`` files older than the age cap; return the count.

    Retention for the per-task spawn logs only (item 398): periodic-audit
    ephemeral spawns write ~235/day and the dir accreted 1848 files with no
    cap. Rollup ``agent<N>.log`` / supervisor logs are never touched. A file
    that cannot be deleted (held open by a live spawn) is skipped silently -
    the next prune gets it.

    Raises ValueError on a non-positive age cap (RM-161). The cutoff is
    ``now - max_age_days * 86400``, so at ``max_age_days <= 0`` it sits at or
    after now and every file the glob matches is older than it: the knob that
    bounds the corpus would erase it. The check runs BEFORE any filesystem
    work so a bad policy cannot be masked by the missing-directory early
    return. Same defect and same remedy as
    ``core/log_retention._validate_policy`` (LEDGER 1200).
    """
    if max_age_days <= 0:
        raise ValueError(
            f"max_age_days must be > 0, got {max_age_days!r} - a cutoff at or "
            "after now makes every task log older than it, so the retention "
            "cap would delete the whole corpus instead of bounding it"
        )
    if not log_root.is_dir():
        return 0
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for p in log_root.glob("task-*.log"):
        try:
            if p.stat().st_mtime < cutoff:
                p.unlink()
                removed += 1
        except OSError:
            continue
    return removed


# Module attr so tests can monkeypatch it (L-03). None = derive from
# _PROJECT_ROOT at call time (tests that patch _PROJECT_ROOT rely on that).
AGENT6_REPORTS_DIR: Path | None = None
_SAFE_ID = re.compile(r"[^A-Za-z0-9_.-]")


def _safe_task_id(task_id: object) -> str:
    """The task id as a file-name fragment: portable characters only, at most
    64 of them (S144-T-809).

    A scheduler id (``t-<12 hex>``) comes back byte-identical, so existing
    task-<id>.log names do not move. Anything else - a path separator, a
    ``..``, a ``:`` (an NTFS alternate data stream) - becomes ``_``, so the
    file built from it always lands directly in its directory.
    """
    return _SAFE_ID.sub("_", str(task_id))[:64] or "unknown"


def _one_line(value: object) -> str:
    """A caller-supplied value rendered for one log row or stub line
    (S144-T-810): control characters escaped as ``\\xHH`` by
    ``core.log_scrub.scrub_controls``, so a CR / LF in a task id or an op
    filed over HTTP can never start a row the supervisor did not write."""
    return scrub_controls(str(value))


def _stream_text(stream: object) -> str:
    """A child stream as text (S144-T-814): None (nothing captured) is "",
    bytes are decoded with replacement, so the result paths below never
    raise TypeError on what the launch handed back."""
    if stream is None:
        return ""
    if isinstance(stream, bytes):
        return stream.decode("utf-8", "replace")
    return str(stream)


class _OverrideRejectedError(ValueError):
    """A payload spawn override that is refused before any spawn."""

    def __init__(self, key: str, reason: str) -> None:
        super().__init__(f"payload field {key} {reason}")


def _positive_number(payload: dict, key: str, default: float, cap: float) -> float:
    """``payload[key]`` as a finite number in (0, cap]; ``default`` when the
    key is absent or null (S144-T-811).

    Accepted: an int, a float or a numeric string (``"3"`` worked before and
    still does). Refused: a bool (``True`` read as 1), NaN and Infinity (the
    stdlib json parser accepts both literals), zero, negatives, anything
    above ``cap``, and every other type. The value itself is never echoed:
    it is caller text.
    """
    raw = payload.get(key)
    if raw is None:
        return float(default)
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        raise _OverrideRejectedError(key, f"must be a number, got {type(raw).__name__}")
    try:
        value = float(raw)
    except (ValueError, OverflowError):
        raise _OverrideRejectedError(key, "is not a finite number") from None
    if not math.isfinite(value) or value <= 0 or value > cap:
        raise _OverrideRejectedError(key, f"must be finite, above 0 and at most {cap:g}")
    return value


def _spawn_timeout(payload: dict) -> int:
    """Return the task's spawn time limit in whole seconds."""
    timeout = int(_positive_number(payload, "spawn_timeout_sec",
                                   DEFAULT_SPAWN_TIMEOUT_SEC, MAX_SPAWN_TIMEOUT_SEC))
    if timeout < 1:
        raise _OverrideRejectedError("spawn_timeout_sec", "must be at least 1 second")
    return timeout


def reconcile_after_s(task: QueueTask) -> float:
    """Return the age at which a task that is still in_progress counts as lost."""
    try:
        return _spawn_timeout(task.payload) + RECONCILE_MARGIN_S
    except _OverrideRejectedError:
        return 0.0  # it is refused before any spawn, so it has no limit of its own


def _additional_dirs(payload: dict) -> list[str]:
    """``payload["additional_dirs"]`` as the ``--add-dir`` values (S144-T-812).

    Absent, null or an empty list / tuple adds nothing. Otherwise it must be
    a list (or tuple) of non-blank strings: a bare string used to be
    iterated one CHARACTER per ``--add-dir``, and an entry starting with
    ``-`` rode the argv as a flag. An entry with a control character is
    refused too - it is never a real directory name.
    """
    raw = payload.get("additional_dirs")
    if raw is None or (isinstance(raw, (list, tuple)) and not raw):
        return []
    if not isinstance(raw, (list, tuple)):
        raise _OverrideRejectedError("additional_dirs",
                                f"must be a list of directory strings, got {type(raw).__name__}")
    dirs: list[str] = []
    for item in raw:
        if (not isinstance(item, str) or not item.strip() or item.startswith("-")
                or scrub_controls(item) != item):
            raise _OverrideRejectedError(
                "additional_dirs",
                "entries must be non-blank directory strings that do not start "
                "with '-' and carry no control character")
        dirs.append(item)
    return dirs


def _write_agent6_failure_stub(
    task_id: str,
    op: str,
    payload: dict,
    exit_code: int,
    sidecar_log: Path,
    started_ts: str,
) -> None:
    """Write a minimal .md stub under agents/agent6_auditor/reports/ so that
    audit failures leave a visible artifact even when stderr is empty."""
    reports_dir = AGENT6_REPORTS_DIR or (
        _PROJECT_ROOT / "agents" / "agent6_auditor" / "reports")
    try:
        reports_dir.mkdir(parents=True, exist_ok=True)
        ts_file = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
        completed_ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        safe_id = _safe_task_id(task_id)
        stub_path = reports_dir / f"{ts_file}-FAILED-{safe_id}.md"
        # S144-T-810: every caller-supplied field is one line, so a newline
        # in an op or a filed_at cannot add a "- exit_code: 0" of its own.
        lines = [
            f"# Agent 6 audit FAILED - {_one_line(task_id)}",
            "",
            f"- task_id: `{_one_line(task_id)}`",
            f"- op: `{_one_line(op)}`",
            f"- exit_code: {exit_code}",
            f"- dispatched_at: {_one_line(payload.get('filed_at', 'unknown'))}",
            f"- started_at: {_one_line(started_ts)}",
            f"- completed_at: {completed_ts}",
            f"- sidecar_log: `{_one_line(sidecar_log)}`",
            "",
            "No report artifact was written. Check the sidecar log for stdout/stderr.",
        ]
        atomic_write_text(stub_path, "\n".join(lines))
    except OSError as e:
        log.warning("agent6 failure stub write failed: %s", e)


def _format_task_prompt(agent: str, task_id: str, op: str, payload: dict) -> str:
    """Build the user prompt the ephemeral claude session will see.

    The task id and op are one line each (S144-T-810), so an op filed with a
    newline cannot open a markdown section of its own; a payload value json
    cannot encode is rendered with ``str`` (S144-T-815, the same
    ``default=str`` the deterministic dispatch log uses) instead of raising.
    """
    lines = [
        f"# Task dispatch - agent{agent}",
        "",
        f"- Task id: `{_one_line(task_id)}`",
        f"- Operation: `{_one_line(op)}`",
        f"- Dispatched by: Agent 1 (scheduler) on {_iso_now()}",
        "",
        "## Payload",
        "",
        "```json",
        json.dumps(payload, indent=2, default=str),
        "```",
        "",
        "## Instructions",
        "",
        "You are running as an ephemeral session under the Amberstone",
        "Phase 3 framework. Your charter is in the system prompt above.",
        "Complete the task, then exit. Write any report artifacts the",
        "charter requires. Your final stdout message will be captured as",
        "the task result in `agents/state/task_queue.jsonl`.",
    ]
    return "\n".join(lines)


def spawn_ephemeral_llm(agent: str, task_id: str, op: str, payload: dict) -> dict:
    """Spawn a real ``claude`` subprocess for the given agent + task.

    Invocation: ONLY through ``ops.loop.fleet_route.spawn`` (the fleet kit),
    which owns ``-p``, the model + effort pick, ``--output-format json``,
    ``--no-session-persistence``, the lean MCP / settings flags and the
    child's environment. RC adds only ``--dangerously-skip-permissions``,
    ``--max-budget-usd <budget>``, ``--append-system-prompt <charter>`` and
    one ``--add-dir`` per ``additional_dirs`` entry; the task prompt rides
    stdin beside the short argv instruction ``EPHEMERAL_ARGV_PROMPT``.

    The child's combined output is captured, redacted and written to
    ``task-<safe id>.log``; ``agent<N>.log`` gets one SPAWN row and one
    OK / FAIL / TIMEOUT / REFUSED / REJECTED row per call. On exit code 0
    stdout is parsed as JSON (raw text on a parse failure); any other exit
    code raises ``EphemeralSpawnFailed``, which the dispatch loop translates
    into ``Scheduler.fail()``.

    The kit's ``fleet_headless.child_env`` strips the ANTHROPIC_* auth
    overrides from the child, so the spawn rides this host's Claude
    subscription login rather than the machine-wide org-scoped API key. A
    failure carrying a known auth signature is named in the log and in the
    exception text (``_classify_auth_failure``).

    Payload overrides, each refused before any spawn when malformed
    (S144-T-811 / -812):
      - ``spawn_budget_usd``: number in (0, MAX_SPAWN_BUDGET_USD]
        (default DEFAULT_SPAWN_BUDGET_USD)
      - ``spawn_timeout_sec``: number of seconds in [1, MAX_SPAWN_TIMEOUT_SEC],
        truncated to int (default DEFAULT_SPAWN_TIMEOUT_SEC)
      - ``additional_dirs``: list[str] of extra ``--add-dir`` values
    """
    log_path = LOG_ROOT / f"agent{agent}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    prune_task_logs()
    # S144-T-809: the id is a file-name fragment only after _safe_task_id;
    # the raw id once wrote task-../../x.log outside LOG_ROOT.
    per_task_log = LOG_ROOT / f"task-{_safe_task_id(task_id)}.log"
    tid = _one_line(task_id)
    op_line = _one_line(op)

    model = AGENT_MODELS.get(agent)
    if model is None:
        raise EphemeralStubNotWired(f"no model mapping for agent{agent}")

    # Locate the claude CLI - fall back to EphemeralStubNotWired so the
    # dispatcher reports a clean failure rather than a shell error.
    claude_bin = shutil.which(CLAUDE_CLI)
    if claude_bin is None:
        raise EphemeralStubNotWired(
            f"`{CLAUDE_CLI}` not found on PATH - install Claude Code CLI "
            f"or ensure it's on the supervisor's PATH"
        )

    # Load charter. AUDIT P-audit3-m01 (2026-04-22): if the agent has a
    # declared charter path but the file is missing or unreadable, FAIL
    # LOUDLY instead of dispatching without - missing-charter spawns
    # silently widen authority and burn budget with no scope constraint.
    charter = ""
    charter_path = AGENT_CHARTERS.get(agent)
    if charter_path is not None:
        if not charter_path.exists():
            raise EphemeralStubNotWired(
                f"charter missing for agent{agent} at {charter_path}"
            )
        try:
            charter = charter_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as e:
            # S144-T-813: a charter that is not UTF-8 is unreadable too.
            raise EphemeralStubNotWired(
                f"charter unreadable for agent{agent} at {charter_path}: {e}"
            ) from e
        if not charter.strip():
            raise EphemeralStubNotWired(
                f"charter empty for agent{agent} at {charter_path}"
            )

    # S144-T-811 / -812: the overrides are caller data (POST /api/file-task
    # passes the payload through), so each is validated before anything is
    # spawned; a malformed one is one REJECTED row and EphemeralSpawnFailed.
    try:
        budget = _positive_number(payload, "spawn_budget_usd",
                                  DEFAULT_SPAWN_BUDGET_USD, MAX_SPAWN_BUDGET_USD)
        timeout = _spawn_timeout(payload)
        add_dirs = _additional_dirs(payload)
    except _OverrideRejectedError as e:
        append_agent_log(
            log_path,
            f"{_iso_now()} REJECTED agent={agent} task={tid} op={op_line} {e}\n",
        )
        raise EphemeralSpawnFailed(
            f"task {tid}: {e} - refused before any spawn"
        ) from None

    user_prompt = _format_task_prompt(agent, task_id, op, payload)

    # Argument construction: the task prompt is multi-line and quote-heavy,
    # so it rides stdin, never the command line. FLEET-KIT-v1: the kit owns
    # `-p`, the model + effort pick, `--output-format json`,
    # `--no-session-persistence` and the lean MCP/settings flags; RC adds only
    # its own flags below. The kit picks opus when the work writes code and
    # sonnet otherwise, so the per-agent model maps to writes_code (an opus
    # agent is a code-writing agent) and the exact pin is no longer passed.
    extra: list[str] = [
        "--dangerously-skip-permissions",
        "--max-budget-usd", f"{budget:.2f}",
    ]
    if charter:
        extra.extend(["--append-system-prompt", charter])
    for extra_dir in add_dirs:
        extra.extend(["--add-dir", extra_dir])
    writes_code = "opus" in model.lower()

    stamp = _iso_now()
    # S144-Q-123: every agent<N>.log row goes through the capped writer.
    # S144-T-810: task id and op enter every row as tid / op_line (one line).
    append_agent_log(
        log_path,
        f"{stamp} SPAWN agent={agent} task={tid} op={op_line} "
        f"model={model} budget_usd={budget:.2f} timeout_sec={timeout} "
        f"charter_bytes={len(charter)} prompt_bytes={len(user_prompt)}\n",
    )

    # Spawn - FLEET-KIT-v1 (MAIN order 2026-10-03): ONLY through the fleet
    # kit, which owns the proxy route (fail closed via ops/loop/headless_env.py
    # - refused means no spawn, never a direct `claude`), the auth-override
    # strip, the run budget, the hidden console and the usage/status files.
    # bare=False: the agents commit, and the commit floors live in hooks.
    from ops.loop import fleet_route
    t0 = time.time()
    try:
        _line, proc = fleet_route.spawn(
            EPHEMERAL_ARGV_PROMPT,
            caller="supervisor_ephemeral",
            note=f"agent{agent}-{op}",
            writes_code=writes_code,
            bare=False,
            extra=extra,
            stdin=user_prompt,
            cwd=_PROJECT_ROOT,
            timeout=timeout,
        )
    except fleet_route.RouteRefused as e:
        append_agent_log(
            log_path,
            f"{_iso_now()} REFUSED agent={agent} task={tid} "
            f"reason={_one_line(e.reason)}\n",
        )
        raise EphemeralSpawnFailed(
            f"headless route refused for task {tid}: {e.reason}"
        ) from e
    except subprocess.TimeoutExpired as e:
        append_agent_log(
            log_path,
            f"{_iso_now()} TIMEOUT agent={agent} task={tid} after={timeout}s\n",
        )
        raise EphemeralSpawnFailed(
            f"claude subprocess timed out after {timeout}s for task {tid}"
        ) from e

    elapsed = time.time() - t0
    if proc is None:
        raise EphemeralSpawnFailed(f"fleet kit started no process for task {tid}")
    # S144-T-814: a launch that captured nothing hands back None streams.
    stdout = _stream_text(proc.stdout)
    stderr = _stream_text(proc.stderr)

    # Mirror the full exchange into a per-task log file so the report can
    # be inspected without tail-chasing the rolling agent log.
    # AUDIT 2026-04-28 (P-audit4-m03): redact secret-shaped strings before
    # write. An agent that introspects its environment (or a traceback that
    # exposes a key name) would otherwise leak a secret into a file on disk
    # readable by anyone with shell access.
    # 2026-09-29: ANTHROPIC_API_KEY no longer reaches the spawn env
    # (since FLEET-KIT-v1 the kit's fleet_headless.child_env strips it), but
    # this redaction is NOT thereby obsolete and must
    # not be weakened - the child can still surface a key by reading
    # API-Key-Claude.txt, a .env, or any other credential in the tree.
    # Name the auth cause (if any) from the RAW child output. Only the
    # constant cause string is kept; the child text is not carried over.
    auth_cause = None
    if proc.returncode != 0:
        auth_cause = _classify_auth_failure(stdout, stderr)
    auth_line = f"auth_cause: {auth_cause}\n" if auth_cause else ""

    try:
        per_task_log.write_text(
            f"=== task {tid} agent{agent} op={op_line} ===\n"
            f"cmd-length: {sum(len(str(a)) for a in (proc.args or []))} chars\n"
            f"{auth_line}"
            f"model: {model}\n"
            f"budget_usd: {budget:.2f}\n"
            f"timeout_sec: {timeout}\n"
            f"elapsed_sec: {elapsed:.1f}\n"
            f"exit_code: {proc.returncode}\n\n"
            f"--- stdout ---\n{_redact_secrets(stdout)}\n\n"
            f"--- stderr ---\n{_redact_secrets(stderr)}\n",
            encoding="utf-8", newline="\n",
        )
    except OSError as e:
        log.warning("per-task log write failed: %s", e)

    if proc.returncode != 0:
        fail_rows = (
            f"{_iso_now()} FAIL agent={agent} task={tid} exit={proc.returncode} "
            f"stderr={_redact_secrets(stderr[:200])!r}\n"
        )
        if auth_cause:
            fail_rows += (
                f"{_iso_now()} AUTH-CAUSE agent={agent} task={tid} "
                f"{auth_cause}\n"
            )
        append_agent_log(log_path, fail_rows)
        if auth_cause:
            log.error("ephemeral spawn auth failure (task %s): %s", tid, auth_cause)
        if agent == "6":
            _write_agent6_failure_stub(task_id, op, payload, proc.returncode, per_task_log, stamp)
        # The exception text no longer reaches a reply: since RM-853 the
        # dispatcher (supervisor.py _dispatch_loop) stores the fixed
        # TASK_FAILED_ERROR line as the task's ``last_error``, and the
        # /api/task/<id> reply maps every stored value through
        # ``public_last_error``. The dispatcher still LOGS this text (and
        # its traceback), control-character scrubbed only, and stderr can
        # carry an ANTHROPIC_API_KEY echo or a secret-shaped traceback
        # fragment (same threat the per-task log redaction guards), so the
        # embedded stderr is redacted here too.
        # The AUTH-CAUSE suffix is appended, not substituted, so the message
        # PREFIX shape ("claude exit N for task T: ...") is preserved for the
        # dispatcher and for the existing callers that assert on it.
        suffix = f" | AUTH-CAUSE: {auth_cause}" if auth_cause else ""
        raise EphemeralSpawnFailed(
            f"claude exit {proc.returncode} for task {tid}: "
            f"{_redact_secrets(stderr.strip()[:400])}{suffix}"
        )

    # Parse the JSON envelope. Fall back to raw stdout if parse fails -
    # better to surface whatever the model returned than claim failure.
    result: Any
    try:
        result = json.loads(stdout)
    except (ValueError, RecursionError):  # too deep or too many digits too (S144-P-1369)
        result = {"raw_stdout": stdout.strip()}

    append_agent_log(
        log_path,
        f"{_iso_now()} OK agent={agent} task={tid} elapsed={elapsed:.1f}s "
        f"stdout_bytes={len(stdout)}\n",
    )

    return {
        "ok": True,
        "substrate": "ephemeral_claude_cli",
        "model": model,
        "exit_code": 0,
        "elapsed_sec": round(elapsed, 2),
        "result": result,
        "task_log": str(per_task_log),
    }
