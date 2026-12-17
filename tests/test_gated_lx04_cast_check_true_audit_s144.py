"""s144 true-audit of tools/gated_lx04_cast_check.py (lane 8, cycle 537).

One test per confirmed finding (S144-T-2100 .. S144-T-2107), each red on the
pre-audit file. Sessions reuse the hand-built recorder-format helpers of
tests/test_gated_lx04_cast_check.py; every game id, match id and player name
is synthetic (RM-906).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest

from core import live_session_recorder as rec
from tests.test_gated_lx04_cast_check import COSTS, STEM, TAPE, _db, _snap, _truth, _write
from tools import gated_lx04_cast_check as g


def _raw_session(path: Path, header_text: str) -> Path:
    """A session whose header line is written verbatim (NaN, control chars)."""
    frames = [{"kind": "frame", "seq": i, "captured_at": 1.0e9 + gt, "game_time": gt,
               "snapshot": _snap(gt, v)} for i, (gt, v) in enumerate(TAPE)]
    path.write_text(header_text + "\n" + "".join(json.dumps(f) + "\n" for f in frames),
                    encoding="utf-8")
    return path


def _wal_db(path: Path, rows) -> Path:
    _db(path, rows)
    conn = sqlite3.connect(path)
    assert conn.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    conn.close()
    return path


def _listing(d: Path) -> list:
    return sorted(p.name for p in d.iterdir())


# -- S144-T-2100: stem_kind mirrors the recorder's id shape ------------------

def test_game_id_stem_mirrors_recorder_safe_id():
    assert g.GAME_ID_STEM.pattern == rec._SAFE_ID.pattern


@pytest.mark.parametrize(("stem", "kind"), [
    (STEM, "gameid"),
    ("NA1_123", "gameid"),
    ("nogameid-1700000000", "nogameid"),
    ("nogameid-abc", "other"),
    ("copy of 123", "other"),
    ("9" * 65, "other"),
])
def test_stem_kind_only_calls_recorder_shaped_stems_a_game_id(tmp_path, stem, kind):
    s = g.check(_write(tmp_path / f"{stem}.jsonl"), costs=COSTS)
    assert s["stem_kind"] == kind


def test_truth_db_never_joins_a_non_ascii_digit_stem(tmp_path):
    stem = "".join(map(chr, (0x661, 0x662, 0x663)))  # Arabic-Indic 123: isdigit() is True
    db = tmp_path / "rewind.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE matches (match_id TEXT, queue_id INTEGER,"
                 " game_mode TEXT, game_duration_s INTEGER)")
    conn.execute("CREATE TABLE participants (match_id TEXT, champion_name TEXT,"
                 " spell1_casts INTEGER, spell2_casts INTEGER, spell3_casts INTEGER,"
                 " spell4_casts INTEGER)")
    conn.execute("INSERT INTO matches VALUES (?, 420, 'CLASSIC', 1800)", ("NA1_" + stem,))
    conn.execute("INSERT INTO participants VALUES (?, 'Ahri', 2, 1, 0, 1)", ("NA1_" + stem,))
    conn.commit()
    conn.close()
    s = g.check(_write(tmp_path / f"{stem}.jsonl"), truth_db=db, costs=COSTS)
    assert s["stem_kind"] == "other"
    assert s["truth_status"] == "nogameid_stem" and s["validation"] is None


# -- S144-T-2101: the read-only DB open writes nothing next to a WAL db ------

def test_truth_db_wal_open_leaves_no_sidecar(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    db = _wal_db(d / "rewind.db", [("Ahri", _truth())])
    assert _listing(d) == ["rewind.db"]
    s = g.check(_write(tmp_path / f"{STEM}.jsonl"), truth_db=db, costs=COSTS)
    assert s["truth_status"] == "ok" and s["verdict"] == "PASS"
    assert _listing(d) == ["rewind.db"]


def test_truth_db_live_wal_content_is_read(tmp_path):
    """With a writer's sidecars present the open must see the -wal content (an
    immutable open of the main file alone would miss the row)."""
    d = tmp_path / "data"
    d.mkdir()
    db = _wal_db(d / "rewind.db", [("Garen", _truth())])
    writer = sqlite3.connect(db)
    try:
        writer.execute("PRAGMA wal_autocheckpoint=0")
        writer.execute("INSERT INTO participants (match_id, champion_name, spell1_casts,"
                       " spell2_casts, spell3_casts, spell4_casts) VALUES (?,?,?,?,?,?)",
                       ("NA1_" + STEM, "Ahri", 2, 1, 0, 1))
        writer.commit()
        assert {"rewind.db-wal", "rewind.db-shm"} <= set(_listing(d))
        s = g.check(_write(tmp_path / f"{STEM}.jsonl"), truth_db=db, costs=COSTS)
    finally:
        writer.close()
    assert s["truth_status"] == "ok" and s["verdict"] == "PASS"


def test_truth_db_lone_sidecar_is_refused_without_writing(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    db = _wal_db(d / "rewind.db", [("Ahri", _truth())])
    (d / "rewind.db-wal").write_bytes(b"")
    s = g.check(_write(tmp_path / f"{STEM}.jsonl"), truth_db=db, costs=COSTS)
    assert s["truth_status"] == "db_error"
    assert _listing(d) == ["rewind.db", "rewind.db-wal"]


def test_truth_db_hot_journal_is_refused_not_read_torn(tmp_path):
    """A crashed rollback-mode write (hot -journal) must not be read through
    immutable=1; the plain read-only open refuses it."""
    import shutil
    src = tmp_path / "src.db"
    _db(src, [("Ahri", _truth())])
    w = sqlite3.connect(src, isolation_level=None)
    w.execute("PRAGMA cache_size=1")  # spill dirty pages into the main file
    w.execute("BEGIN")
    for _ in range(3000):
        w.execute("INSERT INTO participants (match_id, champion_name) VALUES (?, ?)",
                  ("NA1_1", "x" * 200))
    w.execute("UPDATE participants SET spell1_casts = 99")
    d = tmp_path / "crash"
    d.mkdir()
    shutil.copy(src, d / "rewind.db")
    shutil.copy(f"{src}-journal", d / "rewind.db-journal")
    w.execute("ROLLBACK")
    w.close()
    s = g.check(_write(tmp_path / f"{STEM}.jsonl"), truth_db=d / "rewind.db", costs=COSTS)
    assert s["truth_status"] == "db_error" and s["validation"] is None
    assert _listing(d) == ["rewind.db", "rewind.db-journal"]


# -- S144-T-2102: an unknown champion never joins a blank participant --------

def test_unknown_champion_never_joins_a_nameless_participant(tmp_path):
    db = _db(tmp_path / "rewind.db", [(None, _truth())])
    s = g.check(_write(tmp_path / f"{STEM}.jsonl", champ=""), truth_db=db, costs=COSTS)
    assert s["verdict"] == "CHAMPION_UNKNOWN"
    assert s["truth_status"] == "champion_not_unique"
    assert s["validation"] is None


# -- S144-T-2103: a participants table without champion_name ----------------

def test_participants_without_champion_column_is_db_error(tmp_path):
    db = tmp_path / "rewind.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE matches (match_id TEXT, queue_id INTEGER,"
                 " game_mode TEXT, game_duration_s INTEGER)")
    conn.execute("CREATE TABLE participants (match_id TEXT, spell1_casts INTEGER)")
    conn.execute("INSERT INTO matches VALUES (?, 420, 'CLASSIC', 1800)", ("NA1_" + STEM,))
    conn.execute("INSERT INTO participants VALUES (?, 2)", ("NA1_" + STEM,))
    conn.commit()
    conn.close()
    s = g.check(_write(tmp_path / f"{STEM}.jsonl"), truth_db=db, costs=COSTS)
    assert s["truth_status"] == "db_error" and s["validation"] is None


# -- S144-T-2104: one line per field, strict JSON ----------------------------

def test_text_render_cannot_forge_a_line(tmp_path):
    hdr = {"kind": "header", "schema": 1, "config_key": "unknown", "patch": "16.21\nx=1",
           "ENGINE_VERSION": "9.9", "mode_key": "sr\nverdict=PASS stem_kind=gameid"}
    p = _raw_session(tmp_path / f"{STEM}.jsonl", json.dumps(hdr))
    text = g.render(g.check(p, costs=COSTS))
    lines = text.split("\n")
    assert [ln for ln in lines if ln.startswith("verdict=")] == [lines[0]]
    assert lines[0].startswith("verdict=NO_TRUTH ")
    assert not any(ln.startswith("x=1") for ln in lines)
    assert len(lines) == 9
    text.encode("ascii")
    odd = dict(COSTS, W=("MANA\nverdict=PASS", (30.0,)))
    lines2 = g.render(g.check(p, costs=odd)).split("\n")
    assert len(lines2) == 9 and sum(ln.startswith("verdict=") for ln in lines2) == 1


def _no_constant(name):
    raise ValueError(f"non-strict JSON constant {name}")


def test_json_output_is_strict(tmp_path, capsys):
    hdr = ('{"kind": "header", "schema": 1, "config_key": "unknown", "patch": NaN,'
           ' "ENGINE_VERSION": "9.9", "mode_key": Infinity}')
    p = _raw_session(tmp_path / f"{STEM}.jsonl", hdr)
    db = _db(tmp_path / "rewind.db", [("Ahri", _truth())])
    conn = sqlite3.connect(db)
    conn.execute("UPDATE matches SET game_duration_s = 1e999")  # REAL inf
    conn.commit()
    conn.close()
    assert g.main([str(p), "--truth-db", str(db), "--json"]) == 0
    out = json.loads(capsys.readouterr().out, parse_constant=_no_constant)
    assert out["patch"] is None and out["mode_key"] is None
    assert out["truth_match"]["game_duration_s"] is None
    assert out["verdict"] == "PASS"


# -- S144-T-2105: the --champion-id override is canonicalised ----------------

def test_champion_override_is_stripped(tmp_path):
    unk = _write(tmp_path / f"{STEM}.jsonl", champ="")
    s = g.check(unk, champion_id="  Ahri  ")
    assert s["champion_id"] == "Ahri"
    assert s["costs"]["Q"]["observable"] is True


def test_champion_override_display_name_joins_ddragon_row(tmp_path, monkeypatch):
    import core.archetype_picks as ap
    monkeypatch.setattr(ap, "canonical_champion_id",
                        lambda n: {"Wukong": "MonkeyKing"}.get(n, n))
    db = _db(tmp_path / "rewind.db", [("MonkeyKing", _truth())])
    unk = _write(tmp_path / f"{STEM}.jsonl", champ="")
    s = g.check(unk, truth_db=db, champion_id="Wukong", costs=COSTS)
    assert s["champion_id"] == "MonkeyKing"
    assert s["truth_status"] == "ok" and s["verdict"] == "PASS"


def test_blank_champion_override_is_no_override(tmp_path):
    s = g.check(_write(tmp_path / f"{STEM}.jsonl"), champion_id="   ", costs=COSTS)
    assert s["champion_id"] == "Ahri"


# -- S144-T-2106: a deeply nested --truth-json is exit 2, not a traceback ----

def test_deeply_nested_truth_json_is_exit_2(tmp_path, capsys):
    p = _write(tmp_path / f"{STEM}.jsonl")
    deep = tmp_path / "t.json"
    deep.write_text("[" * 200000, encoding="utf-8")
    assert g.main([str(p), "--truth-json", str(deep)]) == 2
    err = capsys.readouterr().err
    assert "RecursionError" in err and STEM not in err


# -- S144-T-2107: canonical() no longer masks a programming error ------------

def test_canonical_surfaces_an_unexpected_error(monkeypatch):
    import core.archetype_picks as ap

    def boom(_n):
        raise RuntimeError("bug in the resolver")
    monkeypatch.setattr(ap, "canonical_champion_id", boom)
    with pytest.raises(RuntimeError):
        g.canonical("Ahri")


def test_canonical_degrades_when_resolver_is_unimportable(monkeypatch):
    import builtins
    real = builtins.__import__

    def fake(name, *a, **kw):
        if name == "core.archetype_picks":
            raise ImportError("absent")
        return real(name, *a, **kw)
    monkeypatch.setattr(builtins, "__import__", fake)
    assert g.canonical(" Ahri ") == "Ahri"


def test_module_ascii_lf():
    raw = Path(g.__file__).read_bytes()
    raw.decode("ascii")
    assert b"\r" not in raw
    assert not re.search(rb"[^\x09\x0a\x20-\x7e]", raw)
