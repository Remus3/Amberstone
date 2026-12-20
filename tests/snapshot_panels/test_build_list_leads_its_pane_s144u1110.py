"""S144-U-1110: on the Active Match page the build list leads its pane.

The last view of S144-U-1100. The BUILD pane held eleven Daemon Slayer cards
above the build list (#am-build-body: what to buy, what is owned, THREATS).
Nine of them ask a route of their own and wait hidden or short. MEASURED
headless with the real routes' answers let go one at a time (ui_mock sr,
1920x920): the list dropped 1807 px, from y 1577 to y 3384, in a pane 379 px
tall, so it was never on screen without a scroll and never in the same place.

THE FIX (web/index.html, web/css/panels/active_match.css): the list comes
first, the cards under it. The capability-gap chip keeps its place in the
document, which the overlay needs (S144-U-283, S144-U-376), and is ordered
under the list on the dashboard only. The draft chip's row above the list
keeps the height of a filled chip.

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go one at a time, so every half-loaded state is chosen, never raced.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB, DRAFT_ELO_BAD_BAND
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

_MOCK = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_PROFILE = (_MOCK / "ds_profile.json").read_text(encoding="utf-8")
_MATCHUP = (_MOCK / "ds_matchup.json").read_text(encoding="utf-8")
# An ok SHAPER preview: a failed one gives its room back once (S144-U-374).
_SHAPE = json.dumps({
    "ok": True,
    "baseline_pct": {"damage": 40, "survivability": 30, "utility": 30},
    "shaped_pct": {"damage": 50, "survivability": 25, "utility": 25}})
_HELD = ["/api/ds-profile", "/api/ds-matchup", "/api/draft-elo", "/api/ds-preview",
         "/api/build-plan", "/api/build-order", "/api/ds-shape"]
_SIZES = [(1920, 920), (1440, 900), (923, 1280), (640, 900), (320, 800)]

_READ = """() => {
  const view = document.getElementById("view-active-match");
  const pane = view.querySelector(".am-pane-build"), p = pane.getBoundingClientRect();
  const list = document.getElementById("am-build-body"), r = list.getBoundingClientRect();
  const row = list.querySelector(".bm-row"), live = row && row.getBoundingClientRect();
  const under = [...pane.children].filter((el) => el.getClientRects().length
    && el !== list && !el.matches(".am-pane-head, .am-pane-chips"));
  return {
    list: [r.x, r.y - p.y + pane.scrollTop, r.width, r.height],
    row: live ? [live.x, live.y - p.y, live.width, live.height] : null,
    rowInPane: !!live && live.bottom <= p.bottom,
    above: under.filter((el) => el.getBoundingClientRect().top < r.bottom - 0.5)
      .map((el) => el.id),
    under: under.length,
    cards: under.reduce((n, el) => n + el.getBoundingClientRect().height, 0),
    chip: document.getElementById("am-draft-elo").dataset.deState,
    wide: Math.max(pane.scrollWidth - pane.clientWidth,
                   view.scrollWidth - view.clientWidth),
  };
}"""


class _Match:
    """The mock Active Match page with the answers of the build pane held."""

    def __init__(self, mock_server, pw_browser, mode="sr", size=(1920, 920)):
        self.server = mock_server
        mock_server._store["data"] = {}
        mock_server.set_draft_elo(DRAFT_ELO_BAD_BAND)
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(f"window.__hold = {json.dumps(_HELD)};")
        self.page.route("**/api/ds-profile*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=_PROFILE))
        self.page.route("**/api/ds-matchup*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=_MATCHUP))
        self.page.route("**/api/ds-shape*", lambda route: route.fulfill(
            status=200, content_type="application/json", body=_SHAPE))
        self.page.goto(
            mock_server.url + f"/?ui_mock=1&mode={mode}#active-match",
            wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_selector("#am-build-body .bm-row", timeout=15_000)
        self.page.wait_for_function("() => window.__held() >= 4", timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.server.set_draft_elo(None)
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        self.page.evaluate(
            "new Promise((r) => requestAnimationFrame(() =>"
            " requestAnimationFrame(r)))")
        return self.page.evaluate(_READ)

    def steps(self):
        while self.page.evaluate("window.__held()"):
            want = self.page.evaluate("window.__settled") + 1
            self.page.evaluate("window.__release_first()")
            self.page.wait_for_function("(n) => window.__settled >= n",
                                        arg=want, timeout=10_000)
            yield self.read()


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_the_list_keeps_its_place_as_the_cards_land(
        mock_server, pw_browser, mode, size):
    with _Match(mock_server, pw_browser, mode, size) as view:
        before = view.read()
        assert before["above"] == []
        assert before["under"] >= 4, "premise: the cards are drawn"
        seen = []
        for after in view.steps():
            seen.append(after)
            assert after["above"] == []
            assert after["list"] == pytest.approx(before["list"], abs=0.49)
            assert after["row"] == pytest.approx(before["row"], abs=0.49)
            assert after["wide"] <= 0
        assert seen[-1]["cards"] > before["cards"] + 300, "premise: cards grew"
        assert seen[-1]["chip"] == ("hidden" if mode == "arena" else "ready")


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_the_first_row_is_on_screen_without_a_scroll(
        mock_server, pw_browser, mode):
    with _Match(mock_server, pw_browser, mode) as view:
        assert view.read()["rowInPane"]
        assert list(view.steps())[-1]["rowInPane"]
