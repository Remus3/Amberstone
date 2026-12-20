"""S144-U-986: the header champion pill is written only when it changes.

tests/snapshot_panels/test_champion_pill_write_once_s144u986.py

#champion-pill (web/index.html header row 1) is drawn by
web/js/main.js setChampionPill from two writers:

- renderHeader, on every /api/state tick (the 2 s poll and the SSE
  stream), calls setChampionPill(p.champion, "live") whenever the feed
  names a champion;
- refreshChampionFallback, every 15 s while no live champion is named,
  paints the /api/locked-champion answer, "-" for an answered no-champion,
  or a "fallback unavailable" title for a failed ask.

With nothing changed, every one of those calls ran innerHTML = "" and built
a new portrait <img> and name <span>, then re-set the className and the
title. The portrait was a new image request every tick (the dashboard
answers Cache-Control no-store, so nothing is reused) - and an <img> loads
even while the pill is display:none, so the request ran in every view.
The "-" path swapped its text node and re-set class and title every 15 s,
and a failing ask re-wrote the same title every 15 s.

The contract pinned here:

- live, over a 7 s window (at least one /api/state tick read in it, else
  the test fails as unmeasured) with a still feed: no node added to or
  removed from the pill, no text swapped, no class or title written, no
  request for that champion's portrait, the same portrait and name nodes at
  the end as at the start, and the same paint;
- fallback, on Playwright's clock over two more 15 s asks: an answered
  no-champion, a repeated fallback champion and a still-failing ask take no
  write, and a drawn portrait is the same node throughout (the home view's
  own panels fetch champion portraits, so the request log is not read
  there);
- positive control: a changed live champion rebuilds the pill once (one
  portrait request for the new champion), then holds; a first failed ask
  still writes its "fallback unavailable" title once.

Champion names are public champion names; synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURES = Path(__file__).parent / "fixtures"

# fixture -> the champion its coach block names.
_LIVE = {"sr": "Jinx", "aram": "Vayne", "arena": "Garen"}

_POLLS = """(() => {
  const f = window.fetch;
  window.__u986_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u986_polls++;
    return f.call(this, u, ...rest);
  };
})();"""

# Buffer the records in the callback and mark the start nodes.
_WATCH = """() => {
  const pill = document.getElementById('champion-pill');
  const st = window.__u986 = {n: 0, keys: {}, samples: []};
  const img = pill.querySelector('img');
  const name = pill.querySelector('.champ-name');
  if (img) img.__u986 = 1;
  if (name) name.__u986 = 1;
  new MutationObserver((recs) => {
    for (const r of recs) {
      const t = r.target instanceof Element ? r.target : r.target.parentElement;
      const key = (t === pill ? 'pill' : t.className) + ':' + r.type
        + (r.attributeName ? '[' + r.attributeName + ']' : '');
      st.n++;
      st.keys[key] = (st.keys[key] || 0) + 1;
      if (st.samples.length < 10) st.samples.push(key);
    }
  }).observe(pill, {subtree: true, childList: true, characterData: true,
                    attributes: true, attributeFilter: ['class', 'title', 'src']});
}"""

_PAINT = """() => {
  const p = document.getElementById('champion-pill');
  const img = p.querySelector('img');
  const name = p.querySelector('.champ-name');
  return {
    text: p.textContent.replace(/\\s+/g, ' ').trim(),
    cls: p.className,
    title: p.title,
    src: img ? img.getAttribute('src') : null,
    sameImg: img ? img.__u986 === 1 : null,
    sameName: name ? name.__u986 === 1 : null,
  };
}"""


def _state(name: str) -> dict:
    return json.loads((_FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def _portraits(page) -> list[str]:
    seen: list[str] = []
    page.on("request", lambda r: seen.append(r.url) if "/img/champion/" in r.url else None)
    return seen


def _open_live(pw_browser, mock_server, data: dict):
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    reqs = _portraits(page)
    page.goto(mock_server.url + "/?ui_mock=1&mode=sr#active-match", wait_until="domcontentloaded", timeout=15_000)
    page.wait_for_function("window.__u986_polls >= 2", timeout=15_000)
    page.wait_for_timeout(1500)
    return ctx, page, errors, reqs


@pytest.mark.parametrize("fixture", sorted(_LIVE))
def test_still_live_pill_takes_no_write(fixture, mock_server, pw_browser):
    champ = _LIVE[fixture]
    ctx, page, errors, reqs = _open_live(pw_browser, mock_server, _state(fixture))
    try:
        page.evaluate(_WATCH)
        start = page.evaluate(_PAINT)
        n0 = len(reqs)
        polls0 = page.evaluate("window.__u986_polls")
        page.wait_for_timeout(7000)
        polls = page.evaluate("window.__u986_polls") - polls0
        seen = page.evaluate("window.__u986")
        end = page.evaluate(_PAINT)
        fetched = reqs[n0:]
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{fixture}]: {errors[:3]}"
    assert polls >= 1, f"[{fixture}] no /api/state tick in the window, so nothing was measured"
    assert start["text"] == champ, f"[{fixture}] the live champion did not paint: {start}"
    assert start["cls"] == "champion-pill", start
    assert start["title"] == "champion - via live", start
    assert start["src"] and start["src"].endswith(f"/img/champion/{champ}.png"), start
    assert seen["n"] == 0, f"[{fixture}] {seen['n']} pill writes on a still feed: {seen['keys']}"
    # Scoped to this champion's portrait: other panels draw other portraits.
    mine = [u for u in fetched if u.endswith(f"/img/champion/{champ}.png")]
    assert mine == [], f"[{fixture}] the portrait was fetched again on a still feed: {mine}"
    assert end["sameImg"] is True and end["sameName"] is True, (start, end)
    assert end == start, (start, end)


def test_changed_live_champion_rebuilds_once_then_holds(mock_server, pw_browser):
    data = _state("sr")
    ctx, page, errors, reqs = _open_live(pw_browser, mock_server, data)
    try:
        page.evaluate(_WATCH)
        n0 = len(reqs)
        moved = copy.deepcopy(data)
        moved["coach"]["champion"] = "Ahri"
        mock_server._store["data"] = moved
        page.wait_for_function(
            "(document.querySelector('#champion-pill .champ-name') || {}).textContent === 'Ahri'",
            timeout=10_000,
        )
        page.wait_for_timeout(4500)
        seen = page.evaluate("window.__u986")
        end = page.evaluate(_PAINT)
        fetched = reqs[n0:]
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors: {errors[:3]}"
    assert end["src"].endswith("/img/champion/Ahri.png"), end
    assert end["cls"] == "champion-pill" and end["title"] == "champion - via live", end
    assert len(fetched) == 1 and fetched[0].endswith("/img/champion/Ahri.png"), fetched
    # One rebuild: the two old children out, the two new ones in, and nothing
    # else (class and title did not change).
    assert seen["keys"] == {"pill:childList": 3}, seen


_OK_A = {"champion": "Jinx", "source": "lcu", "fetched_at_epoch": 1}
_NONE = {"champion": None, "source": "none", "fetched_at_epoch": 3}
_TITLE_A_STALE = "champion - via lcu - last known, fallback unavailable - retrying"


class _Fallback:
    """A dashboard page with no live champion whose /api/locked-champion asks
    are answered from plan (the last entry repeats), on Playwright's clock."""

    def __init__(self, mock_server, pw_browser, plan):
        self.plan = list(plan)
        self.asks = 0
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/api/locked-champion", self._answer)
        page.goto(mock_server.url + "/?ui_mock=1#home", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
        page.wait_for_timeout(300)

    def _answer(self, route, _request):
        self.asks += 1
        step = self.plan[min(self.asks - 1, len(self.plan) - 1)]
        if step == "fail":
            route.fulfill(status=502, content_type="application/json", body='{"error": "synthetic"}')
            return
        route.fulfill(status=200, content_type="application/json", body=json.dumps(step))

    def step(self, ms: int) -> None:
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(30)
        self.page.wait_for_timeout(400)

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


# plan, the paint it settles on (text, class, title) after two asks.
_PLANS = {
    "no-champion": ((_NONE,), ("-", "champion-pill stale", "champion - none identified")),
    "same-fallback": ((_OK_A,), ("Jinx", "champion-pill fallback", "champion - via lcu")),
    "still-failing": ((_OK_A, "fail"), ("Jinx", "champion-pill fallback", _TITLE_A_STALE)),
}


@pytest.mark.parametrize("case", sorted(_PLANS))
def test_still_fallback_pill_takes_no_write(case, mock_server, pw_browser):
    plan, want = _PLANS[case]
    pg = _Fallback(mock_server, pw_browser, plan)
    try:
        pg.step(16_000)  # the kick plus the 15 s ask
        asks0 = pg.asks
        pg.page.evaluate(_WATCH)
        start = pg.page.evaluate(_PAINT)
        pg.step(30_000)  # two more asks with the same answer
        asks = pg.asks - asks0
        seen = pg.page.evaluate("window.__u986")
        end = pg.page.evaluate(_PAINT)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors [{case}]: {pg.errors[:3]}"
    assert asks0 >= 2 and asks >= 2, f"[{case}] asks before {asks0}, in the window {asks}"
    assert (start["text"], start["cls"], start["title"]) == want, (case, start)
    assert seen["n"] == 0, f"[{case}] {seen['n']} pill writes on a still answer: {seen['keys']}"
    # The home view's own panels fetch champion portraits (Jinx among them),
    # so the request log cannot be scoped here: the pill's portrait is the
    # same node, and no node was added to the pill, so it asked nothing.
    if want[0] == "Jinx":
        # A pill painted by an answer that landed before the champion index
        # loaded has no portrait (still-failing never gets another answer).
        if start["src"] is not None:
            assert end["src"].endswith("/img/champion/Jinx.png"), end
            assert end["sameImg"] is True, (case, end)
        assert end["sameName"] is True, (case, end)
    else:
        assert end["src"] is None and end["sameName"] is None, (case, end)
    assert end == start, (case, start, end)


def test_first_failed_ask_still_writes_its_title_once(mock_server, pw_browser):
    pg = _Fallback(mock_server, pw_browser, (_OK_A, "fail"))
    try:
        pg.step(1_000)  # the kick answered: the Jinx fallback pill
        pg.page.evaluate(_WATCH)
        before = pg.page.evaluate(_PAINT)
        pg.step(15_000)  # the first failed ask
        seen = pg.page.evaluate("window.__u986")
        after = pg.page.evaluate(_PAINT)
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert before["title"] == "champion - via lcu", before
    assert after["title"] == _TITLE_A_STALE, after
    assert after["text"] == "Jinx" and after["sameImg"] in (True, None), after
    assert seen["keys"] == {"pill:attributes[title]": 1}, seen
