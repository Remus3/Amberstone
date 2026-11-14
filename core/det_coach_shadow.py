"""core/det_coach_shadow.py - fail-soft B1 deterministic-coaching validation writer.

This is the "do-not-flip-blind" validation substrate. resolve_choices() in
dashboard/_deterministic_coaching.py REPLACES the coach's native A/B choices
with the deterministic DS-matchup choices whenever the latter are non-empty;
the discarded native choices are otherwise unrecorded, so the live flip can
never be validated against what Haiku would have offered. This module appends
one JSON line per distinct coarse game state capturing BOTH surfaces (the
deterministic choices/callouts/lead AND the native choices that were thrown
away) so the flip can be audited offline, WITHOUT changing any live output.

Mirrors core.ds_coach_shadow: same fail-soft contract (never raises), same
default-path-under-data layout, same best-effort engine-version stamp.

Every record line is strict JSON with LF endings (no bare NaN / Infinity
token), and the dedup check, the append and the sig update run under one lock
(s144 true-audit, S144-T-50): game_time_s / level / item_count outside their
vocabulary are logged as null, a choice / callout entry strict JSON cannot
carry is dropped (not the whole record), a non-list payload is an empty list
and a non-dict lead_projection an empty dict, and enemy_champions must be a
list / tuple holding at least one real name.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.det_coach_shadow")

# Default shadow path - project root is two levels above this file (core/).
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "det_coach_shadow.jsonl"

# Per-target dedup. The dashboard polls /api/state every ~500ms, so without
# this the same coarse state would be logged ~2x/sec. Keyed by str(target_path)
# so an explicit test path and the live default each dedup independently.
_LAST_SIG: dict[str, str] = {}

# Serializes the dedup check, the append and the sig update. Concurrent
# /api/state builds both passed an unlocked check and both appended: measured
# at audit time, 9833 of 60723 live rows repeated the previous row's sig,
# 9784 of them within 10 ms and 1072 written out of order (s144 true-audit F1).
_LOCK = threading.Lock()

# Field vocabularies (s144 true-audit), the same bounds as the sibling
# core.live_benchmark_band_shadow. _MAX_ITEMS is generous on purpose: the
# caller passes len(items) and a live row has never exceeded the 7 slots.
_MAX_CHAMPION_CHARS = 64
_MAX_MODE_CHARS = 32
_MIN_LEVEL = 1
_MAX_LEVEL = 30
_MAX_ITEMS = 100
_MAX_GAME_TIME_S = 10 ** 6


def _label(value, max_chars: int) -> str | None:
    """A stripped non-blank str of at most ``max_chars``, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_chars:
        return None
    return text


def _count(value, lo: int, hi: int) -> int | None:
    """An int (not bool) or integral finite float in lo..hi, as an int."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        n = value
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            return None
        n = int(value)
    else:
        return None
    return n if lo <= n <= hi else None


def _clock(value) -> int | float | None:
    """A game time in 0.._MAX_GAME_TIME_S seconds (int kept int), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= _MAX_GAME_TIME_S else None
    if isinstance(value, float) and math.isfinite(value) and 0.0 <= value <= _MAX_GAME_TIME_S:
        return value + 0.0  # -0.0 -> 0.0
    return None


_UNCARRIED = object()


def _strict_copy(value):
    """A detached strict-JSON copy of ``value``, or _UNCARRIED.

    A NaN / inf, a set, an arbitrary object or a too-deep nest cannot ride a
    strict JSON line; the round trip also detaches the copy from the caller's
    containers, so the returned record never aliases them."""
    try:
        return json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        return _UNCARRIED


def _clean_list(value) -> list:
    """The strict-JSON entries of a list / tuple; anything else is []."""
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for entry in value:
        copy = _strict_copy(entry)
        if copy is not _UNCARRIED:
            out.append(copy)
    return out


def _clean_dict(value) -> dict:
    """A strict-JSON copy of a dict; a non-dict or uncarriable dict is {}."""
    if not isinstance(value, dict):
        return {}
    copy = _strict_copy(value)
    return copy if isinstance(copy, dict) else {}


def _clean_enemies(value) -> list[str]:
    """The real champion names of a list / tuple, stripped, in order."""
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for entry in value:
        name = _label(entry, _MAX_CHAMPION_CHARS)
        if name is not None:
            out.append(name)
    return out


def log_det_coaching(
    mode: str,
    my_champion: str,
    enemy_champions: list[str] | None,
    *,
    det: dict | None,
    native_choices: list | None,
    game_time_s: float | None = None,
    level=None,
    item_count=None,
    path: Path | None = None,
    now_iso: str | None = None,
) -> dict | None:
    """Append one validation record to the shadow jsonl.

    Returns the record dict on a fresh write, None on a gate miss, a dedup
    skip, or any failure (fail-soft). Never raises - safe on the hot path.

    Gate: ``my_champion`` stripped and 1..64 chars, and ``enemy_champions`` a
    list / tuple with at least one such name (a str is NOT split into
    characters; non-str and blank entries are dropped). ``mode`` 1..32 chars
    stripped, else logged as null. ``game_time_s`` a number in 0..10**6,
    ``level`` 1..30 and ``item_count`` 0..100 (int or integral float), else
    null. ``replaced`` is the truthiness of ``det['choices']``, exactly the
    test resolve_choices uses for the live flip; the recorded choice /
    callout lists keep only the entries strict JSON can carry. A non-str
    ``now_iso`` uses the real clock; ``path`` may be a str.
    """
    try:
        champ = _label(my_champion, _MAX_CHAMPION_CHARS)
        if champ is None:
            return None
        # A real game requires both an operator champion and an enemy comp;
        # anything else is a lobby/idle tick we do not validate.
        enemies = _clean_enemies(enemy_champions)
        if not enemies:
            return None

        det = det if isinstance(det, dict) else {}
        raw_det_choices = det.get("choices")
        replaced = bool(raw_det_choices)
        det_choices = _clean_list(raw_det_choices)
        callouts = _clean_list(det.get("callouts"))
        lead = _clean_dict(det.get("lead_projection"))
        native_list = _clean_list(native_choices)

        mode_label = _label(mode, _MAX_MODE_CHARS)
        gt = _clock(game_time_s)
        level_n = _count(level, _MIN_LEVEL, _MAX_LEVEL)
        items_n = _count(item_count, 0, _MAX_ITEMS)

        target = Path(path) if path is not None else SHADOW_PATH

        gt_bucket = None if gt is None else int(gt // 5)
        sig = str((
            mode_label, champ, tuple(enemies), level_n, items_n,
            gt_bucket, replaced, len(det_choices), len(native_list),
        ))

        try:
            from agents.daemon_slayer import ENGINE_VERSION  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            ENGINE_VERSION = "?"  # type: ignore[assignment]

        with _LOCK:
            if _LAST_SIG.get(str(target)) == sig:
                return None

            if isinstance(now_iso, str):
                ts = now_iso
            else:
                ts = datetime.now(timezone.utc).isoformat()

            record: dict = {
                "ts": ts,
                "mode": mode_label,
                "my_champion": champ,
                "enemy_champions": enemies,
                "game_time_s": gt,
                "level": level_n,
                "item_count": items_n,
                "engine_version": ENGINE_VERSION,
                "replaced": replaced,
                "det_choices": det_choices,
                "callouts": callouts,
                "lead_projection": lead,
                "native_choices": native_list,
            }
            line = json.dumps(record, allow_nan=False)

            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
            _LAST_SIG[str(target)] = sig

        return record

    except Exception:
        log.debug("det_coach_shadow.log_det_coaching failed", exc_info=True)
        return None
