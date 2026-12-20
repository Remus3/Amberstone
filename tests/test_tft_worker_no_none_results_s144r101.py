"""S144-R-101 - TftWorker publishes boards only, never a "no state" result.

After the worker had once seen a game, every 1.5 s tick whose read returned
nothing queued a TftWorkerResult with state None. The one consumer
(app/_game_lifecycle.py `_drain_tft_q`) skips such a result unread, and the app
queue holds 4 and drops its oldest, so four empty ticks pushed out a real
board. The class docstring also said the worker declares the game end through
`end_signal`; nothing ever set it, and the app declares the end.

The real `_run` is driven on the test's own thread with a scripted reader, so
no test here waits on a clock or on another thread.
"""
from __future__ import annotations

import queue

import pytest

from core import tft_worker
from core.tft_worker import TftWorker, TftWorkerResult

_FIRST = {"stage": 3, "round": 2, "hp": 60}
_SECOND = {"stage": 3, "round": 3, "hp": 55}
_APP_QUEUE_SIZE = 4  # app/__init__.py `_tft_q`


class _ScriptedReader:
    """Returns the scripted reads in order, then stops the worker."""

    def __init__(self, worker, reads):
        self._worker = worker
        self._reads = list(reads)
        self.pulses = []

    def read(self):
        self.pulses.append(self._worker.pulse_ts)
        if not self._reads:
            self._worker._stop_event.set()
            return None
        item = self._reads.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def shutdown(self):
        pass


def _drive(monkeypatch, tmp_path, reads, maxsize=0):
    """Run the real poll loop over `reads`; (queued results, reader, worker)."""
    monkeypatch.setattr(tft_worker, "POLL_INTERVAL_S", 0.0)
    results = queue.Queue(maxsize=maxsize)
    worker = TftWorker(results, data_dir=tmp_path)
    monkeypatch.setattr(worker, "_maybe_note_lcu_set", lambda: None)
    reader = _ScriptedReader(worker, reads)
    worker._reader = reader
    worker._run(worker._generation)
    assert reader._reads == [], "the loop ended before the script did"
    out = []
    while not results.empty():
        out.append(results.get_nowait())
    return out, reader, worker


def test_reads_with_no_state_queue_nothing(monkeypatch, tmp_path):
    out, reader, _ = _drive(monkeypatch, tmp_path, [_FIRST] + [None] * 6)
    assert [r.state for r in out] == [_FIRST]
    assert [r.end_signal for r in out] == [False]
    assert len(reader.pulses) == 8, "the loop must keep polling through the gap"


def test_a_gap_does_not_push_a_real_board_out_of_the_app_queue(monkeypatch, tmp_path):
    out, _, _ = _drive(monkeypatch, tmp_path, [_FIRST] + [None] * 6,
                       maxsize=_APP_QUEUE_SIZE)
    assert [r.state for r in out] == [_FIRST]


@pytest.mark.parametrize("empty", [None, {}])
def test_a_board_after_the_gap_is_published(monkeypatch, tmp_path, empty):
    out, _, _ = _drive(monkeypatch, tmp_path, [_FIRST, empty, empty, _SECOND, empty])
    assert [r.state for r in out] == [_FIRST, _SECOND]


def test_a_failed_read_queues_nothing_and_polling_goes_on(monkeypatch, tmp_path):
    out, _, _ = _drive(monkeypatch, tmp_path, [_FIRST, OSError("x"), None, _SECOND])
    assert [r.state for r in out] == [_FIRST, _SECOND]


def test_the_gap_moves_the_pulse_but_not_the_last_success(monkeypatch, tmp_path):
    # The health monitor reads both stamps from the worker, not from a result.
    ticks = iter(range(1, 1000))

    class _Clock:
        @staticmethod
        def monotonic():
            return float(next(ticks))

        @staticmethod
        def time():
            return 0.0

    monkeypatch.setattr(tft_worker, "time", _Clock)
    out, reader, worker = _drive(monkeypatch, tmp_path, [_FIRST, None, None])
    assert reader.pulses == sorted(set(reader.pulses)), "one new pulse per tick"
    assert worker.last_success_ts == out[0].last_success
    assert worker.pulse_ts > worker.last_success_ts


def test_the_result_docstring_says_who_declares_the_game_end():
    doc = " ".join((TftWorkerResult.__doc__ or "").split())
    assert "the worker declares the game has ended" not in doc
    assert "or None" not in doc
    assert "end_signal - always False for TFT: the app declares the game end" in doc
