"""coaches/_base_coach.py no longer carries fetch_game_data or make_ssl_ctx
(S144-P-1105, the S144-R-31 (b2) slice).

``fetch_game_data`` was a module-level reader of Riot's Live Client
``/liveclientdata/allgamedata`` on :2999. It came in with the initial
commit and was superseded when every coach moved to the cached instance
reader ``BaseCoach._fetch_game_data`` (one shared liveclient cache, no
per-coach :2999 call). ops/audit/P2_FINDINGS.md and the S144-R-31 research
filing both record it as having zero callers; a tree scan re-measured that:
the token occurs nowhere in a tracked .py / .js / .ps1 / .json / .yml /
.html file but its own def, and no getattr string names it.

``make_ssl_ctx`` (the verify-off context for Riot's self-signed :2999 cert)
had exactly one consumer, ``fetch_game_data``, so it went with it, and so
did the ``ssl`` and ``urllib.request`` imports nothing else in the module
used. The live :2999 readers build their own contexts (see
tests/test_tls_noverify_census_s144p313.py).

The pin parses the module (no import), checks both defs are gone while the
live surface stays, and that no tracked code file names either one. The
substring ``_fetch_game_data`` (the live instance reader) is a different
token and is not matched. Markdown is not scanned: the ledger, backlog and
audit files record removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "coaches/_base_coach.py"
_DEAD = ("fetch_game_data", "make_ssl_ctx")
_LIVE = ("load_json", "safe_write", "parse_fields", "read_api_key", "finite", "fmt_abilities", "BaseCoach")
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")


def _module_tree() -> ast.Module:
    return ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))


def _module_defs() -> set[str]:
    return {
        n.name
        for n in _module_tree().body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
    }


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_functions_are_not_defined():
    defs = _module_defs()
    assert not (set(_DEAD) & defs), sorted(set(_DEAD) & defs)


def test_the_live_surface_stays():
    defs = _module_defs()
    assert set(_LIVE) <= defs, sorted(set(_LIVE) - defs)


def test_the_orphaned_imports_are_gone():
    imported = set()
    for node in _module_tree().body:
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
    assert "json" in imported, "control: the module's live json import was not seen"
    assert not ({"ssl", "urllib.request"} & imported), sorted({"ssl", "urllib.request"} & imported)


def test_no_tracked_code_names_the_dead_functions():
    tracked = tracked_relpaths()
    assert tracked is not None, "git ls-files failed: no tracked-file list"
    code = [r for r in tracked if r.endswith(_CODE_SUFFIXES)]
    assert len(code) > 1000, "the tracked code walk returned almost nothing"
    offenders = []
    for rel in sorted(code):
        if rel == _THIS:
            continue
        try:
            data = (REPO_ROOT / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:4096]:
            continue
        offenders.extend(f"{rel}: {n}" for n in _token_hits(data.decode("utf-8", "replace")))
    assert not offenders, offenders


def test_token_scanner_controls():
    assert _token_hits("data = fetch_game_data(ctx)") == ["fetch_game_data"]
    assert _token_hits('getattr(bc, "make_ssl_ctx")()') == ["make_ssl_ctx"]
    assert _token_hits("def make_ssl_ctx() -> ssl.SSLContext:") == ["make_ssl_ctx"]
    assert _token_hits("gd = self._fetch_game_data()") == []
    assert _token_hits("fetch_game_data_v2 = 1") == []
    assert _token_hits("my_make_ssl_ctx()") == []
