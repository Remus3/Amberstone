# arch: mc/auth.py second true-audit pass regression pins (s144 cycle 703) | section=tests | frozen=no
"""mc/auth.py - second true-audit pass (s144 cycle 703, S144-T-2820..2821).

Findings this file pins:

  S144-T-2820  A token file that EXISTS but cannot be read (a directory at
               the path, a permission error, a sharing violation) was a
               SILENT 503: ``except OSError: return None`` treated it exactly
               like "no file", so the control plane refused every POST and
               logs/ said nothing. It now warns (rate-limited, once a minute)
               naming the source and the problem; a MISSING file stays silent.
  S144-T-2821  The token file was read WHOLE on every POST
               (``read_text``): a stray multi-GB file at the path made each
               request read all of it, and a MemoryError escaped ``check``,
               whose contract is "never raises". The read is now bounded to
               ``_MAX_TOKEN_FILE_BYTES`` + 1; a larger file is unusable (503,
               one warning).

Considered and NOT changed: the case-sensitive "Bearer " scheme match. RFC
9110 11.1 makes the scheme case-insensitive, but the gate is fail-closed,
RC's own clients send "Bearer ", and
tests/test_mission_control_server.py::test_auth_missing_and_malformed_header_is_401
pins "bearer <token>" as a 401 on purpose. Stricter is not a weakness here.
"""
from __future__ import annotations

import io
import logging
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mc import auth  # noqa: E402

TOKEN = "synthetic-mc-token-0123456789abcdef"  # rc-credential-scan: allow-fixture
UNAUTH = {"ok": False, "error": "unauthorized"}
UNCONF = {"ok": False, "error": "auth not configured"}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.delenv("RC_MC_TOKEN", raising=False)
    monkeypatch.setattr(auth, "TOKEN_FILE", tmp_path / "absent.txt")
    auth._reset_warnings()
    yield
    auth._reset_warnings()


def _file(tmp_path, monkeypatch, data: bytes) -> Path:
    tf = tmp_path / "mission_control_token.txt"
    tf.write_bytes(data)
    monkeypatch.setattr(auth, "TOKEN_FILE", tf)
    return tf


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == "rc.mc.auth" and r.levelno == logging.WARNING]


class _FakePath:
    """A TOKEN_FILE stand-in whose open() is scripted."""

    def __init__(self, opener):
        self._opener = opener

    def open(self, mode="r", *args, **kwargs):
        assert mode == "rb", mode
        return self._opener()


# ------------------------------------------------ S144-T-2820 unreadable file

def test_a_directory_at_the_token_path_is_503_with_a_warning(
        tmp_path, monkeypatch, caplog):
    d = tmp_path / "mission_control_token.txt"
    d.mkdir()
    monkeypatch.setattr(auth, "TOKEN_FILE", d)
    caplog.set_level(logging.WARNING, logger="rc.mc.auth")
    assert auth.resolve_token() is None
    assert auth.check("Bearer " + TOKEN) == (False, 503, UNCONF)
    recs = _warnings(caplog)
    assert len(recs) == 1
    msg = recs[0].getMessage()
    assert "config file" in msg and "cannot be read" in msg


@pytest.mark.parametrize("exc", [
    PermissionError(13, "Permission denied"),
    OSError(32, "sharing violation"),
])
def test_an_unreadable_token_file_is_503_with_a_warning(
        monkeypatch, caplog, exc):
    def boom():
        raise exc
    monkeypatch.setattr(auth, "TOKEN_FILE", _FakePath(boom))
    caplog.set_level(logging.WARNING, logger="rc.mc.auth")
    assert auth.check("Bearer " + TOKEN) == (False, 503, UNCONF)
    recs = _warnings(caplog)
    assert len(recs) == 1
    msg = recs[0].getMessage()
    assert "cannot be read" in msg
    # The exception text is not echoed (it can carry the machine path).
    assert "denied" not in msg and "sharing" not in msg


def test_a_missing_token_file_stays_silent(monkeypatch, caplog):
    def missing():
        raise FileNotFoundError(2, "No such file")
    monkeypatch.setattr(auth, "TOKEN_FILE", _FakePath(missing))
    caplog.set_level(logging.WARNING, logger="rc.mc.auth")
    assert auth.check("Bearer " + TOKEN) == (False, 503, UNCONF)
    assert _warnings(caplog) == []


def test_the_unreadable_warning_is_rate_limited(tmp_path, monkeypatch, caplog):
    d = tmp_path / "mission_control_token.txt"
    d.mkdir()
    monkeypatch.setattr(auth, "TOKEN_FILE", d)
    caplog.set_level(logging.WARNING, logger="rc.mc.auth")
    for _ in range(5):
        auth.check("Bearer x")
    assert len(_warnings(caplog)) == 1


# ------------------------------------------------ S144-T-2821 bounded read

def test_the_token_file_read_is_bounded(monkeypatch):
    sizes: list = []

    class _Spy(io.BytesIO):
        def read(self, size=-1):
            sizes.append(size)
            return super().read(size)

    big = TOKEN.encode() + b"\n" + b"x" * (auth._MAX_TOKEN_FILE_BYTES * 4)
    monkeypatch.setattr(auth, "TOKEN_FILE", _FakePath(lambda: _Spy(big)))
    auth.resolve_token()
    assert sizes, "the reader never called read()"
    for size in sizes:
        assert size is not None and 0 < size <= auth._MAX_TOKEN_FILE_BYTES + 1


def test_an_oversized_token_file_is_503_with_a_warning(
        tmp_path, monkeypatch, caplog):
    data = TOKEN.encode() + b"\n" + b"x" * auth._MAX_TOKEN_FILE_BYTES
    _file(tmp_path, monkeypatch, data)
    caplog.set_level(logging.WARNING, logger="rc.mc.auth")
    assert auth.resolve_token() is None
    assert auth.check("Bearer " + TOKEN) == (False, 503, UNCONF)
    recs = _warnings(caplog)
    assert len(recs) == 1
    msg = recs[0].getMessage()
    assert "config file" in msg and "larger than" in msg
    assert TOKEN not in msg


def test_a_file_exactly_at_the_cap_still_resolves(tmp_path, monkeypatch):
    head = TOKEN.encode() + b"\n"
    pad = b"y" * (auth._MAX_TOKEN_FILE_BYTES - len(head))
    _file(tmp_path, monkeypatch, head + pad)
    assert auth.resolve_token() == TOKEN


def test_check_never_raises_when_the_read_raises_memoryerror(monkeypatch):
    class _Huge(io.BytesIO):
        def read(self, size=-1):
            if size is None or size < 0:
                raise MemoryError
            return super().read(size)

    monkeypatch.setattr(
        auth, "TOKEN_FILE",
        _FakePath(lambda: _Huge(TOKEN.encode() + b"\n")))
    assert auth.check("Bearer " + TOKEN) == (True, 200, {})
