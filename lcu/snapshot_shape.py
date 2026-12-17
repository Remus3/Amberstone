"""Full LCU snapshot shaping, decoupled from any LCU transport.

Extracted verbatim from ``tools/lcu_agent.capture_state()`` (2026-07-20,
RC2 RM-03 E12 lever L3). ``lcu/champ_select_shape.py`` already lifted the
champ-select sub-shape; this module lifts the REST of the snapshot (phase,
ready-check, lobby members, cherry-augment probe, game_id, mastery) so the
dashboard's ``build_state`` can source the whole payload from an in-process
``LcuClient`` instead of round-tripping ``tools/lcu_agent`` through the
:8889 relay. ONE implementation, driven by whichever transport the caller
injects, keeps the agent-posted payload and the in-process payload byte
identical.

The only dependency is an injected request callable with the agent's
contract::

    request(method: str, path: str, body: dict | None = None)
        -> (payload: object, err: str | None)

so this module holds no connection, no lockfile, and no agent globals
(CONFIG / TOKEN / _lcu). It imports nothing beyond the stdlib +
``lcu.champ_select_shape`` and is importable from the dashboard process
without dragging in the agent's push loops.

Two per-process caches live here (moved verbatim from the agent): the
per-summoner-id lookup cache and the mastery cache. They are shared by
every caller in a process, exactly as they were when they lived on the
agent module. ``shape_snapshot`` is the top-level entry; the underscore
helpers are re-exported from ``tools/lcu_agent`` so the existing agent
tests that patch / call them by their agent names keep working.
"""
from __future__ import annotations

import math
import time
from typing import Callable

from lcu import draft_log as _draft_log
from lcu.champ_select_shape import shape_champ_select
# RM-367: the single in-package answer to "does this gameflow body name a
# phase". Owned by lcu_pregame (RM-347), which documents the rule; a near-copy
# here is the private-copy drift class, so this imports rather than restates.
from lcu.lcu_pregame import _phase_or_none


# -- Lobby members forwarding ------------------------------------------------
#
# s170 (2026-05-11): the dashboard's view-lobby panel (_lobbyViewRefresh +
# _renderTop8 in web/js/main.js) expects state["lobby"].members[] with a
# rich shape (riot_id, is_leader, position_preferences, etc.). The agent
# was only forwarding queueId + game_mode + map_id; everything member-shaped
# in the panel was running on placeholders. This block extracts what LCU
# already publishes on /lol-lobby/v2/lobby + the local matchmaking search
# endpoint. Legion enriches with rank / games-with-me / online status -
# the agent is forwarder-only.

# queue_id -> human-readable name. Dashboard falls back to ("queue " + id)
# when queue_name is missing, so this map is best-effort. Common queues
# the operator sees; extend as needed.
_LOBBY_QUEUE_NAMES = {
    400: "Normal Draft",
    420: "Ranked Solo/Duo",
    430: "Normal Blind",
    440: "Ranked Flex",
    450: "ARAM",
    480: "Swiftplay",
    490: "Quickplay",
    700: "Clash",
    720: "Clash ARAM",
    830: "Co-op vs AI Intro",
    840: "Co-op vs AI Beginner",
    850: "Co-op vs AI Intermediate",
    900: "URF",
    920: "Poro King",
    1020: "One for All",
    1090: "TFT Normal",
    1100: "TFT Ranked",
    1110: "TFT Tutorial",
    1130: "TFT Hyper Roll",
    1160: "TFT Double Up",
    1300: "Nexus Blitz",
    1400: "Ultimate Spellbook",
    1750: "Arena",  # Arena 3x6 (CHERRY mapId 30). Was 1700/1710 pre-16.10 - retired from live LCU /lol-game-queues/v1/queues catalog 2026-05-24 (#89 verification).
    1810: "Swarm",
    1820: "Swarm (Solo)",
    1830: "Swarm (Duo)",
    1840: "Swarm (Trio)",
    1850: "Swarm (Quad)",
    1900: "URF",
    2400: "ARAM Mayhem",  # KIWI gameMode - queueId confirmed s220 (920 = Poro King). Brawl (2300) retired from rotation s214.
}


# Per-summoner-id cache for `/lol-summoner/v1/summoners/{id}` lookups.
# Current LCU builds frequently return empty gameName/tagLine on
# `/lol-lobby/v2/lobby` members, so we enrich by summoner-id. TTL is
# 10 min because riot-id changes are rare (and would re-fire on next
# capture cycle anyway since cache is per-process).
_SUMMONER_LOOKUP_TTL_S = 600.0
# RM-293(a): a MISS (404, transport error, non-dict) is remembered too, under
# its own SHORT ttl. Without it an id LCU keeps declining was re-fetched every
# capture tick (1 Hz in tools/lcu_agent.py); kept short so a transient blip
# cannot suppress a real lookup for the full success ttl.
_SUMMONER_MISS_TTL_S = 30.0
# The TTL alone bounded FRESHNESS, never SIZE: an expired entry was re-fetched
# but never removed, so the dict grew monotonically for the life of the
# process. The dashboard runs for days across many lobbies, and every distinct
# lobby member ever seen kept a row. Evict on insert (2026-08-31, lane 8
# cycle 35): drop everything already past its TTL, and if that is still not
# enough, drop the oldest rows until the cap holds.
_SUMMONER_LOOKUP_CACHE_MAX = 256
_summoner_lookup_cache: dict = {}  # {sid: {"data": {...}, "fetched_at": float}}


def _coerce_int(value, default: int = 0) -> int:
    """Best-effort int cast for a field LCU supplies, never raising.

    The League client changes field TYPES between builds (the Riot ID
    migration alone re-typed several), so every int-cast over an LCU value
    needs the same guard. This module already applied it by hand in some
    places and not others - ``_slim_lobby_member`` guarded ``summonerId``
    while ``_resolve_local_summoner_id`` cast the SAME field bare, and the
    mastery loop guarded ``championId`` while leaving its six siblings
    exposed. One helper so the guard cannot be forgotten again.

    OverflowError is caught alongside TypeError/ValueError and is NOT
    theoretical: ``json.loads`` accepts the non-standard ``Infinity``
    literal unless a ``parse_constant`` is supplied, and neither transport
    supplies one (``lcu_request`` in tools/lcu_agent.py, ``LcuClient._request``
    in lcu/lcu_client.py).
    ``int(float("inf"))`` raises OverflowError, which is an ArithmeticError
    and so is caught by neither of the other two arms.
    """
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


# S144-T-2574 / S144-T-2575 / S144-T-2577 (lane 8 cycle 628): the typed
# readers below are STRICTER than _coerce_int, for the fields whose value is
# an identity or is published as-is. int() reads True as 1, truncates 1.5 to
# 1, and its str parse accepts "1_0", "+5", non-ASCII digits and NBSP
# padding; none of those names a queue, a map, a game or a summoner. A
# summoner / game id is 64-bit on the wire, so _ID_MAX bounds it: a larger
# value names nothing, and one past the 4300-digit int-to-str limit RAISED
# out of the request-path f-string in _lookup_summoner_by_id. Queue / map
# ids and sizes are int32. JSON whitespace (SP / HTAB / LF / CR) is the only
# padding a str may carry.
_ID_MAX = 2**63 - 1
_ID_DIGITS_MAX = 19
_INT32_MIN = -(2**31)
_INT32_MAX = 2**31 - 1
_JSON_WS = " \t\n\r"


# An int in [lo, hi] from an LCU field, else 0; never raises. A bool is not a
# number; a float counts only when integral and finite (inf / nan fail
# is_integer); a str only when it is ASCII digits, one leading "-" allowed,
# after a JSON-whitespace trim.
def _as_int_field(value: object, lo: int, hi: int) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, float):
        value = int(value) if value.is_integer() else 0
    elif isinstance(value, str):
        text = value.strip(_JSON_WS)
        digits = text.removeprefix("-")
        ok = digits.isascii() and digits.isdigit()
        value = int(text) if ok and len(digits) <= _ID_DIGITS_MAX else 0
    elif not isinstance(value, int):
        return 0
    return value if lo <= value <= hi else 0


# A positive 64-bit id (summoner, game), else 0.
def _as_id(value: object) -> int:
    return _as_int_field(value, 1, _ID_MAX)


# The LCU str field, else "" (a dict / number / bool is not a name).
def _str_or_empty(value: object) -> str:
    return value if isinstance(value, str) else ""


# A finite number to publish as-is, else None: a non-finite float makes the
# snapshot non-strict JSON (json.dumps writes the non-JSON token Infinity),
# and an int is bounded so it can always become a float downstream.
def _finite_or_none(value: object) -> float | int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if _INT32_MIN <= value <= _INT32_MAX else None
    if isinstance(value, float) and math.isfinite(value):
        return value
    return None


def _prune_summoner_lookup_cache(now: float) -> None:
    """Keep ``_summoner_lookup_cache`` under ``_SUMMONER_LOOKUP_CACHE_MAX``."""
    if len(_summoner_lookup_cache) < _SUMMONER_LOOKUP_CACHE_MAX:
        return
    for sid, row in list(_summoner_lookup_cache.items()):
        if now - row.get("fetched_at", 0.0) >= _SUMMONER_LOOKUP_TTL_S:
            _summoner_lookup_cache.pop(sid, None)
    if len(_summoner_lookup_cache) < _SUMMONER_LOOKUP_CACHE_MAX:
        return
    # Materialise with list() BEFORE sorting: this cache is process-global
    # and the dashboard reaches it from more than one handler thread, so
    # iterating the live dict could raise "dictionary changed size during
    # iteration". pop(sid, None) is likewise tolerant of a racing eviction.
    for sid, _row in sorted(_summoner_lookup_cache.items(),
                            key=lambda kv: kv[1].get("fetched_at", 0.0)):
        if len(_summoner_lookup_cache) < _SUMMONER_LOOKUP_CACHE_MAX:
            break
        _summoner_lookup_cache.pop(sid, None)


def _lookup_summoner_by_id(request: Callable[..., tuple], sid: int):
    """Fetch summoner profile by summonerId; cached with TTL.

    Returns the LCU summoner dict (with gameName/tagLine/summonerName/
    summonerLevel/puuid) or None when unreachable. Quiet failure -
    callers must tolerate missing data and emit empty strings.
    """
    # Coerce HERE rather than trusting callers. ``sid`` is interpolated into
    # the request path below - a string argument would build
    # ``/lol-summoner/v1/summoners/../../<anything>`` and the LCU agent's
    # transport concatenates it raw. ``tools/lcu_agent.py`` used to re-export
    # this helper with an unenforced ``sid: int`` annotation; that zero-caller
    # re-export was deleted (RM-293(c)), and this coercion is the guard.
    # S144-T-2577: a bool, a negative or an unbounded id is refused here too.
    sid = _as_id(sid)
    if not sid:
        return None
    cached = _summoner_lookup_cache.get(sid)
    now = time.time()
    if cached:
        ttl = (_SUMMONER_MISS_TTL_S if cached.get("data") is None
               else _SUMMONER_LOOKUP_TTL_S)
        if (now - cached.get("fetched_at", 0)) < ttl:
            return cached.get("data")
    payload, _err = request("GET", f"/lol-summoner/v1/summoners/{sid}")
    if not isinstance(payload, dict):
        _prune_summoner_lookup_cache(now)
        _summoner_lookup_cache[sid] = {"data": None, "fetched_at": now}
        return None
    _prune_summoner_lookup_cache(now)
    _summoner_lookup_cache[sid] = {"data": payload, "fetched_at": now}
    return payload


def _reset_summoner_lookup_cache_for_tests() -> None:
    _summoner_lookup_cache.clear()


def _slim_lobby_member(request: Callable[..., tuple], m, *,
                       local_summoner_id: int | None = None,
                       enrich: bool = False) -> dict | None:
    """Distil one LCU lobby-member entry into the dashboard's wire shape.

    LCU fields vary by client version - older builds emit ``summonerName``
    only; newer builds emit ``gameName`` + ``tagLine``. We forward both so
    Legion's panel can pick whichever it prefers and so the riot_id
    composition (``GameName#TagLine``) is available when possible.

    When ``local_summoner_id`` is supplied, ``is_self`` is computed by
    matching ``summonerId``. This is more reliable than LCU's
    ``isLocalMember`` flag which is unset on current client builds.

    When ``enrich=True`` and names are missing, fetch them via
    ``/lol-summoner/v1/summoners/{summonerId}``. Off by default to keep
    the function pure for unit tests; capture_state passes True.

    Returns None when ``m`` isn't a dict so the caller can drop garbage
    without a try/except.
    """
    if not isinstance(m, dict):
        return None
    game_name = str(m.get("gameName") or "")
    tag_line  = str(m.get("tagLine") or "")
    summ_name = str(m.get("summonerName") or "")
    sid = _as_id(m.get("summonerId"))
    lvl = _coerce_int(m.get("summonerLevel") or 0)

    # s170.1: enrich missing names via per-summoner lookup. Current LCU
    # builds frequently leave gameName/tagLine empty on lobby members.
    if enrich and sid and not (game_name and tag_line):
        prof = _lookup_summoner_by_id(request, sid)
        if isinstance(prof, dict):
            game_name = game_name or str(prof.get("gameName") or "")
            tag_line  = tag_line  or str(prof.get("tagLine") or "")
            summ_name = summ_name or str(prof.get("displayName") or prof.get("internalName") or "")
            if not lvl:
                lvl = _coerce_int(prof.get("summonerLevel") or 0)

    riot_id = f"{game_name}#{tag_line}" if game_name and tag_line else summ_name

    # is_self: prefer summoner-id match (reliable on current LCU builds);
    # fall back to the LCU ``isLocalMember`` flag (works on older builds).
    # _coerce_int, not int(): this helper is re-exported through
    # tools/lcu_agent and its docstring promises totality over garbage, so
    # the comparison must not raise on a caller-supplied bad id either. A
    # local id that cannot be parsed falls back to the isLocalMember flag
    # rather than silently marking every member "not me".
    _local_sid = (None if local_summoner_id is None
                  else _as_id(local_summoner_id))
    is_self = (sid == _local_sid) if (_local_sid and sid) else bool(m.get("isLocalMember"))

    return {
        "puuid":          str(m.get("puuid") or ""),
        "summoner_id":    sid,
        "summoner_name":  summ_name or game_name,
        "game_name":      game_name,
        "tag_line":       tag_line,
        "riot_id":        riot_id,
        "is_leader":      bool(m.get("isLeader")),
        "is_self":        is_self,
        "is_owner":       bool(m.get("isOwner")),
        "summoner_level": lvl,
        "ready":          bool(m.get("ready")),
        "position_preferences": {
            "first_preference":  str(m.get("firstPositionPreference") or "UNSELECTED").upper(),
            "second_preference": str(m.get("secondPositionPreference") or "UNSELECTED").upper(),
        },
    }


def _derive_search_state(phase: str, search_payload) -> str:
    """Map LCU phase + matchmaking-search response into the three states the
    dashboard understands: ``Idle`` / ``Searching`` / ``MatchFound``.

    The matchmaking-search endpoint (/lol-matchmaking/v1/search) returns
    ``{searchState: "Invalid"|"Searching"|"AwaitingMatch"|"Found"}`` when
    reachable; we prefer it when available because phase=Lobby can still
    mean "queueing" on the LCU side between the dodge-recovery and the
    actual ChampSelect dispatch. Fall back to phase mapping otherwise.
    """
    if isinstance(search_payload, dict):
        ss = str(search_payload.get("searchState") or "").lower()
        if ss in ("searching", "awaitingmatch"):
            return "Searching"
        if ss in ("found", "matchfound"):
            return "MatchFound"
    if phase == "Matchmaking":
        return "Searching"
    if phase == "ReadyCheck":
        return "MatchFound"
    return "Idle"


# -- LCU mastery cache -------------------------------------------------------
#
# Priority 8 (2026-05-10): pull the operator's full champion-mastery list
# directly from LCU at /lol-collections/v1/inventories/<sid>/champion-mastery.
# Free + instant, no Riot Web API rate limit, no PUUID lookup needed.
# Refreshed lazily - first capture after ChampSelect entry, then at most
# once every MASTERY_TTL_S to avoid spamming LCU.

MASTERY_TTL_S = 300.0  # 5 min - mastery doesn't shift faster than that

# Session-relevant phases: the local player's mastery is published in these.
# Reconnect is the same live game as InProgress (S136 T5).
_MASTERY_PHASES = frozenset({
    "Lobby", "Matchmaking", "ReadyCheck",
    "ChampSelect", "GameStart", "InProgress", "Reconnect", "WaitingForStats",
})
# The local summoner id is stamped in every mastery phase AND the post-game
# phases, where the TFT game-end rating still names the local entry by it
# (S136 T5). Idle / unknown phases stamp nothing.
_SUMMONER_ID_PHASES = _MASTERY_PHASES | {"PreEndOfGame", "EndOfGame"}

# S144-T-2576: the local summoner id is re-resolved once it is this old. It
# used to be cached for the life of the process, but the process outlives the
# League client: after an account switch (log out, log in as another account,
# the client restarts, tools/lcu_agent keeps running) every snapshot kept the
# OLD id, so tft/local_player picked the wrong entry and every lobby member
# read is_self false. One local GET a minute while in a session phase.
_SUMMONER_ID_TTL_S = 60.0

_mastery_cache: dict = {
    "summoner_id": None,
    "summoner_id_at": 0.0,
    "data": None,
    "data_summoner_id": None,
    "fetched_at": 0.0,
}


def _resolve_local_summoner_id(request: Callable[..., tuple]) -> int | None:
    """Get the local player's summonerId from /lol-summoner/v1/current-summoner.

    Cached in ``_mastery_cache["summoner_id"]`` for ``_SUMMONER_ID_TTL_S``
    after a successful resolve, then re-resolved, so an account switch is
    picked up. A failed or unusable re-resolve keeps the last good id.
    """
    cached = _mastery_cache.get("summoner_id")
    now = time.time()
    if cached and now - _mastery_cache.get("summoner_id_at", 0.0) < _SUMMONER_ID_TTL_S:
        return cached
    me, _err = request("GET", "/lol-summoner/v1/current-summoner")
    # Guarded because the docstring promises "or None", and because an
    # unguarded int() here raised straight out of shape_snapshot: the agent
    # then skipped the whole /upload-lcu post for the tick and the
    # in-process path returned None and fell back to the relay silently.
    # _slim_lobby_member already guards this SAME field. S144-T-2577: a bool,
    # negative or unbounded id is no id.
    sid_int = _as_id(me.get("summonerId")) if isinstance(me, dict) else 0
    if not sid_int:
        return cached or None
    _mastery_cache["summoner_id"] = sid_int
    _mastery_cache["summoner_id_at"] = now
    return sid_int


def _maybe_refresh_mastery(request: Callable[..., tuple]) -> dict | None:
    """Fetch + cache mastery once per MASTERY_TTL_S.

    Returns ``{championId: {level, points, last_play_time}}`` or None when
    LCU isn't reachable or the response shape is unexpected. Quiet failure
    is fine - callers degrade to Riot Web fan-out for teammates anyway.
    """
    now = time.time()
    # S144-T-2576: the cached rows answer only for the summoner they were
    # fetched for; the id read is itself cached, so this costs no request.
    sid = _resolve_local_summoner_id(request)
    if (
        _mastery_cache.get("data") is not None
        and now - _mastery_cache.get("fetched_at", 0.0) < MASTERY_TTL_S
        and sid in {None, _mastery_cache.get("data_summoner_id")}
    ):
        return _mastery_cache["data"]
    if not sid:
        return None
    # 2026-05-11: the legacy /lol-collections/v1/inventories/<sid>/champion-mastery
    # path returns 404 on current LCU builds. The replacement endpoint is
    # /lol-champion-mastery/v1/local-player/champion-mastery, which serves the
    # local player's mastery without needing a sid/puuid path param. summonerId
    # is still resolved above so we can surface it on state["lcu"]["summoner_id"]
    # for downstream consumers.
    payload, _err = request(
        "GET",
        "/lol-champion-mastery/v1/local-player/champion-mastery",
    )
    if not isinstance(payload, list):
        return None
    out: dict = {}
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        cid = entry.get("championId")
        if cid is None:
            continue
        try:
            cid = int(cid)
        except (TypeError, ValueError, OverflowError):
            # OverflowError: a championId of Infinity (S144-T-2574) raised
            # out of the loop and cost the whole snapshot.
            continue
        # Every one of these was a BARE int() while championId above was
        # guarded, so a single mistyped field raised and cost the caller the
        # entire snapshot - not just this champion's row. An unparseable
        # value now coerces to the same 0 an ABSENT field already got from
        # the `or 0`, so "unknown" keeps one meaning.
        out[cid] = {
            "level":          _coerce_int(entry.get("championLevel", 0) or 0),
            "points":         _coerce_int(entry.get("championPoints", 0) or 0),
            "last_play_time": _coerce_int(entry.get("lastPlayTime", 0) or 0),
            "points_since_last_level": _coerce_int(
                entry.get("championPointsSinceLastLevel", 0) or 0
            ),
            "points_until_next_level": _coerce_int(
                entry.get("championPointsUntilNextLevel", 0) or 0
            ),
            "chest_granted": bool(entry.get("chestGranted", False)),
            "tokens_earned": _coerce_int(entry.get("tokensEarned", 0) or 0),
        }
    _mastery_cache["data"] = out
    _mastery_cache["data_summoner_id"] = sid
    _mastery_cache["fetched_at"] = now
    return out


def _reset_mastery_cache_for_tests() -> None:
    _mastery_cache["summoner_id"] = None
    _mastery_cache["summoner_id_at"] = 0.0
    _mastery_cache["data"] = None
    _mastery_cache["data_summoner_id"] = None
    _mastery_cache["fetched_at"] = 0.0


# -- Full snapshot assembly --------------------------------------------------


def shape_snapshot(request: Callable[..., tuple], config,
                   *, enrich: bool = True) -> dict:
    """Assemble the LCU snapshot for the dashboard from ``request``.

    Reproduces ``tools/lcu_agent.capture_state()``'s PURE assembly exactly:
    the gameflow phase, the cs_debug breadcrumb, ready-check + lobby for the
    queueing phases, champ-select via ``shape_champ_select``, the Arena
    cherry-augment probe + game_id for the in-game phases, the local
    player's mastery for session-relevant phases, and the local summoner id
    for those plus the post-game phases. ``ts`` is stamped at the
    END so consumers see when capture finished.

    Deliberately does NOT emit ``config`` or ``lcu_port`` - those are
    caller-owned (the agent's process config, the transport's port). The
    ``config`` argument is accepted for call-site symmetry with the agent
    (``shape_snapshot(lcu_request, CONFIG)``) and reserved for future use.
    """
    state: dict = {}
    phase, _ = request("GET", "/lol-gameflow/v1/gameflow-phase")
    # RM-367: an empty, quote-only or whitespace-only body names no phase, so
    # it is reported as None - a falsy no-phase joining the path the consumers
    # already handle - and never as the "" it used to land as. NOT "Unknown":
    # that value is TRUTHY, and both arms of the runtime view router that
    # branch on a falsy phase (the s209 sticky-guard and the item-281 in-game
    # promotion in web/js/main.js, both off `const phase = lcu && lcu.phase`)
    # would be silently disarmed by it. None keeps them firing exactly
    # as "" did, and dashboard/_cs_retention.py already treats both as
    # "unknown, do not act on it" - its _CLEAR_PHASES holds the *string*
    # "None", a REAL idle phase, which is why that one must survive intact.
    # The predicate is RM-347's, deliberately imported rather than copied.
    #
    # RM-382: the two remaining non-phase values join the same falsy no-phase.
    # A non-str/non-bytes body is what a FAILED request answers (None from
    # lcu/lcu_client.py, forwarded verbatim by dashboard/_lcu_inprocess.py),
    # and it used to publish the truthy "Unknown" on an otherwise fresh
    # snapshot - disarming both view arms above. RM-293(b): an invalid-UTF-8
    # bytes body used to raise out of a bare strict .decode() and cost the
    # whole snapshot for the tick; it is None, NOT errors="replace", because a
    # replaced body is a truthy garbage string - the same sentinel class.
    # tests/rc2_l3/test_lcu_phase_sentinels_rm382.py censuses this field.
    if isinstance(phase, str):
        state["phase"] = _phase_or_none(phase)
    elif isinstance(phase, bytes):
        try:
            state["phase"] = _phase_or_none(phase.decode())
        except UnicodeDecodeError:
            state["phase"] = None
    else:
        state["phase"] = None

    # KNOWN-BUG diagnostic breadcrumb (2026-05-17): the operator's
    # ARAM / ARAM Mayhem / Arena champ-select view kept rendering blank.
    # raw_phase is the unmodified gameflow-phase string - capturing it
    # every cycle lets a `/api/state` curl during the next live
    # no-draft champ-select reveal exactly what phase Mayhem reports
    # during its bench window. Enriched below with the champ-select
    # session shape when that block runs.
    state["cs_debug"] = {"raw_phase": state["phase"], "ts": time.time()}

    if state["phase"] in ("ReadyCheck", "Matchmaking", "Lobby"):
        rc, _ = request("GET", "/lol-matchmaking/v1/ready-check")
        if isinstance(rc, dict):
            # S144-T-2575: published typed - a str or None, a finite number
            # or None - so a junk body cannot make the snapshot non-JSON.
            state["ready_check"] = {
                "state":          _str_or_empty(rc.get("state")) or None,
                "playerResponse": _str_or_empty(rc.get("playerResponse")) or None,
                "timer":          _finite_or_none(rc.get("timer")),
            }
        # 2026-05-09 (FU02 follow-up): capture the lobby queueId so the
        # dashboard can pre-flip mode_key (Arena / ARAM / SR / TFT) before
        # the LiveClient mode flag goes live. Without this, sitting in an
        # Arena party lobby leaves the dashboard on the generic client view.
        # s170 (2026-05-11): also forward members[] + local_member +
        # is_leader + party_type + search_state so view-lobby panel
        # (_lobbyViewRefresh + _renderTop8) can render real data instead
        # of running on placeholders.
        lob, _ = request("GET", "/lol-lobby/v2/lobby")
        if isinstance(lob, dict):
            # S144-T-2574: a present-but-wrong-typed gameConfig / members (a
            # list, a str, a number) raised AttributeError / TypeError and
            # cost the whole snapshot, and int() over a queueId of Infinity
            # raised OverflowError. Junk reads as absent; a custom game's -1
            # queue stays -1.
            gconf = lob.get("gameConfig")
            gconf = gconf if isinstance(gconf, dict) else {}
            qid_int = _as_int_field(gconf.get("queueId"), _INT32_MIN, _INT32_MAX)
            raw_members = lob.get("members")
            raw_members = raw_members if isinstance(raw_members, list) else []
            # s170.1: resolve local summoner-id so is_self can be computed
            # by id-match (current LCU's ``isLocalMember`` is unreliable).
            # The resolver is cached after first call.
            _local_sid = _resolve_local_summoner_id(request)
            members = [m for m in
                       (_slim_lobby_member(request, rm,
                                           local_summoner_id=_local_sid,
                                           enrich=enrich)
                        for rm in raw_members)
                       if m is not None]
            local_member = next((m for m in members if m.get("is_self")), None)
            # /lol-matchmaking/v1/search may 404 when not actively queueing -
            # that's fine, _derive_search_state falls back to phase mapping.
            search, _ = request("GET", "/lol-matchmaking/v1/search")
            # E11 R3: the view reads lobby.party_size + lobby.max_party_size
            # (web/js/main.js). party_size = live member count; max_party_size
            # = gameConfig.maxLobbySize (0 when absent -> dashboard "Party -").
            _max_party = _as_int_field(gconf.get("maxLobbySize"), 0, _INT32_MAX)
            state["lobby"] = {
                "queue_id":       qid_int,
                "queue_name":     _LOBBY_QUEUE_NAMES.get(qid_int, ""),
                "is_custom":      bool(gconf.get("isCustom")),
                "game_mode":      _str_or_empty(gconf.get("gameMode")),
                "map_id":         _as_int_field(gconf.get("mapId"), 0, _INT32_MAX),
                "party_id":       str(lob.get("partyId") or ""),
                "party_type":     str(lob.get("partyType") or "open").lower(),
                "can_search":     bool(lob.get("canStartActivity")),
                "is_leader":      bool(local_member and local_member.get("is_leader")),
                "search_state":   _derive_search_state(state["phase"], search),
                "members":        members,
                "local_member":   local_member,
                "party_size":     len(members),
                "max_party_size": _max_party,
            }

    # RC2 L3: the shaping lives in lcu/champ_select_shape so the dashboard
    # can build the identical payload straight from an in-process client
    # instead of round-tripping the agent through the :8889 relay.
    _cs = shape_champ_select(request, state["phase"])
    state["cs_debug"].update(_cs.get("cs_debug", {}))
    if "champ_select" in _cs:
        state["champ_select"] = _cs["champ_select"]

    # Capture Riot game_id from gameflow session when a game is live.
    # Used by Legion's DS calibration pipeline for post-game correlation.
    state["cherry_augment_open"] = False
    # S134 P0: Reconnect is also a live game (same gameId); reading the
    # session there too lets consumers keep the game id + queue across a
    # reconnect (tft/tft_standalone.lcu_tft_verdict). Same single GET.
    if state["phase"] in ("GameStart", "InProgress", "Reconnect"):
        gflow, _ = request("GET", "/lol-gameflow/v1/session")
        if isinstance(gflow, dict):
            # `.get("gameData", {})` hands back the DEFAULT only when the key
            # is ABSENT. LCU routinely emits a present-and-NULL sub-object,
            # and `None.get(...)` then raised AttributeError straight out of
            # shape_snapshot, costing the whole snapshot for the tick. The
            # `_gq` read below was already isinstance-guarded; its parent
            # was not.
            gdata = gflow.get("gameData")
            if not isinstance(gdata, dict):
                gdata = {}
            # S144-T-2575: only a positive 64-bit id is a game id. str() over
            # the raw field published true / 1.5 / -5 / "abc" / a dict as
            # "True" / "1.5" / ... and handed it to the draft log.
            gid_int = _as_id(gdata.get("gameId"))
            if gid_int:
                gid = str(gid_int)
                state["game_id"] = gid
                # RM-609: a draft finalized while the champ-select session
                # still carried no gameId is persisted under this one.
                _draft_log.note_game_id(gid)
            # D6 (2026-07-04): observe the Arena/Cherry augment picker so a
            # force_scan can be bumped when it opens (seeds augment_shadow.jsonl
            # / anvil_shadow.jsonl). Gated to Arena queues - the endpoint 404s
            # elsewhere - reusing the SAME queue-id set as the arena_teams block
            # above (1700/1710 legacy aliases, 1750 = live CHERRY). Derive the
            # queue id from the gameflow session already in hand (the champ-
            # select queue_id local is not in scope during InProgress).
            _gq = gdata.get("queue", {})
            # S144-T-2575: the queue id is an int32 like the lobby's (it was
            # copied raw - a str, a dict, a bool, Infinity - so a str "1750"
            # also missed the Arena probe below).
            _gq_id = (_as_int_field(_gq.get("id"), _INT32_MIN, _INT32_MAX)
                      if isinstance(_gq, dict) else 0)
            # S134 P0: the in-game queue, so a consumer can tell a TFT match
            # on the standalone client (no :2999) from an SR / ARAM game
            # without another LCU call (tft/tft_standalone.lcu_tft_verdict).
            if isinstance(_gq, dict):
                state["game_queue_id"] = _gq_id
                state["game_queue_mode"] = _str_or_empty(_gq.get("gameMode"))
            if _gq_id in (1700, 1710, 1750):
                aug, _aug_err = request(
                    "GET", "/lol-cherry-game-intra-event/v1/augments")
                avail = aug.get("available") if isinstance(aug, dict) else None
                # available[] non-empty == the augment picker is up.
                state["cherry_augment_open"] = bool(
                    isinstance(avail, list) and avail)

    # Priority 8 (2026-05-10): include LCU mastery for the local player as
    # soon as we're in a session-relevant phase. Cached at MASTERY_TTL_S so
    # the lobby + champ-select loops don't hammer LCU. Legion's
    # team-context route can prefer this number for the operator and fall
    # back to Riot Web mastery for teammates/enemies.
    if state["phase"] in _MASTERY_PHASES:
        # 2026-05-11 live-fix: write mastery + summoner_id at the TOP level of
        # the snapshot. Legion's bridge handler wraps the entire agent state
        # as ``legion_state["lcu"]`` on POST, so the desired dashboard path
        # ``state["lcu"]["mastery"]`` resolves correctly.
        mastery = _maybe_refresh_mastery(request)
        if mastery is not None:
            state["mastery"] = mastery
    # S136 T5: the summoner id is stamped on its own, never as a by-product of
    # a mastery answer, and through Reconnect + the post-game phases too:
    # tft/local_player.summoner_id_of picks the local TFT player by it (a human
    # lobby flags all 8 entries isInteractable), live in
    # tft/tft_standalone._round_state and at the game-end rating in
    # tft/tft_final_board.per_round_record. Cached after the first resolve.
    if state["phase"] in _SUMMONER_ID_PHASES:
        sid = _resolve_local_summoner_id(request)
        if sid:
            state["summoner_id"] = sid

    state["ts"] = time.time()
    return state
