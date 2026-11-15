"""core/ds_coach_shadow.py - fail-soft DS-coach shadow-log writer.

Appends one JSON line per call to a .jsonl file so deterministic DS-coach
hints can be analysed offline WITHOUT affecting live coaching output.

Builders are injected at call-time so this module is testable without the
sibling generator modules (core.ds_antitank_hint, core.ds_scaling_hint),
which are built in parallel slices and may not exist at import time.

Every record line is strict JSON with LF endings (no bare NaN / Infinity
token), written under one module lock (s144 true-audit cycle 464): the
champion must be a real name or nothing is logged and no builder runs, a str
enemy comp is never split into letters, enemy entries are stripped real
names, mode / game_time_s outside their vocabulary are logged as null, and a
hint strict JSON cannot carry is logged as {} instead of a broken line. The
builders receive the same cleaned values the record carries. Same field
bounds as the sibling core.det_coach_shadow.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.ds_coach_shadow")

# Default shadow path - project root is two levels above this file (core/)
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "ds_coach_hints_shadow.jsonl"

# Serializes the append. The caller holds its own coach lock, but that lock
# is per coach instance, not per file; this one is per process, matching the
# sibling shadow writers (core.det_coach_shadow, core.hz_choice_shadow).
_LOCK = threading.Lock()

_MAX_CHAMPION_CHARS = 64
_MAX_MODE_CHARS = 32
_MAX_GAME_TIME_S = 10 ** 6


def _label(value, max_chars: int) -> str | None:
    """A stripped non-blank str of at most ``max_chars``, else None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or len(text) > max_chars:
        return None
    return text


def _clock(value) -> int | float | None:
    """A game time in 0.._MAX_GAME_TIME_S seconds (int kept int), else None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= _MAX_GAME_TIME_S else None
    if isinstance(value, float) and math.isfinite(value) and 0.0 <= value <= _MAX_GAME_TIME_S:
        return value + 0.0  # -0.0 -> 0.0
    return None


def _clean_enemies(value) -> list[str]:
    """The real champion names of a list / tuple, stripped, in order.

    A str (or bytes, dict, set, generator, number) is NOT an enemy comp:
    ``list("Malphite")`` used to log eight one-letter enemies."""
    if not isinstance(value, (list, tuple)):
        return []
    out = []
    for entry in value:
        name = _label(entry, _MAX_CHAMPION_CHARS)
        if name is not None:
            out.append(name)
    return out


def _clean_hint(value) -> dict:
    """A detached strict-JSON copy of a builder's dict, else {}.

    A NaN / inf, a set or an arbitrary object inside the hint cannot ride a
    strict JSON line, and a non-dict result is not a hint."""
    if not isinstance(value, dict):
        return {}
    try:
        copy = json.loads(json.dumps(value, allow_nan=False))
    except (TypeError, ValueError, RecursionError):
        log.debug("ds_coach_shadow: hint not strict-JSON carriable - logged as {}")
        return {}
    return copy if isinstance(copy, dict) else {}


def log_coach_hints(
    mode: str,
    my_champion: str,
    enemy_champions: list[str] | None,
    *,
    game_time_s: float | None = None,
    antitank_builder=None,
    scaling_builder=None,
    path: Path | None = None,
    now_iso: str | None = None,
) -> dict | None:
    """Append one hint record to the shadow jsonl.

    Returns the record dict (equal to the written line) on success, None on a
    gate miss or any failure (fail-soft). Never raises - safe to call from
    the hot coach path.

    Gate: ``my_champion`` stripped and 1..64 chars, else nothing is logged
    and no builder runs. ``enemy_champions`` a list / tuple; non-str, blank
    and over-long entries are dropped, anything else is []. ``mode`` 1..32
    chars stripped, else null. ``game_time_s`` a number (not bool) in
    0..10**6, else null. A builder that raises drops the whole record. A
    non-str ``now_iso`` uses the real clock; ``path`` may be a str.
    """
    try:
        champ = _label(my_champion, _MAX_CHAMPION_CHARS)
        if champ is None:
            return None

        # Resolve builders lazily; swallow missing-module errors
        if antitank_builder is None:
            try:
                from core.ds_antitank_hint import build_antitank_hint as antitank_builder  # noqa: PLC0415
            except Exception:  # noqa: BLE001
                log.debug("ds_antitank_hint unavailable - skipping antitank hint")
                return None

        if scaling_builder is None:
            try:
                from core.ds_scaling_hint import build_scaling_hint as scaling_builder  # noqa: PLC0415
            except Exception:  # noqa: BLE001
                log.debug("ds_scaling_hint unavailable - skipping scaling hint")
                return None

        # Resolve engine version best-effort
        try:
            from agents.daemon_slayer import ENGINE_VERSION  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            ENGINE_VERSION = "?"  # type: ignore[assignment]

        if isinstance(now_iso, str):
            ts = now_iso
        else:
            ts = datetime.now(timezone.utc).isoformat()
        mode_label = _label(mode, _MAX_MODE_CHARS)
        gt = _clock(game_time_s)

        # Each builder gets its own copy so neither can mutate the other's
        # input or the recorded list.
        enemies = _clean_enemies(enemy_champions)
        antitank = _clean_hint(antitank_builder(champ, list(enemies), mode_label))
        scaling = _clean_hint(scaling_builder(champ, list(enemies), mode_label, gt))

        record: dict = {
            "ts": ts,
            "mode": mode_label,
            "my_champion": champ,
            "enemy_champions": enemies,
            "game_time_s": gt,
            "engine_version": ENGINE_VERSION,
            "antitank": antitank,
            "scaling": scaling,
        }
        line = json.dumps(record, allow_nan=False)

        target = Path(path) if path is not None else SHADOW_PATH
        with _LOCK:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")

        return record

    except Exception:
        log.debug("ds_coach_shadow.log_coach_hints failed", exc_info=True)
        return None
