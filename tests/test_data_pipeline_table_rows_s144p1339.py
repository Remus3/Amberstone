"""S144-P-1339: a table row a later step cannot read never reaches the disk.

``cmd_ddragon`` in ``scripts/data_pipeline.py`` checked only that each row of
the champion, item and spell tables was an object. A row with a bad ``name``,
``image``, ``key`` or ``cooldown`` was written, the live patch was recorded,
then ``cmd_icons`` or an index step raised, on every run until the patch moved.
In ``all`` the raise also skipped every later step.

Now such a reply takes the FAILED path (the good file stays, no patch is
recorded) and such a file on disk is downloaded again at the same patch. A row
that LACKS one of those fields is still accepted, because every step has a
fallback for an absent one. A file holding text that cannot be saved as UTF-8
(a lone surrogate, which JSON can spell as an escape) counts as bad too: the
index steps raised when they wrote that text out.

No network and no real repo file: every path written is under tmp_path and the
fetches are stubbed. The tracked tables are only read.
"""
from __future__ import annotations

import copy
import json
import logging
from pathlib import Path

import pytest

import scripts.data_pipeline as dp

_ROOT = Path(__file__).resolve().parent.parent
_OLD = "99.1.1"
_LIVE = "99.2.1"
_CHAMPIONS = "ddragon_champions.json"
_ITEMS = "ddragon_items.json"
_SPELLS = "ddragon_summoner_spells.json"
_URL_NAMES = {"champion.json": _CHAMPIONS, "item.json": _ITEMS, "summoner.json": _SPELLS}
_ROWS = {
    _CHAMPIONS: {"key": "103", "name": "Ahri", "image": {"full": "Ahri.png"}},
    _ITEMS: {"name": "Boots", "image": {"full": "1001.png"}},
    _SPELLS: {"key": "4", "name": "Flash", "cooldown": [300], "image": {"full": "Flash.png"}},
}
_BAD_NAME = {"name_null": None, "name_number": 7, "name_list": ["Ahri"]}
_BAD_IMAGE = {
    "image_null": None,
    "image_text": "Ahri.png",
    "image_list": [],
    "full_null": {"full": None},
    "full_number": {"full": 7},
}
_BAD_KEY = {
    "key_null": None,
    "key_blank": " ",
    "key_text": "x",
    "key_float": 4.5,
    "key_bool": True,
    "key_list": ["4"],
    "key_signed": "-4",
    "key_trailing_newline": "4\n",
    "key_not_ascii": "\u0664",
    "key_too_long": "9" * 5000,
}
_BAD_COOLDOWN = {"cooldown_null": None, "cooldown_number": 300, "cooldown_object": {"a": 300}}
_BAD_FIELDS = {
    _CHAMPIONS: {"name": _BAD_NAME, "image": _BAD_IMAGE, "key": _BAD_KEY},
    _ITEMS: {"name": _BAD_NAME},
    _SPELLS: {"name": _BAD_NAME, "image": _BAD_IMAGE, "key": _BAD_KEY, "cooldown": _BAD_COOLDOWN},
}
_CASES = [
    pytest.param(table, field, value, id=f"{table[8:-5]}-{name}")
    for table, fields in _BAD_FIELDS.items()
    for field, values in fields.items()
    for name, value in values.items()
]
_INDEX_STEPS = {
    _CHAMPIONS: dp.cmd_champions_index,
    _ITEMS: dp.cmd_items_index,
    _SPELLS: dp.cmd_spells_index,
}


_LONE_SURROGATE = "\ud800"


def _with_lone_surrogate(table, where):
    doc = _doc(table, _LIVE)
    rows = doc["data"]
    if where == "version":
        doc["version"] = _LONE_SURROGATE
    elif where == "row_id":
        rows[_LONE_SURROGATE] = rows.pop("1002")
    elif where == "full":
        rows["1002"]["image"] = {"full": _LONE_SURROGATE}
    else:
        rows["1002"]["name"] = _LONE_SURROGATE
    return doc


def _doc(table, version, **changed):
    good = _ROWS[table]
    return {"version": version, "data": {"1001": dict(good), "1002": {**good, **changed}}}


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """Good tables of the old patch; returns (meta dir, replies by table, fetched)."""
    meta = tmp_path / "data" / "meta"
    meta.mkdir(parents=True)
    replies = {table: _doc(table, _LIVE) for table in _ROWS}
    fetched = []

    def _fetch(url, timeout=15):
        asked = url.rsplit("/", 1)[-1]
        fetched.append(asked)
        return copy.deepcopy(replies[_URL_NAMES[asked]])

    monkeypatch.setattr(dp, "ROOT", tmp_path)
    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", tmp_path / "data" / "icons")
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_json", _fetch)
    monkeypatch.setattr(dp, "_download_icon", lambda *a, **k: True)
    for table in _ROWS:
        _store(meta, table, _doc(table, _OLD))
    _record(meta, _OLD)
    return meta, replies, fetched


def _store(meta, table, doc):
    (meta / table).write_bytes(json.dumps(doc).encode("utf-8"))


def _record(meta, version):
    (meta / "ddragon_version.json").write_bytes(json.dumps({"version": version}).encode("utf-8"))


def _load(path):
    return json.loads(path.read_bytes())


@pytest.mark.parametrize(("table", "field", "value"), _CASES)
def test_a_reply_with_a_bad_row_keeps_the_good_file_and_is_asked_for_again(
    pipeline, table, field, value, caplog,
):
    meta, replies, fetched = pipeline
    replies[table] = _doc(table, _LIVE, **{field: value})
    with caplog.at_level(logging.ERROR, logger="data_pipeline"):
        assert dp.cmd_ddragon() is False
    assert _load(meta / table) == _doc(table, _OLD)
    assert _load(meta / "ddragon_version.json") == {"version": _OLD}
    assert f"FAILED {table}" in caplog.text
    assert "'1002'" in caplog.text
    for other in set(_ROWS) - {table}:
        assert _load(meta / other) == _doc(other, _LIVE)

    replies[table] = _doc(table, _LIVE)
    del fetched[:]
    assert dp.cmd_ddragon() is True
    assert sorted(fetched) == sorted(_URL_NAMES)
    assert _load(meta / table) == _doc(table, _LIVE)


@pytest.mark.parametrize(("table", "field", "value"), _CASES)
def test_a_bad_row_on_disk_is_downloaded_again_at_the_same_patch(pipeline, table, field, value):
    meta, _, fetched = pipeline
    for name in _ROWS:
        _store(meta, name, _doc(name, _LIVE))
    _store(meta, table, _doc(table, _LIVE, **{field: value}))
    _record(meta, _LIVE)
    assert dp.cmd_ddragon() is True
    assert sorted(fetched) == sorted(_URL_NAMES)
    assert _load(meta / table) == _doc(table, _LIVE)


@pytest.mark.parametrize(("table", "field", "value"), _CASES)
def test_every_step_names_a_table_with_a_bad_row_instead_of_raising(
    pipeline, table, field, value, caplog,
):
    meta, _, _ = pipeline
    _store(meta, table, _doc(table, _LIVE, **{field: value}))
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert _INDEX_STEPS[table]() is False
        assert table in caplog.text
        caplog.clear()
        assert dp.cmd_icons() is (table == _ITEMS)
        assert (table in caplog.text) is (table != _ITEMS)


@pytest.mark.parametrize("where", ["name", "full", "row_id", "version"])
@pytest.mark.parametrize("table", sorted(_ROWS))
def test_a_lone_surrogate_never_reaches_a_step(pipeline, table, where, caplog):
    meta, replies, fetched = pipeline
    replies[table] = _with_lone_surrogate(table, where)
    assert dp.cmd_ddragon() is False
    assert _load(meta / table) == _doc(table, _OLD)
    assert _load(meta / "ddragon_version.json") == {"version": _OLD}

    for name in _ROWS:
        _store(meta, name, _doc(name, _LIVE))
    _store(meta, table, replies[table])
    _record(meta, _LIVE)
    caplog.clear()
    assert _INDEX_STEPS[table]() is False
    assert table in caplog.text
    assert dp.cmd_icons() is (table == _ITEMS)

    replies[table] = _doc(table, _LIVE)
    del fetched[:]
    assert dp.cmd_ddragon() is True
    assert sorted(fetched) == sorted(_URL_NAMES)
    assert _load(meta / table) == _doc(table, _LIVE)


@pytest.mark.parametrize(("table", "field"), [
    *((table, field) for table, row in _ROWS.items() for field in row), (_CHAMPIONS, "full"),
    (_SPELLS, "full"),
])
def test_a_row_without_the_field_is_still_usable_by_every_step(pipeline, table, field):
    meta, replies, _ = pipeline
    doc = _doc(table, _LIVE)
    if field == "full":
        doc["data"]["1002"]["image"] = {}
    else:
        del doc["data"]["1002"][field]
    replies[table] = doc
    assert dp.cmd_ddragon() is True
    assert _load(meta / table) == doc
    assert _INDEX_STEPS[table]() is True
    assert dp.cmd_icons() is True


@pytest.mark.parametrize(("table", "changed"), [
    (_CHAMPIONS, {"key": ""}), (_SPELLS, {"key": ""}), (_SPELLS, {"key": 4}),
    (_CHAMPIONS, {"name": ""}), (_ITEMS, {"name": ""}), (_SPELLS, {"name": ""}),
    (_SPELLS, {"cooldown": []}),
])
def test_an_empty_field_or_a_plain_number_key_is_usable_by_every_step(pipeline, table, changed):
    meta, replies, _ = pipeline
    replies[table] = _doc(table, _LIVE, **changed)
    assert dp.cmd_ddragon() is True
    assert _load(meta / table) == replies[table]
    assert _INDEX_STEPS[table]() is True
    assert dp.cmd_icons() is True


def test_an_item_image_no_step_reads_is_not_judged(pipeline):
    meta, replies, _ = pipeline
    replies[_ITEMS] = _doc(_ITEMS, _LIVE, image=None)
    assert dp.cmd_ddragon() is True
    assert _load(meta / _ITEMS) == replies[_ITEMS]


def test_every_tracked_table_is_usable():
    for tail, name in _URL_NAMES.items():
        paths = [_ROOT / "data" / "meta" / name,
                 *sorted((_ROOT / "data" / "meta_build" / "ddragon").glob(f"*/{tail}"))]
        assert len(paths) > 1
        for path in paths:
            doc = _load(path)
            assert dp._checked_meta_doc(doc, name) is doc, path
