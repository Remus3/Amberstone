"""S144-P-1016: the wire-coercion test names its symbols, not a line snapshot.

Slice 13 of the S144-P-998 series (position cites in test files); it acts on the
S144-P-1014 candidate filing (tests/test_snapshot_normalizer_wire_coercion.py, 19 matches).

The module docstring, three docstrings and two comment blocks of
tests/test_snapshot_normalizer_wire_coercion.py located about twenty production sites by
``:NNN`` position (game_reader/snapshot_normalizer.py, game_reader/poller.py,
core/sr_aram_worker.py, app/_state_authority.py, coach_integration/_sr_prompt.py,
dashboard/_liveclient.py, core/district_fusion.py and a sibling test). Every position
had drifted. Each now names the symbol.

This guard pins the repair:

  1. no ``name.ext:NNN`` and no space- or paren-led ``:NNN`` position cite in the file
     (the ``:2999`` Live Client port is not a position; a regex positive control proves
     the patterns still match the old shapes and spare the port);
  2. the replacement prose is present;
  3. every named symbol still resolves, read from the AST of the real source (never a
     text search a comment could satisfy), with a positive control on the resolver; a
     dotted name must sit in that class body, ``Class.self.attr`` must be assigned in
     that class and ``Class.method.inner`` must be a function nested in that method;
  4. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "test_snapshot_normalizer_wire_coercion.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``:NNN`` after a space or paren; the Live Client port 2999 is a port, not a line.
_BARE_CITE = re.compile(r"[\s(]:(?!2999\b)\d{2,4}(?:-\d+)?\b")

_REPLACEMENT_PROSE = (
    "(the `my_gold` read in `_process_game`)",
    "`SrAramWorker._run` (core/sr_aram_worker.py)",
    "`StateAuthority.calc_win_pct` computes",
    "(the `cs_pm` read in coach_integration/_sr_prompt.py)",
    "Both enemy (`_dead_respawn_str`) and ally (`_ally_status_str`) respawn paths",
    "mirrors the `_Faulted` class in tests/test_silent_except_liveclient_subresource.py",
    "`_safe_kills` (nested in `_process_game`) and `_derive_map._kills` do",
    "(the `TurretKilled` branch of `liveclient_summary` in",
    "`_SIDE_BY_TOKEN` in core/district_fusion.py:",
)

_N = "game_reader/snapshot_normalizer.py"
_M = "_NormalizerMixin"
# (file, name): a module-level binding, ``Class.member`` for a method / field in that
# class body, ``Class.self.attr`` for an attribute a method assigns, or
# ``Class.method.inner`` for a function nested in that method.
_SYMBOLS = (
    (_N, "_coerce_num"),
    (_N, _M),
    (_N, f"{_M}._process_game"),
    (_N, f"{_M}._process_game._safe_kills"),
    (_N, f"{_M}.self._order_towers_down"),
    (_N, f"{_M}._derive_risk"),
    (_N, f"{_M}._derive_map"),
    (_N, f"{_M}._derive_map._kills"),
    (_N, f"{_M}._RESPAWN_BASE"),
    (_N, f"{_M}._respawn_secs"),
    (_N, f"{_M}._dead_respawn_str"),
    (_N, f"{_M}._ally_status_str"),
    (_N, f"{_M}._calc_objectives"),
    ("game_reader/poller.py", "RELAY_MAX_AGE_S"),
    ("game_reader/poller.py", "_PollerMixin.read_game"),
    ("core/sr_aram_worker.py", "SrAramWorker"),
    ("core/sr_aram_worker.py", "SrAramWorker._run"),
    ("app/_state_authority.py", "StateAuthority.calc_win_pct"),
    ("coach_integration/_sr_prompt.py", "_finite"),
    ("dashboard/_liveclient.py", "liveclient_summary"),
    ("core/district_fusion.py", "_SIDE_BY_TOKEN"),
    ("tests/test_silent_except_liveclient_subresource.py", "_Faulted"),
)

_FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)


def _text(path: Path) -> str:
    return path.read_bytes().decode("ascii")


def _binds(node: ast.AST, name: str) -> bool:
    if isinstance(node, (*_FUNCS, ast.ClassDef)) and node.name == name:
        return True
    if isinstance(node, ast.AnnAssign):
        return isinstance(node.target, ast.Name) and node.target.id == name
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any((a.asname or a.name) == name for a in node.names)
    return False


def _assigns_self_attr(cls: ast.ClassDef, attr: str) -> bool:
    for node in ast.walk(cls):
        targets = []
        if isinstance(node, ast.Assign):
            targets = node.targets
        elif isinstance(node, (ast.AnnAssign, ast.AugAssign)):
            targets = [node.target]
        for tgt in targets:
            for sub in ast.walk(tgt):
                if (isinstance(sub, ast.Attribute) and sub.attr == attr
                        and isinstance(sub.value, ast.Name) and sub.value.id == "self"):
                    return True
    return False


def _nests(method: ast.AST, inner: str) -> bool:
    return any(isinstance(n, _FUNCS) and n.name == inner and n is not method
               for n in ast.walk(method))


def _resolves(rel: str, name: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    parts = name.split(".")
    if len(parts) == 1:
        return any(_binds(n, name) for n in tree.body)
    owner = next((n for n in tree.body
                  if isinstance(n, ast.ClassDef) and n.name == parts[0]), None)
    if owner is None:
        return False
    if parts[1] == "self":
        return len(parts) == 3 and _assigns_self_attr(owner, parts[2])
    member = next((n for n in owner.body if _binds(n, parts[1])), None)
    if member is None:
        return False
    if len(parts) == 2:
        return True
    return len(parts) == 3 and isinstance(member, _FUNCS) and _nests(member, parts[2])


def test_target_carries_no_position_cite():
    text = _text(TARGET)
    found = _POSITION_CITE.findall(text) + _BARE_CITE.findall(text)
    assert not found, f"position cites came back in {TARGET.name}: {found}"


def test_position_cite_patterns_match_the_old_shapes():
    """Positive control: the patterns must catch every shape that was there."""
    for old in (
        "`_coerce_num` (snapshot_normalizer.py:90) exists because",
        "(`game_reader/poller.py:155`) calls `_process_game`",
        "(snapshot_normalizer.py:298) - and never",
        "(the cs_per_min division, :457)",
        "into `core/sr_aram_worker.py:204`, whose",
        "`app/_state_authority.py:79` computes",
        "reaches `_respawn_secs` (:779), whose",
        "Both enemy (:795) and ally (:810) respawn paths",
        "`_safe_kills` (:404) and `_derive_map._kills` (:735) do",
        "# creepScore - the division at :457",
        "(`dashboard/_liveclient.py:348-350`). The side token",
        "authoritative at `core/district_fusion.py:85`:",
    ):
        assert _POSITION_CITE.search(old) or _BARE_CITE.search(old), old
    for fine in ("a fresh direct :2999 read and a", "the `:2999` boundary",
                 "RELAY_MAX_AGE_S = 12s", "x.py::test", "02:54 to 20:44"):
        assert not _POSITION_CITE.search(fine), fine
        assert not _BARE_CITE.search(fine), fine


def test_replacement_prose_present():
    folded = re.sub(r"\s+", " ", _text(TARGET))
    missing = [s for s in _REPLACEMENT_PROSE if re.sub(r"\s+", " ", s) not in folded]
    assert not missing, f"replacement prose lost in {TARGET.name}: {missing}"


def test_every_named_symbol_resolves_in_its_file():
    assert len(_SYMBOLS) == 22
    bad = [s for s in _SYMBOLS if not _resolves(*s)]
    assert not bad, f"symbols the target names no longer resolve: {bad}"


def test_every_symbol_the_target_names_is_listed_here():
    """Backticked names in the target's prose must each be in the table above."""
    folded = re.sub(r"\s+", " ", _text(TARGET))
    listed = {s[1].split(".")[-1] for s in _SYMBOLS}
    for needle in ("_coerce_num", "_process_game", "read_game", "SrAramWorker",
                   "calc_win_pct", "_respawn_secs", "_dead_respawn_str",
                   "_ally_status_str", "_derive_risk", "_derive_map", "_safe_kills",
                   "_calc_objectives", "_SIDE_BY_TOKEN", "liveclient_summary",
                   "_Faulted", "RELAY_MAX_AGE_S", "_order_towers_down", "_RESPAWN_BASE"):
        assert needle in folded, needle
        assert needle in listed, needle


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves(_N, f"{_M}._respawn_secs")
    assert _resolves(_N, f"{_M}.self._order_towers_down")
    assert _resolves(_N, f"{_M}._process_game._safe_kills")
    assert not _resolves(_N, "_respawn_secs")  # a method is not module level
    assert not _resolves(_N, f"{_M}.no_such")
    assert not _resolves(_N, "NoSuch._process_game")
    assert not _resolves(_N, f"{_M}.self._no_such")
    assert not _resolves(_N, f"{_M}._process_game._no_such")
    assert not _resolves(_N, f"{_M}._respawn_secs._safe_kills")  # nested elsewhere
    assert not _resolves(_N, f"{_M}._RESPAWN_BASE._x")  # a field has no inner function
    assert not _resolves("core/district_fusion.py", "_NO_SUCH")
    assert not _resolves("game_reader/poller.py", "_PollerMixin.no_such")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
