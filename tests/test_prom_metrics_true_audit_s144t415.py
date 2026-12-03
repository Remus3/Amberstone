"""Lane 8 (true-audit) s144 cycle 415: core/prom_metrics.py hardening.

core/prom_metrics.py is the zero-dep Prometheus text-format 0.0.4 writer
behind https://127.0.0.1:8888/metrics. RC's processes run for days, and a
metric keeps its value for the life of the process, so one bad emit either
poisons a series until restart or makes the whole exposition body invalid
(Prometheus rejects the ENTIRE scrape on one malformed family, not just the
bad line).

F1 (S144-T-58) Histogram `_sum` used repr(), so a non-finite sum (two finite
   observations of 1e308 overflow to inf) rendered `inf` / `nan` instead of
   the text-format spelling `+Inf` / `NaN`.
F2 Histogram.observe(NaN / +-Inf) poisoned `_sum` for the life of the
   process (NaN + x is NaN), so rate(sum)/rate(count) read NaN forever.
F3 Counter.inc(NaN) passed the `amount < 0` guard (NaN < 0 is False) and
   inc(+Inf) was accepted, so the counter read NaN / +Inf forever.
F4 A histogram bucket list containing +Inf emitted a SECOND le="+Inf" series
   (duplicate series = scrape rejected); a NaN bound rendered le="nan"; a
   -Inf bound rendered le="-inf".
F5 Registering a second metric under an existing name (importlib.reload of a
   module that declares metrics, or one module imported under two names)
   emitted a second HELP / TYPE block for the same name - the format allows
   one, so the scrape was rejected.
F6 HELP text was not escaped: a newline in it split the HELP line and the
   tail became a garbage sample line.
F7 Metric and label names were never validated: an invalid name, a reserved
   `__` label, a duplicate label name or a histogram label named `le` all
   produced an invalid body instead of failing fast at construction.
F8 A labelled metric silently IGNORED an unknown label kwarg (an unlabelled
   one already raised), so a typo dropped the intended label value unseen.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

import pytest

from core import coach_trace, cost_tracker, riot_api
from core import prom_metrics as pm
from dashboard import routes_metrics

# Imported at module load, before the autouse fixture swaps the registry, so
# their metrics always land in the REAL registry whatever the test order.
_LIVE_DECLARERS = (cost_tracker, coach_trace, riot_api, routes_metrics)

_SAMPLE = re.compile(
    r'^[a-zA-Z_:][a-zA-Z0-9_:]*'
    r'(\{([a-zA-Z_][a-zA-Z0-9_]*="([^"\\\n]|\\["\\n])*",?)*\})?'
    r' (NaN|[+-]Inf|-?[0-9]+(\.[0-9]+)?([eE][+-]?[0-9]+)?)$'
)


@pytest.fixture(autouse=True)
def _fresh_registry(monkeypatch):
    """Every test gets an empty registry, so nothing leaks into live names."""
    monkeypatch.setattr(pm, "_REGISTRY", [])


def _body() -> str:
    return pm.render_all()


def _lines(name: str) -> list:
    return [ln for ln in _body().splitlines()
            if ln.startswith(name) and not ln.startswith("#")]


def _assert_valid_exposition(body: str) -> None:
    seen_help: set = set()
    seen_type: set = set()
    seen_series: set = set()
    for ln in body.splitlines():
        if not ln:
            continue
        if ln.startswith("# HELP "):
            name = ln.split(" ", 3)[2]
            assert name not in seen_help, f"second HELP for {name}"
            seen_help.add(name)
            continue
        if ln.startswith("# TYPE "):
            name = ln.split(" ", 3)[2]
            assert name not in seen_type, f"second TYPE for {name}"
            seen_type.add(name)
            continue
        assert _SAMPLE.match(ln), f"invalid sample line: {ln!r}"
        series = ln.rsplit(" ", 1)[0]
        assert series not in seen_series, f"duplicate series: {series}"
        seen_series.add(series)


# -- characterization (green before the fix) -------------------------------

class TestCharacterization:
    def test_c1_counter_unlabelled_renders_zero_before_any_inc(self):
        pm.Counter("t_c1_total", "help")
        assert _lines("t_c1_total") == ["t_c1_total 0"]

    def test_c2_counter_labels_render_sorted_and_escaped(self):
        c = pm.Counter("t_c2_total", "help", labelnames=("k",))
        c.inc(2, k='a"b\\c\nd')
        c.inc(k="a")
        assert _lines("t_c2_total") == [
            't_c2_total{k="a"} 1',
            't_c2_total{k="a\\"b\\\\c\\nd"} 2',
        ]

    def test_c3_counter_negative_amount_is_dropped(self):
        c = pm.Counter("t_c3_total", "help")
        c.inc(-1)
        c.inc(-math.inf)
        assert _lines("t_c3_total") == ["t_c3_total 0"]

    def test_c4_gauge_nonfinite_set_renders_spec_spelling(self):
        g = pm.Gauge("t_c4", "help", labelnames=("k",))
        g.set(math.nan, k="n")
        g.set(math.inf, k="p")
        g.set(-math.inf, k="q")
        assert _lines("t_c4") == [
            't_c4{k="n"} NaN', 't_c4{k="p"} +Inf', 't_c4{k="q"} -Inf']

    def test_c5_finite_histogram_sum_keeps_repr_text(self):
        h = pm.Histogram("t_c5", "help", buckets=(1.0,))
        h.observe(0.25)
        assert "t_c5_sum 0.25" in _lines("t_c5_sum")
        h2 = pm.Histogram("t_c5b", "help", buckets=(1.0,))
        h2.observe(0)
        assert _lines("t_c5b_sum") == ["t_c5b_sum 0.0"]

    def test_c6_histogram_buckets_are_cumulative(self):
        h = pm.Histogram("t_c6", "help", buckets=(1.0, 2.0))
        h.observe(0.5)
        h.observe(1.5)
        h.observe(9.0)
        assert _lines("t_c6_bucket") == [
            't_c6_bucket{le="1.0"} 1',
            't_c6_bucket{le="2.0"} 2',
            't_c6_bucket{le="+Inf"} 3',
        ]
        assert _lines("t_c6_count") == ["t_c6_count 3"]

    def test_c7_missing_label_raises_value_error(self):
        c = pm.Counter("t_c7_total", "help", labelnames=("a", "b"))
        with pytest.raises(ValueError):
            c.inc(a="x")

    def test_c8_unlabelled_metric_with_label_raises(self):
        c = pm.Counter("t_c8_total", "help")
        with pytest.raises(ValueError):
            c.inc(a="x")

    def test_c9_render_all_ends_with_newline(self):
        pm.Gauge("t_c9", "help").set(1)
        assert _body().endswith("\n")

    def test_c10_every_live_metric_name_still_constructs(self):
        # Every name RC declares today must still pass the F7 validation.
        for name in ("rc_coach_latency_seconds", "rc_coach_calls_total",
                     "rc_riot_api_cache_over_cap", "rc_alive"):
            pm.Gauge(name, "help")


# -- F1 (S144-T-58): non-finite _sum spelling ---------------------------------

class TestF1HistogramSumSpelling:
    def test_f1_overflowed_sum_renders_plus_inf(self):
        h = pm.Histogram("t_f1", "help", buckets=(1.0,))
        h.observe(1e308)
        h.observe(1e308)
        assert _lines("t_f1_sum") == ["t_f1_sum +Inf"]
        _assert_valid_exposition(_body())

    def test_f1_overflowed_negative_sum_renders_minus_inf(self):
        h = pm.Histogram("t_f1n", "help", buckets=(1.0,))
        h.observe(-1e308)
        h.observe(-1e308)
        assert _lines("t_f1n_sum") == ["t_f1n_sum -Inf"]


# -- F2: non-finite observation must not poison the histogram ---------------

class TestF2HistogramNonFiniteObserve:
    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_f2_nonfinite_observation_is_dropped(self, bad):
        h = pm.Histogram("t_f2", "help", buckets=(1.0,))
        h.observe(0.5)
        h.observe(bad)
        h.observe(0.25)
        assert _lines("t_f2_sum") == ["t_f2_sum 0.75"]
        assert _lines("t_f2_count") == ["t_f2_count 2"]
        assert _lines("t_f2_bucket") == [
            't_f2_bucket{le="1.0"} 2', 't_f2_bucket{le="+Inf"} 2']

    def test_f2_int_past_the_float_range_is_dropped_not_raised(self):
        h = pm.Histogram("t_f2c", "help", buckets=(1.0,))
        h.observe(0.5)
        h.observe(10 ** 400)
        assert _lines("t_f2c_count") == ["t_f2c_count 1"]

    def test_f2_junk_string_observation_still_raises(self):
        # Only the overflow is absorbed; a non-number stays a caller bug.
        h = pm.Histogram("t_f2d", "help", buckets=(1.0,))
        with pytest.raises(ValueError):
            h.observe("abc")

    def test_f2_nonfinite_first_observation_creates_no_series(self):
        h = pm.Histogram("t_f2b", "help", buckets=(1.0,))
        h.observe(math.nan)
        assert _lines("t_f2b_") == []


# -- F3: non-finite counter increment must not poison the counter -----------

class TestF3CounterNonFiniteInc:
    @pytest.mark.parametrize("bad", [math.nan, math.inf])
    def test_f3_nonfinite_increment_is_dropped(self, bad):
        c = pm.Counter("t_f3_total", "help")
        c.inc(2)
        c.inc(bad)
        c.inc(1)
        assert _lines("t_f3_total") == ["t_f3_total 3"]

    def test_f3_nonfinite_first_increment_creates_no_labelled_series(self):
        c = pm.Counter("t_f3b_total", "help", labelnames=("k",))
        c.inc(math.nan, k="x")
        assert _lines("t_f3b_total") == []

    def test_f3_int_past_the_float_range_is_dropped_not_raised(self):
        c = pm.Counter("t_f3c_total", "help")
        c.inc(1)
        c.inc(10 ** 400)
        assert _lines("t_f3c_total") == ["t_f3c_total 1"]

    def test_f3_unknown_label_still_raises_on_a_nonfinite_inc(self):
        # The finite check must not short-circuit label validation.
        c = pm.Counter("t_f3d_total", "help", labelnames=("k",))
        with pytest.raises(ValueError):
            c.inc(math.nan, kk="x")


# -- F4: bucket bounds ---------------------------------------------------------

class TestF4BucketBounds:
    def test_f4_explicit_inf_bucket_does_not_duplicate_the_inf_series(self):
        h = pm.Histogram("t_f4", "help", buckets=(1.0, math.inf))
        h.observe(0.5)
        h.observe(5.0)
        inf_lines = [ln for ln in _lines("t_f4_bucket") if 'le="+Inf"' in ln]
        assert inf_lines == ['t_f4_bucket{le="+Inf"} 2']
        _assert_valid_exposition(_body())

    def test_f4_nan_bucket_is_refused_at_construction(self):
        with pytest.raises(ValueError):
            pm.Histogram("t_f4n", "help", buckets=(1.0, math.nan))

    def test_f4_minus_inf_bucket_renders_spec_spelling(self):
        h = pm.Histogram("t_f4m", "help", buckets=(-math.inf, 1.0))
        h.observe(0.5)
        assert 't_f4m_bucket{le="-Inf"} 0' in _lines("t_f4m_bucket")
        _assert_valid_exposition(_body())


# -- F5: one HELP / TYPE per name ----------------------------------------------

class TestF5DuplicateRegistration:
    def test_f5_reregistering_a_name_replaces_the_old_metric(self):
        old = pm.Counter("t_f5_total", "old help")
        old.inc(7)
        new = pm.Counter("t_f5_total", "new help")
        new.inc(1)
        body = _body()
        assert body.count("# HELP t_f5_total ") == 1
        assert body.count("# TYPE t_f5_total ") == 1
        assert "# HELP t_f5_total new help" in body
        assert _lines("t_f5_total") == ["t_f5_total 1"]
        _assert_valid_exposition(body)

    def test_f5_replacement_keeps_registry_position(self):
        pm.Gauge("t_f5a", "a")
        pm.Gauge("t_f5b", "b")
        pm.Gauge("t_f5a", "a2")
        assert [m.name for m in pm._REGISTRY] == ["t_f5a", "t_f5b"]

    def test_f5_reload_of_a_declaring_module_keeps_one_family(
            self, tmp_path, monkeypatch):
        import importlib
        import sys
        mod = tmp_path / "t_f5_declarer.py"
        mod.write_text(
            "from core.prom_metrics import Counter\n"
            "C = Counter('t_f5_reload_total', 'h')\n",
            encoding="ascii")
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            m = importlib.import_module("t_f5_declarer")
            importlib.reload(m)
        finally:
            sys.modules.pop("t_f5_declarer", None)
        assert _body().count("# TYPE t_f5_reload_total ") == 1


# -- F6: HELP escaping -----------------------------------------------------------

class TestF6HelpEscaping:
    def test_f6_newline_and_backslash_in_help_are_escaped(self):
        pm.Gauge("t_f6", "line one\nt_f6 999\\x").set(1)
        body = _body()
        assert "# HELP t_f6 line one\\nt_f6 999\\\\x" in body
        assert _lines("t_f6") == ["t_f6 1"]
        _assert_valid_exposition(body)


# -- F7: name validation -----------------------------------------------------------

class TestF7NameValidation:
    @pytest.mark.parametrize("name", [
        "bad-name", "1abc", "", "has space", "x{y}", "a\nb"])
    def test_f7_invalid_metric_name_is_refused(self, name):
        with pytest.raises(ValueError):
            pm.Counter(name, "help")

    @pytest.mark.parametrize("label", ["bad-label", "1x", "__reserved", "",
                                       "a:b"])
    def test_f7_invalid_label_name_is_refused(self, label):
        with pytest.raises(ValueError):
            pm.Gauge("t_f7", "help", labelnames=(label,))

    def test_f7_duplicate_label_name_is_refused(self):
        with pytest.raises(ValueError):
            pm.Gauge("t_f7d", "help", labelnames=("a", "a"))

    def test_f7_histogram_label_le_is_refused(self):
        with pytest.raises(ValueError):
            pm.Histogram("t_f7h", "help", labelnames=("le",))

    def test_f7_gauge_label_le_is_allowed(self):
        pm.Gauge("t_f7g", "help", labelnames=("le",)).set(1, le="x")
        assert _lines("t_f7g") == ['t_f7g{le="x"} 1']

    def test_f7_colon_metric_name_is_allowed(self):
        pm.Gauge("t:f7c", "help").set(1)
        assert _lines("t:f7c") == ["t:f7c 1"]

    def test_f7_refused_metric_is_not_registered(self):
        with pytest.raises(ValueError):
            pm.Counter("bad-name", "help")
        with pytest.raises(ValueError):
            pm.Histogram("t_f7r", "help", buckets=(math.nan,))
        with pytest.raises(ValueError):
            pm.Histogram("t_f7s", "help", labelnames=("le",))
        assert pm._REGISTRY == []

    def test_f7_refused_reregistration_keeps_the_old_metric(self):
        old = pm.Histogram("t_f7k", "help", buckets=(1.0,))
        with pytest.raises(ValueError):
            pm.Histogram("t_f7k", "help", buckets=(math.nan,))
        assert [old] == pm._REGISTRY


# -- F8: unknown label kwarg -------------------------------------------------------

class TestF8UnknownLabel:
    def test_f8_extra_label_on_labelled_metric_raises(self):
        c = pm.Counter("t_f8_total", "help", labelnames=("model",))
        with pytest.raises(ValueError):
            c.inc(model="m", modle="typo")
        assert _lines("t_f8_total") == []

    def test_f8_extra_label_on_gauge_and_histogram_raises(self):
        g = pm.Gauge("t_f8g", "help", labelnames=("a",))
        h = pm.Histogram("t_f8h", "help", buckets=(1.0,), labelnames=("a",))
        with pytest.raises(ValueError):
            g.set(1, a="x", b="y")
        with pytest.raises(ValueError):
            g.clear(a="x", b="y")
        with pytest.raises(ValueError):
            h.observe(1, a="x", b="y")


# -- the live declarers still render a valid body ------------------------------

def test_live_declarers_render_valid_exposition(monkeypatch):
    """The real RC modules' declared metrics pass validation and render a
    body with one HELP / TYPE per name. Nothing is emitted here (so the
    live objects are not mutated); labelled families render headers only.
    """
    monkeypatch.setattr(pm, "_REGISTRY", [])
    for mod in _LIVE_DECLARERS:
        for attr in vars(mod).values():
            if isinstance(attr, pm._Metric):
                pm._register(attr)
    names = [m.name for m in pm._REGISTRY]
    assert len(names) == len(set(names)) and len(names) >= 15
    _assert_valid_exposition(pm.render_all())


def test_module_is_ascii_and_lf():
    raw = (Path(__file__).resolve().parents[1]
           / "core" / "prom_metrics.py").read_bytes()
    assert raw.isascii()
    assert b"\r" not in raw
