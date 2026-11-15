"""s144 true-audit cycle 470 - core/pro_match_index.py.

Each test reproduces one weakness measured on the module before this cycle's
rewrite (S144-T-1746..1750). Every fixture is synthetic and built in tmp_path:
no real roster, Riot ID or match id is read, so nothing here skips on a clean
checkout (the oracle tests in tests/test_pro_match_index.py need the operator's
own files and skip without them).

- S144-T-1746: ``same_team`` read True when the operator was ABSENT from a match
  and the pro's team_id was NULL (``None == None``).
- S144-T-1747: the db path went into the SQLite URI raw, so a ``?`` in it could
  replace ``mode=ro`` (a ``?mode=rwc`` suffix CREATED a file), and a ``#`` or a
  ``%`` opened a different file than the one named.
- S144-T-1748: Riot IDs were matched with SQLite ``lower()`` (ASCII only), a
  roster row's whitespace around ``#`` was kept, and a blank name / tagline
  joined on every participant row with a blank Riot ID.
- S144-T-1749: the .xlsx reader shifted columns on a sparse row, lost inline
  strings, raised KeyError on a workbook with no shared-strings part and a bare
  IndexError on a bad shared index, and read a part of any decompressed size.
- S144-T-1750: ``describe_matches`` read a str as one id per character and
  raised "too many SQL variables" past SQLite's bound-parameter limit.
"""

from __future__ import annotations

import sqlite3
import zipfile
from pathlib import Path

import pytest

from core import pro_match_index as pmi

_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

# Built with chr() so this file stays 7-bit ASCII. U+00D6 / U+00F6 are O and o
# with a diaeresis: one letter in two cases that SQLite's lower() never folds.
_O_UPPER = chr(0xD6)
_O_LOWER = chr(0xF6)


def _pro(name: str = "ProCarry", tag: str = "NA1", label: str = "P") -> dict:
    return {
        "riot_id": f"{name}#{tag}",
        "game_name": name,
        "tagline": tag,
        "pro_name": label,
        "role_team": "MID / Example",
    }


def _make_db(path: Path, participants, matches=()) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "CREATE TABLE participants ("
            "match_id TEXT, team_id INTEGER, "
            "riot_id_game_name TEXT, riot_id_tagline TEXT)"
        )
        conn.execute(
            "CREATE TABLE matches (match_id TEXT, queue_id INTEGER, patch TEXT, "
            "game_creation_ts INTEGER, has_stats INTEGER, has_timeline INTEGER)"
        )
        conn.executemany("INSERT INTO participants VALUES (?, ?, ?, ?)", participants)
        conn.executemany("INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?)", matches)
        conn.commit()
    finally:
        conn.close()
    return path


def _op() -> str:
    return pmi.OPERATOR_GAME_NAME


# --- S144-T-1746: same_team needs a KNOWN, equal team on both sides ---------


def test_null_pro_team_with_operator_absent_is_not_same_team(tmp_path):
    db = _make_db(tmp_path / "h.db", [("NA1_1", None, "ProCarry", "NA1")])
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=False)
    assert found["NA1_1"][0]["same_team"] is False
    assert pmi.find_pro_matches(db, [_pro()], same_team_only=True) == {}


def test_null_team_on_both_sides_is_not_same_team(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [("NA1_1", None, _op(), "x"), ("NA1_1", None, "ProCarry", "NA1")],
    )
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=False)
    assert found["NA1_1"][0]["same_team"] is False


def test_operator_on_two_teams_in_one_match_is_not_same_team(tmp_path):
    """Duplicate operator rows that disagree leave the operator's team unknown."""
    db = _make_db(
        tmp_path / "h.db",
        [
            ("NA1_1", 200, _op(), "x"),
            ("NA1_1", 100, _op(), "y"),
            ("NA1_1", 100, "ProCarry", "NA1"),
        ],
    )
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=False)
    assert found["NA1_1"][0]["same_team"] is False


def test_duplicate_agreeing_operator_rows_still_share_the_team(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [
            ("NA1_1", 100, _op(), "x"),
            ("NA1_1", 100, _op(), "x"),
            ("NA1_1", 100, "ProCarry", "NA1"),
        ],
    )
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=True)
    assert found["NA1_1"][0]["same_team"] is True


# --- S144-T-1747: the db path is a FILE path, never URI syntax --------------


def test_query_string_in_db_path_cannot_reopen_read_write(tmp_path):
    target = tmp_path / "new.db"
    with pytest.raises(sqlite3.OperationalError):
        pmi.find_pro_matches(str(target) + "?mode=rwc&x=", [])
    assert not target.exists()
    with pytest.raises(sqlite3.OperationalError):
        pmi.describe_matches(str(target) + "?mode=rwc&x=", ["NA1_1"])
    assert not target.exists()


@pytest.mark.parametrize("dirname", ["a#b", "p%41q", "s p"])
def test_uri_special_characters_in_db_path_open_that_exact_file(tmp_path, dirname):
    db = _make_db(
        tmp_path / dirname / "h.db",
        [("NA1_1", 100, _op(), "x"), ("NA1_1", 100, "ProCarry", "NA1")],
        [("NA1_1", 420, "15.1", 1, 1, 1)],
    )
    assert set(pmi.find_pro_matches(db, [_pro()])) == {"NA1_1"}
    assert pmi.describe_matches(db, ["NA1_1"])["NA1_1"]["queue_id"] == 420


def test_reader_never_writes_the_database(tmp_path):
    db = _make_db(tmp_path / "h.db", [("NA1_1", 100, "ProCarry", "NA1")])
    before = db.read_bytes()
    pmi.find_pro_matches(db, [_pro()], same_team_only=False)
    pmi.describe_matches(db, ["NA1_1"])
    assert db.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["h.db"]


# --- S144-T-1748: Riot ID matching is caseless, trimmed and never blank -----


def test_pro_match_is_caseless_beyond_ascii(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [("NA1_1", 100, _op(), "x"), ("NA1_1", 100, "PR" + _O_UPPER, "NA1")],
    )
    found = pmi.find_pro_matches(db, [_pro("pr" + _O_LOWER)], same_team_only=True)
    assert set(found) == {"NA1_1"}


def test_operator_match_is_caseless_beyond_ascii(tmp_path, monkeypatch):
    # SQLite lower() folds ASCII only, so it maps the upper-case spelling to
    # O-diaeresis + "laf", never to the operator's lower-case spelling.
    monkeypatch.setattr(pmi, "OPERATOR_GAME_NAME", _O_LOWER + "laf")
    db = _make_db(
        tmp_path / "h.db",
        [("NA1_1", 100, _O_UPPER + "LAF", "x"), ("NA1_1", 100, "ProCarry", "NA1")],
    )
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=True)
    assert found["NA1_1"][0]["same_team"] is True


def test_blank_roster_identity_never_joins_on_blank_participants(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [
            ("NA1_1", 100, _op(), "x"),
            ("NA1_1", 100, "", ""),
            ("NA1_1", 100, None, None),
            ("NA1_1", 100, "ProCarry", ""),
        ],
    )
    roster = [_pro("", ""), _pro("  ", " "), _pro("ProCarry", "")]
    assert pmi.find_pro_matches(db, roster, same_team_only=False) == {}


def test_roster_whitespace_is_trimmed_before_the_join(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [("NA1_1", 100, _op(), "x"), ("NA1_1", 100, "ProCarry", "NA1")],
    )
    found = pmi.find_pro_matches(db, [_pro(" ProCarry ", " NA1 ")])
    assert set(found) == {"NA1_1"}


def test_null_and_non_text_participant_rows_are_skipped(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [
            (None, 100, "ProCarry", "NA1"),
            ("NA1_1", 100, None, "NA1"),
            ("NA1_2", 100, 5, 7),
            ("NA1_3", 100, "ProCarry", "NA1"),
        ],
    )
    found = pmi.find_pro_matches(db, [_pro()], same_team_only=False)
    assert set(found) == {"NA1_3"}


def test_wrong_shaped_roster_is_a_type_error(tmp_path):
    db = _make_db(tmp_path / "h.db", [("NA1_1", 100, "ProCarry", "NA1")])
    with pytest.raises(TypeError):
        pmi.find_pro_matches(db, "ProCarry#NA1")
    with pytest.raises(TypeError):
        pmi.find_pro_matches(db, [None])


def test_any_iterable_roster_is_accepted(tmp_path):
    db = _make_db(tmp_path / "h.db", [("NA1_1", 100, "ProCarry", "NA1")])
    found = pmi.find_pro_matches(db, (p for p in [_pro()]), same_team_only=False)
    assert set(found) == {"NA1_1"}


def test_non_text_roster_identity_is_skipped(tmp_path):
    db = _make_db(tmp_path / "h.db", [("NA1_1", 100, "ProCarry", "NA1")])
    row = _pro()
    row["game_name"] = 5
    assert pmi.find_pro_matches(db, [row], same_team_only=False) == {}


def test_pro_rows_keep_roster_then_db_order(tmp_path):
    db = _make_db(
        tmp_path / "h.db",
        [
            ("NA1_2", 100, "B", "NA1"),
            ("NA1_1", 100, "A", "NA1"),
            ("NA1_2", 200, "A", "NA1"),
        ],
    )
    found = pmi.find_pro_matches(
        db, [_pro("A", "NA1", "pa"), _pro("B", "NA1", "pb")], same_team_only=False
    )
    assert list(found) == ["NA1_1", "NA1_2"]
    assert [p["pro_name"] for p in found["NA1_2"]] == ["pa", "pb"]


# --- S144-T-1749: the .xlsx reader --------------------------------------------


def _xlsx(path: Path, rows_xml: str, shared=None, extra=None) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        if shared is not None:
            body = "".join(f"<si><t>{s}</t></si>" for s in shared)
            z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{_NS}">{body}</sst>')
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{_NS}"><sheetData>{rows_xml}</sheetData></worksheet>',
        )
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path


_HEADER = '<row r="1"><c r="A1" t="s"><v>0</v></c></row>'


def test_sparse_row_keeps_each_cell_in_its_column(tmp_path):
    x = _xlsx(
        tmp_path / "r.xlsx",
        _HEADER + '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="C2" t="s"><v>2</v></c></row>',
        ["H", "Faker#KR1", "FakerName"],
    )
    (row,) = pmi.load_pro_roster(x)
    assert row["role_team"] == ""
    assert row["pro_name"] == "FakerName"


def test_inline_strings_are_read(tmp_path):
    x = _xlsx(
        tmp_path / "r.xlsx",
        '<row r="1"><c r="A1" t="inlineStr"><is><t>H</t></is></c></row>'
        '<row r="2"><c r="A2" t="inlineStr"><is><r><t>Fa</t></r><r><t>ker#KR1</t></r></is></c>'
        '<c r="B2" t="inlineStr"><is><t>MID</t></is></c></row>',
    )
    (row,) = pmi.load_pro_roster(x)
    assert (row["game_name"], row["tagline"], row["role_team"]) == ("Faker", "KR1", "MID")


def test_phonetic_runs_are_not_part_of_a_shared_string(tmp_path):
    x = tmp_path / "r.xlsx"
    with zipfile.ZipFile(x, "w") as z:
        z.writestr(
            "xl/sharedStrings.xml",
            f'<sst xmlns="{_NS}"><si><t>H</t></si>'
            "<si><r><t>Fa</t></r><r><t>ker#KR1</t></r><rPh><t>XX</t></rPh></si></sst>",
        )
        z.writestr(
            "xl/worksheets/sheet1.xml",
            f'<worksheet xmlns="{_NS}"><sheetData>{_HEADER}'
            '<row r="2"><c r="A2" t="s"><v>1</v></c></row></sheetData></worksheet>',
        )
    (row,) = pmi.load_pro_roster(x)
    assert row["riot_id"] == "Faker#KR1"


def test_malformed_xml_part_is_a_value_error(tmp_path):
    x = tmp_path / "r.xlsx"
    with zipfile.ZipFile(x, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<worksheet><sheetData>")
    with pytest.raises(ValueError, match="well-formed"):
        pmi.load_pro_roster(x)


def test_cells_without_a_reference_fill_left_to_right(tmp_path):
    x = _xlsx(
        tmp_path / "r.xlsx",
        _HEADER + '<row><c t="s"><v>1</v></c><c t="s"><v>2</v></c></row>',
        ["H", "Faker#KR1", "MID"],
    )
    (row,) = pmi.load_pro_roster(x)
    assert row["role_team"] == "MID"


@pytest.mark.parametrize("index", ["9", "-1", "x", "1.5"])
def test_bad_shared_string_index_is_a_value_error(tmp_path, index):
    x = _xlsx(
        tmp_path / "r.xlsx",
        _HEADER + f'<row r="2"><c r="A2" t="s"><v>{index}</v></c></row>',
        ["H", "Faker#KR1"],
    )
    with pytest.raises(ValueError, match="shared string"):
        pmi.load_pro_roster(x)


def test_out_of_order_or_out_of_range_cell_reference_is_a_value_error(tmp_path):
    back = _xlsx(
        tmp_path / "b.xlsx",
        _HEADER + '<row r="2"><c r="B2" t="s"><v>0</v></c><c r="A2" t="s"><v>0</v></c></row>',
        ["H"],
    )
    with pytest.raises(ValueError, match="cell"):
        pmi.load_pro_roster(back)
    wide = _xlsx(
        tmp_path / "w.xlsx",
        _HEADER + '<row r="2"><c r="ZZZZ2" t="s"><v>0</v></c></row>',
        ["H"],
    )
    with pytest.raises(ValueError, match="cell"):
        pmi.load_pro_roster(wide)


def test_column_past_xfd_is_refused_and_xfd_is_read(tmp_path):
    past = _xlsx(
        tmp_path / "p.xlsx",
        _HEADER + '<row r="2"><c r="XFE2" t="s"><v>0</v></c></row>',
        ["H"],
    )
    with pytest.raises(ValueError, match="last column"):
        pmi.load_pro_roster(past)
    last = _xlsx(
        tmp_path / "l.xlsx",
        _HEADER
        + '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="XFD2" t="s"><v>0</v></c></row>',
        ["H", "Faker#KR1"],
    )
    (row,) = pmi.load_pro_roster(last)
    assert row["riot_id"] == "Faker#KR1"


def test_doctype_in_a_part_is_refused(tmp_path):
    x = tmp_path / "r.xlsx"
    with zipfile.ZipFile(x, "w") as z:
        z.writestr(
            "xl/worksheets/sheet1.xml",
            '<?xml version="1.0"?><!DOCTYPE w [<!ENTITY a "aaaa">]>'
            f'<worksheet xmlns="{_NS}"><sheetData/></worksheet>',
        )
    with pytest.raises(ValueError, match="DOCTYPE"):
        pmi.load_pro_roster(x)


def test_oversized_part_is_refused(tmp_path, monkeypatch):
    x = _xlsx(
        tmp_path / "r.xlsx",
        _HEADER + '<row r="2"><c r="A2" t="s"><v>1</v></c></row>',
        ["H", "Faker#KR1"],
    )
    monkeypatch.setattr(pmi, "_MAX_PART_BYTES", 64)
    with pytest.raises(ValueError, match="larger than"):
        pmi.load_pro_roster(x)


def test_missing_worksheet_is_a_value_error(tmp_path):
    x = tmp_path / "r.xlsx"
    with zipfile.ZipFile(x, "w") as z:
        z.writestr("xl/other.xml", "<a/>")
    with pytest.raises(ValueError, match="sheet1"):
        pmi.load_pro_roster(x)


def test_roster_trims_the_riot_id_and_skips_half_ids(tmp_path):
    x = _xlsx(
        tmp_path / "r.xlsx",
        _HEADER
        + "".join(
            f'<row r="{i}"><c r="A{i}" t="s"><v>{i - 1}</v></c></row>' for i in range(2, 6)
        ),
        ["H", " Name #NA1 ", "#NA1", "Name#", "  #  "],
    )
    rows = pmi.load_pro_roster(x)
    assert [(r["riot_id"], r["game_name"], r["tagline"]) for r in rows] == [
        ("Name#NA1", "Name", "NA1")
    ]


# --- S144-T-1750: describe_matches input --------------------------------------


def test_describe_matches_refuses_a_bare_string(tmp_path):
    db = _make_db(tmp_path / "h.db", [], [("M", 420, "15.1", 1, 1, 1)])
    with pytest.raises(TypeError):
        pmi.describe_matches(db, "M1")
    with pytest.raises(TypeError):
        pmi.describe_matches(db, ["NA1_1", 5])


def test_describe_matches_handles_more_ids_than_sqlite_binds(tmp_path):
    ids = [f"NA1_{i}" for i in range(40000)]
    db = _make_db(
        tmp_path / "h.db",
        [],
        [("NA1_7", 420, "15.1", 1, 1, 1), ("NA1_39999", 450, "15.1", 2, 1, 0)],
    )
    meta = pmi.describe_matches(db, ids + ["NA1_7"])
    assert set(meta) == {"NA1_7", "NA1_39999"}
    assert meta["NA1_39999"]["has_timeline"] == 0


def test_describe_matches_empty_never_opens_the_db(tmp_path):
    assert pmi.describe_matches(tmp_path / "absent.db", []) == {}
    assert pmi.describe_matches(tmp_path / "absent.db", ()) == {}
    assert not (tmp_path / "absent.db").exists()
