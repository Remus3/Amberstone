"""tests/test_coaching_timestamps_true_audit_s144t1532.py.

True-audit lane, s144 cycle 431 (S144-T-1532..1537): core/coaching_timestamps.py
write_coaching_ts, the per-mode "last successful coaching" stamp that
core/metrics_cache.py MetricsCache._read_last_coaching_ts publishes as
last_coaching_ts.

Findings pinned here, one test group each:

  S144-T-1532  a write failure was logged at DEBUG only and the function
               returned None, so a persistent failure (read-only or ACL-denied
               ops/runtime, a reader holding the file past the replace retry)
               froze last_coaching_ts while coaching kept working, with no
               line in any INFO log and no value a caller could test. Now: the
               first failure per mode logs one WARNING, repeats log DEBUG, the
               first success after a failure logs INFO, and the function
               returns True / False.
  S144-T-1533  `Path(runtime_dir)` ran OUTSIDE the try, so a wrong-typed
               override raised TypeError through the documented non-fatal
               contract.
  S144-T-1534  runtime_dir="" resolved to Path(".") and wrote the artifact into
               the process CWD.
  S144-T-1535  a str subclass reached its own lower() / strip(): one that
               raised escaped the non-fatal contract, one returning an
               unhashable value raised TypeError at the set lookup.
  S144-T-1536  _VALID_MODES was a mutable set (an importer could add a mode
               the reader never reads) and nothing pinned it against the
               reader's own mode tuple.
  S144-T-1537  the module docstring said write errors are "silently ignored"
               while the function docstring said "logged at DEBUG"; both
               now state the WARNING-once contract.
"""
from __future__ import annotations

import ast
import json
import logging
from datetime import datetime
from pathlib import Path

import pytest

import core.coaching_timestamps as ct
from core.coaching_timestamps import write_coaching_ts

ROOT = Path(__file__).resolve().parent.parent
LOGGER = "rc.coaching_ts"


@pytest.fixture(autouse=True)
def _fresh_failure_state():
    # getattr: the red run against the pre-fix module (no failure state at
    # all) must fail on the assertions, not on this fixture.
    state = getattr(ct, "_failing_modes", None)
    if state is not None:
        state.clear()
    yield
    if state is not None:
        state.clear()


def _records(caplog, level):
    return [r for r in caplog.records
            if r.name == LOGGER and r.levelno == level]


# -- characterization -------------------------------------------------------

def test_success_writes_documented_shape_and_returns_true(tmp_path):
    assert write_coaching_ts("Aram\n", runtime_dir=tmp_path) is True
    body = json.loads((tmp_path / "coaching_ts_aram.json").read_bytes())
    assert set(body) == {"ts", "mode"}
    assert body["mode"] == "aram"
    at = datetime.fromisoformat(body["ts"])
    assert at.utcoffset() is not None and at.utcoffset().total_seconds() == 0


@pytest.mark.parametrize("bad", [None, 7, b"sr", ["sr"], "urf", "", "s r"])
def test_skipped_mode_returns_false_and_writes_nothing(tmp_path, bad):
    assert write_coaching_ts(bad, runtime_dir=tmp_path) is False
    assert list(tmp_path.iterdir()) == []


def test_skipped_mode_is_not_a_write_failure(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    write_coaching_ts("urf", runtime_dir=tmp_path)
    assert not _records(caplog, logging.WARNING)
    assert getattr(ct, "_failing_modes", set()) == set()


# -- S144-T-1532: a failure is visible once, and the caller can see it ------

def _blocked_dir(tmp_path: Path) -> Path:
    # A regular FILE where the runtime directory should be: mkdir and the
    # scratch write both fail with an OSError on every platform.
    blocker = tmp_path / "runtime_is_a_file"
    blocker.write_bytes(b"x")
    return blocker


def test_write_failure_returns_false(tmp_path):
    assert write_coaching_ts("sr", runtime_dir=_blocked_dir(tmp_path)) is False


def test_first_failure_warns_once_then_debug(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    blocked = _blocked_dir(tmp_path)
    write_coaching_ts("sr", runtime_dir=blocked)
    write_coaching_ts("sr", runtime_dir=blocked)
    write_coaching_ts("sr", runtime_dir=blocked)
    warns = _records(caplog, logging.WARNING)
    assert len(warns) == 1, [r.getMessage() for r in warns]
    msg = warns[0].getMessage()
    assert "'sr'" in msg and "last_coaching_ts" in msg
    assert any("write failed" in r.getMessage()
               for r in _records(caplog, logging.DEBUG))


def test_failure_state_is_per_mode(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    blocked = _blocked_dir(tmp_path)
    write_coaching_ts("sr", runtime_dir=blocked)
    write_coaching_ts("tft", runtime_dir=blocked)
    assert len(_records(caplog, logging.WARNING)) == 2


def test_recovery_logs_info_and_rearms_the_warning(tmp_path, caplog):
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    blocked = _blocked_dir(tmp_path)
    good = tmp_path / "rt"
    write_coaching_ts("arena", runtime_dir=blocked)
    assert write_coaching_ts("arena", runtime_dir=good) is True
    infos = [r.getMessage() for r in _records(caplog, logging.INFO)]
    assert len(infos) == 1 and "arena" in infos[0], infos
    # A plain success with no failure before it logs nothing at INFO.
    assert write_coaching_ts("arena", runtime_dir=good) is True
    assert len(_records(caplog, logging.INFO)) == 1
    # Failing again after the recovery warns again.
    write_coaching_ts("arena", runtime_dir=blocked)
    assert len(_records(caplog, logging.WARNING)) == 2


def test_unexpected_exception_is_still_non_fatal_and_warned(
        tmp_path, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG, logger=LOGGER)

    def _boom(_path, _content):
        raise RuntimeError("synthetic writer bug")

    monkeypatch.setattr(ct, "atomic_write_text", _boom)
    assert write_coaching_ts("brawl", runtime_dir=tmp_path) is False
    warns = _records(caplog, logging.WARNING)
    assert len(warns) == 1
    assert "RuntimeError" in warns[0].getMessage()


# -- S144-T-1533: a wrong-typed override no longer escapes -----------------

@pytest.mark.parametrize("bad_dir", [123, 4.5, b"bytes-dir", object()])
def test_wrong_typed_runtime_dir_does_not_raise(tmp_path, bad_dir, caplog,
                                                monkeypatch):
    monkeypatch.chdir(tmp_path)
    caplog.set_level(logging.DEBUG, logger=LOGGER)
    assert write_coaching_ts("sr", runtime_dir=bad_dir) is False
    assert list(tmp_path.iterdir()) == []
    assert len(_records(caplog, logging.WARNING)) == 1


# -- S144-T-1534: an empty override is refused, never the CWD --------------

class _EmptyFsPath:
    def __fspath__(self):
        return ""


@pytest.mark.parametrize("empty", ["", _EmptyFsPath()])
def test_empty_runtime_dir_never_writes_into_cwd(tmp_path, monkeypatch, empty):
    monkeypatch.chdir(tmp_path)
    assert write_coaching_ts("sr", runtime_dir=empty) is False
    assert list(tmp_path.iterdir()) == []


def test_pathlike_and_str_overrides_still_work(tmp_path):
    assert write_coaching_ts("sr", runtime_dir=str(tmp_path / "a")) is True
    assert (tmp_path / "a" / "coaching_ts_sr.json").is_file()
    assert write_coaching_ts("sr", runtime_dir=tmp_path / "b") is True
    assert (tmp_path / "b" / "coaching_ts_sr.json").is_file()


def test_default_runtime_dir_is_read_at_call_time(tmp_path, monkeypatch):
    monkeypatch.setattr(ct, "_RUNTIME_DIR", tmp_path / "late")
    assert write_coaching_ts("tft") is True
    assert (tmp_path / "late" / "coaching_ts_tft.json").is_file()


# -- S144-T-1535: str subclasses are read through the base type ------------

class _RaisingLower(str):
    __slots__ = ()

    def lower(self):
        raise RuntimeError("subclass lower")

    def strip(self, *_a):
        raise RuntimeError("subclass strip")


class _ListLower(str):
    __slots__ = ()

    def lower(self):
        return ["sr"]


class _ClaimsStr:
    """Passes isinstance(x, str) through a __class__ property, but is not."""

    @property
    def __class__(self):
        return str


def test_object_claiming_str_class_is_skipped_not_raised(tmp_path):
    fake = _ClaimsStr()
    assert isinstance(fake, str)  # the premise: isinstance is fooled
    assert write_coaching_ts(fake, runtime_dir=tmp_path) is False
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("cls", [_RaisingLower, _ListLower])
def test_str_subclass_is_normalised_by_base_methods(tmp_path, cls):
    assert write_coaching_ts(cls(" SR "), runtime_dir=tmp_path) is True
    body = json.loads((tmp_path / "coaching_ts_sr.json").read_bytes())
    assert body["mode"] == "sr" and type(body["mode"]) is str


# -- S144-T-1536: the mode set is immutable and matches the reader --------

def test_valid_modes_is_immutable():
    assert isinstance(ct._VALID_MODES, frozenset)


def _reader_modes() -> set:
    tree = ast.parse((ROOT / "core" / "metrics_cache.py").read_text(
        encoding="utf-8"))
    for node in ast.walk(tree):
        if (isinstance(node, ast.FunctionDef)
                and node.name == "_read_last_coaching_ts"):
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Assign)
                        and any(isinstance(t, ast.Name) and t.id == "_MODES"
                                for t in sub.targets)):
                    return set(ast.literal_eval(sub.value))
    raise AssertionError("MetricsCache._read_last_coaching_ts _MODES not found")


def test_writer_modes_equal_reader_modes():
    reader = _reader_modes()
    assert reader, "an empty reader tuple would make this guard vacuous"
    assert set(ct._VALID_MODES) == reader


# -- S144-T-1537: the prose states the contract that ships -----------------

def test_docstrings_state_the_warning_once_contract():
    assert "silently ignored" not in ct.__doc__
    assert "WARNING" in ct.__doc__
    assert "WARNING" in write_coaching_ts.__doc__
    assert "Returns" in write_coaching_ts.__doc__
