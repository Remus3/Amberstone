"""
tests/snapshot_panels/test_champ_select_card_rehide.py
S144-U-426 (s144 uiux): a champ-select card that champ_select.js hid while
its inputs were short comes back when the same inputs return.

WHY. Four champ-select cards share one shape: the caller in
web/js/panels/champ_select.js hides the card itself
(`block.hidden = true; return;`) while its inputs are short - fewer than 5
committed allies for the DRAFT SCORE card (_csvRenderDraftScore), no ally or
no enemy for the two TEAM ANALYSIS CC chips (_csvRenderCcBlendedEhpThreat /
_csvRenderCcConditionalPressure), no locked champion for the personal
best-build card (_csvRenderPersonalBuild) - and calls the module's render()
again once they return. Each render() keeps a per-element signature and
skips the paint when the payload's signature has not moved. MEASURED on the
prior tree with this file: the caller's hide never touched that signature,
so when the same allies / champion came back with the same cached payload
(the route cache lives 5 minutes), render() matched the old signature and
returned early - the card stayed hidden. The gate now skips only when the
signature matches AND the card's hidden state is the one that payload
paints.

Drive path: /?ui_mock=1&mode=sr#champ-select (the shipped SR mock commits
five allies, five enemies and a locked champion, so all four cards fetch and
paint). The caller's short-input branch is reproduced by its own statement
(`hidden = true`), then the whole champ-select view re-renders synchronously
with the SAME session through the ui_mock hook window.__csvSeedRunePages
(the re-render the next state tick runs), so the real callers and the real
modules decide whether the card comes back. Synthetic values only: no game,
match or player id; champion ids come from the shipped mock.
"""
import json

from tests.snapshot_panels.conftest import _WS_STUB

_DRAFT = {
    "ok": True, "score": 54.4, "confidence": "MED", "band": [42.0, 58.0],
    "contributing": 2,
    "layers": [
        {"name": "matchup", "weight": 0.3, "sub_score": 0.5233, "n": 45,
         "trust": 0.9, "contributed": True},
        {"name": "base_wr", "weight": 0.25, "sub_score": 0.5764, "n": 13,
         "trust": 0.7222, "contributed": True},
    ],
}
_BLENDED = {
    "ok": True, "mode": "SR", "tier": "bad",
    "ally_avg_cc_blended_ehp": 2400, "enemy_avg_cc_blended_ehp": 2100,
    "ally_total_cc_seconds": 1.5, "enemy_total_cc_seconds": 3.0,
}
_COND = {
    "ok": True, "mode": "SR", "tier": "bad",
    "ally_total_cc_seconds": 1.2, "enemy_total_cc_seconds": 2.8,
}

_CARDS = ("csv-draft-score", "csv-sugg-cc-blended-ehp-threat",
          "csv-sugg-cc-conditional-pressure", "csv-personal-build")

_PAINTED = """(ids) => ids.every((id) => {
  const el = document.getElementById(id);
  return el && !el.hidden && !el.hasAttribute('aria-busy')
    && el.innerHTML.trim().length > 0;
})"""

_STATE = """(ids) => ids.map((id) => {
  const el = document.getElementById(id);
  return {id, hidden: el.hidden, text: el.textContent.replace(/\\s+/g, ' ')
          .trim()};
})"""

# Reproduce the caller's short-input branch for one card, then re-render
# the whole view with the same session, synchronously.
_HIDE_AND_RERENDER = """(id) => {
  document.getElementById(id).hidden = true;
  window.__csvSeedRunePages('__s144u426__', 'sr', {pages: [], builds: []});
  const el = document.getElementById(id);
  return {hidden: el.hidden,
          text: el.textContent.replace(/\\s+/g, ' ').trim()};
}"""


def _json(route, payload):
    route.fulfill(status=200, content_type="application/json",
                  body=json.dumps(payload))


def test_a_card_the_caller_hid_comes_back_on_the_same_inputs(
        mock_server, pw_browser):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.route("**/api/minimap-crop*",
               lambda r: r.fulfill(status=404, body=""))
    page.route("**/api/draft-score**", lambda r: _json(r, _DRAFT))
    page.route("**/api/cc-blended-ehp-threat**", lambda r: _json(r, _BLENDED))
    page.route("**/api/cc-conditional-pressure**",
               lambda r: _json(r, _COND))
    try:
        page.goto(mock_server.url + "/?ui_mock=1&mode=sr#champ-select",
                  wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function(_PAINTED, arg=list(_CARDS), timeout=10_000)
        assert page.evaluate(
            "() => typeof window.__csvSeedRunePages") == "function"
        before = {s["id"]: s for s in page.evaluate(_STATE, list(_CARDS))}
        after = {cid: page.evaluate(_HIDE_AND_RERENDER, cid)
                 for cid in _CARDS}
        ta_hidden = page.evaluate(
            "() => document.getElementById('csv-team-analysis').hidden")
        overflow = page.evaluate(
            "() => document.documentElement.scrollWidth"
            " - document.documentElement.clientWidth")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    for cid in _CARDS:
        assert before[cid]["hidden"] is False, before[cid]
        # The same inputs and the same cached payload: the card is shown
        # again with the text it painted, not stranded hidden.
        assert after[cid]["hidden"] is False, (cid, after[cid])
        assert after[cid]["text"] == before[cid]["text"], (cid, after[cid])
    assert "54.4" in after["csv-draft-score"]["text"]
    assert "3.0s" in after["csv-sugg-cc-blended-ehp-threat"]["text"]
    assert "2.8s" in after["csv-sugg-cc-conditional-pressure"]["text"]
    assert "Infinity Edge" in after["csv-personal-build"]["text"]
    # The TEAM ANALYSIS cluster reads its chips' hidden state; with the
    # chips back, the cluster is shown too.
    assert ta_hidden is False
    # 1920x920 design baseline: the cards coming back add no page overflow.
    assert overflow <= 0, overflow
