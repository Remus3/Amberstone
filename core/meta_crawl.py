# arch: participant-graph crawler for event-mode champion stats | section=core | frozen=no
"""Participant-graph meta crawler for event-mode statistics.

RC's calibration work measured the ceiling of single-account data directly:
41 joinable games, with the honest verdict that the signal "cannot be
separated from noise on one account". Public Match-V5 will not close that gap
for event modes - it refuses ARAM Mayhem outright. The service gateway does
serve those games for ARBITRARY players, so a breadth-first walk over the
participant graph turns one account into a real sample with no dev key and no
rate ceiling.

Shape: seed with the operator's own PUUID, read that player's recent games,
take every co-participant as a new frontier node, repeat under explicit
bounds. Games are keyed and deduped, so the heavy overlap between co-players
in the same games costs nothing but a set lookup.

Three implementation rules are deliberate and pinned by tests:

  - The ARAM queue family is DERIVED from ``core.queue_modes``, never
    re-listed here. A queue added there must not silently fall out.
  - EVERY loop carries a bound that holds even when nothing counts. The
    frontier walk is bounded by ``max_players`` and ``max_games``, but one
    player's stream is bounded by ``max_games_per_player`` alone, because
    ``record`` has five early returns that advance neither of the other two.
    Three of them (off-family, duplicate, off-patch) keep yielding frontier
    nodes, so an unbounded stream of those grows memory as well as spinning;
    the two malformed shapes yield none and only spin.
  - Results accumulate IN MEMORY and are written ONCE at the end. A reviewed
    client plugin (kept non-repo per the name-scrub rule) recorded repeated
    20-60 MB JSON serialization fragmenting a 3.5 GB heap during a crawl.
    Python has the same failure mode.

Rates run through ``core.smoothed_rates.laplace_rate`` so a 1-0 champion
never outranks a 14-8 one - the whole reason per-champion event-mode data is
worth collecting at all.

Every field read off a game is UNTRUSTED (the history of arbitrary players,
S144-T-993..1001): a puuid enters the frontier only as one SGP path segment;
queueId and championId count only as real ints (never bool); a win is only
JSON ``true``; a game with no usable identity is never counted, because it
cannot be deduped across the co-players whose histories all carry it; and no
shape of game, nor a fetcher stream that raises mid-page, can raise out of
``crawl`` and lose what was already folded in.

Kill switch: ``RC_META_CRAWL=0``.
"""

from __future__ import annotations

import logging
import os
import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable

from core.queue_modes import QUEUE_ID_TO_MODE_KEY
from core.smoothed_rates import laplace_rate

_log = logging.getLogger(__name__)

# Derived, never re-listed. Adding a queue in queue_modes.py extends the crawl.
ARAM_QUEUE_IDS: set[int] = {
    queue_id for queue_id, mode in QUEUE_ID_TO_MODE_KEY.items() if mode == "aram"
}

# ASCII digits only (a bare \d also matches e.g. Arabic-Indic digits), at most
# four per component, and the minor must not run on into more digits, so a
# 50-digit run is unparseable rather than a 50-digit label (S144-T-1000).
_PATCH_RE = re.compile(r"^(\d{1,4})\.(\d{1,4})(?!\d)", re.ASCII)

# The same charset core/sgp_client.py accepts as one URL path segment: a puuid
# the client would refuse never enters the frontier (S144-T-993).
_PUUID_OK = re.compile(r"[A-Za-z0-9_-]{1,128}")

# A string game identity longer than this is not an id; it would only grow the
# dedupe set (S144-T-994).
_MAX_ID_CHARS = 128

DEFAULT_MAX_GAMES = 2000
DEFAULT_MAX_PLAYERS = 200
# Bounds ONE player's stream. Deliberately independent of DEFAULT_MAX_GAMES:
# that counter only advances for an in-family, on-patch, unseen game, so it
# cannot terminate a loop reading anything else. See crawl().
DEFAULT_MAX_GAMES_PER_PLAYER = 500


def crawl_enabled() -> bool:
    """False only when the operator sets RC_META_CRAWL=0."""
    return os.environ.get("RC_META_CRAWL", "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )


def patch_label(game_version: object) -> str | None:
    """``16.14.512.9999`` -> ``16.14``. None when unparseable.

    Only a str parses (a float ``16.14`` is not a version string); leading
    zeros are dropped, so ``016.014.1`` labels ``16.14`` like ``16.14.1``.
    """
    if not isinstance(game_version, str):
        return None
    match = _PATCH_RE.match(game_version.strip())
    if not match:
        return None
    return f"{int(match.group(1))}.{int(match.group(2))}"


def _usable_puuid(value: object) -> bool:
    return isinstance(value, str) and _PUUID_OK.fullmatch(value) is not None


def _real_int(value: object) -> bool:
    """An int that is not a bool (``True`` is ``1`` to ``isinstance``)."""
    return isinstance(value, int) and not isinstance(value, bool)


def _detail(raw_game: Any) -> dict | None:
    """Unwrap the service-gateway envelope, tolerating any malformed shape."""
    if not isinstance(raw_game, dict):
        return None
    detail = raw_game.get("json")
    if not isinstance(detail, dict):
        return None
    return detail


def _identity(value: object) -> int | str | None:
    """A usable identity value: a positive int, or a non-blank str of at most
    ``_MAX_ID_CHARS`` (stripped). Anything else - bool, float, a container
    (unhashable, so it raised out of the dedupe lookup) - is None."""
    if _real_int(value):
        return value if value > 0 else None
    if isinstance(value, str):
        text = value.strip()
        if text and len(text) <= _MAX_ID_CHARS:
            return text
    return None


def _game_key(detail: dict) -> tuple[str, int | str] | None:
    """Stable, hashable identity: gameId, else matchId, else creation
    timestamp - the first USABLE one. None when the game has none, and such a
    game is never counted: it cannot be deduped (S144-T-995)."""
    for field_name in ("gameId", "matchId", "gameCreation"):
        value = _identity(detail.get(field_name))
        if value is not None:
            return (field_name, value)
    return None


def _in_family(queue_id: object) -> bool:
    """ARAM-family queue. A real int only: an unhashable queueId raised out of
    the set lookup, and ``2400.0`` or ``True`` is not a queue id."""
    return _real_int(queue_id) and queue_id in ARAM_QUEUE_IDS


@dataclass
class CrawlAccumulator:
    """In-memory tally. Holds no file handle and writes nothing itself."""

    target_patch: str | None = None
    total_games: int = 0
    seen_patches: set[str] = field(default_factory=set)
    _seen_keys: set = field(default_factory=set, repr=False)
    _champions: dict[int, dict[str, int]] = field(default_factory=dict, repr=False)

    def __post_init__(self) -> None:
        """Normalise ``target_patch`` to the label the games carry.

        A full version or a padded label filters by its patch; an unparseable
        target stays as given and so matches no game - it fails closed, never
        open (S144-T-1000).
        """
        if self.target_patch:
            label = patch_label(self.target_patch)
            if label is not None:
                self.target_patch = label

    def record(self, raw_game: Any) -> list[str]:
        """Fold one game in. Returns its participant PUUIDs for frontier
        expansion - including for a duplicate game, whose players are still
        valid graph nodes even though its stats are already counted. Never
        raises, whatever the shape of ``raw_game``.
        """
        detail = _detail(raw_game)
        if detail is None:
            return []
        participants = detail.get("participants")
        if not isinstance(participants, list) or not participants:
            return []
        puuids = [
            p["puuid"]
            for p in participants
            if isinstance(p, dict) and _usable_puuid(p.get("puuid"))
        ]

        if not _in_family(detail.get("queueId")):
            return puuids

        key = _game_key(detail)
        if key is None or key in self._seen_keys:
            return puuids
        self._seen_keys.add(key)

        label = patch_label(detail.get("gameVersion"))
        if label:
            self.seen_patches.add(label)
        if self.target_patch and label != self.target_patch:
            return puuids

        self.total_games += 1
        for participant in participants:
            if not isinstance(participant, dict):
                continue
            champion_id = participant.get("championId")
            if not _real_int(champion_id) or champion_id <= 0:
                continue
            bucket = self._champions.setdefault(champion_id, {"games": 0, "wins": 0})
            bucket["games"] += 1
            # Only JSON true: the string "false" is truthy (S144-T-997).
            if participant.get("win") is True:
                bucket["wins"] += 1
        return puuids

    def champion_stats(self) -> dict[int, dict[str, float]]:
        """Per-champion games / wins / smoothed win rate."""
        return {
            champion_id: {
                "games": bucket["games"],
                "wins": bucket["wins"],
                "win_rate": laplace_rate(bucket["wins"], bucket["games"]),
            }
            for champion_id, bucket in self._champions.items()
        }


@dataclass
class CrawlResult:
    total_games: int
    visited_players: int
    champion_stats: dict[int, dict[str, float]]
    seen_patches: tuple[str, ...]


def _empty_result() -> CrawlResult:
    return CrawlResult(total_games=0, visited_players=0, champion_stats={}, seen_patches=())


def _player_games(
    fetcher: Callable[[str], Iterable[Any]],
    puuid: str,
    accumulator: CrawlAccumulator,
    max_games: int,
    max_games_per_player: int,
) -> Iterable[str]:
    """Fold one player's games into ``accumulator``, yielding every frontier
    puuid they name. Ends on the stream's end, either cap, or a fetcher fault
    - never by raising one. ``accumulator.record`` sits OUTSIDE the fault
    guard on purpose: it never raises, so a defect there must surface rather
    than read as a bad player."""
    try:
        games = iter(fetcher(puuid) or ())
    except Exception as exc:  # noqa: BLE001 - one bad player must not end the crawl
        _log.warning("meta crawl fetch failed (%s); player skipped", type(exc).__name__)
        return
    examined = 0
    while True:
        try:
            raw_game = next(games)
        except StopIteration:
            return
        except Exception as exc:  # noqa: BLE001 - a stream fault mid-page ends this player only
            _log.warning(
                "meta crawl fetch stream failed (%s) after %d games; player ended",
                type(exc).__name__,
                examined,
            )
            return
        examined += 1
        yield from accumulator.record(raw_game)
        if accumulator.total_games >= max_games:
            return
        if examined >= max_games_per_player:
            return


def crawl(
    seed_puuid: str,
    fetcher: Callable[[str], Iterable[Any]],
    max_games: int = DEFAULT_MAX_GAMES,
    max_players: int = DEFAULT_MAX_PLAYERS,
    target_patch: str | None = None,
    writer: Callable[[dict], None] | None = None,
    max_games_per_player: int = DEFAULT_MAX_GAMES_PER_PLAYER,
) -> CrawlResult:
    """Breadth-first walk from ``seed_puuid``.

    ``fetcher(puuid)`` returns that player's raw games. ``writer``, when
    given, is called EXACTLY ONCE with the final payload - never per batch.

    THREE bounds, and the third is not redundant. ``max_players`` is tested
    only between players and ``max_games`` counts only games that were
    actually folded in, so neither can end a single player's stream:
    ``record`` has five early returns that decline to advance
    ``total_games`` - off-family, duplicate and off-patch still hand back the
    game's puuids, while the two malformed shapes hand back ``[]``, and
    neither counts - and ``fetcher`` is typed ``Iterable[Any]``, which admits an unbounded
    generator paging the service gateway. ``max_games_per_player`` is the
    bound that does not depend on anything having counted.

    The bound is tested AFTER each game is folded in, so an int cap below 1
    examines exactly one game per player: a nonsense cap degrades to the
    shortest possible crawl, never to a hang. A ``max(1, ...)`` clamp was
    written here first and removed as provably inert - mutating it away left
    every test green (RM-355).

    Refused before any fetch, with no write (S144-T-993, S144-T-999,
    S144-T-1000): a seed that is not one SGP path segment; a cap that is not
    a real int (bool, float - ``inf`` would make the per-player bound no
    bound - NaN, None, str); a truthy ``target_patch`` that does not parse.

    A fetcher fault ends that player only (S144-T-998): a call that raises, a
    reply that is not iterable, and a stream that raises MID-page all keep
    every game already folded in. The log names the exception class, never
    its text, which a transport error may build from a request carrying the
    gateway token.

    Each puuid is queued at most once (S144-T-1001), on a deque: a co-player
    sighted in N games is one frontier entry, not N.
    """
    if not crawl_enabled():
        # RM-194: the documented kill switch must gate the entrypoint, in the
        # core/lcu_events.py LcuEventBus.run() shape. Zero fetches, no write.
        _log.info("meta crawl disabled via RC_META_CRAWL")
        return _empty_result()
    if not _usable_puuid(seed_puuid):
        _log.info("meta crawl refused: the seed puuid is not one path segment")
        return _empty_result()
    caps = (
        ("max_games", max_games),
        ("max_players", max_players),
        ("max_games_per_player", max_games_per_player),
    )
    for cap_name, cap in caps:
        if not _real_int(cap):
            _log.info("meta crawl refused: %s must be an int (got %s)", cap_name, type(cap).__name__)
            return _empty_result()
    if target_patch and patch_label(target_patch) is None:
        _log.info("meta crawl refused: target_patch does not parse as a patch")
        return _empty_result()

    accumulator = CrawlAccumulator(target_patch=target_patch)
    visited: set[str] = set()
    queued: set[str] = {seed_puuid}
    frontier: deque[str] = deque([seed_puuid])

    while frontier and len(visited) < max_players and accumulator.total_games < max_games:
        puuid = frontier.popleft()
        visited.add(puuid)
        for participant_puuid in _player_games(
            fetcher, puuid, accumulator, max_games, max_games_per_player
        ):
            if participant_puuid not in queued:
                queued.add(participant_puuid)
                frontier.append(participant_puuid)

    result = CrawlResult(
        total_games=accumulator.total_games,
        visited_players=len(visited),
        champion_stats=accumulator.champion_stats(),
        seen_patches=tuple(sorted(accumulator.seen_patches)),
    )
    if writer is not None:
        # Single write, at the end. See the module docstring.
        writer({
            "total_games": result.total_games,
            "visited_players": result.visited_players,
            "champion_stats": result.champion_stats,
            "seen_patches": list(result.seen_patches),
        })
    return result
