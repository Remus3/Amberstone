# arch: true-audit hardening tests for the on-hit-AP roster loader (S144-T-1153..1157) | section=tests | frozen=no
"""S144-T-1153..1157 - ``core/ds_onhit_ap_roster.py`` true-audit (s144 cycle 365).

The loader feeds two live consumers: ``archetype_picks.default_for_champion``
(roster MEMBERSHIP routes a champion to the ``ds.onhit`` scorer) and
``daemon_slayer_client._onhit_coherence_for`` (the VALUE becomes the
``ap_ad_coherence`` field of every ``/rank-onhit`` request body). Each test
below pins one measured weakness of the pre-fix file:

* T-1153 - a file that parses but has the wrong SHAPE (a list, null, an object
  without a ``champions`` object) was cached as a SUCCESS: ``{}`` for the
  process lifetime, no log line - the "failure cached as success" class RM-439
  removed for unreadable files.
* T-1154 - ``coherence`` went through a bare ``float()``: NaN / Infinity (both
  accepted by ``json.loads``) reached the ``/rank-onhit`` body, which the DS
  server refuses as non-finite (``server._opt_float`` -> ``_finite_float``), so
  the champion's whole on-hit ranking came back ``None``; ``true`` read as a
  full-strength 1.0 gate, ``"0.6"`` text was accepted, values outside the
  engine's documented 0..1 range were kept, and a huge JSON integer raised
  ``OverflowError`` past ``_flatten``'s catch, failing the WHOLE roster.
* T-1155 - the loader returned its module cache itself, so one caller mutating
  the dict changed every later route / gate decision in the process.
* T-1156 - champion keys were stored verbatim (a padded key never matches the
  canonical id the callers look up) and skipped entries were dropped silently.
* T-1157 - ``except Exception`` swallowed programming errors too; only the
  expected load failures (OSError, ValueError incl. JSON / decode errors,
  RecursionError) are a fail-soft ``{}`` now.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path

import pytest

import core.ds_onhit_ap_roster as onhit
from core.failed_load_gate import FailedLoadGate

_LOGGER = onhit.__name__
_GOOD = {"champions": {"Kayle": {"coherence": 0.3}}}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """Point the loader at a tmp roster with a zero-length retry window."""
    monkeypatch.setattr(onhit, "_ROSTER_PATH", tmp_path / "roster.json")
    monkeypatch.setattr(onhit, "_ROSTER_GATE", FailedLoadGate(retry_after_s=0.0))
    monkeypatch.setattr(onhit, "_ROSTER_CACHE", None)


def _write(text: str) -> None:
    onhit._ROSTER_PATH.write_text(text, encoding="utf-8")


def _warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


def _roster(entries: dict) -> str:
    return json.dumps({"champions": entries})


# --- characterization: the tracked roster ----------------------------------

def test_tracked_roster_loads_flat_and_in_range(monkeypatch):
    real = Path(onhit.__file__).resolve().parent / "ds_onhit_ap_roster.json"
    monkeypatch.setattr(onhit, "_ROSTER_PATH", real)
    out = onhit.load_onhit_ap_roster()
    assert out == {"Gwen": 1.0, "Kayle": 0.3, "KogMaw": 0.6}
    assert all(type(v) is float for v in out.values())


def test_good_file_is_cached_and_not_reread(monkeypatch):
    _write(json.dumps(_GOOD))
    assert onhit.load_onhit_ap_roster() == {"Kayle": 0.3}
    onhit._ROSTER_PATH.unlink()
    assert onhit.load_onhit_ap_roster() == {"Kayle": 0.3}


def test_missing_file_is_empty_and_not_cached(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    assert onhit.load_onhit_ap_roster() == {}
    assert onhit._ROSTER_CACHE is None
    assert len(_warnings(caplog)) == 1
    _write(json.dumps(_GOOD))
    assert onhit.load_onhit_ap_roster() == {"Kayle": 0.3}


def test_empty_champions_object_is_a_valid_empty_roster(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write('{"champions": {}}')
    assert onhit.load_onhit_ap_roster() == {}
    assert onhit._ROSTER_CACHE == {}
    assert _warnings(caplog) == []


# --- T-1153: a wrong-shape roster is a failure, never a cached success -----

_WRONG_SHAPES = [
    "[]",
    "null",
    '"champions"',
    "3",
    "{}",
    '{"not_champions": {"Gwen": {"coherence": 1.0}}}',
    '{"champions": []}',
    '{"champions": null}',
    '{"champions": "Gwen"}',
]


@pytest.mark.parametrize("text", _WRONG_SHAPES)
def test_wrong_shape_is_not_cached_and_recovers(text, caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write(text)
    assert onhit.load_onhit_ap_roster() == {}
    assert onhit._ROSTER_CACHE is None
    assert len(_warnings(caplog)) == 1
    _write(json.dumps(_GOOD))
    assert onhit.load_onhit_ap_roster() == {"Kayle": 0.3}


def test_wrong_shape_warns_once_per_streak(caplog, monkeypatch):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write("[]")
    for _ in range(4):
        assert onhit.load_onhit_ap_roster() == {}
    assert len(_warnings(caplog)) == 1


# --- T-1154: coherence must be a finite real number in [0, 1] --------------

_BAD_COHERENCE_TEXT = [
    "NaN",
    "Infinity",
    "-Infinity",
    "1e400",
    "true",
    "false",
    '"0.6"',
    '"NaN"',
    "-0.1",
    "1.5",
    "2",
    "-1",
    "1" + "0" * 400,
    "null",
    "[]",
    "{}",
]


@pytest.mark.parametrize("raw", _BAD_COHERENCE_TEXT)
def test_invalid_coherence_skips_only_that_entry(raw):
    _write('{"champions": {"Bad": {"coherence": ' + raw + '}, '
           '"Gwen": {"coherence": 1.0}}}')
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}


@pytest.mark.parametrize("raw,expected", [
    ("0", 0.0), ("0.0", 0.0), ("1", 1.0), ("1.0", 1.0), ("0.5", 0.5),
    ("-0.0", 0.0), ("1e-3", 0.001),
])
def test_valid_coherence_is_a_float(raw, expected):
    _write('{"champions": {"Gwen": {"coherence": ' + raw + '}}}')
    out = onhit.load_onhit_ap_roster()
    assert out == {"Gwen": expected}
    assert type(out["Gwen"]) is float


def test_every_returned_value_is_safe_for_the_rank_onhit_body():
    entries = {f"C{i}": {"coherence": v} for i, v in enumerate(
        [float("nan"), float("inf"), -float("inf"), 0.25, True, "0.7", 3, -2])}
    _write(json.dumps({"champions": entries}))
    out = onhit.load_onhit_ap_roster()
    assert out == {"C3": 0.25}
    for value in out.values():
        assert math.isfinite(value) and 0.0 <= value <= 1.0
        # The client posts json.dumps(body); a strict encoder must accept it.
        json.dumps({"ap_ad_coherence": float(value)}, allow_nan=False)


def test_flatten_rejects_bool_and_numeric_string_directly():
    raw = {"champions": {"A": {"coherence": True}, "B": {"coherence": "0.6"},
                         "C": {"coherence": 0.6}}}
    assert onhit._flatten(raw) == {"C": 0.6}


def test_huge_integer_coherence_does_not_fail_the_whole_roster(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write('{"champions": {"Huge": {"coherence": 1' + "0" * 400 + '}, '
           '"Kayle": {"coherence": 0.3}}}')
    assert onhit.load_onhit_ap_roster() == {"Kayle": 0.3}
    assert onhit._ROSTER_CACHE == {"Kayle": 0.3}


# --- T-1155: callers get their own copy -------------------------------------

def test_mutating_the_result_never_reaches_the_cache():
    _write(json.dumps({"champions": {"Gwen": {"coherence": 1.0},
                                     "Kayle": {"coherence": 0.3}}}))
    first = onhit.load_onhit_ap_roster()
    first.clear()
    first["Garen"] = 1.0
    second = onhit.load_onhit_ap_roster()
    assert second == {"Gwen": 1.0, "Kayle": 0.3}
    assert second is not onhit._ROSTER_CACHE
    assert onhit.load_onhit_ap_roster() is not second


# --- T-1156: keys stripped; skipped entries named in ONE warning ------------

def test_padded_key_is_stripped():
    _write(_roster({"  Gwen\t": {"coherence": 1.0}}))
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}


def test_blank_and_duplicate_keys_skip_first_wins(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write(_roster({"   ": {"coherence": 0.5}, "": {"coherence": 0.5},
                    "Gwen": {"coherence": 1.0}, " Gwen": {"coherence": 0.1}}))
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}
    warns = _warnings(caplog)
    assert len(warns) == 1
    assert "skipped 3" in warns[0].getMessage()


def test_skipped_entries_are_named_in_one_warning(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write(_roster({"Bad": 0.5, "NoKey": {}, "Nan": {"coherence": float("nan")},
                    "Gwen": {"coherence": 1.0}}))
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}
    warns = _warnings(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()
    for name in ("'Bad'", "'NoKey'", "'Nan'"):
        assert name in msg
    assert "'Gwen'" not in msg


def test_skipped_names_are_bounded(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    entries = {("X" * 200) + str(i): {} for i in range(25)}
    entries["Gwen"] = {"coherence": 1.0}
    _write(_roster(entries))
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}
    msg = _warnings(caplog)[0].getMessage()
    assert "+15 more" in msg
    assert "X" * 65 not in msg
    assert len(msg) < 2000


def test_clean_roster_logs_nothing(caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    _write(_roster({"Gwen": {"coherence": 1.0}}))
    assert onhit.load_onhit_ap_roster() == {"Gwen": 1.0}
    assert _warnings(caplog) == []


# --- T-1157: expected load failures are fail-soft, the rest surfaces --------

def test_deeply_nested_file_is_a_failed_load(caplog):
    caplog.set_level(logging.WARNING, logger=_LOGGER)
    _write('{"champions": ' + "[" * 100000 + "]" * 100000 + "}")
    assert onhit.load_onhit_ap_roster() == {}
    assert onhit._ROSTER_CACHE is None


def test_undecodable_bytes_are_a_failed_load():
    onhit._ROSTER_PATH.write_bytes(b'{"champions": {"G\xffwen": {}}}')
    assert onhit.load_onhit_ap_roster() == {}
    assert onhit._ROSTER_CACHE is None


def test_unexpected_error_surfaces(monkeypatch):
    class _BrokenPath:
        """A roster path whose read raises a non-load error (a bug, not I/O).

        Swapped in for the module's own ``_ROSTER_PATH``, so no shared stdlib
        object is patched.
        """

        def read_text(self, *_a, **_kw):
            raise RuntimeError("programming error, not a bad roster")

    monkeypatch.setattr(onhit, "_ROSTER_PATH", _BrokenPath())
    with pytest.raises(RuntimeError):
        onhit.load_onhit_ap_roster()


# --- the shape contract the callers depend on -------------------------------

def test_flatten_garbage_top_level_is_empty():
    for raw in ([], "x", None, 3, {}, {"champions": []}):
        assert onhit._flatten(raw) == {}
