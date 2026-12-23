"""Records each TFT round while the game runs (RM-2241)."""
# The file half of slice TFT-07: one background thread, owned by
# `core.tft_worker.TftWorker`, polls the client's two passive files through the
# sources beside it and writes the per-round store under `data/tft/`. What the
# files leave out (stage, level, gold, verdict) is added by `round_facts` from
# the values RC's screen reader has already published. No screen read of its own,
# no model call, and nothing is ever written to a Riot process or folder.
#
#   * THE WORKER NEVER WAITS. `start()` spawns the thread and `stop()` sets a
#     flag; file reads, SQLite and its 5 s busy waits all stay on this thread and
#     the store's writer.
#   * ONE RECORDER AT A TIME. The thread takes a process-wide turn, so the
#     recorder of a new game waits for the last one to finish instead of
#     numbering the same file twice. It keeps reading the file while it waits.
#   * A HUNG READ IS SEEN. A recorder silent for STUCK_S is reported once, as a
#     warning, by the worker's poll loop or by the next recorder. That one then
#     closes the stuck one's store, which writes out what it had and refuses the
#     rest, and only then takes the turn: there is never a second writer.
#   * THE STORE OPENS ON THE FIRST REWRITE, never before, and a store that cannot
#     open (locked, disk full, written by newer code) is tried again every
#     REOPEN_S. Rewrites wait in memory meanwhile, so none is lost to a lock.
#   * WRITES ARE CONFIRMED. The store drops a row that SQLite refuses; after each
#     pass the recorder waits for the writer and, when rows were lost, reads the
#     match back and writes those rewrites again. Everything it writes is keyed,
#     so a rewrite written twice still fills its round once.
#   * THE END. `stop()` leads to one last read of both files, then the match row
#     is closed if the game is over for the local player. A game still running
#     stays open, and the next start (RC was restarted) resumes it.
#
# Log lines carry counts, never an identity.
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from tft import tft_standalone as p0
from tft.local_player import summoner_id_of
from tft.rounds.store import RoundStore, default_db_path, load_salt
from tft.sources.eog_file import MAX_WAITING, EogFileSource, EogIngest, EogSnapshot
from tft.sources.round_facts import RoundFacts
from tft.sources.tft_log import ABSENT, BEHIND, LogIngest, TftLogTail

log = logging.getLogger("rc.tft.rounds")

THREAD_NAME = "tft-rounds-recorder"
POLL_S = 1.5  # two rewrites are never closer than 17 s
REOPEN_S = 30.0
FLUSH_S = 2.0  # bound on one wait for the writer; a later pass waits again
CLOSE_S = 5.0  # bound on the last pass, and again on closing the store
STUCK_S = 30.0  # a pass, with every bounded wait in it, takes less
LOG_LAG_S = 3.0  # the client may write a log line out this much later


class _Turn:
    # which recorder of this process may write

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._owner: RoundRecorder | None = None

    def take(self, me: RoundRecorder) -> bool:
        """Take the turn when it is free, or when its owner is stuck and shut out."""
        with self._lock:
            owner = self._owner
            if owner is None or owner is me or owner.ended():
                self._owner = me
                return True
        if not owner.check() or not owner.retire():
            return False
        with self._lock:
            if self._owner is owner:
                self._owner = me
            return self._owner is me

    def release(self, me: RoundRecorder) -> None:
        with self._lock:
            if self._owner is me:
                self._owner = None


_TURN = _Turn()


class RoundRecorder:
    """Per-round file and client log -> the per-round store, on one thread."""

    def __init__(self, *, poll_s: float = POLL_S,
                 clock: Callable[[], float] = time.time) -> None:
        """Record into the default store; nothing runs or is created before `start`."""
        self._poll_s = poll_s
        self._clock = clock
        self._began = clock()
        self._stop = threading.Event()
        self._fence = threading.Lock()  # guards the four below
        self._retired = False  # another recorder has taken over: write nothing
        self._beat = time.monotonic()  # the last sign of life
        self._warned = False
        self._lag = LOG_LAG_S
        self._thread: threading.Thread | None = None
        self._store: RoundStore | None = None
        self._source: EogFileSource | None = None
        self._ingest: EogIngest | None = None
        self._events: LogIngest | None = None
        self._facts = RoundFacts(clock)
        self._early: deque = deque(maxlen=MAX_WAITING)  # rewrites read before the store opened
        self._open_at = 0.0  # monotonic time of the next open attempt
        self._unconfirmed: tuple | None = None  # (write errors before, rewrites)
        self._local_id: object = None
        self._failing = False
        self._mine = False  # this recorder's turn: the last one has finished
        self.stats = {"passes": 0, "errors": 0, "open_failed": 0, "rewritten": 0}

    # -- lifecycle (called from the worker; none of these blocks)

    def start(self) -> None:
        """Start the thread; a second call does nothing."""
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        """Ask the thread to take one last pass, close the store and exit."""
        self._stop.set()

    def join(self, timeout: float) -> bool:
        """Wait up to `timeout` for the exit; return whether the thread has ended."""
        t = self._thread
        if t is None:
            return True
        t.join(timeout)
        return not t.is_alive()

    def ended(self) -> bool:
        """Tell whether the thread has run and is gone."""
        return self._thread is not None and not self._thread.is_alive()

    def check(self) -> bool:
        """Tell whether the thread is stuck in a read; warn the first time it is."""
        t = self._thread
        with self._fence:
            stuck = t is not None and t.is_alive() and time.monotonic() - self._beat > STUCK_S
            warn, self._warned = stuck and not self._warned, stuck
        if warn:
            log.warning("tft rounds: the recorder is stuck reading the game's files; no round is "
                        "recorded until the read returns or the next game's recorder takes over")
        return stuck

    def retire(self) -> bool:
        """Shut this recorder out of the store; return whether its writer has stopped."""
        with self._fence:
            self._retired = True
            store = self._store
        self.stop()
        return store is None or store.close(CLOSE_S)

    # -- the thread

    def _pass_allowed(self) -> bool:
        """Give a sign of life; False once another recorder has taken over."""
        with self._fence:
            self._beat = time.monotonic()
            return not self._retired

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self._step()
                self._failing = False
            except Exception:  # a failed pass must never end the thread mid-game
                self.stats["errors"] += 1
                if not self._failing:  # once per streak
                    log.exception("tft rounds: a recording pass failed")
                self._failing = True
            self._stop.wait(self._poll_s)
        if self._mine:
            self._guarded(self._last_pass)
            self._guarded(self._finish)
            _TURN.release(self)

    def _step(self) -> None:
        """Do one pass, or only read while another recorder has the turn."""
        self._mine = self._mine or _TURN.take(self)
        if self._mine:
            self._pass()
        elif self._pass_allowed():
            self._read_early()

    def _guarded(self, step: Callable[[], None]) -> None:
        try:
            step()
        except Exception:  # the next recorder still gets its turn
            self.stats["errors"] += 1
            log.exception("tft rounds: the recorder did not finish cleanly")

    def _pass(self) -> None:
        self.stats["passes"] += 1
        if not self._pass_allowed():
            return
        self._facts.collect()
        if self._ingest is None:
            self._read_early()
            if not self._early or not self._open():
                return
        ingest, store = self._ingest, self._store
        ingest.collect()
        self._read_log()
        # asked again: either read may have hung, and the turn may be gone
        if not self._pass_allowed() or not self._confirmed():
            return
        before = store.stats()["write_errors"]
        waiting = list(ingest.waiting)
        ingest.write_waiting()
        if ingest.match_id is not None:
            self._events.place()
        left = {id(s) for s in ingest.waiting}
        self._unconfirmed = (before, [s for s in waiting if id(s) not in left])
        if self._confirmed() and ingest.newest[0]:
            self._facts.write(store, ingest.match_id, ingest.newest)

    def _last_pass(self) -> None:
        """Take what the game wrote last, and give held writes one more chance."""
        if self._events is not None:
            self._events.settle_s = 0.0  # no later rewrite is coming to wait for
        self._lag = 0.0  # nor a later log line
        deadline = time.monotonic() + CLOSE_S
        self._pass()
        while (not self._retired and self._ingest is not None
               and (self._ingest.waiting or self._unconfirmed)
               and time.monotonic() < deadline):
            self._pass()

    def _read_log(self) -> None:
        """Read the client's log on, and tell the ingest how far it has been read."""
        self._events.read()
        state = self._events.tail.state
        if state == ABSENT:
            self._ingest.log_read_to = None
        elif state == BEHIND:
            self._ingest.log_read_to = float("-inf")
        else:
            self._ingest.log_read_to = self._clock() - self._lag

    def _confirmed(self) -> bool:
        """Tell whether every row handed to the store so far has been dealt with."""
        # the rewrites of a pass that lost rows are queued to be written again
        if self._unconfirmed is None:
            return True
        if not self._store.flush(FLUSH_S):
            return False  # still queued behind a lock: not lost, so not repeated
        before, written = self._unconfirmed
        self._unconfirmed = None
        if self._store.stats()["write_errors"] > before:
            if written:
                self.stats["rewritten"] += len(written)
                self._ingest.rewind(written)
            self._events = self._new_events()  # re-read; the stored ones are skipped
        return True

    # -- the store

    def _read_early(self) -> None:
        if self._source is None:
            if not p0.eog_stats_path().exists():
                return  # no TFT client here: create nothing, not even the salt
            self._source = EogFileSource(salt=load_salt(),
                                         local_player_id=self._local_player_id, clock=self._clock)
        snap = self._source.poll()
        if snap is not None:
            self._early.append(snap)

    def _open(self) -> bool:
        now = time.monotonic()
        if now < self._open_at or not self._pass_allowed():
            return False
        store = RoundStore.open(default_db_path())
        if not store.ok:
            self.stats["open_failed"] += 1
            self._open_at = now + REOPEN_S
            store.close(CLOSE_S)
            return False
        with self._fence:
            if not self._retired:
                self._store = store
        if self._store is not store:
            store.close(CLOSE_S)
            return False
        self._ingest = EogIngest(store, salt=self._source.salt, source=self._source)
        self._ingest.accept = self._is_current
        self._ingest.rewind(list(self._early))
        self._early.clear()
        self._events = self._new_events()
        return True

    def _new_events(self) -> LogIngest:
        events = LogIngest(self._store, TftLogTail(), self._ingest.locate, clock=self._clock)
        events.on_event = self._ingest.note_event
        return events

    def _finish(self) -> None:
        if self._store is None or not self._pass_allowed():
            return
        ended = self._ingest.finish()
        # the last round is decided only now that the match has its end
        if self._ingest.newest[0] and self._store.flush(FLUSH_S):
            self._facts.write(self._store, self._ingest.match_id, self._ingest.newest, last=True)
        stopped = self._store.close(CLOSE_S)
        log.info("tft rounds: recorder stopped - %d new round(s), match %s, %d refused row(s), "
                  "%d rewrite(s) written again%s", self._ingest.stats["rounds"],
                  "ended" if ended else "left open", self._store.stats()["write_errors"],
                  self.stats["rewritten"], "" if stopped else ", writer still busy")

    # -- whose game this is

    def _local_player_id(self) -> object:
        """Find the local player's id: in the TFT client's own log, else the League client."""
        # an account id, so the last one known stays good
        found = p0.client_log_state().get("summoner_id") or summoner_id_of(p0.relay_lcu_snapshot())
        self._local_id = found or self._local_id
        return self._local_id

    def _is_current(self, snap: EogSnapshot) -> bool:
        """Tell a rewrite of the running game from a file an earlier game left."""
        # that one was written before this recorder began, and is not the game
        # the client's log says is being played
        if snap.mtime is None or snap.mtime >= self._began:
            return True
        state = p0.client_log_state()
        playing = state.get("game_id") if state.get("verdict") is True else ""
        return not playing or str(snap.game_id) == str(playing)
