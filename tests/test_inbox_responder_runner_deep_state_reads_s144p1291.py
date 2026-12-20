"""S144-P-1291: the inbox responder runner's state readers survive a too-deep record.

tools/inbox_responder_runner.py (the DISARMED runner) parses its own state
records and logs with `json.loads` and caught only ValueError (plus OSError
around the read). A record nested past the recursion limit makes `json.loads`
raise RecursionError, which is a RuntimeError and not a ValueError, so it
escaped every one of these readers and failed the whole tick or report:

- attempts_of: the spawn-attempt record. Unreadable reads as {}.
- held_notes_of: the refusal hold record. Unreadable reads as None (FAIL
  CLOSED: no spawn, no bounce, no answer).
- bounces_of: the bounce allowance record. Unreadable reads as None (FAIL
  CLOSED: the bounce is suppressed).
- _drop_fleet_skips: the best-effort skipped-note record. Unreadable reads as
  {}, and the kit's name verdict still filters the names.
- _delivery_entries: the delivery ledger behind the hop budget. An unreadable
  line reads as None, so budget_consumed is None (FAIL CLOSED).
- _row_of: one archived ledger row. Unreadable reads as None.
- trial_rows and _jsonl: jsonl readers that skip an unreadable line.
- child_session_of: the spawned CLI's JSON result. Unreadable reads as None
  (the conservative "a child ran, session unknown" answer).
- hook_log_violations: an appended hook-log line that cannot be parsed is a
  "non-record line" problem.
- dry_cycle_report: the CLI's JSON result reads as {} when unparseable.

Each reader now treats RecursionError the way it already treated ValueError.
Every answer is that reader's existing "unreadable" answer, so no fail-closed
answer is relaxed; the controls below pin the plain-record path unchanged.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import tools.inbox_responder_runner as runner  # noqa: E402

_DEEP = b"[" * 200000 + b"]" * 200000
_DEEP_TEXT = _DEEP.decode("ascii")


def _put(path: Path, blob: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    return path


def test_deep_blob_really_raises_recursion_error():
    # Positive control: without it every test below could pass vacuously.
    with pytest.raises(RecursionError):
        json.loads(_DEEP)


# --- attempts_of -----------------------------------------------------------


def test_attempts_of_deep_record_reads_empty(tmp_path):
    _put(runner.attempts_path(tmp_path), _DEEP)
    assert runner.attempts_of(tmp_path) == {}


def test_attempts_of_plain_record_control(tmp_path):
    _put(runner.attempts_path(tmp_path), json.dumps({"abc": 2}).encode("ascii"))
    assert runner.attempts_of(tmp_path) == {"abc": 2}


# --- held_notes_of (fail closed) ---------------------------------------------


def test_held_notes_of_deep_record_fails_closed(tmp_path):
    _put(runner.held_notes_path(tmp_path), _DEEP)
    assert runner.held_notes_of(tmp_path) is None


def test_held_notes_deep_record_refuses_a_new_hold(tmp_path):
    _put(runner.held_notes_path(tmp_path), _DEEP)
    assert runner._record_held_note(tmp_path, "abc", {"reason": "x"}) is False
    # The tampered record is left in place, not overwritten with a fresh one.
    assert runner.held_notes_path(tmp_path).read_bytes() == _DEEP


def test_held_notes_of_plain_record_control(tmp_path):
    _put(runner.held_notes_path(tmp_path), json.dumps({"abc": {"r": 1}}).encode("ascii"))
    assert runner.held_notes_of(tmp_path) == {"abc": {"r": 1}}


# --- bounces_of (fail closed) ------------------------------------------------


def test_bounces_of_deep_record_fails_closed(tmp_path):
    _put(runner.bounces_path(tmp_path), _DEEP)
    assert runner.bounces_of(tmp_path) is None


def test_bounces_of_plain_record_control(tmp_path):
    _put(runner.bounces_path(tmp_path), json.dumps({"a:b": {"n": 1}}).encode("ascii"))
    assert runner.bounces_of(tmp_path) == {"a:b": {"n": 1}}


# --- _drop_fleet_skips -------------------------------------------------------


def test_drop_fleet_skips_deep_seen_record_still_filters(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "fleet_skip_reason",
                        lambda name: "terminal" if name == "skip-me.md" else None)
    _put(runner.skipped_path(tmp_path), _DEEP)
    kept = runner._drop_fleet_skips(tmp_path, ["keep.md", "skip-me.md"], "2026-12-17T12:00:00")
    assert kept == ["keep.md"]
    # Read as {}, so the fresh verdict is recorded (the existing ValueError path).
    data = json.loads(runner.skipped_path(tmp_path).read_text(encoding="utf-8"))
    assert data[runner.note_sha12("skip-me.md")]["reason"] == "terminal"


# --- _delivery_entries / budget_consumed (fail closed) -----------------------


def test_delivery_entries_deep_line_fails_closed(tmp_path):
    good = json.dumps({"agreement_id": "A1", "status": "delivered"}).encode("ascii")
    _put(runner.deliveries_path(tmp_path), good + b"\n" + _DEEP + b"\n")
    assert runner._delivery_entries(tmp_path) is None
    assert runner.budget_consumed(tmp_path, "A1") is None


def test_delivery_entries_plain_ledger_control(tmp_path):
    good = json.dumps({"agreement_id": "A1", "status": "delivered"}).encode("ascii")
    _put(runner.deliveries_path(tmp_path), good + b"\n")
    assert runner._delivery_entries(tmp_path) == [{"agreement_id": "A1", "status": "delivered"}]


# --- _row_of / _archive_stamp ------------------------------------------------


def test_row_of_deep_line_reads_none():
    assert runner._row_of(_DEEP_TEXT) is None
    assert runner._archive_stamp(_DEEP_TEXT) == "unknown"


def test_row_of_plain_line_control():
    assert runner._row_of('{"ts": "2026-12-17T12:00:00"}') == {"ts": "2026-12-17T12:00:00"}


# --- trial_rows / _jsonl skip the line ---------------------------------------


def test_trial_rows_skips_deep_line(tmp_path):
    good = {"agreement_id": "A1", "grammar": "ok"}
    path = _put(tmp_path / "metrics.jsonl",
                _DEEP + b"\n" + json.dumps(good).encode("ascii") + b"\n")
    assert runner.trial_rows(path, "A1") == [good]


def test_jsonl_skips_deep_line(tmp_path):
    path = _put(tmp_path / "rows.jsonl", _DEEP + b"\n" + b'{"k": 1}\n')
    assert runner._jsonl(path) == [{"k": 1}]


# --- child_session_of (conservative None) ------------------------------------


def _recorder(stdout: bytes):
    return SimpleNamespace(result=SimpleNamespace(stdout=stdout), request=None)


def test_child_session_of_deep_result_is_unknown():
    assert runner.child_session_of(_recorder(_DEEP)) is None


def test_child_session_of_plain_result_control():
    rec = _recorder(json.dumps({"session_id": "s-1"}).encode("ascii"))
    assert runner.child_session_of(rec) == frozenset({"s-1"})


# --- hook_log_violations -----------------------------------------------------


def test_hook_log_violations_deep_line_is_a_non_record_problem():
    problems = runner.hook_log_violations(b"", _DEEP + b"\n", [], frozenset())
    assert len(problems) == 1
    assert problems[0].startswith("non-record line ")


# --- dry_cycle_report --------------------------------------------------------


class _Stop(Exception):
    pass


def test_dry_cycle_report_deep_cli_result_parses_as_empty(monkeypatch):
    seen = {}

    def _capture(rep, result, config, world, recorder, parsed, *rest):
        seen["parsed"] = parsed
        raise _Stop

    monkeypatch.setattr(runner, "_cli_version", lambda *a, **k: "v")
    monkeypatch.setattr(runner, "_origin_main_sha12", lambda *a, **k: "0" * 12)
    monkeypatch.setattr(runner, "_dry_facts", _capture)
    result = SimpleNamespace(cycle_id="c1", sender="X", m5=None)
    with pytest.raises(_Stop):
        runner.dry_cycle_report(
            result=result, config=None, world={"participants": {}},
            recorder=_recorder(_DEEP), live_root=None, live_participants={},
            live_before={}, repo_root=None, log_root=None, proc_runner=None)
    assert seen["parsed"] == {}
