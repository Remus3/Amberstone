"""S144-D-642..645: DS prose that says nobody reads a value matches the code.

Four claims had gone stale: the percent damage-reduction accessor called itself
a forward marker after ``_passive_mitigation_overrides`` began reading it, the
per-spell CC registry was described as empty, the three DSP registries as
having no consumer, and the AA-empowerment amps as all placeholders after Fiora
E got a value. The facts here come from the AST of every tracked production
module and from the registries, so wiring a new reader turns the prose red.
"""
from __future__ import annotations

import ast
import functools
import re
from pathlib import Path

import pytest

from agents.daemon_slayer import _ability_amp_overrides, _per_spell_cc, server
from agents.daemon_slayer.data_loader import DataSnapshot
from agents.daemon_slayer.dps import compute_dps
from tests._repo_walk import relative_posix, repo_files

_ROOT = Path(__file__).resolve().parent.parent
_ENGINE = "agents/daemon_slayer"
_CONSUMER = f"{_ENGINE}/dsp_live_consumers.py"
_UNREAD = re.compile(
    r"FORWARD-MARKER: (?:no consumer|nothing) reads it|NOTHING consumes this|no production consumer at ship",
)

# module -> the accessor functions whose docstrings may carry an unread claim
_ACCESSOR_FILES = ("data_loader.py", "geometry.py", "missile.py", "ability_hps.py")
# route -> (consumer function, registry module it reads, or None)
_DSP_ROUTES = {
    "/summoner-fight-adj": ("summoner_fight_adjustments", "summoners"),
    "/enemy-rune-threat": ("enemy_rune_threat", "enemy_runes"),
    "/ally-protected-ehp": ("ally_protected_ehp", None),
}


def _source(rel: str) -> str:
    return (_ROOT / rel).read_text(encoding="utf-8-sig")


def _prose(rel: str) -> str:
    """The file as one line of words: comment marks and line breaks dropped."""
    return " ".join(re.sub(r"(?m)^\s*#", " ", _source(rel)).split())


def _module_doc(rel: str) -> str:
    return " ".join((ast.get_docstring(ast.parse(_source(rel))) or "").split())


def _is_production(rel: str) -> bool:
    return rel.endswith(".py") and not (rel.startswith(("tools/", "ops/audit/")) or "tests/" in rel)


@functools.cache
def _mentions() -> dict[str, dict[str, set[str]]]:
    """Production file -> {"read": names its code reads, "import": modules it imports}."""
    out: dict[str, dict[str, set[str]]] = {}
    for path in repo_files():
        rel = relative_posix(path)
        if not _is_production(rel):
            continue
        reads: set[str] = set()
        imports: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if isinstance(node, ast.Attribute):
                reads.add(node.attr)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
                reads.add(node.id)
            elif isinstance(node, ast.ImportFrom):
                imports |= {(node.module or "").rpartition(".")[2], *(a.name for a in node.names)}
            elif isinstance(node, ast.Import):
                imports |= {a.name.rpartition(".")[2] for a in node.names}
        out[rel] = {"read": reads, "import": imports}
    assert len(out) > 100, "the repo walk found almost no production code"
    return out


def _readers(name: str) -> set[str]:
    return {rel for rel, seen in _mentions().items() if name in seen["read"]}


def _importers(module: str) -> set[str]:
    return {rel for rel, seen in _mentions().items() if module in seen["import"]}


def _functions(rel: str) -> dict[str, str]:
    return {
        node.name: " ".join((ast.get_docstring(node) or "").split())
        for node in ast.walk(ast.parse(_source(rel)))
        if isinstance(node, ast.FunctionDef)
    }


_UNREAD_CLAIMS = [
    (name, file)
    for file in _ACCESSOR_FILES
    for name, doc in _functions(f"{_ENGINE}/{file}").items()
    if _UNREAD.search(doc)
]


def test_the_unread_claim_scan_is_not_vacuous() -> None:
    assert {file for _name, file in _UNREAD_CLAIMS} == set(_ACCESSOR_FILES)


@pytest.mark.parametrize(("name", "file"), _UNREAD_CLAIMS)
def test_an_accessor_that_says_it_is_unread_is_unread(name: str, file: str) -> None:
    assert _readers(name) == set(), f"{file}: {name} says nothing reads it"


def test_damage_reduction_accessor_names_its_reader() -> None:
    readers = _readers("spell_damage_reduction_pct")
    doc = _functions(f"{_ENGINE}/data_loader.py")["spell_damage_reduction_pct"]
    assert readers == {f"{_ENGINE}/_passive_mitigation_overrides.py"}
    assert "Read by ``_passive_mitigation_overrides.py``" in doc
    assert "forward" not in doc.lower()


def test_cc_registry_prose_names_every_outside_reader() -> None:
    rel = f"{_ENGINE}/_per_spell_cc.py"
    assert _per_spell_cc._PER_SPELL_CC_DURATIONS  # noqa: SLF001 - the registry is not empty
    lead = "Outside ability_dps the registry is read by "
    clause = re.findall(re.escape(lead) + r"((?:[\w/]+\.py(?:, | and )?)+)", _prose(rel))
    assert len(clause) == 1
    readers = _readers("_PER_SPELL_CC_DURATIONS") - {rel, f"{_ENGINE}/ability_dps.py"}
    assert set(re.findall(r"[\w/]+\.py", clause[0])) == readers


@pytest.mark.parametrize("file", ["_per_spell_cc.py", "ability_dps.py"])
def test_no_prose_calls_the_cc_registry_empty_or_its_consumer_future(file: str) -> None:
    stale = re.findall(
        r"registry is empty|empty at 1\.29\.0|consumption is STILL FUTURE|future EHP(?:-vs-CC blended|-side| consumer| scorer)|module-level TODO",
        _prose(f"{_ENGINE}/{file}"),
    )
    assert stale == []


def test_ehp_reads_its_own_copy_of_the_tenacity_multiplier() -> None:
    read = 'resolved.stats.get("aram_tenacity_mult", 1.0)'
    assert read in _source(f"{_ENGINE}/ehp.py")
    assert _readers("aram_tenacity_mult") == {f"{_ENGINE}/ability_dps.py", f"{_ENGINE}/ehp.py"}
    assert "ability_dps" not in _mentions()[f"{_ENGINE}/ehp.py"]["import"]


@pytest.mark.parametrize("route", _DSP_ROUTES)
def test_dsp_route_is_the_only_caller_and_no_client_posts_to_it(route: str) -> None:
    function, registry = _DSP_ROUTES[route]
    assert route in server._POST_ROUTES  # noqa: SLF001 - the route table is the fact under test
    assert _readers(function) == {f"{_ENGINE}/server.py"}
    assert f"``{route}``" in _module_doc(_CONSUMER)
    if registry is not None:
        assert _importers(registry) == {_CONSUMER}
        doc = _module_doc(f"{_ENGINE}/{registry}.py")
        assert f"only ``dsp_live_consumers.py`` reads this module, and the ``{route}`` route serves it" in doc
    clients = [
        relative_posix(path)
        for path in repo_files(patterns=("*.py", "*.js", "*.mjs"))
        if not relative_posix(path).startswith((f"{_ENGINE}/", "tests/", "tools/"))
        and "/tests/" not in relative_posix(path)
        and route in path.read_text(encoding="utf-8-sig", errors="replace")
    ]
    assert clients == []


@pytest.mark.parametrize("file", ["summoners.py", "enemy_runes.py", "dsp_live_consumers.py"])
def test_no_dsp_prose_says_a_consumer_is_still_missing(file: str) -> None:
    stale = re.findall(
        r"nothing wires this|when a consumer is wired|until a consumer reads|until a live surface|future coach",
        _prose(f"{_ENGINE}/{file}"),
    )
    assert stale == []


def test_fiora_e_is_the_one_live_aa_empowerment() -> None:
    entries = _ability_amp_overrides._ABILITY_AMP_OVERRIDES  # noqa: SLF001 - registry under test
    aa_rows = {key: entry.amp_per_rank for key, entry in entries.items() if entry.base == "aa"}
    assert len(aa_rows) == 5
    assert {key[:2] for key, amp in aa_rows.items() if any(amp)} == {("Fiora", "E")}
    snapshot = DataSnapshot.load()

    def weighted(flag: bool) -> float:
        return compute_dps(snapshot, "Fiora", 11, [], apply_ability_amps=flag).weighted_dps

    assert weighted(True) > weighted(False)


@pytest.mark.parametrize("file", ["dps.py", "_ability_amp_overrides.py"])
def test_aa_empowerment_prose_names_the_live_entry(file: str) -> None:
    prose = _prose(f"{_ENGINE}/{file}")
    assert "Only Fiora E carries a real value" in prose
    assert "never read because" not in prose
    assert "until Phase D authors" not in prose
    assert "Phase D authors the real per-champ value" not in prose
