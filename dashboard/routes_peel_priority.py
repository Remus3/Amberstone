# arch: peel-target verdict backend (item 304 Phase D) | section=dashboard | frozen=no
"""GET /api/peel-priority - ally-amplification peel-target verdict.

FIRST live consumer of the item-304 ally-amplification axis
(``agents.daemon_slayer.allyamp.compute_allyamp``, ENGINE 1.116.0). The
axis scores how much COMBAT VALUE a champion pumps OUTWARD into her allies
(shields / heals / steroids / hard-saves / haste); this route pairs a live
(or supplied) ALLY roster against it and answers the in-game question "who
do I peel for?".

Single-sided by construction (mirror of the SYMMETRIC cc-threat chips, but
ally amplification is a same-team property - there is no enemy side to
ratio against). For each ally champion it reports the ally-amp score, the
top buff kind + the ability that drives it, and whether the champion owns a
PROTECT mechanism (saves_ally - a hard save that can make a teammate
un-killable: Taric R / Zilean R / Kindred R / Tahm Kench R / Bard R / ...).

Auto-pairing: when the ``ally`` query param is ABSENT the route reads the
live ally roster from the in-game Live Client summary (``_live_ally_roster``,
which drops the operator's own champion ONCE - a peel verdict is about
teammates, and in One For All every teammate shares that name, S144-T-1185).
A summary of the wrong shape (not a dict, ``ally_team`` not a list, entries
that are not non-empty strings) reads as no roster / skipped entries, never
as one ally per character (S144-T-1186). When ``ally`` is supplied it is
used verbatim (the champ-select / test path). An empty-but-present ``ally``
is a no_champions input, NOT a live read - that distinction is load-bearing
(keep_blank_values below).

Request shape:
  GET /api/peel-priority[?ally=<champ,champ,...>][&mode=SR]

  ally : comma-separated canonical DDragon ids. Blank entries are dropped
         before scoring (compute_allyamp fail-softs on unknown ids -> 0.0).
         ABSENT (no key) -> live auto-read. PRESENT-but-empty -> no_champions.
         More than MAX_CHAMPION_LIST entries -> 400 (RM-299b).
  mode : SR | ARAM | KIWI | ARENA | BRAWL, ASCII case-insensitive, ASCII
         blanks stripped; anything else (a Unicode-blank-padded value, a
         non-ASCII spelling that upper-cases into a mode) falls to SR
         (S144-T-1184). Ally amplification is map-independent so mode does
         not change the score today; it is carried for parity + cache keying.

Response shape (ok=true):
  {
    "ok":             true,
    "mode":           "SR",
    "source":         "param" | "live",
    "ranked":         [ {champion, allyamp_score, top_kind, top_source,
                         saves_ally}, ... ],   # desc by allyamp_score
    "protect_target": {champion, allyamp_score, top_kind, top_source,
                       saves_ally} | null,     # highest non-zero ally
    "hard_saves":     [ {champion, source, value}, ... ],  # PROTECT owners
    "verdict":        "<one-line ascii peel call>",
    "elapsed_ms":     <int>,             # perf_counter, never negative
    "cached":         <bool>
  }

Failure / empty modes (a raw exception string never reaches the client):
  - 200 ok=false reason="no_champions"   ally present but blank.
  - 200 ok=false reason="no_live_roster" ally absent + not in a game.
  - 200 ok=true protect_target=null      every ally scores 0.0 (a comp of
        selfish carries / assassins - the sparse-axis correct answer).
  - 400 an oversized ally list (RM-299b).
  - 503 allyamp import fails ("DS engine unavailable") or the compute
        raises ("DS engine compute failed"); the cause is logged with its
        type name (and the traceback for a compute fault; S144-T-1182).
        Never cached.
  - 500 any other fault, or a payload that is not strict JSON (NaN / inf),
        is the fixed {"ok": false, "error": "peel-priority failed - see
        logs"} through dashboard._errors.send_error; never cached
        (S144-T-1183).

One answer per request: the reply is sent outside the error arm, so a
client gone mid-response (an OSError from the socket) is logged at debug
and dropped, never answered a second time on the same connection; a
failure of the last-resort error reply is logged, never re-sent
(S144-T-1181 / S144-T-1182).

5-min TTL in-process cache keyed on (sorted_ally_tuple, mode), bounded at
``_CACHE_MAX`` entries (expired entries dropped on write, RM-1329),
mirroring the cc-route discipline. The SORTED key is safe here (unlike
cc-pairing's S144-T-1171): ``_compute`` re-sorts every list it returns by
score then name, so the body never depends on roster order. Timed on
time.monotonic: a wall-clock step never keeps an entry fresh and an entry
stamped in the future is never served (S144-T-1179). A cache hit is written
to the socket after the lock is released (S144-T-1180). The live roster is
static within a game so the first in-game call warms the slot for the rest
of the game.

Don't-redo:
  * Single-sided is correct - ally amplification has no enemy mirror (do
    NOT add an enemy ratio; that would conflate it with the cc-threat chips).
  * ABSENT vs PRESENT-but-empty ``ally`` is the live-read fork. Keep
    keep_blank_values=True or the two collapse.
  * _live_ally_roster drops the operator's own champion, ONCE. Peel-target
    is a teammate, not yourself; the full ally_team (incl self) lives in
    _liveclient.liveclient_summary(). Dropping every same-name entry
    empties a One For All team (S144-T-1185).
  * Kind weights / scope mults are owned by allyamp.py (the Phase-D
    tunables) - this route only reads the computed score. Re-rank tuning
    happens there, not here.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from urllib.parse import parse_qs, urlparse

from core.log_scrub import scrub_log
from dashboard._dispatch import equals
from dashboard._errors import send_error
from dashboard._get_caps import MAX_CHAMPION_LIST, reject_oversized

log = logging.getLogger("rc.web_dashboard")

_ROUTE = "api/peel-priority"
_PUBLIC_500 = "peel-priority failed - see logs"

# 5-min response TTL mirrors the cc-route chips exactly.
_CACHE_TTL_S = 300.0
# key -> (stamped at, on time.monotonic; strict-JSON payload without the
# per-request source / cached / elapsed_ms overrides). Never mutated after
# insert, so a reader may use an entry after releasing the lock.
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the key carries caller champion strings, so bound the cache.
_CACHE_MAX = 256

_DEFAULT_MODE = "SR"
_VALID_MODES = frozenset(("SR", "ARAM", "KIWI", "ARENA", "BRAWL"))

# S144-T-1184: str.strip() with no argument also strips Unicode blanks, and
# str.upper() folds non-ASCII letters into ASCII ones (dotless i -> I).
_ASCII_BLANKS = " \t\r\n\f\v"


def _parse_mode(raw: str) -> str:
    """ASCII case-insensitive mode; anything else falls to the default."""
    value = raw.strip(_ASCII_BLANKS)
    if not value or not value.isascii():
        return _DEFAULT_MODE
    value = value.upper()
    return value if value in _VALID_MODES else _DEFAULT_MODE


def _parse_champ_list(raw: str) -> list[str]:
    """Split a comma-separated DDragon-id list, drop blanks.

    Unknown ids are NOT filtered (compute_allyamp fail-softs to a 0.0
    result per its sparse-axis contract); only literal blanks are dropped
    so "Lulu,,Soraka" does not carry a phantom 0.0 row.
    """
    if not raw:
        return []
    return [s for s in (p.strip() for p in raw.split(",")) if s]


def _live_ally_roster() -> list[str]:
    """Best-effort live ALLY champion roster (teammates, self dropped).

    Reads ``dashboard._liveclient.liveclient_summary`` which surfaces
    ``ally_team`` (the full same-team champion list incl the operator) +
    ``champion`` (the operator's own pick). A peel-target is a teammate, so
    the operator's own champion is removed here (in Live Client display
    space, before canonicalizing). Live Client emits DISPLAY names
    ("Tahm Kench", "Nunu & Willump") while the ally-amp registry keys on
    canonical DDragon ids ("TahmKench", "Nunu"); each survivor is mapped
    through ``canonical_champion_id`` so multi-word registry champs
    (Tahm Kench is a PROTECT hard-save) are not silently missed. Returns []
    when not in a game (the summary is {} on a stale / missing snapshot).

    The operator's own champion is dropped ONCE: in One For All all five
    teammates share it, and dropping every match emptied the team
    (S144-T-1185). A summary of the wrong shape reads as no roster, and an
    entry that is not a non-empty string is skipped, so a string roster is
    never iterated one character per ally (S144-T-1186).
    Monkeypatch point for tests - never raises.
    """
    try:
        from dashboard._liveclient import liveclient_summary

        from core.archetype_picks import canonical_champion_id

        lc = liveclient_summary()
        if not isinstance(lc, dict):
            return []
        roster = lc.get("ally_team")
        if not isinstance(roster, (list, tuple)):
            return []
        me = lc.get("champion")
        self_pending = isinstance(me, str) and bool(me)
        out: list[str] = []
        for c in roster:
            if not isinstance(c, str) or not c:
                continue
            if self_pending and c == me:
                self_pending = False
                continue
            cid = canonical_champion_id(c)
            if cid:
                out.append(cid)
        return out
    except Exception as exc:  # noqa: BLE001 - fail-soft, cause logged
        log.debug("%s: live roster read failed: %s: %s", _ROUTE,
                  type(exc).__name__, scrub_log(str(exc)))
        return []


def _cache_key(ally: list[str], mode: str) -> tuple:
    # Sorted on purpose: _compute's output never depends on roster order.
    return (tuple(sorted(ally)), mode)


def _fresh(ts: float, now: float) -> bool:
    return 0.0 <= now - ts < _CACHE_TTL_S


def _cache_get(key: tuple, now: float) -> dict | None:
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None and _fresh(cached[0], now):
        return cached[1]
    return None


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache (RM-1329,
    the routes_ds_sweep RM-1327 discipline): drop every entry that is not
    fresh (expired, or stamped in the future), and past ``_CACHE_MAX``
    drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items() if not _fresh(ts, now)]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _score_ally(champ: str, mode: str) -> dict:
    """Score one ally via compute_allyamp -> a flat per-ally row.

    ``top_source`` is the ability driving the single highest-value
    mechanism (the champion's strongest ally-buff); ``protect_source`` /
    ``protect_value`` capture the strongest PROTECT mechanism (the
    hard-save), empty / 0.0 when the champion owns none.
    """
    from agents.daemon_slayer.allyamp import compute_allyamp

    r = compute_allyamp(champ, mode)
    top_source = ""
    best_v = -1.0
    protect_source = ""
    protect_value = 0.0
    for s in r.sources:
        if s.value > best_v:
            best_v = s.value
            top_source = s.source_key
        if s.kind == "PROTECT" and s.value > protect_value:
            protect_value = s.value
            protect_source = s.source_key
    has_amp = r.allyamp_score > 0.0
    return {
        "champion": champ,
        "allyamp_score": round(r.allyamp_score, 4),
        "top_kind": r.top_kind,
        "top_source": top_source if has_amp else "",
        "saves_ally": r.saves_ally,
        "protect_source": protect_source,
        "protect_value": round(protect_value, 4),
    }


def _build_verdict(protect_target: dict | None, hard_saves: list[dict]) -> str:
    """One-line ASCII peel call from the protect_target + hard_saves."""
    if not protect_target:
        return "No ally buff-throughput in this comp - play for picks / objectives"
    out = (
        f"Peel for {protect_target['champion']} "
        f"({protect_target['top_kind']} buff-throughput)"
    )
    if hard_saves:
        names = ", ".join(f"{h['champion']} {h['source']}" for h in hard_saves[:2])
        out += f"; hard-save: {names}"
    return out


def _compute(allies: list[str], mode: str, source: str) -> dict:
    """Build the peel-target payload from scratch (no cache)."""
    scored = [_score_ally(c, mode) for c in allies]
    scored.sort(key=lambda a: (-a["allyamp_score"], a["champion"]))

    ranked = [
        {
            "champion": a["champion"],
            "allyamp_score": a["allyamp_score"],
            "top_kind": a["top_kind"],
            "top_source": a["top_source"],
            "saves_ally": a["saves_ally"],
        }
        for a in scored
    ]

    nonzero = [a for a in scored if a["allyamp_score"] > 0.0]
    protect_target = None
    if nonzero:
        top = nonzero[0]
        protect_target = {
            "champion": top["champion"],
            "allyamp_score": top["allyamp_score"],
            "top_kind": top["top_kind"],
            "top_source": top["top_source"],
            "saves_ally": top["saves_ally"],
        }

    savers = [a for a in scored if a["saves_ally"]]
    savers.sort(key=lambda a: (-a["protect_value"], a["champion"]))
    hard_saves = [
        {"champion": a["champion"], "source": a["protect_source"],
         "value": a["protect_value"]}
        for a in savers
    ]

    return {
        "ok": True,
        "mode": mode,
        "source": source,
        "ranked": ranked,
        "protect_target": protect_target,
        "hard_saves": hard_saves,
        "verdict": _build_verdict(protect_target, hard_saves),
    }


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _encode(payload: dict) -> bytes:
    """Strict JSON; a NaN / inf raises ValueError (S144-T-1183)."""
    return json.dumps(payload, allow_nan=False).encode("utf-8")


class _Captured:
    """A ``_send`` sink, so a shared helper's reply becomes this route's
    one (status, body) instead of a write of its own (S144-T-1181)."""

    def __init__(self) -> None:
        self.sent: tuple[int, bytes] | None = None

    def _send(self, status: int, body: bytes, _content_type: str) -> None:
        self.sent = (status, body)


def _empty(mode: str, source: str, reason: str, t0: float) -> bytes:
    return _encode({
        "ok": False,
        "mode": mode,
        "source": source,
        "reason": reason,
        "elapsed_ms": _elapsed_ms(t0),
        "cached": False,
    })


def _build(h, t0: float) -> tuple[int, bytes]:
    """(status, body) for one request; raises only on an unexpected fault."""
    qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
    mode = _parse_mode((qs.get("mode") or [""])[0])

    # ABSENT ally key -> live auto-read. PRESENT (even blank) -> param.
    if "ally" not in qs:
        allies = _live_ally_roster()
        source = "live"
        if not allies:
            return (200, _empty(mode, source, "no_live_roster", t0))
    else:
        allies = _parse_champ_list((qs.get("ally") or [""])[0].strip())
        source = "param"
        # RM-299b: _compute runs _score_ally per ally - cap the fan-out.
        sink = _Captured()
        if (reject_oversized(sink, MAX_CHAMPION_LIST, ally=allies)
                and sink.sent):
            return sink.sent
        if not allies:
            return (200, _empty(mode, source, "no_champions", t0))

    key = _cache_key(allies, mode)
    now = time.monotonic()
    cached = _cache_get(key, now)
    if cached is not None:
        payload = dict(cached)
        payload["source"] = source
        payload["cached"] = True
        payload["elapsed_ms"] = _elapsed_ms(t0)
        return (200, _encode(payload))

    try:
        payload = _compute(allies, mode, source)
    except ImportError as exc:
        log.warning("%s: DS engine import failed: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)))
        return (503, _encode({"ok": False, "error": "DS engine unavailable"}))
    except Exception as exc:  # noqa: BLE001 - degraded 503, cause logged
        log.warning("%s: DS engine compute failed: %s: %s", _ROUTE,
                    type(exc).__name__, scrub_log(str(exc)), exc_info=exc)
        return (503, _encode({"ok": False,
                              "error": "DS engine compute failed"}))

    cacheable = dict(payload)
    payload["cached"] = False
    payload["elapsed_ms"] = _elapsed_ms(t0)
    # Encoded before anything is cached (S144-T-1183): a body that is not
    # strict JSON raises into the fixed 500 and is never stored.
    body = _encode(payload)
    _cache_put(key, now, cacheable)
    return (200, body)


def _reply(h, status: int, body: bytes) -> None:
    """Send the ONE answer of a request.

    An OSError here means the client went away mid-response; answering it
    again would write a second status line onto the same dead connection,
    so it is logged at debug and dropped (S144-T-1181).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("%s: client gone before %d was sent: %s",
                  _ROUTE, status, type(exc).__name__)


def _send_last_resort(h, exc: Exception) -> None:
    """Fixed 500, cause logged once with its type name (RM-835).

    send_error raises nothing before ``h._send`` for a real exception, so
    a failure here came from the send itself; it is logged and never
    re-sent, so a request is answered at most once (S144-T-1182).
    """
    try:
        send_error(h, exc, public_msg=_PUBLIC_500, fields={"ok": False},
                   log_traceback=True)
    except Exception as err:  # noqa: BLE001 - logged, never a second answer
        log.warning("%s: error reply not sent: %s", _ROUTE,
                    type(err).__name__)


def _serve_peel_priority(h) -> None:
    """GET /api/peel-priority handler."""
    t0 = time.perf_counter()
    try:
        status, body = _build(h, t0)
    except Exception as exc:  # noqa: BLE001 - last resort: fixed 500, cause logged
        _send_last_resort(h, exc)
        return
    _reply(h, status, body)


def _reset_caches() -> None:
    """Test-only: clear response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/peel-priority"), _serve_peel_priority),
]

POST_ROUTES: list = []
