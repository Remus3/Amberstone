"""S144-U-1003: back on Active Match the header clock pill is the clock or
its "-" placeholder, never a blank pill, and never keeps the off-view
`.hidden` class.

tests/snapshot_panels/test_header_clock_pill_on_return_s144u1003.py

web/js/main.js renderHeader blanks the clock pill (#game-time-val "") and
adds `.hidden` to #game-time when the view is not Active Match (S144-U-999 /
S144-U-1000; header.css hides the pill off that view). Back on Active Match
it wrote the clock only when it had one (`if (_clock !== null)`) and never
took the class off. Measured on HEAD before the fix, in headless Chromium:

- the real recorded live TFT row (fixtures/tft_live_s134.json: TFT runs with
  nothing on :2999 and the coach row carries no clock) painted "-" on first
  load, but after one trip to History and back the pill was an EMPTY 107 px
  box, 9 s (two state ticks) later still empty - the static-pill placeholder
  (header.css "every header pill keeps its slot ... with a '-' placeholder")
  was lost until a reload;
- with a clock (fixtures/sr.json, "5:30") the pill kept the class
  "game-time hidden" while it showed the clock. `.game-time.hidden` has no
  rule today, so that half is a latent trap: the class says hidden on a
  shown pill, and any `.hidden` rule added for it would hide the live clock.

The contract pinned here, read in the same turn as the return (applyView
repaints the header synchronously, S144-U-1000), by hash and by the view
menu: the no-clock pill reads "-" and the clock pill reads "5:30", and
neither carries `.hidden`. A first load still reads "-" (the premise), and a
leave still blanks the pill (S144-U-1000 owns that half).

Synthetic values only (RM-906).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_DOT = " \u00b7 "

_READ = """
const read = () => {
  const pill = document.getElementById('game-time');
  const val = document.getElementById('game-time-val');
  return {
    view: document.body.dataset.view,
    mode: document.body.dataset.mode,
    clock: val ? val.textContent : null,
    hidden: !!pill && pill.classList.contains('hidden'),
    display: pill ? getComputedStyle(pill).display : null,
  };
};
"""

_BY_HASH = (
    "(view) => new Promise((resolve) => {"
    + _READ
    + "window.addEventListener('hashchange', () => resolve(read()), {once: true});"
    "location.hash = view;"
    "})"
)

_BY_MENU = (
    "(view) => {" + _READ + "document.querySelector('.view-menu-item[data-view=\"' + view + '\"]').click();"
    "return read();"
    "}"
)

_READ_NOW = "() => {" + _READ + "return read();}"

_STATE_TICK_MS = 20_000


def _wait_state_ticks(page, n: int) -> None:
    """Block until the page has fetched /api/state n more times."""
    for _ in range(n):
        with page.expect_response(
            lambda r: r.url.split("?")[0].endswith("/api/state"),
            timeout=_STATE_TICK_MS,
        ):
            pass


def _tft_live() -> dict:
    data = json.loads((_FIX / "tft_live_s134.json").read_text(encoding="utf-8"))
    coach = data.get("coach") or {}
    # Premise: the recorded row carries no clock anywhere renderHeader reads.
    assert data.get("mode_key") == "tft", data.get("mode_key")
    assert coach.get("game_time") is None and coach.get("game_time_s") is None, coach
    assert not data.get("liveclient"), "premise: TFT has nothing on :2999"
    return data


def _sr() -> dict:
    data = json.loads((_FIX / "sr.json").read_text(encoding="utf-8"))
    assert data["coach"]["game_time_s"] == 330, data["coach"].get("game_time_s")
    return data


_CASES = {
    # name: (fixture loader, body mode, the clock words on Active Match)
    "tft_no_clock": (_tft_live, "tft", "-"),
    "sr_clock": (_sr, "sr", "5:30"),
}


def _open(pw_browser, mock_server, case: str):
    load, mode, words = _CASES[case]
    mock_server._store["data"] = load()
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    # The first state tick has landed: the tab names the mode (a no-champion
    # TFT row titles "RC . TFT"; SR titles with its clock).
    want_title = _DOT.join(["RC", "TFT"]) if mode == "tft" else _DOT.join(["RC", "Jinx", "SR", "5:30"])
    page.wait_for_function(
        f"document.body.dataset.mode === {json.dumps(mode)}"
        " && document.body.dataset.view === 'active-match'"
        f" && document.title === {json.dumps(want_title)}",
        timeout=15_000,
    )
    return ctx, page, errors, words


def _leave(page) -> dict:
    left = page.evaluate(_BY_MENU, "history")
    # The header really is in its off-view state before the return, else the
    # return reads the untouched in-game pill and proves nothing.
    page.wait_for_function(
        "document.getElementById('game-time-val').textContent === ''"
        " && document.getElementById('game-time').classList.contains('hidden')",
        timeout=15_000,
    )
    return left


@pytest.mark.parametrize("case", sorted(_CASES))
def test_first_load_premise(case, mock_server, pw_browser):
    ctx, page, errors, words = _open(pw_browser, mock_server, case)
    try:
        got = page.evaluate(_READ_NOW)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{case}]: {errors[:3]}"
    assert got["clock"] == words, f"[{case}] first-load clock pill: {got['clock']!r}"
    assert not got["hidden"], f"[{case}] first-load clock pill carries .hidden"


@pytest.mark.parametrize("route", ["hash", "menu"])
@pytest.mark.parametrize("case", sorted(_CASES))
def test_clock_pill_after_a_return_to_active_match(case, route, mock_server, pw_browser):
    ctx, page, errors, words = _open(pw_browser, mock_server, case)
    try:
        left = _leave(page)
        back = page.evaluate(_BY_HASH if route == "hash" else _BY_MENU, "active-match")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{case}/{route}]: {errors[:3]}"
    assert left["view"] == "history", f"premise: left to History, got {left['view']!r}"
    assert back["view"] == "active-match", f"premise: back on Active Match, got {back['view']!r}"
    assert back["display"] != "none", f"[{case}/{route}] the clock pill is not drawn on Active Match"
    assert back["clock"] == words, (
        f"[{case}/{route}] clock pill in the turn of the return: {back['clock']!r}, want {words!r}"
    )
    assert not back["hidden"], f"[{case}/{route}] the shown clock pill keeps the off-view .hidden class"


def test_no_clock_pill_stays_placeholder_across_ticks(mock_server, pw_browser):
    """The return's "-" is not a one-turn paint the next state tick blanks."""
    ctx, page, errors, _ = _open(pw_browser, mock_server, "tft_no_clock")
    try:
        _leave(page)
        page.evaluate(_BY_HASH, "active-match")
        # Two /api/state fetches after the return, so at least one reply has
        # been handled by renderHeader before the read.
        _wait_state_ticks(page, 2)
        got = page.evaluate(_READ_NOW)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert got["view"] == "active-match", f"premise: still on Active Match, got {got['view']!r}"
    assert got["clock"] == "-", f"no-clock pill after the return plus ticks: {got['clock']!r}"
    assert not got["hidden"], "no-clock pill keeps .hidden after the return plus ticks"
