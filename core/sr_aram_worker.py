"""
core/sr_aram_worker.py
Phase 1 Step 4 / Step 4.1 - SR/ARAM/Arena/Brawl poll worker.

Owns a dedicated GameReader instance, runs the non-TFT read loop on a
background thread, and hands structured WorkerResult objects to the app
package via a thread-safe queue (app/_game_lifecycle.py drains it).  Also
owns SR coaching orchestration: the worker calls coach.submit_state() after
building the enriched state dict for SR (CLASSIC/RANKED) modes only.

ARAM coaching: app/_game_lifecycle.py on_game_start starts a dedicated
coaches.aram_coach on ARAM game start (core/coach_registry.py MODE_COACH_MAP).
The worker does NOT submit generic coaching for ARAM - the intended permanent
architecture, not deferred debt: coaches.aram_coach alone holds ARAM coaching.

Ownership boundaries:
  WORKER owns:
    - GameReader lifecycle (init + per-game state reset via reset_reader_state())
    - poll backoff / retry logic
    - generation-safety (supersession detection)
    - health / liveness pulse timestamps
    - SR (CLASSIC/RANKED) coaching submission (submit_state + comp_context)
    - None-streak tracking and game-end detection
  APP PACKAGE (app/__init__.py, app/_game_lifecycle.py) owns:
    - GameEnvelope authority (sole writer of _current_envelope)
    - derived compatibility surfaces (_game_state, legacy mode flags)
    - Tk/UI lifecycle
    - special-mode (TFT/ARAM/Arena/Brawl) coach startup/shutdown
    - consuming WorkerResult from the result_queue

No Tk calls may appear in this module.  All state mutations to the
authoritative GameEnvelope happen in the app package after consuming results.

Python 3.9 compatible: no X|Y unions, no walrus, no match.
"""
from __future__ import annotations

import logging
import queue
import time
from typing import Any, Dict, Optional

from core.base_worker import BaseCoachWorker
from core.edge_watcher import ABSENT, PRESENT, UNREACHABLE, EdgeWatcher

_log = logging.getLogger("rc.worker")

# -- Poll timing constants: the app package never reads them; tools/run_phase2_perf.py (offline bench) patches two
POLL_INTERVAL_S:   float = 1.5    # nominal poll cadence between reads
BACKOFF_MIN_S:     float = POLL_INTERVAL_S
BACKOFF_MAX_S:     float = 8.0    # max backoff on None / exception
NONE_STREAK_END:   int   = 5      # None reads before declaring game ended

# EdgeWatcher target key for "a live game is running" (P2-4).
_GAME_TARGET: str = "live_game"


def _game_mode_upper(state: Dict[str, Any]) -> str:
    """The state's game mode upper-cased, "CLASSIC" when the key is absent,
    and "" (an unknown mode) when the value is not a str (s144 true-audit
    F1: the Live Client wire value reaches the state verbatim)."""
    value = state.get("game_mode", "CLASSIC")
    return value.upper() if isinstance(value, str) else ""


# -- WorkerResult ----------------------------------------------------------

class WorkerResult:
    __slots__ = (
        "canon_mode",
        "end_signal",
        "is_first",
        "last_success",
        "pulse_ts",
        "state",
    )

    def __init__(
        self,
        state: Optional[Dict[str, Any]],
        is_first: bool = False,
        canon_mode: str = "SR",
        end_signal: bool = False,
        pulse_ts: float = 0.0,
        last_success: float = 0.0,
    ) -> None:
        self.state        = state
        self.is_first     = is_first
        self.canon_mode   = canon_mode
        self.end_signal   = end_signal
        self.pulse_ts     = pulse_ts
        self.last_success = last_success


# -- SrAramWorker ----------------------------------------------------------

class SrAramWorker(BaseCoachWorker):
    # AUDIT 2026-04-28 (proposal 1.4): lifecycle (start/stop/join/restart/
    # is_alive + pulse timestamps) lives on BaseCoachWorker. Subclass
    # holds reader + coaching specifics and the _run loop body only.
    _thread_name_prefix = "SrAramWorker"
    _restart_join_timeout_s = BACKOFF_MIN_S * 2

    def __init__(
        self,
        result_queue: "queue.Queue[WorkerResult]",
        coach: Any = None,
        comp_context_fn: Any = None,
    ) -> None:
        super().__init__()
        self._result_queue   = result_queue
        self._coach          = coach
        self._comp_ctx_fn    = comp_context_fn
        self._reader: Any = None
        self._reader_gen: Optional[int] = None
        # RM-237: a reset requested from the AppLoop thread is only FLAGGED
        # here and consumed by the poll thread at the top of its next tick,
        # so it can never land between two reads of one derivation.
        self._reset_pending = False
        self._reset_reason = ""

    def reset_reader_state(self, reason: str = "") -> None:
        """Request a per-game tracking reset (thread-safe).

        RM-237: this used to REBIND `_enemy_last_seen` / `_enemy_death_time`
        from the AppLoop thread while the poll thread was mid-derivation, so
        one tick could write into the old dict and read the new one, render
        every enemy "untracked" and emit a false "play safe". Now the poll
        thread applies the reset itself before its next read.
        """
        self._reset_reason = reason
        self._reset_pending = True

    def _apply_pending_reset(self, reader: Any) -> None:
        if not self._reset_pending or reader is None:
            return
        self._reset_pending = False
        # Each step is independent (s144 true-audit F5): a reader without
        # one of the tracking dicts used to raise on the first clear() and
        # skip the per-game counter reset below it.
        for name in ("_enemy_last_seen", "_enemy_death_time"):
            try:
                tracked = getattr(reader, name, None)
                if isinstance(tracked, dict):
                    tracked.clear()
            except Exception as exc:  # noqa: BLE001
                _log.warning("SrAramWorker: reset of %s failed: %s",
                             name, type(exc).__name__)
        try:
            # RM-235: the subresource failure counters and their 60s warn
            # throttle are per-GAME, not per-process. Reset here, in the
            # worker (app/_game_lifecycle.py is frozen and requests this).
            from game_reader.snapshot_normalizer import (
                reset_liveclient_subresource_failures,
            )
            reset_liveclient_subresource_failures()
        except Exception as exc:  # noqa: BLE001
            _log.warning("SrAramWorker: subresource counter reset failed: %s",
                         type(exc).__name__)
        if self._reset_reason:
            _log.debug("SrAramWorker: reader state reset (%s)",
                       self._reset_reason)

    def _init_reader(self, my_gen: Optional[int] = None) -> bool:
        """Ensure a GameReader for generation `my_gen`.

        RM-237: a NEW generation always gets a FRESH reader. A restart is
        triggered when the old thread looks dead - typically because it is
        still blocked deep in HTTP - and the old early return
        (`if self._reader is not None`) handed the new thread that SAME
        instance, so two threads mutated its tracking dicts and per-game
        counters concurrently. The superseded thread keeps its own local
        reference and exits on its next generation check.
        """
        if self._reader is not None:
            if my_gen is None or self._reader_gen == my_gen:
                return True
            if self._reader_gen is None:
                # An unstamped reader (injected before any generation ran)
                # is adopted by the first generation that sees it.
                self._reader_gen = my_gen
                return True
        try:
            from game_reader import GameReader
            self._reader = GameReader()
            self._reader_gen = my_gen
            return True
        except Exception as exc:  # noqa: BLE001
            _log.error("SrAramWorker: GameReader unavailable (import or "
                       "construction failed): %s", exc)
            return False

    def _run(self, my_gen: int) -> None:
        if not self._init_reader(my_gen):
            _log.error("SrAramWorker gen=%d: no GameReader - exiting", my_gen)
            return
        reader = self._reader  # this generation's own instance (RM-237)

        backoff      = BACKOFF_MIN_S
        was_in_game  = False
        none_streak  = 0
        # P2-4: is_first is an ABSENT -> PRESENT edge, not "first good read of
        # this run". A fresh watcher per _run means start-up and restart()
        # prime silently on a game already in progress, and a read error
        # (UNREACHABLE) followed by a good read re-primes instead of firing.
        game_edge = EdgeWatcher(None, None)
        # s144 true-audit F6: the first failure of a read-error streak is a
        # WARNING (exception type only - never its text, which can quote a
        # payload); the rest of the streak stays at DEBUG with the trace.
        in_error_streak = False

        while not self._stop_event.is_set():
            if my_gen != self._generation:
                _log.debug("SrAramWorker gen=%d superseded - exiting", my_gen)
                return

            self.pulse_ts = time.monotonic()
            self._apply_pending_reset(reader)

            try:
                state = reader.read_game()

                if my_gen != self._generation:
                    _log.debug("SrAramWorker gen=%d superseded post-read - discarding", my_gen)
                    return

                # s144 true-audit F2: read_game returns a dict or None. A
                # truthy non-dict used to count as a live game (in-game flag,
                # success clock, start edge) and then raise on .get(), and the
                # next None reads ended a game that never existed. It is a
                # failed read.
                if state and not isinstance(state, dict):
                    raise TypeError(
                        f"read_game returned {type(state).__name__}, not a dict")
                in_error_streak = False

                if state:
                    none_streak = 0
                    self.last_success_ts = time.monotonic()
                    backoff = BACKOFF_MIN_S
                    session_start = not was_in_game
                    was_in_game = True
                    is_first = game_edge.observe(_GAME_TARGET, PRESENT) is not None

                    # s144 true-audit F1: the Live Client gameMode reaches this
                    # dict verbatim, so it can be None or any JSON value. A
                    # non-str mode raised AttributeError on .upper() here,
                    # after the tick was counted as a success, and no result
                    # was ever enqueued for that game. A non-str mode is now
                    # an unknown mode: "" (never an SR mode, so no SR
                    # coaching; mode_from_game_mode_string("") is "SR", the
                    # same fallback canon_mode always had).
                    gm_upper = _game_mode_upper(state)

                    canon_mode = "SR"
                    if session_start:
                        try:
                            from core.game_snapshot import mode_from_game_mode_string
                            canon_mode = mode_from_game_mode_string(gm_upper)
                        except Exception:  # noqa: BLE001
                            canon_mode = "SR"

                    # Fire SR coach for live PvP + Practice Tool. PRACTICETOOL
                    # re-enabled 2026-06-20 so the in-game overlay is usable and
                    # testable in practice (panels populate live, incl vs bots).
                    # JADE is the throwback Rift - same lanes, waves and
                    # objectives - so it shares the SR coach rather than forking
                    # one. Membership is EXACT on purpose: KIWI_JADE is the
                    # Howling Abyss crossover and belongs to the ARAM coach.
                    is_sr_mode = gm_upper in ("CLASSIC", "RANKED", "PRACTICETOOL", "JADE")
                    if self._coach is not None and is_sr_mode:
                        self._submit_coaching(state)

                    result = WorkerResult(
                        state=state,
                        is_first=is_first,
                        canon_mode=canon_mode,
                        end_signal=False,
                        pulse_ts=self.pulse_ts,
                        last_success=self.last_success_ts,
                    )
                    self._enqueue(result)

                else:
                    none_streak += 1
                    backoff = min(backoff * 1.5, BACKOFF_MAX_S)

                    if was_in_game and none_streak >= NONE_STREAK_END:
                        _log.info("SrAramWorker: game-end detected (none_streak=%d)", none_streak)
                        result = WorkerResult(
                            state=None,
                            is_first=False,
                            end_signal=True,
                            pulse_ts=self.pulse_ts,
                            last_success=self.last_success_ts,
                        )
                        self._enqueue(result)
                        was_in_game = False
                        none_streak = 0
                        backoff = BACKOFF_MIN_S
                    # A None inside an in-game streak is a blip, not an
                    # absence; only feed ABSENT once no game is held.
                    if not was_in_game:
                        game_edge.observe(_GAME_TARGET, ABSENT)

            except Exception as exc:  # noqa: BLE001
                game_edge.observe(_GAME_TARGET, UNREACHABLE)
                backoff = min(backoff * 1.5, BACKOFF_MAX_S)
                if not in_error_streak:
                    in_error_streak = True
                    _log.warning(
                        "SrAramWorker gen=%d: game read failed (%s); repeats "
                        "logged at DEBUG until a read completes",
                        my_gen, type(exc).__name__)
                _log.debug("SrAramWorker read error", exc_info=True)

            self._stop_event.wait(backoff)

        _log.info("SrAramWorker gen=%d exited cleanly", my_gen)

    def _submit_coaching(self, state: dict) -> None:
        # s144 true-audit F3: the policy READ fails open (module unavailable
        # or erroring - allow by default, as before), but a disallow VERDICT
        # always returns. The placeholder write used to share the read's
        # try, so a write error fell through to submit_state and the kill
        # switch failed open.
        allowed = True
        try:
            from core.feature_policy import is_allowed
            allowed = bool(is_allowed("sr", "live_coaching"))
        except Exception as exc:  # noqa: BLE001
            _log.debug("SrAramWorker: feature policy unavailable (%s) - "
                       "allowing", type(exc).__name__)
        if not allowed:
            try:
                from core.feature_policy import write_disabled_placeholder
                write_disabled_placeholder("sr")
            except Exception as exc:  # noqa: BLE001
                _log.warning("SrAramWorker: disabled placeholder write "
                             "failed: %s", type(exc).__name__)
            return

        try:
            # s144 true-audit F4: only a list / tuple is a death list. None
            # raised TypeError (the whole submission was lost) and a str was
            # counted per character (a false kill window).
            dead_enemies = state.get("dead_enemies")
            dead_count   = (len(dead_enemies)
                            if isinstance(dead_enemies, (list, tuple)) else 0)
            kill_window  = dead_count >= 2
            swd = dict(state, dead_count=dead_count, kill_window=kill_window)

            if self._comp_ctx_fn is not None:
                try:
                    swd["comp_context"] = self._comp_ctx_fn(
                        champion=state.get("champion", ""),
                        current_items=state.get("items", []),
                        enemy_champs=state.get("enemy_comp", []),
                        ally_champs=state.get("ally_comp", []),
                        enemy_items_flat=[],
                        game_mode=state.get("game_mode", "CLASSIC"),
                    )
                except Exception as _exc:  # QUAL-002  # noqa: BLE001
                    _log.debug("comp_context_fn failed: %s", _exc)

            self._coach.submit_state(swd)
        except Exception:  # noqa: BLE001
            _log.debug("SrAramWorker: coaching submit failed", exc_info=True)

    def _enqueue(self, result: WorkerResult) -> None:
        try:
            self._result_queue.put_nowait(result)
        except queue.Full:
            try:    self._result_queue.get_nowait()
            except queue.Empty: pass
            try:    self._result_queue.put_nowait(result)
            except queue.Full: pass
