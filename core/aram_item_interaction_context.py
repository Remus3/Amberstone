"""RM-111 consumer-side loader for the ARAM item-interaction snapshot.

WHAT
    ``core/aram_item_interaction.py`` mines the local ARAM corpus for
    ``(enemy-comp-shape x item x purchase-timing) -> outcome``. That aggregation
    walks ~2000 matches worth of timeline frames and is FAR too slow for a live
    coach tick, so it is precomputed OFFLINE to
    ``data/coaching/aram_item_interaction.json`` by
    ``tools/aram_item_interaction_precompute.py``. This module is the read side:
    a module-level memoised index over that snapshot plus a render-side cue
    function.

    The snapshot is a TRACKED artifact (2026-07-30). It used to be gitignored,
    which meant the deterministic ``item_build_reasons`` coverage in
    ``dashboard/_deterministic_coaching.py`` existed only on the machine that
    ran the precompute, and the absence degraded to ``{}`` at three stacked
    fail-soft layers without a single log line. Tracking it is the only option
    that survives a clean checkout: the precompute's sole input,
    ``data/rewind_history.db``, is 1.87 GB and permanently gitignored, so
    regeneration from tracked inputs is impossible.
    ``tests/test_aram_item_interaction_snapshot_tracked.py`` pins this.

PRECEDENT
    Mirrors ``core/aram_balance_context.py`` (snapshot read once at import,
    render-side mode-gated function, fail-soft to empty, ``_ARAM_MODES``
    frozenset gate) and ``core/death_patterns_loader.py`` (offline-precomputed
    JSON out of ``data/coaching/``).

HARD FIREWALL (inherited from the aggregator)
    DESCRIPTIVE / EMPIRICAL ONLY. These cues are "what happened in my own
    games", never an input to ``agents/daemon_slayer`` rank.

RENDER CONTRACT
    ``item_interaction_cues`` returns an entry for EVERY requested item name.
    A cell the snapshot does not carry renders ``CUE_SENTINEL`` ("-") rather
    than being omitted, because the UI reserves the tile caption slot and must
    not reflow on data absence (memory ``feedback_no_reflow_on_data_absence``).
    The whole dict is empty ONLY when there is nothing to render at all:
    non-ARAM mode, no snapshot, or no requested items.

    A cue is a claim about THIS comp at THIS time. When no enemy champion is
    known, or the game clock is not, every item renders the sentinel: zero
    factors would read as the real shape "mixed/fl_none" and a missing clock
    as "early". The aggregator skips such rows for the same reason.

Never raises into a coach tick: every path is fail-soft. ASCII only
(CLAUDE.md hard rule).
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

from core.failed_load_gate import FailedLoadGate

from core.aram_comp_verdict import compute_factors
from core.aram_item_interaction import (
    DEFAULT_TIMING_BUCKETS,
    _timing_bucket,
    champion_names_by_id,
    shape_from_factors,
)

# Rendered in place of a cue when the snapshot has no cell for
# (shape, timing, item). The key is ALWAYS present so the UI slot is stable.
CUE_SENTINEL = "-"

SCHEMA = "aram_item_interaction/v1"

_DEFAULT_PATH = (
    Path(__file__).resolve().parent.parent
    / "data" / "coaching" / "aram_item_interaction.json"
)

# Same gate literal set as core/aram_balance_context.py.
_ARAM_MODES = frozenset(
    ("ARAM", "KIWI", "ARAM_5V5", "ARAM_MAYHEM", "aram", "kiwi")
)

# Module-level memo. ``None`` = not loaded yet (distinct from ``{}`` = loaded
# and empty / unusable). Tests override it via ``_load_index(path=...)``.
_INDEX: Optional[Dict[str, Any]] = None
# RM-439: failure streak for ``_get_index`` (see core/failed_load_gate.py).
_INDEX_GATE = FailedLoadGate()
_log = logging.getLogger(__name__)


def _finite(value: object) -> float | None:
    """``value`` as a finite float, else ``None`` (a bool is not a number)."""
    if isinstance(value, bool):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return out if math.isfinite(out) else None


def _fmt_cue(cell: dict) -> Optional[str]:
    """Render one snapshot cell as a short ASCII tile caption.

    Uses the SHRUNK / SMOOTHED numbers, never the raw winrate. Shapes:

        "58% n=27 +310g"   with a gold-swing reading
        "58% n=27"         when gold_swing is None (window never fully covered)

    ``None`` when the cell is too malformed to render (the caller then falls
    back to ``CUE_SENTINEL``): a winrate outside 0..1, or no games behind it.
    """
    rate = _finite(cell.get("winrate_smoothed"))
    n = _finite(cell.get("n"))
    if rate is None or not 0.0 <= rate <= 1.0 or n is None or n < 1:
        return None
    out = f"{round(rate * 100)}% n={int(n)}"
    swing = _finite(cell.get("gold_swing"))
    if swing is not None:
        out += f" {round(swing):+d}g"
    return out


def _patch_clause(raw: dict) -> str:
    """Render the patch half of the provenance tag, "" when unavailable.

    The corpus is a HISTORICAL blend (it spans many patches and carries no
    games on the patch daemon_slayer currently runs), so a bare "patch=<one>"
    would falsely imply currency. Precedence:

        patch_min != patch_max            -> "patches 13.16-15.17"
        pinned single patch (min == max,
        or only the legacy "patch" field) -> "patch=16.14.1"
        neither                           -> "" (clause omitted)

    ASCII hyphen in the range, never an en-dash (CLAUDE.md hard rule).
    """
    def _str(key: str) -> str:
        val = raw.get(key)
        return val.strip() if isinstance(val, str) and val.strip() else ""

    lo, hi = _str("patch_min"), _str("patch_max")
    if lo and hi:
        return f"patch={lo}" if lo == hi else f"patches {lo}-{hi}"
    pinned = _str("patch") or lo or hi
    return f"patch={pinned}" if pinned else ""


def _load_index(path: Path | str | None = None) -> Dict[str, Any]:
    """Read the snapshot once and build the O(1) lookup structures.

    Returns ``{}`` on ANY failure (absent file, unparseable JSON, unexpected
    shape) so the consumer renders nothing. On success::

        {
          "by_id":       {(shape, timing, item_id): cue_str},
          "by_name":     {(shape, timing, exact_name): cue_str},
          "by_name_ci":  {(shape, timing, lowered_name): cue_str},
          "name_to_id":  {exact_name: item_id},
          "name_ci_to_id": {lowered_name: item_id},
          "provenance":  "own ARAM corpus n=2049 patches 13.16-15.17",
        }

    Cues are pre-rendered at load time so a coach tick is pure dict lookup.
    """
    src = Path(path) if path is not None else _DEFAULT_PATH
    raw, _why = _read_snapshot(src)
    if raw is None:
        return {}
    return _build_index(raw)


def _read_snapshot(src: Path) -> tuple[Optional[dict], str]:
    """``(doc, "")`` for a readable snapshot object carrying a ``cells`` list,
    else ``(None, reason)``. The reason feeds the RM-439 once-per-streak warning;
    ``None`` is a FAILURE (never cached by ``_get_index``), distinct from a
    well-formed snapshot with no usable cells (a legitimate, cacheable ``{}``).
    """
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        return None, f"{type(exc).__name__}: {exc}"
    if not isinstance(raw, dict):
        return None, f"expected a JSON object, got {type(raw).__name__}"
    if raw.get("schema", SCHEMA) != SCHEMA:
        return None, f"schema {raw['schema']!r} is not {SCHEMA!r}"
    if not isinstance(raw.get("cells"), list):
        return None, "no 'cells' list"
    return raw, ""


def _build_index(raw: dict) -> Dict[str, Any]:
    """Build the lookup structures from a snapshot ``_read_snapshot`` accepted."""
    cells = raw["cells"]

    by_id: Dict[tuple, str] = {}
    by_name: Dict[tuple, str] = {}
    by_name_ci: Dict[tuple, str] = {}
    name_to_id: Dict[str, int] = {}
    name_ci_to_id: Dict[str, int] = {}

    for cell in cells:
        if not isinstance(cell, dict):
            continue
        shape = cell.get("shape")
        timing = cell.get("timing")
        name = cell.get("name")
        if not isinstance(shape, str) or not isinstance(timing, str):
            continue
        cue = _fmt_cue(cell)
        if cue is None:
            continue
        item_id = _finite(cell.get("item_id"))
        iid = None if item_id is None else int(item_id)
        if iid is not None:
            by_id[(shape, timing, iid)] = cue
        if isinstance(name, str) and name:
            by_name[(shape, timing, name)] = cue
            by_name_ci.setdefault((shape, timing, name.lower()), cue)
            if iid is not None:
                name_to_id.setdefault(name, iid)
                name_ci_to_id.setdefault(name.lower(), iid)

    if not by_id and not by_name:
        return {}

    matches = _finite(raw.get("matches"))
    bits = ["own ARAM corpus"]
    if matches is not None and matches >= 1:
        bits.append(f"n={int(matches)}")
    clause = _patch_clause(raw)
    if clause:
        bits.append(clause)

    return {
        "by_id": by_id,
        "by_name": by_name,
        "by_name_ci": by_name_ci,
        "name_to_id": name_to_id,
        "name_ci_to_id": name_ci_to_id,
        "provenance": " ".join(bits),
    }


def _get_index() -> Dict[str, Any]:
    """Return the memoised index, loading it on first use.

    RM-439: a FAILED load (unreadable / unparseable / wrong-shape snapshot, or
    an unexpected build error) returns ``{}`` WITHOUT being memoised, so the
    next call after the gate's backoff retries it; it warns once per failure
    streak. A well-formed snapshot with no usable cells is a success and stays
    memoised as ``{}``.
    """
    global _INDEX
    if _INDEX is None:
        if not _INDEX_GATE.should_attempt():
            return {}
        index: Optional[Dict[str, Any]] = None
        try:
            raw, why = _read_snapshot(_DEFAULT_PATH)
            if raw is not None:
                index = _build_index(raw)
        except Exception as exc:  # noqa: BLE001 - must never raise into a coach tick
            why = f"{type(exc).__name__}: {exc}"
        if index is None:
            if _INDEX_GATE.record_failure():
                _log.warning(
                    "aram_item_interaction_context: snapshot %s unavailable (%s) "
                    "- cues render the sentinel, will retry", _DEFAULT_PATH, why,
                )
            return {}
        _INDEX_GATE.record_success()
        _INDEX = index
    return _INDEX


def _is_aram(game_mode: str | None) -> bool:
    if not game_mode:
        return False
    return game_mode in _ARAM_MODES or game_mode.upper() in _ARAM_MODES


def _display_names(enemy_champions: Sequence[Any] | None) -> list:
    """Resolve a mixed sequence of riot champion ids / display names to names.

    An entry that parses as an int is looked up in the patch-current catalog;
    anything else is passed through as a display-name string. Unresolvable
    entries are dropped (``compute_factors`` already skips unknown names).
    """
    names_by_id = champion_names_by_id()
    out: list = []
    for entry in (enemy_champions or []):
        if entry is None:
            continue
        if isinstance(entry, bool):
            continue
        if isinstance(entry, int):
            resolved = names_by_id.get(int(entry))
            if resolved:
                out.append(resolved)
            continue
        text = str(entry).strip()
        if not text:
            continue
        # isdecimal, not isdigit: int() refuses a superscript two.
        if text.isdecimal():
            resolved = names_by_id.get(int(text))
            if resolved:
                out.append(resolved)
            continue
        out.append(text)
    return out


def _comp_shape(enemy_champions: Sequence[Any] | None) -> str | None:
    # None when no champion on the roster is known. A bare string or a
    # non-sequence is not a roster.
    if not isinstance(enemy_champions, (list, tuple, set, frozenset)):
        return None
    factors = compute_factors(_display_names(enemy_champions))
    return shape_from_factors(factors) if factors.get("n") else None


def _timing_label(game_time_s: object) -> str | None:
    """Purchase-timing bucket of the game clock, ``None`` when it is unknown."""
    seconds = _finite(game_time_s)
    return None if seconds is None else _timing_bucket(seconds, DEFAULT_TIMING_BUCKETS)


def item_interaction_cues(
    enemy_champions: Sequence[Any] | None,
    game_time_s: float | None,
    item_names: Sequence[str] | None,
    *,
    game_mode: str | None = None,
) -> Dict[str, str]:
    """Return ``{item_name: cue}`` for the current comp shape + timing bucket.

    ``enemy_champions`` accepts riot numeric champion ids OR display-name
    strings (mixed is fine); ``game_time_s`` selects the purchase-timing
    bucket; ``item_names`` are the display names on the current build path.

    EVERY name in ``item_names`` gets a key. A cell absent from the snapshot
    renders ``CUE_SENTINEL``, and so does every item while the enemy comp or
    the game clock is unknown. The dict is empty only when ``game_mode`` is not
    an ARAM mode, the snapshot is absent / unparseable, or ``item_names`` is
    empty.
    """
    try:
        if not _is_aram(game_mode):
            return {}
        if isinstance(item_names, str):
            return {}
        names = [n for n in (item_names or []) if isinstance(n, str) and n]
        if not names:
            return {}
        index = _get_index()
        if not index:
            return {}
        timing = _timing_label(game_time_s)
        shape = _comp_shape(enemy_champions)

        by_id = index.get("by_id") or {}
        by_name = index.get("by_name") or {}
        by_name_ci = index.get("by_name_ci") or {}
        name_to_id = index.get("name_to_id") or {}
        name_ci_to_id = index.get("name_ci_to_id") or {}

        out: Dict[str, str] = {}
        for name in names:
            cue = None
            if timing is not None and shape is not None:
                iid = name_to_id.get(name)
                if iid is None:
                    iid = name_ci_to_id.get(name.lower())
                if iid is not None:
                    cue = by_id.get((shape, timing, iid))
                if cue is None:
                    cue = by_name.get((shape, timing, name))
                if cue is None:
                    cue = by_name_ci.get((shape, timing, name.lower()))
            out[name] = cue or CUE_SENTINEL
        return out
    except Exception:  # noqa: BLE001 - must never raise into a coach tick
        return {}


def cue_provenance() -> str:
    """Short ASCII provenance tag for the UI, "" when there is no snapshot.

    Example: ``own ARAM corpus n=2049 patches 13.16-15.17``. The corpus spans
    many patches, so the tag carries the RANGE; it collapses to
    ``patch=<p>`` only when the snapshot was pinned to a single patch.
    """
    try:
        return str((_get_index() or {}).get("provenance") or "")
    except Exception:  # noqa: BLE001
        return ""


__all__ = [
    "CUE_SENTINEL",
    "SCHEMA",
    "cue_provenance",
    "item_interaction_cues",
]
