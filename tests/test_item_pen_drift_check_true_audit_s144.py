"""True-audit (s144) of ops/audit/item_pen_drift_check.py (closes S144-T-1687).

The checker parses a DDragon item.json RC did not author. Before this audit a
malformed catalog crashed it with a traceback, and a crash exits 1 - the same
code the tool uses for DRIFT - so a caller could not tell a broken input from a
real engine drift. Each test below was red on the pre-audit module.

  S144-T-1688  a malformed pen or reduction number ("." / "1.2.3") is
               UNPARSED, not a ValueError
  S144-T-1689  a malformed row, description or item id is UNPARSED, not a
               crash; a non-numeric id never breaks a sort
  S144-T-1690  a pen line or stats block that would silently lose a value
               (two axes on one line, one axis twice, a second <stats> block)
               is UNPARSED or read, never dropped
  S144-T-1691  every input error exits 2 with a stderr line, never 1
  S144-T-1692  main reads and parses the catalog once; a non-string name prints

Synthetic item ids only. ASCII only.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import ops.audit.item_pen_drift_check as pdc

_LETH = "<attention>18</attention> Lethality"
_FLAT_MP = "<attention>15</attention> Magic Penetration"


def _stats(*lines: str) -> str:
    return "<mainText><stats>" + "<br>".join(lines) + "</stats></mainText>"


def _write(tmp_path: Path, blob, name: str = "item.json") -> Path:
    p = tmp_path / name
    p.write_text(json.dumps(blob), encoding="utf-8")
    return p


def _rows(tmp_path: Path, rows: dict) -> Path:
    return _write(tmp_path, {"version": "0.0.0", "data": rows})


def _run_main(monkeypatch, argv: list[str], engine: dict | None = None) -> int:
    monkeypatch.setattr(pdc, "load_engine", lambda: dict(engine or {}))
    monkeypatch.setattr(pdc, "PASSIVE_SOURCED", {})
    monkeypatch.setattr("sys.argv", ["item_pen_drift_check.py", *argv])
    return pdc.main()


# ------------------------------------------------------------- S144-T-1688


@pytest.mark.parametrize("num", [".", "1.2.3", "..5"])
def test_malformed_stats_number_is_unparsed_not_a_crash(tmp_path: Path, num: str) -> None:
    bad = _stats(f"<attention>{num}</attention> Lethality")
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1001": {"description": bad}, "3100": {"description": _stats(_LETH)}}))
    assert cls.unparsed == ["1001"]
    assert cls.buyable == {"3100": {"lethality": 18.0}}


@pytest.mark.parametrize("num", [".", "1.2.3"])
def test_malformed_reduction_pct_number_is_unparsed(tmp_path: Path, num: str) -> None:
    desc = (
        "<mainText><stats></stats><br><br><passive>Carve</passive><br>"
        f"Damage reduces the target's <scaleArmor>Armor by {num}%</scaleArmor>."
        "</mainText>"
    )
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1002": {"description": desc}}))
    assert cls.unparsed == ["1002"]
    assert cls.buyable == {}


def test_malformed_reduction_flat_number_is_unparsed(tmp_path: Path) -> None:
    desc = (
        "<mainText><stats></stats><br><br><passive>Rend</passive><br>"
        "Attacks shred 1.2.3 <scaleArmor>Armor</scaleArmor>, stacking up to 5 times."
        "</mainText>"
    )
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1003": {"description": desc}}))
    assert cls.unparsed == ["1003"]
    assert cls.buyable == {}


# ------------------------------------------------------------- S144-T-1689


@pytest.mark.parametrize("row", [None, 7, "text", ["x"]])
def test_non_object_row_is_unparsed(tmp_path: Path, row) -> None:
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1004": row, "3100": {"description": _stats(_LETH)}}))
    assert cls.unparsed == ["1004"]
    assert cls.buyable == {"3100": {"lethality": 18.0}}


@pytest.mark.parametrize("desc", [5, ["<stats>x</stats>"], {"a": 1}])
def test_non_string_description_is_unparsed(tmp_path: Path, desc) -> None:
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1005": {"description": desc}}))
    assert cls.unparsed == ["1005"]


def test_missing_or_null_description_is_skipped(tmp_path: Path) -> None:
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1006": {"description": None}, "1007": {}}))
    assert cls.unparsed == [] and cls.buyable == {}


def test_non_numeric_item_id_never_breaks_a_sort(tmp_path: Path) -> None:
    rows = {
        "abc": {"description": _stats("<rarityMythic>9</rarityMythic> Lethality")},
        "1008": {"description": _stats("<rarityMythic>9</rarityMythic> Lethality")},
        "x9": {"description": _stats(_LETH)},
    }
    cls = pdc.classify_ddragon(_rows(tmp_path, rows))
    assert cls.unparsed == ["1008", "abc"]
    rep = pdc.diff(cls, {"1": {"lethality": 5.0}}, passive_sourced={})
    assert rep.added == [("x9", "lethality")]
    assert rep.removed == [("1", "lethality")]


def test_non_numeric_id_in_exemptions_never_breaks_a_sort() -> None:
    rep = pdc.diff(pdc.PenClassification(), {}, passive_sourced={("q1", "lethality"): "why", ("2", "lethality"): "why"})
    assert rep.stale_allowlist == [("2", "lethality"), ("q1", "lethality")]


# ------------------------------------------------------------- S144-T-1690


def test_two_axes_on_one_line_is_unparsed(tmp_path: Path) -> None:
    line = "<attention>10</attention> Lethality and <attention>5</attention> Magic Penetration"
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1009": {"description": _stats(line)}}))
    assert cls.unparsed == ["1009"]


def test_same_axis_twice_in_a_block_is_unparsed(tmp_path: Path) -> None:
    desc = _stats(_LETH, "<attention>10</attention> Lethality")
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1010": {"description": desc}}))
    assert cls.unparsed == ["1010"]


def test_pen_line_in_a_second_stats_block_is_read(tmp_path: Path) -> None:
    desc = "<mainText><stats>" + _LETH + "</stats><br><stats>" + _FLAT_MP + "</stats></mainText>"
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1011": {"description": desc}}))
    assert cls.buyable == {"1011": {"lethality": 18.0, "magic_pen_flat": 15.0}}
    assert cls.unparsed == []


def test_one_axis_per_line_still_parses(tmp_path: Path) -> None:
    desc = _stats(_LETH, _FLAT_MP, "<attention>40%</attention> Magic Penetration")
    cls = pdc.classify_ddragon(_rows(tmp_path, {"1012": {"description": desc}}))
    assert cls.buyable == {"1012": {"lethality": 18.0, "magic_pen_flat": 15.0, "magic_pen_pct": 0.40}}
    assert cls.unparsed == []


# ------------------------------------------------------------- S144-T-1691


@pytest.mark.parametrize(
    "payload",
    [b"{not json", b"\xff\xfe\x00bad", b"[]", b'{"data": []}', b'{"version": "1"}', b"null"],
)
def test_malformed_catalog_exits_2_with_stderr(tmp_path: Path, monkeypatch, capsys, payload: bytes) -> None:
    p = tmp_path / "item.json"
    p.write_bytes(payload)
    assert _run_main(monkeypatch, [str(p)]) == 2
    err = capsys.readouterr().err
    assert "INPUT ERROR" in err


def test_classify_raises_catalog_error_on_bad_input(tmp_path: Path) -> None:
    p = tmp_path / "item.json"
    p.write_bytes(b'{"data": 3}')
    with pytest.raises(pdc.CatalogError):
        pdc.classify_ddragon(p)


def test_directory_argument_exits_2(tmp_path: Path, monkeypatch, capsys) -> None:
    assert _run_main(monkeypatch, [str(tmp_path)]) == 2
    assert "INPUT ERROR" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["", "   \n", "..", "../../x", "16.22.1/../..", "latest"])
def test_bad_current_txt_exits_2(tmp_path: Path, monkeypatch, capsys, text: str) -> None:
    cur = tmp_path / "current.txt"
    cur.write_text(text, encoding="utf-8")
    monkeypatch.setattr(pdc, "_CURRENT_TXT", cur)
    with pytest.raises(pdc.CatalogError):
        pdc._default_item_json()
    assert _run_main(monkeypatch, []) == 2
    assert "INPUT ERROR" in capsys.readouterr().err


def test_unreadable_current_txt_exits_2(tmp_path: Path, monkeypatch, capsys) -> None:
    monkeypatch.setattr(pdc, "_CURRENT_TXT", tmp_path / "absent.txt")
    assert _run_main(monkeypatch, []) == 2
    assert "INPUT ERROR" in capsys.readouterr().err


def test_dotted_current_txt_resolves_inside_the_catalog_tree(tmp_path: Path, monkeypatch) -> None:
    cur = tmp_path / "current.txt"
    cur.write_text("16.22.1\n", encoding="utf-8")
    monkeypatch.setattr(pdc, "_CURRENT_TXT", cur)
    assert pdc._default_item_json() == pdc.ROOT / "data" / "meta_build" / "ddragon" / "16.22.1" / "item.json"


def test_absent_catalog_still_exits_2(tmp_path: Path, monkeypatch, capsys) -> None:
    assert _run_main(monkeypatch, [str(tmp_path / "nope.json")]) == 2
    assert "NO DDragon item.json" in capsys.readouterr().err


def test_drift_still_exits_1(tmp_path: Path, monkeypatch) -> None:
    p = _rows(tmp_path, {"1": {"name": "a", "description": _stats(_LETH)}})
    assert _run_main(monkeypatch, [str(p)], engine={"1": {"lethality": 22.0}}) == 1
    assert _run_main(monkeypatch, [str(p)], engine={"1": {"lethality": 18.0}}) == 0


# ------------------------------------------------------------- S144-T-1692


def test_main_reads_the_catalog_once(tmp_path: Path, monkeypatch) -> None:
    p = _rows(tmp_path, {"1": {"name": "a", "description": _stats(_LETH)}})
    calls: list[str] = []
    real = Path.read_text

    def counting(self: Path, *a, **k):
        if self == p:
            calls.append(str(self))
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", counting)
    assert _run_main(monkeypatch, [str(p)], engine={"1": {"lethality": 18.0}}) == 0
    assert len(calls) == 1


@pytest.mark.parametrize("name", [None, 12, ["x"]])
def test_non_string_name_prints(tmp_path: Path, monkeypatch, capsys, name) -> None:
    p = _rows(tmp_path, {"1": {"name": name, "description": _stats(_LETH)}})
    assert _run_main(monkeypatch, [str(p)], engine={"1": {"lethality": 22.0}}) == 1
    out = capsys.readouterr().out
    assert "CHANGED" in out and "lethality" in out
