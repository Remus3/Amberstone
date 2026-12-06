"""s181 C15: the data/spend/ backstop must not false-alarm at midnight.

The session guard in tests/conftest.py exempts TODAY's spend day-file (a live
coach writes it mid-run). It used to decide "today" separately at snapshot and
at check, so a suite that started on day D and ended on day D+1 compared D's
file with no baseline (it was exempt at snapshot, not at check) and failed
every worker's teardown with `data/spend/<D>.json None-><n>` - no test at
fault (s181 C14 gated suite, 4 teardown errors).

Both directions are asserted:
- FALSE POSITIVE (the bug): the date rolls between snapshot and check and the
  live coach writes the old day's file -> no change reported.
- TRUE POSITIVE (kept): a historic, non-exempt day-file changed mid-suite is
  still flagged, with or without a date rollover; a phantom new historic file
  is still flagged.
"""
from __future__ import annotations

from tests import conftest as C


def _write(p, n):
    p.write_bytes(b"x" * n)


def test_date_rollover_mid_suite_is_not_a_false_alarm(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_SPEND_DIR_GUARD", tmp_path)
    _write(tmp_path / "2026-12-04.json", 10)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-05")
    state = C._spend_guard_begin()
    # Live coach writes the day-D file, then the clock passes midnight and
    # the coach starts the day-D+1 file, all before the session teardown.
    _write(tmp_path / "2026-12-05.json", 753)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-06")
    _write(tmp_path / "2026-12-06.json", 40)
    assert C._spend_guard_end(state) == []


def test_historic_file_changed_is_still_flagged(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_SPEND_DIR_GUARD", tmp_path)
    _write(tmp_path / "2026-12-04.json", 10)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-05")
    state = C._spend_guard_begin()
    _write(tmp_path / "2026-12-04.json", 25)
    assert C._spend_guard_end(state) == ["data/spend/2026-12-04.json 10->25"]


def test_historic_file_changed_across_rollover_is_still_flagged(
        tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_SPEND_DIR_GUARD", tmp_path)
    _write(tmp_path / "2026-12-04.json", 10)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-05")
    state = C._spend_guard_begin()
    _write(tmp_path / "2026-12-04.json", 25)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-06")
    assert C._spend_guard_end(state) == ["data/spend/2026-12-04.json 10->25"]


def test_phantom_historic_file_is_still_flagged(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "_SPEND_DIR_GUARD", tmp_path)
    monkeypatch.setattr(C, "_today_iso", lambda: "2026-12-05")
    state = C._spend_guard_begin()
    _write(tmp_path / "1970-01-12.json", 99)
    assert C._spend_guard_end(state) == ["data/spend/1970-01-12.json None->99"]
