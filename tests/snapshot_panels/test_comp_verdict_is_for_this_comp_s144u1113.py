"""S144-U-1113: the ARAM comp verdict is about the team on screen.

The page kept one verdict and drew it until another landed. So the next draft,
a champion taken from the bench or a teammate's reroll kept the last team's
"SWAP -> Ashe", its reason and the ringed bench cell while the new question
was out, and for good when that question failed, was judged too thin (ok
false) or was never asked (fewer than three allies known).

THE FIX (web/js/panels/champ_select.js): the banner draws an answer only for
the champion, team and bench it was asked about. Until that answer lands it
reads "loading...". A team seen before gets its answer back at once. Another
build picked for the same team keeps the verdict, unless the verdict was to
pick that build.

This drives the live poll path (no ui_mock): the test owns /api/state and the
verdict route, and holds each answer until it lets it go. Champion ids are
DDragon keys, the rest is synthetic (RM-906).
"""
import json

import pytest

from tests.snapshot_panels._route_match import on_path
from tests.snapshot_panels.conftest import _WS_STUB

_TEAM = [103, 266, 84, 22, 12]          # Ahri (me), Aatrox, Akali, Ashe, Alistar
_OTHER = [32, 34, 1, 523, 136]          # Amumu (me), Anivia, Annie, ...
_BENCH = [53, 63]                       # Blitzcrank, Brand
_OTHER_BENCH = [51, 63]                 # Caitlyn, Brand
_LOADING = {"words": ["COMP VERDICT", "loading..."], "busy": True, "ring": []}
_NOTHING = {"words": None, "busy": False, "ring": []}

_VARIANTS = {"variants": [
    {"key": "syn_a", "label": "Synthetic A", "keystone": "Electrocute",
     "item_ids": [3089, 3020]},
    {"key": "syn_b", "label": "Synthetic B", "keystone": "Arcane Comet",
     "item_ids": [3157]},
], "default": "syn_a"}

_READ = """() => {
  const view = document.getElementById("view-champ-select");
  const el = view.querySelector(".csv-bench-verdict");
  return {
    words: el && [...el.querySelectorAll("span")]
      .filter((s) => getComputedStyle(s).visibility === "visible")
      .map((s) => s.textContent.trim()),
    busy: !!el && el.hasAttribute("aria-busy"),
    ring: [...view.querySelectorAll(".is-verdict-swap")]
      .map((c) => Number(c.dataset.benchId)),
  };
}"""


def _verdict(rec, target="", reason="Synthetic."):
    return {"ok": True, "recommendation": rec,
            "swap_to": target if rec == "swap" else "",
            "variant_to": target if rec == "variant" else "",
            "reason": reason, "confidence": "medium"}


def _swap(target):
    return {"words": ["COMP VERDICT", f"SWAP -> {target}", "medium", "Synthetic."],
            "busy": False}


class _Draft:
    """Live ARAM champ select whose draft and verdict answers the test owns."""

    def __init__(self, mock_server, pw_browser, variants=None, size=(1920, 920)):
        mock_server._store["data"] = {}
        self.asked: list[dict] = []
        self.held: list = []
        self.errors: list[str] = []
        self.draft(_TEAM, _BENCH)
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.ctx.route(on_path("/api/state"), lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(self.state)))
        self.ctx.route(on_path("/api/aram-comp-verdict"), self._ask)
        self.ctx.route(on_path("/api/loadout/list"), lambda r: r.fulfill(
            status=200, content_type="application/json",
            body=json.dumps(variants or {"variants": []})))
        self.page = self.ctx.new_page()
        self.page.clock.install()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.goto(mock_server.url + "/#champ-select",
                       wait_until="domcontentloaded", timeout=15_000)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.ctx.close()
        if exc[0] is None:
            assert self.errors == []

    def draft(self, team, bench):
        self.state = {"lcu": {"phase": "ChampSelect", "champ_select": {
            "queue_id": 450, "is_aram": True, "my_champion": team[0],
            "my_team": [{"championId": c} for c in team],
            "their_team": [], "bench": bench}}}

    def _ask(self, route):
        self.asked.append(json.loads(route.request.post_data))
        self.held.append(route)

    def until(self, done, seconds=12):
        """Let the page's own clock run until `done()` holds."""
        for _ in range(seconds * 2):
            if done():
                return
            self.page.clock.run_for(500)
            self.page.wait_for_timeout(20)
        assert done(), (self.asked, self.read())

    def wait_asked(self, count):
        self.until(lambda: len(self.asked) >= count)

    def answer(self, body, status=200):
        """Answer the newest question; older ones never answer."""
        self.held[-1].fulfill(status=status, content_type="application/json",
                              body=json.dumps(body))

    def read(self):
        return self.page.evaluate(_READ)

    def shows(self, want):
        self.until(lambda: {k: self.read()[k] for k in want} == want)

    def first_verdict(self):
        """The first team's answer: SWAP -> Blitzcrank, its cell ringed."""
        self.wait_asked(1)
        self.shows(_LOADING)
        self.answer(_verdict("swap", "Blitzcrank"))
        self.shows({**_swap("Blitzcrank"), "ring": [53]})


@pytest.mark.parametrize(("team", "bench"), [
    (_OTHER, _OTHER_BENCH),                       # the next draft
    ([53, *_TEAM[1:]], [103, 63]),                # I took the swap
    ([*_TEAM[:4], 51], [*_BENCH, 12]),            # a teammate rerolled
    (_TEAM, [63]),                                # the cell was taken
], ids=["next-draft", "swap-taken", "ally-reroll", "bench-change"])
def test_another_comp_waits_for_its_own_verdict(mock_server, pw_browser,
                                                team, bench):
    with _Draft(mock_server, pw_browser) as view:
        view.first_verdict()
        view.draft(team, bench)
        view.wait_asked(2)
        view.shows(_LOADING)
        view.answer(_verdict("swap", "Brand"))
        view.shows({**_swap("Brand"), "ring": [63]})


def test_a_wait_keeps_the_room_of_the_last_verdict(mock_server, pw_browser):
    """At 640 px this answer takes one line less than the room of a first wait."""
    long = "No hard engage - swap to Blitzcrank to start fights."
    with _Draft(mock_server, pw_browser, size=(640, 900)) as view:
        box = view.page.locator("#view-champ-select .csv-bench-verdict")
        view.wait_asked(1)
        view.shows(_LOADING)
        first = box.bounding_box()["height"]
        view.answer(_verdict("swap", "Blitzcrank", long))
        view.shows({"busy": False, "ring": [53]})
        drawn = box.bounding_box()["height"]
        assert drawn < first   # anchor: the two rooms differ here
        view.draft(_TEAM, [63])
        view.wait_asked(2)
        view.shows(_LOADING)
        assert box.bounding_box()["height"] == pytest.approx(drawn, abs=0.49)


@pytest.mark.parametrize(("status", "body"), [
    (503, {"ok": False, "error": "down"}),
    (200, {"ok": False, "recommendation": "stay", "reason": "thin"}),
], ids=["route-down", "too-thin"])
def test_a_comp_with_no_answer_never_shows_the_last_one(mock_server, pw_browser,
                                                        status, body):
    with _Draft(mock_server, pw_browser) as view:
        view.first_verdict()
        view.draft(_OTHER, _OTHER_BENCH)
        view.wait_asked(2)
        view.answer(body, status)
        view.shows(_LOADING)
        view.until(lambda: view.read() == _NOTHING, seconds=20)


def test_too_few_allies_show_no_verdict(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser) as view:
        view.first_verdict()
        view.draft([32, 34, 0, 0, 0], _OTHER_BENCH)
        view.shows(_NOTHING)
        assert len(view.asked) == 1


def test_a_comp_seen_before_gets_its_verdict_back_at_once(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser) as view:
        view.first_verdict()
        view.draft(_TEAM, [63])
        view.wait_asked(2)
        view.answer(_verdict("stay"))
        view.shows({"words": ["COMP VERDICT", "STAY", "medium", "Synthetic."]})
        view.draft(_TEAM, _BENCH)
        view.shows({**_swap("Blitzcrank"), "ring": [53]})
        assert len(view.asked) == 2


def test_a_late_answer_stays_with_its_own_comp(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser) as view:
        view.wait_asked(1)
        view.draft(_OTHER, _OTHER_BENCH)
        view.wait_asked(2)
        view.held[0].fulfill(status=200, content_type="application/json",
                             body=json.dumps(_verdict("swap", "Blitzcrank")))
        view.page.wait_for_timeout(200)
        view.page.clock.run_for(3000)
        assert view.read() == _LOADING
        view.answer(_verdict("swap", "Caitlyn"))
        view.shows({**_swap("Caitlyn"), "ring": [51]})


def _pick(view, key):
    view.page.evaluate("""(key) => document.querySelector(
      `#view-champ-select .csv-build-row[data-variant="${key}"]`).click()""", key)


def _ready_for(view, current):
    """The question about the saved builds with `current` picked is out."""
    view.until(lambda: view.asked
               and view.asked[-1]["current_variant"] == current)


def test_another_build_keeps_the_verdict_on_the_comp(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser, _VARIANTS) as view:
        _ready_for(view, "syn_a")
        view.answer(_verdict("swap", "Blitzcrank"))
        view.shows(_swap("Blitzcrank"))
        _pick(view, "syn_b")
        _ready_for(view, "syn_b")
        view.page.clock.run_for(3000)
        assert view.read() == {**_swap("Blitzcrank"), "ring": [53]}


def test_the_build_the_verdict_asked_for_ends_it(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser, _VARIANTS) as view:
        _ready_for(view, "syn_a")
        view.answer(_verdict("variant", "syn_b"))
        view.shows({"words": ["COMP VERDICT", "VARIANT -> syn_b", "medium",
                              "Synthetic."]})
        _pick(view, "syn_b")
        _ready_for(view, "syn_b")
        view.shows(_LOADING)
        view.answer(_verdict("stay"))
        view.shows({"words": ["COMP VERDICT", "STAY", "medium", "Synthetic."]})
