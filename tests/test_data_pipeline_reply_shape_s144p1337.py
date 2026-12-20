"""S144-P-1337: a DDragon reply of the wrong shape never replaces a good file.

``scripts/data_pipeline.py`` wrote whatever the CDN answered. For a reply of
``[]``, ``{"error": "x"}`` or ``{"data": {}}`` ``cmd_ddragon`` returned True,
replaced the good file and recorded the live patch; ``cmd_runes`` did the same
with a reply that was not a list of rune trees.

Now such a reply takes the FAILED path: the existing file stays, no patch is
recorded, and the next run asks again. An empty table or an empty rune list on
disk counts as unusable too.

No network and no real repo file: every path is under tmp_path and the fetches
are stubbed.
"""
from __future__ import annotations

import json
import logging

import pytest

import scripts.data_pipeline as dp

_OLD = "99.1.1"
_LIVE = "99.2.1"
_CHAMPIONS = "ddragon_champions.json"
_ITEMS = "ddragon_items.json"
_SPELLS = "ddragon_summoner_spells.json"
_RUNES = "ddragon_runes.json"
_VERSION = "ddragon_version.json"
_RUNES_VERSION = "ddragon_runes_version.json"
_URL_NAMES = {
    _CHAMPIONS: "champion.json",
    _ITEMS: "item.json",
    _SPELLS: "summoner.json",
    _RUNES: "runesReforged.json",
}
_TABLES = (_CHAMPIONS, _ITEMS, _SPELLS)
# One throwback row per table: the only rows _drop_throwback_rows removes.
_THROWBACK = {
    _CHAMPIONS: {"Jade_Ahri": {"key": "60103", "name": "Ahri"}},
    _ITEMS: {"770001": {"name": "Sightstone"}},
    _SPELLS: {"JadeFlash": {"key": "4", "name": "Flash", "modes": ["JADE"]}},
}
_BAD_TABLES = {
    "list": [],
    "null": None,
    "text": "Service Unavailable",
    "error": {"error": "x"},
    "data_null": {"data": None},
    "data_list": {"data": [{"name": "Boots"}]},
    "data_empty": {"data": {}},
    "row_not_object": {"data": {"1001": {"name": "Boots"}, "1002": "Boots"}},
}
_BAD_RUNES = {
    "empty": [],
    "null": None,
    "text": "Service Unavailable",
    "error": {"error": "x"},
    "row_not_object": [{"id": 1, "name": "Tree", "icon": "", "slots": [{"runes": []}]}, "Tree"],
}


def _table(version):
    return {"version": version, "data": {"1001": {"key": "1", "name": "Row"}}}


def _trees(version):
    return [{"id": 1, "name": version, "icon": "", "slots": [{"runes": []}]}]


def _cases(table):
    return [pytest.param(reply, id=name) for name, reply in table.items()]


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """Good files of the old patch; returns (meta dir, replies by file, fetched)."""
    meta = tmp_path / "meta"
    meta.mkdir()
    for name in _TABLES:
        (meta / name).write_bytes(json.dumps(_table(_OLD)).encode("utf-8"))
    (meta / _RUNES).write_bytes(json.dumps(_trees(_OLD)).encode("utf-8"))
    for name in (_VERSION, _RUNES_VERSION):
        (meta / name).write_bytes(json.dumps({"version": _OLD}).encode("utf-8"))
    replies = {name: _table(_LIVE) for name in _TABLES}
    replies[_RUNES] = _trees(_LIVE)
    fetched = []

    def _fetch(url, timeout=15):
        asked = url.rsplit("/", 1)[-1]
        fetched.append(asked)
        return next(replies[name] for name, tail in _URL_NAMES.items() if tail == asked)

    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", tmp_path / "icons")
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_json", _fetch)
    monkeypatch.setattr(dp, "_download_icon", lambda *a, **k: False)
    return meta, replies, fetched


def _load(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize("reply", _cases(_BAD_TABLES))
@pytest.mark.parametrize("name", _TABLES)
def test_a_bad_table_reply_keeps_the_good_file_and_records_no_patch(pipeline, name, reply, caplog):
    meta, replies, _ = pipeline
    replies[name] = reply
    before = (meta / name).read_bytes()
    with caplog.at_level(logging.ERROR, logger="data_pipeline"):
        assert dp.cmd_ddragon() is False
    assert (meta / name).read_bytes() == before
    assert _load(meta / _VERSION) == {"version": _OLD}
    assert f"FAILED {name}" in caplog.text
    for other in set(_TABLES) - {name}:
        assert _load(meta / other) == _table(_LIVE)
        assert other not in caplog.text


@pytest.mark.parametrize("name", _TABLES)
def test_a_reply_with_only_throwback_rows_is_an_empty_table(pipeline, name):
    meta, replies, _ = pipeline
    replies[name] = {"version": _LIVE, "data": _THROWBACK[name]}
    assert dp.cmd_ddragon() is False
    assert _load(meta / name) == _table(_OLD)
    assert _load(meta / _VERSION) == {"version": _OLD}


def test_the_next_run_asks_again_after_a_bad_reply(pipeline):
    meta, replies, fetched = pipeline
    replies[_ITEMS] = {"error": "x"}
    assert dp.cmd_ddragon() is False
    replies[_ITEMS] = _table(_LIVE)
    del fetched[:]
    assert dp.cmd_ddragon() is True
    assert sorted(fetched) == ["champion.json", "item.json", "summoner.json"]
    assert _load(meta / _ITEMS) == _table(_LIVE)
    assert _load(meta / _VERSION)["version"] == _LIVE


@pytest.mark.parametrize("name", _TABLES)
def test_an_empty_table_on_disk_is_downloaded_again_at_the_same_patch(pipeline, name, caplog):
    meta, _, fetched = pipeline
    (meta / _VERSION).write_bytes(json.dumps({"version": _LIVE}).encode("utf-8"))
    (meta / name).write_bytes(b'{"version": "99.2.1", "data": {}}')
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert len(fetched) == 3
    assert _load(meta / name) == _table(_LIVE)
    assert name in caplog.text


@pytest.mark.parametrize("reply", _cases(_BAD_RUNES))
def test_a_bad_runes_reply_keeps_the_good_file_and_records_no_patch(pipeline, reply, caplog):
    meta, replies, _ = pipeline
    replies[_RUNES] = reply
    before = (meta / _RUNES).read_bytes()
    with caplog.at_level(logging.ERROR, logger="data_pipeline"):
        assert dp.cmd_runes() is False
    assert (meta / _RUNES).read_bytes() == before
    assert _load(meta / _RUNES_VERSION) == {"version": _OLD}
    assert "FAILED rune JSON" in caplog.text


@pytest.mark.parametrize("raw", [b"[]", b'["Tree"]', b"7"], ids=["empty", "row_not_object", "number"])
def test_unusable_runes_on_disk_are_downloaded_again_at_the_same_patch(pipeline, raw):
    meta, _, fetched = pipeline
    (meta / _RUNES_VERSION).write_bytes(json.dumps({"version": _LIVE}).encode("utf-8"))
    (meta / _RUNES).write_bytes(raw)
    assert dp.cmd_runes() is True
    assert fetched == ["runesReforged.json"]
    assert _load(meta / _RUNES) == _trees(_LIVE)


def test_good_replies_are_written_and_the_patch_is_recorded(pipeline):
    meta, _, _ = pipeline
    assert dp.cmd_ddragon() is True
    assert dp.cmd_runes() is True
    assert [_load(meta / name) for name in _TABLES] == [_table(_LIVE)] * 3
    assert _load(meta / _RUNES) == _trees(_LIVE)
    assert _load(meta / _VERSION)["version"] == _LIVE
    assert _load(meta / _RUNES_VERSION) == {"version": _LIVE}
