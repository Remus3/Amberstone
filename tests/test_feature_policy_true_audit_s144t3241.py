"""core/feature_policy.py hot reload never skips or pins the wrong policy (S144-T-3241..3244).

``config/feature_flags.json`` is the switch for the paid live coaches. Measured before the fix:

- S144-T-3241: a flags file that could not be OPENED (a writer or scanner holding it) was treated like a
  malformed one: its mtime was recorded as seen, so the edit was skipped until the file changed again. A
  "disabled" saved at that moment never took effect, and at startup the all-allow defaults stuck.
- S144-T-3242: the first load took the mtime AFTER the read, so an edit landing in between was recorded as
  loaded and never read; and an edit that kept the mtime was missed even when the size changed.
- S144-T-3243: the runtime reader refused a UTF-8 BOM (PowerShell 5.1 ``-Encoding UTF8``) that the boot
  validator ``core/config_validator.py`` accepts, so boot said OK and the edit was rejected.
- S144-T-3244: two threads could reload at once and leave the older matrix under the newer mtime; a file
  that came back unchanged stayed reported as missing; a None mode made the "non-fatal" placeholder raise.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import pytest

from core import config_validator as cv
from core import feature_policy as fp

_ALLOW = {"sr": {"live_coaching": "allow"}}
_DISABLED = {"sr": {"live_coaching": "disabled"}}


@pytest.fixture
def flags(tmp_path):
    yield tmp_path / "feature_flags.json"
    fp._reload()


def _write(path: Path, data: dict, *, step: int = 0) -> None:
    """Write ``data``; ``step`` moves the mtime by that many seconds, so no test sleeps."""
    path.write_bytes(json.dumps(data).encode("utf-8"))
    if step:
        stat = path.stat()
        os.utime(path, (stat.st_atime, stat.st_mtime + step))


def _lock(monkeypatch, path: Path, method: str) -> dict:
    """Make ``Path.<method>`` raise PermissionError for ``path`` while ``state["locked"]``."""
    state = {"locked": True, "hits": 0}
    real = getattr(Path, method)

    def fake(self, *args, **kwargs):
        if state["locked"] and self == path:
            state["hits"] += 1
            raise PermissionError(13, "held by another process")
        return real(self, *args, **kwargs)

    monkeypatch.setattr(Path, method, fake)
    return state


# -- S144-T-3241: an unopenable file is retried ------------------------------

def test_edit_behind_a_locked_read_takes_effect_once_readable(flags, monkeypatch) -> None:
    _write(flags, _ALLOW)
    fp._reload(flags)
    _write(flags, _DISABLED, step=5)
    lock = _lock(monkeypatch, flags, "read_text")
    assert fp.is_allowed("sr", "live_coaching") is True  # last-known-good while locked
    assert lock["hits"] == 1
    assert fp.get_policy_state()["policy_source_status"] == "invalid_reload_retained"
    lock["locked"] = False
    assert fp.is_allowed("sr", "live_coaching") is False
    state = fp.get_policy_state()
    assert (state["policy_source_status"], state["policy_last_warning"]) == ("loaded", None)


@pytest.mark.parametrize("method", ["read_text", "stat"])
def test_file_locked_at_startup_is_loaded_once_readable(flags, monkeypatch, method) -> None:
    _write(flags, _DISABLED)
    lock = _lock(monkeypatch, flags, method)
    fp._reload(flags)
    assert lock["hits"] == 1
    assert fp._cache._status == "invalid_reload_retained"  # not "missing": the file is there
    state = fp.get_policy_state()
    assert state["policy_source_status"] == "invalid_reload_retained"
    assert "PermissionError" in state["policy_last_warning"]
    lock["locked"] = False
    assert fp.is_allowed("sr", "live_coaching") is False


def test_a_file_that_cannot_be_statted_is_not_reported_missing(flags, monkeypatch) -> None:
    _write(flags, _DISABLED)
    fp._reload(flags)
    lock = _lock(monkeypatch, flags, "stat")
    assert fp.is_allowed("sr", "live_coaching") is False
    assert fp.get_policy_state()["policy_source_status"] == "invalid_reload_retained"
    lock["locked"] = False
    state = fp.get_policy_state()
    assert (state["policy_source_status"], state["policy_last_warning"]) == ("loaded", None)


def test_a_locked_streak_is_logged_once(flags, monkeypatch, caplog) -> None:
    _write(flags, _ALLOW)
    fp._reload(flags)
    _write(flags, _DISABLED, step=5)
    _lock(monkeypatch, flags, "read_text")
    with caplog.at_level(logging.WARNING, logger="rc.feature_policy"):
        for _ in range(5):
            fp.is_allowed("sr", "live_coaching")
    assert len(caplog.records) == 1


def test_a_malformed_file_is_still_parsed_only_once(flags, monkeypatch) -> None:
    _write(flags, _DISABLED)
    fp._reload(flags)
    flags.write_bytes(b"{not json")
    reads = []
    real = Path.read_text
    monkeypatch.setattr(Path, "read_text", lambda self, *a, **k: (reads.append(self), real(self, *a, **k))[1])
    for _ in range(4):
        assert fp.is_allowed("sr", "live_coaching") is False
    assert reads.count(flags) == 1


# -- S144-T-3242: the recorded signature belongs to the bytes that were read --

def test_edit_landing_during_the_first_load_is_not_lost(flags) -> None:
    _write(flags, _ALLOW)

    class _EditedWhileLoading(fp._PolicyCache):
        __slots__ = ("edited",)

        def _try_load(self):
            result = super()._try_load()
            if not hasattr(self, "edited"):
                self.edited = True
                _write(self._path, _DISABLED, step=5)
            return result

    cache = _EditedWhileLoading(flags)
    assert cache._matrix == _ALLOW
    cache._check_reload()
    assert cache._matrix == _DISABLED


def test_a_size_change_under_the_same_mtime_is_reloaded(flags) -> None:
    _write(flags, _ALLOW)
    before = flags.stat()
    fp._reload(flags)
    _write(flags, _DISABLED)
    os.utime(flags, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert flags.stat().st_mtime_ns == before.st_mtime_ns
    assert fp.is_allowed("sr", "live_coaching") is False


def test_an_mtime_change_under_the_same_size_is_reloaded(flags) -> None:
    first = {"sr": {"live_coaching": "allow"}, "tft": {"live_coaching": "disabled"}}
    second = {"sr": {"live_coaching": "disabled"}, "tft": {"live_coaching": "allow"}}
    _write(flags, first)
    fp._reload(flags)
    size = flags.stat().st_size
    _write(flags, second, step=5)
    assert flags.stat().st_size == size
    assert fp.is_allowed("sr", "live_coaching") is False
    assert fp.is_allowed("tft", "live_coaching") is True


# -- S144-T-3243: BOM parity with the boot validator --------------------------

def test_a_bom_is_accepted_by_both_readers(tmp_path, monkeypatch) -> None:
    (tmp_path / "config").mkdir()
    path = tmp_path / "config" / "feature_flags.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps(_DISABLED).encode("utf-8"))
    monkeypatch.setattr(cv, "APP_DIR", tmp_path)
    assert cv._validate_feature_flags().status == "OK"
    cache = fp._PolicyCache(path)
    assert (cache._status, cache._matrix) == ("loaded", _DISABLED)


@pytest.mark.parametrize("raw", [b"\xff\xfe{\x00}\x00", b"", b"[" * 200_000], ids=["utf16", "empty", "deep"])
def test_undecodable_or_unparsable_bytes_are_an_invalid_load(flags, raw) -> None:
    flags.write_bytes(raw)
    cache = fp._PolicyCache(flags)
    assert cache._status == "invalid_reload_retained"
    assert cache._matrix == {}


# -- S144-T-3244: one reload at a time, honest status, total placeholder ------

def test_concurrent_callers_never_reload_at_the_same_time(flags) -> None:
    _write(flags, _ALLOW)
    active, peak, guard = [0], [0], threading.Lock()

    class _Slow(fp._PolicyCache):
        __slots__ = ()

        def _try_load(self):
            with guard:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            try:
                return super()._try_load()
            finally:
                with guard:
                    active[0] -= 1

    cache = _Slow(flags)
    _write(flags, _DISABLED, step=5)
    gate = threading.Barrier(4)

    def call() -> None:
        gate.wait(timeout=10)
        cache._check_reload()

    threads = [threading.Thread(target=call, daemon=True) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=10)
    assert not any(t.is_alive() for t in threads)
    assert peak[0] == 1
    assert cache._matrix == _DISABLED


def test_a_restored_file_is_reported_loaded_again(flags) -> None:
    _write(flags, _DISABLED)
    fp._reload(flags)
    aside = flags.with_name("aside.json")
    flags.rename(aside)
    assert fp.get_policy_state()["policy_source_status"] == "last_known_good"
    aside.rename(flags)  # same mtime, same size
    state = fp.get_policy_state()
    assert (state["policy_source_status"], state["policy_last_warning"]) == ("loaded", None)


def test_an_empty_policy_that_disappears_is_last_known_good(flags) -> None:
    _write(flags, {})
    fp._reload(flags)
    flags.unlink()
    assert fp.get_policy_state()["policy_source_status"] == "last_known_good"


def test_a_never_valid_file_that_is_removed_reads_missing(flags) -> None:
    flags.write_bytes(b"{not json")
    fp._reload(flags)
    flags.unlink()
    state = fp.get_policy_state()
    assert (state["policy_source_status"], state["policy_last_warning"]) == ("missing", None)


@pytest.mark.parametrize("mode", [None, 7])
def test_placeholder_for_a_non_string_mode_is_non_fatal(tmp_path, mode) -> None:
    fp.write_disabled_placeholder(mode, artifact_root=tmp_path)
    assert list(tmp_path.iterdir()) == []
