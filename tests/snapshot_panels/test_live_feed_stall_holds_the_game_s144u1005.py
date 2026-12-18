"""S144-U-1005: a live-feed stall mid-game is not the loading screen.

tests/snapshot_panels/test_live_feed_stall_holds_the_game_s144u1005.py

/api/state serves ``liveclient: {}`` whenever the relay's last frame is over
5 s old (dashboard/_liveclient.py liveclient_summary, ``snap.age_s > 5``), the
same row a :2999 mode serves on its loading screen. Both client readers took a
stall for the loading screen. Measured on HEAD in headless Chromium, a live tick
followed by a stalled one with the LCU still InProgress:
- dashboard, fixtures/aram_served.json: the CALL pane's idle line went from
  "running - live calls are off in game" to "running - no call this tick";
- dashboard, fixtures/sr.json (a coach payload the server has not blanked): the
  B4 client gate opened and painted RIGHT NOW / ACTION / NEXT mid-game;
- overlay: body[data-ovx-phase] went in-game -> loading and stripped the field
  to the loading set (the launcher, gauges and stats panel left the screen).

The hold is web/js/lib/live_directive_gate.js noteLiveFeed / liveFeedHeld, noted
once per tick by main.js onState. Its limits (release, modes, LCU blink) are
pinned by web/js/lib/live_directive_gate_feed_hold.test.mjs.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_TICK_MS = 20_000
_LIVE = {
    "game_time_s": 1110,
    "game_time": "18:30",
    "level": 13,
    "gold": 1450,
    "hp": 1500,
    "hp_max": 2100,
    "kda": "5/2/7",
    "cs": 142,
}
_CALL = "() => document.getElementById('am-call-body').textContent"


def _row(
    name: str,
    mode: str,
    kda: str,
    *,
    phase: str = "InProgress",
    live: bool = True,
) -> dict:
    data = copy.deepcopy(json.loads((_FIX / name).read_text(encoding="utf-8")))
    data["mode_key"] = mode
    data["lcu"] = dict(data.get("lcu") or {}, phase=phase)
    data["liveclient"] = dict(_LIVE) if live else {}
    # The row's own marker: the header paints it from the same state tick.
    data["coach"]["kda"] = kda
    return data


def _open(pw_browser, mock_server, data: dict, path: str):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + path, wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _serve(page, mock_server, data: dict) -> None:
    """Serve a row and wait until the page has painted that very row.

    Counting /api/state fetches is not enough: one overlay poller repaints
    neither the header nor the phase stamp.
    """
    mock_server._store["data"] = data
    page.wait_for_function(
        "(t) => document.getElementById('kda').textContent === t",
        arg=data["coach"]["kda"],
        timeout=_TICK_MS,
    )


def _wait_call(page, text: str) -> None:
    page.wait_for_function(
        "(t) => (document.getElementById('am-call-body')?.textContent || '').includes(t)",
        arg=text,
        timeout=_TICK_MS,
    )


def test_a_stall_keeps_the_idle_line_saying_live_calls_are_off(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _row("aram_served.json", "aram", "5/2/7"), "/#active-match")
    try:
        _wait_call(page, "live calls are off in game")
        _serve(page, mock_server, _row("aram_served.json", "aram", "5/2/8", live=False))
        stalled = page.evaluate(_CALL)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert "live calls are off in game" in stalled, stalled
    assert "no call this tick" not in stalled, stalled


def test_a_stall_never_opens_the_directive_gate_and_the_next_loading_screen_does(
    mock_server,
    pw_browser,
):
    live = _row("sr.json", "sr", "5/2/7")
    coach = live["coach"]
    directives = [coach[k] for k in ("immediate", "action", "next")]
    assert all(directives), "premise: the fixture coach is unblanked"
    ctx, page, errors = _open(pw_browser, mock_server, live, "/#active-match")
    try:
        _wait_call(page, coach["objective"])
        first = page.evaluate(_CALL)
        _serve(page, mock_server, _row("sr.json", "sr", "5/2/8", live=False))
        stalled = page.evaluate(_CALL)
        # The match ends and the next one loads: pre-game coaching is back.
        _serve(page, mock_server, _row("sr.json", "sr", "0/0/0", phase="GameStart", live=False))
        _serve(page, mock_server, _row("sr.json", "sr", "0/0/1", live=False))
        loading = page.evaluate(_CALL)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    for text in directives:
        assert text not in first, f"premise: the gate is closed while the feed is up: {first}"
        assert text not in stalled, f"a stall painted {text!r} mid-game: {stalled}"
        assert text in loading, f"the loading screen lost its coaching: {loading}"
    assert coach["objective"] in stalled, stalled


_FIELD = """async () => {
  const L = await import('/js/lib/overlay_layout.js');
  const out = [];
  for (const w of L._internals._registry().concat([L._internals.LAUNCHER])) {
    const el = document.querySelector(w.sel);
    if (el && !el.classList.contains('ovx-hidden')) out.push(w.id);
  }
  return {phase: document.body.dataset.ovxPhase, shown: out.sort()};
}"""


def test_a_stall_never_strips_the_overlay_to_its_loading_set(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _row("sr.json", "sr", "5/2/7"), "/?overlay=1#active-match")
    try:
        page.wait_for_function(
            "document.body.classList.contains('ovx-ready') && document.body.dataset.ovxPhase === 'in-game'",
            timeout=_TICK_MS,
        )
        first = page.evaluate(_FIELD)
        _serve(page, mock_server, _row("sr.json", "sr", "5/2/8", live=False))
        stalled = page.evaluate(_FIELD)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert "w-objgauges" in first["shown"], f"premise: a live-only widget is placed: {first}"
    assert stalled == first, f"a stall re-gated the field: {first} -> {stalled}"
