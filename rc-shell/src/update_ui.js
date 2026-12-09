// rc-shell/src/update_ui.js
//
// REL-4 (ADR-021 D3, docs/PACKAGING_PLAN.md REL-4): the shell-update UX, the
// app layer of the two-layer live update. electron-updater (GitHub Releases,
// Remus3/Amberstone, rc-shell/electron-builder.yml `publish`) checks at
// launch, on update_channel.CHECK_DEFAULTS.intervalMs and from the tray's
// "Check for updates"; it downloads in the background (blockmap differential
// when a blockmap is published, else the full installer) and checks the
// download against the sha512 in the channel feed (latest.yml / beta.yml)
// before it is offered. Then ONE non-modal prompt: "Update ready - Restart
// now / Later". Later installs on the next quit.
//
// NEVER DURING A GAME. The gate is the backend's own live-game signal as the
// shell already reads it from /api/state on every poll (main.js pollState):
//   - lastInGame     = overlay_state.liveGameFromState (liveclient non-empty;
//                      overlay_state.js:137, set at main.js pollState)
//   - lastUpdateIdle = backend_update.idleForUpdate (backend_update.js:254:
//                      liveclient empty, no health.has_game / aram / arena /
//                      tft / brawl flag - dashboard/_state_builder.py:1071-1084
//                      - and an LCU phase of none / Lobby)
//   - pollFresh      = the last /api/state poll answered
// The prompt shows, a restart runs and a quit installs only when a fresh
// state says idle. A "Restart now" pressed while busy is held (armed) until
// idle, the existing launcher.relaunchDecision path.
//
// VERIFICATION POSTURE (unsigned builds, ADR-021 D5): the only check on a
// shell update is electron-updater's sha512 of the downloaded installer
// against the feed file, both fetched over HTTPS from the repo's own GitHub
// Release. Nothing is code-signed, so that proves the download matches the
// feed, NOT who published the feed: anyone who can publish a Release on the
// repo can ship an update. Windows SmartScreen warns on the installer. Real
// publisher verification arrives with the RM-2167 certificate.
//
// ROLLBACK: the shell layer has no in-place rollback (electron-updater has
// none). A bad shell release is rolled back by publishing a newer fixed
// release, or by installing the previous installer from the Releases page.
// The backend layer rolls back through ops/launcher/update_cycle.py
// `rollback` (updater.rollback), reachable from the Shell menu.
//
// This file: pure decisions (reduce / promptView / gate decisions) plus a
// small dependency-injected controller that owns the prompt window, so
// node:test drives everything with fakes. No electron import.
//
// ASCII only.

"use strict";

const PHASES = Object.freeze(["idle", "checking", "downloading", "ready", "uptodate", "error"]);
const VERSION_RE = /^[0-9A-Za-z.+-]{1,64}$/;
const CHOICES = Object.freeze(["restart", "later", "dismiss"]);
// 380 x 184: the longest body (a ready prompt naming a prerelease version)
// wraps to three lines at 14px in the 340px text box; title + body + the 36px
// button row + 16px padding fit with room (see the REL-4 UI audit note).
const PROMPT_SIZE = Object.freeze({ width: 380, height: 184 });
const PROMPT_MARGIN = 16;
// The prompt's own IPC channels (update_prompt_preload.js).
const IPC = Object.freeze({
  get: "rc-shell:update-prompt:get",
  choice: "rc-shell:update-prompt:choice",
  view: "rc-shell:update-prompt:view",
});

function isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function normVersion(v) {
  return typeof v === "string" && VERSION_RE.test(v.trim()) ? v.trim() : null;
}

function initialState() {
  return { phase: "idle", version: null, percent: null, manual: false, dismissed: null };
}

// One updater event -> the next state. Never throws; an unknown event or a
// garbage state returns a sane state. `manual` marks a check the operator
// asked for (tray / menu): only those surface checking / up-to-date / error.
function reduce(state, event) {
  const s = isObj(state) && PHASES.includes(state.phase) ? state : initialState();
  const e = isObj(event) ? event : {};
  switch (e.type) {
    case "check":
      if (s.phase === "ready" || s.phase === "downloading") {
        // A download in hand (or under way) is not thrown away by a re-check;
        // a manual check re-opens a dismissed ready prompt.
        return Object.assign({}, s, { manual: e.manual === true || s.manual,
          dismissed: e.manual === true ? null : s.dismissed });
      }
      return Object.assign({}, s, { phase: "checking", percent: null, manual: e.manual === true });
    case "available":
      return Object.assign({}, s, { phase: "downloading", version: normVersion(e.version), percent: 0 });
    case "progress": {
      if (s.phase !== "downloading") {
        return s;
      }
      const p = typeof e.percent === "number" && Number.isFinite(e.percent)
        ? Math.max(0, Math.min(100, Math.floor(e.percent))) : s.percent;
      return Object.assign({}, s, { percent: p });
    }
    case "downloaded":
      return Object.assign({}, s, { phase: "ready", version: normVersion(e.version) || s.version,
        percent: 100 });
    case "not-available":
      if (s.phase === "ready") {
        return s;
      }
      return Object.assign({}, s, { phase: "uptodate", percent: null });
    case "error":
      if (s.phase === "ready") {
        return s; // a later failed check never loses a verified download
      }
      return Object.assign({}, s, { phase: "error", percent: null });
    case "later":
      return Object.assign({}, s, { dismissed: s.version || "?" });
    case "dismiss":
      // Closes a manual result (up to date / error / progress) without
      // touching a download.
      if (s.phase === "ready") {
        return Object.assign({}, s, { dismissed: s.version || "?" });
      }
      return Object.assign({}, s, { phase: s.phase === "downloading" ? "downloading" : "idle", manual: false });
    default:
      return s;
  }
}

// Is this moment idle enough to prompt, restart or install? Only a FRESH
// /api/state that says idle (and no live game) qualifies.
function gateOpen(gate) {
  const g = isObj(gate) ? gate : {};
  return g.stateFresh === true && g.idle === true && g.inGame !== true;
}

// The prompt to show now, or null. The "ready" prompt waits for an idle
// gate and stays away once dismissed for that version (Later); manual
// results show at once (the operator just asked from the tray) but never
// offer a restart.
function promptView(state, gate) {
  const s = isObj(state) && PHASES.includes(state.phase) ? state : initialState();
  const v = s.version ? " " + s.version : "";
  if (s.phase === "ready") {
    if (s.dismissed !== null && s.dismissed === (s.version || "?")) {
      return null;
    }
    if (!gateOpen(gate)) {
      return null;
    }
    return {
      kind: "ready",
      title: "Update ready",
      body: "Amberstone" + v + " has downloaded. Restart now to install it, " +
        "or choose Later and it installs when you quit.",
      buttons: [
        { id: "restart", label: "Restart now", primary: true },
        { id: "later", label: "Later", primary: false },
      ],
    };
  }
  if (!s.manual) {
    return null;
  }
  if (s.phase === "checking") {
    return { kind: "checking", title: "Checking for updates", body: "Looking for a newer Amberstone...",
      buttons: [{ id: "dismiss", label: "Hide", primary: false }] };
  }
  if (s.phase === "downloading") {
    const pct = typeof s.percent === "number" ? " (" + s.percent + "%)" : "";
    return { kind: "downloading", title: "Downloading update",
      body: "Amberstone" + v + " is downloading in the background" + pct + ". " +
        "You can keep using the app.",
      buttons: [{ id: "dismiss", label: "Hide", primary: false }] };
  }
  if (s.phase === "uptodate") {
    return { kind: "uptodate", title: "Amberstone is up to date",
      body: "You have the newest version on this update channel.",
      buttons: [{ id: "dismiss", label: "OK", primary: true }] };
  }
  if (s.phase === "error") {
    return { kind: "error", title: "Could not check for updates",
      body: "The update server could not be reached. Amberstone will try again later.",
      buttons: [{ id: "dismiss", label: "OK", primary: true }] };
  }
  return null;
}

function normChoice(raw) {
  const c = isObj(raw) ? raw.choice : raw;
  return typeof c === "string" && CHOICES.includes(c) ? c : null;
}

// What "Restart now" does: relaunch at once when the gate is open, else arm
// the idle relaunch (never a restart while a game is live or unknown).
function restartDecision(o) {
  const opts = isObj(o) ? o : {};
  if (!opts.pending) {
    return { action: "none", reason: "no-update" };
  }
  return gateOpen(opts) ? { action: "relaunch", reason: "idle" } : { action: "arm", reason: "busy" };
}

// autoInstallOnAppQuit for this quit: a downloaded update installs on quit
// unless the last fresh state said a game is live or busy; with no fresh
// state the last known live-game flag decides.
function installOnQuit(o) {
  const opts = isObj(o) ? o : {};
  if (opts.stateFresh === true) {
    return opts.idle === true && opts.inGame !== true;
  }
  return opts.inGame !== true;
}

// Bottom-right of the work area, inside it.
function promptBounds(workArea) {
  const w = isObj(workArea) ? workArea : {};
  const num = (v, d) => (typeof v === "number" && Number.isFinite(v) ? v : d);
  const ax = num(w.x, 0);
  const ay = num(w.y, 0);
  const aw = Math.max(num(w.width, 1280), PROMPT_SIZE.width + 2 * PROMPT_MARGIN);
  const ah = Math.max(num(w.height, 720), PROMPT_SIZE.height + 2 * PROMPT_MARGIN);
  return {
    x: Math.round(ax + aw - PROMPT_SIZE.width - PROMPT_MARGIN),
    y: Math.round(ay + ah - PROMPT_SIZE.height - PROMPT_MARGIN),
    width: PROMPT_SIZE.width,
    height: PROMPT_SIZE.height,
  };
}

// The prompt window controller. deps:
//   createWindow(bounds) -> a BrowserWindow-like {webContents, showInactive,
//       hide, isDestroyed, isVisible, setBounds, on, once, loadFile}
//   workArea() -> {x, y, width, height}
//   onChoice(choice) -> void ("restart" | "later" | "dismiss")
//   log(line)
// The controller holds the updater state; main.js feeds it events and gates.
function createPromptController(deps) {
  const d = isObj(deps) ? deps : {};
  const log = typeof d.log === "function" ? d.log : () => {};
  let state = initialState();
  let gate = { stateFresh: false, idle: false, inGame: false };
  let win = null;
  let current = null;

  function push() {
    if (win && !win.isDestroyed()) {
      try {
        win.webContents.send(IPC.view, current);
      } catch (_e) {
        // a closing window: nothing to tell
      }
    }
  }

  function ensureWindow() {
    if (win && !win.isDestroyed()) {
      return win;
    }
    if (typeof d.createWindow !== "function") {
      return null;
    }
    const bounds = promptBounds(typeof d.workArea === "function" ? d.workArea() : null);
    win = d.createWindow(bounds);
    if (win && typeof win.on === "function") {
      win.on("closed", () => {
        win = null;
      });
    }
    return win;
  }

  function apply() {
    const view = promptView(state, gate);
    const same = JSON.stringify(view) === JSON.stringify(current);
    current = view;
    if (!view) {
      if (win && !win.isDestroyed() && win.isVisible()) {
        win.hide();
      }
      return;
    }
    const w = ensureWindow();
    if (!w) {
      return;
    }
    if (!same) {
      push();
    }
    if (!w.isVisible()) {
      w.setBounds(promptBounds(typeof d.workArea === "function" ? d.workArea() : null));
      w.showInactive(); // non-modal, never steals focus
    }
  }

  return {
    get state() {
      return state;
    },
    get view() {
      return current;
    },
    get window() {
      return win;
    },
    // An updater event: {type, version?, percent?, manual?}.
    dispatch(event) {
      state = reduce(state, event);
      apply();
      return state;
    },
    // Each /api/state poll: {stateFresh, idle, inGame}.
    setGate(next) {
      const g = isObj(next) ? next : {};
      gate = { stateFresh: g.stateFresh === true, idle: g.idle === true, inGame: g.inGame === true };
      apply();
    },
    // IPC: the page's choice. `fromPrompt` = the sender is the prompt window.
    choose(raw, fromPrompt) {
      const c = normChoice(raw);
      if (!fromPrompt || !c || !current) {
        return null;
      }
      if (c === "restart" && current.kind !== "ready") {
        return null;
      }
      if (c === "later" || c === "dismiss") {
        state = reduce(state, { type: c });
      }
      log("update prompt: " + c);
      apply();
      if (typeof d.onChoice === "function") {
        d.onChoice(c);
      }
      return c;
    },
    // Is this IPC sender the prompt window's own page?
    isPromptSender(event) {
      try {
        return !!(win && !win.isDestroyed() && event && event.sender === win.webContents);
      } catch (_e) {
        return false;
      }
    },
    destroy() {
      if (win && !win.isDestroyed()) {
        win.destroy();
      }
      win = null;
    },
  };
}

module.exports = {
  PHASES,
  CHOICES,
  IPC,
  PROMPT_SIZE,
  initialState,
  reduce,
  gateOpen,
  promptView,
  normChoice,
  restartDecision,
  installOnQuit,
  promptBounds,
  createPromptController,
};
