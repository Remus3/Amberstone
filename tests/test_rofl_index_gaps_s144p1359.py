"""A valid archive index that misses files the archive holds is filled (S144-P-1359).

An index written after a crash, or a pass that ended before its last write, left
replays in the folder with no entry. No later pass ever added them, and a pull
fetched such a replay again.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import rofl_archive as ra

REPLAY = b"RIOT\x02\x00" + b"\x01" * 32
LOST, KNOWN = "NA1-1000000001.rofl", "NA1-1000000002.rofl"
LOST_ID, KNOWN_ID = "NA1_1000000001", "NA1_1000000002"
LOST_CLIP, KNOWN_CLIP = "16-13_NA1-1000000001_01.webm", "16-13_NA1-1000000002_01.webm"
# A size the file does not have, so an entry that is made again is seen.
KNOWN_ENTRY = {"file": KNOWN, "size": 5, "archived_at": "2026-01-01T00:00:00+00:00",
               "source": "match_v5_replays"}


def _never_fetch(url: str) -> bytes:
    msg = f"fetched a replay the archive already holds: {url}"
    raise AssertionError(msg)


def _archive_pass(src: Path, arc: Path) -> None:
    ra.archive_replays(src, arc)


def _download_pass(_src: Path, arc: Path) -> None:
    ra.download_replays([], arc, fetcher=_never_fetch)


PASSES = [pytest.param(_archive_pass, id="archive"),
          pytest.param(_download_pass, id="download")]


@pytest.fixture(name="folders")
def _folders(tmp_path: Path) -> tuple[Path, Path]:
    src, arc = tmp_path / "Source", tmp_path / "arc"
    src.mkdir()
    (arc / "highlights").mkdir(parents=True)
    for name in (LOST, KNOWN):
        (arc / name).write_bytes(REPLAY)
    (arc / "index.json").write_text(
        json.dumps({"replays": {KNOWN_ID: KNOWN_ENTRY}}), encoding="utf-8")
    return src, arc


def _replays(arc: Path) -> dict:
    return json.loads((arc / "index.json").read_text(encoding="utf-8"))["replays"]


@pytest.mark.parametrize("run", PASSES)
def test_a_held_replay_with_no_entry_gets_one(folders, run):
    src, arc = folders
    run(src, arc)

    replays = _replays(arc)
    assert set(replays) == {LOST_ID, KNOWN_ID}
    assert (replays[LOST_ID]["file"], replays[LOST_ID]["size"]) == (LOST, len(REPLAY))
    # When it was archived is not known, so no date is made up.
    assert "archived_at" not in replays[LOST_ID]
    assert replays[KNOWN_ID] == KNOWN_ENTRY


def test_a_held_clip_with_no_entry_gets_one(folders):
    src, arc = folders
    for name in (LOST_CLIP, KNOWN_CLIP):
        (arc / "highlights" / name).write_bytes(b"webm")
    known = {"file": KNOWN_CLIP, "size": 5}
    index = arc / "clips.json"
    index.write_text(json.dumps({"clips": {f"{KNOWN_ID}_01": known}}), encoding="utf-8")

    ra.archive_highlights(src, arc)

    clips = json.loads(index.read_text(encoding="utf-8"))["clips"]
    assert set(clips) == {f"{LOST_ID}_01", f"{KNOWN_ID}_01"}
    assert clips[f"{LOST_ID}_01"]["file"] == LOST_CLIP
    assert clips[f"{KNOWN_ID}_01"] == known


def test_a_held_replay_with_no_entry_is_not_downloaded_again(folders):
    _src, arc = folders
    res = ra.download_replays([f"https://replays.invalid/{LOST_ID}.rofl"], arc,
                              fetcher=_never_fetch)
    assert res.skipped == [LOST_ID]


def test_a_blank_file_gets_no_entry_and_is_copied_again(folders):
    src, arc = folders
    (arc / LOST).write_bytes(b"\x00" * 64)
    _download_pass(src, arc)
    assert set(_replays(arc)) == {KNOWN_ID}

    (src / LOST).write_bytes(REPLAY)
    assert ra.archive_replays(src, arc).copied == [LOST_ID]
    assert (arc / LOST).read_bytes() == REPLAY


@pytest.mark.parametrize("run", PASSES)
def test_a_complete_index_is_not_written_and_no_replay_is_opened(folders, monkeypatch, run):
    """A pass runs every 15 minutes over thousands of files, so it lists names only."""
    src, arc = folders
    run(src, arc)
    opened, written = [], []
    real_open = Path.open

    def spy_open(self, *args, **kwargs):
        opened.append(self.name)
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", spy_open)
    monkeypatch.setattr(ra, "_atomic_write_json", lambda path, _index: written.append(path))
    run(src, arc)

    assert [name for name in opened if name.endswith(".rofl")] == []
    assert written == []


@pytest.mark.parametrize("fault", ["listing", "write"])
def test_a_fault_while_filling_does_not_stop_the_copy(folders, monkeypatch, fault):
    src, arc = folders
    fresh = "NA1-1000000003.rofl"
    (src / fresh).write_bytes(REPLAY)
    real_iterdir, real_write = Path.iterdir, ra._atomic_write_json
    writes = []

    def no_listing(self):
        if self == arc:
            raise PermissionError(13, "denied")
        return real_iterdir(self)

    def first_write_fails(target, payload):
        writes.append(target)
        if len(writes) == 1:
            raise PermissionError(13, "locked")
        real_write(target, payload)

    if fault == "listing":
        monkeypatch.setattr(Path, "iterdir", no_listing)
    else:
        monkeypatch.setattr(ra, "_atomic_write_json", first_write_fails)

    assert ra.archive_replays(src, arc).copied == ["NA1_1000000003"]
    assert (arc / fresh).read_bytes() == REPLAY
    replays = _replays(arc)
    assert replays[KNOWN_ID] == KNOWN_ENTRY
    assert "NA1_1000000003" in replays
