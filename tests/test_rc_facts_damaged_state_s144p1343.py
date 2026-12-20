"""S144-P-1343: one damaged state file never silences a tools/rc_facts.py hook.

rc_facts runs at SessionStart and on every operator message, and a hook that
raises has its whole output dropped: the checklist, the anomalies and the inbox
block go with it. The files it reads stay damaged until something rewrites
them, so the loss repeated on every fire.
"""
from __future__ import annotations

import io
import json
import sys
import time

import pytest

from tools import rc_facts, slot_bucket_audit, upstream_drift_check

TOO_DEEP = b"[" * 200_000
HUGE_INT = b"9" * 400
NOT_UTF8 = b'{"state": "\xff"}'
SID = "11111111-2222-3333-4444-555555555555"


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A synthetic tree; every live probe is stubbed."""
    (tmp_path / "ops" / "runtime").mkdir(parents=True)
    (tmp_path / "moon_sync_inbox").mkdir()
    monkeypatch.setattr(rc_facts, "_ROOT", tmp_path)
    monkeypatch.setattr(rc_facts, "_APP", tmp_path)
    monkeypatch.setattr(rc_facts, "_HEALTH", tmp_path / "ops" / "runtime" / "health.json")
    monkeypatch.setattr(rc_facts, "_T0", time.monotonic())
    monkeypatch.setattr(rc_facts, "_port_listening", lambda *a, **k: False)
    monkeypatch.setattr(rc_facts, "_health_all", dict)
    monkeypatch.setattr(rc_facts, "_http_get_json", lambda *a, **k: None)
    monkeypatch.setattr(rc_facts, "_legion_tasks", list)
    monkeypatch.setattr(rc_facts, "_last_boot_iso", lambda: None)
    monkeypatch.setattr(slot_bucket_audit, "anomaly_lines", lambda *a, **k: [])
    monkeypatch.setattr(upstream_drift_check, "unacked_alert_lines", lambda *a, **k: [])
    return tmp_path


def _runtime(root, name, data):
    path = root / "ops" / "runtime" / name
    path.write_bytes(data)
    return path


def _fire(monkeypatch, fn, session=SID):
    out = io.StringIO()
    with monkeypatch.context() as m:
        m.setattr(sys, "stdout", out)
        assert fn(session) == 0
    return out.getvalue()


@pytest.mark.parametrize("data", [b"[]", b"5", b'"up"', b"null"])
def test_a_health_file_that_is_no_object_is_named_and_the_banner_prints(root, monkeypatch, data):
    _runtime(root, "health.json", data)
    text = _fire(monkeypatch, rc_facts.main)
    assert "ops/runtime/health.json unreadable" in text
    assert "## Legion" in text


LAUNCHER_FILES = {
    "not-utf-8": NOT_UTF8,
    "nested-too-deep": TOO_DEEP,
}


@pytest.mark.parametrize("data", LAUNCHER_FILES.values(), ids=LAUNCHER_FILES.keys())
def test_a_damaged_launcher_status_is_named_and_the_banner_prints(root, monkeypatch, data):
    _runtime(root, "launcher_status.json", data)
    doc, error = rc_facts.read_launcher_status(root)
    assert doc is None
    assert error
    text = _fire(monkeypatch, rc_facts.main)
    assert "launcher_status.json unreadable" in text
    assert "## Legion" in text


def test_a_launcher_stamp_too_large_for_a_float_is_no_stamp(root, monkeypatch):
    _runtime(root, "launcher_status.json", b'{"state": "running", "updated": ' + HUGE_INT + b"}")
    text = _fire(monkeypatch, rc_facts.main)
    assert "has no readable 'updated' stamp" in text


DAMAGED_RECORDS = {
    "nested-too-deep": TOO_DEEP,
    "sessions-is-a-list": b'{"schema": 1, "sessions": ["x"]}',
    "sessions-is-text": b'{"schema": 1, "sessions": "x"}',
    "a-key-is-a-list": json.dumps({"sessions": {SID: {"keys": [["x"]]}}}).encode(),
    "a-key-is-a-number": json.dumps({"sessions": {SID: {"keys": [5]}}}).encode(),
}


@pytest.mark.parametrize("data", DAMAGED_RECORDS.values(), ids=DAMAGED_RECORDS.keys())
@pytest.mark.parametrize("first", [rc_facts.report_inbox_only, rc_facts.main],
                         ids=["message", "session-start"])
def test_a_damaged_reported_record_still_shows_a_note_once(root, monkeypatch, data, first):
    (root / "moon_sync_inbox" / "a.md").write_text("one", encoding="utf-8")
    _runtime(root, "sync_inbox_reported.json", data)
    assert "a.md" in _fire(monkeypatch, first)
    assert _fire(monkeypatch, rc_facts.report_inbox_only) == ""


def test_a_damaged_row_of_another_session_does_not_stop_the_eviction(root):
    cap = rc_facts._REPORTED_MAX_SIDS
    rows = {f"old-{i:03d}": {"at": f"2026-01-01T00:00:{i % 60:02d}", "keys": ["k"]} for i in range(cap)}
    rows["damaged"] = "x"
    path = _runtime(root, "sync_inbox_reported.json", json.dumps({"sessions": rows}).encode())
    rc_facts._save_reported(SID, {"k"})
    kept = json.loads(path.read_bytes())["sessions"]
    assert len(kept) == cap
    assert kept[SID]["keys"] == ["k"]
    assert set(rows) - set(kept) == {"old-000", "damaged"}


def test_one_damaged_line_does_not_blind_a_jsonl_task_signal(tmp_path):
    signal = rc_facts.TASK_ARTIFACTS["RC-Phase3-PeriodicAudit"]
    now = time.time()
    good = json.dumps({"ts": now - 60, "task": {"op": signal.match_value}}).encode()
    huge = b'{"ts": ' + HUGE_INT + b', "task": {"op": "' + signal.match_value.encode() + b'"}}'
    path = tmp_path / signal.path
    path.parent.mkdir(parents=True)
    for bad in (TOO_DEEP, huge):
        path.write_bytes(bad + b"\n" + good + b"\n")
        state, _age, detail = rc_facts.artifact_status(signal, tmp_path, now=now)
        assert state == rc_facts.ARTIFACT_FRESH, detail


def test_a_too_deep_json_task_signal_is_named_unreadable(tmp_path):
    signal = rc_facts.TASK_ARTIFACTS["RC-RewindCatchup"]
    path = tmp_path / signal.path
    path.parent.mkdir(parents=True)
    path.write_bytes(TOO_DEEP)
    state, age, detail = rc_facts.artifact_status(signal, tmp_path)
    assert (state, age) == (rc_facts.ARTIFACT_UNKNOWN, None)
    assert detail == f"{signal.path}: unreadable (RecursionError)"
