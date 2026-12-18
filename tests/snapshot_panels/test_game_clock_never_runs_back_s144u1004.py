"""S144-U-1004: the game clock never runs backwards inside one game when the
live feed drops a tick.

tests/snapshot_panels/test_game_clock_never_runs_back_s144u1004.py

The header pill (web/js/main.js renderHeader, #game-time-val) and the Active
Match subtitle (web/js/panels/active_match.js _amSubClock, #am-sub) read the
live summary's game_time_s first and the coach's game_time_s second
(S144-U-726). The coach clock is the time of the coach's LAST write, so it
trails the game; and the server serves an EMPTY liveclient summary whenever
the relay's last frame is over 5 s old (dashboard/_liveclient.py
liveclient_summary, `snap.age_s > 5` returns {}). Measured on HEAD before the
fix, in headless Chromium, on the served Arena row (fixtures/arena_served.json,
coach 1107.7 s) with a summary-shaped live block at 1110 s: both read 18:30;
on the next tick with the live block empty both read 18:27 - the clock ran
three seconds BACK - and jumped forward again when the feed returned.

The contract pinned here:
- a tick with no live clock holds the last live clock of this mode while the
  coach clock trails it (header and subtitle agree);
- the coach clock takes over once it passes the held one;
- a "client" row between games forgets the hold, so the next game's first
  clock-less tick reads its own coach clock, not the last game's time.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_TICK_MS = 20_000

_READ = """() => ({
  clock: (document.getElementById('game-time-val') || {}).textContent,
  sub: (document.getElementById('am-sub') || {textContent: ''}).textContent.trim(),
  mode: document.body.dataset.mode,
})"""


def _arena(coach_s: float, live_s: int | None) -> dict:
    data = copy.deepcopy(json.loads((_FIX / "arena_served.json").read_text(encoding="utf-8")))
    assert data["mode_key"] == "arena" and data["lcu"]["phase"] == "InProgress", "premise: live Arena row"
    assert data["coach"]["game_time_s"] == pytest.approx(1107.7, abs=0.1), "premise: coach 18:27"
    data["coach"]["game_time_s"] = coach_s
    if live_s is None:
        # What the server serves while the relay frame is stale: an empty summary.
        data["liveclient"] = {}
    else:
        mm, ss = divmod(live_s, 60)
        data["liveclient"] = {"game_time_s": live_s, "game_time": f"{mm}:{ss:02d}"}
    return data


def _client() -> dict:
    data = json.loads((_FIX / "tft_live_s134_client.json").read_text(encoding="utf-8"))
    assert data["mode_key"] == "client", "premise: a between-games row"
    return data


def _open(pw_browser, mock_server, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    return ctx, page, errors


def _serve_and_wait(page, mock_server, data: dict, cond: str) -> dict:
    """Serve the next row, wait until the page has rendered it, read."""
    mock_server._store["data"] = data
    page.wait_for_function(cond, timeout=_TICK_MS)
    return page.evaluate(_READ)


def _ticks(page, n: int) -> None:
    for _ in range(n):
        with page.expect_response(
            lambda r: r.url.split("?")[0].endswith("/api/state"),
            timeout=_TICK_MS,
        ):
            pass


_LIVE = "document.getElementById('am-sub').dataset.amState === 'live'"


def test_live_then_stale_tick_holds_the_live_clock(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _arena(1107.7, 1110))
    try:
        page.wait_for_function(
            _LIVE + " && document.getElementById('game-time-val').textContent === '18:30'",
            timeout=_TICK_MS,
        )
        first = page.evaluate(_READ)
        mock_server._store["data"] = _arena(1107.7, None)
        # Two fetches after the swap, so at least one stale row was rendered.
        _ticks(page, 2)
        stale = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert first == {"clock": "18:30", "sub": "ARENA - Vayne - 18:30", "mode": "arena"}, first
    assert stale["clock"] == "18:30", f"header clock ran back on a stale tick: {stale}"
    assert stale["sub"] == "ARENA - Vayne - 18:30", f"subtitle clock ran back on a stale tick: {stale}"


def test_coach_clock_takes_over_once_it_passes_the_hold(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _arena(1107.7, 1110))
    try:
        page.wait_for_function(
            _LIVE + " && document.getElementById('game-time-val').textContent === '18:30'",
            timeout=_TICK_MS,
        )
        got = _serve_and_wait(
            page,
            mock_server,
            _arena(1121.4, None),
            "document.getElementById('game-time-val').textContent === '18:41'",
        )
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert got["sub"] == "ARENA - Vayne - 18:41", got


def test_a_client_row_between_games_forgets_the_hold(mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server, _arena(1107.7, 1110))
    try:
        page.wait_for_function(
            _LIVE + " && document.getElementById('game-time-val').textContent === '18:30'",
            timeout=_TICK_MS,
        )
        _serve_and_wait(page, mock_server, _client(), "document.body.dataset.mode === 'client'")
        _ticks(page, 1)
        # The next game: its first ticks carry a coach clock, no live feed yet.
        got = _serve_and_wait(
            page,
            mock_server,
            _arena(32.0, None),
            "document.body.dataset.mode === 'arena' && document.getElementById('game-time-val').textContent !== ''",
        )
        _ticks(page, 1)
        got = page.evaluate(_READ)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert got["clock"] == "0:32", f"the next game's clock reads the last game's hold: {got}"
