"""core/arena_coach_shadow.py - fail-soft Arena deterministic-vs-Haiku writer.

The Arena sibling of core.aram_coach_shadow: the dashboard builds the
deterministic Arena block and reads the live Haiku block
(data/arena_coaching_data.json), then calls this writer to append ONE JSON
line per distinct coarse game state capturing BOTH columns - WITHOUT changing
any live output. The operator (or a later agreement report) diffs the two
columns to decide whether the deterministic block is safe to flip live.

Mirrors core.aram_coach_shadow: same fail-soft contract (never raises), same
per-path dedup, same default-path-under-data layout. The one deliberate
difference is the dedup sig: Arena rounds legitimately repeat the same action
label ("FIGHT") back to back, so the sig is ROUND-AWARE - each round re-logs
even when the label repeats (the ARAM sig has no round).

GATE (item-386 lesson): logs ONLY a real in-game tick - lc["champion"]
present. The stale coach artifact keeps `champion` after a game ends, so the
gate keys on the LIVECLIENT champion (populated only during a live game),
never logging a lobby / idle / Champ0 row.

FOCUS BOARD COLUMN (RM-844, SHADOW-ONLY): each fresh row also carries
``focus_board`` - the DS focus board's top ``kill_order`` pick for the live
roster (core.focus_board_live, in-process, cached + throttled, engine loaded
off this thread) beside the rule's pick read back from
``deterministic.target_priority``, plus where the board ranks the rule's pick.
The ``deterministic`` column is untouched, so the rule stays authoritative and
the served coach never changes. Built only after the dedup check (one
column per written row; dedup ticks only prefetch or re-check, RM-854 below).
Any adapter failure becomes a
``status`` + note in the column, never a dropped row. ``RC_FOCUS_BOARD_SHADOW=0``
omits the column (the row keeps its pre-RM-844 shape).

READY BOARDS RECORDED ONCE (RM-854)
    The board is read with ``board_for_lc(..., background=True)``: a cached
    board or ``pending`` at once, the compute on the adapter's daemon worker,
    never on this (state-builder) thread. The dedup runs before the column, so
    a row written while the board was not ready yet (``warming`` /
    ``throttled`` / ``pending``, ``focus_board_live.TRANSIENT_STATUSES``)
    used to keep that status for good. Now the status written per target is
    remembered; on a dedup tick whose last row was transient the board is read
    again, and the first settled answer (``ok``, or a settled no-board) is
    written ONCE as a full row marked ``"focus_board_relog": true`` (same tick
    key; the next tick dedups as before, so it is never duplicated). Every
    other dedup tick only ``prefetch``es the latest roster, so the next row's
    board is usually ready on its first write and a re-log stays rare.
    Alternative rejected: folding a coarse board status into the dedup sig -
    it writes a new row on EVERY status change (ready -> throttled -> ready
    on a roster change), duplicating the deterministic-vs-Haiku sample with
    no new information. The marker lets the agreement report drop the
    re-logged row from its sample.

ROW CONTRACT (s144 true-audit, S144-T-1601..1606; the family contract of
core.hz_build_shadow / core.macro_response_shadow)
    One writer at a time: the dedup check, the board read, the append and
    the dedup update run under ``_LOCK``, so two /api/state builders on the
    dashboard's ThreadingHTTPServer cannot both write one tick. The row is
    strict JSON (``allow_nan=False``): a NaN or an unserialisable object in
    a block column refuses the row with a WARNING, while one in the
    shadow-only ``focus_board`` column turns that column into an ``error``
    status and the row still lands. ``round`` is None, an int, a finite
    float or a string; text columns, the champion and each enemy entry are
    capped at ``_MAX_TEXT``, ``enemy_comp`` at ``_MAX_ENEMIES`` entries and
    ``choices`` at ``_MAX_CHOICES``. Rows are LF-terminated bytes; a torn
    tail is terminated before the next row. A failed write WARNs once per
    ``_WARN_INTERVAL_S`` per target and does not advance the dedup. The
    return value is the row as written (decoded back), never the caller's
    objects.
"""

from __future__ import annotations

import json
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("rc.arena_coach_shadow")

# Default shadow path - project root is two levels above this file (core/).
_APP_DIR = Path(__file__).parent.parent
SHADOW_PATH: Path = _APP_DIR / "data" / "arena_coach_shadow.jsonl"

# Per-target dedup, keyed by str(target_path) so an explicit test path and the
# live default each dedup independently. The dashboard polls /api/state every
# ~500ms; without this the same coarse state would be logged ~2x/sec.
_LAST_SIG: dict[str, str] = {}

# RM-854: the focus_board status of the row last written per target ("" when
# the column was omitted), so a not-yet-ready row is re-logged once.
_LAST_FB_STATUS: dict[str, str] = {}

# S144-T-1601: one writer at a time, so the dedup check, the append and the
# dedup update are one step for every thread of the dashboard process.
_LOCK = threading.Lock()

# S144-T-1606: the longest text value a row carries (a coach line is a
# sentence or two; anything longer is upstream junk, kept as a prefix), and
# the list caps (Arena carries the widest enemy roster; an A/B is a handful
# of choices).
_MAX_TEXT = 2000
_MAX_ENEMIES = 16
_MAX_CHOICES = 8

# S144-T-1605: a failing write WARNs at most once per key per interval.
_WARN_INTERVAL_S = 60.0
_WARN_AT: dict[str, float] = {}
_now = time.monotonic

# Mirrors core.focus_board_live.TRANSIENT_STATUSES (kept literal so this module
# never imports the adapter on its own import path; a test pins the two equal).
_TRANSIENT_FB = frozenset({"warming", "throttled", "pending"})

# The live Arena artifact fields captured per side, in artifact order
# (the ``current.update({...})`` block in coaches/arena_coach.py). Used to
# normalize BOTH blocks so a partial
# dict still records every column (missing -> "" / [] for choices). ``choices``
# (the deterministic + native A/B array) was added so the shadow row carries the
# WHOLE coach block for the operator to eyeball before a live flip - mirroring
# the ARAM shadow schema.
_BLOCK_KEYS = (
    "action",
    "round_strategy",
    "fight_rule",
    "augment_advice",
    "anvil_advice",
    "target_priority",
    "risk",
    "choices",
)


def _norm_block(block: object) -> dict:
    """Return the block as a normalized dict, fail-soft.

    Every string column coerces to a stripped str ("" for missing / non-str);
    ``choices`` is the one list-typed column and keeps its list (a non-list /
    missing choices -> []). A malformed side still records a complete (empty)
    column rather than blocking the row. Only the known keys are kept (the live
    artifact carries many more fields). Text is capped at ``_MAX_TEXT`` and
    ``choices`` at ``_MAX_CHOICES`` entries (a new list, never the caller's).
    """
    src = block if isinstance(block, dict) else {}
    out: dict = {}
    for key in _BLOCK_KEYS:
        val = src.get(key)
        if key == "choices":
            out[key] = val[:_MAX_CHOICES] if isinstance(val, list) else []
        else:
            out[key] = val.strip()[:_MAX_TEXT] if isinstance(val, str) else ""
    return out


def _round(value: object) -> int | float | str | None:
    """The round label as a JSON-safe scalar: an int, a finite float or a
    string capped at ``_MAX_TEXT``; None for anything else (bool, NaN,
    +/-Infinity, bytes, a container, an arbitrary object)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return value[:_MAX_TEXT]
    return None


def _enemy_comp(value: object) -> list[str]:
    """Verbatim best-effort comp: callers pass either plain names or dict
    entries; str() covers both (the agreement report normalizes downstream).
    Falsy entries are skipped, and so is an entry whose truth test or str()
    raises; each entry is capped at ``_MAX_TEXT``, the list at
    ``_MAX_ENEMIES``. A non-list is []."""
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for entry in value:
        if len(out) >= _MAX_ENEMIES:
            break
        try:
            if entry:
                out.append(str(entry)[:_MAX_TEXT])
        except Exception:  # noqa: BLE001 - one junk entry never drops the row
            continue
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


# RM-844: the rule's kill-order line is "Kill {name} first - ..." (both shapes
# of core.arena_target_rule.target_priority); the rule's pick is read back from
# it, so the rule module itself stays untouched.
_RULE_PICK_RE = re.compile(r"^Kill (.+?) first(?:\s|$)")


def _rule_pick(target_line: object) -> str:
    """The champion the target_priority rule names, or "" when unparseable."""
    if not isinstance(target_line, str):
        return ""
    m = _RULE_PICK_RE.match(target_line.strip())
    return m.group(1).strip() if m else ""


def _name_key(text: object) -> str:
    """Case- and punctuation-insensitive name key ("Kai'Sa" == "Kaisa")."""
    if not isinstance(text, str):
        return ""
    return "".join(ch for ch in text.casefold() if ch.isalnum())


def _focus_board_column(det: dict, lc: dict, mode_key: str) -> dict | None:
    """RM-844 SHADOW column: the focus board's top pick beside the rule's pick.

    None when the kill switch is off. Never raises: an adapter that cannot be
    imported or that raises becomes a ``status`` + note, never a dropped row.
    ``agree`` is None unless both picks exist; ``rule_pick_board_rank`` is the
    rule pick's index in the board's ``kill_order`` (None when not on it).
    """
    rule_pick = _rule_pick(det.get("target_priority"))
    try:
        from core import focus_board_live  # lazy: keeps DS off this import path
    except Exception as exc:
        log.debug("arena_coach_shadow: focus board adapter import failed",
                  exc_info=True)
        fb: dict = {"status": "unavailable", "notes": [
            f"focus board adapter could not load ({type(exc).__name__})"]}
    else:
        try:
            if not focus_board_live.enabled():
                return None
            # RM-854: a cached board or ``pending``, never a compute here.
            fb = focus_board_live.board_for_lc(lc, mode_key, background=True)
        except Exception as exc:
            log.debug("arena_coach_shadow: focus board failed", exc_info=True)
            fb = {"status": focus_board_live.STATUS_ERROR, "notes": [
                f"focus board failed ({type(exc).__name__}) - no board"]}
    if not isinstance(fb, dict):
        fb = {"status": "error", "notes": ["focus board returned no result"]}

    top = fb.get("top_kill") if isinstance(fb.get("top_kill"), dict) else {}
    board_pick = str(top.get("champion_name") or "")[:_MAX_TEXT]
    rank = None
    if rule_pick:
        want = _name_key(rule_pick)
        ids = fb.get("kill_order") if isinstance(fb.get("kill_order"), list) else []
        names = (fb.get("kill_order_names")
                 if isinstance(fb.get("kill_order_names"), list) else [])
        for i, cid in enumerate(ids):
            name = names[i] if i < len(names) else cid
            if want in (_name_key(cid), _name_key(name)):
                rank = i
                break
    column: dict = {
        "rule_pick": rule_pick,
        "board_pick": board_pick,
        "agree": (rank == 0) if (rule_pick and board_pick) else None,
        "rule_pick_board_rank": rank,
    }
    for key, val in fb.items():
        column.setdefault(key, val)
    return column


def _safe_focus_board_column(det: dict, lc: dict, mode_key: str) -> dict | None:
    """``_focus_board_column`` with its own guard: a failure is a status in
    the column, never a dropped row. S144-T-1603: a column that is not strict
    JSON (a NaN, an Infinity or an unserialisable value in the adapter's
    answer) becomes an ``error`` column too, so the deterministic-vs-Haiku
    sample still lands."""
    try:
        column = _focus_board_column(det, lc, mode_key)
        if column is not None:
            json.dumps(column, allow_nan=False)
        return column
    except Exception as exc:
        log.debug("arena_coach_shadow: focus board column failed", exc_info=True)
        return {"rule_pick": _rule_pick(det.get("target_priority"))[:_MAX_TEXT],
                "board_pick": "", "agree": None,
                "rule_pick_board_rank": None, "status": "error",
                "notes": [f"focus board column failed ({type(exc).__name__})"]}


def _fb_status(fb_col: dict | None) -> str:
    """The column's status ("" when the column is omitted)."""
    if not isinstance(fb_col, dict):
        return ""
    status = fb_col.get("status")
    return status if isinstance(status, str) else ""


def _prefetch_board(lc: dict, mode_key: str) -> None:
    """RM-854: feed the adapter's worker the latest roster on a dedup tick.
    Non-blocking, never raises."""
    try:
        from core import focus_board_live  # lazy: keeps DS off this import path
        focus_board_live.prefetch(lc, mode_key)
    except Exception:
        log.debug("arena_coach_shadow: focus board prefetch failed",
                  exc_info=True)


def log_arena_coach(
    det_block: object,
    live_block: object,
    lc: object,
    mode_key: str,
    *,
    round_label=None,
    path: Path | None = None,
    now_iso: str | None = None,
) -> dict | None:
    """Append one deterministic-vs-Haiku Arena record to the shadow jsonl.

    Returns the record dict on a fresh write, None on a gate miss, a dedup
    skip, or any failure (fail-soft). Never raises - safe on the hot path.

    Args:
        det_block: the deterministic Arena block (the seven fields).
        live_block: the live Haiku block read from
            data/arena_coaching_data.json (same seven fields, plus extras we
            drop).
        lc: the liveclient_summary() dict. The gate + champ + enemy_comp are
            read from here. A non-dict / no-champion lc is gated out.
        mode_key: dashboard mode_key (expected "arena"; recorded verbatim).
        round_label: the Arena round the tick belongs to; part of the dedup
            sig so each round re-logs even when the action label repeats.
        path: jsonl target override (test seam).
        now_iso: ISO timestamp override (test seam).

    """
    try:
        # Live-game gate (item-386): only a real in-game liveclient tick
        # carries lc["champion"]. The stale coach file keeps `champion` after
        # a game ends, so champion presence on the coach side is NOT enough.
        if not isinstance(lc, dict):
            return None
        champ = lc.get("champion")
        if not champ or not isinstance(champ, str) or not champ.strip():
            return None
        champ = champ.strip()[:_MAX_TEXT]

        # Verbatim best-effort comp (S144-T-1606: capped, a junk entry
        # skipped). Mirrors aram_coach_shadow.
        enemy_comp = _enemy_comp(lc.get("enemy_team"))

        det = _norm_block(det_block)
        live = _norm_block(live_block)
        rnd = _round(round_label)
        mode_s = str(mode_key or "")[:_MAX_TEXT]

        target = path if path is not None else SHADOW_PATH

        # Round-aware coarse-state dedup: idle ticks within a round dedup; a
        # new round OR a deterministic action transition re-logs. The round is
        # in the sig because Arena repeats action labels across rounds and
        # each round's side-by-side is a distinct validation sample.
        sig = str((mode_s, champ, str(rnd or ""), det["action"]))
        tkey = str(target)

        # S144-T-1601: the dedup check, the board read, the append and the
        # dedup update are one step per process.
        with _LOCK:
            relog = False
            if _LAST_SIG.get(tkey) == sig:
                if _LAST_FB_STATUS.get(tkey, "") not in _TRANSIENT_FB:
                    _prefetch_board(lc, mode_key)
                    return None
                # RM-854: this state's row went out before its board was
                # ready. Write it again ONCE, on the first settled answer.
                fb_col = _safe_focus_board_column(det, lc, mode_key)
                status = _fb_status(fb_col)
                if not status or status in _TRANSIENT_FB:
                    return None
                relog = True
            else:
                # RM-844 shadow column, AFTER the dedup check so the board is
                # read once per written row (RM-854: a cached read, never a
                # compute).
                fb_col = _safe_focus_board_column(det, lc, mode_key)

            ts = now_iso if now_iso is not None else datetime.now(timezone.utc).isoformat()

            record: dict = {
                "ts": str(ts)[:_MAX_TEXT],
                "mode": mode_s,
                "champ": champ,
                "round": rnd,
                "enemy_comp": enemy_comp,
                "deterministic": det,
                "live_haiku": live,
            }
            if fb_col is not None:
                record["focus_board"] = fb_col
            if relog:
                record["focus_board_relog"] = True

            try:
                text = json.dumps(record, allow_nan=False)
            except (TypeError, ValueError) as exc:
                # S144-T-1602: a NaN or an unserialisable object inside a
                # block column is refused, never written as non-strict JSON.
                _warn_once("encode", "arena coach shadow row refused", exc)
                return None

            try:
                _append_line(target, (text + "\n").encode("utf-8"))
            except OSError as exc:
                # S144-T-1605: visible, and the dedup stays open so the next
                # tick retries.
                _warn_once("write:" + tkey, "arena coach shadow write failed",
                           exc)
                return None
            _LAST_SIG[tkey] = sig
            _LAST_FB_STATUS[tkey] = _fb_status(fb_col)

        return json.loads(text)

    except Exception as exc:  # noqa: BLE001 - fail-soft hot-path contract
        _warn_once("unexpected", "arena coach shadow failed", exc)
        return None


__all__ = ["SHADOW_PATH", "log_arena_coach"]
