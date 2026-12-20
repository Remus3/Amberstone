"""GET /api/ds-statcheck - statcheck stat-sandbox panel (competitor lift #5).

A "stat sandbox" for the LOCKED champion: the operator edits the TARGET stats
(enemy armor / MR / max HP / bonus HP) and the level, and the panel shows the
resolved CHAMPION stat block (AD / attack speed / crit / AP / HP / armor / MR
from the build) plus the engine DPS number computed against that what-if target.
This is the in-process sibling of ``routes_ds_knobs`` / ``routes_ds_sweep`` /
``routes_ds_combo``: it READS the existing engine math (no ENGINE_VERSION bump,
no DS :8860 restart) and serves on the same :8888 dashboard.

It wraps ``agents.daemon_slayer.dps.compute_dps`` for the champ's current build
(the item list passed by the panel; itemless if none) at the operator-set target
stats.  ``compute_dps`` accepts the champion NAME/slug string as ``champion_id``
and resolves it internally via ``build_champion`` (the sibling routes pass the
name straight through; ``DataSnapshot`` has no separate id-resolution method - it
exposes ``champion`` / ``champions`` only).  A blank target stat (armor / MR)
resolves to the auto enemy-stat curve via
``coach_integration.enemy_stats.compute_enemy_stats`` and the source ("auto" vs
"override") is echoed per stat, mirroring ``routes_ds_knobs._resolve_knobs``.

What DpsResult exposes (verified live against agents/daemon_slayer/dps.py - the
resolved champion stat block lives in ``DpsResult.stats`` as a dict, NOT as
top-level attributes; there is NO ``ttk_seconds`` field on DpsResult):
  * ``weighted_dps``       -> the headline DPS number (selected phase, weighted)
  * ``stats``              -> resolved champ stat dict (ad / ap / as / crit / hp
                              / mp / armor / mr / attackrange / ms / ...)
  * ``avg_attack_dmg``     -> per-hit avg post-armor + mode (vs the what-if target)
  * ``raw_attack_dps``     -> AD * AS * crit avg, no scenario / no resists
  * ``per_attack_on_hit_damage`` -> amortized on-hit proc damage per AA
  * ``mode_multiplier``    -> aramDamageDealt or 1.0
  * ``phase`` / ``phase_dps``    -> auto-selected rotation phase + all 3 phases
  * ``champion_name``      -> canonical resolved name (echoed back as champion)

v1 honest contract: the CHAMPION-side stats (AD / attack speed / crit / AP) are
DISPLAYED read-only - they are the resolved stat block from the build, not
editable.  Making them editable would require an engine stat-injection argument
that ``compute_dps`` does not expose, so champion-stat editing is out of scope
for v1.  The sandbox knobs are the TARGET (enemy) stats only.

Patch flips (S144-Q-236): the memoized DS snapshot is rebuilt when
``data/daemon_slayer/current.txt`` names another patch, and the 300 s response
cache is keyed by the patch the pointer named when the request began, so a DS
extract is served without an RC restart. While that rebuild fails the old
snapshot still answers, but the answer is not cached (S144-T-3193).

Input shape (S144-T-2200, S144-T-2202, S144-T-2203): ``champion`` must be
1-32 ASCII letters / digits (every DS champion key is; anything else is the
same "unknown champion" reply without an engine call), ``items`` at most
``_MAX_ITEMS`` ids of 1-8 ASCII digits (the routes_ds_sweep shape), and the
target overrides are clamped to [0, ``_RESIST_MAX``] (armor / MR, the
routes_ds_knobs bound) and [0, ``_HP_MAX``] (max / bonus HP).

Fail-soft contract mirrors the sibling routes:
  * 400 when ``champion`` missing/blank
  * 400 fixed ``"unsupported mode"`` plus the supported list when ``mode``
        is not one of ``_SUPPORTED_MODES`` (blank or absent = SR; the
        caller's value is never echoed, S144-R-32 (b2), the RM-1330 shape)
  * 400 fixed ``"unsupported items"`` plus ``max_items`` when ``items``
        holds a token that is not an item id or more than ``_MAX_ITEMS``
  * 200 ok=false "unknown champion" when the champ name does not resolve
        (compute_dps raises KeyError "Unknown champion id" inside the engine)
  * 200 ok=false "unknown item" when a well-formed item id is not in the
        snapshot (S144-T-2199: the engine raises the same KeyError, which
        used to read "unknown champion")
  * 503 when the engine import/compute throws an unexpected error, a KeyError
        / ValueError on a champion the snapshot carries included (S144-T-3194)
  * 500 fixed ``{"ok": false, "error": "internal error"}`` when the payload
        holds a non-finite number or a non-JSON value (every reply is dumped
        with ``allow_nan=False``, S144-R-37); such a payload is never cached
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse

from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate
from core.log_scrub import scrub_log

log = logging.getLogger("rc.web_dashboard")

# ----------------------------------------------------------------------------
# lazy engine handles (memoized; populated on first successful import)
# ----------------------------------------------------------------------------
# S144-Q-236: the snapshot memo records the patch it was built from and is
# rebuilt when current.txt names another one (tools/daemon_slayer_extract.py
# rewrites it from another process), so an extract is served without an RC
# restart. The DS data root is the one DataSnapshot.load() defaults to.
_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_SNAPSHOT: Any = None
_SNAPSHOT_BUILT: Built = None
_SNAPSHOT_LOCK = threading.Lock()
# Backs off a failing REBUILD (RM-443 shape); a first load is never gated.
_SNAPSHOT_GATE = FailedLoadGate()
# What a rebuild of a patch directory caught mid-extract can raise:
# SnapshotNotFound is a FileNotFoundError, a torn JSON file a ValueError, a
# wrong shape inside the canonicalizers a LookupError / TypeError.
_REBUILD_ERRORS = (OSError, ValueError, LookupError, TypeError,
                   AttributeError, RecursionError)
_DPS_FN: Callable[..., Any] | None = None

# Keyed by (patch, request fields): the patch current.txt named when the
# request began (None when it is missing or blank), so an answer from
# another patch is a miss (S144-Q-236).
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_TTL_S = 300.0
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion and mode strings plus four caller
# floats, so every distinct request stayed resident for the process lifetime.
_CACHE_MAX = 256

# S144-R-32 (b2): ``mode`` was any caller string - it reached the cache key,
# compute_enemy_stats, the engine and the reply's ``inputs.mode``. Same list
# as the RM-1330 sibling DS routes (routes_ds_knobs, routes_ds_combo, ...).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

_DEFAULT_LEVEL = 11
_MIN_LEVEL = 1
_MAX_LEVEL = 18

# S144-T-2202: every DS champion key is 1-12 ASCII letters / digits (173 of
# 173, measured 2026-12-04), the routes_ds_sweep shape. Anything else (an
# apostrophe, a 64 KB token, Arabic-Indic digits) can never resolve, so it
# gets the engine-miss reply without reaching the engine, the cache key or a
# log line.
_CHAMPION_RE = re.compile(r"[A-Za-z0-9]{1,32}", re.ASCII)
# S144-T-2200: an item id is 1-8 ASCII digits (699 of 699 snapshot keys) and
# a build holds at most six. Eight copies of one item came back ok:true, and
# any token list was echoed in ``inputs.items`` and kept in the cache key.
_ITEM_ID_RE = re.compile(r"[0-9]{1,8}", re.ASCII)
_MAX_ITEMS = 6
# S144-T-2203: target overrides are clamped. Measured before: Vayne with
# Blade of the Ruined King at target_hp=1e308 answered the fixed 500 (the
# DPS came back inf), and target_armor=-1e300 was computed and echoed.
_RESIST_MAX = 1000.0
_HP_MAX = 100000.0

_UNKNOWN_CHAMPION = {"ok": False, "error": "unknown champion",
                     "detail": "engine lookup failed - see logs"}
_UNKNOWN_ITEM = {"ok": False, "error": "unknown item",
                 "detail": "engine lookup failed - see logs"}
_BAD_ITEMS = {"ok": False, "error": "unsupported items",
              "max_items": _MAX_ITEMS}
# S144-T-2204: what a failed enemy-stat curve can raise. Anything else is a
# bug and reaches the route's outer guard (logged, fixed 500).
_CURVE_ERRORS = (ImportError, LookupError, ValueError, TypeError,
                 AttributeError, ArithmeticError)


def _reset_caches() -> None:
    """Test hook - clear memoized engine handles, the snapshot's build
    record and rebuild gate, and the response cache."""
    global _SNAPSHOT, _SNAPSHOT_BUILT, _DPS_FN
    with _SNAPSHOT_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()
        _DPS_FN = None
    with _CACHE_LOCK:
        _CACHE.clear()


def _read_ds_patch() -> str:
    """The patch current.txt names, read the way DataSnapshot.load reads it."""
    return (_DS_DIR / "current.txt").read_text(encoding="utf-8").strip()


def _cache_patch() -> str | None:
    """The response-cache key's patch: what current.txt names now, or None
    when the pointer cannot be read or is blank (answers cached then are
    keyed None and miss once a patch is named)."""
    try:
        return _read_ds_patch() or None
    except (OSError, ValueError):
        return None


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


def _load_engine() -> tuple[Any, Callable[..., Any]]:
    """Import + memoize the DS engine handles.  Raises on failure (-> 503).

    A snapshot this loader built from another patch than current.txt names
    now is rebuilt (S144-Q-236). While a rebuild fails the loaded snapshot
    is served, the first failure of a streak is logged and the gate backs
    off further attempts; an unreadable or blank pointer, or a snapshot
    assigned to ``_SNAPSHOT`` from outside, is served as loaded. With
    nothing loaded a failed load raises, as before (the route's 503).
    """
    global _SNAPSHOT, _SNAPSHOT_BUILT, _DPS_FN
    with _SNAPSHOT_LOCK:
        if _DPS_FN is None:
            from agents.daemon_slayer.dps import compute_dps

            _DPS_FN = compute_dps
        loaded = _SNAPSHOT
        if still_current(loaded, _SNAPSHOT_BUILT, _read_ds_patch):
            return loaded, _DPS_FN
        from agents.daemon_slayer.data_loader import DataSnapshot

        if loaded is None:
            snap = DataSnapshot.load(data_root=_DS_DIR)
        else:
            if not _SNAPSHOT_GATE.should_attempt():
                return loaded, _DPS_FN
            try:
                snap = DataSnapshot.load(data_root=_DS_DIR)
            except _REBUILD_ERRORS as exc:
                if _SNAPSHOT_GATE.record_failure():
                    log.warning("api/ds-statcheck: DS snapshot rebuild failed"
                                " (%s: %s) - serving patch %s",
                                type(exc).__name__, scrub_log(str(exc)),
                                getattr(loaded, "patch", "?"))
                return loaded, _DPS_FN
        _SNAPSHOT_GATE.record_success()
        _SNAPSHOT = snap
        _SNAPSHOT_BUILT = (snap.patch, snap)
        return snap, _DPS_FN


def _first(qs: dict, key: str) -> str:
    v = qs.get(key)
    if not v:
        return ""
    return (v[0] or "").strip()


def _as_float(raw: str) -> float | None:
    """Parse an optional float; None on blank / garbage / non-finite.

    Non-finite values (nan / inf) are rejected: nan poisons the cache key
    (nan != nan -> every request recomputes + inserts a fresh entry) and
    both serialize to non-standard JSON (NaN / Infinity) that browser
    JSON.parse rejects.
    """
    if raw == "":
        return None
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _as_int(raw: str) -> int | None:
    """Parse an optional int; None on blank / garbage / non-finite.

    OverflowError covers int(float('inf')) which previously escaped the
    handler entirely (no outer try) and dropped the connection.
    """
    if raw == "":
        return None
    try:
        return int(float(raw))
    except (TypeError, ValueError, OverflowError):
        return None


def _clamp_level(raw: str) -> int:
    """Parse the champion level; clamp [1, 18]; fall to default 11.

    Mirrors routes_ds_knobs._parse_level. The engine's clamp_level RAISES
    ValueError on out-of-range input (``clamp_level`` in agents/daemon_slayer/stats.py),
    which the unknown-champion (KeyError, ValueError) handler would then
    mislabel as "unknown champion" - clamp before the engine sees it.
    """
    n = _as_int(raw)
    if n is None:
        return _DEFAULT_LEVEL
    return max(_MIN_LEVEL, min(_MAX_LEVEL, n))


def _parse_items(raw: str) -> tuple[str, ...] | None:
    """Parse a comma-separated item-id list; None when any token is bad or there are too many."""
    # S144-T-2200: blank tokens are skipped; the walk stops at the seventh id,
    # so a 3000-token list is refused without reading the rest.
    out: list[str] = []
    for chunk in (raw or "").split(","):
        s = chunk.strip()
        if not s:
            continue
        if len(out) >= _MAX_ITEMS or not _ITEM_ID_RE.fullmatch(s):
            return None
        out.append(s)
    return tuple(out)


def _clamp(v: float | None, hi: float) -> float | None:
    """Clamp an optional override into [0, hi]; None stays None."""
    return None if v is None else min(hi, max(0.0, v))


def _has_unknown_item(snap: object, items: tuple[str, ...]) -> bool:
    """Return True when the snapshot does not carry one of ``items``."""
    # S144-T-2199: the engine raises the same KeyError for an unknown item as
    # for an unknown champion, so the miss is found here, before the compute.
    lookup = getattr(snap, "item", None)
    if not callable(lookup):
        return False
    for item_id in items:
        try:
            lookup(item_id)
        except KeyError:
            return True
    return False


def _has_champion(snap: object, champion: str) -> bool:
    """Return True when the snapshot is known to carry ``champion``."""
    # S144-T-3194: the engine raises KeyError / ValueError for its own faults
    # too, so a miss is only a miss when the snapshot lacks the champion.
    champions = getattr(snap, "champions", None)
    return isinstance(champions, dict) and champion in champions


def _cacheable(snap: object, patch: str | None, targets: dict) -> bool:
    """Return True when an answer may be cached under ``patch``."""
    # S144-T-3193: while a rebuild for a new patch fails, the old snapshot
    # answers but ``patch`` names the new one, so a cached answer would outlive
    # the rebuild. A snapshot that names no patch was assigned from outside.
    served = getattr(snap, "patch", None)
    if patch is not None and served is not None and served != patch:
        return False
    # S144-T-3195: a "default" target is the 0.0 of a failed enemy-stat curve.
    return (targets["armor_source"] != "default"
            and targets["mr_source"] != "default")


def _curve_value(es: object, name: str) -> float | None:
    """Read one finite enemy-curve stat; None when absent or not a finite number."""
    try:
        v = float(getattr(es, name))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return v if math.isfinite(v) else None


def _resolve_targets(
    mode: str,
    level: int,
    armor: float | None,
    mr: float | None,
) -> dict:
    """Resolve blank armor/MR to the auto enemy-stat curve.  Echo the source."""
    # S144-T-2204: a failed curve was swallowed unlogged and its 0.0 fallback
    # read "auto" (the panel showed "0 (auto)"). It is logged now and the
    # fallback reads "default"; a non-finite curve value is a fallback too.
    armor_source = "override" if armor is not None else "auto"
    mr_source = "override" if mr is not None else "auto"
    if armor is None or mr is None:
        es: object = None
        try:
            from coach_integration.enemy_stats import compute_enemy_stats

            es = compute_enemy_stats(mode.lower(), level=float(level))
        except _CURVE_ERRORS as exc:
            log.warning("api/ds-statcheck: enemy-stat curve unavailable"
                        " (%s: %s) - blank targets default to 0",
                        type(exc).__name__, scrub_log(str(exc)))
        if armor is None:
            armor = _curve_value(es, "armor")
            if armor is None:
                armor, armor_source = 0.0, "default"
        if mr is None:
            mr = _curve_value(es, "mr")
            if mr is None:
                mr, mr_source = 0.0, "default"
    return {
        "armor": armor,
        "mr": mr,
        "armor_source": armor_source,
        "mr_source": mr_source,
    }


def _shape_stats(res: Any) -> dict:
    """Normalize the resolved DpsResult champion stat block into JSON-safe rows.

    Reads ``DpsResult.stats`` (the resolved stat dict) for the champion-side
    numbers plus the top-level mitigation/damage fields the engine surfaces.
    Does NOT invent fields - every key is verified against the dps.py source.
    """
    sd = getattr(res, "stats", {}) or {}

    def _sf(name: str) -> float | None:
        v = sd.get(name)
        try:
            return None if v is None else round(float(v), 2)
        except (TypeError, ValueError):
            return None

    def _tf(name: str) -> float | None:
        v = getattr(res, name, None)
        try:
            return None if v is None else round(float(v), 2)
        except (TypeError, ValueError):
            return None

    return {
        # champion-side resolved stat block (from DpsResult.stats dict)
        "ad": _sf("ad"),
        "ap": _sf("ap"),
        "attack_speed": _sf("as"),
        "crit_chance": _sf("crit"),
        "hp": _sf("hp"),
        "mp": _sf("mp"),
        "armor": _sf("armor"),
        "mr": _sf("mr"),
        # top-level damage breakdown (against the what-if target)
        "avg_attack_dmg": _tf("avg_attack_dmg"),
        "raw_attack_dps": _tf("raw_attack_dps"),
        "per_attack_on_hit_damage": _tf("per_attack_on_hit_damage"),
        "mode_multiplier": _tf("mode_multiplier"),
    }


def _serve_ds_statcheck(handler: Any) -> None:
    t0 = time.perf_counter()
    try:
        parsed = urlparse(handler.path)
        qs = parse_qs(parsed.query)
        champion = _first(qs, "champion")
        if not champion:
            _send(handler, 400, {"ok": False, "error": "champion required"})
            return

        # S144-T-3197: ASCII before folding - str.upper() maps the long s
        # U+017F to "S", so a non-ASCII "<long s>r" used to pass as SR.
        mode_raw = _first(qs, "mode")
        mode = (mode_raw.upper() or "SR") if mode_raw.isascii() else ""
        if mode not in _SUPPORTED_MODES:
            # RM-1330 shape: a fixed line, never the caller's value; the
            # engine is not called and nothing is cached.
            _send(handler, 400, {
                "ok": False,
                "error": "unsupported mode",
                "supported": list(_SUPPORTED_MODES),
            })
            return
        if not _CHAMPION_RE.fullmatch(champion):
            _send(handler, 200, _UNKNOWN_CHAMPION)
            return
        items = _parse_items(_first(qs, "items"))
        if items is None:
            _send(handler, 400, _BAD_ITEMS)
            return
        level = _clamp_level(_first(qs, "level"))
        armor = _clamp(_as_float(_first(qs, "target_armor")), _RESIST_MAX)
        mr = _clamp(_as_float(_first(qs, "target_mr")), _RESIST_MAX)
        hp = _clamp(_as_float(_first(qs, "target_hp")), _HP_MAX)
        bonus_hp = _clamp(_as_float(_first(qs, "target_bonus_hp")), _HP_MAX)

        # The patch is read BEFORE the compute: an answer whose computation
        # straddles a flip is keyed by the older patch and misses afterwards.
        # S144-T-2201: the champion is keyed as given - the engine lookup is
        # case-sensitive, so a cached "Ahri" answer was served to "ahri",
        # which cold is an engine miss.
        patch = _cache_patch()
        ckey = (
            patch,
            champion,
            mode,
            tuple(sorted(items)),
            armor,
            mr,
            hp,
            bonus_hp,
            level,
        )
        now = time.monotonic()
        with _CACHE_LOCK:
            hit = _CACHE.get(ckey)
        if hit is not None and (now - hit[0]) < _CACHE_TTL_S:
            payload = dict(hit[1])
            payload["cached"] = True
            payload["elapsed_ms"] = round((time.perf_counter() - t0) * 1000.0, 2)
            _send(handler, 200, payload)
            return

        try:
            snap, dps_fn = _load_engine()
        except Exception as exc:  # pragma: no cover - import guard  # noqa: BLE001
            log.warning("api/ds-statcheck engine load: %s: %s",
                        type(exc).__name__, scrub_log(str(exc)))
            _send(handler, 503, {"ok": False, "error": "DS engine unavailable"})
            return

        if _has_unknown_item(snap, items):
            _send(handler, 200, _UNKNOWN_ITEM)
            return
        targets = _resolve_targets(mode, level, armor, mr)
        try:
            res = dps_fn(
                snap,
                champion_id=champion,
                level=level,
                item_ids=items,
                mode=mode,
                target_armor=targets["armor"],
                target_mr=targets["mr"],
                target_max_hp=(hp if hp is not None else 0.0),
                target_bonus_hp=(bonus_hp if bonus_hp is not None else 0.0),
            )
        except Exception as exc:  # noqa: BLE001
            if (not isinstance(exc, (KeyError, ValueError))
                    or _has_champion(snap, champion)):
                log.warning("api/ds-statcheck compute: %s: %s",
                            type(exc).__name__, scrub_log(str(exc)))
                _send(handler, 503,
                      {"ok": False, "error": "DS engine compute failed"})
                return
            # unknown champion name (engine lookup miss) - fail soft, not 503.
            # RM-835: `detail` was str(exc)[:120] and nothing was logged; it
            # is a fixed line now and the cause goes to the log, scrubbed.
            # RM-1370: `error` interpolated, and a `champion` field echoed,
            # the raw unclipped query value. Both are gone: the error is a
            # fixed line, and there is no resolved name to give on a miss
            # (the panel reads only `ok` here).
            log.info("api/ds-statcheck lookup miss: %s: %s",
                     type(exc).__name__, scrub_log(str(exc)))
            _send(handler, 200, _UNKNOWN_CHAMPION)
            return

        stats = _shape_stats(res)
        weighted = getattr(res, "weighted_dps", None)
        payload = {
            "ok": True,
            "champion": getattr(res, "champion_name", champion) or champion,
            "inputs": {
                "target_armor": targets["armor"],
                "target_mr": targets["mr"],
                "target_hp": (hp if hp is not None else 0.0),
                "target_bonus_hp": (bonus_hp if bonus_hp is not None else 0.0),
                "level": level,
                "mode": mode,
                "items": list(items),
                "armor_source": targets["armor_source"],
                "mr_source": targets["mr_source"],
            },
            "stats": stats,
            "dps": (None if weighted is None else round(float(weighted), 2)),
            "phase": getattr(res, "phase", None),
            "count": sum(1 for v in stats.values() if v is not None),
            "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2),
            "cached": False,
        }

        # S144-R-37: serialise BEFORE caching. A non-finite engine number
        # (round(inf, 2) is inf) or a non-JSON field raises here, into the
        # outer guard's fixed 500, and is never cached - a strict dump at the
        # send alone would have replayed that 500 on every hit for the TTL.
        raw = _dumps(payload)
        if _cacheable(snap, patch, targets):
            _cache_put(ckey, now, payload)
        _send_raw(handler, 200, raw)
    except Exception as exc:  # noqa: BLE001
        # Outer guard mirrors the sibling routes: a handler exception must
        # never escape into the HTTP server (pre-fix an OverflowError from
        # a non-finite query param dropped the connection with no response).
        log.warning("api/ds-statcheck: %s: %s",
                    type(exc).__name__, scrub_log(str(exc)))
        try:
            _send(handler, 500, {"ok": False, "error": "internal error"})
        except Exception:  # noqa: BLE001
            pass


def _dumps(body: dict) -> bytes:
    """Encode a reply strictly (S144-R-37): ``allow_nan=False``, so a
    non-finite number raises ValueError instead of emitting a bare
    ``NaN`` / ``Infinity`` token that the browser's JSON.parse rejects.
    It runs before any status line is sent, so the raise lands in the
    route's outer guard and becomes its fixed 500."""
    return json.dumps(body, allow_nan=False).encode("utf-8")


def _send(handler: Any, code: int, body: dict) -> None:
    _send_raw(handler, code, _dumps(body))


def _send_raw(handler: Any, code: int, raw: bytes) -> None:
    # S144-T-3196: an OSError here is a client that has gone. end_headers()
    # flushes to the socket, so it can raise too; a second reply cannot reach
    # the client either, so the request ends here.
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    try:
        handler.end_headers()
        handler.wfile.write(raw)
    except OSError as exc:
        log.debug("api/ds-statcheck: client gone: %s", type(exc).__name__)


def _equals(path: str) -> Callable[[str], bool]:
    def _m(p: str) -> bool:
        return urlparse(p).path == path

    return _m


GET_ROUTES = [(_equals("/api/ds-statcheck"), _serve_ds_statcheck)]
POST_ROUTES: list = []
