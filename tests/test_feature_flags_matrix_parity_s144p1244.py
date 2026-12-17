"""The feature_flags matrix is one set in three places, and the queue allowlist is checked at boot (S144-P-1244).

``config/feature_flags.json`` has no ``_ConfigSpec``: ``core/config_validator.py`` ``_validate_feature_flags``
checks it by hand, ``core/feature_policy.py`` (the runtime reader) keeps its own ``_KNOWN_FEATURES`` and
``_VALID_DECISIONS``, and ``config/schema/feature_flags.schema.json`` documents a third copy. Measured
2026-12-16 the three agreed, but nothing pinned them, so a feature added to the runtime matrix (as
``vod_record`` was for RM-637) could reach the boot validator as an "unknown feature" WARNING or be left out
of the doc unnoticed. The runtime reader is the authority: the validator and the doc are compared to it.

The doc also types the top-level ``_vod_record_queues`` allowlist (RM-637, ADR-016) as an array of integers,
and the validator skipped it as an ``_`` metadata key. The runtime ``vod_record_allowed`` reads a non-list
value as "record nothing" and never matches a non-integer (or boolean) entry, so ``"_vod_record_queues":
"420"`` or ``["420"]`` turned recording off for every queue while boot validation said OK. The validator now
warns on both shapes; the reload is still accepted at runtime, so it is a WARNING, never an ERROR. A JSON
null reads as absent at runtime (every queue of an opted-in mode) and stays OK.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from core import config_validator as cv

REPO_ROOT = Path(__file__).resolve().parent.parent
_FP = REPO_ROOT / "core" / "feature_policy.py"
_DOC = REPO_ROOT / "config" / "schema" / "feature_flags.schema.json"


def _fp_literal(name: str):
    """A module-level literal of core/feature_policy.py, read with ast (no import, no policy cache)."""
    tree = ast.parse(_FP.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
        else:
            continue
        if name in targets:
            return ast.literal_eval(node.value)
    raise AssertionError(f"{name} is not a module-level literal of {_FP.name}")


def _doc() -> dict:
    return json.loads(_DOC.read_text(encoding="utf-8"))


def _doc_matrix() -> dict[str, set[str]]:
    doc = _doc()
    out: dict[str, set[str]] = {}
    for mode, prop in doc["properties"].items():
        if mode.startswith("_"):
            continue
        ref = prop["$ref"].rsplit("/", 1)[-1]
        out[mode] = set(doc["definitions"][ref]["properties"])
    return out


def test_runtime_matrix_is_read() -> None:
    matrix = _fp_literal("_KNOWN_FEATURES")
    assert len(matrix) >= 5 and all(matrix.values()), "an empty runtime matrix would pass every equality below"


def test_validator_matrix_equals_the_runtime_matrix() -> None:
    assert _fp_literal("_KNOWN_FEATURES") == cv._FEATURE_FLAGS_MATRIX


def test_schema_doc_matrix_equals_the_runtime_matrix() -> None:
    assert _doc_matrix() == _fp_literal("_KNOWN_FEATURES")


def test_decision_values_agree_in_all_three() -> None:
    runtime = _fp_literal("_VALID_DECISIONS")
    assert runtime == cv._FEATURE_FLAGS_DECISIONS
    assert set(_doc()["definitions"]["decision"]["enum"]) == runtime


def test_doc_top_level_extras_are_metadata_keys_and_name_the_queue_key() -> None:
    doc = _doc()
    extras = set(doc["properties"]) - set(_doc_matrix())
    assert extras and all(k.startswith("_") for k in extras), extras
    key = _fp_literal("_VOD_RECORD_QUEUES_KEY")
    assert key == cv._VOD_RECORD_QUEUES_KEY
    # null reads as absent at runtime (every queue), so the doc allows it (S144-P-1247).
    assert doc["properties"][key]["type"] == ["array", "null"]
    assert doc["properties"][key]["items"] == {"type": "integer"}


def _validate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, flags: dict) -> cv.ValidationResult:
    cfg = tmp_path / "config"
    cfg.mkdir()
    (cfg / "feature_flags.json").write_text(json.dumps(flags), encoding="utf-8")
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    return cv._validate_feature_flags()


_BASE = {"sr": {"live_coaching": "allow", "vod_record": "allow"}}


@pytest.mark.parametrize("queues", [[420, 440], [], None], ids=["ints", "empty", "null"])
def test_a_well_formed_or_null_queue_list_is_ok(tmp_path, monkeypatch, queues) -> None:
    result = _validate(tmp_path, monkeypatch, {**_BASE, "_vod_record_queues": queues})
    assert (result.status, result.issues) == ("OK", [])


def test_an_absent_queue_list_is_ok(tmp_path, monkeypatch) -> None:
    result = _validate(tmp_path, monkeypatch, dict(_BASE))
    assert (result.status, result.issues) == ("OK", [])


@pytest.mark.parametrize("queues", ["420", 420, {"420": True}], ids=["string", "int", "object"])
def test_a_non_list_queue_value_warns(tmp_path, monkeypatch, queues) -> None:
    result = _validate(tmp_path, monkeypatch, {**_BASE, "_vod_record_queues": queues})
    assert result.status == "WARNING"
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.startswith("WARNING:") and "_vod_record_queues" in issue and "list" in issue


@pytest.mark.parametrize("bad", ["420", True, 420.0, None], ids=["string", "bool", "float", "null"])
def test_a_non_integer_queue_entry_warns(tmp_path, monkeypatch, bad) -> None:
    result = _validate(tmp_path, monkeypatch, {**_BASE, "_vod_record_queues": [420, bad]})
    assert result.status == "WARNING"
    assert len(result.issues) == 1
    issue = result.issues[0]
    assert issue.startswith("WARNING:") and "_vod_record_queues" in issue and repr(bad) in issue


def test_a_queue_warning_does_not_mask_a_decision_error(tmp_path, monkeypatch) -> None:
    flags = {"sr": {"live_coaching": "maybe"}, "_vod_record_queues": "420"}
    result = _validate(tmp_path, monkeypatch, flags)
    assert result.status == "ERROR"
    assert sum(i.startswith("ERROR") for i in result.issues) == 1
    assert sum(i.startswith("WARNING") for i in result.issues) == 1
