"""
tests/snapshot_panels/test_ds_card_rehide.py
S144-U-427 (s144 uiux): a DS card that its own champ-select entry point (or
active_match.js) hid comes back when the same champion returns.

WHY. Four DS cards share the S144-U-426 shape. Their entry points hide the
block themselves (`block.hidden = true; return;`) without calling render():
renderDsSkillOrderForChampSelect / renderDsSweepForChampSelect /
renderDsProfileForChampSelect / renderDsMatchupForChampSelect while no
champion is locked (my_champion 0) or the champion index has not loaded, and
active_match.js _amRenderDsCluster for sweep, matchup and profile between
games. Each render() keeps a per-element signature and skipped the paint when
the payload's signature had not moved, so when the same champion came back
with the same cached payload the card stayed hidden. MEASURED on the prior
tree with this file (red). The gate now skips only when the signature matches
AND the card's hidden state is the one that payload paints.

Drive path: /?ui_mock=1&mode=sr#champ-select (the shipped SR mock locks
champion 222 against a committed enemy roster). The skill-order card is the
one DS card champ select mounts: its caller's no-champion branch is reproduced
by its own statement (`hidden = true`), then the whole champ-select view
re-renders with the SAME session through the ui_mock hook
window.__csvSeedRunePages, so the real caller and module decide. The other
three cards are driven through their real entry points (the same module
instances the page loaded) on their real mounts: lock -> paint, unlock
(my_champion 0) -> hidden, lock again with the same cached payload -> shown.
Synthetic values only: no game, match or player id.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_SKILL = {
    "ok": True, "champion": "Jinx", "max_order": ["Q", "W", "E"],
    "max_order_str": "Q > W > E", "ult_levels": [6, 11, 16],
}
_SWEEP = {
    "ok": True, "champion": "Jinx", "axis": "target_armor",
    "points": [{"x": 0, "dps": 812.4}, {"x": 60, "dps": 604.1},
               {"x": 120, "dps": 486.9}],
}
_PROFILE = {
    "ok": True, "champion": "Jinx", "mode": "SR",
    "axes": [
        {"key": "burst", "label": "Burst", "pct": 42, "tier": "mid",
         "detail": "3 s"},
        {"key": "waveclear", "label": "Waveclear", "pct": 71,
         "tier": "high", "detail": "fast", "ranged_shove": True},
    ],
}
_MATCHUP = {
    "ok": True, "champ_a": "Jinx", "champ_b": "Darius", "verdict": "even",
    "swing_pct": 4.0, "pct_a_removed": 0.3, "pct_b_removed": 0.55,
    "notes": [],
}

_SKILL_ID = "csv-sugg-ds-skill-order"

_SKILL_HIDE_AND_RERENDER = """(id) => {
  const before = document.getElementById(id);
  const was = {hidden: before.hidden,
               text: before.textContent.replace(/\\s+/g, ' ').trim()};
  before.hidden = true;
  window.__csvSeedRunePages('__s144u427__', 'sr', {pages: [], builds: []});
  const el = document.getElementById(id);
  return {before: was, after: {hidden: el.hidden,
          text: el.textContent.replace(/\\s+/g, ' ').trim()}};
}"""

# Drive the three DS-cluster cards through their real entry points: wait for
# each payload to land in the module cache, then lock / unlock / lock again
# synchronously and read each card back.
_CLUSTER = """async () => {
  const sw = await import('/js/panels/ds_sweep.js');
  const pr = await import('/js/panels/ds_profile.js');
  const mu = await import('/js/panels/ds_matchup.js');
  const cs = {my_champion: 222,
              their_team: [{championId: 122, assignedPosition: 'TOP'}]};
  const off = {my_champion: 0, their_team: []};
  const cards = [
    ['csv-sugg-ds-sweep', sw.renderDsSweepForChampSelect],
    ['csv-sugg-ds-profile', pr.renderDsProfileForChampSelect],
    ['csv-sugg-ds-matchup', mu.renderDsMatchupForChampSelect],
  ];
  const read = (id) => {
    const el = document.getElementById(id);
    return {hidden: el.hidden,
            text: el.textContent.replace(/\\s+/g, ' ').trim()};
  };
  const deadline = Date.now() + 8000;
  for (;;) {
    for (const [id, fn] of cards) fn(cs, id);
    if (cards.every(([id]) => read(id).text.length > 0
                     && !read(id).hidden)) break;
    if (Date.now() > deadline) break;
    await new Promise((r) => setTimeout(r, 100));
  }
  const out = {};
  for (const [id, fn] of cards) {
    fn(cs, id);
    const before = read(id);
    fn(off, id);
    const off_ = read(id);
    fn(cs, id);
    out[id] = {before, off: off_, after: read(id)};
  }
  return out;
}"""


def _json(route, payload):
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(payload))


def test_a_ds_card_its_caller_hid_comes_back_on_the_same_champion(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/ds-skill-order**", lambda r: _json(r, _SKILL))
    page.route("**/api/ds-sweep**", lambda r: _json(r, _SWEEP))
    page.route("**/api/ds-profile**", lambda r: _json(r, _PROFILE))
    page.route("**/api/ds-matchup**", lambda r: _json(r, _MATCHUP))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(
            """(id) => { const el = document.getElementById(id);
                 return el && !el.hidden && !el.hasAttribute('aria-busy')
                   && el.innerHTML.trim().length > 0; }""",
            arg=_SKILL_ID, timeout=10_000)
        assert page.evaluate(
            "() => typeof window.__csvSeedRunePages") == "function"
        skill = page.evaluate(_SKILL_HIDE_AND_RERENDER, _SKILL_ID)
        cluster = page.evaluate(_CLUSTER)
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    # Skill order: the champ-select caller hid it; the same session and the
    # same cached payload bring it back with the text it painted.
    assert skill["before"]["hidden"] is False, skill
    assert "Q > W > E" in skill["before"]["text"], skill
    assert skill["after"]["hidden"] is False, skill
    assert skill["after"]["text"] == skill["before"]["text"], skill
    for cid, got in cluster.items():
        assert got["before"]["hidden"] is False, (cid, got)
        assert got["before"]["text"], (cid, got)
        # Unlocked: the entry point hides the card itself.
        assert got["off"]["hidden"] is True, (cid, got)
        # Locked again, same cached payload: shown, same text.
        assert got["after"]["hidden"] is False, (cid, got)
        assert got["after"]["text"] == got["before"]["text"], (cid, got)
    assert "Waveclear" in cluster["csv-sugg-ds-profile"]["after"]["text"]
    # 1920x920 design baseline: the cards coming back add no page overflow.
    assert overflow <= 0, overflow
