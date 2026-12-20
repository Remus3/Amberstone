# arch: DS ability max-order backend | section=dashboard | frozen=no
"""GET /api/ds-skill-order - a champion's ability MAX ORDER for champ-select.

Presentation-only lift over EXISTING local data. The DS champions.json snapshot
already ships an 18-element per-champion level-up array at
``data[<slug>]["lolmath"]["skill_order"]`` (e.g. Aatrox = ["Q","E","W","Q",...]);
this route reads it directly, collapses it to a three-basic MAX ORDER
(e.g. "Q > E > W") plus the ult level-ups, and hands it to the champ-select
panel. NO engine math, NO new dependency, NO schema lift, NO DS scorer import.

Mirrors the discipline of routes_ds_profile.py / routes_ds_matchup.py: the
same StubHandler-compatible ``_send`` contract, the 5-min response cache
(``_CACHE`` / ``_CACHE_TTL_S`` / ``_CACHE_LOCK``), the numeric-DDragon-key ->
slug resolver (``_load_id_to_slug`` / ``_resolve_champion``), the compute
Exception -> 503 fail-soft, and the ``_reset_caches()`` test hook. It differs
by NOT importing any DS scorer - it reads the champions.json snapshot straight
off disk (resolved via data/daemon_slayer/current.txt).

Request shape:
  GET /api/ds-skill-order?champion=<slug-or-numeric>[&mode=SR]

  champion : canonical DDragon id ("Aatrox") OR numeric LCU key (266), at
             most ``_TOKEN_MAX`` characters of ``_TOKEN_RE``. Numeric keys
             (ASCII digits only) are resolved to the slug via the DDragon map.
  mode     : SR | ARAM | ARENA | BRAWL. Defaults SR, uppercased. Carried on
             the result for parity only - skill order is mode-independent.

Collapse algorithm (deterministic):
  Given the 18-element array of "Q"/"W"/"E"/"R":
    max_order    = the three basics Q, W, E ordered by the LEVEL (1-based
                   index+1) at which each reaches its 5th point, ascending;
                   tie-break by first-appearance index ascending. A basic that
                   never reaches 5 points sorts LAST (large sentinel).
    max_order_str= the three joined with " > " (ASCII), e.g. "Q > E > W".
    ult_levels   = the 1-based levels where the array element == "R"
                   (normally [6, 11, 16]).

Response shape (ok):
  {
    "ok": true,
    "champion": "Aatrox",
    "mode": "SR",
    "skill_order": [<18 strings>],
    "max_order": ["Q","E","W"],
    "max_order_str": "Q > E > W",
    "ult_levels": [6, 11, 16],
    "elapsed_ms": <int>,
    "cached": <bool>
  }

Failure modes:
  - 400  champion param missing / blank.
  - 400  champion token outside ``_TOKEN_RE`` (S144-T-2245 / S144-T-2246):
         a fixed text, never the caller's token; nothing is computed or cached.
  - 400  mode outside the four above, with a fixed text and the supported list
         (RM-1330); nothing is computed or cached.
  - 200  ok=false reason=no_skill_order skill_order=[] when the resolved
         champion is unknown or has no 18-element array. Unknown champion lands
         here.
  - 503  no usable champions.json snapshot (S144-T-2248) - never cached, so
         the panel's own backoff retries; or any compute Exception (raw text
         logged; body carries a generic degraded-mode message, never the raw
         trace).
  - 500  anything else, through dashboard._errors.send_error (RM-835).

Every reply is strict JSON (S144-T-2252, S144-R-37).

The snapshot and the DDragon id map are re-read when their file changes
(S144-T-2247): a DS data pull or a patch bump is seen without a restart, and a
read that fails keeps the last good copy and is retried on the next request.

5-min TTL in-process cache keyed (champion, mode, snapshot signature), so an
answer is never served once its snapshot has changed (S144-T-3204). It is aged
on the monotonic clock (S144-T-3208) and bounded at ``_CACHE_MAX`` entries
(expired entries dropped on write; an entry stamped in the future counts as
expired, S144-T-2251). An answer from a last-good copy (S144-T-3204) and a
numeric key the id map could not resolve (S144-T-3205) are sent, never cached.
cached flag + elapsed_ms on every 200. A cache hit replies outside ``_CACHE_LOCK``
(S144-T-2250). _reset_caches() clears the response cache, the loaded
snapshot and the id map.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.ds_patch_resolver import fallback_patch, is_patch_name
from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

# 5-min response TTL mirrors routes_ds_profile / routes_ds_sweep.
_CACHE_TTL_S = 300.0
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion and mode strings, so every
# distinct request stayed resident for the process lifetime.
_CACHE_MAX = 256

# RM-1330: skill order is mode-independent and _compute only carries the
# label, so an unknown mode came back ok=true under the caller's label. Same
# set as routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# S144-T-2246: a champion token is a DDragon id ("MonkeyKing"), a numeric LCU
# key ("62") or a display name ("Kai'Sa", "Nunu & Willump", "Dr. Mundo") -
# routes_ds_matchup's S144-T-2131 set. Anything else (a control character,
# non-ASCII, markup, an over-long string) was echoed in the reply and kept as
# a cache key; it is now refused with a fixed 400.
_TOKEN_MAX = 40
_TOKEN_RE = re.compile(rf"[A-Za-z0-9][A-Za-z0-9 '.&_-]{{0,{_TOKEN_MAX - 1}}}")

# The three basic abilities, in the canonical Q/W/E order. A basic reaches
# "max" at its 5th point; an ult (R) is excluded from max_order.
_BASICS = ("Q", "W", "E")
_MAX_POINTS = 5
_LEVELS = 18

# Sentinel level for a basic that never reaches 5 points - sorts it LAST.
_NEVER_MAX = 10 ** 6

_REPO = Path(__file__).resolve().parent.parent
_DDRAGON_CHAMPIONS = _REPO / "data" / "meta" / "ddragon_champions.json"
_DS_ROOT = _REPO / "data" / "daemon_slayer"
_SNAPSHOT_FILE = "champions.json"

# S144-T-2247: the id map and the snapshot were memoised for the process
# lifetime, so a failed or absent first read stayed empty until a restart and
# a patch bump was never seen. Each now remembers the signature (path,
# st_mtime_ns, st_size) of the read it came from and is re-read when that
# changes. A failed or empty read keeps the last good copy and records no
# signature, so the next request retries it.
_ID_MAP: dict = {"map": {}, "sig": None}
_ID_MAP_LOCK = threading.Lock()

_SNAPSHOT: dict = {"data": {}, "sig": None}
_CHAMPIONS_LOCK = threading.Lock()


def _signature(path: Path) -> tuple | None:
    """Return (path, st_mtime_ns, st_size) of ``path``.

    None when it cannot be stat'ed (missing, unreadable, a NUL in the path).
    """
    try:
        st = path.stat()
    except (OSError, ValueError):
        return None
    return (str(path), st.st_mtime_ns, st.st_size)


def _read_json(path: Path, what: str) -> object | None:
    """Parse ``path`` as UTF-8 JSON.

    None (with one warning naming the exception type only) when it cannot be
    read or parsed.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        # UnicodeDecodeError and JSONDecodeError are ValueErrors.
        log.warning("ds-skill-order: %s load failed: %s", what,
                    type(exc).__name__)
        return None


def _load_id_to_slug() -> dict[int, str]:
    """Return the DDragon ``key`` (int) -> ``id`` (slug, e.g. 'Aatrox') map.

    {} when no mirror has ever been read. Re-read when the mirror changes
    (S144-T-2247).
    """
    with _ID_MAP_LOCK:
        sig = _signature(_DDRAGON_CHAMPIONS)
        if sig is not None and sig == _ID_MAP["sig"]:
            return _ID_MAP["map"]
        mapping: dict[int, str] = {}
        raw = _read_json(_DDRAGON_CHAMPIONS, "id_to_slug") if sig else None
        data = raw.get("data", raw) if isinstance(raw, dict) else None
        if isinstance(data, dict):
            for entry in data.values():
                if not isinstance(entry, dict):
                    continue
                key = entry.get("key")
                slug = entry.get("id")
                if not (isinstance(key, str) and key.isascii()
                        and key.isdigit() and len(key) <= _TOKEN_MAX
                        and isinstance(slug, str) and slug):
                    continue
                mapping[int(key)] = slug
        if mapping:
            _ID_MAP["map"] = mapping
            _ID_MAP["sig"] = sig
        else:
            _ID_MAP["sig"] = None
        return _ID_MAP["map"]


def _snapshot_path() -> Path:
    """Return the champions.json path of the active DS patch.

    The patch is the first line of current.txt (a BOM and surrounding
    whitespace dropped). When that line is not a patch name, or names a
    patch without champions.json, or current.txt cannot be read, the shared
    DS fallback picks the newest patch holding champions.json (S144-T-2249).
    """
    patch = None
    try:
        text = (_DS_ROOT / "current.txt").read_text(encoding="utf-8-sig")
        lines = text.splitlines()
        patch = lines[0].strip() if lines else ""
    except (OSError, ValueError):
        patch = None
    if not (is_patch_name(patch)
            and (_DS_ROOT / patch / _SNAPSHOT_FILE).is_file()):
        patch = fallback_patch(_DS_ROOT, require=_SNAPSHOT_FILE)
    return _DS_ROOT / patch / _SNAPSHOT_FILE


def _load_snapshot() -> tuple[dict, tuple | None]:
    """Return the active champions.json ``["data"]`` map and its signature.

    The signature is None when the map is a last-good copy, not what is on
    disk now; such an answer must not be cached (S144-T-3204).

    {} when no usable snapshot has ever been read. Re-read when the resolved
    file or its signature changes (S144-T-2247). A snapshot that cannot be
    read, is not an object or carries no non-empty ``data`` object keeps the
    last good one and is retried on the next request.
    """
    with _CHAMPIONS_LOCK:
        path = _snapshot_path()
        sig = _signature(path)
        if sig is not None and sig == _SNAPSHOT["sig"]:
            return _SNAPSHOT["data"], sig
        raw = _read_json(path, _SNAPSHOT_FILE) if sig else None
        data = raw.get("data") if isinstance(raw, dict) else None
        if isinstance(data, dict) and data:
            _SNAPSHOT["data"] = data
            _SNAPSHOT["sig"] = sig
        else:
            if sig is not None and raw is not None:
                log.warning("ds-skill-order: %s has no champion data",
                            _SNAPSHOT_FILE)
            _SNAPSHOT["sig"] = None
        return _SNAPSHOT["data"], _SNAPSHOT["sig"]


def _resolve_champion(token: str) -> str:
    """Resolve a slug or a numeric LCU key to the slug.

    ``token`` has already matched ``_TOKEN_RE``. A token of ASCII digits is
    resolved via the DDragon id->slug map (so the frontend may pass
    cs.my_champion directly); any other token is taken as a slug verbatim.
    An unresolvable numeric falls through as the original string (which then
    misses the snapshot -> no_skill_order).
    """
    if token.isascii() and token.isdigit():
        return _load_id_to_slug().get(int(token)) or token
    return token


def _skill_order_for(champions: dict, champion: str) -> list[str]:
    """Return the 18-element level-up array for one slug ([] if unusable).

    Reads data[<slug>]["lolmath"]["skill_order"]; validates it is a length-18
    list of the strings Q / W / E / R. Anything else fail-softs to [].
    """
    doc = champions.get(champion)
    if not isinstance(doc, dict):
        return []
    lm = doc.get("lolmath")
    if not isinstance(lm, dict):
        return []
    so = lm.get("skill_order")
    if not isinstance(so, list) or len(so) != _LEVELS:
        return []
    if any(not isinstance(x, str) or x not in ("Q", "W", "E", "R")
           for x in so):
        return []
    return list(so)


def _fifth_point_level(skill_order: list[str], letter: str) -> int:
    """Return the 1-based level at which ``letter`` reaches its 5th point.

    The _NEVER_MAX sentinel when it never does.
    """
    count = 0
    for i, x in enumerate(skill_order):
        if x == letter:
            count += 1
            if count == _MAX_POINTS:
                return i + 1
    return _NEVER_MAX


def _first_index(skill_order: list[str], letter: str) -> int:
    """Return the 0-based first-appearance index of ``letter``.

    A large sentinel when it never appears (used only as a tie-break).
    """
    for i, x in enumerate(skill_order):
        if x == letter:
            return i
    return _NEVER_MAX


def _collapse(skill_order: list[str]) -> tuple[list[str], str, list[int]]:
    """Collapse the 18-element array into (max_order, max_order_str, ult_levels).

    max_order = Q/W/E ordered by 5th-point level ascending, tie-broken by
    first-appearance index ascending. max_order_str joins them with " > ".
    ult_levels are the 1-based levels where the element == "R".
    """
    max_order = sorted(
        _BASICS,
        key=lambda letter: (_fifth_point_level(skill_order, letter),
                            _first_index(skill_order, letter)),
    )
    max_order_str = " > ".join(max_order)
    ult_levels = [i + 1 for i, x in enumerate(skill_order) if x == "R"]
    return max_order, max_order_str, ult_levels


def _compute(champion: str, mode: str, champions: dict) -> dict | None:
    """Build the response payload from scratch (no cache).

    None when no usable champions.json snapshot exists (-> 503, S144-T-2248).
    """
    if not champions:
        return None
    skill_order = _skill_order_for(champions, champion)
    if not skill_order:
        return {
            "ok": False,
            "reason": "no_skill_order",
            "champion": champion,
            "mode": mode,
            "skill_order": [],
        }
    max_order, max_order_str, ult_levels = _collapse(skill_order)
    return {
        "ok": True,
        "champion": champion,
        "mode": mode,
        "skill_order": skill_order,
        "max_order": max_order,
        "max_order_str": max_order_str,
        "ult_levels": ult_levels,
    }


def _fresh(ts: float, now: float) -> bool:
    """Return True while an entry stamped ``ts`` is inside its TTL at ``now``.

    Both are monotonic (S144-T-3208). An entry stamped in the future is
    stale (S144-T-2251).
    """
    return 0.0 <= (now - ts) < _CACHE_TTL_S


def _cache_put(key: tuple, now: float, payload: dict) -> None:
    """Store ``payload`` under ``key``, then bound the cache.

    RM-1329, the routes_ds_sweep RM-1327 discipline: drop every stale entry,
    and past ``_CACHE_MAX`` drop the oldest.
    """
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload))
        for k in [k for k, (ts, _) in _CACHE.items() if not _fresh(ts, now)]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


# S144-T-2252 (S144-R-37): every reply is dumped strictly (allow_nan=False),
# so a non-finite number raises ValueError instead of emitting a bare NaN /
# Infinity token the browser's JSON.parse rejects. Every caller dumps before
# h._send writes a status line, so the raise lands in the route's outer guard
# and becomes its fixed 500.
def _dumps(body: dict) -> bytes:
    return json.dumps(body, allow_nan=False).encode("utf-8")


def _elapsed_ms(t0: float) -> int:
    return max(0, int((time.perf_counter() - t0) * 1000))


def _reply(h: object, status: int, body: bytes) -> None:
    """Send ``body``; a client that has gone is not an error (S144-T-3206)."""
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        # A second reply cannot reach the client either, so the request ends.
        log.debug("api/ds-skill-order: client gone: %s", type(exc).__name__)


def _serve_ds_skill_order(h) -> None:
    """Serve GET /api/ds-skill-order."""
    t0 = time.perf_counter()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
        token = (qs.get("champion") or [""])[0].strip()
        error = ""
        if not token:
            error = "champion param required"
        elif not _TOKEN_RE.fullmatch(token):
            # S144-T-2245 / S144-T-2246: a fixed line, never the token. Only
            # ASCII digits reach int() below (str.isdigit also holds for a
            # superscript digit int() refuses and for Arabic-Indic digits).
            error = "invalid champion"
        if error:
            _reply(h, 400, _dumps({"ok": False, "error": error}))
            return
        champion = _resolve_champion(token)

        # S144-T-3207: ASCII before folding - str.upper() maps the long s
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

        # S144-T-3204: the snapshot the answer comes from is part of the key.
        champions, sig = _load_snapshot()
        key = (champion, mode, sig)
        now = time.monotonic()
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
        # S144-T-2250: reply OUTSIDE the lock - a slow client socket held it
        # and stalled every other ds-skill-order request. The stored dict is
        # a private copy no writer mutates, so reading it unlocked is safe.
        if cached and _fresh(cached[0], now):
            raw = _dumps({**cached[1], "cached": True,
                          "elapsed_ms": _elapsed_ms(t0)})
            _reply(h, 200, raw)
            return

        try:
            payload = _compute(champion, mode, champions)
        except Exception as exc:  # noqa: BLE001
            # Raw exception text stays in the log; the UI gets the same
            # generic degraded-mode message as the sibling routes.
            log.warning("api/ds-skill-order compute: %s", type(exc).__name__)
            _reply(h, 503, _dumps({
                "ok": False,
                "error": "DS engine compute failed",
            }))
            return

        if payload is None:
            # S144-T-2248: never cached, so the panel's backoff retries.
            _reply(h, 503, _dumps({
                "ok": False,
                "error": "DS skill-order data unavailable",
            }))
            return

        # S144-T-2252: serialise BEFORE caching. A non-finite number raises
        # here, into the outer guard's fixed 500, and is never cached.
        raw = _dumps({**payload, "cached": False,
                      "elapsed_ms": _elapsed_ms(t0)})
        # S144-T-3205: digits left here are a key the id map could not resolve,
        # which says nothing about the champion once the mirror is readable.
        if sig is not None and not champion.isdigit():
            _cache_put(key, now, payload)
        _reply(h, 200, raw)

    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-skill-order failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


def _reset_response_cache() -> None:
    """Clear the response cache (test hook)."""
    with _CACHE_LOCK:
        _CACHE.clear()


def _reset_caches() -> None:
    """Clear the response cache, the loaded snapshot and the id map (test hook)."""
    _reset_response_cache()
    with _CHAMPIONS_LOCK:
        _SNAPSHOT["data"] = {}
        _SNAPSHOT["sig"] = None
    with _ID_MAP_LOCK:
        _ID_MAP["map"] = {}
        _ID_MAP["sig"] = None


GET_ROUTES = [
    (equals("/api/ds-skill-order"), _serve_ds_skill_order),
]

POST_ROUTES: list = []
