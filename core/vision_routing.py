"""
core/vision_routing.py - cheap-first vision routing helper.

AUDIT 2026-04-28 (proposal 5.2): coaches that need numeric HUD fields
(gold/level/HP/round/stage) should call Tesseract first and only escalate
to Sonnet when the local OCR returns out-of-range or empty.

`read_or_escalate(img_b64, fields, escalate_fn=None)`:
  1. Run `core.vision_tesseract.read_fast_fields` on the requested fields.
  2. Validate against the provided `validators` dict (or built-in
     defaults). Any field that fails validation is "missing".
  3. If all required fields validated, return the dict - no API call.
  4. Otherwise call `escalate_fn(img_b64, missing_fields)`. The caller
     supplies the Sonnet path; this module stays free-of dependency on
     anthropic SDK and per-coach prompts.

Wire-up: LIVE via `modes/shared_vision.py` - the shared vision reader's
`read_tiered()` routes TIERED_FIELDS through read_or_escalate (Sonnet as
escalate_fn, DEFAULT_VALIDATORS merged with per-mode overrides). The
original "unused until TFT vision is restored" note is obsolete - this
module is on the hot vision path for all mode coaches.
(Doc refreshed deep-audit P2-W1-E, 2026-06-11.)
"""
from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from typing import Callable, Dict, Iterable, Optional

_log = logging.getLogger("rc.vision_routing")

# Distinct dropped-key signatures already surfaced at WARNING (RM-01 merge
# scope). Process-lifetime dedupe only - the JSONL shadow row is unconditional.
_WARNED_DROP_SIGS: set = set()


def _is_int_in(v: object, lo: int, hi: int) -> bool:
    """True for a real int in [lo, hi]. A bool is NOT a count (S144-T-1234):
    ``isinstance(True, int)`` holds, so the old validators read True as 1."""
    return isinstance(v, int) and not isinstance(v, bool) and lo <= v <= hi


# Default validators: each takes the field's parsed value and returns
# True if the value is plausible. None always fails.
DEFAULT_VALIDATORS: Dict[str, Callable[[object], bool]] = {
    "gold":   lambda v: _is_int_in(v, 0, 99999),
    "level":  lambda v: _is_int_in(v, 1, 18),
    "hp":     lambda v: _is_int_in(v, 0, 99999),
    "mana":   lambda v: _is_int_in(v, 0, 99999),
    "timer":  lambda v: isinstance(v, str) and ":" in v,
    "kda":    lambda v: isinstance(v, str) and v.count("/") == 2,
    # TFT-specific:
    "stage":  lambda v: isinstance(v, str) and "-" in v,
    "round":  lambda v: _is_int_in(v, 1, 7),
}


def _field_list(raw) -> list:
    """Normalise a ``fields`` / ``shadow_fields`` argument (S144-T-1231).

    A bare str is ONE field name (``list("gold")`` asked OCR and Sonnet for
    "g", "o", "l", "d"); None is no fields; entries that are not a non-empty
    str are skipped; duplicates are dropped keeping first-seen order. A value
    that is not iterable at all is a caller bug and still raises TypeError.
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = (raw,)
    out: list = []
    for f in raw:
        if isinstance(f, str) and f and f not in out:
            out.append(f)
    return out


def _passes(check, value, field: str) -> bool:
    """Run one validator; a validator that raises (or whose answer has no
    truth value) is a miss, never a crash of the vision read (S144-T-1230).
    No validator = accepted as-is, as documented."""
    if check is None:
        return True
    try:
        return bool(check(value))
    except Exception as exc:  # noqa: BLE001 - caller-supplied callable
        _log.debug("vision_routing: validator for %r raised %s; "
                   "treating the field as a miss", field, type(exc).__name__)
        return False


def _str_keyed(raw) -> Optional[dict]:
    """The escalation answer as a dict of str keys, or None when it is not
    an answer at all (S144-T-1229 / S144-T-1232).

    The direct reader path returns ``json.loads(raw)``, which can be a list,
    a str or a number; ``.items()`` on that raised AttributeError out of
    read_or_escalate and lost the OCR fields already read. An empty dict is
    not an answer either (nothing came back to merge or compare). A key that
    is not a str can never be a requested field and made the drop path's
    ``sorted()`` raise TypeError, so it is skipped.
    """
    if not isinstance(raw, dict):
        if raw is not None:
            _log.debug("vision_routing: escalation answer is a %s, not a dict;"
                       " ignored", type(raw).__name__)
        return None
    return {k: v for k, v in raw.items() if isinstance(k, str)} or None


def read_or_escalate(
    img_b64: str,
    fields: Iterable[str],
    *,
    escalate_fn: Optional[Callable[[str, list], Optional[dict]]] = None,
    validators: Optional[Dict[str, Callable[[object], bool]]] = None,
    shadow_fields: Optional[Iterable[str]] = None,
) -> Optional[dict]:
    """Route the requested fields through Tesseract first; escalate the
    misses to Sonnet via `escalate_fn(img_b64, missing_fields_list)`.

    Returns a merged dict {field: value} or None if both passes failed.
    Fields with no validator are accepted as-is (truthy = good); a validator
    that raises is a miss. `fields` / `shadow_fields` accept one str or an
    iterable of str (see `_field_list`). An escalation that raised or
    answered None, a non-dict or an empty dict merges nothing and writes no
    shadow row; only the answer's str keys are read.

    `shadow_fields` (subset of `fields`): OCR-vs-Sonnet telemetry mode. Each
    shadow field is ALWAYS escalated to Sonnet regardless of its OCR result,
    and one comparison row (ts, field, ocr_val, sonnet_val, match) is appended
    to data/ocr_shadow.jsonl per shadow field. The OCR value is logged only -
    Sonnet's value wins in the returned dict. This is the confidence dataset
    the Lane E OCR migration needs before any field flips to OCR-only.

    RM-01 (upstream half) merge scope: the escalation answer is scored
    against `missing` - the exact list handed to `escalate_fn` - NOT against
    `targets`. `missing` is chosen deliberately:
      * it is literally what was asked for, so anything else is an
        unrequested key (the live relay answers every mode with the TFT
        prompt, so board_units / shop_units / traits_active / stage_round
        ride along on ARAM ticks);
      * fields OCR already resolved AND validated are excluded from
        `missing`, so scoping to it also stops Sonnet clobbering a good OCR
        read - which is exactly the contract
        `modes/shared_vision.read_tiered` already documents ("OCR wins for
        numeric fields it validates; Sonnet fills the rest").
      * shadow fields are force-added to `missing`, so the shadow contract
        above (Sonnet's value wins) is unaffected.
    The filter is DEFAULT-OFF behind RC_VISION_MERGE_STRICT - see
    `_merge_strict_enabled` for the measured reason. The dropped-key set is
    logged unconditionally (WARNING + data/vision_merge_shadow.jsonl).
    """
    if not isinstance(validators, Mapping) or not validators:
        validators = DEFAULT_VALIDATORS
    targets = _field_list(fields)
    # A shadow field outside `fields` was never requested: logging a row for
    # it fed the flip report a field nobody asked OCR or Sonnet for.
    shadow = set(_field_list(shadow_fields)) & set(targets)
    if not targets:
        return {}

    try:
        from core.vision_tesseract import read_fast_fields
        ocr = read_fast_fields(img_b64, fields=list(targets), parallel=True)
    except Exception as exc:  # noqa: BLE001
        _log.debug("vision_routing: Tesseract pass failed: %s", exc)
        ocr = {}
    if not isinstance(ocr, dict):
        # S144-T-1229: a non-dict result raised AttributeError on .get below.
        if ocr is not None:
            _log.debug("vision_routing: OCR result is a %s, not a dict; "
                       "ignored", type(ocr).__name__)
        ocr = {}

    out: dict = {}
    missing = []
    for f in targets:
        # Shadow fields always escalate: we want Sonnet's value to compare
        # against OCR and log the pair. The OCR value is not committed here.
        if f in shadow:
            missing.append(f)
            continue
        v = ocr.get(f)
        if v is not None and _passes(validators.get(f), v, f):
            out[f] = v
        else:
            missing.append(f)

    if not missing:
        _log.debug("vision_routing: full Tesseract hit (%d fields)", len(out))
        return out

    if escalate_fn is None:
        # Caller hasn't wired Sonnet escalation; return what we have.
        if out:
            _log.debug("vision_routing: partial OCR, no escalate_fn (%d/%d)",
                       len(out), len(targets))
        return out or None

    # The callee gets a COPY: `missing` is the merge scope below, and a
    # callee that mutated the list it was handed widened it (S144-T-1232).
    try:
        answer = escalate_fn(img_b64, list(missing))
    except Exception as exc:  # noqa: BLE001
        _log.warning("vision_routing: escalate_fn raised: %s", exc)
        answer = None
    sonnet = _str_keyed(answer)

    if sonnet is None:
        # S144-T-1228: a failed escalation (raised, None, not a dict, empty)
        # is not an OCR-vs-Sonnet observation. It used to write one shadow
        # row per field with sonnet_val None / match False, which
        # tools/ocr_shadow_report.py counted as OCR mismatches - a Sonnet
        # outage dragged every field below the flip gate. No row, no merge.
        return out or None

    if shadow:
        _log_ocr_shadow(ocr, sonnet, shadow)

    # -- RM-01 upstream half: scope the escalation merge -------------------
    # Pre-fix this line was an unconditional
    #   out.update({k: v for k, v in sonnet.items() if v is not None})
    # which accepted EVERY key the model returned - keys nobody asked for
    # AND keys OCR had already resolved and validated.
    requested = set(missing)
    accepted = {k: v for k, v in sonnet.items() if v is not None}
    strict = _merge_strict_enabled()
    dropped = {k: v for k, v in accepted.items() if k not in requested}
    if dropped:
        # WARNING once per distinct dropped-key signature, DEBUG thereafter.
        # The live vision tick fires every ~8-12s and (measured on
        # data/fusion_shadow.jsonl) 44.8% of reads over-answer with the same
        # TFT-shaped key set, so an unconditional WARNING would be ~180
        # identical lines per game. Every distinct key still gets its WARNING,
        # and the JSONL row below is written on EVERY occurrence, so no
        # observation is lost.
        sig = tuple(sorted(dropped))
        _emit = _log.debug if sig in _WARNED_DROP_SIGS else _log.warning
        _WARNED_DROP_SIGS.add(sig)
        _emit(
            "vision_routing: escalation returned %d key(s) outside the "
            "requested set %s: %s (strict=%s)",
            len(dropped), sorted(missing), list(sig), strict,
        )
        _log_merge_drops(missing, accepted, dropped, strict)
    if strict:
        accepted = {k: v for k, v in accepted.items() if k in requested}

    out.update(accepted)
    return out or None


def _merge_strict_enabled() -> bool:
    """DEFAULT-OFF gate for the scoped escalation merge (RM-01 upstream).

    Set ``RC_VISION_MERGE_STRICT=1`` to filter the Sonnet merge down to the
    fields actually requested.

    ORIGINAL blocker (RM-01, now CLEARED by B-01b):
    ``modes/shared_vision.GameVisionReader._postprocess`` aliases the relay's
    ``is_augment_select`` into the consumed ``augment_select`` AFTER
    read_or_escalate returns, and ``is_augment_select`` used to be in NO
    coach's TIERED_FIELDS - so it was an unrequested key with a live consumer.
    Replaying the 233 real records in data/fusion_shadow.jsonl: 104 of them
    (44.6%) carry ``is_augment_select``, and in all 104 the consumed
    ``augment_select`` equals it (i.e. it exists only because of the alias).
    Filtering it by default would have silently regressed the 2026-07-12 ARAM
    Mayhem augment-select fix.

    B-01b re-homed the field: ``is_augment_select`` is now declared in
    ``coaches.aram_coach.Coach._ARAM_TIERED_FIELDS`` and
    ``coaches.arena_coach.ArenaVisionReader.TIERED_FIELDS`` (the two modes
    with a live augment consumer), so strict mode keeps it and the alias still
    fires. Brawl/Nexus-Blitz/URF deliberately do NOT declare it - neither
    prompt asks for augments and no brawl code path reads ``augment_select``.

    Still DEFAULT-OFF: the flip is the operator's call. Measured effect of
    strict on the same 233-record corpus AFTER the re-home is a
    telemetry-only narrowing - see tests/test_vision_merge_augment_rehome_b01b.py.
    The drop set is logged unconditionally so the flip stays a measured
    decision, not a guess.
    """
    import os
    raw = (os.getenv("RC_VISION_MERGE_STRICT") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


def _merge_shadow_path():
    """Resolve the merge-drop shadow-log path. Honors RC_VISION_MERGE_SHADOW_PATH
    (tests + ops override), else data/vision_merge_shadow.jsonl at the repo root.

    Deliberately its OWN lane rather than data/ocr_shadow.jsonl: that log has a
    fixed per-field schema {ts, field, ocr_val, sonnet_val, match} which
    tools/ocr_shadow_report.py aggregates by field, and a per-call drop record
    would corrupt those match rates.
    """
    import os
    from pathlib import Path
    override = os.getenv("RC_VISION_MERGE_SHADOW_PATH")
    if override:
        return Path(override)
    return (Path(__file__).resolve().parent.parent
            / "data" / "vision_merge_shadow.jsonl")


def _log_merge_drops(requested, returned: dict, dropped: dict,
                     strict: bool) -> None:
    """Append one merge-scope shadow row per escalation that over-answered.

    The row records what was asked for, what came back, and what the scoped
    merge did (strict=True) or would have (strict=False) discarded - the
    shadow-compare corpus for flipping RC_VISION_MERGE_STRICT on. Fail-soft:
    never raises into the live vision path.
    """
    try:
        import time
        row = _dumps({
            "ts": time.time(),
            "strict": bool(strict),
            "requested": sorted(requested),
            "returned": sorted(returned),
            "dropped": {k: _json_safe(dropped[k]) for k in sorted(dropped)},
        })
        path = _merge_shadow_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as fh:
            fh.write(row + "\n")
    except Exception as exc:  # noqa: BLE001
        _log.debug("vision_routing: merge-drop log failed: %s", exc)


def _ocr_shadow_path():
    """Resolve the OCR shadow-log path. Honors RC_OCR_SHADOW_PATH (tests +
    ops override), else data/ocr_shadow.jsonl at the repo root."""
    import os
    from pathlib import Path
    override = os.getenv("RC_OCR_SHADOW_PATH")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "data" / "ocr_shadow.jsonl"


def _json_safe(v):
    """The value as written to a shadow log (S144-T-1233).

    A value strict JSON can carry is kept as-is; anything else - a set,
    bytes, an object, a NaN / inf float anywhere inside it, a structure too
    deep to encode - is written as ``str(v)``. Before, one such value made
    json.dumps raise and the fail-soft catch dropped EVERY row of that call,
    and NaN / inf were written as the non-standard tokens NaN / Infinity.
    """
    try:
        json.dumps(v, ensure_ascii=True, allow_nan=False)
        return v
    except (TypeError, ValueError, RecursionError):
        pass
    try:
        return str(v)
    except Exception:  # noqa: BLE001 - arbitrary object __str__
        return "<" + type(v).__name__ + ">"


def _dumps(row: dict) -> str:
    """One strict-JSON, ASCII log line (values already passed _json_safe)."""
    return json.dumps(row, ensure_ascii=True, allow_nan=False)


def _same(ov, sv) -> bool:
    """OCR agreed with Sonnet. A comparison that raises (an object whose
    ``==`` or truth value is ambiguous) is a mismatch, never a lost row."""
    if ov is None:
        return False
    try:
        return bool(ov == sv)
    except Exception:  # noqa: BLE001 - arbitrary __eq__ / __bool__
        return False


def _log_ocr_shadow(ocr: dict, sonnet: dict, shadow: set) -> None:
    """Append one OCR-vs-Sonnet comparison row per shadow field to the shadow
    log (JSONL). Fail-soft - never raises into the live vision path."""
    try:
        import time
        ts = time.time()
        path = _ocr_shadow_path()
        rows = []
        for f in sorted(shadow):
            ov = ocr.get(f)
            sv = sonnet.get(f)
            rows.append(_dumps({
                "ts": ts,
                "field": f,
                "ocr_val": _json_safe(ov),
                "sonnet_val": _json_safe(sv),
                "match": _same(ov, sv),
            }))
        if rows:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(rows) + "\n")
    except Exception as exc:  # noqa: BLE001
        _log.debug("vision_routing: shadow log failed: %s", exc)
