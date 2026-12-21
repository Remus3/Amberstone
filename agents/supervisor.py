"""Phase 3 supervisor - the single process that owns everything on Legion-PC.

Per S10 responsibilities:

  * Start the WS relay server on BIND_HOST:8891 (loopback by default, RM-231).
  * Start the web UI HTTP server on BIND_HOST:8890 (serves ``web/``).
  * Run the async event loop for Agents 0, 1, 3 (pure Python).
  * Spawn ephemeral ``claude`` sessions on Agent 1 dispatches for 2/4/5/6.
  * Maintain a warm Agent 7 session during play windows (stub - warm
    lifecycle hooks are scaffolded here and will be filled by the
    user-context build session).
  * Heartbeat to ``agents/state/lockfile`` every 5 seconds.
  * Cross-machine dispatch is retired (ADR-011, d026): no startup cmdkey
    probe; agent2 push ops are refused unconditionally.
  * Graceful shutdown on SIGTERM / SIGBREAK.

The process also acquires a PID lock against ``agents/state/lockfile`` -
duplicate launches abort cleanly (matching the PID-lock pattern of
``ops/rc_supervisor.py``).

This skeleton is intentionally MVP:
  * Ephemeral LLM dispatch is implemented as a subprocess stub that writes
    a ``spawn_claude_<agent>_<task>.log`` file under ``logs/agents/``. The
    charter prompts that each agent gets invoked with are filled in by
    each agent's own build session (they aren't part of this setup task).
  * Deterministic agents (0, 1, 3) run in-process; agents 2/4/5/6 spawn
    subprocess; agent 7 warm-session plumbing is stubbed.

Standalone run:
  python -m agents.supervisor
"""

# -------------------------------------------------------------------------
# s243 behavior-preserving split (AUTONOMOUS_AUDIT 4.C). This module is now
# a thin FACADE. The implementation was extracted byte-verbatim into three
# siblings; this file keeps `Supervisor` + the `_run`/`main` entry point
# (so `python -m agents.supervisor` and the test monkeypatch contract are
# unchanged) and re-exports the full surface so every caller/test importing
# `agents.supervisor.<name>` keeps working with zero edits:
#   * agents/_supervisor_common.py     - constants, leaf helpers, `log`
#   * agents/_supervisor_ephemeral.py  - ephemeral claude dispatch
#   * agents/_supervisor_http.py       - _QuietHandler / _WebServer / start_web_server
# `Supervisor` MUST stay defined here: tests patch
# `agents.supervisor.{IDLE_ANALYZE_SEC,WARM_UI_*}` and reassign
# `sup_mod.{_PROJECT_ROOT,LOG_ROOT}`, all read by Supervisor methods - the
# patch only reaches them while the class resolves THIS module's globals.
# The import block below keeps `shutil` and `subprocess` (named in `__all__`)
# so `agents.supervisor.shutil`/`.subprocess` resolve for
# `test_supervisor_stub`'s patches. The imports nothing patched, read or
# re-exported were dropped (RM-1408, ratchet
# tests/test_unused_import_ratchet_s144p108.py). Do not drop those two.
# -------------------------------------------------------------------------

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import logging.handlers
import math
import os
import shutil
import signal
import socketserver
import subprocess
import threading
import time
import traceback
from typing import TYPE_CHECKING, Any

from core.log_scrub import install_handler_redaction as _install_handler_redaction
from core.log_scrub import scrub_log as _scrub_log_text
from core.polled_json import read_json_dict

from agents.agent0_gatekeeper.evaluator import Evaluator
from agents.agent1_lead.scheduler import Scheduler
from agents.agent2_backend.db_schema import init_all as init_all_dbs
from lib.modes import verify_modes as _verify_modes
from agents.agent2_backend.db_migrate_kda import ensure_all as _ensure_kda_columns_all
from agents.agent2_backend.file_ingest import FileIngest
from agents.agent2_backend.ws_server import WSServer
from agents.agent7_context.warm_session import (
    WarmAgent7Session,
    WarmSessionError,
    warm_spawn_factory,
)


from agents._supervisor_common import (
    AGENT_CHARTERS,
    AGENT_MODELS,
    BIND_HOST,
    CLAUDE_CLI,
    DEFAULT_SPAWN_BUDGET_USD,
    DEFAULT_SPAWN_TIMEOUT_SEC,
    DETERMINISTIC_OPS,
    EXPECTED_DECISIONS_VERSION,
    HEARTBEAT_INTERVAL,
    IDLE_ANALYZE_SEC,
    LOCKFILE,
    LOG_ROOT,
    STATE_DIR,
    WARM_UI_CHECK_INTERVAL_SEC,
    WARM_UI_CLOSE_GRACE_SEC,
    WEB_PORT,
    WEB_ROOT,
    WS_PORT,
    _RECONCILE_INTERVAL_S,
    _RECONCILE_STALE_S,
    _GATE_LIMBO_STALE_S,
    _DETERMINISTIC_HANDLED_OPS,
    _DETERMINISTIC_RECORDKEEPING_OPS,
    _PROJECT_ROOT,
    _SECRET_PATTERNS,
    _STARTED_AT,
    _build_logger,
    _install_rc_log_tee,
    _iso_now,
    _pid_alive,
    _port_available,
    _redact_secrets,
    _sentinel_path,
    _verify_decisions_version,
    acquire_lock,
    append_agent_log,
    log,
    refresh_lock,
    release_lock_files,
    release_lock_ownership,
)
from agents._supervisor_ephemeral import (
    EphemeralSpawnFailed,
    EphemeralStubNotWired,
    _format_task_prompt,
    reconcile_after_s,
    spawn_ephemeral_llm,
)
from agents._supervisor_http import _QuietHandler, _WebServer, start_web_server
from agents._supervisor_http import TASK_FAILED_ERROR

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable, Generator

__all__ = [
    "AGENT_CHARTERS",
    "AGENT_MODELS",
    "CLAUDE_CLI",
    "DEFAULT_SPAWN_BUDGET_USD",
    "DEFAULT_SPAWN_TIMEOUT_SEC",
    "DETERMINISTIC_OPS",
    "EXPECTED_DECISIONS_VERSION",
    "HEARTBEAT_INTERVAL",
    "IDLE_ANALYZE_SEC",
    "LOCKFILE",
    "LOG_ROOT",
    "STATE_DIR",
    "WARM_UI_CHECK_INTERVAL_SEC",
    "WARM_UI_CLOSE_GRACE_SEC",
    "WEB_PORT",
    "WEB_ROOT",
    "WS_PORT",
    "_DETERMINISTIC_HANDLED_OPS",
    "_DETERMINISTIC_RECORDKEEPING_OPS",
    "_GATE_LIMBO_STALE_S",
    "_PROJECT_ROOT",
    "_RECONCILE_INTERVAL_S",
    "_RECONCILE_STALE_S",
    "_SECRET_PATTERNS",
    "_STARTED_AT",
    "EphemeralSpawnFailed",
    "EphemeralStubNotWired",
    "Supervisor",
    "_QuietHandler",
    "_WebServer",
    "_build_logger",
    "_format_task_prompt",
    "_install_rc_log_tee",
    "_iso_now",
    "_pid_alive",
    "_port_available",
    "_redact_secrets",
    "_run",
    "_sentinel_path",
    "_should_emit_game_summary",
    "_verify_decisions_version",
    "acquire_lock",
    "log",
    "main",
    "refresh_lock",
    "release_lock_files",
    "release_lock_ownership",
    "shutil",
    "spawn_ephemeral_llm",
    "start_web_server",
    "subprocess",
]


_UNKNOWN_CHAMPION = ("", "Unknown", None)


#: RM-259: with no usable match length, a rating file older than this is
#: treated as belonging to a previous game. Ratings are written at game end,
#: immediately before the post-game transition that files the summary.
_RATING_FRESH_MAX_AGE_S = 15 * 60
#: Slack under the derived match start (clock skew, end-screen delay).
_RATING_START_SLACK_S = 120

# Wait after Scheduler.next_ready() raised, in seconds (S144-P-1371).
NEXT_READY_RETRY_S = 5.0


def _rating_file_is_current(path, game_time_s, *, now: float | None = None) -> bool:
    """True when ``path``'s mtime is not older than the match being
    summarised (RM-259). An unreadable mtime is NOT current."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return False
    now = time.time() if now is None else now
    try:
        gts = float(game_time_s)
    except (TypeError, ValueError, OverflowError):
        gts = 0.0
    if math.isfinite(gts) and gts > 0:
        # Known match length: anything written before the match started
        # belongs to an earlier game.
        floor = now - gts - _RATING_START_SLACK_S
    else:
        floor = now - _RATING_FRESH_MAX_AGE_S
    return mtime >= floor


def _should_emit_game_summary(payload: dict[str, Any]) -> bool:
    """False when the ingester is GUARANTEED to refuse this summary.

    Measured 2026-07-28 over ``agents/state/task_queue.jsonl``: of 583
    filed ``game-summary`` rows, 91 came back ``unknown game_mode`` and
    79 ``missing champion`` - 170 rows (29 pct) that round-tripped the
    scheduler only to hit a hardcoded early return in
    ``agents.agent2_backend.game_ingest.ingest_game_summary`` (its two
    early returns). Both refusals are decidable from the payload alone, so decide them here.

    Checked in the INGESTER'S order so the logged reason matches the one
    ingest would have recorded. ``_select_mode_db`` stays the single
    source of truth for the mode mapping - do not mirror the KIWI->aram
    table on this side. Ingest-side refusal remains the belt-and-braces
    net; this only stops the pointless enqueue.
    """
    try:
        from agents.agent2_backend.game_ingest import _select_mode_db
    except ImportError as e:
        # Precheck unavailable is not a reason to drop a summary - the
        # ingester still gets to refuse it.
        log.debug("game-summary mode-db precheck unavailable: %s", e)
    else:
        game_mode_raw = (payload.get("game_mode")
                         or payload.get("mode_category") or "")
        if _select_mode_db(game_mode_raw) is None:
            log.info("game-summary skip: unknown game_mode=%r (source=%s)",
                     game_mode_raw, payload.get("source"))
            return False
    # The wire payload OMITS champion when the coaching JSON had none;
    # the literal "Unknown" is the ingest-side normalisation of that.
    if payload.get("champion") in _UNKNOWN_CHAMPION:
        log.info("game-summary skip: no champion (source=%s game_mode=%s)",
                 payload.get("source"), payload.get("game_mode"))
        return False
    return True


class Supervisor:
    def __init__(self) -> None:
        self._stop = asyncio.Event()
        self._ws: WSServer | None = None
        self._web: socketserver.TCPServer | None = None
        self._scheduler: Scheduler | None = None
        self._agent0: Evaluator | None = None
        self._file_ingest: FileIngest | None = None
        self._warm_agent7: WarmAgent7Session | None = None
        self._warm_agent7_alive: bool = False
        # Cross-machine dispatch is retired (ADR-011, d026); no remote machine exists.
        self.cross_machine_enabled: bool = False
        # Rolling ring buffer of /api/input latencies (ms). Cap at 20.
        self._input_latencies: list[float] = []
        self._input_latency_lock = threading.Lock()
        # Pending post-game analyzer run (Agent 4 charter idle trigger).
        self._auto_analyze_task: asyncio.Task | None = None
        # Strong references to the loops start() spawns (see start()).
        self._bg_tasks: list[asyncio.Task] = []
        self._auto_analyze_scheduled_at: float | None = None     # monotonic
        self._auto_analyze_running_since: float | None = None    # monotonic
        self._auto_analyze_last_done_at: float | None = None     # monotonic
        self._auto_analyze_last_summary: dict | None = None
        # Tier 3 #15 (2026-05-01): DecisionLoop relocated from RC main
        # process. Daemon thread; started in start(), stopped in stop().
        # Cross-process file locking on data/decisions_pending.json lives
        # in core.decision_detector._decisions_critical_section so the
        # dashboard's record_choice() handler in RC main stays safe.
        self._decision_loop: Any = None

    # ---- startup -----------------------------------------------------
    async def start(self) -> None:
        log.info("supervisor starting (pid=%d)", os.getpid())
        # AUDIT P-audit3-h03: fail closed on decisions-file drift.
        _verify_decisions_version()
        # AUDIT P-audit4-m02: assert PHASE3_MODES still matches db.files.
        _verify_modes()
        init_all_dbs()
        # Round 23 - retro-fit KDA columns on pre-existing DBs. No-op on
        # already-migrated DBs; fast on fresh DBs (columns land via CREATE
        # TABLE in SCHEMA_STATEMENTS, ALTER just sees them present).
        try:
            _ensure_kda_columns_all()
        except Exception as e:  # noqa: BLE001
            log.warning("KDA column migration failed: %s", e)

        # Audit L2: preflight the ports so failure is a clear log line.
        for port, label in ((WEB_PORT, "web"), (WS_PORT, "ws")):
            if not _port_available(BIND_HOST, port):
                raise RuntimeError(
                    f"port {port} ({label}) is already in use - another supervisor? "
                    f"run: `netstat -ano | findstr :{port}` to identify the holder"
                )

        self._agent0 = Evaluator(game_state_probe=self._game_state_probe)
        self._scheduler = Scheduler(agent0_evaluate=self._agent0.evaluate)

        self._ws = WSServer(host=BIND_HOST, port=WS_PORT)
        await self._ws.start()

        # Warm Agent 7 session - lazy, opens on first /api/input call OR
        # file_ingest's client->game transition trigger below.
        self._warm_agent7 = WarmAgent7Session()

        # File-watcher ingest: bridges the existing RC coaching JSONs to
        # the /push stream. (Originally a stopgap until the 2-PC Game-PC
        # Forwarder shipped per S12; that pre-1PC topology is retired -
        # this Legion-local watcher is now the steady-state path, ADR-011.)
        # Charter: warm starts when game begins - hook the mode transition.
        self._file_ingest = FileIngest(
            self._ws,
            on_mode_transition=self._on_mode_transition,
        )
        self._file_ingest.start()

        self._web = start_web_server(WEB_PORT, supervisor=self)

        # One-shot recovery on boot (audit-8 H-02): close any stale
        # IN_PROGRESS envelope from a prior supervisor process that
        # never reached a terminal event. Bounds the leak so the file's
        # last-status-per-task view converges before the dispatch loop
        # picks up fresh work.
        if self._scheduler is not None:
            try:
                reconciled = self._scheduler.reconcile_stale_in_progress(
                    stale_seconds=_RECONCILE_STALE_S,
                    reason="supervisor-restart",
                )
                if reconciled:
                    log.warning(
                        "boot reconciler: closed %d stale in_progress task(s) "
                        "from prior supervisor process: %s",
                        len(reconciled), reconciled[:10],
                    )
            except Exception as e:  # noqa: BLE001
                log.warning("boot reconciler raised: %s", e)

            # Gate-limbo reaper (WP-F5-H02): dead-letter needs_approval /
            # agent0_review / retry_pending envelopes abandoned past the
            # generous 7-day window. Bounds the second state-machine leak
            # (1567 orphaned frozen-gate envelopes) at boot.
            try:
                reaped = self._scheduler.reconcile_stale_gated(
                    stale_seconds=_GATE_LIMBO_STALE_S,
                    reason="supervisor-restart-gate-limbo",
                )
                if reaped:
                    log.warning(
                        "boot gate-limbo reaper: dead-lettered %d abandoned "
                        "gate-limbo task(s): %s",
                        len(reaped), reaped[:10],
                    )
            except Exception as e:  # noqa: BLE001
                log.warning("boot gate-limbo reaper raised: %s", e)

        # Bootstrap tasks. The event loop holds only a weak reference to a
        # task, so each is kept in self._bg_tasks or it can be collected
        # mid-run and its loop silently stops.
        self._bg_tasks.extend((
            asyncio.create_task(self._heartbeat_loop()),
            asyncio.create_task(self._dispatch_loop()),
            asyncio.create_task(self._warm_ui_watchdog()),
            asyncio.create_task(self._task_queue_reconciler_loop()),  # Audit8 H-02
        ))

        # Decision detector loop (T3 #15, 2026-05-01) - relocated from
        # dashboard/server.py. Polls the Live Client relay + vision_state
        # and reconciles data/decisions_pending.json. The dashboard reads
        # pending + writes choices via DecisionStore directly; cross-
        # process file locking serializes the two writers.
        try:
            from core.decision_detector import get_loop as _get_decision_loop
            self._decision_loop = _get_decision_loop()
            self._decision_loop.start_background()
        except Exception as e:  # noqa: BLE001
            log.warning("decision_detector failed to start: %s", e)
            self._decision_loop = None

        log.info("supervisor started: ws=:%d web=:%d xmachine=%s", WS_PORT, WEB_PORT, self.cross_machine_enabled)

    # ---- shutdown ----------------------------------------------------
    async def stop(self) -> None:
        # Shutdown emits log lines while daemon threads (web server,
        # file_ingest, rc.* loggers) may still be tearing down. If the
        # interpreter has begun closing the rotating-handler stream, a
        # racing emit otherwise sprays "--- Logging error ---" tracebacks
        # via Handler.handleError. Suppress logging-internal errors for the
        # drain and restore on the way out (mirrors core/resource_manager
        # shutdown - cycle-5 raiseExceptions class).
        _prev_raise = logging.raiseExceptions
        logging.raiseExceptions = False
        try:
            log.info("supervisor stopping")
            self._stop.set()
            if self._decision_loop is not None:
                try:
                    self._decision_loop.stop()
                except Exception as e:  # noqa: BLE001
                    log.debug("decision_loop.stop() raised: %s", e)
                self._decision_loop = None
            if self._warm_agent7:
                self._warm_agent7.close()
            if self._file_ingest:
                await self._file_ingest.stop()
            if self._ws:
                await self._ws.stop()
            if self._web:
                self._web.shutdown()
                self._web.server_close()
            # Lock metadata + sentinel both go. RM-173: drop ownership FIRST,
            # so a heartbeat still in flight cannot re-arm the sentinel we are
            # about to release on purpose (correct but inert on one event loop
            # - see release_lock_ownership). The path comes from
            # _sentinel_path() rather than a second STATE_DIR-based literal:
            # the two derivations are identical by default but DIVERGE under a
            # LOCKFILE-only relocation, which is exactly the footgun class this
            # row exists to close. S144-Q-132: each file goes only while it
            # carries THIS process's claim (release_lock_files); an unlink by
            # path deleted another supervisor's live claim.
            release_lock_ownership()
            release_lock_files()
            log.info("supervisor stopped")
        finally:
            logging.raiseExceptions = _prev_raise

    # ---- heartbeat ---------------------------------------------------
    async def _heartbeat_loop(self) -> None:
        try:
            while not self._stop.is_set():
                refresh_lock()
                await asyncio.sleep(HEARTBEAT_INTERVAL)
        except asyncio.CancelledError:
            pass

    # ---- warm-session UI-close watchdog ------------------------------
    async def _warm_ui_watchdog(self) -> None:
        """Per Agent 7 charter, warm ends when the UI closes. We grant a
        ``WARM_UI_CLOSE_GRACE_SEC`` grace period after the last /push
        subscriber disconnects - a page reload reconnects within a few
        seconds and the warm conversation context survives that.

        No subscribers + no warm session -> no-op.
        Subscribers present -> keep alive.
        Zero subscribers for more than the grace period -> warm.close().
        """
        zero_since: float | None = None
        try:
            while not self._stop.is_set():
                await asyncio.sleep(WARM_UI_CHECK_INTERVAL_SEC)
                if self._warm_agent7 is None or self._ws is None:
                    continue
                stats = self._warm_agent7.stats()
                if not stats.get("warm"):
                    zero_since = None
                    continue
                if self._ws.push_subscribers > 0:
                    zero_since = None
                    continue
                # Zero subscribers.
                now = time.monotonic()
                if zero_since is None:
                    zero_since = now
                    log.info("warm watchdog: 0 push subscribers - grace timer started")
                elif now - zero_since >= WARM_UI_CLOSE_GRACE_SEC:
                    log.info(
                        "warm watchdog: closing warm session after %ds with no UI subscribers",
                        int(now - zero_since),
                    )
                    self._warm_agent7.close()
                    zero_since = None
        except asyncio.CancelledError:
            pass

    # ---- task-queue reconciler (Audit8 H-02) -------------------------
    async def _task_queue_reconciler_loop(self) -> None:
        """Periodic reconciler: close out IN_PROGRESS task envelopes that
        never received a terminal completed/failed event.

        Audit-8 H-02 surfaced 449 dispatched envelopes that never reached
        a terminal state, leaving the per-task last-event view in a
        permanent leak. Causes include supervisor crashes mid-dispatch,
        ephemeral LLM sessions aborted before write-back, and audit cron
        sessions exceeding budget. The reconciler converges the file by
        emitting a ``failed`` event for any envelope older than 30 min, or
        older than its own spawn time limit when that is longer.

        Cadence + threshold imported from `_supervisor_common`:
        ``_RECONCILE_INTERVAL_S`` (5 min) + ``_RECONCILE_STALE_S`` (30 min).
        Both bound the scan generously so long-running LLM tasks that
        legitimately stay in_progress are not falsely reaped.

        Fault-tolerant: any per-iteration exception is logged + swallowed
        so the loop never dies. Stop signal honored on the next sleep
        boundary.
        """
        try:
            # First scan happens after the interval, not immediately - the
            # one-shot boot reconciler in start() already handled the
            # cold-start backlog.
            while not self._stop.is_set():
                await asyncio.sleep(_RECONCILE_INTERVAL_S)
                if self._scheduler is None:
                    continue
                try:
                    reconciled = self._scheduler.reconcile_stale_in_progress(
                        stale_seconds=_RECONCILE_STALE_S,
                        stale_after=reconcile_after_s,
                    )
                except Exception as e:  # noqa: BLE001
                    log.warning(
                        "task-queue reconciler: scan raised: %s", e,
                    )
                    continue
                if reconciled:
                    log.warning(
                        "task-queue reconciler: closed %d stale "
                        "in_progress task(s): %s",
                        len(reconciled), reconciled[:10],
                    )
                # WP-F5-H02: same cadence dead-letters abandoned gate-limbo
                # envelopes (needs_approval / agent0_review / retry_pending).
                try:
                    reaped = self._scheduler.reconcile_stale_gated(
                        stale_seconds=_GATE_LIMBO_STALE_S,
                    )
                except Exception as e:  # noqa: BLE001
                    log.warning(
                        "task-queue reconciler: gate-limbo scan raised: %s", e,
                    )
                    continue
                if reaped:
                    log.warning(
                        "task-queue reconciler: dead-lettered %d abandoned "
                        "gate-limbo task(s): %s",
                        len(reaped), reaped[:10],
                    )
        except asyncio.CancelledError:
            pass

    # ---- dispatch ----------------------------------------------------
    async def _dispatch_loop(self) -> None:
        while not self._stop.is_set():
            try:
                task = self._scheduler.next_ready() if self._scheduler else None
            except Exception as e:  # noqa: BLE001
                log.exception("scheduler.next_ready raised: %s", e)
                # The task is still first in the queue, so the next call can
                # fail the same way. Do not log that twice a second.
                await asyncio.sleep(NEXT_READY_RETRY_S)
                continue

            if task is None:
                await asyncio.sleep(0.5)
                continue

            agent = task.owner_agent
            try:
                # Known deterministic ops bypass the owner-agent ->
                # substrate map so they never accidentally spawn an
                # LLM. Keep this list short and explicit.
                if task.op in DETERMINISTIC_OPS or agent in ("0", "1", "3"):
                    result = await asyncio.to_thread(self._run_deterministic, task)
                elif agent in ("2", "4", "5", "6"):
                    if agent == "2" and "push" in task.op:
                        raise RuntimeError("cross-machine push retired (ADR-011, d026)")
                    result = await asyncio.to_thread(
                        spawn_ephemeral_llm, agent, task.id, task.op, task.payload,
                    )
                elif agent == "7":
                    result = await asyncio.to_thread(self._warm_agent7_handle, task)
                else:
                    raise RuntimeError(f"unknown owner agent: {agent}")
                self._scheduler.complete(task.id, result=result)
            except Exception as e:  # noqa: BLE001
                # RM-853: last_error is persisted to task_queue.jsonl and
                # served by /api/task/<id> (through the :8888 proxy), so it
                # is a fixed line. The cause and its traceback are logged
                # once, scrubbed here (the logger's ScrubFilter, S144-T-2568,
                # is only the backstop).
                log.error("task %s failed: %s: %s | %s",
                          _scrub_log_text(str(task.id)), type(e).__name__,
                          _scrub_log_text(str(e)),
                          _scrub_log_text(traceback.format_exc()))
                self._mark_task_failed(task.id)

    def _mark_task_failed(self, task_id: str) -> None:
        # An error from fail() would end the dispatch loop (S144-P-1370). These
        # are what its log write raises: the disk, or a value JSON cannot hold.
        try:
            self._scheduler.fail(task_id, error=TASK_FAILED_ERROR)
        except (OSError, ValueError, TypeError, RecursionError):
            log.exception("task %s could not be marked failed",
                          _scrub_log_text(str(task_id)))

    # ---- substrate handlers ------------------------------------------
    def _run_deterministic(self, task) -> dict:
        """Dispatch pure-Python (no LLM) tasks to op-specific handlers.

        Logs the dispatch first, then routes by ``task.op``. Unknown
        ops fall through to the logging no-op so the task completes
        without error - this keeps legacy agent0/1/3 tasks working
        while new deterministic ops can register handlers here.
        """
        log_path = LOG_ROOT / f"agent{task.owner_agent}.log"
        # S144-Q-123: through the capped writer, never a plain append.
        append_agent_log(
            log_path,
            f"{_iso_now()} DETERMINISTIC agent={task.owner_agent} "
            f"task={task.id} op={task.op} "
            f"payload={json.dumps(task.payload, default=str)[:400]}\n",
        )

        # Op-specific handlers - grow this registry carefully.
        if task.op == "game-summary":
            from agents.agent2_backend.game_ingest import (
                IngestError, ingest_game_summary,
            )
            try:
                result = ingest_game_summary(task.payload or {})
                return {
                    "dispatched": True,
                    "substrate": "deterministic",
                    "handler": "game_ingest.ingest_game_summary",
                    **result,
                }
            except IngestError as e:
                # Real DB error - surface as task failure.
                raise RuntimeError(f"game-summary ingest failed: {e}") from e

        if task.op == "ui-proposal":
            from agents.agent4_coach_mentor.ui_applier import (
                UIApplyError, apply_ui_proposal,
            )
            try:
                result = apply_ui_proposal(task.payload or {})
                return {
                    "dispatched": True,
                    "substrate": "deterministic",
                    "handler": "ui_applier.apply_ui_proposal",
                    **result,
                }
            except UIApplyError as e:
                raise RuntimeError(f"ui-proposal apply failed: {e}") from e

        # Round 43: strict allowlist. Record-keeping ops intentionally
        # no-op (filing them IS the work). Test-prefixed ops are
        # permitted so pytest doesn't have to register fakes. Anything
        # else is a fabricated op - fail loudly so the user sees WHY.
        if (task.op in _DETERMINISTIC_RECORDKEEPING_OPS
                or task.op.startswith("test-")):
            return {
                "dispatched": True,
                "substrate": "deterministic",
                "noop": True,
                "reason": "record-keeping op - filing is the work",
            }
        raise RuntimeError(
            f"no deterministic handler for op={task.op!r} "
            f"(owner_agent={task.owner_agent}). If Agent 7's LLM fallback "
            f"produced this, re-run with the constrained op vocabulary."
        )

    def _warm_agent7_handle(self, task) -> dict:
        if self._warm_agent7 is None:
            return spawn_ephemeral_llm("7", task.id, task.op, task.payload)
        if not self._warm_agent7_alive:
            log.info("warming agent7 session for task %s", task.id)
            self._warm_agent7_alive = True
        spawn = warm_spawn_factory(self._warm_agent7)
        try:
            return spawn("7", task.id, task.op, task.payload)
        except WarmSessionError as e:
            log.warning("warm send failed, fallback ephemeral: %s", e)
            return spawn_ephemeral_llm("7", task.id, task.op, task.payload)

    def _on_mode_transition(self, prev: str, new: str) -> None:
        """File-ingest callback - fires when ``ops/runtime/health.json.mode``
        transitions between client and game.

        Two actions wired:
          * **game-start** (non-game -> game): prime the warm Agent 7
            session so the user's first /api/input is fast.
          * **game-end** (game -> non-game): schedule an auto-run of the
            analyzer after IDLE_ANALYZE_SEC so adaptation_buckets and
            matchup_modifiers incorporate the most-recent match. Per
            Agent 4 charter: "runs at system idle (not in-game, not in
            champ select)". If another game begins within that window,
            cancel the pending analyze.

        Safe: ping/analyzer failures are logged and swallowed.
        """
        log.info("mode transition: %s -> %s", prev, new)
        new_norm = (new or "").lower()
        prev_norm = (prev or "").lower()

        # game-start: warm prime.
        if (self._warm_agent7 is not None
                and new_norm in ("game", "in_progress")
                and prev_norm not in ("game", "in_progress")):
            try:
                self._warm_agent7.send(
                    "System notice: a new game just started. Reply with the "
                    "token READY and nothing else. Do not use tools.",
                    max_tokens=10,
                )
                log.info("warm session primed on game-start transition")
            except Exception as e:  # noqa: BLE001
                log.debug("warm prime ping failed: %s", e)

        # Champ-select prime - warm before pick phase so mid-draft
        # queries are sub-second. Skip if already warm.
        champ_select_states = ("champ_select", "pregame", "lobby_champ_select")
        if (self._warm_agent7 is not None
                and new_norm in champ_select_states
                and prev_norm not in champ_select_states + ("game", "in_progress")):
            try:
                if not self._warm_agent7.stats().get("warm"):
                    self._warm_agent7.send(
                        "System notice: champ-select in progress. Reply READY only.",
                        max_tokens=10,
                    )
                    log.info("warm session primed on champ-select transition")
                else:
                    log.debug("warm already hot - skipping champ-select prime")
            except Exception as e:  # noqa: BLE001
                log.debug("warm prime ping (champ-select) failed: %s", e)

        # Cancel any pending post-game analyze when another game begins.
        if new_norm in ("game", "in_progress"):
            self._cancel_pending_auto_analyze("game started")
            return

        # game-end: schedule auto-analyze on game->non-game transitions
        # AND file a post-game summary note so the dashboard's activity
        # ticker shows something visible as soon as the match ends.
        if prev_norm in ("game", "in_progress") and new_norm not in ("game", "in_progress"):
            # Kept LOUD but decoupled: the A3 fix makes a rating-locator bug
            # propagate out of _file_post_game_summary instead of silently
            # stripping fields, which is correct - but these two statements were
            # coupled only by order, so an unrelated summary failure would also
            # stop auto-analyze from ever being scheduled. warning + exc_info
            # preserves everything the outer file_ingest guard would have logged.
            try:
                self._file_post_game_summary(prev_norm, new_norm)
            except Exception as e:  # noqa: BLE001 - must not block auto-analyze
                log.warning("post-game summary failed: %s", e, exc_info=True)
            # get_running_loop() is the only loop probe that does not raise for
            # the wrong reason: get_event_loop() raises RuntimeError on 3.14
            # when no loop is set, which made the skip branch below unreachable.
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None
            if loop is None:
                log.debug("no running loop - skipping auto-analyze schedule")
                return
            # Schedule safely via call_soon_threadsafe since file_ingest
            # runs in a background thread of its own.
            try:
                loop.call_soon_threadsafe(self._schedule_auto_analyze)
            except RuntimeError as e:
                log.debug("schedule auto-analyze failed: %s", e)

    def _file_post_game_summary(self, prev: str, new: str) -> None:
        """Capture post-game state from the newest coaching JSON + the
        rating file, file a ``game-summary`` task. Owner agent is 2
        (deterministic backend) so the supervisor's dispatch loop runs
        the in-process ingester rather than spawning an LLM.
        """
        if self._scheduler is None:
            return
        # Read whichever mode coaching file has the most recent mtime -
        # that's the one the just-finished game was using. Source of truth
        # for the file set is dashboard._state_builder.MODE_FILES so this
        # list can't drift from MODE_TO_FILE (ADR-008 pattern). Local
        # import keeps module load order independent of dashboard package.
        try:
            from dashboard._state_builder import MODE_FILES as _MODE_FILES
        except Exception as _imp_exc:  # noqa: BLE001
            log.debug("MODE_FILES import failed; using hardcoded fallback: %s", _imp_exc)
            _MODE_FILES = (
                "data/aram_coaching_data.json",
                "data/arena_coaching_data.json",
                "data/brawl_coaching_data.json",
                "data/tft_coaching_data.json",
                "coaching_data.json",
            )
        candidates = [_PROJECT_ROOT / rel for rel in _MODE_FILES]
        newest = None
        newest_mtime = 0.0
        for p in candidates:
            try:
                m = p.stat().st_mtime
                if m > newest_mtime:
                    newest, newest_mtime = p, m
            except OSError:
                continue
        summary_payload: dict[str, Any] = {
            "prev_mode": prev,
            "new_mode": new,
            "finished_at": _iso_now(),
        }
        if newest is not None:
            # S144-P-1363: a file that cannot be read as an object reads as {}
            # (and is named in the log), so it costs its own fields only.
            data = read_json_dict(newest)
            for k in ("mode", "game_mode", "game_time", "game_time_s",
                      "kda", "hp_pct", "items_display", "item_build",
                      "champion", "augments", "win_pct", "action"):
                if k in data:
                    summary_payload[k] = data[k]
            if data:
                summary_payload["source"] = newest.name

        # Also pull the most recent per-mode rating file for grade + stats.
        # 2026-04-27: switched from the legacy data/ratings/last_game_rating.json
        # (which ignored RC_ACCOUNT_ID namespacing) to the most-recently-
        # modified last_<mode>.json - performance_tracker._latest_rating_file
        # is the authoritative locator.
        # The guard covers ONLY the import it was written for (performance_tracker
        # unavailable = no rating enrichment, not a crashed transition handler).
        # The locator CALL is deliberately hoisted out: a bug inside
        # _latest_rating_file used to be swallowed here, silently stripping
        # rating / label / stats from the filed summary with no signal.
        try:
            from performance_tracker import _latest_rating_file as _lrf  # type: ignore[import]
        except ImportError as e:
            log.debug("rating-file locator import failed: %s", e)
            _lrf = None
        rating_path = _lrf(str(_PROJECT_ROOT)) if _lrf is not None else None
        # RM-259: a failed rating write leaves the PRIOR game's file with its
        # stale mtime, and the locator still picks it - which used to copy a
        # previous game's (possibly another mode's) grade into THIS summary.
        # Refuse a rating file whose mtime predates the match being
        # summarised: the match start when game_time_s is known, else a
        # bounded freshness window (ratings are written at game end, right
        # before this transition fires).
        if rating_path is not None and not _rating_file_is_current(
                rating_path, summary_payload.get("game_time_s")):
            log.warning("post-game summary: rating file %s predates this "
                        "match; not enriching (RM-259)", rating_path.name)
            summary_payload["rating_stale"] = True
            rating_path = None
        if rating_path:
            rating_data = read_json_dict(rating_path)
            for k in ("rating", "label", "stats", "notes", "mode_category"):
                if k in rating_data:
                    summary_payload[k] = rating_data[k]
            # Prefer the rating file's champion if coaching JSON
            # didn't have one - it's more authoritative post-match.
            if "champion" in rating_data and "champion" not in summary_payload:
                summary_payload["champion"] = rating_data["champion"]
            if "game_mode" in rating_data and "game_mode" not in summary_payload:
                summary_payload["game_mode"] = rating_data["game_mode"]

        # M-02: do not enqueue work the ingester will refuse outright.
        if not _should_emit_game_summary(summary_payload):
            return

        try:
            self._scheduler.file_task(
                op="game-summary",
                owner_agent="2",       # deterministic backend ingester
                priority=60,
                categories=[],
                payload=summary_payload,
                user_override=True,    # system-filed
            )
            log.info("post-game summary filed (prev=%s new=%s champ=%s)",
                     prev, new, summary_payload.get("champion", "?"))
        except Exception as e:  # noqa: BLE001
            # Must be >= WARNING: this function exists solely to file the
            # summary, so a DEBUG-only failure makes a permanently broken
            # filing path look identical to the function never running.
            # Matches the reconciler's own warning at :467.
            log.warning("post-game summary filing failed: %s", e)

    # ---- auto-analyze lifecycle --------------------------------------
    def _schedule_auto_analyze(self) -> None:
        """Start a background coroutine that runs the analyzer after the
        charter's 2-min idle window. Idempotent - if one's already
        pending, do nothing (caller may call multiple times as
        transitions fire)."""
        if getattr(self, "_auto_analyze_task", None) and not self._auto_analyze_task.done():
            return
        self._auto_analyze_scheduled_at = time.monotonic()
        self._auto_analyze_task = asyncio.create_task(self._auto_analyze_after_idle())

    def _cancel_pending_auto_analyze(self, reason: str) -> None:
        task = getattr(self, "_auto_analyze_task", None)
        if task is not None and not task.done():
            task.cancel()
            self._auto_analyze_scheduled_at = None
            log.info("auto-analyze cancelled: %s", reason)

    # The analyzer run is not a dispatched task, so it gets its own queue row:
    # the Phase 3 watcher reads the queue file before a stale-code kill. A
    # queue that refuses the write costs the row, not the run.
    def _open_analyzer_row(self) -> str | None:
        scheduler = getattr(self, "_scheduler", None)
        if scheduler is None:
            return None
        try:
            return scheduler.record_running("auto-analyze", "4").id
        except OSError as e:
            log.warning("auto-analyze has no queue row: %s", type(e).__name__)
            return None

    def _close_analyzer_row(
        self, row: str | None, outcome: str, step: asyncio.Future | None = None,
    ) -> None:
        if step is not None and (step.cancelled() or step.exception() is not None):
            outcome = "failed"
        if row is None:
            return
        if outcome == "failed":
            self._mark_task_failed(row)
            return
        try:
            self._scheduler.complete(row, result={"outcome": outcome})
        except OSError as e:
            log.warning("auto-analyze queue row not closed: %s", type(e).__name__)

    @contextlib.contextmanager
    def _analyzer_row(self) -> Generator[Callable[..., Awaitable[dict]], None, None]:
        # Keeps the row open for one run and yields the runner for its steps.
        row = self._open_analyzer_row()
        step: asyncio.Future | None = None
        outcome = "failed"

        async def in_thread(fn: Callable[..., dict], *args: object) -> dict:
            nonlocal step
            step = asyncio.ensure_future(asyncio.to_thread(fn, *args))
            return await asyncio.shield(step)

        try:
            yield in_thread
            outcome = "completed"
        except asyncio.CancelledError:
            outcome = "cancelled"
            raise
        finally:
            if outcome == "cancelled" and step is not None:
                # A cancel ends the wait but not the thread. The row stays
                # open until the thread ends and closes by how it ended.
                step.add_done_callback(
                    lambda ended: self._close_analyzer_row(row, outcome, ended))
            else:
                self._close_analyzer_row(row, outcome)

    async def _auto_analyze_after_idle(self) -> None:
        """Sleep IDLE_ANALYZE_SEC, then reconcile wins and re-run the analyzers.

        The steps, in order:

        1. Reconciles live-phase3 rows against postgame_stats.db to fill
           in NULL wins (postgame collector has had time to populate).
        2. Runs analyze_all so the new win signals flow into buckets /
           matchup modifiers / recency_30d.

        Gets cancelled on a new game start. Any exception is logged -
        analyzer failures never crash the supervisor loop.
        """
        try:
            await asyncio.sleep(IDLE_ANALYZE_SEC)
            log.info("auto-analyze starting (post-game idle)")
            self._auto_analyze_scheduled_at = None
            self._auto_analyze_running_since = time.monotonic()

            with self._analyzer_row() as in_thread:
                self._auto_analyze_last_summary = await self._run_analyzer(in_thread)
        except asyncio.CancelledError:
            log.debug("auto-analyze cancelled during idle wait")
            self._auto_analyze_scheduled_at = None
            raise
        except Exception as e:  # noqa: BLE001
            # RM-838: /api/env serves this summary (through the :8888 proxy)
            # as auto_analyze.last_summary, so it carries a fixed line. The
            # cause and its traceback are logged once, scrubbed here (the
            # logger's ScrubFilter, S144-T-2568, is only the backstop).
            log.error("auto-analyze failed: %s: %s | %s", type(e).__name__,
                      _scrub_log_text(str(e)),
                      _scrub_log_text(traceback.format_exc()))
            self._auto_analyze_last_summary = {"error": "auto-analyze failed - see supervisor log"}
        finally:
            self._auto_analyze_running_since = None
            self._auto_analyze_last_done_at = time.monotonic()

    @staticmethod
    async def _reconcile_wins(in_thread: Callable[..., Awaitable[dict]]) -> int:
        """Fill in missing wins and return how many rows changed. Runs SQL only."""
        from agents.agent2_backend.win_reconcile import reconcile_all

        reconcile_result = await in_thread(reconcile_all)
        total_patched = sum(
            r.get("patched", 0) for r in reconcile_result.values()
            if isinstance(r, dict)
        )
        if total_patched:
            log.info("win reconciler patched %d live row(s)", total_patched)
        return total_patched

    async def _run_analyzer(self, in_thread: Callable[..., Awaitable[dict]]) -> dict[str, Any]:
        """Run the analyzer steps in order and return the run's summary."""
        from agents.agent4_coach_mentor import analyze_all

        # Step 1: reconcile win signals.
        total_patched = await self._reconcile_wins(in_thread)

        # Step 2: analyzer reads the now-reconciled data.
        result = await in_thread(analyze_all)
        total_champs = sum(r.get("champion_buckets", 0) for r in result.values() if isinstance(r, dict))
        total_items = sum(r.get("top_items_total", 0) for r in result.values() if isinstance(r, dict))

        # Step 3: cold-streak detector - autonomously files advisory
        # tasks for champions whose last-10 KDA has tanked. Runs
        # off-thread since it touches SQLite + the cooldown file.
        advisories: dict = {"filed": [], "skipped_cooldown": [], "below_threshold": 0}
        if self._scheduler is not None:
            try:
                from agents.agent4_coach_mentor.cold_streak_detector import detect_and_file
                advisories = await in_thread(detect_and_file, self._scheduler)
                if advisories.get("filed"):
                    log.info(
                        "cold-streak detector filed %d advisory task(s)",
                        len(advisories["filed"]),
                    )
            except Exception as e:  # noqa: BLE001
                log.exception("cold-streak detector failed: %s", e)

        # Step 4: general digest-driven insight detector - catches
        # worst-hour slumps, weak weekdays, bad duration tiers.
        # Skips cold_streak type (already handled above).
        insight_summary: dict = {"filed": [], "skipped_cooldown": []}
        if self._scheduler is not None:
            try:
                from agents.agent4_coach_mentor.insight_detector import (
                    detect_insights_and_file,
                )
                insight_summary = await in_thread(
                    detect_insights_and_file, self._scheduler,
                )
                if insight_summary.get("filed"):
                    log.info(
                        "insight detector filed %d coaching advisory task(s)",
                        len(insight_summary["filed"]),
                    )
            except Exception as e:  # noqa: BLE001
                log.exception("insight detector failed: %s", e)

        # Step 5: auto-dismiss stale advisories - keeps the queue
        # fresh so the user only sees actionable recent signals.
        sweeper_summary: dict = {"dismissed": [], "inspected": 0}
        if self._scheduler is not None:
            try:
                from agents.agent4_coach_mentor.advisory_sweeper import sweep_stale
                sweeper_summary = await in_thread(
                    sweep_stale, self._scheduler,
                )
                if sweeper_summary.get("dismissed"):
                    log.info(
                        "advisory sweeper dismissed %d stale task(s)",
                        len(sweeper_summary["dismissed"]),
                    )
            except Exception as e:  # noqa: BLE001
                log.exception("advisory sweeper failed: %s", e)

        summary = {
            "champion_buckets": total_champs,
            "top_items_total": total_items,
            "modes": list(result.keys()),
            "win_patched": total_patched,
            "advisories_filed": len(advisories.get("filed", [])),
            "insight_advisories_filed": len(insight_summary.get("filed", [])),
            "stale_advisories_dismissed": len(sweeper_summary.get("dismissed", [])),
        }
        log.info("auto-analyze done: %d champion buckets updated", total_champs)
        return summary

    def auto_analyze_stats(self) -> dict:
        """Snapshot for /api/env - captures pending / running / last-run
        state so the dashboard can show "refresh in 1:47" or "refreshing...".
        """
        now = time.monotonic()
        scheduled = self._auto_analyze_scheduled_at
        running = self._auto_analyze_running_since
        done_at = self._auto_analyze_last_done_at

        state = "idle"
        fires_in_sec: float | None = None
        running_sec: float | None = None
        last_run_ago_sec: float | None = None

        if running is not None:
            state = "running"
            running_sec = round(now - running, 1)
        elif scheduled is not None:
            elapsed = now - scheduled
            remaining = IDLE_ANALYZE_SEC - elapsed
            if remaining > 0:
                state = "pending"
                fires_in_sec = round(remaining, 1)
            else:
                # Scheduled but not yet flipped to running - transient.
                state = "pending"
                fires_in_sec = 0.0
        if done_at is not None:
            last_run_ago_sec = round(now - done_at, 1)

        return {
            "state": state,
            "fires_in_sec": fires_in_sec,
            "running_sec": running_sec,
            "last_run_ago_sec": last_run_ago_sec,
            "last_summary": self._auto_analyze_last_summary,
            "idle_threshold_sec": IDLE_ANALYZE_SEC,
        }

    def _game_state_probe(self) -> str:
        # Reads the existing RC app's health file for current mode/state.
        # Only a missing file means no game. A damaged one raises, and the
        # evaluator takes that as an active match (S144-P-1365).
        health = _PROJECT_ROOT / "ops" / "runtime" / "health.json"
        try:
            data = json.loads(health.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return "NONE"
        return str(data.get("game_state") or data.get("mode") or "NONE")

    # ---- public accessors --------------------------------------------
    @property
    def scheduler(self) -> Scheduler:
        assert self._scheduler is not None
        return self._scheduler

    @property
    def warm_agent7(self) -> WarmAgent7Session | None:
        return self._warm_agent7

    # ---- input latency rollup ----------------------------------------
    def record_input_latency(self, elapsed_ms: float) -> None:
        with self._input_latency_lock:
            self._input_latencies.append(float(elapsed_ms))
            if len(self._input_latencies) > 20:
                self._input_latencies = self._input_latencies[-20:]

    def input_latency_stats(self) -> dict:
        with self._input_latency_lock:
            buf = list(self._input_latencies)
        if not buf:
            return {"n": 0, "avg_ms": None, "min_ms": None, "max_ms": None, "p95_ms": None}
        avg = sum(buf) / len(buf)
        p95_idx = max(0, round(0.95 * (len(buf) - 1)))
        p95 = sorted(buf)[p95_idx]
        return {
            "n": len(buf),
            "avg_ms": round(avg, 1),
            "min_ms": round(min(buf), 1),
            "max_ms": round(max(buf), 1),
            "p95_ms": round(p95, 1),
        }


# -------- entry point -------------------------------------------------

async def _run() -> int:
    if not acquire_lock():
        return 2
    sup = Supervisor()
    loop = asyncio.get_running_loop()
    stop_evt = asyncio.Event()

    def _handle_signal(*_a: Any) -> None:
        loop.call_soon_threadsafe(stop_evt.set)

    for sig_name in ("SIGINT", "SIGTERM", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        # No signal handlers is a supported mode: Windows' loop raises
        # NotImplementedError, and on Unix a loop OFF the main thread raises
        # RuntimeError (asyncio wraps set_wakeup_fd's ValueError / OSError;
        # a documented add_signal_handler failure). This suppress covers ONLY
        # add_signal_handler - sup.start()'s RuntimeError is handled below.
        with contextlib.suppress(NotImplementedError, ValueError, RuntimeError):
            loop.add_signal_handler(sig, _handle_signal)

    try:
        try:
            await sup.start()
        except RuntimeError as e:
            # RM-761a: a held port (the preflight, ws_server's RM-756 guard or
            # start_web_server) raises RuntimeError with a netstat hint; so do
            # the fail-closed verifiers and RuntimeError subclasses. Log it
            # WITH the traceback (under pythonw.exe an escaping one is lost),
            # so a non-bind failure keeps its stack.
            log.error("supervisor failed to start: %s", e, exc_info=True)
            return 1
        await stop_evt.wait()
    finally:
        await sup.stop()
    return 0


def main() -> int:
    # RM-909 (d): the rc.* -> supervisor.log tee is this process's, not an
    # importer's, so it is installed here rather than at import.
    _install_rc_log_tee()
    # REL-3 (ADR-021 D4, s185 C45a): a separate service process (dev
    # profile), so the main process's redaction never reaches it; secrets are
    # redacted on the supervisor handlers (shared with the rc.* tee above).
    _install_handler_redaction("supervisor")
    try:
        return asyncio.run(_run())
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
