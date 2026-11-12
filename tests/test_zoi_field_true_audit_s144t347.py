"""s144 true-audit cycle 347: core/zoi_field.py hardening (S144-T-1045..1049).

field_dmz(bubbles) feeds the live ``zoi.dmz`` key that compute_zoi
(core/zoi_influence.py) adds to /api/state when a roster is present; the
minimap ZOI panel (web/js/panels/minimap_zoi.js normDmz) paints it.

- S144-T-1045: one bubble with a number too large for a float (a huge int
  cx / cy / weight / r_frac) raised OverflowError inside _num, so the outer
  fail-soft returned None and the WHOLE frontier vanished. The module docstring
  says malformed bubbles are skipped; now they are (and a huge r_frac is the
  default radius, like any other unusable r_frac).
- S144-T-1046: the field was summed at the caller's raw weight scale, so
  finite but huge weights overflowed to inf and inf - inf, and band_w_frac
  (and path points) came out NaN - a bare NaN token in /api/state. Tiny
  weights fell under the absolute _EPS gradient floor and were always read as
  a flat 0.5 band. The zero contour and the field-relative band are both
  scale-invariant by design, so the weights are now normalised by the largest
  magnitude first; every output number is finite.
- S144-T-1047: a field that is zero up to float rounding (equal and opposite
  team weights at one spot, e.g. 0.1 + 0.2 vs 0.3) produced a 24-point
  frontier traced through rounding noise with a 0.5 band. The docstring says an
  all-zero field is degenerate (None); near-zero samples now snap to zero.
- S144-T-1048: the band-width gradient divided by 2 * delta even when a probe
  was clamped at the box edge, halving the gradient (doubling the band) for a
  frontier whose centroid sits near an edge. It now divides by the real span.
- S144-T-1049: the never-raises fallback swallowed every exception silently;
  it now logs one throttled WARNING naming the exception class only.
"""
import json
import logging
import math

import pytest

import core.zoi_field as zf
from core.zoi_field import field_dmz


def _bub(team, cx, cy, w=1.0, r=0.1):
    return {"team": team, "cx": cx, "cy": cy, "r_frac": r, "weight": w}


def _good():
    return [_bub("blue", 0.3, 0.7), _bub("red", 0.7, 0.3)]


def _strict(out):
    return json.dumps(out, allow_nan=False)


def _all_finite(out):
    nums = [out["band_w_frac"]] + [v for p in out["path"] for v in p]
    return all(isinstance(v, float) and math.isfinite(v) for v in nums)


# --- S144-T-1045: a too-large number skips that bubble only ----------------

@pytest.mark.parametrize("field", ["cx", "cy", "weight"])
def test_huge_int_field_skips_only_that_bubble(field):
    bad = _bub("blue", 0.5, 0.5)
    bad[field] = 10 ** 400
    base = field_dmz(_good())
    assert base is not None
    assert field_dmz([*_good(), bad]) == base


def test_huge_int_r_frac_reads_as_default_radius():
    huge = _bub("blue", 0.5, 0.6, r=10 ** 400)
    missing = _bub("blue", 0.5, 0.6, r=None)
    expect = field_dmz([*_good(), missing])
    assert expect is not None
    assert field_dmz([*_good(), huge]) == expect


def test_num_reads_huge_int_as_none():
    assert zf._num(10 ** 400) is None
    assert zf._num(-(10 ** 400)) is None
    assert zf._num(7) == 7.0


# --- S144-T-1046: scale-invariant, always finite --------------------------

@pytest.mark.parametrize("w", [1e308, 1.7e308, 1e300, 1e-12, 1e-300])
def test_extreme_equal_weights_match_unit_weights(w):
    layout = [("blue", 0.3, 0.7), ("blue", 0.31, 0.7), ("red", 0.7, 0.3)]
    unit = field_dmz([_bub(t, x, y, w=1.0) for (t, x, y) in layout])
    scaled = field_dmz([_bub(t, x, y, w=w) for (t, x, y) in layout])
    assert unit is not None
    assert scaled == unit
    _strict(scaled)


def test_huge_weights_never_emit_nan_or_inf():
    out = field_dmz([
        _bub("blue", 0.3, 0.7, w=1.7e308), _bub("blue", 0.3, 0.7, w=1.7e308),
        _bub("red", 0.35, 0.65, w=1.7e308), _bub("red", 0.7, 0.3, w=1.7e308),
    ])
    assert out is not None
    assert _all_finite(out)
    _strict(out)


def test_tiny_weights_band_is_not_forced_flat():
    unit = field_dmz(_good())
    tiny = field_dmz([_bub("blue", 0.3, 0.7, w=1e-12),
                      _bub("red", 0.7, 0.3, w=1e-12)])
    assert unit is not None
    assert unit["band_w_frac"] != 0.5
    assert tiny == unit


# --- S144-T-1047: a rounding-noise field is degenerate --------------------

def test_cancelling_weights_at_one_spot_is_degenerate():
    out = field_dmz([
        _bub("blue", 0.5, 0.5, w=0.1), _bub("blue", 0.5, 0.5, w=0.2),
        _bub("red", 0.5, 0.5, w=0.3),
    ])
    assert out is None


def test_exact_cancellation_still_degenerate():
    assert field_dmz([_bub("blue", 0.5, 0.5), _bub("red", 0.5, 0.5)]) is None


# --- S144-T-1048: band gradient uses the real probe span ------------------

def _ref_band(path, sources):
    mx = sum(p[0] for p in path) / len(path)
    my = sum(p[1] for p in path) / len(path)
    d = 0.03
    x1, x0 = min(mx + d, 1.0), max(mx - d, 0.0)
    y1, y0 = min(my + d, 1.0), max(my - d, 0.0)
    gx = (zf._field_at(x1, my, sources) - zf._field_at(x0, my, sources)) / (x1 - x0)
    gy = (zf._field_at(mx, y1, sources) - zf._field_at(mx, y0, sources)) / (y1 - y0)
    grad = math.hypot(gx, gy)
    mag = sum(abs(s["sw"]) for s in sources)
    return min(max((mag / grad) * 0.02, 0.02), 0.5)


@pytest.mark.parametrize("edge", [1.0, 0.99, 0.0, 0.005])
def test_band_gradient_divides_by_clamped_span(edge):
    sources = [zf._valid_source(_bub("blue", 0.2, 0.5, w=1.0, r=0.3)),
               zf._valid_source(_bub("red", 0.8, 0.5, w=1.0, r=0.3))]
    path = [(edge, 0.4), (edge, 0.6)]
    got = zf._band_width(path, sources)
    assert got == pytest.approx(_ref_band(path, sources), rel=1e-12)


@pytest.mark.parametrize("edge", [1.0, 0.99, 0.0, 0.005])
def test_band_gradient_divides_by_clamped_span_vertical(edge):
    sources = [zf._valid_source(_bub("blue", 0.5, 0.2, w=1.0, r=0.3)),
               zf._valid_source(_bub("red", 0.5, 0.8, w=1.0, r=0.3))]
    path = [(0.4, edge), (0.6, edge)]
    got = zf._band_width(path, sources)
    assert got == pytest.approx(_ref_band(path, sources), rel=1e-12)


def test_band_interior_centroid_unchanged():
    sources = [zf._valid_source(_bub("blue", 0.2, 0.5, w=1.0, r=0.3)),
               zf._valid_source(_bub("red", 0.8, 0.5, w=1.0, r=0.3))]
    path = [(0.5, 0.4), (0.5, 0.6)]
    assert zf._band_width(path, sources) == pytest.approx(
        _ref_band(path, sources), rel=1e-12)


# --- S144-T-1049: the fallback is logged, class only, throttled -----------

def test_fallback_logs_class_only_and_is_throttled(monkeypatch, caplog):
    secret = "SENTINEL-DMZ-DETAIL-qqq"  # rc-credential-scan: allow-fixture

    def _boom(_b):
        raise RuntimeError(secret)

    monkeypatch.setattr(zf, "_field_dmz_impl", _boom)
    monkeypatch.setattr(zf, "_last_warn_at", None)
    with caplog.at_level(logging.WARNING, logger="core.zoi_field"):
        assert field_dmz(_good()) is None
        assert field_dmz(_good()) is None
    recs = [r for r in caplog.records if r.name == "core.zoi_field"]
    assert len(recs) == 1
    text = recs[0].getMessage()
    assert "RuntimeError" in text
    assert secret not in text
    assert recs[0].exc_info is None


def test_fallback_log_failure_never_raises(monkeypatch):
    def _boom(_b):
        raise ValueError("x")

    def _bad_warning(*_a, **_k):
        raise OSError("log sink down")

    monkeypatch.setattr(zf, "_field_dmz_impl", _boom)
    monkeypatch.setattr(zf, "_last_warn_at", None)
    monkeypatch.setattr(zf._log, "warning", _bad_warning)
    assert field_dmz(_good()) is None


@pytest.mark.parametrize("bad", [float("nan"), float("inf")])
def test_non_finite_band_is_never_emitted(monkeypatch, bad):
    monkeypatch.setattr(zf, "_band_width", lambda _p, _s: bad)
    assert field_dmz(_good()) is None


def test_non_finite_path_point_is_never_emitted(monkeypatch):
    monkeypatch.setattr(zf, "_row_crossings",
                        lambda _g, _n, _s: [(float("nan"), 0.1), (0.5, 0.2)])
    monkeypatch.setattr(zf, "_col_crossings", lambda _g, _n, _s: [])
    monkeypatch.setattr(zf, "_band_width", lambda _p, _s: 0.1)
    assert field_dmz(_good()) is None


# --- characterization: valid input keeps its shape ------------------------

def test_valid_pair_payload_is_strict_and_in_box():
    out = field_dmz(_good())
    assert out is not None
    assert set(out) == {"path", "band_w_frac"}
    assert len(out["path"]) >= 2
    assert _all_finite(out)
    assert all(0.0 <= v <= 1.0 for p in out["path"] for v in p)
    assert 0.02 <= out["band_w_frac"] <= 0.5
    _strict(out)
