"""
tests/snapshot_panels/test_pw_session_waiter_release_rm2132.py
RM-2132: the session browser must not keep every finished Playwright call.

On Python 3.14 asyncio.wait() leaves the calling task in the awaited-by set
of every future that is still pending when the wait returns. Playwright waits
each API call on the transport's on_error_future, which stays pending for the
whole session, so without a release every finished call's Task - and the
whole-stack `__pw_stack__` it carries - stayed reachable for the life of the
session browser (the per-worker memory growth of the local whole suite). The
snapshot conftest releases the finished ones after every setup and teardown.
"""
import asyncio

import pytest

from tests._asyncio_isolation import run_coro
from tests.snapshot_panels.conftest import pw_finished_waiters

_TRACKED = hasattr(asyncio.Future, "_asyncio_awaited_by")


def test_asyncio_wait_keeps_a_finished_task_on_a_pending_future():
    """The interpreter-level cause, measured without a browser."""
    async def scenario():
        loop = asyncio.get_running_loop()
        never = loop.create_future()

        async def call():
            reply = loop.create_future()
            loop.call_soon(reply.set_result, None)
            await asyncio.wait({never, reply}, return_when=asyncio.FIRST_COMPLETED)

        for _ in range(5):
            await asyncio.create_task(call())
        held = getattr(never, "_asyncio_awaited_by", None) or frozenset()
        never.cancel()
        return len(held), all(t.done() for t in held)

    # A fresh loop on its own thread: the main thread's running-loop marker
    # belongs to the session browser (RM-1974c).
    held, all_done = run_coro(scenario())
    # An interpreter without awaited-by tracking holds nothing: no leak to see.
    assert (held, all_done) == ((5, True) if _TRACKED else (0, True))


def test_session_calls_leave_no_finished_waiter_behind(mock_server, pw_browser):
    """Twenty-five API calls in this test; none of the finished Tasks may
    still be held when the next test starts (checked below, and at the start
    of this one, which follows other tests' teardown or its own setup)."""
    assert pw_finished_waiters() == 0
    ctx = pw_browser.new_context()
    try:
        page = ctx.new_page()
        for i in range(25):
            assert page.evaluate("(n) => n + 1", i) == i + 1
        if _TRACKED:
            # The leak is live on this interpreter: the calls above are held
            # until the conftest releases them at teardown.
            assert pw_finished_waiters() >= 25
    finally:
        ctx.close()


def test_the_previous_tests_finished_calls_were_released(mock_server, pw_browser):
    assert pw_finished_waiters() == 0
