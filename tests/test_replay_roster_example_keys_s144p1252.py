"""S144-P-1252 - data/replay_roster.example.json is pinned to the keys its reader takes.

``data/replay_roster.json`` is gitignored (it lists other people's accounts); the tracked
``data/replay_roster.example.json`` is the only place a reader of the repo learns its shape,
and ``core.replay_roster.default_roster_path`` falls back to it when the live file is absent.
No test pinned the template's keys to its reader, and its ``_comment`` named neither the
reader nor what each row key holds.

Measured 2026-12-16 on lane/repo: ``core/replay_roster.py`` is the one tracked module that
joins a path to the roster file (``DEFAULT_ROSTER`` / ``EXAMPLE_ROSTER``), and
``load_roster`` is its one reader. It binds ``blob`` once (``json.loads``) and reads one key,
``blob.get("players")``; it walks ``for row in players`` and reads ``role``, ``riot_id`` and
``note``, each through ``row.get("<key>")``. Every other use of ``blob`` / ``row`` is an
``isinstance`` / ``type`` check or the ``{row!r}`` in an error message. The entries reach
``tools/replay_roster_pull.py`` (``--roster``) and ``tools/timeline_ingest.py``
(``--source roster``); both help strings named only the live path, never the fallback.

Rules pinned: template top keys minus ``_comment`` == the reader's ``blob`` reads, both ways;
row keys == the reader's ``row`` reads, both ways; ``role`` values are ``ROLES`` in order, one
row per role; every ``riot_id`` is synthetic, distinct and NAME#TAG; the template loads
verbatim and is what ``default_roster_path`` returns with no live file; ``_comment`` names
the live path, the reader, both consumers, each key's rule and this guard; each consumer's
help names the fallback; the live file is gitignored and the template is not.

Census scope: ``load_roster`` in ``core/replay_roster.py``. A read is ``blob.get("<str>")`` or
``row.get("<str>"[, default])``; an ``isinstance(x, ...)`` / ``type(x)`` argument, the one
binding of each name and an f-string ``{row!r}`` are neutral; ANY other use of ``blob`` or
``row`` is UNRESOLVED and fails. Named blind spot: a read through an alias of ``blob`` / ``row``
(none in the tree, measured 2026-12-16), which the one-binding rule narrows but cannot close.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess

from core import replay_roster as rr
from tests._repo_walk import REPO_ROOT

_EXAMPLE = "data/replay_roster.example.json"
_LIVE = "data/replay_roster.json"
_READER_MOD = "core/replay_roster.py"
_CONSUMERS = ("tools/replay_roster_pull.py", "tools/timeline_ingest.py")
_GUARD = "tests/test_replay_roster_example_keys_s144p1252.py"
_META = frozenset({"_comment"})
_FILENAMES = frozenset({"replay_roster.json", "replay_roster.example.json",
                        _LIVE, _EXAMPLE})
_SYNTHETIC_ID = re.compile(r"^Example[A-Za-z]+#NA1$")


def _src(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _template() -> dict:
    return json.loads(_src(_EXAMPLE))


def _func(src: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(src)
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"expected exactly one top-level {name}()"
    return found[0]


def _const_str(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def scan_load_roster(src: str):
    """Return (blob_reads, row_reads, unresolved) for ``load_roster``.

    unresolved holds (lineno, text) for every use of ``blob`` or ``row`` that is not a
    constant-key ``.get``, a neutral use, or that name's one binding.
    """
    fn = _func(src, "load_roster")
    parents = {}
    for node in ast.walk(fn):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    reads = {"blob": set(), "row": set()}
    binds = {"blob": 0, "row": 0}
    unresolved = []
    for node in ast.walk(fn):
        if not (isinstance(node, ast.Name) and node.id in reads):
            continue
        name, parent = node.id, parents.get(node)
        if isinstance(node.ctx, ast.Store):
            binds[name] += 1
            ok = ((name == "blob" and isinstance(parent, ast.Assign)
                   and parent.targets == [node])
                  or (name == "row" and isinstance(parent, ast.For)
                      and parent.target is node))
            if not ok:
                unresolved.append((node.lineno, f"{name} bound by {type(parent).__name__}"))
            continue
        if (isinstance(parent, ast.Attribute) and parent.attr == "get"
                and isinstance(parents.get(parent), ast.Call)
                and parents[parent].func is parent):
            call = parents[parent]
            key = _const_str(call.args[0]) if call.args else None
            if key is None or len(call.args) > 2 or call.keywords:
                unresolved.append((call.lineno, ast.unparse(call)[:60]))
            else:
                reads[name].add(key)
            continue
        if (isinstance(parent, ast.Call) and isinstance(parent.func, ast.Name)
                and parent.func.id in ("isinstance", "type")
                and parent.args and parent.args[0] is node):
            continue
        if name == "row" and isinstance(parent, ast.FormattedValue):
            continue
        unresolved.append((node.lineno, ast.unparse(parent)[:60] if parent else name))
    for name, count in binds.items():
        if count != 1:
            unresolved.append((fn.lineno, f"{name} bound {count} times, not 1"))
    return reads["blob"], reads["row"], unresolved


def _path_joiners() -> set:
    """Tracked non-test .py modules holding the roster file name as a whole str constant."""
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.py"], cwd=REPO_ROOT, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True).stdout
    found = set()
    for rel in out.decode("utf-8").split("\0"):
        if not rel or rel.startswith("tests/") or "/tests/" in rel:
            continue
        path = REPO_ROOT / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "replay_roster" not in text:
            continue
        for node in ast.walk(ast.parse(text)):
            if _const_str(node) in _FILENAMES:
                found.add(rel)
    return found


# --- the template against the reader ------------------------------------------------------


def test_reader_census_resolves_every_use():
    blob_reads, row_reads, unresolved = scan_load_roster(_src(_READER_MOD))
    assert unresolved == []
    assert blob_reads == {"players"}, "reader top keys moved: re-measure"
    assert row_reads == {"role", "riot_id", "note"}, "reader row keys moved: re-measure"


def test_one_module_joins_a_path_to_the_roster():
    assert _path_joiners() == {_READER_MOD}
    assert rr.DEFAULT_ROSTER == REPO_ROOT / _LIVE
    assert rr.EXAMPLE_ROSTER == REPO_ROOT / _EXAMPLE


def test_template_top_keys_equal_reader_keys_both_ways():
    blob_reads, _rows, _u = scan_load_roster(_src(_READER_MOD))
    tmpl = _template()
    shipped = set(tmpl) - _META
    assert blob_reads - shipped == set(), "the reader reads a key the template lacks"
    assert shipped - blob_reads == set(), "the template ships a key nothing reads"
    assert set(tmpl) & _META == _META
    assert isinstance(tmpl["players"], list)


def test_template_row_keys_equal_reader_row_keys_both_ways():
    _blob, row_reads, _u = scan_load_roster(_src(_READER_MOD))
    rows = _template()["players"]
    assert rows
    for row in rows:
        assert isinstance(row, dict)
        assert set(row) == row_reads, row
        assert all(isinstance(v, str) for v in row.values()), row


def test_template_roles_are_the_role_enum_one_row_each():
    assert tuple(r["role"] for r in _template()["players"]) == rr.ROLES


def test_template_ids_are_synthetic_distinct_and_name_tag():
    ids = [r["riot_id"] for r in _template()["players"]]
    for rid in ids:
        assert _SYNTHETIC_ID.match(rid), rid
    assert len({rid.casefold() for rid in ids}) == len(ids)


def test_template_loads_verbatim_and_is_the_fallback(monkeypatch, tmp_path):
    entries = rr.load_roster(REPO_ROOT / _EXAMPLE)
    assert [e.role for e in entries] == list(rr.ROLES)
    assert [e.riot_id for e in entries] == [r["riot_id"] for r in _template()["players"]]
    monkeypatch.setattr(rr, "DEFAULT_ROSTER", tmp_path / "absent.json")
    assert rr.default_roster_path() == rr.EXAMPLE_ROSTER
    live = tmp_path / "replay_roster.json"
    live.write_bytes(b'{"players": []}')
    monkeypatch.setattr(rr, "DEFAULT_ROSTER", live)
    assert rr.default_roster_path() == live


# --- the prose and the ignore rule --------------------------------------------------------


def _comment_text() -> str:
    comment = _template()["_comment"]
    assert isinstance(comment, list)
    assert all(isinstance(s, str) for s in comment)
    return " ".join(comment)


def test_comment_names_live_path_reader_consumers_and_guard():
    text = _comment_text()
    for needle in (_LIVE, "core/replay_roster.py", "load_roster", *_CONSUMERS,
                   "--roster", "--source roster", _GUARD):
        assert needle in text, needle


def test_comment_documents_each_row_key():
    text = _comment_text()
    for role in rr.ROLES:
        assert role in text, role
    for needle in ("role is", "riot_id is", "NAME#TAG", "note is", "optional",
                   "duplicate"):
        assert needle in text, needle


def test_consumer_help_names_the_example_fallback():
    for rel in _CONSUMERS:
        helps = []
        for node in ast.walk(ast.parse(_src(rel))):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "add_argument"):
                for kw in node.keywords:
                    if kw.arg == "help":
                        try:
                            helps.append(ast.literal_eval(kw.value))
                        except ValueError:
                            continue
        naming = [h for h in helps if isinstance(h, str) and _LIVE in h]
        assert naming, f"{rel}: no help string names {_LIVE}"
        for h in naming:
            assert _EXAMPLE in h, f"{rel}: help names {_LIVE} but not the fallback"


def test_live_file_is_gitignored_and_template_is_not():
    def ignored(rel: str) -> bool:
        res = subprocess.run(
            ["git", "check-ignore", "-q", rel], cwd=REPO_ROOT, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        return res.returncode == 0

    assert ignored(_LIVE)
    assert not ignored(_EXAMPLE)


# --- scanner mutants ----------------------------------------------------------------------

_BASE = '''
def load_roster(path=None):
    blob = json.loads(src.read_text())
    if not isinstance(blob, dict):
        raise E(type(blob).__name__)
    players = blob.get("players") or []
    for row in players:
        if not isinstance(row, dict):
            raise E(f"{row!r}")
        role = row.get("role", "")
        name = row.get("riot_id", "")
        note = row.get("note")
'''


def _mut(old: str, new: str) -> str:
    assert old in _BASE, old
    return _BASE.replace(old, new, 1)


def test_scanner_reads_the_base_shape():
    blob, row, unresolved = scan_load_roster(_BASE)
    assert unresolved == []
    assert blob == {"players"}
    assert row == {"role", "riot_id", "note"}


def test_scanner_sees_a_new_read_key():
    _b, row, unresolved = scan_load_roster(
        _mut('note = row.get("note")', 'note = row.get("comment")'))
    assert unresolved == []
    assert row == {"role", "riot_id", "comment"}


def test_scanner_flags_each_unresolved_shape():
    mutants = [
        _mut('row.get("note")', 'row["note"]'),
        _mut('row.get("note")', 'row.get(key)'),
        _mut('row.get("note")', 'row.get("note", "", 1)'),
        _mut('blob.get("players")', 'blob.get("players", default=[])'),
        _mut('players = blob.get("players") or []', 'players = blob["players"]'),
        _mut('note = row.get("note")', 'note = row.note'),
        _mut('note = row.get("note")', 'alias = row'),
        _mut('note = row.get("note")', 'row = {}'),
        _mut('note = row.get("note")', 'blob = {}'),
        _mut('note = row.get("note")', 'x = [k for k in blob]'),
        _mut('note = row.get("note")', 'x = row.items()'),
    ]
    for src in mutants:
        _b, _r, unresolved = scan_load_roster(src)
        assert unresolved, src


def test_scanner_flags_a_missing_binding():
    src = _BASE.replace("    blob = json.loads(src.read_text())\n", "", 1)
    _b, _r, unresolved = scan_load_roster(src)
    assert unresolved
