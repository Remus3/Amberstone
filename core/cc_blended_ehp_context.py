"""Aggregate enemy CC pressure -> blended-EHP impact coach-prompt consumer.

Closes item 137 carry (a) coach-prompt half: first coach-prompt consumer
of the ``cc_blended_ehp`` math model shipped item 137 Slice A ``99164e8``
(ENGINE 1.33.0 - 2nd engine math consumer of ``compute_cc_pressure``).

Sibling of ``core.enemy_cc_threat_context.enemy_cc_threat_line`` (item 136
Slice B per-enemy CC breakdown) and ``core.aram_tenacity_context``. This
renderer summarizes the AGGREGATE EHP impact across all enemies in a
single prompt-friendly line; per-enemy detail lives in enemy_cc_threat_line.

Math mirrors ``agents.daemon_slayer.ehp.compute_ehp`` exactly:
  total_cc_seconds = sum(compute_cc_pressure(e, mode).total_cc_seconds for e in enemies)
  cc_pressure_fraction = min(total_cc_seconds / fight_window_s, 1.0)
  effective_ehp_loss_pct = cc_pressure_fraction * cc_effectiveness_factor * 100

``_FIGHT_WINDOW_S = 6.0`` + ``_CC_EFFECTIVENESS_FACTOR = 0.5`` match
``ehp.py`` constants exactly (operator-tunable midpoints per item 137
don't-redo: "do NOT change defaults - they MUST match
agents/daemon_slayer/ehp.py exactly"). Kwargs let callers override per
call (testing / future calibration) but the defaults are pinned.

Output line format:

    Enemy CC pressure: 2.5s over 6s fight = 42% saturation, blended-EHP impact -21%

Returns "" when:
  * mode is not a non-blank str
  * enemies is not a list / tuple, or is empty
  * sum of total_cc_seconds across enemies is 0.0
  * a tuning kwarg is unusable (see FAIL-SOFT below)

Mode-agnostic: SR / ARAM / KIWI / Arena / Brawl all flow through
``compute_cc_pressure`` which handles per-mode tenacity (ARAM lengthens
CC on the 17 modified-tenacity champs; SR is identity).

NAMES (s144 true-audit, S144-T-62)
    Every coach passes the Live Client roster, whose ``championName`` is a
    DISPLAY name ("Wukong", "Cho'Gath", "Xin Zhao"), while the per-spell
    CC registry keys on canonical DDragon ids ("MonkeyKing", "Chogath",
    "XinZhao"). Each entry is stripped and resolved through
    ``core.archetype_picks.canonical_champion_id`` before the engine read
    (the same bridge ``core.enemy_cc_threat_context`` and
    ``core.cc_conditional_impact_context`` use); a resolver failure falls
    back to the stripped name. The roster is NOT de-duplicated: ONEFORALL
    fields five copies of one champion and each carries its own CC.

FAIL-SOFT
    Never raises out of a coach prompt build. A mode that is not a
    non-blank str, a roster that is not a list / tuple (a bare string is
    NOT iterated per character), a non-str, blank or oversized entry, a
    ``fight_window_s`` that is not a positive finite number, a
    ``cc_effectiveness_factor`` outside [0, 1], and a non-finite, bool or
    non-number engine value all degrade to "" or skip that one entry. At
    most ``_MAX_ENEMIES`` entries are read. An engine failure is skipped
    and logged at debug.
"""

from __future__ import annotations

import logging
import math

try:
    # Slice A of item 136 ships ``agents.daemon_slayer.cc_pressure``;
    # the parallel-slice ship pattern (orchestrator merges sequentially)
    # may import this consumer BEFORE the engine module exists in a
    # given branch. The fallback stub returns None so the renderer
    # produces an empty line cleanly (matches the contract "empty
    # result when champion not in registry"). Mirrors the
    # ``core.enemy_cc_threat_context`` fallback verbatim.
    from agents.daemon_slayer.cc_pressure import compute_cc_pressure
except ImportError:  # pragma: no cover - exercised only pre-merge
    def compute_cc_pressure(champion: str, mode: str = "SR"):  # type: ignore[misc]
        return None


# These constants MUST match agents/daemon_slayer/ehp.py exactly per
# item 137 don't-redo. Per-call kwargs allow override (calibration /
# testing) but the defaults are the operator-tunable midpoints.
_FIGHT_WINDOW_S = 6.0
_CC_EFFECTIVENESS_FACTOR = 0.5

_log = logging.getLogger(__name__)

# Upper bound on roster entries read per call. The widest live roster is
# Arena (7 enemy duos = 14); the bound only stops a junk list from
# driving an unbounded number of engine reads.
_MAX_ENEMIES = 32
# No champion display name or id is anywhere near this long; a longer
# entry is junk, not a champion.
_MAX_NAME_LEN = 64


def _canonical_id(name: str) -> str:
    """Resolve a Live Client display name to its canonical DDragon id.

    Lazy import, fail-soft: any resolver failure returns ``name`` itself
    (a canonical id still matches the registry; a display form does not).
    """
    try:
        from core.archetype_picks import canonical_champion_id

        cid = canonical_champion_id(name)
    except Exception:  # noqa: BLE001 - fail-soft resolver, never break a prompt
        _log.debug("cc_blended_ehp: id resolve failed for %r", name,
                   exc_info=True)
        return name
    return cid if isinstance(cid, str) and cid else name


def _finite_number(value: object) -> float | None:
    """``float(value)`` for a finite int / float (never a bool), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        out = float(value)
    except OverflowError:
        return None
    return out if math.isfinite(out) else None


def cc_blended_ehp_impact_line(
    enemies: list[str | None] | tuple[str | None, ...] | None,
    mode: str | None,
    *,
    fight_window_s: float = _FIGHT_WINDOW_S,
    cc_effectiveness_factor: float = _CC_EFFECTIVENESS_FACTOR,
) -> str:
    """Render a one-line aggregate enemy CC pressure -> blended-EHP impact.

    Reads ``compute_cc_pressure(enemy, mode).total_cc_seconds`` for each
    enemy, sums the totals across the enemy team, derives the bounded
    saturation fraction and the conservative-midpoint EHP impact, and
    returns a single prompt-friendly line.

    Returns "" when:
      * mode is not a non-blank str
      * enemies is not a list / tuple, or is empty
      * sum of total_cc_seconds across enemies is 0.0 (no registered CC)
      * fight_window_s is not a positive finite number (prevents
        div-by-zero and a "nan%" line)
      * cc_effectiveness_factor is not a finite number in [0, 1]

    Mode-agnostic: SR / ARAM / KIWI / Arena / Brawl all flow through
    ``compute_cc_pressure``. ARAM uses tenacity-lengthened durations
    (the engine seam applies per-spell); other modes use the base.

    Each entry is a Live Client display name or a canonical id; it is
    stripped and resolved to the canonical id before the engine read.
    Blank / None / non-str / oversized entries are skipped (matches the
    enemy_cc_threat_line contract for blank / None).
    """
    if not isinstance(mode, str) or not mode.strip():
        return ""
    mode = mode.strip()
    if not isinstance(enemies, (list, tuple)) or not enemies:
        return ""
    window = _finite_number(fight_window_s)
    if window is None or window <= 0.0:
        return ""
    factor = _finite_number(cc_effectiveness_factor)
    if factor is None or not 0.0 <= factor <= 1.0:
        return ""

    total_cc_seconds = 0.0
    for raw in enemies[:_MAX_ENEMIES]:
        if not isinstance(raw, str):
            continue
        name = raw.strip()
        if not name or len(name) > _MAX_NAME_LEN:
            continue
        champion_id = _canonical_id(name)
        try:
            result = compute_cc_pressure(champion_id, mode)
        except Exception:  # noqa: BLE001 - engine seam is fail-soft by contract
            _log.debug("cc_blended_ehp: compute_cc_pressure failed for %r",
                       champion_id, exc_info=True)
            continue
        if result is None:
            continue
        cc = _finite_number(getattr(result, "total_cc_seconds", 0.0))
        if cc is not None and cc > 0.0:
            total_cc_seconds += cc

    if not math.isfinite(total_cc_seconds) or total_cc_seconds <= 0.0:
        return ""

    cc_pressure_fraction = min(total_cc_seconds / window, 1.0)
    effective_ehp_loss_pct = cc_pressure_fraction * factor * 100.0

    return (
        f"Enemy CC pressure: {total_cc_seconds:.1f}s over "
        f"{window:.0f}s fight = "
        f"{cc_pressure_fraction * 100:.0f}% saturation, "
        f"blended-EHP impact -{effective_ehp_loss_pct:.0f}%"
    )


__all__ = [
    "cc_blended_ehp_impact_line",
]
