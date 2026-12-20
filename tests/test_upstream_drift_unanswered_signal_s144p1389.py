"""S144-P-1389: a drift signal whose probe never answers is named at session start.

RC-UpstreamDriftCheck runs under pythonw.exe. A failed probe carried the old
value forward, the run exited 0, and its ERR row went to a stdout nobody has.
A source that moved for good was then watched by nothing, with no sign of it.
"""
from __future__ import annotations

import json

import pytest

from tools import upstream_drift_check as M

PROBES = {
    "ddragon_version": "probe_ddragon_version",
    "meraki_content_patch": "probe_meraki_content_patch",
    "cdragon_content_version": "probe_cdragon_content_version",
    "qq_synergy_shape": "probe_qq_synergy_shape",
    "cdragon_queue_catalog": "probe_cdragon_queue_catalog",
}


class Daily:
    """Runs the real main() once per pretend day, with the named probes down."""

    def __init__(self, monkeypatch, path):
        self.monkeypatch = monkeypatch
        self.path = path

    def run(self, at, *down):
        self.monkeypatch.setattr(M, "_now_iso", lambda: at)
        for field, probe in PROBES.items():
            answer = None if field in down else "v1"
            self.monkeypatch.setattr(M, probe, lambda answer=answer: answer)
        return M.main([])

    def saved(self):
        return json.loads(self.path.read_bytes())


@pytest.fixture
def daily(monkeypatch, tmp_path):
    path = tmp_path / "upstream_drift.json"
    monkeypatch.setattr(M, "SENTINEL_PATH", path)
    return Daily(monkeypatch, path)


def test_the_probe_map_covers_every_signal():
    assert set(PROBES) == set(M.FIELD_NAMES)


@pytest.mark.parametrize("field", M.FIELD_NAMES)
def test_a_signal_down_for_three_daily_runs_is_named(daily, field):
    daily.run("2026-12-01T08:45:04Z")
    daily.run("2026-12-02T08:45:05Z", field)
    daily.run("2026-12-03T08:45:04Z", field)
    assert M.unacked_alert_lines() == [], "two failed runs can be one outage"
    daily.run("2026-12-04T08:45:04Z", field)
    lines = M.unacked_alert_lines()
    assert len(lines) == 1
    assert field in lines[0]
    assert "2026-12-02T08:45:05Z" in lines[0], "the first failed run, not the last"
    assert lines[0].isascii()
    assert "\n" not in lines[0]


def test_the_line_goes_away_when_the_signal_answers(daily):
    for day in ("01", "02", "03"):
        daily.run(f"2026-12-{day}T08:45:04Z", "qq_synergy_shape")
    assert len(M.unacked_alert_lines()) == 1
    daily.run("2026-12-04T08:45:04Z")
    assert M.unacked_alert_lines() == []


def test_one_good_answer_starts_the_count_again(daily):
    daily.run("2026-12-01T08:45:04Z", "qq_synergy_shape")
    daily.run("2026-12-02T08:45:04Z")
    daily.run("2026-12-03T08:45:04Z", "qq_synergy_shape")
    daily.run("2026-12-04T08:45:04Z", "qq_synergy_shape")
    assert M.unacked_alert_lines() == []


def test_many_runs_by_hand_in_one_day_are_not_an_alarm(daily):
    for hour in range(10, 20):
        daily.run(f"2026-12-01T{hour}:00:00Z", "ddragon_version")
    assert M.unacked_alert_lines() == []


def test_two_failed_runs_days_apart_are_named(daily):
    """With the PC off in between, nothing answered for the whole gap."""
    daily.run("2026-12-01T08:45:04Z", "ddragon_version")
    daily.run("2026-12-06T08:45:04Z", "ddragon_version")
    assert len(M.unacked_alert_lines()) == 1


def test_a_signal_that_never_answered_is_named_too(daily):
    """No value was ever saved, so nothing else can show it is missing."""
    for day in ("01", "02", "03"):
        daily.run(f"2026-12-{day}T08:45:04Z", "cdragon_queue_catalog")
    assert daily.saved()["cdragon_queue_catalog"] is None
    assert "cdragon_queue_catalog" in M.unacked_alert_lines()[0]


def test_a_probe_failure_still_exits_0_and_keeps_the_old_value(daily):
    assert daily.run("2026-12-01T08:45:04Z") == 0
    assert daily.run("2026-12-02T08:45:04Z", *M.FIELD_NAMES) == 0
    assert daily.saved()["ddragon_version"] == "v1"


def test_a_sentinel_from_before_this_change_is_read(daily):
    daily.path.write_bytes(json.dumps({
        **dict.fromkeys(M.FIELD_NAMES, "v1"),
        "updated_at": "2026-11-30T08:45:04Z", "last_drift_at": None,
    }).encode())
    assert M.unacked_alert_lines() == []
    for day in ("01", "02", "03"):
        assert daily.run(f"2026-12-{day}T08:45:04Z", "ddragon_version") == 0
    assert len(M.unacked_alert_lines()) == 1


@pytest.mark.parametrize("damaged", [
    ["x"], "x", 7, {"ddragon_version": 7}, {"ddragon_version": "soon"},
    {"ddragon_version": "2026-12-01T00:00:00"}, {"no_such_signal": "2020-01-01T00:00:00Z"},
    {"ddragon_version": "9999-12-31T00:00:00Z"},
])
def test_a_damaged_record_never_raises_and_heals_on_the_next_run(daily, damaged):
    daily.run("2026-12-01T08:45:04Z")
    daily.path.write_bytes(json.dumps({**daily.saved(), M.UNANSWERED_KEY: damaged}).encode())
    assert M.unacked_alert_lines() == []
    assert daily.run("2026-12-02T08:45:04Z", "ddragon_version") == 0
    assert daily.saved()[M.UNANSWERED_KEY] == {"ddragon_version": "2026-12-02T08:45:04Z"}


def test_a_meraki_reply_with_no_patch_field_is_a_failed_probe(monkeypatch):
    """It came back as None with no error, which the table printed as "ok"."""
    monkeypatch.setattr(M, "_http_get", lambda url: b'{"Aatrox": {"name": "Aatrox"}}')
    monkeypatch.setitem(M._LAST_ERRORS, "meraki_content_patch", None)
    assert M.probe_meraki_content_patch() is None
    assert "patchLastChanged" in (M._LAST_ERRORS["meraki_content_patch"] or "")
