"""User-curated additive build store for Phase 8 SR Draft Theatre.

Operator-additive invariant: builds saved here APPEND to the 3
engine-generated profiles in the SR-draft chooser. They are NEVER
overwritten or auto-edited by the engine, and the engine generator
in `sr_draft_profile.py` does not read or write this store. Merging
happens at the route layer.

Storage: `data/daemon_slayer/user_builds.json`. Single JSON file,
mtime-cached so hand-edits land without RC restart, atomic-written via a
PER-WRITER scratch file (`<name>.<pid>.<token>.tmp`) and `os.replace` with
the Windows WinError 5 backoff. Three properties are load-bearing and each
was absent before the 2026-08-30 audit (lane 8 cycle 22):

  - the scratch name is unique per writer, so two writers cannot truncate
    each other's tmp and publish a torn document;
  - the tmp is unlinked on EVERY failure path, so an exhausted retry does
    not orphan it;
  - the in-memory cache is published ONLY after the replace lands, and the
    mutators work on a private deep copy, so a failed write can never leave
    a build visible that was never saved.

An unparseable store is QUARANTINED (renamed to
`user_builds.corrupt-<stamp>.json`), never overwritten - reads degrade to
empty so the panel still renders, but the operator's bytes survive.

Schema (per build, keyed under `champions[<DisplayName>]`):

  {
    "id":           "<8-char hex>",            # generated on add()
    "label":        "off-meta lethality",      # required, free-form
    "mode":         "sr",                      # always "sr" today
    "role":         "BOTTOM",                  # optional
    "runes": {
      "keystone":   "Hail of Blades",
      "primary":    "Domination",
      "secondary":  "Precision"
    },
    "summoner_spells": [4, 7],                 # [d, f] LCU IDs
    "items":        ["Opportunity", "Edge of Night", ...],
    "notes":        "lethality 3-item rush",   # optional
    "created_at":   1746345600,                # unix seconds
    "updated_at":   1746345600
  }

Top-level file shape:

  {
    "champions": {
      "Tristana": [ {build1}, {build2} ],
      "Jhin":     [ {...} ]
    },
    "_schema_version": 1
  }

API:
  list_for(champion)              -> list of stored builds (raw shape)
  add(champion, build)            -> str (new id)
  update(champion, id, patch)     -> bool (False if id not found)
  delete(champion, id)            -> bool
  format_for_display(build, ...)  -> dict in engine-profile shape, kind="user"

`add` raises `BuildValidationError` (a ValueError) for every caller-facing
rejection. Its `public_message` is RC-authored and safe to return verbatim;
any OTHER exception must be scrubbed before it reaches an HTTP body.

Re-audit 2026-12-04 (s144 true-audit cycle 560, S144-T-2214..2219), each
pinned by tests/test_sr_user_builds_true_audit_s144t560.py:

  - `format_for_display` returns None for a malformed record (items not a
    list of names, runes not an object, a non-str or blank label, a non-str
    id) instead of raising: the chooser merge in dashboard/routes_loadout.py
    runs every record under ONE try, so one raise hid every later build;
  - a summoner-spell pair or created_at that is junk (Infinity, a bool, a
    huge or non-positive number) falls back to the default instead of
    raising OverflowError or being stored as spell id 1;
  - role is capped like every other free-form field, and a non-str item is
    dropped instead of being stored as its Python repr;
  - the store is read as utf-8-sig, so a hand-edit saved with a BOM is read
    rather than quarantined; a read ERROR (a sharing violation) is not
    corruption: it is logged and raised, never quarantined, so no mutator
    writes over a store it could not read; a store removed mid-read is
    empty;
  - a store whose "champions" is not an object is corrupt (quarantined),
    and a champion whose value is not a list reads as no builds and
    refuses add().
"""
from __future__ import annotations

import copy
import json
import logging
import secrets
import time
from pathlib import Path
from threading import RLock
from typing import Any, Optional

from core.polled_json import _replace_with_retry, atomic_write_json

_log = logging.getLogger("rc.sr_user_builds")

_PROJECT_ROOT  = Path(__file__).resolve().parent.parent
_STORE_PATH    = _PROJECT_ROOT / "data" / "daemon_slayer" / "user_builds.json"
_SCHEMA_VERSION = 1

# AUDIT 2026-08-30 (lane 8 cycle 22, W5): this store sits behind an
# UNAUTHENTICATED CRUD route (dashboard/routes_sr_user_builds.py, spliced into
# :8888 by dashboard/_dispatch.py `_gather_get` / `_gather_post`). Nothing
# bounded the champion key, the label, the notes, the item list or the number of builds, so any
# caller on the interface the dashboard binds could grow user_builds.json
# without limit - and the whole file is re-serialized on every single write.
# Caps are generous enough that no honest operator ever meets one.
MAX_CHAMPION_LEN = 64
MAX_LABEL_LEN = 120
MAX_NOTES_LEN = 2000
MAX_ITEMS = 32
MAX_ITEM_NAME_LEN = 64
MAX_BUILDS_PER_CHAMPION = 100
MAX_CHAMPIONS = 500
MAX_MINOR_RUNES = 8
MAX_RUNE_NAME_LEN = 64
MAX_ROLE_LEN = 32
# A spell id at or past this is not a summoner spell (live ids are 4 digits).
_SPELL_ID_LIMIT = 100000
_DEFAULT_SPELLS = (4, 14)
_MALFORMED_CHAMPION = "stored builds for this champion are malformed"
_RUNE_FIELDS = ("keystone", "primary", "secondary")


class BuildValidationError(ValueError):
    """A caller-facing rejection whose message is safe to return verbatim.

    AUDIT 2026-08-30 (lane 8 cycle 22, W4): the route used to answer 400 with
    ``json.dumps({"error": str(exc)})``, the exact un-scrubbed shape
    ``dashboard/_errors.py`` was written to end. Blanket-scrubbing every 400
    would have been worse for the caller though - "internal error" does not
    tell anyone WHICH field was wrong. So validation failures carry an
    explicitly RC-authored ``public_message``; anything else the store raises
    is treated as untrusted and scrubbed.

    Subclasses ValueError so existing ``except ValueError`` callers and tests
    keep working unchanged.
    """

    def __init__(self, public_message: str):
        super().__init__(public_message)
        self.public_message = public_message


def _require_label(value: Any) -> None:
    """Refuse a label that is not a non-blank string.

    S144-R-31 (a3): `add()` checked this but `update()` did not, so a patch of
    `{"label": ""}` blanked a stored build's label. `add()` also read the label
    as `(value or "").strip()`, which raised AttributeError (a 500 at the
    route) on a truthy non-string. Both paths now share this one check.
    """
    if not isinstance(value, str) or not value.strip():
        raise BuildValidationError("build.label required")


# Module-level cache + lock. ThreadingHTTPServer serves multiple GETs
# concurrently; the write path serializes via _STORE_LOCK.
#
# AUDIT 2026-08-30 (lane 8 cycle 22, W2): this was a plain Lock and readers
# did not take it at all. It is an RLock now because the read path legitimately
# nests (list_for -> _load), and a non-reentrant lock would deadlock there.
_STORE_LOCK = RLock()
_CACHE: Optional[dict[str, Any]] = None
_CACHE_MTIME: Optional[int] = None


# -- Public API -------------------------------------------------------


def list_for(champion: str) -> list[dict[str, Any]]:
    """Return all user-curated builds for `champion`. Empty list if none.

    AUDIT 2026-08-30 (lane 8 cycle 22, W2): this read the shared cache with no
    lock while add/update/delete mutated that exact list in place, so a
    concurrent GET could iterate a list another thread was popping from. The
    lock is held across the read AND the copy, so every snapshot corresponds to
    one committed state of the store.
    """
    if not champion:
        return []
    with _STORE_LOCK:
        store = _read_cached_locked()
        builds = (store.get("champions") or {}).get(champion) or []
        if not isinstance(builds, list):
            return []
        # Deep defensive copy so callers can't mutate the cache - a shallow
        # dict() still aliases the nested runes dict + items list.
        return [copy.deepcopy(b) for b in builds if isinstance(b, dict)]


def add(champion: str, build: dict[str, Any]) -> str:
    """Append a new build under `champion`. Returns the generated id.

    `build` must be a dict; missing fields fall back to safe defaults.
    Raises ValueError when `champion` is empty or `build.label` missing.
    """
    if not champion:
        raise BuildValidationError("champion required")
    if len(champion) > MAX_CHAMPION_LEN:
        raise BuildValidationError(
            f"champion name too long (max {MAX_CHAMPION_LEN})")
    if not isinstance(build, dict):
        raise BuildValidationError("build must be a dict")
    _require_label(build.get("label"))

    now = int(time.time())

    with _STORE_LOCK:
        # W2/W7: mutate a PRIVATE copy. The pre-fix code appended straight into
        # the shared cache and only then called _save, so a failed write left a
        # phantom build that every reader could see - and that
        # coaches/rune_pages.py (`_user_builds_for`) would fold into a live rune page.
        store = _load()
        champs = store.setdefault("champions", {})
        if champion not in champs and len(champs) >= MAX_CHAMPIONS:
            raise BuildValidationError(
                f"too many champions stored (max {MAX_CHAMPIONS})")
        existing = champs.setdefault(champion, [])
        if not isinstance(existing, list):
            # S144-T-2219: a hand-edited value that is not a list. Refuse
            # rather than replace it - those are the operator's bytes.
            raise BuildValidationError(_MALFORMED_CHAMPION)
        if len(existing) >= MAX_BUILDS_PER_CHAMPION:
            raise BuildValidationError(
                f"too many builds for {champion} (max {MAX_BUILDS_PER_CHAMPION})")
        new_id = _gen_unique_id(existing)
        existing.append(
            _normalize_record(build, build_id=new_id, now=now, created=True))
        _save(store)
    return new_id


def update(champion: str, build_id: str, patch: dict[str, Any]) -> bool:
    """Merge `patch` fields into the build with `build_id`. Returns
    True if the build existed and was updated. The id, created_at,
    and mode fields are immutable; updated_at is bumped automatically.
    Raises BuildValidationError when the patch carries a `label` that is
    not a non-blank string (a patch without `label` keeps the stored one)."""
    if not champion or not build_id or not isinstance(patch, dict):
        return False
    if "label" in patch:
        _require_label(patch["label"])
    now = int(time.time())
    with _STORE_LOCK:
        # W7: private copy - a failed _save must not leave the edit in memory.
        store = _load()
        builds = (store.get("champions") or {}).get(champion) or []
        if not isinstance(builds, list):
            return False
        for i, b in enumerate(builds):
            if isinstance(b, dict) and b.get("id") == build_id:
                merged = {**b, **patch}
                merged["id"] = build_id  # immutable
                merged["created_at"] = b.get("created_at") or now
                merged["mode"] = "sr"
                merged["updated_at"] = now
                builds[i] = _normalize_record(merged, build_id=build_id, now=now, created=False)
                _save(store)
                return True
    return False


def delete(champion: str, build_id: str) -> bool:
    """Remove the build by id. Returns True if it existed."""
    if not champion or not build_id:
        return False
    with _STORE_LOCK:
        # W7: private copy - a failed _save must not make a build that is
        # still on disk vanish from the in-memory view.
        store = _load()
        builds = (store.get("champions") or {}).get(champion) or []
        if not isinstance(builds, list):
            return False
        for i, b in enumerate(builds):
            if isinstance(b, dict) and b.get("id") == build_id:
                builds.pop(i)
                # Drop the champion entry entirely if it's now empty so the
                # JSON file stays tidy.
                if not builds:
                    store["champions"].pop(champion, None)
                _save(store)
                return True
    return False


def format_for_display(
    build: dict[str, Any],
    *,
    skeleton_split: Optional[dict[str, list[int]]] = None,
    mode_key: str = "sr",
) -> Optional[dict[str, Any]]:
    """Convert a stored build -> the same shape as engine-generated profiles
    (kind="user"). Returns None on a malformed record so the caller can
    skip without crashing the chooser.

    Resolves item display names to ddragon IDs via the existing
    loadout_resolver helper; missing items just don't appear in `item_ids`.
    mode_key picks, per name, an id legal on that mode's map (S144-U-588: a
    base item and its mode mirror share one name, only the id carries
    legality); the store is SR-authored, so it defaults to "sr", and a mode
    with no map (tft, "") falls back to "sr"."""
    if not isinstance(build, dict):
        return None
    label = build.get("label")
    raw_items = build.get("items")
    runes = build.get("runes") or {}
    build_id = build.get("id") or ""
    # S144-T-2214: a malformed record is None, never a raise.
    if (not isinstance(label, str) or not label.strip()
            or not isinstance(raw_items, (list, tuple))
            or not isinstance(runes, dict) or not isinstance(build_id, str)):
        return None
    items = _str_list(raw_items, MAX_ITEM_NAME_LEN, MAX_ITEMS)
    if not items:
        return None
    names = {k: (runes.get(k) if isinstance(runes.get(k), str) else "")
             for k in _RUNE_FIELDS}
    keystone = names["keystone"]
    spells_pair = _spell_pair(build.get("summoner_spells"))
    notes = build.get("notes")
    notes = notes if isinstance(notes, str) else ""

    # Lazy import to avoid circular dependency (loadout_resolver imports
    # lcu_rune_writer, which has heavy module-load side effects).
    try:
        from coaches.loadout_resolver import _MODE_MAP_ID, _resolve_item_ids
        mode = mode_key if mode_key in _MODE_MAP_ID else "sr"
        item_ids = _resolve_item_ids(items, mode)
    except Exception as exc:  # noqa: BLE001
        _log.debug("user-build item-id resolve failed: %s", exc)
        item_ids = []

    skel = _split_skeleton(items, item_ids, skeleton_split)

    return {
        "kind":            "user",
        "key":             build_id,
        "label":           label,
        "description":     notes,
        "champion":        build.get("_champion") or "",
        "keystone":        keystone,
        "runes": {
            "keystone":  keystone,
            "primary":   names["primary"],
            "secondary": names["secondary"],
            "minor_primary":   _str_list(runes.get("minor_primary"),
                                         MAX_RUNE_NAME_LEN, MAX_MINOR_RUNES),
            "minor_secondary": _str_list(runes.get("minor_secondary"),
                                         MAX_RUNE_NAME_LEN, MAX_MINOR_RUNES),
        },
        "summoner_spells": spells_pair,
        "item_skeleton":   skel,
        "build_path":      list(items),
        "item_ids":        item_ids,
        "engine":          None,
        "user": {
            "id":         build_id,
            "role":       build.get("role"),
            "created_at": build.get("created_at"),
            "updated_at": build.get("updated_at"),
            "notes":      notes,
        },
    }


def clear_cache() -> None:
    """Test hook: drop the in-process cache so the next read re-loads from disk."""
    global _CACHE, _CACHE_MTIME
    with _STORE_LOCK:
        _CACHE = None
        _CACHE_MTIME = None


# -- Internals --------------------------------------------------------


def _gen_id() -> str:
    """8-char hex token - short enough for URLs, big enough to avoid
    collisions in practice. Operator never sees these.

    AUDIT 2026-08-30 (lane 8 cycle 22, W8): this docstring read "~16M unique",
    which is the figure for a 3-byte token. `secrets.token_hex(4)` is 4 bytes,
    so the space is 16**8 (about 4.3e9) - the code was fine, the claim was
    wrong by 256x.
    """
    return secrets.token_hex(4)


def _gen_unique_id(existing: list[Any]) -> str:
    """A fresh id that no build in `existing` already uses.

    AUDIT 2026-08-30 (lane 8 cycle 22, W9): `add` never checked. A collision is
    unlikely, but `update`/`delete` both act on the FIRST match, so a duplicate
    id silently edits or removes the wrong build - and nothing would have
    reported it.
    """
    taken = {b.get("id") for b in existing if isinstance(b, dict)}
    for _ in range(16):
        candidate = _gen_id()
        if candidate not in taken:
            return candidate
    raise RuntimeError("could not generate a unique build id")


def _str_list(value: object, max_len: int, max_n: int) -> list[str]:
    """Return the stripped non-blank str entries of a list, each cut to max_len, at most max_n."""
    if not isinstance(value, (list, tuple)):
        return []
    return [x.strip()[:max_len] for x in value
            if isinstance(x, str) and x.strip()][:max_n]


def _spell_pair(value: object) -> list[int]:
    """Return the first two entries as summoner-spell ids, else the default pair (S144-T-2215)."""
    try:
        pair = list(value[:2])
        ids = [int(v) for v in pair]
    except (TypeError, ValueError, OverflowError, KeyError):
        return list(_DEFAULT_SPELLS)
    if (len(ids) < len(_DEFAULT_SPELLS) or any(isinstance(v, bool) for v in pair)
            or not all(0 < v < _SPELL_ID_LIMIT for v in ids)):
        return list(_DEFAULT_SPELLS)
    return ids


def _epoch(value: object, default: int) -> int:
    """Return a positive int or float as int epoch seconds, else default (S144-T-2215)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    try:
        out = int(value)
    except (ValueError, OverflowError):
        return default
    return out if out > 0 else default


def _normalize_record(
    build: dict[str, Any],
    *,
    build_id: str,
    now: int,
    created: bool,
) -> dict[str, Any]:
    """Coerce a build to the canonical schema. Trusts caller for label."""
    runes_in = build.get("runes") or {}
    if not isinstance(runes_in, dict):
        runes_in = {}
    d_spell, f_spell = _spell_pair(build.get("summoner_spells"))
    # W5: bound every free-form field. Truncation rather than rejection for the
    # cosmetic ones - an over-long label is a client bug, not a reason to lose
    # the operator's build.
    # S144-T-2216: only str items (a dict or number used to be stored as its
    # repr), and role is capped like every other free-form field.
    items = _str_list(build.get("items"), MAX_ITEM_NAME_LEN, MAX_ITEMS)
    role = build.get("role")
    role = ((role.strip().upper()[:MAX_ROLE_LEN] or None)
            if isinstance(role, str) else None)
    notes = build.get("notes")
    notes = str(notes).strip()[:MAX_NOTES_LEN] if isinstance(notes, str) else ""
    minor_primary = _str_list(runes_in.get("minor_primary"),
                              MAX_RUNE_NAME_LEN, MAX_MINOR_RUNES)
    minor_secondary = _str_list(runes_in.get("minor_secondary"),
                                MAX_RUNE_NAME_LEN, MAX_MINOR_RUNES)
    return {
        "id":              build_id,
        "label":           str(build.get("label") or "").strip()[:MAX_LABEL_LEN],
        "mode":            "sr",
        "role":            role,
        "runes": {
            "keystone":        str(runes_in.get("keystone")  or "")[:MAX_RUNE_NAME_LEN],
            "primary":         str(runes_in.get("primary")   or "")[:MAX_RUNE_NAME_LEN],
            "secondary":       str(runes_in.get("secondary") or "")[:MAX_RUNE_NAME_LEN],
            "minor_primary":   minor_primary,
            "minor_secondary": minor_secondary,
        },
        "summoner_spells": [d_spell, f_spell],
        "items":           items,
        "notes":           notes,
        "created_at":      now if created else _epoch(build.get("created_at"), now),
        "updated_at":      now,
    }


def _split_skeleton(
    names: list[str],
    ids: list[str],
    cuts: Optional[dict[str, list[int]]],
) -> dict[str, list[dict[str, str]]]:
    """Mirrors sr_draft_profile._split_skeleton. Duplicated rather than
    imported to keep this module independent (tests + circular-import safety)."""
    cuts = cuts or {"start": [0, 2], "core": [2, 4], "final": [4, 6]}
    out: dict[str, list[dict[str, str]]] = {}
    for slot in ("start", "core", "final"):
        rng = cuts.get(slot) or [0, 0]
        try:
            lo, hi = int(rng[0]), int(rng[1])
        except (ValueError, IndexError, TypeError):
            lo, hi = 0, 0
        slice_names = names[lo:hi]
        slice_ids   = ids[lo:hi]
        out[slot] = [
            {"name": n, "id": (slice_ids[i] if i < len(slice_ids) else "")}
            for i, n in enumerate(slice_names)
        ]
    return out


def _empty_store() -> dict[str, Any]:
    return {"champions": {}, "_schema_version": _SCHEMA_VERSION}


def _quarantine_corrupt_store(cause: Exception) -> None:
    """Move an unparseable store aside instead of letting it be overwritten.

    AUDIT 2026-08-30 (lane 8 cycle 22, W1) - the measured chain this ends:
    `_load` swallowed the parse error, returned an EMPTY store, and the next
    `add()` wrote that empty store straight over the file. The operator's
    curated builds were destroyed permanently, and the only trace was a
    `log.warning`. Renaming rather than copying is deliberate: it preserves
    the original bytes exactly, and it makes the quarantine self-limiting,
    because the next `_load` then takes the does-not-exist branch instead of
    re-quarantining the same file on every read.
    """
    stamp = time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    target = _STORE_PATH.with_name(f"user_builds.corrupt-{stamp}.json")
    n = 0
    while target.exists() and n < 100:
        n += 1
        target = _STORE_PATH.with_name(
            f"user_builds.corrupt-{stamp}-{n}.json")
    try:
        _replace_with_retry(_STORE_PATH, target)
    except OSError as exc:
        # Could not move it aside - then it is NOT safe to overwrite either.
        _log.error("user_builds corrupt (%s) and quarantine failed: %s",
                   cause, exc)
        raise
    _log.error("user_builds.json was unparseable (%s); preserved as %s",
               cause, target.name)


def _read_cached_locked() -> dict[str, Any]:
    """Return the SHARED cache dict. Caller MUST hold _STORE_LOCK and must
    treat the result as read-only. Use `_load()` for anything that mutates.

    Raises:
        OSError: the store exists but could not be read (S144-T-2218); it is
            left in place, never quarantined.

    """
    global _CACHE, _CACHE_MTIME
    if not _STORE_PATH.exists():
        return _empty_store()
    try:
        mt = _STORE_PATH.stat().st_mtime_ns
    except OSError:
        mt = None
    if _CACHE is not None and mt == _CACHE_MTIME:
        return _CACHE
    try:
        # S144-T-2217: utf-8-sig, so a BOM-prefixed hand-edit is read.
        raw = json.loads(_STORE_PATH.read_text(encoding="utf-8-sig"))
        # S144-T-2219: a non-object "champions" is as corrupt as a non-object
        # top level - every API dereferenced it as a dict.
        if not isinstance(raw, dict) or not isinstance(
                raw.setdefault("champions", {}), dict):
            raise ValueError("user_builds.json must be an object holding a champions object")
        raw.setdefault("_schema_version", _SCHEMA_VERSION)
    except FileNotFoundError:
        # Removed between exists() and the read: absent, not corrupt.
        return _empty_store()
    except OSError as exc:
        # S144-T-2218: a read ERROR (a sharing violation while an editor or a
        # scanner holds the file) is not corruption. Never quarantine a store
        # that could not be read, and raise so no mutator writes over it.
        _log.warning("user_builds.json unreadable, left in place: %s", exc)
        raise
    except Exception as exc:  # noqa: BLE001
        # W1: preserve before degrading. Reads stay fail-soft (an empty store
        # keeps the panel rendering - feedback_no_reflow_on_data_absence) but
        # the bytes are no longer in the line of fire of the next write.
        _quarantine_corrupt_store(exc)
        raw = _empty_store()
        _CACHE, _CACHE_MTIME = None, None
        return raw
    _CACHE = raw
    _CACHE_MTIME = mt
    return raw


def _load() -> dict[str, Any]:
    """mtime-aware loader returning a PRIVATE deep copy of the store.

    AUDIT 2026-08-30 (lane 8 cycle 22, W2/W7): this used to hand back the
    shared `_CACHE` object and the shared per-champion lists. Mutators then
    edited the cache in place BEFORE the write was committed, so a failed
    `_save` left a phantom build visible to every reader (measured), and
    readers walked a list another thread was popping from. Callers now get a
    copy they own; `_save` is the only thing that publishes a new cache, and
    it does so only after the write has actually landed.
    """
    with _STORE_LOCK:
        return copy.deepcopy(_read_cached_locked())


def _save(store: dict[str, Any]) -> None:
    """Atomic write via core.polled_json (per-writer scratch name, fsync,
    WinError 5 retry, scratch cleanup on failure). Bumps in-memory mtime
    cache to the post-replace mtime so the next _load() doesn't re-parse
    what we just wrote."""
    global _CACHE, _CACHE_MTIME
    try:
        atomic_write_json(_STORE_PATH, store)
    except PermissionError as exc:
        _log.warning("user_builds save retry exhausted: %s", exc)
        raise
    # Publish only after the write has actually landed.
    _CACHE = store
    try:
        _CACHE_MTIME = _STORE_PATH.stat().st_mtime_ns
    except OSError:
        _CACHE_MTIME = None
