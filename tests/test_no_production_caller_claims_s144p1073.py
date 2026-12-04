"""S144-P-1073 - five "nothing in production calls this" claims in code prose are re-derived from the call graph.

Each of these statements sits in a docstring or comment of a production module and says a public method or
module has no production caller. Only tests/test_stale_prose_claims_s144p227.py re-derived such a claim (for two
"Unwired:" modules); these five were prose only, so wiring one would leave a false "NOTHING calls it" behind -
exactly the shape that sentence was added to prevent:

- ``core.riot_api_cache.RiotApiCache.purge_expired_ttl`` (docstring: "no PRODUCTION callers").
- ``core.riot_api_cache.RiotApiCache.stats`` (docstring: "No PRODUCTION callers"; the metrics route reads
  ``stats_fast``, never ``stats``).
- ``game_reader.poller`` ``read_champ_select`` (comment: "NO production callers today").
- ``core.data_retention.apply`` (docstring: "NOTHING calls it").
- ``core.vod_retention.apply`` (docstring: "NOTHING in RC calls apply()").

The probe reads the parsed syntax tree, so a comment, a docstring or a string literal naming the symbol is not a
caller. Test code (``tests/``, any ``/tests/`` directory, ``conftest.py``, ``test_*.py``) is not production.
Each claim is checked in BOTH directions: a caller that appears while the prose still says "none" fails, and prose
that was dropped while there is still no caller fails too (the claim is then silently gone).
"""
from __future__ import annotations

import ast
import functools

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files


def _is_test_code(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return (
        rel.startswith("tests/")
        or "/tests/" in rel
        or name == "conftest.py"
        or name.startswith("test_")
    )


def _attr_or_name_uses(tree: ast.AST, symbol: str) -> int:
    """Count ``x.symbol`` attribute uses and bare ``symbol`` name uses (a def is neither)."""
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr == symbol:
            n += 1
        elif isinstance(node, ast.Name) and node.id == symbol:
            n += 1
        elif isinstance(node, ast.ImportFrom):
            n += sum(1 for a in node.names if a.name == symbol)
    return n


def _imports_module(tree: ast.AST, dotted: str) -> bool:
    """True when the tree imports ``dotted`` (``import core.m``, ``from core.m import x``, ``from core import m``)."""
    pkg, _, leaf = dotted.rpartition(".")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import) and any(a.name == dotted for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module == dotted:
                return True
            if node.level == 0 and node.module == pkg and any(a.name == leaf for a in node.names):
                return True
    return False


@functools.lru_cache(maxsize=1)
def _trees() -> dict[str, ast.AST]:
    out: dict[str, ast.AST] = {}
    for p in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(p)
        try:
            out[rel] = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
    assert len(out) > 100, "the tracked-file walk returned almost nothing"
    return out


# (id, defining file, claim phrase that must stay in that file while there is no caller, probe kind, probe arg)
_CLAIMS = [
    ("purge_expired_ttl", "core/riot_api_cache.py", "no PRODUCTION callers", "symbol", "purge_expired_ttl"),
    ("riot_api_cache_stats", "core/riot_api_cache.py", "No PRODUCTION callers", "stats_on_cache_module", "stats"),
    ("read_champ_select", "game_reader/poller.py", "NO production callers today", "symbol", "read_champ_select"),
    ("data_retention_apply", "core/data_retention.py", "NOTHING calls it", "importers", "core.data_retention"),
    ("vod_retention_apply", "core/vod_retention.py", "NOTHING in RC calls apply()", "importers", "core.vod_retention"),
]


def _production_callers(trees: dict[str, ast.AST], defining: str, kind: str, arg: str) -> list[str]:
    hits = []
    for rel, tree in sorted(trees.items()):
        if _is_test_code(rel):
            continue
        if kind == "symbol":
            if _attr_or_name_uses(tree, arg):
                hits.append(rel)
        elif kind == "importers":
            if rel != defining and _imports_module(tree, arg):
                hits.append(rel)
        elif kind == "stats_on_cache_module":
            # ``.stats`` alone is a common method name (warm sessions, round stores); only a file that also
            # imports the cache module can be calling THIS one.
            if _imports_module(tree, "core.riot_api_cache") or rel == defining:
                if _attr_or_name_uses(tree, arg):
                    hits.append(rel)
    return hits


@pytest.mark.parametrize("cid,defining,phrase,kind,arg", _CLAIMS, ids=[c[0] for c in _CLAIMS])
def test_the_no_production_caller_claim_matches_the_call_graph(cid, defining, phrase, kind, arg):
    trees = _trees()
    assert defining in trees, f"{defining} is not in the walk"
    text = (REPO_ROOT / defining).read_text(encoding="utf-8")
    callers = _production_callers(trees, defining, kind, arg)
    claims_none = phrase in text
    if callers:
        assert not claims_none, f"{cid}: production callers {callers} exist but {defining} still says {phrase!r}"
    else:
        assert claims_none, f"{cid}: no production caller, but {defining} no longer says {phrase!r}"


def test_the_probe_detects_a_caller_in_a_synthetic_tree():
    """Positive control: each probe kind turns a real-looking caller into a hit, and ignores comments / strings."""
    caller = ast.parse("def f(c):\n    return c.purge_expired_ttl()\n")
    quiet = ast.parse('# c.purge_expired_ttl()\nS = "purge_expired_ttl"\ndef purge_expired_ttl():\n    pass\n')
    assert _attr_or_name_uses(caller, "purge_expired_ttl") == 1
    assert _attr_or_name_uses(quiet, "purge_expired_ttl") == 0
    assert _imports_module(ast.parse("import core.data_retention"), "core.data_retention")
    assert _imports_module(ast.parse("from core.data_retention import apply"), "core.data_retention")
    assert _imports_module(ast.parse("from core import data_retention"), "core.data_retention")
    assert not _imports_module(ast.parse("# import core.data_retention\nx = 'core.data_retention'"), "core.data_retention")
    trees = {
        "core/riot_api_cache.py": ast.parse("class C:\n    def stats(self): ...\n"),
        "dash/x.py": ast.parse("import core.riot_api_cache\ndef g(c):\n    return c.stats()\n"),
        "dash/warm.py": ast.parse("def h(w):\n    return w.stats()\n"),
        "tests/test_x.py": ast.parse("import core.riot_api_cache\nc.stats()\n"),
    }
    got = _production_callers(trees, "core/riot_api_cache.py", "stats_on_cache_module", "stats")
    assert got == ["dash/x.py"], got


def test_the_tests_do_call_the_symbols_so_an_empty_production_result_is_a_real_scan():
    """Positive control on the live tree: test code names ``purge_expired_ttl`` and ``read_champ_select``."""
    trees = _trees()
    for symbol in ("purge_expired_ttl", "read_champ_select"):
        assert any(_is_test_code(rel) and _attr_or_name_uses(t, symbol) for rel, t in trees.items()), symbol
