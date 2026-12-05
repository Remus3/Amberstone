// web/js/panels/ds_card_rehide.test.mjs
//
// S144-U-427: a DS card or the GPI radar whose host the CALLER hid (or
// showed) comes back in the state its payload paints when the same payload
// is rendered again.
//
// Same shape as S144-U-426 (champ_select_card_rehide.test.mjs), measured on
// five more modules whose render() keeps a per-element signature and skips
// the paint when the signature has not moved:
//
//   ds_sweep.js / ds_profile.js / ds_skill_order.js / ds_matchup.js - their
//   own *ForChampSelect() entry points hide the block (`block.hidden = true;
//   return;`) while no champion is locked or the champion index has not
//   loaded, and active_match.js _amRenderDsCluster hides sweep, matchup and
//   profile between games, all without calling render(). When the same
//   champion came back with the same cached payload, render() matched the old
//   signature and returned early - the card stayed hidden for the cache life.
//
//   player_gpi.js - main.js's "View profile" click sets the radar's
//   hidden = false before showPlayerGpi(); with no profile yet (null payload,
//   signature already stamped) render() returned early and left an empty
//   visible box instead of the hidden cold-load state.
//
// The gate now skips only when the signature matches AND the host's hidden
// state is the one that payload paints. The element is a plain stand-in
// (render() touches only id, hidden, innerHTML, dataset and, since
// S144-U-695, the GPI radar's aria-busy attribute).

import test from "node:test";
import assert from "node:assert";

import { renderDsSweep, _resetDsSweep } from "./ds_sweep.js";
import { renderDsProfile, _resetDsProfile } from "./ds_profile.js";
import { renderDsSkillOrder, _resetDsSkillOrder } from "./ds_skill_order.js";
import { renderDsMatchup, _resetDsMatchup } from "./ds_matchup.js";
import { renderPlayerGpi, _resetPlayerGpi } from "./player_gpi.js";

function el(id) {
  const attrs = {};
  return {
    id, hidden: true, innerHTML: "", dataset: {},
    setAttribute(k, v) { attrs[k] = String(v); },
    removeAttribute(k) { delete attrs[k]; },
    getAttribute(k) { return Object.hasOwn(attrs, k) ? attrs[k] : null; },
  };
}

// Route-shaped payloads with synthetic values.
const SWEEP = {
  ok: true, champion: "Jinx", axis: "target_armor",
  points: [
    { x: 0, dps: 812.4 }, { x: 60, dps: 604.1 }, { x: 120, dps: 486.9 },
  ],
};
const PROFILE = {
  ok: true, champion: "Jinx", mode: "SR",
  axes: [
    { key: "burst", label: "Burst", pct: 42, tier: "mid", detail: "3 s" },
    { key: "waveclear", label: "Waveclear", pct: 71, tier: "high",
      detail: "fast", ranged_shove: true },
  ],
};
const SKILL = {
  ok: true, champion: "Jinx", max_order: ["Q", "W", "E"],
  max_order_str: "Q > W > E", ult_levels: [6, 11, 16],
};
const MATCHUP = {
  ok: true, champ_a: "Jinx", champ_b: "Kaisa", verdict: "even",
  swing_pct: 4.0, pct_a_removed: 0.3, pct_b_removed: 0.55, notes: [],
};
const MATCHUP_GRID = [
  { champ: "Kaisa", champA: "Jinx", role: "BOTTOM", isLane: true,
    payload: MATCHUP },
];
const GPI = {
  ok: true, mode: "sr", overall: 61.5, n_games: 40, min_games: 5,
  confidence: "ok", axes: [], champions: [],
};

// [label, mount id, render(el, payload), reset, payload]
const CARDS = [
  ["ds sweep", "csv-sugg-ds-sweep",
   (b, p) => renderDsSweep(b, p), _resetDsSweep, SWEEP],
  ["ds profile", "csv-sugg-ds-profile",
   (b, p) => renderDsProfile(b, p), _resetDsProfile, PROFILE],
  ["ds skill order", "csv-sugg-ds-skill-order",
   (b, p) => renderDsSkillOrder(b, p), _resetDsSkillOrder, SKILL],
  ["ds matchup", "csv-sugg-ds-matchup",
   (b, p) => renderDsMatchup(b, p, p ? MATCHUP_GRID : null),
   _resetDsMatchup, MATCHUP],
  ["gpi radar", "player-gpi-panel",
   (b, p) => renderPlayerGpi(b, p, "sr", ""), _resetPlayerGpi, GPI],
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
      // The caller's no-champion / between-games branch: hide, no render().
      b.hidden = true;
      // The same champion returns; the cache still holds the same payload.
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

  test(`${label}: a caller show does not leave an empty card on a null payload`,
    () => {
      reset();
      const b = el(id);
      b.hidden = false;
      render(b, null);
      assert.strictEqual(b.hidden, true, "cold load hides the card");
      // A caller un-hides the host before the payload lands (main.js's
      // "View profile" click does exactly this for the GPI radar).
      b.hidden = false;
      render(b, null);
      assert.strictEqual(b.hidden, true,
        "the same null payload hides the card again");
      render(b, payload);
      assert.strictEqual(b.hidden, false);
      assert.ok(b.innerHTML.length > 0);
    });
}
