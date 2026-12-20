"""The boot validator names the config values that break the process reading them (S144-T-3173 .. 3176).

``core/config_validator.py`` checked types and two retention floors, so each value below was logged
"All required keys present with correct types":

- 3173: a number that is not finite. Python's json reads ``NaN``, ``Infinity`` and ``1e999``;
  ``time.sleep(nan)`` raises, and a NaN heartbeat age never reads as stale.
- 3174: a zero or negative supervisor / DevRuntime interval. ``time.sleep(-1)`` raises out of the
  supervisor loop, ``Event.wait(0)`` spins, a heartbeat age of 0 makes every heartbeat stale, and a
  restart window of 0 means the crash-loop breaker never trips.
- 3175: a list whose items are not text. ``app_cmd: ["python.exe", null]`` cannot be spawned.
- 3176: JSON nested past the parser's depth raised out of ``_load_json``.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from core import config_validator as cv

_RC = "ops/rc_config.json"
_COACH = "config/coach_settings.json"
_MONITOR = "config/self_monitor_profile.json"
_SPECS = {spec.rel_path: spec for spec in cv._CONFIG_SPECS}
_GOOD = {
    _RC: {
        "project_root": ".", "runtime_dir": "ops/runtime", "python_exe": "python.exe",
        "app_cmd": ["python.exe", "main.py"], "health_file": "ops/runtime/health.json",
        "admin_bridge_enabled": False,
    },
    _COACH: {"model": "m", "debounce_seconds": 2.0, "timeout": 30, "max_tokens": 1024},
    _MONITOR: {"enabled": True, "auto_retry": True, "remediation_ladder": ["hot_reload"]},
}
_POSITIVE = (
    "heartbeat_interval_s", "command_poll_interval_s", "max_heartbeat_age_seconds",
    "poll_interval_seconds", "startup_heartbeat_timeout_s", "restart_window_seconds",
    "restart_cooldown_seconds",
)


@pytest.fixture
def check(tmp_path, monkeypatch):
    """Validate one config file holding its good content plus the given overrides."""
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)

    def run(rel: str, **over: object) -> cv.ValidationResult:
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({**_GOOD[rel], **over}), encoding="utf-8")
        return cv._validate_spec(_SPECS[rel])

    return run


@pytest.mark.parametrize("rel", sorted(_GOOD))
def test_the_good_configs_are_clean(check, rel: str) -> None:
    result = check(rel)
    assert (result.status, result.issues) == ("OK", [])


# - 3173: numbers that are not finite ----------------------------------------

@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
@pytest.mark.parametrize(("rel", "key"), [
    (_RC, "poll_interval_seconds"), (_RC, "daily_budget_usd"), (_COACH, "timeout"),
    (_MONITOR, "screen_validation_interval_s"),
])
def test_a_number_that_is_not_finite_is_one_error(check, rel: str, key: str, value: float) -> None:
    result = check(rel, **{key: value})
    assert result.status == "ERROR"
    assert len(result.issues) == 1
    assert key in result.issues[0]
    assert "finite" in result.issues[0]


def test_an_overflowing_literal_is_an_error(tmp_path, monkeypatch) -> None:
    """``1e999`` is legal JSON text that Python decodes to infinity."""
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    path = tmp_path / _RC
    path.parent.mkdir(parents=True)
    text = json.dumps({**_GOOD[_RC], "poll_interval_seconds": 7})
    path.write_text(text.replace(": 7", ": 1e999"), encoding="utf-8")
    result = cv._validate_spec(_SPECS[_RC])
    assert result.status == "ERROR"
    assert "poll_interval_seconds" in result.issues[0]


def test_an_int_too_big_for_a_float_is_one_short_error(check) -> None:
    """The readers call ``float()`` on these keys, which raises OverflowError."""
    result = check(_RC, poll_interval_seconds=10 ** 400)
    assert result.status == "ERROR"
    assert len(result.issues) == 1
    assert "finite" in result.issues[0]
    assert len(result.issues[0]) < 200


# - 3174: intervals that must be above zero ----------------------------------

@pytest.mark.parametrize("value", [0, -1, -0.5])
@pytest.mark.parametrize("key", _POSITIVE)
def test_an_interval_not_above_zero_is_an_error(check, key: str, value: float) -> None:
    result = check(_RC, **{key: value})
    assert result.status == "ERROR"
    assert len(result.issues) == 1
    assert key in result.issues[0]
    assert "> 0" in result.issues[0]


@pytest.mark.parametrize("key", _POSITIVE)
def test_a_small_interval_above_zero_passes(check, key: str) -> None:
    assert check(_RC, **{key: 0.05}).status == "OK"


def test_zero_still_means_unlimited_spend(check) -> None:
    """0 is documented for the budget and legal for the restart count; neither takes the floor."""
    assert check(_RC, daily_budget_usd=0, max_restart_attempts=0).status == "OK"


@pytest.mark.parametrize("value", ["1", True])
def test_a_mistyped_interval_is_reported_once_as_a_type(check, value: object) -> None:
    result = check(_RC, poll_interval_seconds=value)
    assert result.status == "WARNING"
    assert len(result.issues) == 1


def test_the_positive_floor_sits_on_exactly_these_keys() -> None:
    floored = {key for spec in _SPECS.values()
               for key, (low, _high) in spec.field_ranges.items() if isinstance(low, cv._Above)}
    assert floored == set(_POSITIVE)


def test_an_exclusive_floor_still_honours_the_upper_bound(check) -> None:
    check(_RC, poll_interval_seconds=61)
    spec = _SPECS[_RC]._replace(field_ranges={"poll_interval_seconds": (cv._Above(0), 60)})
    result = cv._validate_spec(spec)
    assert result.status == "ERROR"
    assert "<= 60" in result.issues[0]


# - 3175: list items ---------------------------------------------------------

@pytest.mark.parametrize("item", [None, 1, "", "  ", ["x"]])
def test_a_required_list_with_a_bad_item_is_an_error(check, item: object) -> None:
    result = check(_RC, app_cmd=["python.exe", item])
    assert result.status == "ERROR"
    assert len(result.issues) == 1
    assert "app_cmd" in result.issues[0]
    assert "item 1" in result.issues[0]


def test_an_optional_list_with_a_bad_item_is_a_warning(check) -> None:
    result = check(_COACH, disabled_coaches=["aram", 7])
    assert result.status == "WARNING"
    assert len(result.issues) == 1
    assert "disabled_coaches" in result.issues[0]


def test_an_empty_optional_list_passes(check) -> None:
    assert check(_COACH, disabled_coaches=[]).status == "OK"


# - 3176: nesting past the parser's depth ------------------------------------

def test_deep_nesting_is_reported_and_never_raises(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    path = tmp_path / "config" / "feature_flags.json"
    path.parent.mkdir(parents=True)
    path.write_text("[" * 200_000, encoding="utf-8")
    result = cv._validate_feature_flags()
    assert result.status == "ERROR"
    assert result.message == "Invalid JSON: nested too deeply to read"


# - the shipped state --------------------------------------------------------

@pytest.mark.parametrize("rel", [_RC, _MONITOR])
def test_the_shipped_configs_hold_none_of_these(rel: str) -> None:
    result = cv._validate_spec(_SPECS[rel])
    assert (result.status, result.issues) == ("OK", [])


def test_the_example_coach_settings_hold_none_of_these(check) -> None:
    example = Path(__file__).resolve().parent.parent / "config" / "coach_settings.example.json"
    result = check(_COACH, **json.loads(example.read_text(encoding="utf-8")))
    assert (result.status, result.issues) == ("OK", [])


def test_a_bad_interval_reaches_the_log(check, caplog) -> None:
    check(_RC, poll_interval_seconds=-1)
    with caplog.at_level(logging.INFO, logger="rc.config_validator"):
        cv.validate_all()
    assert any(_RC in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)
    assert "poll_interval_seconds" in caplog.text
