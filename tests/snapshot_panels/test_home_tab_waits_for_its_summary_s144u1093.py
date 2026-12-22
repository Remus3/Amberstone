"""S144-U-1093: the old mode's games never stand under a newly picked Home tab.

Picking a mode tab on Home (ALL, SR, ARAM, ARENA) moves the tab at once and
then asks /api/home/summary for it. Until that answer came, RECENT 3, THIS
WEEK, Tonight's Pick, the last-20 strip, the hero line, the CS / MIN chip and
the champion behind the hero were still the mode before's. Only the snapshot
card was reset at the pick (S144-U-1001).

THE FIX (web/js/main.js _homeMarkWaiting, one block in
web/css/panels/home.css): a pick of a tab that is not the one on the page
marks the hero, the pick and the two lists aria-busy until the newest answer
lands. Their data is hidden but keeps its room, and the lists and the pick
read "loading...", so nothing moves. The 20 s refresh marks nothing.

Determinism: the S144-U-1088 init script holds the answers until the test lets
them go, so the waiting state is chosen, never raced.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_pgr_late_answer_never_repaints_s144u1088 import _HOLD

_MOCK = json.loads((Path(__file__).resolve().parents[2]
                    / "web" / "data" / "ui_mock" / "home.json")
                   .read_text(encoding="utf-8"))
_API = "/api/home/summary"
# The shared script lets every held answer go; this one also lets the oldest go.
_HOLD_ONE = _HOLD.replace(
    "  window.fetch = (input", "  window.__release_first = () => waiting.shift()(true);\n"
    "  window.fetch = (input")
assert _HOLD_ONE != _HOLD
_MARKED = ("#home-hero", "#home-combo", "#home-overlay .home-body")
# Every part that holds one mode's data.
_DATA = ("#home-hero-sub", "#home-hero-rank-wl", "#home-hero-cs",
         ".home-hero-chip[data-metric='cs_per_min'] .home-hero-spark",
         "#home-hero-bg", "#home-coach-pick-img", "#home-coach-pick-champ",
         "#home-coach-pick-reason", "#home-pick-good",
         "#home-recent-list .home-recent-card",
         "#home-week-list .home-week-bar-row")


def _summary(mode):
    """The mock summary; a mode tab gets that mode's rows out of it."""
    if mode == "ALL":
        return _MOCK
    out = json.loads(json.dumps(_MOCK))
    out["recent"] = [r for r in out["recent"] if r["mode"] == mode]
    out["this_week"] = [r for r in out["this_week"] if mode in r["modes"]]
    out["streaks"] = {}
    out["today"] = {"games": len(out["recent"]), "avg_kda": 2.0}
    if mode not in out["tonight_pick"]["modes"]:
        out["tonight_pick"] = None
    return out


# The box of everything on Home but the snapshot card, which has its own rule.
_BOXES = """() => {
  const round = (n) => Math.round(n * 10) / 10;
  const top = document.querySelector("#home-hero").getBoundingClientRect().top;
  const out = [...document.querySelectorAll(
      "#home-hero, #home-hero *, #home-mode-tabs *, #home-combo, #home-combo *,"
      + " #home-overlay .home-body, #home-overlay .home-body *")].map((el) => {
    const r = el.getBoundingClientRect();
    if (!el.getClientRects().length) return [el.id, "not drawn"];
    return [el.id || el.dataset.hmode || el.tagName,
            ...[r.x, r.y - top, r.width, r.height].map(round)];
  });
  out.push(["page", document.documentElement.scrollWidth]);
  return out;
}"""

# The selectors that paint a pixel: in the layout and not visibility: hidden.
_SHOWN = """(sels) => sels.filter((sel) =>
  [...document.querySelectorAll(sel)].some((el) =>
    [el, ...el.querySelectorAll("*")].some((n) =>
      n.getClientRects().length && getComputedStyle(n).visibility === "visible")))
"""


class _Home:
    def __init__(self, mock_server, pw_browser, width=1920, height=920):
        mock_server._store["data"] = {}
        self.status = 200
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": width, "height": height})
        self.page = self.ctx.new_page()
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.route("**/api/home/summary*", self._answer)
        self.page.goto(mock_server.url + "/#home",
                       wait_until="domcontentloaded", timeout=15_000)
        self.wait_recent("ALL")

    def _answer(self, route):
        mode = route.request.url.partition("mode=")[2] or "ALL"
        body = _summary(mode) if self.status == 200 else {"ok": False}
        route.fulfill(status=self.status, content_type="application/json",
                      body=json.dumps(body))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def wait_recent(self, mode):
        self.page.wait_for_function(
            "(n) => document.querySelectorAll("
            "'#home-recent-list .home-recent-card').length === n",
            arg=len(_summary(mode)["recent"]), timeout=10_000)

    def pick(self, tab):
        """Pick a mode tab, up to its held request."""
        self.page.evaluate("(part) => { window.__hold = [part]; }", _API)
        held = self.page.evaluate("window.__held()")
        self.page.click(f".home-mode-tab[data-hmode='{tab}']")
        self.page.wait_for_function("(n) => window.__held() >= n",
                                    arg=held + 1, timeout=10_000)

    def release(self, ok=True):
        want = self.page.evaluate("window.__settled + window.__held()")
        self.page.evaluate("(ok) => window.__release(ok)", ok)
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)

    def boxes(self):
        return self.page.evaluate(_BOXES)

    def shown(self):
        return self.page.evaluate(_SHOWN, list(_DATA))

    def spoken(self):
        """Every name a screen reader gets, from Chromium's own tree."""
        cdp = self.ctx.new_cdp_session(self.page)
        nodes = cdp.send("Accessibility.getFullAXTree")["nodes"]
        cdp.detach()
        return [str(n["name"].get("value", "")) for n in nodes
                if not n.get("ignored") and n.get("name")
                and n["role"]["value"] != "InlineTextBox"]

    def text(self):
        return self.page.inner_text("#home-overlay")

    def busy(self):
        return [self.page.get_attribute(sel, "aria-busy") for sel in _MARKED]


def _assert_waiting(view):
    assert view.shown() == []
    said, seen = view.spoken(), view.text()
    for word in ("Senna", "Kai'Sa", "Jinx", "Tristana", "play streak",
                 "13-7", "8.1"):
        assert not any(word in name for name in said), (word, said)
        assert word not in seen, (word, seen)
    # RECENT 3, THIS WEEK, the pick, and the snapshot card's own line.
    assert said.count("loading...") == 4, said
    assert view.busy() == ["true"] * 3


def test_the_fixture_modes_differ():
    recents = {m: [r["champion"] for r in _summary(m)["recent"]]
               for m in ("ALL", "SR", "ARAM", "ARENA")}
    assert len(recents["ALL"]) == 3
    assert len({json.dumps(v) for v in recents.values()}) == 4


@pytest.mark.parametrize(("width", "height"), [
    (1920, 920), (923, 1280), (480, 900), (320, 900)])
def test_a_new_tab_waits_for_its_summary_and_nothing_moves(
        mock_server, pw_browser, width, height):
    with _Home(mock_server, pw_browser, width, height) as view:
        before = view.boxes()
        assert view.shown() == list(_DATA), "premise: all of it is drawn"
        view.pick("ARAM")
        _assert_waiting(view)
        assert view.boxes() == before
        view.release()
        view.wait_recent("ARAM")
        assert view.busy() == [None] * 3
        assert "loading..." not in [
            t.strip() for t in view.page.locator(
                "#home-combo, #home-overlay .home-body").all_inner_texts()]
        assert "Senna" in view.page.inner_text("#home-recent-list")
        assert "Kai'Sa" not in view.page.inner_text("#home-recent-list")


def test_tabs_and_find_match_stay_in_reach_while_it_waits(
        mock_server, pw_browser):
    with _Home(mock_server, pw_browser) as view:
        view.pick("SR")
        _assert_waiting(view)
        assert view.page.is_visible("#home-hero-cta")
        for tab in ("ALL", "SR", "ARAM", "ARENA"):
            assert view.page.is_visible(f".home-mode-tab[data-hmode='{tab}']")
        for head in ("RECENT 3", "THIS WEEK", "TONIGHT'S PICK"):
            assert head in view.text(), head
        view.page.focus(".home-mode-tab[data-hmode='ARENA']")
        stops = []
        for _ in range(4):
            view.page.keyboard.press("Tab")
            stops.append(view.page.evaluate(
                "!!document.activeElement.closest('#home-combo, .home-body')"))
        assert not any(stops), "Tab stopped on the old mode's data"


def test_the_refresh_of_the_tab_on_the_page_hides_nothing(
        mock_server, pw_browser):
    with _Home(mock_server, pw_browser) as view:
        before = (view.boxes(), view.shown(), view.text())
        view.pick("ALL")
        assert view.busy() == [None] * 3
        assert (view.boxes(), view.shown(), view.text()) == before


def test_back_to_the_tab_on_the_page_shows_it_at_once(mock_server, pw_browser):
    with _Home(mock_server, pw_browser) as view:
        before = view.text()
        view.pick("SR")
        _assert_waiting(view)
        view.pick("ALL")
        assert view.busy() == [None] * 3
        assert view.text() == before
        view.release()
        assert view.busy() == [None] * 3
        assert view.text() == before


def test_an_older_answer_does_not_end_the_wait(mock_server, pw_browser):
    with _Home(mock_server, pw_browser) as view:
        view.pick("SR")
        want = view.page.evaluate("window.__settled + 1")
        view.page.evaluate("""() => {
          document.querySelector(".home-mode-tab[data-hmode='ARAM']").click();
        }""")
        view.page.wait_for_function("() => window.__held() >= 2", timeout=10_000)
        view.page.evaluate("window.__release_first()")
        view.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)
        _assert_waiting(view)
        view.release()
        assert view.busy() == [None] * 3
        assert "Senna" in view.page.inner_text("#home-recent-list")


@pytest.mark.parametrize("how", ["http_error", "refused"])
def test_a_tab_that_does_not_load_stops_waiting(mock_server, pw_browser, how):
    with _Home(mock_server, pw_browser) as view:
        view.status = 500 if how == "http_error" else 200
        view.pick("SR")
        _assert_waiting(view)
        view.release(ok=how == "http_error")
        assert view.busy() == [None] * 3
        assert "matches did not load" in view.text()
        # The next pick waits too: the failure line is not that tab's.
        view.status = 200
        view.pick("ARAM")
        assert view.busy() == ["true"] * 3
        assert "did not load" not in view.text()
        view.release()
        view.wait_recent("ARAM")
        assert view.busy() == [None] * 3


def test_the_retry_of_a_failed_tab_keeps_its_line(mock_server, pw_browser):
    with _Home(mock_server, pw_browser) as view:
        view.status = 500
        view.pick("SR")
        view.release()
        # The snapshot card asks for its own answer once the summary failed.
        view.page.wait_for_function(
            "() => !document.querySelector('#home-snapshot-card')"
            ".innerText.includes('loading...')", timeout=10_000)
        before = view.text()
        assert "matches did not load" in before
        # A view entry asks again, as the 20 s refresh does.
        held = view.page.evaluate("window.__held()")
        view.page.evaluate("location.hash = '#history'")
        view.page.wait_for_function("document.body.dataset.view === 'history'")
        view.page.evaluate("location.hash = '#home'")
        view.page.wait_for_function("(n) => window.__held() > n", arg=held,
                                    timeout=10_000)
        assert view.busy() == [None] * 3
        assert view.text() == before
