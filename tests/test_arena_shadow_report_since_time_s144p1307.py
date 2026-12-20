"""S144-P-1307: the Arena shadow report compares --since as a time, never as a string.

The raw string compare had two silent faults. A date in another ISO spelling
(20260101, 2026-W01-1) or plain junk sorts above every row of the year, so the
report read "awaiting accrual" over a full log. A cutoff with a local offset
let in the UTC rows stamped in the hours before it, which mixes the cohorts
--since exists to keep apart. All rows here are synthetic.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from tools import arena_shadow_report as rep

ROW_TS = "2026-07-05T00:11:21.192037+00:00"


def _log(tmp_path: Path, *stamps: object) -> Path:
    rows = [{"ts": ts, "mode": "arena", "champ": "ChampA", "round": 3,
             "deterministic": {"action": "FIGHT SMART"},
             "live_haiku": {"action": "FIGHT SMART"}} for ts in stamps]
    path = tmp_path / "shadow.jsonl"
    path.write_bytes("".join(json.dumps(r) + "\n" for r in rows).encode("utf-8"))
    return path


def _counts(path: Path, since: str) -> tuple[int, int]:
    cov = rep.build_report(path, since=since)["coverage"]
    return cov["total"], cov["before_since"]


@pytest.mark.parametrize("since", [
    "20260101", "2026-W01-1", "20260101T000000Z", "2026-01-01",
])
def test_every_iso_spelling_of_an_early_date_keeps_a_later_row(tmp_path, since):
    assert _counts(_log(tmp_path, ROW_TS), since) == (1, 0)


@pytest.mark.parametrize("since", ["20260801", "2026-W40-1", "2026-08-01"])
def test_every_iso_spelling_of_a_late_date_drops_an_earlier_row(tmp_path, since):
    assert _counts(_log(tmp_path, ROW_TS), since) == (0, 1)


def test_a_local_offset_cutoff_leaves_out_the_rows_before_it(tmp_path):
    path = _log(tmp_path, "2026-10-27T14:00:00+00:00", "2026-10-27T16:00:00+00:00")
    assert _counts(path, "2026-10-27T11:00:00-05:00") == (1, 1)


def test_an_offset_ahead_of_utc_keeps_the_rows_after_it(tmp_path):
    path = _log(tmp_path, "2026-10-27T08:00:00+00:00", "2026-10-27T10:00:00+00:00")
    assert _counts(path, "2026-10-27T11:00:00+02:00") == (1, 1)


@pytest.mark.parametrize("since", [
    "2026-10-27T14:00:00Z", "2026-10-27T14:00:00", "2026-10-27 14:00",
])
def test_the_cutoff_instant_itself_is_kept_and_a_naive_time_is_utc(tmp_path, since):
    path = _log(tmp_path, "2026-10-27T13:59:59.999999+00:00", "2026-10-27T14:00:00+00:00")
    assert _counts(path, since) == (1, 1)


def test_a_row_without_a_readable_time_is_never_in_a_cohort(tmp_path):
    path = _log(tmp_path, ROW_TS, None, 5, "", "later", "9999-99-99")
    assert _counts(path, "2026-01-01") == (1, 5)
    assert rep.build_report(path)["coverage"]["total"] == 6


@pytest.mark.parametrize("since", ["0001-01-01T00:00:00+05:00", "9999-12-31T23:59:59-05:00"])
def test_a_cutoff_at_the_edge_of_the_calendar_does_not_raise(tmp_path, since):
    assert sum(_counts(_log(tmp_path, ROW_TS), since)) == 1


@pytest.mark.parametrize("since", ["garbage", "2026-13-01", "", "2026", "yesterday"])
def test_the_cli_refuses_a_cutoff_it_cannot_read(tmp_path, capsys, since):
    with pytest.raises(SystemExit) as stop:
        rep.main(["--path", str(_log(tmp_path, ROW_TS)), "--since", since])
    out = capsys.readouterr()
    assert stop.value.code == 2
    assert out.out == ""
    assert "--since" in out.err
    assert repr(since) in out.err
    assert "Traceback" not in out.err


@pytest.mark.parametrize("since", ["garbage", ""])
def test_build_report_raises_value_error_on_a_cutoff_it_cannot_read(tmp_path, since):
    with pytest.raises(ValueError, match="ISO"):
        rep.build_report(_log(tmp_path, ROW_TS), since=since)


def test_the_report_echoes_the_cutoff_as_typed(tmp_path, capsys):
    path = _log(tmp_path, ROW_TS)
    assert rep.main(["--path", str(path), "--since", "20260101", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["since"] == "20260101"
    assert out["coverage"]["total"] == 1
