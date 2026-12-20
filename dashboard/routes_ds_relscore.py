# arch: ds relative-score bar backend | section=dashboard | frozen=no
"""GET /api/ds-relscore - relative-power bar over the DS DPS ranking.

Competitor lift #3 (DEPTH spec docs/_archive/COMPETITOR_LIFT_2026-05-30.md
"Lift 3", Aggregator P relative-score bars). Thin READ-ONLY dashboard wire over
``agents.daemon_slayer.rank.rank_items`` - the carry/DPS-scorer ranker. NO
new compute, NO ENGINE math change, NO schema lift; this route READS the
existing ranker and re-expresses each row's ``delta_dps`` as a percent of
the best row's delta (a relative-power bar, NOT a control surface).

This is the long-HELD competitor lift #3 surface: item 200 deleted the old
DS-top-picks render row, so the relative-score bar needed a NEW home. It
ships as its OWN champ-select panel - the same pattern the 4 item-219 lifts
used (each a NEW route + NEW panel). Unlike /api/ds-knobs (the operator-knob
sibling), this route takes NO operator overrides: it ALWAYS auto-resolves
the enemy resist curve so the bar reads "relative item power for the
auto-resolved fight model" with zero operator input.

Request shape:
  GET /api/ds-relscore?champion=<champ>[&mode=SR][&items=<id,id>][&level=11]

  champion : canonical DDragon id ("Caitlyn", "Jinx"). REQUIRED.
  mode     : SR / ARAM / ARENA / BRAWL (default SR). Drives the per-mode
             item-legality filter + the auto resist curve.
  items    : comma-separated owned-item ids (the build-so-far). Blank
             entries skipped; trinkets + consumables dropped (they hold no
             inventory slot); ranker scores the next slot on top.
  level    : optional int 1..18 (default 11). Clamped.

Response shape:
  {
    "ok":         true,
    "champion":   "Caitlyn",
    "target": {
      "armor": 80.0,    # auto-resolved (mode/level curve, never override)
      "mr":    52.0,
      "level": 11,
      "mode":  "SR"
    },
    "rows": [
      {"item_id":"3031","name":"Infinity Edge","delta_dps":210.4,
       "score_pct":100.0,"gold":3450},
      {"item_id":"3036","name":"Lord Dominik's","delta_dps":168.3,
       "score_pct":80.0,"gold":3000},
      ...
    ],
    "count":      <int>,
    "elapsed_ms": <int>,
    "cached":     <bool>
  }

  score_pct = round(delta_dps / top_delta_dps * 100, 1) where top_delta_dps
  is the MAX positive delta_dps among rows. Rows arrive sorted desc by
  delta (sort_by="delta"), so row 0 is the best and reads 100.0. When the
  top delta is <= 0 (degenerate; itemless build with no positive pick) all
  rows read 0.0.

Failure modes:
  - 400  champion param literally missing OR present-but-blank.
  - 400  mode outside the four above, with a fixed text and the supported list
         (RM-1330); the ranker is not called and nothing is cached.
  - 400  "unknown champion" / "unknown item": an id the patch snapshot does
         not carry, or "too many items": more than ``_MAX_ITEM_PARAMS``
         raw entries (S144-T-680). A fixed text, never the caller's value;
         the ranker is not called, nothing is cached, nothing is logged
         above DEBUG. Ids are checked BEFORE the six-slot count, so junk
         ids are never answered (or cached) as a full build.
  - 200  ok=false reason=no_rows when the ranker returns zero candidates.
  - 200  ok=false reason=build_full when six inventory slots are occupied,
         so there is no next slot to rank. An expected terminal state, NOT
         an error - it is cached like any success (see Don't-redo below).
  - 503  rank_items / DataSnapshot import or compute fails.
  - 500  fixed ``{"ok": false, "error": "ds-relscore failed - see logs"}``
         when the payload holds a non-finite number (an overflowing
         score_pct, a non-finite resolved resist) or a non-JSON value (every
         reply is dumped with ``allow_nan=False``, S144-R-37); such a payload
         is never cached.

  A ranker row whose delta_dps is not finite (NaN / inf) is dropped before
  the bar is built (S144-T-680): ``json.dumps`` would emit a bare ``NaN``
  token that the browser's ``JSON.parse`` rejects, blanking the panel.

5-min TTL in-process cache keyed on (champion, mode, sorted items, level),
bounded at ``_CACHE_MAX`` entries (expired entries dropped on write) and aged
on the monotonic clock (S144-T-3190).
Mirrors routes_ds_knobs cache discipline (minus the operator knobs).

Don't-redo:
  * This route is READ-ONLY - it takes NO target_armor / target_mr / budget
    override. The enemy resist curve is ALWAYS auto-resolved via
    compute_enemy_stats (the same source /api/ds-preview uses in
    champ-select with no live game). The operator-knob variant is the
    separate /api/ds-knobs route.
  * score_pct is a percent of the BEST row's delta_dps (relative power),
    NOT an absolute 0-100 score - row 0 is always 100.0 (or 0.0 when the
    top delta is non-positive).
  * A full six-slot inventory answers 200 / reason=build_full and is NOT
    routed through the 503 branch. It used to be: the engine precondition
    ValueError landed on the catch-all, which logs WARNING and never caches,
    and the browser discards a non-ok response, so a deterministic outcome
    recomputed and re-logged on every poll. Measured 2026-08-02: that single
    line was 765 of 823 WARNINGs (93.0 pct) in one day's log. Do NOT restore
    the 503, and do NOT add a negative cache instead - the terminal answer
    belongs in the normal success cache, whose key already carries the item
    list, so a sold item is a different key and cannot be served stale.
  * The catch-all 503 + WARNING is deliberately kept for GENUINE faults, and
    those are still uncached so recovery is immediate rather than pinned for
    the TTL. Do not widen the demotion to cover it.
  * Trinkets + consumables are dropped from ``items`` before the cache key is
    built (s156, ``NON_INVENTORY_IDS`` in core/daemon_slayer_resolver.py). Callers pass the raw
    Live-Client inventory, which lists them inline with shop items.
  * The DataSnapshot is loaded once per patch + memoized at module scope.
    When ``data/daemon_slayer/current.txt`` names another patch (a DS
    extract re-points it from another process) the snapshot is rebuilt on
    the next request, and the 300 s response cache is keyed by the patch
    the pointer named when the request began, so an extract is served
    without an RC restart (S144-Q-236). While that rebuild fails the old
    snapshot still answers, but the answer is not cached (S144-T-3189).
"""
from __future__ import annotations

import json
import logging
import math
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from core.ds_snapshot_cache import Built, still_current
from core.failed_load_gate import FailedLoadGate
from core.log_scrub import scrub_log
from dashboard._dispatch import equals
from dashboard._errors import send_error

log = logging.getLogger("rc.web_dashboard")

# 5-min response TTL mirrors routes_ds_knobs / routes_cc_conditional_pressure.
_CACHE_TTL_S = 300.0
# Keyed by (patch, champion, mode, items, level): the patch current.txt named
# when the request began (None when it is missing or blank), so an answer
# from another patch is a miss (S144-Q-236).
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# and the key carries the caller's champion, mode and item strings, so
# every distinct request stayed resident for the process lifetime.
_CACHE_MAX = 256

# RM-1330: rank._is_legal_in_mode allows every item for a mode it does not
# know, so an unknown mode ranked map-illegal items under the caller's label
# with ok=true (measured: ZZQ, CLASSIC, URF, KIWI, CHERRY, TFT each differed
# from SR on all 173 champions). Same set as routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# DataSnapshot is immutable per patch - load once per patch + reuse across
# requests. S144-Q-236: the memo records the patch it was built from and is
# rebuilt when current.txt names another one (tools/daemon_slayer_extract.py
# rewrites it from another process). The DS data root is the one
# DataSnapshot.load() defaults to.
_DS_DIR = Path(__file__).resolve().parent.parent / "data" / "daemon_slayer"
_SNAPSHOT = None
_SNAPSHOT_BUILT: Built = None
_SNAPSHOT_LOCK = threading.Lock()
# Backs off a failing REBUILD (RM-443 shape); a first load is never gated.
_SNAPSHOT_GATE = FailedLoadGate()
# What a rebuild of a patch directory caught mid-extract can raise:
# SnapshotNotFound is a FileNotFoundError, a torn JSON file a ValueError, a
# wrong shape inside the canonicalizers a LookupError / TypeError.
_REBUILD_ERRORS = (OSError, ValueError, LookupError, TypeError,
                   AttributeError, RecursionError)

# S144-T-680: the raw ``items`` list is capped before it reaches the cache
# key. A Live Client inventory is at most seven rows (six slots plus the
# trinket) and the panel sends nothing else, so 16 leaves room for
# consumable rows while refusing an unbounded list.
_MAX_ITEM_PARAMS = 16

_DEFAULT_LEVEL = 11
_DEFAULT_TOP_N = 12

# The DS engine ranks the NEXT of six inventory slots, so a build holding six
# of them has no slot left to score. Mirrors the engine-side precondition
# (the ``len(current_ids) >= slot_count`` check in
# agents.daemon_slayer.onhit_dps.rank_items_by_onhit and its per-scorer twins).
_INVENTORY_SLOTS = 6


class _ClientError(Exception):
    """A caller mistake answered 400 with ``public`` - a FIXED text that
    never carries the caller's value (S144-T-680)."""

    def __init__(self, public: str) -> None:
        super().__init__(public)
        self.public = public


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


def _get_snapshot():
    """Lazy-load + memoize the DS DataSnapshot (current.txt patch).

    A snapshot this loader built from another patch than current.txt names
    now is rebuilt (S144-Q-236). While a rebuild fails the loaded snapshot
    is served, the first failure of a streak is logged and the gate backs
    off further attempts; an unreadable or blank pointer, or a snapshot
    assigned to ``_SNAPSHOT`` from outside, is served as loaded. With
    nothing loaded a failed load raises, as before (the route's 503).
    """
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _SNAPSHOT_LOCK:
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
                    log.warning("api/ds-relscore: DS snapshot rebuild failed"
                                " (%s: %s) - serving patch %s",
                                type(exc).__name__, scrub_log(str(exc)),
                                getattr(loaded, "patch", "?"))
                return loaded
        _SNAPSHOT_GATE.record_success()
        _SNAPSHOT = snap
        _SNAPSHOT_BUILT = (snap.patch, snap)
        return snap


def _parse_item_list(raw: str) -> list[str]:
    """Split a comma-separated item-id list, strip blanks."""
    if not raw:
        return []
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if s:
            out.append(s)
    return out


def _drop_non_inventory(items: list[str]) -> list[str]:
    """Drop trinkets + consumables, which occupy no inventory slot.

    The caller feeds the raw Live-Client inventory, which serializes the
    trinket and consumable rows inline with shop items (see
    dashboard/_liveclient.py owned_item_ids, which applies no filter). Left
    unfiltered they inflate the count past the six rankable slots, so a build
    of five items plus a ward trinket read as full and the panel went dark in
    the slot where last-item advice matters most. This is the s156 defect
    documented at ``NON_INVENTORY_IDS`` in core/daemon_slayer_resolver.py; reuse that canonical
    id set rather than forking a second copy of it.
    """
    from core.daemon_slayer_resolver import NON_INVENTORY_IDS

    return [i for i in items if i not in NON_INVENTORY_IDS]


def _parse_level(raw: str) -> int:
    """Parse the champion level; clamp [1, 18]; fall to default."""
    if not raw:
        return _DEFAULT_LEVEL
    try:
        lv = int(float(raw))
    except (TypeError, ValueError, OverflowError):
        return _DEFAULT_LEVEL
    return max(1, min(18, lv))


def _check_ids(snapshot, champion: str, items: list[str]) -> None:
    """Raise ``_ClientError`` for an id the patch snapshot does not carry.

    Before S144-T-680 an unknown id reached ``DataSnapshot.champion`` /
    ``.item``, raised ``KeyError`` and landed on the 503 catch-all: a WARNING
    carrying the caller's value, uncached, so it re-ran and re-logged on
    every poll and read as an engine fault.
    """
    if champion not in snapshot.champions:
        raise _ClientError("unknown champion")
    for item_id in items:
        if item_id not in snapshot.items:
            raise _ClientError("unknown item")


def _finite(value) -> bool:
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError, OverflowError):
        return False


def _cache_key(champion, mode, items, level) -> tuple:
    return (champion, mode, tuple(sorted(items)), level)


def _resolve_target(mode, level) -> dict:
    """Auto-resolve target_armor / target_mr from the mode/level curve.

    NO operator overrides - this is the read-only relative-power view, so
    the resist curve is always the s170 mode/level enemy-stat curve (the
    same source /api/ds-preview uses for champ-select with no live game).
    """
    from coach_integration.enemy_stats import compute_enemy_stats

    es = compute_enemy_stats(mode.lower(), level=float(level))
    return {
        "armor": round(float(es.armor), 1),
        "mr":    round(float(es.mr), 1),
        "level": level,
        "mode":  mode,
    }


def _compute(champion, mode, items, level) -> dict:
    """Build the response payload from scratch (no cache)."""
    from agents.daemon_slayer.rank import rank_items

    snapshot = _get_snapshot()
    _check_ids(snapshot, champion, items)
    target = _resolve_target(mode, level)

    # A full inventory is an EXPECTED terminal answer, not an engine fault.
    # Answering it here keeps the ranker's precondition ValueError off the
    # error path, so it flows through the normal success cache below and the
    # 300 s TTL actually applies. Safe against a mid-TTL sell: the cache key
    # carries this same filtered item list, so a changed inventory is a
    # different key and this answer can never be served as live advice.
    if len(items) >= _INVENTORY_SLOTS:
        return {
            "ok":       False,
            "reason":   "build_full",
            "champion": champion,
            "target":   target,
            "rows":     [],
            "count":    0,
        }

    result = rank_items(
        snapshot,
        champion_id=champion,
        level=level,
        current_item_ids=items,
        mode=mode,
        target_armor=target["armor"],
        target_mr=target["mr"],
        budget=None,
        top_n=_DEFAULT_TOP_N,
        sort_by="delta",
    )
    # S144-T-680: a non-finite delta would reach json.dumps as a bare NaN /
    # Infinity token, which JSON.parse rejects - drop the row instead.
    ranked = [r for r in result.ranked if _finite(r.delta_dps)]
    if not ranked:
        return {
            "ok":       False,
            "reason":   "no_rows",
            "champion": champion,
            "target":   target,
            "rows":     [],
            "count":    0,
        }

    # Relative bar: each row's delta as a percent of the BEST row's delta.
    # Rows arrive sorted desc by delta, but the max is taken explicitly so
    # the bar never depends on the ranker's order. Guard a non-positive top
    # delta (degenerate itemless build) -> all rows 0.0.
    top_delta = max(float(r.delta_dps) for r in ranked)
    rows = []
    for r in ranked:
        delta = round(float(r.delta_dps), 1)
        if top_delta > 0.0:
            score_pct = round(float(r.delta_dps) / top_delta * 100.0, 1)
        else:
            score_pct = 0.0
        rows.append({
            "item_id":   r.item_id,
            "name":      r.item_name,
            "delta_dps": delta,
            "score_pct": score_pct,
            "gold":      int(r.gold),
        })
    return {
        "ok":       True,
        "champion": champion,
        "target":   target,
        "rows":     rows,
        "count":    len(rows),
    }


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


def _cache_get(key: tuple, now: float) -> dict | None:
    """Return a copy of the live entry for ``key``, or None."""
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit is None or (now - hit[0]) >= _CACHE_TTL_S:
            return None
        return dict(hit[1])


def _reply(h: object, status: int, payload: dict) -> None:
    """Send ``payload`` as strict JSON; a client that has gone is not an error.

    An ``OSError`` from the socket ends the request: a second reply cannot
    reach the client either (S144-T-3191).
    """
    body = _dumps(payload)
    try:
        h._send(status, body, "application/json")
    except OSError as exc:
        log.debug("api/ds-relscore: client gone: %s", type(exc).__name__)


def _refuse(h: object, public: str, **fields: object) -> None:
    """Answer 400 with a fixed text, never the caller's value (RM-1330).

    DEBUG only, since a caller's mistake is not a fault worth a WARNING on
    every poll (S144-T-680).
    """
    log.debug("api/ds-relscore rejected: %s", public)
    _reply(h, 400, {"ok": False, "error": public, **fields})


def _compute_cacheable(args: tuple, patch: str | None) -> tuple[dict, bool]:
    """Return the payload, and whether it may be cached under ``patch``.

    While a rebuild for a new patch fails, ``_get_snapshot`` serves the old
    snapshot. That answer is sent but not cached: ``patch`` already names the
    new one, so it would outlive the rebuild (S144-T-3189). A snapshot that
    names no patch (one assigned from outside) is cached as before.
    """
    served = getattr(_get_snapshot(), "patch", None)
    payload = _compute(*args)
    return payload, patch is None or served is None or served == patch


def _answer(h: object, args: tuple, t0: float) -> None:
    """Serve validated ``(champion, mode, items, level)`` args."""
    # The patch is read BEFORE the compute: an answer whose computation
    # straddles a flip is keyed by the older patch and misses afterwards.
    patch = _cache_patch()
    key = (patch, *_cache_key(*args))
    now = time.monotonic()
    payload = _cache_get(key, now)
    cached = payload is not None
    if payload is None:
        try:
            payload, cacheable = _compute_cacheable(args, patch)
        except _ClientError as exc:
            _refuse(h, exc.public)
            return
        except Exception as exc:  # noqa: BLE001
            missing = isinstance(exc, ImportError)
            log.warning("api/ds-relscore %s: %s: %s",
                        "import" if missing else "compute",
                        type(exc).__name__, exc)
            _reply(h, 503, {"ok": False,
                            "error": ("DS engine unavailable" if missing
                                      else "DS engine compute failed")})
            return
        # S144-R-37: only a payload that serialises is cached. An overflowing
        # score_pct (a subnormal top delta) or a non-finite resolved resist
        # raises here, into the outer guard's fixed 500, and is never
        # replayed for the TTL.
        _dumps(payload)
        if cacheable:
            _cache_put(key, now, payload)
    payload["cached"] = cached
    payload["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    # Sent with no lock held: one slow client must not block the others
    # (S144-T-3164).
    _reply(h, 200, payload)


def _serve_ds_relscore(h) -> None:
    """GET /api/ds-relscore handler."""
    t0 = time.monotonic()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
        champion = (qs.get("champion") or [""])[0].strip()
        mode_raw = (qs.get("mode") or ["SR"])[0].strip()
        # S144-T-3192: ASCII before folding - str.upper() maps the long s
        # U+017F to "S", so a non-ASCII "<long s>r" used to pass as SR.
        mode = (mode_raw.upper() or "SR") if mode_raw.isascii() else ""
        raw_items = _parse_item_list((qs.get("items") or [""])[0].strip())
        if not champion:
            _refuse(h, "champion param required")
        elif mode not in _SUPPORTED_MODES:
            _refuse(h, "unsupported mode", supported=list(_SUPPORTED_MODES))
        elif len(raw_items) > _MAX_ITEM_PARAMS:
            _refuse(h, "too many items")
        else:
            level = _parse_level((qs.get("level") or [""])[0].strip())
            _answer(h, (champion, mode, _drop_non_inventory(raw_items),
                        level), t0)
    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-relscore failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


def _dumps(body: dict) -> bytes:
    """Encode a reply strictly (S144-R-37): ``allow_nan=False``, so a
    non-finite number raises ValueError instead of emitting a bare
    ``NaN`` / ``Infinity`` token that the browser's JSON.parse rejects.
    Finite bodies encode byte-identically to the permissive default."""
    return json.dumps(body, allow_nan=False).encode("utf-8")


def _reset_caches() -> None:
    """Test-only: clear the response cache, the memoized snapshot, its
    build record and its rebuild gate."""
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _CACHE_LOCK:
        _CACHE.clear()
    with _SNAPSHOT_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()


GET_ROUTES = [
    (equals("/api/ds-relscore"), _serve_ds_relscore),
]

POST_ROUTES: list = []
