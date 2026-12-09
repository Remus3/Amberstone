// rc-gep/src/preload.cjs
//
// Preload for the Amberstone desktop window. The window runs with
// contextIsolation, sandbox and no node integration (src/window.js), so a
// sandboxed preload must be CommonJS and may only reach contextBridge and
// ipcRenderer. It exposes exactly two bridges to the page, nothing else:
//   window.amberstonePrivacy.openAdPrivacySettings()
//     -> Promise<{ ok, reason? }>  (main opens the Overwolf ad-privacy window)
//   window.amberstonePrivacy.consentStatus()
//     -> Promise<{ adsAllowed, status }>  (resolves after the launch CMP check)
//   window.amberstoneLeague.lastReview()
//     -> Promise<{ status, record }>  (the last FINISHED League game; record is
//        null while a League game is running, s185 C33)
//   window.amberstoneLeague.onReviewReady(callback)
//     -> callback() with no arguments once a League game has ended
// The channel strings repeat IPC_OPEN_AD_PRIVACY / IPC_CONSENT_STATUS from
// src/consent.js and IPC_LEAGUE_LAST_REVIEW / IPC_LEAGUE_REVIEW_READY from
// src/lol_recorder.js; test/consent.test.mjs and test/lol_recorder.test.mjs
// pin that they match.
//
// ASCII only.

"use strict";

const { contextBridge, ipcRenderer } = require("electron");

const IPC_OPEN_AD_PRIVACY = "amberstone:open-ad-privacy-settings";
const IPC_CONSENT_STATUS = "amberstone:consent-status";
const IPC_LEAGUE_LAST_REVIEW = "amberstone:league-last-review";
const IPC_LEAGUE_REVIEW_READY = "amberstone:league-review-ready";

contextBridge.exposeInMainWorld("amberstonePrivacy", {
  openAdPrivacySettings: () => ipcRenderer.invoke(IPC_OPEN_AD_PRIVACY),
  consentStatus: () => ipcRenderer.invoke(IPC_CONSENT_STATUS),
});

contextBridge.exposeInMainWorld("amberstoneLeague", {
  lastReview: () => ipcRenderer.invoke(IPC_LEAGUE_LAST_REVIEW),
  // The IPC event object never reaches the page; the callback gets no data.
  onReviewReady: (callback) => {
    if (typeof callback !== "function") return;
    ipcRenderer.on(IPC_LEAGUE_REVIEW_READY, () => callback());
  },
});
