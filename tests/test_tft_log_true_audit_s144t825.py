"""tft/sources/tft_log.py: true-audit regressions (s144 cycle 825).

Each test names the fault it guards: an event lost or held up by one refused
write, one bad event or one burst, and an open failure nobody could see.
Every log line here is synthetic.
"""
from __future__ import annotations

import errno
import sys

import pytest

from tft.sources import tft_log as tl

T0 = 1792929600.0  # 2026-10-25 12:00:00 UTC
MID = "m-synthetic"


def _line(minute: int, second: int, phase: str = "Planning") -> str:
    return (f"[2026.10.25-12.{minute:02d}.{second:02d}:000][1]TFT: [Client] "
            "TFTPerformanceSubsystem_21: Scheduled phase garbage collection - "
            f"time since last GC start: [18.7] / Phase[ETFTPhaseType::{phase}]\n")


class FakeStore:
    """Holds what it accepted; `answer(ts)` decides each write."""

    def __init__(self, answer=lambda ts: True):
        self.rows = []
        self.answer = answer
        self.read_error = None

    def flush(self, timeout=10.0):
        return True

    def get_match(self, match_id):
        if self.read_error is not None:
            raise self.read_error
        return {"match_id": match_id, "events": [], "rounds": []}

    def put_event(self, match_id, kind, payload, *, ts, round_seq, src):
        if not self.answer(ts):
            return False
        self.rows.append((ts, round_seq))
        return True


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "TFT.log"


def _write(path, *lines):
    path.write_bytes("".join(lines).encode("ascii"))


def _ingest(store, log_path, locate=lambda ts: (MID, 1), now=T0 + 3600, **kw):
    clock = {"now": now}
    li = tl.LogIngest(store, tl.TftLogTail(log_path), locate,
                      clock=lambda: clock["now"], **kw)
    li.test_clock = clock
    return li


def _stamps(store):
    return [ts - T0 for ts, _seq in store.rows]


def _warnings(caplog):
    return [r for r in caplog.records if r.name == tl.__name__ and r.levelno >= 30]


# ---------------------------------------------------------------- the ingest


def test_a_refused_write_is_retried_not_lost(log_path):
    state = {"full": True}
    store = FakeStore(lambda ts: not state["full"])
    _write(log_path, _line(0, 10), _line(0, 20))
    li = _ingest(store, log_path)
    assert li.poll() == 0
    assert li.stats["write_dropped"] == 2 and li.stats["pending"] == 2
    state["full"] = False
    assert li.poll() == 2
    assert _stamps(store) == [10.0, 20.0] and li.stats["pending"] == 0
    assert li.poll() == 0  # and written once


def test_a_write_refused_for_good_ages_out(log_path):
    store = FakeStore(lambda ts: ts != T0 + 10)
    _write(log_path, _line(0, 10), _line(20, 0))  # 20 min later: past the age limit
    li = _ingest(store, log_path)
    assert li.poll() == 1
    assert li.stats["dropped_stale"] == 1 and li.stats["pending"] == 0


def test_a_write_that_raises_holds_one_event_and_warns_once(log_path, caplog):
    caplog.set_level("DEBUG", logger=tl.__name__)
    state = {"bad": True}

    def answer(ts):
        if state["bad"] and ts == T0 + 10:
            raise RuntimeError(f"broken for {log_path}")
        return True

    store = FakeStore(answer)
    _write(log_path, _line(0, 10), _line(0, 20), _line(0, 30))
    li = _ingest(store, log_path)
    assert li.poll() == 2
    assert _stamps(store) == [20.0, 30.0]
    assert li.stats["errors"] == 1 and li.stats["pending"] == 1 and li.stats["written"] == 2
    assert li.poll() == 0
    warns = _warnings(caplog)
    assert len(warns) == 1 and str(log_path.parent) not in warns[0].getMessage()
    state["bad"] = False
    assert li.poll() == 1  # a clean pass ends the streak
    state["bad"] = True
    with log_path.open("ab") as fh:
        fh.write(_line(0, 10, "Draft").encode("ascii"))
    li.poll()
    assert len(_warnings(caplog)) == 2


def test_a_key_load_that_raises_never_writes_blind_nor_stalls_another_match(log_path):
    store = FakeStore()
    real = store.get_match

    def get_match(match_id):
        if match_id == "m-broken":
            raise RuntimeError("read failed")
        return real(match_id)

    store.get_match = get_match
    _write(log_path, _line(0, 10), _line(0, 20))
    li = _ingest(store, log_path,
                 locate=lambda ts: ("m-broken" if ts == T0 + 10 else MID, 1))
    assert li.poll() == 1
    assert _stamps(store) == [20.0]
    assert li.stats["key_load_failed"] == 1 and li.stats["errors"] == 1
    assert li.stats["pending"] == 1


@pytest.mark.parametrize("bad", [([], 1), ({}, 1), (None, 1), ("", 1), (7, 1), (MID, "1"),
                                 (MID, True), (MID, 1.5), [MID, 1], 7])
def test_a_malformed_locate_pair_holds_only_its_own_event(log_path, bad):
    store = FakeStore()
    _write(log_path, _line(0, 10), _line(0, 20))
    li = _ingest(store, log_path, locate=lambda ts: bad if ts == T0 + 10 else (MID, 1))
    assert li.poll() == 1
    assert _stamps(store) == [20.0]
    assert li.stats["locate_errors"] == 1 and li.stats["pending"] == 1
    assert li.stats["errors"] == 0


def test_an_event_before_the_first_round_is_still_written(log_path):
    store = FakeStore()
    _write(log_path, _line(0, 10))
    assert _ingest(store, log_path, locate=lambda ts: (MID, None)).poll() == 1
    assert store.rows == [(T0 + 10, None)]


def test_a_burst_past_the_buffer_bound_is_placed_not_dropped(log_path):
    store = FakeStore()
    _write(log_path, *(_line(0, s) for s in range(10, 30)))
    li = _ingest(store, log_path, buffer_max=5)
    assert li.poll() == 20
    assert li.stats["dropped_buffer"] == 0


def test_the_waiting_events_stay_bounded_oldest_out_first(log_path):
    store, where = FakeStore(), {"v": None}
    _write(log_path, *(_line(0, s) for s in range(10, 30)))
    li = _ingest(store, log_path, locate=lambda ts: where["v"], buffer_max=5)
    assert li.poll() == 0
    assert li.stats["pending"] == 5 and li.stats["dropped_buffer"] == 15
    where["v"] = (MID, 1)
    assert li.poll() == 5
    assert _stamps(store) == [25.0, 26.0, 27.0, 28.0, 29.0]


def test_a_stamp_inside_the_skew_allowance_ages_nothing_out(log_path):
    # 30 min ahead is under MAX_FUTURE_S but over the 15 min age limit
    _write(log_path, _line(0, 10), _line(30, 0))
    li = _ingest(FakeStore(), log_path, locate=lambda ts: None, now=T0 + 60)
    li.poll()
    assert li.stats["dropped_stale"] == 0 and li.stats["pending"] == 2


# ---------------------------------------------------------------- the tail


def test_a_start_at_end_tail_reads_a_log_created_later_from_its_start(log_path):
    tail = tl.TftLogTail(log_path, start="end")
    assert tail.poll() == []  # no log yet, so there is no history to skip
    _write(log_path, _line(0, 10))
    assert len(tail.poll()) == 1


def test_a_start_at_end_tail_still_skips_history_after_a_refused_open(log_path, monkeypatch):
    real = tl._open_shared

    def refused(path):
        raise PermissionError(errno.EACCES, "refused")

    _write(log_path, _line(0, 10))
    tail = tl.TftLogTail(log_path, start="end")
    monkeypatch.setattr(tl, "_open_shared", refused)
    assert tail.poll() == []
    monkeypatch.setattr(tl, "_open_shared", real)
    assert tail.poll() == []


def test_a_missing_log_is_silent_a_refused_one_is_counted_and_warned_once(
        log_path, monkeypatch, caplog):
    caplog.set_level("DEBUG", logger=tl.__name__)
    tail = tl.TftLogTail(log_path)
    tail.poll()
    assert tail.stats["unreadable"] == 0 and caplog.records == []

    def refused(path):
        raise PermissionError(errno.EACCES, f"refused {path}")

    real = tl._open_shared
    _write(log_path, _line(0, 10))
    monkeypatch.setattr(tl, "_open_shared", refused)
    for _ in range(3):
        assert tail.poll() == []
    warns = _warnings(caplog)
    assert tail.stats["unreadable"] == 3 and tail.stats["errors"] == 0
    assert len(warns) == 1 and str(log_path.parent) not in warns[0].getMessage()
    monkeypatch.setattr(tl, "_open_shared", real)
    assert len(tail.poll()) == 1  # nothing was lost, and the streak is over
    monkeypatch.setattr(tl, "_open_shared", refused)
    tail.poll()
    assert len(_warnings(caplog)) == 2


@pytest.mark.skipif(sys.platform != "win32", reason="the Win32 opener")
def test_the_windows_opener_raises_the_error_class_open_would(tmp_path):
    # the Win32 code was passed as an errno: access denied (5) read as EIO and
    # a missing directory (3) as ProcessLookupError
    with pytest.raises(PermissionError) as denied:
        tl._open_shared(tmp_path)  # a directory
    assert denied.value.winerror == 5
    for missing in (tmp_path / "no.log", tmp_path / "nope" / "TFT.log"):
        with pytest.raises(FileNotFoundError) as exc:
            tl._open_shared(missing)
        assert str(tmp_path) not in str(exc.value)
