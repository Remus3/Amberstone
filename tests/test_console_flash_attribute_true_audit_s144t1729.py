"""True-audit (S144-T-1729): tools/console_flash_attribute.py says what it cannot see.

The attributor's whole contract is that ABSENCE IS REPORTED, NEVER ASSUMED and
that a confident wrong answer is worse than UNATTRIBUTED. The audit found six
places where the code broke that contract, each pinned below by a test that was
RED before the fix:

1. A process that starts mid-capture and is still alive at the END snapshot
   carries TWO records - the PROCESS line (TIME_CREATED, a delivery stamp that
   lags the real start by a measured ~1.4 s) and the SNAPSHOT line (the real
   CreationDate). They differ, so the (pid, created) de-dup kept both and the
   join refused every such window as "pid re-issued". One process is not two.
2. A capture with no detector stream (only a control or trace log) rendered
   "no console window was detected" and "no heartbeat gap over 90s" - a quiet
   machine. A detector START with no END and no heartbeat (the 63-byte sampler
   log the module docstring names) read the same way.
3. The docstring says the streams merge "in any order", but the LAST
   START-TRACE line won: an UNAVAILABLE stream merged before an available one
   was silently joined against the other run's records.
4. With no joinable trace every control rendered "no event" - the exact
   "spawned and did not show a window" verdict the controls exist to prove.
   An event carrying the control's own pid that the join refused also rendered
   "no event".
5. A spaced image name ("League of Legends.exe" on this box) was cut at the
   first space, so the ancestry chain named "League".
6. A capture path that is a directory or unreadable raised a traceback instead
   of the CLI's exit-2 refusal.

All fixtures are synthetic (RM-906): invented pids and stamps, no paths.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

# A HARD import: importorskip would make "absent" and "correct" the same green.
from tools import console_flash_attribute as cfa  # noqa: E402


def _attribute(text: str):
    return cfa.attribute(cfa.parse_capture(text))


_DETECTOR_HEAD = (
    "START ts=2026-09-15T22:29:00.000000Z seconds=90 pid=4242\n"
)
_DETECTOR_TAIL = (
    "HEARTBEAT ts=2026-09-15T22:29:30.000000Z pumps=3600 pumps_per_second=120.0 events=1\n"
    "END ts=2026-09-15T22:30:00.000000Z events=1 pumps=7200\n"
)
_TRACE_OK = "START-TRACE ts=2026-09-15T22:29:00.010000Z seconds=90\n"
_TRACE_DOWN = (
    "START-TRACE UNAVAILABLE ts=2026-09-15T22:29:00.010000Z "
    "reason=cim-subscription-refused\n"
)


# ---------------------------------------------------------------------------
# 1. one process seen by the tracer AND the END snapshot is one process
# ---------------------------------------------------------------------------

_ALIVE_AT_END = _DETECTOR_HEAD + _TRACE_OK + (
    # TIME_CREATED lags the real start by 1.4 s (the measured lag).
    "PROCESS ts=2026-09-15T22:29:11.405000Z name=cmd.exe pid=41430 ppid=20720 "
    "created=2026-09-15T22:29:11.400000Z\n"
    "EVENT ts=2026-09-15T22:29:10.030000Z event=0x8002 hwnd=0x00120abc pid=41430 "
    "exe=cmd.exe cls=ConsoleWindowClass\n"
    # Still running at the end: the snapshot carries the REAL creation time.
    "SNAPSHOT phase=END ts=2026-09-15T22:29:59.000000Z name=cmd.exe pid=41430 "
    "ppid=20720 created=2026-09-15T22:29:10.000000Z\n"
) + _DETECTOR_TAIL


def test_trace_and_end_snapshot_of_one_process_join_not_refused() -> None:
    report = _attribute(_ALIVE_AT_END)
    only = report.attributions[0]
    assert only.reason != cfa.REASON_PID_RECYCLED, (
        "one long-lived process seen by both the tracer and the END snapshot "
        "was refused as a re-issued pid"
    )
    assert only.record is not None
    # The snapshot's real CreationDate is the one kept, not the lagged stamp.
    assert only.record.kind == "SNAPSHOT"
    assert [rec.pid for rec in only.chain] == [41430]


def test_real_reissue_inside_the_lag_window_is_still_refused() -> None:
    # A PROCESS record stamped BEFORE the snapshot's real start cannot be the
    # same process (TIME_CREATED never precedes creation), so it stays a
    # second owner and the join keeps refusing.
    text = _DETECTOR_HEAD + _TRACE_OK + (
        "PROCESS ts=2026-09-15T22:29:09.505000Z name=cmd.exe pid=41430 ppid=20720 "
        "created=2026-09-15T22:29:09.500000Z\n"
        "EVENT ts=2026-09-15T22:29:10.030000Z event=0x8002 hwnd=0x1 pid=41430 "
        "exe=cmd.exe cls=ConsoleWindowClass\n"
        "SNAPSHOT phase=END ts=2026-09-15T22:29:59.000000Z name=cmd.exe pid=41430 "
        "ppid=20720 created=2026-09-15T22:29:10.000000Z\n"
    ) + _DETECTOR_TAIL
    only = _attribute(text).attributions[0]
    assert only.record is None
    assert only.reason == cfa.REASON_PID_RECYCLED


def test_different_image_name_is_not_merged() -> None:
    text = _ALIVE_AT_END.replace(
        "PROCESS ts=2026-09-15T22:29:11.405000Z name=cmd.exe",
        "PROCESS ts=2026-09-15T22:29:11.405000Z name=git.exe")
    only = _attribute(text).attributions[0]
    assert only.record is None
    assert only.reason == cfa.REASON_PID_RECYCLED


# ---------------------------------------------------------------------------
# 2. a missing or unfinished detector never reads as a quiet machine
# ---------------------------------------------------------------------------

_CONTROL_ONLY = (
    "CONTROL-START ts=2026-09-15T22:29:00.000000Z pid=3100 out=control.log\n"
    "CONTROL ts=2026-09-15T22:29:01.000000Z seq=1 flagged=0 name=cmd.exe pid=16576\n"
    "CONTROL-END ts=2026-09-15T22:29:02.000000Z spawned=1\n"
)


def test_no_detector_stream_is_reported_not_quiet() -> None:
    report = _attribute(_CONTROL_ONLY)
    text = cfa.render(report)
    assert cfa.NO_DETECTOR in text
    assert "no console window was detected" not in text
    assert "no heartbeat gap over" not in text


def test_detector_without_end_is_reported_unended() -> None:
    # The 63-byte sampler-log shape: a START and nothing after it.
    report = _attribute(_DETECTOR_HEAD + _TRACE_OK)
    text = cfa.render(report)
    assert cfa.DETECTOR_UNENDED in text
    assert "no heartbeat gap over" not in text


def test_finished_detector_keeps_the_quiet_line() -> None:
    text = cfa.render(_attribute(_DETECTOR_HEAD + _TRACE_OK + _DETECTOR_TAIL))
    assert cfa.NO_DETECTOR not in text
    assert cfa.DETECTOR_UNENDED not in text
    assert "no heartbeat gap over 90s" in text


# ---------------------------------------------------------------------------
# 3. merge order never decides whether a trace is trusted
# ---------------------------------------------------------------------------

_RECORD = (
    "PROCESS ts=2026-09-15T22:29:13.205000Z name=conhost.exe pid=41412 ppid=26692 "
    "created=2026-09-15T22:29:13.200000Z\n"
)
_EVENT = (
    "EVENT ts=2026-09-15T22:29:13.250000Z event=0x8002 hwnd=0x1 pid=41412 "
    "exe=conhost.exe cls=ConsoleWindowClass\n"
)


def test_unavailable_trace_wins_in_either_merge_order() -> None:
    for text in (_TRACE_OK + _RECORD + _TRACE_DOWN + _EVENT,
                 _TRACE_DOWN + _TRACE_OK + _RECORD + _EVENT):
        report = _attribute(_DETECTOR_HEAD + text + _DETECTOR_TAIL)
        assert report.trace_available is False
        assert report.attributions[0].reason == cfa.REASON_NO_TRACE
        assert report.trace_reason == "cim-subscription-refused"


# ---------------------------------------------------------------------------
# 4. a control is "no event" only when the join could have seen one
# ---------------------------------------------------------------------------


def test_control_without_a_trace_is_not_reported_no_event() -> None:
    text = _DETECTOR_HEAD + _TRACE_DOWN + (
        "CONTROL ts=2026-09-15T22:29:10.000000Z seq=1 flagged=0 name=cmd.exe pid=41412\n"
    ) + _EVENT + _DETECTOR_TAIL
    rendered = cfa.render(_attribute(text))
    line = next(ln for ln in rendered.splitlines() if "seq=1" in ln)
    assert not line.endswith("no event"), line
    assert cfa.TRACE_UNAVAILABLE in line


def test_control_with_a_refused_event_is_not_reported_no_event() -> None:
    # Two starts for the control's pid before the event: the join refuses it,
    # but a window carrying that pid WAS seen.
    text = _DETECTOR_HEAD + _TRACE_OK + (
        "PROCESS ts=2026-09-15T22:20:00.005000Z name=cmd.exe pid=41412 ppid=1 "
        "created=2026-09-15T22:20:00.000000Z\n"
        "CONTROL ts=2026-09-15T22:29:13.100000Z seq=1 flagged=0 name=cmd.exe pid=41412\n"
    ) + _RECORD + _EVENT + _DETECTOR_TAIL
    report = _attribute(text)
    assert report.attributions[0].reason == cfa.REASON_PID_RECYCLED
    outcome = report.controls[0]
    assert outcome.events == []
    assert len(outcome.unjoined) == 1
    line = next(ln for ln in cfa.render(report).splitlines() if "seq=1" in ln)
    assert cfa.UNATTRIBUTED in line and not line.endswith("no event"), line


def test_control_with_no_window_still_reads_no_event() -> None:
    text = _DETECTOR_HEAD + _TRACE_OK + (
        "CONTROL ts=2026-09-15T22:29:10.000000Z seq=1 flagged=1 name=cmd.exe pid=41499\n"
    ) + _DETECTOR_TAIL
    line = next(ln for ln in cfa.render(_attribute(text)).splitlines() if "seq=1" in ln)
    assert line.endswith("-> no event"), line


# ---------------------------------------------------------------------------
# 5. spaced image names survive the tokenizer
# ---------------------------------------------------------------------------


def test_spaced_image_name_is_kept_whole() -> None:
    text = _DETECTOR_HEAD + _TRACE_OK + (
        "PROCESS ts=2026-09-15T22:29:13.205000Z name=League of Legends.exe "
        "pid=41412 ppid=26692 created=2026-09-15T22:29:13.200000Z\n"
        "EVENT ts=2026-09-15T22:29:13.250000Z event=0x8002 hwnd=0x1 pid=41412 "
        "exe=League of Legends.exe cls=ConsoleWindowClass\n"
    ) + _DETECTOR_TAIL
    report = _attribute(text)
    only = report.attributions[0]
    assert only.event.exe == "League of Legends.exe"
    assert only.event.cls == "ConsoleWindowClass"
    assert only.record is not None and only.record.name == "League of Legends.exe"
    assert only.record.pid == 41412 and only.record.ppid == 26692
    assert only.chain_text.startswith("League of Legends.exe(41412)")


def test_marker_words_before_the_first_key_stay_ignored() -> None:
    tok = cfa._tokens("HOOK LOST ts=2026-09-15T22:29:00.000000Z reason=interrupted")
    assert tok == {"ts": "2026-09-15T22:29:00.000000Z", "reason": "interrupted"}


# ---------------------------------------------------------------------------
# 6. the CLI refuses an unreadable capture path with exit 2, no traceback
# ---------------------------------------------------------------------------


def test_directory_capture_path_exits_2(tmp_path, capsys) -> None:
    assert cfa.main([str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert tmp_path.name in err
    assert str(tmp_path.parent) not in err, "basename only - no account path"


def test_unreadable_capture_path_exits_2(tmp_path, capsys, monkeypatch) -> None:
    log = tmp_path / "capture.log"
    log.write_bytes(b"START ts=2026-09-15T22:29:00.000000Z\n")
    real = Path.read_text

    def _deny(self, *args, **kwargs):
        if self == log:
            raise PermissionError(13, "denied")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", _deny)
    assert cfa.main([str(log)]) == 2
    err = capsys.readouterr().err
    assert "capture.log" in err and "PermissionError" in err
