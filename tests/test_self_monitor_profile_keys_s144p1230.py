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
shipped file that no code reads (allowed by name). Four declared keys are read by NO code
(``_UNREAD_BASELINE``): ``safe_live_patch_only`` is read nowhere, and the three restart limits
are read by the supervisor off its OWN config (``self.config.get(...)`` in ops/rc_supervisor.py,
validated by ``_SUPERVISOR_SPEC``), so editing them in this profile changes nothing. The
baseline only shrinks: wiring or removing one fails ``test_unread_baseline_is_exact``.
"""

from __future__ import annotations

import ast
import json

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
_UNREAD_BASELINE = frozenset(
    {
        "max_restart_attempts",
        "restart_cooldown_seconds",
        "restart_window_seconds",
        "safe_live_patch_only",
    }
)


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
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            values.append(node.value)
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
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
