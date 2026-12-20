"""S144-D-634..637: the ratio sidecar note and the :8861 MCP section match the code.

634: the note written into every ratio sidecar said the engine does not read it.
635: the docs ended the MCP token chain in a "dev fallback" that no longer exists
     and said one token covers a second MCP server that is gone.
636: "never writes the match DB" - opening it sets WAL and adds missing schema.
637: the reinstall command left the script path unquoted, so a checkout path
     with a space reached pythonw cut at the space.
"""
from __future__ import annotations

import ast
import inspect
import re
import sqlite3
from pathlib import Path

import pytest

from agents.daemon_slayer.abilities import AbilitiesSnapshot
from core.match_db import MatchDB
from tools import daemon_slayer_cdragon_ratio_extract as ratio_extract
from tools import ds_feed_index

_ROOT = Path(__file__).resolve().parent.parent
_SERVER = _ROOT / "tools" / "ds_matchdb_mcp_server.py"
_HEADING = "## Local DS + match-DB MCP (:8861)"


def _section() -> str:
    text = (_ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    assert text.count(f"\n{_HEADING}\n") == 1
    return text.split(f"\n{_HEADING}\n", 1)[1].split("\n## ", 1)[0]


def _flat(text: str) -> str:
    return " ".join(text.split())


def _server_doc() -> str:
    return ast.get_docstring(ast.parse(_SERVER.read_text(encoding="utf-8"))) or ""


def _token_chain_in_code() -> list[str]:
    """The sources `_resolve_token` tries, in source order."""
    tree = ast.parse(_SERVER.read_text(encoding="utf-8"))
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_resolve_token")
    found = []
    for node in ast.walk(fn):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("RC_"):
                found.append((node.lineno, node.col_offset, node.value))
            elif node.value.endswith("_token.txt"):
                found.append((node.lineno, node.col_offset, f"tools/{node.value}"))
        elif isinstance(node, ast.ImportFrom):
            found.append((node.lineno, node.col_offset, f"{node.module.replace('.', '/')}.py"))
    return [name for _, _, name in sorted(found)]


def test_sidecar_note_states_the_live_read_default() -> None:
    default = inspect.signature(AbilitiesSnapshot.load).parameters["prefer_cdragon_ratios"].default
    note = ratio_extract._GENERATED_NOTE
    assert re.findall(r"prefer_cdragon_ratios defaults to (\w+)", note) == [str(default)]
    assert not re.search(r"\binert\b|opts in|NOT an engine|keeps reading", note)


def test_drift_report_is_read_by_no_engine_module() -> None:
    modules = list((_ROOT / "agents" / "daemon_slayer").glob("*.py"))
    assert len(modules) > 1
    for path in modules:
        strings = [
            n.value for n in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
        ]
        assert not any("cdragon_ratio_drift" in s for s in strings), path.name


def test_a_note_change_never_moves_the_feed_index_hash() -> None:
    old = {"patch": "1.2.3", "generated_note": "old", "champions": {"Lux": {"Q": [1]}}}
    assert ds_feed_index.body_md5(old) == ds_feed_index.body_md5({**old, "generated_note": "new"})
    assert ds_feed_index.body_md5(old) != ds_feed_index.body_md5({**old, "champions": {}})


def test_token_chain_is_the_one_the_server_resolves() -> None:
    code = _token_chain_in_code()
    assert len(code) > 1
    clause = re.search(r"Token resolution chain: ([^;]*);", _flat(_section()))
    assert clause
    assert re.findall(r"`([^`]+)`", clause.group(1)) == code


@pytest.mark.parametrize("text", [_section, _server_doc], ids=["operations", "server-docstring"])
def test_no_dev_fallback_and_no_second_mcp_server(text) -> None:
    assert not re.search(r"dev fallback|both (local )?RC MCP servers", _flat(text()))


def test_docs_state_what_opening_the_match_db_writes(tmp_path: Path) -> None:
    db = tmp_path / "m.db"
    con = sqlite3.connect(db)
    con.execute("CREATE TABLE matches (id INTEGER PRIMARY KEY, mode TEXT)")
    con.execute("INSERT INTO matches (mode) VALUES ('SR')")
    con.commit()
    con.close()
    MatchDB(db)
    con = sqlite3.connect(db)
    cols = {r[1] for r in con.execute("PRAGMA table_info(matches)")}
    mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    rows = con.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
    con.close()
    assert ("game_id" in cols, mode, rows) == (True, "wal", 1)
    section = _flat(_section())
    assert "never writes the match DB" not in section
    assert "never writes a match row" in section
    assert "sets WAL mode and adds a missing `game_id` column or index" in section


def test_match_tools_call_no_writing_matchdb_method() -> None:
    tree = ast.parse(_SERVER.read_text(encoding="utf-8"))
    called = {
        n.func.attr for n in ast.walk(tree)
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
        and isinstance(n.func.value, ast.Name) and n.func.value.id == "db"
    }
    assert called
    for name in called:
        body = inspect.getsource(getattr(MatchDB, name))
        assert not re.search(r"\b(INSERT|UPDATE|DELETE|REPLACE|ALTER|CREATE|DROP)\b", body), name


def test_tool_list_matches_the_server() -> None:
    tree = ast.parse(_SERVER.read_text(encoding="utf-8"))
    funcs = next(
        n.value for n in tree.body
        if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "TOOL_FUNCS"
    )
    intro = _section().split("```", 1)[0]
    assert re.findall(r"`((?:ds|match)_\w+)`", intro) == [k.value for k in funcs.keys]


def test_reinstall_command_is_the_server_docstring_one_and_quotes_the_path() -> None:
    def command(text: str) -> str:
        found = re.findall(r"Register-ScheduledTask -TaskName[^\n]*`\n[^\n]*`\n[^\n]*", text)
        assert len(found) == 1
        return _flat(found[0])

    doc = command(_section())
    assert doc == command(_server_doc())
    assert "-Argument '\"<repo>\\tools\\start_ds_matchdb_mcp.py\"'" in doc
    assert "schtasks /Create" not in _section()
