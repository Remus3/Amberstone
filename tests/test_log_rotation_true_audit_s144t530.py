"""Lane 8 true audit of core/log_rotation.py (s144 cycle 530).

S144-T-2070: the cap validator admitted NaN, inf, bools and floats. A NaN cap
made rotate_if_oversize rotate on every call (size < nan is False), and a NaN
or inf cap gave a "size-bounded" handler that never rolls over - the unbounded
log RM-718 (a) exists to stop.

S144-T-2071: the backup-count validator admitted a float, NaN, inf or a bool.
try_rotate then staged the live log aside and raised TypeError from range()
- not an OSError, so nothing rolled back: the base log vanished into a
per-writer scratch name and the exception escaped into the writer. A bool
named the oldest slot `<name>.True`.

S144-T-2072: SafeRotatingFileHandler constructed directly (tools/lcu_agent.py
does) skipped validation. backupCount=0 built a handler whose every rollover
raised ValueError through emit(), dropping the triggering record once per
retry window and never bounding the file; the stdlib defaults (maxBytes=0,
backupCount=0) built a handler that never rotates.

S144-T-2073: the refusal note was written in the handler's own encoding. A
log name or error text that encoding cannot hold raised out of doRollover, so
the record that triggered the rollover was dropped through handleError - the
module promises a refused rotation loses no record.
"""
from __future__ import annotations

import logging

import pytest

from core import log_rotation as lr

BAD_CAPS = [float("nan"), float("inf"), float("-inf"), True, False, 1.5,
            "100", None]
BAD_BACKUPS = [float("nan"), float("inf"), 2.5, True, False, "2", None]


def _log(tmp_path, size=300, name="app.log"):
    p = tmp_path / name
    p.write_bytes(b"x" * size)
    return p


def _names(tmp_path):
    return sorted(p.name for p in tmp_path.iterdir())


# -- S144-T-2070 ------------------------------------------------------------

@pytest.mark.parametrize("cap", BAD_CAPS, ids=repr)
def test_rotate_if_oversize_refuses_a_junk_cap_and_touches_nothing(tmp_path, cap):
    log = _log(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        lr.rotate_if_oversize(log, max_bytes=cap, backup_count=2)
    assert _names(tmp_path) == ["app.log"]
    assert log.read_bytes() == b"x" * 300


@pytest.mark.parametrize("cap", BAD_CAPS, ids=repr)
def test_rotating_file_handler_refuses_a_junk_cap(tmp_path, cap):
    log = tmp_path / "h.log"
    handler = None
    try:
        with pytest.raises((TypeError, ValueError)):
            handler = lr.rotating_file_handler(log, max_bytes=cap, backup_count=2)
    finally:
        if handler is not None:
            handler.close()


def test_a_whole_int_cap_still_rotates(tmp_path):
    log = _log(tmp_path)
    assert lr.rotate_if_oversize(log, max_bytes=100, backup_count=2) is True
    assert _names(tmp_path) == ["app.log.1"]


def test_junk_cap_error_kinds(tmp_path):
    log = _log(tmp_path)
    with pytest.raises(TypeError):
        lr.rotate_if_oversize(log, max_bytes=float("nan"))
    with pytest.raises(TypeError):
        lr.rotate_if_oversize(log, max_bytes=True)
    with pytest.raises(ValueError):
        lr.rotate_if_oversize(log, max_bytes=0)


# -- S144-T-2071 ------------------------------------------------------------

@pytest.mark.parametrize("count", BAD_BACKUPS, ids=repr)
def test_try_rotate_refuses_a_junk_backup_count_before_touching_disk(tmp_path, count):
    log = _log(tmp_path)
    (tmp_path / "app.log.1").write_bytes(b"one")
    with pytest.raises((TypeError, ValueError)):
        lr.try_rotate(log, count)
    # The live log is still the live log: nothing was staged aside.
    assert _names(tmp_path) == ["app.log", "app.log.1"]
    assert log.read_bytes() == b"x" * 300
    assert (tmp_path / "app.log.1").read_bytes() == b"one"


@pytest.mark.parametrize("count", BAD_BACKUPS, ids=repr)
def test_rotate_if_oversize_refuses_a_junk_backup_count(tmp_path, count):
    log = _log(tmp_path)
    with pytest.raises((TypeError, ValueError)):
        lr.rotate_if_oversize(log, max_bytes=100, backup_count=count)
    assert _names(tmp_path) == ["app.log"]


def test_a_float_backup_count_is_a_type_error(tmp_path):
    log = _log(tmp_path)
    with pytest.raises(TypeError):
        lr.try_rotate(log, 2.5)
    with pytest.raises(TypeError):
        lr.try_rotate(log, True)
    with pytest.raises(ValueError):
        lr.try_rotate(log, 0)
    assert _names(tmp_path) == ["app.log"]


# -- S144-T-2072 ------------------------------------------------------------

@pytest.mark.parametrize("kwargs", [
    {"maxBytes": 100, "backupCount": 0},
    {"maxBytes": 0, "backupCount": 2},
    {"maxBytes": float("nan"), "backupCount": 2},
    {"maxBytes": 100, "backupCount": 2.5},
    {"maxBytes": 100, "backupCount": True},
], ids=repr)
def test_direct_handler_construction_validates(tmp_path, kwargs):
    log = tmp_path / "d.log"
    handler = None
    try:
        with pytest.raises((TypeError, ValueError)):
            handler = lr.SafeRotatingFileHandler(str(log), encoding="utf-8",
                                                 **kwargs)
    finally:
        if handler is not None:
            handler.close()
    # Refused before the file was opened, so no empty log was created.
    assert not log.exists()


def test_bare_direct_construction_is_size_bounded(tmp_path):
    handler = lr.SafeRotatingFileHandler(str(tmp_path / "b.log"),
                                         encoding="utf-8")
    try:
        assert handler.maxBytes == lr.DEFAULT_MAX_BYTES
        assert handler.backupCount == lr.DEFAULT_BACKUP_COUNT
    finally:
        handler.close()


def test_direct_construction_keeps_the_stdlib_positional_order(tmp_path):
    log = tmp_path / "p.log"
    handler = lr.SafeRotatingFileHandler(str(log), "a", 100, 3, "utf-8", True)
    try:
        assert (handler.maxBytes, handler.backupCount) == (100, 3)
        assert handler.encoding == "utf-8"
        assert handler.delay is True
        assert not log.exists()  # delay=True: not opened yet
    finally:
        handler.close()


def test_direct_handler_rotates_when_valid(tmp_path):
    log = tmp_path / "r.log"
    handler = lr.SafeRotatingFileHandler(str(log), maxBytes=60, backupCount=2,
                                         encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    errors = []
    handler.handleError = errors.append
    try:
        for i in range(6):
            handler.emit(logging.makeLogRecord({"msg": f"row-{i:02d}-" + "y" * 20}))
    finally:
        handler.close()
    assert errors == []
    assert (tmp_path / "r.log.1").exists()


# -- S144-T-2073 ------------------------------------------------------------

def test_refusal_note_is_ascii_whatever_the_name_or_error():
    err = PermissionError(32, "in use \u2013 by \u00e9diteur", "x")
    note = lr.refusal_note("caf\u00e9.log", err)
    assert note.isascii()
    assert note.endswith(" - appending to the oversize file\n")
    assert "caf\\xe9.log" in note
    assert note.count("\n") == 1


def _refusing_handler(tmp_path, monkeypatch, name, encoding):
    log = tmp_path / name
    log.write_text("z" * 80, encoding="utf-8")
    monkeypatch.setattr(
        lr, "try_rotate",
        lambda path, count: PermissionError(32, "in use", str(path)))
    handler = lr.SafeRotatingFileHandler(str(log), maxBytes=50, backupCount=2,
                                         encoding=encoding)
    handler.setFormatter(logging.Formatter("%(message)s"))
    errors = []
    handler.handleError = errors.append
    return log, handler, errors


def test_a_refused_rollover_keeps_the_record_when_the_name_is_not_encodable(
        tmp_path, monkeypatch):
    log, handler, errors = _refusing_handler(
        tmp_path, monkeypatch, "caf\u00e9.log", "ascii")
    try:
        handler.emit(logging.makeLogRecord({"msg": "TRIGGER-RECORD"}))
    finally:
        handler.close()
    assert errors == []
    assert handler.refused_rollovers == 1
    body = log.read_bytes()
    assert b"TRIGGER-RECORD" in body
    assert b"log rotation refused for caf\\xe9.log" in body


def test_a_note_that_cannot_be_written_never_drops_the_record(
        tmp_path, monkeypatch):
    log, handler, errors = _refusing_handler(
        tmp_path, monkeypatch, "plain.log", "ascii")
    monkeypatch.setattr(lr, "refusal_note", lambda path, err: "\u00e9\n")
    try:
        handler.emit(logging.makeLogRecord({"msg": "TRIGGER-RECORD"}))
    finally:
        handler.close()
    assert errors == []
    assert handler.refused_rollovers == 1
    assert handler.last_refusal.startswith("PermissionError")
    assert b"TRIGGER-RECORD" in log.read_bytes()
