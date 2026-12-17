"""An unhashable feature_flags decision is an invalid decision, not a crash (S144-P-1245).

Both readers of ``config/feature_flags.json`` test a decision with set membership (``decision not in
{"allow", "disabled"}``). JSON can hand them a list or an object there, and ``["allow"] in {...}`` raises
TypeError instead of returning False. Measured on HEAD before the fix:

- ``core/config_validator.py`` ``_validate_feature_flags`` raised, so ``validate_all`` reported a validator
  crash instead of the normal "invalid decision" ERROR line naming the key.
- ``core/feature_policy.py`` ``_PolicyCache._try_load`` raised. At first load that is inside
  ``_PolicyCache.__init__``, which ``core.feature_policy`` runs at import, so the module failed to import.
  On a hot reload ``is_allowed`` swallowed the raise, so the bad edit never set the invalid-reload status
  or advanced the mtime: the file was re-parsed on every call and the policy state still read "loaded".

A non-string decision now takes the same path as any other invalid decision: an ERROR in the validator, and
a rejected load at runtime (safe defaults at first load, last-known-good on a hot reload).
"""
from __future__ import annotations

import json
import os

import pytest

from core import config_validator as cv
from core import feature_policy as fp

_UNHASHABLE = (["allow"], {"value": "allow"})


@pytest.fixture
def app_dir(tmp_path, monkeypatch):
    (tmp_path / "config").mkdir()
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    return tmp_path


def _write_flags(app_dir, data) -> None:
    (app_dir / "config" / "feature_flags.json").write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize("decision", _UNHASHABLE, ids=["list", "object"])
def test_validator_reports_unhashable_decision_as_invalid(app_dir, decision):
    _write_flags(app_dir, {"sr": {"live_coaching": decision}})
    result = cv._validate_feature_flags()
    assert result.status == "ERROR"
    assert any("'sr.live_coaching' has invalid decision" in i for i in result.issues), result.issues


@pytest.mark.parametrize("decision", _UNHASHABLE, ids=["list", "object"])
def test_validator_unknown_feature_with_unhashable_decision_does_not_crash(app_dir, decision):
    _write_flags(app_dir, {"sr": {"not_a_feature": decision}})
    result = cv._validate_feature_flags()
    assert any("unknown feature 'not_a_feature'" in i for i in result.issues), result.issues


def test_validate_all_names_the_key_not_a_crash(app_dir):
    _write_flags(app_dir, {"tft": {"tft_vision_analysis": ["disabled"]}})
    flags = [r for r in cv.validate_all() if r.file == "config/feature_flags.json"]
    assert len(flags) == 1
    assert flags[0].status == "ERROR"
    assert any("'tft.tft_vision_analysis' has invalid decision" in i for i in flags[0].issues), flags[0].issues


@pytest.fixture
def flags_path(tmp_path):
    yield tmp_path / "feature_flags.json"
    fp._reload()


@pytest.mark.parametrize("decision", _UNHASHABLE, ids=["list", "object"])
def test_runtime_first_load_rejects_unhashable_decision(flags_path, decision):
    flags_path.write_text(json.dumps({"sr": {"live_coaching": decision}}), encoding="utf-8")
    cache = fp._PolicyCache(flags_path)
    assert cache._status == fp._STATUS_INVALID_RELOAD
    assert cache._matrix == {}
    assert "invalid decision" in (cache._last_warning or "")


def test_runtime_hot_reload_keeps_last_known_good(flags_path):
    flags_path.write_text(json.dumps({"sr": {"live_coaching": "disabled"}}), encoding="utf-8")
    fp._reload(flags_path)
    assert fp.is_allowed("sr", "live_coaching") is False

    flags_path.write_text(json.dumps({"sr": {"live_coaching": ["allow"]}}), encoding="utf-8")
    stat = flags_path.stat()
    os.utime(flags_path, (stat.st_atime, stat.st_mtime + 5))
    new_mtime = flags_path.stat().st_mtime

    assert fp.is_allowed("sr", "live_coaching") is False  # last-known-good retained
    state = fp.get_policy_state()
    assert state["policy_source_status"] == fp._STATUS_INVALID_RELOAD
    assert "invalid decision" in (state["policy_last_warning"] or "")
    assert fp._cache._mtime == new_mtime  # not re-parsed on every call


def test_runtime_unknown_feature_with_unhashable_decision_still_loads(flags_path):
    """The runtime skips an unknown feature before its decision is read (forward-compatible)."""
    flags_path.write_text(
        json.dumps({"sr": {"live_coaching": "disabled", "not_a_feature": ["x"]}}), encoding="utf-8")
    cache = fp._PolicyCache(flags_path)
    assert cache._status == fp._STATUS_LOADED
