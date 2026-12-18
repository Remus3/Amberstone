"""Track every urllib.error.HTTPError built during a test and close it at teardown.

Python 3.14 backs an HTTPError created with fp=None by a tempfile; an error that
is never closed emits "ResourceWarning: Implicitly cleaning up <HTTPError 404>"
at an arbitrary later gc, i.e. inside whichever xdist test runs next (P3).
"""

from __future__ import annotations

import urllib.error

import pytest


class Tracker:
    def __init__(self) -> None:
        self.errors: list = []
        self._prev = None

    def install(self) -> None:
        tracker = self
        prev = self._prev = urllib.error.HTTPError.__init__

        def _init(err, *args, **kwargs):
            prev(err, *args, **kwargs)
            tracker.errors.append(err)

        urllib.error.HTTPError.__init__ = _init

    def uninstall(self) -> None:
        if self._prev is not None:
            urllib.error.HTTPError.__init__ = self._prev
            self._prev = None

    def close_all(self) -> None:
        errors, self.errors = self.errors, []
        for err in errors:
            try:
                err.close()
            except Exception:  # noqa: BLE001 - teardown must never raise
                pass


@pytest.fixture(autouse=True)
def close_httperrors_between_tests():
    """P3: close every HTTPError a test built (py3.14 tempfile-backed fp)."""
    tracker = Tracker()
    tracker.install()
    try:
        yield tracker
    finally:
        tracker.uninstall()
        tracker.close_all()
