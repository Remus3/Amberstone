"""s144 true-audit cycle 636: core/auto_accept_pref.py second pass.

First pass: s144 true-audit cycle 83 (tests/test_auto_accept_pref_hardening_s144t083.py).
Findings pinned here (each test is named for its finding):

F1 (S144-T-2604)  The transient-read memo outlived a DEFINITIVE read. After a
    good read of {"enabled": true}, the file being removed or replaced with
    junk made is_enabled() answer the default (off) - and then the very next
    sharing violation answered the stale True, so the frozen ready-check
    tick accepted a queue while the stored choice was gone. The memo is now
    the value the last definitive read returned (or the last write stored).
F2 (S144-T-2605)  A document with the "enabled" key twice was read
    last-key-wins: {"enabled": false, "enabled": true} meant ON. RC's writer
    never emits a duplicate key, so the document is ambiguous and reads as
    corrupt (the default, off).
F3 (S144-T-2606)  A UTF-8 BOM (Notepad, PowerShell 5.1 Set-Content -Encoding
    UTF8) made a valid {"enabled": true} or {"enabled": false} read as
    corrupt, so a hand-saved choice silently became off. One leading BOM is
    now skipped; everything after it is held to the same strict shape.
F4 (S144-T-2607)  The file was read whole at about 1 Hz during a ready check:
    a huge file was loaded into memory every tick and a MemoryError escaped
    the "never raises" contract. The read is capped (the writer emits under
    20 bytes); a larger file is corrupt.
F5 (S144-T-2608)  A transient read error with no memo logged "using the last
    known value" while it actually used the default.

The live data/auto_accept_pref.json is never touched: every test redirects
_PREF_PATH to tmp_path and a module fixture asserts the live bytes are
unchanged.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from core import auto_accept_pref as pref

_ROOT = Path(__file__).resolve().parent.parent
_LIVE = _ROOT / "data" / "auto_accept_pref.json"


@pytest.fixture(scope="module", autouse=True)
def _live_pref_bytes_untouched():
    before = _LIVE.read_bytes() if _LIVE.exists() else None
    yield
    after = _LIVE.read_bytes() if _LIVE.exists() else None
    assert after == before, "live data/auto_accept_pref.json was modified"


@pytest.fixture(autouse=True)
def pref_file(tmp_path, monkeypatch):
    p = tmp_path / "auto_accept_pref.json"
    monkeypatch.setattr(pref, "_PREF_PATH", p)
    monkeypatch.setattr(pref, "_last_good", None)
    monkeypatch.setattr(pref, "_last_problem", None)
    return p


def _busy(monkeypatch, exc=None):
    """Make every later read fail the way a sharing violation does."""
    err = exc if exc is not None else PermissionError(13, "busy")

    def _read_raw():
        raise err
    monkeypatch.setattr(pref, "_read_raw", _read_raw)


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == "rc.lcu" and r.levelno >= logging.WARNING]


# ------------------------------------------------------------------ F1
def test_f1_removed_file_then_transient_error_stays_off(pref_file, monkeypatch):
    pref_file.write_text(json.dumps({"enabled": True}), encoding="utf-8")
    assert pref.is_enabled() is True
    pref_file.unlink()
    assert pref.is_enabled() is False
    _busy(monkeypatch)
    assert pref.is_enabled() is False


@pytest.mark.parametrize("junk", [b"}{", b'{"enabled": "yes"}', b"\xff\xfe"])
def test_f1_corrupt_file_then_transient_error_stays_off(pref_file, monkeypatch, junk):
    pref.set_enabled(True)
    assert pref.is_enabled() is True
    pref_file.write_bytes(junk)
    assert pref.is_enabled() is False
    _busy(monkeypatch)
    assert pref.is_enabled() is False


def test_f1_a_later_good_read_still_wins_over_the_default(pref_file, monkeypatch):
    pref_file.write_bytes(b"}{")
    assert pref.is_enabled() is False
    pref_file.write_text(json.dumps({"enabled": True}), encoding="utf-8")
    assert pref.is_enabled() is True
    _busy(monkeypatch)
    assert pref.is_enabled() is True


# ------------------------------------------------------------------ F2
@pytest.mark.parametrize("raw", [
    '{"enabled": false, "enabled": true}',
    '{"enabled": true, "enabled": true}',
    '{"enabled": true, "other": {"a": 1, "a": 2}}',
])
def test_f2_duplicate_key_is_corrupt_and_off(pref_file, raw, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.lcu")
    pref_file.write_text(raw, encoding="utf-8")
    assert pref.is_enabled() is False
    assert len(_warnings(caplog)) == 1


def test_f2_extra_distinct_keys_still_read(pref_file):
    pref_file.write_text('{"enabled": true, "note": "x"}', encoding="utf-8")
    assert pref.is_enabled() is True


# ------------------------------------------------------------------ F3
@pytest.mark.parametrize("val", [True, False])
def test_f3_bom_prefixed_choice_is_read(pref_file, val, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.lcu")
    pref_file.write_bytes(b"\xef\xbb\xbf" + json.dumps({"enabled": val}).encode())
    assert pref.is_enabled() is val
    assert _warnings(caplog) == []


def test_f3_only_one_bom_is_skipped(pref_file):
    pref_file.write_bytes(b"\xef\xbb\xbf\xef\xbb\xbf" + b'{"enabled": true}')
    assert pref.is_enabled() is False


def test_f3_bom_then_junk_is_still_corrupt(pref_file):
    pref_file.write_bytes(b'\xef\xbb\xbf{"enabled": "true"}')
    assert pref.is_enabled() is False


# ------------------------------------------------------------------ F4
def test_f4_oversized_file_is_corrupt_and_off(pref_file, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.lcu")
    body = b'{"enabled": true' + b" " * pref._MAX_BYTES + b"}"
    pref_file.write_bytes(body)
    assert len(body) > pref._MAX_BYTES
    assert pref.is_enabled() is False
    assert len(_warnings(caplog)) == 1
    assert "too large" in caplog.text


def test_f4_file_at_the_cap_still_reads(pref_file):
    head = b'{"enabled": true'
    body = head + b" " * (pref._MAX_BYTES - len(head) - 1) + b"}"
    assert len(body) == pref._MAX_BYTES
    pref_file.write_bytes(body)
    assert pref.is_enabled() is True


def test_f4_read_is_bounded(pref_file, monkeypatch):
    """The reader asks the handle for at most _MAX_BYTES + 1 bytes, never all."""
    pref_file.write_text(json.dumps({"enabled": True}), encoding="utf-8")
    asked = []
    real_open = Path.open

    class _Spy:
        def __init__(self, fh):
            self._fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self._fh.close()

        def read(self, n=-1):
            asked.append(n)
            return self._fh.read(n)

    def _open(self, *a, **k):
        return _Spy(real_open(self, *a, **k))

    monkeypatch.setattr(Path, "open", _open)
    assert pref.is_enabled() is True
    assert asked and all(0 <= n <= pref._MAX_BYTES + 1 for n in asked)


def test_f4_cap_is_small():
    assert 64 <= pref._MAX_BYTES <= 64 * 1024


# ------------------------------------------------------------------ F5
def test_f5_transient_error_without_memo_says_default(pref_file, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.lcu")
    _busy(monkeypatch)
    assert pref.is_enabled() is False
    msgs = [r.getMessage() for r in _warnings(caplog)]
    assert len(msgs) == 1
    assert "default" in msgs[0]
    assert "last known" not in msgs[0]


def test_f5_transient_error_with_memo_says_last_known(pref_file, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.lcu")
    pref.set_enabled(True)
    _busy(monkeypatch)
    assert pref.is_enabled() is True
    msgs = [r.getMessage() for r in _warnings(caplog)]
    assert len(msgs) == 1
    assert "last known" in msgs[0]
