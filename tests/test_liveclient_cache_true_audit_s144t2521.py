"""s144 true-audit cycle 613 of core/liveclient_cache.py (S144-T-2521, S144-T-2522).

1. S144-T-2521 (filed by cycle 612): four log sites echoed an exception, and
   one of them a listener, by %r with no bound - `_fire_listeners` (the
   failing listener and its exception), `_auth_headers` (the token resolver
   failure), `_on_task_done` (the poll task's exit) and `_warn_tap_failed`
   (an optional tap's install failure). A 100 KB message was a 100 KB log
   line in any script, a listener whose repr() was huge was echoed whole, and
   a listener or exception whose repr() raised lost the WARNING to a logging
   error. Each now reaches the log through a bounded ASCII description that
   never raises: the exception as TypeName('message...') and the listener by
   its qualified name.
2. S144-T-2522 (found this cycle): `_note_poll_failure` called str(exc) with
   no guard inside the poll loops' except clause, so a fetch raising an
   exception whose __str__ raises ended the poll loop - the thread poller
   stopped for good (the cache froze until get() respawned it) and the async
   task died. The loop now survives and the WARNING names the type.

Each RED test failed at the pre-fix HEAD; the characterization tests pin the
behaviour that must not move (short messages stay legible, a one-argument
exception still reads as repr() gives it, which the G4-19 grader's log sample
uses).
"""
from __future__ import annotations

import logging
import types

import pytest

from core import liveclient_cache as lc

_LOGGER = "rc.liveclient_cache"
_BIG = "x" * 100000 + chr(0xE9) + chr(0x1F600) + chr(7)
# Worst case per line: the fixed text (under 100) + a listener name
# (_NAME_CHARS) + an exception name (_NAME_CHARS) + its message
# (_EXC_CHARS + 5); the cycle-611 poll tests use the same 400.
_LIMIT = 400


@pytest.fixture(autouse=True)
def _isolate():
    lc.clear_listeners()
    lc._reset_log_streaks_for_tests()
    saved = (lc._snapshot, lc._thread, lc._task)
    yield
    lc.stop()
    lc._snapshot, lc._thread, lc._task = saved
    lc._stop.clear()
    lc.clear_listeners()
    lc._reset_log_streaks_for_tests()


def _records(caplog, level=logging.WARNING):
    return [r for r in caplog.records if r.name == _LOGGER and r.levelno == level]


def _assert_bounded(msg: str) -> None:
    assert msg.isascii(), msg[:120]
    assert len(msg) < _LIMIT, len(msg)
    assert not any(ord(c) < 32 or ord(c) == 127 for c in msg)


class _StrRaises(Exception):
    def __str__(self):
        raise RuntimeError("__str__ exploded")

    def __repr__(self):
        raise RuntimeError("__repr__ exploded")


# 1. listener failures ----------------------------------------------------------

def test_listener_failure_message_is_bounded_ascii(caplog):
    def tap(snap):
        raise ValueError(_BIG)

    lc.add_listener(tap)
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._fire_listeners(lc.Snapshot())
    lc._fire_listeners(lc.Snapshot())
    warns = _records(caplog)
    debugs = _records(caplog, logging.DEBUG)
    assert len(warns) == 1 and len(debugs) == 1
    for rec in warns + debugs:
        msg = rec.getMessage()
        _assert_bounded(msg)
        assert "ValueError" in msg
        assert "tap" in msg  # the listener is still named


class _HugeReprListener:
    def __call__(self, snap):
        raise RuntimeError("listener broke")

    def __repr__(self):
        return "R" * 100000


class _RaisingReprListener:
    def __call__(self, snap):
        raise RuntimeError("listener broke")

    def __repr__(self):
        raise RuntimeError("repr exploded")


@pytest.mark.parametrize("listener_cls", [_HugeReprListener, _RaisingReprListener])
def test_listener_is_named_without_its_repr(caplog, listener_cls):
    lc.add_listener(listener_cls())
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._fire_listeners(lc.Snapshot())
    warns = _records(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()  # a raising repr() made this raise
    _assert_bounded(msg)
    assert "listener broke" in msg


def test_listener_whose_exception_repr_raises_still_warns(caplog):
    def tap(snap):
        raise _StrRaises

    lc.add_listener(tap)
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._fire_listeners(lc.Snapshot())
    warns = _records(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()
    _assert_bounded(msg)
    assert "_StrRaises" in msg


# 2. vision token resolver ------------------------------------------------------

def test_token_failure_message_is_bounded_ascii(monkeypatch, caplog):
    import core.vision_token as vt

    def fake_token():
        raise RuntimeError(_BIG)

    monkeypatch.setattr(vt, "get_vision_token", fake_token)
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    assert lc._auth_headers() == {"X-RC-Token": ""}
    assert lc._auth_headers() == {"X-RC-Token": ""}
    warns = _records(caplog)
    debugs = _records(caplog, logging.DEBUG)
    assert len(warns) == 1 and len(debugs) == 1
    for rec in warns + debugs:
        msg = rec.getMessage()
        _assert_bounded(msg)
        assert "RuntimeError" in msg


def test_token_failure_keeps_a_real_resolver_message_legible(monkeypatch, caplog):
    import core.vision_token as vt

    real = ("vision_token: no token configured. Set RC_VISION_TOKEN env var OR "
            "write a token to <repo>/config/vision_token.txt.")

    def fake_token():
        raise RuntimeError(real)

    monkeypatch.setattr(vt, "get_vision_token", fake_token)
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._auth_headers()
    assert real in _records(caplog)[0].getMessage()


# 3. poll task exit -------------------------------------------------------------

def _done_future(exc: BaseException):
    return types.SimpleNamespace(cancelled=lambda: False, exception=lambda: exc)


def test_task_exit_message_is_bounded_ascii(caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._on_task_done(_done_future(ValueError(_BIG)))
    warns = _records(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()
    _assert_bounded(msg)
    assert "ValueError" in msg
    assert "poll task ended" in msg


def test_task_exit_line_keeps_the_g419_grader_shape(caplog):
    # tools/gated_g419_cache_freeze.py keys on "poll task ended"; its log
    # sample shows a one-argument exception as repr() prints it.
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._on_task_done(_done_future(RuntimeError("x")))
    assert _records(caplog)[0].getMessage() == (
        "liveclient_cache poll task ended with RuntimeError('x'); "
        "will respawn on next get()")


def test_task_exit_with_unprintable_exception_still_warns(caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._on_task_done(_done_future(_StrRaises()))
    msg = _records(caplog)[0].getMessage()
    _assert_bounded(msg)
    assert "_StrRaises" in msg


# 4. optional tap install -------------------------------------------------------

def test_tap_failure_message_is_bounded_ascii(caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._warn_tap_failed("core.death_recap", ImportError(_BIG))
    warns = _records(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()
    _assert_bounded(msg)
    assert "core.death_recap" in msg and "ImportError" in msg


# 5. S144-T-2522: an exception whose __str__ raises -----------------------------

def _scripted(script):
    it = iter(script)

    def fake():
        step = next(it)
        if step == "stop":
            lc._stop.set()
            return lc.Snapshot(failure="transport")
        raise _StrRaises

    return fake


def test_thread_loop_survives_an_unprintable_exception(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    monkeypatch.setattr(lc, "_fetch_once", _scripted(["bad", "bad", "stop"]))
    lc._loop(0.001, lc._gen)  # raised out of the except clause at HEAD
    warns = _records(caplog)
    assert len(warns) == 1
    msg = warns[0].getMessage()
    _assert_bounded(msg)
    assert "_StrRaises" in msg


def test_poll_failure_message_is_bounded_ascii(caplog):
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._note_poll_failure(ValueError(_BIG))
    lc._note_poll_failure(ValueError(_BIG))
    for rec in _records(caplog) + _records(caplog, logging.DEBUG):
        _assert_bounded(rec.getMessage())
        assert "ValueError" in rec.getMessage()


# 6. the describers ---------------------------------------------------------------

_ODD = type("Err" + chr(0xE9) * 200, (Exception,), {})


@pytest.mark.parametrize("exc", [
    RuntimeError("x"), RuntimeError(), ValueError(_BIG), _StrRaises(), _ODD("y"),
    KeyError("k" * 1000), OSError(5, "denied"),
], ids=["short", "empty", "huge", "raising", "odd_name", "keyerror", "oserror"])
def test_exc_brief_is_short_ascii_and_never_raises(exc):
    text = lc._exc_brief(exc)
    _assert_bounded(text)


def test_exc_brief_matches_repr_for_simple_exceptions():
    assert lc._exc_brief(RuntimeError("x")) == "RuntimeError('x')"
    assert lc._exc_brief(RuntimeError()) == "RuntimeError()"


def test_exc_brief_names_an_odd_type_without_its_name():
    assert lc._exc_brief(_ODD("y")).startswith("<exception>(")
    short_odd = type("Err" + chr(0xE9), (Exception,), {})
    assert lc._exc_brief(short_odd("y")) == "<exception>('y')"
    ctl_odd = type("Err" + chr(7), (Exception,), {})
    assert lc._exc_brief(ctl_odd("y")) == "<exception>('y')"
    long_odd = type("E" * (lc._NAME_CHARS + 1), (Exception,), {})
    assert lc._exc_brief(long_odd("y")) == "<exception>('y')"
    fits = type("E" * lc._NAME_CHARS, (Exception,), {})
    assert lc._exc_brief(fits("y")) == "E" * lc._NAME_CHARS + "('y')"


def test_callable_object_with_an_odd_type_name_is_named_generically():
    odd = type("Tap" + chr(0xE9), (), {"__call__": lambda self, snap: None})
    assert lc._callable_name(odd()) == "<callable>"


@pytest.mark.parametrize("fn", [
    print, lambda s: s, _HugeReprListener(), _RaisingReprListener(),
    types.SimpleNamespace(),
], ids=["builtin", "lambda", "huge_repr", "raising_repr", "no_name"])
def test_callable_name_is_short_ascii_and_never_raises(fn):
    _assert_bounded(lc._callable_name(fn))


def test_callable_name_uses_the_qualified_name():
    def tap(snap):
        return snap

    assert lc._callable_name(tap).endswith("tap")
    assert lc._callable_name(_HugeReprListener()) == "<_HugeReprListener>"


class _Owner:
    def on_snap(self, snap):
        raise RuntimeError("method broke")

    def __repr__(self):
        return "O" * 100000


def test_bound_method_listener_is_named_by_its_function(caplog):
    owner = _Owner()
    assert lc._callable_name(owner.on_snap) == "_Owner.on_snap"
    lc.add_listener(owner.on_snap)
    caplog.set_level(logging.DEBUG, logger=_LOGGER)
    lc._fire_listeners(lc.Snapshot())
    msg = _records(caplog)[0].getMessage()
    _assert_bounded(msg)
    assert "_Owner.on_snap" in msg and "method broke" in msg
