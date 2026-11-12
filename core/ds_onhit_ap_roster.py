"""Slice B Task 9 (2026-07-16) - on-hit-AP roster loader.

Loads ``core/ds_onhit_ap_roster.json`` (nested ``{"champions": {<id>:
{"coherence": <float>}, ...}}``, hand-authored + live-calibrated by
``tools/ds_onhit_ap_prefilter.py`` against :8860/rank-onhit - see
``.superpowers/sdd/task-9-report.md``) and FLATTENS it to
``{canonical_champ_id: coherence}``.

Two live consumers read the result:

* ``core.archetype_picks.default_for_champion`` - roster MEMBERSHIP routes a
  champion to the ``ds.onhit`` scorer by default.
* ``core.daemon_slayer_client._onhit_coherence_for`` - the VALUE is sent as the
  ``ap_ad_coherence`` field of the ``/rank-onhit`` request body
  (``float(roster.get(key, 0.0))``).

CRITICAL SHAPE CONTRACT: if this loader returned the nested dict verbatim,
``roster.get(key, 0.0)`` would hand back a ``{"coherence": ...}`` dict and
``float(dict)`` raises TypeError - caught by that caller's own fail-soft,
silently collapsing EVERY champion to 0.0 forever. The flatten in ``_flatten``
is what keeps the gate live.

Cached per process (module-level dict, threading.Lock - same pattern as
``ds_support_route_overrides`` / ``archetype_picks._ID_CACHE``). Fail-soft: a
missing, unreadable, malformed or wrong-shape file returns ``{}`` (every
champion then resolves through the caller's own ``roster.get(key, 0.0)``
default - the gate is off, byte-identical to pre-Task-9 behaviour).

Hardened (s144 true-audit cycle 365, S144-T-1153..1157):

* A file that parses but has the wrong SHAPE (not an object, or no
  ``champions`` object) is a FAILED load under the RM-439 gate - warned once
  per failure streak, NOT cached - instead of an empty roster cached as a
  success for the process lifetime. ``{"champions": {}}`` stays a valid
  (empty) roster.
* ``coherence`` must be a real number (never a bool or a string), finite, in
  ``[0.0, 1.0]`` - the range the engine's sort gate reads
  (``agents/daemon_slayer/onhit_dps.py`` ``_coherence_key``: ``<= 0`` is off,
  ``>= 1`` zeroes the delta). NaN / Infinity used to reach the ``/rank-onhit``
  body, which the DS server refuses as non-finite, so the champion's whole
  on-hit ranking came back ``None``; a huge JSON integer raised
  ``OverflowError`` and failed the WHOLE roster. Such an entry is now skipped
  alone (that champion falls back to its tag route and a 0.0 gate).
* Champion keys are stripped; a blank key, or a key that repeats an earlier
  one once stripped, is skipped (the first wins). Every skipped entry is named
  in ONE bounded warning per load, so a hand-edit typo is visible in the log.
* Every call returns the caller's own ``dict`` copy, so a caller mutating it
  can never change a later route or gate decision.
* Only the expected load failures are fail-soft: ``OSError`` (missing /
  locked file), ``ValueError`` (JSON / UTF-8 decode error, wrong shape) and
  ``RecursionError`` (a pathologically nested file). Anything else is a
  programming error and raises.
"""
from __future__ import annotations

import json
import logging
import math
import numbers
import threading
from pathlib import Path
from typing import Optional

from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger(__name__)

_ROSTER_PATH = Path(__file__).resolve().parent / "ds_onhit_ap_roster.json"

_ROSTER_LOCK = threading.Lock()
_ROSTER_CACHE: Optional[dict[str, float]] = None
# RM-439: a failed load is NOT cached (retried after a short backoff, warned
# once per failure streak) - see core/failed_load_gate.py.
_ROSTER_GATE = FailedLoadGate()

# Bounds on the skipped-entry warning: at most this many keys are named, each
# cut to this many characters (the file is tracked, but a log line stays short).
_MAX_NAMED_SKIPS = 10
_MAX_NAME_CHARS = 64


def _coherence(value: object) -> Optional[float]:
    """``value`` as a float in ``[0.0, 1.0]``, or ``None`` when it is not one.

    A bool is not a number here (``true`` would read as a full-strength 1.0
    gate), nor is numeric text. ``float()`` of a huge int raises
    ``OverflowError``; that, NaN, Infinity and anything outside the range are
    all ``None``.
    """
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        return None
    try:
        out = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(out) or not 0.0 <= out <= 1.0:
        return None
    return out


def _flatten(raw) -> dict[str, float]:
    """``{"champions": {champ: {"coherence": x}, ...}}`` -> ``{champ: x}``.

    Skips (does not raise on) any entry that is not a dict, has no valid
    ``coherence`` (see ``_coherence``), or has a blank key or a key that
    repeats an earlier one once stripped (the first wins), so one bad
    hand-edit degrades to "that champion falls back to 0.0" rather than
    nuking the whole roster. Keys are stripped. Skipped keys are named in ONE
    warning; a garbage top level returns ``{}`` silently (the loader owns that
    failure, see ``load_onhit_ap_roster``).
    """
    if not isinstance(raw, dict):
        return {}
    champions = raw.get("champions")
    if not isinstance(champions, dict):
        return {}
    out: dict[str, float] = {}
    skipped: list[str] = []
    for key, entry in champions.items():
        champ = key.strip() if isinstance(key, str) else ""
        if not champ or champ in out or not isinstance(entry, dict):
            skipped.append(str(key))
            continue
        value = _coherence(entry.get("coherence"))
        if value is None:
            skipped.append(champ)
            continue
        out[champ] = value
    if skipped:
        _log.warning(
            "ds_onhit_ap_roster: skipped %d roster entr%s %s (no valid "
            "coherence in [0, 1], or a blank / duplicate key); they keep "
            "their tag route and a 0.0 coherence gate",
            len(skipped),
            "y" if len(skipped) == 1 else "ies",
            _named(skipped),
        )
    return out


def _named(keys: list[str]) -> str:
    """A bounded, repr-quoted list of roster keys for one log line."""
    shown = [repr(k[:_MAX_NAME_CHARS]) for k in keys[:_MAX_NAMED_SKIPS]]
    more = len(keys) - len(shown)
    return "[" + ", ".join(shown) + (f", +{more} more" if more > 0 else "") + "]"


def _require_roster_shape(raw) -> None:
    """Raise ``ValueError`` unless ``raw`` is an object with a ``champions`` object.

    A file that parses but has the wrong shape is a FAILED load (RM-439: never
    cached as success), not an empty roster.
    """
    if not isinstance(raw, dict):
        raise ValueError(f"top level is {type(raw).__name__}, not an object")
    if not isinstance(raw.get("champions"), dict):
        raise ValueError("no 'champions' object")


def load_onhit_ap_roster() -> dict[str, float]:
    """Return ``{canonical_champ_id: coherence}``; ``{}`` when unavailable.

    The result is a fresh ``dict`` per call: mutating it never reaches the
    per-process cache. Fail-soft to ``{}`` on a missing, unreadable, malformed
    or wrong-shape file (the coherence gate is then off for every champion),
    see the module docstring for which errors that covers.
    """
    global _ROSTER_CACHE
    with _ROSTER_LOCK:
        if _ROSTER_CACHE is not None:
            return dict(_ROSTER_CACHE)
        if not _ROSTER_GATE.should_attempt():
            return {}
        try:
            raw = json.loads(_ROSTER_PATH.read_text(encoding="utf-8"))
            _require_roster_shape(raw)
        except (OSError, ValueError, RecursionError) as exc:
            # RM-439: a failed load is NOT cached - retried after the gate's
            # backoff, warned once per failure streak. ValueError covers a
            # JSON / decode error and a wrong-shape file; RecursionError a
            # pathologically nested one.
            if _ROSTER_GATE.record_failure():
                _log.warning(
                    "ds_onhit_ap_roster: roster load failed (%s: %s) - "
                    "coherence gate off, will retry",
                    type(exc).__name__,
                    exc,
                )
            return {}
        _ROSTER_GATE.record_success()
        _ROSTER_CACHE = _flatten(raw)
        return dict(_ROSTER_CACHE)
