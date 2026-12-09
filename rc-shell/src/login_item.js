// rc-shell/src/login_item.js
//
// REL-7 (ADR-021 D7): the ONE module allowed to register Amberstone as a
// Windows login item. Both options default OFF (PACKAGING_PLAN intent 3 as
// amended by ADR-021 D7: never at boot BY DEFAULT); a login item exists only
// after the user ticks "Launch at Windows startup" or "Launch when Riot
// Client opens" in the tray menu. No scheduled task, no service, no registry
// write of our own: Electron's app login-item API is the only route, and the
// never-at-boot guards (test/launcher_wiring.test.js, tools/build_portable.py
// BOOT_SCAN_ALLOW) allow-list this file alone.
//
//   startup on            -> "<exe> --hidden"            ACTIVE, in the tray
//   riot on (startup off) -> "<exe> --hidden --dormant"  DORMANT, watcher only
//   both off              -> no login item (removed)
//
// Pure planning plus one thin apply(app, plan) that takes the electron app
// object as a parameter, so node --test exercises it with a fake.

"use strict";

const HIDDEN_FLAG = "--hidden";
const DORMANT_FLAG = "--dormant";

function isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// The launch flags this process was started with.
function parseLaunchArgs(argv) {
  const list = Array.isArray(argv) ? argv.map((a) => String(a)) : [];
  return {
    hidden: list.includes(HIDDEN_FLAG),
    dormant: list.includes(DORMANT_FLAG),
  };
}

// The login-item arguments for a prefs pair; [] = no login item.
function loginArgs(prefs) {
  const p = isObj(prefs) ? prefs : {};
  if (p.launchAtStartup === true) {
    return [HIDDEN_FLAG];
  }
  if (p.launchWithRiot === true) {
    return [HIDDEN_FLAG, DORMANT_FLAG];
  }
  return [];
}

// The settings to hand Electron. A checkout launch runs electron.exe, which
// needs the app directory as its first argument; a packaged exe does not.
function loginItemPlan(o) {
  const opts = isObj(o) ? o : {};
  const flags = loginArgs(opts.prefs);
  const exePath = typeof opts.exePath === "string" ? opts.exePath : "";
  const lead = !opts.isPackaged && typeof opts.appPath === "string" && opts.appPath ? [opts.appPath] : [];
  return {
    openAtLogin: flags.length > 0,
    path: exePath,
    args: lead.concat(flags),
  };
}

// Apply a plan through the electron app object. Never throws: a failed
// registration is logged by the caller and the pref stays as the user set it.
function applyLoginItem(app, plan) {
  if (!app || typeof app.setLoginItemSettings !== "function" || !isObj(plan)) {
    return false;
  }
  try {
    const settings = { openAtLogin: plan.openAtLogin === true, args: Array.isArray(plan.args) ? plan.args : [] };
    if (plan.path) {
      settings.path = plan.path;
    }
    app.setLoginItemSettings(settings);
    return true;
  } catch (_e) {
    return false;
  }
}

module.exports = {
  HIDDEN_FLAG,
  DORMANT_FLAG,
  parseLaunchArgs,
  loginArgs,
  loginItemPlan,
  applyLoginItem,
};
