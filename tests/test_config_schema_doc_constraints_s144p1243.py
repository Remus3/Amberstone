"""Each config schema doc states exactly the ranges the boot validator enforces (S144-P-1243).

``config/schema/*.schema.json`` are documentation artifacts (``core/config_validator.py`` module
docstring): nothing loads them, so a bound written there binds nothing. Measured 2026-12-16 the three
docs backing a ``_ConfigSpec`` disagreed with ``field_ranges`` in all three directions:

- ``coach_settings.schema.json`` documented ``field_constraints`` (debounce_seconds 1..120, timeout
  5..120, max_tokens 100..4096) that ``_COACH_SETTINGS_SPEC`` never enforced, and that the one
  bounding reader, ``tft/tft_coach_engine.py`` ``_apply_config``, contradicts with its own wider
  fail-soft bounds;
- ``rc_config.schema.json`` and ``self_monitor_profile.schema.json`` documented NO range while the
  validator rejects ``backup_retention_count`` and ``incident_log_retention_days`` below 1 (RM-161).

The validator is the authority: ``_validate_spec`` says ``field_ranges`` carries only the knobs whose
out-of-range value is DESTRUCTIVE, so the coach timing keys take no boot range and their doc says so.
The doc map is derived from ``_CONFIG_SPECS``, never hand-listed, so a new spec cannot slip past.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import config_validator as cv

REPO_ROOT = Path(__file__).resolve().parent.parent
_SCHEMA_DIR = REPO_ROOT / "config" / "schema"
_TFT_ENGINE = REPO_ROOT / "tft" / "tft_coach_engine.py"


def _doc_path(spec: cv._ConfigSpec) -> Path:
    return _SCHEMA_DIR / f"{Path(spec.rel_path).stem}.schema.json"


def _doc(spec: cv._ConfigSpec) -> dict:
    return json.loads(_doc_path(spec).read_text(encoding="utf-8"))


def _as_constraints(spec: cv._ConfigSpec) -> dict:
    """``field_ranges`` in the doc's JSON-schema words; an unbounded (None) end is omitted."""
    out: dict = {}
    for key, (low, high) in spec.field_ranges.items():
        bound = {}
        if isinstance(low, cv._Above):
            bound["exclusiveMinimum"] = low.bound
        elif low is not None:
            bound["minimum"] = low
        if high is not None:
            bound["maximum"] = high
        out[key] = bound
    return out


_SPECS = {spec.rel_path: spec for spec in cv._CONFIG_SPECS}


def test_every_spec_has_a_schema_doc() -> None:
    assert set(_SPECS) == {"ops/rc_config.json", "config/coach_settings.json",
                           "config/self_monitor_profile.json"}
    for spec in _SPECS.values():
        assert _doc_path(spec).is_file(), f"{spec.rel_path} has no {_doc_path(spec).name}"


@pytest.mark.parametrize("rel", sorted(_SPECS))
def test_schema_doc_constraints_match_the_validator_ranges(rel: str) -> None:
    spec = _SPECS[rel]
    doc = _doc(spec)
    assert "field_constraints" in doc, f"{_doc_path(spec).name} must state its ranges, even when none"
    assert doc["field_constraints"] == _as_constraints(spec)


def test_the_destructive_knobs_are_documented_with_their_floor() -> None:
    """Positive content, so an empty-on-both-sides comparison cannot pass for a doc that lost them."""
    rc = _doc(cv._RC_CONFIG_SPEC)["field_constraints"]
    assert rc.pop("backup_retention_count") == {"minimum": 1}
    assert len(rc) == 7  # the supervisor / DevRuntime intervals (S144-T-3174)
    assert all(bound == {"exclusiveMinimum": 0} for bound in rc.values())
    assert _doc(cv._SELF_MONITOR_SPEC)["field_constraints"] == {
        "incident_log_retention_days": {"minimum": 1}}


def test_coach_settings_doc_names_the_runtime_bounds_owner() -> None:
    """The coach timing keys take no boot range; the doc points at the reader that does bound them."""
    notes = _doc(cv._COACH_SETTINGS_SPEC)["_notes"]
    note = notes.get("field_constraints", "")
    assert "_apply_config" in note and "tft/tft_coach_engine.py" in note, note
    for key in ("debounce_seconds", "timeout", "max_tokens"):
        assert key in note, key
    # The named owner exists, and bounds each key it is cited for.
    src = _TFT_ENGINE.read_text(encoding="utf-8")
    assert re.search(r"^    def _apply_config\(", src, re.MULTILINE)
    for key in ("debounce_seconds", "timeout", "max_tokens"):
        assert re.search(rf'_num\("{key}",', src), key
    # No number in the note: the engine owns its bounds, the doc must not restate them.
    assert not re.search(r"\d", note), note
