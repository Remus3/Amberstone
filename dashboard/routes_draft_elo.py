"""GET /api/draft-elo - team-vs-team draft scoring.

Closes the FUTURE entry from the draft tool L (the community fork) triage (BACKLOG): the
team-vs-team draft layer the existing pickban backend lacks. Composes
``core.draft_elo`` (pure math) with ``core.draft_elo_db`` (rewind
history queries) over ``core.smoothed_rates`` (Laplace smoothing).

Request shape:
  GET /api/draft-elo?ally=22,64,55,22,12&enemy=42,67,69,22,89[&queue=420][&breakdown=1]

  ally      : 5 ally champion ids (Riot integer ``key``), comma-separated.
  enemy     : 5 enemy champion ids.
  queue     : optional queue id; defaults to the SR ranked set
              (400/420/430/440/490).
  breakdown : optional flag (any truthy: ``1``, ``true``, ``yes``).
              When set, the response carries an additional
              ``top_contributions`` list (top-3 contributions by
              absolute Elo-rating delta) - used by the frontend hover
              strip to surface which ally-pair / enemy-pair / matchup
              moved predicted WR the most. Without the flag the field
              is omitted to keep payload small.

Response shape:
  {
    "ok":       true,
    "ally":     {"champs": [...], "champ_ratings": [...],
                 "pair_ratings": [...], "matchup_ratings": [...],
                 "total": ...},
    "enemy":    {"champs": [...], "champ_ratings": [...],
                 "pair_ratings": [...], "total": ...},
    "team_score":      ...,        # ally - enemy rating delta
    "predicted_wr":    0.0..1.0,   # logistic of team_score
    "sample":          {"min_solo": N, "min_pair": N, "min_matchup": N},
    "queue_ids":       [...],
    "top_contributions": [          # only when ?breakdown=1
        {"kind": "ally-pair"|"enemy-pair"|"matchup",
         "a":    <champ_id>,
         "b":    <champ_id>,
         "delta": <signed_rating>,  # ally-team perspective
         "n":    <sample_games>},
        ...up to 3 entries...
    ],
    "cached":          false,
    "elapsed_ms":      N,
  }

Ids: every id is 1-6 ASCII digits (``int()`` alone took a sign, ``_``
separators and non-ASCII digits, so "+64" and a full-width "64" read as
champion 64). A champion id is 1 or more; a queue id 0 or more. A
champion may repeat within or across teams (One for All does), and the
DB layer answers those queries. Duplicate queue ids collapse, first
occurrence kept.

Cache: 5min in-process store (at most 256 entries, oldest dropped)
keyed by (sorted ally + sorted enemy + sorted queue tuple), aged on the
MONOTONIC clock so a wall-clock step cannot keep an entry fresh. The
lookup is ~50 queries against the read-only rewind db; a champ-select
session can re-hit the route on every state tick without that turning
into a DB hot loop. Because the key is order-insensitive, a cache hit
answers a permuted request with the FIRST request's order: the
order-dependent arrays (``champs``, ``solo_counts``, ``champ_ratings``,
``pair_ratings``, ``matchup_ratings``) always follow the payload's own
``champs``, never the caller's query order.

Failure modes:
  - missing / wrong-length ids -> 400 with a clear error
  - an id that is not 1-6 ASCII digits, or a champion id of 0 -> 400
  - a queue value with no id (``queue=,``) or more than 16 distinct
    queue ids -> 400
  - DB unavailable (``sqlite3.Error`` / ``OSError``) -> 503 with a
    structured error
  - any other exception -> 500 + structured error; never raises
  A 400 never echoes the caller's token; a 500 / 503 never carries
  exception text (it is logged).

One reply per request, sent with no lock held (S144-T-3164): a slow client
cannot block another one, and a client that left mid-reply is logged at
DEBUG, never answered twice or logged as a route fault (S144-T-3235).
"""
from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlparse

from core import draft_elo, draft_elo_db
from dashboard._dispatch import equals

log = logging.getLogger("rc.web_dashboard")

_CACHE_TTL_S = 300.0
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# Cycle-8 audit: entries were never evicted (TTL only gates serving),
# so long uptimes grew the dict without bound. Cap + drop-oldest.
_CACHE_MAX = 256
_CACHE_EVICT = 64


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    with _CACHE_LOCK:
        _CACHE[key] = (now, payload)
        if len(_CACHE) > _CACHE_MAX:
            victims = sorted(_CACHE.items(),
                             key=lambda kv: kv[1][0])[:_CACHE_EVICT]
            for k, _ in victims:
                _CACHE.pop(k, None)


def _cache_get(key: tuple, now: float) -> dict | None:
    """Return a copy of the live entry for ``key``, or None."""
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is None or not 0.0 <= (now - hit[0]) < _CACHE_TTL_S:
            return None
        return dict(hit[1])


class _BadQueryError(Exception):
    """A refused query: the parameter name, then the fixed 400 text."""


# A rejected token is never echoed in a 400 (RM-1255 / RM-1233): the text
# names the expected shape only, and the handler prefixes the parameter.
# The text is pinned by tests/test_routes_draft_hygiene_no_echo_s144q51.py;
# since S144-T-2712 "an integer" means 1-6 ASCII digits (_ID_RE below).
_ERR_NOT_INT = "each id must be an integer"

# An id is 1-6 ASCII digits (S144-T-2712, the routes_ban_suggest.py
# shape): champion ids are 3 digits and queue ids 4 today, and the cap
# keeps every accepted value far inside SQLite's int64.
_ID_RE = re.compile(r"[0-9]{1,6}")

# Only ASCII whitespace pads a token (S144-T-2716). ``str.strip()``
# also removes U+3000 / U+00A0 / U+2028, so a non-ASCII padded flag
# read as on.
_ASCII_PAD = " \t\r\n\f\v"


def _split_ids(raw: str) -> list[str]:
    parts = (p.strip(_ASCII_PAD) for p in raw.split(","))
    return [p for p in parts if p]


def _parse_id(token: str, min_value: int) -> int | None:
    """``token`` as an id >= ``min_value``, or None."""
    if not _ID_RE.fullmatch(token):
        return None
    value = int(token)
    return value if value >= min_value else None


def _parse_int_list(raw: str, expected: int) -> tuple[list[int], str | None]:
    """Exactly ``expected`` champion ids (each >= 1), in request order."""
    if not raw:
        return ([], f"missing required ids (expected {expected})")
    parts = _split_ids(raw)
    if len(parts) != expected:
        return ([], f"expected {expected} ids, got {len(parts)}")
    ids: list[int] = []
    for p in parts:
        if not _ID_RE.fullmatch(p):
            return ([], _ERR_NOT_INT)
        value = int(p)
        if value < 1:
            return ([], "each champion id must be 1 or more")
        ids.append(value)
    return (ids, None)


# Most queue ids one request may name (the draft-score route's cap; well
# under core.draft_elo_db.MAX_QUEUE_IDS, so the module never refuses one).
_MAX_QUEUE_IDS = 16


def _parse_queues(raw: str) -> tuple[tuple[int, ...] | None, str | None]:
    """Queue-id filter. Blank = the default SR queue set.

    A value that is present but holds no id (``queue=,``) is a 400. It
    used to become an EMPTY filter, which dropped the queue clause from
    every query (all queues counted) and cached that answer under the
    default-queue key, so the next plain request was served it too.

    Duplicate ids collapse, first occurrence kept (S144-T-2713): they
    used to make ``420,420`` and ``420`` two cache entries and were
    echoed in ``queue_ids``. The cap counts DISTINCT ids.
    """
    if not raw:
        return (None, None)
    parts = _split_ids(raw)
    if not parts:
        return (None, "expected at least one queue id")
    ids: list[int] = []
    for p in parts:
        value = _parse_id(p, 0)
        if value is None:
            return (None, _ERR_NOT_INT)
        if value not in ids:
            ids.append(value)
            if len(ids) > _MAX_QUEUE_IDS:
                return (None,
                        f"expected at most {_MAX_QUEUE_IDS} queue ids")
    return (tuple(ids), None)


def _cache_key(ally: list[int], enemy: list[int],
               queues: tuple[int, ...] | None) -> tuple:
    # ``breakdown`` is NOT part of the cache key. The breakdown list is
    # always computed (cheap pure-Python aggregate over data we already
    # pulled) and stripped before serving when the caller did not ask
    # for it. This keeps the cache hit rate identical across the two
    # request shapes - a hover-strip-curious client does not invalidate
    # the cache for the bulk consumer next door.
    return (
        tuple(sorted(ally)),
        tuple(sorted(enemy)),
        tuple(sorted(queues)) if queues else None,
    )


def _truthy(raw: str) -> bool:
    """A query flag: on only for 1 / true / yes / on, ASCII-padded."""
    if not raw:
        return False
    return raw.strip(_ASCII_PAD).lower() in ("1", "true", "yes", "on")


def _compute(ally: list[int], enemy: list[int],
             queues: tuple[int, ...] | None) -> dict:
    """Pull priors from rewind_history.db, transform to ratings, return
    the structured payload."""
    conn = draft_elo_db.open_ro()
    try:
        qids = queues if queues is not None else draft_elo_db.DEFAULT_SR_QUEUES

        # Solo ratings + raw counts per champ.
        ally_solo = [draft_elo_db.solo_winrate(conn, c, qids) for c in ally]
        enemy_solo = [draft_elo_db.solo_winrate(conn, c, qids) for c in enemy]
        ally_champ_ratings = tuple(draft_elo.winrate_to_rating(r[2]) for r in ally_solo)
        enemy_champ_ratings = tuple(draft_elo.winrate_to_rating(r[2]) for r in enemy_solo)

        # Ally + enemy pair ratings (10 each).
        ally_pairs = draft_elo.unordered_pairs(tuple(ally))
        enemy_pairs = draft_elo.unordered_pairs(tuple(enemy))
        ally_pair_data = [
            draft_elo_db.pair_winrate(conn, a, b, qids, side="ally")
            for (a, b) in ally_pairs
        ]
        enemy_pair_data = [
            draft_elo_db.pair_winrate(conn, a, b, qids, side="ally")
            for (a, b) in enemy_pairs
        ]
        ally_pair_ratings = tuple(
            draft_elo.winrate_to_rating(r[2]) for r in ally_pair_data
        )
        enemy_pair_ratings = tuple(
            draft_elo.winrate_to_rating(r[2]) for r in enemy_pair_data
        )

        # Matchup ratings (25 cross-pairs; ally x enemy).
        cross = draft_elo.cross_pairs(tuple(ally), tuple(enemy))
        matchup_data = [
            draft_elo_db.matchup_winrate(conn, a, e, qids)
            for (a, e) in cross
        ]
        matchup_ratings = tuple(
            draft_elo.winrate_to_rating(r[2]) for r in matchup_data
        )

        ally_side = draft_elo.DraftSide(
            champ_ratings=ally_champ_ratings,
            pair_ratings=ally_pair_ratings,
            matchup_ratings=matchup_ratings,
        )
        enemy_side = draft_elo.DraftSide(
            champ_ratings=enemy_champ_ratings,
            pair_ratings=enemy_pair_ratings,
        )

        team_rating = draft_elo.team_score(ally_side, enemy_side)
        predicted_wr = draft_elo.rating_to_winrate(team_rating)

        # Sample-density floors so the caller can decide whether to
        # trust the prediction. Min over all the inputs that fed it.
        min_solo = min(r[1] for r in ally_solo + enemy_solo) if ally_solo or enemy_solo else 0
        min_pair = min(r[1] for r in ally_pair_data + enemy_pair_data) if ally_pair_data or enemy_pair_data else 0
        min_matchup = min(r[1] for r in matchup_data) if matchup_data else 0

        # Top-3 contributions to team_score by abs(delta) for the
        # hover-strip overlay. Always computed (cheap aggregate over
        # data we already pulled); the serve layer strips the field
        # when ``?breakdown=1`` was not requested.
        contributions = draft_elo.top_contributions(
            ally_pairs=ally_pairs,
            enemy_pairs=enemy_pairs,
            matchup_cross=cross,
            ally_pair_ratings=ally_pair_ratings,
            enemy_pair_ratings=enemy_pair_ratings,
            matchup_ratings=matchup_ratings,
            ally_pair_counts=[r[1] for r in ally_pair_data],
            enemy_pair_counts=[r[1] for r in enemy_pair_data],
            matchup_counts=[r[1] for r in matchup_data],
            limit=3,
        )

        return {
            "ok":    True,
            "ally":  {
                "champs":          list(ally),
                "solo_counts":     [(w, g) for (w, g, _) in ally_solo],
                "champ_ratings":   list(ally_champ_ratings),
                "pair_ratings":    list(ally_pair_ratings),
                "matchup_ratings": list(matchup_ratings),
                "total":           ally_side.total,
            },
            "enemy": {
                "champs":          list(enemy),
                "solo_counts":     [(w, g) for (w, g, _) in enemy_solo],
                "champ_ratings":   list(enemy_champ_ratings),
                "pair_ratings":    list(enemy_pair_ratings),
                "total":           sum(enemy_champ_ratings) + sum(enemy_pair_ratings),
            },
            "team_score":   team_rating,
            "predicted_wr": predicted_wr,
            "sample":       {
                "min_solo":    min_solo,
                "min_pair":    min_pair,
                "min_matchup": min_matchup,
            },
            "queue_ids":    list(qids),
            "top_contributions": [
                {"kind": c.kind, "a": c.a, "b": c.b,
                 "delta": c.delta, "n": c.n}
                for c in contributions
            ],
        }
    finally:
        try:
            conn.close()
        except sqlite3.Error as exc:
            log.debug("api/draft-elo close: %s", exc)


def _parse_request(path: str) -> tuple[tuple, bool]:
    # ((ally, enemy, queues), breakdown), or _BadQueryError for a 400.
    # Only ASCII whitespace pads a value (S144-T-3236), the rule each id in
    # the list already had.
    qs = parse_qs(urlparse(path).query or "")
    parsers = {
        "ally": lambda raw: _parse_int_list(raw, 5),
        "enemy": lambda raw: _parse_int_list(raw, 5),
        "queue": _parse_queues,
    }
    ids = []
    for name, parse in parsers.items():
        value, err = parse((qs.get(name) or [""])[0].strip(_ASCII_PAD))
        if err:
            raise _BadQueryError(name, err)
        ids.append(value)
    return tuple(ids), _truthy((qs.get("breakdown") or [""])[0])


def _lookup(args: tuple) -> dict:
    """Return the payload for checked ids, cached or computed."""
    key = _cache_key(*args)
    # Monotonic (S144-T-2714): a wall-clock step back used to keep an
    # entry "fresh" for as long as the step.
    now = time.monotonic()
    payload = _cache_get(key, now)
    if payload is not None:
        payload["cached"] = True
        return payload
    payload = _compute(*args)
    _cache_put(key, now, dict(payload))
    payload["cached"] = False
    return payload


def _error_body(text: str) -> bytes:
    return json.dumps({"ok": False, "error": text}).encode("utf-8")


def _reply(h: object, status: int, body: bytes) -> None:
    """Send the one reply of a request, with no lock held."""
    # An OSError here is a client that left. A second reply cannot reach it
    # either, so it is logged at DEBUG and dropped (S144-T-3235).
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("api/draft-elo: client gone: %s", type(exc).__name__)


def _serve_draft_elo(h) -> None:
    t0 = time.monotonic()
    status = 200
    try:
        args, breakdown = _parse_request(h.path)
        payload = _lookup(args)
        payload["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
        if not breakdown:
            payload.pop("top_contributions", None)
        body = json.dumps(payload).encode("utf-8")
    except _BadQueryError as bad:
        status = 400
        body = _error_body(": ".join(bad.args))
    except (sqlite3.Error, OSError) as exc:
        # Only a database / OS failure is the "unavailable" 503
        # (S144-T-2715); any other exception is a bug and is the 500 below
        # instead of reading as a DB outage.
        log.warning("api/draft-elo compute: %s", exc)
        status = 503
        body = _error_body("rewind history unavailable")
    except Exception as exc:  # noqa: BLE001
        # Raw exception text stays in the log only.
        log.warning("api/draft-elo: %s", exc)
        status = 500
        body = _error_body("internal error - see logs")
    _reply(h, status, body)


def _reset_caches() -> None:
    """Test-only: clear response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/draft-elo"), _serve_draft_elo),
]
