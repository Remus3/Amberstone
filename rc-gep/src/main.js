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
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import { scrub, scrubInfoUpdate } from "./scrub.js";
import { Forwarder, loadToken, defaultSpoolPath } from "./forward.js";
import { FEATURES, isTftGameId } from "./features.js";
import { createDesktopWindow } from "./window.js";
import { createConsentGate, wireConsentIpc } from "./consent.js";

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

  const onInfoUpdate = (e) => {
    const envelope = toForwardEnvelope("new-info-update", e);
    if (envelope === null) return; // not an INFO_MAP key: forward nothing.
    Promise.resolve(forwarder.send(envelope)).catch((err) =>
      logger.error("forward new-info-update failed: " + (err && err.message))
    );
  };

  const onGameEvent = (e) => {
    Promise.resolve(forwarder.send(toForwardEnvelope("new-game-event", e))).catch((err) =>
      logger.error("forward new-game-event failed: " + (err && err.message))
    );
  };

  gep.on("game-detected", onGameDetected);
  gep.on("new-info-update", onInfoUpdate);
  gep.on("new-game-event", onGameEvent);

  return { onGameDetected, onInfoUpdate, onGameEvent };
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

  const packages = app.overwolf.packages;
  const gep = packages.gep;

  wireGep({ gep, forwarder, logger });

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

  // ow-electron emits 'ready' on the gep package once it is live.
  packages.on("ready", (_e, name) => logger.info("gep package ready: " + name));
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
