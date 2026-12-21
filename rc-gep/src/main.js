// rc-gep/src/main.js
//
// RC-GEP ow-electron main process. Reads Overwolf GEP (Game Events Provider)
// TFT events and forwards them, scrubbed, to RC over loopback.
//
// Testability: ALL wiring logic lives in pure, injectable functions
// (wireGep, setRequiredFeaturesWithRetry, toForwardEnvelope). The "electron"
// import (the ow-electron runtime API) is DYNAMIC and only happens inside bootstrap(), which is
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
//   - League (s185 C33): wireLolGep enables in-game League 5426 with
//     LOL_FEATURES and feeds lol_recorder.js, which buffers own-row data in
//     memory and releases a review to the window only after the match ends.
//     s185 C36: it also enables the League launcher with end_game ONLY
//     (features.js assertLolRegistrationSafe), merged into the stored record.
//   - Every handler reads its arguments through gep_args.js normalizeGepArgs
//     (documented (event, gameId, data) plus the single-payload form).
//
// ASCII only. No em/en dashes, no smart quotes.

"use strict";

import { scrub, scrubInfoUpdate } from "./scrub.js";
import { Forwarder, loadToken } from "./forward.js";
import { assertDataDir, defaultUserDataDir } from "./data_dir.js";
import {
  FEATURES,
  LOL_FEATURES,
  LOL_LAUNCHER_FEATURES,
  LOL_GAME_IDS,
  LOL_LAUNCHER_GAME_ID,
  isTftGameId,
  isLolGameId,
  isLolLauncherGameId,
  assertLolRegistrationSafe,
  assertFeaturesSafe,
  describeId,
} from "./features.js";
import { createDesktopWindow } from "./window.js";
import { createConsentGate, wireConsentIpc } from "./consent.js";
import { createLolRecorder, createLolStore, wireLolIpc } from "./lol_recorder.js";
import { normalizeGepArgs } from "./gep_args.js";

// Minimal console logger that NEVER prints a token or a raw event body.
const defaultLogger = {
  info: (...a) => console.log("[rc-gep]", ...a),
  warn: (...a) => console.warn("[rc-gep]", ...a),
  error: (...a) => console.error("[rc-gep]", ...a),
};

// resolveDataDir: the ONE directory rc-gep writes under (s185 C42). Under
// (ow-)electron it is app.getPath("userData"); the packaged app bundle is a
// read-only asar, so nothing is ever written beside src/. The plain-node
// --replay drain has no app object and uses Electron's default userData path
// for this app (data_dir.js defaultUserDataDir; RC_GEP_USER_DATA overrides).
// Throws if the directory is missing or inside the app bundle.
export function resolveDataDir(opts = {}) {
  const app = opts.app || null;
  const dir = app && typeof app.getPath === "function" ? app.getPath("userData") : defaultUserDataDir({ env: opts.env });
  return assertDataDir(dir, "rc-gep userData");
}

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

// The game id an envelope carries (gameId, else gameInfo.id), or null.
function toForwardGameId(rawEvent) {
  return (
    (rawEvent &&
      (rawEvent.gameId != null
        ? rawEvent.gameId
        : rawEvent.gameInfo && rawEvent.gameInfo.id != null
          ? rawEvent.gameInfo.id
          : null)) ||
    null
  );
}

// Build the JSON envelope RC receives. The scrubbed event is nested so the
// RC-side normaliser can branch on `type` and read `event` (the GEP payload).
// An info update whose feature.key is not an INFO_MAP key (RM-2161: the roster,
// anything unknown) yields NULL: the caller forwards nothing.
export function toForwardEnvelope(type, rawEvent) {
  const gameId = toForwardGameId(rawEvent);
  const event = type === "new-info-update" ? scrubInfoUpdate(rawEvent) : scrub(rawEvent);
  if (event === null && type === "new-info-update") return null;
  return {
    type,
    gameId: gameId == null ? null : Number(gameId),
    ts: Date.now(),
    event,
  };
}

// wireGep: attach handlers to a GEP emitter. Returns the handler set so a test
// can assert wiring. gep must expose .on(event, handler). forwarder must expose
// async send(envelope). setFeatures(gameId, features) is injected (defaults to
// setRequiredFeaturesWithRetry over gep.setRequiredFeatures).
//
// Handler arguments (s185 C36): ow-electron calls every handler as
// (event, gameId, data) - see gep_args.js for the documented signatures - and
// the older single-payload form is still read. Before C36 these handlers read
// only their FIRST argument, which under the documented signature is the
// Electron Event / GepGameLaunchEvent (no gameId, no feature, no key), so no
// TFT game was ever enabled and no TFT update was ever forwarded. Both forms
// now go through normalizeGepArgs, the one normaliser League uses too.
// Only TFT game ids are forwarded (fail closed); League ids belong to
// wireLolGep.
export function wireGep(deps) {
  const gep = deps.gep;
  const forwarder = deps.forwarder;
  const logger = deps.logger || defaultLogger;
  const features = deps.features || FEATURES;
  // Fail loud at wiring time on an unsafe override, as wireLolGep does
  // (S144-T-2790: the TFT override used to reach setRequiredFeatures unchecked).
  assertFeaturesSafe(features);
  const setFeatures =
    deps.setFeatures ||
    ((gameId) =>
      setRequiredFeaturesWithRetry(
        (gid, feats) => gep.setRequiredFeatures(gid, feats),
        gameId,
        features,
        { logger }
      ));

  const onGameDetected = (...args) => {
    const { event, gameId } = normalizeGepArgs(args);
    if (!isTftGameId(gameId)) {
      logger.info("ignoring non-TFT game " + describeId(gameId));
      return; // do NOT enable; RC-GEP is TFT only.
    }
    if (event && typeof event.enable === "function") {
      event.enable();
    }
    // Fire and forget; retry/backoff lives inside setFeatures.
    Promise.resolve(setFeatures(Number(gameId), features)).catch((err) =>
      logger.error("setFeatures threw for game " + gameId + ": " + (err && err.message))
    );
  };

  // TFT ids only: a League update (in-game or launcher) belongs to wireLolGep.
  const tftPayloads = (args) =>
    normalizeGepArgs(args).payloads.filter((p) => isTftGameId(toForwardGameId(p)));

  const onInfoUpdate = (...args) => {
    for (const p of tftPayloads(args)) {
      const envelope = toForwardEnvelope("new-info-update", p);
      if (envelope === null) continue; // not an INFO_MAP key: forward nothing.
      Promise.resolve(forwarder.send(envelope)).catch((err) =>
        logger.error("forward new-info-update failed: " + (err && err.message))
      );
    }
  };

  const onGameEvent = (...args) => {
    for (const p of tftPayloads(args)) {
      Promise.resolve(forwarder.send(toForwardEnvelope("new-game-event", p))).catch((err) =>
        logger.error("forward new-game-event failed: " + (err && err.message))
      );
    }
  };

  gep.on("game-detected", onGameDetected);
  gep.on("new-info-update", onInfoUpdate);
  gep.on("new-game-event", onGameEvent);

  return { onGameDetected, onInfoUpdate, onGameEvent };
}

// wireLolGep: the League counterpart of wireGep (s185 C33). Same emitter, same
// retry helper, same argument normaliser (gep_args.js). It enables the in-game
// League id (features.js LOL_GAME_IDS) with LOL_FEATURES and, since s185 C36,
// the League launcher with LOL_LAUNCHER_FEATURES = ["end_game"] only; every
// registration passes assertLolRegistrationSafe first. Every update goes to
// the recorder (lol_recorder.js), which buffers in memory and releases a
// review only after the match ends. Nothing here forwards, spools or reaches a
// window. The launcher never opens or closes a recorded game.
// deps: { gep, recorder, logger?, features?, launcherFeatures?, setFeatures? }.
export function wireLolGep(deps) {
  const gep = deps.gep;
  const recorder = deps.recorder;
  const logger = deps.logger || defaultLogger;
  const inGameFeatures = deps.features || LOL_FEATURES;
  const launcherFeatures = deps.launcherFeatures || LOL_LAUNCHER_FEATURES;
  const featuresFor = (gameId) =>
    isLolGameId(gameId) ? inGameFeatures : isLolLauncherGameId(gameId) ? launcherFeatures : null;
  // Fail loud at wiring time on an unsafe override, as features.js does at load.
  assertLolRegistrationSafe(LOL_GAME_IDS[0], inGameFeatures);
  assertLolRegistrationSafe(LOL_LAUNCHER_GAME_ID, launcherFeatures);
  const rawSet =
    deps.setFeatures ||
    ((gameId, features) =>
      setRequiredFeaturesWithRetry(
        (gid, feats) => gep.setRequiredFeatures(gid, feats),
        gameId,
        features,
        { logger }
      ));
  const setFeatures = (gameId, features) => {
    assertLolRegistrationSafe(gameId, features);
    return rawSet(gameId, features);
  };

  const onGameDetected = (...args) => {
    const { event, gameId } = normalizeGepArgs(args);
    const features = featuresFor(gameId);
    if (!features) return; // TFT and everything else: not ours.
    if (event && typeof event.enable === "function") event.enable();
    if (isLolGameId(gameId)) recorder.gameDetected(Number(gameId));
    const fail = (err) => logger.error("setFeatures threw for game " + gameId + ": " + (err && err.message));
    try {
      Promise.resolve(setFeatures(Number(gameId), features)).catch(fail);
    } catch (err) {
      fail(err);
    }
  };

  const onInfoUpdate = (...args) => {
    for (const p of normalizeGepArgs(args).payloads) recorder.ingestInfo(p);
  };

  const onGameEvent = (...args) => {
    for (const p of normalizeGepArgs(args).payloads) recorder.ingestEvent(p);
  };

  const onGameExit = (...args) => {
    const { gameId } = normalizeGepArgs(args);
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

  // s185 C41: the runtime API is the built-in "electron" module (ow-electron
  // declares its API on module 'electron'; Overwolf's own sample imports from
  // 'electron'). The @overwolf/ow-electron npm package is only the dev-time
  // binary wrapper: its main export is the executable PATH, and it is a
  // devDependency the packaged asar never carries. A plain-node --replay has
  // no electron module and no app object.
  const electron = underElectron ? await import("electron") : null;
  const app = electron ? electron.app : null;

  // s185 C42: every runtime write goes under userData (getPath works before
  // ready), never into the read-only app bundle.
  const dataDir = resolveDataDir({ app });
  const forwarder = new Forwarder({ token, dataDir, endpoint: process.env.RC_GEP_ENDPOINT || undefined });

  // --replay drains the spool to RC and exits.
  if (process.argv.includes("--replay")) {
    const res = await forwarder.replay();
    logger.info("replay drained " + res.drained + ", remaining " + res.remaining);
    return;
  }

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
    const lolStore = createLolStore({ userDataDir: dataDir, logger });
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
