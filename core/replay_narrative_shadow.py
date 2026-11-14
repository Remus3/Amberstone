"""core/replay_narrative_shadow.py - fail-soft replay-narrative validation writer.

The do-not-flip-blind validation substrate for the postgame replay coach. The
served path ``coaches/replay_coach.analyze_match`` (Haiku) is currently DORMANT;
this module records, alongside whatever that live coach output would be, what the
DETERMINISTIC narrative builder (core.precomputed_replay_narrative.build_narrative)
produces for the same match, so the precompute path can be validated against real
matches offline BEFORE any flip - WITHOUT changing any live output.

SHADOW-ONLY: nothing here flips the live coach, and this module is not wired into
any served route. It is the recorder, not a flip.

Mirrors core.augment_shadow / core.champ_select_shadow: same fail-soft contract
(never raises), same default-path-under-data layout, same best-effort
engine-version stamp, same per-target dedup, same locked LF append.

Input is read defensively before anything is written:
  * match_id must be a non-blank str of at most _MAX_MATCH_ID_CHARS once
    stripped; anything else is a gate miss. The stripped id is what is written
    and what the dedup keys on.
  * ok is True only for a real ``True``; summary is a str or ""; key_moments and
    lessons are a list or tuple or []; grade and native are a dict or {}.
  * every value is copied into a detached, strict-JSON shape: a NaN / inf is
    written as null, and a value JSON cannot carry (a set, an object, a cycle,
    a non-str dict key, a nest past _MAX_DEPTH) becomes null in place, so one
    bad value costs that value, never the row.

Dedup is CONSECUTIVE per target: a row is skipped when its match_id equals the
last row written to that target in this process. A, B, A writes three rows.

Rows are appended as LF-terminated ASCII bytes under one process lock, so
concurrent threads cannot interleave a row, lose one, or both pass the dedup
check, and an append never re-reads the corpus (an undecodable byte already in
the file cannot block later rows). A torn last line left by a crash mid-append
is closed with a newline before the next row, so it costs one row, not two. A
failed write is logged once at WARNING per target until a write to that target
succeeds, and does not take the dedup slot.
"""
from __future__ import annotations

import json
import logging
import math
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.replay_narrative_shadow")

# Default shadow path - project root is two levels above this file (core/).
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "replay_narrative_shadow.jsonl"

# Per-target dedup. Keyed by str(target_path) so an explicit test path and the
# live default each dedup independently. Holds the last match_id written.
_LAST_SIG: dict[str, str] = {}

# Targets whose last write failed and has already been warned about.
_WARNED: set[str] = set()

# One lock for the dedup check, the append and both containers above: a Windows
# append is not atomic, and check-then-write must not interleave.
_LOCK = threading.Lock()

# A Riot match id is ~20 chars ("NA1_" + digits); 128 is generous headroom.
_MAX_MATCH_ID_CHARS = 128

# Narrative blobs are a few levels deep; anything deeper is not a narrative.
_MAX_DEPTH = 32

# Ints outside the signed 64-bit range are not narrative numbers; past about
# 4300 digits json.dumps cannot even render one (sys int_max_str_digits).
_INT_MIN = -(2 ** 63)
_INT_MAX = 2 ** 63 - 1


def _match_id(value: object) -> str | None:
    """The stripped plain-str match id, or None when it is unusable."""
    if not isinstance(value, str):
        return None
    mid = str.strip(value)
    if not mid or len(mid) > _MAX_MATCH_ID_CHARS:
        return None
    return mid


def _jsonable(value: object, depth: int = 0, seen: frozenset = frozenset()):
    """A detached strict-JSON copy of ``value``; what JSON cannot carry is None.

    None / bool / str pass; an int passes inside the signed 64-bit range; a
    float passes only when finite. A dict keeps its str keys; a list or tuple
    becomes a list. A subclass of any of these is read by its stored value or
    content through the base type, never through an override. An
    out-of-range int (JSON cannot always render one, and no reader holds one
    exactly), a non-finite float, a cycle, a nest past _MAX_DEPTH and every
    other type become None."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, str):
        return str.__str__(value)
    if isinstance(value, int):
        n = int.__index__(value)
        return n if _INT_MIN <= n <= _INT_MAX else None
    if isinstance(value, float):
        return float.__float__(value) if math.isfinite(value) else None
    if depth >= _MAX_DEPTH or id(value) in seen:
        return None
    if isinstance(value, dict):
        inner = seen | {id(value)}
        return {str.__str__(k): _jsonable(v, depth + 1, inner)
                for k, v in dict.items(value) if isinstance(k, str)}
    if isinstance(value, (list, tuple)):
        inner = seen | {id(value)}
        base = list if isinstance(value, list) else tuple
        return [_jsonable(v, depth + 1, inner) for v in base.__iter__(value)]
    return None


def _list(value: object) -> list:
    return _jsonable(value) if isinstance(value, (list, tuple)) else []


def _dict(value: object) -> dict:
    return _jsonable(value) if isinstance(value, dict) else {}


def _torn_tail(target: Path) -> bool:
    """True when the file exists, is non-empty and does not end in a newline."""
    try:
        with target.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            if fh.tell() == 0:
                return False
            fh.seek(-1, os.SEEK_END)
            return fh.read(1) != b"\n"
    except FileNotFoundError:
        return False


def _append_row(target: Path, line: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    lead = b"\n" if _torn_tail(target) else b""
    with target.open("ab") as fh:
        fh.write(lead + line + b"\n")


def _note_failure(path: object, exc: BaseException) -> None:
    """WARNING on the first failure per target, DEBUG after. Never raises.

    The message names the target and the exception type, never the record;
    the attached traceback carries the exception's own text (an OSError's
    path, a ValueError's reason), which the writer never builds from the
    narrative."""
    try:
        tkey = str(path if path is not None else SHADOW_PATH)
        with _LOCK:
            first = tkey not in _WARNED
            _WARNED.add(tkey)
        if first:
            log.warning("replay narrative shadow write to %s failed: %s",
                        tkey, type(exc).__name__, exc_info=exc)
        else:
            log.debug("replay_narrative_shadow.log_replay_narrative failed",
                      exc_info=exc)
    except Exception:  # noqa: BLE001 - logging must not break the caller
        pass


def log_replay_narrative(
    match_id: str,
    narrative: dict | None,
    *,
    native: dict | None = None,
    path: Path | None = None,
    now_iso: str | None = None,
) -> dict | None:
    """Append one replay-narrative validation record to the shadow jsonl.

    Args:
        match_id: the rewind_history.db match id the narrative was built for.
            Stripped; a non-str, blank or over-long id is a gate miss.
        narrative: the dict from core.precomputed_replay_narrative.build_narrative
            (summary / key_moments / lessons / grade). Non-dict coerces to {}.
        native: optional live-coach output (coaches/replay_coach.analyze_match
            shape) to record alongside the deterministic narrative for offline
            comparison. The live path is DORMANT, so this is normally None.
        path: optional explicit shadow path (tests pass their own tmp_path).
        now_iso: optional ISO timestamp override (tests pin this).

    Returns:
        The record dict (detached from the caller's containers) on a fresh
        write, None on a gate miss (unusable match_id), a consecutive dedup
        skip, or any failure (fail-soft). Never raises - safe on any call path.

    """
    try:
        mid = _match_id(match_id)
        if mid is None:
            return None

        narrative = narrative if isinstance(narrative, dict) else {}
        target = path if path is not None else SHADOW_PATH
        tkey = str(target)

        try:
            from agents.daemon_slayer import ENGINE_VERSION  # noqa: PLC0415
        except Exception:  # noqa: BLE001 - the stamp is optional, the row is not
            ENGINE_VERSION = "?"  # type: ignore[assignment]

        ts = now_iso if now_iso is not None else datetime.now(timezone.utc).isoformat()
        summary = narrative.get("summary")

        record: dict = {
            "ts": _jsonable(ts),
            "match_id": mid,
            "engine_version": _jsonable(ENGINE_VERSION),
            "ok": narrative.get("ok") is True,
            "summary": str.__str__(summary) if isinstance(summary, str) else "",
            "key_moments": _list(narrative.get("key_moments")),
            "lessons": _list(narrative.get("lessons")),
            "grade": _dict(narrative.get("grade")),
            "native": _dict(native),
        }

        with _LOCK:
            if _LAST_SIG.get(tkey) == mid:
                return None
            # ensure_ascii (the default) keeps the row 7-bit; allow_nan=False
            # refuses a non-JSON token rather than writing one.
            line = json.dumps(record, allow_nan=False).encode("ascii")
            _append_row(target, line)
            _LAST_SIG[tkey] = mid
            _WARNED.discard(tkey)
        return record

    except Exception as exc:  # noqa: BLE001 - fail-soft on every call path
        _note_failure(path, exc)
        return None
