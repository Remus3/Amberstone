"""S144-D-631..633: the docs name the engine modules that read each DS sidecar.

The OPERATIONS.md extractor table and the extractor docstrings kept saying
"no consumer wired yet" long after the engine read the sidecars, and the ratio
paragraph kept calling the stale-copy guard default-OFF after it was turned ON.
The reader sets here come from the AST of `agents/daemon_slayer`, so wiring or
unwiring a reader turns the matching doc claim red.
"""
from __future__ import annotations

import ast
import inspect
import json
import re
from pathlib import Path

import pytest

from agents.daemon_slayer.abilities import AbilitiesSnapshot
from agents.daemon_slayer.data_loader import DataSnapshot

_ROOT = Path(__file__).resolve().parent.parent
_ENGINE = _ROOT / "agents" / "daemon_slayer"
_DATA = _ROOT / "data" / "daemon_slayer"
_OPERATIONS = _ROOT / "docs" / "OPERATIONS.md"
_RATIO_HEAD = "**`cdragon_ability_ratios.json` feeds the engine"

# sidecar stem -> (extractor, the DataSnapshot attributes that hold its payload)
_SIDECARS = {
    "wiki_stats": ("daemon_slayer_wiki_stats_extract", {"wiki_stats"}),
    "cdragon_spell_stats": ("daemon_slayer_cdragon_spell_extract", {"cdragon_spell_stats"}),
    "wiki_ability_stats": (
        "daemon_slayer_wiki_ability_extract",
        {"wiki_ability_stats", "_wiki_ability_record"},
    ),
}


def _parse(path: Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"))


def _accessors(attrs: set[str]) -> dict[str, str]:
    """Public DataSnapshot accessor -> the payload field it returns."""
    cls = next(
        n for n in _parse(_ENGINE / "data_loader.py").body
        if isinstance(n, ast.ClassDef) and n.name == "DataSnapshot"
    )
    out = {}
    for fn in cls.body:
        if not isinstance(fn, ast.FunctionDef) or fn.name.startswith("_") or fn.name == "load":
            continue
        nodes = list(ast.walk(fn))
        if not any(isinstance(n, ast.Attribute) and n.attr in attrs for n in nodes):
            continue
        fields = [
            n.args[0].value for n in nodes
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
            and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value != "spells"
        ]
        assert len(fields) == 1, (fn.name, fields)
        out[fn.name] = fields[0]
    return out


def _readers(names: set[str]) -> dict[str, set[str]]:
    """Attribute name -> the engine modules that use it, data_loader excluded."""
    out: dict[str, set[str]] = {n: set() for n in names}
    modules = [p for p in _ENGINE.glob("*.py") if p.name != "data_loader.py"]
    assert len(modules) > 1
    for path in modules:
        for node in ast.walk(_parse(path)):
            if isinstance(node, ast.Attribute) and node.attr in names:
                out[node.attr].add(path.name)
    return out


def _reader_modules(stem: str) -> set[str]:
    attrs = _SIDECARS[stem][1]
    modules = set().union(*_readers(set(_accessors(attrs)) | attrs).values())
    assert modules, stem
    return modules


def _consumed_by(extractor: str) -> str:
    rows = [
        ln for ln in _OPERATIONS.read_text(encoding="utf-8").splitlines()
        if ln.startswith(f"| `tools/{extractor}.py` |")
    ]
    assert len(rows) == 1, rows
    return rows[0].strip("| ").split(" | ")[-1]


def _docstring(extractor: str) -> str:
    return " ".join((ast.get_docstring(_parse(_ROOT / "tools" / f"{extractor}.py")) or "").split())


def _ratio_paragraph() -> str:
    paras = [p for p in _OPERATIONS.read_text(encoding="utf-8").split("\n\n") if p.startswith(_RATIO_HEAD)]
    assert len(paras) == 1
    return " ".join(paras[0].split())


@pytest.mark.parametrize("stem", sorted(_SIDECARS))
def test_table_names_exactly_the_modules_that_read_the_sidecar(stem: str) -> None:
    cell = _consumed_by(_SIDECARS[stem][0])
    assert set(re.findall(r"`(\w+\.py)`", cell)) == _reader_modules(stem)


@pytest.mark.parametrize("stem", sorted(_SIDECARS))
def test_table_names_exactly_the_accessor_fields_nothing_reads(stem: str) -> None:
    accessors = _accessors(_SIDECARS[stem][1])
    readers = _readers(set(accessors))
    unread = {field for name, field in accessors.items() if not readers[name]}
    clause = re.search(r"Accessor but no reader: ([^.]*)\.", _consumed_by(_SIDECARS[stem][0]))
    assert set(re.findall(r"`(\w+)`", clause.group(1) if clause else "")) == unread


@pytest.mark.parametrize("stem", sorted(_SIDECARS))
def test_extractor_docstring_names_the_modules_that_read_the_sidecar(stem: str) -> None:
    doc = _docstring(_SIDECARS[stem][0])
    clause = re.search(r"Read through ``DataSnapshot`` by ([^;]*);", doc)
    assert clause, stem
    assert set(re.findall(r"``(\w+\.py)``", clause.group(1))) == _reader_modules(stem)


def test_no_extractor_docstring_calls_a_read_sidecar_inert() -> None:
    extractors = [v[0] for v in _SIDECARS.values()] + ["daemon_slayer_cdragon_ratio_extract"]
    for extractor in extractors:
        assert not re.search(r"\bINERT\b|DATA-ONLY|No DS consumer|No consumer wires", _docstring(extractor)), extractor


def test_operations_calls_no_sidecar_unwired() -> None:
    assert not re.search(r"DATA-ONLY|no (engine )?consumer wired", _OPERATIONS.read_text(encoding="utf-8"))


def test_ratio_paragraph_states_the_live_stale_copy_default() -> None:
    default = inspect.signature(AbilitiesSnapshot.load).parameters["strict_cdragon_patch"].default
    stated = re.findall(r"`strict_cdragon_patch` defaults to `(\w+)`", _ratio_paragraph())
    assert stated == [str(default)]
    assert "default-OFF" not in _ratio_paragraph()


def test_ratio_paragraph_names_exactly_the_copied_forward_directories() -> None:
    sidecars = sorted(_DATA.glob("*/cdragon_ability_ratios.json"))
    assert sidecars
    stale = {
        p.parent.name for p in sidecars
        if json.loads(p.read_text(encoding="utf-8")).get("patch") != p.parent.name
    }
    clause = re.search(r"Directories still holding a copy: ([^.]*(?:\.\d+)*[^;]*);", _ratio_paragraph())
    assert clause
    assert set(re.findall(r"`(\d+\.\d+\.\d+)`", clause.group(1))) == stale


def test_static_cooldown_accessor_docstring_names_its_reader() -> None:
    doc = " ".join((inspect.getdoc(DataSnapshot.ability_static_cd) or "").split())
    readers = _readers({"ability_static_cd"})["ability_static_cd"]
    assert set(re.findall(r"``(\w+\.py)``", doc)) == readers
    assert "no-consumer" not in doc
