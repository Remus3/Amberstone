"""How much of each stored TFT round the recorder saw (RM-2241)."""
# A round is recorded from the per-round file as its combat starts, and its end
# is known only from what follows: the next combat start, or the elimination
# that ends the game. RC can start late, be restarted, or lose the game to a
# quit, so a reader must be able to tell a whole round from a piece of one. That
# is derived here at read time from the `eog_rewrite` and `phase` events already
# stored: a crash can never leave a half-seen round marked whole, and no schema
# step is needed.
#
#   complete  the combat start was seen, and so was the next one (or the
#             elimination that ended the game)
#   partial   its start or end was not seen, rounds after it are missing, or a
#             rewrite filed under it may have been the next round's start
#   open      the newest round of a match that has not ended
#   None      not recorded from the per-round file (another source wrote it)
from __future__ import annotations

from collections.abc import Sequence

COMPLETE = "complete"
PARTIAL = "partial"
OPEN = "open"

# Longest measured time between two combat starts with no round missing: 115 s
# (a carousel round of the 62 in two recorded games).
ROUND_MAX_S = 140
# A log line this close to a rewrite is the combat start of that rewrite.
SAME_START_S = 2.0
# A combat runs at most this long, and its end is logged with its last rewrite.
COMBAT_MAX_S = 60
ENDED_BEFORE_S = 5.0
COMBAT_START = "PlanningDeparture"
COMBAT_END = "CombatDeparture"
# The first rewrite of a game came 43 and 98 s into its clock; without a log,
# one past this means the first rounds were not seen.
FIRST_START_MAX_S = 240


def _rewrites(rnd: dict, at: str | None) -> list:
    """List the (ts, game length) of a round's rewrites of one kind, in time order."""
    out = []
    for e in rnd.get("events") or []:
        value = e.get("payload")
        if e.get("kind") == "eog_rewrite" and isinstance(value, dict) and value.get("at") == at:
            out.append((e.get("ts"), value.get("game_length_s")))
    return sorted(out, key=lambda x: x[0] or 0.0)


def _is_unsure(rnd: dict) -> bool:
    """Tell whether an end filed under this round may have been the next one's start."""
    return any(e.get("kind") == "eog_rewrite" and (e.get("payload") or {}).get("sure") is False
               for e in rnd.get("events") or [])


def _log_stamps(events: Sequence[dict], phase: str) -> list:
    """List the stamps of one phase line of the client's own log."""
    return [e["ts"] for e in events
            if e.get("kind") == "phase" and e.get("ts") is not None
            and isinstance(e.get("payload"), dict) and e["payload"].get("phase") == phase]


def _began_unseen(this: tuple, log_starts: list, log_ends: list) -> bool:
    """Tell whether the round was first written after its combat had begun."""
    ts = this[0]
    if ts is None:
        return False
    return any(ts - COMBAT_MAX_S < t < ts - SAME_START_S
               and not any(t < end < ts - ENDED_BEFORE_S for end in log_ends) for t in log_starts)


def _follows(this: tuple, after: tuple, log_starts: list) -> bool:
    """Tell whether `after` is the very next combat start after `this`."""
    (ts, length), (next_ts, next_length) = this, after
    if any(v is None for v in (ts, next_ts, length, next_length)):
        return False
    if next_length - length > ROUND_MAX_S:
        return False
    return not any(ts + SAME_START_S < t < next_ts - SAME_START_S for t in log_starts)


def _decided(rnd: dict, local_key: str | None) -> bool:
    """Tell whether the game ended for the local player in this round's combat."""
    alive = {p.get("player_key"): p.get("alive") for p in rnd.get("players") or []}
    out = local_key is not None and alive.get(local_key) == 0
    left = sum(a != 0 for a in alive.values())
    over = out or (len(alive) > 1 and left <= 1)
    return over and bool(_rewrites(rnd, "elimination"))


def mark_rounds(rounds: Sequence[dict], *, ended: bool, local_key: str | None = None) -> None:
    """Set `capture` on every round bundle of one match, given in order."""
    events = [e for r in rounds for e in r.get("events") or []]
    log_starts = _log_stamps(events, COMBAT_START)
    log_ends = _log_stamps(events, COMBAT_END)
    starts = [next(iter(_rewrites(r, None)), None) for r in rounds]
    for i, rnd in enumerate(rounds):
        if starts[i] is None:
            rnd["capture"] = PARTIAL if _rewrites(rnd, "elimination") else None
        elif _is_unsure(rnd) or _began_unseen(starts[i], log_starts, log_ends):
            rnd["capture"] = PARTIAL
        elif i + 1 < len(rounds):
            whole = starts[i + 1] is not None and _follows(starts[i], starts[i + 1], log_starts)
            rnd["capture"] = COMPLETE if whole else PARTIAL
        elif not ended:
            rnd["capture"] = OPEN
        else:
            rnd["capture"] = COMPLETE if _decided(rnd, local_key) else PARTIAL


def match_capture(doc: dict) -> dict:
    """Count the recorded, complete and partial rounds of a stored match."""
    # missed_start: the recording began after round one
    rounds = doc.get("rounds") or []
    states = [r.get("capture") for r in rounds]
    first = next((s for s in (next(iter(_rewrites(r, None)), None) for r in rounds) if s), None)
    missed = False
    if first is not None:
        zero = doc["match"].get("started_at")
        earlier = [t for t in _log_stamps(doc.get("events") or [], COMBAT_START)
                   if zero is not None and first[0] is not None
                   and zero < t < first[0] - SAME_START_S]
        missed = bool(earlier) or (first[1] or 0) > FIRST_START_MAX_S
    return {"rounds": sum(s is not None for s in states), "complete": states.count(COMPLETE),
            "partial": states.count(PARTIAL), "missed_start": missed}
