"""S144-U-989 / S144-U-988: Home portraits re-point in place when the
champions index lands late, and a portrait is shown again once its src
changes after a failed load.

tests/snapshot_panels/test_home_portraits_index_late_s144u989.py

S144-U-989. The Home RECENT cards (web/js/main.js `_homeRenderRecent`) and
Tonight's Pick (`_homeRenderCoach`) resolve a champion's portrait file id
through the champions index (web/js/lib/items_index.js, async, fires
"rc:champs-ready"). A Home paint that ran before the index landed drew the
raw name ("Kai'Sa.png", "Renata%20Glasc.png"); both 404, so each <img>'s
onerror hid it, and nothing re-drew them until the next 20 s Home tick.
MEASURED in s144 cycle 921 on the live path in headless runs.

S144-U-988. The pick portrait's onerror set visibility hidden and nothing
reset it, so after one failed pick portrait every later pick stayed
invisible until a reload.

The contract pinned here:

- with the index held back, the first paint draws raw-name portraits that
  fail and hide (the precondition, asserted); once the index is released,
  with the Home clock stopped (no tick can run), the RECENT portraits and
  the pick are re-pointed to their resolved files and shown again, IN PLACE:
  the same card nodes, no child added to or removed from the list, and a
  focused card keeps keyboard focus;
- the in-place re-point re-takes the RECENT sig, so two later Home ticks
  rebuild nothing and ask for no portrait;
- a pick whose portrait failed is shown again when the pick changes to a
  champion whose portrait loads; a pick that fails again hides again
  (control).

Champion names are public champion names; the live payloads reuse the
ui_mock Home fixture's own rows. Synthetic values only (RM-906).
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

ROOT = Path(__file__).resolve().parent.parent.parent
_HOME = json.loads((ROOT / "web" / "data" / "ui_mock" / "home.json").read_text(encoding="utf-8"))
CARDS = "#home-recent-list .home-recent-card"
# The champions index and the rename map ("renataglasc" -> "Renata") are
# both held, so the first paint resolves neither name.
# A raw display name in a portrait URL (apostrophe or space) has no file.
_RAW = re.compile(r"/img/champion/[^/?]*(%27|'|%20| )[^/?]*\.png")

_TICKS = """(() => {
  const si = window.setInterval;
  window.__u989_ticks = 0;
  window.setInterval = function (fn, ms, ...rest) {
    if (typeof fn === 'function' && fn.name === '_homeFetchAndRender') {
      const g = fn;
      fn = function (...a) { window.__u989_ticks++; return g.apply(this, a); };
    }
    return si.call(this, fn, ms, ...rest);
  };
})();"""

_WATCH = """(sel) => {
  const st = window.__u989 = {n: 0};
  document.querySelectorAll(sel).forEach((c) => { c.__u989 = 1; });
  new MutationObserver((recs) => {
    for (const r of recs) st.n += r.addedNodes.length + r.removedNodes.length;
  }).observe(document.getElementById('home-recent-list'), {subtree: true, childList: true});
}"""

_PAINT = """(sel) => {
  const cards = [...document.querySelectorAll(sel)];
  const img = document.getElementById('home-coach-pick-img');
  const file = (i) => (i.getAttribute('src') || '').split('/').pop();
  return {
    files: cards.map((c) => file(c.querySelector('img.home-recent-img'))),
    hidden: cards.map((c) => c.querySelector('img.home-recent-img').style.visibility === 'hidden'),
    same: cards.map((c) => c.__u989 === 1),
    pick: file(img),
    pickHidden: img.style.visibility === 'hidden',
    focusSame: document.activeElement === cards[1],
  };
}"""

_RAW_HIDDEN = """(live) => {
  const imgs = [...document.querySelectorAll('#home-recent-list img.home-recent-img')];
  const pick = document.getElementById('home-coach-pick-img');
  const raw = imgs.filter((i) => /%27|'|%20/.test(i.getAttribute('src') || ''));
  return raw.length === 2 && raw.every((i) => i.style.visibility === 'hidden')
    && (!live || pick.style.visibility === 'hidden');
}"""


def _payload(**over) -> dict:
    body = copy.deepcopy(_HOME)
    body.update(copy.deepcopy(over))
    return body


class _Home:
    """The Home view on Playwright's clock; the champions index is held back
    while HOLD is set, raw-name portraits and every name in self.broken
    answer 404."""

    def __init__(self, mock_server, pw_browser, live: bool, hold: bool, body: dict):
        self.body = body
        self.held: list = []
        self.broken: set[str] = set()
        self.errors: list[str] = []
        self.reqs: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script(_TICKS)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.on("request", lambda r: self.reqs.append(r.url) if "/img/champion/" in r.url else None)
        if hold:
            page.route(re.compile(r"/data/(champions_index|champion_aliases)\.json"),
                       lambda route, _req: self.held.append(route))
        page.route(re.compile(r"/img/champion/"), self._portrait)
        if live:
            page.route(re.compile(r"/api/home/summary"), self._answer)
            url = "/#home"
        else:
            url = "/?ui_mock=1#home"
        page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("document.body.dataset.view === 'home'", timeout=10_000)
        self.step(3_000)
        page.wait_for_function(f"document.querySelectorAll('{CARDS}').length === 3", timeout=10_000)

    def _portrait(self, route, request):
        name = request.url.rsplit("/", 1)[-1]
        if _RAW.search(request.url) or name in self.broken:
            route.fulfill(status=404, content_type="text/plain", body="missing")
        else:
            route.continue_()

    def _answer(self, route, _request):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(self.body))

    def step(self, ms: int) -> None:
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(40)
        self.page.wait_for_timeout(400)

    def release(self) -> None:
        held, self.held = self.held, []
        for route in held:
            route.continue_()

    def paint(self) -> dict:
        return self.page.evaluate(_PAINT, CARDS)

    def ticks(self) -> int:
        return self.page.evaluate("window.__u989_ticks")

    def close(self) -> None:
        try:
            self.page.close()
        finally:
            self.ctx.close()


def _file(url: str) -> str:
    return url.rsplit("/", 1)[-1]


@pytest.mark.parametrize("live", [False, True], ids=["ui_mock", "live"])
def test_late_index_repoints_portraits_in_place(live, mock_server, pw_browser):
    pick = copy.deepcopy(_HOME["tonight_pick"])
    pick["champion"] = "Kai'Sa"
    pg = _Home(mock_server, pw_browser, live, hold=True, body=_payload(tonight_pick=pick))
    try:
        assert len(pg.held) >= 2, f"{len(pg.held)} index asks held, so the late landing was not staged"
        pg.page.wait_for_function(_RAW_HIDDEN, arg=live, timeout=10_000)
        before = pg.paint()
        pg.page.evaluate(_WATCH, CARDS)
        pg.page.locator(CARDS).nth(1).focus()
        t0, n0 = pg.ticks(), len(pg.reqs)
        pg.release()
        # Real time only: the Home clock is stopped, so no tick can repaint.
        pg.page.wait_for_timeout(2_500)
        after = pg.paint()
        moved = pg.page.evaluate("window.__u989.n")
        ticks_between = pg.ticks() - t0
        asked = sorted({_file(u) for u in pg.reqs[n0:]})
        n1 = len(pg.reqs)
        pg.step(45_000)  # two Home ticks
        held_moved = pg.page.evaluate("window.__u989.n")
        end = pg.paint()
        later = [_file(u) for u in pg.reqs[n1:]]
        ticks_later = pg.ticks() - t0
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert before["files"][0] == "Senna.png", before
    assert before["hidden"] == [False, True, True], ("raw-name portraits did not fail and hide", before)
    assert ticks_between == 0, f"{ticks_between} Home ticks ran while the clock was stopped"
    assert after["files"] == ["Senna.png", "Kaisa.png", "Renata.png"], ("not re-pointed on the index", after)
    assert after["hidden"] == [False, False, False], ("a re-pointed portrait stayed hidden", after)
    assert after["same"] == [True, True, True], ("the cards were rebuilt", after)
    assert moved == 0, f"{moved} nodes added or removed in the list on the index event"
    assert after["focusSame"], "the focused card lost keyboard focus"
    assert "Senna.png" not in asked, asked
    assert {"Kaisa.png", "Renata.png"} <= set(asked), asked
    if live:
        assert after["pick"] == "Kaisa.png" and not after["pickHidden"], after
    assert ticks_later >= 2, f"{ticks_later} Home ticks, so the hold was not measured"
    assert held_moved == 0 and later == [], ("a later tick rebuilt the re-pointed cards", held_moved, later)
    assert end["same"] == [True, True, True] and end["files"] == after["files"], end


def test_failed_pick_portrait_is_shown_again_on_a_new_pick(mock_server, pw_browser):
    pg = _Home(mock_server, pw_browser, live=True, hold=False, body=_payload())
    try:
        pg.broken = {"Ahri.png", "Zed.png"}
        bad = copy.deepcopy(_HOME["tonight_pick"])
        bad["champion"] = "Ahri"
        pg.body = _payload(tonight_pick=bad)
        pg.step(22_000)
        failed = pg.paint()
        good = copy.deepcopy(_HOME["tonight_pick"])
        good["champion"] = "Jinx"
        pg.body = _payload(tonight_pick=good)
        pg.step(22_000)
        shown = pg.paint()
        loaded = pg.page.evaluate(
            "(() => { const i = document.getElementById('home-coach-pick-img');"
            " return i.complete && i.naturalWidth > 0; })()"
        )
        again = copy.deepcopy(_HOME["tonight_pick"])
        again["champion"] = "Zed"
        pg.body = _payload(tonight_pick=again)
        pg.step(22_000)
        control = pg.paint()
    finally:
        pg.close()
    assert not pg.errors, f"JS errors: {pg.errors[:3]}"
    assert failed["pick"] == "Ahri.png" and failed["pickHidden"], ("the failed pick did not hide", failed)
    assert shown["pick"] == "Jinx.png", shown
    assert not shown["pickHidden"], ("the loadable pick stayed hidden after one failed load", shown)
    assert loaded, "the Jinx pick portrait did not load"
    assert control["pick"] == "Zed.png" and control["pickHidden"], ("a failing pick did not hide", control)
