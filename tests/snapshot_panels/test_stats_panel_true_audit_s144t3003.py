"""
tests/snapshot_panels/test_stats_panel_true_audit_s144t3003.py
s144 true-audit: the overlay "You vs rank average" mini-panel
(web/js/panels/stats_panel.js).

S144-T-3003: the panel remembered the last live block after the game ended, so
a rank change, a champion-tags landing or the benchmark's own retry repainted
it and put the finished game's numbers back on the overlay.
S144-T-3004: the badge said "Gold estimate" over an Avg column of "-" while the
benchmark had not answered or had failed, so it named averages that were not
there. It now says "Gold -" until an answer lands.
S144-T-3005: a k/d/a string that is not three counts read as a real ratio (0.0
from "x/y/z", 5.0 from "5/x/0"), and a level or creep score that is not a
number painted "[object Object]", "true" or its raw text.
S144-T-3006: a cached benchmark stamped in the future (the wall clock stepped
back) was never asked again until the clock caught up.

Drive path: the overlay shell on the SR fixture with the page's own state feed
refused, the panel rendered by the test, time moved with Playwright's clock.
Text only; no game, match or player id anywhere (RM-906).
"""
import json

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_LC = {"hp_max": 1000, "level": 9, "cs": 61, "kda": "4/2/6",
       "game_time_s": 600, "kill_participation_pct": "55%"}

_RENDER = """async (lc) => {
  const m = await import('/js/panels/stats_panel.js');
  m.renderStatsPanel(lc, { mode: 'sr' });
}"""

_READ = """() => {
  const mount = document.getElementById('am-statspanel');
  const q = s => Array.from(mount.querySelectorAll(s)).map(e => e.textContent);
  return { hidden: mount.hidden, src: q('.sp-src')[0],
           caption: q('.sp-sr caption')[0],
           you: q('.sp-row .sp-you'), bench: q('.sp-row .sp-bench-cell') };
}"""

_BODY = json.dumps({
    "ok": True, "tier": "gold", "mode": "SR", "bracket": "early",
    "role": "all", "source": "static", "n": 3,
    "stats": {"cs": {"avg": 205}, "kda": {"avg": 2.5}, "kp": {"avg": 58}},
    "cached": False, "elapsed_ms": 0})


class _Panel:
    """One overlay page; ``mode`` is how the benchmark route answers now."""

    def __init__(self, mock_server, pw_browser, mode="ok"):
        self.mode, self.hits, self.errors = mode, 0, []
        self.parked = []
        mock_server._store["data"] = {}
        self.ctx = pw_browser.new_context(
            ignore_https_errors=True, viewport={"width": 1920, "height": 920})
        page = self.page = self.ctx.new_page()
        page.clock.install()
        page.add_init_script(_WS_STUB)
        page.add_init_script("localStorage.setItem('rc-pgr-rank-tier', 'gold')")
        page.on("pageerror", lambda err: self.errors.append(str(err)))
        page.route("**/api/rank-tier-bench*", self._answer)
        page.route("**/api/state*", lambda route: route.abort())
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr&overlay=1",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            "document.querySelector('#am-sub') && "
            "document.querySelector('#am-sub').dataset.amState === 'live'",
            timeout=10_000)
        # The fixture's own render may have asked already: start from a panel
        # that holds nothing.
        page.evaluate("""async () => {
          (await import('/js/panels/stats_panel.js'))._resetStatsPanel();
        }""")
        page.wait_for_timeout(200)
        self.hits = 0

    def _answer(self, route):
        self.hits += 1
        if self.mode == "hang":
            self.parked.append(route)
        elif self.mode == "fail":
            route.fulfill(status=500, content_type="application/json",
                          body='{"ok": false, "error": "internal error"}')
        else:
            route.fulfill(status=200, content_type="application/json", body=_BODY)

    def render(self, lc):
        self.page.evaluate(_RENDER, lc)
        self.page.wait_for_timeout(300)

    def read(self):
        return self.page.evaluate(_READ)


@pytest.fixture
def panel(mock_server, pw_browser):
    made = []

    def make(mode="ok"):
        made.append(_Panel(mock_server, pw_browser, mode))
        return made[-1]

    yield make
    errors = [e for p in made for e in p.errors]
    for p in made:
        p.ctx.close()
    assert not errors, errors[:3]


# ---- S144-T-3003: the finished game stays off the overlay ----------------

_NUDGES = {
    "rank_change": "() => window.dispatchEvent(new Event('rc:rank-tier-change'))",
    "other_window": "() => window.dispatchEvent(new StorageEvent('storage',"
                    " { key: 'rc-pgr-rank-tier' }))",
    "tags_landed": "() => document.dispatchEvent("
                   "new Event('rc:champion-tags-ready'))",
}


@pytest.mark.parametrize("ended", [None, {"hp_max": 0}], ids=["no_block", "no_hp"])
@pytest.mark.parametrize("nudge", sorted(_NUDGES))
def test_an_ended_game_is_not_repainted(panel, nudge, ended):
    p = panel()
    p.render(_LC)
    p.page.evaluate(_NUDGES[nudge])
    assert p.read()["hidden"] is False      # control: the game is on
    p.render(ended)
    assert p.read()["hidden"] is True
    p.page.evaluate(_NUDGES[nudge])
    assert p.read()["hidden"] is True, "the finished game came back"


def test_a_failed_benchmark_does_not_bring_the_game_back(panel):
    p = panel("fail")
    p.render(_LC)
    p.render(None)
    p.page.clock.run_for(20_000)
    p.page.wait_for_timeout(300)
    assert p.read()["hidden"] is True, "the retry repainted a finished game"


# ---- S144-T-3004: the badge names averages only when they are there -------

@pytest.mark.parametrize("mode", ["hang", "fail"])
def test_the_badge_claims_no_estimate_without_an_answer(panel, mode):
    p = panel(mode)
    p.render(_LC)
    got = p.read()
    assert got["bench"] == ["-", "-", "-", "-"], got
    assert got["src"] == "Gold -", got
    assert got["caption"] == (
        "You vs rank average: Gold, averages not loaded, early game"), got


def test_the_badge_names_the_estimate_once_it_lands(panel):
    p = panel()
    p.render(_LC)
    got = p.read()
    assert got["bench"] == ["-", "205", "2.5", "58"], got
    assert got["src"] == "Gold estimate", got


# ---- S144-T-3005: a value that is not a number is the honest "-" ----------

@pytest.mark.parametrize(("field", "value", "cell", "want"), [
    ("kda", "x/y/z", 2, "-"),
    ("kda", "5/x/0", 2, "-"),
    ("kda", "//", 2, "-"),
    ("kda", "-5/1/0", 2, "-"),
    ("kda", "4/0/2", 2, "6.0"),
    ("level", {"a": 1}, 0, "-"),
    ("level", True, 0, "-"),
    ("level", "", 0, "-"),
    ("level", 9, 0, "9"),
    ("cs", "junk", 1, "-"),
    ("cs", [], 1, "-"),
    ("cs", 0, 1, "0"),
    ("cs", None, 1, "-"),
])
def test_a_you_cell_never_paints_junk(panel, field, value, cell, want):
    p = panel()
    p.render({**_LC, field: value})
    got = p.read()
    assert got["you"][cell] == want, got


# ---- S144-T-3006: a future stamp is not trusted ---------------------------

def test_a_clock_step_back_does_not_freeze_the_benchmark(panel):
    p = panel()
    p.render(_LC)
    assert p.hits == 1
    p.render(_LC)
    assert p.hits == 1                      # control: fresh, read from cache
    p.page.evaluate("""() => {
      const real = Date.now;
      Date.now = () => real() - 3600 * 1000;
    }""")
    p.render(_LC)
    assert p.hits == 2, "a stamp an hour ahead was read as fresh"
    assert p.read()["bench"] == ["-", "205", "2.5", "58"]
