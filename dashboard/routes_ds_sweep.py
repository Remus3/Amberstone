# arch: DS stat-sweep graph backend | section=dashboard | frozen=no
"""GET /api/ds-sweep - 1-variable DPS stat-sweep curve for one champion.

Competitor lift #3 (calc.gg stat-sweep graphs; DEPTH spec
``docs/_archive/COMPETITOR_LIFT_2026-05-30.md`` "Lift 3"). Thin dashboard wire over
``agents.daemon_slayer.dps_sweep.compute_dps_sweep`` - a read-only loop over
the EXISTING DS auto-attack DPS engine with ONE input swept and everything
else held fixed. NO new compute, NO ENGINE math change, NO schema lift, NO
new dependency; the sweep seam already exists in the engine module (and
``compute_dps_curve`` already sweeps the level axis).

Sibling of ``routes_spike_curve.py`` (snapshot-load + id->slug + 5-min
response cache) and ``routes_cc_conditional_pressure.py`` (cache discipline + error
codes). Where spike-curve plots per-minute TEAM power, ds-sweep plots ONE
champion's DPS against a swept enemy-stat axis (target armor / MR / level) -
the "how does my damage scale vs their armor 0->300" calc.gg read.

Request shape:
  GET /api/ds-sweep?champion=<slug>&axis=armor[&item_ids=ID,ID][&mode=SR]
                    [&level=11][&max=300][&step=25]

  champion : canonical DDragon id ("Caitlyn") OR numeric LCU key (51).
             Numeric keys (1-6 ASCII digits) are resolved to the slug via
             the DDragon map. Anything but 1-32 ASCII letters / digits -> 400
             (S144-T-2159).
  axis     : armor | mr | level (also accepts target_armor / target_mr).
             Defaults armor. Unknown axis -> 400.
  item_ids : optional comma-separated item ids, at most ``_MAX_ITEMS`` (6),
             each 1-8 ASCII digits; blank tokens are skipped; anything else
             -> 400 (S144-T-2159). When omitted/blank the route
             resolves the champion's canonical archetype build (the
             routes_spike_curve._ARCHETYPE_BUILDS table) so the curve is not zeroed
             by an itemless body.
  mode     : SR | ARAM | ARENA | BRAWL (any case). Defaults SR. Any other
             mode -> 400 (RM-1327).
  level    : fixed champion level for the resist axes (default 11). Ignored by
             the level axis (it sweeps level). Clamped [1, 18].
  max      : resist-axis sweep ceiling (default 300). Clamped [100, 1000].
             Ignored by the level axis.
  step     : resist-axis sweep step (default 25). Clamped [1, 100]. Ignored by
             the level axis.

Response shape:
  {
    "ok":         true,
    "champion":   "Caitlyn",
    "axis":       "target_armor",
    "mode":       "SR",
    "level":      11,
    "item_ids":   ["3094", "3031", ...],
    "points": [
      {"x": 0.0,   "dps": 240.97, "phase": "mid"},
      {"x": 25.0,  "dps": 205.10, "phase": "mid"},
      ...
    ],
    "count":      <int>,
    "elapsed_ms": <int>,
    "cached":     <bool>
  }

Failure modes:
  - 400  champion param missing/blank or not champion-shaped, axis not in
         {armor, mr, level}, mode not in {SR, ARAM, ARENA, BRAWL}, or an
         item_ids list that is too long or holds a non-id token (fixed text,
         never the caller's value).
  - 200  ok=false reason=no_points when the sweep resolves zero points
         (unknown champion / degenerate build - compute_dps_sweep fail-softs).
  - 503  dps_sweep import fails or the DS snapshot is unloadable.
  - 500  fixed ``{"ok": false, "error": "ds-sweep failed - see logs"}`` when
         the payload holds a non-finite number (every reply is dumped with
         ``allow_nan=False``, S144-R-37); such a payload is never cached.

5-min TTL in-process cache keyed on
(champion, axis, sorted_item_ids, mode, level, max, step). Mirrors
routes_cc_conditional_pressure cache discipline, bounded at ``_CACHE_MAX`` entries
with expired entries dropped on write (RM-1327). The level axis ignores
max/step in the sweep but they still participate in the key (a no-op vary).
S144-Q-236: each entry is tagged with the DS patch of the snapshot it was
computed from and served only while the snapshot is still that patch; the
snapshot itself is rebuilt when ``current.txt`` names another patch, and the
id->slug map is re-read when its file changes, so a DS extract or a DDragon
mirror refresh is served without an RC restart.

Don't-redo:
  * Y is exactly compute_dps().weighted_dps - the same number RC surfaces
    elsewhere. No re-derivation, no smoothing.
  * The resist axes hold level FIXED at ``level`` (default 11). The level
    axis delegates to compute_dps_curve so the two surfaces agree.
  * When item_ids is blank the route resolves the canonical archetype build
    (NOT an itemless body) so a marksman's armor curve actually scales.
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate
from dashboard._dispatch import equals
from dashboard._errors import send_error
from dashboard.routes_spike_curve import _ARCHETYPE_BUILDS, _FALLBACK_ARCHETYPE

log = logging.getLogger("rc.web_dashboard")

# 5-min response TTL mirrors routes_cc_conditional_pressure / routes_spike_curve.
# Each entry is (built_at, payload, patch): the DS patch of the snapshot it
# was computed from (S144-Q-236), so an entry from another patch is a miss,
# even one an in-flight request writes after the flip.
_CACHE_TTL_S = 300.0
_CACHE: dict[tuple, tuple[float, dict, object]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1327: the key carries caller-chosen champion / item_ids strings, so an
# unbounded dict grows for the process lifetime. Expired entries are dropped
# on write and the oldest go once the cap is passed (the routes_ban_suggest /
# _deterministic_coaching discipline).
_CACHE_MAX = 256

# RM-1327: the modes the route serves. The DS engine scores any OTHER mode
# string as SR (measured: mode="ZZQ" returned the SR points), so an unknown
# mode is refused rather than answered with SR numbers under a made-up label.
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# Axis shorthand -> canonical compute_dps_sweep axis name.
_AXIS_ALIASES: dict[str, str] = {
    "armor": "target_armor",
    "target_armor": "target_armor",
    "mr": "target_mr",
    "target_mr": "target_mr",
    "level": "level",
}

# Resist-axis sweep defaults + clamp bounds.
_DEFAULT_MAX = 300
_DEFAULT_STEP = 25
_MAX_CEILING = 1000
_MAX_STEP = 100
_DEFAULT_LEVEL = 11

# S144-T-2159: the shapes a caller's champion and item tokens may take.
# Every DDragon champion id is ASCII letters / digits (173 of 173, longest
# 12, measured 2026-12-03); a numeric LCU champion key is at most 6 digits.
# ``str.isdigit`` alone let U+00B2 through to an ``int()`` that raised (the
# route's 500) and resolved Arabic-Indic digits to a real champion.
_CHAMPION_RE = re.compile(r"[A-Za-z0-9]{1,32}", re.ASCII)
_CHAMPION_KEY_RE = re.compile(r"[0-9]{1,6}", re.ASCII)
# An item id: the routes_damage_mix shape. A build holds at most six items;
# eight copies of one item came back ok:true with a DPS curve no real build
# reaches, and a 3000-token list was echoed in full and cached.
_ITEM_ID_RE = re.compile(r"[0-9]{1,8}", re.ASCII)
_MAX_ITEMS = 6

# Canonical per-archetype 6-item builds used when the caller omits item_ids:
# routes_spike_curve's table, imported above, not a hand-synced copy
# (S144-R-32 (c)).

# Lazy snapshot + id->slug map, the routes_spike_curve shape. S144-Q-236:
# the snapshot records the patch it was built from and is rebuilt when
# current.txt names another one (tools/daemon_slayer_extract.py rewrites it
# from another process); the id->slug map records its file's
# (mtime_ns, size) and is re-read when it changes (the DDragon mirror
# refresh rewrites it).
_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_SNAPSHOT = None
_SNAPSHOT_BUILT: Built = None
_SNAPSHOT_LOAD_LOCK = threading.Lock()
# Backs off a failing REBUILD (RM-443 shape); a first load is never gated.
_SNAPSHOT_GATE = FailedLoadGate()
# What a rebuild of a patch directory caught mid-extract can raise:
# SnapshotNotFound is a FileNotFoundError, a torn JSON file a ValueError, a
# wrong shape inside the canonicalizers a LookupError / TypeError.
_REBUILD_ERRORS = (OSError, ValueError, LookupError, TypeError,
                   AttributeError, RecursionError)

_DDRAGON_CHAMPIONS = (Path(__file__).resolve().parent.parent / "data" / "meta"
                      / "ddragon_champions.json")
_ID_TO_SLUG: dict[int, str] | None = None
# (st_mtime_ns, st_size) of the file the map was read from; None = missing.
_ID_TO_SLUG_SIG: tuple[int, int] | None = None
_ID_MAP_LOCK = threading.Lock()


def _read_ds_patch() -> str:
    """The patch current.txt names, read the way DataSnapshot.load reads it."""
    return (_DS_DIR / "current.txt").read_text(encoding="utf-8").strip()


def _load_snapshot():
    """Lazy-load + memoize the DS DataSnapshot (current.txt patch).

    A snapshot this loader built from another patch than current.txt names
    now is rebuilt (S144-Q-236). While a rebuild fails the loaded snapshot is
    served, the first failure of a streak is logged and the gate backs off
    further attempts; an unreadable or blank pointer, or a snapshot assigned
    to ``_SNAPSHOT`` from outside, is served as loaded. With nothing loaded a
    failed load raises (the route's 503).
    """
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _SNAPSHOT_LOAD_LOCK:
        loaded = _SNAPSHOT
        if still_current(loaded, _SNAPSHOT_BUILT, _read_ds_patch):
            return loaded
        from agents.daemon_slayer.data_loader import DataSnapshot
        if loaded is None:
            snap = DataSnapshot.load(data_root=_DS_DIR)
        else:
            if not _SNAPSHOT_GATE.should_attempt():
                return loaded
            try:
                snap = DataSnapshot.load(data_root=_DS_DIR)
            except _REBUILD_ERRORS as exc:
                if _SNAPSHOT_GATE.record_failure():
                    log.warning("ds-sweep: DS snapshot rebuild failed (%s: %s)"
                                " - serving patch %s", type(exc).__name__, exc,
                                getattr(loaded, "patch", "?"))
                return loaded
        _SNAPSHOT_GATE.record_success()
        _SNAPSHOT = snap
        _SNAPSHOT_BUILT = (snap.patch, snap)
        return snap


def _snapshot_tag(snapshot) -> object:
    """The cache tag of ``snapshot``: its DS patch (None when it has none)."""
    return getattr(snapshot, "patch", None)


def _id_map_signature() -> tuple[int, int] | None:
    try:
        st = _DDRAGON_CHAMPIONS.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _id_map_entry(entry: object) -> tuple[int, str] | None:
    """Return one DDragon champion row as ``(key, slug)``, or None for a junk row.

    The key is a positive int or an ASCII-digit string (never a bool, which
    ``int()`` read as champion 1, nor a float it truncated); the slug is a
    champion-shaped string (never a dict or an int coerced by ``str()``).
    """
    if not isinstance(entry, dict):
        return None
    key = entry.get("key")
    slug = entry.get("id")
    if not (isinstance(slug, str) and _CHAMPION_RE.fullmatch(slug)):
        return None
    if isinstance(key, str) and _CHAMPION_KEY_RE.fullmatch(key):
        key = int(key)
    if type(key) is not int or key <= 0:
        return None
    return key, slug


def _load_id_to_slug() -> dict[int, str]:
    """DDragon ``key`` (int) -> ``id`` (slug, e.g. 'Garen'). Mirrors
    routes_spike_curve._load_id_to_slug; fail-soft to {} on any error.

    Re-read when the file's (mtime_ns, size) differs from the read the map
    came from (S144-Q-236), so a missing file is retried once it appears and
    a mirror refresh adds a new champion without a restart. A read that
    fails or yields no entries keeps an already-loaded non-empty map.
    """
    global _ID_TO_SLUG, _ID_TO_SLUG_SIG
    with _ID_MAP_LOCK:
        sig = _id_map_signature()
        if _ID_TO_SLUG is not None and sig == _ID_TO_SLUG_SIG:
            return _ID_TO_SLUG
        mapping: dict[int, str] = {}
        if sig is not None:
            try:
                raw = json.loads(_DDRAGON_CHAMPIONS.read_text(encoding="utf-8"))
                data = raw.get("data", raw) if isinstance(raw, dict) else {}
                entries = data.values() if isinstance(data, dict) else ()
                mapping = dict(filter(None, map(_id_map_entry, entries)))
            except Exception as exc:  # noqa: BLE001
                log.warning("ds-sweep: id_to_slug load failed: %s", exc)
        _ID_TO_SLUG_SIG = sig
        if mapping or not _ID_TO_SLUG:
            _ID_TO_SLUG = mapping
        return _ID_TO_SLUG


def _resolve_champion(raw: str) -> str | None:
    """Accept either a slug or a numeric LCU key; return the slug.

    A token of 1-6 ASCII digits is resolved via the DDragon id->slug map (so
    the frontend may pass cs.my_champion directly). Any other token of 1-32
    ASCII letters / digits is taken as a slug verbatim. Unresolvable numerics
    fall through as the original string (compute_dps_sweep then fail-softs
    to no_points). A blank token answers ""; any other token (a Unicode
    digit, markup, a space, an over-long string) answers None, the route's
    fixed 400 (S144-T-2159)."""
    s = (raw or "").strip()
    if not s:
        return ""
    if _CHAMPION_KEY_RE.fullmatch(s):
        return _load_id_to_slug().get(int(s)) or s
    if _CHAMPION_RE.fullmatch(s):
        return s
    return None


def _resolve_archetype(slug: str) -> str:
    """Canonical archetype primary for ``slug`` via the project resolver.
    Falls back to ``carry`` when unmapped. Mirrors
    routes_spike_curve._resolve_archetype."""
    try:
        from core.archetype_picks import get_archetype_for
        entry = get_archetype_for(slug) or {}
        primary = str(entry.get("primary") or "").lower().strip()
        if primary in _ARCHETYPE_BUILDS:
            return primary
    except Exception as exc:  # noqa: BLE001
        log.debug("ds-sweep: archetype resolve failed for %s: %s", slug, exc)
    return _FALLBACK_ARCHETYPE


def _parse_item_ids(raw: str) -> list[str] | None:
    """Split a comma-separated item-id list, skipping blank tokens.

    None (the route's fixed 400) when a token is not 1-8 ASCII digits or
    the list holds more than ``_MAX_ITEMS`` ids; the walk stops at the
    seventh id, so a 3000-token list is refused without reading the rest.
    """
    out: list[str] = []
    for part in (raw or "").split(","):
        s = part.strip()
        if not s:
            continue
        if len(out) >= _MAX_ITEMS or not _ITEM_ID_RE.fullmatch(s):
            return None
        out.append(s)
    return out


def _parse_int(raw: str, default: int, lo: int, hi: int) -> int:
    """Parse an int query arg; clamp to [lo, hi]; fall to default."""
    if not raw:
        return default
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return default
    return max(lo, min(n, hi))


def _axis_values(axis: str, max_v: int, step: int) -> list[float] | None:
    """Build the explicit sweep value list for the resist axes; None for the
    level axis (compute_dps_sweep then uses the default level curve)."""
    if axis == "level":
        return None
    if step <= 0:
        step = _DEFAULT_STEP
    return [float(v) for v in range(0, max_v + 1, step)]


def _cache_key(
    champion: str, axis: str, item_ids: list[str], mode: str,
    level: int, max_v: int, step: int,
) -> tuple:
    return (champion, axis, tuple(sorted(item_ids)), mode, level, max_v, step)


def _cache_get(key: tuple, now: float, tag: object) -> dict | None:
    """Return a copy of the live entry under ``key``, or None.

    Live means younger than the TTL and computed from the DS patch ``tag``.
    Only the lookup holds ``_CACHE_LOCK``: the caller serialises and writes
    the reply after it is released, so one slow reader never stalls every
    other /api/ds-sweep request (S144-T-2159).
    """
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and (now - cached[0]) < _CACHE_TTL_S and cached[2] == tag:
            return dict(cached[1])
    return None


def _cache_put(key: tuple, now: float, payload: dict, tag: object) -> None:
    """Store ``payload`` under ``key`` tagged with the DS patch ``tag`` it
    was computed from (S144-Q-236), then bound the cache (RM-1327): drop
    every expired entry, and past ``_CACHE_MAX`` drop the oldest."""
    with _CACHE_LOCK:
        _CACHE[key] = (now, dict(payload), tag)
        for k in [k for k, entry in _CACHE.items()
                  if (now - entry[0]) >= _CACHE_TTL_S]:
            _CACHE.pop(k, None)
        while len(_CACHE) > _CACHE_MAX:
            oldest = min(_CACHE, key=lambda k: _CACHE[k][0])
            _CACHE.pop(oldest, None)


def _compute(
    champion: str, axis: str, item_ids: list[str], mode: str,
    level: int, max_v: int, step: int,
) -> dict:
    """Build the response payload from scratch (no cache)."""
    from agents.daemon_slayer.dps_sweep import compute_dps_sweep

    snapshot = _load_snapshot()
    # Resolve a canonical build when the caller omitted item_ids so a
    # marksman's armor curve actually scales (an itemless body is near-flat).
    used_items: list[str] = list(item_ids)
    if not used_items:
        arch = _resolve_archetype(champion)
        used_items = list(_ARCHETYPE_BUILDS.get(arch, _ARCHETYPE_BUILDS[_FALLBACK_ARCHETYPE]))

    result = compute_dps_sweep(
        snapshot,
        champion,
        item_ids=used_items,
        mode=mode,
        axis=axis,
        axis_values=_axis_values(axis, max_v, step),
        level=level,
    )
    points = [
        {"x": p.x, "dps": round(float(p.weighted_dps), 2), "phase": p.phase}
        for p in result.points
    ]
    if not points:
        return {
            "ok":       False,
            "reason":   "no_points",
            "champion": champion,
            "axis":     axis,
            "mode":     mode,
            "level":    level,
            "item_ids": used_items,
            "points":   [],
            "count":    0,
        }
    return {
        "ok":       True,
        "champion": champion,
        "axis":     axis,
        "mode":     mode,
        "level":    result.level,
        "item_ids": used_items,
        "points":   points,
        "count":    len(points),
    }


def _first(qs: dict, name: str, default: str = "") -> str:
    """Return the first value of query param ``name``, stripped."""
    return (qs.get(name) or [default])[0].strip()


# The fixed 400 bodies: never the caller's value (RM-1255, RM-1327,
# S144-T-2159).
_CHAMPION_REQUIRED = {"ok": False, "error": "champion param required"}
_BAD_CHAMPION = {"ok": False, "error": "unsupported champion"}
_BAD_AXIS = {"ok": False, "error": "unsupported axis",
             "supported": ["armor", "mr", "level"]}
_BAD_MODE = {"ok": False, "error": "unsupported mode",
             "supported": list(_SUPPORTED_MODES)}
_BAD_ITEMS = {"ok": False, "error": "unsupported item_ids",
              "max_items": _MAX_ITEMS}


def _parse_request(qs: dict) -> tuple[tuple | None, dict | None]:
    """Validate the query: ``(params, None)`` or ``(None, fixed 400 body)``.

    ``params`` is ``(champion, axis, mode, item_ids, level, max_v, step)``.
    """
    if "champion" not in qs:
        return None, _CHAMPION_REQUIRED
    champion = _resolve_champion(_first(qs, "champion"))
    if champion is None:
        return None, _BAD_CHAMPION
    if not champion:
        return None, _CHAMPION_REQUIRED
    axis = _AXIS_ALIASES.get(_first(qs, "axis", "armor").lower() or "armor")
    if axis is None:
        return None, _BAD_AXIS
    mode = _first(qs, "mode", "SR").upper() or "SR"
    if mode not in _SUPPORTED_MODES:
        return None, _BAD_MODE
    item_ids = _parse_item_ids(_first(qs, "item_ids"))
    if item_ids is None:
        return None, _BAD_ITEMS
    level = _parse_int(_first(qs, "level"), _DEFAULT_LEVEL, 1, 18)
    max_v = _parse_int(_first(qs, "max"), _DEFAULT_MAX, _MAX_STEP,
                       _MAX_CEILING)
    step = _parse_int(_first(qs, "step"), _DEFAULT_STEP, 1, _MAX_STEP)
    return (champion, axis, mode, item_ids, level, max_v, step), None


def _serve_ds_sweep(h) -> None:
    """GET /api/ds-sweep handler."""
    t0 = time.time()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
        params, refusal = _parse_request(qs)
        if params is None:
            h._send(400, json.dumps(refusal, allow_nan=False).encode("utf-8"),
                    "application/json")
            return
        champion, axis, mode, item_ids, level, max_v, step = params

        # Load the DS snapshot BEFORE the cache lookup (S144-Q-236): a cached
        # answer is served only while the snapshot is still the patch it was
        # computed from. With nothing loadable the route answers its 503.
        try:
            tag = _snapshot_tag(_load_snapshot())
        except Exception as exc:  # noqa: BLE001
            log.warning("api/ds-sweep snapshot: %s", exc)
            h._send(503, json.dumps({
                "ok":    False,
                "error": "DS engine unavailable",
            }, allow_nan=False).encode("utf-8"), "application/json")
            return

        key = _cache_key(champion, axis, item_ids, mode, level, max_v, step)
        now = time.time()
        payload = _cache_get(key, now, tag)
        if payload is not None:
            payload["cached"] = True
            payload["elapsed_ms"] = int((time.time() - t0) * 1000)
            body = json.dumps(payload, allow_nan=False).encode("utf-8")
            h._send(200, body, "application/json")
            return

        try:
            payload = _compute(champion, axis, item_ids, mode,
                               level, max_v, step)
        except ImportError as exc:
            log.warning("api/ds-sweep import: %s", exc)
            h._send(503, json.dumps({
                "ok":    False,
                "error": "DS engine unavailable",
            }, allow_nan=False).encode("utf-8"), "application/json")
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("api/ds-sweep compute: %s", exc)
            h._send(503, json.dumps({
                "ok":    False,
                "error": "DS engine compute failed",
            }, allow_nan=False).encode("utf-8"), "application/json")
            return

        payload["cached"] = False
        payload["elapsed_ms"] = int((time.time() - t0) * 1000)
        # allow_nan=False (S144-R-37): a non-finite engine number raises here
        # and becomes the fixed 500 below, never a 200 whose bare NaN token the
        # browser's JSON.parse rejects. Serialise BEFORE caching, so only a
        # payload that serialised is replayed for the TTL.
        body = json.dumps(payload, allow_nan=False).encode("utf-8")
        _cache_put(key, now, payload, tag)
        h._send(200, body, "application/json")

    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-sweep failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


def _reset_caches() -> None:
    """Test-only: clear the response cache, and the memoized snapshot with
    its build record and gate."""
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _CACHE_LOCK:
        _CACHE.clear()
    with _SNAPSHOT_LOAD_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()


GET_ROUTES = [
    (equals("/api/ds-sweep"), _serve_ds_sweep),
]

POST_ROUTES: list = []
