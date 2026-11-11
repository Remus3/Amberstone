"""
tests/test_champions_index_display_names.py
scripts/data_pipeline.py cmd_champions_index writes a nameById map
(DDragon id -> display name) into web/data/champions_index.json, and the
committed index carries it in sync with data/meta/ddragon_champions.json
(s144 lane uiux, S144-U-318). The champ select reads it to name every
champion "Lee Sin" / "Wukong" / "Kai'Sa" instead of "LeeSin" /
"MonkeyKing" / "Kaisa".
"""
import json
from pathlib import Path

import pytest

from scripts import data_pipeline as dp

_ROOT = Path(__file__).resolve().parents[1]

_CHAMPS = {
    "type": "champion", "version": "99.1.1",
    "data": {
        "MonkeyKing": {"id": "MonkeyKing", "key": "62", "name": "Wukong"},
        "Kaisa": {"id": "Kaisa", "key": "145", "name": "Kai'Sa"},
        "Annie": {"id": "Annie", "key": "1", "name": "Annie"},
        "NoKey": {"id": "NoKey", "key": "", "name": "No Key"},
    },
}


@pytest.fixture
def _tree(tmp_path, monkeypatch):
    meta = tmp_path / "data" / "meta"
    meta.mkdir(parents=True)
    (meta / "ddragon_champions.json").write_text(
        json.dumps(_CHAMPS), encoding="utf-8")
    monkeypatch.setattr(dp, "ROOT", tmp_path)
    monkeypatch.setattr(dp, "META", meta)
    return tmp_path


def test_index_carries_name_by_id(_tree):
    assert dp.cmd_champions_index(force=True) is True
    out = json.loads((_tree / "web" / "data" / "champions_index.json")
                     .read_text(encoding="utf-8"))
    assert out["nameById"] == {"Annie": "Annie", "Kaisa": "Kai'Sa",
                               "MonkeyKing": "Wukong"}
    # The id maps are unchanged in shape.
    assert out["byId"] == {"1": "Annie", "145": "Kaisa", "62": "MonkeyKing"}
    assert out["byName"] == {"annie": "Annie", "kaisa": "Kaisa",
                             "monkeyking": "MonkeyKing"}


def test_a_missing_display_name_falls_back_to_the_id(_tree):
    doc = json.loads(json.dumps(_CHAMPS))
    doc["data"]["Annie"]["name"] = ""
    (_tree / "data" / "meta" / "ddragon_champions.json").write_text(
        json.dumps(doc), encoding="utf-8")
    assert dp.cmd_champions_index(force=True) is True
    out = json.loads((_tree / "web" / "data" / "champions_index.json")
                     .read_text(encoding="utf-8"))
    assert out["nameById"]["Annie"] == "Annie"


def test_a_whitespace_or_absent_display_name_falls_back_to_the_id(_tree):
    doc = json.loads(json.dumps(_CHAMPS))
    doc["data"]["Kaisa"]["name"] = "   "
    del doc["data"]["MonkeyKing"]["name"]
    (_tree / "data" / "meta" / "ddragon_champions.json").write_text(
        json.dumps(doc), encoding="utf-8")
    assert dp.cmd_champions_index(force=True) is True
    out = json.loads((_tree / "web" / "data" / "champions_index.json")
                     .read_text(encoding="utf-8"))
    assert out["nameById"]["Kaisa"] == "Kaisa"
    assert out["nameById"]["MonkeyKing"] == "MonkeyKing"


def test_committed_index_is_in_sync_with_the_meta_source():
    src = json.loads((_ROOT / "data" / "meta" / "ddragon_champions.json")
                     .read_text(encoding="utf-8"))
    idx = json.loads((_ROOT / "web" / "data" / "champions_index.json")
                     .read_text(encoding="utf-8"))
    assert idx["version"] == src["version"]
    want = {cid: (str(info.get("name") or "").strip() or cid)
            for cid, info in src["data"].items()
            if str(info.get("key", "")).strip()}
    assert idx["nameById"] == want
    assert set(idx["nameById"]) == set(idx["byId"].values())
    assert idx["nameById"]["MonkeyKing"] == "Wukong"
    assert all(v.isascii() for v in idx["nameById"].values())
