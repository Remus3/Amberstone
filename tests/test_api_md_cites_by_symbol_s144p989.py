"""S144-P-989 - docs/API.md names the code it describes by symbol, not by line.

Two cites in docs/API.md had drifted (measured 2026-11-14 at lane/repo HEAD):

- "a JSON 404 (`mc/handler.py:85`)": line 85 of mc/handler.py is now the
  Content-Length header read in the request-size check; the JSON 404 the
  paragraph means is the last reply of `do_GET` (and of `do_POST`).
- "`interrupt` (`dashboard/_arm_confirm.py:78`)": line 78 is the middle of the
  module docstring; the tuple the sentence means is `GATED_ACTIONS`.

Both now name their symbol. This pins (a) docs/API.md carries no
`<file>.<ext>:<n>` cite at all, (b) the two replacement phrases are still in
the doc, (c) each named symbol still exists and still does what the paragraph
says (do_GET answers an unmatched path with a JSON 404 and has no static
branch; GATED_ACTIONS is exactly the three irreversible actions), (d) the
cite regex fires on the old spellings (positive control), and (e) the doc is
ASCII and LF.

docs/ARCHITECTURE.md is out of scope on purpose: its `file:line` rows sit
between the phasejournal markers that tools/gen_archmap.py regenerates and
`gen_archmap.py --check` guards, so they cannot drift unnoticed.
"""
from __future__ import annotations

import ast
import re

from tests._repo_walk import REPO_ROOT

DOC = "docs/API.md"

_LINE_CITE = re.compile(r"[\w./\\-]+\.(?:py|md|js|css|ps1|html|toml|ya?ml|json|txt):\d+")

# The replacement prose each repaired sentence must still carry.
PROSE = (
    "the final `self._send_json(404, ...)` of `do_GET`",
    "the `GATED_ACTIONS` tuple in `dashboard/_arm_confirm.py`",
)


def _read(rel: str) -> str:
    return (REPO_ROOT / rel).read_bytes().decode("utf-8")


def _func(tree: ast.AST, name: str) -> ast.FunctionDef:
    found = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"{name}: expected one definition, found {len(found)}"
    return found[0]


def _replies_404(fn: ast.FunctionDef) -> bool:
    for node in ast.walk(fn):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "_send_json" and node.args
                and isinstance(node.args[0], ast.Constant) and node.args[0].value == 404):
            return True
    return False


def test_api_md_cites_no_file_by_line():
    hits = _LINE_CITE.findall(_read(DOC))
    assert not hits, f"{DOC} cites by line again: {hits} - name the symbol (S144-P-989)"


def test_api_md_still_names_the_replacements():
    text = _read(DOC)
    for phrase in PROSE:
        assert phrase in text, f"{DOC} lost {phrase!r}"


def test_do_get_answers_an_unmatched_path_with_a_json_404_and_serves_no_files():
    tree = ast.parse(_read("mc/handler.py"))
    assert _replies_404(_func(tree, "do_GET"))
    # Code names only: the do_GET docstring mentions WEB_DIR as history.
    used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    used |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    used |= {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
             for a in n.names}
    for banned in ("WEB_DIR", "send_file", "SimpleHTTPRequestHandler"):
        assert banned not in used, f"mc/handler.py uses {banned}: the 'no page' claim is stale"


def test_gated_actions_is_exactly_the_three_irreversible_actions():
    tree = ast.parse(_read("dashboard/_arm_confirm.py"))
    values = [n.value for n in tree.body
              if isinstance(n, ast.Assign)
              and any(isinstance(t, ast.Name) and t.id == "GATED_ACTIONS" for t in n.targets)]
    assert len(values) == 1
    assert ast.literal_eval(values[0]) == ("fire_lane", "queue_intent", "interrupt")


def test_cite_regex_fires_on_the_old_spellings():
    old = "a JSON 404 (`mc/handler.py:85`) and `interrupt` (`dashboard/_arm_confirm.py:78`)"
    assert _LINE_CITE.findall(old) == ["mc/handler.py:85", "dashboard/_arm_confirm.py:78"]
    assert not _LINE_CITE.findall("the `GATED_ACTIONS` tuple in `dashboard/_arm_confirm.py`")


def test_api_md_is_ascii_and_lf():
    raw = (REPO_ROOT / DOC).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
