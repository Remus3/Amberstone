"""S144-P-1254 - ops/lane_worktrees.example.json declares exactly the keys the launcher reads.

``ops/lane_worktrees.json`` is gitignored and per-host; the tracked
``ops/lane_worktrees.example.json`` is the only place an operator learns what it holds.
``tests/test_lane_worktree_base_v13.py`` pins the resolution order and that the template's
``base`` is empty, but nothing tied the template's KEY SET to the reader, and its ``_doc`` did
not say what happens to a file that is not valid JSON or not an object.

Measured 2026-12-16 on lane/repo: ``ops/loop/lane_launcher.py`` is the one tracked code file
that builds the live path (``WORKTREE_CONFIG``); ``resolve_worktree_base`` binds the parsed
file to ``doc`` once and reads one key, ``doc.get("base")``, after an ``isinstance(doc,
dict)`` check; an unreadable or invalid file (OSError / ValueError) or a non-object reads as
an empty ``base``. ``tools/build_portable.py`` names the live path only in its packaging deny
list and never reads it. The template shipped ``_doc`` plus ``base``, so key sets agreed; the
``_doc`` now also says a missing, unreadable or non-object file counts as absent and names
this guard.

Rules pinned: template keys minus ``_doc`` == read keys (both directions); ``base`` ships as
the empty string, so the template copied verbatim is inert (the resolver falls through to its
fallback, with a filled-in positive control); ``_doc`` names the live path, the reader, the env
override, both fallbacks in resolution order, the drive-root refusal and the counts-as-absent
rule; the only tracked code files naming the live file name are the reader and the packaging
deny list.

Census rule: in ``ops/loop/lane_launcher.py`` every load of ``WORKTREE_CONFIG`` sits inside a
``json.loads(...)`` call whose result is bound to ``doc``; every use of ``doc`` is either a
``doc.get(<str constant>, ...)`` read or the first argument of an ``isinstance`` call. Any other
use (a subscript, another attribute, a non-constant key, a re-binding, a second binding
elsewhere) is UNRESOLVED and fails. Named blind spots (none in the tree, measured 2026-12-16):
a reader in a file type the code scan does not list, and a key read through ``getattr``.
"""

from __future__ import annotations

import ast
import json
import shutil

import pytest

from ops.loop import lane_launcher
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_EXAMPLE = "ops/lane_worktrees.example.json"
_LIVE = "ops/lane_worktrees.json"
_MODULE = "ops/loop/lane_launcher.py"
_META = frozenset({"_doc"})
_EXPECTED_KEYS = frozenset({"base"})

# Tracked code files allowed to name the live file, and why. Anything else that names it is a
# new reader (or writer) this guard has not classified.
_NAMERS = {
    "ops/loop/lane_launcher.py": "reader (WORKTREE_CONFIG, resolve_worktree_base)",
    "tools/build_portable.py": "packaging deny list only, never reads it",
}
_CODE_SUFFIXES = ("*.py", "*.ps1", "*.psm1", "*.sh", "*.bat", "*.cmd", "*.js", "*.mjs",
                  "*.cjs", "*.ts", "*.toml", "*.yml", "*.yaml", "*.json")


def scan_reads(src: str):
    """Return (keys, unresolved, bindings) for the worktree-config reads in ``src``.

    keys: constant keys read as ``doc.get("<key>", ...)``. unresolved: (lineno, text) for every
    use of ``doc`` or ``WORKTREE_CONFIG`` the census rule does not allow. bindings: how many
    times ``doc`` is bound from a ``json.loads`` over ``WORKTREE_CONFIG``.
    """
    tree = ast.parse(src)
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node

    def parent(node):
        return parents.get(id(node))

    keys: set[str] = set()
    unresolved: list[tuple[int, str]] = []
    bindings = 0
    for node in ast.walk(tree):
        if not isinstance(node, ast.Name):
            continue
        if node.id == "WORKTREE_CONFIG" and isinstance(node.ctx, ast.Load):
            loads = parent(node)
            while loads is not None and not (
                isinstance(loads, ast.Call) and isinstance(loads.func, ast.Attribute)
                and loads.func.attr == "loads"
                and isinstance(loads.func.value, ast.Name) and loads.func.value.id == "json"
            ):
                if isinstance(loads, (ast.stmt, ast.FunctionDef)):
                    loads = None
                    break
                loads = parent(loads)
            stmt = parent(loads) if loads is not None else None
            if (isinstance(stmt, ast.Assign) and len(stmt.targets) == 1
                    and isinstance(stmt.targets[0], ast.Name) and stmt.targets[0].id == "doc"):
                bindings += 1
            else:
                unresolved.append((node.lineno, ast.unparse(parent(node) or node)))
        elif node.id == "doc":
            up = parent(node)
            if isinstance(node.ctx, ast.Store):
                stmt = up
                if not (isinstance(stmt, ast.Assign) and "WORKTREE_CONFIG" in ast.unparse(stmt.value)
                        and "json.loads" in ast.unparse(stmt.value)):
                    unresolved.append((node.lineno, ast.unparse(stmt)))
                continue
            call = parent(up) if isinstance(up, ast.Attribute) else None
            if (isinstance(up, ast.Attribute) and up.attr == "get" and isinstance(call, ast.Call)
                    and call.func is up and call.args
                    and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)):
                keys.add(call.args[0].value)
            elif (isinstance(up, ast.Call) and isinstance(up.func, ast.Name)
                  and up.func.id == "isinstance" and up.args and up.args[0] is node):
                pass
            else:
                unresolved.append((node.lineno, ast.unparse(up or node)))
    return keys, unresolved, bindings


def _template() -> dict:
    return json.loads((REPO_ROOT / _EXAMPLE).read_text(encoding="ascii"))


def _module_src() -> str:
    return (REPO_ROOT / _MODULE).read_text(encoding="utf-8")


def test_census_is_clean_and_reads_base_only():
    keys, unresolved, bindings = scan_reads(_module_src())
    assert unresolved == [], f"unclassified worktree-config use in {_MODULE}: {unresolved}"
    assert bindings == 1, f"expected one doc binding from WORKTREE_CONFIG, got {bindings}"
    assert keys == _EXPECTED_KEYS


def test_template_keys_equal_read_keys_both_ways():
    keys, _, _ = scan_reads(_module_src())
    template = _template()
    shipped = set(template) - _META
    assert shipped - keys == set(), f"template key nothing reads: {sorted(shipped - keys)}"
    assert keys - shipped == set(), f"read key the template does not ship: {sorted(keys - shipped)}"
    assert set(template) & _META == _META, "template lost its _doc"


def test_base_ships_empty_string():
    assert _template()["base"] == ""


def test_template_copied_verbatim_is_inert(tmp_path):
    cfg = tmp_path / "lane_worktrees.json"
    shutil.copyfile(REPO_ROOT / _EXAMPLE, cfg)
    nested = tmp_path / "x" / "repo"
    env = {"FLEET_SIDECAR_ROOT": ""}
    got = lane_launcher.resolve_worktree_base(env=env, config=cfg, repo_root=nested)
    assert got == nested.parent / "rc-worktrees"
    # Positive control: the same template with base filled in is what the resolver returns.
    filled = dict(_template(), base=str(tmp_path / "chosen"))
    cfg.write_text(json.dumps(filled), encoding="ascii")
    got = lane_launcher.resolve_worktree_base(env=env, config=cfg, repo_root=nested)
    assert got == tmp_path / "chosen"


@pytest.mark.parametrize("body", ["[]", "\"x\"", "{not json", "null"])
def test_non_object_or_invalid_file_counts_as_absent(tmp_path, body):
    cfg = tmp_path / "lane_worktrees.json"
    cfg.write_text(body, encoding="ascii")
    nested = tmp_path / "x" / "repo"
    got = lane_launcher.resolve_worktree_base(
        env={"FLEET_SIDECAR_ROOT": ""}, config=cfg, repo_root=nested)
    assert got == nested.parent / "rc-worktrees"


def test_doc_names_path_reader_order_and_absent_rule():
    doc = _template()["_doc"]
    for needle in (_LIVE, _MODULE, "RC_LANE_WORKTREE_BASE", "RC/Worktree",
                   "<repo parent>/rc-worktrees", "drive root", "unreadable", "non-object",
                   "non-string base",
                   "tests/test_lane_worktrees_example_keys_s144p1254.py"):
        assert needle in doc, f"_doc does not name {needle!r}"
    order = [doc.index(t) for t in ("RC_LANE_WORKTREE_BASE", "RC/Worktree", "rc-worktrees")]
    assert order == sorted(order), "_doc states the fallbacks out of resolution order"
    assert doc.isascii()


def test_only_known_code_files_name_the_live_file():
    files = repo_files(REPO_ROOT, _CODE_SUFFIXES)
    rels = {relative_posix(p) for p in files}
    assert len(rels) > 500 and _MODULE in rels, "code walk looks vacuous"
    namers = set()
    for path in files:
        rel = relative_posix(path)
        if rel.startswith("tests/") or rel == _EXAMPLE:
            continue
        if "lane_worktrees.json" in path.read_text(encoding="utf-8", errors="replace"):
            namers.add(rel)
    assert namers == set(_NAMERS), f"unclassified code naming {_LIVE}: {sorted(namers ^ set(_NAMERS))}"


def test_example_is_tracked_and_live_file_ignored():
    ignored = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert _LIVE in [ln.strip() for ln in ignored]
    assert (REPO_ROOT / _EXAMPLE).is_file()


_GOOD = (
    "import json\n"
    "WORKTREE_CONFIG = 'p'\n"
    "def f(config=None):\n"
    "    doc = json.loads(open(config or WORKTREE_CONFIG).read())\n"
    "    return doc.get('base') if isinstance(doc, dict) else ''\n"
)


@pytest.mark.parametrize(("mutant", "want"), [
    (_GOOD.replace("doc.get('base')", "doc['base']"), "unresolved"),
    (_GOOD.replace("doc.get('base')", "doc.get(k)"), "unresolved"),
    (_GOOD.replace("doc.get('base')", "doc.keys()"), "unresolved"),
    (_GOOD.replace("doc.get('base')", "doc.get('base') or doc.get('other')"), "keys"),
    (_GOOD + "    alias = doc\n", "unresolved"),
    (_GOOD + "    doc = {}\n", "unresolved"),
    (_GOOD + "    raw = json.loads(open(WORKTREE_CONFIG).read())\n", "unresolved"),
    (_GOOD.replace("open(config or WORKTREE_CONFIG)", "open(config)"), "bindings"),
    (_GOOD + "    print(WORKTREE_CONFIG)\n", "unresolved"),
])
def test_scanner_mutants_are_caught(mutant, want):
    keys, unresolved, bindings = scan_reads(mutant)
    assert scan_reads(_GOOD) == ({"base"}, [], 1)
    if want == "unresolved":
        assert unresolved, mutant
    elif want == "keys":
        assert keys != {"base"}, mutant
    else:
        assert bindings != 1, mutant
