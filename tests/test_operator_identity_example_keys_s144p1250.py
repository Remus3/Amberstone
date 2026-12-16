"""S144-P-1250 - config/operator_identity.example.json declares exactly the keys the code reads.

``config/operator_identity.json`` is gitignored and per-install; the tracked
``config/operator_identity.example.json`` is the only place an operator learns which keys the
identity readers take and what shape each one has. No test named the template.

Measured 2026-12-16 on lane/repo: two tracked modules join a path to
``operator_identity.json``. ``core/operator_identity.py`` reads three keys, each through
``_field(_blob(), "<key>", <types>)``: ``game_name`` (str), ``accounts`` (list or str) and
``platform`` (str); ``_field`` is the one place ``blob.get`` takes a variable key.
``tools/gated_y01_chain_report.py`` ``_platform`` reads ``platform`` alone, as
``blob.get("platform")``. The module reads three env overrides: ``RC_OPERATOR_GAME_NAME``,
``RC_OPERATOR_ACCOUNTS`` and ``RC_RIOT_PLATFORM``. The template shipped the three keys, but its
``_doc`` named only the first two env vars (``RC_RIOT_PLATFORM`` took precedence unannounced)
and said nothing about any key: not that ``accounts`` takes ``Name#TAG`` strings, not that
``platform`` is the match-id platform prefix and never the regional route.

Rules pinned: read keys == template keys (both directions; ``_doc`` is the one metadata key);
each template value has a type its reader accepts; the template copied verbatim reads as an
unconfigured install (placeholder name, no accounts, default platform); ``_doc`` names the
live path, both readers, every key, every env override and the ``Name#TAG`` form.

Census scope: the two reader modules for reads; tracked ``*.py`` outside ``tests/``
(``tests/_repo_walk``) for path construction. A read is ``_field(_blob(), "<str>", (<types>))``
or ``blob.get("<str>")``; inside ``def _field`` the forwarding ``blob.get(<param>)`` is the one
variable-key read allowed. Any other use of ``blob`` beyond binding it or passing it whole (a
subscript, another attribute, a non-constant key) and any ``_blob()`` call that is not the
first argument of ``_field`` is UNRESOLVED and fails the census. Named blind spots (none in the
tree, measured 2026-12-16): a re-binding (``b = blob``), a reader that builds the path another
way (one string, ``os.path.join``) and a key read through ``getattr``.
"""

from __future__ import annotations

import ast
import json
import re

import pytest

from core import operator_identity as oi
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_EXAMPLE = "config/operator_identity.example.json"
_LIVE = "config/operator_identity.json"
_MODULE = "core/operator_identity.py"
_TOOL = "tools/gated_y01_chain_report.py"
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_META = frozenset({"_doc"})
_TYPE_NAMES = {"str": str, "list": list, "dict": dict, "int": int, "float": float, "bool": bool}

# Measured 2026-12-16.
_EXPECTED_MODULE_KEYS = {"game_name": (str,), "accounts": (list, str), "platform": (str,)}
_EXPECTED_TOOL_KEYS = {"platform": None}
_EXPECTED_ENV = frozenset({"RC_OPERATOR_GAME_NAME", "RC_OPERATOR_ACCOUNTS", "RC_RIOT_PLATFORM"})


def _parents(tree: ast.AST) -> dict[int, ast.AST]:
    out: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            out[id(child)] = node
    return out


def _enclosing_def(node: ast.AST, parents: dict[int, ast.AST]) -> str | None:
    cur = parents.get(id(node))
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur.name
        cur = parents.get(id(cur))
    return None


def _types_of(node: ast.AST):
    if not isinstance(node, ast.Tuple) or not node.elts:
        return None
    out = []
    for elt in node.elts:
        if not (isinstance(elt, ast.Name) and elt.id in _TYPE_NAMES):
            return None
        out.append(_TYPE_NAMES[elt.id])
    return tuple(out)


def scan_reads(src: str):
    """Return (keys, unresolved) for the identity-config reads in one module's source.

    keys: dict of constant key -> accepted types tuple (``_field`` reads) or None
    (``blob.get`` reads); unresolved: list of (lineno, text) for every read the census
    cannot resolve.
    """
    tree = ast.parse(src)
    parents = _parents(tree)
    keys: dict[str, tuple | None] = {}
    unresolved: list[tuple[int, str]] = []
    field_param_key: str | None = None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_field" \
                and len(node.args.args) >= 2:
            field_param_key = node.args.args[1].arg
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            if node.func.id == "_field":
                args = node.args
                types = _types_of(args[2]) if len(args) == 3 else None
                if len(args) == 3 and isinstance(args[0], ast.Call) \
                        and isinstance(args[0].func, ast.Name) and args[0].func.id == "_blob" \
                        and isinstance(args[1], ast.Constant) and isinstance(args[1].value, str) \
                        and types is not None:
                    keys[args[1].value] = types
                else:
                    unresolved.append((node.lineno, "_field(...) not (_blob(), str, types)"))
            elif node.func.id == "_blob":
                parent = parents.get(id(node))
                if not (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name)
                        and parent.func.id == "_field" and parent.args
                        and parent.args[0] is node):
                    unresolved.append((node.lineno, "_blob() outside _field"))
        if not (isinstance(node, ast.Name) and node.id == "blob"):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            call = parents.get(id(parent))
            is_get = parent.attr == "get" and isinstance(call, ast.Call) and call.func is parent \
                and call.args
            if is_get and isinstance(call.args[0], ast.Constant) \
                    and isinstance(call.args[0].value, str):
                keys.setdefault(call.args[0].value, None)
            elif is_get and isinstance(call.args[0], ast.Name) \
                    and call.args[0].id == field_param_key \
                    and _enclosing_def(node, parents) == "_field":
                pass  # the one forwarding read; its key is the _field call's constant
            else:
                unresolved.append((node.lineno, f"blob.{parent.attr}"))
        elif isinstance(parent, ast.Subscript) and parent.value is node:
            unresolved.append((node.lineno, "blob[...]"))
    return keys, unresolved


def scan_env(src: str):
    """Return (names, unresolved) for os.environ / os.getenv reads in one module's source."""
    names: set[str] = set()
    unresolved: list[tuple[int, str]] = []
    tree = ast.parse(src)
    parents = _parents(tree)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Attribute):
            continue
        if not (isinstance(node.value, ast.Name) and node.value.id == "os"):
            continue
        if node.attr not in ("environ", "getenv"):
            continue
        parent = parents.get(id(node))
        if node.attr == "environ" and isinstance(parent, ast.Attribute) and parent.attr == "get":
            call = parents.get(id(parent))
        elif node.attr == "getenv":
            call = parent
        else:
            unresolved.append((node.lineno, f"os.{node.attr}"))
            continue
        if isinstance(call, ast.Call) and call.args and isinstance(call.args[0], ast.Constant) \
                and isinstance(call.args[0].value, str):
            names.add(call.args[0].value)
        else:
            unresolved.append((node.lineno, f"os.{node.attr} non-constant"))
    return names, unresolved


def path_readers() -> set[str]:
    """Tracked non-test modules that join a path to the constant 'operator_identity.json'."""
    out: set[str] = set()
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        src = path.read_bytes().decode("utf-8")
        if "operator_identity.json" not in src:
            continue
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) \
                    and isinstance(node.right, ast.Constant) \
                    and node.right.value == "operator_identity.json":
                out.add(rel)
    return out


def _src(rel: str) -> str:
    return (REPO_ROOT / rel).read_bytes().decode("utf-8")


def _template() -> dict:
    return json.loads((REPO_ROOT / _EXAMPLE).read_bytes().decode("utf-8"))


@pytest.fixture(scope="module")
def census():
    out = {}
    for rel in (_MODULE, _TOOL):
        keys, unresolved = scan_reads(_src(rel))
        assert keys, f"census read no keys in {rel} - the scanner went blind"
        out[rel] = (keys, unresolved)
    return out


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    path = tmp_path / "operator_identity.json"
    monkeypatch.setattr(oi, "_CONFIG", path)
    for name in _EXPECTED_ENV:
        monkeypatch.delenv(name, raising=False)
    oi._WARNED.clear()
    yield path
    oi._WARNED.clear()


def test_census_resolves_every_read(census):
    for rel, (_keys, unresolved) in census.items():
        assert unresolved == [], f"{rel}: config uses the census cannot resolve: {unresolved}"


def test_measured_read_keys(census):
    assert census[_MODULE][0] == _EXPECTED_MODULE_KEYS
    assert census[_TOOL][0] == _EXPECTED_TOOL_KEYS


def test_the_readers_are_the_two_measured_modules():
    assert path_readers() == {_MODULE, _TOOL}


def test_template_keys_equal_read_keys(census):
    read = set(census[_MODULE][0]) | set(census[_TOOL][0])
    shipped = set(_template()) - _META
    assert shipped - read == set(), "template ships a key nothing reads"
    assert read - shipped == set(), "a read key is missing from the template"


def test_only_metadata_key_is_doc():
    tpl = _template()
    assert {k for k in tpl if k.startswith("_")} == set(_META)
    for key in set(tpl) - _META:
        assert _KEY_RE.match(key), key


def test_template_value_shapes_are_accepted_by_the_reader(census):
    tpl = _template()
    for key, types in census[_MODULE][0].items():
        assert isinstance(tpl[key], types), (key, type(tpl[key]).__name__)
        assert not isinstance(tpl[key], bool), key


def test_env_overrides_measured():
    names, unresolved = scan_env(_src(_MODULE))
    assert unresolved == []
    assert names == _EXPECTED_ENV


def test_template_copied_verbatim_reads_unconfigured(isolated):
    isolated.write_bytes((REPO_ROOT / _EXAMPLE).read_bytes())
    assert oi.game_name() == oi.PLACEHOLDER_GAME_NAME
    assert oi.accounts() == []
    assert oi.platform() == oi.DEFAULT_PLATFORM
    assert oi.is_configured() is False
    # Anti-vacuous: the same file with a name and an account filled in IS configured,
    # so the verbatim read above went through the file, not past it.
    filled = {**_template(), "game_name": "SampleOne", "accounts": ["SampleOne#TAG1"],
              "platform": "EUW1"}
    isolated.write_text(json.dumps(filled), encoding="utf-8", newline="\n")
    assert oi.game_name() == "SampleOne"
    assert oi.accounts() == [("SampleOne", "TAG1")]
    assert oi.platform() == "EUW1"
    assert oi.is_configured() is True


def test_doc_names_live_path_readers_keys_and_env():
    doc = _template()["_doc"]
    assert isinstance(doc, str)
    assert doc.isascii()
    for needle in (_LIVE, _MODULE, _TOOL, "Name#TAG", "regional route"):
        assert needle in doc, needle
    for key in _EXPECTED_MODULE_KEYS:
        assert key in doc, key
    for name in _EXPECTED_ENV:
        assert name in doc, name


@pytest.mark.parametrize(("src", "keys", "n_unresolved"), [
    ("def f():\n    return _field(_blob(), 'game_name', (str,))\n",
     {"game_name": (str,)}, 0),
    ("def f():\n    return _field(_blob(), 'accounts', (list, str))\n",
     {"accounts": (list, str)}, 0),
    ("def _field(blob, key, types):\n    return blob.get(key)\n", {}, 0),
    ("def g(blob, key):\n    return blob.get(key)\n", {}, 1),
    ("def f(blob):\n    return blob.get('platform') if isinstance(blob, dict) else None\n",
     {"platform": None}, 0),
    ("def f(k):\n    return _field(_blob(), k, (str,))\n", {}, 1),
    ("def f():\n    return _field(_blob(), 'x', types)\n", {}, 1),
    ("def f():\n    return _blob().get('x')\n", {}, 1),
    ("def f(blob):\n    return blob['platform']\n", {}, 1),
    ("def f(blob):\n    return list(blob.items())\n", {}, 1),
])
def test_scanner_mutants(src, keys, n_unresolved):
    got_keys, unresolved = scan_reads(src)
    assert got_keys == keys
    assert len(unresolved) == n_unresolved


@pytest.mark.parametrize(("src", "names", "n_unresolved"), [
    ("import os\nx = os.environ.get('RC_A', '')\n", {"RC_A"}, 0),
    ("import os\nx = os.getenv('RC_B')\n", {"RC_B"}, 0),
    ("import os\nx = os.environ['RC_C']\n", set(), 1),
    ("import os\nx = os.environ.get(name)\n", set(), 1),
])
def test_env_scanner_mutants(src, names, n_unresolved):
    got, unresolved = scan_env(src)
    assert got == names
    assert len(unresolved) == n_unresolved
