"""
tests/snapshot_panels/test_build_pane_repaints_what_it_draws_s144u1071.py
S144-U-1071 (s144 uiux): the in-game BUILD pane repaints when anything it
draws changes.

THE DEFECT. _renderAmBuildBody (web/js/panels/active_match.js) skips a render
while its signature is the same, and the signature left out things the pane
draws: the words of a counter hint (only its criterion and met flag were in),
the items behind each enemy's damage donut, the "+N" figure under a Daemon
Slayer pick, a defensive pick's category and reason, and which team is mine
(the THREATS roster). When only one of those changed, the old one stayed.

THE FIX. The signature holds the values as they are drawn. Things that are not
drawn (a trinket, the order of an enemy's items, a fraction of a +N) still do
not repaint, so the icons and donuts do not flicker.

Headless: a blank same-origin page imports the real module and calls the real
render with the routes answered here. Date.now is moved past the pane's 4 s
cooldown, so no test sleeps for it. Names and numbers are made up.

RM-2280: the item name index lands on its own time, and its landing
(rc:items-ready, S144-U-608) repaints every BUILD pane from the same inputs.
One that landed between two draws took the nodes a test had just kept, so no
test draws before the index is in.
"""
import json

import pytest

_BLANK = "<!doctype html><html><body><div id='pane'></div></body></html>"

_HOOKS = """
() => {
  const real = Date.now.bind(Date);
  window.__skew = 0;
  Date.now = () => real() + window.__skew;
}
"""

# One render pass: draw, let the answers land, draw again from them.
_RENDER = """
async ({ lc, ids }) => {
  const m = await import('/js/panels/active_match.js');
  const el = document.getElementById('pane');
  const p = { champion: 'Jinx', level: 11 };
  const draw = () => m._renderAmBuildBody(el, p, { mode: 'SR' }, lc, ids);
  window.__skew += 60000;
  window.__answered = { preview: 0, plan: 0, order: 0 };
  draw();
  const t0 = performance.now();
  const landed = () => window.__answered.preview >= 1
    && window.__answered.plan >= 1 && window.__answered.order >= 2;
  while (!landed() && performance.now() - t0 < 8000) {
    await new Promise((r) => setTimeout(r, 10));
  }
  if (!landed()) throw new Error(JSON.stringify(window.__answered));
  const before = el.firstChild;
  draw();
  const q = (s) => Array.from(el.querySelectorAll(s));
  const out = {
    kept: !!before && before === el.firstChild && el.firstChild === window.__node,
    hints: q('.counter-chip').map((n) => n.textContent),
    high: q('.counter-chip--high').length,
    deltas: q('.bm-live .bm-delta').map((n) => n.textContent),
    threats: q('.threat-row .threat-portrait').map((n) => n.alt),
    defense: q('[data-def-item]').map((n) => n.getAttribute('aria-label')),
  };
  window.__node = el.firstChild;
  return out;
}
"""

# Counts an answer once its JSON was read, after the module's own handlers.
_COUNT_ANSWERS = """
() => {
  const f = window.fetch.bind(window);
  const kind = (u) => (u.includes('/api/ds-preview') ? 'preview'
    : u.includes('/api/build-plan') ? 'plan'
    : u.includes('/api/build-order') ? 'order' : null);
  window.fetch = async (u, o) => {
    const k = kind(String((u && u.url) || u));
    const r = await f(u, o);
    if (!k) return r;
    const json = r.json.bind(r);
    r.json = async () => {
      const j = await json();
      setTimeout(() => { window.__answered[k] += 1; }, 0);
      return j;
    };
    return r;
  };
}
"""

# RM-2280: nothing is drawn before the item index is in (see above).
_INDEX_IN = """
async () => {
  const { ITEMS } = await import('/js/lib/items_index.js');
  const t0 = performance.now();
  while (!ITEMS.ready) {
    if (performance.now() - t0 > 10000) throw new Error('no item index');
    await new Promise((r) => setTimeout(r, 10));
  }
}
"""

# Holds the item index back until the page's second /api/ds-preview request,
# the second draw, or for 500 ms when no draw comes first.
_LATE_INDEX = """
() => {
  const f = window.fetch.bind(window);
  let asked = 0;
  let open;
  const gate = new Promise((r) => { open = r; });
  window.fetch = async (u, o) => {
    const url = String((u && u.url) || u);
    if (url.includes('/api/ds-preview') && (asked += 1) === 2) open();
    const r = await f(u, o);
    if (url.includes('/data/items_index.json')) {
      setTimeout(open, 500);
      await gate;
    }
    return r;
  };
}
"""


def _preview():
    return {
        "ok": True,
        "ranked": [
            {"item_id": 3031, "name": "Infinity Edge", "delta_dps": 41.2,
             "scorer": "dps"},
            {"item_id": 3036, "name": "Lord Dominik's Regards",
             "delta_dps": 30.1, "scorer": "dps"},
        ],
        "target_stats": {"source": "live-items+base", "target_armor": 80,
                         "target_mr": 40, "target_max_hp": 2400,
                         "n_enemies": 2},
        "threat": {"summary": "burst threat", "burst_threat": 8,
                   "ad_threat": 3, "ap_threat": 3},
        "defensive": [{"item_id": 3026, "name": "Guardian Angel",
                       "category": "lifeline", "reason": "Zed can burst you"}],
    }


def _plan():
    return {
        "ok": True, "live": [],
        "counter_hints": [{
            "criterion": "fed", "satisfied": False, "severity": "med",
            "label": "Fed threat", "detail": "fed Zed 5/1 - build armor",
            "suggest_class": "armor"}],
    }


def _lc():
    def row(name, champ, team, items):
        return {"summonerName": name, "riotIdGameName": name,
                "championName": champ, "team": team,
                "items": [{"itemID": i, "slot": s}
                          for s, i in enumerate(items)]}
    return {
        "activePlayer": {"summonerName": "Tester"},
        "allPlayers": [
            row("Tester", "Jinx", "ORDER", [1055]),
            row("Foe One", "Zed", "CHAOS", [3142, 1036]),
            row("Foe Two", "Ahri", "CHAOS", [3157]),
        ],
    }


class _Pane:
    """The pane on a blank page, with the answers the test can change."""

    def __init__(self, page, url, late_index=False):
        self.page = page
        self.preview, self.plan, self.lc = _preview(), _plan(), _lc()
        self.mix_asks = []
        page.route("**/__pane", lambda r: r.fulfill(
            status=200, content_type="text/html", body=_BLANK))
        page.route("**/api/ds-preview", lambda r: self._json(r, self.preview))
        page.route("**/api/build-plan", lambda r: self._json(r, self.plan))
        page.route("**/api/build-order*", lambda r: self._json(
            r, {"ok": True, "order": []}))
        page.route("**/api/damage-mix*", self._mix)
        page.goto(url + "/__pane", wait_until="domcontentloaded",
                  timeout=15_000)
        page.evaluate(_HOOKS)
        page.evaluate(_COUNT_ANSWERS)
        if late_index:
            page.evaluate(_LATE_INDEX)
        page.evaluate(_INDEX_IN)

    @staticmethod
    def _json(route, body):
        route.fulfill(status=200, content_type="application/json",
                      body=json.dumps(body))

    def _mix(self, route):
        self.mix_asks.append(route.request.url)
        self._json(route, {"ok": True, "mix": {
            "physical": 1.0, "magical": 0.0, "true": 0.0, "on_hit": 0.0}})

    def draw(self):
        return self.page.evaluate(_RENDER, {"lc": self.lc, "ids": ["1055"]})

    def zed(self):
        return self.lc["allPlayers"][1]


@pytest.fixture
def pane(request, mock_server, pw_browser):
    ctx = pw_browser.new_context(ignore_https_errors=True,
                                 viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        yield _Pane(page, mock_server.url,
                    late_index=getattr(request, "param", False))
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]


def test_the_same_inputs_keep_the_same_nodes(pane):
    first = pane.draw()
    # Never vacuous: every part under test is on the pane.
    assert first["hints"] == ["Fed threatfed Zed 5/1 - build armor"], first
    assert first["deltas"] == ["+41", "+30"], first
    assert first["threats"] == ["Zed", "Ahri"], first
    assert first["defense"] == [
        "Guardian Angel, lifeline, Zed can burst you"], first
    assert pane.draw()["kept"] is True


@pytest.mark.parametrize("pane", [True], ids=["late-index"], indirect=True)
def test_a_late_item_index_does_not_take_the_nodes(pane):
    pane.draw()
    assert pane.draw()["kept"] is True


def test_what_is_not_drawn_does_not_repaint(pane):
    pane.draw()
    pane.zed()["items"].reverse()
    pane.zed()["items"].append({"itemID": 3340, "slot": 6})  # a trinket
    pane.preview["ranked"][0]["delta_dps"] = 41.4  # still "+41"
    assert pane.draw()["kept"] is True


def test_a_counter_hint_repaints_when_only_its_words_change(pane):
    pane.draw()
    hint = pane.plan["counter_hints"][0]
    hint["detail"] = "fed Zed 9/1 - build armor"
    got = pane.draw()
    assert got["hints"] == ["Fed threatfed Zed 9/1 - build armor"], got
    hint["severity"] = "high"
    assert pane.draw()["high"] == 1


def test_an_enemy_purchase_redraws_the_damage_donut(pane):
    pane.draw()
    asked = len(pane.mix_asks)
    # A damage item: the target armor / MR / HP caption does not move.
    pane.zed()["items"].append({"itemID": 6676, "slot": 2})
    with pane.page.expect_request("**/api/damage-mix*", timeout=5_000) as req:
        pane.draw()
    assert "6676" in req.value.url, req.value.url
    assert asked == 2, pane.mix_asks


def test_the_dps_figure_follows_the_rerank(pane):
    pane.draw()
    pane.preview["ranked"][0]["delta_dps"] = 57.0
    assert pane.draw()["deltas"] == ["+57", "+30"]


def test_a_defensive_pick_says_its_new_reason(pane):
    pane.draw()
    pane.preview["defensive"][0]["reason"] = "Ahri can burst you"
    assert pane.draw()["defense"] == [
        "Guardian Angel, lifeline, Ahri can burst you"]


def test_the_threats_row_appears_once_my_team_is_known(pane):
    # No items on my row, so my own item count cannot move the signature.
    pane.lc["allPlayers"][0]["items"] = []
    pane.lc["activePlayer"]["summonerName"] = ""
    assert pane.draw()["threats"] == []
    pane.lc["activePlayer"]["summonerName"] = "Tester"
    assert pane.draw()["threats"] == ["Zed", "Ahri"]
