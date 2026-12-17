"""S144-P-1249 - config/rank_tier_source.example.json declares exactly the keys the code reads.

``config/rank_tier_source.json`` is gitignored and per-install; the tracked
``config/rank_tier_source.example.json`` is the only place an operator learns which keys the
live rank-tier fetch reads and what shape each takes. Nothing tied the two together: no test
named the template at all.

Measured 2026-12-16 on lane/repo: ``core/rank_tier_source.py`` is the one module that builds
the config path (``_CONFIG_PATH``), its config dict only ever lives under the name ``cfg`` (the
result of ``_read_config()``), and it reads three keys, all through ``cfg.get("<key>")``:
``endpoint`` and ``enabled`` in ``_config_enabled``, ``endpoint`` and ``tier_param`` in
``_config_identity`` and ``fetch_rows``. The template shipped those three plus an unread
``note``, and its note did not say what any key does - while ``_safe_url``'s docstring cites
"this module's own config note" as saying an API key lives in the query string. The template
now documents every key in ``_doc`` (the ``config/*.example.json`` idiom), says where a
credential goes, and carries no unread key.

Rules pinned: read keys == template keys (both directions; ``_doc`` is the one metadata key);
``endpoint`` and ``tier_param`` ship a string, ``enabled`` the JSON boolean ``false``; the
template copied verbatim keeps the source dark (``_config_enabled`` is False); ``_doc`` names
the live path, every key and the query-string credential rule.

Census scope: ``core/rank_tier_source.py`` for reads; tracked ``*.py`` outside ``tests/``
(``tests/_repo_walk``) for path construction. A read is ``cfg.get(<str constant>, ...)``; any
other use of ``cfg`` beyond passing it whole (a subscript, another attribute, a non-constant
key) is UNRESOLVED and fails the census. Every ``_read_config()`` call must bind ``cfg``, so the
dict cannot travel under another name unseen. A reader is a module joining a path to the string
constant ``"rank_tier_source.json"`` with ``/``. Named blind spots (none in the tree, measured
2026-12-16): a re-binding (``c = cfg``), a reader that builds the path another way (one string,
``os.path.join``) and a key read through ``getattr``.
"""

from __future__ import annotations

import ast
import json
import re

import pytest

from core import rank_tier_source
from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

_EXAMPLE = "config/rank_tier_source.example.json"
_LIVE = "config/rank_tier_source.json"
_MODULE = "core/rank_tier_source.py"
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_META = frozenset({"_doc"})

# Measured 2026-12-16: the three keys and the shape each ships in the template.
_EXPECTED_KEYS = frozenset({"endpoint", "enabled", "tier_param"})
_SHAPES = {"endpoint": str, "tier_param": str, "enabled": bool}


def scan_reads(src: str):
    """Return (keys, unresolved) for the config reads in one module's source.

    keys: set of constant keys read as ``cfg.get("<key>", ...)``; unresolved: list of
    (lineno, text) for every other use of ``cfg`` that is not passing it whole, and every
    ``_read_config()`` call whose result is not bound to ``cfg``.
    """
    tree = ast.parse(src)
    parents: dict[int, ast.AST] = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[id(child)] = node
    keys: set[str] = set()
    unresolved: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) \
                and node.func.id == "_read_config":
            parent = parents.get(id(node))
            ok = (isinstance(parent, ast.Assign) and len(parent.targets) == 1
                  and isinstance(parent.targets[0], ast.Name) and parent.targets[0].id == "cfg")
            if not ok:
                unresolved.append((node.lineno, "_read_config() not bound to cfg"))
        if not (isinstance(node, ast.Name) and node.id == "cfg"):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.Attribute) and parent.value is node:
            call = parents.get(id(parent))
            if parent.attr == "get" and isinstance(call, ast.Call) and call.func is parent \
                    and call.args and isinstance(call.args[0], ast.Constant) \
                    and isinstance(call.args[0].value, str):
                keys.add(call.args[0].value)
            else:
                unresolved.append((node.lineno, f"cfg.{parent.attr}"))
        elif isinstance(parent, ast.Subscript) and parent.value is node:
            unresolved.append((node.lineno, "cfg[...]"))
    return keys, unresolved


def path_readers() -> set[str]:
    """Tracked non-test modules that join a path to the constant 'rank_tier_source.json'."""
    out: set[str] = set()
    for path in repo_files(REPO_ROOT, ("*.py",)):
        rel = relative_posix(path)
        if rel.startswith("tests/") or "/tests/" in rel:
            continue
        src = path.read_bytes().decode("utf-8")
        if "rank_tier_source.json" not in src:
            continue
        for node in ast.walk(ast.parse(src)):
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div) \
                    and isinstance(node.right, ast.Constant) \
                    and node.right.value == "rank_tier_source.json":
                out.add(rel)
    return out


def _template() -> dict:
    return json.loads((REPO_ROOT / _EXAMPLE).read_bytes().decode("utf-8"))


@pytest.fixture(scope="module")
def census():
    keys, unresolved = scan_reads((REPO_ROOT / _MODULE).read_bytes().decode("utf-8"))
    assert keys, "census read no keys - the scanner went blind"
    return keys, unresolved


def test_census_resolves_every_read(census):
    _keys, unresolved = census
    assert unresolved == [], f"config uses the census cannot resolve: {unresolved}"


def test_measured_read_keys(census):
    keys, _ = census
    assert keys == _EXPECTED_KEYS


def test_one_module_builds_the_config_path():
    assert path_readers() == {_MODULE}


def test_template_keys_equal_read_keys(census):
    keys, _ = census
    shipped = set(_template()) - _META
    assert shipped - keys == set(), "template ships a key nothing reads"
    assert keys - shipped == set(), "a read key is missing from the template"


def test_only_metadata_key_is_doc():
    tpl = _template()
    assert {k for k in tpl if k.startswith("_")} == set(_META)
    for key in set(tpl) - _META:
        assert _KEY_RE.match(key), key


def test_template_value_shapes():
    tpl = _template()
    assert set(_SHAPES) == set(_EXPECTED_KEYS)
    for key, kind in _SHAPES.items():
        assert type(tpl[key]) is kind, (key, type(tpl[key]).__name__)


def test_template_copied_verbatim_stays_dark():
    tpl = _template()
    assert tpl["enabled"] is False
    assert tpl["endpoint"] == ""
    assert rank_tier_source._config_enabled(tpl) is False
    # Anti-vacuous: the same template with the switch on and an endpoint IS live.
    assert rank_tier_source._config_enabled(
        {**tpl, "enabled": True, "endpoint": "https://example.invalid/agg"}) is True


def test_doc_names_live_path_every_key_and_the_credential_rule():
    doc = _template()["_doc"]
    assert isinstance(doc, str)
    assert _LIVE in doc
    assert _MODULE in doc
    for key in _EXPECTED_KEYS:
        assert key in doc, key
    assert "query string" in doc
    assert doc.isascii()


@pytest.mark.parametrize(("src", "keys", "n_unresolved"), [
    ("def f():\n    cfg = _read_config()\n    return cfg.get('endpoint')\n", {"endpoint"}, 0),
    ("def f(cfg):\n    return cfg.get('timeout', 3)\n", {"timeout"}, 0),
    ("def f(cfg):\n    return isinstance(cfg, dict) and g(cfg)\n", set(), 0),
    ("def f(cfg, k):\n    return cfg.get(k)\n", set(), 1),
    ("def f(cfg):\n    return cfg['endpoint']\n", set(), 1),
    ("def f(cfg):\n    return list(cfg.items())\n", set(), 1),
    ("def f():\n    c = _read_config()\n    return c.get('endpoint')\n", set(), 1),
    ("def f():\n    return _read_config().get('endpoint')\n", set(), 1),
])
def test_scanner_mutants(src, keys, n_unresolved):
    got_keys, unresolved = scan_reads(src)
    assert got_keys == keys
    assert len(unresolved) == n_unresolved
