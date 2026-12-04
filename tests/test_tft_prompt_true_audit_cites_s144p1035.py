"""S144-P-1035: tests/test_tft_prompt_true_audit_s134.py names its producers by symbol.

Slice 23 of the S144-P-998 series (position cites in test files).

The s134 true-audit test's module docstring located the code it audits by bare
``name.py:NNN`` positions and ``(:469-475)`` style spans (``tft/tft_prompt.py:210`` /
``:469-475`` / ``:473`` / ``:319-357`` / ``:487-508`` / ``:318``, ``tft/tft_set.py:47`` /
``:63`` / ``:145`` / ``:180`` / ``:197``). Measured against HEAD every one had drifted
(``_traits`` now starts at 214, ``set_profile`` at 341, ``FALLBACK_SET`` is at 74,
``load_json_file`` at 349). Each cite now names the symbol, and the F5 line says that
``_stamp`` holds the size beside mtime_ns.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose now names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_tft_prompt_true_audit_s134.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position; a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "each site is named by symbol, so it survives an edit above it",
    "F1 `_traits` (tft/tft_prompt.py) looped",
    "raised TypeError out of `set_profile`, and `build_system_prompt` dropped",
    "F2 the degraded profile (`_no_data`, reached from `build_system_prompt`) was",
    "F3 a build failure was never cached in `set_profile`",
    "(`set_has_gods` / `meta_verified` / `pick_label`) swallowed the same",
    "F4 the `set_profile` cache key held the files' mtimes",
    "F5 the `set_profile` cache key held mtime_ns only (`_stamp` now adds the",
    "tft/tft_set.py FALLBACK_SET, meta_dir, resolve_set, load_json_file,",
    "meta_verified, pick_label, _traits, _no_data, _stamp, _CACHE,",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("tft/tft_prompt.py", "_traits"),
    ("tft/tft_prompt.py", "set_profile"),
    ("tft/tft_prompt.py", "build_system_prompt"),
    ("tft/tft_prompt.py", "set_has_gods"),
    ("tft/tft_prompt.py", "meta_verified"),
    ("tft/tft_prompt.py", "pick_label"),
    ("tft/tft_prompt.py", "_no_data"),
    ("tft/tft_prompt.py", "_stamp"),
    ("tft/tft_prompt.py", "_CACHE"),
    ("tft/tft_set.py", "FALLBACK_SET"),
    ("tft/tft_set.py", "meta_dir"),
    ("tft/tft_set.py", "resolve_set"),
    ("tft/tft_set.py", "load_json_file"),
    ("tft/tft_set.py", "comp_state"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)):
        return node.name == name
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    return False


def _body_of(rel: str, qualname: str, root: Path = ROOT):
    """Return (the node list that binds the leaf, the leaf name) or (None, leaf)."""
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return None, leaf
        body = scope[0].body
    return body, leaf


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    body, leaf = _body_of(rel, qualname, root)
    return body is not None and any(_binds(n, leaf) for n in body)


def _flat(text: str) -> str:
    """Fold whitespace so prose may wrap across docstring lines."""
    return re.sub(r"\s+", " ", text)


def _cites(text: str) -> list[str]:
    return (_POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
            + _LINE_CITE.findall(text))


def test_target_carries_no_position_cite():
    found = _cites(_text(TARGET))
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "F1 tft/tft_prompt.py:210 `for b in row.get(\"breakpoints\") or []` iterates a",
        "build_system_prompt (:469-475) dropped",
        "the degraded profile (:473) is built for tft_set.FALLBACK_SET (17) when",
        "a build failure is never cached (:319-357), so every coach call re-read",
        "meta_verified / pick_label, :487-508) swallowed the same",
        "the cache key (:318) holds the files' mtimes, so a transient read",
        "tft/tft_set.py:47 FALLBACK_SET, :63 meta_dir, :145 resolve_set, :180",
        "see the schedule at line 164 of the reader",
    ):
        assert _cites(old), old
    for fine in ("the :8889 relay", "whenever :2999 is down",
                 "real GETs to :8889/latest-lcu", "x.py::test", "02:54 to 20:44",
                 "INTERVAL = 1.0s", "a :8860 restart"):
        assert not _cites(fine), fine


def test_replacement_prose_present():
    flat = _flat(_text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if _flat(s) not in flat]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    bad = [(r, n) for r, n in _SYMBOLS if not _resolves(r, n)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_is_actually_named_by_the_target():
    """The table must not list a symbol the target does not name (no dead rows)."""
    text = _text(TARGET)
    unnamed = [n for _r, n in _SYMBOLS if n.rsplit(".", 1)[-1] not in text]
    assert not unnamed, f"table rows the target never names: {unnamed}"


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("tft/tft_prompt.py", "set_profile")
    assert _resolves("tft/tft_set.py", "FALLBACK_SET")
    assert not _resolves("tft/tft_prompt.py", "no_such_fn")
    assert not _resolves("tft/tft_prompt.py", "NoSuchClass.set_profile")
    assert not _resolves("tft/tft_set.py", "FALLBACK_SET.inner")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
