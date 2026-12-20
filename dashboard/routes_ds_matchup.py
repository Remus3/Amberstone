# arch: DS 1v1 matchup backend | section=dashboard | frozen=no
"""GET /api/ds-matchup - a 1v1 head-to-head trade verdict over two champions.

Thin, additive, read-only dashboard wire that surfaces the EXISTING 1v1
matchup engine (POST /v2/matchup on the DS server :8860) through the
already-shipped ``core.daemon_slayer_client.matchup`` client. NO engine math
change, NO ENGINE_VERSION bump, NO new dependency, NO schema lift; the client
returns a raw MatchupResult dict (or None when the engine is down) and this
route reshapes it into a small, defensively-derived JSON payload.

Mirrors the discipline of routes_ds_profile.py exactly: the same
StubHandler-compatible ``_send`` contract, the 5-min response cache
(``_CACHE`` / ``_CACHE_TTL_S`` / ``_CACHE_LOCK``), the numeric-DDragon-key ->
slug resolver (``_load_id_to_slug`` / ``_resolve_champion``), fail-soft errors,
and the ``_reset_caches()`` test hook.

Request shape:
  GET /api/ds-matchup?champ_a=<slug-or-numeric>&champ_b=<slug-or-numeric>
                      [&level_a=N][&level_b=N][&mode=SR]

  champ_a / champ_b : canonical DDragon id ("Vayne") OR numeric LCU key (67).
                      Both REQUIRED. Numeric keys (ASCII digits) are resolved
                      to the slug via the DDragon map. A token is at most 40
                      characters of letters, digits, space and ' . & _ -,
                      starting with a letter or digit (S144-T-2131).
  level_a / level_b : optional int, default 1, clamped to [1, 18].
  mode              : SR | ARAM | ARENA | BRAWL. Defaults SR, uppercased.

Response shape (ok):
  {
    "ok": true,
    "champ_a": "Vayne", "champ_b": "Lux",
    "level_a": 1, "level_b": 1, "mode": "SR",
    "verdict": "all_in|trade|back_off|even",   # the engine's four only
    "net_swing": <float r3>,            # [-1, 1], + = champ_a favored
    "swing_pct": <int 0-100>,           # (net_swing + 1) / 2 * 100, rounded
    "favored": "A" | "B" | "even",      # A if net_swing >= 0.05, B if <= -0.05
    "pct_a_removed": <float r3>, "pct_b_removed": <float r3>,
    "dmg_a_to_b": <float r1>, "dmg_b_to_a": <float r1>,
    "a_can_full_combo": <bool>, "b_can_full_combo": <bool>,
    "notes": [<str>, ...],              # the engine's text notes only
    "elapsed_ms": <int>, "cached": <bool>
  }

Failure modes (mirror routes_ds_profile):
  - 400  champ_a or champ_b param missing / blank.
  - 400  champ_a or champ_b outside the token shape above: a fixed
         ``invalid champ_a or champ_b`` that never echoes the token; the
         engine is not called and nothing is cached (S144-T-2131).
  - 400  mode outside the four above, with a fixed text and the supported list
         (RM-1330); the engine is not called and nothing is cached.
  - 503  the engine is unreachable (the client returned None); logged warning.
  - 503  the engine answered but the reply could not be shaped (for example
         a non-finite net_swing, which ``round`` refuses); logged warning.
  - 200  ok=false reason=no_matchup when the engine responded with a non-dict,
         a verdict outside the four above, or a present-but-non-numeric
         number field (None, a string, a bool); a missing number field
         reads 0.0 (defensive - never leaks a partial shape as ok=true,
         S144-T-2132). It is never cached (S144-T-3199).
  - 500  any unexpected top-level exception: {ok:false, error:<fixed line
         ending "see logs">}; the cause is logged, never sent (RM-835).
         This includes a reply holding a non-finite number (every reply is
         dumped with ``allow_nan=False``, S144-R-37 / S144-T-2127); such a
         reply is serialised before it is cached, so it is never cached.

5-min TTL in-process cache keyed (champ_a, champ_b, level_a, level_b, mode),
aged on the monotonic clock (S144-T-3202) and bounded at ``_CACHE_MAX``
entries (expired entries dropped on write); a hit
replies outside ``_CACHE_LOCK`` (S144-T-2129). cached flag + elapsed_ms on
every 200. _reset_caches() clears the response cache; the DDragon id map is
re-read when its mirror file changes (S144-T-2128), never by a reset.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

# 5-min response TTL mirrors routes_ds_profile / routes_ds_sweep.
_CACHE_TTL_S = 300.0
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion strings, so every distinct request
# stayed resident for the process lifetime.
_CACHE_MAX = 256

# RM-1330: without apply_mode_modifiers, which this route never sends, the
# engine scored other modes exactly as SR (measured: ZZQ, URF, CLASSIC, CHERRY,
# KIWI, TFT, CLIENT), so the route echoed a label it never applied. Same set as
# routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# Level clamp bounds.
_LEVEL_MIN = 1
_LEVEL_MAX = 18

# net_swing band for the favored verdict. A clearly positive swing favors A, a
# clearly negative one favors B; the band in between is "even".
_FAVOR_BAND = 0.05

# S144-T-2131: a champion token is a DDragon id ("MonkeyKing"), a numeric LCU
# key ("62") or a display name ("Kai'Sa", "Nunu & Willump", "Dr. Mundo").
# Anything else - a control character (a forged line in the warning below),
# non-ASCII, markup, an over-long string - is refused before it reaches the
# engine, the cache key, the log or the reply.
_TOKEN_MAX = 40
_TOKEN_RE = re.compile(rf"[A-Za-z0-9][A-Za-z0-9 '.&_-]{{0,{_TOKEN_MAX - 1}}}")

# S144-T-2132: the four verdicts the engine defines
# (agents/daemon_slayer/matchup.py ``_classify``) and the number fields this
# route reads; anything else is a malformed reply (no_matchup).
_VERDICTS: tuple[str, ...] = ("all_in", "trade", "back_off", "even")
_NUMBER_FIELDS: tuple[str, ...] = (
    "net_swing", "pct_a_removed", "pct_b_removed", "dmg_a_to_b", "dmg_b_to_a",
)

# Lazy DDragon id->slug map (S144-T-2128, the S144-Q-236 matchup site). It
# was memoised for the process lifetime, so a failed or absent first read
# stayed {} (no numeric key resolved until a restart) and a mirror refresh
# adding a champion was never seen. It is now re-read when the file's
# (st_mtime_ns, st_size) changes - routes_ds_profile's pattern.
_DDRAGON_CHAMPIONS = (Path(__file__).resolve().parent.parent / "data" / "meta"
                      / "ddragon_champions.json")
_ID_TO_SLUG: dict[int, str] | None = None
# The signature of the read ``_ID_TO_SLUG`` came from (None = file missing, or
# the read failed and is due again).
_ID_MAP_SIG: dict[str, tuple[int, int] | None] = {"sig": None}
_ID_MAP_LOCK = threading.Lock()
# S144-T-3188: the shape a mirror entry must have to enter the id map, the same
# as routes_ds_profile's (S144-T-2500). DDragon writes "key" as 1-3 digits.
_KEY_RE = re.compile(r"[1-9][0-9]{0,8}")
_SLUG_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,31}")


def _id_map_signature() -> tuple[int, int] | None:
    try:
        st = _DDRAGON_CHAMPIONS.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _load_id_to_slug() -> dict[int, str]:
    """DDragon ``key`` (int) -> ``id`` (slug, e.g. 'Vayne'). Mirrors
    routes_ds_profile._load_id_to_slug; fail-soft to {} on any error.
    Re-read when the mirror's (mtime_ns, size) differs from the read the map
    came from, so a missing file is retried once it appears and a refresh
    adds a new champion without a restart; a read that fails or yields no
    entries keeps an already-loaded non-empty map (S144-T-2128). An
    ``OSError`` (a writer holding the file) says nothing about the content, so
    it is retried on the next call even when the file does not change
    (S144-T-3188)."""
    global _ID_TO_SLUG
    with _ID_MAP_LOCK:
        sig = _id_map_signature()
        if _ID_TO_SLUG is not None and sig == _ID_MAP_SIG["sig"]:
            return _ID_TO_SLUG
        mapping: dict[int, str] = {}
        if sig is not None:
            try:
                raw = json.loads(_DDRAGON_CHAMPIONS.read_text(encoding="utf-8"))
                data = raw.get("data", raw)
                for entry in data.values():
                    if not isinstance(entry, dict):
                        continue
                    key = entry.get("key")
                    slug = entry.get("id")
                    # S144-T-3188: a bool or float key, or an id that is
                    # not a slug, is junk and never a champion.
                    if (isinstance(key, (str, int))
                            and _KEY_RE.fullmatch(str(key))
                            and isinstance(slug, str)
                            and _SLUG_RE.fullmatch(slug)):
                        mapping[int(key)] = slug
            except Exception as exc:  # noqa: BLE001
                log.warning("ds-matchup: id_to_slug load failed: %s", exc)
                if isinstance(exc, OSError):
                    sig = None
        _ID_MAP_SIG["sig"] = sig
        if mapping or not _ID_TO_SLUG:
            _ID_TO_SLUG = mapping
        return _ID_TO_SLUG


def _resolve_champion(raw: str) -> str:
    """Accept either a slug or a numeric LCU key; return the slug.

    A token of ASCII digits is resolved via the DDragon id->slug map (so the
    frontend may pass cs.my_champion directly). Any other token is taken as
    a slug verbatim. An unresolvable numeric falls through as the original
    string (the engine then fails-soft to no_matchup). S144-T-2130: only
    ASCII digits up to ``_TOKEN_MAX`` long reach ``int()`` - ``str.isdigit``
    also holds for a superscript digit ``int()`` refuses and for a token
    past CPython's int-string limit, and both raised into a 500.
    """
    s = (raw or "").strip()
    if not s:
        return ""
    if s.isascii() and s.isdigit() and len(s) <= _TOKEN_MAX:
        slug = _load_id_to_slug().get(int(s))
        return slug or s
    return s


def _clamp_level(raw: str) -> int:
    """Parse an optional level token, default 1, clamp to [1, 18]."""
    try:
        lvl = int(raw)
    except (TypeError, ValueError):
        return _LEVEL_MIN
    return max(_LEVEL_MIN, min(_LEVEL_MAX, lvl))


def _favored(net_swing: float) -> str:
    if net_swing >= _FAVOR_BAND:
        return "A"
    if net_swing <= -_FAVOR_BAND:
        return "B"
    return "even"


def _compute(champ_a: str, champ_b: str, level_a: int,
             level_b: int, mode: str):
    """Call the matchup client and reshape the raw result.

    Returns:
      - None                   when the engine is unreachable (-> 503).
      - {"ok": False, ...}        for a non-dict / no-verdict result
                                  (-> 200 no_matchup).
      - {"ok": True, ...}         the shaped payload (-> 200).

    Imported patchably (module attribute) so tests can monkeypatch
    ``core.daemon_slayer_client.matchup``.

    """
    from core import daemon_slayer_client

    result = daemon_slayer_client.matchup(
        champ_a, champ_b,
        level_a=level_a, level_b=level_b, mode=mode,
    )
    if result is None:
        return None
    nums = _engine_numbers(result) if isinstance(result, dict) else None
    if nums is None or result.get("verdict") not in _VERDICTS:
        return {
            "ok": False,
            "reason": "no_matchup",
            "champ_a": champ_a,
            "champ_b": champ_b,
            "mode": mode,
        }

    net_swing = nums["net_swing"]
    return {
        "ok": True,
        "champ_a": champ_a,
        "champ_b": champ_b,
        "level_a": level_a,
        "level_b": level_b,
        "mode": mode,
        "verdict": result["verdict"],
        "net_swing": round(net_swing, 3),
        "swing_pct": round((net_swing + 1.0) / 2.0 * 100),
        "favored": _favored(net_swing),
        "pct_a_removed": round(nums["pct_a_removed"], 3),
        "pct_b_removed": round(nums["pct_b_removed"], 3),
        "dmg_a_to_b": round(nums["dmg_a_to_b"], 1),
        "dmg_b_to_a": round(nums["dmg_b_to_a"], 1),
        # S144-T-2132: True only for True - bool("false") is True.
        "a_can_full_combo": result.get("a_can_full_combo") is True,
        "b_can_full_combo": result.get("b_can_full_combo") is True,
        "notes": _notes(result.get("notes")),
    }


# S144-T-2132: the number fields as floats, a missing one read as 0.0, or
# None when one is present but not a real number (None, a string, a bool,
# a list) - the reply is then malformed, not an engine compute failure.
def _engine_numbers(result: dict) -> dict[str, float] | None:
    out: dict[str, float] = {}
    for name in _NUMBER_FIELDS:
        value = result.get(name, 0.0)
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        out[name] = float(value)
    return out


# S144-T-2132: the engine's notes are a list of strings; a bare string is one
# note (it was split into one note per character), a non-text item is
# dropped and any other shape is no notes.
def _notes(raw: object) -> list[str]:
    if isinstance(raw, str):
        return [raw] if raw else []
    if isinstance(raw, (list, tuple)):
        return [n for n in raw if isinstance(n, str)]
    return []


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache (RM-1329,
    the routes_ds_sweep RM-1327 discipline): drop every expired entry,
    and past ``_CACHE_MAX`` drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items()
                  if (now - ts) >= _CACHE_TTL_S]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _reply(h: object, status: int, body: bytes) -> None:
    """Send ``body``; a client that has gone is not an error.

    An ``OSError`` from the socket ends the request: a second reply cannot
    reach the client either (S144-T-3200).
    """
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("api/ds-matchup: client gone: %s", type(exc).__name__)


def _serve_ds_matchup(h) -> None:
    """GET /api/ds-matchup handler."""
    t0 = time.monotonic()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)

        tokens = [(qs.get(k) or [""])[0].strip() for k in ("champ_a", "champ_b")]
        error = ""
        if not all(tokens):
            error = "champ_a and champ_b params required"
        elif not all(_TOKEN_RE.fullmatch(t) for t in tokens):
            # S144-T-2131: a fixed line, never the caller's token.
            error = "invalid champ_a or champ_b"
        if error:
            _reply(h, 400, _dumps({"ok": False, "error": error}))
            return
        champ_a = _resolve_champion(tokens[0])
        champ_b = _resolve_champion(tokens[1])

        level_a = _clamp_level((qs.get("level_a") or ["1"])[0])
        level_b = _clamp_level((qs.get("level_b") or ["1"])[0])
        # S144-T-3201: ASCII before folding - str.upper() maps the long s
        # U+017F to "S", so a non-ASCII "<long s>r" used to pass as SR.
        mode_raw = (qs.get("mode") or ["SR"])[0].strip()
        mode = (mode_raw.upper() or "SR") if mode_raw.isascii() else ""
        if mode not in _SUPPORTED_MODES:
            _reply(h, 400, _dumps({
                "ok": False,
                # RM-1330: a fixed line, never the caller's value.
                "error": "unsupported mode",
                "supported": list(_SUPPORTED_MODES),
            }))
            return

        key = (champ_a, champ_b, level_a, level_b, mode)
        # S144-T-3202: monotonic - a wall clock set back kept an entry past
        # the TTL.
        now = time.monotonic()
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
        # S144-T-2129: reply OUTSIDE the lock - a slow client socket held it
        # and stalled every other ds-matchup request. The stored dict is a
        # private copy no writer mutates, so reading it unlocked is safe.
        if cached and (now - cached[0]) < _CACHE_TTL_S:
            payload = dict(cached[1])
            payload["cached"] = True
            payload["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
            _reply(h, 200, _dumps(payload))
            return

        try:
            payload = _compute(champ_a, champ_b, level_a, level_b, mode)
        except Exception as exc:  # noqa: BLE001
            # Raw exception text stays in the log; the UI gets the same
            # generic degraded-mode message as the sibling routes.
            log.warning("api/ds-matchup compute: %s", exc)
            _reply(h, 503, _dumps({
                "ok": False,
                "error": "DS engine compute failed",
            }))
            return

        if payload is None:
            log.warning("api/ds-matchup: DS engine unavailable (%s vs %s)",
                        champ_a, champ_b)
            _reply(h, 503, _dumps({
                "ok": False,
                "error": "DS engine unavailable",
            }))
            return

        # S144-T-2127 (S144-R-37): serialise BEFORE caching. A non-finite
        # number raises here, into the outer guard's fixed 500, and is never
        # cached - a strict dump at the send alone would have replayed that
        # 500 on every hit for the TTL.
        raw = _dumps({**payload, "cached": False,
                      "elapsed_ms": int((time.monotonic() - t0) * 1000)})
        # S144-T-3199: a no_matchup is a malformed engine reply, not an answer
        # about the pairing, so the next request asks the engine again.
        if payload["ok"]:
            _cache_put(key, now, payload)
        _reply(h, 200, raw)

    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-matchup failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


# S144-T-2127 (S144-R-37): every reply is dumped strictly (allow_nan=False),
# so a non-finite number raises ValueError instead of emitting a bare NaN /
# Infinity token the browser's JSON.parse rejects. Every caller dumps before
# h._send writes a status line, so the raise lands in the route's outer guard
# and becomes its fixed 500.
def _dumps(body: dict) -> bytes:
    return json.dumps(body, allow_nan=False).encode("utf-8")


def _reset_caches() -> None:
    """Test-only: clear the response cache."""
    with _CACHE_LOCK:
        _CACHE.clear()


GET_ROUTES = [
    (equals("/api/ds-matchup"), _serve_ds_matchup),
]

POST_ROUTES: list = []
