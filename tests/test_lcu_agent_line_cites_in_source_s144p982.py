"""S144-P-982 - source comments cite tools/lcu_agent.py by verb, not by line.

dashboard/routes_loadout.py carried two comment blocks that located the
`execute_command` branches of tools/lcu_agent.py by line ("set_augment_intent
at L988", "set_augment_intent L815-816 ... as of 2026-10-03"), and
tests/test_set_augment_intent_handler.py said "tools/lcu_agent.py:1179". The
file moved; every one of those cites was wrong (set_augment_intent is a
different line, and 1179 is inside another branch). A line cite into a
file that changes every cycle is debt the day it is written, so the cites
now name the verb, and this guard pins three things:

  1. no `L<digits>` / `lcu_agent.py:<digits>` cite remains in the two files;
  2. every verb the RM-296a comment block names is a real `name == "<verb>"`
     (or `name in (...)`) branch of `execute_command`, read from the AST;
  3. the cite regex fires on the old shapes (positive control).
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_ROUTES = REPO / "dashboard" / "routes_loadout.py"
_HANDLER_TEST = REPO / "tests" / "test_set_augment_intent_handler.py"
_AGENT = REPO / "tools" / "lcu_agent.py"

# `L988`, `L815-816`, `L932/L961`, and `lcu_agent.py:1179`.
_LINE_CITE = re.compile(r"(?<![A-Za-z0-9_])L\d{3,4}\b|lcu_agent\.py:\d+")

# Underscore words in the block's prose that are not verbs.
_PROSE_TOKENS = frozenset({"per_verb", "execute_command", "lcu_agent"})

_BLOCK_START = "# RM-296a: per-verb payload schema"
_BLOCK_END = '# Kinds (a "?" suffix'


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _agent_verbs() -> set[str]:
    """Every verb string `execute_command` compares `name` against."""
    tree = ast.parse(_read(_AGENT))
    fn = next(n for n in ast.walk(tree)
              if isinstance(n, ast.FunctionDef) and n.name == "execute_command")
    verbs: set[str] = set()
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Compare)
                and isinstance(node.left, ast.Name) and node.left.id == "name"):
            continue
        for comp in node.comparators:
            for leaf in ast.walk(comp):
                if isinstance(leaf, ast.Constant) and isinstance(leaf.value, str):
                    verbs.add(leaf.value)
    return verbs


def _block_verbs() -> list[str]:
    text = _read(_ROUTES)
    start = text.index(_BLOCK_START)
    end = text.index(_BLOCK_END)
    block = text[start:end]
    # A verb is `lobby.x`, `snake_case`, or the bare word `reroll`.
    cand = re.findall(r"\b(?:lobby\.[a-z_]+|[a-z]+(?:_[a-z]+)+|reroll)\b", block)
    return [v for v in cand if v not in _PROSE_TOKENS]


def test_no_line_cite_into_lcu_agent_remains() -> None:
    for path in (_ROUTES, _HANDLER_TEST):
        hits = [ln for ln in _read(path).splitlines() if _LINE_CITE.search(ln)]
        assert not hits, f"{path.name} cites lcu_agent.py by line: {hits}"


def test_rm296a_block_names_only_real_execute_command_verbs() -> None:
    verbs = _agent_verbs()
    assert {"set_augment_intent", "lock_pick", "lobby.kick_member"} <= verbs
    named = _block_verbs()
    missing = [v for v in named if v not in verbs]
    assert not missing, f"comment names verbs execute_command lacks: {missing}"
    assert "set_augment_intent" in named and "lobby.kick_member" in named
    assert len(set(named) & verbs) >= 20, "block lost its verb list"


def test_the_verb_block_covers_every_schema_verb() -> None:
    import dashboard.routes_loadout as rl

    named = set(_block_verbs())
    absent = sorted(v for v in rl._LCU_CMD_SCHEMA if v not in named)
    assert not absent, f"schema verbs missing from the RM-296a comment: {absent}"


def test_positive_control_cite_regex_fires_on_the_old_shapes() -> None:
    for old in ("set_augment_intent at L988", "set_augment_intent L815-816",
                "*_swap at L932/L961", "chain at tools/lcu_agent.py:1179"):
        assert _LINE_CITE.search(old), old
    for fine in ("set_augment_intent branch", "ports 8888", "ID L2",
                 "tools/lcu_agent.py execute_command"):
        assert not _LINE_CITE.search(fine), fine
