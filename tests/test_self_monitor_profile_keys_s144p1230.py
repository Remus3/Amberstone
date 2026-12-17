"""S144-P-1230 - every config/self_monitor_profile.json key a reader reads is a declared key.

The self-monitor profile is declared in three places that nothing ties together:
``ops/rc_self_monitor.py`` ``_DEFAULT_PROFILE`` (the dict ``SelfMonitor._load_profile`` starts
from before it overlays the file), ``core/config_validator.py`` ``_SELF_MONITOR_SPEC`` (the keys
and types the boot-time validator checks) and the shipped ``config/self_monitor_profile.json``.
It is read in four functions: ``SelfMonitor._tick``, ``SelfMonitor._execute_step`` and
``SelfMonitor._build_state_dict`` (on the merged profile) and the frozen supervisor's
``_start_self_monitor`` (on the raw file, no default merge). A key renamed in one declaration
and not in a reader reads as the ``.get`` default with nothing failing: the incident log's
retention, the screen validator switch or the remediation ladder silently stops following the
file the operator edits.

The guard reads every reader's ``profile.get("k")`` / ``profile["k"]`` / ``"k" in profile`` by
AST (the S144-P-1226 read shapes, re-implemented here so the guard does not import the frozen
``app`` package for an AST helper), and the two on/off writers' ``profile["k"] = ...`` stores
(``SelfMonitor._handle_command_file`` and the frozen ``DevRuntime._handle_monitor_control``).
It checks that every read or written key is declared in all three places, that the three
declarations agree, and that each literal ``.get`` default equals ``_DEFAULT_PROFILE``'s value.

Measured 2026-12-16 on lane/repo: every read and written key is declared in all three places;
the declarations agree bar ``restart_only_modules_reference``, a documentation list in the
shipped file that no code reads (allowed by name). Four declared keys were read by NO code:
``safe_live_patch_only`` was read nowhere, and the three restart limits are read by the
supervisor off its OWN config (``self.config.get(...)`` in ops/rc_supervisor.py, validated by
``_RC_CONFIG_SPEC``) while ``SelfMonitor`` builds its ``CircuitBreaker()`` from the constructor
defaults, so editing them in this profile changed nothing. S144-P-1231 removed all four from
the three declarations and the schema doc (``_RETIRED``); ``_UNREAD_BASELINE`` is now empty and
only shrinks, so a declared key no code reads fails ``test_unread_baseline_is_exact``. An
operator file that still carries a retired key validates unchanged: the validator does not
report a key it does not list, and ``SelfMonitor._load_profile`` overlays the file on the
defaults, so the extra key is carried and never read.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from core import config_validator as cv
from tests._repo_walk import REPO_ROOT

_MONITOR = "ops/rc_self_monitor.py"
_VALIDATOR = "core/config_validator.py"
_PROFILE_FILE = "config/self_monitor_profile.json"
_BINDING = "profile"

# (repo-relative path, function name) whose local ``profile`` is the parsed profile dict.
_READERS: tuple[tuple[str, str], ...] = (
    (_MONITOR, "_tick"),
    (_MONITOR, "_execute_step"),
    (_MONITOR, "_build_state_dict"),
    ("ops/rc_supervisor.py", "_start_self_monitor"),
)

# (repo-relative path, function name) that load the profile, store keys on it and write it back.
_WRITERS: tuple[tuple[str, str], ...] = (
    (_MONITOR, "_handle_command_file"),
    ("ops/rc_dev_runtime.py", "_handle_monitor_control"),
)

# A documentation list in the shipped file (which modules must never be hot-reloaded); no code
# reads it and neither the default dict nor the validator spec declares it.
_FILE_ONLY_DOC_KEYS = frozenset({"restart_only_modules_reference"})

# Declared in all three places, read by no code. Only shrinks.
_UNREAD_BASELINE: frozenset[str] = frozenset()

# S144-P-1231: declared in all three places and the schema doc, read by no code; removed.
_RETIRED = frozenset(
    {
        "max_restart_attempts",
        "restart_cooldown_seconds",
        "restart_window_seconds",
        "safe_live_patch_only",
    }
)
_SCHEMA_DOC = "config/schema/self_monitor_profile.schema.json"


def _source(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _function(source: str, func_name: str) -> ast.AST:
    funcs = [
        n
        for n in ast.walk(ast.parse(source))
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func_name
    ]
    assert len(funcs) == 1, f"{func_name} is defined {len(funcs)} times, expected once"
    return funcs[0]


def _is_binding(node: ast.AST) -> bool:
    return isinstance(node, ast.Name) and node.id == _BINDING


def _str_const(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _reads(func: ast.AST) -> dict[str, list[ast.expr | None]]:
    """Keys read off ``profile``, each with the ``.get`` default nodes seen for it (None = no default)."""
    reads: dict[str, list[ast.expr | None]] = {}
    for node in ast.walk(func):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and _is_binding(node.func.value)
            and node.args
            and _str_const(node.args[0]) is not None
        ):
            default = node.args[1] if len(node.args) > 1 else None
            reads.setdefault(_str_const(node.args[0]), []).append(default)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _is_binding(node.value):
            key = _str_const(node.slice)
            if key is not None:
                reads.setdefault(key, []).append(None)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and _is_binding(node.comparators[0])
            and _str_const(node.left) is not None
        ):
            reads.setdefault(_str_const(node.left), []).append(None)
    return reads


def _stores(func: ast.AST) -> set[str]:
    """Keys stored on ``profile``: ``profile["k"] = ...``."""
    keys = set()
    for node in ast.walk(func):
        if isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store) and _is_binding(node.value):
            key = _str_const(node.slice)
            if key is not None:
                keys.add(key)
    return keys


def _all_reads() -> dict[str, dict[str, list[ast.expr | None]]]:
    return {f"{rel}::{fn}": _reads(_function(_source(rel), fn)) for rel, fn in _READERS}


def _all_stores() -> dict[str, set[str]]:
    return {f"{rel}::{fn}": _stores(_function(_source(rel), fn)) for rel, fn in _WRITERS}


def _module_assign(source: str, name: str) -> ast.expr:
    tree = ast.parse(source)
    values = []
    for node in tree.body:
        annotated = isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name
        plain = isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
        if annotated or plain:
            values.append(node.value)
    assert len(values) == 1, f"{name} is assigned {len(values)} times at module level, expected once"
    return values[0]


def _default_profile() -> ast.Dict:
    node = _module_assign(_source(_MONITOR), "_DEFAULT_PROFILE")
    assert isinstance(node, ast.Dict), "_DEFAULT_PROFILE is no longer a dict literal"
    for key in node.keys:
        assert _str_const(key) is not None, "_DEFAULT_PROFILE has a non-literal key or a ** spread"
    return node


def _default_keys() -> set[str]:
    return {_str_const(k) for k in _default_profile().keys}


def _spec_keys() -> set[str]:
    call = _module_assign(_source(_VALIDATOR), "_SELF_MONITOR_SPEC")
    assert isinstance(call, ast.Call), "_SELF_MONITOR_SPEC is no longer a _ConfigSpec(...) call"
    kwargs = {kw.arg: kw.value for kw in call.keywords}
    assert _str_const(kwargs.get("rel_path")) == _PROFILE_FILE, "_SELF_MONITOR_SPEC no longer validates the profile"
    keys: set[str] = set()
    for arg in ("required_keys", "optional_keys"):
        value = kwargs.get(arg)
        assert isinstance(value, ast.List), f"_SELF_MONITOR_SPEC {arg} is no longer a list literal"
        for elt in value.elts:
            assert _str_const(elt) is not None, f"_SELF_MONITOR_SPEC {arg} has a non-literal entry"
            keys.add(_str_const(elt))
    return keys


def _file_keys() -> set[str]:
    data = json.loads((REPO_ROOT / _PROFILE_FILE).read_text(encoding="utf-8-sig"))
    assert isinstance(data, dict)
    return {k for k in data if not k.startswith("_")}


def test_every_read_and_stored_key_is_declared_everywhere() -> None:
    declared = {"_DEFAULT_PROFILE": _default_keys(), "_SELF_MONITOR_SPEC": _spec_keys(), _PROFILE_FILE: _file_keys()}
    used = {site: set(reads) for site, reads in _all_reads().items()}
    used.update(_all_stores())
    missing = {
        f"{site} -> {where}": sorted(keys - names)
        for site, keys in used.items()
        for where, names in declared.items()
        if keys - names
    }
    assert not missing, f"self-monitor profile keys read or stored but not declared: {missing}"


def test_the_three_declarations_agree() -> None:
    default, spec, shipped = _default_keys(), _spec_keys(), _file_keys()
    assert default == spec, (
        f"_DEFAULT_PROFILE vs _SELF_MONITOR_SPEC: default-only {sorted(default - spec)}, "
        f"spec-only {sorted(spec - default)}"
    )
    assert shipped - _FILE_ONLY_DOC_KEYS == default, (
        f"{_PROFILE_FILE} vs _DEFAULT_PROFILE: file-only {sorted(shipped - _FILE_ONLY_DOC_KEYS - default)}, "
        f"default-only {sorted(default - shipped)}"
    )
    assert shipped >= _FILE_ONLY_DOC_KEYS, "a file-only doc key left the shipped profile: drop it from the allowance"


def test_unread_baseline_is_exact() -> None:
    read = set().union(*(set(reads) for reads in _all_reads().values()))
    unread = _default_keys() - read
    assert unread == _UNREAD_BASELINE, (
        f"newly unread: {sorted(unread - _UNREAD_BASELINE)}; "
        f"now read or removed, drop from _UNREAD_BASELINE: {sorted(_UNREAD_BASELINE - unread)}"
    )


def test_literal_get_defaults_match_the_default_profile() -> None:
    defaults = {
        _str_const(k): ast.literal_eval(v)
        for k, v in zip(_default_profile().keys, _default_profile().values)
        if isinstance(v, ast.Constant)
    }
    checked = 0
    drift = []
    for site, reads in _all_reads().items():
        for key, nodes in reads.items():
            for node in nodes:
                if isinstance(node, ast.Constant) and key in defaults:
                    checked += 1
                    if node.value != defaults[key]:
                        drift.append(f"{site} {key}: .get default {node.value!r}, _DEFAULT_PROFILE {defaults[key]!r}")
    assert not drift, f"a reader's fallback disagrees with _DEFAULT_PROFILE: {drift}"
    assert checked >= 8, f"only {checked} literal defaults were compared - the reader set or read shape moved"


def test_reads_and_stores_are_anchored() -> None:
    reads = {site: set(keys) for site, keys in _all_reads().items()}
    empty = sorted(site for site, keys in reads.items() if not keys)
    assert not empty, f"these readers read no profile key (function or local name moved): {empty}"
    assert {"enabled", "auto_retry", "remediation_ladder", "screen_validation_enabled"} <= reads[f"{_MONITOR}::_tick"]
    assert {"allowed_panel_rebuild_keys", "allowed_hot_reload_modules", "max_hot_reload_attempts"} <= reads[
        f"{_MONITOR}::_execute_step"
    ]
    assert {"incident_log_retention_days", "screen_validation_enabled", "resume_on_boot"} <= reads[
        "ops/rc_supervisor.py::_start_self_monitor"
    ]
    for site, keys in _all_stores().items():
        assert keys == {"enabled", "resume_on_boot"}, f"{site} stores {sorted(keys)}"
    assert _default_keys() >= _UNREAD_BASELINE


def test_an_undeclared_read_is_caught() -> None:
    """Positive control: all three read shapes and the store shape are seen, and only on ``profile``."""
    src = (
        "def f(profile, other):\n"
        "    a = profile.get('alpha', 1)\n"
        "    b = profile['beta']\n"
        "    c = 'gamma' in profile\n"
        "    d = other.get('delta')\n"
        "    profile['epsilon'] = True\n"
        "    other['zeta'] = True\n"
    )
    func = _function(src, "f")
    reads = _reads(func)
    assert set(reads) == {"alpha", "beta", "gamma"}
    assert isinstance(reads["alpha"][0], ast.Constant)
    assert reads["alpha"][0].value == 1
    assert _stores(func) == {"epsilon"}
    assert not {"alpha", "beta", "gamma", "epsilon"} & _default_keys()


def _schema_doc_keys() -> set[str]:
    doc = json.loads((REPO_ROOT / _SCHEMA_DOC).read_text(encoding="utf-8"))
    return set(doc["required_keys"]) | set(doc["optional_keys"]) | set(doc["field_types"]) | set(doc["_notes"])


def test_retired_keys_are_declared_nowhere() -> None:
    """S144-P-1231: the four unread keys left the default dict, the spec, the shipped file and the schema doc."""
    where = {
        "_DEFAULT_PROFILE": _default_keys(),
        "_SELF_MONITOR_SPEC": _spec_keys(),
        _PROFILE_FILE: _file_keys(),
        _SCHEMA_DOC: _schema_doc_keys(),
    }
    left = {name: sorted(keys & _RETIRED) for name, keys in where.items() if keys & _RETIRED}
    assert not left, f"a retired self-monitor profile key is still declared: {left}"
    # Anchor: the schema doc still documents the live keys, so an empty read cannot pass.
    assert {"enabled", "auto_retry", "remediation_ladder", "incident_log_retention_days"} <= _schema_doc_keys()
    spec = cv._SELF_MONITOR_SPEC
    assert not _RETIRED & set(spec.field_types), "a retired key still has a validator type"


def test_the_schema_doc_matches_the_validator_spec() -> None:
    """The schema doc is documentation only (core/config_validator.py says so); keep its key lists in step."""
    doc = json.loads((REPO_ROOT / _SCHEMA_DOC).read_text(encoding="utf-8"))
    spec = cv._SELF_MONITOR_SPEC
    assert doc["required_keys"] == spec.required_keys
    assert doc["optional_keys"] == spec.optional_keys
    assert doc["field_types"] == spec.field_types


def _write_profile(root: Path, profile: dict) -> None:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / _PROFILE_FILE).write_text(json.dumps(profile), encoding="utf-8")


@pytest.mark.parametrize("retired", sorted(_RETIRED))
def test_an_operator_file_carrying_a_retired_key_still_validates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, retired: str
) -> None:
    """An old profile with a retired key (even a mistyped one) validates OK: unlisted keys are not reported."""
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    base = {"enabled": True, "auto_retry": True, "remediation_ladder": ["health_check"]}
    _write_profile(tmp_path, {**base, retired: "not-a-number-or-bool"})
    result = cv._validate_self_monitor_profile()
    assert result.status == "OK", result.issues
    # Positive control: the same file with a required key mistyped is still caught.
    _write_profile(tmp_path, {**base, retired: 1, "enabled": "yes"})
    assert cv._validate_self_monitor_profile().status == "ERROR"
