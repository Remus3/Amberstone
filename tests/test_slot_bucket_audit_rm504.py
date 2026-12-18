"""RM-504: a slot-bucket audit that does not depend on any loop having logged.

The leaks RC measured came from acquires that appear in NO RC log, so the audit
reads the BUCKET. It is read-only: a leaked lock is the leak's only artifact.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest

from tools import slot_bucket_audit as sba

NOW = 2_000_000_000.0


def _lock(root: Path, i: int, **rec) -> Path:
    p = root / f"{i}.lock"
    p.write_text(json.dumps(rec), encoding="utf-8")
    return p


def _audit(root, alive_pids=(), starts=None):
    starts = starts or {}
    return sba.audit(root, stale_after=1000.0, now=NOW,
                     alive=lambda pid: pid in alive_pids,
                     start_time=lambda pid: starts.get(pid))


def test_dead_pid_rc_lock_is_a_leak(tmp_path):
    _lock(tmp_path, 0, pid=111, repo=str(sba.ROOT), run_id="12323c3b", cycle=1, ts=NOW - 50)
    rows = _audit(tmp_path)
    assert rows[0]["verdict"] == "DEAD_PID"
    assert sba.rc_leaks(rows) == rows


def test_pid_reused_is_caught_by_process_start_time(tmp_path):
    """A live pid whose process started AFTER the lock was written is not the
    holder - liveness alone would call this lock healthy."""
    _lock(tmp_path, 0, pid=222, repo="rc-responder", ts=NOW - 500)
    rows = _audit(tmp_path, alive_pids={222}, starts={222: NOW - 100})
    assert rows[0]["verdict"] == "PID_REUSED"
    assert len(sba.rc_leaks(rows)) == 1


def test_live_holder_is_ok(tmp_path):
    _lock(tmp_path, 0, pid=333, repo=str(sba.ROOT), ts=NOW - 50)
    rows = _audit(tmp_path, alive_pids={333}, starts={333: NOW - 900})
    assert rows[0]["verdict"] == "OK"
    assert sba.rc_leaks(rows) == []


def test_over_stale_live_lock_is_a_leak(tmp_path):
    _lock(tmp_path, 0, pid=444, repo=str(sba.ROOT).upper(), ts=NOW - 5000)
    rows = _audit(tmp_path, alive_pids={444}, starts={444: NOW - 9000})
    assert rows[0]["verdict"] == "OVER_STALE"
    assert rows[0]["rc_authored"] is True


def test_over_stale_text_does_not_claim_slots_condemns_a_live_holder(tmp_path):
    """Under the adopted C4 slots.py, is_stale keeps a LIVE holder until
    stale_after * HARD_STALE_MULTIPLE (slots.py HARD_STALE_MULTIPLE and the
    ceiling arm in is_stale). OVER_STALE below that ceiling must not say slots'
    reap arm would condemn the lock."""
    assert "would condemn" not in sba.__doc__
    assert "HARD_STALE_MULTIPLE" in sba.__doc__
    _lock(tmp_path, 0, pid=444, repo=str(sba.ROOT), ts=NOW - 1500)
    rows = _audit(tmp_path, alive_pids={444}, starts={444: NOW - 9000})
    row = rows[0]
    assert row["verdict"] == "OVER_STALE"
    assert row["slots_would_reap"] is False
    assert "kept by slots" in row["detail"]
    assert "2000s" in row["detail"]


def test_over_stale_past_ceiling_says_slots_would_reap(tmp_path):
    _lock(tmp_path, 0, pid=444, repo=str(sba.ROOT), ts=NOW - 2500)
    rows = _audit(tmp_path, alive_pids={444}, starts={444: NOW - 9000})
    row = rows[0]
    assert row["verdict"] == "OVER_STALE"
    assert row["slots_would_reap"] is True
    assert "fail-open ceiling" in row["detail"]


def test_slots_would_reap_matches_slots_is_stale(tmp_path, monkeypatch):
    """Semantic cross-check against the byte-pinned slots.is_stale itself, not
    a restatement of it: for a live pid, the audit's reap prediction must equal
    what slots would actually do at the same `now`."""
    monkeypatch.setattr(sba.slots, "pid_alive", lambda pid: pid == 444)
    for age in (500.0, 1500.0, 1999.0, 2001.0, 5000.0):
        p = _lock(tmp_path, 0, pid=444, repo=str(sba.ROOT), ts=NOW - age)
        row = sba.classify(p, 1000.0, now=NOW, alive=lambda pid: pid == 444,
                           start_time=lambda pid: NOW - 9000)
        expect = sba.slots.is_stale(p, 1000.0, now=NOW)
        assert row.get("slots_would_reap", False) is expect, (age, row)


def test_foreign_dead_lock_is_reported_but_not_rc_leak(tmp_path):
    _lock(tmp_path, 0, pid=555, repo="C:\\Some Sibling", ts=NOW - 50)
    rows = _audit(tmp_path)
    assert rows[0]["verdict"] == "DEAD_PID"
    assert sba.rc_leaks(rows) == []


def test_zero_byte_lock_is_unreadable_and_reported_as_unattributed(tmp_path):
    """An UNREADABLE lock has no holder record, so its owner is UNKNOWN. The
    anomaly is still reported, but never charged to RC."""
    (tmp_path / "1.lock").write_text("", encoding="utf-8")
    rows = _audit(tmp_path)
    assert rows[0]["verdict"] == "UNREADABLE"
    assert rows[0]["owner"] == "unknown"
    assert sba.rc_leaks(rows) == []
    assert sba.unattributed(rows) == rows


def test_non_json_lock_owner_is_unknown(tmp_path):
    (tmp_path / "2.lock").write_text("{half", encoding="utf-8")
    rows = _audit(tmp_path)
    assert rows[0]["verdict"] == "UNREADABLE"
    assert rows[0]["owner"] == "unknown"
    assert sba.rc_leaks(rows) == []


def test_owner_field_on_readable_rows(tmp_path):
    _lock(tmp_path, 0, pid=111, repo=str(sba.ROOT), ts=NOW - 50)
    _lock(tmp_path, 1, pid=555, repo="C:\\Some Sibling", ts=NOW - 50)
    rows = _audit(tmp_path)
    assert [r["owner"] for r in rows] == ["rc", "foreign"]


def test_anomaly_line_for_unreadable_lock_does_not_imply_rc(tmp_path):
    (tmp_path / "1.lock").write_text("", encoding="utf-8")
    lines = sba.anomaly_lines(tmp_path)
    assert len(lines) == 1, lines
    line = lines[0]
    assert "1.lock" in line and "UNREADABLE" in line
    assert "owner UNKNOWN" in line
    assert "not attributed to RC" in line
    assert "RC leak" not in line


def test_readable_lock_without_repo_field_is_unknown_not_foreign(tmp_path):
    """Sibling of the UNREADABLE case: a parseable record that names no `repo`
    (e.g. `{}` or a pid-only record) is still no holder record. Its owner is
    UNKNOWN - neither charged to RC nor claimed as a sibling's."""
    _lock(tmp_path, 3)
    _lock(tmp_path, 4, pid=777, ts=NOW - 50)
    rows = _audit(tmp_path)
    assert [r["owner"] for r in rows] == ["unknown", "unknown"]
    assert sba.rc_leaks(rows) == []
    assert sba.unattributed(rows) == rows


def test_unattributed_skips_healthy_ownerless_holder(tmp_path):
    """An ownerless record whose holder is live and fresh is not an anomaly."""
    _lock(tmp_path, 5, pid=888, ts=NOW - 50)
    rows = _audit(tmp_path, alive_pids={888}, starts={888: NOW - 900})
    assert rows[0]["owner"] == "unknown"
    assert rows[0]["verdict"] == "OK"
    assert sba.unattributed(rows) == []


def test_main_exit_code_ignores_unattributed_lock(tmp_path, capsys):
    (tmp_path / "1.lock").write_text("", encoding="utf-8")
    assert sba.main(["--root", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "owner=unknown" in out
    assert "0 RC leak(s)" in out and "1 unattributed" in out


def test_audit_is_read_only(tmp_path):
    p = _lock(tmp_path, 0, pid=111, repo=str(sba.ROOT), ts=NOW - 50)
    before = p.read_bytes()
    sba.audit(tmp_path)
    assert p.read_bytes() == before


def test_main_exit_code_reflects_rc_leaks(tmp_path):
    _lock(tmp_path, 0, pid=0, repo=str(sba.ROOT), ts=time.time())
    assert sba.main(["--root", str(tmp_path)]) == 1
    (tmp_path / "0.lock").unlink()
    _lock(tmp_path, 0, pid=os.getpid(), repo=str(sba.ROOT), ts=time.time())
    assert sba.main(["--root", str(tmp_path)]) == 0


def test_missing_bucket_is_empty_not_an_error(tmp_path):
    assert sba.audit(tmp_path / "absent") == []
    assert sba.anomaly_lines(tmp_path / "absent") == []


LOG = """2026-07-28T20:00:00 slots: acquired 0.lock (run_id=eadf15e3 cycle=71)
2026-07-28T20:10:00 slots: released 0.lock
2026-07-28T20:53:47 slots: acquired 0.lock (run_id=eadf15e3 cycle=72)
2026-09-11T16:12:16 slots: acquired 1.lock (run_id=63545b4e cycle=7)
2026-09-11T16:48:57 slots: released 1.lock
2026-09-11T17:00:00 slots: reaped stale slot 0 (pid=1 repo=x)
""".splitlines()


def test_hold_corpus_pairs_and_keeps_unpaired_as_a_floor():
    c = sba.hold_corpus(LOG, stale_after=16200.0)
    assert (c["acquires"], c["releases"], c["reaps"], c["pairs"]) == (3, 2, 1, 2)
    assert c["worst_hold_s"] == 2201
    assert [u["run_id"] for u in c["unpaired"]] == ["eadf15e3"]
    assert "FLOOR" in c["basis"]
    assert c["run_ids"] == ["63545b4e", "eadf15e3"]


# ---- S144-Q-527: one bad time or record must not end the whole audit --------

_BAD_STAMPS = ("2026-13-45T00:00:00", "garbage", "1960-01-01T00:00:00",
               "3001-06-01T00:00:00")


@pytest.mark.parametrize("bad", _BAD_STAMPS)
@pytest.mark.parametrize("side", ["acquired", "released"])
def test_hold_corpus_reports_a_pair_with_a_bad_time(bad, side):
    """The pair is listed as unpaired with a reason that names the bad side. It
    is never counted as a hold, and every other pair still counts."""
    good = "2026-09-11T16:00:00"
    stamps = {"acquired": good, "released": good, side: bad}
    log = [f"{stamps['acquired']} slots: acquired 2.lock (run_id=badbad00 cycle=9)",
           f"{stamps['released']} slots: released 2.lock", *LOG]
    c = sba.hold_corpus(log, stale_after=16200.0)
    assert (c["acquires"], c["releases"], c["pairs"]) == (4, 3, 2)
    assert c["worst_hold_s"] == 2201
    assert [r["run_id"] for r in c["holds"]] == ["eadf15e3", "63545b4e"]
    assert "badbad00" in c["run_ids"]
    row = next(u for u in c["unpaired"] if u["run_id"] == "badbad00")
    assert row["unpaired_reason"] == f"{side} time is not usable"
    assert (row["acquired"], row["released"]) == (stamps["acquired"], stamps["released"])


def test_hold_corpus_names_both_sides_when_both_times_are_bad():
    c = sba.hold_corpus(["x slots: acquired 2.lock (run_id=badbad00 cycle=9)",
                         "y slots: released 2.lock"])
    assert c["pairs"] == 0 and c["worst_hold_s"] is None and c["mean_hold_s"] is None
    assert [u["unpaired_reason"] for u in c["unpaired"]] == [
        "acquired and released time is not usable"]


@pytest.mark.parametrize(("epoch", "usable"), [
    (-1.0, False), (0.0, True), (32_503_679_999.0, True), (32_503_680_000.0, False)])
def test_stamp_window_is_checked_by_the_tool_itself(monkeypatch, epoch, usable):
    """Windows refuses most times outside 1970-3000 and Linux converts them, so
    mktime is stubbed: the answer must not depend on the platform."""
    monkeypatch.setattr(sba.time, "mktime", lambda _st: epoch)
    assert sba._ts("2026-09-11T16:00:00") == (epoch if usable else None)


_BAD_FIELDS = [
    ("ts", "garbage"), ("ts", [1]), ("ts", 10**400), ("ts", float("nan")),
    ("ts", float("inf")), ("ts", -1.0), ("ts", 32_503_680_000.0),
    ("pid", "x"), ("pid", [1]), ("pid", float("inf")), ("pid", 2**31),
]


@pytest.mark.parametrize(("field", "value"), _BAD_FIELDS,
                         ids=[f"{f}-{str(v)[:12]}" for f, v in _BAD_FIELDS])
def test_lock_with_a_bad_field_is_unreadable_and_keeps_its_owner(tmp_path, field, value):
    """A record that names its repo is still charged to that repo; only its pid
    or ts is unusable. The other locks in the bucket are still judged."""
    rec = {"pid": 333, "ts": NOW - 50, field: value}
    _lock(tmp_path, 0, repo=str(sba.ROOT), **rec)
    _lock(tmp_path, 1, repo="C:\\Some Sibling", **rec)
    _lock(tmp_path, 2, **rec)
    _lock(tmp_path, 3, pid=333, repo=str(sba.ROOT), ts=NOW - 50)
    rows = _audit(tmp_path, alive_pids={333}, starts={333: NOW - 900})
    assert [r["verdict"] for r in rows] == ["UNREADABLE"] * 3 + ["OK"]
    assert [r["owner"] for r in rows] == ["rc", "foreign", "unknown", "rc"]
    assert all(r["detail"] == f"{field} is not usable" for r in rows[:3])
    assert sba.rc_leaks(rows) == rows[:1]
    assert sba.unattributed(rows) == rows[2:3]


def test_largest_usable_lock_fields_are_judged(tmp_path):
    _lock(tmp_path, 0, pid=2**31 - 1, repo=str(sba.ROOT), ts=32_503_679_999.0)
    assert _audit(tmp_path)[0]["verdict"] == "DEAD_PID"


def test_lock_that_is_not_utf8_is_unreadable(tmp_path):
    (tmp_path / "0.lock").write_bytes(b'{"pid": 1, "repo": "\xff"}')
    _lock(tmp_path, 1, pid=111, repo=str(sba.ROOT), ts=NOW - 50)
    rows = _audit(tmp_path)
    assert [r["verdict"] for r in rows] == ["UNREADABLE", "DEAD_PID"]
    assert [r["owner"] for r in rows] == ["unknown", "rc"]


def test_anomaly_lines_still_names_the_other_locks_beside_a_bad_one(tmp_path):
    """tools/rc_facts.py prints these. One bad record used to turn the whole
    answer into a single 'audit failed' line and hide the real leak."""
    _lock(tmp_path, 0, pid=111, repo="C:\\Some Sibling", ts="garbage")
    _lock(tmp_path, 1, pid=0, repo=str(sba.ROOT), ts=time.time() - 5)
    lines = sba.anomaly_lines(tmp_path)
    assert len(lines) == 1, lines
    assert "1.lock" in lines[0] and "DEAD_PID" in lines[0]


# ---- caller-side eager reap (loop_controller.pre_hold_reap) ----------------

def _lc(monkeypatch):
    import importlib
    lc = importlib.import_module("ops.loop.loop_controller")
    lines: list[str] = []
    monkeypatch.setattr(lc, "log", lines.append)
    return lc, lines


def test_pre_hold_reap_logs_full_record_then_reaps_in_a_non_full_bucket(tmp_path, monkeypatch):
    lc, lines = _lc(monkeypatch)
    _lock(tmp_path, 0, pid=0, repo=str(sba.ROOT), run_id="a22618e2", cycle=1,
          ts=time.time() - 10)
    lc.pre_hold_reap(3, root=tmp_path)
    assert not (tmp_path / "0.lock").exists(), "stale lock in a NON-full bucket reaped"
    assert any("a22618e2" in line and "pre-hold reap candidate" in line for line in lines)


def test_pre_hold_reap_leaves_a_live_holder(tmp_path, monkeypatch):
    lc, lines = _lc(monkeypatch)
    _lock(tmp_path, 0, pid=os.getpid(), repo=str(sba.ROOT), ts=time.time())
    lc.pre_hold_reap(3, root=tmp_path)
    assert (tmp_path / "0.lock").exists()
    assert not any("candidate" in line for line in lines)
