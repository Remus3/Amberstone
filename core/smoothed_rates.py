"""
core/smoothed_rates.py - shared smoothed-rate primitive.

CLAUDE.md #90 decision (2), LOCKED 2026-05-17. ONE module owning the
small statistical family RC uses to turn sparse win/loss counts into a
trustworthy rate, replacing three ad-hoc reimplementations:

  - the augment recommender's own/pair win-rate + external-seed blend
    (`core/augment_recommender.py`, the concrete reference factored here),
  - pick/ban synergy ranking (today only a raw recent-form proxy in
    `dashboard/routes_pickban.py`),
  - the s220 PGR Morello-style 0-100 score (ROADMAP S3 - prospective
    consumer; the API is shaped to serve it but it is not built yet).

Algorithm re-implemented clean from the math spec (ref
`Maelian25/lol-draft-prediction` - no LICENSE, algorithm only). Three
pure functions, no state, never raise:

  laplace_rate(wins, games, alpha)
      Laplace / Beta-smoothed success rate, shrunk toward 0.5:
          (wins + alpha) / (games + 2*alpha)
      "Beta-smoothed pairwise" is just this applied to pair counts -
      one primitive, two uses. Unseen (games=0, alpha=1) -> 0.5.

  shrink(n, k)
      Confidence weight n / (n + k) in [0, 1). How much a sample of
      size n is trusted relative to a prior. n=0 -> 0.0.

  blend(own, prior, weight)
      Convex external-seed blend: weight*own + (1-weight)*prior.

These reproduce the inline arithmetic that was in `augment_recommender`
exactly. Every RC caller passes alpha=1.0, so `laplace_rate`'s
denominator is always >= 2 and its non-positive guard is unreachable
for real inputs - the extraction is byte-identical (pinned by
tests/test_smoothed_rates.py + the unchanged tests/test_augment_recommender.py).

Junk-input contract (lane 8 true-audit, S144-T-1618..1622). Several
callers feed counts read from local stores and third-party payloads, so
the "never raise" promise and the output ranges are enforced here, not
assumed:

  - An argument that is not a real number (None, a str, a bool, a list),
    an int too large for a float, NaN or +/-Infinity is NO EVIDENCE:
    laplace_rate -> 0.5, shrink -> 0.0. blend drops the bad side (a bad
    own -> prior, a bad prior -> own, both bad -> 0.5) and reads a bad
    weight as 0.0 (pure prior). Before this, NaN came out as NaN (which
    json.dumps writes as a bare NaN token the dashboard cannot parse,
    and which breaks every sort keyed on it) and a huge int raised
    OverflowError.
  - laplace_rate reads a negative wins or games count as no evidence
    (0.5, the same answer as its non-positive-denominator guard) and
    clamps its result to [0, 1], so wins > games cannot exceed 1.0.
  - shrink clamps to [0, 1]: a negative n is 0.0, and a non-positive k
    (a misconfigured prior) saturates at 1.0 instead of exceeding it.
  - blend clamps weight to [0, 1], so it never extrapolates past own or
    prior.

Every in-range input still produces the byte-identical original result
(pinned by tests/test_smoothed_rates_hardening_s144t1618.py), for counts
up to 2**53. Arguments are converted to float first, so an int count
above 2**53 (no real RC count comes near it) can differ from the old
exact-int arithmetic by one ulp.
"""
from __future__ import annotations

import math
from numbers import Real

# Defaults shared across consumers so the statistical family stays
# coherent. Callers may override per-use (augment recommender exposes
# alpha/k knobs); these match its DEFAULT_ALPHA / DEFAULT_K.
DEFAULT_ALPHA = 1.0   # Laplace/Beta prior strength (-> 0.5 baseline)
DEFAULT_K = 5.0       # n/(n+K) shrinkage (the plan's n/(n+5) family)

# The neutral rate every junk input collapses to (no evidence either way).
_NEUTRAL_RATE = 0.5


def _finite(value: object) -> float | None:
    """`value` as a finite float, or None when it is not usable.

    Rejects bool (a JSON true/false is not a count), anything that is not
    a `numbers.Real` (None, str, list, Decimal), an int too large for a
    float (float() raises OverflowError) and NaN / +/-Infinity. numpy
    scalars register as `numbers.Real` and pass through unchanged.
    """
    if isinstance(value, bool) or not isinstance(value, Real):
        return None
    try:
        as_float = float(value)
    except (OverflowError, TypeError, ValueError):
        return None
    if not math.isfinite(as_float):
        return None
    return as_float


def _unit(value: float) -> float:
    """Clamp a finite float to [0, 1]; -0.0 comes back as 0.0."""
    if value > 1.0:
        return 1.0
    if value > 0.0:
        return value
    return 0.0


def laplace_rate(wins: float, games: float, alpha: float = DEFAULT_ALPHA) -> float:
    """Laplace/Beta-smoothed success rate: (wins + alpha) / (games + 2*alpha).

    Pulls a raw rate toward 0.5 by `alpha` pseudo-wins + `alpha`
    pseudo-losses, so a 2-0 record does not outrank a 14-8 one. With
    games=0 and the default alpha this returns the neutral 0.5.

    `games + 2*alpha <= 0` is unreachable from any RC caller (all use
    alpha=1.0 -> denom >= 2). The guard returns the neutral 0.5 rather
    than raising; it never changes a result a real caller can observe.

    Junk input (see the module docstring): a non-numeric or non-finite
    argument, or a negative wins / games count, returns 0.5; the result
    is clamped to [0, 1] (wins > games, or a negative alpha).
    """
    w = _finite(wins)
    g = _finite(games)
    a = _finite(alpha)
    if w is None or g is None or a is None or w < 0.0 or g < 0.0:
        return _NEUTRAL_RATE
    denom = g + 2.0 * a
    if denom <= 0:
        return _NEUTRAL_RATE
    rate = (w + a) / denom
    if not math.isfinite(rate):
        return _NEUTRAL_RATE
    return _unit(rate)


def shrink(n: float, k: float = DEFAULT_K) -> float:
    """Confidence weight n / (n + k), in [0, 1).

    The fraction of trust a sample of size `n` earns against a prior:
    n=0 -> 0.0 (no own evidence, lean fully on the prior); n >> k -> ~1
    (own evidence dominates). Mirrors the original
    `n / (n + k) if (n + k) > 0 else 0.0` exactly - strict `> 0`, so a
    zero or negative denominator also yields 0.0.

    Junk input (see the module docstring): a non-numeric or non-finite
    argument returns 0.0, and the result is clamped to [0, 1] (a
    negative n is 0.0; a non-positive k saturates at 1.0).
    """
    count = _finite(n)
    prior = _finite(k)
    if count is None or prior is None:
        return 0.0
    denom = count + prior
    if not denom > 0:
        return 0.0
    # Finite count over a positive denom is finite (an overflowing denom
    # is +inf and the quotient 0.0), so no isfinite check is needed here.
    return _unit(count / denom)


def blend(own: float, prior: float, weight: float) -> float:
    """Convex external-seed blend: weight*own + (1-weight)*prior.

    `weight` is expected in [0, 1] (callers pass `shrink(...)` output):
    weight=0 -> pure prior (cold start), weight=1 -> pure own history.
    `weight` is clamped to [0, 1], so the result never leaves the
    segment between own and prior; a non-numeric or non-finite weight
    reads as 0.0 (pure prior).

    A non-numeric or non-finite own falls back to prior and vice versa;
    both bad returns the neutral 0.5 (every RC caller blends rates).
    """
    o = _finite(own)
    p = _finite(prior)
    if o is None and p is None:
        return _NEUTRAL_RATE
    if o is None:
        return p
    if p is None:
        return o
    w = _finite(weight)
    w = 0.0 if w is None else _unit(w)
    # With w in [0, 1] the result lies between two finite floats, so it
    # is finite.
    return w * o + (1.0 - w) * p
