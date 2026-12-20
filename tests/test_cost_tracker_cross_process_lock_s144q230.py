"""S144-Q-230 (S144-R-34 slice (b)): the daily spend ledger is a
cross-process read-modify-write, so it needs a cross-process lock.

`core/cost_tracker.py` `CostTracker.record_call` reads
`data/spend/<day>.json`, adds one call and writes the file back. Before
this slice only a `threading.Lock` guarded that cycle, but RC main and
the separate vision server process (`vision_server/_inference.py`, purpose
`vision_relay`) both write the same ledger, and `note_match_boundary`
says so in its own docstring. Two overlapping calls in two processes
read the same old ledger and the second write drops the first call. A
read that lands while the other process is replacing the file can also
fail (`read_json_dict` returns the default on any `OSError`), and the
writer then books one call over an EMPTY ledger, wiping the day.

The fix holds an OS file lock on `<spend dir>/.ledger.lock` (portalocker,
the library `core/coaching_data_lock.py` already uses) around the
read-modify-write in `record_call` and in `note_match_boundary`, never
around the Prometheus observe. Like that module it fails OPEN: a lock
that cannot be taken logs one WARNING per episode, is counted, and the
call is still booked, because a lost update is better than a blocked
coach thread.

Sibling (same root cause): `tools/repair_spend_ledger.py` rewrites the
same day ledgers and match sidecars, so a real (non dry-run) repair holds
the same lock for each read-modify-write; a dry run takes none.

The cross-process cases run real child processes (`sys.executable`), so
they hold on every platform whatever locker portalocker picks (a POSIX
record lock does not conflict between two handles of ONE process).
Timing is asserted as a LOWER bound only: blocking cannot be faster than
the holder's hold, so the bound cannot flake on a slow box.
"""
from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
import time
from pathlib import Path

import portalocker
import pytest

from core import cost_tracker
from tests._timing_budget import fleet_test_guard
from tools import repair_spend_ledger as rsl

_ROOT = Path(__file__).resolve().parent.parent
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\.json$")
_MODEL = "claude-haiku-4-5-20251001"
# 1000 haiku input tokens = 0.001 USD at the RM-2056 list price, exact at the
# ledger's 6 places.
_CALL_USD = 0.001

# Each child waits for a shared "go" file so both start their loops
# together, then books N calls and prints how many raised.
_RECORDER = r"""
import sys, time
from pathlib import Path
root, spend, go, n = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), int(sys.argv[4])
sys.path.insert(0, root)
from core.cost_tracker import CostTracker
t = CostTracker(config_provider=dict, spend_dir=spend)
deadline = time.monotonic() + 60
while not go.exists():
    if time.monotonic() > deadline:
        sys.exit(3)
    time.sleep(0.002)
errors = 0
for _ in range(n):
    try:
        t.record_call(model="claude-haiku-4-5-20251001", input_tokens=1000,
                      purpose="vision_relay")
    except Exception:
        errors += 1
print(errors)
"""

# Takes the ledger lock the way the tracker does, signals, holds, releases.
_HOLDER = r"""
import sys, time
from pathlib import Path
import portalocker
lock_path, held, hold_s = sys.argv[1], Path(sys.argv[2]), float(sys.argv[3])
fl = portalocker.Lock(lock_path, mode="a+b", timeout=10, check_interval=0.01)
fl.acquire()
held.write_text("held")
time.sleep(hold_s)
fl.release()
"""


def _spawn(code: str, *args: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-c", code, *args],
        cwd=str(_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        creationflags=_NO_WINDOW,
    )


def _day_ledgers(spend: Path) -> list[dict]:
    """Every day ledger in `spend` (a run that crosses midnight writes two)."""
    return [json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(spend.iterdir()) if _DAY_RE.match(p.name)]


def _hold_lock(spend: Path, tmp_path: Path, hold_s: float) -> subprocess.Popen:
    """Start a child that holds the ledger lock for `hold_s` and return it
    once the child says the lock is held."""
    held = tmp_path / "held.flag"
    proc = _spawn(_HOLDER, str(spend / cost_tracker.LEDGER_LOCK_NAME),
                  str(held), str(hold_s))
    deadline = time.monotonic() + fleet_test_guard.budget(30)
    while not held.exists():
        if proc.poll() is not None or time.monotonic() > deadline:
            _out, err = proc.communicate(timeout=fleet_test_guard.budget(30))
            pytest.fail(f"lock holder did not start: rc={proc.returncode} {err}")
        time.sleep(0.005)
    return proc


@pytest.fixture(autouse=True)
def _fresh_lock_state():
    cost_tracker._reset_ledger_lock_state_for_tests()
    yield
    cost_tracker._reset_ledger_lock_state_for_tests()


def test_two_processes_lose_no_call(tmp_path):
    spend = tmp_path / "spend"
    spend.mkdir()
    go = tmp_path / "go.flag"
    n = 120
    procs = [_spawn(_RECORDER, str(_ROOT), str(spend), str(go), str(n))
             for _ in range(2)]
    try:
        time.sleep(0.5)  # let both children import and reach the barrier
        go.write_text("go", encoding="utf-8")
        # Capped under the suite's 300 s per-test limit, which kills the worker.
        limit = min(fleet_test_guard.budget(240), 270)
        results = [p.communicate(timeout=limit) for p in procs]
    finally:
        for p in procs:
            if p.poll() is None:
                p.kill()
                p.communicate()
    for p, (out, err) in zip(procs, results):
        assert p.returncode == 0, err
        assert out.strip() == "0", f"record_call raised in a child: {out} {err}"
    ledgers = _day_ledgers(spend)
    calls = sum(int(d.get("calls", 0)) for d in ledgers)
    total = sum(float(d.get("total_usd", 0.0)) for d in ledgers)
    purpose_calls = sum(int(d["by_purpose"]["vision_relay"]["calls"])
                        for d in ledgers)
    model_calls = sum(int(d["by_model"][_MODEL]["calls"]) for d in ledgers)
    assert calls == 2 * n
    assert purpose_calls == 2 * n
    assert model_calls == 2 * n
    assert round(total, 6) == round(2 * n * _CALL_USD, 6)


def test_record_call_waits_for_another_process_holding_the_lock(tmp_path):
    spend = tmp_path / "spend"
    tracker = cost_tracker.CostTracker(config_provider=dict, spend_dir=spend)
    hold_s = 0.8
    proc = _hold_lock(spend, tmp_path, hold_s)
    try:
        t0 = time.monotonic()
        out = tracker.record_call(model=_MODEL, input_tokens=1000,
                                  purpose="sr_coach")
        waited = time.monotonic() - t0
    finally:
        proc.communicate(timeout=fleet_test_guard.budget(30))
    assert proc.returncode == 0
    assert waited >= 0.4, f"record_call did not wait for the lock ({waited:.3f}s)"
    assert out["total_usd"] == pytest.approx(_CALL_USD)
    assert cost_tracker.ledger_lock_stats()["failures"] == 0


def test_note_match_boundary_waits_for_another_process_holding_the_lock(tmp_path):
    spend = tmp_path / "spend"
    tracker = cost_tracker.CostTracker(config_provider=dict, spend_dir=spend)
    tracker.record_call(model=_MODEL, input_tokens=1000, purpose="sr_coach")
    hold_s = 0.8
    proc = _hold_lock(spend, tmp_path, hold_s)
    try:
        t0 = time.monotonic()
        tracker.note_match_boundary()
        waited = time.monotonic() - t0
    finally:
        proc.communicate(timeout=fleet_test_guard.budget(30))
    assert proc.returncode == 0
    assert waited >= 0.4, f"note_match_boundary did not wait ({waited:.3f}s)"
    rec = json.loads((spend / "recent_matches.json").read_text(encoding="utf-8"))
    assert rec["matches"][-1]["by_gate"]["sr"]["usd"] == pytest.approx(_CALL_USD)


class _RefusingLock:
    """Stands in for portalocker.Lock: every acquire is refused."""

    def __init__(self, *args, **kwargs):
        pass

    def acquire(self, *args, **kwargs):
        raise portalocker.exceptions.AlreadyLocked("held elsewhere")

    def release(self):
        raise AssertionError("release of a lock that was never acquired")


def test_an_unavailable_lock_fails_open_with_one_warning(tmp_path, monkeypatch, caplog):
    spend = tmp_path / "spend"
    tracker = cost_tracker.CostTracker(config_provider=dict, spend_dir=spend)
    monkeypatch.setattr(cost_tracker.portalocker, "Lock", _RefusingLock)
    with caplog.at_level(logging.WARNING, logger="rc.cost_tracker"):
        for _ in range(3):
            tracker.record_call(model=_MODEL, input_tokens=1000,
                                purpose="sr_coach")
        tracker.note_match_boundary()
    ledger = _day_ledgers(spend)
    assert sum(int(d["calls"]) for d in ledger) == 3, "calls must still be booked"
    assert (spend / "recent_matches.json").is_file()
    warnings = [r for r in caplog.records
                if r.name == "rc.cost_tracker" and r.levelno == logging.WARNING]
    assert len(warnings) == 1, [r.getMessage() for r in warnings]
    assert "ledger lock" in warnings[0].getMessage()
    assert cost_tracker.ledger_lock_stats()["failures"] == 4


def test_lock_recovery_is_logged_once_and_clears_the_episode(tmp_path, monkeypatch, caplog):
    spend = tmp_path / "spend"
    tracker = cost_tracker.CostTracker(config_provider=dict, spend_dir=spend)
    real_lock = cost_tracker.portalocker.Lock
    monkeypatch.setattr(cost_tracker.portalocker, "Lock", _RefusingLock)
    with caplog.at_level(logging.WARNING, logger="rc.cost_tracker"):
        tracker.record_call(model=_MODEL, input_tokens=1000, purpose="sr_coach")
        monkeypatch.setattr(cost_tracker.portalocker, "Lock", real_lock)
        tracker.record_call(model=_MODEL, input_tokens=1000, purpose="sr_coach")
        tracker.record_call(model=_MODEL, input_tokens=1000, purpose="sr_coach")
    msgs = [r.getMessage() for r in caplog.records
            if r.name == "rc.cost_tracker" and r.levelno == logging.WARNING]
    assert len(msgs) == 2, msgs
    assert "NOT acquired" in msgs[0]
    assert "RECOVERED" in msgs[1]
    assert sum(int(d["calls"]) for d in _day_ledgers(spend)) == 3


def test_the_lock_file_is_not_read_as_a_day_ledger(tmp_path):
    """The lock sidecar sits in the spend dir: it must not match the day
    ledger shape the watchdog and the retention sweep key on."""
    assert not _DAY_RE.match(cost_tracker.LEDGER_LOCK_NAME)
    assert not cost_tracker.LEDGER_LOCK_NAME.endswith(".json")


def test_a_real_repair_waits_for_the_ledger_lock(tmp_path):
    spend = tmp_path / "spend"
    spend.mkdir()
    (spend / "2026-06-21.json").write_text(json.dumps({
        "date": "2026-06-21", "total_usd": 0.0, "calls": 0,
        "by_model": {}, "by_purpose": {}}), encoding="utf-8")
    proc = _hold_lock(spend, tmp_path, 0.8)
    try:
        t0 = time.monotonic()
        rep = rsl.repair_dir(spend, dry_run=False)
        waited = time.monotonic() - t0
    finally:
        proc.communicate(timeout=fleet_test_guard.budget(30))
    assert proc.returncode == 0
    assert rep["files_scanned"] == 1
    assert waited >= 0.4, f"repair_dir did not wait for the lock ({waited:.3f}s)"


def test_a_dry_run_repair_takes_no_lock(tmp_path):
    spend = tmp_path / "spend"
    spend.mkdir()
    (spend / "2026-06-21.json").write_text(json.dumps({
        "date": "2026-06-21", "total_usd": 0.0, "calls": 0,
        "by_model": {}, "by_purpose": {}}), encoding="utf-8")
    rsl.repair_dir(spend, dry_run=True)
    assert sorted(p.name for p in spend.iterdir()) == ["2026-06-21.json"]
