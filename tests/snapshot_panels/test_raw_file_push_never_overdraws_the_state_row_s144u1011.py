"""S144-U-1011: a raw coach-file push never draws over the /api/state row.

tests/snapshot_panels/test_raw_file_push_never_overdraws_the_state_row_s144u1011.py

The :8891 socket broadcasts every watched coach file as it is on disk
(agents/agent2_backend/file_ingest.py WATCHED), under the file's own mode tag.
/api/state serves the same file merged with the live block, the TFT round file
and the resolved mode. main.js drew both. One push of the TFT engine's file took
the board, the lobby and the placement off the dashboard, and a write to the SR
file during an ARAM game turned the whole page to SR.

Fix: main.js skips a "state" push while an /api/state row is under 20 s old
(web/js/lib/idempotent_render.js rawPushSuperseded). With no such row the push
still draws. The age limit itself is pinned by raw_push_superseded.test.mjs.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import pytest

from agents.agent2_backend import file_ingest
from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_live_feed_stall_holds_the_game_s144u1005 import _row, _serve
from tests.snapshot_panels.test_tft_round_file_rides_out_lcu_blink_s144u1010 import _live

_TICK_MS = 20_000
_PANES = ("am-sub", "am-call-body", "am-build-body", "am-map-body", "mode-pill")
# Keeps the stubbed sockets so a test can deliver an envelope the way :8891 does.
_WS_SPY = """
(() => {
  const Stub = window.WebSocket;
  window.__rcSockets = [];
  const Spy = function (url) { const s = new Stub(url); window.__rcSockets.push(s); return s; };
  Object.assign(Spy, { CONNECTING: 0, OPEN: 1, CLOSING: 2, CLOSED: 3 });
  window.WebSocket = Spy;
})();
"""
_PUSH = "(env) => window.__rcSockets.at(-1).onmessage({ data: JSON.stringify(env) })"
_READ = """(ids) => Object.fromEntries([['mode', document.body.dataset.mode], ...ids.map(
  (id) => [id, (document.getElementById(id)?.innerText || '').replace(/\\s+/g, ' ').trim()])])"""
# One call: onState draws inside onmessage, and a pane that fills in on its own
# (the build card's fetch) cannot land between the two reads.
_READ_PUSH_READ = f"""([ids, env]) => {{
  const read = {_READ};
  const before = read(ids);
  ({_PUSH})(env);
  return [before, read(ids)];
}}"""

# The keys the TFT engine and the TFT screen reader write, synthetic values.
_TFT_COACH_FILE = {
    "mode": "tft", "game_time_s": 1040.0, "stage": 3, "round": 5, "level": None, "gold": None,
    "health": 62, "stage_round": "3-5", "alive_others": 7, "board_str": "", "action": "",
}  # fmt: skip
_TFT_LIVE_FILE = {
    "mode": "tft", "stage_round": "3-5", "level": 6, "hp": 62, "board_units": [], "bench_units": [],
    "shop_units": [], "traits_active": [], "augments": [], "comp": "", "build": "", "degraded": False,
}  # fmt: skip


def _envelope(source: str, payload: dict) -> dict:
    """Build the broadcast envelope, with the mode tag file_ingest gives this file."""
    mode = {label: tag for label, _, tag in file_ingest.WATCHED}[source]
    return {"type": "state", "source": source, "mtime": 1.0, "mode": mode, "payload": payload}


def _open(pw_browser, mock_server, data: dict, *, api_up: bool = True):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_WS_SPY)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    if not api_up:
        page.route("**/api/state", lambda route: route.abort())
        page.route("**/api/state-stream", lambda route: route.abort())
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


@pytest.mark.parametrize(
    ("row", "source", "payload", "premise"),
    [
        (_live("1/1/1"), "tft_coaching_data.json", _TFT_COACH_FILE, "5th of 8"),
        (_live("1/1/1"), "tft_live_data.json", _TFT_LIVE_FILE, "5th of 8"),
        (
            _row("aram_served.json", "aram", "1/1/1"),
            "coaching_data.json",
            {"mode": "sr", "champion": "Jinx", "action": ""},
            "ARAM",
        ),
    ],
    ids=["tft-coach-file", "tft-live-file", "sr-file-in-aram"],
)
def test_a_raw_file_push_leaves_the_state_row_on_screen(mock_server, pw_browser, row, source, payload, premise):
    marker = {**row, "coach": {**row["coach"], "kda": "1/1/2"}}
    ctx, page, errors = _open(pw_browser, mock_server, row)
    try:
        _serve(page, mock_server, marker)
        before, after = page.evaluate(_READ_PUSH_READ, [_PANES, _envelope(source, payload)])
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert premise in before["am-sub"], f"premise: the served row is painted: {before}"
    assert after == before


def test_with_no_state_row_the_push_still_draws(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _live("1/1/1"), api_up=False)
    try:
        page.wait_for_function("() => (window.__rcSockets.at(-1) || {}).onmessage", timeout=_TICK_MS)
        page.evaluate(_PUSH, _envelope("tft_live_data.json", _TFT_LIVE_FILE))
        drawn = page.evaluate(_READ, _PANES)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert drawn["mode"] == "tft", drawn
    assert drawn["am-sub"].startswith("TFT - "), drawn
