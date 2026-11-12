"""S144-Q-232: the spend-ledger lock is released on every exception path after its acquire.

`core/cost_tracker.py` `ledger_file_lock` (S144-Q-230) acquired the portalocker lock in one
``try``, ran ``_note_ledger_lock_ok()`` in that ``try``'s ``else`` clause, and only then entered
the ``try`` / ``finally`` that releases it around the ``yield``. A raise from the recovery note
(its WARNING goes through every attached logging handler) therefore left the OS file lock held
by this process until the handle was collected, and every other writer of the day ledger (RC
main, the vision server, `tools/repair_spend_ledger.py`) timed out and booked without the lock.
The tree-wide census `tests/test_lock_acquire_release_census_s144p351.py` went red on the same
function; it now reads this shape as a named HELPER row.

The fix moves the note inside the releasing ``try``. These tests stand a recording fake in for
``portalocker.Lock``, so they need no second process and no real lock file.
"""
from __future__ import annotations

import pytest

from core import cost_tracker


class _RecordingLock:
    """Stands in for portalocker.Lock: acquire succeeds, release is counted."""

    made: list[_RecordingLock] = []

    def __init__(self, *args, **kwargs):
        self.acquired = 0
        self.released = 0
        _RecordingLock.made.append(self)

    def acquire(self, *args, **kwargs):
        self.acquired += 1

    def release(self):
        self.released += 1


@pytest.fixture
def recording_lock(monkeypatch):
    _RecordingLock.made = []
    monkeypatch.setattr(cost_tracker.portalocker, "Lock", _RecordingLock)
    cost_tracker._reset_ledger_lock_state_for_tests()
    yield _RecordingLock
    cost_tracker._reset_ledger_lock_state_for_tests()


def _boom() -> None:
    raise RuntimeError("logging handler failed")


def test_a_raising_recovery_note_still_releases_the_lock(tmp_path, recording_lock, monkeypatch):
    monkeypatch.setattr(cost_tracker, "_note_ledger_lock_ok", _boom)
    with pytest.raises(RuntimeError, match="logging handler failed"), \
            cost_tracker.ledger_file_lock(tmp_path):
        pytest.fail("the body must not run when entering the lock raised")
    (fl,) = recording_lock.made
    assert fl.acquired == 1
    assert fl.released == 1, "the lock acquired before the raise must be released"


def _raise_inside_the_lock(tmp_path, seen: list) -> None:
    """The old multi-statement pytest.raises body, moved here whole (ruff PT012, S144-Q-237)."""
    with cost_tracker.ledger_file_lock(tmp_path) as held:
        seen.append(held)
        raise ValueError("body")


def test_a_raising_body_releases_the_lock_once(tmp_path, recording_lock):
    seen: list = []
    with pytest.raises(ValueError, match="body"):
        _raise_inside_the_lock(tmp_path, seen)
    assert seen == [True], "the body ran with the lock held before it raised"
    (fl,) = recording_lock.made
    assert (fl.acquired, fl.released) == (1, 1)


def test_a_clean_body_releases_once_and_notes_the_success(tmp_path, recording_lock, monkeypatch):
    noted = []
    monkeypatch.setattr(cost_tracker, "_note_ledger_lock_ok", lambda: noted.append(1))
    with cost_tracker.ledger_file_lock(tmp_path) as held:
        assert held is True
        assert noted == [1], "the success note runs before the body"
    (fl,) = recording_lock.made
    assert (fl.acquired, fl.released) == (1, 1)


def test_a_failed_acquire_notes_no_success_and_releases_nothing(tmp_path, monkeypatch):
    class _Refusing(_RecordingLock):
        def acquire(self, *args, **kwargs):
            raise cost_tracker.portalocker.exceptions.AlreadyLocked("held elsewhere")

    _RecordingLock.made = []
    monkeypatch.setattr(cost_tracker.portalocker, "Lock", _Refusing)
    noted = []
    monkeypatch.setattr(cost_tracker, "_note_ledger_lock_ok", lambda: noted.append(1))
    cost_tracker._reset_ledger_lock_state_for_tests()
    try:
        with cost_tracker.ledger_file_lock(tmp_path) as held:
            assert held is False
        (fl,) = _RecordingLock.made
        assert fl.released == 0
        assert noted == [], "a failed acquire must not log a recovery"
        assert cost_tracker.ledger_lock_stats()["failures"] == 1
    finally:
        cost_tracker._reset_ledger_lock_state_for_tests()
