// rc-gep/src/main.js
//
// RC-GEP ow-electron main process. Reads Overwolf GEP (Game Events Provider)
// TFT events and forwards them, scrubbed, to RC over loopback.
//
// Testability: ALL wiring logic lives in pure, injectable functions
// (wireGep, setRequiredFeaturesWithRetry, toForwardEnvelope). The electron /
// ow-electron import is DYNAMIC and only happens inside bootstrap(), which is
// gated behind the RC_GEP_NO_BOOTSTRAP env guard. So a unit test can
// `import` this module, inject a fake GEP emitter and a fake forwarder, and
// drive every handler WITHOUT installing or launching Electron.
//
// What bootstrap() does on app ready (operator-pending dev credentials):
//   - app.overwolf.disableAnonymousAnalytics() on EVERY launch.
//   - the Overwolf CMP launch check on EVERY launch (consent.js); ads only
//     after it resolves, plus the Manage ad-privacy IPC for the renderer.
//   - packages.gep.on('game-detected', e => e.enable()) for TFT ids ONLY.
//   - setRequiredFeatures(gameId, FEATURES) WITH retry/backoff. FEATURES
//     EXCLUDES augments (see features.js).
//   - subscribe new-info-update and new-game-event; forward each scrubbed
//     event to RC via the Forwarder (forward.js).
//   - League (s185 C33): wireLolGep enables ONLY in-game League 5426 with
//     LOL_FEATURES and feeds lol_recorder.js, which buffers own-row data in
//     memory and releases a review to the window only after the match ends.
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import { scrub, scrubInfoUpdate } from "./scrub.js";
import { Forwarder, loadToken, defaultSpoolPath } from "./forward.js";
import { FEATURES, LOL_FEATURES, isTftGameId, isLolGameId } from "./features.js";
import { createDesktopWindow } from "./window.js";
import { createConsentGate, wireConsentIpc } from "./consent.js";
import { createLolRecorder, createLolStore, gepPayloads, wireLolIpc } from "./lol_recorder.js";

// Minimal console logger that NEVER prints a token or a raw event body.
const defaultLogger = {
  info: (...a) => console.log("[rc-gep]", ...a),
  warn: (...a) => console.warn("[rc-gep]", ...a),
  error: (...a) => console.error("[rc-gep]", ...a),
};

// setRequiredFeatures(gameId, FEATURES) with bounded retry + linear backoff.
// setFn must return a promise (ow-electron GEP setRequiredFeatures does).
// Injectable sleep keeps the unit test instant.
export async function setRequiredFeaturesWithRetry(setFn, gameId, features, opts = {}) {
  const retries = opts.retries == null ? 4 : opts.retries;
  const delayMs = opts.delayMs == null ? 500 : opts.delayMs;
  const sleep = opts.sleep || ((ms) => new Promise((r) => setTimeout(r, ms)));
  const logger = opts.logger || defaultLogger;
  let lastErr;
  for (let attempt = 0; attempt <= retries; attempt++) {
    if (attempt > 0) await sleep(delayMs * attempt);
    try {
      const result = await setFn(gameId, features);
      return { ok: true, attempts: attempt + 1, result };
    } catch (err) {
      lastErr = err;
      logger.warn(
        "setRequiredFeatures attempt " + (attempt + 1) + " failed for game " + gameId
      );
    }
  }
  logger.error("setRequiredFeatures gave up for game " + gameId);
  return { ok: false, attempts: retries + 1, error: lastErr && lastErr.message };
}

// Build the JSON envelope RC receives. The scrubbed event is nested so the
// RC-side normaliser can branch on `type` and read `event` (the GEP payload).
// An info update whose feature.key is not an INFO_MAP key (RM-2161: the roster,
// anything unknown) yields NULL: the caller forwards nothing.
export function toForwardEnvelope(type, rawEvent) {
  const gameId =
    rawEvent && (rawEvent.gameId != null
      ? rawEvent.gameId
      : rawEvent.gameInfo && rawEvent.gameInfo.id != null
        ? rawEvent.gameInfo.id
        : null);
  const event = type === "new-info-update" ? scrubInfoUpdate(rawEvent) : scrub(rawEvent);
  if (event === null && type === "new-info-update") return null;
  return {
    type,
    gameId: gameId == null ? null : Number(gameId),
    ts: Date.now(),
    event,
  };
}

// Extract a game id from a game-detected event across ow-electron shapes.
function detectedGameId(e) {
  if (!e) return null;
  if (e.gameId != null) return e.gameId;
  if (e.gameInfo && e.gameInfo.id != null) return e.gameInfo.id;
  if (e.id != null) return e.id;
  return null;
}

// wireGep: attach handlers to a GEP emitter. Returns the handler set so a test
// can assert wiring. gep must expose .on(event, handler). forwarder must expose
// async send(envelope). setFeatures(gameId, features) is injected (defaults to
// setRequiredFeaturesWithRetry over gep.setRequiredFeatures).
export function wireGep(deps) {
  const gep = deps.gep;
  const forwarder = deps.forwarder;
  const logger = deps.logger || defaultLogger;
  const features = deps.features || FEATURES;
  const setFeatures =
    deps.setFeatures ||
    ((gameId) =>
      setRequiredFeaturesWithRetry(
        (gid, feats) => gep.setRequiredFeatures(gid, feats),
        gameId,
        features,
        { logger }
      ));

  const onGameDetected = (e) => {
    const gameId = detectedGameId(e);
    if (!isTftGameId(gameId)) {
      logger.info("ignoring non-TFT game " + gameId);
      return; // do NOT enable; RC-GEP is TFT only.
    }
    if (typeof e.enable === "function") {
      e.enable();
    }
    // Fire and forget; retry/backoff lives inside setFeatures.
    Promise.resolve(setFeatures(gameId, features)).catch((err) =>
      logger.error("setFeatures threw for game " + gameId + ": " + (err && err.message))
    );
  };

  // A League (5426) update belongs to wireLolGep, never to the TFT forwarder.
  const isLol = (e) => isLolGameId(detectedGameId(e));

  const onInfoUpdate = (e) => {
    if (isLol(e)) return;
    const envelope = toForwardEnvelope("new-info-update", e);
    if (envelope === null) return; // not an INFO_MAP key: forward nothing.
    Promise.resolve(forwarder.send(envelope)).catch((err) =>
      logger.error("forward new-info-update failed: " + (err && err.message))
    );
  };

  const onGameEvent = (e) => {
    if (isLol(e)) return;
    Promise.resolve(forwarder.send(toForwardEnvelope("new-game-event", e))).catch((err) =>
      logger.error("forward new-game-event failed: " + (err && err.message))
    );
  };

  gep.on("game-detected", onGameDetected);
  gep.on("new-info-update", onInfoUpdate);
  gep.on("new-game-event", onGameEvent);

  return { onGameDetected, onInfoUpdate, onGameEvent };
}

// wireLolGep: the League counterpart of wireGep (s185 C33). Same emitter, same
// retry helper, but it enables ONLY the in-game League id (features.js
// LOL_GAME_IDS) with LOL_FEATURES, and hands every update to the recorder
// (lol_recorder.js), which buffers in memory and releases a review only after
// the match ends. Nothing here forwards, spools or reaches a window.
// deps: { gep, recorder, logger?, features?, setFeatures? }.
export function wireLolGep(deps) {
  const gep = deps.gep;
  const recorder = deps.recorder;
  const logger = deps.logger || defaultLogger;
  const features = deps.features || LOL_FEATURES;
  const setFeatures =
    deps.setFeatures ||
    ((gameId) =>
      setRequiredFeaturesWithRetry(
        (gid, feats) => gep.setRequiredFeatures(gid, feats),
        gameId,
        features,
        { logger }
      ));

  // (payload) or (event, gameId, ...): the game id is the second argument when
  // it is a plain value, else read from the payload.
  const gameIdOf = (args) =>
    args.length > 1 && args[1] != null && typeof args[1] !== "object" ? args[1] : detectedGameId(args[0]);

  const onGameDetected = (...args) => {
    const gameId = gameIdOf(args);
    if (!isLolGameId(gameId)) return; // TFT and everything else: not ours.
    const e = args[0];
    if (e && typeof e.enable === "function") e.enable();
    recorder.gameDetected(Number(gameId));
    Promise.resolve(setFeatures(Number(gameId), features)).catch((err) =>
      logger.error("setFeatures threw for game " + gameId + ": " + (err && err.message))
    );
  };

  const onInfoUpdate = (...args) => {
    for (const p of gepPayloads(args)) recorder.ingestInfo(p);
  };

  const onGameEvent = (...args) => {
    for (const p of gepPayloads(args)) recorder.ingestEvent(p);
  };

  const onGameExit = (...args) => {
    const gameId = gameIdOf(args);
    if (isLolGameId(gameId)) recorder.gameExited(Number(gameId));
  };

  gep.on("game-detected", onGameDetected);
  gep.on("new-info-update", onInfoUpdate);
  gep.on("new-game-event", onGameEvent);
  gep.on("game-exit", onGameExit);

  return { onGameDetected, onInfoUpdate, onGameEvent, onGameExit };
}

// ---------------------------------------------------------------------------
// Electron bootstrap. Dynamic imports so this file stays importable in a test
// with no electron / ow-electron installed. Never runs under RC_GEP_NO_BOOTSTRAP.
// ---------------------------------------------------------------------------
async function bootstrap() {
  const logger = defaultLogger;
  const token = loadToken({
    tokenFile: process.env.RC_GEP_TOKEN_FILE || undefined,
    rcTokenFiles: process.env.RC_TOKEN_FILE ? [process.env.RC_TOKEN_FILE] : [],
  });
  const forwarder = new Forwarder({ token, spoolPath: defaultSpoolPath() });

  // --replay drains the spool to RC and exits.
  if (process.argv.includes("--replay")) {
    const res = await forwarder.replay();
    logger.info("replay drained " + res.drained + ", remaining " + res.remaining);
    return;
  }

  const electron = await import("@overwolf/ow-electron");
  const app = electron.app;

  await app.whenReady();
  // Privacy: disable Overwolf anonymous analytics on EVERY launch.
  if (app.overwolf && typeof app.overwolf.disableAnonymousAnalytics === "function") {
    app.overwolf.disableAnonymousAnalytics();
  }

  // GEP is absent in a plain Electron dev run: degrade quietly (no live data
  // this launch), as the consent gate does for a missing CMP API.
  const packages = (app.overwolf && app.overwolf.packages) || null;
  const gep = (packages && packages.gep) || null;

  if (gep) {
    wireGep({ gep, forwarder, logger });
  } else {
    logger.info("Overwolf GEP not present (plain Electron dev mode?): no game data this launch");
  }

  // RM-2154: the front-facing desktop window (Comp Book + post-game review,
  // Overwolf Ads slot in this window only).
  const win = createDesktopWindow({ BrowserWindow: electron.BrowserWindow, shell: electron.shell, logger });

  // Section 2c (a) + (b): the CMP launch check runs on EVERY launch (a new
  // gate per process, nothing persisted); any future ad init MUST go through
  // consentGate.ensureConsentBeforeAds(). The renderer's "Manage ad privacy"
  // button reaches openAdPrivacySettingsWindow() over IPC.
  const consentGate = createConsentGate({ api: app.overwolf, logger, getParent: () => win });
  wireConsentIpc({ ipcMain: electron.ipcMain, gate: consentGate, window: win, logger });
  consentGate.start();

  // s185 C33: the League post-game recorder. Reviews live in userData only;
  // the window hears of one only after the match ends (lol_recorder.js).
  try {
    const lolStore = createLolStore({ userDataDir: app.getPath("userData"), logger });
    let lolIpc = null;
    const lolRecorder = createLolRecorder({
      store: lolStore,
      logger,
      onRecord: () => lolIpc && lolIpc.notifyReady(),
    });
    lolIpc = wireLolIpc({ ipcMain: electron.ipcMain, recorder: lolRecorder, store: lolStore, window: win, logger });
    if (gep) wireLolGep({ gep, recorder: lolRecorder, logger });
  } catch (err) {
    logger.warn("League recorder is off this launch: " + (err && err.message));
  }

  // ow-electron emits 'ready' on the gep package once it is live.
  if (packages && typeof packages.on === "function") {
    packages.on("ready", (_e, name) => logger.info("gep package ready: " + name));
  }
}

// Bootstrap ONLY when actually running under (ow-)electron, or for an explicit
// --replay drain. Plain `node --test` has no process.versions.electron, so a
// unit test that imports this module never launches anything. RC_GEP_NO_BOOTSTRAP=1
// is a hard override for safety.
const underElectron = !!process.versions.electron;
if (
  process.env.RC_GEP_NO_BOOTSTRAP !== "1" &&
  (underElectron || process.argv.includes("--replay"))
) {
  bootstrap().catch((err) => {
    // Never surface a raw stack to a surface; log only.
    console.error("[rc-gep] bootstrap failed:", err && err.message);
  });
}
