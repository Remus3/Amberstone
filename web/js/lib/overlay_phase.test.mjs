// web/js/lib/overlay_phase.test.mjs
//
// RC-PHASE-SURFACES (docs/OVERLAY_DOCTRINE.md section 10): the pure half of the
// phase map, one block per phase. Run with `node --test`; the pytest wrapper in
// tests/snapshot_panels/test_overlay_phase_surfaces.py runs this file, and the
// real-browser half lives there too. The shapes come from /api/state as served:
// lcu.phase (lcu/snapshot_shape.py capture_state, the LCU
// /lol-gameflow/v1/gameflow-phase body, or None when it names no phase),
// liveclient (dashboard/_liveclient.py, {} until a game answers on :2999) and
// mode_key.

import test from "node:test";
import assert from "node:assert";

import {
  OVERLAY_PHASES,
  PHASE_UNKNOWN,
  PHASE_WIDGETS,
  overlayPhaseFromState,
  nextOverlayPhase,
  widgetAllowedInPhase,
  stampOverlayPhase,
} from "./overlay_phase.js";

const FEED = { level: 6, game_time_s: 120 };

function st(phase, liveclient, mode_key = "sr") {
  return { mode_key, lcu: { phase }, liveclient };
}

test("lobby: every idle and queueing LCU phase with no :2999 feed", () => {
  for (const p of ["None", "Lobby", "Matchmaking", "ReadyCheck", "CheckedIntoTournament"]) {
    assert.strictEqual(overlayPhaseFromState(st(p, {})), "lobby", p);
  }
  // RC pre-flips mode_key during the lobby; the phase still reads lobby.
  assert.strictEqual(overlayPhaseFromState(st("Lobby", {}, "aram")), "lobby");
});

test("lobby: a stale :2999 read does not turn a queueing phase into a game", () => {
  assert.strictEqual(overlayPhaseFromState(st("Lobby", FEED)), "lobby");
  assert.strictEqual(overlayPhaseFromState(st("ReadyCheck", FEED)), "lobby");
});

test("champ-select: the LCU phase wins over everything, feed or not", () => {
  assert.strictEqual(overlayPhaseFromState(st("ChampSelect", {})), "champ-select");
  assert.strictEqual(overlayPhaseFromState(st("ChampSelect", FEED)), "champ-select");
  assert.strictEqual(overlayPhaseFromState(st("ChampSelect", null, "aram")), "champ-select");
});

test("loading: GameStart, or InProgress before :2999 answers in a feed mode", () => {
  assert.strictEqual(overlayPhaseFromState(st("GameStart", {})), "loading");
  assert.strictEqual(overlayPhaseFromState(st("GameStart", {}, "tft")), "loading");
  for (const mode of ["sr", "aram", "arena", "brawl"]) {
    assert.strictEqual(overlayPhaseFromState(st("InProgress", {}, mode)), "loading", mode);
    assert.strictEqual(overlayPhaseFromState(st("Reconnect", null, mode)), "loading", mode);
  }
});

test("in-game: the feed is up, or the mode has no feed (TFT)", () => {
  assert.strictEqual(overlayPhaseFromState(st("InProgress", FEED)), "in-game");
  assert.strictEqual(overlayPhaseFromState(st("GameStart", FEED)), "in-game");
  assert.strictEqual(overlayPhaseFromState(st("Reconnect", FEED)), "in-game");
  // TFT runs with nothing on :2999 (S134 T1, measured 2026-10-25).
  assert.strictEqual(overlayPhaseFromState(st("InProgress", {}, "tft")), "in-game");
});

test("in-game: the LCU blink keeps the game (lcu_summary drops old snapshots)", () => {
  // dashboard/_liveclient.lcu_summary returns {} for a snapshot older than 5 s,
  // so a real game runs with no lcu.phase for long stretches.
  assert.strictEqual(overlayPhaseFromState({ mode_key: "sr", lcu: {}, liveclient: FEED }), "in-game");
  assert.strictEqual(overlayPhaseFromState({ mode_key: "sr", liveclient: FEED }), "in-game");
  assert.strictEqual(overlayPhaseFromState(st(null, FEED)), "in-game");
  // "None" with a game process up (practice tool, replay): trust the feed.
  assert.strictEqual(overlayPhaseFromState(st("None", FEED)), "in-game");
  // An unmodelled phase string is no claim either.
  assert.strictEqual(overlayPhaseFromState(st("WatchInProgress", FEED)), "in-game");
});

test("post-game: every end phase, and :2999 answering late does not undo it", () => {
  for (const p of ["WaitingForStats", "PreEndOfGame", "EndOfGame", "TerminatedInError"]) {
    assert.strictEqual(overlayPhaseFromState(st(p, {})), "post-game", p);
    assert.strictEqual(overlayPhaseFromState(st(p, FEED)), "post-game", p + " + feed");
  }
});

test("post-game holds across an LCU blink while the feed still answers", () => {
  const blink = { mode_key: "sr", lcu: {}, liveclient: FEED };
  assert.strictEqual(nextOverlayPhase("post-game", blink), "post-game");
  // A definite phase releases the hold.
  assert.strictEqual(nextOverlayPhase("post-game", st("InProgress", FEED)), "in-game");
  assert.strictEqual(nextOverlayPhase("post-game", st("Lobby", {})), "lobby");
  // The feed going away releases it too.
  assert.strictEqual(nextOverlayPhase("post-game", { mode_key: "sr", lcu: {}, liveclient: {} }), PHASE_UNKNOWN);
  // No other phase is sticky: a mid-game blink stays in-game by the feed alone.
  assert.strictEqual(nextOverlayPhase("in-game", blink), "in-game");
  assert.strictEqual(nextOverlayPhase("", blink), "in-game");
});

// s144 true-audit (S144-T-1882..1885): the branches below shipped unpinned - each
// assertion was mutation-tested against overlay_phase.js and goes red when its
// line is broken.

test("unknown: an unmodelled phase string with no feed is no claim (S144-T-1882)", () => {
  // Only "None" reads lobby without a feed; any other unmodelled phase string
  // (FailedToLaunch, a spectate phase, a phase Riot adds later) gates nothing.
  for (const p of ["FailedToLaunch", "WatchInProgress", "SomeFuturePhase", "none", " None"]) {
    assert.strictEqual(overlayPhaseFromState(st(p, {})), PHASE_UNKNOWN, p);
    assert.strictEqual(overlayPhaseFromState(st(p, null)), PHASE_UNKNOWN, p + " null feed");
  }
});

test("in-game: a game phase in a mode RC has not resolved never waits for a feed (S144-T-1883)", () => {
  // FEED_MODE_KEYS is the only list that turns a feedless InProgress into the
  // loading screen; an unresolved, blank or non-string mode_key fails open.
  // (st() defaults an undefined mode_key to "sr", so the absent key is its own row.)
  assert.strictEqual(overlayPhaseFromState({ lcu: { phase: "InProgress" }, liveclient: {} }), "in-game");
  for (const mode of [null, "", "client", "SR", 7, ["sr"]]) {
    for (const p of ["InProgress", "Reconnect"]) {
      assert.strictEqual(overlayPhaseFromState(st(p, {}, mode)), "in-game", p + " " + String(mode));
    }
    // GameStart is the loading screen whatever the mode says.
    assert.strictEqual(overlayPhaseFromState(st("GameStart", {}, mode)), "loading", String(mode));
  }
});

test("post-game: only a BLANK phase holds; any phase string releases it (S144-T-1884)", () => {
  // The hold bridges the lcu_summary blink alone. "None" and an unmodelled
  // string are not definite phases, but holding on them would gate a feed-backed
  // field on uncertainty, so they release to in-game (fail open).
  assert.strictEqual(nextOverlayPhase("post-game", st("None", FEED)), "in-game");
  assert.strictEqual(nextOverlayPhase("post-game", st("WatchInProgress", FEED)), "in-game");
  assert.strictEqual(nextOverlayPhase("post-game", st("Reconnect", FEED)), "in-game");
  // Blank in every shape the envelope can carry holds.
  for (const blank of [{ lcu: {} }, { lcu: null }, {}, { lcu: { phase: null } },
    { lcu: { phase: "" } }, { lcu: { phase: 12 } }]) {
    const s = Object.assign({ mode_key: "sr", liveclient: FEED }, blank);
    assert.strictEqual(nextOverlayPhase("post-game", s), "post-game", JSON.stringify(blank));
  }
  // A definite post-game phase stays post-game whatever came before.
  assert.strictEqual(nextOverlayPhase("in-game", st("EndOfGame", FEED)), "post-game");
});

test("stampOverlayPhase: the hold reads the previous stamp off the body (S144-T-1885)", () => {
  const doc = { body: { dataset: { shell: "overlay" } } };
  assert.strictEqual(stampOverlayPhase(doc, st("EndOfGame", FEED)), true);
  assert.strictEqual(doc.body.dataset.ovxPhase, "post-game");
  // The LCU blinks while :2999 still answers: the stamp must not flip to in-game.
  const blink = { mode_key: "sr", lcu: {}, liveclient: FEED };
  assert.strictEqual(stampOverlayPhase(doc, blink), false);
  assert.strictEqual(doc.body.dataset.ovxPhase, "post-game");
  // The feed going away releases it, and the change is reported.
  assert.strictEqual(stampOverlayPhase(doc, { mode_key: "sr", lcu: {}, liveclient: {} }), true);
  assert.strictEqual(doc.body.dataset.ovxPhase, PHASE_UNKNOWN);
  // Without a prior post-game stamp the same blink is the game.
  const fresh = { body: { dataset: { shell: "overlay" } } };
  assert.strictEqual(stampOverlayPhase(fresh, blink), true);
  assert.strictEqual(fresh.body.dataset.ovxPhase, "in-game");
});

test("unknown: no phase and no feed, and garbage never throws", () => {
  for (const bad of [null, undefined, 7, "x", [], {}, { lcu: "x", liveclient: "y" },
    { lcu: { phase: 12 }, liveclient: [] }, { lcu: {}, liveclient: {} }]) {
    assert.strictEqual(overlayPhaseFromState(bad), PHASE_UNKNOWN, JSON.stringify(bad));
  }
});

test("the gate: every widget in-game, the list elsewhere, unknown fails open", () => {
  const SOME = "w-objgauges"; // a live-only widget no pre-game row names
  assert.strictEqual(widgetAllowedInPhase(SOME, "in-game"), true);
  assert.strictEqual(widgetAllowedInPhase("w-tft-board", "in-game"), true);
  for (const phase of ["lobby", "champ-select", "loading", "post-game"]) {
    assert.strictEqual(widgetAllowedInPhase(SOME, phase), false, phase);
    assert.strictEqual(widgetAllowedInPhase("w-tft-board", phase), false, phase);
    for (const id of PHASE_WIDGETS[phase]) {
      assert.strictEqual(widgetAllowedInPhase(id, phase), true, phase + " " + id);
    }
  }
  // Not a phase at all: the operator's flags and the data gates are the only
  // gates left (the state before the first tick, and any LCU blink).
  for (const phase of [PHASE_UNKNOWN, "", undefined, "garbage", "__proto__", "constructor"]) {
    assert.strictEqual(widgetAllowedInPhase(SOME, phase), true, String(phase));
  }
});

test("the map keeps w-build placed in champ select and loading", () => {
  // w-build hosts #csv-sugg-ds-matchup and #am-draft-elo (web/index.html). Placed,
  // not answering: both read the live :2999 roster, so neither paints a matchup
  // before the feed (doctrine section 10; RM-1384 / RM-1385 hold the live half).
  assert.ok(PHASE_WIDGETS["champ-select"].includes("w-build"));
  assert.ok(PHASE_WIDGETS.loading.includes("w-build"));
  assert.deepStrictEqual(PHASE_WIDGETS.lobby, []);
  assert.deepStrictEqual(PHASE_WIDGETS["post-game"], []);
  assert.deepStrictEqual(
    OVERLAY_PHASES.slice().sort(),
    ["champ-select", "in-game", "loading", "lobby", "post-game"]
  );
});

test("stampOverlayPhase: overlay shell only, reports a change exactly once", () => {
  const doc = { body: { dataset: { shell: "overlay" } } };
  assert.strictEqual(stampOverlayPhase(doc, st("Lobby", {})), true);
  assert.strictEqual(doc.body.dataset.ovxPhase, "lobby");
  assert.strictEqual(stampOverlayPhase(doc, st("Lobby", {})), false);
  assert.strictEqual(stampOverlayPhase(doc, st("ChampSelect", {})), true);
  assert.strictEqual(doc.body.dataset.ovxPhase, "champ-select");
  // The 1920 dashboard is never stamped.
  const dash = { body: { dataset: {} } };
  assert.strictEqual(stampOverlayPhase(dash, st("Lobby", {})), false);
  assert.strictEqual(dash.body.dataset.ovxPhase, undefined);
  // A hostile document degrades to "no change", never a throw.
  assert.strictEqual(stampOverlayPhase(null, st("Lobby", {})), false);
  assert.strictEqual(stampOverlayPhase({ get body() { throw new Error("x"); } }, {}), false);
});
