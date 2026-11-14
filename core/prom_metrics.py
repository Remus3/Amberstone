# arch: zero-dep Counter/Gauge/Histogram | section=core | frozen=no
"""
core/prom_metrics.py - hand-rolled Prometheus exposition (T3 #12).

Zero-dep instrumentation pass. Exposes a `/metrics` endpoint emitting
Prometheus text format 0.0.4 so anything Prom-compatible can scrape RC's
runtime stats. Adding the actual scraper + Grafana stack is a separate
task; this module only produces the exposition body.

Three primitives:

    Counter   - monotonic. `.inc(amount=1.0, **labels)`.
    Gauge     - arbitrary value. `.set(value, **labels)`.
    Histogram - observation distribution. `.observe(value, **labels)`.
                Bucket counts are stored cumulatively, so render is just
                a per-bucket emit (no re-summation).

Each metric registers itself on construction; `render_all()` walks the
registry to produce the full text body. Concurrency is serialized by a
single module-level lock - the hot path is one dict lookup + one
arithmetic op per emit.

Labels are passed as kwargs to `inc/set/observe`. Label names are fixed
at construction; a missing OR unknown label at emit raises ValueError so
a typo fails fast in dev rather than silently dropping samples.

Validity contract (lane 8 s144 cycle 415). Prometheus rejects the WHOLE
scrape on one malformed family, and an RC process keeps a metric's value
for days, so the module guarantees the body stays valid text format:

- Metric and label names are checked at construction (ValueError): the
  text-format name grammar, no reserved `__` label, no duplicate label,
  no histogram label named `le`, and no NaN bucket bound.
- Registering a second metric under an existing name REPLACES the first
  in place (importlib.reload of a declaring module, or one module imported
  under two names), so a name never gets two HELP / TYPE blocks.
- HELP text is escaped (backslash, newline) per the spec.
- A Counter increment or a Histogram observation that is not finite is
  DROPPED (logged at debug): NaN + x is NaN and Inf + x is Inf, so one
  bad emit would otherwise poison the series until the process restarts.
  A Gauge keeps any value; a non-finite gauge renders NaN / +Inf / -Inf.
- Every non-finite sample value, bucket bound and histogram `_sum` is
  spelled NaN / +Inf / -Inf.
"""
from __future__ import annotations

import logging
import math
import re
import threading
from typing import Iterable, List, Tuple

_log = logging.getLogger("rc.prom_metrics")

_REGISTRY: List["_Metric"] = []
_LOCK = threading.Lock()

# Text format 0.0.4 name grammar. Label names exclude ':' and the `__`
# prefix is reserved for Prometheus-internal labels.
_METRIC_NAME = re.compile(r"[a-zA-Z_:][a-zA-Z0-9_:]*")
_LABEL_NAME = re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*")


def _escape_label(value: str) -> str:
    """Per spec: escape backslash, double-quote, and newline."""
    return (str(value)
            .replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n"))


def _escape_help(value: str) -> str:
    """Per spec: HELP text escapes backslash and newline (not the quote)."""
    return str(value).replace("\\", "\\\\").replace("\n", "\\n")


def _format_labels(labelnames: Tuple[str, ...],
                   labelvalues: Tuple[str, ...]) -> str:
    if not labelnames:
        return ""
    parts = [f'{n}="{_escape_label(v)}"'
             for n, v in zip(labelnames, labelvalues)]
    return "{" + ",".join(parts) + "}"


def _nonfinite(v: float) -> str:
    """Text-format spelling of a non-finite float (caller checked it)."""
    if math.isnan(v):
        return "NaN"
    return "+Inf" if v > 0 else "-Inf"


def _format_value(v: float) -> str:
    # Text format 0.0.4 spells non-finite samples NaN / +Inf / -Inf. int(v)
    # raises on all three, and a metric keeps its value, so ONE non-finite
    # set used to fail render_all() - and every later /metrics scrape - until
    # the process restarted (lane 8 s144 cycle 67).
    if not math.isfinite(v):
        return _nonfinite(v)
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return repr(v)


def _format_float(v: float) -> str:
    """repr() for a finite float, the spec spelling otherwise.

    Bucket bounds and the histogram `_sum` keep their historical repr()
    text ("1.0", "0.25"); only the non-finite case changes, because repr
    gives `inf` / `nan` where the text format says `+Inf` / `NaN`.
    """
    return repr(v) if math.isfinite(v) else _nonfinite(v)


def _format_bucket_le(le: float) -> str:
    return _format_float(le)


def _is_finite_number(v: float) -> bool:
    """True for a finite real; an int past the float range is not finite."""
    try:
        return math.isfinite(v)
    except OverflowError:
        return False


def _register(metric: "_Metric") -> None:
    """Add `metric`, replacing any registered metric of the same name.

    The replacement keeps the old entry's position so the exposition order
    is stable across a module reload.
    """
    with _LOCK:
        for i, existing in enumerate(_REGISTRY):
            if existing.name == metric.name:
                _REGISTRY[i] = metric
                return
        _REGISTRY.append(metric)


class _Metric:
    _kind = "untyped"
    _reserved_labels: Tuple[str, ...] = ()

    def __init__(self, name: str, help_text: str,
                 labelnames: Iterable[str] = ()) -> None:
        if not isinstance(name, str) or not _METRIC_NAME.fullmatch(name):
            raise ValueError(f"invalid metric name {name!r}")
        labelnames = tuple(labelnames)
        for ln in labelnames:
            if (not isinstance(ln, str) or not _LABEL_NAME.fullmatch(ln)
                    or ln.startswith("__")):
                raise ValueError(f"{name}: invalid label name {ln!r}")
            if ln in self._reserved_labels:
                raise ValueError(f"{name}: label name {ln!r} is reserved "
                                 f"for a {self._kind}")
        if len(set(labelnames)) != len(labelnames):
            raise ValueError(f"{name}: duplicate label name in "
                             f"{labelnames!r}")
        self.name = name
        self.help_text = help_text
        self.labelnames = labelnames

    def _labelvalues(self, labels: dict) -> Tuple[str, ...]:
        if not self.labelnames:
            if labels:
                raise ValueError(f"{self.name} has no labels but got {labels!r}")
            return ()
        unknown = sorted(set(labels) - set(self.labelnames))
        if unknown:
            raise ValueError(
                f"{self.name} got unknown label(s) {unknown!r}; "
                f"expected {self.labelnames!r}"
            )
        try:
            return tuple(str(labels[n]) for n in self.labelnames)
        except KeyError as exc:
            raise ValueError(
                f"{self.name} missing label {exc.args[0]!r}; "
                f"expected {self.labelnames!r}"
            ) from None

    def _header(self) -> List[str]:
        return [f"# HELP {self.name} {_escape_help(self.help_text)}",
                f"# TYPE {self.name} {self._kind}"]

    def render(self) -> List[str]:
        raise NotImplementedError


class Counter(_Metric):
    _kind = "counter"

    def __init__(self, name: str, help_text: str,
                 labelnames: Iterable[str] = ()) -> None:
        super().__init__(name, help_text, labelnames)
        self._values: dict = {}
        _register(self)

    def inc(self, amount: float = 1.0, **labels) -> None:
        if amount < 0:
            return
        lv = self._labelvalues(labels)
        if not _is_finite_number(amount):
            # NaN passes `amount < 0`; NaN or +Inf would then pin the
            # counter there for the life of the process.
            _log.debug("prom_metrics: %s dropped non-finite inc %r",
                       self.name, amount)
            return
        with _LOCK:
            self._values[lv] = self._values.get(lv, 0.0) + amount

    def render(self) -> List[str]:
        out = self._header()
        with _LOCK:
            items = sorted(self._values.items())
        if not items and not self.labelnames:
            out.append(f"{self.name} 0")
            return out
        for lv, v in items:
            out.append(f"{self.name}{_format_labels(self.labelnames, lv)} "
                       f"{_format_value(v)}")
        return out


class Gauge(_Metric):
    _kind = "gauge"

    def __init__(self, name: str, help_text: str,
                 labelnames: Iterable[str] = ()) -> None:
        super().__init__(name, help_text, labelnames)
        self._values: dict = {}
        _register(self)

    def set(self, value: float, **labels) -> None:
        lv = self._labelvalues(labels)
        with _LOCK:
            self._values[lv] = float(value)

    def clear(self, **labels) -> None:
        """Drop the sample, so the series is ABSENT until the next `set`.

        For a gauge refreshed at scrape time whose source became unknown:
        keeping the last value would serve a stale number as current.
        """
        lv = self._labelvalues(labels)
        with _LOCK:
            self._values.pop(lv, None)

    def render(self) -> List[str]:
        out = self._header()
        with _LOCK:
            items = sorted(self._values.items())
        for lv, v in items:
            out.append(f"{self.name}{_format_labels(self.labelnames, lv)} "
                       f"{_format_value(v)}")
        return out


# Default histogram buckets calibrated for Anthropic API call latency
# (seconds). Sub-100ms is local cache, sub-1s is fast-path Haiku, multi-
# second is Sonnet/vision, 30s+ is degraded.
DEFAULT_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 30.0)


class Histogram(_Metric):
    _kind = "histogram"
    _reserved_labels = ("le",)

    def __init__(self, name: str, help_text: str,
                 buckets: Iterable[float] = DEFAULT_BUCKETS,
                 labelnames: Iterable[str] = ()) -> None:
        super().__init__(name, help_text, labelnames)
        bounds = {float(b) for b in buckets}
        if any(math.isnan(b) for b in bounds):
            raise ValueError(f"{name}: a bucket bound is NaN")
        # render() always emits the le="+Inf" bucket itself; a caller's
        # own +Inf bound would emit that series twice.
        bounds.discard(math.inf)
        self.buckets = tuple(sorted(bounds))
        # labelvalues -> [bucket_counts (cumulative), sum, count]
        self._values: dict = {}
        _register(self)

    def observe(self, value: float, **labels) -> None:
        lv = self._labelvalues(labels)
        try:
            v = float(value)
        except OverflowError:
            # An int past the float range: drop it like any non-finite value.
            v = math.inf
        if not _is_finite_number(v):
            # A NaN or +-Inf observation would pin `_sum` there for the life
            # of the process, so rate(_sum) / rate(_count) reads NaN forever.
            _log.debug("prom_metrics: %s dropped non-finite observation %r",
                       self.name, v)
            return
        with _LOCK:
            entry = self._values.get(lv)
            if entry is None:
                entry = [[0] * len(self.buckets), 0.0, 0]
                self._values[lv] = entry
            counts = entry[0]
            for i, le in enumerate(self.buckets):
                if v <= le:
                    counts[i] += 1
            entry[1] += v
            entry[2] += 1

    def render(self) -> List[str]:
        out = self._header()
        with _LOCK:
            items = sorted((lv, (list(c), s, n))
                           for lv, (c, s, n) in self._values.items())
        for lv, (counts, total, n) in items:
            base = list(zip(self.labelnames, lv))
            for i, le in enumerate(self.buckets):
                bl = [*base, ("le", _format_bucket_le(le))]
                lstr = "{" + ",".join(
                    f'{k}="{_escape_label(v)}"' for k, v in bl) + "}"
                out.append(f"{self.name}_bucket{lstr} {counts[i]}")
            bl = [*base, ("le", "+Inf")]
            lstr = "{" + ",".join(
                f'{k}="{_escape_label(v)}"' for k, v in bl) + "}"
            out.append(f"{self.name}_bucket{lstr} {n}")
            blstr = _format_labels(self.labelnames, lv)
            # Finite sums keep repr() text; two finite observations can
            # still overflow to inf, which must read +Inf (S144-T-58).
            out.append(f"{self.name}_sum{blstr} {_format_float(total)}")
            out.append(f"{self.name}_count{blstr} {n}")
        return out


def render_all() -> str:
    """Return the full text-format exposition of every registered metric."""
    with _LOCK:
        metrics = list(_REGISTRY)
    lines: List[str] = []
    for m in metrics:
        lines.extend(m.render())
    lines.append("")
    return "\n".join(lines)
