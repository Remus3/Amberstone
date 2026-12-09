// rc-shell/src/tray.js
//
// REL-7 (ADR-021 D7, docs/PACKAGING_PLAN.md section 7): the companion-app
// lifecycle decisions, PURE. No electron import - main.js maps these models
// onto Tray / Menu / BrowserWindow, and test/launcher_wiring.test.js asserts
// them directly.
//
// What lives here:
//   - lifecycle prefs: read from / merged into the saved shell state
//     (<userData>/rc-shell-state.json, key "lifecycle"); every option defaults
//     OFF except "Close to tray" (default ON, ADR-021 D7);
//   - the close (X) decision: hide to the tray, or really close;
//   - the one-time close-to-tray notice;
//   - the tray menu model and the update-channel radio model;
//   - the start mode: ACTIVE (services on) or DORMANT (tray only, services
//     off, the Riot Client watcher running).

"use strict";

const LIFECYCLE_KEY = "lifecycle";

// Every lifecycle option and its default. Launch-at-startup and
// launch-with-Riot default OFF (never at boot BY DEFAULT, PACKAGING_PLAN
// intent 3 as amended by ADR-021 D7).
const LIFECYCLE_DEFAULTS = Object.freeze({
  closeToTray: true,
  closeNoticeShown: false,
  launchAtStartup: false,
  launchWithRiot: false,
});

const TRAY_TOOLTIP = "Amberstone";

const CLOSE_NOTICE = Object.freeze({
  type: "info",
  title: "Amberstone",
  message: "Amberstone is still running in the tray.",
  detail:
    "Closing the window keeps Amberstone running in the notification area, so " +
    "its coaching services stay ready. To stop everything, right-click the tray " +
    "icon and choose Quit Amberstone.",
  buttons: ["OK"],
  noLink: true,
});

function isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// The lifecycle prefs from a saved-state blob. Only real booleans are kept;
// anything else (missing, a string, a number) falls back to the default.
function prefsFrom(saved) {
  const raw = isObj(saved) && isObj(saved[LIFECYCLE_KEY]) ? saved[LIFECYCLE_KEY] : {};
  const out = {};
  for (const k of Object.keys(LIFECYCLE_DEFAULTS)) {
    out[k] = typeof raw[k] === "boolean" ? raw[k] : LIFECYCLE_DEFAULTS[k];
  }
  return out;
}

// Merge a prefs patch into the saved state, keeping every other key (window,
// overlay, channel). Unknown patch keys and non-boolean values are dropped.
function mergeLifecyclePatch(prevState, patch) {
  const base = isObj(prevState) ? prevState : {};
  const next = Object.assign({}, prefsFrom(base));
  if (isObj(patch)) {
    for (const k of Object.keys(LIFECYCLE_DEFAULTS)) {
      if (typeof patch[k] === "boolean") {
        next[k] = patch[k];
      }
    }
  }
  return Object.assign({}, base, { [LIFECYCLE_KEY]: next });
}

// The close (X) decision for the companion window. "hide" = to the tray
// (the window and every service stay up); "close" = a real close. A quit in
// progress always closes; without a live tray icon there is nothing to come
// back from, so the window closes too.
function closeDecision(o) {
  const opts = isObj(o) ? o : {};
  if (opts.quitting) {
    return "close";
  }
  if (!opts.trayAlive) {
    return "close";
  }
  return opts.closeToTray === false ? "close" : "hide";
}

// Show the one-time notice? Only on a hide, and only until it was shown once.
function closeNoticeDue(o) {
  const opts = isObj(o) ? o : {};
  return opts.decision === "hide" && opts.noticeShown !== true;
}

// window-all-closed: quit only when no tray icon can bring a window back (or
// a quit is already under way). With a tray the app lives until Quit.
function quitOnAllClosed(o) {
  const opts = isObj(o) ? o : {};
  return !!opts.quitting || !opts.trayAlive;
}

// The companion stays hidden while it sits in the tray: the poll-driven
// surface machine may want to show it out of game, but an operator who closed
// it to the tray (or a --hidden start) gets it back only from Open. The
// overlay HUD and its toggle icon are untouched.
function applyTrayHide(actions, trayed) {
  if (!isObj(actions) || !trayed) {
    return actions;
  }
  return Object.assign({}, actions, { companion: "hide" });
}

// Start mode. DORMANT only for a login-item start (--dormant) while the
// launch-with-Riot option is still on; a manual launch is always ACTIVE, and a
// stale --dormant login item whose option was turned off starts ACTIVE too.
// Launch-at-startup wins over launch-with-Riot (the login item then carries
// --hidden only), so both on = ACTIVE in the tray.
function startMode(o) {
  const opts = isObj(o) ? o : {};
  const flags = isObj(opts.flags) ? opts.flags : {};
  const prefs = isObj(opts.prefs) ? opts.prefs : LIFECYCLE_DEFAULTS;
  if (flags.dormant && prefs.launchWithRiot === true && prefs.launchAtStartup !== true) {
    return "dormant";
  }
  return "active";
}

// The update-channel radio items. Only the CHANNELS members (stable, beta
// since REL-1); exactly one is checked, and an unknown current channel checks
// the first (the default).
function channelMenuModel(current, channels) {
  const list = Array.isArray(channels) && channels.length ? channels : ["stable", "beta"];
  const cur = list.includes(current) ? current : list[0];
  return list.map((ch) => ({
    id: "channel:" + ch,
    channel: ch,
    label: "Update channel: " + ch.charAt(0).toUpperCase() + ch.slice(1),
    type: "radio",
    checked: ch === cur,
  }));
}

// The tray menu model, top to bottom. main.js binds a click per id.
function trayMenuModel(o) {
  const opts = isObj(o) ? o : {};
  const prefs = prefsFrom({ [LIFECYCLE_KEY]: isObj(opts.prefs) ? opts.prefs : {} });
  return [
    { id: "open", label: "Open Amberstone", type: "normal" },
    { id: "check-updates", label: "Check for updates", type: "normal" },
    { id: "sep-1", type: "separator" },
    {
      id: "launch-at-startup",
      label: "Launch at Windows startup",
      type: "checkbox",
      checked: prefs.launchAtStartup,
    },
    {
      id: "launch-with-riot",
      label: "Launch when Riot Client opens",
      type: "checkbox",
      checked: prefs.launchWithRiot,
    },
    { id: "sep-2", type: "separator" },
    { id: "quit", label: "Quit Amberstone", type: "normal" },
  ];
}

module.exports = {
  LIFECYCLE_KEY,
  LIFECYCLE_DEFAULTS,
  TRAY_TOOLTIP,
  CLOSE_NOTICE,
  prefsFrom,
  mergeLifecyclePatch,
  closeDecision,
  closeNoticeDue,
  quitOnAllClosed,
  applyTrayHide,
  startMode,
  channelMenuModel,
  trayMenuModel,
};
