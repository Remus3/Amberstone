# arch: PARTY MAINS lobby enrichment (Legion-side, Riot Champion-Mastery-V4) | section=dashboard | frozen=no
"""PARTY MAINS enrichment for the pre-game lobby.

The LCU agent is forwarder-only (ADR-011 - it runs as a bare script and cannot
import ``core.*``); it forwards the raw lobby members. Legion enriches: for each
non-self party member, surface their most-played champion via the Riot
Champion-Mastery-V4 API so the dashboard PARTY MAINS panel (``web/js/main.js``,
which reads ``lcu.party_mains``) shows real data instead of dashed placeholders.

PUUID note: the member PUUID the LCU lobby exposes on current client builds is a
different form that 400s the mastery endpoint, so we resolve the Riot-API
encrypted PUUID from the member's riot-id via Account-V1 first (verified live
2026-06-27).

Non-blocking: ``build_state()`` runs on every ``/api/state`` poll, so the Riot
lookups run in a background thread and ``enrich_party_mains`` serves whatever is
cached (placeholders on the first poll after entering a lobby, real data ~1 poll
later). TTL-cached by member-set so a stable lobby is not re-fetched. Fail-soft
throughout: any lookup failure drops that member's card, never raises.

Trust boundary (s144 true-audit cycle 120): the lobby members are forwarded
LCU bytes RC did not author, and the mastery rows are a Riot API body. At the
boundary:

- a member identity is its ``game_name`` + ``tag_line`` as plain strings,
  stripped, printable and length-bounded; anything else is not eligible, and
  at most ``_MAX_MEMBERS`` distinct identities are looked up per refresh;
- the member-set cache key is built from that SAME normalised identity (plus
  the region) - never from the separate ``riot_id`` field, which may be empty
  or disagree with what is actually queried;
- a card carries a positive integer champion id, integer-or-None mastery
  numbers and a bounded string player label;
- one member's lookup raising drops only that member, logged by exception
  type (never the message, which may carry another player's Riot ID);
- the TTL runs on the monotonic clock, a refresh started for an older lobby
  never overwrites a newer one's result, a thread that cannot start releases
  its in-flight key, and every caller gets its own copy of the cards.

Party-row rank (S144-R-26 (a)): the same refresh also reads each eligible
member's League-V4 solo/duo entry (``riot_api.get_summoner_rank``, 5-min TTL
cache, ADR-006) with the PUUID the one Account-V1 lookup already resolved, so
mastery and rank share a single Account-V1 call per member per refresh. The
result is cached per normalised identity as ``{tier, division, lp}`` and
``enrich_party_mains`` merges it into that member's ``lobby.members[]`` entry,
the ``m.rank`` the party row in ``web/js/main.js`` (``_renderPartyMembers``)
already renders. Only the RANKED_SOLO_5x5 entry counts: a member whose
League-V4 answer holds no solo entry (unranked, or flex only) gets the
tierless ``UNRANKED_RANK`` ``{tier: None, division: None, lp: None}``, which
the row reads as "LVL n : Unranked" (S144-U-471: the row claims Unranked only
when the producer said so; a member with no ``rank`` key reads "LVL n"). A
rank is never fabricated. The self row is out of scope (own rank is the home
header's, over the LCU, ADR-006 split). A rank lookup that fails, raises or
answers a solo entry with no real tier drops only that member's rank (no
``rank`` key, no Unranked claim), never its card.

Second pass (s144 true-audit cycle 617, S144-T-2542..2546): Unranked is
claimed only from a WELL-FORMED League-V4 list - every entry a dict naming
its queue in ASCII - so a junk element never reads as "no solo entry"; a
tier, division or queueType must be ASCII before it is normalised, because
``str.upper()`` maps dotless i onto I and long s onto S and ``strip()`` eats
non-ASCII padding; a refresh that saw a transient Riot ``error`` outcome
(network, 5xx, unparsable body) retries on the short cadence like a
rate-limited one, since a member it dropped is not absent; at most
``_MAX_IN_FLIGHT`` refreshes run at once (a lobby whose members change on
every poll no longer starts a thread per poll; the next poll retries); and
each member that gains a rank gets its own copy of it.
"""
from __future__ import annotations

import logging
import threading
import time

log = logging.getLogger("rc.party_mains")

_TTL_S = 300.0          # real result good for 5 min (mains do not shift fast)
_EMPTY_RETRY_S = 20.0   # an empty/failed result is retried much sooner
_DEFAULT_REGION = "na1"

# Bounds on forwarded lobby bytes. Riot IDs are 3-16 character game names and
# 3-5 character tags; the limits are deliberately looser so no real identity is
# refused, while a junk or hostile value cannot reach a lookup or a cache key.
_MAX_GAME_NAME = 32
_MAX_TAG = 8
_MAX_PLAYER = 64
# A custom 5v5 lobby holds 10, so 10 non-self members is the most a real lobby
# can need; a longer list never fans out more Riot calls than that.
_MAX_MEMBERS = 10
# Mastery has been uncapped since 2024 (levels well past 7); bounds sit far
# above any real account and only reject nonsense.
_MAX_CHAMPION_ID = 1_000_000
_MAX_MASTERY_LEVEL = 10_000
_MAX_MASTERY_POINTS = 1_000_000_000

# League-V4 rank bounds: the ten tiers Riot ships, the four divisions, and an
# LP ceiling far above any real ladder (Challenger LP runs to the low
# thousands) that only rejects nonsense.
_RANK_TIERS = frozenset((
    "IRON", "BRONZE", "SILVER", "GOLD", "PLATINUM", "EMERALD",
    "DIAMOND", "MASTER", "GRANDMASTER", "CHALLENGER",
))
_RANK_DIVISIONS = frozenset(("I", "II", "III", "IV"))
_MAX_LP = 100_000
_SOLO_QUEUE = "RANKED_SOLO_5X5"
# League-V4 answered for this member and holds no solo entry: the producer's
# "no tier", which the party row reads as "LVL n : Unranked" (S144-U-471).
UNRANKED_RANK = {"tier": None, "division": None, "lp": None}

# Riot outcomes after which a member may have been DROPPED rather than found
# absent (core.riot_api: throttled, or network / 5xx / unparsable body), so
# the refresh is retried on the short cadence instead of held for the TTL.
_RETRY_SOON_OUTCOMES = frozenset(("429", "rate_limited", "error"))
# Refreshes allowed to run at once. Two covers a lobby change while the old
# lobby's refresh is still in flight; past that a poll waits for one to end.
_MAX_IN_FLIGHT = 2

_lock = threading.Lock()
_cache: dict = {"key": None, "data": [], "ranks": {}, "fetched_at": 0.0,
                "ttl": _TTL_S, "gen": 0}
_refreshing: set = set()
_next_gen = 0


def _reset_cache_for_tests() -> None:
    global _next_gen
    with _lock:
        _cache.update(key=None, data=[], ranks={}, fetched_at=0.0, ttl=_TTL_S,
                      gen=0)
        _refreshing.clear()
        _next_gen = 0


def _clean_text(value, limit: int) -> str:
    """A stripped, printable string of at most ``limit`` chars, or ``""``."""
    if not isinstance(value, str):
        return ""
    text = value.strip()
    if not text or len(text) > limit or not text.isprintable():
        return ""
    return text


def _identity(member) -> tuple[str, str] | None:
    """``(game_name, tag_line)`` for a usable member, else None."""
    if not isinstance(member, dict):
        return None
    game = _clean_text(member.get("game_name"), _MAX_GAME_NAME)
    tag = _clean_text(member.get("tag_line"), _MAX_TAG)
    if not (game and tag):
        return None
    return game, tag


def _norm_identity(ident: tuple[str, str]) -> str:
    return f"{ident[0]}#{ident[1]}".casefold()


def _eligible(members) -> list:
    """Non-self lobby members that carry a usable riot-id (game_name + tag).

    Distinct by normalised identity (first occurrence wins) and capped at
    ``_MAX_MEMBERS``.
    """
    if not isinstance(members, list):
        return []
    out: list = []
    seen: set = set()
    for m in members:
        if not isinstance(m, dict) or m.get("is_self"):
            continue
        ident = _identity(m)
        if ident is None:
            continue
        norm = _norm_identity(ident)
        if norm in seen:
            continue
        seen.add(norm)
        out.append(m)
        if len(out) >= _MAX_MEMBERS:
            break
    return out


def _member_key(members, *, region: str = _DEFAULT_REGION) -> tuple:
    """Cache key for this member-set: the region plus the sorted normalised
    identities that are actually looked up. Empty tuple = nothing to look up."""
    idents = sorted(_norm_identity(_identity(m)) for m in _eligible(members))
    if not idents:
        return ()
    return (str(region).casefold(), *idents)


def _champion_id(raw) -> int | None:
    """A positive integer champion id (int or ASCII-digit string), else None."""
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        if not (text.isascii() and text.isdigit() and len(text) <= 7):
            return None
        value = int(text)
    else:
        return None
    return value if 0 < value <= _MAX_CHAMPION_ID else None


def _count(raw, limit: int) -> int | None:
    """A non-negative integer no larger than ``limit``, else None."""
    if isinstance(raw, bool) or not isinstance(raw, int):
        return None
    return raw if 0 <= raw <= limit else None


def _player_label(member: dict, ident: tuple[str, str]) -> str:
    for field in ("summoner_name", "riot_id"):
        text = _clean_text(member.get(field), _MAX_PLAYER)
        if text:
            return text
    return f"{ident[0]}#{ident[1]}"


# An ASCII str stripped and upper-cased, else "" (a non-str, or any non-ASCII
# character: upper() would map dotless i onto I and long s onto S).
def _ascii_upper(value: object) -> str:
    if not isinstance(value, str) or not value.isascii():
        return ""
    return value.strip().upper()


def _solo_rank(entries) -> dict | None:
    """The RANKED_SOLO_5x5 entry of a League-V4 list as ``{tier, division,
    lp}``, or None (no solo entry, or one whose tier is not a real tier).

    A division outside I-IV and an LP that is not a bounded non-negative
    integer read as None; the party row then omits that part.
    """
    if not isinstance(entries, list):
        return None
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        if _ascii_upper(entry.get("queueType")) != _SOLO_QUEUE:
            continue
        tier = _ascii_upper(entry.get("tier"))
        if tier not in _RANK_TIERS:
            return None
        division = _ascii_upper(entry.get("rank"))
        return {
            "tier":     tier,
            "division": division if division in _RANK_DIVISIONS else None,
            "lp":       _count(entry.get("leaguePoints"), _MAX_LP),
        }
    return None


def _has_solo_entry(entries: list) -> bool:
    """Return True when a League-V4 list carries a RANKED_SOLO_5x5 entry at all."""
    for entry in entries:
        queue = entry.get("queueType") if isinstance(entry, dict) else None
        if _ascii_upper(queue) == _SOLO_QUEUE:
            return True
    return False


# True for a League-V4 list whose every entry is a dict naming its queue in
# ASCII: the only answer that may say "no solo entry" (S144-T-2542).
def _well_formed(entries: object) -> bool:
    return isinstance(entries, list) and all(
        isinstance(e, dict) and bool(_ascii_upper(e.get("queueType")))
        for e in entries)


def _store_rank(riot_api, puuid: str, ident: tuple[str, str], region: str,
                ranks: dict) -> None:
    """Record this member's solo rank in ``ranks`` (keyed by normalised
    identity): the ``{tier, division, lp}`` League-V4 has, or
    ``UNRANKED_RANK`` when its answer is a well-formed list with no solo
    entry. Fail-soft: a raise, a non-list or malformed answer or a junk solo
    tier drops only the rank, logged by exception type on a raise."""
    try:
        entries = riot_api.get_summoner_rank(puuid, region=region)
    except Exception as exc:  # noqa: BLE001 - a rank miss must not drop the card
        log.warning("party_mains: member rank lookup failed (%s)",
                    type(exc).__name__)
        return
    rank = _solo_rank(entries)
    if rank is None and _well_formed(entries) and not _has_solo_entry(entries):
        rank = dict(UNRANKED_RANK)
    if rank is not None:
        ranks[_norm_identity(ident)] = rank


def _member_top_main(member: dict, *, region: str = _DEFAULT_REGION,
                     ranks: dict | None = None) -> dict | None:
    """One member -> the party_mains card shape, or None (fail-soft).

    Shape mirrors what ``web/js/main.js`` renders:
    ``{name, player, mastery_level, mastery_points}``. The overall/averaged
    stats the panel also shows need that player's match history, which RC does
    not hold, so they degrade to "-" in the panel - the mastery core is what is
    available for an arbitrary other player. A raise (including an import
    failure) propagates to ``build_party_mains``, which drops only this member.

    When ``ranks`` is a dict, the member's solo rank is read with the PUUID
    this one Account-V1 lookup resolved and stored there BEFORE the mastery
    read, so a mastery miss never costs the rank and the rank never costs a
    second Account-V1 call.
    """
    ident = _identity(member)
    if ident is None:
        return None
    from core import riot_api
    from core.archetype_picks import champion_name_by_key
    acct = riot_api.get_account_by_riot_id(ident[0], ident[1])
    if not isinstance(acct, dict):
        return None
    puuid = acct.get("puuid")
    if not isinstance(puuid, str) or not puuid.strip():
        return None
    if isinstance(ranks, dict):
        _store_rank(riot_api, puuid, ident, region, ranks)
    tops = riot_api.get_top_champion_masteries(puuid, count=1, region=region)
    if not isinstance(tops, list) or not tops or not isinstance(tops[0], dict):
        return None
    top = tops[0]
    cid = _champion_id(top.get("championId"))
    if cid is None:
        return None
    name = champion_name_by_key(cid)
    if not isinstance(name, str) or not name.strip():
        name = str(cid)
    return {
        "name":           name,
        "player":         _player_label(member, ident),
        "mastery_level":  _count(top.get("championLevel"), _MAX_MASTERY_LEVEL),
        "mastery_points": _count(top.get("championPoints"), _MAX_MASTERY_POINTS),
    }


def build_party_mains(members, *, region: str = _DEFAULT_REGION,
                      ranks: dict | None = None) -> list:
    """Synchronous: top champion mastery card for each eligible non-self member.
    Fail-soft per member (a failed or raising lookup is dropped, the rest
    stand). No caching/threads - this is the pure compute used by the
    background refresh and by tests. A ``ranks`` dict, when given, is filled
    with each member's solo rank keyed by normalised identity (see
    ``_member_top_main``); without one no League-V4 call is made."""
    out: list = []
    for m in _eligible(members):
        try:
            if ranks is None:
                entry = _member_top_main(m, region=region)
            else:
                entry = _member_top_main(m, region=region, ranks=ranks)
        except Exception as exc:  # noqa: BLE001 - one member must not drop the rest
            log.warning("party_mains: member lookup failed (%s)",
                        type(exc).__name__)
            continue
        if entry:
            out.append(entry)
    return out


def _refresh(members, key, region, gen=None) -> None:
    """Background body: fetch, then publish under the lock unless a refresh
    triggered LATER (higher ``gen``) has already published. ``gen=None`` (a
    direct call) always publishes. The in-flight key is released on every
    path."""
    rate_limited = False
    retry_soon = False
    scope = None
    ranks: dict = {}
    try:
        try:
            from core import riot_api
            with riot_api.track_outcomes() as scope:
                data = build_party_mains(members, region=region, ranks=ranks)
            rate_limited = scope.rate_limited
            retry_soon = any(o in _RETRY_SOON_OUTCOMES for o in scope.outcomes)
        except Exception as exc:  # noqa: BLE001 - a refresh must never kill its thread silently
            log.warning("party_mains refresh failed (%s)", type(exc).__name__)
            data = []
            ranks = {}
        if rate_limited:
            # A throttled member was DROPPED, not absent. Holding the partial
            # result for the full 5-min TTL would hide that member's card for 5
            # minutes; retry on the short cadence instead.
            log.info("party_mains: Riot API rate limited (outcomes=%s)",
                     ",".join(scope.outcomes))
        elif retry_soon:
            # A transient error dropped a member the same way; same cadence.
            log.info("party_mains: Riot API error, retrying soon (outcomes=%s)",
                     ",".join(scope.outcomes))
        with _lock:
            if gen is not None and gen < _cache.get("gen", 0):
                log.debug("party_mains: dropped a superseded refresh")
                return
            _cache.update(
                key=key, data=data, ranks=ranks, fetched_at=time.monotonic(),
                ttl=(_TTL_S if ((data or ranks) and not retry_soon)
                     else _EMPTY_RETRY_S),
                gen=_cache.get("gen", 0) if gen is None else gen)
    finally:
        with _lock:
            _refreshing.discard(key)


def _maybe_trigger(members, key, region) -> None:
    """Spawn a background refresh when the cache for this member-set is stale and
    no refresh is already in flight for it and fewer than ``_MAX_IN_FLIGHT``
    run at all (else the next poll retries). A thread that cannot start
    releases its key so the next poll retries, and never raises."""
    global _next_gen
    with _lock:
        fresh = (_cache["key"] == key
                 and (time.monotonic() - _cache["fetched_at"]) < _cache["ttl"])
        if fresh or key in _refreshing or len(_refreshing) >= _MAX_IN_FLIGHT:
            return
        _refreshing.add(key)
        _next_gen += 1
        gen = _next_gen
    try:
        threading.Thread(target=_refresh, args=(list(members), key, region, gen),
                         daemon=True, name="party-mains-refresh").start()
    except RuntimeError as exc:
        with _lock:
            _refreshing.discard(key)
        log.warning("party_mains: refresh thread did not start (%s)",
                    type(exc).__name__)


def enrich_party_mains(lcu_snapshot, *, region: str = _DEFAULT_REGION):
    """Inject ``lcu_snapshot['party_mains']`` from the forwarded lobby members.

    Non-blocking: triggers a background Riot fetch when stale, and injects
    whatever is currently cached for this exact member-set (as copies the
    caller may mutate). No-op (snapshot returned unchanged) when there is no
    lobby, the party is solo, the snapshot is already enriched, or no member
    carries a riot-id. Never raises.

    A cached solo rank is merged as ``rank`` into the matching non-self
    member of ``lobby.members[]`` (matched by the same normalised identity
    the cache keys on). The lobby dict, its members list and each member that
    gains a rank are replaced by copies; the forwarded dicts are never
    mutated.
    """
    if not isinstance(lcu_snapshot, dict) or lcu_snapshot.get("party_mains"):
        return lcu_snapshot
    lobby = lcu_snapshot.get("lobby")
    members = lobby.get("members") if isinstance(lobby, dict) else None
    if not isinstance(members, list) or len(members) < 2:
        return lcu_snapshot
    key = _member_key(members, region=region)
    if not key:
        return lcu_snapshot
    _maybe_trigger(members, key, region)
    with _lock:
        fresh = _cache["key"] == key
        cards = [dict(c) for c in _cache["data"]] if fresh else []
        ranks = ({n: dict(r) for n, r in (_cache.get("ranks") or {}).items()}
                 if fresh else {})
    if cards:
        lcu_snapshot["party_mains"] = cards
    if ranks:
        lcu_snapshot["lobby"] = {**lobby,
                                 "members": _with_ranks(members, ranks)}
    return lcu_snapshot


def _with_ranks(members: list, ranks: dict) -> list:
    """Copies of ``members`` with each non-self member's cached rank set."""
    out: list = []
    for m in members:
        if isinstance(m, dict) and not m.get("is_self"):
            ident = _identity(m)
            rank = ranks.get(_norm_identity(ident)) if ident else None
            if rank is not None:
                out.append({**m, "rank": dict(rank)})
                continue
        out.append(m)
    return out
