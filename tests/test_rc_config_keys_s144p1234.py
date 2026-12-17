"""S144-P-1234 - every ops/rc_config.json key a reader reads is declared, and every declared key is read.

``ops/rc_config.json`` is declared in three places that nothing tied together: the boot-time
validator's ``core/config_validator.py`` ``_RC_CONFIG_SPEC``, the documentation schema
``config/schema/rc_config.schema.json`` and the shipped file itself. It is read as a dict in two
Python places: the frozen supervisor (``resolve_config_paths(config)`` and ``Supervisor``'s
``self.config``) and the frozen ``main.py`` (``_rc_cfg``, the DevRuntime knobs). A key read by a
reader and not declared is never type-checked, so a typo'd or string-valued knob reaches the
reader's ``float(...)`` / ``int(...)`` at boot with nothing reporting it. A key declared and read
by no code is a knob an operator edits that changes nothing.

Measured 2026-12-16 on lane/repo (AST census of both readers): every declared key but three was
read, and the supervisor read one undeclared key, ``startup_heartbeat_timeout_s`` (its startup
grace window; config/CONFIG_AUTHORITY.md already named it an rc_config.json key). The three
unread keys - ``bridge_poll_interval_seconds``, ``image_retention_days`` and
``control_file_retention_hours`` - had exactly one reader, ``ops/rc_file_bridge.py``
(``self.config.get(...)`` for all three), which 558552a2f9 deleted with the cross-Claude bridge
(ADR-012); LEDGER 719 and 1201 recorded them as probably orphaned. A tree-wide grep over
.py / .ps1 / .bat / .js / .json, the main checkout's gitignored copies included, found no other
reader. S144-P-1234 removed the three (``_RETIRED``) from the validator spec, the schema doc, the
shipped file and the config/CONFIG_AUTHORITY.md ownership list, and declared
``startup_heartbeat_timeout_s`` as an optional number. ``_UNREAD_BASELINE`` is empty and only
shrinks. An operator file that still carries a retired key validates unchanged: the validator
does not report a key it does not list, and both readers only ``.get`` the keys they want.

``core/cost_tracker.py`` reads a MERGE of this file and config/coach_settings.json. Its census
lives in tests/test_cost_tracker_config_keys_s144p1235.py, which pins each key it reads as
declared by exactly one of the two specs; here its reads count only toward "every declared key
is read" (S144-P-1235 declared ``daily_budget_usd`` and ``warn_at_fraction`` here, and their
only reader is the cost tracker). Out of scope: the two PowerShell watchers read
``$config.<key>`` (project_root, runtime_dir, python_exe - all supervisor-read too), and the
PKG launcher copies the file whole.
"""

from __future__ import annotations

import ast
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from core import config_validator as cv
from tests._repo_walk import REPO_ROOT
from tests.test_cost_tracker_config_keys_s144p1235 import cost_tracker_reads

if TYPE_CHECKING:
    import pytest

_SUPERVISOR = "ops/rc_supervisor.py"
_MAIN = "main.py"
_CONFIG_FILE = "ops/rc_config.json"
_SCHEMA_DOC = "config/schema/rc_config.schema.json"
_AUTHORITY_DOC = "config/CONFIG_AUTHORITY.md"

# Declared, read by no code. Only shrinks.
_UNREAD_BASELINE: frozenset[str] = frozenset()

# S144-P-1234: their only reader, ops/rc_file_bridge.py, was deleted in 558552a2f9 (ADR-012).
_RETIRED = frozenset(
    {
        "bridge_poll_interval_seconds",
        "control_file_retention_hours",
        "image_retention_days",
    },
)


def _source(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _str_const(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _reads(scope: ast.AST, is_receiver: Callable[[ast.AST], bool]) -> set[str]:
    """Collect the string keys read off a receiver: ``r.get("k")``, ``r["k"]`` (load) and ``"k" in r``."""
    keys: set[str] = set()
    for node in ast.walk(scope):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and is_receiver(node.func.value)
            and node.args
            and _str_const(node.args[0]) is not None
        ):
            keys.add(_str_const(node.args[0]))
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and is_receiver(node.value):
            key = _str_const(node.slice)
            if key is not None:
                keys.add(key)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and is_receiver(node.comparators[0])
            and _str_const(node.left) is not None
        ):
            keys.add(_str_const(node.left))
    return keys


def _name(ident: str) -> Callable[[ast.AST], bool]:
    return lambda node: isinstance(node, ast.Name) and node.id == ident


def _self_attr(attr: str) -> Callable[[ast.AST], bool]:
    return lambda node: (
        isinstance(node, ast.Attribute)
        and node.attr == attr
        and isinstance(node.value, ast.Name)
        and node.value.id == "self"
    )


def _one(tree: ast.AST, kind: type, name: str) -> ast.AST:
    found = [n for n in ast.walk(tree) if isinstance(n, kind) and n.name == name]
    assert len(found) == 1, f"{kind.__name__} {name} is defined {len(found)} times, expected once"
    return found[0]


def _census() -> dict[str, set[str]]:
    sup = ast.parse(_source(_SUPERVISOR))
    main = ast.parse(_source(_MAIN))
    return {
        f"{_SUPERVISOR}::resolve_config_paths": _reads(
            _one(sup, ast.FunctionDef, "resolve_config_paths"), _name("config"),
        ),
        f"{_SUPERVISOR}::Supervisor": _reads(_one(sup, ast.ClassDef, "Supervisor"), _self_attr("config")),
        f"{_MAIN}::_rc_cfg": _reads(main, _name("_rc_cfg")),
    }


def _read_keys() -> set[str]:
    return set().union(*_census().values())


def _any_reader_keys() -> set[str]:
    """Read by the supervisor, main.py or the cost tracker's merged config (S144-P-1235)."""
    return _read_keys() | cost_tracker_reads()


def _spec_keys() -> set[str]:
    return set(cv._RC_CONFIG_SPEC.required_keys) | set(cv._RC_CONFIG_SPEC.optional_keys)


def _schema() -> dict:
    return json.loads((REPO_ROOT / _SCHEMA_DOC).read_text(encoding="utf-8"))


def _file() -> dict:
    data = json.loads((REPO_ROOT / _CONFIG_FILE).read_text(encoding="utf-8-sig"))
    assert isinstance(data, dict)
    return data


def test_spec_targets_the_shipped_file() -> None:
    assert cv._RC_CONFIG_SPEC.rel_path == _CONFIG_FILE


def test_census_is_anchored() -> None:
    """Anchor the census: each reader scope yields keys known to be read there.

    An empty or mis-scoped census would pass every set check below.
    """
    census = _census()
    assert {"project_root", "runtime_dir", "health_file", "deploy_script"} <= census[
        f"{_SUPERVISOR}::resolve_config_paths"
    ]
    assert {"app_cmd", "max_heartbeat_age_seconds", "backup_retention_count"} <= census[f"{_SUPERVISOR}::Supervisor"]
    assert {"admin_bridge_enabled", "heartbeat_interval_s", "command_poll_interval_s"} <= census[f"{_MAIN}::_rc_cfg"]


def test_every_read_key_is_declared() -> None:
    undeclared = _read_keys() - _spec_keys()
    assert not undeclared, f"read from {_CONFIG_FILE} but not declared in _RC_CONFIG_SPEC: {sorted(undeclared)}"


def test_every_declared_key_is_read() -> None:
    unread = _spec_keys() - _any_reader_keys() - _UNREAD_BASELINE
    assert not unread, f"declared in _RC_CONFIG_SPEC but read by no reader: {sorted(unread)}"


def test_unread_baseline_is_exact() -> None:
    """A baseline entry that gained a reader, or left the spec, must leave the baseline."""
    assert _spec_keys() - _any_reader_keys() == _UNREAD_BASELINE


def test_read_numeric_keys_are_typed() -> None:
    """Only the two path keys are untyped.

    A declared key with no type entry is never type-checked; the path and file-name keys
    (deploy_script, api_key_file) are the only untyped ones.
    """
    untyped = _spec_keys() - set(cv._RC_CONFIG_SPEC.field_types)
    assert untyped == {"deploy_script", "api_key_file"}


def test_schema_doc_matches_the_spec() -> None:
    schema = _schema()
    assert schema["required_keys"] == list(cv._RC_CONFIG_SPEC.required_keys)
    assert schema["optional_keys"] == list(cv._RC_CONFIG_SPEC.optional_keys)
    assert schema["field_types"] == dict(cv._RC_CONFIG_SPEC.field_types)


def test_shipped_file_keys_are_declared() -> None:
    data = _file()
    keys = {k for k in data if not k.startswith("_")}
    assert set(cv._RC_CONFIG_SPEC.required_keys) <= keys
    assert keys <= _spec_keys(), f"undeclared keys in {_CONFIG_FILE}: {sorted(keys - _spec_keys())}"


def test_retired_keys_are_gone() -> None:
    assert not _RETIRED & _spec_keys()
    assert not _RETIRED & set(cv._RC_CONFIG_SPEC.field_types)
    schema = _schema()
    assert not _RETIRED & (set(schema["required_keys"]) | set(schema["optional_keys"]) | set(schema["field_types"]))
    assert not _RETIRED & set(_file())
    assert not _RETIRED & _any_reader_keys()


def _authority_owned_keys() -> set[str]:
    """Backticked keys in the ``Owns:`` list of the ops/rc_config.json section (up to its first blank line)."""
    text = _source(_AUTHORITY_DOC)
    match = re.search(
        r"^### ops/rc_config\.json[^\n]*\n\s*Owns:\n(.*?)\n\n", text, flags=re.MULTILINE | re.DOTALL,
    )
    assert match, f"{_AUTHORITY_DOC} lost the Owns: list of its ops/rc_config.json section"
    return set(re.findall(r"`([a-z_]+)`", match.group(1)))


def test_authority_doc_owns_exactly_the_declared_keys() -> None:
    owned = _authority_owned_keys()
    assert {"admin_bridge_enabled", "app_cmd"} <= owned, "Owns: list anchor"
    assert owned == _spec_keys(), (
        f"{_AUTHORITY_DOC} Owns: list drifted from _RC_CONFIG_SPEC - "
        f"doc only {sorted(owned - _spec_keys())}, spec only {sorted(_spec_keys() - owned)}"
    )


def test_startup_grace_is_declared_as_a_number() -> None:
    assert "startup_heartbeat_timeout_s" in cv._RC_CONFIG_SPEC.optional_keys
    assert cv._RC_CONFIG_SPEC.field_types["startup_heartbeat_timeout_s"] == "number"


def test_a_string_startup_grace_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Type-check the newly declared key.

    A string value is reported, not passed to float(); the shipped file itself validates with no issue.
    """
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    target = tmp_path / _CONFIG_FILE
    target.parent.mkdir(parents=True)
    data = _file()
    target.write_bytes(json.dumps(data).encode("utf-8"))
    assert cv._validate_rc_config().issues == []
    data["startup_heartbeat_timeout_s"] = "30"
    target.write_bytes(json.dumps(data).encode("utf-8"))
    result = cv._validate_rc_config()
    assert any("startup_heartbeat_timeout_s" in issue for issue in result.issues), result.issues


def test_census_reads_every_shape() -> None:
    """Positive control: each read shape is seen, a store and another receiver are not."""
    tree = ast.parse(
        "def f(config, other):\n"
        "    config.get('a', 1)\n"
        "    config['b']\n"
        "    'c' in config\n"
        "    'd' not in config\n"
        "    config['e'] = 1\n"
        "    other.get('f')\n",
    )
    assert _reads(tree, _name("config")) == {"a", "b", "c", "d"}
