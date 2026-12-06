"""
tests/test_class_state_release_rm2132.py
RM-2132: class state a test class builds in setUpClass / setup_class must not
outlive that class's tests.

Measured (tracemalloc, 50 DS test modules, gc.collect() before each
snapshot): +364 MB retained from json decoding, all of it DataSnapshot.load()
results kept as `cls.snap` on unittest classes (408 `cls.snap =
DataSnapshot.load()` sites in agents/daemon_slayer/tests). A test module stays
in sys.modules for the whole session, so its classes - and every attribute
setUpClass put on them - stayed alive in every xdist worker until the run
ended; one load is about 8 MB, so each worker carried roughly a gigabyte of
dead snapshots by the end of the DS suite.

tests/_class_state_release.py (installed by the rootdir conftest for both
suites) records a class's own attributes before its first setup and, when the
class's scope ends, removes the ones setup added. A class that is set up again
later runs its setUpClass again, so nothing it needs is lost.
"""
import pytest

pytest_plugins = ["pytester"]

PLUGIN = ("-p", "tests._class_state_release", "-p", "no:cacheprovider")

_SUITE = """
import unittest

import pytest


class Heavy(unittest.TestCase):
    keep = "defined in the body"

    @classmethod
    def setUpClass(cls):
        cls.snap = bytearray(1024)
        cls._private = [1, 2, 3]

    def test_one(self):
        assert len(self.snap) == 1024

    def test_two(self):
        assert self._private == [1, 2, 3]


class TestPlainStyle:
    @classmethod
    def setup_class(cls):
        cls.cache = {"k": "v"}

    def test_uses_cache(self):
        assert self.cache == {"k": "v"}


def test_heavy_state_was_released_after_its_class():
    assert not hasattr(Heavy, "snap")
    assert not hasattr(Heavy, "_private")
    assert Heavy.keep == "defined in the body"


def test_plain_class_state_was_released_after_its_class():
    assert not hasattr(TestPlainStyle, "cache")
"""

_REENTRY = """
import unittest


class Again(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.snap = object()

    def test_a(self):
        assert self.snap is not None

    def test_b(self):
        assert self.snap is not None


def test_between():
    assert not hasattr(Again, "snap")
"""


def test_setup_class_state_is_released_when_the_class_ends(pytester):
    pytester.makepyfile(test_suite=_SUITE)
    result = pytester.runpytest(*PLUGIN, "-q")
    result.assert_outcomes(passed=5)


def test_a_class_set_up_again_gets_its_state_back(pytester):
    # The order is forced with the node ids: test_a, then a test outside the
    # class (its scope ends, snap is released), then test_b (set up again).
    pytester.makepyfile(test_reentry=_REENTRY)
    result = pytester.runpytest(
        *PLUGIN, "-q",
        "test_reentry.py::Again::test_a",
        "test_reentry.py::test_between",
        "test_reentry.py::Again::test_b",
    )
    result.assert_outcomes(passed=3)


def test_the_rootdir_conftest_installs_it(request):
    import conftest as root_conftest

    from tests import _class_state_release as csr

    assert "tests._class_state_release" in root_conftest.pytest_plugins
    assert request.config.pluginmanager.is_registered(csr)


@pytest.mark.parametrize("name", ["__dict__", "__module__", "__doc__"])
def test_dunder_names_are_never_released(name):
    from tests import _class_state_release as csr

    assert not csr._releasable(name)
