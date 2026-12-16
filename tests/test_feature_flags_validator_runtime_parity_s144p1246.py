"""The boot validator and the runtime agree on which feature_flags.json files are bad (S144-P-1246).

``core/feature_policy.py`` ``_PolicyCache._try_load`` is the authority on ``config/feature_flags.json``
(S144-P-1244): it skips an unknown feature before reading its decision (forward-compatible, the same as an
unknown mode), so the decision of a feature it does not know is never read and the load is accepted.
``core/config_validator.py`` ``_validate_feature_flags`` warned on the unknown feature and then went on to
test its decision, so ``{"sr": {"not_a_feature": "maybe"}}`` read as a boot ERROR for a file the runtime
loads. Measured on HEAD before the fix: status "ERROR" with an invalid-decision issue for the unknown key.

The validator now stops at the unknown-feature WARNING, as it already did for an unknown mode. The parity
test pins the rule both ways over a fixed fixture set: the validator reports ERROR exactly when the runtime
rejects the load.
"""
from __future__ import annotations

import json

import pytest

from core import config_validator as cv
from core import feature_policy as fp


@pytest.fixture
def app_dir(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    return tmp_path


def _flags_path(app_dir):
    return app_dir / "config" / "feature_flags.json"


def _write(app_dir, data) -> None:
    _flags_path(app_dir).write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("decision", ["maybe", 1, None, ["allow"]], ids=["str", "int", "null", "list"])
def test_unknown_feature_with_invalid_decision_is_a_warning(app_dir, decision):
    _write(app_dir, {"sr": {"live_coaching": "allow", "not_a_feature": decision}})
    result = cv._validate_feature_flags()
    assert result.status == "WARNING", result.issues
    assert result.issues == ["WARNING: unknown feature 'not_a_feature' in mode 'sr'"]


def test_known_feature_invalid_decision_is_still_an_error_beside_an_unknown_one(app_dir):
    _write(app_dir, {"sr": {"not_a_feature": "maybe", "live_coaching": "maybe"}})
    result = cv._validate_feature_flags()
    assert result.status == "ERROR"
    assert any("'sr.live_coaching' has invalid decision" in i for i in result.issues), result.issues
    assert not any("'sr.not_a_feature' has invalid decision" in i for i in result.issues), result.issues


_PARITY_CASES = {
    "valid": {"sr": {"live_coaching": "allow"}, "tft": {"tft_vision_analysis": "disabled"}},
    "metadata_key": {"_comment": ["anything"], "sr": {"live_coaching": "disabled"}},
    "unknown_mode": {"not_a_mode": {"x": "maybe"}},
    "unknown_mode_non_object": {"not_a_mode": 7},
    "unknown_feature_bad_str": {"sr": {"not_a_feature": "maybe"}},
    "unknown_feature_bad_list": {"sr": {"not_a_feature": ["allow"]}},
    "known_feature_bad_str": {"sr": {"live_coaching": "maybe"}},
    "known_feature_bad_list": {"sr": {"live_coaching": ["allow"]}},
    "known_feature_bad_int": {"tft": {"tft_vision_analysis": 0}},
    "mode_block_not_object": {"sr": ["live_coaching"]},
    "top_level_list": ["sr"],
}


@pytest.mark.parametrize("name", sorted(_PARITY_CASES))
def test_validator_errors_exactly_when_runtime_rejects(app_dir, name):
    _write(app_dir, _PARITY_CASES[name])
    validator_error = cv._validate_feature_flags().status == "ERROR"
    data, err = fp._PolicyCache(_flags_path(app_dir))._try_load()
    runtime_rejects = data is None
    assert validator_error == runtime_rejects, (name, err)


def test_parity_cases_cover_both_verdicts(app_dir):
    """Anti-vacuous: the fixture set has files the runtime accepts and files it rejects."""
    verdicts = set()
    for data in _PARITY_CASES.values():
        _write(app_dir, data)
        loaded, _ = fp._PolicyCache(_flags_path(app_dir))._try_load()
        verdicts.add(loaded is None)
    assert verdicts == {True, False}
