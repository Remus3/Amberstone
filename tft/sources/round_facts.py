# arch: stage, level, starting gold and verdict of each recorded TFT round | section=tft | frozen=no
"""Fills in what the client's files leave out of a recorded TFT round."""
# The per-round file has the HP and the boards of every player, and no stage,
# level, gold or result. Three of the four are on the screen, and RC's own
# screen reader has them (tft/hud/publish.py); the fourth takes the HP and the
# client's log.
#
#   stage, round, label   what the screen showed as the combat began (src ocr)
#   level                 the last level on the screen before the combat (ocr)
#   gold_start            the first gold on the screen in the round (ocr)
#   hp_end                the local HP on the screen in the next planning, if the
#                         next combat began with it (ocr); an elimination's 0 is
#                         the file's own
#   verdict               every player's HP from this combat start to the next
#                         one, and the victory cue in the client's log (src derived)
#
# THE VERDICT of a fight between players, with n of them in and f who lost HP:
#   our HP kept   win if a unit of ours spoke its victory line, or f = ceil(n/2)
#   our HP lost   loss if none did, and f <= floor(n/2)
#   else          null, as it is when an HP that has to be counted is not known
# It answers 31 of the 34 rounds of the games below whose streak was read off a
# frame, all 31 right. ACCEPTED: a draw and a lost fight that cost no HP, both in
# one round, look like four normal fights and can be told wrong. That is an
# estimated 0.5 percent of rounds or fewer.
# Reverses if: one wrong verdict in a labelled game, or a measured
# free-loss-plus-draw rate above 1 percent.
#
# NOTHING ELSE IS INFERRED. A field stays null when the screen was hidden
# or covered at the moment that counts, when two reads disagree, when a rewrite
# between two rounds was missed, or when the round's kind is not known. The live
# client API has no part in this: the standalone client does not serve it.
#
# MEASURED on two recorded games of 2026-10-25 (docs/TFT_PROGRAM.md 10.2):
#   * the file is rewritten as a combat starts, and the stage label changes only
#     when that combat is over: 21-58 s later in 48 rounds;
#   * the first frame with the new label already has the round's income in its
#     gold. An augment choice hides the gold for several reads and can pay
#     gold, so only one of the round's first two frames counts as its start;
#   * the HP on the screen after the label changed is the HP the next combat
#     starts with, from the first second on (80 of 80 frames);
#   * the victory line was spoken in 29 of the 34 combats that cost the player no
#     HP, and in none of the 19 that did.
#
# Everything is worked out again from the store and the reads at hand, and only
# what the store lacks is written: a restart, or a row lost to a lock, costs
# nothing, and nothing already stored is replaced.
from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Callable, Sequence
from itertools import pairwise
from typing import Any

from tft.hud.publish import HUD, HudPublisher, ScreenRead
from tft.rounds.capture import COMPLETE, ROUND_MAX_S
from tft.rounds.store import Env, RoundStore
from tft.tft_state_reader import SCHEDULE_NEUTRAL, round_schedule

SRC_SCREEN = "ocr"
SRC_DERIVED = "derived"
VERDICT_CONF = 0.9

READS_KEPT = 256
VOTES_MIN = 2  # one read alone can be a misread
BEFORE_S, AFTER_S = 20.0, 10.0  # the reads around a combat start that name its stage
SETTLE_S = 15.0  # after a combat start: those reads are in by then
COMBAT_END = "CombatDeparture"  # the log's name for it
START_S = 1.0  # a frame this much after the rewrite is still the planning's last
GOLD_LATE_S = 10.0  # gold first seen this long after the round before is not its start

_LABEL = re.compile(r"(\d)-(\d)")
_READ_FIELDS = ("label", "level", "gold_start")


def _spot(label: object) -> tuple[int, int] | None:
    """Return (stage, round) of a "3-2" label."""
    m = _LABEL.fullmatch(label) if isinstance(label, str) else None
    return (int(m[1]), int(m[2])) if m else None


def _env(read: ScreenRead, field: str, value: int) -> Env:
    return Env(value, read.conf.get(field, 0.5), SRC_SCREEN)


def _first_of(label: str, seen: Sequence[ScreenRead]) -> int | None:
    """Return where the round begins in ``seen``: its first read that the next one confirms."""
    for i, read in enumerate(seen[:-1]):
        if read.values["stage"] == label == seen[i + 1].values["stage"]:
            return i
    return None


def _level(reads: Sequence[ScreenRead], combat_ts: float) -> ScreenRead | None:
    """Return the last read with a level before the combat, if a neighbour agrees."""
    seen = [r for r in reads if "level" in r.values]
    last = max((i for i, r in enumerate(seen) if r.at <= combat_ts + START_S), default=None)
    if last is None:
        return None
    beside = seen[max(0, last - 1):last] + seen[last + 1:last + 2]
    level = seen[last].values["level"]
    return seen[last] if any(r.values["level"] == level for r in beside) else None


def _hp_after(rnd: dict, after: dict | None, reads: Sequence[ScreenRead]) -> Env | None:
    """Return the local HP the screen showed between the end of ``rnd`` and the next combat."""
    spot, began = _spot(rnd["label"]), rnd["combat_ts"]
    if rnd["capture"] != COMPLETE or after is None or spot is None:
        return None
    if began is None or after["combat_ts"] is None:
        return None
    # The label turns when the combat is over, and the HP beside it can still be
    # the old one: two reads in a row have to show what the next combat began with.
    until = min(after["combat_ts"], began + ROUND_MAX_S)
    seen = [r for r in reads if began < r.at <= until and r.values.get("hp")
            and (_spot(r.values.get("stage")) or spot) > spot]
    return next((_env(read, "hp", read.values["hp"]) for read, following in pairwise(seen)
                 if read.values["hp"] == following.values["hp"] == after["hp_start"]), None)


def screen_fields(combat_ts: float, reads: Sequence[ScreenRead]) -> dict[str, Any]:
    """Return what the screen showed of the round whose combat began at ``combat_ts``."""
    seen = [r for r in reads if "stage" in r.values
            and combat_ts - ROUND_MAX_S <= r.at <= combat_ts + AFTER_S]
    near = Counter(r.values["stage"] for r in seen if r.at >= combat_ts - BEFORE_S)
    label, votes = near.most_common(1)[0] if near else ("", 0)
    spot = _spot(label)
    if spot is None or votes < VOTES_MIN or 2 * votes <= near.total():
        return {}
    named = next(r for r in reversed(seen) if r.values["stage"] == label)
    out = {"label": label, "stage": _env(named, "stage", spot[0]),
           "round": _env(named, "stage", spot[1])}
    first = _first_of(label, seen)
    if first is None:
        return out
    mine = [r for r in seen[first:] if r.values["stage"] == label]
    level = _level(mine, combat_ts)
    if level is not None:
        out["level"] = _env(level, "level", level.values["level"])
    gold = next((r for r in mine[:2] if "gold" in r.values and r.at <= combat_ts + START_S), None)
    if gold is not None and first and gold.at - seen[first - 1].at <= GOLD_LATE_S:
        out["gold_start"] = _env(gold, "gold", gold.values["gold"])
    return out


# -- the verdict


def _kind(label: object, set_id: object) -> str | None:
    """Return "pve" or "pvp" as the set's schedule has the round, None when it does not say."""
    spot = _spot(label)
    if spot is None or not isinstance(set_id, int):
        return None
    schedule = round_schedule(set_id)
    if schedule.label == SCHEDULE_NEUTRAL or "carousel" in schedule.events.get(spot, ""):
        return None
    return "pve" if spot in schedule.pve else "pvp"


def _won_aloud(rnd: dict) -> bool:
    """Tell whether one of our units spoke its victory line before this combat ended."""
    # An event after that end belongs to a later combat, which may have no
    # rewrite of its own; without the end in the log nothing tells them apart.
    began, events = rnd["combat_ts"], rnd["events"]
    if began is None:
        return False
    end = min((e["ts"] for e in events if e["kind"] == "phase" and e["ts"] > began
               and e["payload"].get("phase") == COMBAT_END), default=began)
    return any(e["kind"] == "victory_vo" and began <= e["ts"] <= end for e in events)


def _fell(rnd: dict, after: dict, out_in: dict) -> tuple[int, int] | None:
    """Return (players who fought, players who lost HP), None when one is not known."""
    later = {p["player_key"]: p["hp"] for p in after["players"]}
    fought = fell = 0
    for p in rnd["players"]:
        key = p["player_key"]
        out = out_in.get(key) == rnd["round_seq"]  # his row says so in this very round
        if p["alive"] == 0 and not out:
            continue
        if not out and (p["hp"] is None or later.get(key) is None):
            return None
        fought, fell = fought + 1, fell + (out or later[key] < p["hp"])
    return fought, fell


def _fight(counts: tuple[int, int] | None, *, kept: bool, aloud: bool) -> str | None:
    """Return the verdict of a fight between players; the rule is at the top of this file."""
    if kept and aloud:
        return "win"
    if counts is None or aloud:
        return None
    fought, fell = counts
    if kept:
        return "win" if fell == (fought + 1) // 2 else None
    return "loss" if fell <= fought // 2 else None


def _last_verdict(rnd: dict, kind: str, local_key: object) -> str | None:
    """Return the verdict of the round that ended the game for the local player."""
    alive = {p["player_key"]: p["alive"] for p in rnd["players"]}
    if alive.pop(local_key, None) == 0:
        return "pve_loss" if kind == "pve" else None  # else a loss or a draw
    if alive and all(a == 0 for a in alive.values()) and _won_aloud(rnd):
        return "pve_win" if kind == "pve" else "win"
    return None


def verdict(rnd: dict, after: dict | None, doc: dict) -> str | None:
    """Return the local player's result in ``rnd``; ``after`` is the round that follows it."""
    local_key = next((p["player_key"] for p in doc["players"] if p["is_local"]), None)
    kind = _kind(rnd["label"], doc["match"]["set_id"])
    if rnd["capture"] != COMPLETE or local_key is None or kind is None:
        return None
    if after is None or any(p["player_key"] == local_key and p["alive"] == 0
                            for p in rnd["players"]):
        return _last_verdict(rnd, kind, local_key)
    start, end = rnd["hp_start"], after["hp_start"]
    if start is None or end is None or start <= 0 or end > start:
        return None
    aloud = _won_aloud(rnd)
    if kind == "pve":
        kept = "pve_win" if aloud else None
        return kept if end == start else "pve_loss"
    out_in = {p["player_key"]: p["eliminated_round_seq"] for p in doc["players"]}
    return _fight(_fell(rnd, after, out_in), kept=end == start, aloud=aloud)


# -- a match


def missing_fields(doc: dict, reads: Sequence[ScreenRead], until: float) -> dict[int, dict]:
    """Return {round_seq: fields} that can be told now and that the store lacks."""
    # ``until``: combats that began later are not looked at yet
    out: dict[int, dict] = {}
    rounds = doc.get("rounds") or []
    place, level = (0, 0), 0
    for i, rnd in enumerate(rounds):
        found = {}
        ts = rnd["combat_ts"]
        if ts is not None and ts <= until and any(
                rnd["stage" if f == "label" else f] is None for f in _READ_FIELDS):
            found = screen_fields(ts, reads)
        stored, seen = _spot(rnd["label"]), _spot(found.get("label"))
        if seen is not None and (seen <= place or (stored or seen) != seen):
            found, seen = {}, None  # a stage never goes back
        if "level" in found and found["level"].value < level:
            del found["level"]  # neither does a level
        place = stored or seen or place
        found = {k: v for k, v in found.items() if rnd[k] is None}
        level = rnd["level"] or (found["level"].value if "level" in found else level)
        after = rounds[i + 1] if i + 1 < len(rounds) else None
        now = {**rnd, "label": rnd["label"] or found.get("label")}
        hp = _hp_after(now, after, reads) if rnd["hp_end"] is None else None
        if hp is not None:
            found["hp_end"] = hp
        if rnd["verdict"] is None:
            said = verdict(now, after, doc)
            if said is not None:
                found["verdict"] = Env(said, VERDICT_CONF, SRC_DERIVED)
        if found:
            out[rnd["round_seq"]] = found
    return out


class RoundFacts:
    """Keeps the screen reads of a game and completes its stored rounds with them."""

    def __init__(self, clock: Callable[[], float], hud: HudPublisher | None = None) -> None:
        """Start with the reads the publisher still has."""
        self._clock, self._hud = clock, hud or HUD
        self._reads: deque[ScreenRead] = deque(maxlen=READS_KEPT)
        self._count = 0
        self._done: tuple | None = None  # the round this was last run for

    def collect(self) -> None:
        """Take the reads made since the last call."""
        self._count, new = self._hud.screen_reads(self._count)
        self._reads.extend(new)

    def write(self, store: RoundStore, match_id: str, newest: tuple, *, last: bool = False) -> None:
        """Complete the match; ``newest`` is the (round_seq, combat start) stored last."""
        # Twice a round is enough: as it is stored (the one before it is decided
        # then), and once the reads around its start are in.
        _seq, began = newest
        now = self._clock()
        settled = began is None or now >= began + SETTLE_S
        if not last and self._done == (*newest, settled):
            return
        doc = store.get_match(match_id)
        if doc is None:  # not there, or a failed read: the next pass asks again
            return
        self._done = (*newest, settled)
        until = float("inf") if last else now - SETTLE_S
        reads = sorted(self._reads, key=lambda r: r.at)
        for seq, fields in missing_fields(doc, reads, until).items():
            store.upsert_round(match_id, seq, **fields)
