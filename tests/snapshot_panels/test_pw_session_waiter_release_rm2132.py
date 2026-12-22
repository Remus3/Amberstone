"""
tests/snapshot_panels/test_pw_session_waiter_release_rm2132.py
RM-2132: the session browser must not keep every finished Playwright call.

On Python 3.14 asyncio.wait() leaves the calling task in the awaited-by set
of every future that is still pending when the wait returns. Playwright 1.59
waited each API call on the transport's on_error_future, which stays pending
for the whole session, so without a release every finished call's Task - and
the whole-stack `__pw_stack__` it carried - stayed reachable for the life of
the session browser (the per-worker memory growth of the local whole suite).
Playwright 1.66 no longer routes a call through such a future (see the
conftest block above `finished_waiters_by_sink`), so the session test below
proves the PROPERTY, not the old mechanism: no finished call is left behind
once a test ends. The sink is not named, so a future Playwright release that
re-introduces a leak anywhere on the session loop is still seen; the two
synthetic tests anchor that the scanner and the release both work on a real
leak (a scanner that went blind would read 0 and pass the session test).
"""
import asyncio
import time

from tests._asyncio_isolation import run_coro
from tests._timing_budget import fleet_test_guard
from tests.snapshot_panels.conftest import (
    _PW_SESSION,
    finished_waiters_by_sink,
    pending_futures,
    pw_finished_waiters,
    release_finished_waiters,
)

_TRACKED = hasattr(asyncio.Future, "_asyncio_awaited_by")


async def _leak_five(loop, never):
    async def call():
        reply = loop.create_future()
        loop.call_soon(reply.set_result, None)
        await asyncio.wait({never, reply}, return_when=asyncio.FIRST_COMPLETED)

    for _ in range(5):
        await asyncio.create_task(call())


def test_asyncio_wait_keeps_a_finished_task_on_a_pending_future():
    """The interpreter-level cause, measured without a browser."""
    async def scenario():
        loop = asyncio.get_running_loop()
        never = loop.create_future()
        await _leak_five(loop, never)
        held = getattr(never, "_asyncio_awaited_by", None) or frozenset()
        never.cancel()
        return len(held), all(t.done() for t in held)

    # A fresh loop on its own thread: the main thread's running-loop marker
    # belongs to the session browser (RM-1974c).
    held, all_done = run_coro(scenario())
    # An interpreter without awaited-by tracking holds nothing: no leak to see.
    assert (held, all_done) == ((5, True) if _TRACKED else (0, True))


def test_the_scanner_sees_a_real_leak_and_the_release_clears_it():
    """The anchor of the session test: on a leak we made ourselves, the
    scanner counts exactly the finished waiters, names the sink, and the
    release drops them (so a 0 from the session browser is a measurement)."""
    async def scenario():
        loop = asyncio.get_running_loop()
        never = loop.create_future()
        await _leak_five(loop, never)
        seen = finished_waiters_by_sink(loop)
        released = release_finished_waiters(loop)
        after = finished_waiters_by_sink(loop)
        never.cancel()
        return (
            [len(v) for k, v in seen.items() if k is never],
            released,
            [len(v) for v in after.values()],
        )

    # The scenario walks every live object of this worker three times. Late in a
    # whole run that alone passed the 10 s hang guard (3.5 GB worker, s203: the
    # answer was right, the thread still closing), so the guard adds what the
    # walks cost here, measured. A scenario that hangs still ends in TimeoutError.
    start = time.perf_counter()
    assert pending_futures(object()) == []
    walk = time.perf_counter() - start
    seen, released, after = run_coro(
        scenario(), timeout=fleet_test_guard.budget(10.0 + 9 * walk))
    if _TRACKED:
        assert (seen, released, after) == ([5], 5, [])
    else:
        assert (seen, released, after) == ([], 0, [])


def test_session_calls_leave_no_finished_waiter_behind(mock_server, pw_browser):
    """Twenty-five API calls in this test; none of the finished Tasks may
    still be held when the next test starts (checked below, and at the start
    of this one, which follows other tests' teardown or its own setup).

    The scanner is the one the synthetic test above anchors. Playwright 1.59
    held the calls until the conftest release (>= 25 here); 1.66 holds none,
    so the count after the calls is not pinned either way: only what is left
    after the release is."""
    loop = _PW_SESSION["loop"]
    assert loop is not None, "the scanner has no session loop to read"
    assert pw_finished_waiters() == 0
    ctx = pw_browser.new_context()
    try:
        page = ctx.new_page()
        for i in range(25):
            assert page.evaluate("(n) => n + 1", i) == i + 1
        # Anything held now (a Playwright that leaks again) is released here,
        # as the conftest does at teardown, and nothing may remain.
        release_finished_waiters(loop)
        assert pw_finished_waiters() == 0
    finally:
        ctx.close()


def test_the_previous_tests_finished_calls_were_released(mock_server, pw_browser):
    assert pw_finished_waiters() == 0
