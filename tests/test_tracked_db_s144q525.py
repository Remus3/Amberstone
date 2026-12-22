"""S144-Q-525: tests do not leave in-memory SQLite databases open.

Measured 2026-12-18 with ResourceWarning shown: 34 test files left 446 connections
to the garbage collector (327 in the 30 files the row names, 119 in four files that
pass ":memory:" as a default argument). They now open them with
``tests._tracked_db.tracked_db``, which closes them when the test ends.

``_CLOSE_THEIR_OWN`` names the files that still call ``sqlite3.connect`` on an
in-memory database themselves. Each left none open in the same measurement. A file
that is not on the list fails here: use ``tracked_db()`` instead of adding it.

Not seen: ":memory:" reaching ``connect`` through a variable or a constant, an
aliased ``connect``, a database on disk, and the DS suite (no in-memory databases).
"""
from __future__ import annotations

import ast

import pytest

from tests._repo_walk import REPO_ROOT, relative_posix, repo_files

pytest_plugins = ["pytester"]

_MEMORY = ":memory:"

_CLOSE_THEIR_OWN = {
    "tests/_tracked_db.py",
    "tests/snapshot_panels/test_session_hygiene_mock_fixture_shape.py",
    "tests/test_draft_log_true_audit_s144t638.py",
    "tests/test_ds_calibration_match_key.py",
    "tests/test_ds_perm_swarm.py",
    "tests/test_hz_mismatch_diagnose.py",
    "tests/test_leftover_test_leaks_rm2200.py",
    "tests/test_migration_rewind_open_leak_s181.py",
    "tests/test_obj_participation_true_audit_s144t148.py",
    "tests/test_p2w4_hw2_d.py",
    "tests/test_patch_impact_true_audit_s144t356.py",
    "tests/test_pgr_derive_golden_rm611.py",
    "tests/test_player_gpi.py",
    "tests/test_replay_pickban_validate.py",
    "tests/test_resolved_wr_true_audit_s144t155.py",
    "tests/test_retrofill_single_participant_select_s144q226.py",
    "tests/test_routes_adaptive_summoners_true_audit_s144.py",
    "tests/test_routes_player_profile_hardening_s144.py",
    "tests/test_routes_player_snapshot_hardening.py",
    "tests/test_self_cast_log_true_audit_s144.py",
    "tests/test_spell_autopush_e6.py",
    "tests/test_spell_winrates_mode_table_parity_s144q60.py",
}


def _is_memory(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and node.value == _MEMORY


def _memory_params(func: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """Parameters of `func` whose default is ":memory:"."""
    a = func.args
    positional = a.posonlyargs + a.args
    pairs = list(zip(positional[len(positional) - len(a.defaults):], a.defaults, strict=True))
    pairs += zip(a.kwonlyargs, a.kw_defaults, strict=True)
    return {arg.arg for arg, default in pairs if _is_memory(default)}


def _opens_memory_itself(source: str) -> bool:
    """True if `source` hands ":memory:" to sqlite3.connect, directly or as a default."""
    def visit(node: ast.AST, names: set[str]) -> bool:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names = names | _memory_params(node)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "connect"
                and isinstance(node.func.value, ast.Name) and node.func.value.id == "sqlite3"):
            given = [*node.args, *(k.value for k in node.keywords)]
            if any(_is_memory(n) or (isinstance(n, ast.Name) and n.id in names)
                   for arg in given for n in ast.walk(arg)):
                return True
        return any(visit(child, names) for child in ast.iter_child_nodes(node))

    return visit(ast.parse(source), set())


@pytest.mark.parametrize(("source", "found"), [
    ('sqlite3.connect(":memory:")', True),
    ('sqlite3.connect(database=":memory:")', True),
    ('sqlite3.connect(path or ":memory:")', True),
    ('def f(path=":memory:"):\n    return sqlite3.connect(str(path))', True),
    ('def f(*, path=":memory:"):\n    return sqlite3.connect(path)', True),
    ('def f(a, path=":memory:"):\n    return sqlite3.connect(a)', False),
    ('def f(path=":memory:"):\n    return tracked_db(path)', False),
    ('sqlite3.connect(str(tmp_path / "a.db"))', False),
    ('"""uses sqlite3.connect(":memory:") in prose"""', False),
])
def test_the_detector(source, found):
    assert _opens_memory_itself(source) is found


def test_only_the_named_files_open_an_in_memory_database_themselves():
    seen = set()
    for path in repo_files():
        rel = relative_posix(path, REPO_ROOT)
        if not rel.startswith("tests/"):
            continue
        source = path.read_text(encoding="utf-8")
        if _MEMORY in source and _opens_memory_itself(source):
            seen.add(rel)
    assert seen - _CLOSE_THEIR_OWN == set(), "open it with tests._tracked_db.tracked_db()"
    assert _CLOSE_THEIR_OWN - seen == set(), "no longer needed: take it off the list"


_SUITE = """
import gc
import sqlite3
import sys
import warnings

import pytest

from tests._tracked_db import tracked_db

kept = []


def is_open(conn):
    try:
        conn.execute("SELECT 1")
    except sqlite3.ProgrammingError:
        return False
    return True


@pytest.fixture(scope="module")
def shared():
    conn = tracked_db()
    yield conn
    assert is_open(conn), "closed by a test that only borrowed it"
    conn.close()


def test_opens_two(tmp_path):
    kept.append(tracked_db())
    kept.append(tracked_db(tmp_path / "a.db", isolation_level=None))
    assert (tmp_path / "a.db").exists()
    assert kept[1].isolation_level is None, "the keyword arguments were dropped"
    assert all(map(is_open, kept))


def test_both_were_closed():
    assert [is_open(c) for c in kept] == [False, False]


@pytest.mark.xfail(strict=True)
def test_opens_one_and_fails():
    kept.append(tracked_db())
    assert False


def test_it_was_closed_too():
    assert not is_open(kept[2])


def test_borrows_the_shared_one(shared):
    tracked_db()
    assert is_open(shared)


def test_borrows_it_again(shared):
    assert is_open(shared)


def test_closing_early_is_fine():
    tracked_db().close()


def test_a_plain_connection_is_left_alone():
    kept.append(sqlite3.connect(":memory:"))


def test_it_is_still_open_and_still_warns():
    assert is_open(kept[3])
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        kept.clear()
        gc.collect()
    # Python warns about an unclosed database from 3.13 on.
    warned = len([w for w in caught if "unclosed database" in str(w.message)])
    assert warned == (sys.version_info >= (3, 13))
"""


def test_a_tracked_database_is_closed_when_its_test_ends(pytester):
    pytester.makepyfile(_SUITE)
    result = pytester.runpytest("-p", "tests._tracked_db", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=8, xfailed=1)


def test_the_rootdir_conftest_installs_it(request):
    assert "close_tracked_dbs_between_tests" in request.fixturenames
