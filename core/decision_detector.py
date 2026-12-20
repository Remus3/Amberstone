"""
core/decision_detector.py - coachable-moment detection + recording.

Watches live game state (Live Client snapshots via the relay + vision_tracker
output) and emits "decisions" - moments where the player has a meaningful
choice to make (contest/give an objective, force/disengage a fight, etc.).
The dashboard surfaces pending decisions and records the player's choice
for later postmortem.

Architecture
------------
- DECISION_REGISTRY: list of detector functions (snapshot, vision_state) -> Decision | None.
  Each new decision type is a function appended to the registry. No central
  switch statements; types are purely additive.
- DecisionStore: atomic file-backed queue of pending decisions
  (data/decisions_pending.json) + append-only history log
  (data/decisions_log.jsonl).
- DecisionLoop: daemon thread that polls state every ~1s, evaluates
  detectors, dedupes by decision id, writes the pending list.

V1 ships with one detector: `detect_objective_contest_with_missing` -
fires when an objective spawns within ~60s and >=2 enemies are missing.

Data sources (1-PC, ADR-011)
----------------------------
Live Client data arrives via the shared snapshot cache
(core/liveclient_cache.py), which reads the Legion-local relay at
http://127.0.0.1:8889/latest-liveclient (self-healing: the relay falls
back to an in-process :2999 read when the relayed snapshot is stale).
Vision state is read from data/vision_state.json. If the snapshot ages
out, detectors stop firing and pending decisions are cleared.
"""
from __future__ import annotations

import contextlib
import json
import logging
import math
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable, Generator, Optional

import portalocker

from core.live_event_deriver import OBJECTIVE_TAKEN, derive_events
from core.polled_json import atomic_write_json
from core.relay_age import is_stale

_log = logging.getLogger("rc.decision_detector")
_APP_DIR = Path(__file__).parent.parent

# Stale-snapshot threshold - anything older than this is treated as
# "no game" and clears any pending decisions.
_RELAY_MAX_AGE_S  = 8.0
# core/vision_tracker.py rewrites its file every tick of a live game, from the
# RC main process. This loop runs in the supervisor, so it can outlive that
# writer: a file older than this is a past game's fog, not this one's.
_VISION_MAX_AGE_S = 8.0
_VISION_STATE     = _APP_DIR / "data" / "vision_state.json"
_PENDING_PATH     = _APP_DIR / "data" / "decisions_pending.json"
_LOG_PATH         = _APP_DIR / "data" / "decisions_log.jsonl"
_LOCK_PATH        = _APP_DIR / "ops" / "runtime" / "decisions.lock"
# ADR-007 (s169): heartbeat is file-backed because the DecisionLoop lives
# in the Phase 3 supervisor process while the dashboard reads it from the
# RC main process - same cross-process pattern as DecisionStore.
_HEARTBEAT_PATH   = _APP_DIR / "data" / "decisions_heartbeat.json"

_DEFAULT_POLL_S   = 1.0
_LOCK_TIMEOUT_S   = 2.0
# Heartbeat liveness window: alive while the last eval is under this old.
_ALIVE_S          = 5.0
# Cap on the heartbeat's last_detector_error string. It is served over
# /api/decisions/heartbeat and an exception message can quote snapshot
# fields, so it is bounded the way routes_diag bounds its own notes.
_MAX_ERR_CHARS    = 200
# A failure that repeats unchanged is logged at most this often.
_RELOG_S = 60.0
# Waits between tries of a read that overlapped another process's replace.
_READ_RETRY_DELAYS_S = (0.01, 0.02, 0.05)

# Tier 3 #15 (2026-05-01): the DecisionLoop now runs in agents/supervisor.py
# while record_choice() is invoked from the dashboard handler in the RC
# main process. The threading.Lock alone no longer serializes the two
# read-modify-write paths on data/decisions_pending.json - pair it with
# a portalocker file lock for cross-process safety. Same best-effort
# pattern as core.coaching_data_lock: 2s timeout, fall through with TL
# only if the file lock can't be acquired.
_TL_DECISIONS = threading.Lock()


@contextlib.contextmanager
def _decisions_critical_section() -> Generator[None, None, None]:
    """Process-local + cross-process lock for decisions_pending.json
    read-modify-writes. File-lock is best-effort with a 2s timeout."""
    with _TL_DECISIONS:
        fl: portalocker.Lock | None = None
        try:
            _LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
            fl = portalocker.Lock(
                str(_LOCK_PATH), mode="a+b", timeout=_LOCK_TIMEOUT_S,
            )
            fl.acquire()
        except portalocker.LockException:
            fl = None
        except Exception:  # noqa: BLE001
            fl = None
        try:
            yield
        finally:
            if fl is not None:
                try:
                    fl.release()
                except Exception:  # noqa: BLE001
                    pass


# Read a file another process replaces atomically. Windows refuses a read that
# overlaps the replace (measured: 124 of 115725 in a tight loop). Taken as "no
# data", that evicted a live decision or showed a healthy loop as dead, so it
# is tried again.
def _read_polled(path: Path) -> str:
    for delay in _READ_RETRY_DELAYS_S:
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            time.sleep(delay)
    return path.read_text(encoding="utf-8")


# Global rate cap (per-game): never spam more than _MAX_PER_GAME total
# decisions, never less than _MIN_GAP_S between two NEW decision ids
# entering the pending list. Re-fires of an id already in pending don't
# count - those just keep the existing decision alive.
_MAX_PER_GAME     = 5
_MIN_GAP_S        = 30.0


# -- Data shape ----------------------------------------------------------------

@dataclass
class Decision:
    """A coachable moment surfaced to the player.

    `id` MUST be deterministic per (game, decision instance) so re-firing
    detectors don't create duplicates. Convention: "<type>:<key>" where
    key is enough to identify the same situation across polls (e.g.
    objective name + integer spawn time).
    """

    id: str
    type: str
    title: str
    subtitle: str
    options: list[str]
    created_at_unix: float
    created_at_game_time: float
    expires_at_game_time: float
    context: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


# -- Detector registry ---------------------------------------------------------

DetectorFn = Callable[[dict, dict], Optional[Decision]]
DECISION_REGISTRY: list[DetectorFn] = []


def register_detector(fn: DetectorFn) -> DetectorFn:
    """Decorator (or plain call) to add a detector to the registry."""
    DECISION_REGISTRY.append(fn)
    return fn


# -- Helpers -------------------------------------------------------------------
# SR epic-objective spawn timings (first-spawn / respawn). ONE cited source:
# imported from core.event_callouts so the served callout path and this
# vision-gated detector can never drift apart (L3 reconciliation).
# Atakhan was REMOVED from the game in patch 26.1 (core/sr_schedule.py,
# status "removed"), so there is no Atakhan spawn to detect and nothing to
# un-skip; Voidgrubs and Herald are not contest-detected here (no take-driven
# respawn to key off: grubs spawn once, Herald does not respawn).
from core.event_callouts import (  # noqa: E402
    SR_BARON_FIRST_S as _BARON_FIRST_S,
    SR_BARON_RESPAWN_S as _BARON_RESPAWN_S,
    SR_DRAGON_FIRST_S as _DRAGON_FIRST_S,
    SR_DRAGON_RESPAWN_S as _DRAGON_RESPAWN_S,
    _SOUL_SECURED_STACKS,
    _after_clock,
    _elemental_drake_counts,
)


# -- Envelope coercion (RM-318) ------------------------------------------------
# The six detectors read the Live Client envelope positionally and used
# `or {}` as their only guard. `or {}` defends against a MISSING or FALSY
# value and against nothing else: a truthy value of the WRONG TYPE passes
# straight through it and raises on the next `.get(...)` or `float(...)`.
#
# MEASURED at 8d4173c31, driving each detector from a snapshot that makes
# it fire and retyping one field (raises / 6 detectors): a str `gameData`
# 6/6, a str `gameTime` 6/6, a None `gameTime` 6/6, a str `activePlayer`
# 4/6, a str or non-dict-bearing `events.Events` 3/6, a malformed
# `vision_state` / `enemies` 3/6, a leading non-dict `allPlayers` row 2/6.
#
# The loop catches those per-detector, so none of them is a crash. Each is
# a detector that is silently dead for a whole game while the heartbeat
# pill counts up - which is exactly the failure the cycle-12 heartbeat was
# built to make VISIBLE. RM-318 prevents it.
#
# These readers coerce; they do NOT swallow. A blanket try/except around a
# detector would suppress a genuine logic bug too, and would re-blind the
# `detector_errors` counter that cycle 12 added. Anything these functions
# cannot type-check is still free to raise into DecisionLoop._loop, where
# it is counted and surfaced.

def _as_dict(value: object) -> dict:
    """`value` when it is a dict, else an empty dict."""
    return value if isinstance(value, dict) else {}


def _num(value: object) -> float | None:
    """Return `value` as a finite float, else None.

    bool is excluded deliberately: `True` is an int to Python but never a
    game time, an HP value or an event timestamp on the wire. NaN, infinity
    and an int past float range (json.loads yields all three) are no reading:
    they used to raise out of the detector or poison every comparison.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except OverflowError:
        return None
    return out if math.isfinite(out) else None


def _as_float(value: object, default: float = 0.0) -> float:
    """`value` as a finite float, else `default`."""
    out = _num(value)
    return default if out is None else out


def _as_str(value: object, default: str = "") -> str:
    """`value` when it is a str, else `default`. Used where the old code
    wrote `x.get(k) or ""` and would have concatenated a non-str."""
    return value if isinstance(value, str) else default


def _game_data(snapshot: dict) -> dict:
    return _as_dict(_as_dict(snapshot).get("gameData"))


def _game_time(snapshot: dict) -> float:
    return _as_float(_game_data(snapshot).get("gameTime"), 0.0)


def _game_mode(snapshot: dict) -> str:
    mode = _game_data(snapshot).get("gameMode")
    return str(mode).upper() if isinstance(mode, str) else ""


def _active_player(snapshot: dict) -> dict:
    return _as_dict(_as_dict(snapshot).get("activePlayer"))


def _all_players(snapshot: dict) -> list[dict]:
    """allPlayers, dict rows only. Dropping a malformed row rather than
    tolerating it in place matters: the two detectors that scan this list
    `break` on their match, so a bad row's POSITION decided whether the
    old code raised at all - a trailing one measured clean and a leading
    one measured broken, on the same payload."""
    raw = _as_dict(snapshot).get("allPlayers")
    if not isinstance(raw, list):
        return []
    return [p for p in raw if isinstance(p, dict)]


def _player_names(row: dict) -> tuple[set[str], set[str]]:
    """Return a player's (full "Name#TAG" ids, bare game names)."""
    vals = {_as_str(row.get(k)) for k in ("riotId", "summonerName", "riotIdGameName")}
    game, tag = _as_str(row.get("riotIdGameName")), _as_str(row.get("riotIdTagLine"))
    if game and tag:
        vals.add(f"{game}#{tag}")
    full = {v for v in vals if "#" in v}
    return full, {v.partition("#")[0] for v in vals} - {""}


def _rows_by_id(rows: list[dict], full: set[str], bare: set[str]) -> list[dict]:
    """Return the rows these names can mean; more than one is a shared name.

    A full Riot ID decides alone. The game name counts only where one of the
    two sides carries no tag, so another tag is another player.
    """
    known = [(r, *_player_names(r)) for r in rows]
    exact = [r for r, f, _ in known if f & full]
    return exact or [r for r, f, b in known if b & bare and not (f and full)]


def _rows_named(rows: list, name: object) -> list[dict]:
    """Return the roster rows a kill event's KillerName / VictimName can mean.

    Roster rows carry "Name#TAG" while a kill event can carry the game name
    alone, so comparing whole strings found nobody. Which form the wire sends
    is still live-gated (G2-46), so a champion name counts too, after every
    player name (the core/death_recap.py order). Turrets and minions match
    no row.
    """
    text = _as_str(name)
    players = [p for p in rows if isinstance(p, dict)]
    if not text:
        return []
    full = {text} if "#" in text else set()
    return (_rows_by_id(players, full, {text.partition("#")[0]})
            or [p for p in players if p.get("championName") == text])


def _self_rows(snapshot: dict) -> list[dict]:
    """Return the roster rows that can be the operator."""
    return _rows_by_id(_all_players(snapshot),
                       *_player_names(_active_player(snapshot)))


def _one_team(rows: list[dict]) -> Optional[str]:
    """Return the team all `rows` agree on, else None."""
    teams = {t if isinstance(t := r.get("team"), str) else None for r in rows}
    return teams.pop() if len(teams) == 1 else None


def _self_team(snapshot: dict) -> Optional[str]:
    """Return the operator's side, or None when it is not ORDER or CHAOS."""
    team = _one_team(_self_rows(snapshot))
    return team if team in ("ORDER", "CHAOS") else None


def _events(snapshot: dict) -> list[dict]:
    """events.Events, dict rows only. The `(x or {}).get("Events") or []`
    idiom this replaces was already guarded for a LIST `events` - that arm
    is a green control and is unchanged by RM-318."""
    raw = _as_dict(_as_dict(snapshot).get("events")).get("Events")
    if not isinstance(raw, list):
        return []
    return [ev for ev in raw if isinstance(ev, dict)]


def _past_event_t(ev: dict, game_time: float) -> float | None:
    """Return EventTime as a float, or None when unreadable or after the clock.

    "In the last 20s" used to be tested as `t >= window_start` alone, so an
    event stamped ahead of the clock counted as recent.
    """
    t = _num(ev.get("EventTime"))
    return None if t is None or _after_clock(t, game_time) else t


def _enemies(vision_state: object) -> dict:
    """vision_tracker's enemies map, dict values only."""
    enemies = _as_dict(_as_dict(vision_state).get("enemies"))
    return {k: v for k, v in enemies.items() if isinstance(v, dict)}


def _next_objective_spawn(events: list, game_time: float, *,
                          name: str, first_at: float, respawn: float,
                          kill_event: str) -> Optional[float]:
    """Return absolute game_time when the next instance of this objective
    spawns, or None when a take stamped after the clock leaves it unknown."""
    last_kill_t = None
    for ev in events:
        if not isinstance(ev, dict):
            continue
        if ev.get("EventName") == kill_event:
            t = _num(ev.get("EventTime"))
            if t is not None and (last_kill_t is None or t > last_kill_t):
                last_kill_t = t
    if last_kill_t is None:
        # Not yet killed: first_at is the (only) known spawn time, whether
        # the clock is before it (upcoming) or past it (still up, untaken).
        return first_at
    if _after_clock(last_kill_t, game_time):
        return None
    return last_kill_t + respawn


def _drakes_are_over(snapshot: dict) -> bool:
    """Return True once the pit spawns Elder, so no elemental drake is coming.

    Same rule as the served callouts (core/event_callouts.py
    `_dynamic_epic_callouts`): any Elder take, or four elemental drakes for
    one side. A killer that resolves to no side is credited to neither, so
    an unattributed soul keeps the drake rather than hiding a real one.
    """
    for ev in _events(snapshot):
        if (ev.get("EventName") == "DragonKill"
                and _as_str(ev.get("DragonType")).strip().lower() == "elder"):
            return True
    # Diffing against an empty event list yields every take so far, with the
    # killer already resolved to a side.
    takes = derive_events({"gameData": {}, "events": {"Events": []}},
                          snapshot, completed_ids=())
    rows = [{"name": t["objective"], "killer_team": t["killer_team"],
             "dragon_type": t.get("dragon_type")}
            for t in takes if t["kind"] == OBJECTIVE_TAKEN]
    return max(_elemental_drake_counts(rows).values()) >= _SOUL_SECURED_STACKS


def _objective_spawns(snapshot: dict, game_time: float,
                      before_s: float, after_s: float) -> list[tuple[str, float]]:
    """Return (name, spawn time) of each drake / Baron inside the window.

    The window runs from `before_s` ago to `after_s` ahead of the clock.
    Drake comes first.
    """
    events = _events(snapshot)
    out: list[tuple[str, float]] = []
    for name, first_at, respawn, kill_event in (
        ("Dragon", _DRAGON_FIRST_S, _DRAGON_RESPAWN_S, "DragonKill"),
        ("Baron",  _BARON_FIRST_S,  _BARON_RESPAWN_S,  "BaronKill"),
    ):
        spawn_t = _next_objective_spawn(
            events, game_time, name=name, first_at=first_at,
            respawn=respawn, kill_event=kill_event,
        )
        if spawn_t is None or not -before_s <= spawn_t - game_time <= after_s:
            continue
        if name == "Dragon" and _drakes_are_over(snapshot):
            continue
        out.append((name, spawn_t))
    return out


# -- Detector: objective contest with missing enemies --------------------------

@register_detector
def detect_objective_contest_with_missing(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """Trigger when a major objective spawns within ~60s AND >=2 enemies
    are missing per vision_tracker. Player decides contest vs give."""
    game_time = _game_time(snapshot)

    # Skip non-SR modes - Dragon/Baron only exist there.
    mode = _game_mode(snapshot)
    if mode and mode != "CLASSIC":
        return None

    # Pick the soonest of (Dragon, Baron) within the alert window
    # (5s grace post-spawn for "still up").
    spawns = _objective_spawns(snapshot, game_time, 5, 60)
    if not spawns:
        return None
    spawn_t, name = min((t, n) for n, t in spawns)
    time_to_spawn = spawn_t - game_time

    enemies = _enemies(vision_state)
    missing = []
    for nm, e in enemies.items():
        if e.get("is_dead"):
            continue
        if e.get("visible"):
            continue
        zone = _as_str(e.get("last_seen_zone")) or "?"
        ago = _num(e.get("missing_for_s"))
        if ago is not None and ago >= 0:
            missing.append(f"{nm} ({int(ago)}s, {zone})")
        else:
            missing.append(f"{nm} ({zone})")
    if len(missing) < 2:
        return None

    when = "spawning now" if time_to_spawn <= 0 else f"in {int(time_to_spawn)}s"
    title = f"{name} {when} - {len(missing)} enemies missing"
    subtitle = "Missing: " + ", ".join(missing)

    return Decision(
        id=f"objective_contest:{name}:{int(spawn_t)}",
        type="objective_contest",
        title=title,
        subtitle=subtitle,
        options=["contest", "give"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=spawn_t + 90,   # auto-clear 90s after spawn
        context={
            "objective": name,
            "time_to_spawn_s": round(time_to_spawn, 1),
            "missing_enemies": missing,
        },
    )


# -- Detector: low HP, time to back? -------------------------------------------

@register_detector
def detect_low_hp_backable(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """Self HP <25% and alive >=90s past last respawn -> back vs push.

    ADR-007 tightening (s169): operator complained the 40%/45s threshold
    fired mid-fight when the warning was too late to act on. Bumped HP
    threshold to 25% (you're committed to back, not deciding) and
    alive_for to 90s (post-respawn pre-fight has stable framing).
    Bucket the id to 60-second windows so a single drawn-out low-HP
    episode doesn't re-prompt every tick."""
    stats = _as_dict(_active_player(snapshot).get("championStats"))
    cur = _num(stats.get("currentHealth"))
    mx = _num(stats.get("maxHealth"))
    # A missing reading is not 0 HP (it used to prompt "0% HP - back or
    # stay?"), and at 0 HP there is nobody left to send back.
    if cur is None or mx is None or cur <= 0 or mx <= 0:
        return None
    pct = cur / mx
    if pct >= 0.25:
        return None

    game_time = _game_time(snapshot)
    if game_time < 90:        # nothing to back to in the first 90s
        return None

    # Find self in allPlayers to confirm alive + measure time since last death.
    all_players = _all_players(snapshot)
    me = _self_rows(snapshot)
    if len(me) != 1 or me[0].get("isDead"):
        return None

    # Walk events for our deaths; require >=90s alive. A victim name shared
    # with another player may be us, so it counts here.
    events = _events(snapshot)
    last_death_t = 0.0
    for ev in events:
        if (ev.get("EventName") == "ChampionKill"
                and me[0] in _rows_named(all_players, ev.get("VictimName"))):
            t = _past_event_t(ev, game_time)
            if t is not None and t > last_death_t:
                last_death_t = t
    alive_for = game_time - last_death_t
    if alive_for < 90:
        return None

    bucket = int(game_time // 60)
    pct_int = round(pct * 100)
    return Decision(
        id=f"low_hp_back:{bucket}",
        type="low_hp_back",
        title=f"{pct_int}% HP - back or stay?",
        subtitle=f"alive {int(alive_for)}s since last death",
        options=["back", "push"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=game_time + 30,
        context={
            "hp_pct": round(pct, 3),
            "alive_for_s": round(alive_for, 1),
        },
    )


# -- Detector: lane roam window (>=2 enemies missing, no objective in window) --

@register_detector
def detect_lane_roam_window(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """>=2 enemies missing 12s+ AND no objective contest is the right
    framing (deferred to detect_objective_contest_with_missing) -> the
    player has a roam-or-push window. Bucketed to 90s windows."""
    game_time = _game_time(snapshot)
    if game_time < 240:    # roams matter past ~4min
        return None
    mode = _game_mode(snapshot)
    if mode and mode != "CLASSIC":
        return None     # ARAM has no roams

    # If a major objective is in the contest window, the contest detector
    # owns this signal - don't double-prompt.
    if _objective_spawns(snapshot, game_time, 5, 60):
        return None

    enemies = _enemies(vision_state)
    missing_long = []
    for nm, e in enemies.items():
        if e.get("is_dead") or e.get("visible"):
            continue
        ago = _num(e.get("missing_for_s"))
        if ago is not None and ago >= 12:
            zone = _as_str(e.get("last_seen_zone")) or "?"
            missing_long.append(f"{nm} ({int(ago)}s, {zone})")
    if len(missing_long) < 2:
        return None

    bucket = int(game_time // 90)
    return Decision(
        id=f"lane_roam:{bucket}",
        type="lane_roam",
        title=f"{len(missing_long)} enemies missing - roam or push?",
        subtitle="Missing: " + ", ".join(missing_long),
        options=["roam", "push"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=game_time + 25,
        context={"missing": missing_long},
    )


# -- Detector: post-fight objective opportunity --------------------------------

def _team_of(all_players: list, name: object) -> Optional[str]:
    """Resolve a kill event's name to its team ("ORDER"/"CHAOS").

    None when the name is absent from allPlayers, which is the normal case
    for a turret/minion `KillerName`, or shared across both teams.
    """
    return _one_team(_rows_named(all_players, name))


@register_detector
def detect_postfight_objective(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """In the last 20s of game time, ally team has a +3 (or better) kill
    differential AND a major objective is alive within ~30s. Player has
    to choose: take the objective with tempo, or cross-map for towers."""
    game_time = _game_time(snapshot)
    if game_time < 600:    # post-fight objectives are mid+ game
        return None
    mode = _game_mode(snapshot)
    if mode and mode != "CLASSIC":
        return None

    all_players = _all_players(snapshot)
    self_team = _self_team(snapshot)
    if not self_team:
        return None

    # Walk events: count ally kills minus ally deaths in the last 20s.
    events = _events(snapshot)
    window_start = game_time - 20
    last_event_t = 0.0
    diff = 0
    for ev in events:
        if ev.get("EventName") != "ChampionKill":
            continue
        t = _past_event_t(ev, game_time)
        if t is None or t < window_start:
            continue
        last_event_t = max(last_event_t, t)
        # Count each kill exactly ONCE. Prefer the killer's team; a turret
        # or minion execute has no KillerName in allPlayers, so fall back
        # to the victim's side.
        #
        # Lane-8 cycle 12: this resolved BOTH the killer AND the victim and
        # added a point for each, so every event moved `diff` by +/-2. The
        # "+3 (or better)" gate above therefore fired at a TRUE +2, and the
        # title rendered double the real number to the player ("+4 fight"
        # for a 2-kill swing). Pinned by
        # tests/test_decision_detector_lane8_cycle12.py.
        killer_team = _team_of(all_players, ev.get("KillerName"))
        victim_team = _team_of(all_players, ev.get("VictimName"))
        if (killer_team is not None and victim_team is not None
                and killer_team == victim_team):
            continue        # same-team kill: one kill, one death, net zero
        if killer_team is not None:
            diff += 1 if killer_team == self_team else -1
        elif victim_team is not None:
            diff += -1 if victim_team == self_team else 1
    if diff < 3:
        return None

    # Is a major objective live or imminent?
    obj_window = _objective_spawns(snapshot, game_time, 10, 30)
    if not obj_window:
        return None

    obj_name = obj_window[0][0]
    return Decision(
        id=f"postfight_objective:{int(last_event_t)}",
        type="postfight_objective",
        title=f"+{diff} fight, {obj_name} live - take or cross-map?",
        subtitle=f"ally kill diff {diff:+d} in last 20s - {obj_name} window open",
        options=["take", "cross-map"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=game_time + 35,
        context={"kill_diff": diff, "objective": obj_name},
    )


# -- Detector: jungler gank-likely (ADR-007 s169) ------------------------------

def _enemy_has_smite(p: dict) -> bool:
    """Live Client summonerSpells shape: each spell carries displayName,
    rawDescription and rawDisplayName. Smite is displayName 'Smite',
    rawDisplayName 'GeneratedTip_SummonerSpell_SummonerSmite_DisplayName'
    and rawDescription '..._SummonerSmite_Description'. Any one of the
    three is accepted.

    Lane-8 cycle 12: the docstring already claimed the raw name was read,
    but the code read only displayName + rawDescription, so a payload
    carrying the cited rawDisplayName alone returned False. Both raw keys
    are now read."""
    spells = _as_dict(_as_dict(p).get("summonerSpells"))
    for slot in ("summonerSpellOne", "summonerSpellTwo"):
        s = _as_dict(spells.get(slot))
        nm = _as_str(s.get("displayName")).lower()
        raw = (_as_str(s.get("rawDescription"))
               + _as_str(s.get("rawDisplayName"))).lower()
        if "smite" in nm or "summonersmite" in raw:
            return True
    return False


def _is_enemy_jungle_zone(zone: str, enemy_team: str) -> bool:
    """SR only. Order team's jungle is blue_*; CHAOS is red_*. Callers
    gate on mode (CLASSIC) - ARAM has no jungle, Arena/Brawl have
    unrelated layouts. A zone is the enemy's own jungle when the prefix
    matches their team."""
    z = (zone or "").lower()
    t = (enemy_team or "").upper()
    if t == "ORDER":   # enemy is on Order team -> their jungle is blue_
        return z.startswith("blue_") and "jungle" in z
    if t == "CHAOS":   # enemy is on Chaos team -> their jungle is red_
        return z.startswith("red_") and "jungle" in z
    # Unknown team: treat any *_jungle as enemy-side (conservative - won't fire).
    return False


@register_detector
def detect_jungler_gank_likely(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """ADR-007 s169: enemy jungler missing >=20s AND last seen outside their
    own jungle quadrant (likely pathing to a lane). Identifies the JG by
    Smite summoner spell. SR only - ARAM has no jungle, Arena/Brawl have
    no Smite.

    Bucketed to 90-second windows so a stationary missing JG doesn't
    re-fire every tick. Skips while a major objective is in the contest
    window - `detect_objective_contest_with_missing` owns that case."""
    game_time = _game_time(snapshot)
    mode = _game_mode(snapshot)
    if mode and mode != "CLASSIC":
        return None
    if game_time < 180:   # ganks usually past 3min
        return None

    # Defer to objective_contest if drake/baron is imminent.
    if _objective_spawns(snapshot, game_time, 5, 60):
        return None

    # Resolve self team so we know which side is "enemy".
    all_players = _all_players(snapshot)
    self_team = _self_team(snapshot)
    if not self_team:
        return None
    enemy_team = "CHAOS" if self_team == "ORDER" else "ORDER"

    # Find the enemy JG: enemy-team player with Smite.
    enemy_jg_name = jg_champ = ""
    for p in all_players:
        if p.get("team") != enemy_team:
            continue
        if _enemy_has_smite(p):
            jg_champ = _as_str(p.get("championName"))
            # Same order as vision_tracker's summoner_name, which it must equal.
            enemy_jg_name = (_as_str(p.get("summonerName"))
                             or _as_str(p.get("riotIdGameName")) or jg_champ)
            break
    if not enemy_jg_name:
        return None

    # vision_tracker keys enemies by champion and stores the player name in
    # summoner_name. The name goes first: a player can be called "Lux".
    enemies = _enemies(vision_state)
    jg = next((e for e in enemies.values()
               if e.get("summoner_name") == enemy_jg_name), None)
    jg = jg or enemies.get(jg_champ) or enemies.get(enemy_jg_name)
    if not jg or jg.get("is_dead") or jg.get("visible"):
        return None
    missing_for = _num(jg.get("missing_for_s"))
    if missing_for is None or missing_for < 20:
        return None
    last_zone = _as_str(jg.get("last_seen_zone"))
    # Likely-ganking signal: last seen OUTSIDE their own jungle. Seen nowhere
    # is no signal.
    if not last_zone or _is_enemy_jungle_zone(last_zone, enemy_team):
        return None

    bucket = int(game_time // 90)
    return Decision(
        id=f"jungler_gank:{bucket}",
        type="jungler_gank",
        title=f"Enemy JG missing {int(missing_for)}s - gank or invade?",
        subtitle=f"{jg.get('champion') or 'Jungler'} last seen {last_zone}",
        options=["safe", "punish"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=game_time + 25,
        context={
            "jungler_name": enemy_jg_name,
            "missing_for_s": round(missing_for, 1),
            "last_seen_zone": last_zone,
        },
    )


# -- Detector: throwing-lead (ADR-007 s169) ------------------------------------

@register_detector
def detect_throwing_lead(
    snapshot: dict, vision_state: dict
) -> Optional[Decision]:
    """ADR-007 s169: player previously ahead, now losing tempo. Heuristic:
    self has >=2 deaths in the last 90s AND the death events were within a
    cluster (<=45s between first and last). Bucketed to 120s windows.

    Stateless: relies only on the events list in `snapshot`. Doesn't need
    a gold-history tracker - death-cluster IS the throwing signal."""
    game_time = _game_time(snapshot)
    if game_time < 480:   # 8 min - early-game deaths happen, not "throwing"
        return None

    all_players = _all_players(snapshot)
    me = _self_rows(snapshot)
    if len(me) != 1:
        return None

    events = _events(snapshot)
    window_start = game_time - 90
    my_deaths_t: list[float] = []
    for ev in events:
        if ev.get("EventName") != "ChampionKill":
            continue
        if _rows_named(all_players, ev.get("VictimName")) != me:
            continue        # somebody else, or a name two players share
        t = _past_event_t(ev, game_time)
        if t is not None and t >= window_start:
            my_deaths_t.append(t)

    if len(my_deaths_t) < 2:
        return None

    my_deaths_t.sort()
    spread = my_deaths_t[-1] - my_deaths_t[0]
    if spread > 45:
        # Two deaths >45s apart isn't a cluster - just bad luck.
        return None

    bucket = int(game_time // 120)
    return Decision(
        id=f"throwing_lead:{bucket}",
        type="throwing_lead",
        title=f"{len(my_deaths_t)} deaths in {int(spread)}s - reset?",
        subtitle="Two deaths inside a 45s window. Stop chasing, freeze lane,"
                 " group with team.",
        options=["reset", "force"],
        created_at_unix=time.time(),
        created_at_game_time=game_time,
        expires_at_game_time=game_time + 60,
        context={
            "death_count": len(my_deaths_t),
            "death_spread_s": round(spread, 1),
            "last_death_at_s": round(my_deaths_t[-1], 1),
        },
    )


# -- Store ---------------------------------------------------------------------

class DecisionStore:
    """Atomic file-backed pending list + append-only history log.

    `reconcile()` and `record_choice()` use `_decisions_critical_section()`
    (threading.Lock + portalocker file lock) because the loop runs in the
    Phase 3 supervisor process while record_choice runs in the RC dashboard
    handler - see Tier 3 #15."""

    def __init__(self, pending_path: Path = _PENDING_PATH,
                 log_path: Path = _LOG_PATH) -> None:
        self._pending_path = pending_path
        self._log_path = log_path

    def list_pending(self) -> list[dict]:
        """Pending decisions, always a list of dicts carrying a string id.

        Lane-8 cycle 12: this returned whatever the file parsed to. Every
        one of its five consumers (reconcile, record_choice, _apply_rate_cap,
        dashboard/routes_diag.py, dashboard/routes_metrics.py) assumes a list
        of id-carrying dicts, so a file holding any other JSON - `{}`, `null`,
        a bare string, a list of ints - wedged reconcile() with a TypeError
        on `d["id"]` INSIDE the loop's broad except, on every tick, forever,
        without ever repairing the file. To be accurate about WHY that is
        worth guarding, since the first draft of this note overstated it:
        `_write_pending` is the SOLE writer in the tree, so a bad shape can
        only arrive from outside it - a hand edit, a truncated or restored
        file, a half-copied data/ directory. Rare, but the failure it caused
        was permanent and silent, which is the combination worth a cheap
        filter. Filtering here (rather than raising) also repairs the bad
        state: the next reconcile() writes a well-formed list back over it."""
        try:
            raw = json.loads(_read_polled(self._pending_path))
        # RM-291A: UnicodeDecodeError is a ValueError, not an OSError.
        # RecursionError: JSON nested too deep.
        except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError,
                RecursionError):
            return []
        except OSError as exc:
            _log.debug("pending read failed: %s", exc)
            return []
        if not isinstance(raw, list):
            _log.warning("pending file is %s, not a list - treating as empty",
                         type(raw).__name__)
            return []
        items = [d for d in raw
                 if isinstance(d, dict) and isinstance(d.get("id"), str)]
        if len(items) != len(raw):
            _log.warning("pending file: dropped %d malformed entr%s",
                         len(raw) - len(items),
                         "y" if len(raw) - len(items) == 1 else "ies")
        return items

    def _write_pending(self, items: list[dict]) -> bool:
        # Lane-8 cycle 12: this used a bare `tmp.replace()`. On Windows that
        # raises PermissionError (WinError 5) while a reader holds the
        # destination open, and PermissionError IS an OSError, so the write
        # was swallowed below at debug level. decisions_pending.json is read
        # cross-process by dashboard/routes_diag.py and routes_metrics.py, so
        # that contention is routine BY DESIGN. The measured consequence was
        # in record_choice(): the JSONL entry was appended and the decision
        # then silently stayed pending, so one decision logged twice and
        # never cleared. core.polled_json.atomic_write_json is the canonical
        # answer already in the tree (bounded backoff, ~275 ms, then raise).
        try:
            atomic_write_json(self._pending_path, items)
            return True
        # mkdir / write_text / os.replace raise OSError; json.dumps raises
        # TypeError on a non-serializable decision field and ValueError on a
        # circular ref or out-of-range float; with_suffix raises ValueError on
        # a malformed suffix. Those are every raising statement.
        except (OSError, TypeError, ValueError) as exc:
            # WARNING, not debug: a dropped write means the pending list on
            # disk no longer matches reality, and record_choice() depends on
            # the return value to stay consistent.
            _log.warning("pending write failed: %s", exc)
            return False

    def reconcile(self, fresh: list[Decision], game_time: float,
                  answers_from: dict[str, float] | None = None) -> bool:
        """Merge newly-detected decisions into the pending list.

        The rules:

        - keep any pending decision whose id appears in `fresh` (still triggering)
        - drop pending decisions whose expires_at_game_time < game_time
        - drop pending decisions whose id no longer appears in `fresh`
          (condition lifted - e.g., enemies became visible again)
        - add new ids from `fresh`, except one answered since its time in
          `answers_from` (id -> unix time): the dashboard may have recorded
          the answer after the caller last read the pending list

        Returns:
            False when the list could not be written.

        """
        fresh_ids = {d.id for d in fresh}
        since = answers_from or {}
        with _decisions_critical_section():
            current = self.list_pending()
            # 1) keep + drop
            kept: list[dict] = []
            for d in current:
                if d["id"] not in fresh_ids:
                    continue   # condition no longer holds
                # Coerced: a null here raised on every tick, unrepaired.
                if _as_float(d.get("expires_at_game_time")) < game_time:
                    continue   # auto-expired
                kept.append(d)
            kept_ids = {d["id"] for d in kept}
            # 2) add new
            for d in fresh:
                if d.id in kept_ids or (
                        d.id in since
                        and self.answered_since(d.id, since[d.id])):
                    continue
                kept.append(d.to_dict())
            return self._write_pending(kept)

    def record_coach_choice(self, *, choice_key: str, choice_label: str,
                            confidence: str, source_tag: str,
                            game_context: dict | None = None) -> Optional[dict]:
        """Append a coach A/B tutoring choice to the decision log.

        Coach choices have no pending-state lifecycle (the user clicks one
        and it is logged immediately for post-game replay); they share the
        same JSONL ledger as objective-contest decisions, distinguished by
        ``type="coach_choice"``. Returns the recorded entry, or None when
        nothing was written.

        s144 true-audit cycle 82: this swallowed every failure and returned
        the entry anyway, so POST /api/coach-choice answered 200 {"ok": true}
        for a click that never reached the log and its own error branch was
        dead. It also appended OUTSIDE the critical section that
        record_choice() appends to this same file under (a Windows O_APPEND
        is seek-then-write, so unserialized appenders can interleave), and
        json.dumps let NaN / Infinity through as a non-strict-JSON line.
        The line is now serialized strictly BEFORE the file is opened, so a
        refused value writes nothing, and the append runs under the lock."""
        entry = {
            "type": "coach_choice",
            "ts_unix": time.time(),
            "choice_key": choice_key,
            "choice_label": choice_label,
            "confidence": confidence,
            "source_tag": source_tag,
            "game_context": game_context or {},
        }
        try:
            # TypeError: a non-serializable value; ValueError: NaN /
            # Infinity (allow_nan=False) or a circular reference.
            line = json.dumps(entry, allow_nan=False) + "\n"
        except (TypeError, ValueError) as exc:
            _log.warning("coach_choice not logged - unserializable entry: %s",
                         exc)
            return None
        with _decisions_critical_section():
            try:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8",
                                         newline="\n") as f:
                    f.write(line)
            except OSError as exc:
                _log.warning("coach_choice log append failed: %s", exc)
                return None
        return entry

    def record_choice(self, decision_id: str, choice: str,
                      extra: Optional[dict] = None) -> Optional[dict]:
        """Move a pending decision to the log with the player's choice.
        Returns the recorded entry or None if id not found."""
        with _decisions_critical_section():
            current = self.list_pending()
            match = None
            remaining = []
            for d in current:
                if d["id"] == decision_id and match is None:
                    match = d
                else:
                    remaining.append(d)
            if match is None:
                return None
            entry = {
                **match,
                "choice": choice,
                "decided_at_unix": time.time(),
                "extra": extra or {},
            }
            # Serialized before anything is written: a value json refuses
            # raised after the pending write, losing the choice.
            try:
                line = json.dumps(entry, allow_nan=False) + "\n"
            except (TypeError, ValueError) as exc:
                _log.warning("record_choice %s: unserializable entry, choice "
                             "not recorded: %s", decision_id, exc)
                return None
            # Lane-8 cycle 12: the JSONL append used to run FIRST, and the
            # pending write's failure was swallowed. Under a concurrent
            # reader that produced the worst of both - the choice was logged
            # AND the decision stayed pending, so the next click logged it a
            # second time. Removing it from pending is what makes the choice
            # final, so that has to succeed before anything is recorded.
            #
            # The invariant both orderings must preserve: a decision is
            # either STILL PENDING (retryable) or LOGGED EXACTLY ONCE. Never
            # both, and never neither. So a failed pending write records
            # nothing, and a failed log append puts the decision BACK - the
            # adversarial pass on this slice caught the version that returned
            # `entry` after a failed append, which silently satisfied
            # "neither" and reported success to the caller.
            if not self._write_pending(remaining):
                _log.warning("record_choice %s: pending write failed, "
                             "choice not recorded", decision_id)
                return None
            try:
                self._log_path.parent.mkdir(parents=True, exist_ok=True)
                with self._log_path.open("a", encoding="utf-8",
                                         newline="\n") as f:
                    f.write(line)
            except OSError as exc:
                _log.warning("decisions_log append failed: %s - restoring %s "
                             "to pending", exc, decision_id)
                if not self._write_pending(current):
                    # Both writes failed: the decision is gone from disk and
                    # unlogged. Nothing further can be done here, but it must
                    # not be reported as a recorded choice.
                    _log.error("record_choice %s: log append AND pending "
                               "restore both failed - choice LOST", decision_id)
                return None
            return entry

    def answered_since(self, decision_id: str, since_unix: float) -> bool:
        """Return True when the log holds a choice for this id, made this game.

        Ids repeat across games ("objective_contest:Dragon:300"), so only a
        decision created at or after `since_unix` counts. An unreadable log
        or line answers nothing.
        """
        try:
            text = self._log_path.read_text(encoding="utf-8",
                                            errors="replace")
        except OSError:
            return False
        for line in text.splitlines():
            if decision_id not in line:
                continue
            try:
                entry = _as_dict(json.loads(line))
            except (ValueError, RecursionError):
                continue
            created = _num(entry.get("created_at_unix"))
            if (entry.get("id") == decision_id and created is not None
                    and created >= since_unix):
                return True
        return False


# -- Loop ----------------------------------------------------------------------

class _LogGate:
    """Let a repeating failure through on change, then once a minute."""

    def __init__(self) -> None:
        self._sig: object = None
        self._last_m = 0.0

    # True when a failure with this signature should be logged.
    def opens(self, sig: object) -> bool:
        now_m = time.monotonic()
        if sig == self._sig and now_m - self._last_m < _RELOG_S:
            return False
        self._sig = sig
        self._last_m = now_m
        return True

    # Re-arm after a success; True when a failure had been logged.
    def clear(self) -> bool:
        had = self._sig is not None
        self._sig = None
        return had


class DecisionLoop:
    """Daemon thread: poll state, run detectors, reconcile pending."""

    def __init__(self, store: Optional[DecisionStore] = None,
                 poll_interval_s: float = _DEFAULT_POLL_S) -> None:
        self._store = store or DecisionStore()
        self._poll_s = poll_interval_s
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        # Per-game rate-cap state (reset on game-time reversal).
        self._game_decisions = 0
        # time.monotonic() of the most recent NEW emit, None before the
        # first. Monotonic, not wall: the min-gap window is measured inside
        # this process, and a backward wall step (NTP) made the gap negative
        # and dropped every new decision until wall time caught up (s144
        # true-audit cycle 29). None, not 0.0, because a monotonic clock may
        # read under _MIN_GAP_S shortly after boot.
        self._last_new_m: Optional[float] = None
        self._prev_game_time = 0.0      # for new-game detection
        # id -> the unix time from which an answer to it belongs to this game,
        # and the ids the player has answered. The answer lands in another
        # process, so it is read back from the log.
        self._answers_from: dict[str, float] = {}
        self._answered: set[str] = set()
        # When this loop saw the current game start; 0.0 when it joined one.
        self._match_seen_unix = 0.0
        # ADR-007 (s169): heartbeat counter - increments on each successful
        # eval-with-fresh-state, resets when a new game is detected. Exposed
        # via heartbeat() for the dashboard #trigger-pill so the operator
        # can glance over and confirm the loop is alive even when it's
        # silently deciding not to fire.
        self._eval_count = 0
        self._last_eval_unix = 0.0
        # Lane-8 cycle 12: detector exceptions were swallowed per-detector at
        # DEBUG while the pill went on reporting alive with a cleanly rising
        # counter. Measured: an upstream shape change (events.Events arriving
        # as a str) crashed 2 of 6 detectors on EVERY tick and nothing in the
        # heartbeat could say so. The pill exists precisely so the operator
        # can tell "alive and deciding not to fire" from dead - it must also
        # separate that from "alive and crashing".
        self._detector_errors = 0
        self._last_detector_error: Optional[str] = None
        # Log-spam control: the loop ticks at 1 Hz, so one persistent failure
        # would otherwise write ~3600 WARNING lines an hour.
        self._detector_gate = _LogGate()
        self._tick_gate = _LogGate()
        self._heartbeat_gate = _LogGate()
        self._heartbeat_lock = threading.Lock()

    def store(self) -> DecisionStore:
        return self._store

    def start_background(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._loop, name="decision-detector", daemon=True)
        self._thread.start()
        _log.info("decision_detector started (poll=%.2fs, detectors=%d)",
                  self._poll_s, len(DECISION_REGISTRY))

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)

    def _fetch_snapshot(self) -> tuple[Optional[dict], float]:
        # 2026-05-01: pulled off direct HTTP onto the shared liveclient_cache
        # (core/liveclient_cache.py) so a single background poll feeds all
        # consumers instead of each thread hitting the relay on its own.
        from core.liveclient_cache import get as _lc_get
        snap = _lc_get()
        if snap.data is None:
            return None, 0.0
        return snap.data, snap.age_s

    def _read_vision_state(self) -> dict:
        try:
            state = _as_dict(
                json.loads(_read_polled(_VISION_STATE)))
        except Exception:  # noqa: BLE001
            return {}
        if is_stale(state.get("t_now"), _VISION_MAX_AGE_S):
            return {}
        return state

    def _apply_rate_cap(self, fresh: list[Decision]) -> list[Decision]:
        """Drop NEW decision ids past the per-game cap or before the
        min-gap window. Existing pending ids pass through unconditionally
        so an active decision never gets evicted by the cap. An id the
        player already answered this game is dropped: its detector keeps
        firing for the rest of the window, so the same question used to come
        back after the min-gap and take a second slot of the cap."""
        if not fresh:
            return fresh
        existing_ids = {d["id"] for d in self._store.list_pending()}
        kept: list[Decision] = []
        now = time.monotonic()
        for d in fresh:
            # Counted from the start of the game, not from the first emit: a
            # restarted loop has emitted nothing, yet the player may have
            # answered. A clock that was skipped ahead puts that start too
            # early, so it is never taken before the start this loop saw.
            since = self._answers_from.setdefault(d.id, max(
                d.created_at_unix - d.created_at_game_time,
                self._match_seen_unix))
            if d.id in existing_ids:
                kept.append(d)            # already pending - pass through
                continue
            if self._game_decisions >= _MAX_PER_GAME:
                _log.debug("rate-cap: dropping %s (per-game max)", d.id)
                continue
            if (self._last_new_m is not None
                    and now - self._last_new_m < _MIN_GAP_S):
                _log.debug("rate-cap: dropping %s (min-gap)", d.id)
                continue
            if d.id in self._answered:
                continue
            if self._store.answered_since(d.id, since):
                self._answered.add(d.id)
                continue
            kept.append(d)
            self._game_decisions += 1
            self._last_new_m = now
        return kept

    def _observe_clock(self, snap: dict) -> float:
        """Return the game clock, forgetting the last match when it jumps back.

        An unreadable clock is not a new match: it reads 0.0, which used to
        clear the cap and the counter mid-game.
        """
        game_time = _game_time(snap)
        if _num(_game_data(snap).get("gameTime")) is None:
            return game_time
        # A backwards jump is a new match, or a resync from 0.
        if game_time + 5 < self._prev_game_time:
            self._game_decisions = 0
            self._last_new_m = None
            self._answers_from.clear()
            self._answered.clear()
            self._match_seen_unix = time.time()
            # ADR-007 (s169): the dashboard pill starts from 0 each game.
            with self._heartbeat_lock:
                self._eval_count = 0
                self._detector_errors = 0
                self._last_detector_error = None
        self._prev_game_time = game_time
        return game_time

    def _publish(self, fresh: list[Decision], game_time: float) -> None:
        """Cap the fresh decisions and write the pending list.

        A decision that never reached the file was never shown, so it spends
        neither a per-game slot nor the min-gap.
        """
        budget = (self._game_decisions, self._last_new_m)
        written = False
        try:
            written = self._store.reconcile(
                self._apply_rate_cap(fresh), game_time, self._answers_from)
        finally:
            if not written:
                self._game_decisions, self._last_new_m = budget

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                snap, age = self._fetch_snapshot()
                if snap is None or age > _RELAY_MAX_AGE_S:
                    # No game (or stale) - clear any stale pending and idle.
                    if self._store.list_pending():
                        self._store.reconcile([], game_time=10**9)
                    self._stop.wait(self._poll_s)
                    continue
                vs = self._read_vision_state()
                # RM-318: same coercion the detectors use. This read sat
                # OUTSIDE the per-detector try/except, so a retyped
                # gameTime raised into the loop's own broad handler and
                # skipped the whole tick - reconcile included - rather
                # than costing one detector.
                game_time = self._observe_clock(snap)
                fresh: list[Decision] = []
                failed: list[tuple[str, str]] = []
                last_error: Optional[str] = None
                for fn in DECISION_REGISTRY:
                    try:
                        d = fn(snap, vs)
                        if d is not None:
                            fresh.append(d)
                    except Exception as exc:  # noqa: BLE001
                        failed.append((fn.__name__, type(exc).__name__))
                        # Truncated: this string is served by
                        # /api/decisions/heartbeat, and an exception message
                        # can quote snapshot data (a Riot ID in a KeyError).
                        last_error = (
                            f"{fn.__name__}: {type(exc).__name__}: "
                            f"{exc}"[:_MAX_ERR_CHARS]
                        )
                        _log.debug("detector %s failed: %s", fn.__name__, exc)
                if failed:
                    # A detector crashing is a shape change upstream, not a
                    # debug detail. The signature leaves the message out: one
                    # that quotes the snapshot changes on every tick.
                    if self._detector_gate.opens(tuple(failed)):
                        _log.warning(
                            "%d/%d detectors failed this eval (last: %s)",
                            len(failed), len(DECISION_REGISTRY), last_error)
                elif self._detector_gate.clear():
                    _log.info("detectors recovered - all %d evaluating again",
                              len(DECISION_REGISTRY))
                self._publish(fresh, game_time)
                # Heartbeat: bump AFTER a successful eval cycle, then
                # persist so the dashboard (RC main process) can read it.
                with self._heartbeat_lock:
                    self._eval_count += 1
                    self._last_eval_unix = time.time()
                    self._detector_errors = len(failed)
                    self._last_detector_error = last_error
                self._write_heartbeat()
                if self._tick_gate.clear():
                    _log.info("decision loop recovered")
            except Exception as exc:  # noqa: BLE001
                # The heartbeat stops here, so the pill reads dead: the log
                # must say why.
                kind = type(exc).__name__
                if self._tick_gate.opens(kind):
                    _log.warning("decision loop tick failed: %s",
                                 f"{kind}: {exc}"[:_MAX_ERR_CHARS])
            self._stop.wait(self._poll_s)

    def _write_heartbeat(self) -> None:
        """Persist heartbeat to data/decisions_heartbeat.json so the
        dashboard handler in the RC main process can read it without
        IPC into the Phase 3 supervisor. Atomic via tmp + replace."""
        # Same WinError-5 hazard as DecisionStore._write_pending - the
        # dashboard polls this file at ~2 Hz from the RC main process, so a
        # bare replace dropped heartbeats whenever a poll overlapped a write.
        try:
            atomic_write_json(_HEARTBEAT_PATH, self.heartbeat())
        except (OSError, TypeError, ValueError) as exc:
            if self._heartbeat_gate.opens(type(exc).__name__):
                _log.warning("heartbeat write failed: %s", exc)
        else:
            self._heartbeat_gate.clear()

    def heartbeat(self) -> dict:
        """ADR-007 (s169): glanceable liveness snapshot for the dashboard
        pill. Pure read; safe to call from the dashboard handler thread.

        Returns:
            counter:             eval cycles in current match (resets on new game)
            last_eval_unix:      wall-clock time of most recent eval
            age_s:               seconds since last eval (None if never ran)
            alive:               bool - true when -2 <= age_s < 5 (jitter; see _liveness)
            game_time:           last observed game_time (0 when no game)
            detectors:           count of registered detectors
            detector_errors:     detectors that raised during the last eval
            last_detector_error: "<fn>: <ExcType>: <msg>" for the last one

        """
        with self._heartbeat_lock:
            count = self._eval_count
            last = self._last_eval_unix
            game_t = self._prev_game_time
            errors = self._detector_errors
            last_err = self._last_detector_error
        age_s, alive = _liveness(last, time.time())
        return {
            "counter": count,
            "last_eval_unix": last if last > 0 else None,
            "age_s": round(age_s, 2) if age_s is not None else None,
            "alive": alive,
            "game_time": round(game_t, 1),
            "detectors": len(DECISION_REGISTRY),
            "detector_errors": errors,
            "last_detector_error": last_err,
        }


def _liveness(last: object, now: float) -> tuple[Optional[float], bool]:
    """(age_s, alive) for a heartbeat `last_eval_unix` aged at `now`.

    The stamp is wall-clock and read_heartbeat() ages it in another process
    (RM-269 class), so the stale decision routes through
    core.relay_age.is_stale: a stamp from the FUTURE beyond its jitter
    tolerance (a backward NTP step after the write) is NOT alive. Before
    s144 true-audit cycle 29 a negative age read alive, so a dead loop
    reported alive until wall time caught up. A stamp that is not a finite
    positive number (bool, text, null, 0, inf from a JSON 1e400, an int too
    large for a float) means "never ran": age None, not alive - the route
    serialises age_s, and an inf there became the non-JSON token -Infinity.
    The age is still reported when negative, as the diagnostic.
    """
    if isinstance(last, bool) or not isinstance(last, (int, float)):
        return None, False
    try:
        stamp = float(last)
    except OverflowError:
        return None, False
    if not math.isfinite(stamp) or stamp <= 0:
        return None, False
    age = now - stamp
    alive = age < _ALIVE_S and not is_stale(stamp, _ALIVE_S, now)
    return age, alive


# Module singleton
_singleton: Optional[DecisionLoop] = None


def get_loop() -> DecisionLoop:
    global _singleton
    if _singleton is None:
        _singleton = DecisionLoop()
    return _singleton


def read_heartbeat() -> dict:
    """ADR-007 (s169): file-backed heartbeat read for the dashboard
    handler (RC main process - separate from the Phase 3 supervisor
    process that owns the loop singleton).

    Returns the same shape as DecisionLoop.heartbeat(); when the file
    doesn't exist yet (no eval has run since boot) returns a sentinel
    with alive=False so the dashboard pill still renders something
    meaningful.

    Recomputes age_s + alive at read time so the dashboard can detect
    the supervisor stopping (stale file, alive flips False) without the
    loop re-writing on every tick."""
    def _sentinel() -> dict:
        return {
            "counter": 0,
            "last_eval_unix": None,
            "age_s": None,
            "alive": False,
            "game_time": 0.0,
            "detectors": len(DECISION_REGISTRY),
            "detector_errors": 0,
            "last_detector_error": None,
        }

    try:
        raw = json.loads(_read_polled(_HEARTBEAT_PATH))
    # RM-291A: UnicodeDecodeError is a ValueError, not an OSError.
    # RecursionError: JSON nested too deep.
    except (FileNotFoundError, UnicodeDecodeError, json.JSONDecodeError,
            RecursionError):
        return _sentinel()
    except OSError as exc:
        _log.debug("heartbeat read failed: %s", exc)
        return _sentinel()
    if not isinstance(raw, dict):
        _log.warning("heartbeat file is %s, not a dict", type(raw).__name__)
        return _sentinel()
    # A file written by a pre-cycle-12 loop carries neither new key; the
    # dashboard route reads this shape directly, so backfill rather than
    # let it KeyError.
    raw.setdefault("detector_errors", 0)
    raw.setdefault("last_detector_error", None)
    age_s, alive = _liveness(raw.get("last_eval_unix"), time.time())
    raw["age_s"] = round(age_s, 2) if age_s is not None else None
    raw["alive"] = alive
    if age_s is None:
        raw["last_eval_unix"] = None
    return raw
