"""core/aram_coach_shadow.py - fail-soft Stage 2 ARAM deterministic-vs-Haiku writer.

This is the "eyeball them side-by-side" validation substrate for the ARAM
deterministic coach. The dashboard (dashboard/_state_builder.py) builds the
deterministic ARAM block (core.aram_deterministic_coach.build_block) and reads
the live Haiku block (data/aram_coaching_data.json), then calls this writer to
append ONE JSON line per distinct coarse game state capturing BOTH the
deterministic block AND the live Haiku block - WITHOUT changing any live output.
The operator (or a later agreement report) can then diff the two columns to
decide whether the deterministic block is safe to flip live.

Mirrors core.det_coach_shadow: same fail-soft contract (never raises), same
per-path coarse-state dedup (the dashboard polls /api/state ~2x/sec, so without
dedup the same state would spam the jsonl), same default-path-under-data layout.

GATE (item-386 lesson): logs ONLY a real in-game tick - lc["champion"] present.
The stale coach artifact keeps `champion` after a game ends, so we key the gate
on the LIVECLIENT champion (populated only during a live game), never logging a
lobby / idle / Champ0 row.

ROW CONTRACT (s144 true-audit, S144-T-1656..1662; the family contract of
core.arena_coach_shadow, S144-T-1601..1606)
    One writer at a time: the dedup check, the row build, the append and the
    dedup update run under ``_LOCK``, so two /api/state builders on the
    dashboard's ThreadingHTTPServer cannot both write one tick. The live Haiku
    column comes from ``json.loads`` of an artifact (which accepts ``NaN`` /
    ``Infinity`` tokens), so every block value is copied into a detached
    strict-JSON shape VALUE BY VALUE: a non-finite float, an int outside
    int64, or a value JSON cannot carry becomes null in place, a non-str dict
    key is dropped, and a str / int / float / dict / list subclass is read by
    its stored value, never through an overriding method - one junk value
    never loses the row and no bare ``NaN`` token is ever written. Text is
    capped at ``_MAX_TEXT``, containers at ``_MAX_ITEMS`` entries and
    ``_MAX_DEPTH`` levels, ``choices`` at ``_MAX_CHOICES``, ``enemy_comp`` at
    ``_MAX_ENEMIES`` (an entry whose truth test or str() raises is skipped).
    The three rule-input numbers are null when they cannot be read as a finite
    float (an int too big for a float included). Rows are LF-terminated
    bytes; a torn tail is terminated before the next row. A failed write
    WARNs once per ``_WARN_INTERVAL_S`` per target and does not advance the
    dedup. The return value is the row as written (decoded back), never the
    caller's objects.
"""

from __future__ import annotations

import itertools
import json
import logging
import math
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.aram_coach_shadow")

# Default shadow path - project root is two levels above this file (core/).
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "aram_coach_shadow.jsonl"

# Per-target dedup, keyed by str(target_path) so an explicit test path and the
# live default each dedup independently. The dashboard polls /api/state every
# ~500ms; without this the same coarse state would be logged ~2x/sec.
_LAST_SIG: dict[str, str] = {}

# S144-T-1656: one writer at a time, so the dedup check, the append and the
# dedup update are one step for every thread of the dashboard process.
_LOCK = threading.Lock()

# S144-T-1661: the longest text value a row carries (a coach line is a sentence
# or two; anything longer is upstream junk, kept as a prefix), the entries per
# container and the nesting a block value may carry, the A/B choices (a
# handful) and the enemy roster (ARAM fields five; the cap leaves headroom).
_MAX_TEXT = 2000
_MAX_ITEMS = 64
_MAX_DEPTH = 8
_MAX_CHOICES = 8
_MAX_ENEMIES = 16

# S144-T-1657: an int outside int64 is not carried (a JSON reader in another
# language would round or reject it).
_INT_BOUND = 2 ** 63

# S144-T-1660: a failing write WARNs at most once per key per interval.
_WARN_INTERVAL_S = 60.0
_WARN_AT: dict[str, float] = {}
_now = time.monotonic

# The deterministic / live-Haiku fields captured per side, in artifact order.
# Used to normalize BOTH blocks so a partial dict still records every column
# (missing -> "" / {} for reasons / [] for choices). item_extra + objective
# were added R78 (the Haiku-to-ZERO ARAM tail) so the shadow row carries the
# WHOLE coach block for the operator to eyeball before a live flip.
_BLOCK_KEYS = (
    "action",
    "fight_rule",
    "risk",
    "reset_item",
    "item_build",
    "item_build_reasons",
    "choices",
    "item_extra",
    "objective",
)


def _jsonable(value: object, depth: int = 0) -> object:
    """A detached strict-JSON copy of ``value``. Never raises on a value.

    None / bool pass through; a str is capped at ``_MAX_TEXT``; an int is kept
    inside int64 and a float only when finite, else None; a dict keeps its
    str keys (at most ``_MAX_ITEMS``), a list or tuple becomes a list of at
    most ``_MAX_ITEMS`` entries, and a container below ``_MAX_DEPTH`` levels
    is None. Subclasses are read through the base type (``str.__str__``,
    ``int.__index__``, ``float.__float__``, ``dict.items``, ``list.__iter__``),
    so an overriding method is never called. Anything else is None.
    """
    if value is None or value is True or value is False:
        return value
    if isinstance(value, str):
        return str.__str__(value)[:_MAX_TEXT]
    if isinstance(value, int):
        num = int.__index__(value)
        return num if -_INT_BOUND <= num < _INT_BOUND else None
    if isinstance(value, float):
        flt = float.__float__(value)
        return flt if math.isfinite(flt) else None
    if depth >= _MAX_DEPTH:
        return None
    if isinstance(value, dict):
        out: dict = {}
        for key, item in dict.items(value):
            if len(out) >= _MAX_ITEMS:
                break
            if isinstance(key, str):
                out[str.__str__(key)[:_MAX_TEXT]] = _jsonable(item, depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        items = (list.__iter__(value) if isinstance(value, list)
                 else tuple.__iter__(value))
        return [_jsonable(item, depth + 1)
                for item in itertools.islice(items, _MAX_ITEMS)]
    return None


def _norm_block(block: object) -> dict:
    """Return the normalized block as a plain, detached, strict-JSON dict.

    A non-dict input coerces to all-empty fields so a malformed side still
    records a complete (empty) column rather than blocking the row. Only the
    known _BLOCK_KEYS are kept (the live artifact carries many more fields).
    A text column keeps a non-str value verbatim (what Haiku really wrote),
    through ``_jsonable``; None reads "". ``item_build_reasons`` is a dict or
    {}, ``choices`` a list (at most ``_MAX_CHOICES``) or [].
    """
    src = block if isinstance(block, dict) else {}
    out: dict = {}
    for key in _BLOCK_KEYS:
        val = dict.get(src, key)
        if key == "item_build_reasons":
            out[key] = _jsonable(val) if isinstance(val, dict) else {}
        elif key == "choices":
            out[key] = (_jsonable(val)[:_MAX_CHOICES]
                        if isinstance(val, list) else [])
        else:
            out[key] = "" if val is None else _jsonable(val)
    return out


def _norm_number(value: object) -> float | None:
    """Return a real finite float, else None. Never raises.

    Strict on purpose: this mirrors the assembler's own numeric gate, so a
    column here reads exactly as the rule read it. A bool is rejected because
    it is an int in Python and would turn a flag into a measurement, and a
    non-finite float is rejected because json.dumps writes NaN / Infinity as
    bare tokens that are not valid JSON - one garbage tick would otherwise
    poison the whole corpus for every reader but json.loads. S144-T-1658: an
    int too big for a float is None (it raised OverflowError and lost the
    row), and a subclass is read by its stored value.
    """
    if isinstance(value, bool):
        return None
    try:
        if isinstance(value, int):
            out = float(int.__index__(value))
        elif isinstance(value, float):
            out = float.__float__(value)
        else:
            return None
    except (OverflowError, ValueError, TypeError):
        return None
    return out if math.isfinite(out) else None


def _norm_count(value: object) -> int | None:
    """Return a whole-number count as an int, else None. Never raises."""
    num = _norm_number(value)
    if num is None or num != int(num):
        return None
    return int(num)


def _lc_hp_pct(lc: dict) -> float | None:
    """Self HP percent 0..100 off the liveclient tick, or None. Never raises.

    Kept DISTINCT from the recorded ``hp_pct`` column: the assembler prefers the
    coach artifact's own hp_pct and only falls back to this ratio, so the two
    have different provenance and can disagree. Recording an lc-derived percent
    under the name of the value the rule actually consumed would silently
    manufacture the attribution this instrumentation exists to make honest.
    """
    cur = _norm_number(dict.get(lc, "hp"))
    mx = _norm_number(dict.get(lc, "hp_max"))
    if mx is None or mx <= 0 or cur is None:
        return None
    pct = 100.0 * cur / mx
    return pct if 0.0 <= pct <= 150.0 else None


def _enemy_comp(value: object) -> list[str]:
    """Verbatim best-effort comp: callers pass plain names or dict entries;
    str() covers both (the agreement report normalizes downstream). Falsy
    entries are skipped, and so is an entry whose truth test or str() raises;
    a str is read by value; each entry is capped at ``_MAX_TEXT``, the list
    at ``_MAX_ENEMIES``. A non-list is []."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in list.__iter__(value):
        if len(out) >= _MAX_ENEMIES:
            break
        try:
            text = (str.__str__(entry) if isinstance(entry, str)
                    else (str(entry) if entry else ""))
        except Exception:  # noqa: BLE001 - one junk entry never drops the row
            continue
        if text:
            out.append(text[:_MAX_TEXT])
    return out


def _warn_once(key: str, what: str, exc: BaseException) -> None:
    """WARNING once per key per ``_WARN_INTERVAL_S``, DEBUG otherwise. Never
    raises; the message carries the exception class and text only."""
    try:
        now = _now()
        last = _WARN_AT.get(key)
        if last is not None and now - last < _WARN_INTERVAL_S:
            log.debug("%s: %s: %s", what, type(exc).__name__, exc)
            return
        _WARN_AT[key] = now
        log.warning("%s (%s: %s); rows are dropped until it recovers",
                    what, type(exc).__name__, exc)
    except Exception:  # noqa: BLE001 - logging must not break the hot path
        return


def _append_line(target: Path, line: bytes) -> None:
    """Append one LF-terminated row as bytes. A file whose last byte is not
    LF (a crash mid-append) is terminated first, so the torn row stays one
    unreadable line instead of swallowing the new one. Raises OSError."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a+b") as fh:
        fh.seek(0, 2)
        end = fh.tell()
        if end:
            fh.seek(end - 1)
            if fh.read(1) != b"\n":
                line = b"\n" + line
        fh.write(line)


def log_aram_coach(
    det_block: object,
    live_block: object,
    lc: object,
    mode_key: str,
    *,
    path: Path | None = None,
    now_iso: str | None = None,
    hp_pct: object = None,
    wave_pct: object = None,
    low_enemy_count: object = None,
) -> dict | None:
    """Append one deterministic-vs-Haiku ARAM record to the shadow jsonl.

    Returns the record dict on a fresh write, None on a gate miss, a dedup
    skip, or any failure (fail-soft). Never raises - safe on the hot path.

    Args:
        det_block: the deterministic block from
            core.aram_deterministic_coach.build_block (the _BLOCK_KEYS fields).
        live_block: the live Haiku block read from
            data/aram_coaching_data.json (same fields, plus extras we drop).
        lc: the liveclient_summary() dict. The gate + champ + enemy_comp are
            read from here. A non-dict / no-champion lc is gated out.
        mode_key: dashboard mode_key (expected "aram"; recorded verbatim).
        path: jsonl target override (test seam).
        now_iso: ISO timestamp override (test seam).
        hp_pct: the self-HP percent decide_action was given, 0..100.
        wave_pct: the minion-wave position decide_action was given, 0..100.
        low_enemy_count: the low-HP enemy count decide_action was given.

    The three rule inputs are recorded, never consumed: they do not enter the
    dedup signature and they change no verdict. They exist because the agreement
    residual between the two columns is quantised to exactly one ladder tier -
    the shape of the single wave_pct shift operator - and no mismatch in this
    log could be attributed to the state that produced it while the raw
    decide_action inputs were absent from every row. Each degrades to null
    independently, so a partial read still yields an attributable row.

    """
    try:
        # Live-game gate (item-386): only a real in-game liveclient tick carries
        # lc["champion"]. The stale coach file keeps `champion` after a game
        # ends, so champion presence on the coach side is NOT sufficient.
        if not isinstance(lc, dict):
            return None
        champ = dict.get(lc, "champion")
        if not isinstance(champ, str):
            return None
        champ = str.strip(champ)[:_MAX_TEXT]
        if not champ:
            return None

        enemy_comp = _enemy_comp(dict.get(lc, "enemy_team"))

        det = _norm_block(det_block)
        live = _norm_block(live_block)
        mode_s = str(mode_key or "")[:_MAX_TEXT]

        target = path if path is not None else SHADOW_PATH
        tkey = str(target)

        # Coarse-state dedup: champ + enemy comp + the deterministic action
        # (the field the operator watches transition). Idle ticks dedup; a real
        # coaching transition (action change, comp change) re-logs. Mirrors the
        # det_coach_shadow coarse-sig approach (no game_time bucket here - the
        # ARAM block has no reliable server-side game-time, and action change is
        # the meaningful signal).
        sig = str((mode_s, champ, tuple(enemy_comp), det["action"]))

        # S144-T-1656: the dedup check, the row build, the append and the
        # dedup update are one step per process.
        with _LOCK:
            if _LAST_SIG.get(tkey) == sig:
                return None

            ts = now_iso if now_iso is not None else datetime.now(timezone.utc).isoformat()

            record: dict = {
                "ts": str(ts)[:_MAX_TEXT],
                "mode": mode_s,
                "champ": champ,
                "enemy_comp": enemy_comp,
                "deterministic": det,
                "live_haiku": live,
                "hp_pct": _norm_number(hp_pct),
                "wave_pct": _norm_number(wave_pct),
                "low_enemy_count": _norm_count(low_enemy_count),
                "lc_hp_pct": _lc_hp_pct(lc),
            }

            try:
                text = json.dumps(record, allow_nan=False)
            except (TypeError, ValueError) as exc:
                # Unreachable after _jsonable; kept so a future column that
                # skips it is refused, never written as non-strict JSON.
                _warn_once("encode", "aram coach shadow row refused", exc)
                return None

            try:
                _append_line(target, (text + "\n").encode("utf-8"))
            except OSError as exc:
                # S144-T-1660: visible, and the dedup stays open so the next
                # tick retries.
                _warn_once("write:" + tkey, "aram coach shadow write failed",
                           exc)
                return None
            _LAST_SIG[tkey] = sig

        # S144-T-1662: the row as written, never the caller's objects.
        return json.loads(text)

    except Exception as exc:  # noqa: BLE001 - fail-soft hot-path contract
        _warn_once("unexpected", "aram coach shadow failed", exc)
        return None


__all__ = ["SHADOW_PATH", "log_aram_coach"]
