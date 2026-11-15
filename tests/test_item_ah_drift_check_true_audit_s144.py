"""True-audit (s144) of ops/audit/item_ah_drift_check.py.

The checker parses a DDragon item.json RC did not author. Before this audit a
malformed catalog crashed it with a traceback, and a crash exits 1 - the same
code the tool uses for DRIFT - so a caller could not tell a broken input from a
real registry drift. Each test below was red on the pre-audit module.

  S144-T-1681  a malformed AH number ("." / "1.2.3") is UNPARSED, not a crash
  S144-T-1682  a malformed row, description or item id is UNPARSED, not a crash
  S144-T-1683  a stats block whose AH lines are not exactly one parsed line is
               UNPARSED (a second or qualified AH line was silently dropped)
  S144-T-1684  every input error exits 2 with a stderr line, never 1
  S144-T-1685  main reads and parses the catalog once; a non-string name prints
  S144-T-1686  _load_pin does not grow sys.path on every call

Synthetic item ids only. ASCII only.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

import ops.audit.item_ah_drift_check as ahc

_BUY = "<mainText><stats><attention>15</attention> Ability Haste</stats></mainText>"
_ORNN = (
    "<mainText><stats><ornnBonus>20</ornnBonus> Ability Haste<br>"
    "<ornnBonus>50</ornnBonus> Armor</stats></mainText>"
)


def _write(tmp_path: Path, blob, name: str = "item.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(blob), encoding="utf-8")
    return p


def _rows(tmp_path: Path, rows: dict) -> Path:
    return _write(tmp_path, {"version": "0.0.0", "data": rows})


def _run_main(monkeypatch, argv: list[str]) -> int:
    monkeypatch.setattr(ahc, "_load_pin", dict)
    monkeypatch.setattr("sys.argv", ["item_ah_drift_check.py", *argv])
    return ahc.main()


# ------------------------------------------------------------- S144-T-1681


@pytest.mark.parametrize("num", [".", "1.2.3", "..5"])
def test_malformed_ah_number_is_unparsed_not_a_crash(tmp_path: Path, num: str) -> None:
    desc = f"<stats><attention>{num}</attention> Ability Haste</stats>"
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": desc}, "3100": {"description": _BUY}}))
    assert cls.unparsed == ["1001"]
    assert cls.buyable == {"3100": 15.0}


def test_malformed_ornn_ah_number_is_unparsed(tmp_path: Path) -> None:
    desc = "<stats><ornnBonus>2.0.1</ornnBonus> Ability Haste</stats>"
    cls = ahc.classify_ddragon(_rows(tmp_path, {"228001": {"description": desc}}))
    assert cls.unparsed == ["228001"]
    assert cls.ornn_excluded == {}


def test_decimal_ah_value_still_parses(tmp_path: Path) -> None:
    desc = "<stats><attention>12.5</attention> Ability Haste</stats>"
    assert ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": desc}})).buyable == {"1001": 12.5}


# ------------------------------------------------------------- S144-T-1682


def test_non_dict_row_is_unparsed(tmp_path: Path) -> None:
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": "junk", "1002": None, "3100": {"description": _BUY}}))
    assert cls.unparsed == ["1001", "1002"]
    assert cls.buyable == {"3100": 15.0}


def test_non_string_description_is_unparsed(tmp_path: Path) -> None:
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": ["<stats>"]}, "1002": {"description": 7}}))
    assert cls.unparsed == ["1001", "1002"]


def test_missing_or_null_description_reads_as_no_ah_line(tmp_path: Path) -> None:
    # Unchanged contract: an item with no description simply carries no AH line.
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {}, "1002": {"description": None}}))
    assert cls.unparsed == [] and cls.buyable == {} and cls.ornn_excluded == {}


def test_non_numeric_item_id_is_sorted_not_a_crash(tmp_path: Path) -> None:
    odd = "<stats><rare>1</rare> Ability Haste</stats>"
    cls = ahc.classify_ddragon(_rows(tmp_path, {"x1": {"description": odd}, "20": {"description": odd},
                                                "3": {"description": odd}}))
    assert cls.unparsed == ["3", "20", "x1"]


@pytest.mark.parametrize("blob", [[], {"version": "1"}, {"data": []}, {"data": None}, "text"])
def test_wrong_top_level_shape_raises_catalog_error(tmp_path: Path, blob) -> None:
    with pytest.raises(ahc.CatalogError):
        ahc.classify_ddragon(_write(tmp_path, blob))


# ------------------------------------------------------------- S144-T-1683


def test_second_qualified_ah_line_is_not_silently_dropped(tmp_path: Path) -> None:
    desc = ("<stats><attention>10</attention> Ability Haste<br>"
            "<attention>5</attention> Ultimate Ability Haste</stats>")
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": desc}}))
    assert cls.unparsed == ["1001"]
    assert cls.buyable == {}


def test_two_plain_ah_lines_are_ambiguous_and_unparsed(tmp_path: Path) -> None:
    desc = ("<stats><attention>10</attention> Ability Haste<br>"
            "<attention>5</attention> Ability Haste</stats>")
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": desc}}))
    assert cls.unparsed == ["1001"]


def test_ornn_block_with_a_second_ah_line_is_unparsed(tmp_path: Path) -> None:
    desc = ("<stats><ornnBonus>20</ornnBonus> Ability Haste<br>"
            "<ornnBonus>8</ornnBonus> Basic Ability Haste</stats><ornnBonus>")
    cls = ahc.classify_ddragon(_rows(tmp_path, {"228001": {"description": desc}}))
    assert cls.unparsed == ["228001"]


def test_single_ah_line_with_other_stats_still_buyable_and_ornn(tmp_path: Path) -> None:
    desc = ("<stats><attention>45</attention> Ability Power<br>"
            "<attention>15</attention> Ability Haste<br><attention>5</attention> Move Speed</stats>")
    cls = ahc.classify_ddragon(_rows(tmp_path, {"1001": {"description": desc}, "228002": {"description": _ORNN}}))
    assert cls.buyable == {"1001": 15.0}
    assert cls.ornn_excluded == {"228002": 20.0}
    assert cls.unparsed == []


# ------------------------------------------------------------- S144-T-1684


@pytest.mark.parametrize("content", ["not json", "", '{"data": [1, 2]}', "[]"])
def test_main_exits_2_on_a_malformed_catalog(tmp_path: Path, monkeypatch, capsys, content: str) -> None:
    p = tmp_path / "item.json"
    p.write_text(content, encoding="utf-8")
    assert _run_main(monkeypatch, [str(p)]) == 2
    captured = capsys.readouterr()
    assert "RESULT" not in captured.out
    assert captured.err.strip()


def test_main_exits_2_on_a_directory_path(tmp_path: Path, monkeypatch, capsys) -> None:
    assert _run_main(monkeypatch, [str(tmp_path)]) == 2
    assert capsys.readouterr().err.strip()


def test_main_exits_2_on_non_utf8_bytes(tmp_path: Path, monkeypatch, capsys) -> None:
    p = tmp_path / "item.json"
    p.write_bytes(b'{"data": {"1": {"name": "\xff\xfe"}}}')
    assert _run_main(monkeypatch, [str(p)]) == 2


def test_main_exits_2_when_current_txt_is_missing(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(ahc, "_CURRENT_TXT", tmp_path / "absent.txt")
    assert _run_main(monkeypatch, []) == 2
    assert capsys.readouterr().err.strip()


@pytest.mark.parametrize("patch", ["", "   \n", "../../etc", "16.22.1/../..", "16.22.1\nx", "latest"])
def test_default_item_json_refuses_a_bad_patch_string(tmp_path: Path, patch: str) -> None:
    cur = tmp_path / "current.txt"
    cur.write_text(patch, encoding="utf-8")
    old = ahc._CURRENT_TXT
    try:
        ahc._CURRENT_TXT = cur
        with pytest.raises(ahc.CatalogError):
            ahc._default_item_json()
    finally:
        ahc._CURRENT_TXT = old


def test_default_item_json_accepts_a_dotted_patch(tmp_path: Path, monkeypatch) -> None:
    cur = tmp_path / "current.txt"
    cur.write_text("16.22.1\n", encoding="utf-8")
    monkeypatch.setattr(ahc, "_CURRENT_TXT", cur)
    assert ahc._default_item_json() == ahc.ROOT / "data" / "meta_build" / "ddragon" / "16.22.1" / "item.json"


def test_main_exits_2_on_a_bad_current_txt(tmp_path: Path, monkeypatch, capsys) -> None:
    cur = tmp_path / "current.txt"
    cur.write_text("", encoding="utf-8")
    monkeypatch.setattr(ahc, "_CURRENT_TXT", cur)
    assert _run_main(monkeypatch, []) == 2
    assert capsys.readouterr().err.strip()


def test_main_still_exits_1_on_real_drift_and_0_in_sync(tmp_path: Path, monkeypatch) -> None:
    p = _rows(tmp_path, {"3100": {"name": "Thing", "description": _BUY}})
    assert _run_main(monkeypatch, [str(p)]) == 1  # pin {} -> ADDED
    monkeypatch.setattr(ahc, "_load_pin", lambda: {"3100": 15.0})
    monkeypatch.setattr("sys.argv", ["item_ah_drift_check.py", str(p)])
    assert ahc.main() == 0


# ------------------------------------------------------------- S144-T-1685


def test_main_parses_the_catalog_once(tmp_path: Path, monkeypatch) -> None:
    p = _rows(tmp_path, {"3100": {"name": "Thing", "description": _BUY}})
    calls = []
    real = ahc.json.loads

    def counting(s, *a, **k):
        calls.append(1)
        return real(s, *a, **k)

    monkeypatch.setattr(ahc.json, "loads", counting)
    _run_main(monkeypatch, [str(p)])
    assert len(calls) == 1


@pytest.mark.parametrize("name", [None, 42, ["x"]])
def test_main_prints_a_row_whose_name_is_not_a_string(tmp_path: Path, monkeypatch, capsys, name) -> None:
    p = _rows(tmp_path, {"3100": {"name": name, "description": _BUY}})
    assert _run_main(monkeypatch, [str(p)]) == 1
    out = capsys.readouterr().out
    assert "3100" in out and "ADDED" in out


# ------------------------------------------------------------- S144-T-1686


def test_load_pin_does_not_grow_sys_path() -> None:
    ahc._load_pin()
    before = len(sys.path)
    pin = ahc._load_pin()
    ahc._load_pin()
    assert len(sys.path) == before
    assert pin and all(isinstance(v, (int, float)) for v in pin.values())


def test_non_ascii_digit_id_and_number_never_crash(tmp_path: Path) -> None:
    # "\u00b2".isdigit() is True but int() refuses it; a Unicode digit is not a
    # DDragon number either, so both read as UNPARSED.
    odd = "<stats><attention>\u0661\u0665</attention> Ability Haste</stats>"
    cls = ahc.classify_ddragon(_rows(tmp_path, {"\u00b2": {"description": _BUY.replace("15", "\u0661")},
                                                "1001": {"description": odd}}))
    assert cls.unparsed == ["1001", "\u00b2"]
    assert cls.buyable == {}
