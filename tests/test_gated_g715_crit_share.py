"""tools/gated_g715_crit_share.py - the G7-15 crit-share corpus probe (s144 lane gated cycle 163).

Read-only plumbing; nothing here ticks a row or proposes a constant. Source pins
first (the engine constant the tool restates, the store's table and column, the
crit spell-name token), then the estimator on synthetic kill lists, then the
read-only CLI on a synthetic store. All data is synthetic: the match keys are
placeholders and no Riot id appears.
"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from agents.daemon_slayer import ehp
from tests._module_view import bind_module_view
from tools import gated_g715_crit_share as g

ROOT = Path(__file__).resolve().parent.parent


def _e(phys, *, spell="xbasicattack", basic=True, typ="OTHER"):
    return {"basic": basic, "magicDamage": 0, "name": "X", "participantId": 2,
            "physicalDamage": phys, "spellName": spell, "spellSlot": 64,
            "trueDamage": 0, "type": typ}


def _store(path: Path, kills):
    """A store with the scraper's two tables; ``kills`` = (json_text, mode, patch)."""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, game_mode TEXT, patch TEXT)")
    conn.execute("CREATE TABLE timeline_events (match_id TEXT, event_type TEXT, "
                 "victim_damage_json TEXT)")
    for i, (raw, mode, patch) in enumerate(kills):
        mid = f"SYNTH_{i}"
        conn.execute("INSERT INTO matches VALUES (?,?,?)", (mid, mode, patch))
        conn.execute("INSERT INTO timeline_events VALUES (?,?,?)",
                     (mid, "CHAMPION_KILL", raw))
    conn.execute("INSERT INTO timeline_events VALUES (?,?,?)",
                 ("SYNTH_X", "WARD_PLACED", json.dumps([_e(999, spell="xcritattack")])))
    conn.commit()
    conn.close()


# --- source pins -------------------------------------------------------------

def test_design_value_is_the_engine_constant():
    assert g.DESIGN_VALUE == ehp._ASSUMED_INCOMING_CRIT_SHARE


def test_store_shape_matches_the_scraper():
    src = (ROOT / "scripts" / "rewind_scraper.py").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS timeline_events" in src
    assert "victim_damage_json TEXT" in src
    assert '"victim_damage_json": json.dumps(ev.get("victimDamageReceived"' in src
    assert 'etype == "CHAMPION_KILL"' in src
    assert g.STORE_REL.as_posix() == "data/rewind_history.db"


def test_crit_token_and_source_type():
    assert g.CRIT_TOKEN == "critattack"
    assert g.CHAMPION_SOURCE_TYPE == "OTHER"


# --- estimator ---------------------------------------------------------------

def test_split_kill_sorts_physical_damage():
    k = g.split_kill([
        _e(100),                                              # AA
        _e(60, spell="XCritAttack"),                          # crit AA (case folded)
        _e(40, spell="jinxqcritattack", basic=False),         # crit, not basic
        _e(30, spell="yunaraqcrit", basic=False),             # crit-named other
        _e(70, spell="xq", basic=False),                      # ability
        _e(500, spell="xcritattack", typ="MINION"),           # not champion sourced
        _e(0, spell="xcritattack"),                           # zero
        _e("bad", spell="xcritattack"),                       # unparsable
        "not a dict",
    ])
    assert k == {"phys": 300.0, "crit": 100.0, "aa": 160.0, "crit_named_other": 30.0}


def test_measure_pooled_heavy_and_distribution(monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 2)
    rows = [
        (json.dumps([_e(100), _e(100, spell="xcritattack")]), "CLASSIC", "16.13.1"),
        (json.dumps([_e(200, spell="xq", basic=False)]), "ARAM", "15.4.2"),
        ("{not json", "ARAM", "15.4.2"),
        ("[]", "ARAM", "15.4.2"),
        (json.dumps([_e(0)]), "ARAM", None),
    ]
    r = g.measure(rows)
    assert r["ready"] == "READY"
    assert r["stats"] == {"rows": 5, "bad_json": 1, "empty": 1,
                          "kills_with_phys": 2, "kills_with_crit": 1}
    assert r["pooled"]["crit_share"] == 0.25
    assert r["pooled"]["aa_share"] == 0.5
    assert r["pooled"]["crit_of_aa"] == 0.5
    assert r["crit_heavy"]["crit_share"] == 0.5
    assert r["crit_heavy"]["kills"] == 1
    assert r["per_kill_crit_share"]["n"] == 2
    assert r["per_kill_crit_share"]["mean"] == 0.25
    assert r["design_value_percentile"] == 0.5
    assert r["design_over_pooled"] == 2.0
    assert r["by_mode"]["CLASSIC"]["crit_share"] == 0.5
    assert r["by_mode"]["ARAM"]["crit_share"] == 0.0
    assert set(r["by_patch"]) == {"16.13", "15.4"}


def test_measure_thin_and_no_crit_token(monkeypatch):
    rows = [(json.dumps([_e(100)]), "CLASSIC", "16.13.1")]
    assert g.measure(rows)["ready"] == "THIN"
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    r = g.measure(rows)
    assert r["ready"] == "NO_CRIT_TOKEN"
    assert r["pooled"]["crit_share"] == 0.0
    assert r["design_over_pooled"] is None


def test_measure_empty_input_is_thin():
    r = g.measure([])
    assert r["ready"] == "THIN"
    assert r["pooled"]["crit_share"] is None
    assert r["per_kill_crit_share"] == {"n": 0}
    assert r["design_value_percentile"] is None


# --- CLI ---------------------------------------------------------------------

def test_cli_absent_store_exits_2(tmp_path, capsys):
    assert g.main(["--data-root", str(tmp_path)]) == 2
    assert "store absent" in capsys.readouterr().err


def test_cli_unreadable_store_exits_2(tmp_path, capsys):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "rewind_history.db").write_bytes(b"not a sqlite file at all" * 8)
    assert g.main(["--data-root", str(tmp_path)]) == 2
    assert "store unreadable" in capsys.readouterr().err


def test_cli_ready_json_prints_no_ids_and_leaves_store_unchanged(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(g, "MIN_EVENTS", 2)
    (tmp_path / "data").mkdir()
    db = tmp_path / "data" / "rewind_history.db"
    _store(db, [
        (json.dumps([_e(100), _e(100, spell="xcritattack")]), "CLASSIC", "16.13.1"),
        (json.dumps([_e(200)]), "ARAM", "15.4.2"),
    ])
    before = db.read_bytes()
    assert g.main(["--data-root", str(tmp_path), "--json"]) == 0
    out = capsys.readouterr().out
    r = json.loads(out)
    assert r["ready"] == "READY"
    assert r["pooled"]["crit_share"] == 0.25
    assert r["stats"]["rows"] == 2  # the WARD_PLACED row is not a kill
    assert "SYNTH_" not in out
    assert db.read_bytes() == before


def test_cli_text_and_thin_exit_1(tmp_path, capsys):
    (tmp_path / "data").mkdir()
    _store(tmp_path / "data" / "rewind_history.db",
           [(json.dumps([_e(100, spell="xcritattack")]), "CLASSIC", "16.13.1")])
    assert g.main(["--data-root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert out.startswith("ready THIN")
    assert "mode CLASSIC: crit 1.0" in out


def test_read_store_on_an_empty_store_is_thin(tmp_path):
    db = tmp_path / "s.db"
    _store(db, [])
    r = g.read_store(db)
    assert r["ready"] == "THIN"
    assert r["stats"]["rows"] == 0


def _refusing_connect_spy(refused):
    """A sqlite3.connect stand-in that tries one write on the real connection.

    S144-G-159: proves the connection the probe opens CANNOT write (behaviour,
    not a text pin of the URI). Bound with bind_module_view, so only the probe
    module's own ``sqlite3`` name sees it (RM-801 scoped form)."""
    def connect(*args, **kwargs):
        conn = sqlite3.connect(*args, **kwargs)
        try:
            conn.execute("CREATE TABLE s144_g159_probe (x INTEGER)")
        except sqlite3.OperationalError as exc:
            refused.append(str(exc))
        else:
            refused.append(None)
        return conn
    return connect


def test_read_store_connection_refuses_writes(tmp_path, monkeypatch):
    db = tmp_path / "s.db"
    _store(db, [(json.dumps([_e(100)]), "CLASSIC", "16.13.1")])
    before = db.read_bytes()
    refused: list = []
    bind_module_view(monkeypatch, g, "sqlite3", connect=_refusing_connect_spy(refused))
    r = g.read_store(db)
    assert r["stats"]["rows"] == 1
    assert len(refused) == 1
    assert refused[0] is not None and "readonly" in refused[0]
    assert db.read_bytes() == before
