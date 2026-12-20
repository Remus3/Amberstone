# arch: ward-placement producer over allPlayers inventory delta | section=core | frozen=no
"""core/ward_producer.py - infer ward placements from Live Client inventory deltas.

Companion to ``core/ward_events.py``. ``ward_events`` is the rolling-window
sink (record_ward injection API); this module is the producer half - it
diffs successive ``allPlayers`` snapshots and calls ``record_ward`` for
each inferred placement.

CONTRACT (Live Client API, 2026-05):
  ``GET /liveclientdata/allgamedata`` -> ``allPlayers`` is a list of 10
  player dicts. Per the Riot Live Client documentation, each player has
  an ``items`` array (a missing, null or non-list one is UNKNOWN, not empty:
  the player keeps the previous inventory); each item entry carries::

      {itemID, slot, count, displayName, canUse, consumable, ...}

  The fields that matter for ward detection:
    * ``itemID``    - integer; the Riot item id. Wards are:
                        3340 yellow trinket (warding totem)
                        3363 farsight (blue trinket)
                        3364 sweeper (oracle / red trinket - NOT a placeable
                              ward; it reveals, no placement event - skip)
                        2055 control ward (consumable, stackable)
                        3711 / 3855 ornn / other - not wards
    * ``count``     - stack count. Control wards stack up to 2; a count
                      decrement from N -> N-1 means one was placed (or
                      consumed; we treat both as "placement attempt").
                      An ABSENT count is 1. A present count that is not an
                      int (or integral float) in 0.._MAX_WARD_COUNT - a
                      bool, null, str, non-finite or out-of-range value -
                      is UNKNOWN: the player's previous count is carried,
                      and with no previous count the control ward is not
                      tracked that tick. Duplicate entries of one item id
                      are summed (the list order is not promised).
    * ``canUse``    - bool. True when the item is usable RIGHT NOW. For the
                      yellow / blue trinkets this is the only reliable
                      "fired" signal we have - a True -> False transition
                      means it was activated. A False -> True transition
                      is the cooldown finishing; we ignore that direction.
                      Only a JSON bool is a signal: an absent or non-bool
                      canUse carries the previous value, and with none it
                      reads False (not known usable), so a missing field
                      can neither fire nor re-open an edge. Duplicate
                      entries are usable if any of them is.
    * ``slot``      - 0..6, with slot 6 being the trinket slot. Stable.

  CAVEAT 1 (yellow trinket charges):
    The yellow Warding Totem charges over time and can store up to 2
    wards. The Live Client API does NOT expose individual charge count -
    only ``canUse`` (and the item never disappears from slot 6). We
    detect the cast via ``canUse`` True -> False. If the player used 2
    charges in rapid succession (within one poll tick) we will undercount
    by 1. The cap is rare in practice and this is the best signal
    available.

  CAVEAT 2 (sweeper / oracle 3364):
    The red sweeper trinket REVEALS, it does not place a ward. We exclude
    3364 from the producer entirely. Same for control-ward-equivalent
    augments that don't have an inventory presence.

  CAVEAT 3 (lane inference):
    ``allPlayers[i].position`` is a LANE STRING (TOP / JUNGLE / MIDDLE /
    BOTTOM / UTILITY / NONE), NOT x/z coordinates. We map role -> lane:
      TOP -> top, MIDDLE -> mid, BOTTOM -> bot, UTILITY -> bot,
      JUNGLE -> jg, anything else -> unknown. This is coarse (a JUNGLE
      role player warding a river camp is "jg" not the actual ward
      location) but better than nothing. The UX-3 heat strip is a coarse
      side-vs-side coverage panel, not a precise minimap - this is OK.

  CAVEAT 4 (side mapping):
    Live Client emits ``team`` as ORDER / CHAOS. The operator's side is
    derived by matching ``activePlayer`` (riotId, then summonerName, then
    riotIdGameName) against the same fields of ``allPlayers[i]`` to find the
    operator's team; everyone on it becomes ``ally``, everyone else
    ``enemy``. An exact match wins; else the name without its ``#TAG``
    matches, unless both sides carry a tag and the tags differ. A name that
    matches players on both teams resolves nothing.
    If the operator's team can't be resolved (e.g. spectator-mode polls)
    we degrade to ``ally`` for ORDER and ``enemy`` for CHAOS - the most
    common solo-queue case.

DESIGN:
  Stateless callers; the producer holds its own per-player state across
  ticks (Live Client doesn't expose puuid). The state is a flat dict
  mapping ``(summonerName, team)`` -> last-seen inventory snapshot (a dict
  ``{itemID: (count, canUse)}``); the team keeps two same-named players on
  opposite teams apart. A key seen twice in ONE snapshot cannot be
  attributed: both entries are skipped and the key's state is dropped, so
  the next unique sighting is a baseline (they used to diff against each
  other and record the same false placements every tick). The first
  call after a reset just snapshots state and returns 0. Subsequent calls
  diff against prior state, record_ward() for each detected event, and
  refresh state.

  Game-restart detection: a new game has a different ``activePlayer``
  (operator) summoner name or a smaller player set after we already had
  a baseline. We detect this via ``_signature(allplayers)`` - the sorted
  tuple of summoner names - and call ``reset()`` automatically when it
  changes. A next game with the SAME roster (a practice-tool restart, a
  custom rematch) is caught by ``tick_from_snapshot``: a ``no_game``
  snapshot drops the player state, and a game clock that goes back by more
  than _CLOCK_BACKSTEP_S also clears the old game's wards from
  ``ward_events``. A plain fetch failure keeps the state. Callers can also
  call ``reset()`` explicitly.

PUBLIC API:
  - tick(allplayers_now, ts=None, *, active_summoner=None) -> int
      Diff vs prior state, record_ward() for each new event, refresh
      state. Returns count of records made. ``ts`` defaults to
      time.time(), and so does a ts that is not a finite number (a bool,
      str, NaN or inf - ``ward_events.record_ward`` would drop it, losing
      the tick's placements). ``active_summoner`` is the operator's
      summoner name (from ``activePlayer.summonerName``) and lets us
      resolve the side label; omit and we fall back to ORDER=ally /
      CHAOS=enemy.
  - reset() -> None
      Drop internal state. Called automatically on game shape change.
  - snapshot_size() -> int
      Debug helper: number of players currently tracked.

INTEGRATION:
  This module is pure - it does NOT poll Live Client. ``main.py`` calls
  ``install_liveclient_listener()`` at boot, which registers
  ``tick_from_snapshot`` on ``core.liveclient_cache.add_listener``, so
  ``tick()`` runs on every relay snapshot refresh (0.5 s). The cache
  catches a listener exception, but ``tick`` must not rely on that: one
  raise used to leave the per-player state half-updated.
"""
from __future__ import annotations

import logging
import math
import threading
import time
from typing import Optional

from core import ward_events

_log = logging.getLogger("rc.ward_producer")

# Riot item ids of placeable wards. NOT a frozenset - small and fixed.
WARD_ITEM_IDS: dict[int, str] = {
    3340: "yellow",        # Warding Totem (yellow trinket)
    3363: "farsight",      # Farsight Alteration (blue trinket)
    2055: "control",       # Control Ward (consumable)
    # 3364 (Sweeper / Oracle) is NOT a placeable ward - excluded.
    # 3513 Eye-of-Herald was deprecated post-patch 12.x; not in 16.10.
}
_CONTROL_WARD_ID = 2055

# Largest ward stack count read as real. A magnitude guard, not a game rule
# (control wards stack to 2): a junk count of 10**6 dropping to 0 used to
# make 10**6 record_ward calls in one tick, and a negative one a burst.
_MAX_WARD_COUNT = 10

# A game clock this far behind the last one is a new game. Our choice: wide
# enough that a late or repeated relay snapshot is not one.
_CLOCK_BACKSTEP_S = 5.0

# Where a Live Client player carries its name, most specific first.
_NAME_KEYS = ("riotId", "summonerName", "riotIdGameName")

# Lane mapping from Live Client ``position`` strings.
_POSITION_TO_LANE: dict[str, str] = {
    "TOP":     "top",
    "MIDDLE":  "mid",
    "BOTTOM":  "bot",
    "UTILITY": "bot",      # support roams bot more than anywhere else
    "JUNGLE":  "jg",
}

# Module state.
_state_lock = threading.Lock()
# _state[(summoner_name, team)] = {itemID: (count, canUse)}
_state: dict[tuple[str, str], dict[int, tuple[int, bool]]] = {}
# _signature is the sorted tuple of summoner names from the last tick;
# used to auto-reset on game shape change.
_signature: Optional[tuple[str, ...]] = None
# {"game_time": s} of the newest snapshot that carried a usable clock.
_clock: dict[str, float] = {}


def _player_signature(allplayers: list) -> tuple[str, ...]:
    """Return the sorted tuple of summoner names for shape-change detection.

    A change here = different lobby / new game. Empty input returns ().
    """
    if not isinstance(allplayers, list):
        return ()
    names: list[str] = []
    for p in allplayers:
        if not isinstance(p, dict):
            continue
        n = p.get("summonerName")
        if isinstance(n, str) and n:
            names.append(n)
    return tuple(sorted(names))


def _ward_count(value: object) -> Optional[int]:
    """A stack count in 0.._MAX_WARD_COUNT, else None (unknown).

    An int or an integral finite float; a bool is not a count. Never
    raises (``int(inf)`` used to raise OverflowError out of ``tick``)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        value = int(value)
    if not isinstance(value, int) or not 0 <= value <= _MAX_WARD_COUNT:
        return None
    return value


def _extract_ward_inventory(
    items: list,
    prev: Optional[dict[int, tuple[int, bool]]] = None,
) -> dict[int, tuple[int, bool]]:
    """Pull just the ward-relevant entries from a player's ``items`` array.

    Returns a dict ``{itemID: (count, canUse)}``. Non-ward items are
    excluded. Malformed entries are skipped silently (defensive against
    relay churn). ``prev`` is the player's previous ward inventory: an
    unknown count or canUse carries its value (see the module CONTRACT).
    """
    out: dict[int, tuple[int, bool]] = {}
    if not isinstance(items, list):
        return out
    prev = prev if isinstance(prev, dict) else {}
    # Duplicate entries of one item id are folded order-independently.
    counts: dict[int, list[Optional[int]]] = {}
    usable: dict[int, list[bool]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        iid = it.get("itemID")
        if isinstance(iid, bool) or not isinstance(iid, int) \
                or iid not in WARD_ITEM_IDS:
            continue
        # ``count`` defaults to 1 (single-stack items omit it on some
        # patches); a present but unusable count is unknown (None).
        counts.setdefault(iid, []).append(
            _ward_count(it["count"]) if "count" in it else 1)
        flags = usable.setdefault(iid, [])
        can_use = it.get("canUse")
        if isinstance(can_use, bool):
            flags.append(can_use)
    for iid, seen in counts.items():
        before = prev.get(iid)
        known = [c for c in seen if c is not None]
        count: Optional[int] = sum(known) if len(known) == len(seen) else None
        if count is not None and count > _MAX_WARD_COUNT:
            count = None
        if count is None:
            count = before[0] if before else None
        if count is None:
            if iid == _CONTROL_WARD_ID:
                continue  # no known count: not tracked this tick
            count = 1  # a trinket's count is never read
        flags = usable[iid]
        # Not known usable (empty flags): an absent / junk canUse can neither
        # fire a True -> False edge nor re-open one mid-cooldown.
        can_use = any(flags) if flags else (before[1] if before else False)
        out[iid] = (count, can_use)
    return out


def _usable_ts(ts: object) -> Optional[float]:
    """``ts`` as a finite float, else None. A bool is not a time."""
    if isinstance(ts, bool) or not isinstance(ts, (int, float)):
        return None
    try:
        out = float(ts)
    except OverflowError:
        return None
    return out if math.isfinite(out) else None


def _player_key(player: dict) -> Optional[tuple[str, str]]:
    """``(summonerName, team)`` for state keying, or None without a name."""
    name = player.get("summonerName")
    if not isinstance(name, str) or not name:
        return None
    team = player.get("team")
    return name, team if isinstance(team, str) else ""


def _same_player(a: str, b: str) -> bool:
    """Whether two unequal names agree but for a ``#TAG`` only one side has."""
    name_a, _, tag_a = a.partition("#")
    name_b, _, tag_b = b.partition("#")
    return bool(name_a) and name_a == name_b and not (tag_a and tag_b)


def _find_active_team(allplayers: list, active_summoner: object) -> Optional[str]:
    """Return the team of the player named ``active_summoner``, else None.

    An exact name match beats a tag-insensitive one; a name matching players
    on more than one team is ambiguous and resolves nothing.
    """
    if not isinstance(active_summoner, str) or not active_summoner:
        return None
    exact: set[str] = set()
    loose: set[str] = set()
    for p in allplayers:
        team = p.get("team") if isinstance(p, dict) else None
        if not isinstance(team, str) or not team:
            continue
        names = [n for n in map(p.get, _NAME_KEYS) if isinstance(n, str)]
        if active_summoner in names:
            exact.add(team)
        elif any(_same_player(active_summoner, n) for n in names):
            loose.add(team)
    teams = exact or loose
    return next(iter(teams)) if len(teams) == 1 else None


def _resolve_side(player: dict, active_summoner: Optional[str],
                  active_team: Optional[str]) -> str:
    """Resolve ally / enemy for ``player``.

    If we know the operator's team (from ``active_team``), match team-eq
    -> ally, else enemy. If we don't, fall back to ORDER=ally /
    CHAOS=enemy (the solo-queue common case).
    """
    team = player.get("team")
    if active_team and team:
        return "ally" if team == active_team else "enemy"
    if team == "ORDER":
        return "ally"
    if team == "CHAOS":
        return "enemy"
    return "ally"  # last-resort default


def _resolve_lane(player: dict) -> str:
    """Map ``allPlayers[i].position`` to the ward-events lane label."""
    pos = player.get("position")
    if not isinstance(pos, str):
        return "unknown"
    return _POSITION_TO_LANE.get(pos.upper(), "unknown")


def _detect_placements(prev: dict[int, tuple[int, bool]],
                       curr: dict[int, tuple[int, bool]]) -> list[str]:
    """Diff a single player's prev vs curr ward inventory.

    Returns a list of ward_type labels (one per placement detected).
    Detection rules:
      * Control ward (2055) count decrement -> 1 placement per delta.
        Going from 2 -> 0 yields 2 placements. Going to ABSENT is also
        a decrement (count effectively 0).
      * Yellow / Farsight trinket ``canUse`` True -> False -> 1 placement.
      * Trinket appearing for the first time (new game tick) -> not a
        placement (handled by the first-tick zero-record path).
      * canUse False -> True (cooldown finished) -> ignored.
    """
    events: list[str] = []
    for iid, ward_type in WARD_ITEM_IDS.items():
        prev_entry = prev.get(iid)
        curr_entry = curr.get(iid)
        if iid == 2055:
            # Control ward: count-decrement signal.
            prev_count = prev_entry[0] if prev_entry else 0
            curr_count = curr_entry[0] if curr_entry else 0
            if curr_count < prev_count:
                events.extend([ward_type] * (prev_count - curr_count))
        else:
            # Trinkets: canUse True -> False signal.
            if prev_entry is None or curr_entry is None:
                continue
            prev_can = prev_entry[1]
            curr_can = curr_entry[1]
            if prev_can and not curr_can:
                events.append(ward_type)
    return events


def tick(allplayers_now: list, ts: Optional[float] = None,
         *, active_summoner: Optional[str] = None) -> int:
    """Diff ``allplayers_now`` vs the prior tick and record placements.

    Returns the number of placements recorded. On the very first call
    (or after a reset / game shape change) state is seeded and the
    function returns 0 - we need TWO consecutive snapshots before a delta
    can exist.

    ``active_summoner`` is the operator's summonerName from
    ``activePlayer.summonerName``; passing it lets the side resolver use
    real team membership rather than ORDER-fallback. Optional.
    """
    global _state, _signature
    ts = _usable_ts(ts)
    if ts is None:
        ts = time.time()
    if not isinstance(allplayers_now, list):
        return 0

    # Shape-change check: if the player roster changed, reset.
    sig_now = _player_signature(allplayers_now)
    records = 0

    with _state_lock:
        if _signature is not None and sig_now != _signature:
            _state = {}
        _signature = sig_now

        # Resolve operator's team if we can.
        active_team = _find_active_team(allplayers_now, active_summoner)

        first_tick = not _state

        players: list[tuple[tuple[str, str], dict]] = []
        seen: dict[tuple[str, str], int] = {}
        for player in allplayers_now:
            if not isinstance(player, dict):
                continue
            key = _player_key(player)
            if key is None:
                continue
            seen[key] = seen.get(key, 0) + 1
            players.append((key, player))
        for key, n in seen.items():
            if n > 1:
                _state.pop(key, None)  # ambiguous: re-baseline when unique

        for key, player in players:
            items = player.get("items")
            if seen[key] > 1 or not isinstance(items, list):
                continue  # ambiguous, or unknown: the previous state stands
            prev_inv = _state.get(key, {})
            curr_inv = _extract_ward_inventory(items, prev_inv)

            if not first_tick:
                events = _detect_placements(prev_inv, curr_inv)
                if events:
                    side = _resolve_side(player, active_summoner, active_team)
                    lane = _resolve_lane(player)
                    for ward_type in events:
                        ward_events.record_ward(side, lane, ward_type, ts=ts)
                        records += 1

            _state[key] = curr_inv

    return records


def reset() -> None:
    """Drop all producer state. Idempotent."""
    global _state, _signature
    with _state_lock:
        _state = {}
        _signature = None
        _clock.clear()


def _note_game_boundary(snap: object, data: object) -> None:
    """Drop the old game's state when ``snap`` shows that game is over.

    ``no_game`` drops the player state only: it can be a relay blip, so the
    recorded wards stay until a clock step back proves a new game.
    """
    if getattr(snap, "no_game", False) is True:
        with _state_lock:
            _state.clear()
        return
    game = data.get("gameData") if isinstance(data, dict) else None
    now = _usable_ts(game.get("gameTime")) if isinstance(game, dict) else None
    if now is None or now < 0:
        return
    with _state_lock:
        new_game = now < _clock.get("game_time", 0.0) - _CLOCK_BACKSTEP_S
        _clock["game_time"] = now
        if new_game:
            _state.clear()
    if new_game:
        ward_events.reset()


def snapshot_size() -> int:
    """Number of players currently tracked. Debug helper."""
    with _state_lock:
        return len(_state)


def tick_from_snapshot(snap: object) -> int:
    """Adapter for ``core.liveclient_cache.add_listener``.

    Pulls ``allPlayers`` and the active summoner from a Snapshot's
    ``data`` dict (the parsed /allgamedata payload) and calls ``tick``.
    Fail-soft - any missing field returns 0. A snapshot that ends the old
    game (see _note_game_boundary) drops that game's state first.

    Returns the number of placements recorded on this tick.
    """
    data = getattr(snap, "data", None)
    _note_game_boundary(snap, data)
    if not isinstance(data, dict):
        return 0
    allplayers = data.get("allPlayers")
    if not isinstance(allplayers, list):
        return 0
    active = None
    ap = data.get("activePlayer")
    if isinstance(ap, dict):
        active = next((n for n in map(ap.get, _NAME_KEYS)
                       if _find_active_team(allplayers, n)), None)
    ts = getattr(snap, "ts", None) or None
    return tick(allplayers, ts=ts, active_summoner=active)


_LISTENER_INSTALLED = False


def install_liveclient_listener() -> bool:
    """Idempotent: register tick_from_snapshot on liveclient_cache.

    Returns True on first install, False if already installed (or if
    liveclient_cache could not be imported for any reason - fail-soft,
    warned here because main.py does not read the return value).
    """
    global _LISTENER_INSTALLED
    if _LISTENER_INSTALLED:
        return False
    try:
        from core import liveclient_cache
        liveclient_cache.add_listener(tick_from_snapshot)
        _LISTENER_INSTALLED = True
        return True
    except Exception as exc:  # noqa: BLE001
        _log.warning("ward_producer listener not installed, so no wards will "
                     "be recorded: %s", type(exc).__name__)
        return False
