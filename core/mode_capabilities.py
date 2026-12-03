# arch: static per-mode capability truth table (fail-CLOSED) | section=core | frozen=no
"""core.mode_capabilities - intrinsic, immutable per-mode capabilities.

Ward availability (and future intrinsic mode properties) is a fact about
the game mode, NOT an operator toggle, so it lives in a static
fail-CLOSED truth table: unknown mode, unknown capability, or any error
-> False. This is deliberately NOT core/feature_policy.py, whose
safe-default is True (correct for operator features, WRONG for a
capability that must fail closed outside SR).

Normalization accepts canonical constants ("SR"), lowercase keys ("sr"),
and raw Riot game_mode strings ("CLASSIC" / "KIWI" / "CHERRY" / ...) via
core.game_snapshot.mode_from_game_mode_string. That helper defaults ANY
unrecognized string to MODE_SR (mode_from_game_mode_string in core/game_snapshot.py), which would
be fail-OPEN here - so _normalize only trusts its SR answer for raw
strings explicitly known to mean Summoner's Rift ("CLASSIC"). Everything
else that falls through to the SR default is rejected (PRACTICETOOL,
TUTORIAL, garbage), matching the pre-existing `game_mode == "CLASSIC"`
ward literal in game_reader/snapshot_normalizer.py exactly.

Only 7-bit ASCII spellings are read (S144-T-1050): str.upper() folds
U+017F to "S" and U+0131 to "I", and str.strip() drops U+3000 / U+00A0,
so a non-ASCII value could otherwise spell "SR" or "CLASSIC" and claim
wards. Riot game_mode strings and the canonical constants are all ASCII.

MODE_CAPABILITIES is read-only (S144-T-1051): the table and every row are
MappingProxyType views, so an importer cannot change another caller's
answer for the life of the process.

The never-raises fallbacks stay fail-CLOSED, and an unexpected exception
also logs one throttled WARNING naming its class, never its message
(S144-T-1052).

district_config values are the config/minimap_grids/*.json file stems
("sr", "aram", "arena", "brawl"); TFT has no minimap grid -> None.

Spec: docs/ZOI_DISTRICT_ORCHESTRATION_PLAN.md section 5 (Ward-gate).
"""

import logging
import time
from collections.abc import Mapping
from types import MappingProxyType

from core.game_snapshot import (
    MODE_ARAM,
    MODE_ARENA,
    MODE_BRAWL,
    MODE_JADE,
    MODE_SR,
    MODE_TFT,
    mode_from_game_mode_string,
)
import string

# Raw Riot game_mode strings that legitimately mean Summoner's Rift.
# mode_from_game_mode_string defaults unrecognized input to MODE_SR, so
# a raw string is only accepted as SR when listed here (fail-CLOSED).
_RAW_SR_STRINGS = frozenset({"CLASSIC"})

_log = logging.getLogger(__name__)

# Throttle for the fallback WARNING: at most one per window (S144-T-1052).
_WARN_EVERY_S = 300.0
_last_warn_at = None

# ASCII whitespace only: str.strip() with no argument also strips Unicode
# spaces such as U+3000, which would let a padded "SR" pass (S144-T-1050).
_ASCII_WS = string.whitespace

_MODE_CAPABILITIES_SOURCE = {
    MODE_SR:    {"has_wards": True,  "district_config": "sr"},
    MODE_ARAM:  {"has_wards": False, "district_config": "aram"},
    MODE_ARENA: {"has_wards": False, "district_config": "arena"},
    MODE_BRAWL: {"has_wards": False, "district_config": "brawl"},
    MODE_TFT:   {"has_wards": False, "district_config": None},
    # Fail-CLOSED on purpose, not placeholders: no map-453 minimap grid has
    # ever been observed, so config/minimap_grids/ has no jade stem to point
    # at, and ward availability on that map is unmeasured. Both values become
    # live-gated rows and must be re-measured in a real JADE game, never
    # guessed from the SR twin.
    MODE_JADE:  {"has_wards": False, "district_config": None},
}

# Read-only view of the table above (S144-T-1051): rows are frozen copies,
# so neither MODE_CAPABILITIES[m] = ... nor MODE_CAPABILITIES[m][k] = ...
# can change an answer; both raise TypeError.
MODE_CAPABILITIES = MappingProxyType({
    mode: MappingProxyType(dict(caps))
    for mode, caps in _MODE_CAPABILITIES_SOURCE.items()
})
del _MODE_CAPABILITIES_SOURCE


def _warn_fallback(where, exc):
    """Throttled WARNING for a never-raises fallback (S144-T-1052).

    Names the exception CLASS only - never its message, which could carry
    payload text - and never raises.
    """
    global _last_warn_at  # noqa: PLW0603 - the one throttle stamp
    try:
        now = time.monotonic()
        if _last_warn_at is not None and now - _last_warn_at < _WARN_EVERY_S:
            return
        _last_warn_at = now
        _log.warning("mode capability %s failed (%s); answered fail-closed",
                     where, type(exc).__name__)
    except Exception:  # noqa: BLE001, S110 - a log failure must not raise
        pass


def _normalize(mode):
    """Map any mode spelling to a MODE_CAPABILITIES key, or None.

    Accepts canonical ("SR"), lowercase ("sr"), and raw Riot strings
    ("CLASSIC", "KIWI", "CHERRY", "ARAM_UNRANKED_5X5", ...), padded with
    ASCII whitespace at most. Unknown / None / non-string / non-ASCII /
    garbage -> None so callers fail closed. Never raises.
    """
    try:
        if not isinstance(mode, str) or not mode.isascii():
            return None
        stripped = mode.strip(_ASCII_WS)
        if not stripped:
            return None
        upper = stripped.upper()
        for canonical in MODE_CAPABILITIES:
            if upper == canonical.upper():
                return canonical
        mapped = mode_from_game_mode_string(stripped)
        if mapped == MODE_SR and upper not in _RAW_SR_STRINGS:
            # mode_from_game_mode_string's SR is its catch-all default;
            # only explicit SR spellings may claim SR capabilities.
            return None
        if mapped in MODE_CAPABILITIES:
            return mapped
        return None
    except Exception as exc:  # noqa: BLE001 - fail-soft contract, never raise
        _warn_fallback("normalize", exc)
        return None


def has_capability(mode, cap) -> bool:
    """True iff `mode` intrinsically has boolean capability `cap`.

    FAIL-CLOSED: unknown mode, unknown cap, non-boolean capability
    value, or any error -> False. Never raises.
    """
    try:
        canonical = _normalize(mode)
        if canonical is None:
            return False
        caps = MODE_CAPABILITIES.get(canonical)
        if not isinstance(caps, Mapping):
            return False
        return caps.get(cap) is True
    except TypeError:
        # An unhashable `cap` (a list, a dict) is the caller's bad key, not
        # a fault in this module: fail closed without a WARNING.
        return False
    except Exception as exc:  # noqa: BLE001 - fail-CLOSED contract, never raise
        _warn_fallback("has_capability", exc)
        return False


def district_config(mode):
    """Minimap-grid config stem for `mode` ("sr", "aram", ...) or None.

    The stem resolves to config/minimap_grids/<stem>.json. Fail-soft:
    unknown mode, missing entry, or any error -> None. Never raises.
    """
    try:
        canonical = _normalize(mode)
        if canonical is None:
            return None
        caps = MODE_CAPABILITIES.get(canonical)
        if not isinstance(caps, Mapping):
            return None
        value = caps.get("district_config")
        return value if isinstance(value, str) else None
    except Exception as exc:  # noqa: BLE001 - fail-soft contract, never raise
        _warn_fallback("district_config", exc)
        return None
