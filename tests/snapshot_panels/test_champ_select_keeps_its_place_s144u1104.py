"""S144-U-1104: SR Champ Select keeps its place as the answers land.

The second slice of S144-U-1100. Four parts of the Assessment card arrived
late and each pushed what stands under it: the counter picks, the draft score,
the best build and the skill order. Every lock in the draft asks the first two
again, so they moved on every lock, not only on the first load. The first row
also grew by 128 px when the draft itself landed, because the waiting Enemies
card had one line where a draft has five cells.

THE FIX (web/js/panels/champ_select.js _csvDrawCard): until its answer lands a
part is drawn with the room of its full self and reads "loading...". A part
with nothing to say, or no answer after 15 seconds, gives its room back, once.
The best build stands last: its height follows its item names, and most
champions have no best build at all, so nothing in the card is under it.

Determinism: the S144-U-1093 init script holds the answers until the test lets
them go one at a time, so every half-loaded state is chosen, never raced.
"""
import json
import re

import pytest

from tests.snapshot_panels.conftest import _WS_STUB
from tests.snapshot_panels.test_draft_cards_retry_s144u633 import _SCORE
from tests.snapshot_panels.test_home_tab_waits_for_its_summary_s144u1093 import (
    _HOLD_ONE,
)

_BUILD = "#csv-personal-build"
_PARTS = ["#csv-sugg-counter-picks", "#csv-team-analysis", "#csv-draft-score",
          "#csv-sugg-ds-skill-order", _BUILD]
_LATE = [p for p in _PARTS if p != "#csv-team-analysis"]
_CARDS = [".csv-card-allies", ".csv-card-enemies", ".csv-card-pickban",
          ".csv-card-suggestions"]
_SIZES = [(1920, 920), (1600, 900), (1366, 768), (1280, 800), (1200, 800),
          (923, 1280)]


def _item(iid, name, lift):
    return {"item_id": iid, "name": name, "games": 12, "wins": 7,
            "win_rate": 0.58, "adj_win_rate": 0.56, "lift": lift,
            "is_boots": False}


# The shapes of the live routes; the best build is a full one (six items, a
# usual build of four, and a swap to name).
_ANSWERS = {
    "counter-picks": {"ok": True, "counters": [
        {"champId": cid, "name": name, "note": note} for cid, name, note in (
            (54, "Malphite", "beats 3 enemies"), (516, "Ornn", "beats 2 enemies"),
            (89, "Leona", "beats 2 enemies"), (111, "Nautilus", "beats 2 enemies"),
            (12, "Alistar", "beats 1 enemy"))]},
    "draft-score": _SCORE,
    "personal-build": {
        "champion": "Jinx", "champion_id": 222, "mode": "sr", "games": 42,
        "win_rate": 0.52, "baseline_win_rate": 0.52, "confidence": "ok",
        "items": [_item(3031, "Infinity Edge", 0.08),
                  _item(6672, "Kraken Slayer", 0.06),
                  _item(3094, "Rapid Firecannon", 0.02),
                  _item(3006, "Berserker's Greaves", 0.0),
                  _item(3072, "Bloodthirster", -0.02),
                  _item(3085, "Runaan's Hurricane", -0.04)],
        "most_common_build": [6672, 3094, 3006, 3085]},
    "ds-skill-order": {
        "ok": True, "champion": "Jinx", "mode": "SR",
        "skill_order": ["Q", "W", "E"], "max_order": ["Q", "W", "E"],
        "max_order_str": "Q > W > E", "ult_levels": [6, 11, 16]},
}
_NOTHING = {
    "counter-picks": {"ok": True, "counters": []},
    "draft-score": {"ok": False},
    "personal-build": {"champion": "Jinx", "items": [], "games": 1,
                       "confidence": "insufficient", "most_common_build": []},
    "ds-skill-order": {"ok": False, "reason": "no_skill_order"},
}

_READ = """([cards, parts]) => {
  const view = document.getElementById("view-champ-select");
  const box = (el) => {
    if (!el || !el.getClientRects().length) return "not drawn";
    const r = el.getBoundingClientRect();
    return [r.x, r.y, r.width, r.height];
  };
  const out = { cards: {}, parts: {}, shown: {}, busy: [], controls: 0 };
  for (const sel of cards) out.cards[sel] = box(view.querySelector(sel));
  const top = view.querySelector(".csv-card-suggestions")
    .getBoundingClientRect().y;
  for (const sel of parts) {
    const el = view.querySelector(sel);
    const at = box(el);
    // From the top of the card: above it, My Pick still grows on a narrow page.
    out.parts[sel] = at === "not drawn" ? at : [at[0], at[1] - top, at[2], at[3]];
    out.shown[sel] = [el, ...el.querySelectorAll("*")].filter((n) =>
      n.getClientRects().length && getComputedStyle(n).visibility === "visible"
      && [...n.childNodes].some((c) => c.nodeType === 3 && c.data.trim()))
      .map((n) => n.textContent.trim());
    if (el.hasAttribute("aria-busy")) {
      out.busy.push(sel);
      out.controls += el.querySelectorAll("img, [tabindex], button").length;
    }
  }
  out.wide = document.documentElement.scrollWidth - innerWidth;
  return out;
}"""


class _Draft:
    """SR Champ Select, held before the first of its Assessment answers."""

    def __init__(self, mock_server, pw_browser, size=(1920, 920), answers=None,
                 hold_draft=False, status=200, clock=False):
        mock_server._store["data"] = {}
        self.errors: list[str] = []
        self.answers = {**_ANSWERS, **(answers or {})}
        self.status = status
        self.ctx = pw_browser.new_context(
            viewport={"width": size[0], "height": size[1]})
        self.page = self.ctx.new_page()
        if clock:
            self.page.clock.install()
        self.page.on("pageerror", lambda err: self.errors.append(str(err)))
        self.page.add_init_script(_WS_STUB)
        self.page.add_init_script(_HOLD_ONE)
        held = [f"/{name}?" for name in _ANSWERS]
        if hold_draft:
            held.append("champ_select_sr.json")
        self.page.add_init_script(f"window.__hold = {json.dumps(held)};")
        self.page.route(re.compile(r"/(" + "|".join(_ANSWERS) + r")\?"),
                        self._answer)
        self.page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                       wait_until="domcontentloaded", timeout=15_000)
        self.page.wait_for_function(
            "(n) => document.body.dataset.view === 'champ-select'"
            " && window.__held() >= n",
            arg=1 if hold_draft else len(_ANSWERS), timeout=10_000)
        self.page.evaluate("document.fonts.ready.then(() => null)")

    def _answer(self, route):
        name = re.search(r"/([a-z-]+)\?", route.request.url).group(1)
        route.fulfill(status=self.status, content_type="application/json",
                      body=json.dumps(self.answers[name]))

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

    def release_one(self):
        want = self.page.evaluate("window.__settled") + 1
        self.page.evaluate("window.__release_first()")
        self.page.wait_for_function("(n) => window.__settled >= n",
                                    arg=want, timeout=10_000)
        return self.read()

    def steps(self):
        while self.page.evaluate("window.__held()"):
            yield self.release_one()

    def finish(self):
        return list(self.steps())[-1]


def _same(now, was, what):
    assert "not drawn" not in was[what].values(), was[what]
    for sel, box in was[what].items():
        if sel == _BUILD:
            # Its top is held; its names may take a line more or less each.
            assert now[what][sel][:3] == pytest.approx(box[:3], abs=0.49)
            assert abs(now[what][sel][3] - box[3]) <= 60, (now[what], box)
            continue
        assert now[what][sel] == pytest.approx(box, abs=0.49), (
            sel, now[what], was[what])


@pytest.mark.parametrize("size", _SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_nothing_in_the_assessment_moves_as_the_answers_land(
        mock_server, pw_browser, size):
    with _Draft(mock_server, pw_browser, size) as view:
        before = view.read()
        assert before["busy"] == _LATE
        assert before["wide"] <= 0
        count = 0
        for after in view.steps():
            count += 1
            _same(after, before, "parts")
            for sel, box in before["cards"].items():
                # One column: My Pick stands above these and still grows.
                span = slice(0, 3) if size[0] > 1200 else slice(2, 3)
                assert after["cards"][sel][span] == pytest.approx(
                    box[span], abs=0.49), (sel, after["cards"], before["cards"])
        assert count >= 4
        assert after["busy"] == []
        texts = [t for part in after["shown"].values() for t in part]
        assert "loading..." not in texts
        assert {"Malphite", "54.4", "Max: Q > W > E"} <= set(texts)


@pytest.mark.parametrize("size", [(1920, 920), (1366, 768)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_first_row_keeps_its_height_when_the_draft_lands(
        mock_server, pw_browser, size):
    with _Draft(mock_server, pw_browser, size, hold_draft=True) as view:
        was = view.read()["cards"]
        now = view.release_one()["cards"]
        for sel in (".csv-card-allies", ".csv-card-enemies"):
            assert now[sel] == pytest.approx(was[sel], abs=0.49), sel
        for sel in (".csv-card-pickban", ".csv-card-suggestions"):
            assert now[sel][:3] == pytest.approx(was[sel][:3], abs=0.49), sel


def test_a_waiting_part_says_nothing_but_that_it_loads(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser) as view:
        got = view.read()
        assert {k: got["shown"][k] for k in _LATE} == {
            "#csv-sugg-counter-picks": ["PICK INTO THIS COMP", "loading..."],
            "#csv-draft-score": ["DRAFT SCORE", "loading..."],
            _BUILD: ["Your best build", "loading..."],
            "#csv-sugg-ds-skill-order": ["Skill order", "loading..."]}
        # No picture asked for, and nothing to tab to.
        assert got["controls"] == 0
        # Each part holds its own word, so the word scrolls with it.
        assert view.page.eval_on_selector_all(
            ".csv-wait", "(els) => els.map((el) => '#' + el.offsetParent.id)"
        ) == _LATE


def test_a_lock_in_the_draft_moves_nothing(mock_server, pw_browser):
    """A changed enemy asks the counters and the draft score again."""
    with _Draft(mock_server, pw_browser) as view:
        was = view.finish()
        view.page.evaluate("""async () => {
          const doc = await (await fetch(
            "/data/ui_mock/champ_select_sr.json")).json();
          doc.champ_select.their_team[0].championId = 54;
          doc.champ_select.their_team[0].champion_locked = 54;
          const m = await import("/js/panels/champ_select.js");
          m.renderChampSelectView(doc);
        }""")
        view.page.wait_for_function("() => window.__held() >= 2",
                                    timeout=10_000)
        now = view.read()
        assert now["busy"] == ["#csv-sugg-counter-picks", "#csv-draft-score"]
        _same(now, was, "parts")
        last = view.finish()
        _same(last, was, "parts")
        assert last["busy"] == []


_NO_COUNTERS = ["PICK INTO THIS COMP", "no counter data for this comp yet"]


def _gave_back(got):
    assert got["busy"] == []
    for sel in _LATE[1:]:
        assert got["parts"][sel] == "not drawn", sel
    assert got["shown"][_LATE[0]] == _NO_COUNTERS


def test_the_best_build_stands_last_in_the_card(mock_server, pw_browser):
    """No best build is the usual case (157 of 173 champions, measured)."""
    answers = {"personal-build": _NOTHING["personal-build"]}
    with _Draft(mock_server, pw_browser, answers=answers) as view:
        was = view.read()["parts"]
        now = view.finish()["parts"]
        assert now.pop(_BUILD) == "not drawn"
        for sel, box in now.items():
            assert box == pytest.approx(was[sel], abs=0.49), sel
            assert box[1] < was[_BUILD][1], sel


def test_a_part_with_nothing_to_say_gives_its_room_back(mock_server, pw_browser):
    # The draft route refuses a short list only, so its "nothing" is a failure.
    answers = {k: v for k, v in _NOTHING.items() if k != "draft-score"}
    with _Draft(mock_server, pw_browser, answers=answers) as view:
        got = view.finish()
        assert got["busy"] == []
        assert got["parts"][_BUILD] == "not drawn"
        assert got["parts"]["#csv-sugg-ds-skill-order"] == "not drawn"
        assert got["shown"][_LATE[0]] == _NO_COUNTERS


def test_a_failed_part_never_loads_for_ever(mock_server, pw_browser):
    with _Draft(mock_server, pw_browser, status=503, clock=True) as view:
        view.page.evaluate("window.__hold = []")
        view.page.evaluate("window.__release(true)")
        for _ in range(17):
            view.page.clock.run_for(1000)
            view.page.wait_for_timeout(20)
        _gave_back(view.page.evaluate(_READ, [_CARDS, _PARTS]))
        # The retries that follow do not bring the word back.
        for _ in range(20):
            view.page.clock.run_for(1000)
            view.page.wait_for_timeout(20)
            _gave_back(view.page.evaluate(_READ, [_CARDS, _PARTS]))
