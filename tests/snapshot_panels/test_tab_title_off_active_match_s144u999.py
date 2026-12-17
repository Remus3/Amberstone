"""S144-U-999: off the Active Match view, the browser tab title drops the
game clock instead of freezing on its last in-game words.

tests/snapshot_panels/test_tab_title_off_active_match_s144u999.py

web/js/main.js renderHeader authors document.title as
"RC . <champion> . <MODE> . <clock>" (S144-U-991: the clock is the header
pill's own words). Off the Active Match view (Home, History, Session, Post
Game Review ...) and in the client mode, renderHeader hides the in-game
pills, blanks the clock pill and returns early, BEFORE the title line, so
nothing re-wrote the title. Measured on HEAD before the fix with
fixtures/sr.json: the tab kept "RC . Jinx . SR . 5:30" on every other view,
and still read 5:30 after the feed's clock moved to 16:39 (game_time_s
999), while the header beside it showed no clock at all. The tab named a
clock the page no longer had, and it went stale.

The contract pinned here:

- leaving Active Match during a game re-titles the tab to the mode
  baseline "RC . <MODE>" (the words setMode stamps on a mode flip, item
  201), on Home and on History;
- a moved feed clock on that view leaves the title on the baseline (no
  clock comes back) and the <title> element takes no write over a window
  with at least one /api/state tick read (else the test fails as
  unmeasured);
- positive control: going back to Active Match restores the full
  "RC . <champion> . <MODE> . <clock>" title with the moved clock.

Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from playwright.sync_api import TimeoutError as PwTimeout

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_DOT = " \u00b7 "
_BASE = _DOT.join(["RC", "SR"])

_POLLS = """(() => {
  const f = window.fetch;
  window.__u999_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u999_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

# Count writes into <title> (its text node swaps); records are buffered in
# the callback, as S144-U-984 measured a no-op callback drops them.
_WATCH = """() => {
  const t = document.querySelector('head > title');
  const st = window.__u999 = {writes: 0, seen: []};
  const obs = new MutationObserver((recs) => {
    for (const r of recs) {
      st.writes++;
      if (st.seen.length < 8) st.seen.push(document.title);
    }
  });
  obs.observe(t, {subtree: true, childList: true, characterData: true});
  window.__u999_obs = obs;
}"""

_TAKE = "(() => { window.__u999_obs.takeRecords(); return window.__u999; })()"


def _sr() -> dict:
    data = json.loads((_FIX / "sr.json").read_text(encoding="utf-8"))
    assert data["coach"]["game_time_s"] == 330, data["coach"].get("game_time_s")
    assert data["coach"]["champion"] == "Jinx", data["coach"].get("champion")
    return data


def _open(pw_browser, mock_server, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.goto(mock_server.url + "/#active-match", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function(
        "document.body.dataset.mode === 'sr'"
        " && document.body.dataset.view === 'active-match'"
        f" && document.title === {json.dumps(_DOT.join(['RC', 'Jinx', 'SR', '5:30']))}",
        timeout=15_000,
    )
    return ctx, page, errors


def _leave_to(page, view: str) -> None:
    page.evaluate(f"location.hash = {json.dumps(view)}")
    page.wait_for_function(f"document.body.dataset.view === {json.dumps(view)}", timeout=10_000)
    # Measured on HEAD: without the fix the title never leaves the in-game
    # words, so this wait is the red half (it times out at 15 s).
    try:
        page.wait_for_function(f"document.title === {json.dumps(_BASE)}", timeout=15_000)
    except PwTimeout:
        pass


@pytest.mark.parametrize("view", ["home", "history"])
def test_leaving_active_match_drops_the_clock(view, mock_server, pw_browser):
    data = _sr()
    ctx, page, errors = _open(pw_browser, mock_server, data)
    try:
        _leave_to(page, view)
        left = page.evaluate("document.title")
        # The feed's clock moves on while the operator reads another view.
        moved = copy.deepcopy(data)
        moved["coach"]["game_time_s"] = 999
        mock_server._store["data"] = moved
        page.evaluate(_WATCH)
        polls0 = page.evaluate("window.__u999_polls")
        page.wait_for_timeout(7000)
        polls = page.evaluate("window.__u999_polls") - polls0
        seen = page.evaluate(_TAKE)
        after = page.evaluate("document.title")
        clock = page.evaluate("(document.getElementById('game-time-val') || {}).textContent.trim()")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{view}]: {errors[:3]}"
    assert left == _BASE, f"[{view}] tab title after leaving Active Match: {left!r}"
    assert polls >= 1, f"[{view}] no /api/state tick in the window, so nothing was measured"
    assert clock == "", f"[{view}] premise: the header clock is blank off Active Match, got {clock!r}"
    assert after == _BASE, f"[{view}] tab title after the clock moved: {after!r}"
    assert seen["writes"] == 0, f"[{view}] {seen['writes']} <title> writes over {polls} ticks: {seen['seen']}"


def test_back_on_active_match_restores_the_clock(mock_server, pw_browser):
    data = _sr()
    ctx, page, errors = _open(pw_browser, mock_server, data)
    try:
        _leave_to(page, "home")
        left = page.evaluate("document.title")
        moved = copy.deepcopy(data)
        moved["coach"]["game_time_s"] = 999
        mock_server._store["data"] = moved
        page.evaluate("location.hash = 'active-match'")
        want = _DOT.join(["RC", "Jinx", "SR", "16:39"])
        page.wait_for_function(f"document.title === {json.dumps(want)}", timeout=20_000)
        got = page.evaluate("document.title")
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert left == _BASE, f"tab title after leaving Active Match: {left!r}"
    assert got == want, got
