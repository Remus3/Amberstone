# arch: in-memory TFT HUD scalars (stage / level / gold / own HP) served as /api/state tft_hud | section=tft | frozen=no
"""In-memory TFT HUD scalars for ``/api/state`` ``tft_hud`` (TFT-HUD-01, RM-2244)."""
# Stage, level and gold used to reach ``/api/state`` only through the coach file,
# which is written after a paid model answer: a median 5.9 s and at worst 45 s
# after the screen reader had them. The readers now publish here as soon as they
# have a value, and ``dashboard/routes_state.py`` puts the block on the payload
# after its cached build. Nothing on this path calls a model or touches a file.
#
# A SESSION is one game: ``TftStateReader`` opens it, its ``shutdown`` closes it.
# A publish needs the token of the open session, so a read that returns late from
# a finished game's thread is dropped, and with no session there is no block.
#
# FRESHNESS. Every value keeps when it was read off its source (``captured_at``,
# wall clock, for display) and an age kept on the monotonic clock. Past
# ``HUD_STALE_S`` it is served with ``stale`` true, never as current; past
# ``HUD_HOLD_S`` its value is served as None. The field stays in the block: a client
# must be able to tell "read earlier, not now" from "never read". A dead reader
# thread therefore goes stale by itself.
#
# SOURCES, best first: ``gep`` (the Overwolf event feed, which sends a value only
# when it changes), ``ocr`` (the local screen reader), ``eog`` (the client's
# per-round file, own HP only). An event value outranks the screen while it is
# younger than ``HUD_STALE_S``; after that a fresh screen read wins; with no
# later screen read that differs the event value holds while the feed is alive
# (``FEED_ALIVE_S``).
#
# OWN HP. The file is written as a combat starts, so it does not have the HP that
# combat costs. A value read later than the file was written is served instead of
# it at any age, stale after ``HUD_STALE_S`` like any other, and held past
# ``HUD_HOLD_S`` for as long as the file is still that older one: until the next
# combat no newer HP exists.
#
# Stdlib only.
from __future__ import annotations

import math
import re
import threading
import time
from collections import deque, namedtuple
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

#: Older than this and a value is served as stale. The s136 recordings read the
#: stage at least every 13 s; gold and level are off the screen for 35-40 s at
#: each carousel and otherwise read at least every 16 s. 2026-12-13 measured
#: 4.3 s from read to read, so this is three missed reads.
HUD_STALE_S = 15.0

#: A stale value is still served, marked, up to this age: long enough to carry gold
#: and level through a carousel (40 s at most on the same recordings).
HUD_HOLD_S = 45.0

#: The event feed counts as alive this long after its last event. A round is
#: shorter, and each one pays gold.
FEED_ALIVE_S = 60.0

#: Screen reads kept for the round recorder, which looks every 1.5 s: at one read
#: every 1-4 s they reach back over a minute.
SCREEN_READS_KEPT = 64

#: Clock jitter allowed on a capture stamp: further in the future is junk.
_SKEW_S = 5.0

#: A stamp from before the game opened is the last game's (a kept frame, a late
#: event). This much covers the rounding between the wall and the monotonic clock.
_OPEN_JITTER_S = 0.05

_SOURCES = ("gep", "ocr", "eog")
_STAGE_RE = re.compile(r"1-[1-4]|[2-7]-[1-7]")  # stage 1 has 4 rounds, a later one 7
_RANGES = {"level": (1, 10), "gold": (0, 999), "hp": (0, 100)}
FIELDS = ("stage", *_RANGES)


def clean_value(field: str, value: object) -> str | int | None:
    """Return ``value`` when it is one ``field`` can hold in a game, else None."""
    if field == "stage":
        return value if isinstance(value, str) and _STAGE_RE.fullmatch(value) else None
    if field not in _RANGES or isinstance(value, bool) or not isinstance(value, int):
        return None
    low, high = _RANGES[field]
    return value if low <= value <= high else None


class _Reading(NamedTuple):  # one value as one source last gave it
    value: str | int
    src: str
    seen: float  # monotonic: when the value was last known to hold
    captured_at: float  # epoch: when it was read off its source
    conf: float | None
    game_s: float | None


class ScreenRead(NamedTuple):
    """What one frame of the screen showed: the values that were readable on it."""

    at: float  # epoch: when the frame was taken
    values: dict[str, str | int]
    conf: dict[str, float]


#: What a reader knows about one read. captured_at: the epoch the values were
#: read off their source, now when None. holds_now: the source still says so at
#: this moment (the per-round file: old capture, current content), so the value
#: is fresh from now, not from captured_at. conf: 0-1 per field. game_s: the
#: game clock of the read.
ReadInfo = namedtuple("ReadInfo", "captured_at holds_now conf game_s", defaults=(None, False, None, None))
_READ_NOW = ReadInfo()


class HudPublisher:
    """The one HUD block, shared by the reader threads and the HTTP threads."""

    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 wall: Callable[[], float] = time.time) -> None:
        """``clock`` ages the values; ``wall`` is the epoch the stamps use."""
        self._clock, self._wall = clock, wall
        self._changed = threading.Condition()
        self._readings: dict[tuple[str, str], _Reading] = {}
        self._feed_seen: float | None = None
        self._session = 0  # the open session's token, 0 = no game
        self._opened = 0.0  # monotonic: when it opened
        self._last_token = 0
        self._generation = 0
        self._screen: deque[ScreenRead] = deque(maxlen=SCREEN_READS_KEPT)
        self._screen_count = 0  # ever taken, so a caller can ask for the later ones

    def _bump(self) -> None:
        self._generation += 1
        self._changed.notify_all()

    def open_session(self) -> int:
        """Start a game with nothing known; return the token its readers use."""
        with self._changed:
            self._last_token += 1
            self._session = self._last_token
            self._opened = self._clock()
            self._readings.clear()
            self._screen.clear()
            self._feed_seen = None
            self._bump()
            return self._session

    def close_session(self, token: int | None) -> None:
        """End the game ``token`` opened; a no-op once another one is open."""
        with self._changed:
            if token and token == self._session:
                self._session = 0
                self._readings.clear()
                self._feed_seen = None
                self._bump()

    def publish(self, token: int | None, src: str, values: Mapping[str, object],
                info: ReadInfo = _READ_NOW) -> bool:
        """Take one read; return True when at least one value was kept."""
        now, wall = self._clock(), self._wall()
        stamp = wall if info.captured_at is None else info.captured_at
        if src not in _SOURCES or not math.isfinite(stamp) or stamp > wall + _SKEW_S:
            return False
        seen = now if info.holds_now else now - max(0.0, wall - stamp)
        kept = {}
        with self._changed:
            if not token or token != self._session or seen < self._opened - _OPEN_JITTER_S:
                return False
            if src == "gep":
                self._feed_seen = max(seen, self._feed_seen if self._feed_seen is not None else seen)
            for field, raw in values.items():
                value = clean_value(field, raw)
                old = self._readings.get((field, src))
                if value is None or (old is not None and seen < old.seen):
                    continue
                self._readings[field, src] = _Reading(
                    value, src, seen, stamp, (info.conf or {}).get(field), info.game_s)
                kept[field] = value
            if kept:
                self._bump()
                if src == "ocr" and not (self._screen and self._screen[-1].at == stamp):
                    conf = {f: c for f in kept if (c := (info.conf or {}).get(f)) is not None}
                    self._screen.append(ScreenRead(stamp, kept, conf))
                    self._screen_count += 1
        return bool(kept)

    def screen_reads(self, after: int) -> tuple[int, list[ScreenRead]]:
        """Return (count, reads): the screen reads taken since the count was ``after``."""
        # Whole frames, unlike `block`, which holds the newest value of each field:
        # two values belong together only when they were on the screen together.
        with self._changed:
            new = min(max(0, self._screen_count - after), len(self._screen))
            return self._screen_count, list(self._screen)[len(self._screen) - new:]

    def publish_event(self, values: Mapping[str, object], *, captured_at: float) -> bool:
        """Take one event-feed update for whichever game is open."""
        return self.publish(self._session, "gep", values, ReadInfo(captured_at))

    def _pick(self, field: str, now: float) -> tuple[_Reading, bool, bool] | None:
        """Return the reading to serve for ``field``, whether it is fresh, whether to show its value."""
        have = [r for src in _SOURCES if (r := self._readings.get((field, src)))]
        if not have:
            return None
        file_holds = False
        if have[-1].src == "eog" and any(r.captured_at > have[-1].captured_at for r in have[:-1]):
            file_holds = now - have.pop().seen <= HUD_STALE_S
        feed_alive = self._feed_seen is not None and now - self._feed_seen <= FEED_ALIVE_S
        last = max(have, key=lambda r: r.seen)
        fresh = next((r for r in have if now - r.seen <= HUD_STALE_S), None)
        if fresh is None and feed_alive and have[0].src == "gep" and have[0].value == last.value:
            fresh = have[0]
        if fresh is not None:
            return fresh, True, True
        return last, False, file_holds or now - last.seen <= HUD_HOLD_S

    def block(self) -> dict[str, Any] | None:
        """Return the ``tft_hud`` block, or None with no game or nothing read."""
        now = self._clock()
        with self._changed:
            picks = {f: p for f in FIELDS if (p := self._pick(f, now))}
        if not picks:
            return None
        fields = {}
        for name, (reading, fresh, held) in picks.items():
            row = {"value": reading.value if held else None, "src": reading.src,
                   "captured_at": round(reading.captured_at, 3), "stale": not fresh}
            if reading.conf is not None:
                row["conf"] = round(reading.conf, 3)
            if reading.game_s is not None:
                row["game_s"] = reading.game_s
            fields[name] = row
        return {"fresh": any(not row["stale"] for row in fields.values()),
                "captured_at": max(row["captured_at"] for row in fields.values()),
                "stale_after_s": HUD_STALE_S, "fields": fields}

    def generation(self) -> int:
        """Return a number that moves on every change."""
        with self._changed:
            return self._generation

    def wait(self, generation: int, timeout: float) -> int:
        """Wait up to ``timeout`` s for a change after ``generation``; return the current one."""
        # A counter, not an event: every subscriber sees each change, whoever wakes first.
        with self._changed:
            self._changed.wait_for(lambda: self._generation != generation, timeout)
            return self._generation


#: The process-wide publisher: the readers and the dashboard share one process.
HUD = HudPublisher()
