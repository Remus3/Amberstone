"""
tests/snapshot_panels/test_pw_waiter_release_no_heap_walk_rm2132.py
RM-2132 follow-up (s202): the waiter release must cost nothing to speak of.

`5b4889a1e0` made the release find its sinks by walking every live object once
per test module. On a worker of several GB one walk took about 3 s, and the
teardown hook also ran for every test file OUTSIDE this folder: pytest drops
a folder's conftest for an item elsewhere with `hasattr(conftest, hook_name)`
(pluggy `subset_hook_caller`), which a hook registered only by `specname`
under another function name does not satisfy.

Pinned here: no hook of the snapshot conftest reaches a file outside the
folder; the release walks nothing; and it still drops a real leak on the
session browser's own loop, through the registered hooks. Counts only, no
clock.
"""
import asyncio
from pathlib import Path

import pytest

from tests._repo_walk import REPO_ROOT
from tests.snapshot_panels import conftest as snap

_TRACKED = hasattr(asyncio.Future, "_asyncio_awaited_by")
_LEAK: dict = {"sink": None}


def _snapshot_hooks(proxy, names) -> set:
    return {name for name in names
            for impl in getattr(proxy, name).get_hookimpls()
            if impl.plugin is snap}


def test_no_snapshot_hook_runs_for_a_file_outside_the_folder(request):
    session = request.session
    callers = request.config.pluginmanager.get_hookcallers(snap) or []
    names = {c.name for c in callers}
    inside = session.gethookproxy(Path(__file__))
    # Anchor: the hooks are registered, and do run for a file in the folder.
    assert {"pytest_runtest_setup", "pytest_runtest_teardown"} <= names
    assert _snapshot_hooks(inside, names) == names
    for outside in ("tests/test_asyncio_isolation_guard.py",
                    "tests/test_class_state_release_rm2132.py"):
        path = REPO_ROOT / outside
        # pytest reads a path that is not a file as a directory: wrong answer.
        assert path.is_file(), outside
        assert _snapshot_hooks(session.gethookproxy(path), names) == set(), outside


def _forbid_walk(monkeypatch) -> list:
    walks: list = []

    def walk(loop):
        walks.append(loop)
        return []
    monkeypatch.setattr(snap, "pending_futures", walk)
    return walks


async def _leak(sink, calls):
    """`calls` finished tasks left on `sink`, on the running loop."""
    loop = asyncio.get_running_loop()

    async def call():
        reply = loop.create_future()
        loop.call_soon(reply.set_result, None)
        await asyncio.wait({sink, reply}, return_when=asyncio.FIRST_COMPLETED)

    for _ in range(calls):
        await loop.create_task(call())


@pytest.mark.parametrize("constructor", ["create_future", "Future"])
def test_the_release_clears_a_session_loop_leak_without_a_walk(
        mock_server, pw_browser, monkeypatch, constructor):
    """The sink is created mid-module, so no earlier pass can know it."""
    loop = snap._PW_SESSION["loop"]
    sink = (loop.create_future() if constructor == "create_future"
            else asyncio.Future(loop=loop))
    try:
        pw_browser._sync(_leak(sink, 5))
        # The full walk, the independent measurement, sees the leak.
        assert snap.pw_finished_waiters() == (5 if _TRACKED else 0)
        with monkeypatch.context() as m:
            walks = _forbid_walk(m)
            released = snap.pw_release_finished_waiters()
        assert walks == []
        assert released == (5 if _TRACKED else 0)
        assert snap.pw_finished_waiters() == 0
    finally:
        sink.cancel()


def test_a_leak_is_left_for_the_hooks(mock_server, pw_browser):
    sink = _LEAK["sink"] = snap._PW_SESSION["loop"].create_future()
    pw_browser._sync(_leak(sink, 5))
    if _TRACKED:
        assert len(sink._asyncio_awaited_by) == 5


def test_the_hooks_released_the_previous_tests_leak(mock_server, pw_browser):
    sink = _LEAK["sink"]
    # Not a skip: run alone, this test has nothing to check and must say so.
    assert sink is not None, "run test_a_leak_is_left_for_the_hooks first"
    try:
        assert not sink.done()
        assert not getattr(sink, "_asyncio_awaited_by", None)
    finally:
        _LEAK["sink"] = None
        sink.cancel()


def test_the_recorder_is_removed_again():
    """Only the session browser's life carries the wrapper."""
    before = getattr(asyncio.futures, "future_add_to_awaited_by", None)
    with snap._record_awaited_futures():
        during = getattr(asyncio.futures, "future_add_to_awaited_by", None)
        assert (during is not before) == _TRACKED
    assert getattr(asyncio.futures, "future_add_to_awaited_by", None) is before


def test_a_nested_recorder_keeps_the_sessions_sinks(mock_server, pw_browser):
    """s203: the nested exit cleared the set the session recorder fills, so a
    sink that had already taken its waiters was never released."""
    sink = snap._PW_SESSION["loop"].create_future()
    try:
        pw_browser._sync(_leak(sink, 5))
        with snap._record_awaited_futures():
            pass
        assert (sink in snap._PW_SINKS) == _TRACKED
        assert snap.pw_release_finished_waiters() == (5 if _TRACKED else 0)
        assert snap.pw_finished_waiters() == 0
    finally:
        sink.cancel()
