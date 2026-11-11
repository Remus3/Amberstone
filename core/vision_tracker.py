"""
core/vision_tracker.py - fog-of-war state derivation from Live Client.

DESIGN: when the Live Client API reports an enemy's `position` as map
coordinates, it ticks while YOUR team has vision and freezes in fog. By
watching which positions tick vs. stall frame-to-frame the tracker derives
a visibility model with last-seen timestamps and zones.

MEASURED (live SR, 2026-07-05): the client sends `position` as a ROLE
string ("MIDDLE", "JUNGLE", ...), never coordinates, so on SR no enemy is
ever sighted and every alive enemy reads visible=False with
missing_for_s=None - the fog clock is INERT there. Shared-vision modes
(ARAM / KIWI) stamp every alive enemy visible "on_bridge" by design. The
derivation stays wired so a client that does send coordinates (or a CV
feed shaped like it) lights it up with no code change.

Input is untrusted: a field that is not a reading (a non-dict position, a
missing / junk / non-finite coordinate, the (0, 0) parse default) never
counts as a sighting or a move; a junk or non-finite gameTime, or a
gameData that is not a dict, skips the tick and keeps the last state.
Every published number is finite, and the file is written as strict JSON
(no NaN / Infinity token) because /api/vision-state re-serves it to the
browser (dashboard/routes_diag.py _serve_vision_state).

Output: data/vision_state.json (atomic write). Polled by the dashboard
overlay layer and read by coach prompt builders; the in-process
`state()` feeds the MIA rings (dashboard/_state_builder.py).

Run as a background poller; see VisionTracker.start_background().
"""
from __future__ import annotations

import asyncio
import copy
import json
import logging
import math
import threading
import time
from pathlib import Path
from typing import Any, Optional

from core.polled_json import atomic_write_text

_log = logging.getLogger("rc.vision_tracker")
_APP_DIR = Path(__file__).parent.parent

# Position delta below this counts as "did not move" (in League map units).
# Champions almost never stay perfectly still in real games - AAs and kiting
# generate constant micro-movement when in vision - so a small threshold is
# a reliable proxy for "engine update happened."
_POS_EPSILON = 5.0

# Seconds of position-stall before we flip `visible` to False. Short enough
# to catch a champ slipping into a brushed bush, long enough to tolerate
# the natural ~1s relay polling cadence.
_VISIBILITY_STALL_S = 2.5

# Stale-snapshot threshold - anything older than this is treated as
# "no game / relay dead" and triggers a tracked-state reset.
_RELAY_MAX_AGE_S = 8.0

# Default poll interval when running as background daemon. Matches the
# Legion-local liveclient relay's own ~1s cadence - going faster wastes CPU
# without surfacing new data.
_DEFAULT_POLL_S = 0.75

# Modes with shared lane vision - every alive enemy is map-visible by design,
# so position tracking can't derive fog (and Live Client emits position="NONE"
# anyway). KIWI is the internal name for ARAM Mayhem.
_SHARED_VISION_MODES = frozenset({"ARAM", "KIWI"})

# Live Client name fields that identify the active player in allPlayers.
_NAME_KEYS = ("riotIdGameName", "summonerName", "riotIdPlusTagLine")

# A coordinate beyond this magnitude is junk, not a map reading (the maps
# span about 14800 units); it also keeps zone arithmetic off float overflow.
_MAX_COORD = 1.0e6

# Placeholder key for an enemy row with no usable championName.
_UNKNOWN_CHAMP = "?"


# -- Input coercion (the snapshot is untrusted) --------------------------------

def _finite_number(value: object) -> Optional[float]:
    """A real, finite, non-bool number as float; anything else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except OverflowError:  # a JSON int past float range (10**400)
        return None
    return out if math.isfinite(out) else None


def _position(raw: object) -> Optional[tuple[float, float]]:
    """(x, z) when `raw` is a real map reading, else None.

    A non-dict (the "NONE" / role-string forms), a missing, junk or
    non-finite coordinate, and the (0, 0) parse default are all "no
    reading" - never a sighting and never a move (S144-T-660)."""
    if not isinstance(raw, dict):
        return None
    x = _finite_number(raw.get("x"))
    z = _finite_number(raw.get("z"))
    if x is None or z is None or (x == 0.0 and z == 0.0):
        return None
    if abs(x) > _MAX_COORD or abs(z) > _MAX_COORD:
        return None
    return (x, z)


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


# -- Zone labelling ------------------------------------------------------------
# League SR map is roughly 14800x14800 game units, origin at Order/Blue base
# corner. These zone bounds are coarse on purpose - the goal is a human-readable
# label for prompts ("last seen at mid_river"), not pinpoint accuracy.

def _sr_zone(x: float, z: float) -> str:
    if x < 3500 and z < 3500:
        return "blue_base"
    if x > 11000 and z > 11000:
        return "red_base"
    # Diagonal corridors
    if abs(x - z) < 2200:
        if x < 6000:
            return "blue_mid"
        if x > 9000:
            return "red_mid"
        return "mid"
    # Top lane = high z, low x
    if z > 10000 and x < 4500:
        return "top_lane"
    # Bot lane = low z, high x
    if x > 10000 and z < 4500:
        return "bot_lane"
    # River (anti-diagonal): x + z ~ 14800, +/- band
    if abs((x + z) - 14800) < 2400:
        if x < 7400:
            return "top_river"
        return "bot_river"
    # Objective pits (approximate)
    if 4000 < x < 6500 and 9500 < z < 11500:
        return "baron_pit"
    if 9500 < x < 11500 and 4000 < z < 6500:
        return "dragon_pit"
    # Jungle quadrants - fall through
    if x < 7400 and z > 7400:
        return "blue_top_jungle"
    if x < 7400 and z < 7400:
        return "blue_bot_jungle"
    if x > 7400 and z > 7400:
        return "red_top_jungle"
    return "red_bot_jungle"


def _aggregator_k(x: float, z: float) -> str:
    # Howling Abyss is one diagonal lane. Position progression along the
    # bridge maps cleanly to "near my base / mid bridge / near enemy base"
    # but we don't know which side the viewer is on at zone-time, so just
    # report bridge position as a percent of map traversal.
    frac = (x + z) / 296                          # 14800/50 ~ 296
    pct = max(0, min(100, int(frac))) if math.isfinite(frac) else (100 if frac > 0 else 0)
    if pct < 25:
        return "blue_side_bridge"
    if pct > 75:
        return "red_side_bridge"
    return "mid_bridge"


_ZONE_FN = {
    "CLASSIC":  _sr_zone,
    "ARAM":     _aggregator_k,
    "KIWI":     _aggregator_k,   # ARAM Mayhem
    "URF":      _sr_zone,
    "ULTBOOK":  _sr_zone,
    "ONEFORALL": _sr_zone,
    "NEXUSBLITZ": _sr_zone,
    "PRACTICETOOL": _sr_zone,
}


def _zone_for(mode: str, x: float, z: float) -> str:
    fn = _ZONE_FN.get(mode.upper(), _sr_zone)
    return fn(x, z)


# -- Tracker -------------------------------------------------------------------

class VisionTracker:
    """Stateful derivation: ingest Live Client snapshots, emit fog-of-war
    visibility per enemy. Output via atomic write to vision_state.json."""

    def __init__(self, output_path: Optional[Path] = None,
                 poll_interval_s: float = _DEFAULT_POLL_S) -> None:
        self._out = Path(output_path) if output_path else _APP_DIR / "data" / "vision_state.json"
        self._poll_s = poll_interval_s
        self._state: dict = {}              # last published state
        self._tracked: dict = {}            # internal per-enemy state
        self._active_team: Optional[str] = None
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._task: Optional[Any] = None  # asyncio.Task / Future
        self._lock = threading.Lock()
        # S144-T-954: the poll loop's failure state - one WARNING per
        # failure streak, DEBUG for the repeats, re-armed by a clean tick.
        self._loop_failing = False

    # -- Public API --------------------------------------------------------

    def ingest(self, snapshot: dict, t_now: Optional[float] = None) -> None:
        """Process one Live Client snapshot. Updates internal state and
        the public `state()` dict; does NOT write to disk (start_background
        handles disk writes on its own cadence)."""
        if not isinstance(snapshot, dict):
            return
        if t_now is None:
            t_now = time.time()

        # S144-T-950 / -951: a junk gameData or gameTime used to raise out
        # of ingest (float("x"), list.get) or publish a NaN / negative clock
        # that corrupts every last_seen_t. Absent keeps the legacy 0.0
        # (loading screen); present-but-junk skips the tick, keeping the
        # last published state.
        game_data = snapshot.get("gameData")
        if game_data is None:
            game_data = {}
        if not isinstance(game_data, dict):
            _log.debug("vision_tracker: gameData is %s, tick skipped",
                       type(game_data).__name__)
            return
        if "gameTime" in game_data:
            game_time = _finite_number(game_data.get("gameTime"))
            if game_time is None or game_time < 0.0:
                _log.debug("vision_tracker: junk gameTime, tick skipped")
                return
        else:
            game_time = 0.0
        game_mode = _text(game_data.get("gameMode")) or "CLASSIC"

        active = snapshot.get("activePlayer")
        if not isinstance(active, dict):
            active = {}
        raw_players = snapshot.get("allPlayers")
        if not isinstance(raw_players, list):
            raw_players = []
        all_players = [p for p in raw_players if isinstance(p, dict)]

        active_team = self._identify_team(active, all_players)
        if active_team:
            self._active_team = active_team

        enemies = self._compute_enemies(all_players, game_time, game_mode)

        summary = {
            "visible_count": sum(1 for e in enemies.values() if e["visible"] and not e["is_dead"]),
            "missing_count": sum(1 for e in enemies.values() if not e["visible"] and not e["is_dead"]),
            "dead_count":    sum(1 for e in enemies.values() if e["is_dead"]),
            "total":         len(enemies),
        }

        with self._lock:
            self._state = {
                "t_now":         t_now,
                "game_time":     game_time,
                "game_mode":     game_mode,
                "active_team":   self._active_team,
                "enemies":       enemies,
                "summary":       summary,
            }

    def state(self) -> dict:
        # S144-T-953: a deep copy - a shallow one handed out the live
        # enemies / summary dicts, so a caller's mutation changed the
        # published state (and the next vision_state.json write).
        with self._lock:
            return copy.deepcopy(self._state)

    def reset(self) -> None:
        """Clear all tracked state (call between games)."""
        with self._lock:
            self._tracked.clear()
            self._state = {}
            self._active_team = None

    def start_background(self) -> None:
        """Launch the relay poller. Prefers spawning on the main AppLoop;
        falls back to a daemon thread when no loop exists."""
        if (self._thread and self._thread.is_alive()) or self._task is not None:
            return
        self._stop.clear()
        try:
            from app._loop import get_loop as _get_loop
            _sched = _get_loop()
        except Exception:  # noqa: BLE001
            _sched = None
        if _sched is not None:
            self._task = _sched.spawn_task(self._loop_async())
            _log.info("vision_tracker started (poll=%.2fs, out=%s, async)", self._poll_s, self._out)
        else:
            self._thread = threading.Thread(target=self._loop, name="vision-tracker", daemon=True)
            self._thread.start()
            _log.info("vision_tracker started (poll=%.2fs, out=%s, thread)", self._poll_s, self._out)

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        if self._task is not None:
            try: self._task.cancel()
            except Exception: pass  # noqa: BLE001
            self._task = None

    # -- Internals ---------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                snap, age = self._fetch_snapshot()
                if snap is None:
                    self._loop_ok()
                    self._stop.wait(self._poll_s)
                    continue
                if age > _RELAY_MAX_AGE_S:
                    # Game ended or relay dead - reset so we don't carry
                    # stale tracked positions into the next game.
                    if self._tracked:
                        _log.info("vision_tracker: relay stale (%.1fs), resetting tracked state", age)
                        self.reset()
                    self._loop_ok()
                    self._stop.wait(self._poll_s)
                    continue
                self.ingest(snap)
                self._write_atomic()
                self._loop_ok()
            except Exception as exc:  # noqa: BLE001
                self._loop_failed(exc)
            self._stop.wait(self._poll_s)

    async def _loop_async(self) -> None:
        # _fetch_snapshot reads from the in-memory liveclient_cache (fast);
        # ingest + _write_atomic are dict transforms + a tmp-file replace
        # (also fast). All inline - no to_thread needed.
        while not self._stop.is_set():
            try:
                snap, age = self._fetch_snapshot()
                if snap is None:
                    pass
                elif age > _RELAY_MAX_AGE_S:
                    if self._tracked:
                        _log.info("vision_tracker: relay stale (%.1fs), resetting tracked state", age)
                        self.reset()
                else:
                    self.ingest(snap)
                    self._write_atomic()
                self._loop_ok()
            except Exception as exc:  # noqa: BLE001
                self._loop_failed(exc)
            try:
                await asyncio.sleep(self._poll_s)
            except asyncio.CancelledError:
                return

    def _loop_ok(self) -> None:
        self._loop_failing = False

    def _loop_failed(self, exc: BaseException) -> None:
        # A tick that raised used to log at DEBUG only, so a tracker failing
        # on EVERY tick never reached logs/. The first failure of a streak
        # is a WARNING (type + message, never a traceback dump per tick).
        if self._loop_failing:
            _log.debug("vision_tracker loop: %s: %s", type(exc).__name__, exc)
            return
        self._loop_failing = True
        _log.warning("vision_tracker loop failed (%s: %s); repeats logged at "
                     "DEBUG until a clean tick", type(exc).__name__, exc)

    def _fetch_snapshot(self) -> tuple[Optional[dict], float]:
        # 2026-05-01: pulled off direct HTTP onto the shared liveclient_cache
        # (core/liveclient_cache.py) so a single background poll feeds all
        # consumers instead of each thread hitting the relay on its own.
        from core.liveclient_cache import get as _lc_get
        snap = _lc_get()
        if snap.data is None:
            return None, 0.0
        return snap.data, snap.age_s

    def _identify_team(self, active: dict, all_players: list) -> Optional[str]:
        """Return the active player's team ('ORDER' / 'CHAOS'), or None.

        S144-T-952: an exact name match over EVERY player wins first; the
        championName fallback runs only after it and only when exactly one
        player carries that champion. The old single pass returned the
        first player sharing the active champion before a later name match,
        so a duplicate-champion lobby (ONE FOR ALL) could flip "enemies" to
        my own team. A team that is not a non-blank string is never
        adopted (it used to default a missing team to 'ORDER')."""
        candidates = {_text(active.get(k)).lower() for k in _NAME_KEYS}
        candidates.discard("")
        if candidates:
            for p in all_players:
                if any(_text(p.get(k)).lower() in candidates for k in _NAME_KEYS):
                    return _text(p.get("team")) or None
        active_champ = _text(active.get("championName"))
        if active_champ:
            same = [p for p in all_players
                    if _text(p.get("championName")) == active_champ]
            if len(same) == 1:
                return _text(same[0].get("team")) or None
        return None

    def _compute_enemies(self, all_players: list, game_time: float,
                         game_mode: str) -> dict:
        if not self._active_team:
            return {}
        enemies = [p for p in all_players
                   if _text(p.get("team")) and _text(p.get("team")) != self._active_team]
        shared_vision = game_mode.upper() in _SHARED_VISION_MODES
        out: dict = {}
        for p in enemies:
            # S144-T-951: a non-str championName (a dict / list is
            # unhashable) raised out of the setdefault below and lost the
            # whole tick; it and a blank name read as the placeholder.
            champ = _text(p.get("championName")) or _UNKNOWN_CHAMP
            key = champ  # Champion name is unique within a match
            # Live Client emits `position: "NONE"` (string) in ARAM and on
            # dead/loading players in SR, and a ROLE string on live SR.
            # _position maps every non-reading (incl. a junk / non-finite
            # coordinate and the (0, 0) default) to None (S144-T-660/-950).
            pos = _position(p.get("position"))
            # S144-T-950: isDead is a JSON bool; a string "false" is truthy
            # and used to read as dead. level: a junk / non-finite value
            # raised out of int(); it reads 0 now.
            is_dead = p.get("isDead") is True
            lvl = _finite_number(p.get("level"))
            level = int(lvl) if lvl is not None and lvl > 0 else 0

            tracked = self._tracked.setdefault(key, {
                "last_pos": None,         # (x, z) of last accepted broadcast
                "last_seen_t": None,      # game_time at last position-tick
                "last_seen_zone": None,
                "last_visible": False,
            })

            visible = False
            if is_dead:
                # Death is its own state; don't update last_seen on respawn-pos jumps
                visible = False
            elif shared_vision:
                # ARAM-style: every alive enemy is on-map by design; position
                # data is "NONE" so we can't derive a real zone, but stamp a
                # constant label + current game_time so consumers (minimap
                # caption, coach prompts) see meaningful "alive on bridge"
                # state instead of None.
                visible = True
                tracked["last_seen_t"] = game_time
                tracked["last_seen_zone"] = "on_bridge"
            elif tracked["last_pos"] is None:
                # First sighting of this champion
                if pos is not None:
                    tracked["last_pos"] = pos
                    tracked["last_seen_t"] = game_time
                    tracked["last_seen_zone"] = _zone_for(game_mode, *pos)
                    visible = True
            else:
                # S144-T-660: a non-reading is NOT a move. The (0, 0) default
                # used to pass the distance test, so a "NONE" tick after a
                # real sighting faked visible=True, restamped last_seen_t and
                # overwrote the real last-seen position with the map corner.
                lx, lz = tracked["last_pos"]
                moved = pos is not None and math.hypot(pos[0] - lx, pos[1] - lz) >= _POS_EPSILON
                if moved:
                    tracked["last_pos"] = pos
                    tracked["last_seen_t"] = game_time
                    tracked["last_seen_zone"] = _zone_for(game_mode, *pos)
                    visible = True
                else:
                    # Position frozen - if recent, still call it visible;
                    # if stale, fog of war.
                    # `is None`, not `or`: a sighting at gameTime 0.0 (load
                    # screen) is falsy and used to read as "never fogs".
                    seen_t = tracked["last_seen_t"]
                    elapsed = game_time - (game_time if seen_t is None else seen_t)
                    visible = elapsed < _VISIBILITY_STALL_S

            tracked["last_visible"] = visible

            missing_for_s = None
            if not visible and tracked["last_seen_t"] is not None:
                missing_for_s = max(0.0, game_time - tracked["last_seen_t"])

            respawn_in_s = None
            if is_dead:
                # S144-T-950: a bool True read as 1.0 s, an inf went out as
                # a bare Infinity token; only a finite positive number counts.
                rt = _finite_number(p.get("respawnTimer"))
                if rt is not None and rt > 0:
                    respawn_in_s = rt

            last_pos = tracked["last_pos"]
            out[key] = {
                "champion":       champ,
                "summoner_name":  _text(p.get("summonerName")) or _text(p.get("riotIdGameName")),
                "team":           _text(p.get("team")),
                "level":          level,
                "is_dead":        is_dead,
                "respawn_in_s":   respawn_in_s,
                "visible":        visible,
                "missing_for_s":  round(missing_for_s, 1) if missing_for_s is not None else None,
                "last_seen_pos":  {"x": last_pos[0], "z": last_pos[1]} if last_pos else None,
                "last_seen_t":    tracked["last_seen_t"],
                "last_seen_zone": tracked["last_seen_zone"],
            }
        return out

    def _write_atomic(self) -> None:
        # S144-T-950: strict JSON. The file is re-served to the browser by
        # /api/vision-state, whose JSON parser refuses a bare NaN /
        # Infinity token ("vision feed did not load"); ingest keeps every
        # number finite, and allow_nan=False refuses a regression instead
        # of publishing it (the last good file stays, the WARNING names it).
        try:
            text = json.dumps(self.state(), indent=2, allow_nan=False)
        except ValueError as exc:
            _log.warning("vision_state not written - non-finite number in state: %s", exc)
            return
        try:
            atomic_write_text(self._out, text)
        except OSError as exc:
            _log.debug("vision_state write failed: %s", exc)


# Module-level singleton + convenience launcher
_singleton: Optional[VisionTracker] = None


def get_tracker() -> VisionTracker:
    global _singleton
    if _singleton is None:
        _singleton = VisionTracker()
    return _singleton
