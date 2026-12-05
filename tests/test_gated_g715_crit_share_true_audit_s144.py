"""tools/gated_g715_crit_share.py - s144 true-audit cycle 602 (S144-T-2464..2470).

The G7-15 crit-share probe reads victimDamageReceived lists the rewind scraper
copied out of Riot timelines - bytes RC did not author. Before this audit one
junk number or one junk row could end the whole run or quietly poison every
pooled share. Each test is named for the weakness it pins; all data is
synthetic (placeholder match keys, no Riot id).
"""
from __future__ import annotations

import json
import math
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from tools import gated_g715_crit_share as g

ROOT = Path(__file__).resolve().parent.parent


def _e(phys, *, spell="xbasicattack", basic=True):
    return {"basic": basic, "physicalDamage": phys, "spellName": spell,
            "type": "OTHER"}


def _row(entries, mode="CLASSIC", patch="16.13.1"):
    return (json.dumps(entries), mode, patch)


def _finite_tree(obj) -> bool:
    if isinstance(obj, float):
        return math.isfinite(obj)
    if isinstance(obj, dict):
        return all(_finite_tree(v) for v in obj.values())
    if isinstance(obj, list):
        return all(_finite_tree(v) for v in obj)
    return True


# --- S144-T-2464: a junk physicalDamage is no reading -----------------------

@pytest.mark.parametrize("raw_value", [
    "NaN", "Infinity", "-Infinity", "1e400",
], ids=["nan-token", "inf-token", "neg-inf-token", "overflow-literal"])
def test_non_finite_damage_token_is_no_reading(raw_value):
    raw = ('[{"type": "OTHER", "physicalDamage": VALUE, "spellName": "xcritattack",'
           ' "basic": true}, {"type": "OTHER", "physicalDamage": 100,'
           ' "spellName": "xq", "basic": false}]').replace("VALUE", raw_value)
    k = g.split_kill(json.loads(raw))
    assert k == {"phys": 100.0, "crit": 0.0, "aa": 0.0, "crit_named_other": 0.0}


def test_int_past_float_range_is_no_reading_not_overflow():
    k = g.split_kill([_e(10 ** 400), _e(50)])
    assert k["phys"] == 50.0


@pytest.mark.parametrize("value", [True, "5", "nan", "inf", b"5", [5], {"v": 5}],
                         ids=["bool", "str-num", "str-nan", "str-inf", "bytes",
                              "list", "dict"])
def test_non_number_damage_is_no_reading(value):
    k = g.split_kill([_e(value, spell="xcritattack"), _e(40)])
    assert k == {"phys": 40.0, "crit": 0.0, "aa": 40.0, "crit_named_other": 0.0}


def test_entry_above_the_damage_cap_is_no_reading():
    k = g.split_kill([_e(g.MAX_ENTRY_DAMAGE + 1), _e(g.MAX_ENTRY_DAMAGE)])
    assert k["phys"] == float(g.MAX_ENTRY_DAMAGE)


def test_int_and_float_damage_still_count():
    k = g.split_kill([_e(10), _e(2.5, spell="xcritattack")])
    assert k == {"phys": 12.5, "crit": 2.5, "aa": 12.5, "crit_named_other": 0.0}


# --- S144-T-2465: huge finite damage never crashes the aggregate ------------

def test_huge_finite_damage_never_raises_out_of_measure(monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    rows = [_row([_e(1e308, spell="xcritattack")]), _row([_e(1e308)]),
            _row([_e(100, spell="xcritattack")])]
    r = g.measure(rows)
    assert r["stats"]["kills_with_phys"] == 1
    assert r["pooled"]["crit_share"] == 1.0
    assert _finite_tree(r)
    json.dumps(r, allow_nan=False)


def test_nan_row_never_raises_and_never_poisons_the_pool(monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    rows = [('[{"type": "OTHER", "physicalDamage": NaN, "spellName": "x"}]',
             "CLASSIC", "16.13.1"),
            _row([_e(100), _e(100, spell="xcritattack")])]
    r = g.measure(rows)
    assert r["pooled"]["crit_share"] == 0.5
    assert r["per_kill_crit_share"]["n"] == 1
    json.dumps(r, allow_nan=False)


# --- S144-T-2466: a non-str spellName is never read as a crit ---------------

@pytest.mark.parametrize("spell", [{"n": "xcritattack"}, ["xcritattack"], 7, None],
                         ids=["dict", "list", "int", "none"])
def test_non_str_spell_name_is_not_a_crit(spell):
    k = g.split_kill([_e(30, spell=spell)])
    assert k == {"phys": 30.0, "crit": 0.0, "aa": 30.0, "crit_named_other": 0.0}


# --- S144-T-2467: a row too deep for json is one bad row --------------------

def test_too_deep_row_is_bad_json_not_a_dead_run(monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    deep = "[" * 200000 + "]" * 200000
    r = g.measure([(deep, "CLASSIC", "16.13.1"),
                   _row([_e(100, spell="xcritattack")])])
    assert r["stats"]["bad_json"] == 1
    assert r["stats"]["kills_with_phys"] == 1


# --- S144-T-2468: one non-UTF-8 row never voids the whole store -------------

def _store(path: Path, raws):
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE matches (match_id TEXT, game_mode TEXT, patch TEXT)")
    conn.execute("CREATE TABLE timeline_events (match_id TEXT, event_type TEXT, "
                 "victim_damage_json TEXT)")
    conn.execute("INSERT INTO matches VALUES ('SYNTH_0', 'CLASSIC', '16.13.1')")
    for raw in raws:
        if isinstance(raw, bytes):
            conn.execute("INSERT INTO timeline_events VALUES "
                         "('SYNTH_0', 'CHAMPION_KILL', CAST(? AS TEXT))", (raw,))
        else:
            conn.execute("INSERT INTO timeline_events VALUES "
                         "('SYNTH_0', 'CHAMPION_KILL', ?)", (raw,))
    conn.commit()
    conn.close()


def test_invalid_utf8_row_is_one_bad_row(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    db = tmp_path / "s.db"
    _store(db, [b"[\xff]", json.dumps([_e(100, spell="xcritattack")])])
    r = g.read_store(db)
    assert r["stats"]["rows"] == 2
    assert r["stats"]["bad_json"] == 1
    assert r["ready"] == "READY"


def test_invalid_utf8_mode_is_never_printed(tmp_path, monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    db = tmp_path / "s.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE matches (match_id TEXT, game_mode TEXT, patch TEXT)")
    conn.execute("CREATE TABLE timeline_events (match_id TEXT, event_type TEXT, "
                 "victim_damage_json TEXT)")
    conn.execute("INSERT INTO matches VALUES ('SYNTH_0', CAST(? AS TEXT), '16.13.1')",
                 (b"CL\xffASSIC",))
    conn.execute("INSERT INTO timeline_events VALUES ('SYNTH_0', 'CHAMPION_KILL', ?)",
                 (json.dumps([_e(100, spell="xcritattack")]),))
    conn.commit()
    conn.close()
    r = g.read_store(db)
    assert list(r["by_mode"]) == ["<str>"]


# --- S144-T-2469: mode / patch labels never print foreign content -----------

@pytest.mark.parametrize(("mode", "label"), [
    ("CLASSIC", "CLASSIC"), ("TUTORIAL_MODULE_1", "TUTORIAL_MODULE_1"),
    (None, "unknown"), ("", "unknown"),
    ("Some Player#EUW", "<str>"), ("x" * 65, "<str>"), ("CL\u00e9", "<str>"),
    (b"CLASSIC", "<bytes>"), (7, "<number>"), (2.5, "<number>"), (True, "<bool>"),
], ids=["classic", "tutorial", "none", "empty", "riot-id-like", "too-long",
        "non-ascii", "bytes", "int", "float", "bool"])
def test_mode_label(mode, label):
    r = g.measure([_row([_e(100)], mode=mode)])
    assert list(r["by_mode"]) == [label]


@pytest.mark.parametrize(("patch", "key"), [
    ("16.13.1", "16.13"), ("16.13.123.4567", "16.13"), ("15.4", "15.4"),
    (None, "unknown"), ("", "unknown"), ("16", "unknown"),
    ("Some Name.Other", "unknown"), ("16.x3", "unknown"), (b"16.13.1", "unknown"),
    (16.13, "unknown"), ("\u0661\u0666.13", "unknown"),
], ids=["three", "four", "two", "none", "empty", "one", "words", "letter",
        "bytes", "float", "non-ascii-digit"])
def test_patch_key(patch, key):
    assert g._patch_key(patch) == key


def test_text_report_is_ascii_for_any_mode(monkeypatch):
    monkeypatch.setattr(g, "MIN_EVENTS", 1)
    r = g.measure([_row([_e(100, spell="xcritattack")], mode="CL\u00e9\u2014")])
    g._text(r).encode("ascii")


# --- S144-T-2470: a usage error is REFUSED (3), not "store absent" (2) ------

def test_usage_error_exits_refused_not_store_absent(capsys):
    assert g.main(["--no-such-flag"]) == g.EXIT_REFUSED == 3
    assert "REFUSED" in capsys.readouterr().err


def test_help_still_exits_0(capsys):
    assert g.main(["--help"]) == 0
    assert "usage" in capsys.readouterr().out


def test_parser_builds_under_python_OO(tmp_path):
    proc = subprocess.run(
        [sys.executable, "-OO", str(ROOT / "tools" / "gated_g715_crit_share.py"),
         "--data-root", str(tmp_path)],
        capture_output=True, text=True, timeout=120, cwd=str(ROOT),
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    assert proc.returncode == 2, proc.stderr
    assert "store absent" in proc.stderr


def test_docstring_states_exit_3():
    assert "3 = REFUSED" in (g.__doc__ or "")
