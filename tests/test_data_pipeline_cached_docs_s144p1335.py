"""S144-P-1335: a damaged cached file never stops a patch refresh.

``scripts/data_pipeline.py`` (the scheduled RC-PatchRefresh job) reads three
files it wrote itself to decide what to fetch. Each is replaceable from the
CDN, yet a damaged one ended the run, and nothing rewrote it:

  * ``ddragon_version.json`` raised when it did not parse or was not an object,
    before the force check, so even a forced refresh failed until a person
    deleted the file;
  * ``ddragon_runes_version.json`` raised on a too-deep file;
  * ``ddragon_runes.json`` raised whenever its version record was current.

An unusable file now counts as not downloaded, so the run fetches and rewrites
it. A BOM file (what PowerShell 5.1 writes) is usable and is read.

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
_DEEP = b"[" * 100_000 + b"]" * 100_000
_MARKER = json.dumps({"version": _LIVE}).encode("utf-8")
_TABLE = {"version": _LIVE, "data": {"1001": {"name": "Row"}}}
_RUNES = [{"id": 1, "name": "Tree", "icon": "", "slots": [{"runes": []}]}]

_DAMAGED = {
    "not_json": b"{ not json",
    "cut_short": _MARKER[:-4],
    "empty": b"",
    "not_utf8": b'{"version": "\xff\xfe"}',
    "string": b'"99.2.1"',
    "null": b"null",
    "too_deep": _DEEP,
    "huge_int": b'{"version": "99.2.1", "n": ' + b"9" * 5000 + b"}",
}
_BAD_MARKER = {
    **_DAMAGED,
    "list": b'["99.2.1"]',
    "no_version": b"{}",
    "version_not_text": b'{"version": 99}',
}
_BAD_RUNES = {**_DAMAGED, "object": b"{}", "empty_list": b"[]"}


def _cases(table):
    return [pytest.param(raw, id=name) for name, raw in table.items()]


@pytest.fixture
def pipeline(tmp_path, monkeypatch):
    meta = tmp_path / "meta"
    icons = tmp_path / "icons"
    meta.mkdir()
    icons.mkdir()
    fetched = []

    def _fetch(url, timeout=15):
        name = url.rsplit("/", 1)[-1]
        fetched.append(name)
        return _RUNES if name == "runesReforged.json" else _TABLE

    monkeypatch.setattr(dp, "META", meta)
    monkeypatch.setattr(dp, "ICONS", icons)
    monkeypatch.setattr(dp, "_download_icon", lambda *a, **k: False)
    monkeypatch.setattr(dp, "_get_live_version", lambda: _LIVE)
    monkeypatch.setattr(dp, "_fetch_json", _fetch)
    return meta, fetched


def _load(path):
    return json.loads(path.read_bytes().decode("utf-8"))


@pytest.mark.parametrize("force", [False, True])
@pytest.mark.parametrize("raw", _cases(_BAD_MARKER))
def test_an_unusable_version_marker_is_refreshed_and_rewritten(pipeline, raw, force):
    meta, fetched = pipeline
    marker = meta / "ddragon_version.json"
    marker.write_bytes(raw)
    assert dp.cmd_ddragon(force=force) is True
    assert sorted(fetched) == ["champion.json", "item.json", "summoner.json"]
    assert _load(marker)["version"] == _LIVE


@pytest.mark.parametrize("raw", _cases(_BAD_MARKER))
def test_the_meta_command_reports_an_unusable_marker(pipeline, raw, caplog):
    meta, _ = pipeline
    (meta / "ddragon_version.json").write_bytes(raw)
    with caplog.at_level(logging.INFO, logger="data_pipeline"):
        dp.cmd_meta()
    assert "Status: NOT DOWNLOADED" in caplog.text
    assert "ddragon_version.json is unreadable or names no patch" in caplog.text


@pytest.mark.parametrize("prefix", [b"", _BOM], ids=["plain", "bom"])
def test_a_usable_marker_at_the_live_patch_skips(pipeline, prefix, caplog):
    meta, fetched = pipeline
    (meta / "ddragon_version.json").write_bytes(prefix + _MARKER)
    for name in ("champions", "items", "summoner_spells"):  # S144-P-1336
        (meta / f"ddragon_{name}.json").write_bytes(json.dumps(_TABLE).encode("utf-8"))
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert fetched == []
    assert caplog.text == ""


def test_an_absent_marker_downloads_without_a_warning(pipeline, caplog):
    _, fetched = pipeline
    with caplog.at_level(logging.WARNING, logger="data_pipeline"):
        assert dp.cmd_ddragon() is True
    assert len(fetched) == 3
    assert caplog.text == ""


def test_a_failed_fetch_leaves_the_damaged_marker_for_the_next_run(pipeline, monkeypatch):
    meta, _ = pipeline
    marker = meta / "ddragon_version.json"
    marker.write_bytes(b"{ not json")

    def _down(url, timeout=15):
        raise OSError("offline")

    monkeypatch.setattr(dp, "_fetch_json", _down)
    assert dp.cmd_ddragon() is False
    assert marker.read_bytes() == b"{ not json"


@pytest.mark.parametrize("raw", _cases(_BAD_MARKER))
def test_an_unusable_runes_version_refetches_the_runes(pipeline, raw):
    meta, fetched = pipeline
    (meta / "ddragon_runes.json").write_bytes(json.dumps(_RUNES).encode("utf-8"))
    (meta / "ddragon_runes_version.json").write_bytes(raw)
    assert dp.cmd_runes() is True
    assert fetched == ["runesReforged.json"]
    assert _load(meta / "ddragon_runes_version.json") == {"version": _LIVE}


@pytest.mark.parametrize("raw", _cases(_BAD_RUNES))
def test_an_unusable_runes_file_is_refetched_at_the_same_patch(pipeline, raw):
    meta, fetched = pipeline
    (meta / "ddragon_runes.json").write_bytes(raw)
    (meta / "ddragon_runes_version.json").write_bytes(_MARKER)
    assert dp.cmd_runes() is True
    assert fetched == ["runesReforged.json"]
    assert _load(meta / "ddragon_runes.json") == _RUNES


@pytest.mark.parametrize("prefix", [b"", _BOM], ids=["plain", "bom"])
def test_usable_runes_at_the_live_patch_are_not_refetched(pipeline, prefix):
    meta, fetched = pipeline
    (meta / "ddragon_runes.json").write_bytes(prefix + json.dumps(_RUNES).encode("utf-8"))
    (meta / "ddragon_runes_version.json").write_bytes(prefix + _MARKER)
    assert dp.cmd_runes() is True
    assert fetched == []
