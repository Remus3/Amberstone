"""True-audit of tools/rofl_dedupe.py, the daily job that relinks replay files.

Each test names one fault of the old tool. The worst: a replay rewritten after
it was hashed was still swapped for the older copy, so its new bytes were lost.

Every path is under tmp_path: `archive` points the tool's default root and its
data/ folder there. Match ids and player names are synthetic (RM-906).
"""
from __future__ import annotations

import io
import json
import os
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from core import polled_json  # noqa: E402
from tools import rofl_dedupe  # noqa: E402

_NAME = "NA1_1000000001.rofl"
_GB = 2**30


@pytest.fixture
def archive(tmp_path, monkeypatch):
    root = tmp_path / "archive"
    root.mkdir()
    monkeypatch.setattr(rofl_dedupe, "DEFAULT_ROOT", root)
    monkeypatch.setattr(rofl_dedupe, "__file__", str(tmp_path / "tools" / "rofl_dedupe.py"))
    return root


def _put(root: Path, player: str, body: bytes, name: str = _NAME) -> Path:
    path = root / "players" / "MID" / player / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    return path


def _growth(root: Path) -> Path:
    return root.parent / "data" / "rofl_archive_growth.jsonl"


def _rows(root: Path) -> list[dict]:
    return [json.loads(ln) for ln in _growth(root).read_text(encoding="utf-8").splitlines()]


def _same(a: Path, b: Path) -> bool:
    return a.stat().st_ino == b.stat().st_ino


def _no_scratch(root: Path) -> bool:
    return not list(root.rglob("*.tmp"))


def _after_plan(monkeypatch, act) -> None:
    """Run *act* between the hashing and the first swap."""
    real = rofl_dedupe.plan

    def planned(root):
        out = real(root)
        act()
        return out

    monkeypatch.setattr(rofl_dedupe, "plan", planned)


# --- a replay that changed after it was hashed ------------------------------

def test_a_duplicate_rewritten_after_hashing_keeps_its_new_bytes(archive, monkeypatch, capsys):
    _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    _after_plan(monkeypatch, lambda: other.write_bytes(b"the new and longer body" * 50))
    assert rofl_dedupe.main(["--apply"]) == 0
    assert other.read_bytes() == b"the new and longer body" * 50
    assert "changed 1" in capsys.readouterr().out
    assert _no_scratch(archive)


def test_a_same_size_rewrite_of_the_duplicate_is_seen(archive, monkeypatch):
    _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)

    def rewrite():
        other.write_bytes(b"new" * 50)
        os.utime(other, ns=(10**18, 10**18))

    _after_plan(monkeypatch, rewrite)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert other.read_bytes() == b"new" * 50


def test_a_keeper_rewritten_after_hashing_is_not_spread(archive, monkeypatch):
    keeper = _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    _after_plan(monkeypatch, lambda: keeper.write_bytes(b"truncated"))
    assert rofl_dedupe.main(["--apply"]) == 0
    assert other.read_bytes() == b"old" * 50
    assert _no_scratch(archive)


def test_a_file_replaced_during_hashing_is_not_linked_over(archive, monkeypatch):
    """The stat the swap is checked against is taken BEFORE the read."""
    _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    real = rofl_dedupe.digest

    def digest(path):
        out = real(path)
        if path == other:
            other.write_bytes(b"landed while hashing")
        return out

    monkeypatch.setattr(rofl_dedupe, "digest", digest)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert other.read_bytes() == b"landed while hashing"


def test_a_replay_deleted_after_hashing_is_not_brought_back(archive, monkeypatch):
    _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    _after_plan(monkeypatch, other.unlink)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert not other.exists()
    assert _no_scratch(archive)


def test_a_keeper_deleted_after_hashing_costs_nothing(archive, monkeypatch, capsys):
    keeper = _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    _after_plan(monkeypatch, keeper.unlink)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert other.read_bytes() == b"old" * 50
    assert "failed 0, changed 1" in capsys.readouterr().out


def test_a_replay_deleted_while_hashing_is_not_an_error(archive, monkeypatch):
    _put(archive, "alpha", b"old" * 50)
    other = _put(archive, "bravo", b"old" * 50)
    real = rofl_dedupe.digest

    def digest(path):
        other.unlink(missing_ok=True)
        return real(path)

    monkeypatch.setattr(rofl_dedupe, "digest", digest)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _rows(archive)[-1]["unreadable"] == 0


# --- one bad file does not stop the run -------------------------------------

def test_an_unreadable_replay_is_reported_and_the_rest_are_linked(archive, monkeypatch, capsys):
    bad = _put(archive, "alpha", b"x" * 90, "NA1_1000000001.rofl")
    _put(archive, "bravo", b"x" * 90, "NA1_1000000001.rofl")
    good_a = _put(archive, "alpha", b"y" * 90, "NA1_1000000002.rofl")
    good_b = _put(archive, "bravo", b"y" * 90, "NA1_1000000002.rofl")
    real = rofl_dedupe.digest

    def digest(path):
        if path == bad:
            raise PermissionError(13, "in use")
        return real(path)

    monkeypatch.setattr(rofl_dedupe, "digest", digest)
    assert rofl_dedupe.main(["--apply"]) == 1
    assert _same(good_a, good_b)
    out = capsys.readouterr().out
    assert "UNREADABLE" in out
    assert "alpha" in out
    assert _rows(archive)[-1]["unreadable"] == 1


def test_a_report_only_run_also_fails_on_an_unreadable_replay(archive, monkeypatch):
    _put(archive, "alpha", b"x" * 90)
    _put(archive, "bravo", b"x" * 90)

    def digest(_path):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(rofl_dedupe, "digest", digest)
    assert rofl_dedupe.main([]) == 1


def test_a_replay_that_vanishes_during_the_walk_is_not_an_error(archive, monkeypatch):
    gone = _put(archive, "alpha", b"x" * 90)
    _put(archive, "bravo", b"x" * 90)
    real = Path.rglob

    def rglob(self, pattern, **kw):
        found = list(real(self, pattern, **kw))
        gone.unlink(missing_ok=True)
        return iter(found)

    monkeypatch.setattr(Path, "rglob", rglob)
    assert rofl_dedupe.main(["--apply"]) == 0


def test_a_folder_named_like_a_replay_is_not_one(archive):
    for player in ("alpha", "bravo"):
        (archive / "players" / player / _NAME).mkdir(parents=True)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _rows(archive)[-1]["files"] == 0


# --- which files are linked -------------------------------------------------

def test_copies_are_linked_when_the_first_one_is_the_odd_one(archive):
    odd = _put(archive, "alpha", b"cut short")
    b = _put(archive, "bravo", b"whole" * 40)
    c = _put(archive, "carol", b"whole" * 40)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _same(b, c)
    assert not _same(odd, b)
    assert odd.read_bytes() == b"cut short"


def test_copies_of_different_sizes_are_never_linked(archive, capsys):
    """Their bytes are not hashed, so "no hash" must not read as "same"."""
    a = _put(archive, "alpha", b"1" * 10)
    b = _put(archive, "bravo", b"2" * 20)
    c = _put(archive, "carol", b"3" * 30)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert [len(p.read_bytes()) for p in (a, b, c)] == [10, 20, 30]
    assert capsys.readouterr().out.count("size differs from alpha") == 2


def test_two_unreadable_copies_are_never_linked(archive, monkeypatch):
    a = _put(archive, "alpha", b"1" * 10)
    b = _put(archive, "bravo", b"2" * 10)

    def digest(_path):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(rofl_dedupe, "digest", digest)
    assert rofl_dedupe.main(["--apply"]) == 1
    assert (a.read_bytes(), b.read_bytes()) == (b"1" * 10, b"2" * 10)


def test_same_size_copies_that_differ_are_named(archive, capsys):
    _put(archive, "alpha", b"1" * 10)
    _put(archive, "bravo", b"2" * 10)
    assert rofl_dedupe.main([]) == 0
    assert f"SKIP {_NAME} in bravo: content differs from alpha" in capsys.readouterr().out


def test_two_pairs_of_one_size_are_linked_by_content(archive):
    a = _put(archive, "alpha", b"1" * 90)
    b = _put(archive, "bravo", b"2" * 90)
    c = _put(archive, "carol", b"1" * 90)
    d = _put(archive, "delta", b"2" * 90)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _same(a, c)
    assert _same(b, d)
    assert not _same(a, b)
    assert b.read_bytes() == b"2" * 90


def test_the_copy_with_most_links_is_kept(archive):
    a = _put(archive, "alpha", b"z" * 90)
    b = _put(archive, "bravo", b"z" * 90)
    c = archive / "players" / "MID" / "carol" / _NAME
    c.parent.mkdir()
    os.link(b, c)
    kept = b.stat().st_ino
    assert rofl_dedupe.main(["--apply"]) == 0
    assert {p.stat().st_ino for p in (a, b, c)} == {kept}
    assert _rows(archive)[-1]["relinked"] == 1


def test_both_spellings_of_a_match_id_are_one_match_on_any_platform(archive):
    a = _put(archive, "alpha", b"e" * 90, "EUW1-1000000003.rofl")
    b = _put(archive, "alpha", b"e" * 90, "EUW1_1000000003.rofl")
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _same(a, b)


def test_quarantined_replays_are_left_alone(archive):
    a = _put(archive, "alpha", b"q" * 90)
    b = archive / "_quarantine" / _NAME
    b.parent.mkdir()
    b.write_bytes(b"q" * 90)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert not _same(a, b)
    assert _rows(archive)[-1]["files"] == 1


def test_an_archive_under_a_quarantine_folder_is_still_read(tmp_path, capsys):
    root = tmp_path / "_quarantine" / "copy"
    _put(root, "alpha", b"q" * 90)
    _put(root, "bravo", b"q" * 90)
    assert rofl_dedupe.main(["--root", str(root)]) == 0
    assert "relinkable     1 files" in capsys.readouterr().out


def test_a_root_that_is_a_file_is_refused(tmp_path):
    stray = tmp_path / "archive.rofl"
    stray.write_bytes(b"x")
    assert rofl_dedupe.main(["--root", str(stray)]) == 2


# --- the numbers it reports -------------------------------------------------

def test_the_plan_counts_one_set_of_bytes_once(archive):
    """Two paths of one inode free its bytes once, not twice."""
    for player in ("alpha", "bravo"):
        _put(archive, player, b"k" * 1000)
    for src, dst in (("alpha", "carol"), ("bravo", "delta")):
        target = archive / "players" / "MID" / dst / _NAME
        target.parent.mkdir()
        os.link(archive / "players" / "MID" / src / _NAME, target)
    found = rofl_dedupe.plan(archive)
    assert len(found.links) == 2
    assert found.reclaimable == 1000
    assert found.already == 2000
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _rows(archive)[-1]["reclaimed_bytes"] == 1000


def test_a_failed_swap_is_not_counted_as_reclaimed(archive, monkeypatch):
    _put(archive, "alpha", b"k" * 1000)
    _put(archive, "bravo", b"k" * 1000)

    def refuse(_src, _dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(polled_json, "_replace_with_retry", refuse)
    assert rofl_dedupe.main(["--apply"]) == 1
    row = _rows(archive)[-1]
    assert (row["relinked"], row["failed"], row["reclaimed_bytes"]) == (0, 1, 0)
    assert _no_scratch(archive)


def test_a_player_name_the_console_cannot_print_does_not_stop_the_run(archive, monkeypatch):
    _put(archive, "alpha", b"short")
    _put(archive, "\ud55c\uae00", b"longer body")
    a = _put(archive, "alpha", b"y" * 90, "NA1_1000000002.rofl")
    b = _put(archive, "bravo", b"y" * 90, "NA1_1000000002.rofl")
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(raw, encoding="cp1252"))
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _same(a, b)
    sys.stdout.flush()
    assert b"SKIP" in raw.getvalue()


def test_it_runs_with_no_console_at_all(archive, monkeypatch):
    """The scheduled task is pythonw.exe: sys.stdout is None there."""
    a = _put(archive, "alpha", b"y" * 90)
    b = _put(archive, "bravo", b"y" * 90)
    monkeypatch.setattr(sys, "stdout", None)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert _same(a, b)


# --- the growth log ---------------------------------------------------------

def _seed(root: Path, text: str) -> None:
    _growth(root).parent.mkdir(parents=True, exist_ok=True)
    _growth(root).write_bytes(text.encode("utf-8"))


@pytest.mark.parametrize("bad", [
    '{"files": 1, "act\n',
    "null\n",
    '{"at": "2026-01-01T00:00:00"}\n',
    '{"at": "not a time", "actual_bytes": 1}\n',
    '{"at": 5, "actual_bytes": 1}\n',
    '{"at": "2026-01-01T00:00:00", "actual_bytes": "1"}\n',
    '{"at": "2026-01-01T00:00:00+00:00", "actual_bytes": 1}\n',
])
def test_a_bad_growth_row_is_skipped(archive, capsys, bad):
    _seed(archive, bad + '{"at": "2026-01-02T00:00:00", "actual_bytes": 0}\n')
    _put(archive, "alpha", b"y" * 90)
    assert rofl_dedupe.main(["--apply"]) == 0
    assert "(2 total" in capsys.readouterr().out


def test_a_torn_last_row_does_not_swallow_the_new_one(archive):
    _seed(archive, '{"files": 1, "act')
    _put(archive, "alpha", b"y" * 90)
    assert rofl_dedupe.main(["--apply"]) == 0
    lines = _growth(archive).read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert json.loads(lines[1])["files"] == 1


def test_another_archive_does_not_enter_the_growth_log(archive, tmp_path, capsys):
    _put(tmp_path / "copy", "alpha", b"y" * 90)
    assert rofl_dedupe.main(["--root", str(tmp_path / "copy"), "--apply"]) == 0
    assert not _growth(archive).exists()
    assert "no size sample" in capsys.readouterr().out


def test_a_cap_already_passed_is_not_a_negative_number_of_days():
    lines = rofl_dedupe.growth_lines([
        {"at": "2026-01-01T00:00:00", "actual_bytes": 0},
        {"at": "2026-01-03T00:00:00", "actual_bytes": 220 * _GB},
    ])
    text = "\n".join(lines)
    assert "measured growth 110.00 GB/day over 2.0 days" in text
    assert "cap 200 GB already passed (now 220.0 GB)" in text
    assert "cap 250 GB reached in 0 days (now 220.0 GB)" in text


def test_growth_needs_half_a_day_of_history():
    rows = [{"at": "2026-01-01T00:00:00", "actual_bytes": 0},
            {"at": "2026-01-01T06:00:00", "actual_bytes": 5}]
    assert rofl_dedupe.growth_lines(rows) == ["only 6.0 h of history - need a day for a rate"]
    assert rofl_dedupe.growth_lines(rows[:1]) == []


def test_a_shrinking_archive_names_no_cap():
    lines = rofl_dedupe.growth_lines([
        {"at": "2026-01-01T00:00:00", "actual_bytes": 220 * _GB},
        {"at": "2026-01-03T00:00:00", "actual_bytes": 0},
    ])
    assert lines == ["measured growth -110.00 GB/day over 2.0 days"]


def test_the_sample_still_counts_paths_and_distinct_files(archive):
    a = _put(archive, "alpha", b"y" * 90)
    target = archive / "players" / "MID" / "bravo" / _NAME
    target.parent.mkdir()
    os.link(a, target)
    _put(archive, "alpha", b"z" * 10, "NA1_1000000002.rofl")
    assert rofl_dedupe.sample_size(archive) == {
        "files": 3, "distinct": 2, "apparent_bytes": 190, "actual_bytes": 100}


def test_report_only_changes_nothing(archive):
    a = _put(archive, "alpha", b"y" * 90)
    b = _put(archive, "bravo", b"y" * 90)
    assert rofl_dedupe.main([]) == 0
    assert not _same(a, b)
    assert not _growth(archive).exists()
