"""RM-2045: a late /api/mains reply must not paint over rows drawn from state.

tests/snapshot_panels/test_lobby_mains_late_reply_rm2045.py

web/js/main.js `_renderMains` has two sources for the YOUR MAINS rows: the state
envelope's lcu.main_champs and the /api/mains hydrate. When the champion index
lands before the first state envelope, the render finds no lcu.main_champs and
fires the hydrate; if the state then lands and draws its rows, the reply that
arrives afterwards used to draw its own (here empty) list over them, leaving the
placeholder until the next state poll seconds later (measured in
test_lobby_mains_top8_narrow_reflow.py, RM-2041, which worked around it by making
the mock answer the same four rows).

Held-route harness: the test owns the order of arrival. /api/state is held
until the hydrate request is in flight, released, and only after its rows are
drawn is the /api/mains reply answered. Later state polls are held too, so the
only thing that can repaint the list is the late reply under test.

S144-U-882: both tests load the LIVE page (/#lobby), not ?ui_mock=1. Since
S144-U-797 the mock page paints lobby.json main_champs and never asks
/api/mains (pinned in test_lobby_mains_ui_mock_fixture_s144u797.py), so under
?ui_mock=1 the race test found no hydrate to hold and failed, and the live-path
test passed on the fixture's own four rows without reading its reply. The
live-path test now also asserts its reply was asked for.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_lobby_mains_top8_narrow_reflow import _MAINS

_ROWS = "#lv-mainchamps-list .lv-mc-copy"
_LATE_EMPTY = json.dumps({"ok": True, "puuid": "", "main_champs": []})
_LIVE_REPLY = json.dumps({"ok": True, "puuid": "",
                          "main_champs": _MAINS["champions"]})


def _page(pw_browser):
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    return ctx, page, errors


def _rows(page):
    return page.evaluate(f"() => document.querySelectorAll({_ROWS!r}).length")


def test_late_empty_reply_does_not_overwrite_state_rows(mock_server, pw_browser):
    mock_server._store["data"] = {"lcu": {"main_champs": _MAINS}}
    ctx, page, errors = _page(pw_browser)
    held_state: list = []
    held_mains: list = []
    gate = {"state_open": False}

    def on_state(route):
        if gate["state_open"] and not held_state:
            route.continue_()  # exactly one envelope reaches the page
            held_state.append(None)
        else:
            held_state.append(route)

    page.route("**/api/state*", on_state)
    page.route("**/api/mains*", lambda route: held_mains.append(route))
    try:
        page.goto(mock_server.url + "/#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'lobby'",
                               timeout=10_000)
        # The hydrate is in flight, with no state yet: the race's first half.
        for _ in range(100):
            if held_mains:
                break
            page.wait_for_timeout(100)
        assert held_mains, "the /api/mains hydrate never fired (non-vacuous)"
        assert _rows(page) == 0, "no rows may be drawn before the state lands"

        gate["state_open"] = True
        # Prod the next held state poll through if one is already waiting.
        for r in list(held_state):
            if r is not None:
                held_state.clear()
                held_state.append(None)
                r.continue_()
                break
        page.wait_for_function(
            f"document.querySelectorAll({_ROWS!r}).length === 4", timeout=15_000)

        # The late reply: empty, arriving after the state-drawn rows.
        held_mains[0].fulfill(status=200, body=_LATE_EMPTY,
                              content_type="application/json")
        page.wait_for_timeout(500)
        assert _rows(page) == 4, (
            "a late /api/mains reply painted over the rows drawn from "
            f"state (RM-2045): {_rows(page)} rows left")
        assert not errors, f"page errors: {errors[:3]}"
    finally:
        ctx.close()


def test_live_path_still_renders_from_the_hydrate(mock_server, pw_browser):
    """The server answers /api/mains only (no lcu.main_champs): rows render."""
    mock_server._store["data"] = {}
    ctx, page, errors = _page(pw_browser)
    asked: list[str] = []

    def on_mains(route):
        asked.append(route.request.url)
        route.fulfill(status=200, body=_LIVE_REPLY,
                      content_type="application/json")

    page.route("**/api/mains*", on_mains)
    try:
        page.goto(mock_server.url + "/#lobby",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            f"document.querySelectorAll({_ROWS!r}).length === 4",
            timeout=15_000)
        assert asked, "the rows did not come from the /api/mains hydrate"
        assert not errors, f"page errors: {errors[:3]}"
    finally:
        ctx.close()
