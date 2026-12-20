# arch: power-curve sparkline backend | section=dashboard | frozen=no
"""GET /api/spike-curve - per-minute team power curves for 0..40.

UX research recommended a "Spike Curve Sparkline" panel (aggregator-C-style
power curve) that visualises ally-team vs enemy-team combat strength
across game minutes 0-40. This module is the backend half - it does NOT
render anything; the frontend panel is a separate follow-up.

Request shape:
  GET /api/spike-curve?ally=ID,ID,ID,ID,ID&enemy=ID,ID,ID,ID,ID[&mode=SR]

  ally, enemy : exactly 5 numeric champion ids each (LCU / DDragon key).
  mode        : SR | ARAM | ARENA | BRAWL. Defaults SR.

Response shape:
  {
    "ok":   true,
    "mode": "SR",
    "ally":  [{"minute": 0, "power": 12.3}, ... 41 entries],
    "enemy": [{"minute": 0, "power": 14.1}, ... 41 entries],
    "peaks": {"ally": 23, "enemy": 17},   # first minute crossing 70% of max
    "phases": {"ally": {"early": "green", "mid": "yellow", "late": "red"},
               "enemy": {...}},           # per-phase team comparison
    "cache_key": "...",
    "cached":    false,
    "elapsed_ms": 17
  }

Scoring (cite DS):
  Each champion contributes a per-minute power curve. The scorer is
  ARCHETYPE-resolved via ``core.archetype_picks.get_archetype_for``:

    carry     -> agents.daemon_slayer.dps.compute_dps        .weighted_dps
    mage      -> agents.daemon_slayer.ability_dps.compute_ability_dps
                  .total_ability_dps
    assassin  -> agents.daemon_slayer.burst.compute_burst_damage
                  .total_burst_damage
    tank      -> agents.daemon_slayer.ehp.compute_ehp        .blended_ehp
    bruiser   -> agents.daemon_slayer.hybrid.compute_hybrid  .hybrid_score
    enchanter -> agents.daemon_slayer.hps.compute_hps        .total_throughput
    (fallback)-> compute_dps.weighted_dps

  At each minute m in [0..40]:
    level         = min(18, max(1, 1 + int(m*0.45)))
    items_built   = sum(1 for t in (8,15,22,29,35,40) if m >= t)
                  (the same minutes in every mode)
    item_ids      = canonical first-6 archetype build, trimmed to items_built
    target_armor / target_mr / target_max_hp = fixed credible-fight stats
                  (mode-aware; SR uses 100/50/2500 as the "average enemy
                  mid-game body").

  Each champion's RAW power values are divided by its own level-18, full
  six-item value so the units are comparable across archetypes (tank EHP
  vs carry DPS have very different magnitudes). The TEAM power at minute m
  is the SUM of the 5 normalized per-champ values at that minute.
  peaks.<side> = the first minute the team curve reaches 70% of its max.

Caching:
  - Per-(slug, archetype, mode) curve cached 24h in
    ``_CHAMP_CURVE_CACHE``. 41 floats per entry; champions x archetypes x
    4 modes bound the memory footprint. A curve a scorer failed on is
    never cached (S144-T-3165).
  - Per-(sorted_ally_ids, sorted_enemy_ids, mode) full response cached
    5min in ``_RESPONSE_CACHE``. Survives multiple panel polls during a
    single CS session. Each write drops expired entries and caps the cache
    at ``_CACHE_MAX`` (256), oldest first (S144-R-32 (b1)).
  - S144-Q-236: both caches tag each entry with the DS patch it was
    computed from and serve it only while the snapshot is still that
    patch; the snapshot itself is rebuilt when ``current.txt`` names
    another patch, and the id->slug map is re-read when its file changes,
    so a DS extract or a DDragon mirror refresh is served without an RC
    restart.

Failure modes:
  - len(ally) != 5 or len(enemy) != 5 -> 400
  - an id that is not a 1-6 digit ASCII decimal -> 400
  - any champion id not resolvable to a DS-known slug -> 400
  - DS snapshot load failure -> 503
  - a scorer raises or returns a non-finite number for any of the ten
    champions -> 503 "power curve unavailable" plus one WARNING naming the
    champion. Nothing built from the fault is cached, so the next request
    recovers. It used to count as zero power, which drew that team weak
    (S144-T-3165); do not restore that.
"""
from __future__ import annotations

import hashlib
import json
from dashboard._errors import send_error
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

log = logging.getLogger("rc.web_dashboard")

# Cache lifetimes
_RESPONSE_TTL_S = 300       # 5 minutes for full team-vs-team responses
_CHAMP_CURVE_TTL_S = 86400  # 24 hours for individual champ curves

# Mode -> (gold per minute, target_armor, target_mr, target_max_hp).
# Fixed "credible mid-game enemy body" target stats so that the curve is
# items-and-level driven (not target-armor scaling). The numbers are the
# rough average enemy-team stats at minute 20 from
# ``coach_integration.enemy_stats.compute_enemy_stats``.
_MODE_PROFILE: dict[str, tuple[int, float, float, float]] = {
    "SR":    (380, 100.0, 50.0, 2500.0),
    "ARAM":  (470, 110.0, 55.0, 2700.0),
    "ARENA": (380, 120.0, 60.0, 3000.0),
    "BRAWL": (380, 100.0, 50.0, 2500.0),
}

# Item-completion checkpoints. Roughly "first item by minute 8, sixth
# item by minute 40" - matches the 380g/min SR baseline (~3000g for first
# mythic, then 3200g per major thereafter).
_ITEM_COMPLETE_MINUTES: tuple[int, ...] = (8, 15, 22, 29, 35, 40)

# Canonical per-archetype 6-item builds. Chosen as "stat-rich" cores so
# the curve doesn't get artificially zeroed by a niche pick. These are
# placeholder canonical builds; refinement to per-champion canonical
# builds is a follow-on UX iteration (would compose on
# ``coach_integration.archetype_dispatch``). This is the ONE copy:
# routes_ds_sweep imports it. Every id must be SOLD on Summoner's Rift in
# the current DS snapshot (``maps["11"]`` and ``gold.purchasable`` true), not
# merely present: S144-R-32 (c) replaced seven removed items (Duskblade ->
# Hubris, Gargoyle -> Unending Despair / Death's Dance, Evenshroud -> Force of
# Nature / Locket, Goredrinker -> Sundered Sky, Chemtech -> Staff of Flowing
# Water). Guard: tests/test_archetype_builds_sr_legal_s144r32c.py.
_ARCHETYPE_BUILDS: dict[str, tuple[str, ...]] = {
    "carry":     ("3094", "3031", "3072", "3036", "3046", "3026"),
    "mage":      ("6655", "3157", "3020", "3089", "3135", "3116"),
    "assassin":  ("6697", "3142", "3814", "3036", "3179", "3026"),
    "tank":      ("3068", "3742", "3110", "2502", "3083", "4401"),
    "bruiser":   ("6610", "3742", "3071", "3053", "3026", "6333"),
    "enchanter": ("3504", "6616", "3107", "3222", "3050", "3190"),
}
_FALLBACK_ARCHETYPE = "carry"

# Per-archetype scorer routing. Lazy-imported to keep cold-start cheap
# (DS imports are non-trivial - ~30ms each).
_SCORERS: dict[str, str] = {
    "carry":     "dps",
    "mage":      "ability_dps",
    "assassin":  "burst",
    "tank":      "ehp",
    "bruiser":   "hybrid",
    "enchanter": "hps",
}

# Scorer -> (module, function, headline attribute).
_SCORER_CALLS: dict[str, tuple[str, str, str]] = {
    "dps":         ("agents.daemon_slayer.dps", "compute_dps", "weighted_dps"),
    "ability_dps": ("agents.daemon_slayer.ability_dps", "compute_ability_dps", "total_ability_dps"),
    "burst":       ("agents.daemon_slayer.burst", "compute_burst_damage", "total_burst_damage"),
    "ehp":         ("agents.daemon_slayer.ehp", "compute_ehp", "blended_ehp"),
    "hybrid":      ("agents.daemon_slayer.hybrid", "compute_hybrid", "hybrid_score"),
    "hps":         ("agents.daemon_slayer.hps", "compute_hps", "total_throughput"),
}

# Caches. Keyed dicts under module-level locks - same single-process
# pattern as dashboard.builders. Each entry is (built_at, value, patch):
# the DS patch of the snapshot it was computed from (S144-Q-236), so an
# entry from another patch is a miss, even one an in-flight request
# writes after the flip.
_RESPONSE_CACHE: dict[str, tuple[float, dict, object]] = {}
_RESPONSE_LOCK = threading.Lock()
# S144-R-32 (b1): the TTL was only checked on read and nothing bounded the
# size, and the key is any two valid 5-champion teams plus a mode, so every
# distinct team pair stayed resident for the process lifetime. Bounded the
# RM-1329 way (routes_ds_statcheck._cache_put) at its one write.
_CACHE_MAX = 256

_CHAMP_CURVE_CACHE: dict[str, tuple[float, tuple[float, ...], object]] = {}
_CHAMP_CURVE_LOCK = threading.Lock()

# Lazy snapshot + id->slug map. S144-Q-236: the snapshot records the patch
# it was built from and is rebuilt when current.txt names another one
# (tools/daemon_slayer_extract.py rewrites it from another process); the
# id->slug map records its file's (mtime_ns, size) and is re-read when it
# changes (the DDragon mirror refresh rewrites it).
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
# The shapes routes_ds_sweep holds its twin map to: a champion key is at most
# 6 digits, a champion id is ASCII letters / digits. ``int()`` and ``str()``
# alone took signs, underscores, non-ASCII digits, bools and dicts.
_CHAMPION_KEY_RE = re.compile(r"[1-9][0-9]{0,5}", re.ASCII)
_CHAMPION_SLUG_RE = re.compile(r"[A-Za-z0-9]{1,32}", re.ASCII)


class _CurveUnavailableError(Exception):
    """No honest curve exists; the route answers ``status`` with ``public``, a fixed text."""

    def __init__(self, status: int, public: str) -> None:
        super().__init__(public)
        self.status = status
        self.public = public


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
    failed load raises, as before (the route's 503).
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
                    log.warning("spike-curve: DS snapshot rebuild failed (%s: %s)"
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


def _loaded_tag() -> object:
    """Load the snapshot and return its cache tag; a failed load is the route's 503."""
    try:
        return _snapshot_tag(_load_snapshot())
    except Exception as exc:
        # Raw exception text stays in the log; the UI gets a generic
        # degraded-mode message (never the raw error string).
        log.warning("spike-curve: snapshot load failed: %s", scrub_log(str(exc)))
        raise _CurveUnavailableError(503, "DS engine unavailable") from exc


def _id_map_signature() -> tuple[int, int] | None:
    try:
        st = _DDRAGON_CHAMPIONS.stat()
    except OSError:
        return None
    return (st.st_mtime_ns, st.st_size)


def _id_map_entry(entry: object) -> tuple[int, str] | None:
    """Return one DDragon champion row as ``(key, slug)``, or None for a junk row."""
    if not isinstance(entry, dict):
        return None
    key = entry.get("key")
    slug = entry.get("id")
    if type(key) is int:
        key = str(key)
    if (isinstance(key, str) and _CHAMPION_KEY_RE.fullmatch(key)
            and isinstance(slug, str) and _CHAMPION_SLUG_RE.fullmatch(slug)):
        return int(key), slug
    return None


def _load_id_to_slug() -> dict[int, str]:
    """DDragon ``key`` (int) -> ``id`` (slug, e.g. 'Garen').

    Re-read when the file's (mtime_ns, size) differs from the read the map
    came from (S144-Q-236), so a missing file is retried once it appears and
    a mirror refresh adds a new champion without a restart. A read that
    fails or yields no entries keeps an already-loaded non-empty map. An
    ``OSError`` (a writer holding the file) says nothing about the content,
    so it is retried on the next call even when the file does not change
    (S144-T-3168).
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
                log.warning("spike-curve: id_to_slug load failed: %s",
                            scrub_log(str(exc)))
                if isinstance(exc, OSError):
                    sig = None
        _ID_TO_SLUG_SIG = sig
        if mapping or not _ID_TO_SLUG:
            _ID_TO_SLUG = mapping
        return _ID_TO_SLUG


def _resolve_archetype(slug: str) -> str:
    """Look up the canonical archetype primary for ``slug`` via the
    project's existing override-aware resolver. Falls back to ``carry``
    when the resolver returns an unmapped or unsupported value."""
    try:
        from core.archetype_picks import get_archetype_for
        entry = get_archetype_for(slug) or {}
        primary = str(entry.get("primary") or "").lower().strip()
        if primary in _ARCHETYPE_BUILDS:
            return primary
    except Exception as exc:  # noqa: BLE001
        log.debug("spike-curve: archetype resolve failed for %s: %s", slug, exc)
    return _FALLBACK_ARCHETYPE


def _items_at_minute(minute: int) -> int:
    """How many of the 6-item build are 'complete' by ``minute``."""
    n = 0
    for thresh in _ITEM_COMPLETE_MINUTES:
        if minute >= thresh:
            n += 1
    return n


def _level_at_minute(minute: int) -> int:
    """Rough operator-side level curve. min=1 at m=0, ~level 18 by m~37."""
    return min(18, max(1, 1 + int(minute * 0.45)))


def _score_one(snapshot, scorer: str, slug: str, level: int,
               item_ids: tuple[str, ...], mode: str,
               target_armor: float, target_mr: float,
               target_max_hp: float) -> float:
    """Dispatch one (scorer, slug, level, items) tuple and return the
    headline scalar. Each scorer's value attribute is documented in the
    module header. Raises what the scorer raises, and ``ValueError`` on a
    non-finite value: ``_build_champ_curve`` owns that failure."""
    from importlib import import_module

    module, func, attr = _SCORER_CALLS[scorer]
    kwargs = {"level": level, "item_ids": item_ids, "mode": mode}
    if scorer == "ehp":
        kwargs.update(enemy_ad_share=0.5, enemy_ap_share=0.5)
    elif scorer != "hps":
        kwargs.update(target_armor=target_armor, target_mr=target_mr,
                      target_max_hp=target_max_hp)
    compute = getattr(import_module(module), func)
    power = float(getattr(compute(snapshot, slug, **kwargs), attr))
    if not math.isfinite(power):
        raise ValueError(func, power)
    return power


def _champ_curve_cache_key(slug: str, archetype: str, mode: str) -> str:
    """The per-champ curve depends on (slug, archetype, mode) - items + level
    schedules are derived from those. Build profile chosen by archetype."""
    return f"{slug}|{archetype}|{mode}"


def _build_champ_curve(slug: str, archetype: str, mode: str) -> tuple[float, ...]:
    """Compute the 41-entry power curve for one champ as a FRACTION of
    that champ's fully-built end-game potential.

    Reference value = scorer(level=18, full 6 items, mode-fixed enemy
    body). Each minute's power = scorer(level_at_m, items_at_m) /
    reference. So power is unitless 0..1+; a champ at level 12 with 3
    items might hit 0.55 (55% of its level-18 6-item potential).

    The shape of the curve differs by archetype because the scorers
    weight level + items differently. Carry items front-load DPS: at
    item 2 a carry is already at ~50%+ of final DPS. Tank items
    interact multiplicatively with level (HP * resists), so a tank at
    level 12 with 2 items is closer to 30% of final EHP. Result: carries
    cross 70% earlier than tanks - the 'carry spikes earlier than tank'
    semantic that ``_peak_minute`` keys off.

    Cached 24h per (slug, archetype, mode). Raises ``_CurveUnavailableError``,
    caching nothing, when the DS patch does not carry the champion or a
    scorer fails on any point of the curve (S144-T-3165 / 3167).
    """
    cache_key = _champ_curve_cache_key(slug, archetype, mode)
    snapshot = _load_snapshot()
    tag = _snapshot_tag(snapshot)
    # Monotonic (S144-R-33 (b)): a wall-clock step must neither pin nor
    # flush a 24 h entry; the stamp never leaves the process.
    now = time.monotonic()
    with _CHAMP_CURVE_LOCK:
        cached = _CHAMP_CURVE_CACHE.get(cache_key)
        if (cached and (now - cached[0]) < _CHAMP_CURVE_TTL_S
                and cached[2] == tag):
            return cached[1]

    scorer = _SCORERS.get(archetype, "dps")
    build = _ARCHETYPE_BUILDS.get(archetype, _ARCHETYPE_BUILDS[_FALLBACK_ARCHETYPE])
    _gpm, t_armor, t_mr, t_hp = _MODE_PROFILE.get(mode, _MODE_PROFILE["SR"])

    champions = getattr(snapshot, "champions", None)
    if champions is not None and slug not in champions:
        raise _CurveUnavailableError(400, "champion not in the DS patch data")

    def _score(level: int, item_ids: tuple[str, ...]) -> float:
        return _score_one(snapshot, scorer, slug, level, item_ids, mode,
                          t_armor, t_mr, t_hp)

    # Reference value: fully-built level-18 build. The denominator that
    # makes the curve a 'fraction of end-game potential'. A reference of 0
    # (degenerate champ / scorer combo) has no fraction, so the curve is all
    # zeros; dividing by 1.0 instead put raw DPS on a 0..1 scale.
    try:
        reference = _score(18, tuple(build))
        powers = [_score(_level_at_minute(m), tuple(build[:_items_at_minute(m)]))
                  for m in range(41)]
    except Exception as exc:
        log.warning("spike-curve: %s scorer failed for %s in %s: %s: %s",
                    scorer, slug, mode, type(exc).__name__, scrub_log(str(exc)))
        raise _CurveUnavailableError(503, "power curve unavailable") from exc
    out = tuple(p / reference if reference > 0.0 else 0.0 for p in powers)
    with _CHAMP_CURVE_LOCK:
        _CHAMP_CURVE_CACHE[cache_key] = (now, out, tag)
    return out


def _team_curve(champ_ids: tuple[int, ...], mode: str, id_to_slug: dict[int, str]) -> list[dict]:
    """5-champion team curve: for each minute, the sum of per-champ
    fraction-of-end-game-potential. Returns 41 ``{minute, power}`` dicts.

    Each champ's curve is already 0..~1.0 (fraction of its level-18
    fully-built reference) - see :func:`_build_champ_curve`. So a team
    of 5 champs each at 80% of their end-game potential scores 5 * 0.8
    = 4.0. A team fully built at minute 40 caps at ~5.0.

    The shape differs by archetype mix because the underlying scorer
    differs: carries front-load (items 1-2 = big chunk of final DPS);
    tanks back-load (level + items both required for max EHP).
    """
    summed = [0.0] * 41
    for cid in champ_ids:
        slug = id_to_slug.get(int(cid))
        if not slug:
            # Should never reach here - caller validates IDs first.
            continue
        archetype = _resolve_archetype(slug)
        curve = _build_champ_curve(slug, archetype, mode)
        for i in range(41):
            summed[i] += curve[i]
    return [{"minute": i, "power": round(summed[i], 4)} for i in range(41)]


_PEAK_THRESHOLD = 0.70


def _peak_minute(curve: list[dict]) -> int:
    """The team's 'spike' minute - the FIRST minute the curve crosses
    70% of its own maximum. This is the aggregator C power-spike semantic:
    not 'when does the team stop growing' (that's always the last
    minute, since stat accumulation is monotonic), but 'when has the
    team come ONLINE enough to fight'.

    Carries cross 70% early - core mythic + first crit item already
    deliver ~70% of late-game DPS by minute 22-29. Tanks need both full
    level scaling AND items 3-4 stacked before they cross 70% blended
    EHP, which lands later. So ``peaks.ally`` vs ``peaks.enemy`` is a
    meaningful 'who wins early vs late fights' signal.

    Threshold 0.70 picked to separate the carry (mid-game spike) vs tank
    (late-game spike) curves cleanly given the fraction-of-end-game
    reference normalization in :func:`_build_champ_curve` - tighter
    thresholds collapse both crossings into the m38-40 plateau.

    Falls back to argmax when the curve is degenerate (all zeros, etc.).
    """
    if not curve:
        return 0
    max_p = 0.0
    for entry in curve:
        v = float(entry.get("power", 0.0))
        max_p = max(max_p, v)
    if max_p <= 0.0:
        return 0
    threshold = max_p * _PEAK_THRESHOLD
    for entry in curve:
        if float(entry.get("power", 0.0)) >= threshold:
            return int(entry.get("minute", 0))
    return int(curve[-1].get("minute", 0))


def _phase_mean(curve, lo, hi):
    """Arithmetic mean of power over entries with lo <= minute <= hi. 0.0 if none."""
    vals = [float(e.get("power", 0.0)) for e in curve if lo <= int(e.get("minute", -1)) <= hi]
    return sum(vals) / len(vals) if vals else 0.0


_PHASE_WINDOWS = (("early", 0, 14), ("mid", 15, 29), ("late", 30, 40))
_PHASE_MARGIN = 1.05  # 5% relative advantage flips a cell off yellow


def _phase_pair(da, de):
    """Compare one phase's ally mean (da) vs enemy mean (de) -> (ally_color, enemy_color)."""
    if da <= 0.0 and de <= 0.0:
        return ("yellow", "yellow")
    if de <= 0.0:
        return ("green", "red")
    if da <= 0.0:
        return ("red", "green")
    if da >= de * _PHASE_MARGIN:
        return ("green", "red")
    if de >= da * _PHASE_MARGIN:
        return ("red", "green")
    return ("yellow", "yellow")


def _phase_verdict(ally_curve, enemy_curve):
    """Per-phase (early/mid/late) comparative strength color for both teams.
    Returns {"ally": {early,mid,late}, "enemy": {...}} with values in
    green/yellow/red. Empty/short curve on either side -> all yellow."""
    if (not isinstance(ally_curve, list) or not ally_curve
            or not isinstance(enemy_curve, list) or not enemy_curve):
        blank = {"early": "yellow", "mid": "yellow", "late": "yellow"}
        return {"ally": dict(blank), "enemy": dict(blank)}
    ally = {}
    enemy = {}
    for name, lo, hi in _PHASE_WINDOWS:
        a, e = _phase_pair(_phase_mean(ally_curve, lo, hi), _phase_mean(enemy_curve, lo, hi))
        ally[name] = a
        enemy[name] = e
    return {"ally": ally, "enemy": enemy}


def _parse_csv_ids(raw: str) -> list[int]:
    """Parse '1,2,3' -> [1,2,3]. Drops blanks; raises ValueError on a
    token that is not a 1-6 digit ASCII decimal so the caller can 400
    cleanly rather than silently truncating the team."""
    if not raw:
        return []
    out: list[int] = []
    for raw_tok in raw.split(","):
        tok = raw_tok.strip()
        if not tok:
            continue
        if not _CHAMPION_KEY_RE.fullmatch(tok):
            raise ValueError(tok)
        out.append(int(tok))
    return out


def _response_cache_key(ally_ids: list[int], enemy_ids: list[int], mode: str) -> str:
    """Cache key for the full team-vs-team response. Order-insensitive on
    team membership (sort each side) so 'ally=1,2,3,4,5' and
    'ally=5,4,3,2,1' hit the same cache entry."""
    a = tuple(sorted(ally_ids))
    e = tuple(sorted(enemy_ids))
    raw = f"{a}|{e}|{mode}"
    return hashlib.sha1(raw.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]


def _response_cache_put(key: str, now: float, payload: dict, tag: object) -> None:
    """Store ``payload`` under ``key``, then bound the cache (S144-R-32 (b1),
    the RM-1329 discipline): drop every expired entry, and past
    ``_CACHE_MAX`` drop the oldest. ``now`` is a ``time.monotonic()`` reading
    (S144-R-33 (b)), the clock every stamp in this cache is aged on."""
    with _RESPONSE_LOCK:
        _RESPONSE_CACHE[key] = (now, payload, tag)
        for k in [k for k, (ts, _p, _t) in _RESPONSE_CACHE.items()
                  if (now - ts) >= _RESPONSE_TTL_S]:
            _RESPONSE_CACHE.pop(k, None)
        while len(_RESPONSE_CACHE) > _CACHE_MAX:
            oldest = min(_RESPONSE_CACHE, key=lambda k: _RESPONSE_CACHE[k][0])
            _RESPONSE_CACHE.pop(oldest, None)


def _send_unavailable(h, exc: _CurveUnavailableError) -> None:
    """Send the fixed-text refusal; a client that has already gone is not an error."""
    try:
        h._send(exc.status, json.dumps({
            "ok": False, "error": exc.public,
        }).encode(), "application/json")
    except OSError as send_exc:
        log.debug("api/spike-curve: client gone: %s", type(send_exc).__name__)


def _serve_spike_curve(h) -> None:
    """GET /api/spike-curve - the route entry point."""
    t0 = time.monotonic()
    try:
        qs = parse_qs(urlparse(h.path).query or "")
        try:
            ally_ids = _parse_csv_ids((qs.get("ally") or [""])[0])
            enemy_ids = _parse_csv_ids((qs.get("enemy") or [""])[0])
        except ValueError:
            h._send(400, json.dumps({
                "ok": False, "error": "ally / enemy must be comma-separated ints"
            }).encode(), "application/json")
            return

        if len(ally_ids) != 5 or len(enemy_ids) != 5:
            h._send(400, json.dumps({
                "ok": False,
                "error": "ally and enemy must each have exactly 5 champion ids",
                "ally_count": len(ally_ids), "enemy_count": len(enemy_ids),
            }).encode(), "application/json")
            return

        mode_raw = (qs.get("mode") or ["SR"])[0].upper().strip() or "SR"
        if mode_raw not in _MODE_PROFILE:
            h._send(400, json.dumps({
                # RM-1255: a fixed line, never the caller's value.
                "ok": False, "error": "unsupported mode",
                "supported": sorted(_MODE_PROFILE.keys()),
            }).encode(), "application/json")
            return
        mode = mode_raw

        id_to_slug = _load_id_to_slug()
        if not id_to_slug:
            h._send(503, json.dumps({
                "ok": False, "error": "champion id->slug map unavailable",
            }).encode(), "application/json")
            return

        # Validate every champion id resolves. Surface ALL unknowns in one
        # response so a typo in slot 3 doesn't trickle through five retries.
        unknown_ally = [c for c in ally_ids if int(c) not in id_to_slug]
        unknown_enemy = [c for c in enemy_ids if int(c) not in id_to_slug]
        if unknown_ally or unknown_enemy:
            h._send(400, json.dumps({
                "ok": False, "error": "unknown champion id(s)",
                "unknown_ally": unknown_ally, "unknown_enemy": unknown_enemy,
            }).encode(), "application/json")
            return

        # Make sure the DS snapshot is loadable; surface a 503 if not so
        # the panel can render a sensible "engine offline" banner. Loaded
        # before the response cache so a cached answer is served only
        # while the snapshot is still the patch it was computed from.
        tag = _loaded_tag()

        # Try the response-level cache. If a hit, the call is purely a
        # dict copy + freshen-timestamp - 100x faster than re-running
        # the 10 champ curves.
        cache_key = _response_cache_key(ally_ids, enemy_ids, mode)
        now = time.monotonic()  # S144-R-33 (b)
        with _RESPONSE_LOCK:
            cached = _RESPONSE_CACHE.get(cache_key)
        # S144-T-3166: sent after the lock is released, or one client that
        # does not read its reply would stall every other request.
        if (cached and (now - cached[0]) < _RESPONSE_TTL_S
                and cached[2] == tag):
            payload = dict(cached[1])
            payload["cached"] = True
            payload["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
            h._send(200, json.dumps(payload).encode("utf-8"),
                    "application/json")
            return

        ally_curve = _team_curve(tuple(ally_ids), mode, id_to_slug)
        enemy_curve = _team_curve(tuple(enemy_ids), mode, id_to_slug)

        payload = {
            "ok":    True,
            "mode":  mode,
            "ally":  ally_curve,
            "enemy": enemy_curve,
            "peaks": {
                "ally":  _peak_minute(ally_curve),
                "enemy": _peak_minute(enemy_curve),
            },
            "phases": _phase_verdict(ally_curve, enemy_curve),
            "cache_key":  cache_key,
            "cached":     False,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
        }

        _response_cache_put(cache_key, now, payload, tag)

        h._send(200, json.dumps(payload).encode("utf-8"), "application/json")
    except _CurveUnavailableError as exc:
        _send_unavailable(h, exc)
    except Exception as exc:  # noqa: BLE001
        log.warning("api/spike-curve: %s", exc)
        try:
            send_error(h, exc)
        except Exception:  # noqa: BLE001
            pass


# --------------------------------------------------------------------
# Test helpers. Exposed at module level so tests can clear caches between
# runs without poking at private state.
# --------------------------------------------------------------------


def _reset_caches() -> None:
    """Test-only: clear both response + per-champ caches, and the memoized
    snapshot with its build record and gate."""
    global _SNAPSHOT, _SNAPSHOT_BUILT
    with _RESPONSE_LOCK:
        _RESPONSE_CACHE.clear()
    with _CHAMP_CURVE_LOCK:
        _CHAMP_CURVE_CACHE.clear()
    with _SNAPSHOT_LOAD_LOCK:
        _SNAPSHOT = None
        _SNAPSHOT_BUILT = None
        _SNAPSHOT_GATE.reset()


GET_ROUTES = [
    (equals("/api/spike-curve"), _serve_spike_curve),
]
