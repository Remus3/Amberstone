# arch: Slice C support-tag route-override loader (RM-84) | section=core | frozen=no
"""Slice C (2026-07-18, RM-84) - Support-tag archetype ROUTE corrections.

WHY: ``core.archetype_picks.tag_to_archetype("Support") == "enchanter"``, so all
18 champions whose FIRST DDragon tag is ``Support`` route to the ``ds.hps``
scorer. ``axis_correct_archetype`` rescues the AD ones (Pyke -> assassin, Senna
-> carry) because it resolves an AD-vs-AP conflict, but it is structurally blind
to an AP-vs-AP misroute (Morgana: enchanter and mage are both AP) and to an
axis-neutral one (Thresh / Rakan / Taric / Bard).

The consequence is an engine-anchor violation, not a preference: every champion
routed to ``ds.hps`` gets the SAME byte-identical top-6 (Echoes of Helia >
Ardent Censer > Staff of Flowing Water > Locket > Knight's Vow > Redemption),
and for the overridden champions the top 3 of that list have a ~0% real pick
rate at every build depth in every role.

WHY NOT ``data/cs_archetype_picks.json``: that file is GITIGNORED runtime
operator state (its own rule in ``.gitignore``). An override written there would not reach
CI or any other machine, and it would re-create exactly the
committed-precompute pollution vector whose UI was removed in LEDGER 824. This
roster is git-tracked and kit-derived, mirroring the Slice A (``_AP_ASSASSIN_IDS``)
and Slice B (``core/ds_onhit_ap_roster.py``) precedents.

Cached per process (module-level dict + ``threading.Lock`` - same pattern as
``ds_onhit_ap_roster`` / ``archetype_picks._ID_CACHE``). Fail-soft: a missing,
unreadable or malformed file returns ``{}`` so every champion falls back to the
tag-derived route, never raises - a roster problem must never crash coaching.

Hardened (s144 true-audit cycle 329, S144-T-944):

* A file that parses but has the wrong SHAPE (not an object, or no
  ``champions`` object) is a FAILED load under the RM-439 gate - warned, not
  cached - instead of an empty roster cached as a success for the process
  lifetime. ``{"champions": {}}`` stays a valid (empty) roster.
* Every call returns the caller's own ``dict`` copy, so a caller mutating it
  can never change a later route decision.
* Entries ``_flatten`` skips (non-dict entry, bad ``primary``, blank or
  duplicate key) and an invalid ``secondary`` replaced by the default are
  named in ONE warning per load, so a hand-edit typo is visible in the log.
* Champion keys are stripped (a padded key could never match a canonical id).
* ``RecursionError`` from a pathologically nested file is a failed load too.
"""
from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Optional

from core.failed_load_gate import FailedLoadGate

_log = logging.getLogger(__name__)

_ROSTER_PATH = Path(__file__).resolve().parent / "ds_support_route_overrides.json"

# Kept in sync with ``archetype_picks._ROUTABLE_ARCHETYPES`` (pinned by
# tests/test_ds_support_route_overrides_hardening.py); duplicated rather than
# imported to avoid a circular import (archetype_picks imports THIS module).
_VALID_ARCHETYPES = frozenset(
    {"carry", "bruiser", "tank", "mage", "assassin", "enchanter", "onhit"}
)

_ROSTER_LOCK = threading.Lock()
_ROSTER_CACHE: Optional[dict[str, tuple[str, str]]] = None
_ROSTER_GATE = FailedLoadGate()

# Bounds on the skipped-entry warning: at most this many keys are named, each
# cut to this many characters (the file is tracked, but a log line stays short).
_MAX_NAMED_SKIPS = 10
_MAX_NAME_CHARS = 64
_DEFAULT_SECONDARY = "enchanter"


def _flatten(raw) -> dict[str, tuple[str, str]]:
    """``{"champions": {champ: {"primary": p, "secondary": s}}}`` -> ``{champ: (p, s)}``.

    Skips (does not raise on) any entry that is not a dict, is missing
    ``primary``, names an archetype outside ``_VALID_ARCHETYPES``, or has a
    blank key or a key that repeats an earlier one once stripped (the first
    wins) - one bad hand-edit degrades to "that champion keeps its tag route"
    rather than nuking the whole roster. Keys are stripped. ``secondary``
    defaults to ``"enchanter"`` so the demoted route stays available as the
    operator's one-tap alt-view. Skipped keys and invalid secondaries are named
    in ONE warning; a garbage top level returns ``{}`` silently (the loader
    owns that failure, see ``load_support_route_overrides``).
    """
    if not isinstance(raw, dict):
        return {}
    champs = raw.get("champions")
    if not isinstance(champs, dict):
        return {}
    out: dict[str, tuple[str, str]] = {}
    skipped: list[str] = []
    defaulted: list[str] = []
    for key, entry in champs.items():
        champ = key.strip() if isinstance(key, str) else ""
        if not champ or champ in out or not isinstance(entry, dict):
            skipped.append(str(key))
            continue
        primary = entry.get("primary")
        if not isinstance(primary, str) or primary not in _VALID_ARCHETYPES:
            skipped.append(champ)
            continue
        secondary = entry.get("secondary", _DEFAULT_SECONDARY)
        if not isinstance(secondary, str) or secondary not in _VALID_ARCHETYPES:
            defaulted.append(champ)
            secondary = _DEFAULT_SECONDARY
        out[champ] = (primary, secondary)
    if skipped or defaulted:
        _log.warning(
            "ds_support_route_overrides: skipped %d roster entr%s %s (they keep "
            "their DDragon-tag route); defaulted the secondary of %s to %r",
            len(skipped),
            "y" if len(skipped) == 1 else "ies",
            _named(skipped),
            _named(defaulted),
            _DEFAULT_SECONDARY,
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


def load_support_route_overrides() -> dict[str, tuple[str, str]]:
    """Return ``{champion: (primary, secondary)}``; ``{}`` when unavailable.

    The result is a fresh ``dict`` per call: mutating it never reaches the
    per-process cache.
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
                    "ds_support_route_overrides: roster load failed (%s: %s); "
                    "every champion keeps its DDragon-tag route",
                    type(exc).__name__,
                    exc,
                )
            return {}
        _ROSTER_GATE.record_success()
        _ROSTER_CACHE = _flatten(raw)
        return dict(_ROSTER_CACHE)


def reset_support_route_override_cache() -> None:
    """Drop the per-process cache (tests + a hand-edit during a live session)."""
    global _ROSTER_CACHE
    with _ROSTER_LOCK:
        _ROSTER_CACHE = None
        _ROSTER_GATE.reset()
