"""S144-U-1000: a view change repaints the header and the tab title at once,
instead of leaving them on the old view's words until the next state tick.

tests/snapshot_panels/test_header_on_view_change_s144u1000.py

web/js/main.js renderHeader gates the in-game header (the clock pill, CS,
WIN%, the tab title "RC . <champion> . <MODE> . <clock>") on the view: only
Active Match shows them (S144-U-999 re-titles the tab off that view). But
renderHeader ran only from onState, on a /api/state envelope, and applyView
never called it. So a view change left the header on the OLD view's words
until the next tick. Measured on HEAD before the fix with fixtures/sr.json:
in the same turn as the view change, leaving Active Match still showed the
"5:30" clock pill, the CS and WIN% pills and the tab "RC . Jinx . SR . 5:30";
coming back to Active Match showed a blank clock and the tab "RC . SR". The
s144u931 cycle measured the clock still blank 3 s after the return. Out of a
game the SSE stream is quiet, so the gap is the poll cadence (about 4 s).

The contract pinned here, read synchronously in the turn that changed the
view (so no state tick can land in between):

- leaving Active Match (by hash to Home, by the view menu to History) blanks
  the clock pill, hides the CS and WIN% pills and re-titles the tab "RC . SR";
- coming back to Active Match (by hash, by the view menu) restores the clock
  pill "5:30", shows the CS and WIN% pills and re-titles the tab
  "RC . Jinx . SR . 5:30" from the last state the page drove.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_DOT = " \u00b7 "
_BASE = _DOT.join(["RC", "SR"])
_FULL = _DOT.join(["RC", "Jinx", "SR", "5:30"])

# Read the header in the same turn as the view change. The hash route
# resolves in a hashchange listener registered after the app's own, so the
# app's applyView has run and no other task can have run in between. The
# menu route applies synchronously inside the click, so the read follows it
# directly.
_READ = """
const read = () => {
  const cs = document.getElementById('cs-pill');
  const win = document.getElementById('win-pill');
  return {
    view: document.body.dataset.view,
    title: document.title,
    clock: (document.getElementById('game-time-val') || {}).textContent,
    csHidden: !!cs && cs.classList.contains('hidden'),
    winHidden: !!win && win.classList.contains('hidden'),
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


def _sr() -> dict:
    data = json.loads((_FIX / "sr.json").read_text(encoding="utf-8"))
    coach = data["coach"]
    assert coach["game_time_s"] == 330, coach.get("game_time_s")
    assert coach["champion"] == "Jinx", coach.get("champion")
    assert coach["cs"] == 72 and coach["win_pct"] == 58, (coach.get("cs"), coach.get("win_pct"))
    return data


def _open(pw_browser, mock_server):
    mock_server._store["data"] = _sr()
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.mode === 'sr'"
        " && document.body.dataset.view === 'active-match'"
        f" && document.title === {json.dumps(_FULL)}"
        " && document.getElementById('game-time-val').textContent === '5:30'",
        timeout=15_000,
    )
    return ctx, page, errors


def _assert_off(got: dict, view: str) -> None:
    assert got["view"] == view, f"premise: the view changed to {view}, got {got['view']!r}"
    assert got["title"] == _BASE, f"[{view}] tab title in the turn of the change: {got['title']!r}"
    assert got["clock"] == "", f"[{view}] clock pill in the turn of the change: {got['clock']!r}"
    assert got["csHidden"], f"[{view}] the CS pill still shows in the turn of the change"
    assert got["winHidden"], f"[{view}] the WIN% pill still shows in the turn of the change"


def _assert_on(got: dict) -> None:
    assert got["view"] == "active-match", f"premise: back on Active Match, got {got['view']!r}"
    assert got["title"] == _FULL, f"tab title in the turn of the return: {got['title']!r}"
    assert got["clock"] == "5:30", f"clock pill in the turn of the return: {got['clock']!r}"
    assert not got["csHidden"], "the CS pill stays hidden in the turn of the return"
    assert not got["winHidden"], "the WIN% pill stays hidden in the turn of the return"


@pytest.mark.parametrize(("route", "view"), [("hash", "home"), ("menu", "history")])
def test_leaving_active_match_repaints_the_header_at_once(route, view, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        got = page.evaluate(_BY_HASH if route == "hash" else _BY_MENU, view)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    _assert_off(got, view)


@pytest.mark.parametrize("route", ["hash", "menu"])
def test_returning_to_active_match_repaints_the_header_at_once(route, mock_server, pw_browser):
    ctx, page, errors = _open(pw_browser, mock_server)
    try:
        left = page.evaluate(_BY_MENU, "history")
        # The header must really be in its off-view state before the return,
        # else the return reads the untouched in-game header and proves
        # nothing (measured: both return cases passed on HEAD without this).
        page.wait_for_function(
            f"document.title === {json.dumps(_BASE)}"
            " && document.getElementById('game-time-val').textContent === ''"
            " && document.getElementById('cs-pill').classList.contains('hidden')",
            timeout=15_000,
        )
        back = page.evaluate(_BY_HASH if route == "hash" else _BY_MENU, "active-match")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{route}]: {errors[:3]}"
    assert left["view"] == "history", f"premise: left to History, got {left['view']!r}"
    _assert_on(back)
