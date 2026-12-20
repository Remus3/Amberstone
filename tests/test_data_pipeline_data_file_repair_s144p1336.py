"""S144-P-1336: a damaged DDragon data file is downloaded again.

``scripts/data_pipeline.py`` skipped the download whenever
``ddragon_version.json`` named the live patch, without looking at the three
data files it vouches for. A missing or damaged one then stayed that way until
the next patch, and the steps that read it failed: the index commands returned
False or raised, and ``cmd_icons`` raised, which in ``all`` also skipped every
later step.

Now the download is skipped only when all three files are usable, and a reader
that meets an unusable file logs its name and returns False.

No network and no real repo file: every path is under tmp_path and the fetches
are stubbed.
"""
from __future__ import annotations

import json
import logging

import pytest

import scripts.data_pipeline as dp

_LIVE = "99.2.1"
_BOM = b"\xef\xbb\xbf"
_CHAMPIONS = "ddragon_champions.json"
_ITEMS = "ddragon_items.json"
_SPELLS = "ddragon_summoner_spells.json"
_DOCS = {
    _CHAMPIONS: {"version": _LIVE, "data": {"Ahri": {
        "key": "103", "name": "Ahri", "image": {"full": "Ahri.png"}}}},
    _ITEMS: {"version": _LIVE, "data": {"1001": {"name": "Boots"}}},
    _SPELLS: {"version": _LIVE, "data": {"SummonerFlash": {
        "key": "4", "name": "Flash", "cooldown": [300], "image": {"full": "SummonerFlash.png"}}}},
}
_URL_NAMES = {"champion.json": _CHAMPIONS, "item.json": _ITEMS, "summoner.json": _SPELLS}
_INDEXES = {
    "cmd_champions_index": (_CHAMPIONS, "champions_index.json"),
    "cmd_items_index": (_ITEMS, "items_index.json"),
    "cmd_spells_index": (_SPELLS, "spells_index.json"),
}
_DAMAGED = {
    "absent": None,
    "empty": b"",
    "cut_short": b'{"version": "99.2.1", "data": {"1001": {',
    "not_utf8": b'{"version": "\xff\xfe", "data": {}}',
    "too_deep": b"[" * 100_000 + b"]" * 100_000,
    "list": b"[]",
    "null": b"null",
    "no_data": b'{"version": "99.2.1"}',
    "data_null": b'{"version": "99.2.1", "data": null}',
    "data_list": b'{"version": "99.2.1", "data": []}',
    "data_empty": b'{"version": "99.2.1", "data": {}}',
    "row_not_object": b'{"version": "99.2.1", "data": {"1001": "Boots"}}',
}


def _raw(name):
    return json.dumps(_DOCS[name]).encode("utf-8")


def _put(path, raw):
    if raw is None:
        path.unlink()
    else:
        path.write_bytes(raw)


@pytest.fixture(params=[pytest.param(raw, id=name) for name, raw in _DAMAGED.items()])
def damaged(request):
    return request.param


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """A healthy download at the live patch; returns (meta dir, fetched, icons)."""
    meta = tmp_path / "data" / "meta"
    meta.mkdir(parents=True)
    for name in _DOCS:
        (meta / name).write_bytes(_raw(name))
    (meta / "ddragon_version.json").write_bytes(json.dumps({"version": _LIVE}).encode("utf-8"))
    fetched = []
    icons = []

    def _fetch(url, timeout=15):
        name = url.rsplit("/", 1)[-1]
        fetched.append(name)
        return _DOCS[_URL_NAMES[name]]

    def _icon(url, dest, label=""):
        icons.append(label)
        return True

    monkeypatch.setattr(dp, "ROOT", tmp_path)
    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", tmp_path / "data" / "icons")
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_json", _fetch)
    monkeypatch.setattr(dp, "_download_icon", _icon)
    return meta, fetched, icons


@pytest.mark.parametrize("name", sorted(_DOCS))
def test_a_damaged_data_file_is_downloaded_again_at_the_same_patch(pipeline, name, damaged, caplog):
    meta, fetched, _ = pipeline
    _put(meta / name, damaged)
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert sorted(fetched) == sorted(_URL_NAMES)
    assert json.loads((meta / name).read_bytes()) == _DOCS[name]
    assert name in caplog.text
    for other in set(_DOCS) - {name}:
        assert other not in caplog.text


@pytest.mark.parametrize("prefix", [b"", _BOM], ids=["plain", "bom"])
def test_three_usable_files_at_the_live_patch_skip(pipeline, prefix, caplog):
    meta, fetched, _ = pipeline
    for name in _DOCS:
        (meta / name).write_bytes(prefix + _raw(name))
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert fetched == []
    assert caplog.text == ""


def test_a_new_patch_downloads_without_the_damage_warning(pipeline, caplog):
    meta, fetched, _ = pipeline
    (meta / "ddragon_version.json").write_bytes(b'{"version": "99.1.1"}')
    (meta / _ITEMS).unlink()
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert len(fetched) == 3
    assert caplog.text == ""


def test_a_failed_repair_is_tried_again_on_the_next_run(pipeline, monkeypatch):
    meta, fetched, _ = pipeline
    (meta / _ITEMS).write_bytes(b"{")

    def _down(url, timeout=15):
        raise OSError("offline")

    with monkeypatch.context() as offline:
        offline.setattr(dp, "_fetch_json", _down)
        assert dp.cmd_ddragon() is False
    assert dp.cmd_ddragon() is True
    assert len(fetched) == 3
    assert json.loads((meta / _ITEMS).read_bytes()) == _DOCS[_ITEMS]


@pytest.mark.parametrize("command", sorted(_INDEXES))
def test_an_index_command_names_a_source_it_cannot_use(pipeline, tmp_path, command, damaged, caplog):
    meta, _, _ = pipeline
    source, index = _INDEXES[command]
    dest = tmp_path / "web" / "data" / index
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b'{"version": "99.1.1"}')
    _put(meta / source, damaged)
    with caplog.at_level(logging.ERROR, logger="data_pipeline"):
        assert getattr(dp, command)() is False
    assert source in caplog.text
    assert dest.read_bytes() == b'{"version": "99.1.1"}'


@pytest.mark.parametrize("command", sorted(_INDEXES))
def test_an_index_command_reads_a_bom_source(pipeline, tmp_path, command):
    meta, _, _ = pipeline
    source, index = _INDEXES[command]
    (meta / source).write_bytes(_BOM + _raw(source))
    assert getattr(dp, command)() is True
    assert json.loads((tmp_path / "web" / "data" / index).read_bytes())["version"] == _LIVE


@pytest.mark.parametrize(("name", "still_fetched"), [(_CHAMPIONS, ["SummonerFlash"]), (_SPELLS, ["Ahri"])])
def test_icons_names_a_source_it_cannot_use_and_does_the_other(
    pipeline, name, still_fetched, damaged, caplog,
):
    meta, _, icons = pipeline
    _put(meta / name, damaged)
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_icons() is False
    assert name in caplog.text
    assert icons == still_fetched


@pytest.mark.parametrize("prefix", [b"", _BOM], ids=["plain", "bom"])
def test_icons_downloads_both_tables(pipeline, prefix, caplog):
    meta, _, icons = pipeline
    for name in (_CHAMPIONS, _SPELLS):
        (meta / name).write_bytes(prefix + _raw(name))
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_icons() is True
    assert icons == ["Ahri", "SummonerFlash"]
    assert caplog.text == ""


def test_the_full_run_repairs_a_damaged_file_and_reaches_every_step(pipeline, tmp_path, monkeypatch):
    meta, _, icons = pipeline
    (meta / _CHAMPIONS).write_bytes(b"{")
    (meta / _SPELLS).unlink()
    reached = []
    for step in ("cmd_runes", "cmd_aram_builds", "cmd_rank_tiers"):
        monkeypatch.setattr(dp, step, lambda step=step: reached.append(step) or True)
    assert dp.cmd_all()
    assert reached == ["cmd_runes", "cmd_aram_builds", "cmd_rank_tiers"]
    assert icons == ["Ahri", "SummonerFlash"]
    built = sorted(p.name for p in (tmp_path / "web" / "data").iterdir())
    assert built == ["champions_index.json", "items_index.json", "spells_index.json"]
