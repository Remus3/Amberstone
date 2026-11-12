"""S144-Q-231 (S144-R-34 (c)): a broken Riot key file warns once, not per call.

`core/riot_api.py` `_get_api_key` caches only a GOOD key, so while the key file
is unreadable or lacks the `RGAPI-` prefix every Riot call re-enters the read
and logged the same WARNING again; only the missing-file path had a once-flag
(`_KEY_WARNED_MISSING`). `_get_tft_api_key` repeated the same two warnings for
the TFT key file. The fix keeps one warned failure kind per key file: a repeat
of the same kind is silent, a different kind (or `reload_api_key()`) warns
again, so the operator still hears about every change of state.

Each test points both key files at `tmp_path` and resets the resolver through
`reload_api_key()`, so nothing here reads the operator's real key files.
"""
from __future__ import annotations

import logging

import pytest

from core import riot_api as RA

_GOOD = "RGAPI-00000000-0000-0000-0000-000000000000"  # rc-credential-scan: allow-fixture
_BAD_PREFIX = "not-a-riot-key"
_NON_UTF8 = b"\xff\xfe\xfa\x80"


class _Collect(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.WARNING)
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


@pytest.fixture
def keys(tmp_path, monkeypatch):
    main = tmp_path / "API-Key-Riot.txt"
    tft = tmp_path / "API-Key-Riot-TFT.txt"
    monkeypatch.setattr(RA, "_API_KEY_FILE", main)
    monkeypatch.setattr(RA, "_TFT_API_KEY_FILE", tft)
    monkeypatch.setattr(RA, "_KEY_CACHE", None)
    monkeypatch.setattr(RA, "_TFT_KEY_CACHE", None)
    monkeypatch.setattr(RA, "_KEY_WARNED_MISSING", False)
    monkeypatch.setattr(RA._KEY_OVERRIDE_TLS, "key", None, raising=False)
    RA.reload_api_key()
    handler = _Collect()
    logger = logging.getLogger("rc.riot_api")
    logger.addHandler(handler)
    try:
        yield main, tft, handler
    finally:
        logger.removeHandler(handler)
        RA.reload_api_key()


def _warnings(handler: _Collect) -> list[str]:
    return [r.getMessage() for r in handler.records
            if r.name == "rc.riot_api" and r.levelno == logging.WARNING]


def _call_main(n: int) -> None:
    for _ in range(n):
        assert RA._get_api_key() is None


def _call_tft(n: int) -> None:
    for _ in range(n):
        assert RA._get_tft_api_key() is None


def test_main_bad_prefix_warns_once_until_reload(keys):
    main, _tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(3)
    assert len(_warnings(handler)) == 1
    assert "prefix" in _warnings(handler)[0]
    RA.reload_api_key()
    _call_main(3)
    assert len(_warnings(handler)) == 2


def test_main_read_failure_warns_once_until_reload(keys):
    main, _tft, handler = keys
    main.write_bytes(_NON_UTF8)
    _call_main(3)
    assert len(_warnings(handler)) == 1
    assert "failed" in _warnings(handler)[0]
    RA.reload_api_key()
    _call_main(3)
    assert len(_warnings(handler)) == 2


def test_main_read_failure_oserror_warns_once(keys):
    main, _tft, handler = keys
    main.mkdir()  # exists() is True, read_text raises an OSError
    _call_main(3)
    assert len(_warnings(handler)) == 1


def test_tft_bad_prefix_warns_once_until_reload(keys):
    _main, tft, handler = keys
    tft.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_tft(3)
    assert len(_warnings(handler)) == 1
    assert "prefix" in _warnings(handler)[0]
    RA.reload_api_key()
    _call_tft(3)
    assert len(_warnings(handler)) == 2


def test_tft_read_failure_warns_once_until_reload(keys):
    _main, tft, handler = keys
    tft.mkdir()
    _call_tft(3)
    assert len(_warnings(handler)) == 1
    assert "failed" in _warnings(handler)[0]
    RA.reload_api_key()
    _call_tft(3)
    assert len(_warnings(handler)) == 2


def test_tft_non_utf8_warns_once(keys):
    _main, tft, handler = keys
    tft.write_bytes(_NON_UTF8)
    _call_tft(3)
    assert len(_warnings(handler)) == 1


def test_a_change_of_failure_kind_warns_again(keys):
    """Each change of state is reported once: bad prefix, unreadable, bad prefix."""
    main, _tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)
    main.write_bytes(_NON_UTF8)
    _call_main(2)
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)
    msgs = _warnings(handler)
    assert len(msgs) == 3
    assert ["prefix" in m for m in msgs] == [True, False, True]


def test_missing_then_bad_then_missing_reports_each_change(keys):
    main, _tft, handler = keys
    _call_main(2)                      # missing
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)                      # bad prefix
    main.unlink()
    _call_main(2)                      # missing again
    msgs = _warnings(handler)
    assert len(msgs) == 3
    assert ["not found" in m for m in msgs] == [True, False, True]


def test_bad_then_missing_then_bad_reports_each_change(keys):
    main, _tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)                      # bad prefix
    main.unlink()
    _call_main(2)                      # missing
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)                      # bad prefix again
    msgs = _warnings(handler)
    assert len(msgs) == 3
    assert ["prefix" in m for m in msgs] == [True, False, True]


def test_tft_bad_then_absent_then_bad_warns_again(keys):
    _main, tft, handler = keys
    tft.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_tft(2)
    tft.unlink()                       # absent is silent (the normal case)
    _call_tft(2)
    tft.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_tft(2)
    assert len(_warnings(handler)) == 2


def test_main_and_tft_kinds_are_tracked_apart(keys):
    """A main-key warning never silences the same kind on the TFT key."""
    main, tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    tft.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)
    _call_tft(2)
    assert len(_warnings(handler)) == 2


def test_a_good_key_still_resolves_and_logs_nothing(keys):
    main, tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(1)
    main.write_text(_GOOD, encoding="utf-8")
    assert RA._get_api_key() == _GOOD
    tft.write_text(_GOOD, encoding="utf-8")
    assert RA._get_tft_api_key() == _GOOD
    assert len(_warnings(handler)) == 1


def test_after_a_good_key_and_reload_a_bad_key_warns(keys):
    main, _tft, handler = keys
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(1)
    main.write_text(_GOOD, encoding="utf-8")
    assert RA._get_api_key() == _GOOD
    RA.reload_api_key()
    main.write_text(_BAD_PREFIX, encoding="utf-8")
    _call_main(2)
    assert len(_warnings(handler)) == 2
