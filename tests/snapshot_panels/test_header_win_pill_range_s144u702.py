"""
tests/snapshot_panels/test_header_win_pill_range_s144u702.py
S144-U-702 (s144 uiux): the header WIN pill (web/index.html #win-pill,
drawn by web/js/main.js renderHeader) paints only a real win probability,
and never keeps a value the state no longer carries.

THE DEFECT. MEASURED in headless Chromium on the adversarial fixture
tests/snapshot_panels/fixtures/adv_out_of_range.json (coach.win_pct 9999)
at /#active-match, 1920x920: the pill read "9999%" in its green "strong"
band. renderHeader took any `typeof win_pct === "number"`, so a value no
producer can send (app/_state_authority.py calc_win_pct clamps to 5..95)
was painted as certainty, and a 5-character value overran the pill's
"100%" slot (the static-pill rule, header.css). Its else-branch only added
`.hidden`, which the static-pill rule keeps on screen (faded): a pill that
had read "58%" kept "58%" and its band colour after the state stopped
carrying a win probability.

THE FIX. renderHeader paints "N%" and a band only for a finite number in
0..100; anything else (absent, null, a string, out of range) puts the pill
back to its boot placeholder: "-" and class "win-pill hidden", no band.

Drive path: the REAL HTTP fallback poll (no ui_mock): /api/state is
answered by page.route from fixtures/sr.json with coach.win_pct swapped per
step, /api/state-stream is refused (so the 2 s poll is the only state
source), and time moves with Playwright's clock. A fresh load of
adv_out_of_range over the mock server's own SSE is checked too. Synthetic
values only (RM-906). Text-first: the pill's text and class list.
"""
import copy
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIX = Path(__file__).parent / "fixtures"
_SR = json.loads((_FIX / "sr.json").read_text(encoding="utf-8"))

_READ = """() => {
  const p = document.getElementById('win-pill');
  const v = document.getElementById('win-pct-val');
  return [v.textContent, [...p.classList].sort().join(' '),
          document.body.dataset.view || ''];
}"""

_PLACEHOLDER = ["-", "hidden win-pill"]


def _cls(band):
    """The pill's class list as _READ returns it (sorted)."""
    return " ".join(sorted(["win-pill", band]))


class _Page:
    """One dashboard page on the HTTP poll; `win` is the coach.win_pct the
    next /api/state answer carries (the key is dropped when it is ABSENT)."""

    ABSENT = object()

    def __init__(self, mock_server, pw_browser, win):
        self.win = win
        self.errors: list[str] = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        # String-glob matchers, one call each (RM-1506).
        page.route("**/api/state-stream*", lambda route, _r: route.abort())
        page.route("**/api/state", self._state)
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.getElementById('win-pill') !== null", timeout=10_000)
        self.step(5_000)              # the first poll is due at 4 s

    def _state(self, route, _request):
        env = copy.deepcopy(_SR)
        if self.win is self.ABSENT:
            env["coach"].pop("win_pct", None)
        else:
            env["coach"]["win_pct"] = self.win
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(env))

    def step(self, ms):
        for _ in range(ms // 1000):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(20)
        self.page.wait_for_timeout(300)

    def show(self, win):
        self.win = win
        self.step(4_000)              # two poll ticks
        return self.read()

    def read(self):
        return self.page.evaluate(_READ)

    def close(self):
        try:
            self.page.close()
        finally:
            self.ctx.close()


@pytest.fixture
def make_page(mock_server, pw_browser):
    made: list[_Page] = []

    def _make(win):
        pg = _Page(mock_server, pw_browser, win)
        made.append(pg)
        return pg

    yield _make
    for pg in made:
        pg.close()


@pytest.mark.parametrize(("win", "text", "band"), [
    (58, "58%", "win-lead"),
    (72.4, "72%", "win-strong"),
    (0, "0%", "win-losing"),
    (100, "100%", "win-strong"),
    (5, "5%", "win-losing"),
    (95, "95%", "win-strong"),
])
def test_a_real_win_probability_is_painted_with_its_band(make_page, win, text,
                                                          band):
    pg = make_page(win)
    got = pg.read()
    assert not pg.errors, pg.errors[:3]
    assert got[2] == "active-match", got
    assert got[:2] == [text, _cls(band)], got


@pytest.mark.parametrize("bad", [
    9999, 250, 100.6, -1, -42, "58", None, _Page.ABSENT,
], ids=["9999", "250", "100.6", "-1", "-42", "str", "null", "absent"])
def test_a_value_that_is_not_a_win_probability_shows_the_placeholder(
        make_page, bad):
    pg = make_page(58)
    before = pg.read()
    after = pg.show(bad)
    back = pg.show(61)
    assert not pg.errors, pg.errors[:3]
    assert before[:2] == ["58%", _cls("win-lead")], before
    # No stale "58%", no band colour, and never the bad value itself.
    assert after[:2] == _PLACEHOLDER, (bad, after)
    # A real value arriving again paints normally.
    assert back[:2] == ["61%", _cls("win-lead")], back


def test_the_adversarial_fixture_never_paints_9999(mock_server, pw_browser):
    """adv_out_of_range over the mock server's own SSE, fresh load."""
    mock_server.set_fixture("adv_out_of_range")
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + "/#active-match",
                  wait_until="domcontentloaded", timeout=15_000)
        # The envelope has landed once the coach's own action is painted.
        page.wait_for_function(
            "(document.querySelector('#rn-action')?.textContent || '')"
            ".includes('Adversarial')", timeout=8_000)
        got = page.evaluate(_READ)
        assert got[2] == "active-match", got
        assert got[:2] == _PLACEHOLDER, got
        assert page.locator("#win-pill").is_visible()   # static-pill slot
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
