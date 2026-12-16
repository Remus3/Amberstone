"""The feature_flags schema doc accepts what the runtime accepts (S144-P-1247).

``config/schema/feature_flags.schema.json`` is a documentation artifact (no code loads it, and jsonschema
is not installed), but it is the shape a reader of ``config/feature_flags.json`` is pointed at. The runtime
reader ``core/feature_policy.py`` ``_PolicyCache._try_load`` is the authority (S144-P-1244): it skips every
key starting with ``_``, and warns on, then accepts, an unknown mode or an unknown feature whatever its
value (forward-compatible, S144-P-1246); ``vod_record_allowed`` reads a null ``_vod_record_queues`` as
absent. Measured 2026-12-16 the doc said ``additionalProperties: false`` at the top level and in both mode
policies and typed ``_vod_record_queues`` as an array only, so it rejected four file shapes the runtime
loads. ``config/CONFIG_AUTHORITY.md`` also listed the supported features without ``vod_record`` (RM-637).

The guard evaluates the doc with a small draft-07 subset evaluator (every keyword the doc uses must be one
it implements) and pins both directions over a fixed fixture set: the doc never accepts a file the runtime
rejects, and the runtime never accepts a file the doc rejects, except a wrong-typed value under one of the
doc's declared metadata keys - the one place the doc is stricter on purpose, pinned to exactly that set.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from core import feature_policy as fp

REPO_ROOT = Path(__file__).resolve().parent.parent
_DOC = REPO_ROOT / "config" / "schema" / "feature_flags.schema.json"
_AUTHORITY = REPO_ROOT / "config" / "CONFIG_AUTHORITY.md"

_ANNOTATIONS = frozenset({"$schema", "title", "description"})
_KEYWORDS = frozenset({
    "type", "enum", "properties", "patternProperties", "additionalProperties", "items", "$ref", "definitions",
})


def _doc() -> dict:
    return json.loads(_DOC.read_text(encoding="utf-8"))


_TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def _is_type(value: object, name: str) -> bool:
    assert name in _TYPES, f"unsupported type {name!r}"
    return _TYPES[name](value)


def _resolve(root: dict, ref: str) -> dict:
    assert ref.startswith("#/definitions/"), ref
    return root["definitions"][ref.rsplit("/", 1)[-1]]


def _type_ok(value: object, schema: dict) -> bool:
    names = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
    return any(_is_type(value, n) for n in names)


def _members_ok(value: dict, schema: dict, root: dict) -> bool:
    props = schema.get("properties", {})
    patterns = schema.get("patternProperties", {})
    extra = schema.get("additionalProperties", True)
    for key, sub in value.items():
        subschemas = [props[key]] if key in props else []
        subschemas += [p for pattern, p in patterns.items() if re.search(pattern, key)]
        if not subschemas:
            subschemas = [extra]
        if not all(_valid(sub, s, root) for s in subschemas):
            return False
    return True


def _valid(value: object, schema: object, root: dict) -> bool:
    """Report whether ``value`` satisfies ``schema`` under the draft-07 subset in ``_KEYWORDS``."""
    if isinstance(schema, bool):
        return schema
    assert isinstance(schema, dict), schema
    if "$ref" in schema:
        return _valid(value, _resolve(root, schema["$ref"]), root)
    checks = [
        "type" not in schema or _type_ok(value, schema),
        "enum" not in schema or value in schema["enum"],
    ]
    if not all(checks):
        return False
    if isinstance(value, list) and "items" in schema:
        return all(_valid(v, schema["items"], root) for v in value)
    if isinstance(value, dict):
        return _members_ok(value, schema, root)
    return True


def _runtime_accepts(tmp_path: Path, data: object) -> bool:
    path = tmp_path / "feature_flags.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded, _err = fp._PolicyCache(path)._try_load()
    return loaded is not None


_CASES = {
    "valid": {"_version": 1, "sr": {"live_coaching": "allow"}, "tft": {"tft_vision_analysis": "disabled"}},
    "every_known_feature": {m: dict.fromkeys(f, "allow") for m, f in fp._KNOWN_FEATURES.items()},
    "undeclared_metadata_any_value": {"_note": ["anything", 1], "_x": None, "sr": {"live_coaching": "allow"}},
    "queues_list": {"_vod_record_queues": [420, 450], "sr": {"vod_record": "allow"}},
    "queues_null": {"_vod_record_queues": None, "sr": {"vod_record": "allow"}},
    "unknown_mode_object": {"not_a_mode": {"x": "maybe"}},
    "unknown_mode_non_object": {"not_a_mode": 7},
    "unknown_feature_bad_str": {"sr": {"not_a_feature": "maybe"}},
    "unknown_feature_bad_list": {"aram": {"not_a_feature": ["allow"]}},
    "known_feature_bad_str": {"sr": {"live_coaching": "maybe"}},
    "known_feature_bad_list": {"sr": {"live_coaching": ["allow"]}},
    "known_feature_bad_int": {"tft": {"tft_vision_analysis": 0}},
    "known_feature_null": {"arena": {"vod_record": None}},
    "mode_block_not_object": {"sr": ["live_coaching"]},
    "tft_feature_in_sr": {"sr": {"tft_vision_analysis": "allow"}},
    "top_level_list": ["sr"],
    "top_level_string": "sr",
}

# The doc's declared metadata keys, each with a value of the wrong type: the runtime skips every "_" key,
# so it loads these; the doc types them on purpose (the boot validator warns on a bad queue shape).
_STRICTER_ON_PURPOSE = {
    "_comment": 5,
    "_version": "1",
    "_vod_record_queues": "420",
}


def test_doc_uses_only_evaluated_keywords() -> None:
    """Anti-vacuous: a keyword the evaluator ignores would let the doc say anything."""
    seen: set[str] = set()

    def walk(node: object, *, keyed: bool) -> None:
        if isinstance(node, dict):
            if not keyed:
                seen.update(node)
            for key, sub in node.items():
                # properties / patternProperties / definitions map NAMES to schemas.
                walk(sub, keyed=(key in {"properties", "patternProperties", "definitions"} and not keyed))
        elif isinstance(node, list):
            for sub in node:
                walk(sub, keyed=False)

    walk(_doc(), keyed=False)
    assert seen, "the doc read as empty"
    assert seen <= _KEYWORDS | _ANNOTATIONS, sorted(seen - _KEYWORDS - _ANNOTATIONS)


@pytest.mark.parametrize("name", sorted(_CASES))
def test_doc_accepts_exactly_what_the_runtime_accepts(tmp_path: Path, name: str) -> None:
    data = _CASES[name]
    doc = _doc()
    assert _valid(data, doc, doc) == _runtime_accepts(tmp_path, data), name


def test_cases_cover_both_verdicts(tmp_path: Path) -> None:
    verdicts = {_runtime_accepts(tmp_path, data) for data in _CASES.values()}
    assert verdicts == {True, False}


@pytest.mark.parametrize("key", sorted(_STRICTER_ON_PURPOSE))
def test_doc_is_stricter_only_on_its_declared_metadata(tmp_path: Path, key: str) -> None:
    data = {key: _STRICTER_ON_PURPOSE[key], "sr": {"live_coaching": "allow"}}
    doc = _doc()
    assert _runtime_accepts(tmp_path, data)
    assert not _valid(data, doc, doc)


def test_stricter_set_is_the_doc_declared_metadata() -> None:
    declared = {k for k in _doc()["properties"] if k.startswith("_")}
    assert declared == set(_STRICTER_ON_PURPOSE)


def test_config_authority_lists_every_runtime_feature() -> None:
    lines = [ln for ln in _AUTHORITY.read_text(encoding="utf-8").splitlines() if "Supported features:" in ln]
    assert len(lines) == 1, lines
    named = set(re.findall(r"[a-z_]+(?= \()", lines[0]))
    features = set().union(*fp._KNOWN_FEATURES.values())
    assert named == features, (sorted(named), sorted(features))
