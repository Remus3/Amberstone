"""
core/config_validator.py
Phase 1 Step 1 - Config schema validation for Amberstone.

Non-fatal: validation results are logged as warnings/errors but never abort startup.
Non-mutating: config files are never written or modified.
Python 3.9 compatible: no walrus operator, no match statements, no X|Y unions.

Validation statuses:
  OK       - file present and all required keys found with correct types
  WARNING  - file present but optional key has wrong type, or an advisory note
  ERROR    - file present but required key missing, empty, or wrongly typed;
             or the file could not be read, parsed, or is not a JSON object
  SKIP     - file not present and is marked as optional/future

Diagnostic contract (this module's entire product is its log output, because
main.py discards the return value and only the log line reaches the operator):

  - A failure is ALWAYS attributed to a named config file. `validate_all`
    pairs every validator with its path up front, so a validator that raises
    is still reported against the file it was validating rather than against
    a placeholder.
  - "unreadable", "not valid JSON", and "valid JSON but not an object" are
    three distinct messages, and the underlying error detail is preserved.
  - A required key must be present, correctly typed, AND non-empty. Emptiness
    is judged by container, not by truthiness: "" / "   " / [] / {} are empty,
    while `false` and `0` are legitimate configured values.
  - A type spec this module does not recognise is reported as an ERROR rather
    than silently passing, so a typo in a field_types map cannot quietly
    disable validation for that field.
  - A number must be finite (json reads NaN, Infinity and 1e999), an interval
    the supervisor or DevRuntime waits on must be above 0, and every item of a
    list must be non-empty text (S144-T-3173 .. 3175).

Usage:
    from core.config_validator import validate_all
    results = validate_all()
    # results is a list of ValidationResult namedtuples

Startup hook: called from main.py before DevRuntime starts.

Schema files (config/schema/*.schema.json):
  The schema JSON files in config/schema/ are DOCUMENTATION ARTIFACTS in Step 1.
  They are NOT loaded or parsed by this module at runtime. Validation logic is
  hardcoded here directly. The schema files exist to document field expectations
  for audit and future tooling purposes only.
  This is an explicit Step 1 choice; a schema-driven validator may be introduced
  in a later step if the added complexity is justified.
"""
from __future__ import annotations

import json
import logging
import math
from pathlib import Path
from types import MappingProxyType
from typing import (
    Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple,
)

_log = logging.getLogger("rc.config_validator")

APP_DIR = Path(__file__).parent.parent.resolve()


# ---------------------------------------------------------------------------
# Result type
# ---------------------------------------------------------------------------

class ValidationResult(NamedTuple):
    file:    str    # relative path from APP_DIR
    status:  str    # OK | WARNING | ERROR | SKIP
    message: str    # human-readable summary
    issues:  List[str]  # individual issue strings (may be empty)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_json(path: Path) -> Tuple[Any, Optional[str]]:
    """Load a JSON file.

    Returns a ``(data, error)`` pair. On success ``error`` is None. On failure
    ``data`` is None and ``error`` is a human-readable diagnostic that names
    WHICH failure occurred and preserves the underlying detail.

    The two failure modes are deliberately worded so they cannot be confused
    in a log: an unreadable file and a syntactically invalid file are
    different problems with different fixes. The previous implementation
    collapsed both (plus a valid top-level `null`) into one detail-free
    "Could not read or parse JSON".
    """
    try:
        raw = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return None, f"Could not read file: {exc}"
    except UnicodeDecodeError as exc:
        # RM-291A: a third distinct failure mode, and it used to escape this
        # function entirely - UnicodeDecodeError is a ValueError, not an
        # OSError, so neither handler here caught it and a non-UTF-8 config
        # crashed the validator instead of being reported as invalid. Worded
        # separately from the two above for the same reason they are worded
        # separately from each other: "not text" and "not JSON" have
        # different fixes.
        return None, f"File is not valid UTF-8: {exc}"
    try:
        return json.loads(raw), None
    except ValueError as exc:
        # json.JSONDecodeError subclasses ValueError and carries line/column.
        return None, f"Invalid JSON: {exc}"
    except RecursionError:
        # Not a ValueError, so it used to escape this function (S144-T-3176).
        return None, "Invalid JSON: nested too deeply to read"


def _describe_json_type(value: Any) -> str:
    """Name a decoded JSON value's type using JSON vocabulary."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "list"
    if isinstance(value, (int, float)):
        return "number"
    return type(value).__name__


def _is_empty_value(value: Any) -> bool:
    """Return True if a configured value is present but carries no content.

    Emptiness is a property of containers and text, NOT of falsiness. A
    `false` boolean and a `0` number are legitimate configured values and
    must never be reported as empty.
    """
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, dict)):
        return len(value) == 0
    return False


_PYTHON_TYPE_MAP = {
    "string":  str,
    "boolean": bool,
    "number":  (int, float),
    "integer": int,
    "array":   list,
    "object":  dict,
}


def _missing_required_file(rel_path: str) -> ValidationResult:
    """Report a required config file that is absent.

    Some required configs are machine-local and deliberately gitignored
    (config/coach_settings.json, named by its own rule in .gitignore), so this fires on every fresh
    clone. When a tracked `*.example.json` sibling exists, name it - an ERROR
    the reader cannot act on is an ERROR they learn to scroll past.
    """
    issues = [f"File missing: {rel_path}"]
    message = "Required config file not found"
    example_rel = rel_path.replace(".json", ".example.json")
    if example_rel != rel_path and (APP_DIR / example_rel).is_file():
        hint = f"copy {example_rel} to {rel_path} and edit it"
        message = f"Required config file not found - {hint}"
        issues.append(f"FIX: {hint}")
    return ValidationResult(
        file=rel_path, status="ERROR", message=message, issues=issues,
    )


def _check_type(value: Any, expected: str) -> bool:
    """Return True if value matches the expected type string.

    bool is a subclass of int in Python, so isinstance(True, int) is True.
    This must be rejected for both 'integer' and 'number' types - a JSON
    boolean is never a valid substitute for a JSON number.
    """
    expected_types = _PYTHON_TYPE_MAP.get(expected)
    if expected_types is None:
        return True  # unknown type spec - pass
    # Reject bool for any numeric type ('integer' or 'number').
    # This check must come before isinstance() because bool is a subclass of int.
    if expected in ("integer", "number") and isinstance(value, bool):
        return False
    if expected == "integer":
        return isinstance(value, int)
    return isinstance(value, expected_types)


# An exclusive lower bound for a `field_ranges` entry.
class _Above(NamedTuple):
    bound: float


def _is_finite(value: float) -> bool:
    """Return True if float() of the value is finite, as its readers need."""
    try:
        return math.isfinite(value)
    except OverflowError:  # an int past the float range
        return False


def _wrong_type(value: object, expected: str) -> str | None:
    """Describe why a value does not have the expected type, or return None.

    Every list in these files holds names (a command line, module names, coach
    modes), so each item must be non-empty text.
    """
    if not _check_type(value, expected):
        return f"has wrong type (expected {expected}, got {type(value).__name__})"
    if isinstance(value, list):
        for index, item in enumerate(value):
            if not isinstance(item, str) or _is_empty_value(item):
                return (f"has a bad item {index} (expected non-empty text, "
                        f"got {_describe_json_type(item)})")
    return None


def _range_issue(key: str, value: float, low: object, high: object) -> str | None:
    """Describe why a number is unusable or out of its bounds, or return None."""
    if not _is_finite(value):
        return f"ERROR: key '{key}' is not a finite number"
    broken = None
    if isinstance(low, _Above):
        if value <= low.bound:
            broken = f"> {low.bound}"
    elif low is not None and value < low:
        broken = f">= {low}"
    if broken is None and high is not None and value > high:
        broken = f"<= {high}"
    if broken is None:
        return None
    return f"ERROR: key '{key}' is out of range: {value!r} (must be {broken})"


def _validate_config(
    rel_path: str,
    required_keys: List[str],
    optional_keys: List[str],
    field_types: Dict[str, str],
    is_optional_file: bool = False,
    field_ranges: Optional[Mapping[str, Tuple[Any, Any]]] = None,
) -> ValidationResult:
    """
    Validate a config file against required/optional key lists and type map.
    Returns a ValidationResult.

    `field_ranges` maps a key to an inclusive `(low, high)` bound, either end
    `None` for unbounded; an `_Above(n)` low end is exclusive. It is
    deliberately NOT a bound on every numeric field: it carries only the
    knobs whose out-of-range value is DESTRUCTIVE rather than merely wrong,
    which is why a range violation is an ERROR even on an OPTIONAL key while
    a wrong type there is only a WARNING (RM-161).
    """
    path = APP_DIR / rel_path

    if not path.exists():
        if is_optional_file:
            return ValidationResult(
                file=rel_path, status="SKIP",
                message="Not present (optional/future file - expected for later Phase 1 step)",
                issues=[],
            )
        return _missing_required_file(rel_path)

    data, load_error = _load_json(path)
    if load_error is not None:
        return ValidationResult(
            file=rel_path, status="ERROR",
            message=load_error,
            issues=[f"{rel_path}: {load_error}"],
        )

    # A file can decode cleanly and still not be a config. Guard this BEFORE
    # any key lookup: `key not in data` is a substring test against a string
    # and an element test against a list, so both silently pass the
    # required-key loop and then raise TypeError on data[key] - which used to
    # surface as a validator crash attributed to "<unknown>".
    if not isinstance(data, dict):
        found = _describe_json_type(data)
        return ValidationResult(
            file=rel_path, status="ERROR",
            message=f"Top-level value must be a JSON object, got {found}",
            issues=[
                f"ERROR: {rel_path} must contain a JSON object "
                f"(a '{{...}}' mapping), got {found}"
            ],
        )

    issues: List[str] = []
    warnings: List[str] = []

    # A type spec this module cannot resolve would silently pass every value.
    # Report it instead - a typo here disables a field's validation forever.
    for key, type_name in sorted(field_types.items()):
        if type_name not in _PYTHON_TYPE_MAP:
            issues.append(
                f"ERROR: key '{key}' declares unknown type spec "
                f"'{type_name}' (validation for this field is not enforced)"
            )

    # Check required keys: present, correctly typed, and non-empty.
    for key in required_keys:
        if key not in data:
            issues.append(f"ERROR: required key '{key}' is missing")
            continue
        problem = (_wrong_type(data[key], field_types[key])
                   if field_types.get(key) in _PYTHON_TYPE_MAP else None)
        if problem is not None:
            issues.append(f"ERROR: required key '{key}' {problem}")
            continue
        if _is_empty_value(data[key]):
            issues.append(
                f"ERROR: required key '{key}' is present but empty "
                f"({_describe_json_type(data[key])} with no content)"
            )

    # Check optional key types (wrong type -> WARNING not ERROR)
    for key in optional_keys:
        problem = (_wrong_type(data[key], field_types[key])
                   if key in data and field_types.get(key) in _PYTHON_TYPE_MAP
                   else None)
        if problem is not None:
            warnings.append(f"WARNING: optional key '{key}' {problem}")

    # Range check (RM-161). Runs after both type loops so a value that failed
    # its type check is reported once, by the type pass, and never reaches a
    # comparison - `"7" < 1` is a TypeError in Python 3, and a bool would
    # satisfy `>= 1` because `True == 1`.
    ranges = field_ranges or {}
    numeric = {key: type_name for key, type_name in sorted(field_types.items())
               if type_name in ("integer", "number")}
    # A range on a key that is not typed numerically can never be evaluated
    # and nothing else would say so - the same silent-death failure the
    # unknown-type-spec report above exists to prevent.
    issues.extend(
        f"ERROR: key '{key}' declares a range but is typed "
        f"'{field_types.get(key)}' (range validation for this field is "
        f"not enforced)"
        for key in sorted(ranges) if key not in numeric
    )
    # Every numeric key is held finite, ranged or not (S144-T-3173).
    for key, type_name in numeric.items():
        if key not in data or not _check_type(data[key], type_name):
            continue
        low, high = ranges.get(key, (None, None))
        problem = _range_issue(key, data[key], low, high)
        if problem is not None:
            issues.append(problem)

    all_issues = issues + warnings

    if issues:
        status = "ERROR"
        message = f"{len(issues)} error(s), {len(warnings)} warning(s)"
    elif warnings:
        status = "WARNING"
        message = f"0 errors, {len(warnings)} warning(s)"
    else:
        status = "OK"
        message = "All required keys present with correct types"

    return ValidationResult(file=rel_path, status=status, message=message, issues=all_issues)


# ---------------------------------------------------------------------------
# Per-file validators
# ---------------------------------------------------------------------------

class _ConfigSpec(NamedTuple):
    """A declarative description of one schema-driven config file.

    Declarative rather than inline so the shipped specs can be swept for an
    unknown type name by a test, instead of the typo lying dormant until the
    field it guards is the one that breaks.
    """

    rel_path:         str
    required_keys:    List[str]
    optional_keys:    List[str]
    field_types:      Dict[str, str]
    is_optional_file: bool = False
    # Appended at the END with a default, per CLAUDE.md Python Conventions -
    # a mid-class required field breaks every existing positional
    # construction. Empty means "no bounds", which is every spec but one.
    # The default is a read-only mapping, not a bare {}: a NamedTuple class
    # default is ONE object shared by every spec that omits the field, so a
    # mutable one would let a future in-place edit to one spec's table reach
    # all of them.
    field_ranges:     Mapping[str, Tuple[Any, Any]] = MappingProxyType({})


def _validate_spec(spec: _ConfigSpec) -> ValidationResult:
    return _validate_config(
        rel_path=spec.rel_path,
        required_keys=spec.required_keys,
        optional_keys=spec.optional_keys,
        field_types=spec.field_types,
        is_optional_file=spec.is_optional_file,
        field_ranges=spec.field_ranges,
    )


# heartbeat_interval_s and command_poll_interval_s are read by main.py (FROZEN)
# when constructing DevRuntime. They are absent from the live rc_config.json
# (main.py falls back to hardcoded defaults of 1.0 / 0.5), so they are
# validated as optional keys here. startup_heartbeat_timeout_s is the
# supervisor's startup grace (ops/rc_supervisor.py, FROZEN; default 30.0),
# absent from the live file too. S144-P-1234: bridge_poll_interval_seconds,
# image_retention_days and control_file_retention_hours left this spec - their
# only reader, ops/rc_file_bridge.py, was deleted with the cross-Claude bridge
# (ADR-012). tests/test_rc_config_keys_s144p1234.py pins every key the
# supervisor and main.py read as declared here, and every key here as read.
# S144-P-1235: daily_budget_usd and warn_at_fraction are the spend cap and the
# banner warn threshold core/cost_tracker.py reads from this file only
# (S144-P-1238 ignores a config/coach_settings.json copy); this file owns
# them (a malformed cap used to reach float() at call time and read as
# unlimited, with no boot report).
_RC_CONFIG_SPEC = _ConfigSpec(
        rel_path="ops/rc_config.json",
        required_keys=[
            "project_root", "runtime_dir", "python_exe",
            "app_cmd", "health_file", "admin_bridge_enabled",
        ],
        optional_keys=[
            "heartbeat_interval_s",       # read by main.py -> DevRuntime; default 1.0
            "command_poll_interval_s",    # read by main.py -> DevRuntime; default 0.5
            "max_heartbeat_age_seconds", "poll_interval_seconds",
            "startup_heartbeat_timeout_s",  # read by the supervisor; default 30.0
            "max_restart_attempts", "restart_window_seconds",
            "restart_cooldown_seconds",
            "backup_retention_count", "deploy_script", "api_key_file",
            "daily_budget_usd",           # read by core/cost_tracker.py; absent/0 = unlimited
            "warn_at_fraction",           # read by core/cost_tracker.py; default 0.75
        ],
        field_types={
            "project_root":               "string",
            "runtime_dir":                "string",
            "python_exe":                 "string",
            "app_cmd":                    "array",
            "health_file":                "string",
            "admin_bridge_enabled":       "boolean",
            "heartbeat_interval_s":       "number",
            "command_poll_interval_s":    "number",
            "max_heartbeat_age_seconds":  "number",
            "poll_interval_seconds":      "number",
            "startup_heartbeat_timeout_s": "number",
            "max_restart_attempts":       "integer",
            "restart_window_seconds":     "number",
            "restart_cooldown_seconds":   "number",
            "backup_retention_count":     "integer",
            "daily_budget_usd":           "number",
            "warn_at_fraction":           "number",
        },
        is_optional_file=False,
        # RM-363, the RM-161 shape in a second config file. Two frozen-or-not
        # readers slice `backups[retention:]` and rmtree the remainder:
        # the backup prune at the tail of `_do_rollback` in
        # `ops/rc_supervisor.py` (FROZEN) and `prune_backups` in
        # `ops/rc_transactional_deploy.py` (cited by name, not line - this
        # commit adds lines above it). At 0 that
        # slice is EVERY backup, so the knob that bounds the backup corpus
        # erases it - including the snapshot a rollback just restored from.
        # At -1 it inverts to "delete the oldest". `0` is a valid `"integer"`,
        # so the type map alone let it through. This check only logs: the
        # frozen supervisor still reads the value.
        #
        # S144-T-3174: each interval below breaks its reader at 0 or less. The
        # supervisor exits on time.sleep(-1) and spins at 0; DevRuntime's two
        # waits spin; a heartbeat age or startup grace of 0 calls every app
        # stale; a restart window or cooldown of 0 means the crash-loop breaker
        # never holds. `max_restart_attempts` takes no floor: 0 only means
        # "never restart". `daily_budget_usd` takes none: 0 is unlimited.
        field_ranges={
            "backup_retention_count":      (1, None),
            "heartbeat_interval_s":        (_Above(0), None),
            "command_poll_interval_s":     (_Above(0), None),
            "max_heartbeat_age_seconds":   (_Above(0), None),
            "poll_interval_seconds":       (_Above(0), None),
            "startup_heartbeat_timeout_s": (_Above(0), None),
            "restart_window_seconds":      (_Above(0), None),
            "restart_cooldown_seconds":    (_Above(0), None),
        },
)


# `tft_pbe` is RETIRED (RM-292 b): nothing reads it since the PBE coach and
# its dead loader were deleted. It stays a tolerated optional key so an
# existing config that still carries it validates unchanged; an unlisted key
# would not be flagged either, but listing it keeps its type documented.
# S144-P-1235: `disabled_coaches` is the coach / API-gate kill-switch list
# core/cost_tracker.py reads from this file only (S144-P-1238: never from
# ops/rc_config.json) and set_coach_disabled writes back here, so this file
# owns it. tests/test_cost_tracker_config_keys_s144p1235.py pins every key the
# cost tracker reads as declared by exactly one of the two specs.
# S144-P-1240: `obs` (the OBS publisher / recorder / highlight-reel block the
# example config ships) and `live_metrics_enabled` (core/live_metrics.py, on
# only for a JSON true) were read but declared nowhere, so a wrong type was
# never reported. tests/test_coach_settings_keys_s144p1240.py pins every key a
# reader reads as declared here.
_COACH_SETTINGS_SPEC = _ConfigSpec(
        rel_path="config/coach_settings.json",
        required_keys=["model", "debounce_seconds", "timeout", "max_tokens"],
        optional_keys=["tft_pbe", "disabled_coaches", "obs", "live_metrics_enabled"],
        field_types={
            "model":            "string",
            "debounce_seconds": "number",
            "timeout":          "number",
            "max_tokens":       "integer",
            "tft_pbe":          "boolean",
            "disabled_coaches": "array",
            "obs":              "object",
            "live_metrics_enabled": "boolean",
        },
        is_optional_file=False,
)


# S144-P-1231: `max_restart_attempts`, `restart_window_seconds`,
# `restart_cooldown_seconds` and `safe_live_patch_only` left this profile. No
# code read them here: the supervisor reads its circuit-breaker limits from
# ops/rc_config.json (`_RC_CONFIG_SPEC`), SelfMonitor builds its breaker from
# the constructor defaults, and nothing read the patch flag. They are not
# kept as tolerated optional keys (the `tft_pbe` shape above): an unlisted
# key is not reported, so an operator file that still carries one validates
# unchanged, and a listed type would document a knob that changes nothing.
_SELF_MONITOR_SPEC = _ConfigSpec(
        rel_path="config/self_monitor_profile.json",
        required_keys=["enabled", "auto_retry", "remediation_ladder"],
        optional_keys=[
            "resume_on_boot", "max_hot_reload_attempts",
            "screen_validation_enabled", "screen_validation_interval_s",
            "incident_log_retention_days",
            "allowed_hot_reload_modules", "allowed_panel_rebuild_keys",
        ],
        field_types={
            "enabled":                    "boolean",
            "resume_on_boot":             "boolean",
            "auto_retry":                 "boolean",
            "max_hot_reload_attempts":    "integer",
            "screen_validation_enabled":  "boolean",
            "screen_validation_interval_s": "number",
            "incident_log_retention_days": "integer",
            "remediation_ladder":         "array",
            "allowed_hot_reload_modules": "array",
            "allowed_panel_rebuild_keys": "array",
        },
        is_optional_file=False,
        # RM-161. The `IncidentLog(...)` construction in `ops/rc_supervisor.py`
        # (FROZEN) reads this key straight
        # into `ops/rc_incident_log.IncidentLog`, whose purge keeps only
        # entries newer than `now - timedelta(days=retention_days)`. At 0 or
        # less that window is empty or inverted and the purge erases the whole
        # incident log - the record the operator opens to diagnose an
        # incident. `0` is a valid `"integer"`, so the type map alone let it
        # through. This check only logs; `IncidentLog` itself refuses the
        # value.
        field_ranges={
            "incident_log_retention_days": (1, None),
        },
)


# Every schema-driven spec, in validation order. Swept by the test suite for
# type names this module cannot resolve.
_CONFIG_SPECS = [
    _RC_CONFIG_SPEC,
    _COACH_SETTINGS_SPEC,
    _SELF_MONITOR_SPEC,
]

_FEATURE_FLAGS_REL = "config/feature_flags.json"

# The feature_flags mode / feature matrix and decision values. The runtime
# reader core/feature_policy.py (_KNOWN_FEATURES, _VALID_DECISIONS) is the
# authority; this copy and config/schema/feature_flags.schema.json are pinned
# to it by tests/test_feature_flags_matrix_parity_s144p1244.py.
# vod_record: RM-637 / ADR-016 OBS match recording, default OFF.
_FEATURE_FLAGS_MATRIX = {
    "sr":    {"live_coaching", "vod_record"},
    "aram":  {"live_coaching", "vod_record"},
    "arena": {"live_coaching", "vod_record"},
    "brawl": {"live_coaching", "vod_record"},
    "tft":   {"live_coaching", "tft_vision_analysis", "vod_record"},
}
_FEATURE_FLAGS_DECISIONS = {"allow", "disabled"}
# Top-level vod_record queue allowlist (feature_policy._VOD_RECORD_QUEUES_KEY).
_VOD_RECORD_QUEUES_KEY = "_vod_record_queues"


# feature_policy.vod_record_allowed reads a non-list `_vod_record_queues` as
# "record no queue" and never matches a non-integer (or boolean) entry, so
# either silently turns recording off. The reload is still accepted, so the
# boot check is a WARNING; null reads as absent at runtime (every queue).
def _vod_record_queue_issues(queues: object) -> list[str]:
    """WARNINGs for a `_vod_record_queues` value the runtime cannot match."""
    if queues is None:
        return []
    if not isinstance(queues, list):
        found = _describe_json_type(queues)
        msg = (f"WARNING: '{_VOD_RECORD_QUEUES_KEY}' must be a list of integer "
               f"queue ids, got {found}; vod_record then records no queue in any mode")
        return [msg]
    bad = [q for q in queues if isinstance(q, bool) or not isinstance(q, int)]
    if not bad:
        return []
    listed = ", ".join(repr(q) for q in bad)
    msg = (f"WARNING: '{_VOD_RECORD_QUEUES_KEY}' entries {listed} are not "
           f"integer queue ids and never match a queue")
    return [msg]


def _validate_rc_config() -> ValidationResult:
    return _validate_spec(_RC_CONFIG_SPEC)


def _validate_coach_settings() -> ValidationResult:
    return _validate_spec(_COACH_SETTINGS_SPEC)


def _validate_self_monitor_profile() -> ValidationResult:
    return _validate_spec(_SELF_MONITOR_SPEC)


def _validate_feature_flags() -> ValidationResult:
    """
    Validate config/feature_flags.json - created in Step 7.
    Checks that each mode block contains only known features with valid decision values.
    """
    path = APP_DIR / _FEATURE_FLAGS_REL
    if not path.exists():
        return ValidationResult(
            file=_FEATURE_FLAGS_REL,
            status="SKIP",
            message="Not present (optional - runtime safe-defaults apply)",
            issues=[],
        )
    data, load_error = _load_json(path)
    if load_error is not None:
        return ValidationResult(
            file=_FEATURE_FLAGS_REL,
            status="ERROR",
            message=load_error,
            issues=[f"{_FEATURE_FLAGS_REL}: {load_error}"],
        )
    if not isinstance(data, dict):
        found = _describe_json_type(data)
        return ValidationResult(
            file=_FEATURE_FLAGS_REL,
            status="ERROR",
            message=f"Top-level value must be a JSON object, got {found}",
            issues=[
                f"ERROR: {_FEATURE_FLAGS_REL} must contain a JSON object "
                f"(a '{{...}}' mapping), got {found}"
            ],
        )
    issues: List[str] = []
    for key, block in data.items():
        if key.startswith("_"):
            continue  # metadata keys
        if key not in _FEATURE_FLAGS_MATRIX:
            issues.append(f"WARNING: unknown mode key '{key}'")
            continue
        if not isinstance(block, dict):
            issues.append(f"ERROR: mode '{key}' must be an object, got {type(block).__name__}")
            continue
        for feat, decision in block.items():
            if feat not in _FEATURE_FLAGS_MATRIX[key]:
                issues.append(f"WARNING: unknown feature '{feat}' in mode '{key}'")
                # The runtime skips an unknown feature before reading its
                # decision, so that decision is never an error (S144-P-1246).
                continue
            # str check first: a JSON list / object is unhashable and would
            # raise TypeError on set membership (S144-P-1245).
            if not isinstance(decision, str) or decision not in _FEATURE_FLAGS_DECISIONS:
                issues.append(
                    f"ERROR: '{key}.{feat}' has invalid decision {decision!r} "
                    f"(expected 'allow' or 'disabled')"
                )
    issues.extend(_vod_record_queue_issues(data.get(_VOD_RECORD_QUEUES_KEY)))
    errors  = [i for i in issues if i.startswith("ERROR")]
    status  = "ERROR" if errors else ("WARNING" if issues else "OK")
    message = f"{len(errors)} error(s), {len(issues)-len(errors)} warning(s)" if issues else "All mode/feature decisions valid"
    return ValidationResult(
        file="config/feature_flags.json", status=status, message=message, issues=issues
    )


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

# (rel_path, validator) pairs. The path is carried alongside the callable so
# that a validator which raises can still be reported against a named file
# rather than a placeholder.
_VALIDATORS: List[Tuple[str, Callable[[], ValidationResult]]] = [
    (_RC_CONFIG_SPEC.rel_path,      _validate_rc_config),
    (_COACH_SETTINGS_SPEC.rel_path, _validate_coach_settings),
    (_SELF_MONITOR_SPEC.rel_path,   _validate_self_monitor_profile),
    (_FEATURE_FLAGS_REL,            _validate_feature_flags),
]


def validate_all() -> List[ValidationResult]:
    """
    Run validation for all config files. Returns a list of ValidationResult.

    Never raises. Never aborts startup. Logs results at appropriate levels:
      OK      -> INFO
      WARNING -> WARNING
      ERROR   -> ERROR
      SKIP    -> INFO
    """
    results: List[ValidationResult] = []
    for rel_path, fn in _VALIDATORS:
        try:
            result = fn()
        except Exception as exc:  # noqa: BLE001
            # Validator itself crashed. Attribute it to the file it was
            # validating: the file name is the only actionable part of the
            # line, and a crash is exactly when the operator needs it.
            result = ValidationResult(
                file=rel_path, status="ERROR",
                message=f"Validator raised unexpectedly: {exc}",
                issues=[f"{type(exc).__name__}: {exc}"],
            )

        results.append(result)

        log_fn = {
            "OK":      _log.info,
            "WARNING": _log.warning,
            "ERROR":   _log.error,
            "SKIP":    _log.info,
        }.get(result.status, _log.info)

        log_fn(
            "config_validator  %-45s  [%s]  %s",
            result.file, result.status, result.message,
        )
        for issue in result.issues:
            _log.warning("  %s  |  %s", result.file, issue)

    ok      = sum(1 for r in results if r.status == "OK")
    warn    = sum(1 for r in results if r.status == "WARNING")
    err     = sum(1 for r in results if r.status == "ERROR")
    skip    = sum(1 for r in results if r.status == "SKIP")
    _log.info(
        "config_validator  summary: %d OK  %d WARNING  %d ERROR  %d SKIP",
        ok, warn, err, skip,
    )
    return results


def print_results(results: List[ValidationResult]) -> None:
    """Print validation results to stdout in a human-readable format."""
    print("=" * 60)
    print("Amberstone - Config Validation")
    print("=" * 60)
    for r in results:
        print(f"  [{r.status:<7}]  {r.file}")
        print(f"           {r.message}")
        for issue in r.issues:
            print(f"           ! {issue}")
    print("-" * 60)
    ok   = sum(1 for r in results if r.status == "OK")
    warn = sum(1 for r in results if r.status == "WARNING")
    err  = sum(1 for r in results if r.status == "ERROR")
    skip = sum(1 for r in results if r.status == "SKIP")
    print(f"  {ok} OK   {warn} WARNING   {err} ERROR   {skip} SKIP")
    print("=" * 60)


if __name__ == "__main__":
    # Allow direct invocation: python -m core.config_validator
    import sys
    logging.basicConfig(level=logging.INFO,
                        format="%(levelname)-7s %(name)s: %(message)s")
    results = validate_all()
    print_results(results)
    has_errors = any(r.status == "ERROR" for r in results)
    sys.exit(1 if has_errors else 0)
