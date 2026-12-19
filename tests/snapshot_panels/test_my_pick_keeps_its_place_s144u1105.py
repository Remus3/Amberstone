"""S144-U-1105: the My Pick card keeps its place as its answers land.

The third slice of S144-U-1100. My Pick is rebuilt whole by every render, and
six of its parts waited short or hidden: the build list (which said "no build
variants for this champion / mode yet" while it was still asking), the rune
pages, the ordered sequence, the capability gap, the ARAM comp verdict and the
style chip under the champion's name. At 1200 px and under My Pick stands
first, so every card under it moved as well. Every locked enemy asks the
ordered sequence and the gap again, so those two moved on every lock.

THE FIX (web/js/panels/champ_select.js): each part holds the room of a usual
answer and reads "loading..." (the sequence still reads "computing...") until
its answer lands, or for 15 seconds at most.

The answers have the shape most champions get (172 counted in
data/champion_loadouts.json): two build paths and two rune pages in SR, three
of each in ARAM and Arena.

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go one at a time, so every half-loaded state is chosen, never raced.
"""
import json
import re
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

_MOCK_DIR = Path(__file__).resolve().parents[2] / "web" / "data" / "ui_mock"
_HELD = ["champ_select_", "/api/loadout/rune-pages", "/api/build-order",
         "/api/cs-archetype-pick"]
_BUILDS, _RUNES = "#csv-builds-body", ".csv-rune-side"
_SEQ, _GAP = "#csv-builds-seq", "#csv-sugg-capability-gap"
_VERDICT = ".csv-bench-verdict"
_PARTS = [".csv-mypick-name", ".csv-duo-row", ".csv-augment-slots", _VERDICT,
          ".csv-bench-row", ".csv-summspell-compact", _BUILDS, _SEQ, _RUNES, _GAP]
_CARDS = [".csv-card-mypick", ".csv-card-allies", ".csv-card-enemies",
          ".csv-card-suggestions", ".csv-card-pickban"]
_SIZES = [(1920, 920), (1366, 768), (923, 1280), (480, 900)]
_NO_BUILDS = "no build variants for this champion / mode yet"
_NO_RUNES = "no rune pages yet"

_ORDER = {"ok": True, "order": [
    {"slot": slot, "item_id": iid, "item_name": "Item", "delta": 100,
     "unit": "dps", "gold": 3000}
    for slot, iid in enumerate((3006, 6672, 3031, 3094, 3036, 3072), 1)]}


def _due(mode):
    return 2 if mode == "sr" else 3


def _fixture(mode, paths=None):
    """The mode's mock draft, its builds in the usual live shape."""
    doc = json.loads((_MOCK_DIR / f"champ_select_{mode}.json")
                     .read_text(encoding="utf-8"))
    items = [3094, 3153, 3031, 3036, 3072, 3026]
    names = ["Crit", "On-Hit", "Lethality"][:paths or _due(mode)]
    doc["build_variants"] = {f"Jinx|{mode}": [{
        "key": f"{mode}-collapsed", "label": "Builds for Jinx",
        "_collapsed": True, "keystone": "Lethal Tempo", "primary": "Precision",
        "secondary": "Domination", "summoners": [4, 7], "item_ids": items,
        "build_paths": [{"key": n.lower(), "label": n, "item_ids": items,
                         "keystone": "Lethal Tempo"} for n in names]}]}
    return doc


def _pages(count):
    return {"ok": True, "builds": [], "pages": [
        {"pageId": f"p{i}", "keystone": "Lethal Tempo", "primary": "Precision",
         "secondary": "Domination"} for i in range(count)]}


_READ = """([cards, parts]) => {
  const view = document.getElementById("view-champ-select");
  const box = (el) => {
    if (!el || !el.getClientRects().length) return "not drawn";
    const r = el.getBoundingClientRect();
    return [r.x, r.y + scrollY, r.width, r.height];
  };
  const out = { boxes: {}, shown: {}, busy: [], controls: 0 };
  for (const sel of [...cards, ...parts]) out.boxes[sel] = box(view.querySelector(sel));
  const seen = (n) => n.getClientRects().length
    && getComputedStyle(n).visibility === "visible";
  for (const sel of parts) {
    const el = view.querySelector(sel);
    out.shown[sel] = !el ? [] : [el, ...el.querySelectorAll("*")].filter((n) =>
      seen(n) && [...n.childNodes].some((c) => c.nodeType === 3 && c.data.trim()))
      .map((n) => n.textContent.trim());
  }
  for (const el of view.querySelectorAll(".csv-card-mypick [aria-busy]")) {
    out.busy.push(parts.find((sel) => el.closest(sel)));
    out.controls += [...el.querySelectorAll("img, [tabindex], button")]
      .filter(seen).length;
  }
  const word = [...view.querySelectorAll(".csv-card-mypick .csv-wait")];
  out.wordsIn = word.every((w) => w.offsetParent.hasAttribute("aria-busy")
    && w.scrollWidth <= w.offsetParent.clientWidth);
  out.seq = (view.querySelector("#csv-builds-seq") || { dataset: {} }).dataset.boState;
  out.wide = document.documentElement.scrollWidth - innerWidth;
  return out;
}"""


class _Pick:
    """Champ Select with the draft drawn and every My Pick answer held."""

    def __init__(self, mock_server, pw_browser, mode, size=(1920, 920),
                 doc=None, pages=None, status=200, clock=False):
        mock_server._store["data"] = {}
        self.errors: list[str] = []
        self.doc = doc or _fixture(mode)
        self.pages = _pages(_due(mode)) if pages is None else pages
        self.status = status
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        if clock:
            self.page.clock.install()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        self.page.add_init_script(f"window.__hold = {json.dumps(_HELD)};")
        self._answer(r"/champ_select_[a-z]+\.json", lambda: (200, self.doc))
        self._answer(r"/api/loadout/rune-pages", lambda: (self.status, self.pages))
        self._answer(r"/api/build-order", lambda: (self.status, _ORDER))
        self.page.goto(mock_server.url + f"/?ui_mock=1&mode={mode}#champ-select",
                       wait_until="domcontentloaded", timeout=15_000)
        self._held(1)
        self.page.evaluate("window.__release_first()")   # the draft itself
        self.page.wait_for_selector("#view-champ-select #csv-builds-seq",
                                    state="attached", timeout=10_000)
        # Archetype, builds, sequence, runes; SR adds the gap, ARAM the verdict.
        self._held(4 if mode == "arena" else 5)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def _answer(self, part, reply):
        def fulfill(route):
            status, body = reply()
            route.fulfill(status=status, content_type="application/json",
                          body=json.dumps(body))
        self.page.route(re.compile(part), fulfill)

    def _held(self, count):
        self.page.wait_for_function("(n) => window.__held() >= n", arg=count,
                                    timeout=10_000)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def read(self):
        # A render asked for by an answer runs on the next frame.
        self.page.evaluate(
            "new Promise((r) => requestAnimationFrame(() =>"
            " requestAnimationFrame(r)))")
        return self.page.evaluate(_READ, [_CARDS, _PARTS])

    def steps(self):
        while self.page.evaluate("window.__held()"):
            want = self.page.evaluate("window.__settled") + 1
            self.page.evaluate("window.__release_first()")
            self.page.wait_for_function("(n) => window.__settled >= n",
                                        arg=want, timeout=10_000)
            yield self.read()

    def finish(self):
        return list(self.steps())[-1]

    def draw(self, doc):
        self.page.evaluate("""async (doc) => {
          const m = await import("/js/panels/champ_select.js");
          m.renderChampSelectView(doc);
        }""", doc)

    def tick(self, seconds):
        for _ in range(seconds):
            self.page.clock.run_for(1000)
            self.page.wait_for_timeout(20)
        return self.page.evaluate(_READ, [_CARDS, _PARTS])


def _same(now, was):
    for sel, box in was["boxes"].items():
        assert now["boxes"][sel] == pytest.approx(box, abs=0.49), (
            sel, box, now["boxes"])


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("mode", ["sr", "aram", "arena"])
def test_nothing_moves_as_the_answers_land(mock_server, pw_browser, mode, size):
    with _Pick(mock_server, pw_browser, mode, size) as view:
        before = view.read()
        # Anchor: the parts under test are drawn, so equal boxes mean something.
        for sel in (_BUILDS, _SEQ, _RUNES, ".csv-card-enemies"):
            assert before["boxes"][sel] != "not drawn", sel
        assert before["wordsIn"]
        assert before["wide"] <= 0
        count = 0
        for after in view.steps():
            count += 1
            _same(after, before)
        # The sequence is asked again once the archetype is known.
        assert count >= 5
        assert after["busy"] == []
        assert after["seq"] == "ready"
        assert len([t for t in after["shown"][_RUNES]
                    if t.startswith("Lethal Tempo")]) == _due(mode)


def test_a_waiting_part_claims_nothing(mock_server, pw_browser):
    with _Pick(mock_server, pw_browser, "sr") as view:
        got = view.read()
        assert got["busy"] == [_BUILDS, _RUNES, _GAP]
        assert got["shown"][_BUILDS] == ["loading..."]
        assert got["shown"][_RUNES] == ["Runes", "Save as default", "loading..."]
        assert got["shown"][_SEQ] == ["ORDERED SEQUENCE", "computing..."]
        assert got["shown"][_GAP] == ["GAP", "loading..."]
        # Nothing to see or tab to in a part that waits.
        assert got["controls"] == 0
        assert view.page.get_attribute(_GAP, "aria-label") == "Capability gap"


def test_the_comp_verdict_waits_under_its_own_name(mock_server, pw_browser):
    with _Pick(mock_server, pw_browser, "aram") as view:
        got = view.read()
        assert got["busy"] == [_VERDICT, _BUILDS, _RUNES]
        assert got["shown"][_VERDICT] == ["COMP VERDICT", "loading..."]
        assert "SWAP -> Ashe" in view.finish()["shown"][_VERDICT]


def test_a_locked_enemy_moves_nothing(mock_server, pw_browser):
    """It asks the ordered sequence and the gap again."""
    with _Pick(mock_server, pw_browser, "sr", (923, 1280)) as view:
        was = view.finish()
        doc = _fixture("sr")
        doc["champ_select"]["their_team"][0]["championId"] = 54
        doc["champ_select"]["their_team"][0]["champion_locked"] = 54
        view.draw(doc)
        view._held(2)
        now = view.read()
        assert (now["busy"], now["seq"]) == ([_GAP], "loading")
        _same(now, was)
        last = view.finish()
        assert (last["busy"], last["seq"]) == ([], "ready")
        _same(last, was)


def test_a_pick_without_a_gap_is_not_given_room_again(mock_server, pw_browser):
    doc = _fixture("sr")
    del doc["capability_gap"]
    with _Pick(mock_server, pw_browser, "sr", doc=doc) as view:
        assert view.finish()["boxes"][_GAP] == "not drawn"
        doc["champ_select"]["their_team"][0]["championId"] = 54
        view.draw(doc)
        view._held(2)
        assert view.read()["boxes"][_GAP] == "not drawn"


def test_two_enemies_are_too_few_to_keep_room_for_a_gap(mock_server, pw_browser):
    doc = _fixture("sr")
    for enemy in doc["champ_select"]["their_team"][2:]:
        enemy.update(championId=0, champion_locked=0, championPickIntent=0)
    with _Pick(mock_server, pw_browser, "sr", doc=doc) as view:
        assert view.read()["boxes"][_GAP] == "not drawn"


def test_one_more_build_path_costs_one_row(mock_server, pw_browser):
    with _Pick(mock_server, pw_browser, "sr", (923, 1280),
               doc=_fixture("sr", paths=3)) as view:
        was, now = view.read()["boxes"], view.finish()["boxes"]
        for sel in (_SEQ, _GAP, ".csv-card-enemies", ".csv-card-pickban"):
            assert now[sel][1] - was[sel][1] == pytest.approx(45, abs=0.49), sel


def test_an_empty_answer_says_so_and_ends_the_wait(mock_server, pw_browser):
    doc = _fixture("sr")
    doc["build_variants"] = {}
    del doc["capability_gap"]
    with _Pick(mock_server, pw_browser, "sr", doc=doc, pages=_pages(0)) as view:
        got = view.finish()
        assert got["busy"] == []
        assert got["shown"][_BUILDS] == [_NO_BUILDS]
        assert _NO_RUNES in got["shown"][_RUNES]


def test_a_failed_part_never_loads_for_ever(mock_server, pw_browser):
    doc = _fixture("aram")
    del doc["aram_comp_verdict"]
    with _Pick(mock_server, pw_browser, "aram", doc=doc, status=503,
               clock=True) as view:
        was = view.page.evaluate(_READ, [_CARDS, _PARTS])
        assert was["busy"] == [_VERDICT, _BUILDS, _RUNES]
        view.page.evaluate("window.__hold = []; window.__release(true)")
        # The first 17 seconds end the wait; the retries do not bring it back.
        for seconds in (17, 20):
            got = view.tick(seconds)
            assert got["busy"] == []
            assert got["boxes"][_VERDICT] == "not drawn"
            assert _NO_RUNES in got["shown"][_RUNES]
            assert got["shown"][_SEQ] in (
                ["ORDERED SEQUENCE", "build order unavailable right now"],
                ["ORDERED SEQUENCE", "computing..."])
            # A sequence that failed keeps its room: it is asked again.
            assert got["boxes"][_SEQ][3] == pytest.approx(
                was["boxes"][_SEQ][3], abs=0.49)
