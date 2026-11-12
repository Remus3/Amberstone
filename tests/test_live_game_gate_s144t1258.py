"""S144-T-1258..1261: core/live_game_gate.py hardening (lane 8 true-audit).

The B4 (RM-189) gate has two readers of ONE file, ops/runtime/health.json:

  * the served /api/state envelope reads it through dashboard._context
    .read_json (decodes utf-8-sig, RM-1962) and asks ``is_live_game``;
  * ``live_game_now`` (voice coach, TFT engine recommend) reads it itself.

The module exists so the two never disagree ("a second private copy is
exactly how a fix stops reaching its consumers"). These tests pin:

  T-1258  a BOM-prefixed health.json saying a game is live is LIVE for
          live_game_now too (it used to read as "no game", so voice spoke
          and the TFT engine advised in-game while the envelope suppressed);
  T-1259  a transient PermissionError (the measured WinError 5 window while
          the health writer os.replace()s the file) is retried, bounded, so
          one unlucky read does not open the gate; a missing file is not
          retried;
  T-1260  a failed read is LOGGED at WARNING once per failure kind (it was
          DEBUG only - the gate failed open with nothing in the log), and
          not once per call;
  T-1261  the served-envelope flag tuple in dashboard._state_builder stays
          the same tuple as LIVE_GAME_FLAGS (sibling of the existing
          updater parity test).

Flag truthiness is deliberately NOT tightened to ``is True``: the served
envelope's mode resolver (_state_builder resolve_mode_key) and the client
read the same flags by truthiness, so a stricter gate would call a game
"not live" that the resolver routes as live - coaching served in-game.
``test_flag_truthiness_matches_the_resolver`` pins that choice.
"""
from __future__ import annotations

import json
import logging

import pytest

from core import live_game_gate
from dashboard import _context


@pytest.fixture(autouse=True)
def _reset_failure_state(monkeypatch):
    monkeypatch.setattr(live_game_gate, "_last_failure", None)
    monkeypatch.setattr(live_game_gate, "_sleep", lambda _s: None)


def _health_file(tmp_path, monkeypatch, raw: bytes):
    p = tmp_path / "ops" / "runtime" / "health.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(raw)
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", p)
    monkeypatch.setattr(_context, "APP_DIR", tmp_path)
    return p


def _served_view_is_live() -> bool:
    """What the served envelope's gate answers for the same file."""
    return live_game_gate.is_live_game(_context.read_json("ops/runtime/health.json"))


# --- T-1258: one decode policy for both readers ---------------------------

def test_bom_prefixed_live_health_reads_live(tmp_path, monkeypatch):
    _health_file(tmp_path, monkeypatch,
                 b"\xef\xbb\xbf" + json.dumps({"has_game": True}).encode())
    assert _served_view_is_live() is True
    assert live_game_gate.live_game_now() is True


_BODIES = [
    b'{"has_game": true}',
    b'{"has_game": false, "tft_mode": true}',
    b'{"mode": "client"}',
    b"\xef\xbb\xbf" + b'{"arena_mode": true}',
    b"\xef\xbb\xbf" + b'{"has_game": false}',
    b'{"has_game": "false"}',
    b'{"brawl_mode": 1}',
    b"[true]",
    b"null",
    b"",
    b"   ",
    b"\xef\xbb\xbf",
    b"{not json",
    b"\xff\xfe{}",
    b"[" * 200000 + b"]" * 200000,
]


@pytest.mark.parametrize("raw", _BODIES, ids=range(len(_BODIES)))
def test_live_game_now_agrees_with_the_served_envelope(tmp_path, monkeypatch, raw):
    _health_file(tmp_path, monkeypatch, raw)
    assert live_game_gate.live_game_now() is _served_view_is_live()


def test_flag_truthiness_matches_the_resolver():
    # A truthy non-bool flag is live, exactly as the resolver reads it.
    assert live_game_gate.is_live_game({"has_game": "false"}) is True
    assert live_game_gate.is_live_game({"tft_mode": 0, "has_game": None}) is False
    assert live_game_gate.is_live_game({"has_game": True}, preflip_active=True) is False
    assert live_game_gate.is_live_game(["has_game"]) is False
    assert live_game_gate.is_live_game(None) is False


# --- T-1259: bounded retry on the replace window --------------------------

class _FlakyPath:
    """Stands in for HEALTH_PATH; fails ``fails`` reads with ``exc`` first."""

    def __init__(self, body: bytes, fails: int, exc: type[OSError]):
        self.body = body
        self.fails = fails
        self.exc = exc
        self.calls = 0

    def read_bytes(self) -> bytes:
        self.calls += 1
        if self.calls <= self.fails:
            raise self.exc(5, "Access is denied")
        return self.body


def test_transient_permission_error_is_retried(monkeypatch):
    fake = _FlakyPath(b'{"has_game": true}', fails=1, exc=PermissionError)
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", fake)
    assert live_game_gate.live_game_now() is True
    assert fake.calls == 2


def test_permission_error_retry_is_bounded(monkeypatch):
    sleeps = []
    monkeypatch.setattr(live_game_gate, "_sleep", sleeps.append)
    fake = _FlakyPath(b'{"has_game": true}', fails=10 ** 6, exc=PermissionError)
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", fake)
    assert live_game_gate.live_game_now() is False
    assert fake.calls == len(live_game_gate._RETRY_SLEEPS_S) + 1
    assert sum(sleeps) <= 0.1


def test_missing_file_is_not_retried(monkeypatch):
    fake = _FlakyPath(b"{}", fails=10 ** 6, exc=FileNotFoundError)
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", fake)
    assert live_game_gate.live_game_now() is False
    assert fake.calls == 1


# --- T-1260: a failed read is visible, once per failure kind --------------

def _gate_warnings(caplog):
    return [r for r in caplog.records
            if r.name == "rc.live_game_gate" and r.levelno >= logging.WARNING]


def test_failed_read_warns_once_per_failure_kind(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.live_game_gate")
    p = _health_file(tmp_path, monkeypatch, b"{not json")
    for _ in range(5):
        assert live_game_gate.live_game_now() is False
    assert len(_gate_warnings(caplog)) == 1

    # Recovery clears the latch, so the SAME failure kind is reported again.
    p.write_bytes(b'{"has_game": false}')
    assert live_game_gate.live_game_now() is False
    p.write_bytes(b"{not json")
    assert live_game_gate.live_game_now() is False
    assert live_game_gate.live_game_now() is False
    warns = _gate_warnings(caplog)
    assert len(warns) == 2
    assert "JSONDecodeError" in warns[-1].getMessage()

    p.unlink()
    assert live_game_gate.live_game_now() is False
    warns = _gate_warnings(caplog)
    assert len(warns) == 3
    assert "FileNotFoundError" in warns[-1].getMessage()


def test_failure_kind_change_warns_again(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger="rc.live_game_gate")
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH",
                        _FlakyPath(b"", fails=10 ** 6, exc=FileNotFoundError))
    live_game_gate.live_game_now()
    monkeypatch.setattr(live_game_gate, "HEALTH_PATH",
                        _FlakyPath(b"", fails=10 ** 6, exc=PermissionError))
    live_game_gate.live_game_now()
    assert len(_gate_warnings(caplog)) == 2


def test_never_raises_on_an_unexpected_error(monkeypatch):
    class _Boom:
        def read_bytes(self):
            raise RuntimeError("unexpected")

    monkeypatch.setattr(live_game_gate, "HEALTH_PATH", _Boom())
    assert live_game_gate.live_game_now() is False


# --- T-1261: the served envelope's flag tuple is the gate's ---------------

def test_state_builder_flags_match_the_gate():
    from dashboard import _state_builder
    assert _state_builder._LIVE_HEALTH_FLAGS == live_game_gate.LIVE_GAME_FLAGS
