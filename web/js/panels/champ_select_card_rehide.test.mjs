// web/js/panels/champ_select_card_rehide.test.mjs
//
// S144-U-426: a champ-select card the CALLER hid comes back when the same
// payload is rendered again.
//
// The four champ-select cards below share one shape: champ_select.js hides
// the card itself (`block.hidden = true; return;`) while its inputs are short
// (fewer than 5 allies for the draft score, no ally or no enemy for the two
// CC chips, no locked champion for the personal build), then calls the
// module's render() again once the inputs return. Each render() keeps a
// per-element signature and skips the paint when the payload's signature has
// not moved. MEASURED on the prior tree: the caller's hide never touched that
// signature, so when the same allies / champion came back with the same
// cached payload, render() matched the old signature and returned early -
// the card stayed hidden for the rest of the TTL (5 min) or until the payload
// changed. The gate now skips only when the signature matches AND the card's
// hidden state is the one that payload paints.
//
// The element is a plain stand-in (render() touches only id, hidden,
// innerHTML and dataset); tests/snapshot_panels/
// test_champ_select_card_rehide.py drives the same flow on the real page.

import test from "node:test";
import assert from "node:assert";

import {
  renderDraftScore, _resetDraftScore,
} from "./draft_score.js";
import {
  renderCcBlendedEhpThreat, _resetCcBlendedEhpThreat,
} from "./cc_blended_ehp_threat.js";
import {
  renderCcConditionalPressure, _resetCcConditionalPressure,
} from "./cc_conditional_pressure.js";
import {
  renderPersonalBuild, _resetPersonalBuild,
} from "./personal_build.js";

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {} };
}

// Real-shaped payloads (synthetic values, route shapes).
const DRAFT = {
  ok: true, score: 54.4, confidence: "MED", band: [42, 58], contributing: 1,
  layers: [
    { name: "matchup", weight: 0.3, sub_score: 0.52, n: 45, contributed: true },
  ],
};
const BLENDED = {
  ok: true, tier: "bad", ally_avg_cc_blended_ehp: 2400,
  enemy_avg_cc_blended_ehp: 2100, ally_total_cc_seconds: 1.5,
  enemy_total_cc_seconds: 3.0,
};
const COND = {
  ok: true, tier: "bad", ally_total_cc_seconds: 1.2,
  enemy_total_cc_seconds: 2.8,
};
const BUILD = {
  champion: "Jinx", mode: "sr", games: 40, win_rate: 0.55,
  baseline_win_rate: 0.5, confidence: "ok",
  items: [
    { item_id: 3031, name: "Infinity Edge", games: 30, wins: 18,
      win_rate: 0.6, adj_win_rate: 0.58, lift: 0.08, is_boots: false },
  ],
  most_common_build: [3031],
};

const CARDS = [
  ["draft score", "csv-draft-score", renderDraftScore, _resetDraftScore, DRAFT],
  ["cc blended chip", "csv-sugg-cc-blended-ehp-threat",
   renderCcBlendedEhpThreat, _resetCcBlendedEhpThreat, BLENDED],
  ["cc conditional chip", "csv-sugg-cc-conditional-pressure",
   renderCcConditionalPressure, _resetCcConditionalPressure, COND],
  ["personal build", "csv-personal-build", renderPersonalBuild,
   _resetPersonalBuild, BUILD],
];

for (const [label, id, render, reset, payload] of CARDS) {
  test(`${label}: a caller hide does not strand the card on the same payload`,
    () => {
      reset();
      const b = el(id);
      render(b, payload);
      assert.strictEqual(b.hidden, false, "first paint shows the card");
      const painted = b.innerHTML;
      assert.ok(painted.length > 0);
      // champ_select.js short-roster branch: hide, return, no render().
      b.hidden = true;
      // The same inputs return; the cache still holds the same payload.
      render(b, payload);
      assert.strictEqual(b.hidden, false,
        "the card shows again for the payload it painted");
      assert.strictEqual(b.innerHTML, painted);
    });

  test(`${label}: an unchanged visible card is not rebuilt`, () => {
    reset();
    const b = el(id);
    render(b, payload);
    // A marker the render would overwrite if it rebuilt the DOM.
    b.innerHTML = "<i>kept</i>";
    render(b, payload);
    assert.strictEqual(b.hidden, false);
    assert.strictEqual(b.innerHTML, "<i>kept</i>",
      "the sig-dedup gate still skips an unchanged, visible card");
  });

  test(`${label}: a null payload keeps the card hidden, then paints`, () => {
    reset();
    const b = el(id);
    b.hidden = false;
    render(b, null);
    assert.strictEqual(b.hidden, true, "cold load hides the card");
    render(b, null);
    assert.strictEqual(b.hidden, true);
    render(b, payload);
    assert.strictEqual(b.hidden, false);
  });
}
