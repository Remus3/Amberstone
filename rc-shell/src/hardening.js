// rc-shell/src/hardening.js
//
// REL-3 runtime lockdown (ADR-021 D4, s185 C38). PURE: no electron import, so
// test/hardening.test.js loads it directly; main.js applies each decision.
//
//   - lockdownPolicy: a PACKAGED run that is not the dev profile is LOCKED
//     (no devtools, https-only external links). The dev profile and a
//     checkout run (`electron .`) keep devtools. A packaged exe refuses a
//     debug switch in EVERY profile: a shipped binary never needs a remote
//     debugging port, and the dev profile is a checkout launch.
//   - debugSwitches / debugRefusal: --remote-debugging-port / -pipe and the
//     Node --inspect family. The fuses (electron-builder.yml electronFuses)
//     already make Node ignore --inspect; --remote-debugging-* is a Chromium
//     switch no fuse covers, so the shell quits on it before the lock.
//   - navigationAllowed: a window stays on its own origin AND that origin is
//     loopback (the dashboard, https://127.0.0.1:8888); defence in depth
//     beside config.js, which already refuses a non-loopback RC_ORIGIN.
//   - externalAllowed: what may go to shell.openExternal (the default
//     browser): http(s) with a host; https only when locked.
//   - permissionAllowed: deny by default. The one grant is clipboard WRITE
//     for the loopback RC origin (the dashboard's copy buttons,
//     web/js/main.js navigator.clipboard.writeText).
//   - SHELL_PAGE_CSP: the one CSP every page the shell itself serves carries
//     (src/*.html, a meta tag; file: pages get no response headers). The
//     dashboard's CSP is the server's own; the shell injects none there.
//
// ASCII only.

"use strict";

const { isLoopbackHost } = require("./config");

const DEBUG_SWITCHES = Object.freeze([
  "remote-debugging-port",
  "remote-debugging-pipe",
  "inspect",
  "inspect-brk",
  "inspect-port",
  "inspect-publish-uid",
]);

const ALLOWED_PERMISSIONS = Object.freeze(["clipboard-sanitized-write"]);

const SHELL_PAGE_CSP =
  "default-src 'none'; script-src 'self' file:; style-src 'unsafe-inline'; " +
  "object-src 'none'; base-uri 'none'; form-action 'none'";

function parseUrl(value) {
  if (typeof value !== "string" || !value.trim()) {
    return null;
  }
  try {
    return new URL(value.trim());
  } catch (_e) {
    return null;
  }
}

// {locked, allowDevTools, refuseDebugSwitches} for one run.
function lockdownPolicy(opts) {
  const o = opts && typeof opts === "object" ? opts : {};
  const packaged = o.isPackaged === true;
  const dev = o.profile === "dev";
  const locked = packaged && !dev;
  return { locked, allowDevTools: !locked, refuseDebugSwitches: packaged };
}

// The debug switches named on a command line, in DEBUG_SWITCHES order, each
// once. Matches --name, --name=value and Chromium's one-dash -name, any case;
// a longer switch that only starts with a name is not a match.
function debugSwitches(argv) {
  if (!Array.isArray(argv)) {
    return [];
  }
  const seen = new Set();
  for (const raw of argv) {
    if (typeof raw !== "string") {
      continue;
    }
    const m = /^--?([a-z0-9-]+)(?:=.*)?$/i.exec(raw.trim());
    if (m) {
      const name = m[1].toLowerCase();
      if (DEBUG_SWITCHES.includes(name)) {
        seen.add(name);
      }
    }
  }
  return DEBUG_SWITCHES.filter((s) => seen.has(s));
}

// {refuse, found}: found = every debug switch on argv plus the ones Chromium
// parsed (main.js asks app.commandLine.hasSwitch for each DEBUG_SWITCHES
// name and passes the hits); refuse only when the policy says so.
function debugRefusal(policy, argv, parsedHits) {
  const found = new Set(debugSwitches(argv));
  for (const s of Array.isArray(parsedHits) ? parsedHits : []) {
    if (DEBUG_SWITCHES.includes(s)) {
      found.add(s);
    }
  }
  const list = DEBUG_SWITCHES.filter((s) => found.has(s));
  const refuse = !!(policy && policy.refuseDebugSwitches) && list.length > 0;
  return { refuse, found: list };
}

// True only when url is on exactly origin AND origin is a loopback host.
function navigationAllowed(url, origin) {
  const a = parseUrl(url);
  const b = parseUrl(origin);
  if (!a || !b || a.origin === "null" || b.origin === "null") {
    return false;
  }
  return a.origin === b.origin && isLoopbackHost(b.hostname);
}

// True when url may open in the default browser under the policy.
function externalAllowed(url, policy) {
  const u = parseUrl(url);
  if (!u || u.hostname === "") {
    return false;
  }
  if (u.protocol === "https:") {
    return true;
  }
  return u.protocol === "http:" && !(policy && policy.locked);
}

// Deny by default; an allow-listed permission only for the loopback origin.
function permissionAllowed(permission, requestingUrl, origin) {
  if (!ALLOWED_PERMISSIONS.includes(permission)) {
    return false;
  }
  return navigationAllowed(requestingUrl, origin);
}

module.exports = {
  ALLOWED_PERMISSIONS,
  DEBUG_SWITCHES,
  SHELL_PAGE_CSP,
  debugRefusal,
  debugSwitches,
  externalAllowed,
  lockdownPolicy,
  navigationAllowed,
  permissionAllowed,
};
