# arch: true-audit hardening tests for the route-override roster loader (S144-T-944) | section=tests | frozen=no
"""S144-T-944 - ``core/ds_support_route_overrides.py`` true-audit (s144 cycle 329).

Each test pins one measured weakness of ``load_support_route_overrides`` /
``_flatten`` on the pre-fix tree:

* F1 - a roster file that parses as JSON but has the wrong SHAPE (a list, a
  null, an object without a ``champions`` dict) was recorded as a SUCCESS: the
  empty result was cached for the process lifetime with no log line, the very
  "failure cached as success" class RM-439 removed for unreadable files.
* F2 - the loader handed out its module cache itself, so one caller mutating
  the returned dict (``.clear()``, an assignment) changed every later route
  decision in the process.
* F3 - entries skipped by ``_flatten`` (bad primary, non-dict entry) and an
  invalid ``secondary`` replaced by the default were dropped silently, so a
  hand-edit typo (``"Tank"``) quietly reverted a champion to its tag route.
* F4 - a whitespace-padded or blank champion key was stored verbatim, so it
  could never match the canonical id the caller looks up.
* F5 - a pathologically nested file raised ``RecursionError`` out of the
  loader, breaking its documented "never raises" contract.
* F6 - the archetype set claimed to mirror ``archetype_picks.VALID_ARCHETYPES``,
  a name that does not exist; it is pinned here to the real
  ``_ROUTABLE_ARCHETYPES``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

import core.ds_support_route_overrides as sro
from core import archetype_picks
from core.failed_load_gate import FailedLoadGate

_GOOD = {"champions": {"Morgana": {"primary": "mage", "secondary": "enchanter"}}}


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, tmp_path):
    """Point the loader at a tmp roster with a zero-length retry window."""
    sro.reset_support_route_override_cache()
    monkeypatch.setattr(sro, "_ROSTER_PATH", tmp_path / "roster.json")
    monkeypatch.setattr(sro, "_ROSTER_GATE", FailedLoadGate(retry_after_s=0.0))
    monkeypatch.setattr(sro, "_ROSTER_CACHE", None)
    yield
    sro.reset_support_route_override_cache()


def _write(text: str) -> None:
    sro._ROSTER_PATH.write_text(text, encoding="utf-8")


# --- F1: a wrong-shape roster is a failure, never a cached success ---------

_WRONG_SHAPES = [
    "[]",
    "null",
    '"champions"',
    "42",
    "{}",
    '{"_comment": "no champions block"}',
    '{"champions": []}',
    '{"champions": null}',
    '{"champions": "Morgana"}',
]


@pytest.mark.parametrize("text", _WRONG_SHAPES)
def test_wrong_shape_roster_is_not_cached(text: str) -> None:
    _write(text)
    assert sro.load_support_route_overrides() == {}
    assert sro._ROSTER_CACHE is None
    _write(json.dumps(_GOOD))
    assert sro.load_support_route_overrides() == {"Morgana": ("mage", "enchanter")}


@pytest.mark.parametrize("text", _WRONG_SHAPES)
def test_wrong_shape_roster_logs_a_warning(text: str, caplog) -> None:
    _write(text)
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        sro.load_support_route_overrides()
    assert any("roster" in r.getMessage() for r in caplog.records)


def test_empty_champions_block_is_a_valid_cached_roster(caplog) -> None:
    _write('{"champions": {}}')
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        assert sro.load_support_route_overrides() == {}
    assert sro._ROSTER_CACHE == {}
    assert caplog.records == []


# --- F2: the returned mapping is the caller's own copy ----------------------

def test_caller_mutation_does_not_poison_the_cache() -> None:
    _write(json.dumps(_GOOD))
    first = sro.load_support_route_overrides()
    first.clear()
    first["Lux"] = ("carry", "carry")
    assert sro.load_support_route_overrides() == {"Morgana": ("mage", "enchanter")}


def test_mutating_a_cached_read_does_not_poison_the_cache() -> None:
    _write(json.dumps(_GOOD))
    sro.load_support_route_overrides()
    cached_read = sro.load_support_route_overrides()
    cached_read.clear()
    assert sro.load_support_route_overrides() == {"Morgana": ("mage", "enchanter")}


def test_returned_mapping_is_a_dict() -> None:
    _write(json.dumps(_GOOD))
    assert type(sro.load_support_route_overrides()) is dict


# --- F3: skipped and defaulted entries are logged, by name ------------------

def test_skipped_entries_are_named_in_a_warning(caplog) -> None:
    _write(json.dumps({"champions": {
        "Good": {"primary": "tank", "secondary": "enchanter"},
        "CaseTypo": {"primary": "Tank"},
        "NotADict": "tank",
    }}))
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        out = sro.load_support_route_overrides()
    assert out == {"Good": ("tank", "enchanter")}
    text = " ".join(r.getMessage() for r in caplog.records)
    assert "CaseTypo" in text
    assert "NotADict" in text
    assert "Good" not in text


def test_invalid_secondary_is_defaulted_and_logged(caplog) -> None:
    _write(json.dumps({"champions": {"Thresh": {"primary": "tank", "secondary": "warden"}}}))
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        out = sro.load_support_route_overrides()
    assert out == {"Thresh": ("tank", "enchanter")}
    assert any("Thresh" in r.getMessage() for r in caplog.records)


def test_absent_secondary_defaults_silently(caplog) -> None:
    _write(json.dumps({"champions": {"Thresh": {"primary": "tank"}}}))
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        out = sro.load_support_route_overrides()
    assert out == {"Thresh": ("tank", "enchanter")}
    assert caplog.records == []


def test_clean_roster_logs_nothing(caplog) -> None:
    _write(json.dumps(_GOOD))
    with caplog.at_level(logging.DEBUG, logger=sro.__name__):
        sro.load_support_route_overrides()
    assert caplog.records == []


# --- F4: champion keys are stripped; blank and duplicate keys skipped -------

def test_padded_key_is_stripped() -> None:
    assert sro._flatten({"champions": {" Morgana\t": {"primary": "mage"}}}) == {
        "Morgana": ("mage", "enchanter"),
    }


@pytest.mark.parametrize("key", ["", "   ", "\t\n"])
def test_blank_key_is_skipped(key: str) -> None:
    assert sro._flatten({"champions": {key: {"primary": "mage"}}}) == {}


def test_duplicate_key_after_strip_keeps_the_first(caplog) -> None:
    raw = {"champions": {
        "Morgana": {"primary": "mage"},
        " Morgana": {"primary": "tank"},
    }}
    with caplog.at_level(logging.WARNING, logger=sro.__name__):
        out = sro._flatten(raw)
    assert out == {"Morgana": ("mage", "enchanter")}
    assert any("Morgana" in r.getMessage() for r in caplog.records)


# --- F5: never raises on pathological nesting -------------------------------

def test_deeply_nested_roster_fails_soft() -> None:
    depth = 200_000
    _write("[" * depth + "]" * depth)
    assert sro.load_support_route_overrides() == {}
    assert sro._ROSTER_CACHE is None


# --- F6: the archetype set mirrors the real caller-side set -----------------

def test_valid_archetypes_mirror_archetype_picks_routable_set() -> None:
    assert archetype_picks._ROUTABLE_ARCHETYPES == sro._VALID_ARCHETYPES


def test_module_comment_names_the_real_mirror() -> None:
    src = sro.__file__
    with Path(src).open(encoding="ascii") as fh:
        text = fh.read()
    assert "archetype_picks.VALID_ARCHETYPES" not in text
    assert "_ROUTABLE_ARCHETYPES" in text
