# arch: ds-engine-knobs control panel backend | section=dashboard | frozen=no
"""GET /api/ds-knobs - re-rank DS items for an operator-chosen fight model.

Competitor lift #1 (DEPTH spec docs/_archive/COMPETITOR_LIFT_2026-05-30.md
"Lift 1", lolsolved.gg engine-knobs UX). Thin dashboard wire over
``agents.daemon_slayer.rank.rank_items`` - the carry/DPS-scorer ranker that
already accepts ``target_armor`` / ``target_mr`` / ``budget`` as first-class
args. NO new compute, NO ENGINE math change, NO schema lift; every knob maps
to an EXISTING ranker parameter.

The operator overrides the enemy resist curve + gold cap and the build
re-ranks for that chosen fight model, instead of accepting the single
auto-resolved enemy curve that ``/api/ds-preview`` threads in. Where
``/api/ds-preview`` resolves target stats from LIVE enemy items (or a
mode/level curve) and routes per-archetype through the :8860 DS engine
server, THIS route runs the DPS ranker IN-PROCESS (no network) with the
operator-supplied knobs - the simplest path that exposes ``budget`` cleanly
(the :8860 dispatcher ``rank_for_primary_archetype`` does not take a budget
arg; see the "deviations" note in the ship report).

Exposes FOUR knobs (item 219 C follow-up shipped the 4th):
  target_armor : enemy armor the DPS rotation is mitigated against.
  target_mr    : enemy magic resist.
  budget       : build-cost cap (``rank_items(budget=...)`` -> candidate
                 gold filter). Omit / blank / <=0 means no cap.
  fight_length : fight duration in seconds. ``rank_items(fight_length=...)``
                 reweights candidates by total damage over a fight of that
                 length (burst + sustained); omit / blank / <=0 means no
                 reweight (pure delta-DPS ranking, byte-identical default).
The fight-length-reweight knob does NOT need an ENGINE_VERSION bump: it threads
an OPTIONAL arg into ``rank_items`` which reweights IN-PROCESS and is
byte-identical when omitted, and the :8860 DS dispatcher never serves
``rank_items`` (it uses ``rank_for_primary_archetype``, which has no
budget/fight_length args).

Request shape:
  GET /api/ds-knobs?champion=<champ>[&mode=SR][&items=<id,id>]
      [&target_armor=<f>][&target_mr=<f>][&budget=<int>][&fight_length=<f>]
      [&level=<1..18>]

  champion     : canonical DDragon id ("Caitlyn", "Jinx"). REQUIRED.
  mode         : SR / ARAM / ARENA / BRAWL (default SR). Drives the
                 per-mode item-legality filter + the auto resist curve.
  items        : comma-separated owned-item ids (the build-so-far). Blank
                 entries skipped; ranker scores the next slot on top.
  target_armor : optional float override. Omitted -> auto curve for mode.
                 Clamped to [0, _RESIST_MAX] (S144-T-937).
  target_mr    : optional float override. Omitted -> auto curve for mode.
                 Clamped to [0, _RESIST_MAX] (S144-T-937).
  budget       : optional int gold cap. Omitted / <=0 -> no cap; above
                 _BUDGET_MAX also reads as no cap (S144-T-937).
  fight_length : optional float seconds. Omitted / blank / <=0 -> no reweight.
                 Clamped to at most _FIGHT_LENGTH_MAX_S (S144-T-936).
  level        : optional int 1..18 (default 11). Clamped.
  Every numeric knob is parsed from ASCII text only; non-ASCII digits read
  as absent (S144-T-937).

Response shape:
  {
    "ok":         true,
    "champion":   "Caitlyn",
    "knobs": {
      "target_armor":   80.0,    # resolved value (override or auto)
      "target_mr":      52.0,
      "budget":         null,    # null when uncapped
      "fight_length":   null,    # null when no reweight; else seconds (float)
      "level":          11,
      "mode":           "SR",
      "armor_source":   "override" | "auto",
      "mr_source":      "override" | "auto"
    },
    "rows": [
      {"item_id":"3031","name":"Infinity Edge","delta_dps":210.4,
       "new_dps":612.1,"gold":3450,"scorer":"dps"},
      ...
    ],
    "count":      <int>,
    "elapsed_ms": <int>,
    "cached":     <bool>
  }

Failure modes:
  - 400  champion param literally missing OR present-but-blank, or a mode
         outside the supported set (fixed text plus the supported list,
         RM-1330). The mode is upper-cased only when it is ASCII, so a
         Unicode case-fold (U+017F) never reads as SR (S144-T-939).
  - 400  "champion invalid" when the champion is not a DDragon-id shape
         (ASCII letter, then letters / digits, at most 32), and "unknown
         champion" when the snapshot has no such id (S144-T-938). Both are
         fixed text: the caller's value is never echoed or logged.
  - 400  "items invalid" when a non-blank item entry is not 1-8 ASCII
         digits (S144-T-940).
  - 200  ok=false reason=no_rows when the ranker returns zero candidates
         (e.g. budget so low nothing qualifies, or a Yunara-in-ARAM
         zero-multiplier build).
  - 503  rank_items / DataSnapshot import or compute fails.

A ranked row whose delta_dps / new_dps / gold / effective_score is not finite
is dropped, so the reply is always strict JSON (S144-T-936); a reply that
loses every row reads ok=false reason=no_rows.

5-min TTL in-process cache keyed on (DS patch, champion, mode, sorted items,
target_armor, target_mr, budget, fight_length, level). Mirrors
routes_cc_conditional_pressure cache discipline, bounded at ``_CACHE_MAX`` entries
with expired entries dropped on write (RM-1329: the key carries
free-form floats, so it is not a closed set). Entry ages run on
time.monotonic() and elapsed_ms on time.perf_counter(), so a wall-clock
step neither keeps an entry past its TTL nor reports a negative elapsed_ms
(S144-T-941).

Don't-redo:
  * This route uses ``rank_items`` (in-process DPS scorer) NOT
    ``rank_for_primary_archetype`` (:8860 HTTP, per-archetype, no budget
    arg). The DPS lens is the right one for "re-rank by fight model" - it
    is the surface that visibly shifts toward armor-pen weighting when the
    operator raises target_armor (proven in the test suite).
  * The fight-length-reweight knob is SHIPPED (item 219 C follow-up). It
    threads an OPTIONAL ``fight_length`` into ``rank_items`` which re-ranks by
    ``burst_delta + delta_dps * fight_length`` (burst from
    ``compute_burst_damage``). NO ENGINE bump: ``rank_items`` is byte-identical
    when ``fight_length`` is omitted and the :8860 dispatcher never serves it.
  * The DataSnapshot is loaded once per patch + memoized at module scope.
    When ``data/daemon_slayer/current.txt`` names another patch (a DS
    extract re-points it from another process) the snapshot is rebuilt on
    the next request, and the 300 s response cache is keyed by the patch
    the pointer named when the request began, so an extract is served
    without an RC restart (S144-Q-236, the routes_ds_relscore shape).
"""
from __future__ import annotations

import json
import logging
import math
import re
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

# RM-1330: rank_items applies no per-mode item filter to any other mode, so
# the route ranked map-illegal items on the SR resist curve and answered ok=true.
# Same set as routes_ds_sweep (RM-1327).
_SUPPORTED_MODES: tuple[str, ...] = ("SR", "ARAM", "ARENA", "BRAWL")

# 5-min response TTL mirrors routes_cc_conditional_pressure exactly.
_CACHE_TTL_S = 300.0
# Keyed by (patch, champion, mode, items, armor, mr, budget, level,
# fight_length): the patch current.txt named when the request began (None
# when it is missing or blank), so an answer from another patch is a miss
# (S144-Q-236).
_CACHE: dict[tuple, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()
# RM-1329: the TTL was only checked on read and nothing bounded the size,
# so every distinct request stayed resident for the process lifetime.
_CACHE_MAX = 256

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

_DEFAULT_LEVEL = 11
_DEFAULT_TOP_N = 8

# S144-T-938 / S144-T-940: the query shape is checked at the trust boundary,
# before the snapshot load and the engine call (the routes_damage_mix
# S144-T-595 shapes). re.ASCII plus explicit classes keep Unicode digits and
# letters out. Every champion id in the live snapshot matches _CHAMP_ID_RE.
_CHAMP_ID_RE = re.compile(r"[A-Za-z][A-Za-z0-9]{0,31}", re.ASCII)
_ITEM_ID_RE = re.compile(r"[0-9]{1,8}", re.ASCII)

# S144-T-936 / S144-T-937: bounds on the operator knobs. The panel's own
# inputs stop at 500 resist, 20000 gold and 120 s; these leave headroom for a
# hand-typed URL while keeping every echoed and ranked figure finite and sane.
_RESIST_MAX = 1000.0
_BUDGET_MAX = 100_000
_FIGHT_LENGTH_MAX_S = 600.0


class _UnknownChampionError(LookupError):
    """The champion id is well-formed but absent from the DS snapshot."""


def _read_ds_patch() -> str:
    """Return the patch current.txt names, read as DataSnapshot.load does."""
    return (_DS_DIR / "current.txt").read_text(encoding="utf-8").strip()


def _cache_patch() -> str | None:
    """Return the response-cache patch (None: pointer unreadable or blank)."""
    # What current.txt names now. Answers cached while it cannot be read or
    # is blank are keyed None and miss once a patch is named.
    try:
        return _read_ds_patch() or None
    except (OSError, ValueError):
        return None


def _get_snapshot():
    """Return the memoized DS DataSnapshot, rebuilt on a DS patch flip."""
    # A snapshot this loader built from another patch than current.txt names
    # now is rebuilt (S144-Q-236). While a rebuild fails the loaded snapshot
    # is served, the first failure of a streak is logged and the gate backs
    # off further attempts; an unreadable or blank pointer, or a snapshot
    # assigned to ``_SNAPSHOT`` from outside, is served as loaded. With
    # nothing loaded a failed load raises, as before (the route's 503).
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
                    log.warning("api/ds-knobs: DS snapshot rebuild failed"
                                " (%s: %s) - serving patch %s",
                                type(exc).__name__, scrub_log(str(exc)),
                                getattr(loaded, "patch", "?"))
                return loaded
        _SNAPSHOT_GATE.record_success()
        _SNAPSHOT = snap
        _SNAPSHOT_BUILT = (snap.patch, snap)
        return snap


def _parse_item_list(raw: str) -> list[str]:
    """Split a comma-separated item-id list; strip blanks and non-inventory ids.

    The panel (``web/js/panels/ds_knobs.js``) feeds the operator's raw Live
    Client inventory, which serializes the trinket and the consumable rows
    inline with shop items. Counted against the six rankable slots they make a
    five-item build read as full, so the caller below answers ``build_complete``
    and the panel goes dark while a real slot is still open. Same s156 defect
    the resolver documents; NON_INVENTORY_IDS is its single shared definition.

    Filtering here rather than at the call site keeps the build-complete gate,
    the cache key and the ranker call reading one identical list.

    Returns None when a non-blank entry is not 1-8 ASCII digits
    (S144-T-940): a junk id used to count as an owned slot, so six of them
    answered build_complete, and fullwidth digits passed ``str.strip``.
    """
    if not raw:
        return []
    from core.daemon_slayer_resolver import NON_INVENTORY_IDS
    out: list[str] = []
    for part in raw.split(","):
        s = part.strip()
        if not s:
            continue
        if not _ITEM_ID_RE.fullmatch(s):
            return None
        if s not in NON_INVENTORY_IDS:
            out.append(s)
    return out


def _ascii_text(raw) -> str:
    """The stripped knob text, or "" when absent or not ASCII (S144-T-937:
    ``float()`` and ``int()`` read Arabic-Indic and fullwidth digits)."""
    if not isinstance(raw, str):
        return ""
    s = raw.strip()
    return s if s.isascii() else ""


def _parse_float(raw: str):
    """Parse an optional float knob; None when blank / non-numeric / non-finite.

    nan/inf are rejected: nan poisons the cache key (nan != nan -> every
    request recomputes + inserts a fresh entry) and both serialize to
    non-standard JSON (NaN / Infinity) that browser JSON.parse rejects.
    """
    s = _ascii_text(raw)
    if not s:
        return None
    try:
        v = float(s)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _parse_budget(raw: str):
    """Parse an optional gold cap; None when blank / non-numeric / <=0, and
    None (uncapped) above ``_BUDGET_MAX`` - no build costs that much, so the
    cap is a no-op there, and a 1e300 cap echoed a 301-digit integer
    (S144-T-937).

    OverflowError covers int(float('inf')) - pre-fix budget=inf escaped to
    the outer 500 handler.
    """
    s = _ascii_text(raw)
    if not s:
        return None
    try:
        b = int(float(s))
    except (TypeError, ValueError, OverflowError):
        return None
    return b if 0 < b <= _BUDGET_MAX else None


def _parse_level(raw: str) -> int:
    """Parse the champion level; clamp [1, 18]; fall to default."""
    s = _ascii_text(raw)
    if not s:
        return _DEFAULT_LEVEL
    try:
        lv = int(float(s))
    except (TypeError, ValueError, OverflowError):
        return _DEFAULT_LEVEL
    return max(1, min(18, lv))


def _clamp_resist(v):
    """Clamp a resist override into [0, _RESIST_MAX]; None stays None
    (S144-T-937: 1e300 was echoed and ranked against as given)."""
    if v is None:
        return None
    return min(_RESIST_MAX, max(0.0, v))


def _clamp_fight_length(v):
    """None for absent / non-positive (the byte-identical no-reweight
    default), else at most ``_FIGHT_LENGTH_MAX_S`` (S144-T-936: 1e308 made
    effective_score overflow to inf, emitted as bare ``Infinity``)."""
    if v is None or v <= 0.0:
        return None
    return min(_FIGHT_LENGTH_MAX_S, v)


def _finite_row(r):
    """The reply row for ranked item ``r``, or None when any figure is not
    finite (S144-T-936): json.dumps writes NaN / Infinity, which browser
    JSON.parse rejects, so one bad candidate used to break the whole panel."""
    try:
        delta = float(r.delta_dps)
        new = float(r.new_dps)
        gold = float(r.gold)
        eff = float(r.effective_score)
    except (TypeError, ValueError):
        return None
    if not all(math.isfinite(v) for v in (delta, new, gold, eff)):
        return None
    return {
        "item_id":         r.item_id,
        "name":            r.item_name,
        "delta_dps":       round(delta, 1),
        "new_dps":         round(new, 1),
        "gold":            int(gold),
        "scorer":          "dps",
        "effective_score": round(eff, 1),
    }


def _cache_key(champion, mode, items, armor, mr, budget, level,
               fight_length=None) -> tuple:
    return (
        champion,
        mode,
        tuple(sorted(items)),
        armor,
        mr,
        budget,
        level,
        fight_length,
    )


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


def _resolve_knobs(mode, level, armor_override, mr_override) -> dict:
    """Resolve target_armor / target_mr from overrides or the auto curve.

    Omitted knobs fall back to the s170 mode/level enemy-stat curve
    (the same source /api/ds-preview uses for champ-select with no live
    game). Echoes which source won per knob.
    """
    from coach_integration.enemy_stats import compute_enemy_stats

    es = compute_enemy_stats(mode.lower(), level=float(level))
    armor = armor_override if armor_override is not None else float(es.armor)
    mr = mr_override if mr_override is not None else float(es.mr)
    return {
        "target_armor": round(float(armor), 1),
        "target_mr":    round(float(mr), 1),
        "armor_source": "override" if armor_override is not None else "auto",
        "mr_source":    "override" if mr_override is not None else "auto",
    }


def _compute(champion, mode, items, level, armor_override, mr_override,
             budget, fight_length=None) -> dict:
    """Build the response payload from scratch (no cache)."""
    from agents.daemon_slayer.rank import rank_items

    snapshot = _get_snapshot()
    # S144-T-938: a well-formed but unknown id is the caller's error, not an
    # engine fault - it used to surface as 503 "DS engine compute failed".
    if champion not in snapshot.champions:
        raise _UnknownChampionError
    knobs = _resolve_knobs(mode, level, armor_override, mr_override)
    result = rank_items(
        snapshot,
        champion_id=champion,
        level=level,
        current_item_ids=items,
        mode=mode,
        target_armor=knobs["target_armor"],
        target_mr=knobs["target_mr"],
        budget=budget,
        top_n=_DEFAULT_TOP_N,
        sort_by="delta",
        fight_length=fight_length,
    )
    rows = [row for row in (_finite_row(r) for r in result.ranked)
            if row is not None]
    dropped = len(result.ranked) - len(rows)
    if dropped:
        log.warning("api/ds-knobs: dropped %d ranked row(s) with a "
                    "non-finite figure", dropped)
    if not rows:
        return {
            "ok":       False,
            "reason":   "no_rows",
            "champion": champion,
            "knobs":    {
                "target_armor": knobs["target_armor"],
                "target_mr":    knobs["target_mr"],
                "budget":       budget,
                "fight_length": fight_length,
                "level":        level,
                "mode":         mode,
                "armor_source": knobs["armor_source"],
                "mr_source":    knobs["mr_source"],
            },
            "rows":     [],
            "count":    0,
        }
    return {
        "ok":       True,
        "champion": champion,
        "knobs":    {
            "target_armor": knobs["target_armor"],
            "target_mr":    knobs["target_mr"],
            "budget":       budget,
            "fight_length": fight_length,
            "level":        level,
            "mode":         mode,
            "armor_source": knobs["armor_source"],
            "mr_source":    knobs["mr_source"],
        },
        "rows":     rows,
        "count":    len(rows),
    }


def _elapsed_ms(t0: float) -> int:
    """Milliseconds since ``t0`` on the perf_counter clock, never negative
    (S144-T-941: the wall clock gave a negative figure after a step back)."""
    return max(0, int((time.perf_counter() - t0) * 1000))


def _serve_ds_knobs(h) -> None:
    """GET /api/ds-knobs handler."""
    t0 = time.perf_counter()
    try:
        qs = parse_qs(urlparse(h.path).query or "", keep_blank_values=True)
        champion = (qs.get("champion") or [""])[0].strip()
        if not champion:
            h._send(400, json.dumps({
                "ok":    False,
                "error": "champion param required",
            }).encode("utf-8"), "application/json")
            return
        if not _CHAMP_ID_RE.fullmatch(champion):
            # S144-T-938: a fixed line, never the caller's value.
            h._send(400, json.dumps({
                "ok":    False,
                "error": "champion invalid",
            }).encode("utf-8"), "application/json")
            return

        mode_raw = (qs.get("mode") or ["SR"])[0].strip()
        # S144-T-939: ASCII first - Unicode upper-casing maps U+017F (long s)
        # to "S", so U+017F followed by "r" used to read as SR.
        mode = (mode_raw.upper() or "SR") if mode_raw.isascii() else ""
        if mode not in _SUPPORTED_MODES:
            h._send(400, json.dumps({
                "ok":        False,
                # RM-1330: a fixed line, never the caller's value.
                "error":     "unsupported mode",
                "supported": list(_SUPPORTED_MODES),
            }).encode("utf-8"), "application/json")
            return
        items = _parse_item_list((qs.get("items") or [""])[0].strip())
        if items is None:
            h._send(400, json.dumps({
                "ok":    False,
                "error": "items invalid",
            }).encode("utf-8"), "application/json")
            return
        armor_override = _clamp_resist(
            _parse_float((qs.get("target_armor") or [""])[0]))
        mr_override = _clamp_resist(
            _parse_float((qs.get("target_mr") or [""])[0]))
        budget = _parse_budget((qs.get("budget") or [""])[0])
        # Non-positive fight_length means "no reweight" -> normalize to None so
        # the cache key + echoed knob reflect the byte-identical default path.
        fight_length = _clamp_fight_length(
            _parse_float((qs.get("fight_length") or [""])[0]))
        level = _parse_level((qs.get("level") or [""])[0])

        # A full build has no open slot to rank a next item into - rank_items
        # raises ValueError for it. That is a normal late-game state, not a
        # server error, so return a graceful 200 instead of a 503 (the overlay
        # re-requests every ~4s and spammed the console once the build was
        # complete). Mirrors the no_rows ok=false shape.
        from agents.daemon_slayer.rank import DEFAULT_SLOT_COUNT
        if len(items) >= DEFAULT_SLOT_COUNT:
            h._send(200, json.dumps({
                "ok":         False,
                "reason":     "build_complete",
                "champion":   champion,
                "rows":       [],
                "count":      0,
                "cached":     False,
                "elapsed_ms": _elapsed_ms(t0),
            }).encode("utf-8"), "application/json")
            return

        # The patch is read BEFORE the compute: an answer whose computation
        # straddles a flip is keyed by the older patch and misses afterwards.
        key = (_cache_patch(), *_cache_key(
            champion, mode, items, armor_override, mr_override,
            budget, level, fight_length,
        ))
        now = time.monotonic()
        with _CACHE_LOCK:
            cached = _CACHE.get(key)
            if cached and (now - cached[0]) < _CACHE_TTL_S:
                payload = dict(cached[1])
                payload["cached"] = True
                payload["elapsed_ms"] = _elapsed_ms(t0)
                h._send(200, json.dumps(payload, allow_nan=False)
                        .encode("utf-8"), "application/json")
                return

        try:
            payload = _compute(champion, mode, items, level, armor_override,
                               mr_override, budget, fight_length)
        except _UnknownChampionError:
            h._send(400, json.dumps({
                "ok":    False,
                "error": "unknown champion",
            }).encode("utf-8"), "application/json")
            return
        except ImportError as exc:
            log.warning("api/ds-knobs import: %s", exc)
            h._send(503, json.dumps({
                "ok":    False,
                "error": "DS engine unavailable",
            }).encode("utf-8"), "application/json")
            return
        except Exception as exc:  # noqa: BLE001
            log.warning("api/ds-knobs compute: %s", exc)
            h._send(503, json.dumps({
                "ok":    False,
                "error": "DS engine compute failed",
            }).encode("utf-8"), "application/json")
            return

        _cache_put(key, now, payload)

        payload["cached"] = False
        payload["elapsed_ms"] = _elapsed_ms(t0)
        h._send(200, json.dumps(payload, allow_nan=False).encode("utf-8"),
                "application/json")

    except Exception as exc:  # noqa: BLE001
        # RM-835: a fixed line, never str(exc); send_error logs the cause
        # once, scrubbed, with its type name.
        try:
            send_error(h, exc, public_msg="ds-knobs failed - see logs",
                       fields={"ok": False})
        except Exception:  # noqa: BLE001
            pass


def _reset_caches() -> None:
    """Test-only: clear response cache + memoized snapshot."""
    # Also the snapshot's build record and its rebuild gate (S144-Q-236).
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _CACHE_LOCK:
        _CACHE.clear()
    with _SNAPSHOT_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()


GET_ROUTES = [
    (equals("/api/ds-knobs"), _serve_ds_knobs),
]

POST_ROUTES: list = []
