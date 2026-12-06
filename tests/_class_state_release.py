"""RM-2132: release the state a test class's setup put on the class once that
class's tests are done.

unittest's setUpClass (and pytest's setup_class) store fixtures as CLASS
attributes, and a test module stays in sys.modules for the whole session, so
those attributes outlived their class in every xdist worker. In the DS suite
that is 408 `cls.snap = DataSnapshot.load()` sites at about 8 MB each:
measured +364 MB retained over 50 DS modules (tracemalloc, all of it json
decoding under DataSnapshot.load), roughly a gigabyte per worker by the end
of the run, never released.

Before a class's first setup its own attribute names are recorded; when its
class scope ends (the next item belongs to another class, or there is none)
every attribute setup added since is deleted. Dunder names are left alone.
A class whose tests come back later (a re-run, another distribution) is set
up again by pytest, so its setUpClass runs again and rebuilds what it needs.

Installed for both suites by the rootdir conftest.py; pinned by
tests/test_class_state_release_rm2132.py.
"""
from __future__ import annotations

import pytest

_DEFINED: dict[type, frozenset[str]] = {}


def _releasable(name: str) -> bool:
    return not (name.startswith("__") and name.endswith("__"))


def _class_of(item) -> type | None:
    return getattr(item, "cls", None)


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    cls = _class_of(item)
    if cls is not None and cls not in _DEFINED:
        # Before the class-scoped setup runs: what the class body defined.
        _DEFINED[cls] = frozenset(vars(cls))
    yield


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    yield
    cls = _class_of(item)
    if cls is None or cls not in _DEFINED:
        return
    if nextitem is not None and _class_of(nextitem) is cls:
        return
    for name in set(vars(cls)) - _DEFINED[cls]:
        if _releasable(name):
            try:
                delattr(cls, name)
            except (AttributeError, TypeError):
                pass
