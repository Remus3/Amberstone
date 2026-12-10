// rc-shell/src/main.js
//
// Amberstone Electron Phase 1 companion shell - the main process.
//
// What it does (and ONLY this):
//   - Creates one frameless, always-on-top BrowserWindow.
//   - Loads RC_ORIGIN (config, not code; default https://127.0.0.1:8888).
//   - Restores saved window position/size (clamped on-screen) across launches.
//   - Persists position/size/preset on move/resize/close.
//   - Trusts ONLY the RC origin's self-signed (mkcert) cert - scoped, never global.
//   - Offers a small app menu to switch size presets (low-risk; optional in spec).
//
// Phase 2 + 3 (this slice): a transparent always-on-top OVERLAY window + a
// global hotkey toggle + a /api/state poll that surface-switches companion <->
// overlay by mode_key (see ./overlay_state, the pure state machine).
//
// Phase 4 (partial - shell-side interactivity hardening):
//   - ACTIVE auto-revert: flipping the overlay interactive (Alt+Shift+A) arms
//     a 20s countdown back to the passive click-through HUD; any hotkey press
//     re-arms/cancels it (see ov.makeActiveRevert - the pure deadline state).
//   - Backend-offline backoff: consecutive /api/state failures back the poll
//     off exponentially to 15s (ov.nextPollDelay); a success snaps it back.
//   - Panel-set cycle: Alt+Shift+C rotates the overlay through the PANEL_SETS
//     (coach -> build -> threat) by reloading the overlay URL with
//     panelset=NAME (ov.cyclePanelSet + ov.overlayUrl).
//   - Drag region: injected -webkit-app-region strip, COMPANION-ONLY - see
//     ./drag_region. injectDragRegion is called from createWindow and nowhere
//     else; createOverlayWindow deliberately does not call it. The overlay is a
//     display-pinned canvas whose widgets are positioned in design px against
//     the game, so dragging the WINDOW offset every widget off the game
//     (removed 2026-07-06). Overlay panels move INDIVIDUALLY via the per-widget
//     field in web/js/lib/overlay_layout.js.
//   - Overlay persistence: overlay position + panel set ride the same state
//     file under one "overlay" key (ov.mergeOverlayPatch keeps the companion
//     keys intact) so a relaunch restores the HUD where the operator left it.
//   - ACTIVE indicator: injected glow frame on the overlay page lights while
//     the overlay is interactive - see ./active_indicator (overlay-only).
//   - Overlay ON/OFF icon (S134): a tiny movable always-on-top icon window
//     (overlay_toggle.html, focusable:false) shown over the game in every game
//     mode; a tap hides / shows the overlay content, the icon itself stays up.
//     Pure decisions in ./overlay_toggle; keyboard twin = Ctrl+Shift+O via the
//     Win32 listener signal file (startVisibleToggleWatch).
//
// Phase 5 (stabilization): electron-updater + GitHub Releases, on stable/beta
// channels (see ./update_channel, the pure channel/plan core). The updater is
// lazy-loaded so a bare checkout runs identically with updates disabled; all
// update events are console-only (no dialogs over a live game) and a download
// installs on natural quit - never quitAndInstall mid-session.
//
// PKG-6 (docs/PACKAGING_PLAN.md section 4): the shell is the LAUNCHER. At app
// launch it spawns ONE windowless child, the PKG-1 service host
// (ops/launcher/service_host.py), which owns every RC service inside one
// Windows job object; quit writes "stop" to the host's stdin and waits a
// bounded grace. The decisions live in ./launcher (pure); this file applies
// them. Also wired here: the backend root from ./rc_root (hotkey signal files,
// M3), the install's leaf-certificate pin from ./tls_pin (S1), a sender check
// on every bridge IPC channel (S3), the per-install X-RC-Token for the own
// origin only (3.6), the host-served origin (M4), a local starting view until
// /api/health answers (./service_status shellView), will-redirect +
// will-frame-navigate guards (V2), and "relaunch when idle" for a downloaded
// shell update. Nothing starts at login or boot (intent 3; a test pins it).
//
// What it does NOT do (Vanguard-safe; see docs/ELECTRON_OVERLAY.md sections 3.8 + 8):
//   - No DXGI / frame capture, no game-memory reads, no input injection - ever.
//     The overlay is a DWM compositor window only; the hotkey is RegisterHotKey
//     (anti-cheat-safe), the same path RC-HotkeyListener uses.
//   - No Pengu / in-client (Phase 6).

"use strict";

const path = require("path");
const fs = require("fs");
const https = require("https");
const http = require("http");
const nodeTls = require("tls");
const { spawn, execFile } = require("child_process");
const {
  app,
  BrowserWindow,
  Menu,
  dialog,
  screen,
  shell,
  globalShortcut,
  ipcMain,
  session,
  Tray,
  nativeImage,
} = require("electron");

const cfgmod = require("./config");
const store = require("./store");
const ov = require("./overlay_state");
const drag = require("./drag_region");
const wctl = require("./window_controls");
const ind = require("./active_indicator");
const ctz = require("./clickthrough_zones");
const upd = require("./update_channel");
const bu = require("./backend_update");
const uui = require("./update_ui"); // REL-4: the shell-update prompt (pure + DI controller).
const backendPin = bu.pinFrom(require("../package.json")); // REL-4 (ADR-021 D3): null until a release writes it.
const cg = require("./crash_guard");
const tog = require("./overlay_toggle");
const nav = require("./nav_guard");
const rcRoot = require("./rc_root");
const legal = require("./legal");
const tls = require("./tls_pin");
const svc = require("./service_status");
const lch = require("./launcher");
const tr = require("./tray");
const li = require("./login_item");
const rw = require("./riot_watcher");
const qx = require("./quiet_exec"); // RM-2181: the watcher's tasklist with no console host.
const hd = require("./hardening"); // REL-3 lockdown policy (s185 C38).
// REL-8 (ADR-021 D8, s185 C46): the release-QA workflow's control hooks,
// --quit and --qa-ready-file=<abs .json>. Inert unless passed; never in a menu.
const qa = require("./qa_hooks");
const qaArgs = qa.parseQaArgs(process.argv);
let qaReady = null; // the ready-file reporter; null unless --qa-ready-file was passed.
// REL-3 secure access (ADR-021 D4, s185 C43): the safeStorage-held shell
// secret, and redaction of every console line (keys, tokens, auth headers).
const secret = require("./shell_secret");
const redact = require("./redact");
let shellToken = null; // the shell-to-service secret (loadShellSecret); never logged.
redact.installConsoleRedaction(console, () => [shellToken]);

// In-game overlay liveness (CRITICAL). A fullscreen League window fully OCCLUDES
// this always-on-top transparent overlay. On Windows, Chromium's native window-
// occlusion detection then freezes the renderer (timers + paint stop), so the HUD
// goes stale mid-game and keeps showing the static pre-game placeholders - and a
// relaunch alone never stuck, because per-window backgroundThrottling:false cannot
// override native occlusion freezing. These app-level switches (must run before app
// is ready) keep the overlay polling /api/state and repainting while the game is the
// foreground window. Ref: electron/electron#25368, Chromium CalculateNativeWinOcclusion.
app.commandLine.appendSwitch("disable-backgrounding-occluded-windows");
app.commandLine.appendSwitch("disable-renderer-backgrounding");
app.commandLine.appendSwitch("disable-features", "CalculateNativeWinOcclusion");

// electron-updater is an OPTIONAL dependency: a bare checkout (no npm install)
// must run identically, just with updates disabled - no crash, no dialog.
// checkPlan() turns a null autoUpdater into the "updater-missing" branch.
let autoUpdater = null;
try {
  ({ autoUpdater } = require("electron-updater"));
} catch (_e) {
  autoUpdater = null;
}

// Persistence target: <userData>/rc-shell-state.json. userData is per-app and
// per-OS-user, so two machines / two users never collide.
function statePath() {
  return path.join(app.getPath("userData"), "rc-shell-state.json");
}

let mainWindow = null;
let overlayWindow = null;
let overlayReady = false; // false until the overlay window fires 'ready-to-show' (first paint); gates the first show so it never appears pre-layout.
let resolvedOrigin = ""; // the origin resolved at boot (companion + overlay + poll).
let surfaceHidden = false; // hotkey-driven force-hide override.
let overlayClickThrough = ov.OVERLAY_DEFAULTS.clickThrough;
let overlayZoneHover = false; // RC2 4.2: cursor-over-an-interactive-zone (renderer-reported, transient).
let pollTimer = null; // chained setTimeout handle (variable cadence, Phase 4b).
let pollFailures = 0; // consecutive /api/state failures (drives the backoff).
let lastSurface = null; // de-dupe redundant show/hide churn.
let lastMode = ""; // last mode_key seen by the poll (for hotkey re-apply).
let lastInGame = false; // last live-game presence (liveclient non-empty) from the poll; gates overlay HUD vs companion.
let panelSet = null; // current overlay panel set; null = plain overlay=1.
let overlayScale = 1; // RC2 4.1: resolution scale for the overlay box + renderer zoom.
let overlayDisplaySnap = null; // RM-145: {scale,x,y,width,height} the overlay window was last BUILT for.
let overlayDisplayTimer = null; // RM-145: debounce for the display-change re-apply burst.
let activeRevertTimer = null; // setTimeout wakeup for the ACTIVE auto-revert.
let overlaySettings = ov.overlaySettingsFrom({}); // operator overlay settings (OVL1); loaded from saved at boot.
let activeRevert = ov.makeActiveRevert({ delayMs: overlaySettings.activeRevertSec * 1000 }); // pure deadline state.
let updateChannel = upd.DEFAULT_CHANNEL; // stable/beta release channel (Phase 5; REL-1 dev -> beta).
let updateInitialTimer = null; // one-shot delay before the first update check.
let updateIntervalTimer = null; // recurring update-check handle.
const crashGuard = cg.makeCrashGuard({}); // per-window renderer restart budget (Phase 5).
let toggleWindow = null; // S134: the overlay ON/OFF icon - its own tiny window, so it stays up while the content is OFF.
let toggleReady = false; // false until the icon window's first paint (same gate as overlayReady).
let toggleGaveUp = false; // the crash guard gave up on the icon window: it stays dark (never re-raised).
let overlayContentOn = tog.TOGGLE_DEFAULTS.visible; // overlay content ON/OFF (persisted overlay.toggle.visible; default ON).
const toggleDrag = tog.makeToggleDrag({ thresholdPx: tog.TOGGLE_DEFAULTS.dragThresholdPx }); // tap-vs-drag for one icon press.

// --- PKG-6 launcher state ------------------------------------------------------
let backendRoot = null; // the resolved RC backend root (./rc_root); null = none found.
// WA9 (s185 C47): where the host writes runtime state (launcher_status.json,
// hotkey signal files, dash token) - lch.stateRootFor. Dev = backendRoot;
// an installed packaged build = <userData>/backend, handed to the host as
// RC_STATE_ROOT when stateRelocated.
let stateRoot = null;
let stateRelocated = false;
let hostChild = null; // the service host ChildProcess while it runs.
let hostEnabled = false; // a host spawn was planned and attempted this launch.
let hostPid = null; // its pid (the status file is filtered by it).
let hostExitCode = null; // its exit code once it ended (null while running).
let hostLaunchedAt = 0; // Date.now() at spawn (drives the start timeout).
let hostStopPromise = null; // the one in-flight stop (quit / relaunch share it).
let hostStopped = false; // true once the host was asked to stop and ended.
let appViewLoaded = false; // the companion left the starting view for the app.
let bootTimer = null; // starting-view tick (setTimeout chain).
let bootShowTimer = null; // delayed first show of the starting view.
let pollFresh = false; // the last /api/state poll answered (relaunch gate).
let pendingShellUpdate = null; // version of a downloaded shell update (installs on quit).
let relaunchArmed = false; // the operator asked to relaunch for it when idle.
// --- PKG-6b backend update state ----------------------------------------------
let hostPython = null; // the host's interpreter; the update cycle runs on it.
let backendCycleChild = null; // the in-flight update cycle child, if any.
let backendLastRunMs = null; // when the last cycle was due-stamped (bu.lastRunAfter).
// Round 5: owed restarts, the R3 deferral and the R2/R7/M2 notice all live in
// one tested controller (./backend_update createUpdateController).
const backendCtl = bu.createUpdateController();
let backendManualPending = false; // a menu check waiting for the idle gate.
let backendInitialTimer = null;
let backendGateTimer = null;
let backendResumeTimer = null; // first resume check after launch (F1).
let backendLastResumeMs = null; // when the last `resume` child started.
let backendResumeQueued = null; // B5: {restartsSent} waiting for the running child.
let backendRespawnCheck = false; // B3: a tasklist game check before a respawn is running.
let lastUpdateIdle = false; // F5: the last /api/state was an idle moment (bu.idleForUpdate).
let hostRespawning = false; // a respawn for a backend update is in flight.
let shellQuitting = false; // before-quit ran: no respawn, no new cycle.
const signalTimers = []; // the three hotkey signal-file intervals (cleared on quit).
const pinCache = { pins: [], readAt: null }; // the install's leaf pin (S1), lazily (re)read.
const tokenCache = { token: null, readAt: null }; // the per-install X-RC-Token, lazily (re)read.
// --- REL-7 app lifecycle (ADR-021 D7) -------------------------------------------
let tray = null; // the notification-area icon; null = none (then close / all-closed quit as before).
let lifecycle = tr.prefsFrom({}); // closeToTray / closeNoticeShown / launchAtStartup / launchWithRiot.
let launchFlags = li.parseLaunchArgs([]); // --hidden / --dormant of this launch (login item).
let appMode = "active"; // "active" = services on; "dormant" = tray only, services off.
let companionTrayed = false; // the companion sits in the tray: the surface machine keeps it hidden.
let startHidden = false; // a --hidden start: no starting view, no companion until Open.
let riotWatcher = null; // the DORMANT-mode Riot Client watcher (./riot_watcher).
let servicesStopping = false; // a Riot-Client-closed stop is in flight.

// Debounced state writer so a drag (many move events) does not hammer the disk.
let saveTimer = null;
function persistWindowState() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  if (saveTimer) {
    clearTimeout(saveTimer);
  }
  saveTimer = setTimeout(() => {
    saveTimer = null;
    if (!mainWindow || mainWindow.isDestroyed()) {
      return;
    }
    const b = mainWindow.getBounds();
    const prev = store.load(statePath(), {});
    const next = Object.assign({}, prev, {
      origin: prev.origin, // origin is resolved at boot; keep whatever was saved
      x: b.x,
      y: b.y,
      width: b.width,
      height: b.height,
      alwaysOnTop: mainWindow.isAlwaysOnTop(),
      sizePreset: prev.sizePreset || cfgmod.DEFAULT_PRESET,
    });
    store.save(statePath(), next);
  }, 400);
}

// Synchronous final flush (used on close, where the debounce would be too late).
function persistWindowStateNow() {
  if (saveTimer) {
    clearTimeout(saveTimer);
    saveTimer = null;
  }
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  const b = mainWindow.getBounds();
  const prev = store.load(statePath(), {});
  const next = Object.assign({}, prev, {
    x: b.x,
    y: b.y,
    width: b.width,
    height: b.height,
    alwaysOnTop: mainWindow.isAlwaysOnTop(),
    sizePreset: prev.sizePreset || cfgmod.DEFAULT_PRESET,
  });
  store.save(statePath(), next);
}

// Overlay position persists under its own debounce timer so a companion drag
// and an overlay drag can never cancel each other's pending write. The patch
// goes through ov.mergeOverlayPatch so the companion's top-level keys survive.
let overlaySaveTimer = null;
function persistOverlayState() {
  if (!overlayWindow || overlayWindow.isDestroyed()) {
    return;
  }
  if (overlaySaveTimer) {
    clearTimeout(overlaySaveTimer);
  }
  overlaySaveTimer = setTimeout(() => {
    overlaySaveTimer = null;
    if (!overlayWindow || overlayWindow.isDestroyed()) {
      return;
    }
    const b = overlayWindow.getBounds();
    store.save(
      statePath(),
      ov.mergeOverlayPatch(store.load(statePath(), {}), { x: b.x, y: b.y })
    );
  }, 400);
}

// Apply a named size preset live, resize the window, and persist it.
function selectPreset(presetName) {
  const preset = cfgmod.SIZE_PRESETS[presetName];
  if (!preset || !mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  mainWindow.setSize(preset.width, preset.height);
  const prev = store.load(statePath(), {});
  store.save(
    statePath(),
    Object.assign({}, prev, {
      width: preset.width,
      height: preset.height,
      sizePreset: presetName,
    })
  );
}

function toggleAlwaysOnTop() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  const next = !mainWindow.isAlwaysOnTop();
  mainWindow.setAlwaysOnTop(next);
  persistWindowState();
  // RC2 E1: keep the persisted overlay-settings companionAlwaysOnTop coherent
  // with the menu toggle so the on-screen control and the menu never disagree.
  overlaySettings = ov.overlaySettingsFrom(
    ov.mergeOverlaySettingsPatch(store.load(statePath(), {}), {
      companionAlwaysOnTop: next,
    })
  );
  store.save(
    statePath(),
    ov.mergeOverlaySettingsPatch(store.load(statePath(), {}), {
      companionAlwaysOnTop: next,
    })
  );
  buildMenu(); // refresh the checkbox state
}

// --- Phase 5: auto-update (electron-updater + GitHub Releases) ----------------
// The shell versions on its OWN cadence, decoupled from RC backend pushes
// (docs/ELECTRON_OVERLAY.md section 8). Every update event is console-only -
// this window runs over a live game, so NO dialogs and NO focus steal. The
// downloaded update installs on natural quit (autoInstallOnAppQuit); never
// quitAndInstall mid-session - the operator may be mid-fight.
function setupAutoUpdater() {
  const plan = upd.checkPlan({
    isPackaged: app.isPackaged,
    updaterPresent: !!autoUpdater,
  });
  if (!plan.enabled) {
    // Dev launch (npm start) or bare checkout - both are normal, not errors.
    console.log("[rc-shell] updates disabled: " + plan.reason);
    return;
  }
  autoUpdater.autoDownload = true;
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.allowPrerelease = upd.channelConfig(updateChannel).allowPrerelease;
  aimUpdaterFeed(); // REL-4
  autoUpdater.on("error", (err) => {
    console.log(
      "[rc-shell] update error: " + (err && err.message ? err.message : String(err))
    );
    updatePrompt.dispatch({ type: "error" }); // REL-4: friendly text only, never the raw error.
  });
  autoUpdater.on("update-available", (info) => {
    console.log(
      "[rc-shell] update available: " + (info && info.version ? info.version : "?")
    );
    updatePrompt.dispatch({ type: "available", version: info && info.version });
  });
  autoUpdater.on("update-not-available", () => updatePrompt.dispatch({ type: "not-available" }));
  autoUpdater.on("download-progress", (p) => updatePrompt.dispatch({ type: "progress", percent: p && p.percent }));
  autoUpdater.on("update-downloaded", (info) => {
    pendingShellUpdate = info && info.version ? String(info.version) : "?";
    console.log(
      "[rc-shell] update downloaded (installs on quit, or relaunch when idle): " +
        pendingShellUpdate
    );
    buildMenu(); // offer "Relaunch to update when idle".
    updatePrompt.dispatch({ type: "downloaded", version: pendingShellUpdate }); // REL-4: shows once idle.
  });
  updateInitialTimer = setTimeout(() => {
    updateInitialTimer = null;
    updatePrompt.dispatch({ type: "check" });
    autoUpdater.checkForUpdates().catch(() => {});
  }, plan.initialDelayMs);
  updateIntervalTimer = setInterval(() => {
    updatePrompt.dispatch({ type: "check" });
    autoUpdater.checkForUpdates().catch(() => {});
  }, plan.intervalMs);
}

// --- REL-4: the "Update ready - Restart now / Later" prompt (./update_ui) -----
// A small frameless window shown INACTIVE at the bottom right, only while a
// fresh /api/state says no game is live (setGate on every poll). Later =
// installs on quit (autoInstallOnAppQuit, gated in before-quit); Restart now
// = the existing idle relaunch (maybeRelaunchForUpdate), never mid-game.
const updatePrompt = uui.createPromptController({
  createWindow: createUpdatePromptWindow,
  workArea: () => screen.getPrimaryDisplay().workArea,
  onChoice: onUpdatePromptChoice,
  log: (line) => console.log("[rc-shell] " + line),
});
ipcMain.handle(uui.IPC.get, (event) => (updatePrompt.isPromptSender(event) ? updatePrompt.view : null));
ipcMain.on(uui.IPC.choice, (event, raw) => {
  updatePrompt.choose(raw, updatePrompt.isPromptSender(event));
});

// REL-4: read the channel's own feed file (stable -> latest.yml, beta ->
// beta.yml; electron-builder.yml publish.channel writes them). The
// electron-updater channel setter turns allowDowngrade on; it goes back off.
function aimUpdaterFeed() {
  autoUpdater.channel = upd.feedChannel(updateChannel);
  autoUpdater.allowDowngrade = false;
}

function createUpdatePromptWindow(bounds) {
  ensureSessionSetup(); // RM-2181: the session hooks before any window.
  const promptWin = new BrowserWindow(Object.assign({}, bounds, {
    frame: false,
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    skipTaskbar: true,
    alwaysOnTop: true,
    show: false,
    backgroundColor: "#161d29",
    title: "Amberstone update",
    webPreferences: {
      preload: path.join(__dirname, "update_prompt_preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: lockdown.allowDevTools, // REL-3 (s185 C44: the REL-4 prompt too)
    },
  }));
  promptWin.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  promptWin.webContents.on("will-navigate", (e) => e.preventDefault());
  promptWin.loadFile(path.join(__dirname, "update_prompt.html"));
  return promptWin;
}

function onUpdatePromptChoice(choice) {
  if (choice !== "restart") {
    return; // Later: installs on quit; dismiss: only closes a check result.
  }
  const d = uui.restartDecision({ pending: pendingShellUpdate, stateFresh: pollFresh, idle: lastUpdateIdle, inGame: lastInGame });
  if (d.action === "none") {
    return;
  }
  relaunchArmed = true; // the same armed relaunch as the menu checkbox.
  buildMenu();
  console.log("[rc-shell] restart to update: " + (d.action === "relaunch" ? "now" : "held until no game is live"));
  maybeRelaunchForUpdate();
}

// Switch the release channel from the menu: validate, persist via the merge
// patch (window/overlay keys survive), re-aim the updater, and check right
// away - a stable -> beta flip should pick up a waiting prerelease without
// sitting out the 4-hour interval.
function setUpdateChannel(ch) {
  updateChannel = upd.resolveChannel({ updateChannel: ch }, {});
  store.save(
    statePath(),
    upd.mergeChannelPatch(store.load(statePath(), {}), updateChannel)
  );
  if (autoUpdater) {
    autoUpdater.allowPrerelease = upd.channelConfig(updateChannel).allowPrerelease;
    aimUpdaterFeed(); // REL-4
  }
  const plan = upd.checkPlan({
    isPackaged: app.isPackaged,
    updaterPresent: !!autoUpdater,
  });
  if (plan.enabled) {
    updatePrompt.dispatch({ type: "check" });
    autoUpdater.checkForUpdates().catch(() => {});
  }
  buildMenu(); // refresh the radio state
}

// "Check for updates" (app menu and tray): the existing electron-updater call;
// a dev launch or a bare checkout only logs why updates are off. REL-4: a
// manual check reports checking / downloading / up to date / could not check
// in the update prompt (./update_ui), and re-opens a ready prompt.
function checkForShellUpdates() {
  const plan = upd.checkPlan({
    isPackaged: app.isPackaged,
    updaterPresent: !!autoUpdater,
  });
  if (plan.enabled) {
    updatePrompt.dispatch({ type: "check", manual: true });
    autoUpdater.checkForUpdates().catch(() => {});
  } else {
    console.log("[rc-shell] updates disabled: " + plan.reason);
  }
}

// A minimal application menu: size presets + always-on-top toggle + update
// channel (Phase 5) + reload. This is the low-risk preset switcher the spec
// marks optional. No global hotkeys (those are Phase 2); these are app-menu
// accelerators only, active while the shell is focused.
function buildMenu() {
  const aot = mainWindow && !mainWindow.isDestroyed() ? mainWindow.isAlwaysOnTop() : true;
  const template = [
    {
      label: "Shell",
      submenu: [
        {
          label: "Size: Compact",
          accelerator: "CmdOrCtrl+1",
          click: () => selectPreset("compact"),
        },
        {
          label: "Size: Standard",
          accelerator: "CmdOrCtrl+2",
          click: () => selectPreset("standard"),
        },
        {
          label: "Size: Tall",
          accelerator: "CmdOrCtrl+3",
          click: () => selectPreset("tall"),
        },
        { type: "separator" },
        {
          label: "Always on top",
          type: "checkbox",
          checked: aot,
          click: () => toggleAlwaysOnTop(),
        },
        { type: "separator" },
        // REL-7 (REL-1 leftover): one radio per upd.CHANNELS member (stable,
        // beta); the resolved channel (a legacy dev reads as beta) is checked.
        ...tr.channelMenuModel(updateChannel, upd.CHANNELS).map((item) => ({
          label: item.label,
          type: "radio",
          checked: item.checked,
          click: () => setUpdateChannel(item.channel),
        })),
        {
          label: "Check for updates now",
          click: () => checkForShellUpdates(),
        },
        {
          // PKG-6b: run the backend update cycle now (still idle-gated).
          label: "Check for backend updates now",
          click: () => maybeRunBackendCycle(true),
        },
        {
          // REL-4 (ADR-021 D3): updater.rollback through the cycle, idle-gated.
          label: "Roll back last backend update",
          click: () => rollbackBackend(),
        },
        {
          // PKG-6: a downloaded shell update installs on a natural quit; this
          // arms a relaunch that waits until no game is live (never mid-game).
          label: pendingShellUpdate
            ? "Relaunch to update (" + pendingShellUpdate + ") when idle"
            : "Relaunch to update when idle (no update downloaded)",
          type: "checkbox",
          checked: relaunchArmed,
          enabled: !!pendingShellUpdate,
          click: () => {
            relaunchArmed = !relaunchArmed;
            buildMenu();
            maybeRelaunchForUpdate();
          },
        },
        ...(bu.menuNotice(backendCtl.notice) ? [bu.menuNotice(backendCtl.notice)] : []),
        { type: "separator" },
        {
          label: "Reload",
          accelerator: "CmdOrCtrl+R",
          click: () => {
            if (mainWindow && !mainWindow.isDestroyed()) {
              mainWindow.reload();
            }
          },
        },
        { type: "separator" },
        {
          // RM-2165: the Riot Games legal disclaimer (src/legal.js), shown
          // in a native message box; the dashboard's Settings ABOUT card and
          // the starting page carry the same text.
          label: "About Amberstone",
          click: () => {
            const opts = legal.aboutDialogOptions(app.getVersion());
            const owner = mainWindow && !mainWindow.isDestroyed() ? mainWindow : null;
            (owner ? dialog.showMessageBox(owner, opts) : dialog.showMessageBox(opts)).catch(() => {});
          },
        },
        { type: "separator" },
        { role: "quit" },
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

// Inject the drag-region strip into a window's page. The remote dashboard
// ships no -webkit-app-region rule of its own, so a frameless window is
// unmovable without this. Both calls swallow rejection - the frame may be
// mid-navigation or already gone; a missed strip self-heals on the next load.
function injectDragRegion(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.insertCSS(drag.dragRegionCSS()).catch(() => {});
  win.webContents.executeJavaScript(drag.dragRegionMountJS(), true).catch(() => {});
}

// Inject the COMPANION-ONLY titlebar window controls (minimize / close /
// always-on-top toggle). The companion is frameless and loads the remote
// dashboard, which ships no window chrome, so the strip is injected here. The
// overlay deliberately never gets these - it is a passive in-game HUD where a
// close/minimize button would be a focus hazard. Rejection is swallowed (the
// frame may be mid-navigation); a missed strip self-heals on the next load.
function injectWindowControls(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.insertCSS(wctl.windowControlsCSS()).catch(() => {});
  win.webContents.executeJavaScript(wctl.windowControlsMountJS(), true).catch(() => {});
}

// Inject the Phase 4 ACTIVE glow frame (overlay-only; the companion is always
// interactive so a cue there would be noise). The set call re-applies the
// CURRENT click-through state, so a mid-game reload that wipes the page keeps
// an already-ACTIVE overlay lit instead of silently dropping the cue.
function injectActiveIndicator(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.insertCSS(ind.activeIndicatorCSS()).catch(() => {});
  win.webContents.executeJavaScript(ind.activeIndicatorMountJS(), true).catch(() => {});
  win.webContents
    .executeJavaScript(ind.activeIndicatorSetJS(!overlayClickThrough), true)
    .catch(() => {});
}

// --- Phase 5: crash isolation ---------------------------------------------------
// Each BrowserWindow already runs its own renderer process, so one window's
// crash never takes the other (or the game) down. What the guard adds is
// self-healing: a restartable crash reloads ONLY that window, and a crash LOOP
// converges to give-up (hide) instead of strobing a half-dead window over a
// live game. killed/clean-exit are deliberate terminations - never resurrected.
// The budget is keyed per window identity, so it survives an overlay
// destroy/recreate cycle (a crash-looping page cannot reset its own budget).
// onGiveUp (optional) runs after a give-up hide - the toggle icon uses it to
// fail safe to overlay content ON so a dead icon can never strand an OFF HUD.
function attachCrashGuard(win, key, onGiveUp) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.on("render-process-gone", (_event, details) => {
    const reason = details && details.reason ? details.reason : "";
    const verdict = crashGuard.record(key, reason);
    console.log(
      "[rc-shell] renderer gone (" + key + "): " + reason + " -> " + verdict.action
    );
    if (win.isDestroyed()) {
      return;
    }
    if (verdict.action === "restart") {
      win.webContents.reload();
    } else if (verdict.action === "give-up") {
      win.hide();
      if (typeof onGiveUp === "function") {
        onGiveUp();
      }
    }
  });
  win.webContents.on("unresponsive", () => {
    // Log only - a long GC or load hitch recovers on its own; killing a
    // merely-slow renderer mid-game would be worse than the hang.
    console.log("[rc-shell] renderer unresponsive (" + key + ")");
  });
}

// --- PKG Q/A: external-link + navigation policy (./nav_guard, pure) ----------
// shell.openExternal launches whatever handler Windows registered for a
// scheme, so only http(s) ever reaches it; anything else is logged + dropped.
function openExternalSafe(url) {
  // REL-3: and a locked (packaged) run sends https only (./hardening).
  if (!nav.isSafeExternalUrl(url) || !hd.externalAllowed(url, lockdown)) {
    console.log("[rc-shell] blocked external open: scheme not allowed");
    return;
  }
  try {
    Promise.resolve(shell.openExternal(url)).catch(() => {});
  } catch (_e) {
    // best-effort
  }
}

// Companion + overlay carry the rcShell preload bridge, so they must stay on
// the RC origin: window.open / target=_blank never opens an Electron window,
// and a cross-origin in-window navigation is cancelled (an http(s) target goes
// to the default browser instead). Same-origin route / hash changes are
// untouched. loadURL (the shell's own reloads) does not emit will-navigate.
function guardNavigation(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.setWindowOpenHandler(({ url }) => {
    openExternalSafe(url);
    return { action: "deny" };
  });
  win.webContents.on("will-navigate", (event, legacyUrl) => {
    // Electron 25+ carries the target on event.url; the positional arg is the
    // deprecated spelling of the same value.
    const target = event && typeof event.url === "string" ? event.url : legacyUrl;
    const d = nav.navigationDecision(target, resolvedOrigin);
    // REL-3: same origin is not enough - it must be the loopback dashboard.
    if (d.allow && hd.navigationAllowed(target, resolvedOrigin)) {
      return;
    }
    event.preventDefault();
    if (d.openExternal) {
      openExternalSafe(target);
    }
  });
  // PKG-6 (V2): a server redirect is checked like a navigation, so the guard
  // never depends on the dashboard sending no 3xx. A cross-origin redirect is
  // cancelled; it is never opened externally (the user did not ask for it).
  win.webContents.on("will-redirect", (event, legacyUrl) => {
    const target = event && typeof event.url === "string" ? event.url : legacyUrl;
    if (!nav.navigationDecision(target, resolvedOrigin).allow || !hd.navigationAllowed(target, resolvedOrigin)) {
      event.preventDefault();
    }
  });
  // PKG-6 (V2): subframe navigations. The main frame is will-navigate's (one
  // decision, one external open); a subframe never leaves the RC origin and
  // never opens externally. web/ embeds no iframe today (grep 2026-10-26).
  win.webContents.on("will-frame-navigate", (event) => {
    if (!event || event.isMainFrame) {
      return;
    }
    if (!nav.navigationDecision(event.url, resolvedOrigin).allow || !hd.navigationAllowed(event.url, resolvedOrigin)) {
      event.preventDefault();
    }
  });
}

// The saved shell state every surface reads before it applies (OVL1 overlay
// settings, the S134 content toggle, the panel set, the release channel).
// Loaded once at launch, before the updater, the hotkeys and any window.
function loadShellState() {
  const saved = store.load(statePath(), {});
  // OVL1: load the operator overlay settings + aim the ACTIVE auto-revert at
  // the saved delay before any hotkey can arm it.
  overlaySettings = ov.overlaySettingsFrom(saved);
  activeRevert = ov.makeActiveRevert({ delayMs: overlaySettings.activeRevertSec * 1000 });
  // S134: restore the overlay content ON/OFF choice before any surface applies.
  overlayContentOn = tog.toggleStateFrom(saved).visible;

  // Restore the overlay panel set before the overlay ever loads. Empty string
  // (nothing saved / unknown) -> null so the plain overlay=1 URL is kept.
  panelSet = ov.overlayStateFrom(saved).panelSet || null;

  // Phase 5: the release channel resolves like the origin - env override
  // beats saved state beats the stable default.
  updateChannel = upd.resolveChannel(saved, process.env);
  // REL-1: a saved legacy `dev` channel is rewritten as `beta` once.
  const mig = upd.migrateChannelState(saved);
  if (mig.changed) {
    store.save(statePath(), mig.state);
  }

  // REL-7: close-to-tray, the one-time notice and the two login options.
  lifecycle = tr.prefsFrom(saved);
}

// --- REL-7 app lifecycle (ADR-021 D7) -----------------------------------------

// Persist a lifecycle patch (merge: window / overlay / channel keys survive).
function saveLifecycle(patch) {
  const next = tr.mergeLifecyclePatch(store.load(statePath(), {}), patch);
  store.save(statePath(), next);
  lifecycle = tr.prefsFrom(next);
}

// Make the Windows login item match the saved prefs (./login_item, the one
// module that registers one). Both options OFF = no login item.
function syncLoginItem() {
  const plan = li.loginItemPlan({
    prefs: lifecycle,
    isPackaged: app.isPackaged,
    exePath: process.execPath,
    appPath: app.getAppPath(),
  });
  if (!li.applyLoginItem(app, plan)) {
    console.log("[rc-shell] login item update failed");
  }
}

function setLaunchOption(key, on) {
  saveLifecycle({ [key]: !!on });
  syncLoginItem();
  refreshTrayMenu();
}

// REL-2: the one app icon (assets/icon.ico, 9 sizes, RC-original; the
// builder ships it inside the asar via `files`), for the windows and the tray.
function appIconPath() {
  return path.join(__dirname, "..", "assets", "icon.ico");
}

// The tray icon image: the app icon, else the exe's embedded icon.
function trayIconImage() {
  const file = appIconPath();
  try {
    if (fs.existsSync(file)) {
      const img = nativeImage.createFromPath(file);
      if (!img.isEmpty()) {
        return img;
      }
    }
  } catch (_e) {
    // fall through to the empty image; the exe icon replaces it below.
  }
  return nativeImage.createEmpty();
}

function refreshTrayMenu() {
  if (!tray) {
    return;
  }
  const clicks = {
    open: () => openApp(),
    "check-updates": () => checkForShellUpdates(),
    "launch-at-startup": (item) => setLaunchOption("launchAtStartup", item.checked),
    "launch-with-riot": (item) => setLaunchOption("launchWithRiot", item.checked),
    quit: () => quitApp(),
  };
  const template = tr.trayMenuModel({ prefs: lifecycle }).map((m) => {
    if (m.type === "separator") {
      return { type: "separator" };
    }
    const item = { label: m.label, type: m.type, click: clicks[m.id] };
    if (m.type === "checkbox") {
      item.checked = m.checked;
    }
    return item;
  });
  tray.setContextMenu(Menu.buildFromTemplate(template));
}

function createTray() {
  if (tray) {
    return;
  }
  try {
    const img = trayIconImage();
    tray = new Tray(img);
    if (img.isEmpty()) {
      app.getFileIcon(process.execPath, { size: "small" }).then((icon) => {
        if (tray && !tray.isDestroyed()) {
          tray.setImage(icon);
        }
      }).catch(() => {});
    }
  } catch (e) {
    tray = null; // no tray: close and window-all-closed quit as before REL-7.
    console.log("[rc-shell] tray unavailable: " + (e && e.message ? e.message : "error"));
    return;
  }
  tray.setToolTip(tr.TRAY_TOOLTIP);
  tray.on("click", () => openApp());
  tray.on("double-click", () => openApp());
  refreshTrayMenu();
}

// The one-time close-to-tray notice (persisted, so it is shown once ever).
function showCloseNotice() {
  saveLifecycle({ closeNoticeShown: true });
  if (tray && typeof tray.displayBalloon === "function") {
    try {
      tray.displayBalloon({
        title: tr.CLOSE_NOTICE.title,
        content: tr.CLOSE_NOTICE.message + " " + tr.CLOSE_NOTICE.detail,
        noSound: true,
      });
      return;
    } catch (_e) {
      // fall back to a message box
    }
  }
  dialog.showMessageBox(tr.CLOSE_NOTICE).catch(() => {});
}

// The companion's close (X): hide to the tray (services stay up) unless a
// quit is under way or there is no tray to come back from.
function onCompanionClose(event) {
  persistWindowStateNow();
  const decision = tr.closeDecision({
    quitting: shellQuitting,
    closeToTray: lifecycle.closeToTray,
    trayAlive: !!tray,
  });
  if (decision !== "hide") {
    return;
  }
  event.preventDefault();
  companionTrayed = true;
  if (mainWindow && !mainWindow.isDestroyed()) {
    mainWindow.hide();
  }
  if (tr.closeNoticeDue({ decision, noticeShown: lifecycle.closeNoticeShown })) {
    showCloseNotice();
  }
}

// Open Amberstone (tray Open / tray click / a second launch): a DORMANT app
// goes ACTIVE for good (the watcher stops: the user took over); an ACTIVE one
// shows the surface it should show, un-hidden and focused.
function openApp() {
  if (shellQuitting) {
    return;
  }
  companionTrayed = false;
  startHidden = false;
  if (appMode === "dormant") {
    stopRiotWatcher();
    activateServices("opened from the tray");
    return;
  }
  // The operator asked to SEE the shell: clear any hotkey force-hide, defeat
  // the applySurface no-op guard so the surface is really (re)shown, then
  // raise + focus that window (focus() alone never un-hides a hidden window,
  // diagnosed 2026-06-30).
  surfaceHidden = false;
  lastSurface = null;
  const surface = ov.resolveSurface(lastMode, surfaceHidden, lastInGame);
  applySurface(surface);
  if (ov.relaunchFocusTarget(surface) === "overlay") {
    // In-game: raise the HUD (only once painted). S134: an operator-chosen
    // OFF stays OFF - the ON/OFF icon is raised instead.
    if (overlayContentOn && overlayWindow && !overlayWindow.isDestroyed() && overlayReady) {
      overlayWindow.showInactive();
      overlayWindow.moveTop();
    }
    raiseToggle();
  } else if (mainWindow && !mainWindow.isDestroyed()) {
    if (mainWindow.isMinimized()) {
      mainWindow.restore();
    }
    mainWindow.show();
    mainWindow.focus();
  } else if (startingWindow && !startingWindow.isDestroyed()) {
    startingWindow.show(); // PKG-6: still starting - show the starting view.
    startingWindow.focus();
  }
}

// Quit Amberstone: the watcher ends, then app.quit runs before-quit, which
// holds until the service host has stopped (its job takes every service).
function quitApp() {
  stopRiotWatcher();
  app.quit();
}

// REL-8: record a ready-file mark (no-op unless --qa-ready-file was passed).
// The file is written once both "window" and "services" are in.
function qaMark(name) {
  if (!qaReady) {
    return;
  }
  try {
    qaReady.mark(name);
  } catch (e) {
    console.log("[rc-shell] qa ready file not written (" + ((e && e.code) || "error") + ")");
  }
}

// ACTIVE: start the service host (PKG-6) and the views. Used at launch and
// when the Riot Client watcher (or Open) wakes a DORMANT app.
function activateServices(reason) {
  appMode = "active";
  console.log("[rc-shell] services on (" + reason + ")");
  ensureSessionSetup(); // RM-2181: the session hooks go in on the way to ACTIVE.
  hostStopPromise = null;
  hostStopped = false;
  hostExitCode = null;
  appViewLoaded = false;
  lastSurface = null;
  startServiceHost(); // PKG-6: the services start with the APP, never at boot.
  setupBackendUpdates(); // PKG-6b: after the host plan (needs hostEnabled).
  if (hostEnabled) {
    startBootWatch(); // starting view until /api/health answers (enterAppView).
  } else {
    createWindow();
    // RC2 E1: apply the persisted companion pin once the window exists.
    applyCompanionAlwaysOnTop();
    startPoll();
    qaMark("services"); // REL-8: no host = no services to wait for.
  }
  return true;
}

// DORMANT: stop the service host (its job takes every service) and close the
// views, keeping only the tray and the watcher. Refused (false) while a host
// respawn or a stop is in flight; the watcher then retries next poll.
function deactivateServices(reason) {
  if (appMode !== "active" || shellQuitting || hostRespawning || servicesStopping || backendCycleChild) {
    return false;
  }
  servicesStopping = true;
  appMode = "dormant";
  console.log("[rc-shell] services off (" + reason + ")");
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  if (bootTimer) {
    clearTimeout(bootTimer);
    bootTimer = null;
  }
  if (bootShowTimer) {
    clearTimeout(bootShowTimer);
    bootShowTimer = null;
  }
  stopBackendCycles();
  for (const w of [mainWindow, overlayWindow, toggleWindow, startingWindow]) {
    if (w && !w.isDestroyed()) {
      w.destroy(); // not close(): no close-to-tray hop, nothing to persist twice.
    }
  }
  stopServiceHost(reason).then(() => {
    servicesStopping = false;
    hostEnabled = false;
  });
  return true;
}

// DORMANT start: tray + the passive watcher, nothing else.
function startRiotWatcher() {
  stopRiotWatcher();
  riotWatcher = rw.createRiotWatcher({
    listProcesses: listProcessImages,
    schedule: (fn, ms) => setTimeout(fn, ms),
    cancel: (h) => clearTimeout(h),
    intervalMs: rw.POLL_MS,
    onActive: () => {
      companionTrayed = false;
      startHidden = false;
      return activateServices("Riot Client opened");
    },
    onDormant: () => deactivateServices("Riot Client closed"),
  });
  riotWatcher.start("dormant");
}

function stopRiotWatcher() {
  if (riotWatcher) {
    riotWatcher.stop();
    riotWatcher = null;
  }
}

// The watcher's ONLY view of the machine: one read-only process snapshot of
// image names (tasklist /FO CSV /NH - no /V, so no owner or window-title read).
// It opens nothing on, and sends nothing to, a Riot or Vanguard process.
// RM-2181: run with no console (./quiet_exec), so a poll every 5 s no longer
// brings a conhost.exe with it.
function listProcessImages(cb) {
  qx.execNoConsole(spawn, "tasklist", ["/FO", "CSV", "/NH"], {
    timeout: 15000,
    maxBuffer: 4 * 1024 * 1024,
  }, (err, stdout) => {
    cb(err || null, err ? null : rw.imagesFromTasklist(stdout));
  });
}

// The origin config: env RC_ORIGIN > the host-served origin (PKG-6, M4) >
// saved > default, each VALIDATED as loopback-only (S2; OPERATOR ORDER
// 2026-12-08: no per-host allow-list). servedOrigin is optional.
function resolveShellConfig(servedOrigin) {
  const cfg = cfgmod.resolveConfig(store.load(statePath(), {}), process.env, {
    servedOrigin: typeof servedOrigin === "string" ? servedOrigin : undefined,
  });
  return cfg;
}

// cfg: an already-resolved config (the boot watch passes the one health
// answered on); omitted = resolve now.
function createWindow(resolved) {
  const cfg = resolved && typeof resolved === "object" ? resolved : resolveShellConfig();
  if (cfg.originRejected && cfg.originRejected.length) {
    // {source, reason} only - never the rejected value (no host in a log).
    console.log("[rc-shell] origin candidates refused: " + JSON.stringify(cfg.originRejected));
  }
  resolvedOrigin = cfg.origin;
  ensureSessionSetup(); // RM-2181: the session hooks before any window.

  // Resolve the on-screen position. If saved coords exist, clamp them to the
  // display nearest those coords; if not, leave x/y unset so Electron centers.
  let x;
  let y;
  if (typeof cfg.x === "number" && typeof cfg.y === "number") {
    const display = screen.getDisplayNearestPoint({ x: cfg.x, y: cfg.y });
    const clamped = cfgmod.clampPosition(
      { x: cfg.x, y: cfg.y, width: cfg.width, height: cfg.height },
      display.workArea
    );
    if (clamped.x !== null && clamped.y !== null) {
      x = clamped.x;
      y = clamped.y;
    }
  }

  const opts = {
    width: cfg.width,
    height: cfg.height,
    frame: false, // frameless companion (spec 3.3); drag region injected post-load
    alwaysOnTop: cfg.alwaysOnTop,
    backgroundColor: "#0b0e14", // dark fallback while RC_ORIGIN loads
    title: "Amberstone",
    icon: appIconPath(), // REL-2
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: lockdown.allowDevTools, // REL-3: none in a packaged non-dev run
      // Keep the dashboard live even when unfocused in-game (keepCompanion
      // shows it beside the HUD): same backgroundThrottling reasoning as the
      // overlay window below - a throttled renderer freezes the SSE re-render.
      backgroundThrottling: false,
    },
  };
  if (typeof x === "number" && typeof y === "number") {
    opts.x = x;
    opts.y = y;
  }
  if (startHidden || companionTrayed) {
    // REL-7: a --hidden start (login item) or a tray-resident app builds the
    // companion unseen; Open brings it up.
    opts.show = false;
    companionTrayed = true;
  }

  mainWindow = new BrowserWindow(opts);

  // Open target=_blank / external links in the default browser, never a new
  // Electron window (keeps the shell single-window + avoids loading arbitrary
  // origins inside the trusted shell), and keep in-window navigation on the
  // RC origin so the preload bridge never reaches a foreign page.
  guardNavigation(mainWindow);

  mainWindow.loadURL(cfg.origin);
  appViewLoaded = true;

  // Overlay-only (operator 2026-06-21): the companion dashboard no longer
  // auto-surfaces on launch. This boot-show caused a ~2s flash of the big
  // dashboard window over the game before applySurface() switched to the
  // overlay. applySurface (the poll-driven surface machine) still shows the
  // companion out-of-game (surface=companion -> mainWindow.showInactive) and
  // hides it in-game, so visibility stays correct without the launch flash.

  // Re-mount the drag strip + companion window controls on every (re)load -
  // Cmd+R wipes injected DOM. Controls are companion-only (the overlay HUD
  // never gets min/close/pin chrome).
  mainWindow.webContents.on("did-finish-load", () => {
    injectDragRegion(mainWindow);
    injectWindowControls(mainWindow);
    qaMark("window"); // REL-8 (first load only counts).
  });

  attachCrashGuard(mainWindow, "companion");

  mainWindow.on("move", persistWindowState);
  mainWindow.on("resize", persistWindowState);
  mainWindow.on("close", onCompanionClose); // REL-7: X hides to the tray.
  mainWindow.on("session-end", () => {
    shellQuitting = true; // Windows logoff / shutdown: never hold it with a hide.
  });
  mainWindow.on("closed", () => {
    mainWindow = null;
  });

  buildMenu();
}

// --- Phase 3 overlay window ---------------------------------------------------
// A transparent, frameless, always-on-top window loading the overlay route. It
// is created lazily on first show so a session that never enters a game pays
// nothing. Click-through (setIgnoreMouseEvents) makes it a passive HUD by
// default; the ACTIVE hotkey flips it interactive.
function createOverlayWindow() {
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    return overlayWindow;
  }
  ensureSessionSetup(); // RM-2181: the session hooks before any window.
  const primary = screen.getPrimaryDisplay();
  // RC2 4.1: DPI + resolution-aware sizing. Grow the box by the work area scale
  // (no-op at the 1920/100% baseline) and hand the same scale to the renderer so
  // its content zoom matches the scaled window.
  // ZOI w-mmrect alignment fix (item 567, 2026-06-21): size the overlay to the
  // full display BOUNDS, not the taskbar-excluded work area. A Borderless game
  // renders over the FULL screen (2560x1440), so its minimap is anchored to the
  // true screen bottom-right. The settings-pinned w-mmrect box is design-px (1080
  // canvas) scaled by the overlay body-zoom (ovscale = min axis ratio). Sizing the
  // window to the work area (e.g. 2560x1400, taskbar excluded) makes ovscale 1.296
  // (height-bound) instead of 1.333, so design-px land ~3% up-left of the game
  // minimap AND the box bottom falls outside the window entirely. Using bounds
  // makes ovscale = native_h/1080 (the design->screen ratio), so every design-px
  // widget - and the minimap outline especially - lands exactly on the game.
  const metrics = ov.resolveOverlayMetrics({
    workArea: primary.bounds,
    scaleFactor: primary.scaleFactor,
  });
  overlayScale = metrics.scale;
  // RC Overlay Doctrine 2026-06-21: the overlay is a FULLSCREEN transparent
  // click-through window (the game shows + plays through it), so the movable
  // widget field (web/js/lib/overlay_layout.js) can place each cue as a tiny
  // accent anywhere on screen - out of the play area - instead of cramming into
  // the old 460px right dock. Per-widget positions are saved by the field manager
  // (rc-overlay-layout), not the window position; metrics.scale still feeds the
  // renderer content zoom (DPI/resolution-aware). It is click-through + transparent
  // so covering the taskbar strip is invisible + harmless (and the game already
  // covers it). Companion mode keeps the work area (createWindow, unchanged).
  const _wa = primary.bounds;
  const bounds = { x: _wa.x, y: _wa.y, width: _wa.width, height: _wa.height };
  // RM-145: remember the geometry this window is built for, so a later display
  // change can tell what actually moved (see applyOverlayDisplayMetrics).
  overlayDisplaySnap = { scale: overlayScale, ...bounds };
  overlayWindow = new BrowserWindow({
    width: bounds.width,
    height: bounds.height,
    x: bounds.x,
    y: bounds.y,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    resizable: false,
    focusable: !overlayClickThrough,
    hasShadow: false,
    show: false,
    backgroundColor: "#00000000",
    title: "Amberstone Overlay",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: lockdown.allowDevTools, // REL-3
      // CRITICAL for an in-game overlay: Electron defaults backgroundThrottling
      // to true, so when the foreground game OCCLUDES this always-on-top window
      // Chromium suspends its renderer (timers throttled to ~1/s, rAF paused).
      // The /api/state-stream SSE re-render then never runs and the HUD freezes
      // on its initial scaffold ("will render mid-game") even though the backend
      // is feeding live data - the long-standing "overlay dead in-game" symptom.
      // The page itself is correct (it renders fine in a non-occluded browser);
      // only the throttled renderer was the fault. Keep the overlay live.
      backgroundThrottling: false,
    },
  });
  // screen-saver level keeps it above a Borderless game.
  overlayWindow.setAlwaysOnTop(true, "screen-saver");
  // ZOI item 567: reclaim the taskbar strip. Windows clamps a frameless window
  // to the work area at CREATE time (e.g. 2560x1400, not the full 2560x1440), so
  // the bottom-right minimap - which a Borderless game draws over the taskbar -
  // is unreachable + the w-mmrect box clips short. Re-asserting the FULL display
  // bounds after the window is topmost reclaims those rows (setBounds is not
  // work-area-clamped the way the constructor is). Click-through + transparent,
  // so covering the taskbar is invisible + the strip stays clickable (forwarded).
  overlayWindow.setBounds(bounds);
  // RC2 4.2: passive click-through via the pure zones decision (zoneHover is
  // false at create), and the operator opacity so the HUD recedes into the game.
  overlayWindow.setIgnoreMouseEvents(
    ov.effectiveIgnoreMouse(overlayClickThrough, overlayZoneHover, overlaySettings.clickThroughZones),
    { forward: true }
  );
  overlayWindow.setOpacity(overlaySettings.overlayOpacity);
  guardNavigation(overlayWindow); // same link + navigation policy as the companion.
  overlayWindow.loadURL(ov.overlayUrl(resolvedOrigin, panelSet, overlayScale));
  // First-paint show gate (flash fix). show:false + loadURL means the window is
  // not yet painted; showing it in the create tick (as applySurface used to) pops
  // the full-screen transparent window before the renderer applies per-widget
  // positions + scale, so the widgets flash at their unscaled "max size". Defer
  // the FIRST show to 'ready-to-show' (first paint), and only if the surface still
  // wants the overlay. applySurface owns every LATER show (overlayReady is true by
  // then), so this fires at most once per window lifetime.
  // S134: the content toggle gates the first show too - a window created just
  // before the operator tapped the icon OFF must not pop up on its first paint.
  overlayWindow.once("ready-to-show", () => {
    overlayReady = true;
    if (ov.shouldShowOverlayNow(overlayReady, lastSurface === ov.SURFACES.OVERLAY && overlayContentOn)) {
      overlayWindow.showInactive();
      raiseToggle(); // keep the ON/OFF icon above the freshly shown HUD.
    }
  });
  // The overlay is a display-PINNED fullscreen canvas - it must NEVER be
  // window-dragged. Injecting the -webkit-app-region drag strip here (as the
  // companion does) let the operator drag the WHOLE overlay window in ACTIVE
  // mode, which shifts every design-px widget - the minimap gold outline
  // especially - off the game by the drag offset, and made all panels appear to
  // move together / hit a display-edge wall (operator 2026-07-06). The drag
  // strip is companion-only (createWindow); panels move individually via the
  // per-widget field (web/js/lib/overlay_layout.js), never the whole canvas.
  overlayWindow.webContents.on("did-finish-load", () => {
    injectActiveIndicator(overlayWindow);
    injectClickThroughZones(overlayWindow);
  });
  attachCrashGuard(overlayWindow, "overlay");
  // S134: a click on an ACTIVE overlay makes Windows activate it, which lifts
  // it above the ON/OFF icon in the topmost band - the icon would then sit
  // under an interactive window and stop taking taps. Re-lift the icon on every
  // overlay focus (moveTop on a non-activating window never takes the focus).
  overlayWindow.on("focus", raiseToggle);
  overlayWindow.on("move", persistOverlayState);
  overlayWindow.on("closed", () => {
    overlayWindow = null;
    overlayReady = false; // a recreated window must re-gate its first show.
  });
  return overlayWindow;
}

// --- RM-145: follow a display-mode change -------------------------------------
// Before this, resolveOverlayMetrics ran exactly ONCE per overlay window and
// main.js registered no display listener at all, so the scale captured at build
// time was the scale the process kept forever. Operator symptom: the game client
// flipped video modes, the overlay followed the display DOWN to 1920x1080, and
// putting the in-game settings back to borderless 1440 did not bring it back -
// restarting rc-shell was the only recovery.
//
// The re-apply deliberately re-runs the SAME computation create time runs, off
// the SAME source (primary.bounds, NOT the taskbar-excluded work area - item 567
// at the top of createOverlayWindow explains why: work-area sizing makes ovscale
// 1.296 instead of 1.333 and lands every design-px widget ~3% off the game
// minimap). Substituting a different source here would fix the tracking and
// break the alignment.
function applyOverlayDisplayMetrics() {
  if (!overlayWindow || overlayWindow.isDestroyed()) {
    return { reposition: false, reload: false };
  }
  const primary = screen.getPrimaryDisplay();
  const metrics = ov.resolveOverlayMetrics({
    workArea: primary.bounds,
    scaleFactor: primary.scaleFactor,
  });
  const b = primary.bounds;
  const next = { scale: metrics.scale, x: b.x, y: b.y, width: b.width, height: b.height };
  const change = ov.resolveOverlayDisplayChange(overlayDisplaySnap, next);
  if (!change.reposition && !change.reload) {
    return change; // metrics event for something that is not our geometry.
  }
  overlayScale = next.scale;
  overlayDisplaySnap = next;
  if (change.reposition) {
    // Same reason as create time: setBounds is not work-area-clamped the way the
    // constructor is, so this reclaims the taskbar strip on the new mode too.
    overlayWindow.setBounds({ x: b.x, y: b.y, width: b.width, height: b.height });
  }
  if (change.reload) {
    // ovscale is a URL param baked in at loadURL - only a reload moves the
    // renderer's body zoom. Reload is second so the page lays out into the box
    // it will actually live in.
    overlayWindow.loadURL(ov.overlayUrl(resolvedOrigin, panelSet, overlayScale));
  }
  return change;
}

// Windows emits a BURST of display-metrics-changed during a mode switch (and the
// game client itself flips modes more than once on launch). Coalesce them so the
// HUD reloads at most once per settle, and re-apply off the LAST event rather
// than the first - mid-switch Electron can still report the outgoing geometry.
const OVERLAY_DISPLAY_SETTLE_MS = 600;

function scheduleOverlayDisplayReapply() {
  if (overlayDisplayTimer) {
    clearTimeout(overlayDisplayTimer);
  }
  overlayDisplayTimer = setTimeout(() => {
    overlayDisplayTimer = null;
    try {
      applyOverlayDisplayMetrics();
    } catch (_e) {
      // A display race must never take down the shell; the next event retries.
    }
    try {
      applyToggleDisplay(); // S134: re-clamp the ON/OFF icon onto the new geometry.
    } catch (_e) {
      // same: the next display event retries.
    }
  }, OVERLAY_DISPLAY_SETTLE_MS);
}

function watchDisplayChanges() {
  for (const evt of ["display-metrics-changed", "display-added", "display-removed"]) {
    screen.on(evt, scheduleOverlayDisplayReapply);
  }
}

// --- S134: overlay ON/OFF toggle icon -------------------------------------------
// Operator 2026-10-25: "the ingame overlay [should] have a toggle icon [movable]
// to enable or disable the visual overlay." The icon is its OWN tiny window,
// separate from the fullscreen overlay window, because it has to stay on screen
// while the content is OFF (OFF hides the overlay window outright). The window
// is exactly the icon, so everywhere else stays click-through to the game by
// construction, and focusable:false (WS_EX_NOACTIVATE on Windows; it also keeps
// the window off the taskbar) means a click never activates it - League keeps
// foreground focus. Every decision lives in ./overlay_toggle (pure); this block
// only applies them.

// The surface the poll currently resolves (ignores the content toggle - the
// toggle only changes which windows show, never the surface itself).
function currentSurface() {
  return ov.resolveSurface(lastMode, surfaceHidden, lastInGame);
}

// Where the icon goes right now: the saved per-display spot, re-resolved
// against the live display set and clamped on-screen (a resolution change or
// an unplugged monitor can never strand it off-screen).
function resolveToggleBoundsNow() {
  let displays = [];
  let primaryId = null;
  try {
    displays = screen.getAllDisplays();
    primaryId = screen.getPrimaryDisplay().id;
  } catch (_e) {
    // screen API hiccup -> the pure resolver falls back to a sane primary box.
  }
  const r = tog.resolveToggleBounds(
    tog.toggleStateFrom(store.load(statePath(), {})).pos,
    displays,
    primaryId
  );
  return { x: r.x, y: r.y, width: r.width, height: r.height };
}

function pushToggleState() {
  if (toggleWindow && !toggleWindow.isDestroyed()) {
    toggleWindow.webContents.send("rc-shell:overlay-toggle:state", { visible: overlayContentOn });
  }
}

// Show the icon (inactive - never a focus steal) and lift it above the overlay
// window: both sit at the screen-saver level and Windows orders same-band
// topmost windows by show order, so a later overlay show would cover it.
// First show is owned by the icon's ready-to-show (toggleReady), like the HUD;
// a crash-guard give-up keeps it dark for good (tog.toggleShowable).
function raiseToggle() {
  if (
    toggleWindow &&
    !toggleWindow.isDestroyed() &&
    tog.toggleShowable(toggleReady, lastSurface, toggleGaveUp)
  ) {
    toggleWindow.showInactive();
    toggleWindow.moveTop();
  }
}

function createToggleWindow() {
  if (toggleWindow && !toggleWindow.isDestroyed()) {
    return toggleWindow;
  }
  ensureSessionSetup(); // RM-2181: the session hooks before any window.
  const b = resolveToggleBoundsNow();
  toggleWindow = new BrowserWindow({
    width: b.width,
    height: b.height,
    x: b.x,
    y: b.y,
    frame: false,
    transparent: true,
    alwaysOnTop: true,
    skipTaskbar: true,
    focusable: false, // never activates: a click on the icon leaves League focused.
    resizable: false,
    minimizable: false,
    maximizable: false,
    fullscreenable: false,
    hasShadow: false,
    show: false,
    backgroundColor: "#00000000",
    title: "Amberstone Overlay Toggle",
    webPreferences: {
      preload: path.join(__dirname, "toggle_preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: lockdown.allowDevTools, // REL-3
      backgroundThrottling: false, // same in-game liveness reason as the overlay.
    },
  });
  // Same z-band as the overlay so it sits above a Borderless game.
  toggleWindow.setAlwaysOnTop(true, "screen-saver");
  // setBounds is not work-area-clamped the way the constructor is (item 567), so
  // a spot parked over the taskbar strip (which the game covers) is honored.
  toggleWindow.setBounds(b);
  toggleWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  toggleWindow.webContents.on("will-navigate", (e) => e.preventDefault());
  toggleWindow.loadFile(path.join(__dirname, "overlay_toggle.html"));
  toggleWindow.once("ready-to-show", () => {
    toggleReady = true;
    raiseToggle();
  });
  toggleWindow.webContents.on("did-finish-load", pushToggleState);
  // A crash-looping icon is hidden by the guard. Mark it given-up FIRST so no
  // re-raise path (including the surface re-apply just below) can show the
  // dead window again, then - since with the content OFF only Ctrl+Shift+O
  // would be left as a way back - fail safe to the default ON.
  attachCrashGuard(toggleWindow, "toggle", () => {
    toggleGaveUp = true;
    if (!overlayContentOn) {
      setOverlayContent(true);
    }
  });
  toggleWindow.on("closed", () => {
    toggleWindow = null;
    toggleReady = false;
    toggleGaveUp = false; // a recreated window starts fresh (its crash budget does not).
    toggleDrag.cancel();
  });
  return toggleWindow;
}

// Re-place the icon from its saved spot (display change, or a drop onto a
// display with a different HUD scale). Never mid-drag - the press owns it then.
function applyToggleDisplay() {
  if (!toggleWindow || toggleWindow.isDestroyed() || toggleDrag.pressed()) {
    return;
  }
  toggleWindow.setBounds(resolveToggleBoundsNow());
}

// Persist the icon's spot as per-display fractions (see overlay_toggle).
function persistTogglePosition() {
  if (!toggleWindow || toggleWindow.isDestroyed()) {
    return;
  }
  let b;
  let display;
  try {
    b = toggleWindow.getBounds();
    display = screen.getDisplayMatching(b);
  } catch (_e) {
    return;
  }
  store.save(
    statePath(),
    tog.mergeToggleStatePatch(store.load(statePath(), {}), {
      pos: tog.posFromWindow({ x: b.x, y: b.y }, b.width, display),
    })
  );
  applyToggleDisplay();
}

// End the current icon press; a moved press persists the new spot.
function endToggleDrag(kind) {
  const r = kind === "release" ? toggleDrag.release() : toggleDrag.cancel();
  if (r === "drag") {
    persistTogglePosition();
  }
  return r;
}

// Turn the overlay content ON or OFF: persist the choice (a one-shot act, no
// debounce), re-apply the surface (lastSurface = null defeats applySurface's
// no-op guard) and tell the icon page. Either direction also drops the HUD
// back to PASSIVE, so it can never come back interactive and eat a click meant
// for the game - including an ACTIVE flip (Ctrl+Shift+A) pressed while it was
// OFF.
function setOverlayContent(on) {
  overlayContentOn = on !== false;
  store.save(
    statePath(),
    tog.mergeToggleStatePatch(store.load(statePath(), {}), { visible: overlayContentOn })
  );
  overlayZoneHover = false;
  overlayClickThrough = true;
  applyClickThrough();
  scheduleActiveRevert(); // PASSIVE cancels any pending revert.
  lastSurface = null;
  refreshSurface(lastMode);
  pushToggleState();
}

function toggleOverlayContent() {
  setOverlayContent(!overlayContentOn);
}

// One validated message from the icon page. main.js reads the REAL cursor
// screen point (DIP, right across monitors and DPI) rather than trusting page
// coordinates, and the pure drag decides tap vs drag.
function handleToggleAction(action) {
  if (!toggleWindow || toggleWindow.isDestroyed()) {
    return;
  }
  let cursor = null;
  try {
    cursor = screen.getCursorScreenPoint();
  } catch (_e) {
    cursor = null;
  }
  if (action === "press") {
    const b = toggleWindow.getBounds();
    toggleDrag.press(cursor, { x: b.x, y: b.y });
  } else if (action === "move") {
    const next = toggleDrag.move(cursor);
    if (next) {
      const size = toggleWindow.getBounds().width;
      let bounds = null;
      try {
        bounds = screen.getDisplayNearestPoint(cursor).bounds;
      } catch (_e) {
        bounds = null;
      }
      const c = tog.clampToggleToBounds(next, size, bounds);
      toggleWindow.setBounds({ x: c.x, y: c.y, width: size, height: size });
    }
  } else if (action === "release" || action === "cancel") {
    if (endToggleDrag(action) === "tap" && tog.acceptsToggleInput(currentSurface())) {
      toggleOverlayContent();
    }
  } else if (action === "activate") {
    if (tog.acceptsToggleInput(currentSurface())) {
      toggleOverlayContent();
    }
  }
}

// Inject the RC2 4.2 click-through-zones hover detector (overlay-only). The
// page reports cursor-over-a-zone over the preload bridge so a PASSIVE HUD
// becomes interactive on hover without the global ACTIVE hotkey. Idempotent
// (window flag), self-heals on reload, no-ops with no bridge.
function injectClickThroughZones(win) {
  if (!win || win.isDestroyed()) {
    return;
  }
  win.webContents.executeJavaScript(ctz.clickThroughZonesMountJS(), true).catch(() => {});
}

// RC2 4.2: apply the persisted operator overlay opacity (the HUD recedes into
// the game without disappearing). setOpacity is a no-op-safe live call.
function applyOverlayOpacity() {
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    overlayWindow.setOpacity(overlaySettings.overlayOpacity);
  }
}

function applyClickThrough() {
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    // RC2 4.2: the EFFECTIVE ignore layers the transient zone-hover + the
    // zones-enabled setting over the operator/hotkey clickThrough intent.
    const ignore = ov.effectiveIgnoreMouse(
      overlayClickThrough,
      overlayZoneHover,
      overlaySettings.clickThroughZones
    );
    overlayWindow.setIgnoreMouseEvents(ignore, { forward: true });
    // S134 N9: focus follows the ACTIVE intent only, never a zone hover - a
    // PASSIVE click on a zone (menu launcher, drag handle) must not take the
    // keyboard from the game (ov.effectiveFocusable).
    overlayWindow.setFocusable(ov.effectiveFocusable(overlayClickThrough));
    // The ACTIVE glow tracks the operator intent (clickThrough), NOT the
    // transient zone hover - a micro-hover should not light the full frame.
    overlayWindow.webContents
      .executeJavaScript(ind.activeIndicatorSetJS(!overlayClickThrough), true)
      .catch(() => {});
  }
}

// --- Phase 4a: ACTIVE auto-revert ----------------------------------------------
// Re-evaluate the auto-revert countdown after any click-through change or any
// hotkey press. ACTIVE (not click-through) arms a fresh deadline + a setTimeout
// wakeup; PASSIVE cancels both. The pure activeRevert object is the source of
// truth - the timeout only acts if the deadline is genuinely due, so a re-arm
// that raced an in-flight timeout can never cause an early revert.
function scheduleActiveRevert() {
  if (activeRevertTimer) {
    clearTimeout(activeRevertTimer);
    activeRevertTimer = null;
  }
  activeRevert.cancel();
  if (overlayClickThrough) {
    return; // PASSIVE - nothing to revert.
  }
  activeRevert.arm();
  activeRevertTimer = setTimeout(() => {
    activeRevertTimer = null;
    if (activeRevert.due()) {
      overlayClickThrough = true; // auto-revert to the passive HUD.
      applyClickThrough();
    }
  }, overlaySettings.activeRevertSec * 1000);
}

// --- RC2 Stage 4.4: no-hotkey overlay actions --------------------------------
// Apply a panel-set choice: persist it (a deliberate one-shot action, no
// debounce, so the next launch lands on the same set) and reload the overlay
// window onto the chosen set. Shared by the Alt+Shift+C cycle hotkey AND the
// no-hotkey #ovset selector (over the overlay-action IPC) so the keyboard and
// on-screen paths can never drift.
function applyPanelSet(next) {
  panelSet = next;
  store.save(
    statePath(),
    ov.mergeOverlayPatch(store.load(statePath(), {}), { panelSet: panelSet })
  );
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    overlayWindow.loadURL(ov.overlayUrl(resolvedOrigin, panelSet, overlayScale));
  }
}

// Force the overlay interactive (ACTIVE = not click-through) on demand - the
// no-hotkey "Interact now" button, the on-screen twin of the Alt+Shift+A flip.
// ACTIVE arms the same 20s auto-revert back to the passive HUD.
function setOverlayActive() {
  overlayClickThrough = false;
  applyClickThrough();
  scheduleActiveRevert();
}

// S134 N9: drop the overlay back to the PASSIVE click-through HUD on demand -
// the overlay menu's "Done (back to play)" button. Clears the transient zone
// hover too (the menu that held the cursor just closed), so the very next game
// click passes through; PASSIVE cancels any pending ACTIVE revert.
function setOverlayPassive() {
  overlayClickThrough = true;
  overlayZoneHover = false;
  applyClickThrough();
  scheduleActiveRevert();
}

// --- RC Overlay Doctrine section 3: reset the movable widget field ------------
// Alt+Shift+R restores every widget to its section-4 default (x,y)+shown state.
// Clears the durable disk mirror immediately (so a close before the renderer's
// debounced re-persist still lands empty) AND tells the overlay page to drop its
// localStorage + re-place at defaults. The renderer exposes window.__rcOverlayReset
// (web/js/lib/overlay_layout.js). No-op-safe if the overlay window is not up.
function resetOverlayLayout() {
  store.save(
    statePath(),
    ov.mergeWidgetLayoutPatch(store.load(statePath(), {}), {})
  );
  if (overlayWindow && !overlayWindow.isDestroyed()) {
    overlayWindow.webContents
      .executeJavaScript("window.__rcOverlayReset && window.__rcOverlayReset()", true)
      .catch(() => {});
  }
}

// --- RC2 E1: companion pin (always-on-top) -----------------------------------
// Apply the persisted companionAlwaysOnTop setting to the companion/dashboard
// window. This is the on-screen pin toggle (no hotkey): the ?overlay=1 renderer
// flips it through the IPC bridge and main.js applies it live + persists it.
function applyCompanionAlwaysOnTop() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  if (mainWindow.isAlwaysOnTop() !== overlaySettings.companionAlwaysOnTop) {
    mainWindow.setAlwaysOnTop(overlaySettings.companionAlwaysOnTop);
    persistWindowState(); // mirror into the top-level alwaysOnTop key
    buildMenu(); // refresh the menu checkbox
  }
}

// --- OVL1: apply changed overlay settings live -------------------------------
// Rebuild the pure deadline state on the new delay so the next arm() honors it,
// and if the overlay is ACTIVE right now, re-arm immediately so a just-changed
// timer takes effect without waiting for the next hotkey press. RC2 E1: also
// re-apply the companion pin and force a surface re-resolve so a just-flipped
// keepCompanion shows/hides the dashboard immediately (lastSurface = null
// defeats the no-op-churn guard in applySurface).
function applyOverlaySettings() {
  activeRevert = ov.makeActiveRevert({ delayMs: overlaySettings.activeRevertSec * 1000 });
  if (!overlayClickThrough) {
    scheduleActiveRevert();
  }
  applyCompanionAlwaysOnTop();
  // RC2 4.2: apply opacity + re-resolve click-through live (a just-flipped
  // clickThroughZones or opacity slider takes effect without a relaunch).
  applyOverlayOpacity();
  applyClickThrough();
  lastSurface = null;
  refreshSurface(lastMode);
}

// PKG-6 (S3): every rcShell bridge channel answers only one of the shell's own
// bridge windows (companion / overlay) whose SENDING FRAME is on the RC origin.
// Defense in depth behind the navigation guard: a foreign frame that ever got
// the preload bridge still cannot drive the shell. The toggle icon's channels
// keep their own stricter rule (its local page only).
function trustedSender(event) {
  let frameUrl = null;
  let sender = null;
  try {
    sender = event ? event.sender : null;
    frameUrl = event && event.senderFrame ? event.senderFrame.url : null;
  } catch (_e) {
    frameUrl = null; // a destroyed frame throws on access: untrusted.
  }
  const knownWindow =
    !!sender &&
    ((mainWindow && !mainWindow.isDestroyed() && sender === mainWindow.webContents) ||
      (overlayWindow && !overlayWindow.isDestroyed() && sender === overlayWindow.webContents));
  return lch.senderAllowed({ frameUrl, origin: resolvedOrigin, knownWindow });
}

// IPC bridge handlers (OVL1). The ?overlay=1 renderer reads + writes the
// operator overlay settings through the preload bridge; the state file is the
// authority. set persists via the pure merger (overlay position/panelSet +
// companion keys survive), re-resolves, and applies the new delay live.
function registerIpc() {
  ipcMain.handle("rc-shell:overlay-settings:get", (event) => {
    if (!trustedSender(event)) {
      return null;
    }
    overlaySettings = ov.overlaySettingsFrom(store.load(statePath(), {}));
    return overlaySettings;
  });
  // RC-HOTKEY-HINTS (doctrine section 11): read-only, the bindings the overlay
  // page's widget reminders show.
  ipcMain.handle("rc-shell:overlay-hotkeys:get", (event) => {
    if (!trustedSender(event)) {
      return null;
    }
    return ov.overlayHotkeyMap(tog.TOGGLE_DEFAULTS.hotkey);
  });
  // RC Overlay Doctrine section 3: the durable widget-field layout mirror. get
  // seeds the field when localStorage is empty (across a wipe / fresh profile);
  // set persists a drag / scale / reset through the pure merger so the sibling
  // overlay keys (position / panelSet / settings) + the companion keys survive.
  ipcMain.handle("rc-shell:overlay-layout:get", (event) => {
    if (!trustedSender(event)) {
      return null;
    }
    return ov.widgetLayoutFrom(store.load(statePath(), {}));
  });
  ipcMain.handle("rc-shell:overlay-layout:set", (event, layout) => {
    if (!trustedSender(event)) {
      return null;
    }
    const merged = ov.mergeWidgetLayoutPatch(store.load(statePath(), {}), layout);
    store.save(statePath(), merged);
    return ov.widgetLayoutFrom(merged);
  });
  ipcMain.handle("rc-shell:overlay-settings:set", (event, patch) => {
    if (!trustedSender(event)) {
      return null;
    }
    const merged = ov.mergeOverlaySettingsPatch(store.load(statePath(), {}), patch);
    store.save(statePath(), merged);
    overlaySettings = ov.overlaySettingsFrom(merged);
    applyOverlaySettings();
    return overlaySettings;
  });
  // RC2 4.2: a one-way hover ping from the overlay page (no reply needed). The
  // renderer's zone detector reports cursor-over-a-zone; we re-resolve the
  // effective click-through so the HUD captures clicks only over a control.
  ipcMain.on("rc-shell:overlay-zone-hover", (event, on) => {
    if (!trustedSender(event)) {
      return;
    }
    overlayZoneHover = on === true;
    applyClickThrough();
  });
  // RC2 4.4: no-hotkey overlay actions from the #ovset selector. One-way send;
  // ov.normOverlayAction is the allow-list + payload validator (an unlisted /
  // malformed message -> null -> no-op), then we run the SAME primitives the
  // Alt+Shift+C / Alt+Shift+A hotkeys use.
  ipcMain.on("rc-shell:overlay-action", (event, raw) => {
    if (!trustedSender(event)) {
      return;
    }
    const m = ov.normOverlayAction(raw);
    if (!m) {
      return;
    }
    if (m.action === "set-panel") {
      applyPanelSet(m.panelSet);
    } else if (m.action === "set-active") {
      setOverlayActive();
    } else if (m.action === "set-passive") {
      setOverlayPassive();
    } else if (m.action === "rearrange") {
      // RC2 4.5: re-separate the overlay + kept dashboard NOW (force past the
      // separateWindows auto kill switch - an explicit operator request).
      applySingleMonitorLayout({ force: true });
    } else if (m.action === "raise-companion") {
      raiseCompanion();
    }
  });
  // Companion titlebar window controls (window_controls.js, companion-only).
  // minimize/close are one-way; the always-on-top toggle reuses the existing
  // toggleAlwaysOnTop() so the menu checkbox + persisted companionAlwaysOnTop
  // stay coherent with the on-screen pin, and returns the new state for the
  // strip to reflect. get returns the live state to seed the strip on load.
  ipcMain.on("rc-shell:win:minimize", (event) => {
    if (!trustedSender(event)) {
      return;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.minimize();
    }
  });
  ipcMain.on("rc-shell:win:close", (event) => {
    if (!trustedSender(event)) {
      return;
    }
    if (mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.close();
    }
  });
  ipcMain.handle("rc-shell:win:toggle-aot", (event) => {
    if (!trustedSender(event)) {
      return null;
    }
    toggleAlwaysOnTop();
    return mainWindow && !mainWindow.isDestroyed() ? mainWindow.isAlwaysOnTop() : false;
  });
  ipcMain.handle("rc-shell:win:get-aot", (event) => {
    if (!trustedSender(event)) {
      return null;
    }
    return mainWindow && !mainWindow.isDestroyed() ? mainWindow.isAlwaysOnTop() : false;
  });
  // S134 overlay ON/OFF icon (toggle_preload.js). One-way pointer protocol,
  // allow-listed by tog.normToggleAction and accepted ONLY from the icon
  // window's own page - the remote overlay / companion pages cannot drive it.
  ipcMain.on("rc-shell:overlay-toggle", (event, raw) => {
    if (!toggleWindow || toggleWindow.isDestroyed() || event.sender !== toggleWindow.webContents) {
      return;
    }
    const action = tog.normToggleAction(raw);
    if (action) {
      handleToggleAction(action);
    }
  });
  ipcMain.handle("rc-shell:overlay-toggle:get", (event) => {
    if (!toggleWindow || toggleWindow.isDestroyed() || event.sender !== toggleWindow.webContents) {
      return null; // same sender rule as the action channel.
    }
    return { visible: overlayContentOn };
  });
}

// --- RC2 Stage 4.3: single-monitor separated-window arrangement ----------------
// When the in-game overlay shows alongside the kept companion (E1/3.4) on a
// SINGLE monitor, a companion left under the right-docked overlay is visible but
// covered - the dashboard is "available" yet useless. Nudge an overlapping
// companion to the free side so the two windows are SEPARATED side-by-side (the
// dashboard sits beside the HUD, not on top of it). Multi-monitor setups are
// untouched (the operator can punt the dashboard to a 2nd screen). Reposition
// only - never resize - so the size preset survives. ov.resolveSeparatedCompanion
// Bounds is the pure decision (respects a companion already clear of the overlay).
// RC2 4.5: opts.force bypasses the separateWindows kill switch - that switch
// gates the AUTOMATIC arrangement (on the in-game transition), but an explicit
// on-demand "Re-arrange" button press is the operator asking directly, so it
// should run even with auto-arrange turned off. The single-display + overlap
// logic is unchanged either way (reposition only; the size preset survives).
function applySingleMonitorLayout(opts) {
  const force = opts && typeof opts === "object" && opts.force === true;
  if (!force && !overlaySettings.separateWindows) {
    return; // operator kill switch (no-hotkey #ovset toggle).
  }
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  if (!overlayWindow || overlayWindow.isDestroyed()) {
    return;
  }
  let displays;
  let work;
  try {
    displays = screen.getAllDisplays();
    work = screen.getPrimaryDisplay().workArea;
  } catch (_e) {
    return; // screen API hiccup -> leave the windows where they are.
  }
  // Single-monitor only: with >= 2 displays the operator arranges freely.
  if (!Array.isArray(displays) || displays.length > 1) {
    return;
  }
  const next = ov.resolveSeparatedCompanionBounds(
    mainWindow.getBounds(),
    overlayWindow.getBounds(),
    work
  );
  if (next.moved && typeof next.x === "number" && typeof next.y === "number") {
    mainWindow.setBounds({
      x: next.x,
      y: next.y,
      width: next.width,
      height: next.height,
    });
    persistWindowState(); // remember where the auto-arrange parked it.
  }
}

// RC2 4.5: bring the kept dashboard forward beside the HUD. The overlay sits at
// the screen-saver z-level so it stays above the game; in-game the companion is
// shown via showInactive (no focus steal) and can fall behind. "Show dashboard"
// (the no-hotkey #ovset button + raise-companion IPC) surfaces it on demand:
// show + moveTop raises it WITHOUT resizing (reposition is the forced layout's
// job), then a forced single-monitor re-arrange tiles it beside the overlay.
// This is the coexistence answer to "where did my dashboard go" - it never
// hides the overlay, so it cannot strand the operator.
function raiseCompanion() {
  if (!mainWindow || mainWindow.isDestroyed()) {
    return;
  }
  companionTrayed = false; // an explicit raise takes it out of the tray.
  if (!mainWindow.isVisible()) {
    mainWindow.showInactive(); // make it visible without stealing game focus.
  }
  mainWindow.moveTop();
  applySingleMonitorLayout({ force: true });
}

// Show/hide the two surfaces to match a resolved surface, skipping no-op churn.
// RC2 E1: keepCompanion (operator setting, default ON) keeps the full dashboard
// window available alongside the in-game overlay instead of hiding it - the fix
// for the "dashboard disappears in a game" bug. windowActionsWithPolicy layers
// that override on the base surface actions.
function applySurface(surface) {
  if (surface === lastSurface) {
    return;
  }
  lastSurface = surface;
  // S134: the overlay ON/OFF toggle layers over the window policy - the HUD
  // shows only when the surface wants it AND the content is ON; the icon
  // follows the in-game surface in both content states.
  // REL-7: a tray-resident companion stays hidden until Open.
  const actions = tr.applyTrayHide(
    tog.applyContentToggle(
      ov.windowActionsWithPolicy(surface, {
        keepCompanion: overlaySettings.keepCompanion,
      }),
      surface,
      overlayContentOn
    ),
    companionTrayed
  );
  if (mainWindow && !mainWindow.isDestroyed()) {
    if (actions.companion === "show") {
      mainWindow.showInactive();
    } else {
      mainWindow.hide();
    }
  }
  if (actions.overlay === "show") {
    createOverlayWindow();
    // First show is gated: a window just created here has not painted yet
    // (overlayReady false), so its own 'ready-to-show' handler does the first show
    // once laid out - showing here would flash it full-screen pre-layout. A LATER
    // show reuses an already-painted window (overlayReady true) and shows now.
    if (
      overlayWindow &&
      !overlayWindow.isDestroyed() &&
      ov.shouldShowOverlayNow(overlayReady, true)
    ) {
      overlayWindow.showInactive();
    }
  } else if (overlayWindow && !overlayWindow.isDestroyed()) {
    overlayWindow.hide();
  }
  // After the overlay, so a just-shown HUD never ends up above the icon.
  if (actions.toggle === "show") {
    createToggleWindow();
    raiseToggle(); // no-op until its first paint; ready-to-show then shows it.
  } else if (toggleWindow && !toggleWindow.isDestroyed()) {
    endToggleDrag("cancel");
    toggleWindow.hide();
  }
  // RC2 4.3: with both windows up on one monitor, separate them side-by-side.
  if (actions.companion === "show" && actions.overlay === "show") {
    applySingleMonitorLayout();
  }
}

// Re-resolve + apply the surface for the current mode + hidden override.
// inGame defaults to the last poll's live-game presence so the hotkey + pin
// re-apply callers (which pass only the mode) keep the current surface gate.
function refreshSurface(modeKey, inGame = lastInGame) {
  applySurface(ov.resolveSurface(modeKey, surfaceHidden, inGame));
}

// Best-effort /api/state poll. The shell's own dashboard is a self-signed
// localhost/LAN origin, so the poll request alone relaxes TLS for THAT origin
// (the BrowserWindow cert trust is separately scoped by the app handler). Any
// failure leaves the last surface untouched - never throws. Reports the
// outcome via done(ok) exactly once so the loop can back off (Phase 4b).
function pollState(done) {
  let settled = false;
  const finish = (ok) => {
    if (settled) {
      return;
    }
    settled = true;
    if (typeof done === "function") {
      done(ok);
    }
  };
  if (!resolvedOrigin) {
    finish(false);
    return;
  }
  // timeout was 1500ms, but /api/state can take ~2.2s in-game (the
  // minimap_dots ZOI CV stage dominates state-build); at 1500ms every
  // in-game poll timed out -> finish(false) -> lastInGame never updated ->
  // the overlay stayed stuck on the companion surface (2026-07-11).
  // 4000ms clears the ~2.2s build with headroom. Real fix: make
  // minimap_dots not block /api/state so this can go back to 1500.
  originRequest(resolvedOrigin, "/api/state", 4000, (statusCode, data) => {
    if (statusCode !== 200) {
      finish(false);
      return;
    }
    try {
      const parsed = JSON.parse(data);
      lastMode = ov.normMode(parsed.mode_key);
      lastInGame = ov.liveGameFromState(parsed);
      lastUpdateIdle = bu.idleForUpdate(parsed); // PKG-6b F5: stricter than lastInGame.
      refreshSurface(lastMode, lastInGame);
      finish(true);
    } catch (_e) {
      // leave surface as-is on a parse miss; counts as a failure.
      finish(false);
    }
  });
}

// --- PKG-6 (S1): requests to the RC origin, TLS pinned to the install's leaf --
// A GET to <origin><pathname>; done(statusCode, body) exactly once, with
// statusCode 0 on any failure. https with a pin: the mkcert leaf does not chain
// to Node's CA store, so the handshake skips chain validation and the leaf's
// SHA-256 must match <root>/ops/tls/rc.pem before one byte is read. https with
// no pin: NORMAL validation (system store included where Node offers it),
// never a blanket accept. http (the packaged loopback default): plain.
function originRequest(origin, pathname, timeoutMs, done) {
  let settled = false;
  const finish = (code, body) => {
    if (settled) {
      return;
    }
    settled = true;
    done(code, body);
  };
  const mode = lch.pollTlsMode(origin, currentPins(false));
  let url;
  try {
    url = new URL(pathname, origin);
  } catch (_e) {
    finish(0, "");
    return;
  }
  if (mode === "invalid") {
    finish(0, "");
    return;
  }
  const opts = { method: "GET", timeout: timeoutMs };
  if (mode === "pin") {
    opts.rejectUnauthorized = false; // the leaf pin below replaces chain validation.
  } else if (mode === "verify") {
    opts.rejectUnauthorized = true;
    const ca = systemCaList();
    if (ca) {
      opts.ca = ca;
    }
  }
  const mod = mode === "plain" ? http : https;
  let req;
  try {
    req = mod.request(url, opts, (res) => {
      if (mode === "pin") {
        let cert = null;
        try {
          cert = res.socket.getPeerCertificate();
        } catch (_e) {
          cert = null;
        }
        const d = pinTrust(url.href, cert, origin);
        if (!d.trust) {
          console.log("[rc-shell] refused the origin's certificate: " + d.reason);
          res.destroy();
          req.destroy();
          finish(0, "");
          return;
        }
      }
      let data = "";
      let size = 0;
      res.on("data", (d) => {
        size += d.length;
        if (size > lch.MAX_HEALTH_BYTES * 16) {
          req.destroy(); // a runaway answer is not RC.
          finish(0, "");
          return;
        }
        data += d;
      });
      res.on("end", () => finish(res.statusCode || 0, data));
      res.on("error", () => finish(0, ""));
    });
  } catch (_e) {
    finish(0, "");
    return;
  }
  req.on("error", () => finish(0, ""));
  req.on("timeout", () => {
    finish(0, "");
    req.destroy();
  });
  req.on("close", () => finish(0, "")); // backstop: no response at all.
  req.end();
}

// Node's default CA set plus the OS store (where mkcert -install puts its
// root), for "verify" mode. null = let Node use its default set.
function systemCaList() {
  try {
    if (typeof nodeTls.getCACertificates === "function") {
      return nodeTls.getCACertificates("default").concat(nodeTls.getCACertificates("system"));
    }
  } catch (_e) {
    // fall through to Node's default set
  }
  return null;
}

// The install's leaf pin: <root>/ops/tls/rc.pem, the file the dashboard
// serves (dashboard/server.py). Re-read at most once per refresh window, so
// a renewed leaf (tools/regen_rc_cert.ps1 rewrites the same file) is trusted
// without a relaunch. Expiry is deliberately NOT checked: the trust is "this
// install's own leaf", not CA validity (PACKAGING_PLAN S1 renewal decision).
function currentPins(force) {
  const now = Date.now();
  if (force ? lch.refreshDue(pinCache.readAt, now) : pinCache.readAt === null) {
    const pin = tls.pinFromFile(rcRoot.tlsCertPath(backendRoot));
    pinCache.pins = pin ? [pin] : [];
    pinCache.readAt = now;
  }
  return pinCache.pins;
}

// The trust decision for a certificate presented by `url` (S1): pinned leaf
// only; a miss re-reads the pin once (renewal) before it refuses.
function pinTrust(url, cert, origin) {
  const o = typeof origin === "string" && origin ? origin : resolvedOrigin;
  let d = tls.pinDecision({ url, origin: o, cert, pins: currentPins(false) });
  if (!d.trust && (d.reason === "pin-mismatch" || d.reason === "no-pin")) {
    d = tls.pinDecision({ url, origin: o, cert, pins: currentPins(true) });
  }
  return d;
}

// The per-install dashboard token (ops/runtime/dash_token.txt, written by the
// host's first-run provisioning); null until it exists. Re-read at most once
// per refresh window while missing.
function currentDashToken() {
  const now = Date.now();
  if (tokenCache.token === null && lch.refreshDue(tokenCache.readAt, now)) {
    tokenCache.readAt = now;
    const p = lch.dashTokenPath(stateRoot); // WA9 C47: first-run writes it under the state root.
    if (p) {
      try {
        tokenCache.token = lch.readToken(fs.readFileSync(p, "utf8"));
      } catch (_e) {
        tokenCache.token = null;
      }
    }
  }
  // REL-3 (s185 C43): the shell's own secret once this shell launched the host.
  return lch.pickDashToken({ shellToken, hostLaunched: hostChild !== null || hostPid !== null, fileToken: tokenCache.token });
}

// REL-3 (s185 C43): load (or mint) the shell secret, stored only as
// safeStorage (DPAPI) ciphertext in userData; ephemeral when safeStorage
// cannot encrypt. Logs the source only, never the value.
function loadShellSecret() {
  try {
    const r = secret.loadOrCreateShellToken({ safeStorage: require("electron").safeStorage, userDataDir: app.getPath("userData") });
    shellToken = r.token;
    console.log("[rc-shell] shell secret: " + r.source + (r.persisted ? "" : " (" + r.reason + ")"));
  } catch (_e) {
    shellToken = null;
    console.log("[rc-shell] shell secret unavailable");
  }
}

// PKG-6 (3.6, V3): attach X-RC-Token to the shell windows' requests for the
// RC origin only, so the control endpoints accept the shell once a profile
// turns dash_token_gate on. SF1: every other origin's request has the header
// STRIPPED - a redirect off the RC origin re-enters this hook still carrying
// the first hop's token. Registered with NO URL filter so the strip runs on
// every hop, and an error strips rather than forwards.
function installTokenHeader() {
  session.defaultSession.webRequest.onBeforeSendHeaders((details, callback) => {
    let headers;
    try {
      headers = lch.withTokenHeader(details.requestHeaders, details.url, resolvedOrigin, currentDashToken()).headers;
    } catch (_e) {
      headers = lch.stripTokenHeader(details.requestHeaders);
    }
    callback({ requestHeaders: headers });
  });
}

// Chained-setTimeout poll loop: each completed poll schedules the next at
// ov.nextPollDelay - base cadence while the backend answers, exponential
// backoff (capped 15s) while it is offline, snapping back on first success.
function schedulePoll(delayMs) {
  if (pollTimer) {
    clearTimeout(pollTimer);
  }
  pollTimer = setTimeout(runPoll, delayMs);
}

function runPoll() {
  pollState((ok) => {
    pollFailures = ok ? 0 : pollFailures + 1;
    pollFresh = ok; // the relaunch gate trusts lastInGame only off a fresh answer.
    maybeRelaunchForUpdate();
    updatePrompt.setGate({ stateFresh: pollFresh, idle: lastUpdateIdle, inGame: lastInGame }); // REL-4
    applyOwedRestarts(); // PKG-6b: owed backend restarts, only when idle.
    schedulePoll(ov.nextPollDelay(pollFailures, ov.OVERLAY_DEFAULTS.pollMs));
  });
}

function startPoll() {
  if (pollTimer) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  pollFailures = 0;
  runPoll();
}

// --- ACTIVE toggle (shared by the Electron fallback hotkey + the Win32 signal)
// Flip the overlay between PASSIVE (click-through HUD) and ACTIVE (interactive +
// body-draggable). Module-level so the Win32-listener file signal can call it.
function doToggleActive() {
  overlayClickThrough = !overlayClickThrough;
  applyClickThrough();
  scheduleActiveRevert(); // ACTIVE arms the 20s revert; PASSIVE cancels it.
}

// Win32 listener -> overlay ACTIVE-toggle signal. tools/hotkey_listener.py owns
// Ctrl+Shift+A (the ONLY path that delivers while League holds foreground focus,
// proven 2026-06-27) and writes an epoch timestamp here on each press. We poll
// it (fs.watch is unreliable across the atomic tmp+replace on Windows) and flip
// ACTIVE when the value advances. Seeded at boot so a pre-existing file does not
// toggle on launch.
//
// PKG-6 (M3): the three signal files live under the RESOLVED backend root's
// ops/runtime (rc_root.SIGNAL_FILES: overlay_active_toggle.txt,
// overlay_panel_cycle.txt, overlay_visible_toggle.txt), never relative to
// this file - in a packaged build __dirname is inside resources/app.asar, so
// the old __dirname-relative path pointed nowhere and the hotkeys went dead.
// No root = the watches stay off (logged once), never a guessed path.
function signalFiles() {
  return rcRoot.signalPaths(stateRoot); // WA9 C47: the listener writes under the state root.
}
function _readSignal(file) {
  if (!file) {
    return 0;
  }
  try {
    const v = parseFloat(fs.readFileSync(file, "utf8").trim());
    return Number.isFinite(v) ? v : 0;
  } catch (_e) {
    return 0; // absent / unreadable -> treat as no signal
  }
}
// One poll-on-advance watch: seeded with the current value (a stale file never
// fires on launch), then onAdvance() each time the stamp grows.
function watchSignal(key, onAdvance) {
  const files = signalFiles();
  if (!files) {
    console.log("[rc-shell] hotkey signal watch off (" + key + "): no backend root");
    return;
  }
  const file = files[key];
  let lastSeen = _readSignal(file);
  signalTimers.push(
    setInterval(() => {
      const v = _readSignal(file);
      if (v > lastSeen) {
        lastSeen = v;
        onAdvance();
      }
    }, 200)
  );
}
function startActiveToggleWatch() {
  watchSignal("activeToggle", doToggleActive);
}

// Win32 listener -> overlay panel-cycle signal. tools/hotkey_listener.py owns
// Ctrl+Shift+B (delivers while League holds foreground focus, where the Electron
// Alt+Shift+C globalShortcut below does NOT - same constraint as Ctrl+Shift+A;
// B not C because Ctrl+Shift+C is commonly bound by other apps - Discord /
// Overlay Platform M / DevTools)
// and stamps an epoch here on each press. Same poll-on-advance contract as the
// ACTIVE-toggle watch above; reloads the overlay at the next panel set coach ->
// build -> threat. The sets stopped gating widgets on 2026-06-28, so the reload
// changes no widget; every panel is reachable from the launcher menu.
function startPanelCycleWatch() {
  watchSignal("panelCycle", () => {
    applyPanelSet(ov.cyclePanelSet(panelSet));
    scheduleActiveRevert();
  });
}

// Win32 listener -> overlay content ON/OFF signal (S134, the keyboard twin of
// the toggle icon). tools/hotkey_listener.py owns Ctrl+Shift+O and stamps an
// epoch here on each press; same poll-on-advance contract as the two watches
// above. Gated to the in-game surface (tog.acceptsToggleInput): the listener
// observes the chord system-wide, and out of a game Ctrl+Shift+O belongs to
// whatever app has focus (VS Code / Chrome bind it) - acting on it there would
// silently flip the persisted choice and start the next match with the HUD off.
function startVisibleToggleWatch() {
  watchSignal("visibleToggle", () => {
    if (tog.acceptsToggleInput(currentSurface())) {
      toggleOverlayContent();
    }
  });
}

// Global hotkeys (Electron globalShortcut). Toggle hides the active surface;
// Cycle rotates the overlay panel set; Reset restores the default layout. The
// ACTIVE toggle (Ctrl+Shift+A) is intentionally NOT registered here: Electron
// globalShortcut does not deliver while League holds foreground focus (proven
// 2026-06-27 - it fired only when alt-tabbed), so the Win32 listener owns
// Ctrl+Shift+A and signals via startActiveToggleWatch. Alt+Shift+A stays on
// Electron as an out-of-game ACTIVE fallback. Every press re-arms the revert.
function registerHotkeys() {
  // Register each accelerator with its own try/catch so one busy combo cannot
  // abort the rest; warn (not throw) on a failed/owned accelerator.
  const reg = (accel, handler) => {
    let ok = false;
    let err = "";
    try {
      ok = globalShortcut.register(accel, handler);
    } catch (e) {
      err = e && e.message ? e.message : String(e);
    }
    if (!ok) {
      console.warn(
        "[rc-shell] hotkey register FAILED accel=" + accel +
          (err ? " error=" + err : " (busy / owned by another app)")
      );
    }
    return ok;
  };
  reg(ov.OVERLAY_DEFAULTS.hotkeyToggle, () => {
    surfaceHidden = !surfaceHidden;
    lastSurface = null; // force a re-apply
    refreshSurface(lastMode);
    scheduleActiveRevert();
  });
  // Alt+Shift+A: out-of-game ACTIVE fallback only (Electron). The in-game path
  // is the Win32 listener's Ctrl+Shift+A -> startActiveToggleWatch.
  if (ov.OVERLAY_DEFAULTS.hotkeyActiveAlt) {
    reg(ov.OVERLAY_DEFAULTS.hotkeyActiveAlt, doToggleActive);
  }
  reg(ov.OVERLAY_DEFAULTS.hotkeyCycle, () => {
    applyPanelSet(ov.cyclePanelSet(panelSet));
    scheduleActiveRevert();
  });
  reg(ov.OVERLAY_DEFAULTS.hotkeyReset, () => {
    resetOverlayLayout();
    scheduleActiveRevert();
  });
}

// Scoped certificate trust: trust ONLY the install's own leaf on the RC origin.
// Every other host / certificate falls through to normal cert validation. This
// is the spec's hard requirement (section 3.4): never globally disable cert
// errors. PKG-6 (S1): it used to trust ANY certificate presented for the origin
// host; now the certificate's SHA-256 must equal <root>/ops/tls/rc.pem's.
app.on("certificate-error", (event, _webContents, url, _error, cert, callback) => {
  const d = pinTrust(url, cert, resolvedOrigin);
  if (d.trust) {
    event.preventDefault();
    callback(true); // the pinned RC leaf
  } else {
    callback(false); // everything else: normal cert rules
  }
});

// --- PKG-6: the launcher -----------------------------------------------------

// The backend root (./rc_root): --rc-root, RC_ROOT, the packaged
// resources/backend, or (checkout launch only) this checkout. Rejections are
// logged as {source, reason} - never a path.
function resolveBackend() {
  const r = rcRoot.resolveRcRoot({
    argv: process.argv,
    env: process.env,
    isPackaged: app.isPackaged,
    bundledRoot: lch.bundledBackendDir(process.resourcesPath),
    devDir: __dirname,
  });
  backendRoot = r.root;
  if (r.rejected.length) {
    console.log("[rc-shell] backend root candidates refused: " + JSON.stringify(r.rejected));
  }
  console.log("[rc-shell] backend root: " + (r.root ? "found (" + r.source + ")" : "none"));
  const prof = lch.resolveProfile({ argv: process.argv, env: process.env, isPackaged: app.isPackaged });
  const s = lch.stateRootFor({
    profile: prof.profile,
    isPackaged: app.isPackaged,
    env: process.env,
    userDataDir: app.getPath("userData"),
    root: backendRoot,
  });
  stateRoot = backendRoot ? s.root : null;
  stateRelocated = !!stateRoot && s.relocated;
  console.log("[rc-shell] state root: " + (stateRoot ? s.source : "none")); // source only, never a path.
}

// S6: productName moved userData from <appData>/rc-shell to
// <appData>/<productName>; copy the old state file across once (exclusive
// copy - never overwrites) so window, overlay and widget layout survive.
function migrateUserData() {
  let m;
  try {
    m = lch.userDataMigration({
      userDataDir: app.getPath("userData"),
      appDataDir: app.getPath("appData"),
    });
  } catch (_e) {
    return;
  }
  if (!m.migrate) {
    return;
  }
  try {
    fs.mkdirSync(path.dirname(m.to), { recursive: true });
    fs.copyFileSync(m.from, m.to, fs.constants.COPYFILE_EXCL);
    console.log("[rc-shell] migrated the shell state file to the productName folder");
  } catch (e) {
    console.log("[rc-shell] state migration skipped: " + (e && e.code ? e.code : "error"));
  }
}

// s185 C38 (ADR-021 D7): productName "Amberstone Shell" -> "Amberstone" moved
// userData again. Copy the old folder's missing files across once, BEFORE the
// single-instance lock (it writes into userData) and before any state read.
// The old folder is never deleted.
function migrateProductRename() {
  let m;
  try {
    m = lch.productRenameMigration({
      userDataDir: app.getPath("userData"),
      appDataDir: app.getPath("appData"),
    });
  } catch (_e) {
    return;
  }
  if (!m.migrate) {
    return;
  }
  const r = lch.copyTreeMissing(m.from, m.to, fs);
  console.log("[rc-shell] product-rename migration: copied " + r.copied + ", skipped " + r.skipped + ", failed " + r.failed);
}

// RM-2181 (s186): the default-session hooks (permission deny-by-default and the
// X-RC-Token header) go in lazily, once, before the first window. The first
// touch of session.defaultSession starts a renderer process even with no
// window (measured on Electron 45: an empty app 3 processes / 169 MB working
// set, the same app touching defaultSession 4 / 233 MB; a non-default
// partition such as electron-updater's does not), so a DORMANT start - tray +
// watcher only - must never touch it. Every window creator and
// activateServices call this first.
let sessionReady = false;
function ensureSessionSetup() {
  if (sessionReady) {
    return;
  }
  sessionReady = true;
  installSessionHardening();
  installTokenHeader();
}

// REL-3 (ADR-021 D4): deny every permission request / check but the
// allow-listed one for the loopback RC origin (./hardening).
function installSessionHardening() {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((_wc, permission, callback, details) => {
    const url = details && typeof details.requestingUrl === "string" ? details.requestingUrl : "";
    callback(hd.permissionAllowed(permission, url, resolvedOrigin));
  });
  ses.setPermissionCheckHandler((_wc, permission, requestingOrigin) => {
    return hd.permissionAllowed(permission, typeof requestingOrigin === "string" ? requestingOrigin : "", resolvedOrigin);
  });
}

// Spawn the PKG-1 service host: ONE windowless child that owns every RC
// service in a job object. stdin is its quit channel; stdout / stderr are
// ignored (the host logs to ops/runtime/logs/service_host.log). The plan
// (./launcher hostLaunchPlan) decides; a disabled plan leaves the shell
// exactly as it was before PKG-6.
function startServiceHost() {
  const plan = lch.hostLaunchPlan({
    root: backendRoot,
    argv: process.argv,
    env: process.env,
    isPackaged: app.isPackaged,
    parentPid: process.pid,
  });
  if (Array.isArray(plan.rejected) && plan.rejected.length) {
    // A45b: {source, reason} only (e.g. embedded / no-stamp), never a path.
    console.log("[rc-shell] interpreter candidates refused: " + JSON.stringify(plan.rejected));
  }
  if (!plan.enabled) {
    console.log("[rc-shell] service host not started: " + plan.reason);
    return;
  }
  hostEnabled = true;
  hostLaunchedAt = Date.now();
  let child;
  try {
    child = spawn(plan.command, plan.args, {
      cwd: plan.cwd,
      // REL-3 C43: the secret in env, never argv. WA9 C47: the state root too.
      env: lch.hostEnvironment(process.env, shellToken, stateRelocated ? stateRoot : null),
      windowsHide: true, // libuv adds CREATE_NO_WINDOW: no console flash.
      stdio: ["pipe", "ignore", "ignore"],
    });
  } catch (e) {
    hostExitCode = -1;
    console.log("[rc-shell] service host spawn failed: " + (e && e.code ? e.code : "error"));
    return;
  }
  hostChild = child;
  hostPid = Number.isInteger(child.pid) ? child.pid : null;
  hostPython = plan.command; // PKG-6b: the update cycle runs on the same interpreter.
  console.log("[rc-shell] service host started (profile " + plan.profile + ", python " + plan.pythonSource + ")");
  if (child.stdin) {
    child.stdin.on("error", () => {}); // EPIPE once the host is gone.
  }
  child.on("error", (e) => {
    console.log("[rc-shell] service host error: " + (e && e.code ? e.code : "error"));
    if (hostChild === child && child.exitCode === null && !child.pid) {
      hostChild = null;
      hostExitCode = -1;
    }
  });
  child.on("exit", (code) => {
    if (hostChild === child) {
      hostChild = null;
    }
    hostExitCode = Number.isInteger(code) ? code : -1;
    console.log("[rc-shell] service host exited: " + hostExitCode);
  });
}

// Stop the host: the documented "stop" line (it writes the supervisor's
// shutdown request, stops the agents by owned handle, then ends its job),
// a bounded wait, then end the host process itself - its job object then
// takes every service with it (KILL_ON_JOB_CLOSE). One stop in flight.
function stopServiceHost(reason) {
  if (hostStopPromise) {
    return hostStopPromise;
  }
  const child = hostChild;
  if (!child) {
    hostStopped = true;
    return Promise.resolve();
  }
  hostStopPromise = new Promise((resolve) => {
    let done = false;
    let timer = null;
    const finish = () => {
      if (done) {
        return;
      }
      done = true;
      if (timer) {
        clearInterval(timer);
      }
      hostStopped = true;
      resolve();
    };
    child.once("exit", finish);
    const begun = Date.now();
    // R6: re-evaluated every second - a deploy that starts during the grace
    // stretches it to bu.DEPLOY_STOP_GRACE_MS (never mid-deploy, never forever).
    timer = setInterval(() => {
      if (!bu.stopGraceExpired({ elapsedMs: Date.now() - begun, baseMs: lch.HOST_STOP_GRACE_MS,
        deployInFlight: deployIsInFlight() })) {
        return;
      }
      clearInterval(timer);
      timer = null;
      console.log("[rc-shell] service host did not stop in time; ending it");
      try {
        child.kill();
      } catch (_e) {
        // already gone
      }
      setTimeout(finish, 2000); // never hold the quit forever.
    }, 1000);
    try {
      child.stdin.write("stop\n");
      child.stdin.end();
    } catch (_e) {
      // a closed pipe is EOF to the host: it stops either way.
    }
    console.log("[rc-shell] stopping the service host (" + reason + ")");
  });
  return hostStopPromise;
}

// The starting view: a small, FRAMED local window (native close button, no
// preload bridge, strict CSP) shown while the services come up. Closing it
// sends the app to the tray (REL-7); without a tray it quits (and stops the
// host).
let startingWindow = null;
function createStartingWindow() {
  if (startingWindow && !startingWindow.isDestroyed()) {
    return startingWindow;
  }
  ensureSessionSetup(); // RM-2181: the session hooks before any window.
  startingWindow = new BrowserWindow({
    width: 560,
    // RM-2165: 380 -> 460 for the Riot disclaimer under the note (measured,
    // headless Chromium at the ~544x341 content box of the 380 frame: five
    // service rows plus the error detail ran to 401px; 460 leaves ~421).
    height: 460,
    show: false,
    resizable: false,
    minimizable: true,
    maximizable: false,
    backgroundColor: "#0b0e14",
    title: "Amberstone",
    icon: appIconPath(), // REL-2
    autoHideMenuBar: true,
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      devTools: lockdown.allowDevTools, // REL-3
    },
  });
  startingWindow.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  startingWindow.webContents.on("will-navigate", (e) => e.preventDefault());
  startingWindow.webContents.once("did-finish-load", () => qaMark("window"));
  startingWindow.loadFile(path.join(__dirname, "starting.html"));
  // REL-7: its close (X) also goes to the tray (the services keep starting);
  // the companion then comes up unseen, and Open shows it.
  startingWindow.on("close", (event) => {
    if (tr.closeDecision({ quitting: shellQuitting, closeToTray: lifecycle.closeToTray, trayAlive: !!tray }) === "hide") {
      event.preventDefault();
      companionTrayed = true;
      startingWindow.hide();
    }
  });
  startingWindow.on("closed", () => {
    startingWindow = null;
  });
  return startingWindow;
}

function renderStartingView(model) {
  if (!startingWindow || startingWindow.isDestroyed()) {
    return;
  }
  // The model is plain ASCII data (./launcher startingModel); JSON is a valid
  // JS literal, and the page renders it with textContent only.
  startingWindow.webContents
    .executeJavaScript("window.__rcStarting && window.__rcStarting(" + JSON.stringify(model) + ")", true)
    .catch(() => {});
  if (model.view === "error" && !startingWindow.isVisible()) {
    startingWindow.show(); // an error is shown at once, not after the delay.
  }
}

// GET <origin>/api/health -> done(ok). Same pinned request as the poll.
function probeHealth(origin, done) {
  originRequest(origin, "/api/health", lch.HEALTH_TIMEOUT_MS, (code, body) => {
    done(lch.healthOk(code, body));
  });
}

// One boot-watch pass: read the host's status file, re-resolve the origin
// with the origin the host reports it serves (validated, never trusted), ask
// /api/health, and either enter the app or refresh the starting view.
function bootTick() {
  bootTimer = null;
  if (appViewLoaded) {
    return;
  }
  const status = svc.readStatus(rcRoot.runtimeFile(stateRoot, svc.STATUS_FILE_NAME));
  const served = status.ok && !status.stale && status.origin ? status.origin : undefined;
  const cfg = resolveShellConfig(served);
  probeHealth(cfg.origin, (ok) => {
    if (appViewLoaded) {
      return;
    }
    const view = lch.bootView({
      view: svc.shellView({
        status,
        healthOk: ok,
        sinceLaunchMs: Date.now() - hostLaunchedAt,
        hostPid: lch.statusHostPid({ hostPid, hostExitCode }),
      }),
      hostEnabled,
      hostRunning: !!hostChild,
      hostExitCode,
    });
    if (view.view === "app") {
      enterAppView(cfg);
      return;
    }
    renderStartingView(lch.startingModel(view, status));
    bootTimer = setTimeout(bootTick, lch.BOOT_TICK_MS);
  });
}

function startBootWatch() {
  createStartingWindow();
  // Show only if the start takes a while: a healthy attach-mode launch (the
  // pre-cutover scheduled tasks already run RC) never flashes it.
  bootShowTimer = setTimeout(() => {
    bootShowTimer = null;
    // REL-7: a --hidden start (login item) stays in the tray; an error
    // still surfaces (renderStartingView shows it).
    if (!startHidden && !appViewLoaded && startingWindow && !startingWindow.isDestroyed()) {
      startingWindow.show();
    }
  }, lch.STARTING_SHOW_DELAY_MS);
  bootTick();
}

// /api/health answered: the companion takes over on the origin health answered
// on, the poll starts, and the starting window goes (after the companion
// exists, so closing it never counts as "all windows closed").
function enterAppView(cfg) {
  if (bootTimer) {
    clearTimeout(bootTimer);
    bootTimer = null;
  }
  if (bootShowTimer) {
    clearTimeout(bootShowTimer);
    bootShowTimer = null;
  }
  console.log("[rc-shell] app view: /api/health answered (origin from " + cfg.originSource + ")");
  qaMark("services"); // REL-8: the services are up.
  createWindow(cfg);
  applyCompanionAlwaysOnTop();
  startPoll();
  if (startingWindow && !startingWindow.isDestroyed()) {
    const wasVisible = startingWindow.isVisible();
    startingWindow.destroy();
    if (wasVisible && mainWindow && !mainWindow.isDestroyed()) {
      mainWindow.showInactive(); // the operator was watching: hand over visibly.
    }
  }
}

// PKG-6: a downloaded shell update relaunches only when the operator armed it
// and the last fresh /api/state said no game is live; the host stops first,
// then the installer runs (it would otherwise race the running services).
let relaunchStarted = false;
function maybeRelaunchForUpdate() {
  const d = lch.relaunchDecision({
    pending: pendingShellUpdate,
    armed: relaunchArmed,
    inGame: lastInGame,
    stateFresh: pollFresh,
  });
  if (!d.relaunch || relaunchStarted || !autoUpdater) {
    return;
  }
  relaunchStarted = true;
  console.log("[rc-shell] relaunching to install shell update " + pendingShellUpdate);
  stopServiceHost("shell update").then(() => {
    try {
      autoUpdater.quitAndInstall(true, true);
    } catch (_e) {
      app.quit(); // the update still installs on this quit (autoInstallOnAppQuit).
    }
  });
}

// --- PKG-6b: backend updates (docs/PACKAGING_PLAN.md 3.4, WA11) --------------
// The shell runs the backend's update cycle (ops/launcher/update_cycle.py:
// check / stage / apply / finish / verify / recover) as ONE windowless child
// and owes the restarts it names: services to the host's stdin channel, a
// host respawn for launcher / dependency changes. Every decision is in
// ./backend_update (pure). A NEW update and every restart wait for an idle
// /api/state (bu.idleForUpdate: lobby or no LCU phase, no live game); the
// `resume` child - finishing, verifying, recovering what an earlier cycle
// left - needs no /api/state at all, so a backend that crash-loops after an
// update still gets rolled back (fix round F1).

// The host OWNS the services (not attach / blocked): its fresh status says so.
function hostOwnsServices() {
  if (!hostChild || !stateRoot) {
    return false;
  }
  const status = svc.readStatus(rcRoot.runtimeFile(stateRoot, svc.STATUS_FILE_NAME));
  return status.ok && !status.stale && status.mode === "owned" && status.hostPid === hostPid;
}

function readTextOrNull(file) {
  try {
    return fs.readFileSync(file, "utf8");
  } catch (_e) {
    return null;
  }
}

// What an earlier cycle left (update_cycle.json + the updater's state).
function readBackendRecords() {
  if (!backendRoot) {
    return bu.recordsFrom(null, null);
  }
  // RM-2175: the cycle record sits under the state root the cycle was handed.
  const files = bu.recordPaths(backendRoot, stateRelocated ? stateRoot : null);
  return bu.recordsFrom(readTextOrNull(files.cycle), readTextOrNull(files.updater));
}

// F2: a deploy worker is running right now (deploy_requests/*.deploying).
function deployIsInFlight() {
  if (!backendRoot) {
    return false;
  }
  try {
    return bu.deployInFlight(fs.readdirSync(path.join(backendRoot, "ops", "runtime", "deploy_requests")));
  } catch (_e) {
    return false;
  }
}

function setupBackendUpdates() {
  const gate = bu.cyclesEnabled({ isPackaged: app.isPackaged, env: process.env });
  if (!gate.enabled || !hostEnabled) {
    console.log("[rc-shell] backend updates off: " + (gate.enabled ? "no service host" : gate.reason));
    return;
  }
  backendResumeTimer = setTimeout(() => {
    backendResumeTimer = null;
    maybeResumeBackend();
  }, bu.RESUME_DELAY_MS);
  backendInitialTimer = setTimeout(() => {
    backendInitialTimer = null;
    maybeRunBackendCycle(false);
  }, bu.CHECK_DEFAULTS.initialDelayMs);
  // Every minute: resume what is recorded, else maybe start a new cycle
  // (bu.cycleDue enforces the interval).
  backendGateTimer = setInterval(() => {
    maybeResumeBackend();
    maybeRunBackendCycle(false);
  }, 60000);
}

function maybeResumeBackend() {
  if (shellQuitting) {
    return;
  }
  const d = bu.resumeDue({
    records: readBackendRecords(),
    lastResumeMs: backendLastResumeMs,
    nowMs: Date.now(),
    inFlight: !!backendCycleChild || hostRespawning,
    idle: lastUpdateIdle && pollFresh, // B4: a sent (deferred) check retries only when idle
    stateFresh: pollFresh, // PKG-6c: an unanswered /api/state lets the cycle decide
  });
  if (d.run) {
    runBackendResume(d.restartsSent);
  }
}

// B3: a League / TFT game process running? (the updater's process check,
// before a host respawn; cb(true | false), true on any failure).
// RM-2181 sibling: no console host (./quiet_exec), same as the watcher.
// execNoConsole reports a spawn throw through cb, never throws.
function checkGameProcess(cb) {
  qx.execNoConsole(spawn, "tasklist", ["/FO", "CSV", "/NH"], {
    timeout: 15000,
    maxBuffer: 4 * 1024 * 1024,
  }, (err, stdout) => {
    cb(err ? true : bu.gameInTasklist(stdout).running);
  });
}

function maybeRunBackendCycle(manual) {
  if (manual) {
    backendManualPending = true;
  }
  if (shellQuitting) {
    return;
  }
  const d = bu.cycleDue({
    nowMs: Date.now(),
    lastRunMs: backendLastRunMs,
    intervalMs: bu.CHECK_DEFAULTS.intervalMs,
    manual: backendManualPending,
    inFlight: !!backendCycleChild || hostRespawning,
    inGame: !lastUpdateIdle, // F5: champ select / loading / post-game are busy too
    stateFresh: pollFresh,
  });
  if (!d.run) {
    if (manual) {
      console.log("[rc-shell] backend update check waits: " + d.reason);
    }
    return;
  }
  backendManualPending = false;
  runBackendCycle();
}

function backendPlan(mode, restartsSent) {
  return bu.cyclePlan({
    mode,
    restartsSent,
    root: backendRoot,
    stateRoot: stateRelocated ? stateRoot : null, // WA9 (s185 C49): host status, host_stops, deploy key.
    python: hostPython,
    hostOwned: hostOwnsServices(),
    channel: updateChannel,
    pin: backendPin, // REL-4 (ADR-021 D3): the manifest sha256 this build carries.
    shellVersion: app.getVersion(),
    parentPid: process.pid,
    env: process.env,
    isPackaged: app.isPackaged,
    probe: (p) => {
      try {
        return fs.statSync(p).isFile() ? "file" : null;
      } catch (_e) {
        return null;
      }
    },
  });
}

function runBackendCycle() {
  const plan = backendPlan("run", false);
  const startedMs = Date.now();
  backendLastRunMs = startedMs;
  if (!plan.enabled) {
    console.log("[rc-shell] backend update skipped: " + plan.reason);
    return;
  }
  runBackendChild(plan, (result) => {
    backendLastRunMs = bu.lastRunAfter(result, startedMs, bu.CHECK_DEFAULTS.intervalMs);
  });
}

// REL-4: the operator's backend rollback (update_cycle.py `rollback`). The
// shell's gate first (fresh + idle + no cycle in flight); the cycle holds it
// again while a game is live and marks the undone version bad. Its result
// owes restarts like an applied update (bu.ACTION_STATUSES).
function rollbackBackend() {
  const d = bu.rollbackDue({
    idle: lastUpdateIdle && pollFresh,
    stateFresh: pollFresh,
    inFlight: !!backendCycleChild || hostRespawning,
  });
  if (!d.run || shellQuitting) {
    console.log("[rc-shell] backend rollback waits: " + (shellQuitting ? "quitting" : d.reason));
    return;
  }
  const plan = backendPlan("rollback", false);
  if (!plan.enabled) {
    console.log("[rc-shell] backend rollback skipped: " + plan.reason);
    return;
  }
  runBackendChild(plan, null);
}

function runBackendResume(restartsSent) {
  if (backendCycleChild) {
    // B5: never dropped - run once the current child ends (a sent check wins).
    backendResumeQueued = bu.queueResume(backendResumeQueued, !!restartsSent);
    return;
  }
  const plan = backendPlan("resume", restartsSent);
  backendLastResumeMs = Date.now();
  if (!plan.enabled) {
    console.log("[rc-shell] backend resume skipped: " + plan.reason);
    return;
  }
  runBackendChild(plan, null);
}

// One cycle child at a time. No execFile timeout (F6): a watchdog kills a
// child only past bu.CYCLE_TIMEOUT_MS and never while its own phase says
// deploying / recovering (bu.watchdogDecision).
function runBackendChild(plan, onResult) {
  if (backendCycleChild) {
    return;
  }
  const startedMs = Date.now();
  let child = null;
  let watchdog = null;
  try {
    child = execFile(
      plan.command,
      plan.args,
      {
        cwd: plan.cwd,
        windowsHide: true, // libuv adds CREATE_NO_WINDOW: no console flash.
        maxBuffer: bu.MAX_OUTPUT_BYTES,
        encoding: "utf8",
      },
      (err, stdout) => {
        if (watchdog) {
          clearInterval(watchdog);
          watchdog = null;
        }
        if (backendCycleChild === child) {
          backendCycleChild = null;
        }
        const code = err ? (Number.isInteger(err.code) ? err.code : -1) : 0;
        const result = bu.parseCycleOutput(stdout, code);
        if (onResult) {
          onResult(result);
        }
        console.log("[rc-shell] " + bu.logLine(result) + " (" + plan.mode + ")");
        // Owed restarts, R3 deferral and the notice advance in the controller.
        if (backendCtl.onResult(result, Date.now()).noticeChanged) {
          buildMenu();
        }
        if (result.actions.relaunchShell) {
          console.log("[rc-shell] the backend update named shell code: it installs through the shell updater");
        }
        applyOwedRestarts();
        const q = bu.takeQueued(backendResumeQueued, !!backendCycleChild || shellQuitting);
        backendResumeQueued = q.queued;
        if (q.run) {
          runBackendResume(q.restartsSent); // B5: the resume asked for while this ran
        }
      }
    );
  } catch (e) {
    console.log("[rc-shell] backend update spawn failed: " + (e && e.code ? e.code : "error"));
    return;
  }
  backendCycleChild = child;
  watchdog = setInterval(() => {
    const decision = bu.watchdogDecision({
      elapsedMs: Date.now() - startedMs,
      phase: readBackendRecords().phase,
    });
    if (decision === "kill" && backendCycleChild === child) {
      console.log("[rc-shell] backend update cycle overran its bound; ending it");
      try {
        child.kill();
      } catch (_e) {
        // already gone
      }
    }
  }, 60000);
  console.log("[rc-shell] backend " + plan.mode + " started (source " + plan.sourceOrigin + ")");
}

// Owed restarts: the named services through the host's stdin channel, or a
// host respawn - only when the last fresh /api/state was idle (F5); then the
// restarts are health-checked by `resume --restarts-sent` (F3), which
// recovers when one does not come back.
function applyOwedRestarts() {
  const d = backendCtl.decide({
    lastUpdateIdle,
    pollFresh,
    hostRunning: !!hostChild,
    hostEnabled,
    blocked: hostRespawning || shellQuitting || backendRespawnCheck,
    nowMs: Date.now(),
  }); // R3: no spawn while a deferral backs off
  if (d.act === "start-host") {
    // B1: the host is already down (a respawn that failed, then a recover put
    // the old code back): start it - nothing runs to interrupt - and check it.
    backendCtl.takeOwed();
    hostStopPromise = null;
    hostStopped = false;
    hostExitCode = null;
    startServiceHost();
    setTimeout(() => runBackendResume(true), 5000);
  } else if (d.act === "restart-services") {
    const names = backendCtl.takeOwed().hostServices;
    const line = bu.restartCommandLine(names, "shell-" + Date.now());
    if (line && hostChild && hostChild.stdin && !hostChild.stdin.destroyed) {
      try {
        hostChild.stdin.write(line);
        console.log("[rc-shell] asked the service host to restart: " + names.join(", "));
      } catch (_e) {
        // EPIPE: the host is gone; every service restarts with the next host.
      }
    }
    setTimeout(() => runBackendResume(true), 5000); // health-check them (F3)
  } else if (d.act === "respawn-host") {
    // B3: /api/state said idle; the process list must agree before the host
    // (and every service with it) goes down.
    backendRespawnCheck = true;
    checkGameProcess((running) => {
      backendRespawnCheck = false;
      if (running || shellQuitting) {
        console.log("[rc-shell] host respawn waits: a game process is running");
        // R3: the gates disagree - back off instead of a tasklist per poll.
        backendCtl.deferHost(Date.now());
        return; // still owed
      }
      backendCtl.takeOwed();
      respawnServiceHost("backend update", () => runBackendResume(true));
    });
  }
}

// Stop the host (its job takes every service), then spawn it again on the
// updated code. Never during a quit. `then` runs once the new host started.
function respawnServiceHost(reason, then) {
  if (hostRespawning || shellQuitting || !hostChild) {
    return;
  }
  hostRespawning = true;
  console.log("[rc-shell] respawning the service host (" + reason + ")");
  stopServiceHost(reason).then(() => {
    hostRespawning = false;
    if (shellQuitting) {
      return; // the quit owns the stop now
    }
    hostStopPromise = null;
    hostStopped = false;
    hostExitCode = null;
    startServiceHost();
    if (then) {
      setTimeout(then, 5000);
    }
  });
}

// On quit: no new cycle. A running cycle is NOT killed (every write it makes
// is atomic and resumable, a kill could split one); it watches this pid
// (--parent-pid) and stops at its next wait as "interrupted".
function stopBackendCycles() {
  if (backendInitialTimer) {
    clearTimeout(backendInitialTimer);
    backendInitialTimer = null;
  }
  if (backendResumeTimer) {
    clearTimeout(backendResumeTimer);
    backendResumeTimer = null;
  }
  if (backendGateTimer) {
    clearInterval(backendGateTimer);
    backendGateTimer = null;
  }
  backendCycleChild = null;
}

// REL-3 (ADR-021 D4, s185 C38): the run's lockdown policy, computed once
// before anything else runs. A packaged exe quits on a remote-debugging or
// inspect switch before it takes the lock or touches userData.
const lockdown = hd.lockdownPolicy({
  isPackaged: app.isPackaged,
  profile: lch.resolveProfile({ argv: process.argv, env: process.env, isPackaged: app.isPackaged }).profile,
});
const debugHits = hd.DEBUG_SWITCHES.filter((s) => app.commandLine.hasSwitch(s));
const debugRefused = hd.debugRefusal(lockdown, process.argv, debugHits).refuse;
if (debugRefused) {
  console.log("[rc-shell] refused: a debug switch on a packaged run");
  app.exit(1);
} else {
  migrateProductRename(); // s185 C38: before the lock (it writes into userData).
}
app.on("web-contents-created", (_event, contents) => {
  // REL-3: no <webview>, and no window.open that a window's own handler
  // (guardNavigation, or the local pages' deny) has not decided.
  contents.on("will-attach-webview", (e) => e.preventDefault());
  contents.setWindowOpenHandler(() => ({ action: "deny" }));
});

// Single-instance: a second launch focuses the existing window instead of
// spawning a duplicate companion.
const gotLock = !debugRefused && app.requestSingleInstanceLock();
if (!gotLock) {
  app.quit();
} else if (qaArgs.quit) {
  // REL-8: a --quit launch that got the lock found no running app to quit.
  console.log("[rc-shell] --quit: no running instance");
  app.exit(0);
} else {
  app.on("second-instance", (_event, argv) => {
    // REL-8: --quit (the release-QA workflow) runs the tray's Quit. Any other
    // second launch (a shortcut, the in-game launcher re-tap, a login item) is
    // the operator asking to SEE the shell: openApp() un-hides and focuses
    // the right window (a DORMANT app goes ACTIVE first). REL-7.
    if (qa.parseQaArgs(argv).quit) {
      console.log("[rc-shell] --quit from a second launch");
      quitApp();
      return;
    }
    openApp();
  });

  app.whenReady().then(() => {
    app.setAppUserModelId("com.amberstone.shell"); // N3: = electron-builder.yml appId.
    migrateUserData(); // S6: before the first state read.
    loadShellSecret(); // REL-3 C43: before the host spawn and the token hook.
    // REL-3 permission deny-by-default and the token header: ensureSessionSetup,
    // lazily before the first window (RM-2181: a DORMANT start never touches
    // the default session, which would start a renderer).
    resolveBackend(); // PKG-6: backend root, per-host config.
    loadShellState();
    registerIpc();
    setupAutoUpdater();
    registerHotkeys();
    watchDisplayChanges(); // RM-145: overlay must track a display-mode change.
    startActiveToggleWatch();
    startPanelCycleWatch();
    startVisibleToggleWatch(); // S134: Ctrl+Shift+O overlay content ON/OFF.
    // REL-7: tray, login item, start mode. --hidden (a login item) starts in
    // the tray; --dormant with "Launch when Riot Client opens" on starts
    // DORMANT: services off, only the passive Riot Client watcher.
    launchFlags = li.parseLaunchArgs(process.argv);
    startHidden = launchFlags.hidden;
    if (qaArgs.readyFile) {
      // REL-8: armed before the services start, so both marks are caught.
      qaReady = qa.createReadyReporter({
        file: qaArgs.readyFile,
        uptime: () => process.uptime(),
        now: () => Date.now(),
        write: (file, payload) => qa.writeReadyFile(fs, file, payload),
        info: () => ({ pid: process.pid, version: app.getVersion(), hidden: startHidden, host: hostEnabled, mode: appMode }),
      });
    } else if (qaArgs.refused) {
      console.log("[rc-shell] --qa-ready-file refused (" + qaArgs.refused + ")");
    }
    createTray();
    syncLoginItem(); // the login item always matches the saved prefs (default: none).
    if (tr.startMode({ flags: launchFlags, prefs: lifecycle }) === "dormant") {
      appMode = "dormant";
      console.log("[rc-shell] dormant: services off until the Riot Client opens");
      startRiotWatcher();
    } else {
      activateServices("app launch"); // startServiceHost(); the services start with the APP, never at boot.
    }
    app.on("activate", () => {
      // macOS re-open behavior; harmless on Windows.
      if (BrowserWindow.getAllWindows().length === 0) {
        createWindow();
      }
    });
  });

  // PKG-6: hold the quit until the service host has stopped (stop line,
  // bounded grace, then the host is ended and its job takes the services).
  app.on("before-quit", (event) => {
    if (!shellQuitting && autoUpdater && pendingShellUpdate) {
      // REL-4: Later installs on quit - unless the last state says a game is live.
      autoUpdater.autoInstallOnAppQuit = uui.installOnQuit({ stateFresh: pollFresh, idle: lastUpdateIdle, inGame: lastInGame });
    }
    updatePrompt.destroy(); // REL-4
    shellQuitting = true; // PKG-6b: no host respawn, no new backend cycle.
    stopRiotWatcher(); // REL-7: Quit ends the watcher until the next login.
    if (lch.quitNeedsHostStop({ running: !!hostChild, stopped: hostStopped })) {
      event.preventDefault();
      stopServiceHost("quit").then(() => app.quit());
    }
  });

  app.on("will-quit", () => {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
    if (bootTimer) {
      clearTimeout(bootTimer);
      bootTimer = null;
    }
    if (bootShowTimer) {
      clearTimeout(bootShowTimer);
      bootShowTimer = null;
    }
    while (signalTimers.length) {
      clearInterval(signalTimers.pop()); // N2: the hotkey signal-file polls.
    }
    if (activeRevertTimer) {
      clearTimeout(activeRevertTimer);
      activeRevertTimer = null;
    }
    if (overlaySaveTimer) {
      clearTimeout(overlaySaveTimer);
      overlaySaveTimer = null;
    }
    if (overlayDisplayTimer) {
      clearTimeout(overlayDisplayTimer);
      overlayDisplayTimer = null;
    }
    if (updateInitialTimer) {
      clearTimeout(updateInitialTimer);
      updateInitialTimer = null;
    }
    if (updateIntervalTimer) {
      clearInterval(updateIntervalTimer);
      updateIntervalTimer = null;
    }
    stopBackendCycles(); // PKG-6b
    activeRevert.cancel();
    globalShortcut.unregisterAll();
    stopRiotWatcher();
    if (tray && !tray.isDestroyed()) {
      tray.destroy(); // no stale icon left in the notification area.
    }
    tray = null;
  });

  app.on("window-all-closed", () => {
    // REL-7: with a tray the app lives until Quit (a DORMANT app has no window
    // at all); without one, quit as before.
    if (tr.quitOnAllClosed({ quitting: shellQuitting, trayAlive: !!tray })) {
      app.quit();
    }
  });
}
