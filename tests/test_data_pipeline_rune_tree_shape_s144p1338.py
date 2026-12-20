"""S144-P-1338: a rune tree the icon step cannot walk never reaches the disk.

``cmd_runes`` in ``scripts/data_pipeline.py`` wrote a rune list whose tree held
a bad ``slots`` or ``icon`` value, recorded the live patch, then raised in the
icon loop. The next run found the same file at the live patch and raised again,
until the patch moved. In ``all`` the raise also skipped every later step.

Now such a reply takes the FAILED path (the good file stays, no patch is
recorded) and such a file on disk is downloaded again at the same patch.

No network and no real repo file: every path written is under tmp_path and the
fetches are stubbed. The tracked rune files are only read.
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
_RUNE = {"id": 2, "name": "Rune", "icon": "perk-images/Rune.png"}


def _tree(name, **changed):
    tree = {"id": 1, "name": name, "icon": "perk-images/Tree.png",
            "slots": [{"runes": [dict(_RUNE)]}]}
    return {**tree, **changed}


def _without(record, key):
    return {k: v for k, v in record.items() if k != key}


def _slots(rune):
    return [{"runes": [dict(_RUNE), rune]}]


_BAD_TREES = {
    "error_object": {"error": "x"},
    "slots_missing": _without(_tree("Bad"), "slots"),
    "slots_null": _tree("Bad", slots=None),
    "slots_number": _tree("Bad", slots=7),
    "slots_object": _tree("Bad", slots={"runes": [_RUNE]}),
    "slots_empty": _tree("Bad", slots=[]),
    "slot_null": _tree("Bad", slots=[{"runes": [_RUNE]}, None]),
    "runes_missing": _tree("Bad", slots=[{}]),
    "runes_null": _tree("Bad", slots=[{"runes": None}]),
    "runes_object": _tree("Bad", slots=[{"runes": {"icon": "x.png"}}]),
    "rune_null": _tree("Bad", slots=_slots(None)),
    "rune_text": _tree("Bad", slots=_slots("Rune")),
    "rune_icon_missing": _tree("Bad", slots=_slots(_without(_RUNE, "icon"))),
    "rune_icon_null": _tree("Bad", slots=_slots({**_RUNE, "icon": None})),
    "icon_missing": _without(_tree("Bad"), "icon"),
    "icon_null": _tree("Bad", icon=None),
    "icon_number": _tree("Bad", icon=7),
}
_CASES = [pytest.param(tree, id=name) for name, tree in _BAD_TREES.items()]


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    """Good runes of the old patch; returns (meta dir, reply holder, fetched, icons)."""
    meta = tmp_path / "meta"
    meta.mkdir()
    reply = {"runes": [_tree(_LIVE)]}
    fetched, icons = [], []

    def _fetch(url, timeout=15):
        fetched.append(url.rsplit("/", 1)[-1])
        return copy.deepcopy(reply["runes"])

    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", tmp_path / "icons")
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_json", _fetch)
    monkeypatch.setattr(dp, "_download_icon",
                        lambda url, dest, label="": icons.append(dest.name) or True)
    _store(meta, [_tree(_OLD)], _OLD)
    return meta, reply, fetched, icons


def _store(meta, trees, version):
    (meta / "ddragon_runes.json").write_bytes(json.dumps(trees).encode("utf-8"))
    (meta / "ddragon_runes_version.json").write_bytes(
        json.dumps({"version": version}).encode("utf-8"))


def _stored(meta):
    return (json.loads((meta / "ddragon_runes.json").read_bytes()),
            json.loads((meta / "ddragon_runes_version.json").read_bytes())["version"])


@pytest.mark.parametrize("bad", _CASES)
def test_a_reply_with_a_bad_tree_keeps_the_good_file_and_is_asked_for_again(pipeline, bad, caplog):
    meta, reply, fetched, icons = pipeline
    reply["runes"] = [_tree(_LIVE), bad]
    with caplog.at_level(logging.ERROR, logger="data_pipeline"):
        assert dp.cmd_runes() is False
    assert _stored(meta) == ([_tree(_OLD)], _OLD)
    assert icons == []
    assert "FAILED rune JSON" in caplog.text

    reply["runes"] = [_tree(_LIVE)]
    assert dp.cmd_runes() is True
    assert len(fetched) == 2
    assert _stored(meta) == ([_tree(_LIVE)], _LIVE)


@pytest.mark.parametrize("bad", _CASES)
def test_a_bad_tree_on_disk_is_downloaded_again_at_the_same_patch(pipeline, bad):
    meta, _, fetched, icons = pipeline
    _store(meta, [_tree(_LIVE), bad], _LIVE)
    assert dp.cmd_runes() is True
    assert fetched == ["runesReforged.json"]
    assert _stored(meta) == ([_tree(_LIVE)], _LIVE)
    assert icons == ["Tree.png", "Rune.png"]


def test_good_runes_at_the_live_patch_are_not_fetched_and_every_icon_is_asked_for(pipeline):
    meta, _, fetched, icons = pipeline
    _store(meta, [_tree("One"), _tree("Two", icon="")], _LIVE)
    assert dp.cmd_runes() is True
    assert fetched == []
    assert icons == ["Tree.png", "Rune.png", "Rune.png"]


def test_every_tracked_rune_file_is_usable():
    paths = [_ROOT / "data" / "meta" / "ddragon_runes.json",
             *sorted((_ROOT / "data" / "meta_build" / "ddragon").glob("*/runesReforged.json"))]
    assert len(paths) > 1
    for path in paths:
        assert dp._is_rune_list(json.loads(path.read_bytes())), path.parent.name
