// RM-2242: when the TFT lobby page is up, and the set facts it states.
import test from "node:test";
import assert from "node:assert/strict";
import { isTftLobby } from "../lib/tft_view_phase.js";

// last_match.js, which draws the review these rows open, binds a listener on load.
globalThis.document = { addEventListener() {}, getElementById: () => null,
  querySelector: () => null, querySelectorAll: () => [] };
globalThis.window = globalThis.window || globalThis;
const { tftSetFacts } = await import("./tft_lobby.js");

test("only an active TFT context in the lobby phase is a TFT lobby", () => {
  const on = { active: true, phase: "lobby" };
  assert.equal(isTftLobby({ tft_context: on }), true);
  for (const c of [null, undefined, "lobby", { ...on, active: false }, { ...on, phase: "match" },
    { ...on, phase: "post" }, { phase: "lobby" }]) {
    assert.equal(isTftLobby({ tft_context: c }), false);
  }
  assert.equal(isTftLobby(null), false);
});

test("the set facts keep every slot and never guess", () => {
  assert.deepEqual(tftSetFacts(null).map((f) => f[1]), ["-", "-", "-"]);
  assert.deepEqual(tftSetFacts({ set_id: 19, live_set: null, set_complete: false,
    book: { set_content_version: "16.23.1+riot-patch-notes" } }).map((f) => f[1]),
  ["19", "16.23", "Partial"]);
  assert.deepEqual(tftSetFacts({ set_id: 18, live_set: 19, set_complete: true,
    book: { set_content_version: "latest" } }).map((f) => f[1]), ["19", "-", "Complete"]);
});
