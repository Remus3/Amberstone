"""P3: HTTPError objects built by tests are closed at teardown (no ResourceWarning)."""

from __future__ import annotations

import gc
import urllib.error
import warnings

from tests._httperror_close import Tracker


def test_tracker_closes_unclosed_httperror_without_warning():
    tracker = Tracker()
    tracker.install()
    try:
        err = urllib.error.HTTPError("http://x/", 404, "nf", {}, None)
        assert err in tracker.errors
    finally:
        tracker.uninstall()
    tracker.close_all()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        del err
        gc.collect()
    assert not [w for w in caught if issubclass(w.category, ResourceWarning)]
    assert tracker.errors == []


def test_uninstall_restores_original_init():
    orig = urllib.error.HTTPError.__init__
    tracker = Tracker()
    tracker.install()
    assert urllib.error.HTTPError.__init__ is not orig
    tracker.uninstall()
    assert urllib.error.HTTPError.__init__ is orig


def test_autouse_fixture_patch_is_live_inside_a_test():
    """Anchor: root conftest's close_httperrors_between_tests must be active."""
    assert urllib.error.HTTPError.__init__.__name__ == "_init"
    assert urllib.error.HTTPError.__module__ == "urllib.error"
