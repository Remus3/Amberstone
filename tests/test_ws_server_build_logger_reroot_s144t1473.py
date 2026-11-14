"""S144-T-1473: ws_server._build_logger follows the log root on every build.

The module docstring says RC_WS_LOG_DIR "is read when a WSServer is
constructed" (RM-776). Before this fix ``_build_logger`` returned the
existing named logger whenever it already had ANY handler, so the root was
fixed by the FIRST WSServer built in a process: a later construction with a
different RC_WS_LOG_DIR kept writing to the first root, and a foreign handler
attached to the logger (any handler at all) silenced the file log entirely.

tests/test_ws_server_port_in_use_rm756.py::test_log_root_follows_the_env_at_construction
monkeypatches ``_build_logger`` away, so it could not see this.

Every test here builds loggers under a unique name and removes them (handlers
closed, loggerDict entry popped) in a finalizer, so the NOW-7 logger-leak gate
stays quiet. The one WSServer test snapshots and restores the two real
"ws.ingest" / "ws.push" loggers.
"""
from __future__ import annotations

import logging
import os
import uuid
from pathlib import Path

import pytest

from agents.agent2_backend import ws_server


def _owned(lg: logging.Logger) -> list[logging.Handler]:
    return [h for h in lg.handlers if isinstance(h, logging.FileHandler)]


def _same(a: str, b: Path) -> bool:
    return os.path.normcase(a) == os.path.normcase(os.path.abspath(b))


@pytest.fixture
def logger_name(request):
    name = f"s144t1473.{uuid.uuid4().hex}"

    def _cleanup():
        lg = logging.Logger.manager.loggerDict.get(name)
        if isinstance(lg, logging.Logger):
            for h in list(lg.handlers):
                lg.removeHandler(h)
                h.close()
        logging.Logger.manager.loggerDict.pop(name, None)

    request.addfinalizer(_cleanup)
    return name


def test_second_build_with_a_new_root_writes_under_the_new_root(tmp_path, logger_name):
    a = tmp_path / "a" / "x.log"
    b = tmp_path / "b" / "x.log"
    ws_server._build_logger(logger_name, a)
    lg = ws_server._build_logger(logger_name, b)
    files = _owned(lg)
    assert len(files) == 1, files
    assert _same(files[0].baseFilename, b), files[0].baseFilename
    lg.info("after-reroot")
    files[0].flush()
    assert b"after-reroot" in b.read_bytes()
    assert not a.exists() or b"after-reroot" not in a.read_bytes()


def test_the_replaced_handler_is_removed_and_closed(tmp_path, logger_name):
    lg = ws_server._build_logger(logger_name, tmp_path / "a" / "x.log")
    lg.info("open the stream")
    (first,) = _owned(lg)
    assert first.stream is not None
    ws_server._build_logger(logger_name, tmp_path / "b" / "x.log")
    assert first not in lg.handlers
    assert first.stream is None, "the old root's file handle was leaked open"


def test_the_same_root_reuses_the_one_handler(tmp_path, logger_name):
    target = tmp_path / "a" / "x.log"
    lg = ws_server._build_logger(logger_name, target)
    (first,) = _owned(lg)
    again = ws_server._build_logger(logger_name, target)
    assert again is lg
    assert lg.handlers == [first], lg.handlers
    lg.info("one row")
    first.flush()
    assert target.read_bytes().count(b"one row") == 1


def test_an_equivalent_spelling_of_the_same_path_reuses_the_handler(tmp_path, logger_name):
    target = tmp_path / "a" / "x.log"
    lg = ws_server._build_logger(logger_name, target)
    (first,) = _owned(lg)
    ws_server._build_logger(logger_name, tmp_path / "a" / "." / "x.log")
    assert lg.handlers == [first], lg.handlers


def test_a_foreign_handler_neither_silences_the_file_log_nor_is_removed(tmp_path, logger_name):
    lg = logging.getLogger(logger_name)
    foreign = logging.NullHandler()
    lg.addHandler(foreign)
    target = tmp_path / "a" / "x.log"
    ws_server._build_logger(logger_name, target)
    assert foreign in lg.handlers
    files = _owned(lg)
    assert len(files) == 1 and _same(files[0].baseFilename, target), lg.handlers
    # A re-root replaces only the handler _build_logger made.
    ws_server._build_logger(logger_name, tmp_path / "b" / "x.log")
    assert foreign in lg.handlers
    assert len(_owned(lg)) == 1


def test_a_foreign_file_handler_is_not_mistaken_for_the_owned_one(tmp_path, logger_name):
    lg = logging.getLogger(logger_name)
    other = tmp_path / "other.log"
    foreign = logging.FileHandler(other, encoding="utf-8", delay=True)
    lg.addHandler(foreign)
    target = tmp_path / "a" / "x.log"
    ws_server._build_logger(logger_name, target)
    ws_server._build_logger(logger_name, tmp_path / "b" / "x.log")
    assert foreign in lg.handlers, "a handler _build_logger did not make was removed"
    mine = [h for h in _owned(lg) if h is not foreign]
    assert len(mine) == 1 and _same(mine[0].baseFilename, tmp_path / "b" / "x.log")


def test_a_second_wsserver_follows_a_changed_env(monkeypatch, tmp_path, request):
    names = ("ws.ingest", "ws.push")
    saved = {}
    for n in names:
        existed = n in logging.Logger.manager.loggerDict
        lg = logging.getLogger(n)
        saved[n] = (existed, list(lg.handlers), lg.level, lg.propagate)

    def _restore():
        for n, (existed, handlers, level, propagate) in saved.items():
            lg = logging.getLogger(n)
            for h in list(lg.handlers):
                if h not in handlers:
                    lg.removeHandler(h)
                    h.close()
            for h in handlers:
                if h not in lg.handlers:
                    lg.addHandler(h)
            lg.setLevel(level)
            lg.propagate = propagate
            if not existed:
                logging.Logger.manager.loggerDict.pop(n, None)

    request.addfinalizer(_restore)
    monkeypatch.setenv(ws_server.LOG_DIR_ENV, str(tmp_path / "first"))
    ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
    monkeypatch.setenv(ws_server.LOG_DIR_ENV, str(tmp_path / "second"))
    srv = ws_server.WSServer(host="127.0.0.1", port=0, origin_hosts=())
    for lg, fname in ((srv._ingest_log, "ingest.log"), (srv._push_log, "push.log")):
        mine = [h for h in _owned(lg) if h not in saved[lg.name][1]]
        assert len(mine) == 1, lg.handlers
        assert _same(mine[0].baseFilename, tmp_path / "second" / fname), mine[0].baseFilename
