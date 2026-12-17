"""
core/augment_external_source.py - external Mayhem/Arena augment win-rate prior.

Cold-start substrate for the augment recommender (CLAUDE.md #88, plan
`Desktop/MAYHEM_AUGMENT_RECOMMENDER_PLAN_2026-05-17.md` S4, Option B).

RC's own ingested augment history is extremely sparse (Task-1 audit
2026-05-17: 13 Mayhem matches, ~48 tracked-player augment-instances over a
~199-augment pool -> per-augment n_own ~ 0-2). The recommender therefore
bootstraps from an external per-augment marginal win-rate prior and blends
toward own-history as ingest grows (`w = n_own/(n_own+K)`).

Source (validated + LOCKED 2026-05-17 - do not re-research): Overlay App E's
unauthenticated data backend. Plain GET, no params, public cert, BunnyCDN
~1h. The `overlay app E` HTML is bot-protected; this data host is not.

  GET https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/aram_mayhem_augments
  GET https://data.v2.iesdev.com/api/v1/query_objects/prod/lol/arena_augments

Response: ``{"data": [ {augment_id, patch, dt, stats:{win_rate, num_games,
num_win_games, pick_rate, tier, augment_stage_stats:[per-round], ...}}, ...],
"meta": {count, generated_at, ...}}``. `augment_id` is a numeric **string**
that maps 1:1 to Riot augment ids (== `playerAugment{i}` ints in
`lcu_match_detail`, == `cherry-augments.json` `id`).

Caching contract (S4): patch-pinned snapshot alongside `arena_augments.json`
at ``data/daemon_slayer/<rc_patch>/<mode>_augment_stats.json``. Refresh
trigger = patch flip (a new patch dir simply has no file -> fetch). Network
failure degrades to the last cached snapshot; nothing cached -> an empty
table (the recommender then falls back to the LLM prompt path). This module
never raises into its callers except via the explicit `refresh_cache`
``force`` path.
"""
from __future__ import annotations

import http.client
import json
import logging
import math
import re
import threading
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from core.failed_load_gate import FailedLoadGate
from core.polled_json import atomic_write_json, read_json_dict
from lib.wiki_consent import WikiFetchRefused, open_consented

_log = logging.getLogger("rc.augment_external_source")

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_DS_DATA_DIR = _PROJECT_ROOT / "data" / "daemon_slayer"
_PATCH_FILE = _DS_DATA_DIR / "current.txt"

_BASE = "https://data.v2.iesdev.com/api/v1/query_objects/prod/lol"
MAYHEM_ENDPOINT = f"{_BASE}/aram_mayhem_augments"
ARENA_ENDPOINT = f"{_BASE}/arena_augments"

_ENDPOINTS = {"mayhem": MAYHEM_ENDPOINT, "arena": ARENA_ENDPOINT}

_SCHEMA = 1
_HTTP_TIMEOUT_S = 15.0
_USER_AGENT = "rc-augment-source/1"
# Cap on a response body from a host RC does not own. The two real payloads
# are well under 2 MB (cherry-augments.json is 568 entries, the Overlay App E table
# ~199 augments), so 32 MB is generous headroom that still bounds memory.
_MAX_BODY_BYTES = 32 * 1024 * 1024

# Process cache: (mode -> AugmentPriorTable), mtime-gated like
# daemon_slayer_resolver so a patch flip / external refresh is picked up
# without a restart.
_lock = threading.Lock()
_cache: dict[str, "AugmentPriorTable"] = {}
_cache_mtime: dict[str, float] = {}

# RM-450: a NETWORK failure used to be cached as the degraded table under an
# unchanged mtime (-1 when no snapshot exists yet), so the prior stayed empty
# until restart. It is now served during a backoff window and the fetch is
# retried at most once per window. The window is written against the tick:
# one attempt against a dead host blocks the caller for up to _HTTP_TIMEOUT_S
# (15 s), and the arena coach reaches get_priors + get_augment_meta from its
# augment-select handling on a ~20 s vision cadence. A 5 s window (the gate's
# file-loader default) would let nearly every tick pay a full timeout on EACH
# source; 300 s caps the cost at one timeout per source per 5 minutes (at most
# ~10 percent of wall time in the worst case) while a transient outage still
# heals within the same game. The gate blocks only the network: a snapshot
# written by another process inside the window is read at once (mtime check).
_NETWORK_RETRY_AFTER_S = 300.0
_PRIORS_GATES: dict[str, FailedLoadGate] = {}
_priors_degraded: set[str] = set()


class AugmentSourceError(RuntimeError):
    """Raised only by ``refresh_cache(..., force=True)`` so an explicit
    operator/tool refresh surfaces failures. The normal ``get_priors`` path
    swallows errors and degrades to cache/empty."""


@dataclass(frozen=True)
class AugmentPriorTable:
    """Immutable per-augment external prior. Lookups accept int or str
    augment ids (callers hold ints from ``playerAugment{i}``)."""

    mode: str
    rc_patch: str = ""
    source_patch: str = ""
    source_generated_at: str = ""
    fetched_at: str = ""
    # augment-id (str) -> {win_rate, num_games, num_win_games, pick_rate,
    #                      tier, stage_win_rate:{stage(str): wr}}
    augments: dict[str, dict] = field(default_factory=dict)

    @property
    def has_data(self) -> bool:
        return bool(self.augments)

    @property
    def count(self) -> int:
        return len(self.augments)

    def _row(self, augment_id) -> Optional[dict]:
        if augment_id is None:
            return None
        return self.augments.get(str(augment_id))

    def win_rate(self, augment_id: int | str | None) -> Optional[float]:
        """External marginal win-rate for an augment, or None if unknown."""
        row = self._row(augment_id)
        if not row:
            return None
        return _finite(row.get("win_rate"))

    def num_games(self, augment_id: int | str | None) -> int:
        row = self._row(augment_id)
        if not row:
            return 0
        n = row.get("num_games")
        return int(n) if isinstance(n, (int, float)) else 0

    def stage_win_rate(self, augment_id: int | str | None, stage: int | str) -> Optional[float]:
        """Per-Mayhem-round (1-5) win-rate, for optional round-aware
        sharpening. None if absent."""
        row = self._row(augment_id)
        if not row:
            return None
        return _finite((row.get("stage_win_rate") or {}).get(str(stage)))


# S144-Q-485: current.txt names ONE directory under the DS data root
# ("16.21.1"). The token is joined onto that root for the priors / meta cache
# READ and WRITE, so "../x", "a/b", "C:x" or "." reads as no patch instead of
# a path outside the root (the first character is never a dot and no
# separator or colon is allowed, so "." and ".." cannot match). utf-8-sig:
# a pointer saved with a BOM (PS 5.1 -Encoding UTF8) is the patch, not a new
# "\ufeff<patch>" cache dir.
_PATCH_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z._-]{0,63}")


def _current_patch() -> str:
    try:
        patch = _PATCH_FILE.read_text(encoding="utf-8-sig").strip()
    except (OSError, UnicodeDecodeError):
        # LANE 8 CYCLE 33: UnicodeDecodeError is a ValueError, NOT an OSError,
        # so a non-UTF-8 current.txt used to escape this function and every
        # "never raises" accessor below it. Same class core/polled_json.py
        # fixed in cycle 24; fixed at the root here rather than by widening a
        # caller's handler, which is what that module's comment warns about.
        return ""
    if not _PATCH_RE.fullmatch(patch):
        return ""
    return patch


def _reject_non_finite(token: str):
    """json.loads parse_constant hook - see the call site in _http_get."""
    raise AugmentSourceError(f"non-finite JSON literal {token!r} in payload")


def _finite(value) -> Optional[float]:
    """Coerce to a finite float, or None. The last line that can keep a
    NaN/Infinity out of the scorer when it came from a snapshot written
    before the parse_constant guard above existed - read_json_dict goes
    through a plain json.loads, which ACCEPTS those literals."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    return f if math.isfinite(f) else None


def _as_int(value, default: int = 0) -> int:
    """Tolerant numeric coercion for a field on a payload RC does not own.

    LANE 8 CYCLE 33: this feed demonstrably string-encodes numbers -
    `augment_id` arrives as a numeric STRING - so bare int() on a sibling
    field was a live ValueError waiting on an upstream formatting choice
    ("1500.0" and "n/a" both proven). A wrong-typed COUNT must not cost the
    win rate that row exists to carry, so it degrades to `default`; the one
    field whose absence still drops the row is win_rate itself, asserted in
    tests/test_augment_external_source_hardening.py.
    """
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        try:
            return int(float(value.strip()))
        except (TypeError, ValueError):
            return default
    return default


def _as_float(value, default: float = 0.0) -> float:
    """Tolerant float twin of `_as_int`. Same rationale."""
    if isinstance(value, bool):
        return default
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except (TypeError, ValueError):
            return default
    return default


def _cache_path(mode: str, patch: str) -> Path:
    return _DS_DATA_DIR / patch / f"{mode}_augment_stats.json"


def _http_get(url: str, timeout_s: float):
    """One-shot HTTPS GET -> parsed JSON (dict or list). Encapsulated so
    tests can monkey-patch this rather than urllib internals (riot_api
    pattern). Raises AugmentSourceError on any failure.

    Opens through ``lib.wiki_consent.open_consented`` (RM-1441): a url
    naming the League wiki host, or an endpoint answering with a redirect
    into it, is refused before any wiki socket opens unless a consent record
    exists. The bare urllib opener this replaced followed that 3xx."""
    req = urllib.request.Request(
        url,
        headers={"Accept": "application/json", "User-Agent": _USER_AGENT},
        method="GET",
    )
    try:
        with open_consented(req, timeout=timeout_s) as r:
            if r.status != 200:
                raise AugmentSourceError(f"{url} -> HTTP {r.status}")
            # LANE 8 CYCLE 33: bounded. This is a third-party host RC does
            # not control, and a bare r.read() would buffer whatever it
            # chose to send into a coach-path process that runs for days.
            # Read one byte past the cap so an over-cap body is detectable
            # rather than silently truncated into a JSON parse error.
            body = r.read(_MAX_BODY_BYTES + 1)
            if len(body) > _MAX_BODY_BYTES:
                raise AugmentSourceError(
                    f"{url} body too large (over {_MAX_BODY_BYTES} bytes)"
                )
    except AugmentSourceError:
        raise
    except WikiFetchRefused as exc:
        # A RuntimeError, so without this it escaped get_priors' and
        # get_augment_meta's never-raises boundary (AugmentSourceError only).
        raise AugmentSourceError(f"{url} refused: {exc}") from exc
    except (urllib.error.URLError, http.client.HTTPException, OSError,
            TimeoutError, ValueError) as exc:
        # RM-1442: urllib lets getresponse() and read() errors through
        # unwrapped, and BadStatusLine / LineTooLong / IncompleteRead are
        # HTTPException, NOT OSError; a read on a closed response raises
        # ValueError. Either escaped get_priors' and get_augment_meta's
        # never-raises boundary (AugmentSourceError only) and skipped the
        # RM-450 backoff gate.
        raise AugmentSourceError(f"{url} fetch failed: {exc}") from exc
    try:
        # LANE 8 CYCLE 33: parse_constant fires on exactly the three
        # NON-STANDARD literals json.loads accepts by default - NaN,
        # Infinity, -Infinity. They must die at the door, because
        # isinstance(float("nan"), float) is True so a non-finite survives
        # every type check below, every comparison against it is False so
        # the recommender's ranking degrades SILENTLY rather than failing,
        # and json.dumps re-emits it as a bare NaN token (allow_nan
        # defaults True) which makes the written cache file invalid JSON.
        # the ``parse_constant=_reject_non_finite`` call in
        # core/synergy_external_source.py is the twin that already guards
        # this; found by grepping this root cause, not by reading.
        return json.loads(body, parse_constant=_reject_non_finite)
    except (json.JSONDecodeError, ValueError) as exc:
        raise AugmentSourceError(f"{url} bad JSON: {exc}") from exc


def _http_get_json(url: str, timeout_s: float) -> dict:
    """GET expecting a JSON object (win-rate API path)."""
    data = _http_get(url, timeout_s)
    if not isinstance(data, dict):
        raise AugmentSourceError(f"{url} top-level is {type(data).__name__}, want dict")
    return data


def _normalize(mode: str, rc_patch: str, raw: dict) -> dict:
    """External payload -> on-disk snapshot schema. Tolerant of missing
    sub-fields; an augment row with no usable win_rate is dropped (so the
    recommender's "unknown -> no external prior" path is exercised)."""
    rows = raw.get("data")
    if not isinstance(rows, list):
        raise AugmentSourceError("payload.data is not a list")
    meta = raw.get("meta") if isinstance(raw.get("meta"), dict) else {}
    augments: dict[str, dict] = {}
    source_patch = ""
    for r in rows:
        if not isinstance(r, dict):
            continue
        aid = r.get("augment_id")
        if aid is None:
            continue
        aid = str(aid).strip()
        if not aid:
            continue
        st = r.get("stats") if isinstance(r.get("stats"), dict) else {}
        # win_rate is the ONE field whose absence drops the row: a count that
        # will not coerce degrades to 0 (see _as_int), but a missing or
        # non-finite win rate must not become a silent 0.0 that scores as a
        # 0-percent augment. _finite also rejects bool, which isinstance
        # (int, float) would have accepted as 0/1.
        wr = _finite(st.get("win_rate"))
        if wr is None:
            continue
        if not source_patch and isinstance(r.get("patch"), str):
            source_patch = r["patch"]
        stage_wr: dict[str, float] = {}
        for s in st.get("augment_stage_stats") or []:
            if not isinstance(s, dict):
                continue
            stg = s.get("augment_stage")
            swr = s.get("win_rate")
            if stg is not None and isinstance(swr, (int, float)):
                stage_wr[str(stg)] = float(swr)
        augments[aid] = {
            "win_rate": float(wr),
            "num_games": _as_int(st.get("num_games")),
            "num_win_games": _as_int(st.get("num_win_games")),
            "pick_rate": _as_float(st.get("pick_rate")),
            "tier": st.get("tier"),
            "stage_win_rate": stage_wr,
        }
    if not augments:
        raise AugmentSourceError("payload yielded zero usable augment rows")
    return {
        "schema": _SCHEMA,
        "mode": mode,
        "endpoint": _ENDPOINTS.get(mode, ""),
        "rc_patch": rc_patch,
        "source_patch": source_patch,
        "source_generated_at": str(meta.get("generated_at") or ""),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "count": len(augments),
        "augments": augments,
    }


def _table_from_snapshot(mode: str, snap: dict) -> AugmentPriorTable:
    augs = snap.get("augments")
    return AugmentPriorTable(
        mode=mode,
        rc_patch=str(snap.get("rc_patch") or ""),
        source_patch=str(snap.get("source_patch") or ""),
        source_generated_at=str(snap.get("source_generated_at") or ""),
        fetched_at=str(snap.get("fetched_at") or ""),
        augments=augs if isinstance(augs, dict) else {},
    )


def refresh_cache(
    mode: str = "mayhem",
    *,
    force: bool = False,
    timeout_s: float = _HTTP_TIMEOUT_S,
) -> AugmentPriorTable:
    """Ensure a snapshot exists for the current RC patch and return its
    table. Patch-pinned: if the file already exists for this patch and
    ``force`` is False, no network call is made (refresh trigger = patch
    flip per S4). With ``force=True`` a failed fetch raises
    AugmentSourceError; without it, fetch failure degrades to the last
    cached snapshot (any patch) or an empty table."""
    return _refresh_priors(mode, force=force, timeout_s=timeout_s, gate=None)[0]


def _refresh_priors(
    mode: str,
    *,
    force: bool,
    timeout_s: float,
    gate: Optional[FailedLoadGate],
    honour_backoff: bool = True,
) -> tuple[AugmentPriorTable, bool]:
    """``refresh_cache`` body -> (table, degraded). With a ``gate`` (the
    get_priors path) the network is skipped inside its backoff window and a
    failure warns once per streak; without one (the explicit refresh path)
    every call attempts the fetch and warns, as before RM-450."""
    if mode not in _ENDPOINTS:
        raise AugmentSourceError(f"unknown mode {mode!r}")
    patch = _current_patch()
    path = _cache_path(mode, patch) if patch else None

    if path and path.exists() and not force:
        snap = read_json_dict(path)
        if snap.get("augments"):
            if gate is not None:
                gate.record_success()
            return _table_from_snapshot(mode, snap), False
        # present-but-corrupt -> fall through to re-fetch

    if gate is not None and honour_backoff and not gate.should_attempt():
        return _load_degraded(mode), True

    try:
        raw = _http_get_json(_ENDPOINTS[mode], timeout_s)
        snap = _normalize(mode, patch, raw)
    except AugmentSourceError as exc:
        if force:
            raise
        if gate is None or gate.record_failure():
            _log.warning("augment_external_source: %s refresh failed (%s); degrading", mode, exc)
        else:
            _log.debug("augment_external_source: %s refresh still failing (%s)", mode, exc)
        return _load_degraded(mode), True

    if gate is not None:
        gate.record_success()
    if path is not None:
        try:
            atomic_write_json(path, snap)
        except OSError as exc:  # cache write best-effort; still return data
            _log.warning("augment_external_source: cache write failed: %s", exc)
    return _table_from_snapshot(mode, snap), False


def _newest_populated_snapshot(filename: str) -> Optional[tuple[Path, dict]]:
    """(path, snapshot) for the newest-by-mtime ``<patch>/<filename>`` that
    actually carries augments, or None.

    P2-5: the newest file used to win on mtime ALONE, so a present-but-empty
    snapshot (a valid ``{}`` or a 0-byte file left by a crash or a touch) in
    the current patch dir shadowed an older populated one, and the degraded
    path served an empty table while good data sat on disk.
    """
    cands: list[tuple[float, Path]] = []
    if _DS_DATA_DIR.exists():
        for patch_dir in _DS_DATA_DIR.iterdir():
            cand = patch_dir / filename
            try:
                cands.append((cand.stat().st_mtime, cand))
            except OSError:
                continue
    for _mtime, cand in sorted(cands, key=lambda c: c[0], reverse=True):
        snap = read_json_dict(cand)
        if snap.get("augments"):
            return cand, snap
    return None


def _load_degraded(mode: str) -> AugmentPriorTable:
    """Last-known populated snapshot for ``mode`` across any patch dir
    (newest by mtime), or an empty table. Used when a live fetch fails."""
    found = _newest_populated_snapshot(f"{mode}_augment_stats.json")
    if found is None:
        return AugmentPriorTable(mode=mode)
    best, snap = found
    _log.info("augment_external_source: degraded to cached %s", best)
    return _table_from_snapshot(mode, snap)


def get_priors(mode: str = "mayhem", *, force_refresh: bool = False) -> AugmentPriorTable:
    """Process-cached accessor for the recommender. mtime-gated against the
    current-patch snapshot so a background refresh / patch flip is picked up
    without a restart. Never raises - degrades to empty on every failure."""
    if mode not in _ENDPOINTS:
        return AugmentPriorTable(mode=mode)
    patch = _current_patch()
    path = _cache_path(mode, patch) if patch else None
    try:
        mtime = path.stat().st_mtime if path and path.exists() else -1.0
    except OSError:
        mtime = -1.0

    with _lock:
        cached = _cache.get(mode)
        gate = _PRIORS_GATES.setdefault(mode, FailedLoadGate(_NETWORK_RETRY_AFTER_S))
        if (
            cached is not None
            and not force_refresh
            and _cache_mtime.get(mode, -2.0) == mtime
            # RM-450: a degraded table is served only inside its backoff.
            and (mode not in _priors_degraded or not gate.should_attempt())
        ):
            return cached

    table, degraded = _refresh_priors(
        mode, force=False, timeout_s=_HTTP_TIMEOUT_S, gate=gate,
        honour_backoff=not force_refresh,
    )

    with _lock:
        _cache[mode] = table
        if degraded:
            _priors_degraded.add(mode)
        else:
            _priors_degraded.discard(mode)
        # Re-stat: refresh_cache may have just written the file.
        try:
            _cache_mtime[mode] = (
                path.stat().st_mtime if path and path.exists() else mtime
            )
        except OSError:
            _cache_mtime[mode] = mtime
    return table


# -- augment metadata (id -> name / rarity / icon) ------------------------
#
# CommunityDragon mirror of the static LCU asset
# `/lol-game-data/assets/v1/cherry-augments.json` - authoritative
# id->{nameTRA, rarity, icon} for the whole Cherry/Mayhem augment universe
# (568 entries; rarity as kSilver/kGold/kPrismatic/kEventChoice/kBronze).
# Complements RC's existing per-patch `arena_augments.json` (220 entries,
# carries `desc` + an int rarity). Used to reconcile a vision-OCR'd
# display name -> numeric id, which then keys both the external WR prior
# (Task 2) and own-history (`playerAugment{i}` ints).

CHERRY_AUGMENTS_URL = (
    "https://raw.communitydragon.org/latest/plugins/"
    "rcp-be-lol-game-data/global/default/v1/cherry-augments.json"
)
_META_SCHEMA = 1

_meta_lock = threading.Lock()
_meta_cache: Optional["AugmentMetaTable"] = None
_meta_cache_mtime: float = -2.0
# RM-450: same backoff contract as _PRIORS_GATES (see _NETWORK_RETRY_AFTER_S).
_META_GATE = FailedLoadGate(_NETWORK_RETRY_AFTER_S)
_meta_degraded = False


def _norm_name(s: str) -> str:
    """Normalize a display name for fuzzy id resolution: lowercase, keep
    only alphanumerics. "Bread And Butter" / "bread-and-butter" / "BREAD
    AND BUTTER!" all collapse to "breadandbutter"."""
    return "".join(ch for ch in str(s).lower() if ch.isalnum())


@dataclass(frozen=True)
class AugmentMetaTable:
    """Immutable id->metadata + a normalized name->id reverse index."""

    rc_patch: str = ""
    fetched_at: str = ""
    # id (str) -> {name, rarity, icon}
    augments: dict[str, dict] = field(default_factory=dict)
    # normalized-name -> id (int)
    _name_index: dict[str, int] = field(default_factory=dict)

    @property
    def has_data(self) -> bool:
        return bool(self.augments)

    @property
    def count(self) -> int:
        return len(self.augments)

    def _row(self, augment_id) -> Optional[dict]:
        if augment_id is None:
            return None
        return self.augments.get(str(augment_id))

    def name(self, augment_id: int | str | None) -> Optional[str]:
        row = self._row(augment_id)
        return row.get("name") if row else None

    def rarity(self, augment_id: int | str | None) -> Optional[str]:
        row = self._row(augment_id)
        return row.get("rarity") if row else None

    def icon_path(self, augment_id: int | str | None) -> Optional[str]:
        row = self._row(augment_id)
        return row.get("icon") if row else None

    def resolve_id(self, display_name: str) -> Optional[int]:
        """Reverse OCR display name -> numeric augment id (normalized
        match), or None if unrecognized."""
        if not display_name:
            return None
        return self._name_index.get(_norm_name(display_name))


def _arena_augments_path(patch: str) -> Path:
    return _DS_DATA_DIR / patch / "arena_augments.json"


def _build_meta(rc_patch: str, cherry: list) -> dict:
    """cherry-augments.json list -> snapshot. Reconciles secondary names
    from RC's existing arena_augments.json (apiName + name) so OCR strings
    in either vocabulary resolve. cherry-augments.json `id` is canonical;
    arena_augments.json only *adds* alias names, never overrides id."""
    augs: dict[str, dict] = {}
    name_index: dict[str, int] = {}
    for x in cherry:
        if not isinstance(x, dict):
            continue
        aid = x.get("id")
        if not isinstance(aid, int):
            continue
        nm = str(x.get("nameTRA") or x.get("simpleNameTRA") or "").strip()
        augs[str(aid)] = {
            "name": nm,
            "rarity": x.get("rarity"),
            "icon": x.get("augmentSmallIconPath") or "",
        }
        if nm:
            name_index.setdefault(_norm_name(nm), aid)

    # Secondary alias source: RC's arena_augments.json (apiName/name).
    arena_path = _arena_augments_path(rc_patch)
    arena = read_json_dict(arena_path)
    for a in arena.get("augments") or []:
        if not isinstance(a, dict):
            continue
        aid = a.get("id")
        if not isinstance(aid, int):
            continue
        for alias in (a.get("name"), a.get("apiName")):
            if alias:
                name_index.setdefault(_norm_name(alias), aid)

    return {
        "schema": _META_SCHEMA,
        "source": CHERRY_AUGMENTS_URL,
        "rc_patch": rc_patch,
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "count": len(augs),
        "augments": augs,
        "name_index": name_index,
    }


def _meta_path(patch: str) -> Path:
    return _DS_DATA_DIR / patch / "cherry_augments.json"


def _table_from_meta_snapshot(snap: dict) -> AugmentMetaTable:
    augs = snap.get("augments")
    idx = snap.get("name_index")
    return AugmentMetaTable(
        rc_patch=str(snap.get("rc_patch") or ""),
        fetched_at=str(snap.get("fetched_at") or ""),
        augments=augs if isinstance(augs, dict) else {},
        _name_index=_index_from_snapshot(idx),
    )


def _index_from_snapshot(idx) -> dict[str, int]:
    """Rebuild the normalized-name -> id reverse index from a cached
    snapshot, dropping entries that will not coerce.

    LANE 8 CYCLE 33: this was `{k: int(v) for k, v in idx.items()}`, so a
    single junk value in a cached cherry_augments.json raised ValueError (or
    TypeError for a dict/list) out of `get_augment_meta`, whose docstring
    calls it a "never-raises accessor". Dropping the bad row costs one OCR
    alias; raising cost the whole augment surface.
    """
    if not isinstance(idx, dict):
        return {}
    out: dict[str, int] = {}
    for k, v in idx.items():
        if isinstance(v, bool) or not isinstance(v, (int, float, str)):
            continue
        try:
            out[str(k)] = int(v)
        except (TypeError, ValueError):
            continue
    return out


def _load_degraded_meta() -> AugmentMetaTable:
    found = _newest_populated_snapshot("cherry_augments.json")
    if found is None:
        return AugmentMetaTable()
    best, snap = found
    _log.info("augment_external_source: degraded to cached meta %s", best)
    return _table_from_meta_snapshot(snap)


def refresh_meta_cache(
    *, force: bool = False, timeout_s: float = _HTTP_TIMEOUT_S
) -> AugmentMetaTable:
    """Patch-pinned cherry-augments.json cache. Same contract as
    `refresh_cache`: file present for current patch + not `force` -> no
    network; fetch failure raises only when `force`, else degrades to the
    last cached snapshot or an empty table."""
    return _refresh_meta(force=force, timeout_s=timeout_s, gate=None)[0]


def _refresh_meta(
    *,
    force: bool,
    timeout_s: float,
    gate: Optional[FailedLoadGate],
    honour_backoff: bool = True,
) -> tuple[AugmentMetaTable, bool]:
    """``refresh_meta_cache`` body -> (table, degraded); gate semantics as in
    ``_refresh_priors`` (RM-450)."""
    patch = _current_patch()
    path = _meta_path(patch) if patch else None

    if path and path.exists() and not force:
        snap = read_json_dict(path)
        # The file must be stamped for the patch it serves. A copy carried
        # forward from an older patch dir (a 16.10.1 stamp sat in every dir up
        # to 16.18.1, found 2026-09-20) is refetched; if that fetch fails, the
        # degraded path below still serves the newest cached copy.
        if snap.get("augments") and snap.get("rc_patch") == patch:
            if gate is not None:
                gate.record_success()
            return _table_from_meta_snapshot(snap), False

    if gate is not None and honour_backoff and not gate.should_attempt():
        return _load_degraded_meta(), True

    try:
        cherry = _http_get(CHERRY_AUGMENTS_URL, timeout_s)
        if not isinstance(cherry, list) or not cherry:
            raise AugmentSourceError("cherry-augments.json not a non-empty list")
        snap = _build_meta(patch, cherry)
    except AugmentSourceError as exc:
        if force:
            raise
        if gate is None or gate.record_failure():
            _log.warning("augment_external_source: meta refresh failed (%s); degrading", exc)
        else:
            _log.debug("augment_external_source: meta refresh still failing (%s)", exc)
        return _load_degraded_meta(), True

    if gate is not None:
        gate.record_success()
    if path is not None:
        try:
            atomic_write_json(path, snap)
        except OSError as exc:
            _log.warning("augment_external_source: meta cache write failed: %s", exc)
    return _table_from_meta_snapshot(snap), False


def get_augment_meta(*, force_refresh: bool = False) -> AugmentMetaTable:
    """Process-cached, mtime-gated, never-raises accessor."""
    global _meta_cache, _meta_cache_mtime, _meta_degraded
    patch = _current_patch()
    path = _meta_path(patch) if patch else None
    try:
        mtime = path.stat().st_mtime if path and path.exists() else -1.0
    except OSError:
        mtime = -1.0

    with _meta_lock:
        if (
            _meta_cache is not None
            and not force_refresh
            and _meta_cache_mtime == mtime
            # RM-450: a degraded table is served only inside its backoff.
            and (not _meta_degraded or not _META_GATE.should_attempt())
        ):
            return _meta_cache

    table, degraded = _refresh_meta(
        force=False, timeout_s=_HTTP_TIMEOUT_S, gate=_META_GATE,
        honour_backoff=not force_refresh,
    )

    with _meta_lock:
        _meta_cache = table
        _meta_degraded = degraded
        try:
            _meta_cache_mtime = (
                path.stat().st_mtime if path and path.exists() else mtime
            )
        except OSError:
            _meta_cache_mtime = mtime
    return table


def reset_cache() -> None:
    """Test hook - clear both process caches (WR prior + metadata)."""
    global _meta_cache, _meta_cache_mtime, _meta_degraded
    with _lock:
        _cache.clear()
        _cache_mtime.clear()
        _PRIORS_GATES.clear()
        _priors_degraded.clear()
    with _meta_lock:
        _meta_cache = None
        _meta_cache_mtime = -2.0
        _meta_degraded = False
        _META_GATE.reset()
