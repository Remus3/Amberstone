"""S144-P-1251 - data/ladder_role_mains.example.json has the shape its writer writes.

``data/ladder_role_mains.json`` is gitignored (a compiled list of other people's ladder
accounts); the tracked ``data/ladder_role_mains.example.json`` is the only place a reader of
the repo sees its shape. No test named the template.

Measured 2026-12-16 on lane/repo: ``tools/ladder_role_scout.py`` ``main`` is the one writer. It
builds ``out`` as a dict literal (``generated_at_unix``, ``tiers``, ``min_share``,
``sampled_per_account``, ``roles``) and then sets ``out["accounts_dropped"]`` and
``out["match_failures"]``; ``roles`` is keyed by ``core.replay_roster.ROLES`` (``TOP``,
``JUNGLE``, ``MID``, ``BOT``, ``SUPPORT`` - the values of ``POSITION_TO_ROLE``), each row a
dict literal (``riot_id``, ``lp``, ``role_games``, ``sampled_games``, ``share``). The template
keyed ``roles`` by the Match-V5 ``teamPosition`` names instead (``MIDDLE``, ``BOTTOM``,
``UTILITY``: the input side of ``POSITION_TO_ROLE``, three of five wrong), left out both failure
counters, and shipped rows with ``sampled_games`` 0 and ``share`` 1.0, which the writer never
emits (it skips a zero total and writes ``round(role_games / sampled_games, 3)``). The one
reader, ``tools/timeline_ingest.py --source ladder``, walks ``blob["roles"].values()`` and reads
``riot_id``, so it never noticed.

Rules pinned: template top-level keys == writer keys (both ways; ``_comment`` is the one
metadata key); ``roles`` keys == ``ROLES`` in writer order and == the ``POSITION_TO_ROLE``
values; row keys == the writer's row literal; the reader's reads are a subset of the
template's; the reader's own loop, run on the template, yields one synthetic id per role;
``tiers`` / ``min_share`` / ``sampled_per_account`` equal the writer's argparse defaults; every
row holds the writer's invariants; ``_comment`` names the writer, the reader and the live path.

Census scope: ``tools/ladder_role_scout.py`` ``main`` for writes, ``tools/timeline_ingest.py``
``main`` for reads. A write is ``out = {<str constant>: ...}`` or ``out["<key>"] = ...``; any
other store into ``out`` is UNRESOLVED and fails. A read is ``blob["<key>"]`` anywhere in the
reader's ``main``, plus ``r.get("<key>")`` / ``r["<key>"]`` inside the loop over
``blob["roles"].values()``. Named blind spots (none in the tree, measured 2026-12-16): an
``out.update(...)`` / ``setdefault`` write, a re-binding of ``out`` or ``blob``, and a row field
added after the ``append``.
"""

from __future__ import annotations

import ast
import json
import re
import subprocess

from core import replay_roster
from tests._repo_walk import REPO_ROOT
from tools import ladder_role_scout

_EXAMPLE = "data/ladder_role_mains.example.json"
_LIVE = "data/ladder_role_mains.json"
_WRITER = "tools/ladder_role_scout.py"
_READER = "tools/timeline_ingest.py"
_READER_FN = "_ladder_accounts"
_META = frozenset({"_comment"})

# Measured 2026-12-16 from the writer: the shape each key ships in the template.
_TOP_SHAPES = {
    "generated_at_unix": int, "tiers": str, "min_share": float,
    "sampled_per_account": int, "roles": dict, "accounts_dropped": int,
    "match_failures": int,
}
_ROW_SHAPES = {
    "riot_id": str, "lp": int, "role_games": int, "sampled_games": int, "share": float,
}
# Writer flag -> the template key carrying its default.
_DEFAULT_KEYS = {"--tiers": "tiers", "--min-share": "min_share",
                 "--matches": "sampled_per_account"}
_SYNTHETIC_ID = re.compile(r"^Example[A-Za-z]+#NA1$")


def _src(rel: str) -> str:
    return (REPO_ROOT / rel).read_text(encoding="utf-8")


def _template() -> dict:
    return json.loads(_src(_EXAMPLE))


def _main(src: str, name: str = "main") -> ast.FunctionDef:
    tree = ast.parse(src)
    found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
    assert len(found) == 1, f"expected exactly one top-level {name}()"
    return found[0]


def _const_str(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_name(node, name: str) -> bool:
    return isinstance(node, ast.Name) and node.id == name


def scan_writer(src: str):
    """Return (top_keys, row_keys, unresolved) for the writer's ``main``.

    top_keys: keys of ``out = {...}`` plus every ``out["<key>"] = ...``; row_keys: keys of the
    dict literal passed to ``by_role[...].append(...)``; unresolved: (lineno, text) of any
    other store into ``out`` or a non-constant key.
    """
    fn = _main(src)
    top, rows, unresolved = set(), set(), []

    def _dict_keys(d: ast.Dict, sink: set) -> None:
        for k in d.keys:
            key = _const_str(k)
            if key is None:
                unresolved.append((d.lineno, ast.unparse(d)[:60]))
            else:
                sink.add(key)

    literal_binds = 0
    for node in ast.walk(fn):
        if isinstance(node, ast.Assign):
            for tgt in node.targets:
                if _is_name(tgt, "out"):
                    if isinstance(node.value, ast.Dict):
                        literal_binds += 1
                        _dict_keys(node.value, top)
                    else:
                        unresolved.append((node.lineno, ast.unparse(node)[:60]))
                elif isinstance(tgt, ast.Subscript) and _is_name(tgt.value, "out"):
                    key = _const_str(tgt.slice)
                    if key is None:
                        unresolved.append((node.lineno, ast.unparse(node)[:60]))
                    else:
                        top.add(key)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
              and node.func.attr == "append"
              and isinstance(node.func.value, ast.Subscript)
              and _is_name(node.func.value.value, "by_role")):
            if len(node.args) == 1 and isinstance(node.args[0], ast.Dict):
                _dict_keys(node.args[0], rows)
            else:
                unresolved.append((node.lineno, ast.unparse(node)[:60]))
    if literal_binds != 1:
        unresolved.append((fn.lineno, f"out bound by {literal_binds} dict literals, not 1"))
    return top, rows, unresolved


def _roles_loop(fn: ast.FunctionDef):
    """Every ``for ... in blob["roles"].values()`` loop in the reader's ``_ladder_accounts``."""
    found = []
    for node in ast.walk(fn):
        if not isinstance(node, ast.For):
            continue
        it = node.iter
        if (isinstance(it, ast.Call) and isinstance(it.func, ast.Attribute)
                and it.func.attr == "values"
                and isinstance(it.func.value, ast.Subscript)
                and _is_name(it.func.value.value, "blob")
                and _const_str(it.func.value.slice) == "roles"):
            found.append(node)
    return found


def scan_reader(src: str):
    """Return (top_reads, row_reads, unresolved) for the reader's ``_ladder_accounts``."""
    fn = _main(src, _READER_FN)
    top, rows, unresolved = set(), set(), []
    for node in ast.walk(fn):
        if isinstance(node, ast.Subscript) and _is_name(node.value, "blob"):
            key = _const_str(node.slice)
            if key is None:
                unresolved.append((node.lineno, ast.unparse(node)[:60]))
            else:
                top.add(key)
    for loop in _roles_loop(fn):
        for node in ast.walk(loop):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and _is_name(node.func.value, "r")):
                key = _const_str(node.args[0]) if node.args else None
                if key is None:
                    unresolved.append((node.lineno, ast.unparse(node)[:60]))
                else:
                    rows.add(key)
            elif isinstance(node, ast.Subscript) and _is_name(node.value, "r"):
                key = _const_str(node.slice)
                if key is None:
                    unresolved.append((node.lineno, ast.unparse(node)[:60]))
                else:
                    rows.add(key)
    return top, rows, unresolved


def _writer_defaults(src: str) -> dict:
    """Map each ``ap.add_argument("<flag>", default=<constant>)`` flag to its default."""
    out = {}
    for node in ast.walk(_main(src)):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument" and node.args):
            flag = _const_str(node.args[0])
            for kw in node.keywords:
                if kw.arg == "default" and isinstance(kw.value, ast.Constant):
                    out[flag] = kw.value.value
    return out


def _shape_ok(value, typ) -> bool:
    if isinstance(value, bool):
        return typ is bool
    return isinstance(value, typ)


# --- the template against the writer ------------------------------------------------------


def test_writer_census_resolves_every_write():
    top, rows, unresolved = scan_writer(_src(_WRITER))
    assert unresolved == []
    assert top == set(_TOP_SHAPES), "writer keys moved: re-measure and update _TOP_SHAPES"
    assert rows == set(_ROW_SHAPES), "writer row keys moved: re-measure _ROW_SHAPES"


def test_template_top_keys_equal_writer_keys_both_ways():
    top, _rows, _u = scan_writer(_src(_WRITER))
    tmpl = _template()
    shipped = set(tmpl) - _META
    assert top - shipped == set(), "the writer writes a key the template does not ship"
    assert shipped - top == set(), "the template ships a key the writer never writes"
    assert set(tmpl) & _META == _META


def test_template_role_keys_are_the_writer_role_enum_in_order():
    roles = _template()["roles"]
    assert tuple(roles) == replay_roster.ROLES
    assert set(roles) == set(ladder_role_scout.POSITION_TO_ROLE.values())
    # The Match-V5 teamPosition names are the INPUT side of the map, never a role key.
    teampos_only = set(ladder_role_scout.POSITION_TO_ROLE) - set(replay_roster.ROLES)
    assert teampos_only, "anti-vacuous: some teamPosition name differs from its role"
    assert not teampos_only & set(roles)


def test_template_row_keys_equal_writer_row_keys():
    _top, rows, _u = scan_writer(_src(_WRITER))
    for role, entries in _template()["roles"].items():
        assert entries, f"{role}: an example role needs at least one row"
        for row in entries:
            assert set(row) == rows, role


def test_template_value_shapes():
    tmpl = _template()
    for key, typ in _TOP_SHAPES.items():
        assert _shape_ok(tmpl[key], typ), f"{key}: {tmpl[key]!r} is not {typ.__name__}"
    for entries in tmpl["roles"].values():
        for row in entries:
            for key, typ in _ROW_SHAPES.items():
                assert _shape_ok(row[key], typ), f"{key}: {row[key]!r}"


def test_template_rows_hold_the_writer_invariants():
    tmpl = _template()
    for role, entries in tmpl["roles"].items():
        for row in entries:
            total, n = row["sampled_games"], row["role_games"]
            # The writer skips a zero total and keeps a row only at or above min_share.
            assert 1 <= n <= total <= tmpl["sampled_per_account"], role
            assert row["share"] == round(n / total, 3), role
            assert row["share"] >= tmpl["min_share"], role
            assert row["lp"] >= 0, role


def test_template_carries_the_writer_argparse_defaults():
    defaults = _writer_defaults(_src(_WRITER))
    tmpl = _template()
    for flag, key in _DEFAULT_KEYS.items():
        assert flag in defaults, flag
        assert tmpl[key] == defaults[flag], f"{key} != default of {flag}"
    assert defaults["--out"] == _LIVE


def test_template_ids_are_synthetic_and_distinct():
    ids = [row["riot_id"] for entries in _template()["roles"].values() for row in entries]
    assert ids
    for rid in ids:
        assert _SYNTHETIC_ID.match(rid), rid
    assert len({rid.lower() for rid in ids}) == len(ids)


# --- the template against the reader ------------------------------------------------------


def test_reader_reads_are_a_subset_of_the_template():
    top, rows, unresolved = scan_reader(_src(_READER))
    assert unresolved == []
    assert top, "anti-vacuous: the reader reads at least one top-level key"
    assert rows, "anti-vacuous: the reader reads at least one row key"
    tmpl = _template()
    assert top <= set(tmpl) - _META
    row_keys = {k for entries in tmpl["roles"].values() for row in entries for k in row}
    assert rows <= row_keys


def test_reader_loop_run_on_the_template_yields_one_id_per_role():
    loops = _roles_loop(_main(_src(_READER), _READER_FN))
    assert len(loops) == 1
    code = compile(ast.Module(body=[loops[0]], type_ignores=[]), _READER, "exec")
    scope = {"blob": _template(), "seen": set(), "ids": []}
    exec(code, scope)  # noqa: S102 - the reader's own loop, on a tracked fixture
    ids = scope["ids"]
    assert len(ids) == len(replay_roster.ROLES)
    for rid, name, tag in ids:
        assert rid == f"{name}#{tag}"
        assert tag == "NA1"


# --- the prose and the ignore rule --------------------------------------------------------


def test_comment_names_writer_reader_and_live_path():
    comment = _template()["_comment"]
    assert isinstance(comment, list)
    assert all(isinstance(s, str) for s in comment)
    text = " ".join(comment)
    for needle in (_WRITER, _READER, "--source ladder", _LIVE):
        assert needle in text, needle


def test_live_file_is_gitignored_and_template_is_not():
    def ignored(rel: str) -> bool:
        res = subprocess.run(
            ["git", "check-ignore", "-q", rel], cwd=REPO_ROOT, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
        return res.returncode == 0

    assert ignored(_LIVE)
    assert not ignored(_EXAMPLE)


# --- scanner mutants ----------------------------------------------------------------------

_WRITER_MUTANTS = {
    "extra literal key": ('"roles": {}}', '"roles": {}, "extra": 1}'),
    "dropped counter": ('out["match_failures"] = match_failures\n', ""),
    "extra subscript key": ('out["match_failures"] = match_failures',
                            'out["match_failures"] = match_failures\n    out["x"] = 1'),
    "extra row key": ('"share": round(n / total, 3),', '"share": round(n / total, 3), "y": 0,'),
}


def test_writer_scanner_kills_each_mutant():
    src = _src(_WRITER)
    base = scan_writer(src)
    for label, (old, new) in _WRITER_MUTANTS.items():
        assert src.count(old) == 1, f"{label}: mutant anchor not unique"
        assert scan_writer(src.replace(old, new)) != base, label


def test_writer_scanner_flags_a_computed_key_and_a_rebind():
    src = _src(_WRITER)
    old = 'out["match_failures"] = match_failures'
    assert scan_writer(src.replace(old, "out[name] = match_failures"))[2]
    assert scan_writer(src.replace(old, "out = dict(out)"))[2]


def test_reader_scanner_sees_a_new_read():
    src = _src(_READER)
    old = 'rid = r.get("riot_id") or ""'
    assert src.count(old) == 1
    _t, rows, _u = scan_reader(src.replace(old, 'rid = r.get("riot_id") or r.get("puuid")'))
    assert "puuid" in rows
    _t, _r, unresolved = scan_reader(src.replace(old, "rid = r.get(key)"))
    assert unresolved
