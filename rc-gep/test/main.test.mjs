// rc-gep/test/main.test.mjs
//
// Drives main's handler wiring with a FAKE GEP emitter (no Electron, no
// Overwolf, no game). Asserts: TFT-only enable, scrubbed forwarding of both
// event kinds, and setRequiredFeatures retry/backoff. Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";

import { wireGep, toForwardEnvelope, setRequiredFeaturesWithRetry } from "../src/main.js";
import { REDACTED } from "../src/scrub.js";

function fakeForwarder() {
  const sent = [];
  return {
    sent,
    send: (env) => {
      sent.push(env);
      return Promise.resolve({ ok: true, spooled: false });
    },
  };
}

const silentLogger = { info: () => {}, warn: () => {}, error: () => {} };

test("game-detected enables ONLY a TFT game and requests features", () => {
  const gep = new EventEmitter();
  const forwarder = fakeForwarder();
  const setCalls = [];
  wireGep({
    gep,
    forwarder,
    logger: silentLogger,
    setFeatures: (gameId, features) => {
      setCalls.push({ gameId, features });
      return Promise.resolve({ ok: true });
    },
  });

  let tftEnabled = false;
  gep.emit("game-detected", { gameId: 21570, enable: () => (tftEnabled = true) });
  assert.equal(tftEnabled, true);
  assert.equal(setCalls.length, 1);
  assert.equal(setCalls[0].gameId, 21570);
  assert.equal(setCalls[0].features.includes("augments"), false);
});

test("game-detected IGNORES a non-TFT game (no enable, no features)", () => {
  const gep = new EventEmitter();
  const forwarder = fakeForwarder();
  const setCalls = [];
  wireGep({
    gep,
    forwarder,
    logger: silentLogger,
    setFeatures: (gameId) => {
      setCalls.push(gameId);
      return Promise.resolve();
    },
  });

  let enabled = false;
  gep.emit("game-detected", { gameId: 5426, enable: () => (enabled = true) }); // League, not TFT
  assert.equal(enabled, false);
  assert.equal(setCalls.length, 0);
});

test("new-info-update and new-game-event are forwarded SCRUBBED", async () => {
  const gep = new EventEmitter();
  const forwarder = fakeForwarder();
  wireGep({ gep, forwarder, logger: silentLogger, setFeatures: () => Promise.resolve() });

  gep.emit("new-info-update", {
    gameId: 21570,
    feature: "me",
    gold: 30,
    augments: ["should-be-dropped"],
    token: "secret",
  });
  gep.emit("new-game-event", { gameId: 21570, name: "round_start", puuid: "abc" });

  // Let the fire-and-forget promises settle.
  await new Promise((r) => setImmediate(r));

  assert.equal(forwarder.sent.length, 2);
  const info = forwarder.sent[0];
  assert.equal(info.type, "new-info-update");
  assert.equal(info.gameId, 21570);
  assert.equal(info.event.gold, 30);
  assert.equal("augments" in info.event, false, "augments must be scrubbed before forward");
  assert.equal(info.event.token, REDACTED);

  const gameEv = forwarder.sent[1];
  assert.equal(gameEv.type, "new-game-event");
  assert.equal(gameEv.event.name, "round_start");
  assert.equal(gameEv.event.puuid, REDACTED);
});

test("toForwardEnvelope reads gameId from gameInfo.id fallback", () => {
  const env = toForwardEnvelope("new-info-update", { gameInfo: { id: 28164 }, me: { gold: 1 } });
  assert.equal(env.gameId, 28164);
  assert.equal(env.event.me.gold, 1);
  assert.equal(typeof env.ts, "number");
});

test("setRequiredFeaturesWithRetry retries then succeeds", async () => {
  let n = 0;
  const setFn = async () => {
    n += 1;
    if (n < 3) throw new Error("not ready");
    return "ok";
  };
  const res = await setRequiredFeaturesWithRetry(setFn, 21570, ["me"], {
    retries: 4,
    delayMs: 1,
    sleep: () => Promise.resolve(),
    logger: silentLogger,
  });
  assert.equal(res.ok, true);
  assert.equal(res.attempts, 3);
});

test("setRequiredFeaturesWithRetry gives up after exhausting retries", async () => {
  const setFn = async () => {
    throw new Error("never ready");
  };
  const res = await setRequiredFeaturesWithRetry(setFn, 21570, ["me"], {
    retries: 2,
    delayMs: 1,
    sleep: () => Promise.resolve(),
    logger: silentLogger,
  });
  assert.equal(res.ok, false);
  assert.equal(res.attempts, 3);
});
