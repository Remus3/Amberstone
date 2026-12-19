"""tools/unresolved_token_scan.py no longer carries iter_vendored_json
(S144-P-1104).

A tree scan (every undecorated module-level def in production .py whose name
occurs once across every tracked text file) named
``tools/unresolved_token_scan.py`` ``iter_vendored_json``. It came in with
the tool itself (5bcc4b06c5, RM-108) and nothing ever called it: no .py /
.js / .ps1 / .json / .yml caller, no getattr string, no test.

Its docstring said it was "exposed separately from scan() on purpose" so the
provenance feed index could share one json.load pass. That consumer,
``tools/ds_feed_index.py``, came in with the same commit and never imported
this module: it walks only the top-level patch dirs of data/daemon_slayer
with ``glob("*.json")`` and hashes bodies, while this tool walks three roots
recursively. The body was a verbatim copy of the loop inside ``scan()``
minus the patch label, so the one live walk is ``scan()``.

The pin parses the module (no import), checks the def is gone while the live
surface stays, and that no tracked code file names it. Markdown is not
scanned: the ledger and backlog record removals by name on purpose.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

from tests._repo_walk import REPO_ROOT, tracked_relpaths

_THIS = Path(__file__).resolve().relative_to(REPO_ROOT).as_posix()
_MODULE = "tools/unresolved_token_scan.py"
_DEAD = ("iter_vendored_json",)
_LIVE = ("scan", "load_json", "normalize_feed_path", "value_at", "main")
_CODE_SUFFIXES = (".py", ".js", ".mjs", ".ps1", ".psm1", ".bat", ".cmd", ".json", ".yml", ".yaml", ".html", ".toml")


def _module_defs() -> set[str]:
    tree = ast.parse((REPO_ROOT / _MODULE).read_text(encoding="utf-8"))
    return {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}


def _token_hits(text: str) -> list[str]:
    return [n for n in _DEAD if n in text and re.search(rf"(?<![A-Za-z0-9_]){n}(?![A-Za-z0-9_])", text)]


def test_dead_function_is_not_defined():
    defs = _module_defs()
    assert not (set(_DEAD) & defs), sorted(set(_DEAD) & defs)


def test_the_live_surface_stays():
    defs = _module_defs()
    assert set(_LIVE) <= defs, sorted(set(_LIVE) - defs)


def test_no_tracked_code_names_the_dead_function():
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
    assert _token_hits("for p, d in uts.iter_vendored_json():") == ["iter_vendored_json"]
    assert _token_hits('getattr(uts, "iter_vendored_json")') == ["iter_vendored_json"]
    assert _token_hits("def iter_vendored_json(roots=None):") == ["iter_vendored_json"]
    assert _token_hits("uts.scan(roots)") == []
    assert _token_hits("iter_vendored_json_v2 = 1") == []
    assert _token_hits("my_iter_vendored_json()") == []
