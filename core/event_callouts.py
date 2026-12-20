# arch: deterministic event-milestone callout table | section=core | frozen=no
"""Deterministic event-milestone callout DB (no LLM, no network, no engine).

PURPOSE
    Precomputed objective / spike timing callouts so live coaching can
    surface "next drake 5:00 / your lvl-6 spike / 3-item powerspike /
    baron 20:00" WITHOUT a Claude Haiku call. Pure: every output is a
    function of (mode, game_time_s, level, legendary_count).

WHY a static table and not the live timer
    RC already reads live objective timers (`obj_timers_dict`) from the
    LiveClient API. This module is the *schedule* a coach reads to
    pre-warn the operator BEFORE the live timer ticks (e.g. "drake spawns
    5:00 - set up vision" surfaced at 4:30) and to flag level/item
    powerspikes the live timer feed does not carry at all. The two are
    complementary: live timer = ground truth once a thing exists; this
    table = the deterministic schedule + spike windows.

TIMING SOURCES (Summoner's Rift)
    ONE authoritative cited schedule: core/sr_schedule.py (s156 S5). Every
    SR timer below is imported from it, and each row there carries a status
    (official / recorded / unverified / removed) and a source (Riot patch
    note URL + date, or a recorded RC timeline bound). Current values
    (patch 26.x, season 2026): first drake 5:00, drake respawn 5:00,
    Voidgrubs 8:00 once (no respawn), Rift Herald 15:00, Baron 20:00 and
    6:00 respawn. Atakhan was REMOVED in 26.1 and turret plates are
    PERMANENT since 26.1 (no 14:00 fall), so neither has a schedule row.
    The previous header cited the gated wiki, Herald 14:00 and plates
    14:00; none of those is true any more.

    ARAM (Howling Abyss) has NO neutral objectives - the ARAM coach
    prompt itself states "No dragon/baron/rift herald - only towers and
    Nexus matter" (coaches/aram_coach.py). So the ARAM milestone set is
    spike levels + first-item only; map objectives are SR-only.

    Arena (CHERRY) is round-based with no map objectives - spike levels
    + item spikes only.

CHAMPION SPIKES (mode-agnostic, level- and item-driven)
      - Level 6 .... ult unlocked (first all-in spike)
      - Level 11 ... ult rank 2 + most kits online
      - Level 16 ... ult rank 3 (max ult)
      - 1 item ..... first completed item (mythic-equivalent spike)
      - 2 item ..... two-item spike
      - 3 item ..... three-item spike (peak mid-game)
"""
from __future__ import annotations

import math
from typing import Optional

# ---------------------------------------------------------------------------
# Canonical Summoner's Rift objective schedule (seconds). SR-only.
# Each entry: tag -> (spawn_s, line, cadence_s_or_None).
# cadence_s set => the objective respawns on that cadence after spawn_s
# (used so a single drake "tag" keeps producing the *next* drake ETA as
# the game runs long). cadence None => one-shot (grubs, herald, baron).
# ---------------------------------------------------------------------------
# Canonical SR epic-objective schedule (seconds): core/sr_schedule.py is the ONE
# cited source. The served callout path (this module), the vision-gated contest
# detector (core.decision_detector), macro_context and the snapshot normalizer
# all read the SAME constants so they can never drift.
import core.sr_schedule as _sched  # noqa: E402

SR_DRAGON_FIRST_S = _sched.DRAGON_FIRST_S      # 5:00 first drake
SR_DRAGON_RESPAWN_S = _sched.DRAGON_RESPAWN_S  # 5:00 after a take
SR_BARON_FIRST_S = _sched.BARON_FIRST_S        # 20:00 first Baron
SR_BARON_RESPAWN_S = _sched.BARON_RESPAWN_S    # 6:00 after a take

# Back-compat aliases used by the static schedule table below.
_SR_FIRST_DRAGON_S = SR_DRAGON_FIRST_S
_SR_DRAGON_CADENCE_S = SR_DRAGON_RESPAWN_S
_SR_VOIDGRUBS_S = _sched.VOIDGRUBS_FIRST_S            # 8:00, spawns once
_SR_VOIDGRUBS_END_S = _sched.VOIDGRUBS_WINDOW_END_S   # unverified bound
_SR_RIFT_HERALD_S = _sched.HERALD_FIRST_S             # 15:00
_SR_BARON_S = SR_BARON_FIRST_S
_SR_HERALD_DESPAWN_S = _sched.HERALD_DESPAWN_S        # unverified; 19:45 refuted
# RM-306: Elder exists only after Dragon Soul; it spawns after the
# soul-securing drake and respawns after an Elder take (both unverified).
_SR_ELDER_AFTER_SOUL_S = _sched.ELDER_AFTER_SOUL_S
_SR_ELDER_RESPAWN_S = _sched.ELDER_RESPAWN_S
_INHIB_RESPAWN_S = _sched.INHIB_RESPAWN_S

# RM-305: epic monsters STAND in their pit until killed. tag -> despawn time
# (None = stays until taken). A take event retires the row via
# _dynamic_epic_callouts (baron/elder respawn timers, herald gone for the
# game; grubs retire after the third take).
_PERSISTENT_UNTIL_S: dict[str, Optional[float]] = {
    "grubs": _SR_VOIDGRUBS_END_S,
    "herald": _SR_HERALD_DESPAWN_S,
    "baron": None,
    "elder": None,
}

# Epic-monster team-buff durations (seconds), from core/sr_schedule.py (both
# UNVERIFIED legacy values: the 26.1 notes state no duration). Keyed PER
# objective so each countdown is correct-by-construction rather than one
# averaged window. Elemental drakes grant no expiring team buff, so they are
# deliberately absent.
_BARON_BUFF_S = _sched.BARON_BUFF_S
_ELDER_BUFF_S = _sched.ELDER_BUFF_S
_EPIC_BUFF_S: dict[str, float] = {"baron": _BARON_BUFF_S, "elder": _ELDER_BUFF_S}

# Per (objective, side) epic-buff directive. The SIDE is the whole value - the
# correct response inverts on who holds the buff - so a side-less buff is dropped
# rather than rendered ambiguously. <= 10 words, ASCII, " - " clause break.
_EPIC_BUFF_LINES: dict[tuple[str, str], str] = {
    ("baron", "ally"):  "Baron buff - take towers and objectives now",
    ("baron", "enemy"): "Enemy baron - defend, do not face-check",
    ("elder", "ally"):  "Elder buff - force the fight now",
    ("elder", "enemy"): "Enemy elder - disengage, avoid the fight",
}

# Live Client inhibitor structure-name lane token -> label. Best-effort: an
# unrecognized name yields no lane, so the callout stays generic and a naming
# convention change can never produce a WRONG lane.
_INHIB_LANE_BY_TOKEN: dict[str, str] = {"L": "top", "C": "mid", "R": "bot"}

# Plates (permanent since 26.1) and Atakhan (removed in 26.1) have NO row. The
# elder row only carries the line text: Elder is soul-driven and always claimed
# by _dynamic_epic_callouts, so its spawn column is never read.
_SR_OBJECTIVES: tuple[tuple[str, float, str, Optional[float]], ...] = (
    ("dragon",  _SR_FIRST_DRAGON_S, "Drake spawns 5:00 - set up vision", _SR_DRAGON_CADENCE_S),
    ("grubs",   _SR_VOIDGRUBS_S,    "Voidgrubs 8:00 - one wave only",    None),
    ("herald",  _SR_RIFT_HERALD_S,  "Rift Herald 15:00 - ward river",    None),
    ("baron",   _SR_BARON_S,        "Baron up 20:00 - ward river",       None),
    ("elder",   _SR_ELDER_AFTER_SOUL_S, "Elder Dragon up - group for it", None),
)

# ---------------------------------------------------------------------------
# Champion power spikes (mode-agnostic). Level + item driven.
# ---------------------------------------------------------------------------
_SPIKE_LEVELS: tuple[int, ...] = (6, 11, 16)
_SPIKE_LEVEL_LINES: dict[int, str] = {
    6:  "Your lvl-6 spike - look for all-in",
    11: "Your lvl-11 spike - ult rank 2",
    16: "Your lvl-16 spike - max ult power",
}

_SPIKE_ITEMS: tuple[int, ...] = (1, 2, 3)
_SPIKE_ITEM_LINES: dict[int, str] = {
    1: "1-item spike - fight on cooldowns up",
    2: "2-item spike - force fights now",
    3: "3-item spike - your peak mid-game",
}

# Recall-affordability: a back-timing callout fires only when current gold has
# reached the cost of the NEXT item in the build order. gold >= cost is a hard
# fact (not a prediction), so this is a correct-by-construction directive - the
# next item + its cost are passed in by the caller (which reads the precomputed
# build-order tables + item catalog), keeping this module pure.
_RECALL_KIND = "recall"

# Modes that have neutral map objectives. Only Summoner's Rift.
_OBJECTIVE_MODES: frozenset[str] = frozenset({"sr"})

# Modes that have lane structures (turrets/inhibitors) to siege. SR + ARAM
# (Howling Abyss has a single lane with turrets + an inhibitor); Arena's ring
# has none, so the instant siege callout never fires there.
_SIEGE_MODES: frozenset[str] = frozenset({"sr", "aram"})

# Modes where recalling to fountain is a real mechanic. Only Summoner's Rift
# (ARAM has no recall; Arena has no fountain; Brawl is death-only buy).
_RECALL_MODES: frozenset[str] = frozenset({"sr"})

# A structure that fell within this many seconds is a LIVE siege moment - the
# instant deterministic callout fires so coaching is on-screen immediately,
# bridging the multi-second Haiku coach latency during a base push (the slow
# "base-attack tick" was just inherent Haiku latency; this is the no-LLM bridge).
_SIEGE_RECENCY_S: float = 30.0

# Modes this table understands at all. Unknown -> [] (fail-soft).
_KNOWN_MODES: frozenset[str] = frozenset({"sr", "aram", "arena"})


def _finite(value: object) -> Optional[float]:
    """Coerce to a FINITE float, or None. The ONE numeric entry point here.

    WHY THIS EXISTS (lane 8 cycle 44). Every numeric coercion in this module
    used to be a bare ``float(...)`` guarded by ``except (TypeError,
    ValueError)``. That guard catches a string and a None and does NOT catch
    NaN or +/-Infinity, because ``float('nan')`` SUCCEEDS - so the two values
    the module cannot actually use were exactly the two its fail-soft guard
    let through. Two measured consequences:

      - ``next_callouts`` RAISED on a non-finite clock:
        ``int(elapsed_since_first // cadence_s)`` raised ValueError on NaN,
        and ``int(level)`` raised OverflowError on Infinity, which the
        ``(TypeError, ValueError)`` handler does not catch either. Both
        callers in ``dashboard/_deterministic_coaching.py`` (the inline and
        the background build) swallow that with a bare ``except Exception`` and no
        log line, so the whole deterministic coaching result blanked
        silently and the warm path served the last good value indefinitely.

      - a non-finite ``down_at_s`` on ONE event produced ``eta_s: nan``, and
        the ``json.dumps(_timed_build_state())`` in dashboard/routes_state.py
        dumps the state at the default
        ``allow_nan=True``, emitting a bare ``NaN`` token. That is not valid
        JSON and browser ``JSON.parse`` throws on it, so one bad event field
        blanked the ENTIRE dashboard, not just the callout panel. This repo
        already rejects that token with ``allow_nan=False`` in five modules
        (``_send_json`` in agents/_supervisor_http.py, ``_atomic_write_json``
        in performance_tracker.py and three more); this module was
        manufacturing it.

    Booleans are rejected on purpose. ``float(True)`` is 1.0, which would let
    a bool masquerade as a one-second clock; two sites here already excluded
    bool by hand and this makes that uniform rather than site-by-site.
    """
    if isinstance(value, bool):
        return None
    try:
        coerced = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):
        return None
    return coerced if math.isfinite(coerced) else None


# The served clock is whole seconds (dashboard/_liveclient.py truncates
# gameTime) while event times are fractional, so a fresh kill can read up to a
# second ahead of it. Further ahead means the clock is missing (served as 0).
_CLOCK_SLACK_S = 2.0


def _after_clock(event_s: float, game_time_s: float) -> bool:
    """Return True when an event is stamped after the clock, so no ETA is known."""
    return event_s > game_time_s + _CLOCK_SLACK_S


def _norm_mode(mode: object) -> str:
    """Lowercase a mode string; non-str -> empty (fail-soft)."""
    if not isinstance(mode, str):
        return ""
    return mode.strip().lower()


def milestone_line(tag: object) -> str:
    """Return the short human line for a milestone tag.

    Accepts an objective tag (dragon/grubs/herald/baron/elder), a
    level-spike tag ("lvl6"/"lvl11"/"lvl16"), or an item-spike tag
    ("item1"/"item2"/"item3"). Unknown tag -> "" (never raises).
    """
    if not isinstance(tag, str):
        return ""
    t = tag.strip().lower()
    for otag, _spawn, line, _cad in _SR_OBJECTIVES:
        if otag == t:
            return line
    if t.startswith("lvl"):
        try:
            lv = int(t[3:])
        except ValueError:
            return ""
        return _SPIKE_LEVEL_LINES.get(lv, "")
    if t.startswith("item"):
        try:
            n = int(t[4:])
        except ValueError:
            return ""
        return _SPIKE_ITEM_LINES.get(n, "")
    return ""


# Window (seconds) after a spawn during which an objective still surfaces as
# "active" ("UP now") so the coach can call the contest, not just the pre-warn.
_OBJ_ACTIVE_WINDOW_S = 30.0

# One Voidgrub camp = three grubs (the Live Client emits one HordeKill each).
# Recorded 16.x timelines: exactly 3 HORDE kills per match, no second wave.
_GRUBS_PER_CAMP = 3


def _last_kill_t(objective_events: object, *, name: str,
                 elemental_only: bool = False) -> Optional[float]:
    """Latest ``down_at_s`` of a kill of ``name`` in the events list, or None.

    ``elemental_only`` (dragon) excludes the Elder dragon - an Elder take is not
    an elemental-drake respawn anchor (it has its own slower timer + a post-soul
    pit). Fail-soft: bad entries skipped."""
    if not isinstance(objective_events, list):
        return None
    last: Optional[float] = None
    for ev in objective_events:
        if not isinstance(ev, dict) or ev.get("name") != name:
            continue
        if elemental_only and not _is_elemental_drake(ev):
            continue
        t = _finite(ev.get("down_at_s"))
        if t is None:
            continue
        if last is None or t > last:
            last = t
    return last


def _respawn_rows(tag: str, anchor_s: float, delay_s: float,
                  game_time_s: float) -> list[dict]:
    """Build the ``tag`` row from a take, or [] when the take is after the clock."""
    if _after_clock(anchor_s, game_time_s):
        return []
    return [_schedule_row(tag, anchor_s + delay_s, game_time_s)]


def _schedule_row(tag: str, next_spawn: float, game_time_s: float) -> dict:
    """One objective row from an absolute next-spawn time: an upcoming ETA when
    the spawn is in the future, else an active 'UP now' row (eta_s <= 0)."""
    eta = next_spawn - game_time_s
    if eta > 0:
        return {"tag": tag, "line": milestone_line(tag),
                "eta_s": round(eta, 1), "kind": "objective"}
    return {"tag": tag, "line": _active_line(tag, milestone_line(tag)),
            "eta_s": round(eta, 1), "kind": "objective"}


def _dynamic_epic_callouts(objective_events: object,
                           game_time_s: float) -> tuple[list[dict], set]:
    """Real-take-driven drake/baron rows + the set of tags they CLAIM.

    Promotes the ``last_kill + respawn`` math (the same shape as
    ``core.decision_detector._next_objective_spawn``) into the served path so a
    drake/baron ETA tracks the actual take instead of the static game-start
    cadence. A claimed tag is skipped by the static schedule. Claims:
      - dragon: when Soul is already secured (>= 4 elemental drakes for one
        side, or any Elder take) the pit spawns Elder, so the elemental-drake
        row is SUPPRESSED (claimed, no row). Otherwise, when an elemental drake
        has been taken, the row keys off that take (last elemental kill + 300s).
      - baron: when a Baron has been taken, the row keys off it (last kill +
        360s) - which also gives Baron a real RESPAWN ETA the static one-shot
        schedule never had.
    Objectives with no kill yet are left to the static schedule (unclaimed).
    """
    rows: list[dict] = []
    # RM-306: Elder is ALWAYS claimed - it never runs on the static nominal
    # schedule, because it cannot exist before a soul is secured. Without
    # event data no soul can be shown, so no row.
    claimed: set = {"elder"}
    if not isinstance(objective_events, list) or not objective_events:
        return rows, claimed

    last_elder = _last_elder_kill_t(objective_events)
    soul_t = _soul_secured_at(objective_events)
    if last_elder is not None:
        rows.extend(_respawn_rows(
            "elder", last_elder, _SR_ELDER_RESPAWN_S, game_time_s))
    elif soul_t is not None:
        rows.extend(_respawn_rows(
            "elder", soul_t, _SR_ELDER_AFTER_SOUL_S, game_time_s))

    counts = _elemental_drake_counts(objective_events)
    # An Elder take proves a soul even when unresolved killers leave both sided
    # counts short of four.
    if last_elder is not None or max(counts.values()) >= _SOUL_SECURED_STACKS:
        claimed.add("dragon")  # Soul locked; Elder pit, no elemental-drake row
    else:
        last_drake = _last_kill_t(objective_events, name="dragon",
                                  elemental_only=True)
        if last_drake is not None:
            claimed.add("dragon")
            rows.extend(_respawn_rows(
                "dragon", last_drake, SR_DRAGON_RESPAWN_S, game_time_s))

    last_baron = _last_kill_t(objective_events, name="baron")
    if last_baron is not None:
        claimed.add("baron")
        rows.extend(_respawn_rows(
            "baron", last_baron, SR_BARON_RESPAWN_S, game_time_s))

    # RM-305: the Herald does not respawn; a take retires it for the game.
    if _last_kill_t(objective_events, name="herald") is not None:
        claimed.add("herald")

    # s156: the Voidgrubs spawn once (25.09 'No longer respawns') as THREE
    # grubs, one HordeKill each; the third take retires the static row. One or
    # two takes leave grubs standing, so the row stays.
    grub_takes = sum(1 for ev in objective_events
                     if isinstance(ev, dict) and ev.get("name") == "voidgrub")
    if grub_takes >= _GRUBS_PER_CAMP:
        claimed.add("grubs")

    return rows, claimed


def _objective_callouts(game_time_s: float,
                        objective_events: object = None) -> list[dict]:
    """Build SR neutral-objective callouts at the given game time.

    Drake/Baron ETAs track the REAL last take (last_kill + respawn) once a kill
    event is present (see _dynamic_epic_callouts); absent any kill they fall
    back to the static schedule. For cadence objectives (dragon) the static path
    returns the next spawn ETA, or an active callout (eta_s <= 0) within a short
    window after a spawn so a coach can say "drake UP now". One-shot objectives
    return their single ETA, or active once reached; the epic monsters in
    _PERSISTENT_UNTIL_S (grubs/herald/baron/elder) stay active until a take or
    their despawn (RM-305).
    """
    out, claimed = _dynamic_epic_callouts(objective_events, game_time_s)
    # Window (seconds) after a spawn during which we still surface it as
    # "active" so the coach can call the contest, not just the pre-warn.
    active_window = _OBJ_ACTIVE_WINDOW_S
    # RM-308(b): a list (even []) is event DATA - "no take seen" is a fact;
    # None is NO DATA. Drakes respawn 5:00 after a TAKE, never on a game-start
    # grid, so with no take on record the first drake is still standing.
    has_event_data = isinstance(objective_events, list)
    for tag, spawn_s, _line, cadence_s in _SR_OBJECTIVES:
        if tag in claimed:
            continue  # emitted (or suppressed) with real-take timing above
        line = milestone_line(tag)
        if cadence_s and cadence_s > 0:
            if game_time_s < spawn_s:
                eta = spawn_s - game_time_s
            elif has_event_data or (game_time_s - spawn_s) <= active_window:
                # Data says untaken -> UP since spawn (persists). Without
                # data only the just-spawned window is a fact.
                out.append({
                    "tag": tag,
                    "line": _active_line(tag, line),
                    "eta_s": round(spawn_s - game_time_s, 1),  # <= 0
                    "kind": "objective",
                })
                continue
            else:
                # No event data: whether the drake was taken (and so when it
                # respawns) is unknowable. Silence, not the old 5:00-grid
                # guess that read "Drake spawns 5:00" over a standing drake
                # (the _inhib_lane rule: a missing row beats a wrong one).
                continue
            out.append({
                "tag": tag,
                "line": line,
                "eta_s": round(eta, 1),
                "kind": "objective",
            })
        else:
            eta = spawn_s - game_time_s
            if tag in _PERSISTENT_UNTIL_S and eta <= 0:
                # RM-305: up since spawn and still standing - no take event
                # claimed it above. Stays active until its despawn (if any).
                until = _PERSISTENT_UNTIL_S[tag]
                if tag == "grubs" and not has_event_data \
                        and eta < -active_window:
                    # s156: grubs are almost always cleared minutes after
                    # spawn; with NO event data "still up" would be a guess
                    # that is mostly wrong (the drake rule: a missing row
                    # beats a wrong one). Only the just-spawned window shows.
                    continue
                if until is None or game_time_s < until:
                    out.append({
                        "tag": tag,
                        "line": _active_line(tag, line),
                        "eta_s": round(eta, 1),
                        "kind": "objective",
                    })
                continue
            if -active_window <= eta <= 0:
                out.append({
                    "tag": tag,
                    "line": _active_line(tag, line),
                    "eta_s": round(eta, 1),
                    "kind": "objective",
                })
            elif eta > 0:
                out.append({
                    "tag": tag,
                    "line": line,
                    "eta_s": round(eta, 1),
                    "kind": "objective",
                })
            # eta < -active_window: the one-shot is long past; drop it
            # (a spent one-shot such as the grubs row is irrelevant later).
    return out


def _active_line(tag: str, fallback: str) -> str:
    """Short 'this is up NOW' variant of an objective line (<= 8 words)."""
    active = {
        "dragon": "Drake UP now - contest or trade",
        "grubs":  "Voidgrubs UP now - take them",
        "herald": "Herald UP now - take it",
        "baron":  "Baron UP now - contest with vision",
        "elder":  "Elder UP now - group for it",
    }
    return active.get(tag, fallback)


def _level_spike_callouts(level: int) -> list[dict]:
    """Build champion level-spike callouts.

    If the champion is AT a spike level -> active callout (eta_s 0).
    Otherwise surface the next spike level with eta_s None (time-to-level
    is not deterministic from inputs). Spike levels already passed (and
    not the current level) are dropped.
    """
    out: list[dict] = []
    for lv in _SPIKE_LEVELS:
        if level == lv:
            out.append({
                "tag": f"lvl{lv}",
                "line": _SPIKE_LEVEL_LINES[lv],
                "eta_s": 0.0,
                "kind": "level_spike",
            })
        elif level < lv:
            away = lv - level
            word = "level" if away == 1 else "levels"
            out.append({
                "tag": f"lvl{lv}",
                "line": f"Next spike lvl-{lv} ({away} {word} away)",
                "eta_s": None,
                "kind": "level_spike",
            })
        # level > lv and level != lv: spike passed, drop.
    return out


def _item_spike_callouts(legendary_count: int) -> list[dict]:
    """Build item-powerspike callouts.

    AT a spike item count -> active callout (eta_s 0). Below a spike
    count -> next item-spike with eta_s None (item timing depends on
    gold income, not deterministic from inputs). Passed counts drop.

    ``legendary_count`` is COMPLETED LEGENDARIES owned. Named that way because
    the parameter was called item_count and the caller fed it an inventory slot
    length, which counts the trinket and potions and told a player who had bought
    nothing that they were at a 2-item spike.
    """
    out: list[dict] = []
    for n in _SPIKE_ITEMS:
        if legendary_count == n:
            out.append({
                "tag": f"item{n}",
                "line": _SPIKE_ITEM_LINES[n],
                "eta_s": 0.0,
                "kind": "item_spike",
            })
        elif legendary_count < n:
            away = n - legendary_count
            word = "item" if away == 1 else "items"
            out.append({
                "tag": f"item{n}",
                "line": f"Next spike {n}-item ({away} {word} away)",
                "eta_s": None,
                "kind": "item_spike",
            })
        # legendary_count > n: passed, drop.
    return out


def recall_callout(
    gold: object,
    next_item_name: object,
    next_item_cost: object,
) -> Optional[dict]:
    """Return a 'back now' callout when current gold can complete the next item.

    Pure + fail-soft. Returns the active recall callout dict only when gold is at
    or above the next item's cost (the affordable, actionable case); otherwise
    None - a not-yet-affordable state is the lead-projection's "farm" read, not a
    recall directive. Any non-numeric / missing / non-positive input -> None
    (never raises).
    """
    if not isinstance(next_item_name, str) or not next_item_name.strip():
        return None
    if isinstance(gold, bool) or isinstance(next_item_cost, bool):
        return None
    if not isinstance(gold, (int, float)) or not isinstance(next_item_cost, (int, float)):
        return None
    # NaN is False against every comparison, so test finiteness, not just order.
    have, cost = _finite(gold), _finite(next_item_cost)
    if have is None or cost is None or cost <= 0 or have < cost:
        return None
    return {
        "tag": _RECALL_KIND,
        "line": f"Back now - afford {next_item_name.strip()}",
        "eta_s": 0.0,
        "kind": _RECALL_KIND,
    }


# ---------------------------------------------------------------------------
# RM-124 deterministic wave / cannon clock.
# ---------------------------------------------------------------------------
# The clock is arithmetic over the wave cadence, ANCHORED on the live
# MinionsSpawning EventTime (the first-wave spawn) - never a hardcoded spawn
# time. Sources disagree on the exact first-wave time (0:30 / 1:05 / 1:30) and
# on the cannon-cadence breakpoint (14:00 vs 15:00), and a 2025 change moved
# first-cannon arrival 2:05 -> 2:35; anchoring on the observed event sidesteps
# the first-wave disagreement entirely. The breakpoint + interval constants
# below are the wiki.leagueoflegends.com/en-us/Minion values and remain
# PROVISIONAL until validated against one real game - which is exactly why the
# live flip is gated OFF (next_callouts enable_wave defaults False).
_WAVE_KIND = "wave"

# Modes with a laning wave cadence. Summoner's Rift only (ARAM is a single
# perpetual shove, Arena has no minions).
_WAVE_MODES: frozenset[str] = frozenset({"sr"})

# Wave spawn interval by the wave's own spawn time (game seconds). 30s until
# 14:00, 25s until 30:00, 20s after.
_WAVE_BRK1_S = 840.0    # 14:00 - interval tightens 30 -> 25
_WAVE_BRK2_S = 1800.0   # 30:00 - interval tightens 25 -> 20
_WAVE_INTERVAL_1_S = 30.0
_WAVE_INTERVAL_2_S = 25.0
_WAVE_INTERVAL_3_S = 20.0

# Cannon (siege) minion cadence by the spawning wave's time. Before 14:00 the
# cannon rides every 3rd wave (first cannon = wave index 3); 14:00-25:00 every
# 2nd wave; after 25:00 every wave. Index is 1-based from the anchor wave.
_CANNON_BRK_EVERY2_S = 840.0    # 14:00 - every 3rd -> every 2nd
_CANNON_BRK_EVERY1_S = 1500.0   # 25:00 - every 2nd -> every wave

# Bounded forward scan so the pure function can never loop unbounded on a
# malformed clock. 400 waves is well past any real game length.
_WAVE_SCAN_MAX = 400


def _wave_interval_s(spawn_time_s: float) -> float:
    """Seconds to the next wave, keyed on THIS wave's spawn time."""
    if spawn_time_s < _WAVE_BRK1_S:
        return _WAVE_INTERVAL_1_S
    if spawn_time_s < _WAVE_BRK2_S:
        return _WAVE_INTERVAL_2_S
    return _WAVE_INTERVAL_3_S


def _is_cannon_wave(index: int, spawn_time_s: float) -> bool:
    """Whether the 1-based wave ``index`` spawning at ``spawn_time_s`` carries
    a cannon (siege) minion. Provisional cadence - see the module note."""
    if spawn_time_s >= _CANNON_BRK_EVERY1_S:
        return True
    if spawn_time_s >= _CANNON_BRK_EVERY2_S:
        return index % 2 == 0
    return index % 3 == 0


def _wave_anchor_s(minion_events: object) -> Optional[float]:
    """Earliest MinionsSpawning EventTime from the slim envelope, or None.

    Each event is ``{"at_s": <EventTime seconds>}``. Fail-soft: any non-numeric
    / bool / missing value is skipped; an empty or garbage list yields None so
    no callout is ever synthesized without a real anchor.
    """
    if not isinstance(minion_events, list):
        return None
    best: Optional[float] = None
    for ev in minion_events:
        if not isinstance(ev, dict):
            continue
        ft = _finite(ev.get("at_s"))
        if ft is None:
            continue
        if best is None or ft < best:
            best = ft
    return best


def wave_callout(
    game_time_s: object,
    minion_events: object,
) -> Optional[dict]:
    """Return a 'next cannon wave' callout, or None.

    Pure + fail-soft. Anchors on the earliest MinionsSpawning EventTime in
    ``minion_events`` and walks the wave cadence forward to the next cannon
    (siege) wave at or after ``game_time_s``, returning ``{tag, line, eta_s,
    kind}`` shaped like recall_callout. Returns None when there is no valid
    anchor or the clock inputs are non-numeric - a wave time is NEVER
    synthesized from a constant.
    """
    gt = _finite(game_time_s)
    if gt is None:
        return None
    anchor = _wave_anchor_s(minion_events)
    if anchor is None:
        return None

    # Walk waves forward from the anchor; first cannon wave whose spawn time is
    # at/after now is the answer.
    spawn = anchor
    for index in range(1, _WAVE_SCAN_MAX + 1):
        if spawn >= gt and _is_cannon_wave(index, spawn):
            return {
                "tag": _WAVE_KIND,
                "line": "Cannon wave incoming - match the push",
                "eta_s": round(spawn - gt, 3),
                "kind": _WAVE_KIND,
            }
        spawn += _wave_interval_s(spawn)
    return None


def _inhib_lane(name: object) -> str:
    """Parse the lane from a Live Client inhibitor structure name.

    The Live Client InhibKilled event names the structure like
    ``Barracks_T2_L1`` (team token T1/T2, lane token L1/C1/R1). Returns
    ``top``/``mid``/``bot`` or ``''`` when the name does not match (fail-soft -
    a generic callout is correct, a wrong lane is not).
    """
    if not isinstance(name, str):
        return ""
    for part in name.upper().split("_"):
        if len(part) == 2 and part[0] in _INHIB_LANE_BY_TOKEN and part[1].isdigit():
            return _INHIB_LANE_BY_TOKEN[part[0]]
    return ""


def inhibitor_callouts(inhib_events: object, game_time_s: float) -> list[dict]:
    """Build inhibitor-respawn callouts from InhibKilled events.

    Correct-by-construction: an inhibitor respawns exactly ``_INHIB_RESPAWN_S``
    after it falls, so the respawn ETA is ``(down_at_s + 300) - game_time_s`` -
    a hard fact, not a prediction. Each event is ``{down_at_s: float, name:
    str}`` (name optional; used only to label the lane). Events whose respawn
    has already passed (eta <= 0) are dropped (the inhibitor is back up; a
    later re-kill re-surfaces with a fresh future eta). Team side is
    deliberately NOT claimed - the operator knows which inhibitor fell, the
    value is the respawn timing, and omitting the side means the callout can
    never be backwards. Fail-soft: a non-list / bad entry -> ``[]``.
    """
    if not isinstance(inhib_events, list):
        return []
    gt = _finite(game_time_s)
    if gt is None:
        gt = 0.0
    # RM-308(a): keyed by tag, soonest respawn kept. Both teams own a top
    # inhibitor and the tag is deliberately side-less, so two downs in one
    # lane produced two rows with an identical tag AND identical text -
    # two of three panel slots spent on one sentence in a base race.
    by_tag: dict[str, dict] = {}
    for ev in inhib_events:
        if not isinstance(ev, dict):
            continue
        down_at = _finite(ev.get("down_at_s"))
        if down_at is None or _after_clock(down_at, gt):
            continue
        eta = (down_at + _INHIB_RESPAWN_S) - gt
        if eta <= 0:
            continue  # already respawned
        lane = _inhib_lane(ev.get("name"))
        lane_clause = f" ({lane})" if lane else ""
        tag = f"inhib_{lane or 'lane'}"
        prev = by_tag.get(tag)
        if prev is not None and prev["eta_s"] <= round(eta, 1):
            continue
        by_tag[tag] = {
            "tag": tag,
            "line": f"Inhib down{lane_clause} - super minions pushing",
            "eta_s": round(eta, 1),
            "kind": "inhibitor",
        }
    return list(by_tag.values())


def structure_siege_callout(
    turret_events: object,
    inhib_events: object,
    game_time_s: float,
    *,
    recency_s: float = _SIEGE_RECENCY_S,
) -> list[dict]:
    """Active siege callouts for structures that fell within ``recency_s``.

    Pure + fail-soft (no network/LLM). Each turret/inhib event is the Live
    Client ``{down_at_s, name}`` shape dashboard/_liveclient surfaces. A kill
    still inside the recency window yields an ACTIVE (eta_s=0) callout so the
    dashboard/overlay shows it instantly - bridging the multi-second Haiku coach
    latency during a base push. Older kills fade (no callout). An inhibitor
    outranks a turret (appended first; both are active so a stable sort keeps the
    order). Team side is deliberately NOT claimed - a wrong side is worse than
    none, and the operator already sees which structure fell.
    """
    gt = _finite(game_time_s)
    if gt is None:
        return []

    def _has_recent(evs: object) -> bool:
        if not isinstance(evs, list):
            return False
        for ev in evs:
            if not isinstance(ev, dict):
                continue
            d = _finite(ev.get("down_at_s"))
            if d is None:
                continue
            if 0.0 <= (gt - d) <= recency_s:
                return True
        return False

    out: list[dict] = []
    if _has_recent(inhib_events):
        out.append({
            "tag": "siege_inhib",
            # RM-304: <= 8 words like every other panel line (was 15).
            "line": "Inhib down - group up, do not split",
            "eta_s": 0,
            "kind": "siege",
        })
    if _has_recent(turret_events):
        out.append({
            "tag": "siege_turret",
            "line": "Turret down - re-ward flank, no outnumbered dives",
            "eta_s": 0,
            "kind": "siege",
        })
    return out


def _epic_kind(ev: dict) -> Optional[str]:
    """Classify a Baron/Elder buff event -> 'baron' | 'elder' | None.

    Baron is the BaronKill stream (``name == 'baron'``). Elder is a DragonKill
    (``name == 'dragon'``) whose ``dragon_type`` is 'Elder'; the elemental drakes
    grant no expiring team buff, so they are NOT epic-buff events. Keeping the
    elder discriminator on a separate ``dragon_type`` field (rather than renaming
    the event) leaves ``core.macro_response`` - which keys on ``name == 'dragon'``
    - byte-identical. Fail-soft: unrecognized -> None.
    """
    name = ev.get("name")
    if name == "baron":
        return "baron"
    if name == "dragon":
        dt = ev.get("dragon_type")
        if isinstance(dt, str) and dt.strip().lower() == "elder":
            return "elder"
    return None


def epic_buff_callouts(objective_events: object, game_time_s: float) -> list[dict]:
    """Build sided epic-buff-expiry countdowns from Baron/Elder kill events.

    Correct-by-construction: an epic buff expires exactly its fixed duration
    after the objective falls, so remaining = ``(down_at_s + dur) - game_time`` -
    a hard fact, not a prediction. Each event is the
    ``{name, killer_team, down_at_s}`` shape ``dashboard/_liveclient.py`` emits
    (dragon events additionally carry ``dragon_type`` for the Elder
    discriminator). Unlike the inhibitor callout the SIDE is the whole value here
    (the correct response inverts on who holds the buff), so a ``killer_team`` of
    "unknown" is dropped rather than rendered side-less. Expired buffs
    (remaining <= 0) drop - a later re-take re-surfaces with a fresh window.
    Fail-soft: non-list / bad entry -> ``[]`` (never raises).
    """
    if not isinstance(objective_events, list):
        return []
    gt = _finite(game_time_s)
    if gt is None:
        gt = 0.0
    out: list[dict] = []
    for ev in objective_events:
        if not isinstance(ev, dict):
            continue
        kind = _epic_kind(ev)
        if kind is None:
            continue
        side = ev.get("killer_team")
        if side not in ("ally", "enemy"):
            continue  # the side IS the value; never render an unsided epic buff
        down_at = _finite(ev.get("down_at_s"))
        if down_at is None or _after_clock(down_at, gt):
            continue
        remaining = (down_at + _EPIC_BUFF_S[kind]) - gt
        if remaining <= 0:
            continue  # buff expired
        out.append({
            "tag": f"{kind}_buff_{side}",
            "line": _EPIC_BUFF_LINES[(kind, side)],
            "eta_s": round(remaining, 1),
            "kind": "epic_buff",
        })
    return out


# RM-601 (directive X-01, external reference E): voidgrub takes. The Live Client
# emits one HordeKill per grub; dashboard/_liveclient.py surfaces each as an
# objective_events row named "voidgrub" carrying a ``stolen`` bool. The row
# shows for this many seconds after the latest take. 30s is an RC display
# choice (one glance after the camp clears), NOT a measured game constant.
GRUB_CALLOUT_WINDOW_S = 30.0


def voidgrub_callout(objective_events: object,
                     game_time_s: float) -> Optional[dict]:
    """Active ``voidgrub`` row after a recent grub take, else None.

    The line carries the running grub count per side (``unknown`` killers count
    toward the total only) and leads with ``STOLEN`` when any take inside the
    window was a steal; the row also carries ``stolen`` as a bool flag.
    Fail-soft: non-list / bad entries / non-finite times -> None.
    """
    if not isinstance(objective_events, list):
        return None
    gt = _finite(game_time_s)
    if gt is None:
        return None
    takes: list[tuple[float, str, bool]] = []
    for ev in objective_events:
        if not isinstance(ev, dict) or ev.get("name") != "voidgrub":
            continue
        t = _finite(ev.get("down_at_s"))
        if t is None or t > gt:
            continue
        takes.append((t, ev.get("killer_team"), ev.get("stolen") is True))
    if not takes:
        return None
    last = max(t for t, _, _ in takes)
    if gt - last > GRUB_CALLOUT_WINDOW_S:
        return None
    ally = sum(1 for _, side, _ in takes if side == "ally")
    enemy = sum(1 for _, side, _ in takes if side == "enemy")
    stolen = any(s for t, _, s in takes if gt - t <= GRUB_CALLOUT_WINDOW_S)
    if ally or enemy:
        line = f"Voidgrubs: ally {ally} - enemy {enemy}"
    else:
        line = f"Voidgrubs taken: {len(takes)}"
    if stolen:
        line = "STOLEN - " + line
    return {"tag": "voidgrub", "line": line, "eta_s": round(last - gt, 1),
            "kind": "objective", "stolen": stolen}


# A team secures Dragon Soul on its 4th elemental drake, so at EXACTLY 3 the
# next drake IS the soul drake - the single glanceable "force or deny"
# inflection. Elder dragons spawn only AFTER soul and never count toward it.
_SOUL_POINT_STACKS = 3
_SOUL_SECURED_STACKS = 4   # the 4th elemental drake locks Soul; pit -> Elder
_SOUL_POINT_LINES: dict[str, str] = {
    "ally":  "Soul point - next drake is SOUL, force it",
    "enemy": "Enemy soul point - next drake SOUL, deny or disengage",
}

# Soul SECURED (4+ stacks): the soul is live on the map - the highest-priority
# soul read. "{el}" is the locked element (latest elemental drake's type); the
# parenthetical is dropped when the element is unknown.
_SOUL_SECURED_LINES: dict[str, str] = {
    "ally":  "You have SOUL ({el}) - force 5v5 fights",
    "enemy": "Enemy SOUL ({el}) - avoid 5v5, play for picks",
}

# Soul-RACE lead: a side ahead by >= _SOUL_RACE_MIN_LEAD with >= _SOUL_RACE_MIN_
# STACKS drakes and nobody at the point yet. Glanceable race state (ally-enemy
# score), not an inflection. Lower priority than secured / point.
_SOUL_RACE_MIN_LEAD = 1
_SOUL_RACE_MIN_STACKS = 2
_SOUL_RACE_LINES: dict[str, str] = {
    "ally":  "Ahead {a}-{b} on drakes - keep drake priority",
    "enemy": "Behind {a}-{b} on drakes - contest or deny next",
}


def _locked_element(objective_events: object) -> str:
    """Title-cased element of the LATEST elemental drake - the locked map element
    (drakes 3+ are all one type) and thus the Dragon Soul type. '' if unknown."""
    if not isinstance(objective_events, list):
        return ""
    latest_t: Optional[float] = None
    el = ""
    for ev in objective_events:
        if not isinstance(ev, dict) or not _is_elemental_drake(ev):
            continue
        dt = ev.get("dragon_type")
        if not isinstance(dt, str) or not dt.strip():
            continue
        t = _finite(ev.get("down_at_s"))
        if t is None:
            continue
        if latest_t is None or t > latest_t:
            latest_t = t
            el = dt.strip().title()
    return el


def _is_elemental_drake(ev: dict) -> bool:
    """True for a soul-counting elemental drake - a DragonKill that is NOT the
    Elder dragon (Elder spawns post-soul and does not count toward soul)."""
    if ev.get("name") != "dragon":
        return False
    dt = ev.get("dragon_type")
    return not (isinstance(dt, str) and dt.strip().lower() == "elder")


def _elemental_drake_counts(objective_events: object) -> dict:
    """Per-side count of elemental drakes taken (Elder + unknown-killer
    excluded). Shared by the soul-point row and the L3 soul-secured guard."""
    counts = {"ally": 0, "enemy": 0}
    if not isinstance(objective_events, list):
        return counts
    for ev in objective_events:
        if not isinstance(ev, dict) or not _is_elemental_drake(ev):
            continue
        side = ev.get("killer_team")
        if isinstance(side, str) and side in counts:
            counts[side] += 1
    return counts


def _last_elder_kill_t(objective_events: object) -> Optional[float]:
    """Latest Elder take (a DragonKill whose dragon_type is Elder), or None."""
    last: Optional[float] = None
    if not isinstance(objective_events, list):
        return None
    for ev in objective_events:
        if not isinstance(ev, dict) or ev.get("name") != "dragon":
            continue
        if _is_elemental_drake(ev):
            continue
        t = _finite(ev.get("down_at_s"))
        if t is not None and (last is None or t > last):
            last = t
    return last


def _soul_secured_at(objective_events: object) -> Optional[float]:
    """Time the first Dragon Soul was secured, or None (RM-306).

    Sided: the 4th elemental drake of whichever side got there first. RM-307
    fallback: when some elemental kills have an unresolved killer, sided
    counts under-count, so the 4th elemental drake OVERALL is used instead
    (four is necessary for any soul) - a possible soul keeps Elder visible
    rather than suppressing it forever on an attribution gap.
    """
    if not isinstance(objective_events, list):
        return None
    by_side: dict[str, list[float]] = {"ally": [], "enemy": []}
    every: list[float] = []
    unresolved = False
    for ev in objective_events:
        if not isinstance(ev, dict) or not _is_elemental_drake(ev):
            continue
        t = _finite(ev.get("down_at_s"))
        if t is None:
            continue
        every.append(t)
        side = ev.get("killer_team")
        if isinstance(side, str) and side in by_side:
            by_side[side].append(t)
        else:
            unresolved = True
    secured = [sorted(ts)[_SOUL_SECURED_STACKS - 1] for ts in by_side.values()
               if len(ts) >= _SOUL_SECURED_STACKS]
    if secured:
        return min(secured)
    if unresolved and len(every) >= _SOUL_SECURED_STACKS:
        return sorted(every)[_SOUL_SECURED_STACKS - 1]
    return None


def dragon_soul_callout(objective_events: object) -> Optional[dict]:
    """Return ONE ``kind="dragon_soul"`` soul-point row, or ``None``.

    Counts elemental drakes per side from the ``objective_events`` stream
    ({name, killer_team, down_at_s, dragon_type}) and returns the single
    highest-priority soul read, by a 3-tier cascade (enemy outranks ally within
    a tier - the enemy state is the bigger threat):

      1. SOUL SECURED (>= 4 elemental): the soul is live -> a locked-element
         "they have SOUL (<element>)" row.
      2. SOUL POINT (EXACTLY 3): the next drake grants soul -> the
         correct-by-construction "force or deny" inflection row.
      3. SOUL RACE: a side leads by >= _SOUL_RACE_MIN_LEAD with >=
         _SOUL_RACE_MIN_STACKS drakes (nobody at the point) -> a glanceable
         ally-enemy race-lead row.

    Unresolved-killer ("unknown") drakes are NOT attributed - a conservative
    undercount so the row can never FALSELY claim a point/soul (a missed warning
    beats a wrong one, mirroring the inhibitor/epic-buff side discipline).
    Standing advisory (``eta_s`` None) like the macro/heal rows, so the callouts
    renderer paints it with no web change. Fail-soft: bad input -> None.
    """
    if not isinstance(objective_events, list):
        return None
    counts = _elemental_drake_counts(objective_events)

    # 1. Soul secured - a live soul on the map is the highest-priority read.
    for side in ("enemy", "ally"):
        if counts[side] >= _SOUL_SECURED_STACKS:
            el = _locked_element(objective_events)
            tmpl = _SOUL_SECURED_LINES[side]
            line = tmpl.format(el=el) if el else tmpl.replace(" ({el})", "")
            return {"tag": f"soul_secured_{side}", "line": line,
                    "eta_s": None, "kind": "dragon_soul"}

    # An Elder take proves a soul is already secured (by a side the unresolved
    # killers hide), so no later drake can grant one: no point or race row.
    if _last_elder_kill_t(objective_events) is not None:
        return None

    # 2. Soul point - the force-or-deny inflection.
    for side in ("enemy", "ally"):  # enemy deny outranks ally force for the slot
        if counts[side] == _SOUL_POINT_STACKS:
            return {"tag": f"soul_point_{side}", "line": _SOUL_POINT_LINES[side],
                    "eta_s": None, "kind": "dragon_soul"}

    # 3. Soul race - a meaningful pre-point lead (ally-enemy score always).
    a, e = counts["ally"], counts["enemy"]
    leader = "ally" if a > e else ("enemy" if e > a else None)
    if leader is not None:
        hi = a if leader == "ally" else e
        if hi >= _SOUL_RACE_MIN_STACKS and abs(a - e) >= _SOUL_RACE_MIN_LEAD:
            return {"tag": f"soul_race_{leader}",
                    "line": _SOUL_RACE_LINES[leader].format(a=a, b=e),
                    "eta_s": None, "kind": "dragon_soul"}
    return None


def _sort_key(c: dict) -> tuple[int, float]:
    """Sort callouts active-first, then by ascending ETA, None last.

    Returns (bucket, eta) where bucket 0 = active (eta_s <= 0), 1 =
    upcoming with a numeric eta, 2 = unknown eta (None OR non-finite).
    Within bucket 1 sort by ascending eta. Unknown etas sort to the very end
    deterministically.

    A non-finite eta joins the None bucket rather than bucket 1. NaN compares
    False against everything, so ``eta <= 0`` was False and a NaN key landed
    in bucket 1, where list.sort() then produced an order that depends on the
    input permutation - the exact opposite of the "deterministically" this
    docstring promises. This function is also imported by
    ``dashboard/_deterministic_coaching.py`` (as ``_callout_sort_key``) to
    sort rows merged from OTHER producers, so it hardens against a non-finite eta this module can no
    longer originate but a future sibling still could.
    """
    eta = _finite(c.get("eta_s"))
    if eta is None:
        return (2, 0.0)
    if eta <= 0:
        # Active. Sort most-recently-active (eta closest to 0 from below)
        # first by using -eta so eta=0 beats eta=-25.
        return (0, -eta)
    return (1, eta)


def next_callouts(
    mode: str,
    game_time_s: float,
    level: int,
    legendary_count: int,
    *,
    max_n: int = 3,
    gold: object = None,
    next_item_name: object = None,
    next_item_cost: object = None,
    inhib_events: object = None,
    turret_events: object = None,
    objective_events: object = None,
    minion_events: object = None,
    enable_wave: bool = False,
) -> list[dict]:
    """Return up to ``max_n`` upcoming/active milestone callouts.

    Deterministic from inputs - no network, no LLM, no engine call.

    Args:
        mode: dashboard mode_key (sr / aram / arena). Unknown -> [].
        game_time_s: in-game clock in seconds.
        level: champion level (1-18).
        legendary_count: number of COMPLETED LEGENDARIES owned. NOT the
            inventory slot count - a slot list carries the trinket and potions,
            and boots are not a power spike. The caller classifies (see
            dashboard/_deterministic_coaching._owned_legendary_count); this
            module stays pure.
        gold: current gold on-hand (for the recall-affordability callout).
        next_item_name: display name of the next item in the build order.
        next_item_cost: total gold cost of that next item. When gold, name and
            cost are all present and gold >= cost, an active "back now" recall
            callout is emitted (correct-by-construction; see recall_callout).
        inhib_events: list of ``{down_at_s, name}`` InhibKilled events (SR
            only). Each still-down inhibitor yields a respawn-timing callout
            300s after it fell (see inhibitor_callouts). Also feeds the
            instant siege callout.
        objective_events: list of ``{name, killer_team, down_at_s}`` Baron/Elder
            kill events (SR only). Each live epic buff yields a sided expiry
            countdown (see epic_buff_callouts). RM-601: ``voidgrub`` rows
            (HordeKill, with a ``stolen`` bool) yield one recent-take row
            (see voidgrub_callout).
        turret_events: list of ``{down_at_s, name}`` TurretKilled events. Feeds
            the instant siege callout only (SR + ARAM).
        minion_events: list of ``{at_s}`` MinionsSpawning events, the anchor
            for the RM-124 wave/cannon clock.
        enable_wave: emit the wave/cannon row. DEFAULT FALSE - the cadence
            table is provisional and do-not-flip-blind until validated
            against one real game.
        max_n: cap on returned list length. None or a negative value means no
            cap; an uncoercible value fails soft to the same "no cap".

    Returns:
        list of dicts ``{tag, line, eta_s, kind}`` where:
          - kind in {objective, level_spike, item_spike, recall, epic_buff,
            inhibitor, siege, wave}. EIGHT kinds - ``inhibitor`` and ``siege``
            were absent from this list until lane 8 cycle 44 even though the
            function has always emitted them, and
            ``web/js/panels/callouts.js`` stamps the kind into ``data-kind``
            for CSS, so a style map built from this docstring silently
            unstyled two of the eight row types.
          - eta_s is seconds-to-event; <= 0 means active/just-happened;
            None means the ETA is not deterministic (level/item spikes).
        Sorted active-first, then ascending ETA, None-ETA last.
        Neutral-objective callouts are SR-only; ARAM and Arena return
        spike callouts only.

    """
    m = _norm_mode(mode)
    if m not in _KNOWN_MODES:
        return []

    # Each scalar takes the SAME fallback an uncoercible value always took;
    # the defect was that a non-finite value RAISED instead of reaching one.
    gt = _finite(game_time_s)
    if gt is None:
        gt = 0.0
    _lvl_f = _finite(level)
    lvl = 1 if _lvl_f is None else int(_lvl_f)
    _legs_f = _finite(legendary_count)
    legs = 0 if _legs_f is None else int(_legs_f)

    callouts: list[dict] = []
    if m in _OBJECTIVE_MODES:
        callouts.extend(_objective_callouts(gt, objective_events))
        # Inhibitor respawn is served for SR only. Howling Abyss does have an
        # inhibitor (see _SIEGE_MODES); its respawn time has no cited source.
        callouts.extend(inhibitor_callouts(inhib_events, gt))
        # Epic-buff (Baron/Elder) expiry countdowns - SR-only neutral objectives.
        callouts.extend(epic_buff_callouts(objective_events, gt))
        # RM-601: recent voidgrub take (HordeKill), with its steal flag.
        grub = voidgrub_callout(objective_events, gt)
        if grub is not None:
            callouts.append(grub)
        # RM-124 deterministic wave / cannon clock. SR-only, and additionally
        # gated OFF by default (enable_wave) until the provisional cadence table
        # is validated against one real game - a do-not-flip-blind live number.
        if enable_wave and m in _WAVE_MODES:
            wave = wave_callout(gt, minion_events)
            if wave is not None:
                callouts.append(wave)
    # Instant base-siege callout (active, eta_s=0) - SR + ARAM, both have lane
    # structures. Fires for ~_SIEGE_RECENCY_S after a turret/inhib falls so the
    # no-LLM bridge is on-screen before the Haiku coach tick lands.
    if m in _SIEGE_MODES:
        callouts.extend(structure_siege_callout(turret_events, inhib_events, gt))
    callouts.extend(_level_spike_callouts(lvl))
    callouts.extend(_item_spike_callouts(legs))

    # Recall is SR-only (ARAM has no fountain recall; Arena/Brawl are death-buy).
    if m in _RECALL_MODES:
        recall = recall_callout(gold, next_item_name, next_item_cost)
        if recall is not None:
            callouts.append(recall)

    callouts.sort(key=_sort_key)

    # max_n was the ONE numeric parameter here with no coercion guard, in a
    # function whose whole contract is fail-soft: max_n="3" raised TypeError
    # ("'>=' not supported between 'str' and 'int'") straight out of it, and
    # max_n=True silently returned exactly one row because bool is an int.
    # An uncoercible cap joins None and -1, which ALREADY mean "no cap" and
    # are pinned that way by test_negative_max_n_returns_full_list in
    # tests/test_event_callouts.py - so this adds no third behaviour.
    cap = max_n if isinstance(max_n, int) and not isinstance(max_n, bool) else None
    if cap is not None and cap >= 0:
        return callouts[:cap]
    return callouts
