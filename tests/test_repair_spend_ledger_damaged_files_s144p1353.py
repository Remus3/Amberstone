"""tools/repair_spend_ledger.py: one damaged file (S144-P-1353).

Day files are repaired in name order, so a file that raised left every later
day unrepaired on every run, and no report was printed. It is now one error
line, its bytes are left alone, and the other days are repaired.
"""
from __future__ import annotations

import json

import pytest

from tools import repair_spend_ledger as rsl


def _day() -> dict:
    """A day whose only spend is four synthetic calls."""
    usd = round(4 * rsl.synth_usd_per_call(), 6)
    counts = {"calls": 4, "tokens_in": 40, "tokens_out": 80}
    return {**counts, "total_usd": usd,
            "by_model": {rsl.SYNTH_MODEL: {**counts, "usd": usd}},
            "by_purpose": {"aram_coach": {
                "calls": 4, "usd": usd, "tokens": 120}}}


def _with(**over) -> bytes:
    return json.dumps({**_day(), **over}).encode()


def _bucket(**over) -> bytes:
    day = _day()
    day["by_purpose"]["aram_coach"].update(over)
    return json.dumps(day).encode()


def _model(**over) -> bytes:
    day = _day()
    day["by_model"][rsl.SYNTH_MODEL].update(over)
    return json.dumps(day).encode()


@pytest.mark.parametrize("bad", [
    b"[" * 200_000,
    b'{"calls": "\xff"}',
    _with(calls="many"),
    _with(calls=[1]),
    _with(calls=float("inf")),
    _with(total_usd=float("nan")),
    _with(tokens_in="many"),
    _bucket(calls="many"),
    _bucket(usd=[1]),
    _model(tokens_out="many"),
], ids=["too-deep", "bad-byte", "calls-text", "calls-list", "calls-inf",
        "usd-nan", "tokens-text", "bucket-calls", "bucket-usd", "model-tokens"])
def test_one_damaged_day_does_not_stop_the_later_days(tmp_path, bad):
    first = tmp_path / "2026-01-01.json"
    first.write_bytes(bad)
    later = tmp_path / "2026-01-02.json"
    later.write_bytes(_with())

    report = rsl.repair_dir(tmp_path, dry_run=False)

    assert first.read_bytes() == bad
    assert json.loads(later.read_bytes())["by_purpose"] == {}
    assert (report["files_scanned"], report["files_changed"]) == (2, 1)
    assert report["dropped_calls"] == 4
    assert [e.split(":")[0] for e in report["errors"]] == [first.name]


@pytest.mark.parametrize("name", ["_match_open.json", "recent_matches.json"])
def test_a_too_deep_sidecar_is_an_error_line(tmp_path, name):
    (tmp_path / name).write_bytes(b"[" * 200_000)
    report = rsl.repair_dir(tmp_path, dry_run=False)
    assert [e.split(":")[0] for e in report["errors"]] == [name]


@pytest.mark.parametrize("entry", [
    {"usd": "free"}, {"usd": 0, "tokens": "many"}, {"usd": float("nan")},
    {"usd": float("inf")}, {"usd": 0, "tokens": [1]},
], ids=["usd-text", "tokens-text", "usd-nan", "usd-inf", "tokens-list"])
def test_a_match_record_with_a_bad_number_is_kept(tmp_path, entry):
    path = tmp_path / "recent_matches.json"
    synthetic = {"by_gate": {"aram": {"usd": 0.0, "tokens": 0}}}
    odd = {"by_gate": {"aram": entry}}
    path.write_text(json.dumps({"matches": [odd, synthetic]}), encoding="utf-8")
    report = rsl.repair_dir(tmp_path, dry_run=False)
    assert report["sidecars"]["match_records_kept"] == 1
    assert report["sidecars"]["match_records_dropped"] == 1


def test_the_cli_prints_the_report_and_exits_1(tmp_path, capsys):
    (tmp_path / "2026-01-01.json").write_bytes(_with(calls="many"))
    assert rsl.main(["--spend-dir", str(tmp_path)]) == 1
    assert "ERROR: 2026-01-01.json" in capsys.readouterr().out
