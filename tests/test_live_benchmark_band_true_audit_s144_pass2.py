"""s144 true-audit (lane 8) SECOND pass on core.live_benchmark_band.

The first pass (tests/test_live_benchmark_band_true_audit_s144.py) refused junk
live values, knobs, champions and NaN / out-of-order distributions. Measured at
HEAD 14a49e62a6 before this slice:

  G1  a distribution that cannot be a distribution of the metric was banded: a
      cs_at_10 p25..p75 of -50 / -20 / -10 put every real CS in the "top
      quartile", a level_at_10 of 40 / 50 / 60 put every level in the "bottom
      quartile", and a p50 of 10**5000 (finite, so the first pass let it by)
      rode into the band dict, where json.dumps raises ValueError (int digit
      limit) - the shadow writer then drops the whole band.
  G2  band and p50 came from TWO reads of the benchmark cache (rank_value, then
      get). The cache reloads on an mtime / size change, so a rebuild between
      the reads paired the OLD distribution's band with the NEW one's median:
      "CS at 10: top quartile" shown beside a p50 the value is below.
  G3  a band outside the documented four buckets (None, "weird", 5) from the
      ranker was emitted as-is, its line falling back to "in your range".
  G4  band_from_state stopped at the first non-blank champion alias even when
      band_metrics refuses it (a 65-char "champion"), so a usable
      "champion_name" behind it was never tried.
"""
from __future__ import annotations

import json

import pytest

from core import benchmarks
from core import live_benchmark_band as lbb


class _StubCache:
    def __init__(self, data):
        self._d = data

    def all(self):
        return self._d


def _metrics(cs10=(60.0, 75.0, 90.0), cs15=(100.0, 120.0, 140.0),
             lvl10=(6.0, 7.0, 8.0)):
    out = {}
    for key, tup in (("cs_at_10", cs10), ("cs_at_15", cs15),
                     ("level_at_10", lvl10)):
        if tup is not None:
            out[key] = {"p25": tup[0], "p50": tup[1], "p75": tup[2]}
    return out


def _install(monkeypatch, **metric_kw):
    champions = {"Tristana|sr": {"games": 20, "metrics": _metrics(**metric_kw)}}
    monkeypatch.setattr(benchmarks, "_cache", _StubCache({"champions": champions}))


def _metric_set(bands):
    return {b["metric"] for b in bands}


# ---------------------------------------------------------------------------
# Baseline: a plausible distribution still bands, edges included.
# ---------------------------------------------------------------------------
def test_baseline_still_bands(monkeypatch):
    _install(monkeypatch)
    out = lbb.band_metrics("Tristana", 600, cs=95, level=6.5)
    got = {(b["metric"], b["band"], b["p50"]) for b in out}
    assert got == {("cs_at_10", "above-p75", 75.0),
                   ("level_at_10", "p25-p50", 7.0)}


def test_g1_distribution_edges_still_band(monkeypatch):
    _install(monkeypatch, cs10=(0, 0, 10 ** 5), lvl10=(1, 1, 30))
    out = lbb.band_metrics("Tristana", 600, cs=50, level=5)
    assert _metric_set(out) == {"cs_at_10", "level_at_10"}


# ---------------------------------------------------------------------------
# G1: a distribution outside the metric's live range is no band.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("cs10", [(-50.0, -20.0, -10.0), (-1, 75, 90),
                                  (60, 75, 10 ** 5 + 1),
                                  (60, 10 ** 5000, 10 ** 5000)])
def test_g1_implausible_cs_distribution_is_no_band(monkeypatch, cs10):
    _install(monkeypatch, cs10=cs10)
    out = lbb.band_metrics("Tristana", 600, cs=80, level=7)
    assert _metric_set(out) == {"level_at_10"}


@pytest.mark.parametrize("lvl10", [(40, 50, 60), (0, 7, 8), (6, 7, 31.5)])
def test_g1_implausible_level_distribution_is_no_band(monkeypatch, lvl10):
    _install(monkeypatch, lvl10=lvl10)
    out = lbb.band_metrics("Tristana", 600, cs=80, level=7)
    assert _metric_set(out) == {"cs_at_10"}


def test_g1_band_dicts_stay_strict_json_with_a_huge_int_median(monkeypatch):
    _install(monkeypatch, cs10=(60, 10 ** 5000, 10 ** 5000))
    out = lbb.band_metrics("Tristana", 600, cs=80, level=7)
    json.dumps(out, allow_nan=False)  # raised ValueError at HEAD


# ---------------------------------------------------------------------------
# G2: band and p50 describe ONE distribution.
# ---------------------------------------------------------------------------
def test_g2_band_matches_the_median_it_is_shown_with(monkeypatch):
    # rank_value read the OLD distribution (60/75/90 -> 95 is top quartile);
    # the cache then reloaded and get() answers the NEW one (100/120/140).
    monkeypatch.setattr(benchmarks, "games_for", lambda c, m: 20 if m == "sr" else 0)
    monkeypatch.setattr(benchmarks, "rank_value", lambda c, m, k, v: "above-p75")
    monkeypatch.setattr(
        benchmarks, "get",
        lambda c, m, k: {"p25": 100.0, "p50": 120.0, "p75": 140.0},
    )
    out = lbb.band_metrics("Tristana", 600, cs=95)
    assert [(b["band"], b["p50"]) for b in out] == [("below-p25", 120.0)]
    assert "bottom quartile" in out[0]["line"]


@pytest.mark.parametrize(("value", "band"), [(59, "below-p25"), (60, "p25-p50"),
                                        (75, "p50-p75"), (90, "above-p75")])
def test_g2_local_bucket_matches_rank_value_semantics(monkeypatch, value, band):
    _install(monkeypatch)
    out = lbb.band_metrics("Tristana", 600, cs=value)
    assert [b["band"] for b in out] == [band]
    assert benchmarks.rank_value("Tristana", "sr", "cs_at_10", float(value)) == band


# ---------------------------------------------------------------------------
# G3: the ranker's answer must be one of the four buckets.
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("junk", [None, "weird", 5, "", "in-range"])
def test_g3_non_bucket_band_is_no_band(monkeypatch, junk):
    def _bad_get(*a, **k):
        raise RuntimeError("get blew up")

    monkeypatch.setattr(benchmarks, "games_for", lambda c, m: 20 if m == "sr" else 0)
    monkeypatch.setattr(benchmarks, "rank_value", lambda c, m, k, v: junk)
    monkeypatch.setattr(benchmarks, "get", _bad_get)
    assert lbb.band_metrics("Tristana", 600, cs=80) == []


def test_g3_bucket_band_with_unreadable_entry_still_bands(monkeypatch):
    def _bad_get(*a, **k):
        raise RuntimeError("get blew up")

    monkeypatch.setattr(benchmarks, "games_for", lambda c, m: 20 if m == "sr" else 0)
    monkeypatch.setattr(benchmarks, "rank_value", lambda c, m, k, v: "p25-p50")
    monkeypatch.setattr(benchmarks, "get", _bad_get)
    out = lbb.band_metrics("Tristana", 600, cs=80)
    assert [(b["band"], b["p50"]) for b in out] == [("p25-p50", None)]


# ---------------------------------------------------------------------------
# G4: band_from_state tries the next alias when one is unusable.
# ---------------------------------------------------------------------------
def test_g4_overlong_alias_falls_through_to_the_next(monkeypatch):
    _install(monkeypatch)
    state = {"champion": "x" * 65, "champion_name": "Tristana",
             "game_time_s": 600, "cs": 95}
    out = lbb.band_from_state(state)
    assert _metric_set(out) == {"cs_at_10"}
    assert out[0]["line"] == "CS at 10: top quartile on Tristana."


def test_g4_first_usable_alias_still_wins(monkeypatch):
    _install(monkeypatch)
    state = {"champion": " Tristana ", "champion_name": "Nobody",
             "game_time_s": 600, "cs": 95}
    assert _metric_set(lbb.band_from_state(state)) == {"cs_at_10"}
