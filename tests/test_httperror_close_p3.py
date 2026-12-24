"""P3: HTTPError objects built by tests are closed at teardown (no ResourceWarning)."""

from __future__ import annotations

import gc
import sys
import threading
import urllib.error
import urllib.request
import warnings
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests._httperror_close import Tracker

# tempfile's closer, which every HTTPError body sits in, warns about an implicit
# close only from Python 3.14 on. Before that it closes the body in silence.
_STDLIB_WARNS = sys.version_info >= (3, 14)


@pytest.mark.parametrize("close", [True, False], ids=["closed", "control-not-closed"])
def test_tracker_closes_unclosed_httperror_without_warning(close, close_httperrors_between_tests):
    """RM-2285: the autouse tracker saw the error too, so it never died here and could not warn.

    The body's own state is the proof on every Python; hosted CI runs 3.12,
    where an unclosed error gives no warning.
    """
    outer = close_httperrors_between_tests
    tracker = Tracker()
    tracker.install()
    try:
        err = urllib.error.HTTPError("http://x/", 404, "nf", {}, None)
        assert any(e is err for e in tracker.errors)
    finally:
        tracker.uninstall()
    outer.errors[:] = [e for e in outer.errors if e is not err]
    if close:
        tracker.close_all()
        assert tracker.errors == []
    else:
        tracker.errors.clear()
    assert err.fp.closed is close
    with warnings.catch_warnings(record=True):
        warnings.simplefilter("always")
        gc.collect()  # garbage of earlier tests is not this test's subject
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        del err
        gc.collect()
    leaks = [str(w.message) for w in caught if issubclass(w.category, ResourceWarning)]
    assert bool(leaks) is (_STDLIB_WARNS and not close), leaks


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


class _NotFound(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - http.server name
        self.send_error(404)

    def log_message(self, fmt, *args):
        pass


def _ask_for_a_404(port, tracker):
    """In its own frame, so the error dies with it once the tracker forgets it."""
    with pytest.raises(urllib.error.HTTPError) as err:
        urllib.request.urlopen(f"http://127.0.0.1:{port}/nope", timeout=5)
    assert err.value.code == 404
    assert any(e is err.value for e in tracker.errors)


@pytest.mark.parametrize("close", [True, False], ids=["closed", "control-not-closed"])
def test_a_real_404_leaves_no_open_socket_once_the_tracker_closes(
        close, close_httperrors_between_tests):
    """RM-2200: a 404 from a loopback server holds the client socket until it is closed.

    This is the shape in test_ds_matchdb_mcp_server.py, test_replay_session.py and
    test_release_qa_rel8.py. The control drops the error unclosed and must be seen.
    """
    tracker = close_httperrors_between_tests
    server = HTTPServer(("127.0.0.1", 0), _NotFound)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with warnings.catch_warnings(record=True):
            warnings.simplefilter("always")
            gc.collect()  # garbage of earlier tests is not this test's subject
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            _ask_for_a_404(server.server_port, tracker)
            if close:
                tracker.close_all()
            else:
                tracker.errors.clear()
            gc.collect()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    sockets = [str(w.message) for w in caught if "unclosed <socket" in str(w.message)]
    assert bool(sockets) is not close, sockets
