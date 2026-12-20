"""RM-514: the upstream drift checker consumed the 2026-09-12 drift SILENTLY.

The scheduled task runs under pythonw.exe with no log handler, so the drift
WARNING went nowhere and the sentinel advance consumed the drift. A drift must
now leave a durable, unacknowledged alert that rc_facts surfaces, written
BEFORE the sentinel advances.
"""
from __future__ import annotations

import json

import pytest

from tools import upstream_drift_check as M


@pytest.fixture
def iso(monkeypatch, tmp_path):
    monkeypatch.setattr(M, "SENTINEL_PATH", tmp_path / "upstream_drift.json")
    for name in ("probe_meraki_content_patch", "probe_cdragon_content_version",
                 "probe_qq_synergy_shape", "probe_cdragon_queue_catalog"):
        monkeypatch.setattr(M, name, lambda: None)
    return tmp_path


def _run(version):
    return M.main(["--patch", version])


def test_drift_leaves_a_durable_unacknowledged_alert(iso):
    assert _run("16.18.1") == 0          # baseline seeding, not drift
    assert M.load_alerts() == []
    assert _run("16.19.1") == 0          # drift
    alerts = M.load_alerts()
    assert len(alerts) == 1 and alerts[0]["acknowledged"] is False
    assert alerts[0]["changed"] == [{"name": "ddragon_version",
                                     "previous": "16.18.1", "current": "16.19.1"}]
    lines = M.unacked_alert_lines()
    assert len(lines) == 1 and "16.18.1 -> 16.19.1" in lines[0]
    assert (iso / M.ALERTS_NAME).exists(), "alerts live beside the sentinel"


def test_ack_clears_the_anomaly(iso):
    _run("16.18.1")
    _run("16.19.1")
    assert M.main(["--ack"]) == 0
    assert M.unacked_alert_lines() == []
    assert M.load_alerts()[0]["acknowledged"] is True


def test_no_drift_no_alert(iso):
    _run("16.18.1")
    _run("16.18.1")
    assert M.load_alerts() == []


def test_alert_write_failure_does_not_advance_the_sentinel(iso, monkeypatch):
    """If the alert cannot be recorded, the drift must NOT be consumed."""
    _run("16.18.1")

    def boom(fields, path=None):
        raise OSError("disk full")

    monkeypatch.setattr(M, "record_alert", boom)
    assert _run("16.19.1") == 2
    sentinel = json.loads((iso / "upstream_drift.json").read_text(encoding="utf-8"))
    assert sentinel["ddragon_version"] == "16.18.1"


def test_check_only_records_nothing(iso):
    _run("16.18.1")
    assert M.main(["--check-only", "--patch", "16.19.1"]) == 1
    assert M.load_alerts() == []


def test_sentinel_and_alerts_route_through_polled_json(iso, monkeypatch):
    """RM-258: both durable writers go through core.polled_json, the one
    implementation with a per-writer scratch, fsync and the WinError 5 retry.
    rc_facts reads the alerts at session start while the scheduled task may be
    rewriting them, so a bare destination-derived `.json.tmp` rename is a torn
    or failed read waiting to happen."""
    import core.polled_json as pj

    real = pj._write_then_replace
    written = []

    def spy(path, data):
        written.append((path.name, data))
        real(path, data)

    monkeypatch.setattr(pj, "_write_then_replace", spy)
    _run("16.18.1")
    _run("16.19.1")
    names = [n for n, _ in written]
    assert "upstream_drift.json" in names
    assert M.ALERTS_NAME in names
    for name, data in written:
        # Same bytes as before the conversion: LF only, one trailing newline.
        assert data.endswith(b"\n") and not data.endswith(b"\n\n"), name
        assert b"\r" not in data, name
    last = dict(written)                 # the newest write of each file
    for name, data in last.items():
        assert (iso / name).read_bytes() == data, name
    assert sorted(p.name for p in iso.iterdir()) == sorted(
        {"upstream_drift.json", M.ALERTS_NAME})


def test_a_failed_alert_write_leaves_no_scratch_and_no_alert(iso, monkeypatch):
    """The rename fails for good: the old alerts file stands, the scratch is
    removed, and the error still reaches the caller (RM-514: the sentinel
    must not advance past a drift it could not record)."""
    import core.polled_json as pj

    _run("16.18.1")

    def deny(tmp, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(pj, "_replace_with_retry", deny)
    assert _run("16.19.1") == 2
    assert not (iso / M.ALERTS_NAME).exists()
    assert sorted(p.name for p in iso.iterdir()) == ["upstream_drift.json"]


# S144-P-1330: an alerts file that is there but cannot be read used to count as
# "no alerts", so the next drift replaced every unacknowledged one and the
# session-start check printed nothing.
UNREADABLE = {
    "cut short": b'[\n  {"at": "2026-12-12", "acknowl',
    "empty": b"",
    "undecodable byte": b'[{"at": "\xff", "acknowledged": false}]',
    "too deep": b"[" * 200_000,
    "top-level object": b'{"at": "2026-12-12", "acknowledged": false}',
    "entry is not an object": b'["2026-12-12"]',
}


@pytest.fixture(params=sorted(UNREADABLE))
def unreadable(iso, request):
    _run("16.18.1")
    path = iso / M.ALERTS_NAME
    path.write_bytes(UNREADABLE[request.param])
    return path


def _sentinel_version(iso):
    return json.loads((iso / "upstream_drift.json").read_bytes())["ddragon_version"]


def test_drift_never_replaces_an_alerts_file_it_cannot_read(iso, unreadable):
    before = unreadable.read_bytes()
    assert _run("16.19.1") == 2
    assert unreadable.read_bytes() == before
    assert _sentinel_version(iso) == "16.18.1", "the drift must be found again next run"


def test_drift_is_recorded_once_the_unreadable_file_is_gone(iso, unreadable):
    _run("16.19.1")
    unreadable.unlink()
    assert _run("16.19.1") == 0
    assert [a["changed"][0]["current"] for a in M.load_alerts()] == ["16.19.1"]
    assert _sentinel_version(iso) == "16.19.1"


def test_no_drift_run_is_not_stopped_by_an_unreadable_alerts_file(iso, unreadable):
    assert _run("16.18.1") == 0


def test_session_start_names_an_unreadable_alerts_file(iso, unreadable):
    lines = M.unacked_alert_lines()
    assert len(lines) == 1
    assert M.ALERTS_NAME in lines[0]
    assert lines[0].isascii() and "\n" not in lines[0]
    assert str(iso) not in lines[0], "no machine path in the session-start block"


def test_ack_of_an_unreadable_alerts_file_is_not_reported_as_done(iso, unreadable, capsys):
    before = unreadable.read_bytes()
    assert M.main(["--ack"]) == 2
    assert "acknowledged" not in capsys.readouterr().out
    assert unreadable.read_bytes() == before


def test_a_locked_alerts_file_is_unreadable_not_empty(iso, monkeypatch):
    _run("16.18.1")
    _run("16.19.1")
    path = iso / M.ALERTS_NAME
    before = path.read_bytes()
    real = M.Path.read_bytes

    def locked(self):
        if self.name == M.ALERTS_NAME:
            raise PermissionError(13, "Permission denied")
        return real(self)

    with monkeypatch.context() as m:
        m.setattr(M.Path, "read_bytes", locked)
        assert "PermissionError" in M.unacked_alert_lines()[0]
        assert _run("16.20.1") == 2
    assert path.read_bytes() == before
    assert _sentinel_version(iso) == "16.19.1"


def test_an_alerts_file_saved_with_a_bom_keeps_its_alerts(iso):
    _run("16.18.1")
    _run("16.19.1")
    path = iso / M.ALERTS_NAME
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert len(M.unacked_alert_lines()) == 1
    assert _run("16.20.1") == 0
    assert [a["changed"][0]["current"] for a in M.load_alerts()] == ["16.19.1", "16.20.1"]


# S144-P-1331: a baseline that is there but cannot be read used to count as a
# first-ever run, so a real drift became the new baseline with no alert.
UNREADABLE_BASELINE = {
    "cut short": b'{\n  "ddragon_version": "16.18.1",\n  "mera',
    "empty": b"",
    "undecodable byte": b'{"ddragon_version": "\xff"}',
    "too deep": b"[" * 200_000,
    "top-level list": b'["16.18.1"]',
}


@pytest.fixture(params=sorted(UNREADABLE_BASELINE))
def bad_baseline(iso, request):
    _run("16.18.1")
    path = iso / "upstream_drift.json"
    path.write_bytes(UNREADABLE_BASELINE[request.param])
    return path


def test_an_unreadable_baseline_is_never_replaced(iso, bad_baseline):
    before = bad_baseline.read_bytes()
    assert _run("16.19.1") == 2
    assert bad_baseline.read_bytes() == before
    assert M.load_alerts() == []


def test_check_only_does_not_call_an_unreadable_baseline_clean(iso, bad_baseline):
    assert M.main(["--check-only", "--patch", "16.19.1"]) == 2


def test_a_deleted_baseline_is_seeded_again(iso, bad_baseline):
    bad_baseline.unlink()
    assert _run("16.19.1") == 0
    assert _sentinel_version(iso) == "16.19.1"
    assert M.unacked_alert_lines() == []


def test_session_start_names_an_unreadable_baseline(iso, bad_baseline):
    lines = M.unacked_alert_lines()
    assert len(lines) == 1
    assert "upstream_drift.json" in lines[0]
    assert lines[0].isascii() and "\n" not in lines[0]
    assert str(iso) not in lines[0], "no machine path in the session-start block"


def test_an_unreadable_baseline_does_not_hide_the_alerts(iso):
    _run("16.18.1")
    _run("16.19.1")
    (iso / "upstream_drift.json").write_bytes(b"")
    lines = M.unacked_alert_lines()
    assert len(lines) == 2
    assert any("16.18.1 -> 16.19.1" in line for line in lines)
    assert M.main(["--ack"]) == 0, "an ack needs no baseline"
    assert len(M.unacked_alert_lines()) == 1


def test_both_files_unreadable_are_both_named(iso, unreadable):
    (iso / "upstream_drift.json").write_bytes(b"")
    text = "\n".join(M.unacked_alert_lines())
    assert "upstream_drift.json" in text
    assert M.ALERTS_NAME in text


def test_a_locked_baseline_is_unreadable_not_a_first_run(iso, monkeypatch):
    _run("16.18.1")
    path = iso / "upstream_drift.json"
    before = path.read_bytes()

    def locked(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    with monkeypatch.context() as m:
        m.setattr(M.Path, "read_bytes", locked)
        m.setattr(M.Path, "read_text", locked)
        assert _run("16.19.1") == 2
    assert path.read_bytes() == before
    assert _run("16.19.1") == 0
    assert len(M.load_alerts()) == 1, "the drift is found once the lock is gone"


def test_a_baseline_saved_with_a_bom_still_finds_the_drift(iso):
    _run("16.18.1")
    path = iso / "upstream_drift.json"
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert M.unacked_alert_lines() == []
    assert _run("16.19.1") == 0
    assert M.load_alerts()[0]["changed"][0]["previous"] == "16.18.1"
