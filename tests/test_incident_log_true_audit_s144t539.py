"""Lane 8 true-audit (s144 cycle 539): ops/rc_incident_log.py.

The supervisor's IncidentLog is the only writer of
ops/runtime/incident_log.jsonl; core/metrics_cache.py tail-reads it from
the RC process and the self-monitor builds incident_summary.json from it.
Each test below is red on the pre-audit module (S144-T-2116..2121):

- S144-T-2116: a crash leaves a run of NUL bytes at the end of the file
  (the file grew before the data landed). Measured in the live log: 1 of 5
  lines was 600+ NULs followed by a real entry. Every reader dropped that
  entry, and the purge kept the line forever as "malformed".
- S144-T-2117: a file whose last line has no newline (a torn append) made
  the next append land on the same line, so a good entry turned malformed.
- S144-T-2118: one byte that is not UTF-8 made read_text raise, and the
  catch-all turned that into "no purge, ever" and a 0-entry 24 h summary.
- S144-T-2119: an append failure was dropped with no trace: a lone
  surrogate in `detail` (UnicodeEncodeError), a `trigger` json cannot
  encode (TypeError), and an OSError all returned silently; a bad
  `duration_ms` raised out of record(); `trigger` had no length cap.
- S144-T-2120: record() read run_id outside the lock and session_id inside
  it, so a concurrent set_process_identity could pair one identity's run_id
  with the other identity's session_id.
- S144-T-2121: retention_days / max_bytes of NaN, inf, a bool or a float
  passed the "> 0" guard (NaN max_bytes rewrote the whole file on every
  append, NaN retention_days made every purge raise inside a catch-all).
"""
from __future__ import annotations

import json
import logging
import math
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT))

import ops.rc_incident_log as incident_mod  # noqa: E402
from ops.rc_incident_log import IncidentLog  # noqa: E402


def _row(ts: datetime, what: str) -> bytes:
    return json.dumps({"ts": ts.isoformat(), "trigger": what}).encode("ascii")


def _lines(path: Path) -> list[bytes]:
    return [ln for ln in path.read_bytes().split(b"\n") if ln]


def _triggers(path: Path) -> list[str]:
    return [json.loads(ln)["trigger"] for ln in _lines(path)]


# -- S144-T-2116: NUL padding left by a crash ---------------------------------

def test_a_nul_padded_entry_is_recovered_and_aged_out(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(
        b"\x00" * 600 + _row(now - timedelta(days=30), "stale_behind_nuls")
        + b"\n" + _row(now, "fresh") + b"\n")
    IncidentLog(runtime_dir=tmp_path, retention_days=7)
    assert _triggers(path) == ["fresh"], "the stale entry behind the NULs survived"


def test_a_nul_padded_fresh_entry_is_rewritten_clean(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(
        _row(now - timedelta(days=30), "stale") + b"\n"
        + b"\x00" * 64 + _row(now, "fresh_behind_nuls") + b"\n")
    IncidentLog(runtime_dir=tmp_path, retention_days=7)
    assert path.read_bytes() == _row(now, "fresh_behind_nuls") + b"\n"


def test_a_nul_only_tail_is_repaired_even_with_nothing_stale(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(_row(now, "fresh") + b"\n" + b"\x00" * 32)
    IncidentLog(runtime_dir=tmp_path, retention_days=7)
    assert path.read_bytes() == _row(now, "fresh") + b"\n"


def test_the_summary_counts_a_nul_padded_entry(tmp_path):
    now = datetime.now(timezone.utc)
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.log_file.write_bytes(b"\x00" * 40 + _row(now, "padded") + b"\n")
    log.write_summary()
    summary = json.loads(log.summary_file.read_bytes())
    assert summary["last_24h_count"] == 1


# -- S144-T-2117: torn last line ------------------------------------------------

def test_an_append_after_a_torn_tail_starts_its_own_line(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.log_file.write_bytes(b'{"ts": "2026-')  # torn: no closing brace, no LF
    log.record("INFO", "app", "after_the_tear")
    lines = _lines(log.log_file)
    assert lines[0] == b'{"ts": "2026-'
    assert json.loads(lines[1])["trigger"] == "after_the_tear"
    assert log.log_file.read_bytes().endswith(b"\n")


def test_an_append_to_a_clean_file_adds_no_blank_line(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.record("INFO", "app", "one")
    log.record("INFO", "app", "two")
    raw = log.log_file.read_bytes()
    assert b"\n\n" not in raw and not raw.startswith(b"\n")
    assert _triggers(log.log_file) == ["one", "two"]


# -- S144-T-2118: a byte that is not UTF-8 -------------------------------------

def test_one_undecodable_byte_does_not_disable_the_purge(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(
        _row(now - timedelta(days=30), "stale") + b"\n"
        + b"\xff\xfe broken\n" + _row(now, "fresh") + b"\n")
    IncidentLog(runtime_dir=tmp_path, retention_days=7)
    # The malformed line is kept byte-identical (the existing policy); the
    # stale row is gone.
    assert path.read_bytes() == b"\xff\xfe broken\n" + _row(now, "fresh") + b"\n"


def test_one_undecodable_byte_does_not_blank_the_summary(tmp_path):
    now = datetime.now(timezone.utc)
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.log_file.write_bytes(
        b"\xff\n" + _row(now, "a") + b"\n" + _row(now, "b") + b"\n")
    log.write_summary()
    summary = json.loads(log.summary_file.read_bytes())
    assert summary["last_24h_count"] == 2


def test_non_object_and_non_string_ts_lines_are_kept_not_crashed(tmp_path):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(
        b"[1, 2]\n" + b'{"ts": 5}\n' + _row(now - timedelta(days=30), "stale")
        + b"\n" + b"[" * 100_000 + b"\n")
    IncidentLog(runtime_dir=tmp_path, retention_days=7)
    assert path.read_bytes() == b"[1, 2]\n" + b'{"ts": 5}\n' + b"[" * 100_000 + b"\n"


def test_the_summary_skips_non_object_and_non_string_ts_lines(tmp_path):
    now = datetime.now(timezone.utc)
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.log_file.write_bytes(
        b'{"ts": 5}\n[1]\n"x"\n' + b"[" * 100_000 + b"\n" + _row(now, "ok") + b"\n")
    log.write_summary()
    summary = json.loads(log.summary_file.read_bytes())
    assert summary["last_24h_count"] == 1


# -- S144-T-2119: append failures and entry shape -------------------------------

def test_a_lone_surrogate_in_detail_is_written_not_dropped(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.record("WARN", "app", "ocr", detail="bad \ud800 text")
    lines = _lines(log.log_file)
    assert len(lines) == 1, "the entry was dropped"
    assert json.loads(lines[0])["detail"] == "bad \ud800 text"
    lines[0].decode("ascii")  # the file stays 7-bit


def test_non_ascii_detail_round_trips(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.record("WARN", "app", "ocr", detail="Kai'Sa \u00e9")
    assert json.loads(_lines(log.log_file)[0])["detail"] == "Kai'Sa \u00e9"


def test_a_non_string_trigger_is_written_as_text(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    entry = log.record("INFO", "app", Path("x") / "y")
    assert isinstance(entry["trigger"], str)
    assert _triggers(log.log_file) == [entry["trigger"]]


def test_trigger_is_length_capped(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    entry = log.record("INFO", "app", "t" * 10_000)
    assert entry["trigger"] == "t" * incident_mod.TRIGGER_MAX_CHARS
    assert incident_mod.TRIGGER_MAX_CHARS == 200


@pytest.mark.parametrize("bad", [None, "soon", float("nan"), float("inf")])
def test_a_bad_duration_is_recorded_as_minus_one(tmp_path, bad):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    entry = log.record("INFO", "app", "x", duration_ms=bad)
    assert entry["duration_ms"] == -1
    assert json.loads(_lines(log.log_file)[0])["duration_ms"] == -1


def test_a_good_duration_is_kept(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    assert log.record("INFO", "app", "x", duration_ms=12.9)["duration_ms"] == 12


def test_a_failed_append_is_logged_and_never_raises(tmp_path, monkeypatch, caplog):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    real_open = Path.open

    def refuse(self, *args, **kwargs):
        if self == log.log_file:
            raise PermissionError("held by a reader")
        return real_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse)
    with caplog.at_level(logging.WARNING, logger="ops.rc_incident_log"):
        entry = log.record("ERROR", "app", "lost")
    assert entry["trigger"] == "lost"
    assert any("incident log append failed" in r.getMessage() for r in caplog.records)


def test_a_failed_purge_rewrite_is_logged(tmp_path, monkeypatch, caplog):
    now = datetime.now(timezone.utc)
    path = tmp_path / "incident_log.jsonl"
    path.write_bytes(_row(now - timedelta(days=30), "stale") + b"\n")

    def boom(p, data):
        raise PermissionError("held by a reader")

    monkeypatch.setattr(incident_mod, "atomic_write_bytes", boom)
    with caplog.at_level(logging.WARNING, logger="ops.rc_incident_log"):
        log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
        assert log.purge_old() == 0, "a failed rewrite reported rows as removed"
    assert any("incident log purge failed" in r.getMessage() for r in caplog.records)
    assert _triggers(path) == ["stale"]


# -- S144-T-2120: one identity per entry ----------------------------------------

def test_record_never_pairs_two_identities(tmp_path, monkeypatch):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.set_process_identity("run-old", "sess-old")
    real_utc = incident_mod._utc
    fired = []

    def utc_with_a_concurrent_identity_change():
        if not fired:
            fired.append(1)
            log.set_process_identity("run-new", "sess-new")
        return real_utc()

    monkeypatch.setattr(incident_mod, "_utc", utc_with_a_concurrent_identity_change)
    entry = log.record("INFO", "app", "x")
    assert (entry["run_id"], entry["session_id"]) in {
        ("run-old", "sess-old"), ("run-new", "sess-new")}


def test_a_per_call_run_id_still_wins(tmp_path):
    log = IncidentLog(runtime_dir=tmp_path, retention_days=7)
    log.set_process_identity("run-ctx", "sess")
    entry = log.record("INFO", "app", "x", run_id="run-call")
    assert entry["run_id"] == "run-call" and entry["session_id"] == "sess"


# -- S144-T-2121: the constructor guards ---------------------------------------

@pytest.mark.parametrize("name", ["retention_days", "max_bytes"])
@pytest.mark.parametrize("bad", [math.nan, math.inf, 7.0, "7"])
def test_a_non_int_knob_is_rejected_before_any_side_effect(tmp_path, name, bad):
    runtime = tmp_path / "runtime"
    with pytest.raises(TypeError, match=name):
        IncidentLog(runtime_dir=runtime, **{name: bad})
    assert not runtime.exists()


@pytest.mark.parametrize("name", ["retention_days", "max_bytes"])
def test_a_bool_knob_is_rejected(tmp_path, name):
    with pytest.raises(TypeError, match=name):
        IncidentLog(runtime_dir=tmp_path / "runtime", **{name: True})
