"""S144-R-243: the live TFT board names a runtime-fetched set as the game does.

MEASURED before the fix, with a real Set 19 file in data/tft/setdata/: the
board named 11 of the 94 Set 19 units and 46 of the 171 items off their ids
("KSante", "AkaliKDA", "Mosher19 Emblem"), because tft/tft_standalone.py
listed the set files of data/meta only, and tft/setdata_cache.py writes a new
set to data/tft/setdata/. The map was also built once per process, so a file
written while RC ran was never read.

The set files here are hand-written under tmp_path; no real runtime file is
read (tests/conftest.py pins RC_TFT_SETDATA_DIR to a path that never exists).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tft import tft_coach_engine as eng
from tft import tft_set
from tft import tft_standalone as ts
from tft.engine import comps

_TRACKED_18 = tft_set.meta_dir() / "tft_set18_cdragon.json"

KDA, TRUE_DAMAGE = "DA_AkaliKDA19", "DA_Akali_TrueDamage19"
SET19 = {
    "_set": 19,
    "units": [
        {"apiName": "DA_KSante19", "name": "K'Sante", "cost": 4, "traits": ["Heartsteel"]},
        {"apiName": KDA, "name": "Akali", "cost": 3, "traits": ["K/DA"]},
        {"apiName": TRUE_DAMAGE, "name": "Akali", "cost": 4, "traits": ["True Damage"]},
    ],
    "traits": [],
    "items": [{"apiName": "DA_Mosher19_Emblem", "name": "Slayer Emblem"}],
}


class _Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    c = _Clock()
    monkeypatch.setattr(ts, "time", c)
    return c


@pytest.fixture
def setdata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, clock: _Clock) -> Path:
    """An empty runtime set-data dir, beside the real tracked data/meta."""
    runtime = tmp_path / "setdata"
    runtime.mkdir()
    monkeypatch.setenv(tft_set.SETDATA_DIR_ENV, str(runtime))
    monkeypatch.setattr(ts, "_UNIT_NAMES", {"map": None})
    monkeypatch.setattr(ts, "_ITEM_NAMES", {"map": None})
    return runtime


def _write(folder: Path, n: int, doc: object) -> Path:
    path = folder / f"tft_set{n}_cdragon.json"
    path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return path


def _renamed(name: str) -> dict:
    return {"units": [{"apiName": "DA_KSante19", "name": name}]}


def test_a_runtime_set_file_names_units_and_items(setdata: Path) -> None:
    _write(setdata, 19, SET19)
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    assert ts.clean_item_name("DA_Mosher19_Emblem") == "Slayer Emblem"


def test_set_18_names_do_not_move(setdata: Path, clock: _Clock) -> None:
    tracked = json.loads(_TRACKED_18.read_text(encoding="utf-8"))
    units = [u["apiName"] for u in tracked["units"]]
    items = [i["apiName"] for i in tracked["items"]]
    before = ([ts.clean_unit_name(u) for u in units], [ts.clean_item_name(i) for i in items])
    _write(setdata, 19, SET19)
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    after = ([ts.clean_unit_name(u) for u in units], [ts.clean_item_name(i) for i in items])
    assert len(units) >= 74
    assert after == before


def test_a_file_written_later_is_read_without_a_restart(setdata: Path, clock: _Clock) -> None:
    assert ts.clean_unit_name("DA_KSante19") == "KSante"
    assert ts.clean_item_name("DA_Mosher19_Emblem") == "Mosher19 Emblem"
    _write(setdata, 19, SET19)
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    assert ts.clean_item_name("DA_Mosher19_Emblem") == "Slayer Emblem"


def test_a_rewritten_file_is_read_again(setdata: Path, clock: _Clock) -> None:
    _write(setdata, 19, SET19)
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    _write(setdata, 19, _renamed("K'Sante Prime"))
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante Prime"


@pytest.mark.parametrize("torn", ['{"units": [', "", "null", "[]", '{"units": null}', "{}"])
def test_a_torn_rewrite_keeps_the_last_good_names(
        setdata: Path, clock: _Clock, torn: str) -> None:
    path = _write(setdata, 19, SET19)
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    path.write_text(torn, encoding="utf-8")
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    assert ts.clean_unit_name("DA_18_KhaZix") == "Kha'Zix"
    _write(setdata, 19, _renamed("K'Sante Prime"))
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante Prime"


def test_a_rewrite_that_loses_one_list_keeps_that_list(setdata: Path, clock: _Clock) -> None:
    _write(setdata, 19, SET19)
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    _write(setdata, 19, {"units": None, "items": SET19["items"]})
    clock.t += ts._NAMES_RETRY_S
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    assert ts.clean_item_name("DA_Mosher19_Emblem") == "Slayer Emblem"


def test_an_unchanged_file_is_never_read_twice(
        setdata: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(setdata, 19, SET19)
    reads: list = []
    real = tft_set.load_json_file

    def counted(path: Path) -> dict:
        reads.append(Path(path).name)
        return real(path)

    monkeypatch.setattr(tft_set, "load_json_file", counted)
    for _ in range(5):
        assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
        clock.t += ts._NAMES_RETRY_S
    assert sorted(reads) == ["tft_set18_cdragon.json", "tft_set19_cdragon.json"]


def test_the_files_are_not_checked_on_every_name(
        setdata: Path, clock: _Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    _write(setdata, 19, SET19)
    assert ts.clean_unit_name("DA_KSante19") == "K'Sante"
    checks: list = []
    real = tft_set.ingested_sets
    monkeypatch.setattr(tft_set, "ingested_sets", lambda *a: checks.append(1) or real(*a))
    for _ in range(50):
        ts.clean_unit_name("DA_KSante19")
    assert checks == []
    clock.t += ts._NAMES_RETRY_S
    ts.clean_unit_name("DA_KSante19")
    assert checks == [1]


def test_the_tracked_file_of_a_set_wins(
        setdata: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tracked = tmp_path / "meta"
    tracked.mkdir()
    monkeypatch.setattr(tft_set, "meta_dir", lambda root=None: tracked)
    _write(tracked, 19, _renamed("Tracked"))
    _write(setdata, 19, _renamed("Runtime"))
    assert ts.clean_unit_name("DA_KSante19") == "Tracked"


# -- two units, one name -------------------------------------------------------

_PIECES = [
    {"championName": KDA, "starLevel": 2, "itemNames": ["DA_Mosher19_Emblem"]},
    {"championName": TRUE_DAMAGE, "starLevel": 1, "itemNames": []},
    {"championName": "DA_KSante19", "starLevel": 2, "itemNames": []},
]


def test_board_rows_tell_two_units_of_one_name_apart(setdata: Path) -> None:
    _write(setdata, 19, SET19)
    rows = ts._board(_PIECES)
    assert [(r["name"], r["api"]) for r in rows] == [
        ("Akali", KDA), ("Akali", TRUE_DAMAGE), ("K'Sante", "DA_KSante19")]
    data = comps.SetData.from_cdragon(SET19, 19)
    assert {u.api for u in comps.normalize_board(rows, data)} == {
        KDA, TRUE_DAMAGE, "DA_KSante19"}


@pytest.mark.parametrize("raw", ["DA_Kai" + chr(0x2019) + "Sa19", "DA_" + "x" * 200])
def test_an_id_the_board_cannot_carry_whole_is_empty(setdata: Path, raw: str) -> None:
    """A clipped or stripped id would name another unit, so none is sent."""
    (row,) = ts._board([{"championName": raw}])
    assert row["name"]
    assert row["api"] == ""


def test_the_prompt_tells_two_units_of_one_name_apart(
        setdata: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A line "Akali (2-star), Akali" reads as two copies of one unit."""
    _write(setdata, 19, SET19)
    monkeypatch.setattr(eng, "_resolved_set", lambda: 19)
    monkeypatch.setattr(eng, "_live_data", dict)
    prompt = eng._build_prompt({
        "data_source": ts.SOURCE_TAG, "eog_match": True, "stage": 4, "round": 2,
        "level": 7, "board": ts._board(_PIECES)})
    assert ("Board units: Akali (K/DA, 2-star) [Slayer Emblem], Akali (True Damage, 1-star), "
            "K'Sante (2-star)\n") in prompt


def test_no_set_18_unit_shares_a_name() -> None:
    assert eng._shared_name_traits(18) == {}


@pytest.mark.parametrize("doc", [
    "{", {"units": None}, {"units": [None, {"apiName": 1, "name": "A"}, {"name": "A"}]},
    {"units": [{"apiName": "a", "name": "A", "traits": 3},
               {"apiName": "b", "name": "A", "traits": [None]}]}])
def test_junk_set_data_tags_nothing(setdata: Path, doc: object) -> None:
    _write(setdata, 19, doc)
    assert eng._shared_name_traits(19) == {}
