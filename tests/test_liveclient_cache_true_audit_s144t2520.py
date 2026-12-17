"""s144 true-audit cycle 612 of core/liveclient_cache.py (S144-T-2520).

`_fetch_once` read the :8889 relay body with an unbounded `r.read()`, twice a
second, for the life of RC. The relay is same-host and token-gated, but
anything that answers on 127.0.0.1:8889 while the vision process is down (a
port squatter, a wedged or buggy relay) could hand the poller a body of any
size, and the whole of it was held in memory and parsed. The read is now
bounded at `_MAX_BODY_BYTES` (one extra byte read to detect overflow); a body
past the cap is refused as failure "parse" (an unreadable body, which does not
count toward the recorder's consecutive transport-failure stop) and warned once
per streak, without echoing any of its content.

Each RED test failed at the pre-fix HEAD; the characterization tests pin the
behaviour that must not move.
"""
from __future__ import annotations

import io
import json
import logging
import time
from typing import Self

import pytest

from core import liveclient_cache as lc

_LOGGER = "rc.liveclient_cache"
_SMALL_CAP = 4096
_MARKER = "SECRETISH_BODY_MARKER"


class _Resp(io.BytesIO):
    """A relay response that records every read size it is asked for."""

    def __init__(self, body: bytes, sizes: list) -> None:
        super().__init__(body)
        self._sizes = sizes

    def read(self, size: int | None = -1) -> bytes:
        self._sizes.append(size)
        return super().read(size)

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *a: object) -> bool:
        return False


@pytest.fixture(autouse=True)
def _isolate():
    lc._reset_log_streaks_for_tests()
    yield
    lc._reset_log_streaks_for_tests()


def _envelope(pad_to: int | None = None) -> bytes:
    """A valid relay envelope, optionally padded with JSON whitespace (still
    valid JSON) to exactly ``pad_to`` bytes."""
    body = json.dumps({"data": {"gameData": {"gameTime": 1.0}, "note": _MARKER},
                       "ts": time.time()}).encode("ascii")
    if pad_to is not None:
        assert pad_to >= len(body)
        body += b" " * (pad_to - len(body))
    return body


def _fetch(monkeypatch, body: bytes, cap: int | None = _SMALL_CAP):
    sizes: list = []
    monkeypatch.setattr(lc, "urlopen",
                        lambda req, timeout=None: _Resp(body, sizes))
    monkeypatch.setattr(lc, "_auth_headers", dict)
    if cap is not None:
        # raising=False so the RED run at HEAD (no such constant) reaches the
        # assertion instead of erroring in setup.
        monkeypatch.setattr(lc, "_MAX_BODY_BYTES", cap, raising=False)
    return lc._fetch_once(), sizes


def _warnings(caplog):
    return [r for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


# characterization ------------------------------------------------------------

def test_normal_body_is_delivered_unchanged(monkeypatch):
    snap, _ = _fetch(monkeypatch, _envelope(), cap=None)
    assert snap.failure == ""
    assert snap.data == {"gameData": {"gameTime": 1.0}, "note": _MARKER}
    assert snap.no_game is False
    assert snap.ts > 0


def test_body_exactly_at_cap_is_delivered(monkeypatch):
    snap, _ = _fetch(monkeypatch, _envelope(pad_to=_SMALL_CAP))
    assert snap.failure == ""
    assert snap.data is not None


# S144-T-2520 (RED at HEAD) ---------------------------------------------------

def test_read_is_bounded_never_whole_body(monkeypatch):
    _, sizes = _fetch(monkeypatch, _envelope())
    assert sizes, "the fake response was never read - the test is vacuous"
    for size in sizes:
        assert isinstance(size, int)
        assert not isinstance(size, bool)
        assert 0 < size <= _SMALL_CAP + 1


def test_default_cap_is_generous_and_bounded():
    cap = lc._MAX_BODY_BYTES
    assert isinstance(cap, int)
    assert not isinstance(cap, bool)
    # A real /allgamedata envelope is a few hundred KB; the cap must never
    # refuse one, and must still be a bound.
    assert 4 * 1024 * 1024 <= cap <= 64 * 1024 * 1024


def test_body_one_byte_past_cap_is_refused_as_parse(monkeypatch):
    snap, _ = _fetch(monkeypatch, _envelope(pad_to=_SMALL_CAP + 1))
    assert snap.data is None
    assert snap.failure == "parse"
    assert snap.no_game is False


def test_huge_body_is_refused_as_parse(monkeypatch):
    snap, _ = _fetch(monkeypatch, _envelope(pad_to=_SMALL_CAP * 50))
    assert snap.data is None
    assert snap.failure == "parse"


def test_oversized_body_warned_once_per_streak(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    big = _envelope(pad_to=_SMALL_CAP * 2)
    for _ in range(4):
        _fetch(monkeypatch, big)
    assert len(_warnings(caplog)) == 1
    # A within-cap body ends the streak; the next oversized one warns again.
    _fetch(monkeypatch, _envelope())
    _fetch(monkeypatch, big)
    assert len(_warnings(caplog)) == 2


def test_oversized_warning_never_echoes_the_body(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    for _ in range(2):
        _fetch(monkeypatch, _envelope(pad_to=_SMALL_CAP * 2))
    records = [r for r in caplog.records if r.name == _LOGGER]
    assert records
    for rec in records:
        text = rec.getMessage()
        assert _MARKER not in text
        assert text.isascii()
        assert len(text) < 300
    assert str(_SMALL_CAP) in _warnings(caplog)[0].getMessage()


def test_transport_failure_does_not_end_the_streak(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    big = _envelope(pad_to=_SMALL_CAP * 2)
    _fetch(monkeypatch, big)

    def refused(req, timeout=None):
        raise ConnectionRefusedError("refused")

    monkeypatch.setattr(lc, "urlopen", refused)
    assert lc._fetch_once().failure == "transport"
    _fetch(monkeypatch, big)
    assert len(_warnings(caplog)) == 1


def test_reset_helper_rearms_the_oversize_warning(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    big = _envelope(pad_to=_SMALL_CAP * 2)
    _fetch(monkeypatch, big)
    lc._reset_log_streaks_for_tests()
    _fetch(monkeypatch, big)
    assert len(_warnings(caplog)) == 2


def test_oversized_snapshot_reaches_listeners(monkeypatch):
    seen: list = []
    saved = lc._snapshot
    lc.clear_listeners()
    try:
        lc.add_listener(seen.append)
        snap, _ = _fetch(monkeypatch, _envelope(pad_to=_SMALL_CAP * 2))
        lc._publish(snap, lc._gen)
    finally:
        lc.clear_listeners()
        lc._snapshot = saved
    assert [s.failure for s in seen] == ["parse"]
