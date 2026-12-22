"""Per-role grading rubric route.

GET /api/post-game-rubric?match_id=<id>

First live consumer of ``core/post_game_rubric.py`` (item 131 Slice A,
commit be14388). Reads the operator's participant row from
``data/rewind_history.db`` for the given match_id (the ids are the two in
``data/rewind_catchup.state.json``, then the recorded seats of
``core.operator_rows``), runs the per-role
rubric, and returns the role-aware S+/S/A/B/C/D grade alongside the
raw 0-100 total_score and the component breakdown.

Response shape:

    {
      "ok": true,
      "match_id": "NA1_1234567890",
      "role": "ADC",
      "total_score": 64.3,
      "components": {
        "kda": 18.6, "cs_per_min": 12.7, "obj_participation": 4.2,
        "vision": 1.1, "dpm": 8.9
      },
      "percentile_grade": "A",
      "weights_used": {"kda": 2.1, "cs_per_min": 0.85, ...},
      "elapsed_ms": 7,            # perf_counter, never negative (S144-T-1207)
      "cached": false
    }

Failures (a raw exception string never reaches the client):

    400 - match_id missing or empty
    404 - match_id not found OR no operator row in participants
    503 - rewind_history.db missing OR state.json missing or
          carries no PUUID
    503 - rewind_history.db unusable: sqlite3 cannot open or read it (a
          file that is not a database, a missing table, the file removed
          after the existence check); the cause is logged with its type
          name, never cached. It used to be the generic 500
          (S144-T-1210).
    500 - any other fault, or a payload that is not strict JSON (NaN /
          inf), is the fixed {"ok": false, "error": "internal error -
          see logs"} through dashboard._errors.send_error, logged with
          its type name and traceback; never cached (S144-T-1208 /
          S144-T-1212).

One answer per request: the reply is sent outside the error arm, so a
client gone mid-response (an OSError from the socket) is logged at debug
and dropped, never answered a second time on the same connection; a
failure of the last-resort error reply is logged, never re-sent
(S144-T-1208).

A corrupt cell in the operator's row or in the match duration (junk
TEXT, REAL inf) reads as 0, the same as a NULL - the per-stat fail-soft
contract of compute_role_grade - instead of raising out of int() into a
500 for the whole grade (S144-T-1209). Every value that worked before
(int, finite REAL, integer TEXT, NULL) is read exactly as before.

5-minute TTL in-process cache keyed on (match_id, current PUUID, stale
PUUID): the graded row is chosen by the PUUIDs state.json names, so a
match_id-only key served the previous account's grade after the
operator's account changed (S144-T-1204). Guarded by _CACHE_LOCK (the
dashboard serves each request on its own thread), timed on
time.monotonic, an entry stamped in the future is never served, expired
entries are dropped on write and the cache is bounded at _CACHE_MAX,
oldest first (S144-T-1205 / S144-T-1206). A hit is written to the socket
after the lock is released.

SQLite is opened read-only via a percent-encoded ``mode=ro`` URI
(dashboard._context._ro_uri, RM-1958). The old f-string over the raw path
let a '#' in the checkout path cut the path at the URI fragment - which
also dropped ``?mode=ro`` and CREATED a stray empty database file - and
let a '%41' decode into another path (S144-T-1211).
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlparse

from core.log_scrub import scrub_log
from core.obj_participation import compute_obj_participation
from core.operator_rows import operator_puuid_in_match
from core.post_game_rubric import _DEFAULT_WEIGHTS, compute_role_grade
from dashboard._context import APP_DIR as _APP_DIR
from dashboard._context import _ro_uri
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/post-game-rubric"

# Anchored on APP_DIR (not the CWD) so a non-root working directory does
# not silently 503 - mirrors routes_replay_events (audit cycle 8 slice E).
_REWIND_DB = _APP_DIR / "data" / "rewind_history.db"
_STATE_JSON = _APP_DIR / "data" / "rewind_catchup.state.json"

# Cache: {key: (time.monotonic() stamp, payload)} - in-process only, immune
# to a wall-clock step (S144-P-368). The payload is the strict-JSON body
# without the per-request cached / elapsed_ms fields; it is never mutated
# after insert, so a reader may use it after releasing the lock.
_CACHE: dict = {}
_CACHE_LOCK = threading.Lock()
_CACHE_TTL_S = 300.0
_CACHE_MAX = 256


def _fresh(ts: float, now: float) -> bool:
    """True while ``now - ts`` is inside the TTL; a future stamp is stale."""
    return 0.0 <= now - ts < _CACHE_TTL_S


def _cache_get(key) -> dict | None:
    now = time.monotonic()
    with _CACHE_LOCK:
        entry = _CACHE.get(key)
        if entry is None:
            return None
        if not _fresh(entry[0], now):
            _CACHE.pop(key, None)
            return None
        return entry[1]


def _cache_put(key, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache: drop every
    entry that is not fresh, and past ``_CACHE_MAX`` drop the oldest."""
    now = time.monotonic()
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items() if not _fresh(ts, now)]:
            _CACHE.pop(k, None)
        if len(_CACHE) > _CACHE_MAX:
            by_age = sorted(_CACHE.items(), key=lambda kv: kv[1][0])
            for k, _ in by_age[:len(_CACHE) - _CACHE_MAX]:
                _CACHE.pop(k, None)


def _count(value) -> int:
    """One SQLite count cell as an int; 0 when it is not a usable number.

    ``int(value)`` first, so every value the route read before (an int, a
    finite REAL truncated, integer TEXT, a BLOB of digits) reads exactly as
    before. A cell int() refuses is retried as a float (numeric TEXT with a
    fraction or an exponent); NULL, junk TEXT, NaN and +/-inf read as 0 -
    compute_role_grade's per-stat fail-soft reading of a missing stat - so
    one corrupt cell no longer turns the grade into a 500 (S144-T-1209).
    """
    if value is None:
        return 0
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        pass
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0
    return int(number) if math.isfinite(number) else 0


def _load_operator_puuid() -> tuple[str | None, str | None]:
    """Return (current_puuid, stale_puuid) from state.json.

    Either may be None. Fail-soft: a missing file or one that cannot be read
    (not UTF-8, not JSON, too deep, an integer past the digit limit) yields
    (None, None) so the route can raise 503 cleanly. A BOM file is read
    (S144-P-1333).
    """
    try:
        data = json.loads(_STATE_JSON.read_bytes().decode("utf-8-sig"))
    except (OSError, ValueError, RecursionError):
        return None, None
    if not isinstance(data, dict):
        return None, None
    cur = data.get("puuid") or data.get("current_puuid")
    stale = data.get("stale_puuid")
    cur = cur if isinstance(cur, str) and cur else None
    stale = stale if isinstance(stale, str) and stale else None
    return cur, stale


def _fetch_match_and_row(conn: sqlite3.Connection, match_id: str,
                        puuids: tuple[str, ...]) -> tuple[bool, dict | None]:
    """Return (match_exists, operator_row_or_None).

    Operator row is the participant whose puuid matches any of the
    candidates (current first, then stale - PUUID rotation per
    reference_riot_puuid_rotation memory).
    """
    cur = conn.execute(
        "SELECT game_duration_s FROM matches WHERE match_id=? LIMIT 1",
        (match_id,),
    )
    match_row = cur.fetchone()
    if match_row is None:
        return False, None
    game_duration_s = _count(match_row[0])

    for puuid in puuids:
        if not puuid:
            continue
        cur = conn.execute(
            "SELECT puuid, team_position, kills, deaths, assists, "
            "total_minions_killed, neutral_minions_killed, vision_score, "
            "total_damage_dealt_to_champs "
            "FROM participants WHERE match_id=? AND puuid=? LIMIT 1",
            (match_id, puuid),
        )
        row = cur.fetchone()
        if row is None:
            continue
        cs = _count(row[5]) + _count(row[6])
        # Composes on core.obj_participation: derives the participation
        # ratio from the operator's row + team total (dragon_kills +
        # baron_kills + objectives_stolen + objectives_stolen_assists +
        # first_tower_kill + first_tower_assist). Fail-soft to 0.0 on
        # any schema-shape surprise.
        obj_participation_pct = compute_obj_participation(conn, match_id, row[0])
        return True, {
            "puuid": row[0],
            "team_position": row[1] or "",
            "kills": _count(row[2]),
            "deaths": _count(row[3]),
            "assists": _count(row[4]),
            "cs": cs,
            "vision_score": _count(row[7]),
            "damage_dealt_to_champions": _count(row[8]),
            "game_duration_s": game_duration_s,
            "obj_participation_pct": obj_participation_pct,
        }
    return True, None


def _weights_dict(role: str) -> dict[str, float]:
    """Return the canonical weights for a role as a plain dict."""
    w = _DEFAULT_WEIGHTS.get(role)
    if w is None:
        return {}
    return {
        "kda": w.kda,
        "cs_per_min": w.cs_per_min,
        "obj_participation": w.obj_participation,
        "vision_score": w.vision_score,
        "damage_per_min": w.damage_per_min,
    }


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON; a NaN / inf raises ValueError (S144-T-1212)."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


def _read_row(match_id: str, puuids: tuple[str, str]):
    """(match_exists, operator_row) from the read-only rewind db.

    sqlite3 errors propagate to _build, which answers them with the 503.
    """
    conn = sqlite3.connect(_ro_uri(_REWIND_DB), uri=True, timeout=2.0)
    try:
        exists, row = _fetch_match_and_row(conn, match_id, puuids)
        if exists and row is None:
            # S144-R-246: a game under another account, or under another API
            # key, carries neither id the catch-up state names.
            puuid = operator_puuid_in_match(conn, match_id)
            if puuid:
                return _fetch_match_and_row(conn, match_id, (puuid,))
        return exists, row
    finally:
        conn.close()


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    qs = parse_qs(urlparse(h.path).query)
    match_id = (qs.get("match_id") or [""])[0].strip()
    if not match_id:
        return (400, _encode({"ok": False, "error": "match_id required"}))

    if not _REWIND_DB.exists():
        return (503, _encode({"ok": False,
                              "error": "rewind_history.db missing"}))

    cur_puuid, stale_puuid = _load_operator_puuid()
    if not cur_puuid and not stale_puuid:
        return (503, _encode({"ok": False,
                              "error": "rewind_catchup state missing"}))

    puuids = (cur_puuid or "", stale_puuid or "")
    key = (match_id, *puuids)
    cached = _cache_get(key)
    if cached is not None:
        payload = dict(cached)
        payload["elapsed_ms"] = _elapsed_ms(t0)
        payload["cached"] = True
        return (200, _encode(payload))

    try:
        exists, row = _read_row(match_id, puuids)
    except sqlite3.Error as exc:
        log.warning("%s: rewind_history.db unusable: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)))
        return (503, _encode({"ok": False,
                              "error": "rewind_history.db unavailable"}))

    if not exists:
        return (404, _encode({"ok": False, "error": "match_id not found",
                              "match_id": match_id}))
    if row is None:
        return (404, _encode({"ok": False,
                              "error": "operator participant row not found",
                              "match_id": match_id}))

    # core.post_game_rubric.compute_role_grade expects game_time_s
    # (NOT game_duration_minutes - the spec wording diverged from the
    # shipped module API; the module is the source of truth).
    # obj_participation_pct comes from core.obj_participation, which
    # sums the operator's dragon/baron/objectives_stolen/first_tower
    # contributions over the team total. Fail-soft to 0.0 on a
    # zero-objective game (rubric correctly under-scores).
    stats = {
        "kills": row["kills"],
        "deaths": row["deaths"],
        "assists": row["assists"],
        "cs": row["cs"],
        "game_time_s": row["game_duration_s"],
        "vision_score": row["vision_score"],
        "damage_dealt_to_champions": row["damage_dealt_to_champions"],
        "obj_participation_pct": row["obj_participation_pct"],
    }
    result = compute_role_grade(stats, row["team_position"])

    cacheable = {
        "ok": True,
        "match_id": match_id,
        "role": result["role"],
        "total_score": result["total_score"],
        "components": result["components"],
        "percentile_grade": result["percentile_grade"],
        "weights_used": _weights_dict(result["role"]),
    }
    payload = dict(cacheable)
    payload["elapsed_ms"] = _elapsed_ms(t0)
    payload["cached"] = False
    # Encoded before anything is cached (S144-T-1212): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    _cache_put(key, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1208).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name and traceback.

    Raw exception text can leak file paths - logged (scrubbed), never
    rendered. send_error raises nothing before ``h._send`` for a real
    exception, so a failure here came from the send itself; it is logged
    and never re-sent, so a request is answered at most once
    (S144-T-1208).
    """
    try:
        send_error(h, exc, fields={"ok": False}, log_traceback=True)
    except Exception as err:  # noqa: BLE001 - logged, never a second answer
        log.warning("%s: error reply not sent: %s", _ROUTE,
                    type(err).__name__)


def _serve_post_game_rubric(h) -> None:
    """GET /api/post-game-rubric?match_id=<id>."""
    t0 = time.perf_counter()
    try:
        status, body = _build(h, t0)
    except Exception as exc:  # noqa: BLE001 - generic 500 wrapper
        _send_last_resort(h, exc)
        return
    _reply(h, status, body)


def _equals(p: str):
    def m(path: str) -> bool:
        return path.split("?", 1)[0] == p
    return m


GET_ROUTES = [
    (_equals("/api/post-game-rubric"), _serve_post_game_rubric),
]

POST_ROUTES: list = []
