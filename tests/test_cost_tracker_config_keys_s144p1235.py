"""S144-P-1235 - every key core/cost_tracker.py reads from its merged config is declared, in one owner file.

``core/cost_tracker.py`` ``_read_config`` reads ``ops/rc_config.json`` and
``config/coach_settings.json`` into one dict, and ``CostTracker`` reads three keys off it
through its ``CFG_*`` constants: ``daily_budget_usd`` (the daily spend cap),
``warn_at_fraction`` (the banner's warn threshold) and ``disabled_coaches`` (the coach and
API-gate kill-switch list, written back by ``set_coach_disabled`` into coach_settings.json).
Measured 2026-12-16 on lane/repo: neither ``_RC_CONFIG_SPEC`` nor ``_COACH_SETTINGS_SPEC`` in
``core/config_validator.py`` declared any of the three, so the boot validator never type-checked
them. A string daily cap reached ``_budget_usd``'s ``float(...)``
at call time instead, where a malformed value is logged and read as unlimited, so a typo turns
the cap off with only a log line saying so.

Ownership decided in S144-P-1235:
- ``daily_budget_usd`` and ``warn_at_fraction`` belong to ops/rc_config.json. The 2026-07-09 path
  fix (tests/test_cost_tracker_ops_config_path.py) moved ``_RC_CFG`` there so an operator who adds
  the cap to that file is honoured, and both are spend-gate settings, not coaching behaviour.
- ``disabled_coaches`` belongs to config/coach_settings.json, its only writer
  (``set_coach_disabled``) and where the live list sits.

Both are optional keys, typed only. No range: RM-161 reserves ``field_ranges`` for knobs whose
out-of-range value is destructive, and a negative cap reads as unlimited, the same as 0.
S144-P-1238 (option A): ``_read_config`` takes each key ONLY from its owner file. Until then it
merged both files whole, coach_settings last, so a spend key placed in coach_settings.json
shadowed the rc_config copy without being type-checked (the validator checks each key in its
owner only); a copy in the non-owner file is now ignored. Option B (declare the two spend keys
in ``_COACH_SETTINGS_SPEC`` too) was rejected: it keeps two live homes for one cap. Neither live
file carried a non-owner copy when this changed (read-only measurement, 2026-12-16).
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from core import config_validator as cv
from core import cost_tracker as ct
from tests._repo_walk import REPO_ROOT

_TRACKER = "core/cost_tracker.py"
_AUTHORITY_DOC = "config/CONFIG_AUTHORITY.md"
_RC_FILE = "ops/rc_config.json"
_COACH_FILE = "config/coach_settings.json"
_COACH_EXAMPLE = "config/coach_settings.example.json"
_COACH_SCHEMA = "config/schema/coach_settings.schema.json"

# key -> (owner file, declared type). S144-P-1235.
_OWNERS: dict[str, tuple[str, str]] = {
    "daily_budget_usd": (_RC_FILE, "number"),
    "warn_at_fraction": (_RC_FILE, "number"),
    "disabled_coaches": (_COACH_FILE, "array"),
}


def _specs() -> dict[str, cv._ConfigSpec]:
    return {cv._RC_CONFIG_SPEC.rel_path: cv._RC_CONFIG_SPEC, cv._COACH_SETTINGS_SPEC.rel_path: cv._COACH_SETTINGS_SPEC}


def _declared(spec: cv._ConfigSpec) -> set[str]:
    return set(spec.required_keys) | set(spec.optional_keys)


def _module_str_consts(tree: ast.Module) -> dict[str, str]:
    consts: dict[str, str] = {}
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        ):
            consts[node.targets[0].id] = node.value.value
    return consts


def _is_cfg(node: ast.AST) -> bool:
    """Return True for the two receivers the tracker reads its config through: ``cfg`` and ``self._cfg()``."""
    if isinstance(node, ast.Name):
        return node.id == "cfg"
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "_cfg"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
    )


def _key(node: ast.AST, consts: dict[str, str]) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return consts.get(node.id)
    return None


def merged_reads(source: str) -> set[str]:
    """Keys read off the tracker's config dict: ``.get(k)``, ``[k]`` (load) and ``k in``, k a literal or constant."""
    tree = ast.parse(source)
    consts = _module_str_consts(tree)
    keys: set[str] = set()
    for node in ast.walk(tree):
        key = None
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get"
            and _is_cfg(node.func.value)
            and node.args
        ):
            key = _key(node.args[0], consts)
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) and _is_cfg(node.value):
            key = _key(node.slice, consts)
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and isinstance(node.ops[0], (ast.In, ast.NotIn))
            and _is_cfg(node.comparators[0])
        ):
            key = _key(node.left, consts)
        if key is not None:
            keys.add(key)
    return keys


def cost_tracker_reads() -> set[str]:
    """Return the live census; tests/test_rc_config_keys_s144p1234.py shares it (an ops/rc_config.json reader)."""
    return merged_reads((REPO_ROOT / _TRACKER).read_text(encoding="utf-8"))


def _cfg_constants() -> set[str]:
    tree = ast.parse((REPO_ROOT / _TRACKER).read_text(encoding="utf-8"))
    return {value for name, value in _module_str_consts(tree).items() if name.startswith("CFG_")}


def test_census_is_exactly_the_cfg_constants() -> None:
    """Anchor: the census finds every CFG_* key and nothing else, so neither can be empty or drift alone."""
    reads = cost_tracker_reads()
    assert reads == set(_OWNERS), f"cost tracker config reads drifted: {sorted(reads)}"
    assert _cfg_constants() == reads


def test_read_config_reads_the_two_validated_files() -> None:
    """The reader opens exactly the two files whose specs this guard checks."""
    assert ct._RC_CFG == cv.APP_DIR / _RC_FILE
    assert ct._COACH_CFG == cv.APP_DIR / _COACH_FILE


# A well-typed value per key, and a malformed copy that would turn the cap off
# (or the kill-switch list into a string) if the non-owner file could shadow it.
_GOOD: dict[str, object] = {"daily_budget_usd": 5.0, "warn_at_fraction": 0.5, "disabled_coaches": ["sr"]}
_DECOY: dict[str, object] = {"daily_budget_usd": "five dollars", "warn_at_fraction": "most", "disabled_coaches": "sr"}


def _point_tracker_at(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, dict]) -> None:
    for rel, attr in ((_RC_FILE, "_RC_CFG"), (_COACH_FILE, "_COACH_CFG")):
        path = tmp_path / rel
        _write(path, files[rel])
        monkeypatch.setattr(ct, attr, path)


@pytest.mark.parametrize("key", sorted(_OWNERS))
def test_read_config_takes_each_key_only_from_its_owner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str,
) -> None:
    """S144-P-1238: a copy in the non-owner file never shadows the validated owner copy."""
    owner = _OWNERS[key][0]
    other = _COACH_FILE if owner == _RC_FILE else _RC_FILE
    files: dict[str, dict] = {_RC_FILE: {"model": "x"}, _COACH_FILE: {"model": "x"}}
    files[owner][key] = _GOOD[key]
    files[other][key] = _DECOY[key]
    _point_tracker_at(tmp_path, monkeypatch, files)
    assert ct._read_config() == {key: _GOOD[key]}
    del files[owner][key]
    _point_tracker_at(tmp_path, monkeypatch, files)
    assert ct._read_config() == {}, f"{key!r} in {other} alone must be ignored"


def test_a_coach_settings_cap_cannot_switch_the_rc_config_cap_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """End to end through the default provider: the owner's cap is the one enforced."""
    _point_tracker_at(
        tmp_path, monkeypatch,
        {_RC_FILE: {"daily_budget_usd": 5.0}, _COACH_FILE: {"daily_budget_usd": "five dollars"}},
    )
    tracker = ct.CostTracker(spend_dir=tmp_path / "spend")
    assert tracker._budget_usd() == 5.0


def test_every_merged_read_is_declared_by_exactly_one_spec() -> None:
    specs = _specs()
    for key in cost_tracker_reads():
        owners = sorted(rel for rel, spec in specs.items() if key in _declared(spec))
        assert len(owners) == 1, f"{key!r} is declared by {owners}, expected exactly one of {sorted(specs)}"


@pytest.mark.parametrize("key", sorted(_OWNERS))
def test_key_is_an_optional_typed_key_of_its_owner(key: str) -> None:
    owner, type_name = _OWNERS[key]
    spec = _specs()[owner]
    assert key in spec.optional_keys
    assert spec.field_types[key] == type_name
    assert key not in spec.field_ranges


def test_coach_settings_schema_doc_matches_the_spec() -> None:
    schema = json.loads((REPO_ROOT / _COACH_SCHEMA).read_text(encoding="utf-8"))
    spec = cv._COACH_SETTINGS_SPEC
    assert schema["required_keys"] == list(spec.required_keys)
    assert schema["optional_keys"] == list(spec.optional_keys)
    assert schema["field_types"] == dict(spec.field_types)


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(data).encode("utf-8"))


def _issues_for(result: cv.ValidationResult, key: str) -> list[str]:
    return [issue for issue in result.issues if f"'{key}'" in issue]


@pytest.mark.parametrize(
    ("key", "good", "bad"),
    [("daily_budget_usd", 5.0, "five dollars"), ("warn_at_fraction", 0.5, "most")],
)
def test_a_malformed_spend_key_in_rc_config_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, good: float, bad: str,
) -> None:
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    data = json.loads((REPO_ROOT / _RC_FILE).read_text(encoding="utf-8-sig"))
    data[key] = good
    _write(tmp_path / _RC_FILE, data)
    assert cv._validate_rc_config().issues == []
    data[key] = bad
    _write(tmp_path / _RC_FILE, data)
    assert _issues_for(cv._validate_rc_config(), key), "a string spend key must be reported at boot"


def test_a_non_list_disabled_coaches_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    data = json.loads((REPO_ROOT / _COACH_EXAMPLE).read_text(encoding="utf-8"))
    data["disabled_coaches"] = ["sr", "vision"]
    _write(tmp_path / _COACH_FILE, data)
    assert _issues_for(cv._validate_coach_settings(), "disabled_coaches") == []
    data["disabled_coaches"] = "sr"
    _write(tmp_path / _COACH_FILE, data)
    assert _issues_for(cv._validate_coach_settings(), "disabled_coaches")


def _owns_list(heading: str) -> set[str]:
    text = (REPO_ROOT / _AUTHORITY_DOC).read_text(encoding="utf-8")
    match = re.search(
        rf"^### {re.escape(heading)}[^\n]*\n\s*Owns:\n(.*?)\n\n", text, flags=re.MULTILINE | re.DOTALL,
    )
    assert match, f"{_AUTHORITY_DOC} lost the Owns: list of its {heading} section"
    return set(re.findall(r"`([a-z_]+)`", match.group(1)))


def test_authority_doc_names_each_key_under_its_owner() -> None:
    for key, (owner, _type) in _OWNERS.items():
        assert key in _owns_list(owner), f"{_AUTHORITY_DOC}: {key!r} missing from the {owner} Owns: list"


def test_census_reads_every_shape() -> None:
    """Positive control: literal and constant keys on both receivers, and no store or other receiver."""
    src = (
        "CFG_A = 'a'\n"
        "CFG_E = 'e'\n"
        "class T:\n"
        "    def f(self, cfg, other):\n"
        "        cfg.get(CFG_A)\n"
        "        self._cfg().get('b', 1)\n"
        "        cfg['c']\n"
        "        'd' in self._cfg()\n"
        "        cfg[CFG_E] = 1\n"
        "        other.get('f')\n"
        "        self.cfg.get('g')\n"
    )
    assert merged_reads(src) == {"a", "b", "c", "d"}
