"""
tft/tft_final_board.py - the ended TFT game's final placement, board, traits
and comp, for the end-of-game rating (session 134 defect N8).

N8, measured (ops/runtime/tft_qa/20261025-085349/QA_REPORT.md): a 1st-place
Set 18 game was rated "8TH - full rebuild", grade F, comp "Dark Star
Vertical". performance_tracker.save_tft_rating read only two inputs, and at
TFT game end both are blank: data/tft_live_data.json (the vision feed, which
the standalone client never fills) and data/tft_coaching_data.json (reset to
the declared blank, which carries no alive_others). Its placement fallback
`alive_others` defaulted to 7, so EVERY unknown placement became 8th; its comp
came from data/comp_state.json, the overlay comp PLANNER's selection, dated
2026-09-03 (a Set 17 comp), and replaced the board with that comp's meta units.

The real record of the game exists in two places this module reads:

  1. the RM-616 store (tft/tft_placement.py, data/tft_matches/<gameId>.eog.json
     and .history.json): placement, final board with items, trait unit counts
     (EOG) and trait tiers, level and last round (history). Authoritative.
  2. the standalone client's per-round file TFTEoGStats.json
     (tft/tft_standalone.read_eog): the same document shape as the
     gameclient-eog-stats-block (tft_placement.parse_gameclient_eog), rewritten
     at every planning phase and at eliminations, so at game end it holds the
     final standing (QA N8: standing 1, players alive 1 at 14:28:29 UTC). Used
     only when the store has no record of that game yet - the post-game capture
     can land AFTER the lifecycle game-end rating (match 3: 09:29:44 vs
     09:28:52), and then the collector re-rates from the store
     (performance_tracker.rate_tft_game). Only when the file is POSITIVELY
     the ended game's (S136 T10, per_round_record): the file survives the
     game, so fresh is not proof of whose it is.

Trait activation and the comp name come from the GAME'S OWN set's CommunityDragon
breakpoints (data/meta/tft_set<N>_cdragon.json, N from the record's
setCoreName). A set that is not ingested gets no breakpoints - never another
set's file - and the naming then falls back to raw unit counts.

Read-only: this module writes nothing. Nothing identifying is read or kept
(tft_placement records hold no riot id / puuid).
"""
from __future__ import annotations

import logging
import math
import time
from pathlib import Path
from typing import Optional

from tft.tft_placement import display_from_id
from tft.tft_set import cdragon_path, load_json_file

_log = logging.getLogger("rc.tft.final_board")

# Same freshness bound as tft/tft_standalone.EOG_MAX_AGE_S: the client rewrites
# the per-round file at least once a round, and the game-end rating runs within
# seconds of the last write.
PER_ROUND_MAX_AGE_S = 300.0

# Double Up queue / type spellings (queue 1160 "Double Up (Workshop)" / PAIRS).
_DUO_QUEUE_IDS = frozenset({1160})
_DUO_MARKERS = ("PAIRS", "DOUBLE")

# 2100-01-01 UTC: a game end past it is a corrupt stamp, and
# datetime.fromtimestamp rejects far-future values (1e300) on every platform.
_MAX_STAMP = 4102444800.0

SOURCE_STORE = "store"
SOURCE_PER_ROUND = "per_round_file"


# -- small helpers -----------------------------------------------------------------

def _int(v) -> Optional[int]:
    if isinstance(v, bool):
        return None
    if isinstance(v, int):
        return v
    if isinstance(v, float) and not math.isnan(v) and v.is_integer():
        return int(v)
    return None


def _game_id(v) -> Optional[int]:
    """A positive game id: an int, an int-valued float, or a digit string -
    the spellings tft_placement.load accepts, so resolve_final and
    store_final agree on what names a game (true-audit s134 c7: "123" used
    to be ignored here and the current game used instead). None otherwise."""
    if isinstance(v, str):
        s = v.strip()
        # isascii: str.isdigit() is true for "2" superscript, which int() rejects.
        try:
            v = int(s) if s.isascii() and s.isdigit() else None
        except ValueError:      # past int()'s 4300-digit limit
            v = None
    gid = _int(v)
    return gid if gid is not None and gid > 0 else None


def _list(v) -> list:
    return v if isinstance(v, list) else []


def _stamp(v) -> Optional[float]:
    """A usable unix time (finite, 0 < t < _MAX_STAMP) as a float, else None: the rating
    passes it to datetime.fromtimestamp, which raises on NaN / inf and, on
    Windows, on a negative stamp."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        f = float(v)
    except OverflowError:       # an int beyond float range (a corrupt record)
        return None
    return f if math.isfinite(f) and 0 < f < _MAX_STAMP else None


def _unit_name(u) -> str:
    name = u.get("name") if isinstance(u, dict) else None
    return name if isinstance(name, str) else ""


def _item_names(u: dict) -> list[str]:
    return [i["name"] for i in _list(u.get("items"))
            if isinstance(i, dict) and isinstance(i.get("name"), str) and i["name"]]


def stage_from_last_round(last_round) -> int:
    """Stage of a match-history `last_round` (1-based round counter): stage 1
    has four rounds (1-1..1-4), every later stage seven, so round 33 = 6-1
    (QA match 3: last_round 33, ended at 6-1). 0 when unknown."""
    r = _int(last_round)
    if r is None or r < 1:
        return 0
    if r <= 4:
        return 1
    return 2 + (r - 5) // 7


def set_number_of(rec, root=None) -> Optional[int]:
    """The record's own set (setCoreName "TFTSet18" -> 18, else set_number)."""
    if not isinstance(rec, dict):
        return None
    n = None
    try:
        from tft import tft_set
        n = tft_set.parse_set_id(rec.get("set_core_name"))
    except Exception as exc:  # noqa: BLE001 - the set_number fallback still names it
        _log.warning("TFT set id of %r unreadable (%s: %s)",
                     rec.get("set_core_name"), type(exc).__name__, exc)
    if n is None:
        n = _int(rec.get("set_number"))
    return n


def _cdragon(set_number, root=None) -> dict:
    if set_number is None:
        return {}
    try:
        from tft import tft_set
        cd = tft_set.load_cdragon(set_number, root=root)
    except Exception as exc:  # noqa: BLE001
        _log.debug("TFT CommunityDragon data for set %s: %s", set_number, exc)
        return {}
    return cd if isinstance(cd, dict) else {}


def trait_breakpoints(set_number, root=None) -> dict:
    """{trait display name: sorted distinct breakpoints} from the set's own
    CommunityDragon extract; {} when that set is not ingested."""
    out = {}
    for t in _list(_cdragon(set_number, root).get("traits")):
        if not isinstance(t, dict) or not isinstance(t.get("name"), str):
            continue
        bps = sorted({b for b in _list(t.get("breakpoints"))
                      if isinstance(b, int) and not isinstance(b, bool) and b > 0})
        if bps:
            out[t["name"]] = bps
    return out


def unit_traits(set_number, root=None) -> dict:
    """{champion display name: [trait names]} from the set's own extract."""
    raw = _cdragon(set_number, root).get("unit_traits")
    if not isinstance(raw, dict):
        return {}
    return {k: [t for t in v if isinstance(t, str)] for k, v in raw.items()
            if isinstance(k, str) and isinstance(v, list)}


def unit_traits_by_api(set_number: int | None, root: object = None) -> dict[str, list[str]]:
    """Return {champion api id: [trait names]} from the set's own extract."""
    # S144-R-79: two units can share one display name (Set 19 has two Akalis),
    # so only the id says which traits a board unit has.
    return {u["apiName"]: [t for t in _list(u.get("traits")) if isinstance(t, str)]
            for u in _list(_cdragon(set_number, root).get("units"))
            if isinstance(u, dict) and isinstance(u.get("apiName"), str) and u["apiName"]}


# -- the set's own names -----------------------------------------------------------

# {path of a set extract: ((size, mtime_ns), {client id: display name})}.
_NAMES_CACHE: dict[str, tuple[tuple[int, int], dict[str, str]]] = {}
_NAMED_LISTS = ("units", "traits", "items", "augments")


def _names_by_id(set_number: int | None, root: object = None) -> dict[str, str]:
    # Read once per written file: the match list names every stored game.
    if set_number is None:
        return {}
    path = Path(cdragon_path(set_number, root=root))
    try:
        stat = path.stat()
    except OSError:
        return {}
    stamp = (stat.st_size, stat.st_mtime_ns)
    held = _NAMES_CACHE.get(str(path))
    if held is not None and held[0] == stamp:
        return held[1]
    doc = load_json_file(path)
    names = {row["apiName"]: row["name"].strip()
             for key in _NAMED_LISTS for row in _list(doc.get(key))
             if isinstance(row, dict) and isinstance(row.get("apiName"), str)
             and isinstance(row.get("name"), str) and row["name"].strip()}
    _NAMES_CACHE[str(path)] = (stamp, names)
    return names


def _renamed(row: object, id_key: str, names: dict[str, str]) -> object:
    # The row, or a copy under the set's name when the spelling rule named it.
    if not isinstance(row, dict):
        return row
    cid = row.get(id_key)
    real = names.get(cid) if isinstance(cid, str) else None
    if real is None or real == row.get("name") or row.get("name") != display_from_id(cid):
        return row
    return {**row, "name": real}


def _named_unit(unit: object, names: dict[str, str]) -> object:
    unit = _renamed(unit, "character_id", names)
    if not isinstance(unit, dict):
        return unit
    lists = {key: [_renamed(r, id_key, names) for r in unit[key]]
             for key, id_key in (("items", "name_id"), ("traits", "id"))
             if isinstance(unit.get(key), list)}
    return {**unit, **lists}


def _named_player(player: object, names: dict[str, str]) -> object:
    if not isinstance(player, dict):
        return player
    out = dict(player)
    if isinstance(out.get("board"), list):
        out["board"] = [_named_unit(u, names) for u in out["board"]]
    if isinstance(out.get("traits"), list):
        out["traits"] = [_renamed(t, "id", names) for t in out["traits"]]
    return out


def with_set_names(record: object, root: object = None) -> object:
    """Return a merged record whose guessed names are the set's own names."""
    # S144-R-244: match history and the standalone client's file carry ids only,
    # so tft_placement names their rows with display_from_id ("Kaisa",
    # "Component"). Only a name that rule gave is replaced, never one the client
    # sent. The record passed in is not changed.
    if not isinstance(record, dict) or not isinstance(record.get("players"), list):
        return record
    names = _names_by_id(set_number_of(record), root)
    if not names:
        return record
    return {**record, "players": [_named_player(p, names) for p in record["players"]]}


def set_trait_names(set_number: int | None, root: object = None) -> frozenset[str]:
    """Return the trait names of the set's own extract, empty when not ingested."""
    return frozenset(t["name"] for t in _list(_cdragon(set_number, root).get("traits"))
                     if isinstance(t, dict) and isinstance(t.get("name"), str))


def emblem_traits(set_number: int | None, root: object = None) -> dict[str, str]:
    """Return {emblem item api: trait name} from the set's own extract."""
    # By id, because a client id can keep a trait's old name: Set 18 calls
    # DA_18_EmblemSlayer "Ravager Emblem". A "Phantom Emblem" names no trait of
    # the set, so it is left out.
    names = set_trait_names(set_number, root)
    out = {}
    for item in _list(_cdragon(set_number, root).get("items")):
        api = item.get("apiName") if isinstance(item, dict) else None
        if not isinstance(api, str) or "Emblem" not in api:
            continue
        trait = _unit_name(item).removesuffix(" Emblem")
        if trait in names:
            out[api] = trait
    return out


def _emblem_trait(item: object, emblems: dict[str, str],
                  names: frozenset[str]) -> str | None:
    """Return the trait a held item grants, or None."""
    if not isinstance(item, dict):
        return None
    api = item.get("name_id")
    if isinstance(api, str) and api in emblems:
        return emblems[api]
    shown = _unit_name(item)
    trait = shown.removesuffix(" Emblem")
    # With no extract for the set (no names) the shown name is all there is.
    if not trait or trait == shown or (names and trait not in names):
        return None
    return trait


def _emblem_only_names(board: list[dict], names: frozenset[str]) -> set[str]:
    """Return the "<X>" of held "<X> Emblem" items that is no trait at all."""
    # Not a trait of the set (`names`) and not carried by a unit. Empty with no
    # extract for the set: nothing then says what a trait is.
    if not names:
        return set()
    shown = {n.removesuffix(" Emblem") for u in board for n in _item_names(u)
             if n.endswith(" Emblem")}
    carried = {_unit_name(t) for u in board for t in _list(u.get("traits"))}
    return shown - names - carried


def trait_counts_from_board(board, traits_by_unit: dict,
                            emblems: dict[str, str] | None = None,
                            names: frozenset[str] = frozenset(),
                            traits_by_api: dict[str, list[str]] | None = None) -> list[dict]:
    """Unique-unit trait counts of a board whose units carry no traits (the
    per-round file, the gameclient block), from the set's unit -> traits
    table plus the emblems held: by item id (`emblems`, emblem_traits), else
    by a "<Trait> Emblem" name that is in `names` (set_trait_names). With no
    `names` - a set that is not ingested - any such name counts. A unit is
    looked up and told apart by its client id when `traits_by_api`
    (unit_traits_by_api) is given and it has one, by its name otherwise."""
    counts: dict = {}
    seen = set()
    for u in _list(board):
        name = _unit_name(u)
        if not name:
            continue
        api = u.get("character_id")
        by_id = bool(traits_by_api) and isinstance(api, str) and bool(api)
        who = api if by_id else name
        if who in seen:
            continue
        seen.add(who)
        table = traits_by_api if by_id else traits_by_unit
        held = {t for t in _list(table.get(who)) if isinstance(t, str)}
        granted = {_emblem_trait(i, emblems or {}, names)
                   for i in _list(u.get("items"))}
        held |= granted - {None}
        for nm in held:
            counts[nm] = counts.get(nm, 0) + 1
    return [{"name": nm, "units": n} for nm, n in
            sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def classify_traits(traits, breakpoints: dict) -> list[dict]:
    """Each trait as {name, units, tier, tiers, active, unique}.

    `tier` = breakpoints reached (history's tier_current when the record
    carries one), `tiers` = breakpoints the set defines. With no breakpoint
    for the trait, `active` is the history tier when known, else units >= 2
    (the pre-N8 heuristic), and `tiers` is 0."""
    out = []
    for t in traits or []:
        if not isinstance(t, dict):
            continue
        name = t.get("name") or t.get("id")
        if not isinstance(name, str) or not name:
            continue
        units = _int(t.get("units")) or 0
        hist_tier = _int(t.get("tier"))
        bps = breakpoints.get(name) or []
        if bps:
            tier = sum(1 for b in bps if units >= b)
            if hist_tier is not None:
                tier = hist_tier
            active = tier > 0
        else:
            tier = hist_tier if hist_tier is not None else (1 if units >= 2 else 0)
            active = tier > 0
        out.append({"name": name, "units": units, "tier": tier, "tiers": len(bps),
                    "active": active, "unique": bool(bps) and bps[-1] <= 1})
    return out


def _rank_key(t: dict):
    frac = (t["tier"] / t["tiers"]) if t["tiers"] else 0.0
    return (-frac, -t["units"], t["name"])


def ordered_active(classified: list[dict]) -> list[dict]:
    """Active traits, strongest first: share of the trait's breakpoints
    reached, then unit count, then name. Unique one-unit traits last."""
    act = [t for t in classified if t["active"]]
    return (sorted([t for t in act if not t["unique"]], key=_rank_key)
            + sorted([t for t in act if t["unique"]], key=_rank_key))


def comp_name(classified: list[dict], limit: int = 3) -> str:
    """"Flora Fatalis 2 / Lunar 3 / Executioner 2" - the strongest active
    non-unique traits (the format performance_tracker._identify_comp uses)."""
    act = [t for t in ordered_active(classified) if not t["unique"]]
    if not act:
        act = ordered_active(classified)
    return " / ".join(f"{t['name']} {t['units']}" for t in act[:limit])


def is_duo_record(rec) -> bool:
    if not isinstance(rec, dict):
        return False
    if _int(rec.get("queue_id")) in _DUO_QUEUE_IDS:
        return True
    for k in ("queue_type", "game_type"):
        v = rec.get(k)
        if isinstance(v, str) and any(m in v.upper() for m in _DUO_MARKERS):
            return True
    return False


def local_player(rec) -> Optional[dict]:
    players = rec.get("players") if isinstance(rec, dict) else None
    for p in players if isinstance(players, list) else []:
        if isinstance(p, dict) and p.get("is_local") is True:
            return p
    return None


def _unit_label(u: dict) -> str:
    star = _int(u.get("star"))
    return f"{u.get('name')} {star}-star" if star else str(u.get("name"))


def _board_counts(board: list, set_n: int | None, root: object) -> list[dict]:
    return trait_counts_from_board(board, unit_traits(set_n, root),
                                   emblem_traits(set_n, root), set_trait_names(set_n, root),
                                   unit_traits_by_api(set_n, root))


def traits_on_board(rec: object, root: object = None) -> list[dict]:
    """Return the local player's traits counted from the final board, active first."""
    # RM-2240: the standalone client's file carries no traits. Empty when the
    # game's set is not ingested, so nothing is counted from emblems alone.
    set_n = set_number_of(rec, root)
    if not unit_traits_by_api(set_n, root):
        return []
    board = [u for u in _list((local_player(rec) or {}).get("board")) if _unit_name(u)]
    classified = classify_traits(_board_counts(board, set_n, root),
                                 trait_breakpoints(set_n, root))
    active = ordered_active(classified)
    return active + [t for t in classified if not t["active"]]


def traits_gap(rec: object, root: object = None) -> dict:
    """Return why a count of the local player's board can miss traits, {} when it cannot."""
    # {"no_data": True}: the game's set is not ingested, nothing was counted.
    # {"unknown": [unit names], "partial": bool, "origins_only": bool} otherwise.
    # The set file says it itself: `_complete` False, plus `traits_complete` on
    # each unit row and `_trait_coverage` (tft/setdata_cache.py). A file without
    # `_complete` is a full extract, and a unit it lists with no traits has none.
    board = [u for u in _list((local_player(rec) or {}).get("board")) if _unit_name(u)]
    if not board:
        return {}
    doc = _cdragon(set_number_of(rec, root), root)
    rows = {u["apiName"]: u for u in _list(doc.get("units"))
            if isinstance(u, dict) and isinstance(u.get("apiName"), str)}
    if not rows:
        return {"no_data": True}
    unfinished = doc.get("_complete") is False
    coverage = doc.get("_trait_coverage")
    mine = [(u, rows.get(u.get("character_id")) if isinstance(u.get("character_id"), str)
             else None) for u in board]
    unknown = sorted({_unit_name(row) or _unit_name(u) for u, row in mine
                      if row is None or (unfinished and not _list(row.get("traits")))})
    partial = unfinished and (bool(coverage) or any(
        row is not None and row.get("traits_complete") is not True for _, row in mine))
    if not unknown and not partial:
        return {}
    return {"unknown": unknown, "partial": partial, "origins_only": partial
            and isinstance(coverage, str) and coverage.startswith("origins")}


def final_from_record(rec, *, root=None, source: str = SOURCE_STORE) -> Optional[dict]:
    """The rating inputs of a merged tft_placement record (tft_placement.load /
    merge), or None when it names no local placement."""
    if not isinstance(rec, dict):
        return None
    placement = _int(rec.get("local_placement"))
    if placement is None or not 1 <= placement <= 8:
        return None
    rec = with_set_names(rec, root)
    me = local_player(rec) or {}
    # One malformed entry (a non-string name, a non-list items field) is
    # dropped or emptied, never a TypeError that loses the whole record.
    board = [u for u in _list(me.get("board")) if _unit_name(u)]
    # Carries first: star, then cost, then items held (EOG lists boardPieces in
    # board order, which is not a strength order).
    board = sorted(board, key=lambda u: (-(_int(u.get("star")) or 0),
                                         -(_int(u.get("cost")) or 0),
                                         -len(_list(u.get("items")))))
    set_n = set_number_of(rec, root)
    names = set_trait_names(set_n, root)
    # tft_placement._eog_trait_counts counts every "<X> Emblem" held, so a stored
    # record can list "Phantom". An entry with an id or a tier came from the client.
    no_trait = _emblem_only_names(board, names)
    traits = [t for t in _list(me.get("traits")) if _unit_name(t) not in no_trait
              or t.get("id") or t.get("tier") is not None]
    if not traits and board:
        traits = _board_counts(board, set_n, root)
    classified = classify_traits(traits, trait_breakpoints(set_n, root))
    active = ordered_active(classified)
    last_round = _int(me.get("last_round"))
    duo = is_duo_record(rec)
    shown = placement
    if duo and placement > 4:
        shown = (placement + 1) // 2
    ended = _stamp(rec.get("ended_at_effective_unix")) or _stamp(rec.get("captured_at_unix"))
    return {
        "game_id": _int(rec.get("game_id")) or 0,
        "placement": shown,
        "lobby_placement": placement,
        "is_duo": duo,
        "level": _int(me.get("level")) or 0,
        "last_round": last_round or 0,
        "stage": stage_from_last_round(last_round),
        "game_length_s": _int(rec.get("game_length_s")) or 0,
        "hp": _int(rec.get("local_hp")),
        "set_number": set_n or 0,
        "queue_id": _int(rec.get("queue_id")) or 0,
        "units": [_unit_label(u) for u in board],
        "board": [{"name": u.get("name"), "star": _int(u.get("star")),
                   "cost": _int(u.get("cost")),
                   "items": _item_names(u)}
                  for u in board],
        "traits": [f"{t['name']} {t['units']}" for t in active],
        "comp": comp_name(classified),
        "augments": [a for a in _list(me.get("augments")) if isinstance(a, str)],
        "source": source,
        "sources": [s for s in _list(rec.get("sources")) if isinstance(s, str)],
        "ended_at_unix": ended,
    }


# -- sources -------------------------------------------------------------------------

def per_round_is_final(doc, *, summoner_id=None) -> bool:
    """True when a per-round document records a FINISHED game for the local
    player: they are eliminated, or every opponent outside their Double Up
    team is. A mid-game write - local alive, someone else alive - holds a
    standing, not a result.

    S135 N13 (merged at the s135 landing): the local entry is the one
    tft/local_player.py picks - by the LCU summoner id; a human lobby flags all
    8 ``isInteractable`` - and an unknown local is NOT final, never a
    stranger's result. "Eliminated" is the ONE rule (``player_status``):
    health <= 0 on a scored entry (an eliminated player keeps a real standing
    and a health of -11..0); the game-start -1 / -1 placeholders (QA N10) are
    neither alive nor eliminated, so they never end a game."""
    from tft import local_player as _lp
    sb = doc.get("statsBlock") if isinstance(doc, dict) else None
    players = sb.get("players") if isinstance(sb, dict) else None
    if not isinstance(players, list):
        return False
    players = [p for p in players if isinstance(p, dict)]
    local, _basis = _lp.local_player(players, summoner_id=summoner_id)
    if local is None:
        return False
    if _lp.player_status(local) == _lp.ELIMINATED:
        return True
    team = _int(local.get("partnerGroupId")) or 0
    others = [p for p in players if p is not local
              and not (team and (_int(p.get("partnerGroupId")) or 0) == team)]
    return bool(others) and all(_lp.player_status(p) == _lp.ELIMINATED for p in others)


def per_round_record(now: Optional[float] = None, game_id=None) -> Optional[dict]:
    """The standalone client's per-round file as a merged tft_placement
    record, or None (missing, stale, not TFT, unparsable, or not POSITIVELY
    the game). The file read goes through tft_standalone.read_eog - its path
    seam is what tests redirect. The record carries `per_round_final`
    (per_round_is_final).

    S136 T10: the game is `game_id` when the caller knows it, else
    tft_standalone.current_game_id (the LCU snapshot's id, else the live game
    this process served); a file that is not that game's - another game's
    id, no id, or no current game at all - is no file (the T9 rule,
    tft_standalone.eog_for_game). It used to be taken whatever its game."""
    try:
        from tft import tft_placement, tft_standalone
        doc = tft_standalone.read_eog(now=now, max_age_s=PER_ROUND_MAX_AGE_S)
        if doc is None:
            return None
        lcu = tft_standalone.relay_lcu_snapshot()
        gid = str(game_id or "") or tft_standalone.current_game_id(lcu, now=now)
        doc = tft_standalone.eog_for_game(doc, gid)
        if doc is None:
            return None
        # S135 N13: the local entry by the LCU summoner id (the relay snapshot
        # the live source already reads), never the first isInteractable one.
        from tft.local_player import summoner_id_of
        sid = summoner_id_of(lcu)
        rec = tft_placement.parse_gameclient_eog(doc, now=now, local_summoner_id=sid)
        if not rec:
            return None
        rec = tft_placement.merge(rec, None)
        rec["per_round_final"] = per_round_is_final(doc, summoner_id=sid)
        return rec
    except Exception as exc:  # noqa: BLE001 - a bad file is "no file"
        # read_eog already turns a missing / stale / torn file into None, so
        # what lands here is a parser or reader defect: WARNING, not DEBUG
        # (true-audit s134 c7). Once per game end, never per tick.
        _log.warning("TFT per-round file unusable (%s: %s)", type(exc).__name__, exc)
        return None


def store_final(game_id, *, root=None, store_dir=None) -> Optional[dict]:
    """The rating inputs from the store record of `game_id`, or None."""
    try:
        from tft import tft_placement
        rec = tft_placement.load(game_id, store_dir=store_dir)
    except Exception as exc:  # noqa: BLE001
        _log.warning("TFT store read for game %s failed: %s", game_id, exc)
        return None
    return final_from_record(rec, root=root, source=SOURCE_STORE)


def resolve_final(root=None, *, game_id=None, now: Optional[float] = None,
                  store_dir=None) -> Optional[dict]:
    """The just-ended game's rating inputs: the store record of that game,
    else the per-round file's standing when that file records a finished
    game (per_round_is_final). The game is `game_id` when the caller knows
    it, else tft_standalone.current_game_id - never the per-round file's own
    gameId (S136 T10: a fresh file of ANOTHER game named "the game", so its
    store record or standing was rated as the one that just ended); the file
    counts only when it is positively that game's (per_round_record). None
    when neither source holds the game's result - the caller then has no
    placement, and must not invent one; the collector re-rates when the
    store record lands.

    `game_id` may be an int or a digit string (the spellings store_final
    takes); a named game the store already holds is returned without reading
    the per-round file or the relay LCU snapshot."""
    gid = _game_id(game_id)
    if gid:
        fin = store_final(gid, root=root, store_dir=store_dir)
        if fin:
            return fin
    pr = per_round_record(now=now if now is not None else time.time(), game_id=gid)
    pr_gid = _int(pr.get("game_id")) if pr else None
    if gid is None:
        gid = pr_gid       # matched to the current game, so it IS that game
        if gid:
            fin = store_final(gid, root=root, store_dir=store_dir)
            if fin:
                return fin
    if pr and pr.get("per_round_final") and pr_gid == gid:
        return final_from_record(pr, root=root, source=SOURCE_PER_ROUND)
    return None
