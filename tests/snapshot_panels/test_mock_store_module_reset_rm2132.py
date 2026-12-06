"""
tests/snapshot_panels/test_mock_store_module_reset_rm2132.py
RM-2132: no snapshot module may read the mock-server state another module
left behind. The session-scoped server's store is reset to a fresh server's
store at the start of every module (conftest _mock_store_starts_clean).
"""
from tests.snapshot_panels.conftest import _MockServer, reset_mock_stores


def test_reset_store_restores_a_fresh_servers_store_in_place():
    srv = _MockServer()
    fresh = dict(srv._store)
    held = srv._store  # the dict the request handler serves from
    srv._store["data"] = {"mode_key": "tft", "tft": {"stage": "3-2"}}
    srv.set_draft_elo({"ok": True})
    # A key a previous module would leave behind that reset_store() does not
    # itself rewrite: only store.clear() can remove it (verifier mutation: a
    # no-op clear used to pass because update() rewrote both known keys).
    srv._store["leftover_extra"] = {"stale": True}
    srv.reset_store()
    assert srv._store is held
    assert "leftover_extra" not in srv._store
    assert srv._store == fresh == {"data": {}, "draft_elo": None}


def test_every_snapshot_module_starts_with_a_clean_store(request):
    # autouse at module scope for every item under tests/snapshot_panels
    assert "_mock_store_starts_clean" in request.fixturenames
    fixturedefs = request._fixturemanager.getfixturedefs(
        "_mock_store_starts_clean", request.node)
    assert fixturedefs and fixturedefs[-1].scope == "module"


def test_a_live_server_left_dirty_is_reset(mock_server):
    mock_server._store["data"] = {"mode_key": "tft"}
    mock_server.set_draft_elo({"ok": True})
    mock_server._store["leftover_extra"] = {"stale": True}
    reset_mock_stores()
    assert mock_server._store == {"data": {}, "draft_elo": None}
