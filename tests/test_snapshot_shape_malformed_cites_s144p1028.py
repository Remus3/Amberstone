"""S144-P-1028: tests/rc2_l3/test_snapshot_shape_malformed_l3.py names its producers by symbol.

Slice 21 of the S144-P-998 series (position cites in test files).

The lane 8 cycle 35 regression test located the code it guards by bare
``name.py:NNN`` positions (``tools/lcu_agent._state_push_loop`` "wraps at :1611 and
catches at :1641", ``dashboard/_lcu_inprocess.py:168``, ``_state_builder.py:177`` and
so on, 15 in all). Measured against HEAD every one had drifted, and one claim had
gone stale outright: ``tools/lcu_agent.py:254`` was said to re-export
``_lookup_summoner_by_id`` with an unenforced ``sid: int``, but that zero-caller
re-export was deleted (RM-293(c), recorded in ``lcu/snapshot_shape.py``). Each cite
now names the symbol and the stale re-export claim reads as history.

This guard pins the repair:

  1. no ``name.ext:NNN``, bare ``:NNN`` or ``line N`` position cite in the file (a
     regex positive control proves the patterns still match the old shapes and still
     ignore ports);
  2. the replacement prose is present;
  3. every symbol the prose now names still resolves, read from the AST of the real
     source (never a text search a comment could satisfy);
  4. the re-export the prose calls deleted is still absent from tools/lcu_agent.py;
  5. the file is ASCII and LF and still parses.

Tier-1, read-only.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "tests" / "rc2_l3" / "test_snapshot_shape_malformed_l3.py"

_POSITION_CITE = re.compile(r"\b[\w./-]+\.(?:js|mjs|html|py|css|json|ps1):\d+")
# A bare ``(:660`` / `` :20-25`` / ``):24-177`` position (a cite glued to a
# closing paren was a blind spot of the older sibling patterns); a port is not one.
_BARE_CITE = re.compile(r"[\s()]:(?!(?:2999|8\d{3})\b)\d{2,4}(?:-\d+)?\b")
_LINE_CITE = re.compile(r"\bline[- ]\d+\b")

_REPLACEMENT_PROSE = (
    "``tools/lcu_agent._state_push_loop`` wraps its whole body in one try and "
    "catches in its outermost ``except`` (``[state loop err]``)",
    "(``_maybe_refresh_team_context``), last-match ingest "
    "(``_maybe_ingest_last_match``) and the Arena augment force-scan "
    "(``_maybe_force_augment_scan``)",
    "``dashboard/_lcu_inprocess.lcu_summary_inprocess`` calls ``shape_snapshot`` "
    "inside a guard",
    "(``_log_degrade`` in ``dashboard/_lcu_inprocess.py``)",
    "(``_log_inprocess_caller_degrade`` in ``dashboard/_state_builder.py``)",
    "read in ``_read_lcu_snapshot`` of ``dashboard/_state_builder.py``",
    "(``tools/lcu_agent.py`` ``lcu_request``, ``lcu/lcu_client.py`` "
    "``LcuClient._request``)",
    "`tools/lcu_agent.py` used to re-export it",
    "that zero-caller re-export was deleted (RM-293(c))",
)

# (file, qualname): a function, method or module-level name the prose names.
_SYMBOLS = (
    ("tools/lcu_agent.py", "_state_push_loop"),
    ("tools/lcu_agent.py", "_maybe_refresh_team_context"),
    ("tools/lcu_agent.py", "_maybe_ingest_last_match"),
    ("tools/lcu_agent.py", "_maybe_force_augment_scan"),
    ("tools/lcu_agent.py", "lcu_request"),
    ("tools/lcu_agent.py", "INTERVAL"),
    ("dashboard/_lcu_inprocess.py", "lcu_summary_inprocess"),
    ("dashboard/_lcu_inprocess.py", "_log_degrade"),
    ("dashboard/_state_builder.py", "_read_lcu_snapshot"),
    ("dashboard/_state_builder.py", "_log_inprocess_caller_degrade"),
    ("lcu/lcu_client.py", "LcuClient._request"),
    ("lcu/snapshot_shape.py", "shape_snapshot"),
    ("lcu/snapshot_shape.py", "_lookup_summoner_by_id"),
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
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        return any((a.asname or a.name).split(".")[0] == name for a in node.names)
    return False


def _resolves(rel: str, qualname: str, root: Path = ROOT) -> bool:
    tree = ast.parse((root / rel).read_text(encoding="utf-8"))
    body = tree.body
    *owners, leaf = qualname.split(".")
    for owner in owners:
        scope = [n for n in body if isinstance(n, ast.ClassDef) and n.name == owner]
        if not scope:
            return False
        body = scope[0].body
    return any(_binds(n, leaf) for n in body)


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
        "``tools/lcu_agent._state_push_loop`` wraps at :1611 and",
        "catches at :1641, so the ENTIRE ``/upload-lcu`` post at :1614 is skipped",
        "team-context (:1624), last-match ingest (:1631)",
        "(``_log_degrade``, ``dashboard/_lcu_inprocess.py:168``) and RM-405",
        "(``dashboard/_state_builder.py:177``), so the degrade",
        "``RC_LCU_INPROCESS == \"1\"`` (``_state_builder.py:173``) and landed DARK",
        "one (tools/lcu_agent.py:222, lcu/lcu_client.py:197).",
        "the segment (see the note):24-177 here",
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


def test_the_reexport_the_prose_calls_deleted_stays_deleted():
    """The prose says tools/lcu_agent.py used to re-export the helper (RM-293(c)).

    It must stay gone from the agent's namespace; a re-export that comes back
    means the history sentence is stale.
    """
    assert not _resolves("tools/lcu_agent.py", "_lookup_summoner_by_id")
    assert "_lookup_summoner_by_id" in _text(TARGET)


def test_symbol_resolver_rejects_a_missing_name():
    """Positive control: the resolver is not vacuously true."""
    assert _resolves("lcu/snapshot_shape.py", "shape_snapshot")
    assert _resolves("lcu/lcu_client.py", "LcuClient._request")
    assert _resolves("tools/lcu_agent.py", "INTERVAL")
    assert not _resolves("lcu/snapshot_shape.py", "no_such_fn")
    assert not _resolves("lcu/lcu_client.py", "_request")
    assert not _resolves("lcu/lcu_client.py", "NoSuchClass._request")
    assert not _resolves("dashboard/_lcu_inprocess.py", "lcu_summary_inprocess.inner")


def test_target_is_ascii_lf_and_parses():
    raw = TARGET.read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    ast.parse(raw.decode("ascii"))
