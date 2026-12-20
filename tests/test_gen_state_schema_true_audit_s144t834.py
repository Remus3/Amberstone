"""tools/gen_state_schema.py hardening (s144 true-audit cycle 834).

The generated web/js/lib/state_schema.js exists so a JS language server flags
a mistyped field name. A typedef NAME that no block defines, or a bare
``Array``, reads as "any" there, so the check is lost without a message.
Measured on the old generator:

- SrPayload.team_context was typed ``TeamContext|null`` and no TeamContext
  typedef was ever written;
- every list was a bare ``Array``: DsPreviewResponse.ranked never reached
  DsPreviewItem, TeamContext.allies would never reach TeamContextEntry;
- ``int | str | None`` lost its null;
- an override for a field the model no longer has was ignored;
- ``--check`` passed a file with CRLF line ends, which the generator never
  writes, and died in a traceback on a file that is not UTF-8.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Any, Optional, Union

import pytest
from pydantic import BaseModel

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tools.gen_state_schema as gss  # noqa: E402
from core import coaching_payload  # noqa: E402

_JSDOC_BUILTINS = {"string", "number", "boolean", "null", "Object", "Array"}


class _Leaf(BaseModel):
    name: str = ""


class _Tag(BaseModel):
    label: str = ""


class _Branch(BaseModel):
    leaves: list[_Leaf] = []
    parent: Optional["_Branch"] = None


class _Root(BaseModel):
    branch: Optional[_Branch] = None
    by_key: dict[str, _Tag] = {}


def _defined(js: str) -> list[str]:
    return re.findall(r"@typedef \{[^}]*\} (\w+)", js)


def _block(js: str, name: str) -> str:
    start = js.index(f"@typedef {{Object}} {name}\n")
    return js[start:js.index("*/", start)]


def test_every_type_name_the_file_uses_is_defined_in_it():
    js = gss._generate()
    used = set()
    for expr in re.findall(r"@(?:property|typedef) \{([^}]*)\}", js):
        used |= set(re.findall(r"\w+", expr))
    assert "StateResponse" in _defined(js)  # anchor: the scan is not empty
    assert "HealthBlock" in used
    assert used - _JSDOC_BUILTINS - set(_defined(js)) == set()


def test_no_typedef_is_written_twice():
    names = _defined(gss._generate())
    assert sorted(names) == sorted(set(names))


def test_the_team_context_models_are_written_with_their_fields():
    js = gss._generate()
    assert "@property {Array<TeamContextEntry>} allies" in _block(js, "TeamContext")
    entry = _block(js, "TeamContextEntry")
    assert "@property {string} locked_champion" in entry
    assert "@property {Array<string>} mains" in entry


def test_the_ds_preview_rows_reach_their_item_type():
    block = _block(gss._generate(), "DsPreviewResponse")
    assert "@property {Array<DsPreviewItem>} ranked" in block


def test_nested_models_are_found_through_lists_dicts_optionals_and_cycles(monkeypatch):
    monkeypatch.setattr(gss, "_MODELS", [_Root])
    monkeypatch.setattr(gss, "_OVERRIDES", {})
    js = gss._generate()
    names = _defined(js)
    assert sorted(names[1:]) == ["_Branch", "_Leaf", "_Root", "_Tag"]
    assert names[1] == "_Root"  # a listed model keeps its place, nested ones follow
    assert "@property {Object<string, _Tag>} by_key" in _block(js, "_Root")
    assert "@property {_Branch|null} parent" in _block(js, "_Branch")


@pytest.mark.parametrize(("annotation", "expected"), [
    (int | str | None, "number|string|null"),
    (Union[int, str, None], "number|string|null"),
    (Optional[bool], "boolean|null"),
    (None | str, "string|null"),
    (int | float, "number"),
    (int | str, "number|string"),
    (list, "Array"),
    (list[Any], "Array"),
    (list[str], "Array<string>"),
    (list[int | None], "Array<number|null>"),
    (list[list[Any]], "Array<Array>"),
    (dict, "Object"),
    (dict[str, Any], "Object"),
    (dict[str, int], "Object<string, number>"),
    (Any, "*"),
    (None, "null"),
    (bytes, "*"),
])
def test_js_type(annotation, expected):
    assert gss._js_type(annotation) == expected


@pytest.mark.parametrize("overrides", [
    {"StateResponse": {"coach": "CoachPayload", "gone_field": "string"}},
    {"GoneModel": {"coach": "CoachPayload"}},
])
def test_an_override_that_matches_nothing_is_an_error(monkeypatch, overrides):
    monkeypatch.setattr(gss, "_OVERRIDES", overrides)
    with pytest.raises(ValueError, match=r"gone_field|GoneModel"):
        gss._generate()


def test_every_mode_model_is_in_the_coach_payload_union():
    js = gss._generate()
    union = re.search(r"@typedef \{([^}]*)\} CoachPayload", js).group(1).split("|")
    models = {m.__name__ for m in coaching_payload._MODE_TO_MODEL.values()}
    assert len(models) >= 5
    assert set(union) == models
    assert models <= set(_defined(js))


@pytest.fixture
def check(monkeypatch, tmp_path):
    """Run --check against a file holding exactly the given bytes."""
    out = tmp_path / "state_schema.js"
    monkeypatch.setattr(gss, "OUTPUT", out)
    monkeypatch.setattr(sys, "argv", ["gen_state_schema.py", "--check"])

    def run(data: bytes | None) -> int:
        if data is not None:
            out.write_bytes(data)
        rc = gss.main()
        assert (out.read_bytes() if out.exists() else None) == data  # read-only
        return rc

    return run


def test_check_passes_only_the_exact_bytes_the_generator_writes(check, capsys):
    good = gss._generate().encode("utf-8")
    assert check(good) == 0
    assert capsys.readouterr().out == ""
    assert check(good.replace(b"\n", b"\r\n")) == 1
    assert "out of sync" in capsys.readouterr().out


@pytest.mark.parametrize("data", [None, b"", b"\xff\xfe not utf-8"])
def test_check_fails_with_its_message_on_a_missing_or_unreadable_file(check, capsys, data):
    assert check(data) == 1
    assert "out of sync - run: python tools/gen_state_schema.py" in capsys.readouterr().out


def test_the_tracked_file_is_what_the_generator_writes():
    assert gss.OUTPUT.read_bytes() == gss._generate().encode("utf-8")
