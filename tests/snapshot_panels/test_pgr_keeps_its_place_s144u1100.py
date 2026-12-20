"""S144-U-1100: the Post Game Review keeps its place when the answers land.

Five parts stand above the review's tabs and each arrived late: the snapshot
card, the takeaway line, the rank picker's "pick a rank" state, the career
strip and the loadout strip. So the tabs dropped about 570 px in three steps
on every load at 1920x920, and 870 px at 923x1280.

THE FIX: until the first answer each part is drawn with the room of its full
self and reads "loading..." (web/js/panels/last_match.js _showWaiting,
pgr_build_wpa.js, pgr_loadout.js). A champion with no career max order reads
"no data" in a row that is always there, so the strip is one height. A review
with nothing to say in one of the parts gives its room back, once.

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go one at a time, so every half-loaded state is chosen, never raced.
"""
import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)
from tests.snapshot_panels.test_pgr_late_answer_never_repaints_s144u1088 import (
    _rubric,
)

_MOCKS = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"


def _review(mode):
    return json.loads((_MOCKS / f"last_match_{mode}.json")
                      .read_text(encoding="utf-8"))


# The shapes of the live routes: career rows for the two mock champions, and
# the four augments of the mock Arena game.
_ITEM_WPA = {"ok": True, "items": [
    {"item_id": 3031, "name": "Infinity Edge", "n": 407, "wpa": 0.0412},
    {"item_id": 3157, "name": "Zhonya's Hourglass", "n": 152, "wpa": -0.0917}]}
_SKILL_WPA = {"ok": True, "items": [
    {"champion_id": 222, "skill": "Q", "n": 372, "wpa": 0.0665},
    {"champion_id": 222, "skill": "W", "n": 30, "wpa": -0.1122},
    {"champion_id": 103, "skill": "Q", "n": 342, "wpa": 0.0267}]}
_AUGMENTS = {"ok": True, "augments": {
    key: {"name": name, "rarity": "kGold", "icon_url": "/icons/augment.png"}
    for key, name in (("51", "Light 'em Up!"), ("150", "Bread And Jam"),
                      ("170", "Scoped Weapons"), ("250", "Slow and Steady"))}}
_PARTS = ["#pgr-snapshot-card", "#lm-takeaway", "#view-last-match .lm-hero",
          "#pgr-build-wpa-mount", "#pgr-loadout-mount", "#lm-tabbed-section"]
_STRIPS = ["#lm-takeaway", "#pgr-build-wpa-mount", "#pgr-loadout-mount"]
_SIZES = [(1920, 920), (1366, 768), (1200, 800), (923, 1280), (860, 900)]

_READ = """(parts) => {
  const out = { place: {}, shown: {}, busy: [] };
  for (const sel of parts) {
    const el = document.querySelector(sel);
    const r = el.getBoundingClientRect();
    // The tabs are measured by where they start: what is in them may grow.
    out.place[sel] = !el.getClientRects().length ? "not drawn"
      : sel === "#lm-tabbed-section" ? [r.x, r.y, r.width]
      : [r.x, r.y, r.width, r.height];
    out.shown[sel] = [el, ...el.querySelectorAll("*")].filter((n) =>
      n.getClientRects().length && getComputedStyle(n).visibility === "visible"
      && [...n.childNodes].some((c) => c.nodeType === 3 && c.data.trim()))
      .map((n) => n.textContent.trim());
    if (el.hasAttribute("aria-busy")) out.busy.push(sel);
  }
  out.wide = document.documentElement.scrollWidth - innerWidth;
  return out;
}"""


class _Review:
    """The Post Game Review, held before its first answer."""

    def __init__(self, mock_server, pw_browser, size=(1920, 920), mode="sr",
                 review=None, status=200, skills=_SKILL_WPA, tier=""):
        mock_server._store["data"] = {}
        self.errors: list[str] = []
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(
            "window.__hold = ['/api/last-match', '/api/post-game-rubric',"
            " '/api/item-wpa', '/api/skill-wpa', '/api/dictionary/runes',"
            " '/api/dictionary/augments'];"
            f"localStorage.setItem('rc-pgr-rank-tier', {json.dumps(tier)});")
        review = review or _review(mode)
        match_id = (review.get("match") or {}).get("match_id", "")
        for part, code, body in (
                ("last-match", status, review),
                ("post-game-rubric", 200, _rubric(("", match_id, 71, "A"))),
                ("post-game-wpa", 404, {"ok": False}),
                ("item-wpa", 200, _ITEM_WPA), ("skill-wpa", 200, skills),
                ("dictionary/runes", 200, []),
                ("dictionary/augments", 200, _AUGMENTS)):
            self._route(part, code, body)
        self.page.goto(mock_server.url + "/#last-match",
                       wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function(
            "() => document.body.dataset.view === 'last-match'"
            " && window.__held() >= 1", timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def _route(self, part, status, body):
        self.page.route(f"**/api/{part}*", lambda route: route.fulfill(
            status=status, content_type="application/json",
            body=json.dumps(body)))

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        return self.page.evaluate(_READ, _PARTS)

    def steps(self):
        """Let the answers go one by one, reading the page after each."""
        while self.page.evaluate("window.__held()"):
            want = self.page.evaluate("window.__settled") + 1
            self.page.evaluate("window.__release_first()")
            self.page.wait_for_function("(n) => window.__settled >= n",
                                        arg=want, timeout=10_000)
            yield self.read()

    def finish(self):
        return list(self.steps())[-1]


def _assert_same_place(now, was):
    assert "not drawn" not in was["place"].values(), was["place"]
    for sel in _PARTS:
        assert now["place"][sel] == pytest.approx(was["place"][sel], abs=0.49), (
            sel, now["place"], was["place"])


@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_nothing_above_the_tabs_moves_as_the_answers_land(
        mock_server, pw_browser, size, mode):
    with _Review(mock_server, pw_browser, size, mode) as view:
        before = view.read()
        assert before["busy"] == _STRIPS
        assert before["wide"] <= 0
        count = 0
        for after in view.steps():
            count += 1
            _assert_same_place(after, before)
        assert count >= 6
        assert after["busy"] == []
        assert not [t for part in after["shown"].values() for t in part
                    if "loading" in t]
        assert "LOADOUT" in after["shown"]["#pgr-loadout-mount"]
        assert any("pp" in t or t.startswith(("+", "-"))
                   for t in after["shown"]["#pgr-build-wpa-mount"])


def test_a_waiting_part_says_nothing_but_that_it_loads(mock_server, pw_browser):
    with _Review(mock_server, pw_browser) as view:
        shown = view.read()["shown"]
        assert shown["#pgr-snapshot-card"] == ["-", "loading..."]
        assert shown["#lm-takeaway"] == ["Takeaway", "loading..."]
        assert shown["#pgr-build-wpa-mount"] == [
            "YOUR BUILD - GRADED BY YOUR CAREER", "loading..."]
        assert shown["#pgr-loadout-mount"] == ["LOADOUT", "loading..."]


def test_a_waiting_part_asks_for_no_picture(mock_server, pw_browser):
    with _Review(mock_server, pw_browser) as view:
        assert view.page.evaluate(
            "(sels) => sels.map((s) => document.querySelector(s)"
            ".querySelectorAll('img').length)", _STRIPS) == [0, 0, 0]


def test_a_waiting_strip_keeps_its_frame(mock_server, pw_browser):
    with _Review(mock_server, pw_browser) as view:
        assert view.page.evaluate(
            "() => ['.pbw-card', '.pld-card'].map((s) =>"
            " getComputedStyle(document.querySelector(s)).visibility)"
        ) == ["visible", "visible"]


@pytest.mark.parametrize("size", [(1920, 920), (923, 1280)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_champion_with_no_max_order_keeps_the_row(
        mock_server, pw_browser, size):
    with _Review(mock_server, pw_browser, size,
                 skills={"ok": True, "items": []}) as view:
        before = view.read()
        after = view.finish()
        _assert_same_place(after, before)
        assert view.page.eval_on_selector(
            "#pgr-build-wpa-mount .pbw-skill-row",
            "(el) => el.textContent.trim()") == "Max orderno data"


@pytest.mark.parametrize("size", [(1920, 920), (923, 1280)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_saved_rank_keeps_its_place_and_claims_nothing_early(
        mock_server, pw_browser, size):
    cells = ("() => [...document.querySelectorAll('.lm-rank-cell-value')]"
             ".map((el) => el.textContent)")
    with _Review(mock_server, pw_browser, size, "aram", tier="gold") as view:
        before = view.read()
        assert set(view.page.evaluate(cells)) == {"-"}
        _assert_same_place(view.finish(), before)
        assert "-" not in view.page.evaluate(cells)


def test_a_review_with_no_takeaway_gives_its_room_back(mock_server, pw_browser):
    review = _review("sr")
    review["quick_review"] = {"right": [], "wrong_team": [], "my_chronic": []}
    with _Review(mock_server, pw_browser, review=review) as view:
        before = view.read()
        after = view.finish()
        assert after["place"]["#lm-takeaway"] == "not drawn"
        assert after["busy"] == []
        top = "#lm-tabbed-section"
        assert after["place"][top][1] < before["place"][top][1] - 40


@pytest.mark.parametrize(("status", "review"), [
    (200, {"found": False}),
    (503, {"found": False, "error": "store busy"}),
])
def test_no_game_never_loads_for_ever(mock_server, pw_browser, status, review):
    with _Review(mock_server, pw_browser, review=review, status=status) as view:
        after = view.finish()
        assert after["busy"] == []
        for sel in _STRIPS:
            assert after["place"][sel] == "not drawn", sel
        assert after["shown"]["#pgr-snapshot-card"] == ["-", "No grade yet"]


def test_a_later_answer_never_puts_loading_back(mock_server, pw_browser):
    with _Review(mock_server, pw_browser) as view:
        drawn = view.finish()
        view.page.evaluate("location.hash = '#history'")
        view.page.wait_for_function(
            "document.body.dataset.view === 'history'", timeout=10_000)
        view.page.evaluate("location.hash = '#last-match'")
        view.page.wait_for_function("() => window.__held() >= 1",
                                    timeout=10_000)
        assert view.read()["shown"] == drawn["shown"]
