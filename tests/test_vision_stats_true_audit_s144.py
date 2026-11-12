"""s144 true-audit of vision_server/_stats.py (S144-T-1123..1126).

The module is the one mutator and the one snapshot behind the :8889 /stats
endpoint. Findings pinned here:

- S144-T-1123: ``_record`` stored any ``ms`` verbatim. The relay and inference
  callers time with the WALL clock (``time.time()``), so a clock step back
  during a request handed in a negative duration that was SUBTRACTED from the
  lifetime ``total_ms`` and drawn as a negative sparkline point; a non-finite
  float (nan / inf) poisoned ``total_ms`` for the life of the process and made
  every later /stats body invalid JSON (``NaN`` / ``Infinity``); ``None`` or a
  str raised TypeError out of a recorder that runs on error paths. A duration
  is now a non-negative int (int and finite float only, never bool; anything
  else records 0).
- S144-T-1124: ``tokens`` had the same shape: a negative count was
  subtracted from ``tokens_est`` and nan was truthy and poisoned it. Only a
  positive int / finite float adds.
- S144-T-1125: ``ok`` was stored verbatim in the request log while the error
  counter read its truthiness; the log now carries the same bool the counter
  used.
- S144-T-1126: ``ocr_stack_ok()`` raised ValueError when a module is in
  sys.modules with ``__spec__`` None (``importlib.util.find_spec``'s
  contract), which took /stats down; and ``get_stats()`` called it (a
  sys.path scan) and ``api_key_present()`` while HOLDING ``_stats_lock``,
  so every recorder on every request thread waited on it. An imported module
  now counts as present, a None entry as absent, and both capability reads
  run outside the lock.
"""
from __future__ import annotations

import copy
import json
import sys
import types
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from vision_server import _stats as st  # noqa: E402

_KIND = "s144_true_audit_kind"


@pytest.fixture
def restore_stats():
    """Snapshot the module's shared counters and rings; restore afterwards."""
    with st._stats_lock:
        saved = copy.deepcopy(st._stats)
        log = list(st._log_ring)
        lat = list(st._latency_ring)
    yield
    with st._stats_lock:
        st._stats.clear()
        st._stats.update(saved)
        st._log_ring.clear()
        st._log_ring.extend(log)
        st._latency_ring.clear()
        st._latency_ring.extend(lat)


def _kind() -> dict:
    with st._stats_lock:
        return dict(st._stats[_KIND])


def _last_log() -> dict:
    with st._stats_lock:
        return dict(st._log_ring[-1])


def _last_lat() -> dict:
    with st._stats_lock:
        return dict(st._latency_ring[-1])


# -- characterization: the documented behaviour that must not move ----------

def test_valid_record_counts_calls_errors_ms_and_tokens(restore_stats):
    st._record(_KIND, 120, ok=True, tokens=50)
    st._record(_KIND, 30, ok=False)
    s = _kind()
    assert s["calls"] == 2
    assert s["errors"] == 1
    assert s["total_ms"] == 150
    assert s["tokens_est"] == 50
    assert _last_log()["kind"] == _KIND
    assert _last_log()["ms"] == 30
    assert _last_lat()["ms"] == 30


def test_get_stats_keeps_its_keys(restore_stats):
    out = st.get_stats()
    assert list(out) == ["uptime_s", "stats", "capture_skip", "obs_lane",
                         "gdi_lane", "log", "latency_60", "python",
                         "vision_model", "coach_model", "api_key_ok",
                         "ocr_stack_ok"]


# -- S144-T-1123: durations ---------------------------------------------------

@pytest.mark.parametrize("neg", [-2000, -2.5])
def test_negative_duration_is_not_subtracted(restore_stats, neg):
    st._record(_KIND, 100)
    st._record(_KIND, neg)
    assert _kind()["total_ms"] == 100
    assert _last_log()["ms"] == 0
    assert _last_lat()["ms"] == 0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_duration_never_poisons_the_json(restore_stats, bad):
    st._record(_KIND, 40)
    st._record(_KIND, bad)
    s = _kind()
    assert s["total_ms"] == 40
    assert s["calls"] == 2
    # A browser's JSON.parse refuses NaN / Infinity, so /stats must be strict.
    json.dumps(st.get_stats(), allow_nan=False)


@pytest.mark.parametrize("bad", [None, "15", True, [5], b"9"])
def test_non_numeric_duration_records_zero_and_never_raises(restore_stats, bad):
    st._record(_KIND, 7)
    st._record(_KIND, bad, ok=False)
    s = _kind()
    assert s["calls"] == 2
    assert s["errors"] == 1
    assert s["total_ms"] == 7
    assert type(_last_log()["ms"]) is int
    assert _last_log()["ms"] == 0


def test_finite_float_duration_is_an_int(restore_stats):
    st._record(_KIND, 12.9)
    assert _kind()["total_ms"] == 12
    assert type(_kind()["total_ms"]) is int
    assert type(_last_lat()["ms"]) is int


# -- S144-T-1124: token counts ------------------------------------------------

@pytest.mark.parametrize("bad", [-500, float("nan"), float("inf"), "10",
                                 True, None])
def test_bad_token_count_never_moves_tokens_est(restore_stats, bad):
    st._record(_KIND, 1, tokens=100)
    st._record(_KIND, 1, tokens=bad)
    assert _kind()["tokens_est"] == 100
    json.dumps(st.get_stats(), allow_nan=False)


def test_float_token_count_adds_as_int(restore_stats):
    st._record(_KIND, 1, tokens=100)
    st._record(_KIND, 1, tokens=20.0)
    assert _kind()["tokens_est"] == 120
    assert type(_kind()["tokens_est"]) is int


# -- S144-T-1125: the ok flag -------------------------------------------------

@pytest.mark.parametrize(("raw", "want"), [(None, False), (0, False),
                                           ("", False), (1, True),
                                           ("yes", True)])
def test_log_ok_is_the_bool_the_error_counter_used(restore_stats, raw, want):
    st._record(_KIND, 1, ok=raw)
    assert _last_log()["ok"] is want
    assert _kind()["errors"] == (0 if want else 1)


# -- S144-T-1126: the capability reads ----------------------------------------

def test_spec_less_module_counts_as_present(monkeypatch):
    for name in ("pytesseract", "PIL"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setattr(st, "_ocr_stack_error", "")
    assert st.ocr_stack_ok() is True


def test_none_module_entry_still_counts_as_absent(monkeypatch):
    monkeypatch.setitem(sys.modules, "PIL", types.ModuleType("PIL"))
    monkeypatch.setitem(sys.modules, "pytesseract", None)
    monkeypatch.setattr(st, "_ocr_stack_error", "")
    assert st.ocr_stack_ok() is False


def test_finder_error_reads_as_absent(monkeypatch):
    # find_spec of a dotted name whose parent is a plain (non-package) module
    # raises ModuleNotFoundError; a capability probe answers False instead.
    monkeypatch.setitem(sys.modules, "zz_s144_plain",
                        types.ModuleType("zz_s144_plain"))
    assert st._module_present("zz_s144_plain.sub") is False


def test_get_stats_survives_a_spec_less_module(monkeypatch, restore_stats):
    monkeypatch.setitem(sys.modules, "pytesseract",
                        types.ModuleType("pytesseract"))
    monkeypatch.setattr(st, "_ocr_stack_error", "")
    out = st.get_stats()
    assert isinstance(out["ocr_stack_ok"], bool)


def test_latched_import_failure_still_wins(monkeypatch):
    for name in ("pytesseract", "PIL"):
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    monkeypatch.setattr(st, "_ocr_stack_error", "ImportError: x")
    assert st.ocr_stack_ok() is False


def test_capability_reads_run_outside_the_stats_lock(monkeypatch,
                                                     restore_stats):
    held = []

    def _ocr() -> bool:
        held.append(("ocr", st._stats_lock.locked()))
        return True

    def _key() -> bool:
        held.append(("key", st._stats_lock.locked()))
        return False

    monkeypatch.setattr(st, "ocr_stack_ok", _ocr)
    monkeypatch.setattr(st, "api_key_present", _key)
    out = st.get_stats()
    assert sorted(held) == [("key", False), ("ocr", False)]
    assert out["ocr_stack_ok"] is True
    assert out["api_key_ok"] is False


def test_uptime_is_a_non_negative_int():
    up = st.get_stats()["uptime_s"]
    assert type(up) is int
    assert up >= 0
