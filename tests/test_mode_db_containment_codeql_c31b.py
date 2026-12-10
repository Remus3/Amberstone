"""s185 C31b: CodeQL py/path-injection 127 (coaches/adaptation_hint_temporal.py
via ``coaches._adaptation_common._db``) and 128 / 129
(``agents.agent4_coach_mentor.analyzer.Analyzer``).

``mode`` can arrive from a supervisor HTTP query or body. The mode allow-list
(``SUPPORTED_MODES``) was and stays the real gate; the new containment guard
(abspath + startswith on the root plus a separator) is defence in depth. To
prove the GUARD on its own, the allow-list is widened with each hostile name,
so only the guard stands between that name and a file outside the DB dir.
"""
from __future__ import annotations

import pytest

import coaches.adaptation_hint as facade
from agents.agent4_coach_mentor import analyzer as an
from coaches import _adaptation_common as common
from coaches import adaptation_hint_temporal as temporal

_HOSTILE = [
    "../escape",
    "..\\escape",
    "sub/../../escape",
    "/abs/escape",
    "C:/fake-escape",
    "C:\\fake-escape",
    "\\\\server\\share\\escape",
    "//server/share/escape",
    "ar\x00am",
]


@pytest.fixture
def dbdir(tmp_path, monkeypatch):
    d = tmp_path / "db"
    d.mkdir()
    (d / "aram.db").write_bytes(b"")
    # A file a traversal would reach.
    (tmp_path / "escape.db").write_bytes(b"")
    monkeypatch.setattr(facade, "DB_DIR", d)
    monkeypatch.setattr(an, "DB_DIR", d)
    return d


# -- _adaptation_common._db ---------------------------------------------------

def test_db_valid_mode_unchanged(dbdir):
    assert "aram" in common.SUPPORTED_MODES
    assert common._db("aram") == dbdir / "aram.db"


@pytest.mark.parametrize("mode", _HOSTILE + ["not-a-mode"])
def test_db_refuses_hostile_mode_by_allow_list(dbdir, mode):
    assert common._db(mode) is None


@pytest.mark.parametrize("mode", _HOSTILE)
def test_db_guard_refuses_even_if_allow_list_widened(dbdir, monkeypatch, mode):
    monkeypatch.setattr(common, "SUPPORTED_MODES",
                        tuple(common.SUPPORTED_MODES) + (mode,))
    assert common._db(mode) is None


@pytest.mark.parametrize("mode", _HOSTILE + ["not-a-mode"])
def test_temporal_read_mode_allow_lists_at_the_sink(dbdir, monkeypatch, mode):
    called: list[str] = []
    monkeypatch.setattr(temporal, "_db", lambda m: called.append(m))
    assert temporal._read_mode(mode, "t") == []
    assert called == []


# -- agent4 Analyzer ------------------------------------------------------------

def test_analyzer_valid_mode_path_unchanged(dbdir):
    assert an.Analyzer("aram")._db_path == dbdir / "aram.db"


@pytest.mark.parametrize("mode", _HOSTILE + ["not-a-mode"])
def test_analyzer_refuses_hostile_mode(dbdir, mode):
    with pytest.raises(ValueError, match="unsupported mode"):
        an.Analyzer(mode)


@pytest.mark.parametrize("mode", _HOSTILE)
def test_analyzer_guard_refuses_even_if_allow_list_widened(dbdir, monkeypatch, mode):
    monkeypatch.setattr(an, "SUPPORTED_MODES",
                        tuple(an.SUPPORTED_MODES) + (mode,))
    with pytest.raises(ValueError, match="unsupported mode"):
        an.Analyzer(mode)


# -- s187: one lexical rule on every OS ---------------------------------------
# Linux CI (run 48458353952) admitted "..\\escape", "C:/fake-escape",
# "C:\\fake-escape" and "\\\\server\\share\\escape" through the Analyzer
# guard: on POSIX a backslash is not a separator and "C:" is not a drive, so
# they read as harmless relative names. Both guards now refuse a backslash
# or a colon in ``mode`` on EVERY OS (no real mode carries either). The
# names below stay INSIDE the DB dir on Windows too, so these cases were red
# on Windows before the rule landed - they pin the rule, not the OS parser.

_LEXICAL = ["sub\\aram", "aram:stream", "C:aram"]


@pytest.mark.parametrize("mode", _LEXICAL)
def test_analyzer_refuses_backslash_and_colon_on_every_os(dbdir, monkeypatch, mode):
    monkeypatch.setattr(an, "SUPPORTED_MODES",
                        tuple(an.SUPPORTED_MODES) + (mode,))
    with pytest.raises(ValueError, match="unsupported mode"):
        an.Analyzer(mode)


def test_db_refuses_a_backslash_even_when_the_file_exists(dbdir, monkeypatch):
    # The DB file the name points at EXISTS (as sub/aram.db on Windows, as a
    # file literally named "sub\aram.db" on POSIX), so only the lexical rule
    # can refuse it - _db's own exists() check cannot.
    mode = "sub\\aram"
    (dbdir / "sub").mkdir()
    (dbdir / "sub" / "aram.db").write_bytes(b"")
    target = dbdir / f"{mode}.db"
    if not target.exists():
        target.write_bytes(b"")
    monkeypatch.setattr(common, "SUPPORTED_MODES",
                        tuple(common.SUPPORTED_MODES) + (mode,))
    assert common._db(mode) is None


@pytest.mark.parametrize("mode", _LEXICAL)
def test_db_refuses_backslash_and_colon_on_every_os(dbdir, monkeypatch, mode):
    monkeypatch.setattr(common, "SUPPORTED_MODES",
                        tuple(common.SUPPORTED_MODES) + (mode,))
    assert common._db(mode) is None
