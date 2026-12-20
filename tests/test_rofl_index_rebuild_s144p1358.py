"""A damaged archive index is rebuilt from the archive folder (S144-P-1358).

The client prunes its own Replays and Highlights folders, so most archived files
have no source left. The old recovery started an empty index and filled it from
the source folder only. Every pruned file lost its entry, the next API pull
fetched a replay the archive already held, and the damaged index was overwritten.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import rofl_archive as ra

REPLAY = b"RIOT\x02\x00" + b"\x01" * 32
HELD, FRESH = "NA1-1000000001.rofl", "NA1-1000000002.rofl"
HELD_ID, FRESH_ID = "NA1_1000000001", "NA1_1000000002"
HELD_CLIP, FRESH_CLIP = "16-13_NA1-1000000001_01.webm", "16-13_NA1-1000000002_01.webm"
DAMAGED = [
    pytest.param(b"{not json", id="torn"),
    pytest.param(b"", id="empty"),
    pytest.param(b"\xff\xfe\x00", id="not-utf8"),
    pytest.param(b"[" * 200_000, id="too-deep"),
    pytest.param(b"[1, 2]", id="a-list"),
    pytest.param(b'{"replays": [], "clips": []}', id="wrong-collection"),
]


def _folders(tmp_path: Path) -> tuple[Path, Path]:
    src, arc = tmp_path / "Source", tmp_path / "arc"
    src.mkdir()
    (arc / "highlights").mkdir(parents=True)
    return src, arc


def _kept(index: Path) -> list[bytes]:
    return [p.read_bytes() for p in index.parent.glob(f"{index.name}.damaged-*")]


def _never_fetch(url: str) -> bytes:
    msg = f"fetched a replay the archive already holds: {url}"
    raise AssertionError(msg)


@pytest.mark.parametrize("damage", DAMAGED)
def test_a_pruned_replay_keeps_its_entry(tmp_path, damage):
    src, arc = _folders(tmp_path)
    (arc / HELD).write_bytes(REPLAY)
    (src / FRESH).write_bytes(REPLAY)
    index = arc / "index.json"
    index.write_bytes(damage)

    res = ra.archive_replays(src, arc, index)

    assert res.copied == [FRESH_ID]
    replays = json.loads(index.read_text(encoding="utf-8"))["replays"]
    assert set(replays) == {HELD_ID, FRESH_ID}
    assert (replays[HELD_ID]["file"], replays[HELD_ID]["size"]) == (HELD, len(REPLAY))
    # When it was archived is not known any more, so no date is made up.
    assert "archived_at" not in replays[HELD_ID]
    assert _kept(index) == [damage]


@pytest.mark.parametrize("damage", DAMAGED)
def test_a_pruned_clip_keeps_its_entry(tmp_path, damage):
    src, arc = _folders(tmp_path)
    (arc / "highlights" / HELD_CLIP).write_bytes(b"webm")
    (src / FRESH_CLIP).write_bytes(b"webm")
    index = arc / "clips.json"
    index.write_bytes(damage)

    res = ra.archive_highlights(src, arc, index)

    assert res.copied == [f"{FRESH_ID}_01"]
    clips = json.loads(index.read_text(encoding="utf-8"))["clips"]
    assert set(clips) == {f"{HELD_ID}_01", f"{FRESH_ID}_01"}
    held = clips[f"{HELD_ID}_01"]
    assert (held["file"], held["match_id"], held["patch"], held["clip_index"],
            held["size"]) == (HELD_CLIP, HELD_ID, "16.13", "01", 4)
    assert _kept(index) == [damage]


def test_a_held_replay_is_not_downloaded_again(tmp_path):
    _src, arc = _folders(tmp_path)
    (arc / HELD).write_bytes(REPLAY)
    index = arc / "index.json"
    index.write_bytes(b"{not json")

    res = ra.download_replays([f"https://replays.invalid/{HELD_ID}.rofl"], arc,
                              index, fetcher=_never_fetch)

    assert res.skipped == [HELD_ID]
    assert sorted(p.name for p in arc.glob("*.rofl")) == [HELD]
    # Nothing was downloaded, and the rebuilt index is still on disk.
    assert set(json.loads(index.read_text(encoding="utf-8"))["replays"]) == {HELD_ID}


def test_a_blank_archived_file_is_copied_again(tmp_path):
    """The crash that tore the index can leave a file of zero bytes beside it."""
    src, arc = _folders(tmp_path)
    (arc / HELD).write_bytes(b"\x00" * 64)
    (arc / FRESH).write_bytes(b"")
    for name in (HELD, FRESH):
        (src / name).write_bytes(REPLAY)
    index = arc / "index.json"
    index.write_bytes(b"\x00" * 64)

    res = ra.archive_replays(src, arc, index)

    assert res.copied == [HELD_ID, FRESH_ID]
    assert (arc / HELD).read_bytes() == (arc / FRESH).read_bytes() == REPLAY


@pytest.mark.parametrize("refused", [1, 99], ids=["lock-clears-at-once", "lock-stays"])
def test_a_locked_index_is_not_replaced(tmp_path, monkeypatch, refused):
    """A locked index may be a good one: copy the replays, leave the index alone."""
    src, arc = _folders(tmp_path)
    (src / FRESH).write_bytes(REPLAY)
    index = arc / "index.json"
    good = json.dumps({"replays": {HELD_ID: {"file": HELD}}}).encode()
    index.write_bytes(good)
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}
    reads = []

    def locked(name):
        def read(self, *args, **kwargs):
            if self == index:
                reads.append(name)
                if len(reads) <= refused:
                    raise PermissionError(13, "locked")
            return real[name](self, *args, **kwargs)
        return read

    with monkeypatch.context() as patch:
        for name in real:
            patch.setattr(Path, name, locked(name))
        res = ra.archive_replays(src, arc, index)

    assert res.copied == [FRESH_ID]
    assert (arc / FRESH).read_bytes() == REPLAY
    assert index.read_bytes() == good
    assert _kept(index) == []


def test_an_index_with_a_byte_order_mark_is_read(tmp_path):
    src, arc = _folders(tmp_path)
    index = arc / "index.json"
    entry = {"file": HELD, "archived_at": "2026-01-01T00:00:00+00:00"}
    index.write_bytes(b"\xef\xbb\xbf" + json.dumps({"replays": {HELD_ID: entry}}).encode())

    ra.archive_replays(src, arc, index)

    assert ra.load_index(index)["replays"] == {HELD_ID: entry}
    assert _kept(index) == []


def test_the_same_damage_is_kept_once(tmp_path):
    src, arc = _folders(tmp_path)
    index = arc / "index.json"
    for _ in range(2):
        index.write_bytes(b"{not json")
        ra.archive_replays(src, arc, index)
    assert _kept(index) == [b"{not json"]
