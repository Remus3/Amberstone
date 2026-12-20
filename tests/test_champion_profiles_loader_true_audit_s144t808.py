"""S144-T-3253..3255: one bad champion profile file costs that champion, not the table.

champion_profiles.py reads every data/champion_profiles/*.json at import. One damaged
file used to raise out of the import, which switched the composition advisor off
(app/__init__.py HAS_COMP_ADVISOR) and dropped the SR coach to its generic profile for
every champion. A file that parsed with a wrong value loaded silently instead.

Each test runs a byte copy of the real module beside its own data directory.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import logging
import shutil
import sys

import pytest

from tests._repo_walk import REPO_ROOT

_GOOD = {"dmg": "ap", "role": "mage", "mana": True, "sustain": False,
         "mechanic": "Orb out and back.", "aram": "Poke."}


@pytest.fixture
def table(tmp_path, monkeypatch):
    """Return (data directory holding a good Ahri and Ashe, loader)."""
    data = tmp_path / "data" / "champion_profiles"
    data.mkdir(parents=True)
    for name, row in (("Ahri", _GOOD), ("Ashe", {**_GOOD, "role": "marksman", "dmg": "ad"})):
        (data / f"{name}.json").write_text(json.dumps(row), encoding="utf-8")
    shutil.copyfile(REPO_ROOT / "champion_profiles.py", tmp_path / "champion_profiles.py")

    def load():
        spec = importlib.util.spec_from_file_location(
            "champion_profiles", tmp_path / "champion_profiles.py")
        mod = importlib.util.module_from_spec(spec)
        monkeypatch.setitem(sys.modules, "champion_profiles", mod)
        spec.loader.exec_module(mod)
        return mod

    return data, load


def _warnings(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.levelno >= logging.WARNING]


@pytest.mark.parametrize("raw", [
    b"", b'{"dmg": "ap", "ro', b"\xff\xfe\x00", b"null", b"[]", b'"mage"',
    b"[" * 200_000,
], ids=["empty", "cut", "not-utf8", "null", "list", "str", "deep"])
def test_a_damaged_file_costs_only_its_own_champion(table, caplog, raw):
    data, load = table
    (data / "Brand.json").write_bytes(raw)
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert set(mod.CHAMPIONS) == {"Ahri", "Ashe"}
    said = _warnings(caplog)
    assert len(said) == 1
    assert "Brand.json" in said[0]
    assert str(data) not in said[0]


def test_an_unreadable_entry_costs_only_its_own_champion(table, caplog):
    data, load = table
    (data / "Brand.json").mkdir()  # a real OSError from the read
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert set(mod.CHAMPIONS) == {"Ahri", "Ashe"}
    assert "Brand.json" in _warnings(caplog)[0]


@pytest.mark.parametrize(("field", "value"), [
    ("role", "Mage"), ("role", None), ("role", ["mage"]), ("dmg", "AP"), ("dmg", 1),
    ("mana", "false"), ("sustain", "false"), ("sustain", 1), ("mechanic", None),
])
def test_a_wrong_value_is_refused_not_coached_as_a_default(table, caplog, field, value):
    data, load = table
    (data / "Brand.json").write_text(json.dumps({**_GOOD, field: value}), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert "Brand" not in mod.CHAMPIONS
    assert field in _warnings(caplog)[0]


@pytest.mark.parametrize("field", ["role", "dmg", "mana", "sustain"])
def test_a_missing_field_is_refused(table, caplog, field):
    data, load = table
    row = {k: v for k, v in _GOOD.items() if k != field}
    (data / "Brand.json").write_text(json.dumps(row), encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert set(mod.CHAMPIONS) == {"Ahri", "Ashe"}
    assert field in _warnings(caplog)[0]


def test_a_file_saved_with_a_bom_still_loads(table, caplog):
    data, load = table
    (data / "Brand.json").write_bytes(b"\xef\xbb\xbf" + json.dumps(_GOOD).encode())
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert mod.CHAMPIONS["Brand"] == _GOOD
    assert not _warnings(caplog)


def test_many_bad_files_are_one_bounded_line(table, caplog):
    data, load = table
    for i in range(50):
        (data / f"Bad{i:02d}.json").write_bytes(b"{")
    with caplog.at_level(logging.WARNING):
        load()
    said = _warnings(caplog)
    assert len(said) == 1
    assert "50" in said[0]
    assert len(said[0]) < 600


def test_a_missing_directory_is_an_empty_table_and_says_so(table, caplog):
    data, load = table
    shutil.rmtree(data)
    with caplog.at_level(logging.WARNING):
        mod = load()
    assert mod.CHAMPIONS == {}
    assert len(_warnings(caplog)) == 1


def test_hot_reload_keeps_the_last_good_row_of_a_damaged_file(table):
    # ops/rc_dev_runtime.py reloads this module in a live process.
    data, load = table
    mod = load()
    (data / "Ahri.json").write_bytes(b"{")
    (data / "Ashe.json").unlink()
    mod.__spec__.loader.exec_module(mod)  # what importlib.reload runs
    assert mod.CHAMPIONS == {"Ahri": _GOOD}


def test_hot_reload_takes_an_edited_row(table):
    data, load = table
    mod = load()
    (data / "Ahri.json").write_text(json.dumps({**_GOOD, "role": "tank"}), encoding="utf-8")
    mod.__spec__.loader.exec_module(mod)
    assert mod.CHAMPIONS["Ahri"]["role"] == "tank"
    assert {"Ahri"} == mod.TANKS


def test_the_shipped_table_loads_whole_and_quiet(caplog):
    import champion_profiles
    with caplog.at_level(logging.WARNING):
        fresh = importlib.reload(champion_profiles)
    files = list((REPO_ROOT / "data" / "champion_profiles").glob("*.json"))
    assert len(files) >= 160
    assert {
        p.stem: json.loads(p.read_text(encoding="utf-8")) for p in files} == fresh.CHAMPIONS
    assert not _warnings(caplog)


def test_the_composition_advisor_survives_one_damaged_profile(table, monkeypatch):
    data, load = table
    (data / "Brand.json").write_bytes(b"{")
    load()
    spec = importlib.util.spec_from_file_location(
        "_advisor_s144t808", REPO_ROOT / "composition_advisor.py")
    advisor = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(advisor)
    prof = advisor.enemy_damage_profile(["Ahri", "Ashe", "Brand"])
    assert (prof["ad_count"], prof["ap_count"]) == (1, 1)
