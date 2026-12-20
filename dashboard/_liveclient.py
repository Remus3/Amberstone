"""Live Client + LCU relay summary helpers.

Tier 2 helper-shake (2026-05-01): extracted from web_dashboard.py.

Both summaries pull from the in-process vision server on Legion
(`127.0.0.1:8889`), which mirrors the latest LCU + Live Client
snapshots pushed by the relay agents (`lcu_agent.py`,
`liveclient_relay.py`, relocated 2026-05-29, ADR-011; the relay
self-heals by reading `:2999`/LCU in-process). Each summary
is a best-effort cheap
shape used by the dashboard:

  lcu_summary()        - champ-select / lobby / queue context
  liveclient_summary() - in-game derived fields (game_time, kda,
                         hp/mana/level/gold/cs) plus the SR build path
                         + owned-items list rendered by the icon grid

Both treat any HTTP failure or stale (>5 s) snapshot as "not in a
game / not in champ select" and return `{}` so callers can `if lc:`
cheaply. `lcu_summary` also treats a non-finite or >5 s future stamp
and a non-dict `data` as `{}` (s144 true-audit). Every leaf of the
`liveclient_summary` dict is JSON-strict (no NaN / inf); the clock,
level, scoreboard counts, ids and event times are bounded.

The vision server requires the `X-RC-Token` header (auth handled
inside the same Legion process). Token is sourced via
`core.vision_token` so it picks up the env / config rotation path.

`liveclient_summary()` enriches the raw frame with a curated build
path via `item_advisor.resolve_build` (+ boots phase + redundancy
filter). The import is hoisted to module scope - `item_advisor` is
pure-Python data dicts at load time with no expensive side effects.

RM-114 / item A-27 (2026-07-24): `resolve_build` covers only the 6
curated champions in `item_advisor.CHAMPION_BUILDS`, so the other 167
emitted no next-buy row. `core.next_buy_fallback` re-sources those from
the STATIC precomputed Daemon Slayer build-order tables (mode-aware
sr/aram/arena, no live :8860 call, kill switch
`RC_NEXTBUY_DS_FALLBACK=0`). It is consulted ONLY for a champion NOT in
`CHAMPION_BUILDS`, so the curated 6 keep priority and are byte-identical -
including a curated champion whose build is fully bought, for which
`resolve_build` also returns [].
"""
from __future__ import annotations

import json
import time
import urllib.request

from core import next_buy_fallback as _next_buy_fallback
from core.enemy_aware_stats import active_player_rows
from core.liveclient_coerce import as_bool, as_list
from core.live_event_deriver import OBJECTIVE_EVENT_NAMES
from core.loopback_http import open_local
from core.vision_token import get_vision_token
from core.ward_cue import compute_ward_cue
from item_advisor import (
    CHAMPION_BUILDS,
    boots_phase,
    endgame_boots_swap_target,
    is_redundant,
    resolve_build,
)

_VISION_TOKEN = get_vision_token()


def _int_or_zero(v) -> int:
    """RM-456 numeric-leaf seam: ``int(v)`` where ``int()`` accepts it, else 0.

    Deliberately ``int()`` with a wider except and NOTHING else, so every value
    that coerced before maps to the same int (valid frames byte-identical).
    ``int(None)`` raised TypeError, ``int("nan")`` / ``int(float("nan"))``
    ValueError and ``int(float("inf"))`` OverflowError; each one used to reach
    liveclient_summary's outer ``except`` and BLANK THE WHOLE SUMMARY. 0 is the
    same default a MISSING leaf already produced."""
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return 0


def _int_or_none(v) -> int | None:
    """RM-461: ``int(v)`` where ``int()`` accepts it, else None.

    The SAME accepted vocabulary as ``_int_or_zero`` (valid values map to the
    same int), but an unreadable or missing value stays None instead of a
    fabricated 0. Used where 0 is a COUNTABLE value to a consumer: the
    adaptation latch (``_adaptation_latch.compute``) skips a None cs /
    creep_score frame but latches a 0 for the rest of the game."""
    if v is None:
        return None
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError):
        return None


def _as_int(v) -> int:
    """Coerce a scoreboard value to a non-negative int; junk -> 0. Mirrors the
    client-side ``_bpInt`` (active_match.js) so a malformed live frame degrades
    to 0 rather than raising."""
    return max(0, _int_or_zero(v))


# RM-415: the envelope coercion seam for this module. ``d.get(k) or {}`` /
# ``or []`` substitutes only for a MISSING / falsey value and forwards a
# RETYPED one (string, bool, int) unchanged, so the next ``.get()`` / ``for``
# raised. liveclient_summary wraps its whole body in one ``except`` that
# returns ``{}``, so a single retyped inner field used to BLANK THE ENTIRE
# SUMMARY. core/liveclient_cache.py validates only the top-level envelope.
def _as_dict(v) -> dict:
    return v if isinstance(v, dict) else {}


def _as_list(v, field: str | None = None) -> list:
    """RM-602: delegates to ``core.liveclient_coerce.as_list``. A real list is
    unchanged; an OBJECT-SHAPED list (all-integer keys) is read as its values
    in numeric key order with one warning per field, where it used to be
    silently dropped to ``[]``; anything else is still ``[]``."""
    return as_list(v, field)


def _dicts(v, field: str | None = None) -> list:
    """The dict entries of ``v`` read through ``_as_list``, else ``[]``."""
    return [x for x in _as_list(v, field) if isinstance(x, dict)]


# s144 true-audit: plausibility bounds for the foreign :2999 frame. A value
# outside them is junk, not data: a 1e308 gameTime rendered a 30-digit clock, a
# 1e300 level a 301-digit int. Real games sit far inside every bound.
_MAX_GAME_S = 10 ** 6
_MAX_LEVEL = 100
_MAX_COUNT = 10 ** 6
_GAME_ID_LIMIT = 2 ** 63
_ITEM_ID_LIMIT = 10 ** 7
_ID_MAX_DIGITS = 20


def _str_or(v, default):
    """``v`` when it is a str, else ``default`` (the value a MISSING key gave)."""
    return v if isinstance(v, str) else default


def _count(v) -> int:
    """A scoreboard count: ``_as_int`` held to 0.._MAX_COUNT; beyond it, 0."""
    n = _as_int(v)
    return n if n <= _MAX_COUNT else 0


def _count_or_none(v: object) -> int | None:
    """Return a count or purse in 0.._MAX_COUNT, else None."""
    n = _int_or_none(v)
    return n if n is not None and 0 <= n <= _MAX_COUNT else None


def _current_hp(v: object) -> int | None:
    """Return own HP like ``_count_or_none``, but never 0 for a living player."""
    # S144-T-3375: flooring made 0.4 HP a 0, which the consumers read as dead.
    # A fraction below 0 is None like any other negative.
    if isinstance(v, float) and -1 < v < 1 and v != 0:
        return 1 if v > 0 else None
    return _count_or_none(v)


def _stat(v: object) -> int:
    """Return an own-champion number within +/-_MAX_COUNT, else 0.

    S144-T-3327: a 1e300 gold was a 301-digit int. A resist can be negative.
    """
    n = _int_or_zero(v)
    return n if abs(n) <= _MAX_COUNT else 0


def _event_time(t) -> float | None:
    """EventTime as a float in [0, _MAX_GAME_S], else None (skip the event).

    Only a real int / float (never a bool) is a time. NaN / inf used to reach
    /api/state as a bare ``NaN`` token (``json.dumps`` default), which the
    browser's ``JSON.parse`` rejects, and a long int raised OverflowError in
    ``float()`` and dropped every event of its kind."""
    if isinstance(t, bool) or not isinstance(t, (int, float)):
        return None
    if isinstance(t, int):
        return float(t) if 0 <= t <= _MAX_GAME_S else None
    return t if 0.0 <= t <= _MAX_GAME_S else None


def _positive_id(raw, limit: int) -> int | None:
    """A positive id below ``limit``, else None.

    Same vocabulary as game_reader/poller.py ``_positive_id``: an int (never a
    bool) or a string of ASCII digits with optional surrounding whitespace.
    Floats, containers, signs, exponents and non-ASCII digits are refused
    (``str(it.get("itemID"))`` used to turn None / True / 3031.0 / -7 into the
    ids "None" / "True" / "3031.0" / "-7")."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not (text.isascii() and text.isdigit()
                and len(text) <= _ID_MAX_DIGITS):
            return None
        value = int(text)
    else:
        return None
    return value if 0 < value < limit else None


def _item_id(raw) -> str:
    """Canonical item id string, or "" for a junk / missing itemID."""
    value = _positive_id(raw, _ITEM_ID_LIMIT)
    return str(value) if value is not None else ""


def _slot(v) -> int | None:
    """An inventory slot index (int 0..99, never a bool), else None."""
    if isinstance(v, bool) or not isinstance(v, int):
        return None
    return v if 0 <= v < 100 else None


def _item_ids(items) -> list:
    """The canonical ids of an ``items`` list, junk entries dropped."""
    return [iid for iid in (_item_id(it.get("itemID"))
                            for it in _dicts(items, "items")) if iid]


def _operator_row(active: dict, all_players: list) -> dict | None:
    """Return the one roster row that is the active player, else None.

    S144-T-3325: the first equal summonerName used to win, so a twin name, or
    two blank ones, could supply another player's row. The shared matcher finds
    the candidates, and several of them claim nobody.
    """
    rows = active_player_rows({"activePlayer": active,
                               "allPlayers": all_players})
    return rows[0] if len(rows) == 1 else None


def _lean_roster(all_players) -> list:
    """Project the raw Live Client ``allPlayers`` list down to the lean per-player
    shape the in-game BUILD panel counter-hint consumers read
    (``web/js/panels/active_match.js``): ``championName``/``rawChampionName`` +
    ``team`` + summoner identity (for ``_resolveMyTeam``) + item ids + scores +
    level. A faithful SUPERSET of the ``ui_mock`` fixture - it adds the
    live-only ``scores`` + ``level`` fields the C3 fed path needs. Fail-soft: a
    non-list input or a non-dict entry is skipped; missing fields degrade to
    empty/zero, never raise."""
    out: list = []
    for p in all_players if isinstance(all_players, list) else []:
        if not isinstance(p, dict):
            continue
        sc = _as_dict(p.get("scores"))
        # s144 true-audit: a junk itemID is None and a non-str identity field
        # is "" (the missing default), never a raw container for the JS side.
        items = [
            {"itemID": _positive_id(it.get("itemID"), _ITEM_ID_LIMIT),
             "slot": _slot(it.get("slot"))}
            for it in _dicts(p.get("items"), "items")
        ]
        out.append({
            "summonerName":    _str_or(p.get("summonerName"), ""),
            "riotIdGameName":  _str_or(p.get("riotIdGameName"), ""),
            "championName":    _str_or(p.get("championName"), ""),
            "rawChampionName": _str_or(p.get("rawChampionName"), ""),
            "team":            _str_or(p.get("team"), ""),
            "level":           _count(p.get("level")),
            "items":           items,
            "scores": {
                "kills":   _count(sc.get("kills")),
                "deaths":  _count(sc.get("deaths")),
                "assists": _count(sc.get("assists")),
            },
        })
    return out


def lcu_summary() -> dict:
    """Read latest LCU snapshot pushed by lcu_agent.py.
    Returns {} if relay isn't running or last push is stale (>5s)."""
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:8889/latest-lcu",
            headers={"X-RC-Token": _VISION_TOKEN},
        )
        with open_local(req, timeout=1) as r:
            wrap = json.loads(r.read())
        if not isinstance(wrap, dict) or "error" in wrap:
            return {}
        # s144 true-audit: the age must be a finite number within 5 s either
        # way. NaN / inf compared False against "> 5" and a stamp pushed
        # before a backward clock step sat in the future, so each read as
        # FRESH FOREVER after the agent stopped pushing. A non-number ts
        # raises here and lands in the except below.
        age = time.time() - wrap.get("ts", 0)
        if not -5 <= age <= 5:
            return {}
        data = wrap.get("data")
        # Callers read the result with ``.get``: a list / str ``data`` used
        # to be handed straight back against the dict contract.
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def liveclient_summary() -> dict:
    """Pull a few derived fields from the latest Live Client snapshot
    cached on the vision server. Used to fill dashboard placeholders that
    aren't in coach output (game_time, kda, hp/mana, level, gold, cs).
    Also computes the SR build path + owned-items list for the icon
    display."""
    out: dict = {}
    try:
        # HOT-02 (2026-07-09): reuse the shared background poll instead of a
        # per-build urlopen. core.liveclient_cache polls the SAME
        # /latest-liveclient endpoint every 0.5s into an immutable Snapshot; the
        # dashboard builds /api/state at ~2/s, so its own fetch was a redundant
        # round-trip that could stall the critical path up to 1s on a hung relay.
        # Snapshot.data is None (no game / fetch failed / relay "error") or a
        # stale (>5s) frame both map to the prior "return {}" contract.
        from core import liveclient_cache
        snap = liveclient_cache.get()
        if snap.data is None or snap.age_s > 5:
            return {}
        d = snap.data
        ap = _as_dict(d.get("activePlayer"))
        gd = _as_dict(d.get("gameData"))
        cs = _as_dict(ap.get("championStats"))
        all_players = _dicts(d.get("allPlayers"), "allPlayers")
        me_pl = _operator_row(ap, all_players)
        # RM-456: every numeric leaf goes through _int_or_zero so one None /
        # "nan" / inf leaf degrades THAT field to 0 instead of blanking the
        # whole summary via the outer except.
        gt = _int_or_zero(gd.get("gameTime", 0))
        # s144 true-audit: a clock outside 0.._MAX_GAME_S is junk and reads
        # as the missing default 0 ("-1:55" / a 30-digit clock before).
        if not 0 <= gt <= _MAX_GAME_S:
            gt = 0
        out["game_time_s"] = gt
        mm, ss = divmod(gt, 60)
        out["game_time"] = f"{mm}:{ss:02d}"
        # RM-461: level degrades to None, its MISSING default (stats_panel.js
        # renders a null level as "-"), never a fabricated 0. s144: so does
        # a level outside 1.._MAX_LEVEL.
        lvl = _int_or_none(ap.get("level"))
        out["level"] = lvl if lvl is not None and 1 <= lvl <= _MAX_LEVEL else None
        # RM-603: Q/W/E/R ranks for the skill-point tracker (descriptive
        # state). None unless all four read, so a partial frame is "no
        # reading" rather than fabricated zeros.
        try:
            from core.skill_point_tracker import read_skill_snapshot
            _sk = read_skill_snapshot({"level": ap.get("level"),
                                       "abilities": ap.get("abilities")})
        except Exception:  # noqa: BLE001 - degrade this field only (RM-456)
            _sk = None
        out["ability_ranks"] = dict(_sk.ranks) if _sk is not None else None
        # S144-T-3374 / S144-T-894: an unread purse or HP is None, never 0. HP 0
        # is a dead player and 0 gold an empty purse to the consumers.
        out["gold"]  = _count_or_none(ap.get("currentGold"))
        out["hp"]    = _current_hp(cs.get("currentHealth"))
        out["hp_max"]   = _stat(cs.get("maxHealth", 0))
        out["mana"]  = _stat(cs.get("resourceValue", 0))
        out["mana_max"] = _stat(cs.get("resourceMax", 0))
        # Slice 4b (2026-06-28): the API-backed stats the overlay stats mini-panel
        # renders. championStats is ground truth (HP/mana above + these); the
        # overlay augments the native HUD with them (a HUD *replacement* is not
        # possible - the API has no live ability/summoner cooldowns, buffs, or
        # wards, see docs). Ints are fine for a glanceable read.
        out["stats"] = {
            "ability_haste": _stat(cs.get("abilityHaste", 0)),
            "move_speed":    _stat(cs.get("moveSpeed", 0)),
            "armor":         _stat(cs.get("armor", 0)),
            "magic_resist":  _stat(cs.get("magicResist", 0)),
            "attack_damage": _stat(cs.get("attackDamage", 0)),
            "ability_power": _stat(cs.get("abilityPower", 0)),
            "resource_type": _str_or(cs.get("resourceType"), ""),
        }
        owned_items: list = []
        enemy_team: list = []
        ally_team: list = []
        enemy_item_ids: list = []
        ally_item_ids: list = []
        if me_pl:
            s = _as_dict(me_pl.get("scores"))
            # s144 true-audit: each score through _count, never interpolated
            # raw ("None/{'a': 1}/1e+308" before).
            out["kda"] = (f'{_count(s.get("kills"))}/{_count(s.get("deaths"))}'
                          f'/{_count(s.get("assists"))}')
            # RM-461: a missing OR unreadable creep score is None, not 0. The
            # adaptation latch skips a None cs frame but latches a 0 as
            # cs_at_10 / csd_at_15 for the rest of the game; stats_panel.js
            # renders a null cs as "-". Same seam as players[].creep_score.
            out["cs"]  = _count_or_none(s.get("creepScore"))
            # s144 true-audit: a non-str champion is None (its missing value)
            # and a non-str displayName "" - a list champion or a None name
            # used to raise in the build view below and lose sr_items.
            out["champion"] = _str_or(me_pl.get("championName"), None)
            owned_items = [_str_or(it.get("displayName"), "")
                           for it in _dicts(me_pl.get("items"), "items")]
            # s184 - item-id list so server-side consumers (archetype_mismatch
            # nudge, DS relscore / knobs build context) don't need a name -> id
            # resolver for the operator's own inventory.
            #
            # Trinkets + consumables are dropped because they occupy no
            # inventory slot: the Live Client serializes them inline with shop
            # items, so an unfiltered list reports a five-item build as six and
            # sends every length-vs-six-slots consumer into "build complete"
            # one item early, hiding last-item advice exactly where it matters
            # most. NON_INVENTORY_IDS is the single shared definition of that
            # set (s156 defect); never fork a private copy here.
            #
            # NB this makes the list NO LONGER positionally parallel to
            # ``owned_items`` below, which stays a raw slot dump on purpose -
            # the next-buy TRINKET nudge and the ward cue both require the
            # trinket to still be present in the name list.
            from core.daemon_slayer_resolver import NON_INVENTORY_IDS
            # s144 true-audit: ids are canonical (``_item_id``); a junk or
            # missing itemID is dropped here and in the per-team pools.
            owned_item_ids = [iid for iid in _item_ids(me_pl.get("items"))
                              if iid not in NON_INVENTORY_IDS]
            # S144-T-3326: without a side nobody is an ally or an enemy; every
            # other player used to be listed as an enemy.
            my_team = _str_or(me_pl.get("team"), "")
            enemy_team = [_str_or(p.get("championName"), "") for p in all_players
                          if my_team and p.get("team") and p["team"] != my_team]
            # Symmetric ally roster (full same-team champion list, incl the
            # operator). Consumed by routes_peel_priority (item 304 Phase D),
            # which drops self for its teammate-only peel verdict.
            ally_team = [_str_or(p.get("championName"), "") for p in all_players
                         if my_team and p.get("team") == my_team]
            # Per-team item-id pools for the deterministic heal-threat nudge
            # (core.heal_threat). allPlayers[].items is PUBLIC scoreboard data
            # for ALL 10 players (unlike gold, which is activePlayer-only), so
            # scanning enemy sustain + ally anti-heal is a hard live fact.
            enemy_item_ids = [iid for p in all_players
                              if my_team and p.get("team") and p["team"] != my_team
                              for iid in _item_ids(p.get("items"))]
            ally_item_ids = [iid for p in all_players
                             if my_team and p.get("team") == my_team
                             for iid in _item_ids(p.get("items"))]
            # Riot compliance 2026-08-11: the per-enemy summoner-spell producer
            # (slice 4, 2026-06-28) was REMOVED here along with its overlay
            # tap-tracker. Riot's third-party rules ban tracking enemy summoner
            # spell cooldowns, and a manual tap-to-count-down tracker is still an
            # enemy cooldown timer. Do not reinstate the enemy_spells key; see
            # docs/OVERLAY_COMPLIANCE_PLAN.md.
            # Per-player position + creep_score slice consumed by
            # _adaptation_latch.compute() to derive csd_at_15 (SR only).
            # is_active flags the operator's own row so the latch can find
            # the active player's position without a second summoner-name
            # match. Emitted as a flat list so the latch stays HTTP-agnostic.
            out["players"] = [
                {
                    "position":    _str_or(p.get("position"), ""),
                    "team":        _str_or(p.get("team"), ""),
                    # RM-461: None (not RM-456's 0) for a missing or
                    # unreadable creep score, so _find_opponent_cs returns
                    # None and csd_at_15 waits instead of latching a diff
                    # against a phantom 0. No JS reader (grepped).
                    "creep_score": _count_or_none(
                        _as_dict(p.get("scores")).get("creepScore")),
                    "is_active":   p is me_pl,
                }
                for p in all_players
            ]
            # Kill Participation (item 281) - a fully LIVE-derivable STATS
            # metric. allPlayers[].scores carries kills/assists for ALL 10
            # players (public scoreboard data, unlike gold), so summing the
            # active player's team kills + crediting the operator's own
            # kills+assists is a hard live fact. KP = involvements / team
            # kills. Emit ONLY when the denominator is > 0 (KP undefined at
            # 0 team kills). RM-461: each score goes through _int_or_zero, so
            # one None / junk value degrades THAT value to 0 (the default a
            # missing key already produced) instead of dropping the whole
            # percentage; the try stays as a last-resort guard.
            try:
                # s144 true-audit: _count, so a negative score can no longer
                # shrink the denominator or the numerator ("200%" before).
                team_kills = sum(
                    _count(_as_dict(p.get("scores")).get("kills", 0))
                    for p in all_players
                    if my_team and p.get("team") == my_team
                )
                if team_kills > 0:
                    involved = (_count(s.get("kills", 0))
                                + _count(s.get("assists", 0)))
                    pct = round(100 * involved / team_kills)
                    out["kill_participation_pct"] = f"{pct}%"
            except Exception:  # noqa: BLE001
                pass
        else:
            owned_item_ids = []
        out["game_mode"] = _str_or(gd.get("gameMode"), None)
        out["owned_items"] = owned_items
        out["owned_item_ids"] = owned_item_ids
        # QA1 overlay ward-ready cue: trinket off-cooldown (items[].canUse) +
        # control ward held (item 2055 count). Pure extract over the operator's
        # own inventory; always present (all-off when no live player) so the
        # overlay glyph can edge-detect the not-ready -> ready transition.
        out["ward_cue"] = compute_ward_cue(me_pl.get("items") if me_pl else None)
        out["enemy_team"]  = enemy_team
        out["ally_team"]   = ally_team
        out["enemy_item_ids"] = enemy_item_ids
        out["ally_item_ids"]  = ally_item_ids
        # RM-02 (2026-07-17): raw-ish allPlayers roster + activePlayer identity
        # for the in-game BUILD panel counter-hint chips. active_match.js keys
        # ``_hasRoster`` on ``lc.allPlayers``, resolves the operator's team via
        # ``_resolveMyTeam`` (activePlayer name vs each row's team + name), then
        # POSTs enemy names/items/scores/levels + ally items to /api/build-plan
        # (C2 antiheal / C6 tenacity / C3 fed / R102 enemy-profile / R103
        # counter-build). Emitted independent of ``me_pl`` - _resolveMyTeam does
        # its own match, so a summoner-name miss still ships the roster. Lean
        # projection via ``_lean_roster``; an empty list when no live roster ->
        # _hasRoster false -> honest COUNTER hide (identical to the pre-fix
        # live-absent behavior).
        out["allPlayers"] = _lean_roster(all_players)
        out["activePlayer"] = {
            "summonerName":   _str_or(ap.get("summonerName"), ""),
            "riotIdGameName": _str_or(ap.get("riotIdGameName"), ""),
        }
        # Inhibitor-down events for the respawn-timing callout. Live Client
        # emits InhibKilled with EventTime (s) + the structure name; we surface
        # raw {down_at_s, name} and let core.event_callouts compute the 300s
        # respawn ETA + parse the lane. Isolated try so a malformed events
        # block degrades to [] without dropping the rest of the summary.
        # NB: the Live Client `events` block is a TOP-LEVEL key of allgamedata
        # (sibling of gameData), NOT nested in gameData - read `d.get("events")`,
        # never `gd.get("events")` (the latter is always None and silently empties
        # every event-derived callout; verified live 2026-06-27).
        inhib_events: list = []
        try:
            for ev in _as_list(_as_dict(d.get("events")).get("Events"), "Events"):
                if not isinstance(ev, dict) or ev.get("EventName") != "InhibKilled":
                    continue
                # s144 true-audit: _event_time skips THIS event on a NaN /
                # inf / long-int / out-of-range time (a long int used to
                # raise and empty the whole list; NaN reached /api/state).
                t = _event_time(ev.get("EventTime"))
                if t is not None:
                    inhib_events.append({"down_at_s": t,
                                         "name": _str_or(ev.get("InhibKilled"), None)})
        except Exception:  # noqa: BLE001
            inhib_events = []
        out["inhib_events"] = inhib_events
        # RM-124: MinionsSpawning anchor for the deterministic wave/cannon clock.
        # Live Client emits a single MinionsSpawning event at first-wave spawn
        # with EventTime (s); we surface {at_s} and let core.event_callouts walk
        # the wave cadence forward from it (never a hardcoded spawn time). Same
        # top-level `events` block as inhib_events (see the :298-302 trap). One
        # anchor is enough, but we keep every valid one; wave_callout takes the
        # earliest. Isolated try so a malformed block degrades to [].
        minion_events: list = []
        try:
            for ev in _as_list(_as_dict(d.get("events")).get("Events"), "Events"):
                if not isinstance(ev, dict) or ev.get("EventName") != "MinionsSpawning":
                    continue
                t = _event_time(ev.get("EventTime"))
                if t is not None:
                    minion_events.append({"at_s": t})
        except Exception:  # noqa: BLE001
            minion_events = []
        out["minion_events"] = minion_events
        # Turret-down events for the instant base-siege callout
        # (core.event_callouts.structure_siege_callout). Same Live Client shape
        # as inhib_events: TurretKilled carries EventTime (s) + the structure
        # name. Isolated try so a malformed block degrades to [].
        turret_events: list = []
        try:
            for ev in _as_list(_as_dict(d.get("events")).get("Events"), "Events"):
                if not isinstance(ev, dict) or ev.get("EventName") != "TurretKilled":
                    continue
                t = _event_time(ev.get("EventTime"))
                if t is not None:
                    turret_events.append({"down_at_s": t,
                                          "name": _str_or(ev.get("TurretKilled"), None)})
        except Exception:  # noqa: BLE001
            turret_events = []
        out["turret_events"] = turret_events
        # RC2 P5.7 (WS4): neutral-objective kill events (dragon/baron/herald) for
        # the lost-objective macro response (core.macro_response). Same Live Client
        # events stream + EventTime (s) pattern as inhib_events above. KillerName is
        # a champion display name, so classify killer_team against the rosters built
        # above (enemy_team / ally_team) - macro_response keys on enemy kills.
        # Isolated try so a malformed events block degrades without dropping the
        # rest of the summary. RM-308(b): [] means "events read, no takes";
        # None means "no event data" (Events missing / not a list / parse
        # failure) - core.event_callouts resolves the two differently, so a
        # failed read must not masquerade as "nothing was taken".
        objective_events: list | None = []
        try:
            # RM-601: HordeKill is the voidgrub take (one event per grub);
            # it sat unmodelled, so grub takes never reached a callout.
            # RM-604: the name map is shared with core/live_event_deriver.py.
            _obj_names = OBJECTIVE_EVENT_NAMES
            # s144 true-audit: the rosters are str-only (enemy_team /
            # ally_team above) and only a str KillerName is looked up, so an
            # unhashable name can no longer raise here; and each event is
            # parsed in its OWN try, so one entry that still fails is skipped
            # instead of nulling every take of the game to "no event data".
            enemy_set = {c for c in enemy_team if c}
            ally_set = {c for c in ally_team if c}
            _raw_events = _as_dict(d.get("events")).get("Events")
            _ev_list = _as_list(_raw_events, "Events")
            # RM-602: an object-shaped Events block that coerces to entries IS
            # event data; only a non-list that coerces to nothing is "no data".
            if not isinstance(_raw_events, list) and not _ev_list:
                objective_events = None
            for ev in _ev_list:
                if not isinstance(ev, dict):
                    continue
                name = ev.get("EventName")
                obj = _obj_names.get(name) if isinstance(name, str) else None
                if obj is None:
                    continue
                t = _event_time(ev.get("EventTime"))
                if t is None:
                    continue
                try:
                    killer = ev.get("KillerName")
                    if not isinstance(killer, str):
                        killer_team = "unknown"
                    elif killer in enemy_set:
                        killer_team = "enemy"
                    elif killer in ally_set:
                        killer_team = "ally"
                    else:
                        killer_team = "unknown"
                    # RM-601: the wire sends Stolen as the STRING
                    # "True"/"False"; as_bool reads both forms, and a missing
                    # key is not a steal.
                    entry = {"name": obj, "killer_team": killer_team,
                             "down_at_s": t,
                             "stolen": as_bool(ev.get("Stolen"), False)}
                    # Elder discriminator for the epic-buff countdown
                    # (core.event_callouts.epic_buff_callouts). DragonKill
                    # carries a DragonType ("Fire"/"Earth".../"Elder");
                    # surface it as an additive key so name stays "dragon"
                    # and macro_response is unchanged. Only dragon events
                    # carry it.
                    if obj == "dragon":
                        dt = ev.get("DragonType")
                        if isinstance(dt, str) and dt:
                            entry["dragon_type"] = dt
                except Exception:  # noqa: BLE001 - skip THIS event only
                    continue
                objective_events.append(entry)
        except Exception:  # noqa: BLE001
            objective_events = None
        out["objective_events"] = objective_events
        # R221: wave-clock anchor. Minion waves are the only fully deterministic
        # timer in the game, but nothing else in the frame reports one - allPlayers
        # carries a cumulative creepScore, never a per-wave boundary, so a consumer
        # asking "how long until the next wave" or "did I miss the last one" has no
        # source. MinionsSpawning is that source: the Live Client emits it once per
        # wave with the authoritative EventTime, which beats deriving waves from
        # gameTime arithmetic (spawn cadence shifts by mode and by the 15:00 SR
        # inflection). Bare marker - it carries NO payload key beyond the stream's
        # own EventID, so there is nothing to surface but the clock and the ordinal;
        # event_id degrades to None rather than dropping the row, since the wave
        # time is the useful half. Same TOP-LEVEL `d.get("events")` read as the
        # three extracts above (see the inhib_events note) and the same isolated
        # try so a malformed events block degrades to [].
        minion_spawn_events: list = []
        try:
            for ev in _as_list(_as_dict(d.get("events")).get("Events"), "Events"):
                if not isinstance(ev, dict) or ev.get("EventName") != "MinionsSpawning":
                    continue
                t = _event_time(ev.get("EventTime"))
                if t is None:
                    continue
                eid = ev.get("EventID")
                if not isinstance(eid, int) or isinstance(eid, bool):
                    eid = None
                minion_spawn_events.append({"spawn_at_s": t,
                                            "event_id": eid})
        except Exception:  # noqa: BLE001
            minion_spawn_events = []
        out["minion_spawn_events"] = minion_spawn_events
        # s184 - surface liveclient's gameId for per-game dedup tokens
        # (archetype-nudge state). Live Client doesn't always expose this
        # at gameData root; fall back to "" so callers detect absence.
        # s144 true-audit: a canonical positive decimal or "" (the poller's
        # LCU game id rule) - True / 1.5 / -5 / a dict used to become the
        # per-game dedup token.
        gid = _positive_id(gd.get("gameId"), _GAME_ID_LIMIT)
        if gid is None:
            gid = _positive_id(gd.get("gameID"), _GAME_ID_LIMIT)
        out["game_id"] = str(gid) if gid is not None else ""

        # Build path + boots phase via item_advisor (works for SR/Practice;
        # ARAM/Arena/Brawl have their own flows but this fallback is OK).
        try:
            champ = out.get("champion", "")
            if champ:
                build = resolve_build(champ, enemy_team, owned_items)
                # RM-114 / item A-27: resolve_build is a 6-of-173 curated
                # table (the operator's own pool), so 97 percent of the roster
                # produced NO next-buy row and the in-game GOLD / TRINKET rows
                # rendered "-". Re-source the missing builds from the STATIC
                # precomputed DS build-order tables - FALLBACK ONLY, so the 6
                # curated builds keep priority and come through byte-identical.
                # Static file read, never a live :8860 call, so it cannot stall
                # this path; fail-soft to [] on any error (kill switch
                # RC_NEXTBUY_DS_FALLBACK=0). The result feeds the SAME
                # boots-phase / is_redundant pipeline below, not around it.
                # RM-164: enemy_team is handed through so the fallback reads
                # the DS table's ad_heavy / ap_heavy column instead of always
                # balanced. Same roster resolve_build already receives on the
                # line above, so this adds no data source and no new failure
                # mode; a comp that does not lean resolves back to balanced.
                # Gate on the TABLE, not on the resolved list: resolve_build
                # also returns [] for a CURATED champion whose every item is
                # owned or exclusion-redundant, and that finished build must
                # not be re-sourced from the DS table (item_advisor residual
                # (a); same predicate as item_advisor.get_purchase_advice).
                if champ not in CHAMPION_BUILDS:
                    try:
                        build = _next_buy_fallback.fallback_build(
                            champ, out.get("game_mode"), enemy_team
                        )
                    except Exception:  # noqa: BLE001
                        build = []
                norm_owned = {x.lower().strip() for x in owned_items}
                items_view = []
                # 1. Owned items first (green) - skip trinket since it never sells.
                for it in owned_items:
                    if not it: continue
                    if it.lower().strip() in {"farsight alteration", "stealth ward",
                                              "oracle lens", "scrying orb",
                                              "warding totem"}:
                        continue
                    items_view.append({"name": it, "owned": True, "next": False})
                # 2. Suggested next items (not owned). Skip exclusion-redundant ones.
                for it in build:
                    if it.lower().strip() in norm_owned:
                        continue
                    redundant, _why = is_redundant(it, owned_items)
                    if redundant:
                        continue
                    items_view.append({"name": it, "owned": False, "next": True})
                out["sr_items"] = items_view[:9]  # cap at 9 for grid sanity
                out["sr_boots_phase"] = boots_phase(
                    out.get("level") or 1,
                    out.get("gold") or 0,
                    sum(1 for x in owned_items if x),
                    owned_items,
                )
                if out["sr_boots_phase"] in ("consider_sell", "sell_for_quest"):
                    swap = endgame_boots_swap_target(champ, enemy_team, owned_items)
                    if swap and swap[0]:
                        out["sr_boots_swap"] = {"item": swap[0], "reason": swap[1]}
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        return {}
    return out
