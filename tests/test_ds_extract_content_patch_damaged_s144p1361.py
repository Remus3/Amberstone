"""S144-P-1361: a damaged abilities file no longer stops the patch extract.

`tools/daemon_slayer_extract.py` copies one optional field, the Meraki content
patch, from `champion_abilities.json` into the manifest. The read is best
effort, and a file cut short already gave None. A bad byte, a too-deep file or
a file that is not an object raised instead. That ended the whole extract after
every download and before the first write, so the patch got no snapshot.

Each of those files now gives None, with one warning that names the file.
"""
from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from tools import daemon_slayer_extract as dse  # noqa: E402

_NAME = "champion_abilities.json"
_DAMAGED = {
    "cut short": b'{"meraki_content_patch": "25.',
    "empty": b"",
    "nul bytes": b"\x00" * 64,
    "bad byte": b'{"meraki_content_patch": "\xff"}',
    "too deep": b"[" * 200_000,
    "a list": b'["25.15"]',
    "a string": b'"25.15"',
    "a number": b"7",
    "null": b"null",
}
_damaged = pytest.mark.parametrize("raw", _DAMAGED.values(), ids=_DAMAGED.keys())


@_damaged
def test_a_damaged_file_gives_none_and_one_warning(tmp_path, caplog, raw) -> None:
    (tmp_path / _NAME).write_bytes(raw)
    with caplog.at_level(logging.WARNING, logger=dse.log.name):
        assert dse._meraki_content_patch_from_abilities(tmp_path) is None
    assert len(caplog.records) == 1
    assert _NAME in caplog.records[0].getMessage()


@pytest.mark.parametrize("value", [25.15, ["25.15"], {"patch": "25.15"}, True])
def test_a_value_that_is_not_text_gives_none(tmp_path, value) -> None:
    doc = {"meraki_content_patch": value}
    (tmp_path / _NAME).write_bytes(json.dumps(doc).encode())
    assert dse._meraki_content_patch_from_abilities(tmp_path) is None


def test_a_file_that_cannot_be_opened_gives_none(tmp_path) -> None:
    (tmp_path / _NAME).mkdir()
    assert dse._meraki_content_patch_from_abilities(tmp_path) is None


@pytest.mark.parametrize(("raw", "expected"), [
    (b'{"meraki_content_patch": "25.15"}', "25.15"),
    (b'{"version": "16.11.1"}', None),
    (b'{"meraki_content_patch": null}', None),
    (None, None),
], ids=["recorded", "no field", "recorded as null", "no file"])
def test_a_good_or_absent_file_reads_as_before_with_no_warning(
        tmp_path, caplog, raw, expected) -> None:
    if raw is not None:
        (tmp_path / _NAME).write_bytes(raw)
    with caplog.at_level(logging.WARNING, logger=dse.log.name):
        assert dse._meraki_content_patch_from_abilities(tmp_path) == expected
    assert caplog.records == []


@_damaged
def test_the_manifest_is_still_built_beside_a_damaged_file(
        tmp_path, monkeypatch, raw) -> None:
    monkeypatch.setattr(dse, "ROOT", tmp_path)
    (tmp_path / _NAME).write_bytes(raw)
    snapshot = dse.DDragonSnapshot(version="16.23.1", champions={}, items={})
    lolmath = dse.LolmathExtract(
        cooldowns={}, roles={}, ratings={}, lane_positions=[], scenarios={},
        chunk_url="", chunk_bytes=0, aram_modifiers={}, damage_distribution={},
        skill_orders={}, data_chunk_url="", data_chunk_bytes=0)
    manifest = dse.build_manifest(lolmath, snapshot, tmp_path)
    assert manifest["ddragon_version"] == "16.23.1"
    assert manifest["meraki_items"]["content_patch"] is None
