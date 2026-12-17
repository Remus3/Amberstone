// web/js/lib/overlay_tft_source.test.mjs
//
// S144-U-809: the overlay TFT Vitals source label never calls a screen read
// "ROUND FEED". The overlay twin of S144-U-808 (the Active Match status line,
// web/js/panels/active_match.js _amTftVisionOnly). Run with `node --test`.
//
// MEASURED (this lane, before the fix): the recorded s136 run
// ops/runtime/tft_qa/20261025-162857 opens with rows 0-4 (game clock 0:03 to
// 1:28) of one shape - liveclient {game_mode TFT, source tft_standalone,
// live_api false, game_time_s, game_time} with no as_of and no hp / standing
// (no per-round file yet), the coach's stage / level / health / gold read
// from the screen, and the served provenance block coach.tft_live =
// {source tft_standalone, live_api false, eog false, line "TFT standalone
// client: live data unavailable - vision only."}. tftOverlayModel labelled
// that "ROUND FEED" because it keyed on liveclient.source alone, so the
// overlay said the vitals came from the round file while the server said
// there was none. Row 5 (as of 1:38, eog true) is the first real round file.
//
// The payloads below are those rows' coach and liveclient, every identifier
// dropped (RM-906): no game id, no summoner id, no team context.

import test from "node:test";
import assert from "node:assert";

import { tftOverlayModel } from "./overlay_tft.js";

const VISION_ONLY = {
  source: "tft_standalone", live_api: false, eog: false,
  line: "TFT standalone client: live data unavailable - vision only.",
};
const ROUND_FILE = {
  source: "tft_standalone", live_api: false, eog: true,
  line: "TFT standalone client: no Live Client API - vision only, "
    + "board/HP from the per-round stats file.",
};
const AS_OF = { game_s: 98, clock: "1:38", age_s: 8.1, basis: "combat_start" };

// Recorded row 4 of run 20261025-162857 (gt 88.4), identifiers dropped.
function row4() {
  return {
    mode_key: "tft",
    liveclient: {
      game_mode: "TFT", source: "tft_standalone", live_api: false,
      game_time_s: 88.4, game_time: "1:28",
    },
    coach: {
      mode: "tft", game_time_s: 83.8, stage: 1, round: 3, level: 1, gold: 0,
      health: 100, stage_round: "1-3", game_time: "1:28",
      tft_live: { ...VISION_ONLY },
    },
  };
}

// Recorded row 5 (gt 106.1): the first round file landed, as of 1:38.
function row5() {
  const s = row4();
  s.liveclient = {
    ...s.liveclient, game_time_s: 106.1, game_time: "1:46", hp: null,
    standing: null, eliminated: null, board_size: 0, players_alive: null,
    as_of: { ...AS_OF },
  };
  s.coach.stage_round = "1-4";
  s.coach.tft_as_of = { ...AS_OF };
  s.coach.tft_live = { ...ROUND_FILE };
  return s;
}

const vit = (m) => Object.fromEntries(m.vitals.map((v) => [v.key, v.text]));

test("recorded game-start screen read (row 4) is SCREEN READ, never ROUND FEED", () => {
  const m = tftOverlayModel(row4());
  assert.strictEqual(m.active, true);
  assert.strictEqual(m.source, "SCREEN READ");
  assert.strictEqual(m.time, "1:28");
  assert.strictEqual(m.asOf, "");
  assert.deepStrictEqual(vit(m), {
    hp: "100", place: "-", alive: "-", stage: "1-3", level: "1", gold: "0",
  });
});

test("every recorded vision-only clock (rows 0-4) reads SCREEN READ", () => {
  for (const [gt, clock] of [[3.2, "0:03"], [28.5, "0:28"], [48.3, "0:48"],
    [68.6, "1:08"], [88.4, "1:28"]]) {
    const s = row4();
    s.liveclient.game_time_s = gt;
    s.liveclient.game_time = clock;
    const m = tftOverlayModel(s);
    assert.strictEqual(m.source, "SCREEN READ", clock);
    assert.strictEqual(m.time, clock);
  }
});

test("the first round file (row 5, eog true, as of 1:38) is ROUND FEED with its age", () => {
  const m = tftOverlayModel(row5());
  assert.strictEqual(m.source, "ROUND FEED");
  assert.strictEqual(m.asOf, "as of 1:38");
  assert.strictEqual(m.lobbyWords, "as of 1:38");
});

test("an as-of clock wins over a vision-only block, as on the dashboard", () => {
  // From the liveclient copy ...
  const a = row4();
  a.liveclient.as_of = { ...AS_OF };
  assert.strictEqual(tftOverlayModel(a).source, "ROUND FEED");
  // ... or from the coach copy alone.
  const b = row4();
  b.coach.tft_as_of = { ...AS_OF };
  assert.strictEqual(tftOverlayModel(b).source, "ROUND FEED");
  // A malformed clock is no as-of: still a screen read.
  const c = row4();
  c.coach.tft_as_of = { clock: "soon" };
  assert.strictEqual(tftOverlayModel(c).source, "SCREEN READ");
});

test("eog true without an as-of (pre-RM-953 server) keeps ROUND FEED", () => {
  const s = row4();
  s.coach.tft_live = { ...ROUND_FILE };
  assert.strictEqual(tftOverlayModel(s).source, "ROUND FEED");
});

test("a missing, malformed or non-standalone block is not provenance: ROUND FEED", () => {
  for (const block of [undefined, null, "vision only", [VISION_ONLY], {},
    { ...VISION_ONLY, eog: "false" }, { ...VISION_ONLY, live_api: null },
    { ...VISION_ONLY, source: "none" }, { ...VISION_ONLY, source: "live_client" }]) {
    const s = row4();
    if (block === undefined) delete s.coach.tft_live;
    else s.coach.tft_live = block;
    assert.strictEqual(tftOverlayModel(s).source, "ROUND FEED", JSON.stringify(block));
  }
});

test("a Live Client feed stays LIVE whatever the block says", () => {
  const s = row4();
  s.liveclient.live_api = true;
  assert.strictEqual(tftOverlayModel(s).source, "LIVE");
});

test("no standalone liveclient source keeps the empty label", () => {
  const s = row4();
  delete s.liveclient.source;
  assert.strictEqual(tftOverlayModel(s).source, "");
  assert.strictEqual(tftOverlayModel({ mode_key: "tft", coach: row4().coach }).source, "");
});
