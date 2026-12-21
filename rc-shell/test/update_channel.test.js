// rc-shell/test/update_channel.test.js
//
// node:test for the PURE update-channel module (no electron) - Phase 5
// stabilization: stable/beta release channels + the update-check plan.
// REL-1 (ADR-021 D2): the old `dev` channel is renamed `beta`; a saved or
// env `dev` migrates to `beta`.

"use strict";

const test = require("node:test");
const assert = require("node:assert");

const upd = require("../src/update_channel");

// --- constants ---------------------------------------------------------------

test("CHANNELS: exactly stable + beta; DEFAULT_CHANNEL is stable", () => {
  assert.deepStrictEqual(upd.CHANNELS, ["stable", "beta"]);
  assert.strictEqual(upd.DEFAULT_CHANNEL, "stable");
});

// --- resolveChannel precedence ------------------------------------------------

test("resolveChannel: env beats saved beats default", () => {
  assert.strictEqual(
    upd.resolveChannel({ updateChannel: "stable" }, { RC_SHELL_CHANNEL: "beta" }),
    "beta"
  );
  assert.strictEqual(upd.resolveChannel({ updateChannel: "beta" }, {}), "beta");
  assert.strictEqual(upd.resolveChannel({}, {}), "stable");
});

test("resolveChannel: null/undefined saved or env tolerated", () => {
  assert.strictEqual(upd.resolveChannel(null, null), "stable");
  assert.strictEqual(upd.resolveChannel(undefined, undefined), "stable");
  assert.strictEqual(upd.resolveChannel(null, { RC_SHELL_CHANNEL: "beta" }), "beta");
  assert.strictEqual(upd.resolveChannel({ updateChannel: "beta" }, null), "beta");
});

test("resolveChannel: invalid env falls through to saved, then default", () => {
  // env garbage + valid saved -> saved wins.
  assert.strictEqual(
    upd.resolveChannel({ updateChannel: "beta" }, { RC_SHELL_CHANNEL: "nightly" }),
    "beta"
  );
  // env garbage + saved garbage -> default.
  assert.strictEqual(
    upd.resolveChannel({ updateChannel: "alpha" }, { RC_SHELL_CHANNEL: "canary" }),
    "stable"
  );
  // blank env (set-but-empty) is unset, not garbage.
  assert.strictEqual(
    upd.resolveChannel({ updateChannel: "beta" }, { RC_SHELL_CHANNEL: "   " }),
    "beta"
  );
});

test("resolveChannel: wrong-type saved/env values fall back", () => {
  assert.strictEqual(upd.resolveChannel({ updateChannel: 42 }, {}), "stable");
  assert.strictEqual(upd.resolveChannel({ updateChannel: null }, {}), "stable");
  assert.strictEqual(upd.resolveChannel({ updateChannel: ["beta"] }, {}), "stable");
  assert.strictEqual(upd.resolveChannel({}, { RC_SHELL_CHANNEL: 7 }), "stable");
  assert.strictEqual(upd.resolveChannel("garbage", "garbage"), "stable");
});

test("resolveChannel: trims + lowercases input", () => {
  assert.strictEqual(upd.resolveChannel({}, { RC_SHELL_CHANNEL: "  BETA  " }), "beta");
  assert.strictEqual(upd.resolveChannel({ updateChannel: " Stable " }, {}), "stable");
  assert.strictEqual(upd.resolveChannel({ updateChannel: "BeTa" }, {}), "beta");
});

// --- legacy dev -> beta migration (REL-1, ADR-021 D2) -------------------------

test("LEGACY_CHANNELS: dev maps to beta, frozen", () => {
  assert.deepStrictEqual(upd.LEGACY_CHANNELS, { dev: "beta" });
  assert.ok(Object.isFrozen(upd.LEGACY_CHANNELS));
});

test("normChannel: a legacy dev reads as beta, any case and padding", () => {
  assert.strictEqual(upd.normChannel("dev"), "beta");
  assert.strictEqual(upd.normChannel("  DEV "), "beta");
  assert.strictEqual(upd.normChannel("beta"), "beta");
  assert.strictEqual(upd.normChannel("stable"), "stable");
  assert.strictEqual(upd.normChannel("nightly"), "");
  // inherited Object keys are not channels
  assert.strictEqual(upd.normChannel("constructor"), "");
  assert.strictEqual(upd.normChannel("__proto__"), "");
});

test("resolveChannel: an old saved dev migrates to beta", () => {
  assert.strictEqual(upd.resolveChannel({ updateChannel: "dev" }, {}), "beta");
  assert.strictEqual(upd.resolveChannel({ updateChannel: "Dev" }, null), "beta");
  // env dev too (an old shortcut or script)
  assert.strictEqual(upd.resolveChannel({}, { RC_SHELL_CHANNEL: "dev" }), "beta");
  // env stable still beats a saved legacy dev
  assert.strictEqual(
    upd.resolveChannel({ updateChannel: "dev" }, { RC_SHELL_CHANNEL: "stable" }),
    "stable"
  );
});

test("channelConfig + mergeChannelPatch: a legacy dev lands as beta", () => {
  assert.deepStrictEqual(upd.channelConfig("dev"), {
    channel: "beta",
    allowPrerelease: true,
  });
  const next = upd.mergeChannelPatch({ x: 1, updateChannel: "dev" }, "dev");
  assert.deepStrictEqual(next, { x: 1, updateChannel: "beta" });
});

test("migrateChannelState: rewrites a saved dev to beta, else returns the input", () => {
  const old = { x: 1, updateChannel: "dev" };
  const r = upd.migrateChannelState(old);
  assert.strictEqual(r.changed, true);
  assert.deepStrictEqual(r.state, { x: 1, updateChannel: "beta" });
  assert.strictEqual(old.updateChannel, "dev"); // never mutates
  for (const s of [{ updateChannel: "beta" }, { updateChannel: "stable" }, { x: 2 }]) {
    const k = upd.migrateChannelState(s);
    assert.strictEqual(k.changed, false);
    assert.strictEqual(k.state, s);
  }
  // garbage tolerated, unchanged
  assert.strictEqual(upd.migrateChannelState(null).changed, false);
  assert.strictEqual(upd.migrateChannelState(["dev"]).changed, false);
  assert.strictEqual(upd.migrateChannelState({ updateChannel: "nightly" }).changed, false);
});

// --- channelConfig --------------------------------------------------------------

test("channelConfig: beta rides prereleases, stable does not", () => {
  assert.deepStrictEqual(upd.channelConfig("beta"), {
    channel: "beta",
    allowPrerelease: true,
  });
  assert.deepStrictEqual(upd.channelConfig("stable"), {
    channel: "stable",
    allowPrerelease: false,
  });
});

test("channelConfig: garbage input resolves to the stable default", () => {
  assert.deepStrictEqual(upd.channelConfig("nightly"), {
    channel: "stable",
    allowPrerelease: false,
  });
  assert.deepStrictEqual(upd.channelConfig(null), {
    channel: "stable",
    allowPrerelease: false,
  });
  // normalization applies before the mapping.
  assert.deepStrictEqual(upd.channelConfig("  BETA "), {
    channel: "beta",
    allowPrerelease: true,
  });
});

// --- mergeChannelPatch -----------------------------------------------------------

test("mergeChannelPatch: preserves every sibling key", () => {
  const prev = {
    x: 10,
    y: 20,
    sizePreset: "standard",
    overlay: { x: 1, y: 2, panelSet: "coach" },
  };
  const next = upd.mergeChannelPatch(prev, "beta");
  assert.strictEqual(next.updateChannel, "beta");
  assert.strictEqual(next.x, 10);
  assert.strictEqual(next.y, 20);
  assert.strictEqual(next.sizePreset, "standard");
  assert.deepStrictEqual(next.overlay, { x: 1, y: 2, panelSet: "coach" });
});

test("mergeChannelPatch: does not mutate the input", () => {
  const prev = { x: 1, updateChannel: "stable" };
  const frozen = JSON.stringify(prev);
  const next = upd.mergeChannelPatch(prev, "beta");
  assert.notStrictEqual(next, prev);
  assert.strictEqual(JSON.stringify(prev), frozen);
  assert.strictEqual(prev.updateChannel, "stable");
});

test("mergeChannelPatch: validates the channel; garbage prev starts fresh", () => {
  // garbage channel -> stable default lands in the patch.
  assert.strictEqual(upd.mergeChannelPatch({}, "nightly").updateChannel, "stable");
  assert.strictEqual(upd.mergeChannelPatch({}, " BETA ").updateChannel, "beta");
  // non-object prev tolerated.
  assert.deepStrictEqual(upd.mergeChannelPatch(null, "beta"), { updateChannel: "beta" });
  assert.deepStrictEqual(upd.mergeChannelPatch("junk", "beta"), {
    updateChannel: "beta",
  });
});

// --- checkPlan ---------------------------------------------------------------------

test("checkPlan: not packaged -> disabled with reason not-packaged", () => {
  const plan = upd.checkPlan({ isPackaged: false, updaterPresent: true });
  assert.strictEqual(plan.enabled, false);
  assert.strictEqual(plan.reason, "not-packaged");
});

test("checkPlan: updater missing -> disabled with reason updater-missing", () => {
  const plan = upd.checkPlan({ isPackaged: true, updaterPresent: false });
  assert.strictEqual(plan.enabled, false);
  assert.strictEqual(plan.reason, "updater-missing");
});

test("checkPlan: enabled defaults - 15s initial delay, 4h interval", () => {
  const plan = upd.checkPlan({ isPackaged: true, updaterPresent: true });
  assert.strictEqual(plan.enabled, true);
  assert.strictEqual(plan.reason, "ok");
  assert.strictEqual(plan.initialDelayMs, 15000);
  assert.strictEqual(plan.intervalMs, 14400000);
});

test("checkPlan: positive finite interval override is honored", () => {
  const plan = upd.checkPlan({
    isPackaged: true,
    updaterPresent: true,
    intervalMs: 60000,
  });
  assert.strictEqual(plan.enabled, true);
  assert.strictEqual(plan.intervalMs, 60000);
});

test("checkPlan: garbage interval override falls back to the default", () => {
  for (const bad of [0, -5, NaN, Infinity, "60000", null]) {
    const plan = upd.checkPlan({
      isPackaged: true,
      updaterPresent: true,
      intervalMs: bad,
    });
    assert.strictEqual(plan.intervalMs, 14400000, JSON.stringify(bad));
  }
});

test("checkPlan: garbage opts tolerated (treated as not packaged)", () => {
  assert.strictEqual(upd.checkPlan(null).enabled, false);
  assert.strictEqual(upd.checkPlan(undefined).enabled, false);
  assert.strictEqual(upd.checkPlan(null).reason, "not-packaged");
});

// --- REL-4: one channel table for both update layers -------------------------

const fs = require("fs");
const path = require("path");

const CHANNEL_TABLE = JSON.parse(fs.readFileSync(
  path.join(__dirname, "..", "..", "tests", "fixtures", "update_channels.json"), "utf8"));

test("REL-4: CHANNELS / default / legacy agree with the shared table", () => {
  assert.deepStrictEqual(upd.CHANNELS, CHANNEL_TABLE.channels);
  assert.strictEqual(upd.DEFAULT_CHANNEL, CHANNEL_TABLE.default);
  assert.deepStrictEqual(Object.assign({}, upd.LEGACY_CHANNELS), CHANNEL_TABLE.legacy);
  for (const ch of upd.CHANNELS) {
    assert.strictEqual(upd.channelConfig(ch).allowPrerelease,
      CHANNEL_TABLE.prerelease_channels.includes(ch), ch);
  }
});

test("REL-4: resolveChannel (saved and env) follows every shared-table case", () => {
  for (const [raw, want] of CHANNEL_TABLE.resolve) {
    assert.strictEqual(upd.resolveChannel({ updateChannel: raw }, {}), want, JSON.stringify(raw));
    assert.strictEqual(upd.resolveChannel({}, { RC_SHELL_CHANNEL: raw }), want, JSON.stringify(raw));
  }
});

// --- REL-4: the shell-update UX (src/update_ui.js) ----------------------------

const ui = require("../src/update_ui");
const prompt = require("../src/update_prompt_page");

const IDLE = { stateFresh: true, idle: true, inGame: false };

function run(events, start) {
  return events.reduce((s, e) => ui.reduce(s, e), start || ui.initialState());
}

test("REL-4 reduce: check -> available -> progress -> downloaded = ready with the version", () => {
  const s = run([{ type: "check" }, { type: "available", version: "1.0.0-beta.2" },
    { type: "progress", percent: 41.7 }]);
  assert.strictEqual(s.phase, "downloading");
  assert.strictEqual(s.percent, 41);
  const r = ui.reduce(s, { type: "downloaded", version: "1.0.0-beta.2" });
  assert.deepStrictEqual([r.phase, r.version, r.percent], ["ready", "1.0.0-beta.2", 100]);
});

test("REL-4 reduce: a later check, error or not-available never loses a ready download", () => {
  const ready = run([{ type: "available", version: "1.0.1" }, { type: "downloaded", version: "1.0.1" }]);
  for (const e of [{ type: "check" }, { type: "error" }, { type: "not-available" }, { type: "progress", percent: 5 }]) {
    const s = ui.reduce(ready, e);
    assert.strictEqual(s.phase, "ready", e.type);
    assert.strictEqual(s.version, "1.0.1", e.type);
  }
});

test("REL-4 reduce: garbage state or event never throws", () => {
  assert.strictEqual(ui.reduce(null, null).phase, "idle");
  assert.strictEqual(ui.reduce({ phase: "bogus" }, { type: "x" }).phase, "idle");
  assert.strictEqual(ui.reduce(null, { type: "available", version: "<script>" }).version, null);
});

test("REL-4 promptView: the ready prompt is Restart now / Later and waits for an idle, fresh state", () => {
  const ready = run([{ type: "available", version: "1.0.1" }, { type: "downloaded", version: "1.0.1" }]);
  const v = ui.promptView(ready, IDLE);
  assert.strictEqual(v.kind, "ready");
  assert.strictEqual(v.title, "Update ready");
  assert.deepStrictEqual(v.buttons.map((b) => [b.id, b.label, b.primary]),
    [["restart", "Restart now", true], ["later", "Later", false]]);
  assert.match(v.body, /1\.0\.1/);
  assert.match(v.body, /installs when you quit/);
  for (const busy of [{ stateFresh: true, idle: false, inGame: false },
    { stateFresh: true, idle: true, inGame: true }, { stateFresh: false, idle: true, inGame: false }, null]) {
    assert.strictEqual(ui.promptView(ready, busy), null, JSON.stringify(busy));
  }
});

test("REL-4 promptView: Later hides the prompt for that version only; a manual check re-opens it", () => {
  const ready = run([{ type: "available", version: "1.0.1" }, { type: "downloaded", version: "1.0.1" }]);
  const later = ui.reduce(ready, { type: "later" });
  assert.strictEqual(ui.promptView(later, IDLE), null);
  const newer = run([{ type: "available", version: "1.0.2" }, { type: "downloaded", version: "1.0.2" }], later);
  assert.strictEqual(ui.promptView(newer, IDLE).kind, "ready");
  assert.strictEqual(ui.promptView(ui.reduce(later, { type: "check", manual: true }), IDLE).kind, "ready");
});

test("REL-4 promptView: background checks are silent; a manual check reports its result", () => {
  for (const e of [{ type: "not-available" }, { type: "error" }]) {
    assert.strictEqual(ui.promptView(run([{ type: "check" }, e]), IDLE), null, e.type);
  }
  assert.strictEqual(ui.promptView(run([{ type: "check", manual: true }]), IDLE).kind, "checking");
  assert.strictEqual(ui.promptView(run([{ type: "check", manual: true }, { type: "not-available" }]), IDLE).kind,
    "uptodate");
  const err = ui.promptView(run([{ type: "check", manual: true }, { type: "error" }]), IDLE);
  assert.strictEqual(err.kind, "error");
  assert.ok(!/ENOTFOUND|HttpError|40\d|50\d|status/i.test(err.body), "no raw error text");
  const dl = ui.promptView(run([{ type: "check", manual: true }, { type: "available", version: "2.0.0" },
    { type: "progress", percent: 12 }]), IDLE);
  assert.strictEqual(dl.kind, "downloading");
  assert.match(dl.body, /12%/);
  assert.ok(dl.buttons.every((b) => b.id !== "restart"), "only a ready prompt offers a restart");
});

test("REL-4 promptView: every string is ASCII, no em/en dash, no smart quote", () => {
  const states = [
    run([{ type: "available", version: "1.0.0-beta.2" }, { type: "downloaded", version: "1.0.0-beta.2" }]),
    run([{ type: "check", manual: true }]),
    run([{ type: "check", manual: true }, { type: "available", version: "1.0.1" }]),
    run([{ type: "check", manual: true }, { type: "not-available" }]),
    run([{ type: "check", manual: true }, { type: "error" }]),
  ];
  for (const s of states) {
    const v = ui.promptView(s, IDLE);
    const all = [v.title, v.body, ...v.buttons.map((b) => b.label)].join("|");
    assert.ok(/^[\x20-\x7e]+$/.test(all), all);
  }
});

test("REL-4 restartDecision: relaunch only on an open gate, else arm (never mid-game)", () => {
  assert.deepStrictEqual(ui.restartDecision(Object.assign({ pending: "1.0.1" }, IDLE)),
    { action: "relaunch", reason: "idle" });
  assert.strictEqual(ui.restartDecision({ pending: "1.0.1", stateFresh: true, idle: true, inGame: true }).action, "arm");
  assert.strictEqual(ui.restartDecision({ pending: "1.0.1", stateFresh: false, idle: true }).action, "arm");
  assert.strictEqual(ui.restartDecision({ pending: null }).action, "none");
});

test("REL-4 installOnQuit: a fresh busy state or a last-known live game skips the install", () => {
  assert.strictEqual(ui.installOnQuit(IDLE), true);
  assert.strictEqual(ui.installOnQuit({ stateFresh: true, idle: false }), false);
  assert.strictEqual(ui.installOnQuit({ stateFresh: true, idle: true, inGame: true }), false);
  assert.strictEqual(ui.installOnQuit({ stateFresh: false, inGame: true }), false);
  assert.strictEqual(ui.installOnQuit({ stateFresh: false, inGame: false }), true);
});

test("REL-4 promptBounds: bottom right inside the work area", () => {
  const b = ui.promptBounds({ x: 0, y: 0, width: 1920, height: 1040 });
  assert.deepStrictEqual(b, { x: 1920 - ui.PROMPT_SIZE.width - 16, y: 1040 - ui.PROMPT_SIZE.height - 16,
    width: ui.PROMPT_SIZE.width, height: ui.PROMPT_SIZE.height });
  const tiny = ui.promptBounds({ x: 100, y: 50, width: 10, height: 10 });
  assert.ok(tiny.x >= 100 && tiny.y >= 50);
  assert.ok(Number.isFinite(ui.promptBounds(null).x));
});

function fakeWindow() {
  const sent = [];
  const w = {
    visible: false, destroyed: false, shows: 0, sent,
    webContents: { send: (ch, v) => sent.push([ch, v]) },
    isDestroyed: () => w.destroyed,
    isVisible: () => w.visible,
    showInactive: () => { w.visible = true; w.shows += 1; },
    show: () => { throw new Error("must never take focus"); },
    focus: () => { throw new Error("must never take focus"); },
    hide: () => { w.visible = false; },
    setBounds: () => {},
    on: () => {},
    destroy: () => { w.destroyed = true; },
  };
  return w;
}

test("REL-4 controller: the prompt appears inactive only once idle, and Later hides it", () => {
  let win = null;
  const choices = [];
  const c = ui.createPromptController({
    createWindow: () => (win = fakeWindow()),
    workArea: () => ({ x: 0, y: 0, width: 1920, height: 1040 }),
    onChoice: (x) => choices.push(x),
  });
  c.setGate({ stateFresh: true, idle: false, inGame: true });
  c.dispatch({ type: "available", version: "1.0.1" });
  c.dispatch({ type: "downloaded", version: "1.0.1" });
  assert.strictEqual(win, null, "no window while a game is live");
  c.setGate(IDLE);
  assert.ok(win && win.visible && win.shows === 1);
  assert.strictEqual(win.sent[win.sent.length - 1][1].kind, "ready");
  c.setGate({ stateFresh: true, idle: false, inGame: true });
  assert.strictEqual(win.visible, false, "a game starting hides the prompt");
  c.setGate(IDLE);
  assert.strictEqual(win.visible, true);
  assert.strictEqual(c.choose({ choice: "later" }, true), "later");
  assert.strictEqual(win.visible, false);
  assert.deepStrictEqual(choices, ["later"]);
});

test("REL-4 controller: a choice counts only from the prompt window, and restart only on a ready prompt", () => {
  const c = ui.createPromptController({ createWindow: () => fakeWindow(), onChoice: () => {} });
  c.dispatch({ type: "check", manual: true });
  assert.strictEqual(c.choose({ choice: "restart" }, true), null, "no restart from a checking view");
  c.dispatch({ type: "available", version: "1.0.1" });
  c.dispatch({ type: "downloaded", version: "1.0.1" });
  c.setGate(IDLE);
  assert.strictEqual(c.choose({ choice: "restart" }, false), null, "foreign sender ignored");
  assert.strictEqual(c.choose({ choice: "evil" }, true), null);
  assert.strictEqual(c.choose("restart", true), "restart");
  assert.strictEqual(c.isPromptSender({ sender: c.window.webContents }), true);
  assert.strictEqual(c.isPromptSender({ sender: {} }), false);
  assert.strictEqual(c.isPromptSender(null), false);
});

function fakeDoc() {
  const els = {};
  function el(tag) {
    const e = {
      tagName: tag, children: [], hidden: false, className: "", textContent: "", listeners: {},
      get firstChild() { return e.children[0] || null; },
      appendChild: (c) => { e.children.push(c); return c; },
      removeChild: (c) => { e.children.splice(e.children.indexOf(c), 1); return c; },
      addEventListener: (t, fn) => { e.listeners[t] = fn; },
      set innerHTML(_v) { throw new Error("no HTML sink"); },
    };
    return e;
  }
  for (const id of ["prompt", "title", "body", "actions"]) {
    els[id] = el("div");
  }
  return { els, getElementById: (id) => els[id] || null, createElement: el };
}

test("REL-4 page: render writes textContent only, wires each button, Escape = the soft choice", () => {
  const doc = fakeDoc();
  const picked = [];
  const ready = ui.promptView(run([{ type: "available", version: "1.0.1" },
    { type: "downloaded", version: "1.0.1" }]), IDLE);
  assert.strictEqual(prompt.render(doc, ready, (id) => picked.push(id)), true);
  assert.strictEqual(doc.els.title.textContent, "Update ready");
  assert.strictEqual(doc.els.prompt.hidden, false);
  assert.strictEqual(doc.els.prompt.className, "prompt ready");
  const btns = doc.els.actions.children;
  assert.deepStrictEqual(btns.map((b) => [b.textContent, b.className, b.type]),
    [["Restart now", "btn primary", "button"], ["Later", "btn", "button"]]);
  btns[1].listeners.click();
  assert.deepStrictEqual(picked, ["later"]);
  assert.strictEqual(prompt.escapeChoice(ready), "later");
  prompt.render(doc, Object.assign({}, ready, { title: "<img src=x onerror=1>", kind: "Bad Kind" }), () => {});
  assert.strictEqual(doc.els.title.textContent, "<img src=x onerror=1>");
  assert.strictEqual(doc.els.prompt.className, "prompt info");
  prompt.render(doc, null, () => {});
  assert.strictEqual(doc.els.prompt.hidden, true);
});

test("REL-4 page files: CSP, no inline script, ASCII, LF, 36px hit targets", () => {
  const src = path.join(__dirname, "..", "src");
  const html = fs.readFileSync(path.join(src, "update_prompt.html"), "utf8");
  assert.match(html, /Content-Security-Policy" content="default-src 'none'; script-src 'self' file:;/);
  assert.ok(!/<script(?![^>]*\bsrc=)[^>]*>/.test(html), "no inline script");
  assert.match(html, /<script src="update_prompt_page.js"><\/script>/);
  assert.match(html, /min-height: 36px/);
  assert.match(html, /:focus-visible/);
  for (const f of ["update_prompt.html", "update_prompt_page.js", "update_prompt_preload.js", "update_ui.js"]) {
    const buf = fs.readFileSync(path.join(src, f));
    assert.ok(!buf.includes(13), f + " has CR bytes");
    assert.ok(buf.every((b) => b === 10 || (b >= 32 && b < 127)), f + " is not 7-bit ASCII");
  }
  const pre = fs.readFileSync(path.join(src, "update_prompt_preload.js"), "utf8");
  for (const ch of Object.values(ui.IPC)) {
    assert.ok(pre.includes('"' + ch + '"'), "preload uses " + ch);
  }
  assert.ok(!/exposeInMainWorld\([^)]*ipcRenderer\s*\)/.test(pre), "raw ipcRenderer never exposed");
});

test("REL-4 main.js wiring: prompt controller, gate on every poll, install-on-quit gate, tray check is manual", () => {
  const main = fs.readFileSync(path.join(__dirname, "..", "src", "main.js"), "utf8");
  assert.ok(main.includes('require("./update_ui")'));
  assert.ok(main.includes("updatePrompt.setGate({ stateFresh: pollFresh, idle: lastUpdateIdle, inGame: lastInGame })"));
  assert.ok(main.includes("autoUpdater.autoInstallOnAppQuit = uui.installOnQuit("));
  assert.ok(main.includes('updatePrompt.dispatch({ type: "check", manual: true })'));
  assert.ok(main.includes('"download-progress"'));
  assert.ok(main.includes('"update-not-available"'));
  assert.ok(main.includes("update_prompt_preload.js"));
  assert.ok(!/quitAndInstall\([^)]*\)[^;]*;\s*\/\/ prompt/.test(main));
});

// --- REL-4 feed files: beta -> beta.yml, stable -> latest.yml ------------------
// C38 measured a 1.0.0-beta.1 build emitting only latest.yml: electron-builder
// 26 never infers the channel for the github provider and skips
// generateUpdatesFilesForAllChannels there. electron-builder.yml therefore sets
// publish.channel to the ${channel} macro; these tests pin both halves.

const BUILDER_YML_SRC = fs.readFileSync(path.join(__dirname, "..", "electron-builder.yml"), "utf8");

// One space then the rest of the line: a single way to consume any indented
// line (the old `[ ]+.*` let the spaces split between the two pieces, which
// backtracks exponentially over a run of whitespace-only lines).
const PUBLISH_BLOCK_RE = /^publish:\n((?:[ ].*\n|\n)+?)(?=^\S)/m;

function publishBlock(src) {
  const m = PUBLISH_BLOCK_RE.exec(src + "\nEND\n");
  return m ? m[1] : "";
}

test("publishBlock: same accept and reject set, bounded time on hostile input", () => {
  assert.strictEqual(publishBlock("publish:\n  a: 1\n\n  b: 2\nnext: 3\n"), "  a: 1\n\n  b: 2\n");
  assert.strictEqual(publishBlock("publish:\n  a: 1\n"), "  a: 1\n\n");
  assert.strictEqual(publishBlock("publish:\nnext: 3\n"), "");
  assert.strictEqual(publishBlock("other:\n  a: 1\n"), "");
  assert.strictEqual(publishBlock("  publish:\n  a: 1\n"), "");
  // Time the bare regex (no END sentinel, so it must fail) on whitespace-only
  // lines. Compare growth, not seconds: 10 more lines is ~1000x on the old
  // pattern and ~1x on this one, whatever the box load.
  const time = (n) => {
    const s = "publish:\n" + "  \n".repeat(n) + "  x";
    let best = Infinity;
    for (let i = 0; i < 3; i++) {
      const t0 = performance.now();
      PUBLISH_BLOCK_RE.exec(s);
      best = Math.min(best, performance.now() - t0);
    }
    return best;
  };
  const small = time(14);
  const big = time(24);
  assert.ok(big < small * 20 + 50, `hostile growth small=${small}ms big=${big}ms`);
});

test("feedChannel: stable reads latest.yml, beta reads beta.yml, junk is stable", () => {
  for (const [ch, feed] of Object.entries(CHANNEL_TABLE.feed)) {
    assert.strictEqual(upd.feedChannel(ch), feed, ch);
  }
  assert.strictEqual(upd.feedChannel("dev"), "beta");
  assert.strictEqual(upd.feedChannel("nightly"), "latest");
  assert.strictEqual(upd.feedChannel(null), "latest");
});

test("feedFileForVersion: the shared table (prerelease id, else latest)", () => {
  for (const [version, file] of CHANNEL_TABLE.feed_file_for_version) {
    assert.strictEqual(upd.feedFileForVersion(version), file, version);
  }
  for (const [ch, feed] of Object.entries(CHANNEL_TABLE.feed)) {
    const v = ch === "beta" ? "1.0.0-beta.1" : "1.0.0";
    assert.strictEqual(upd.feedFileForVersion(v), feed + ".yml", ch);
  }
});

test("electron-builder.yml: publish.channel is the ${channel} macro, github provider", () => {
  const block = publishBlock(BUILDER_YML_SRC);
  assert.match(block, /^\s+provider: github$/m);
  assert.match(block, /^\s+channel: \$\{channel\}$/m);
  // the per-channel switch stays (harmless for github, used by other providers)
  assert.match(BUILDER_YML_SRC, /^generateUpdatesFilesForAllChannels: true$/m);
  // no second builder config: a package.json "build" block would merge
  const pkg = JSON.parse(fs.readFileSync(path.join(__dirname, "..", "package.json"), "utf8"));
  assert.strictEqual(pkg.build, undefined);
});

test("main.js: the updater reads the channel's feed and keeps downgrade off", () => {
  const main = fs.readFileSync(path.join(__dirname, "..", "src", "main.js"), "utf8");
  const fn = /function aimUpdaterFeed\(\) \{([\s\S]*?)\n\}/.exec(main);
  assert.ok(fn, "aimUpdaterFeed defined");
  assert.match(fn[1], /autoUpdater\.channel = upd\.feedChannel\(updateChannel\);/);
  assert.match(fn[1], /autoUpdater\.allowDowngrade = false;/);
  assert.ok(fn[1].indexOf("channel =") < fn[1].indexOf("allowDowngrade"), "downgrade reset after the setter");
  assert.strictEqual((main.match(/aimUpdaterFeed\(\); \/\/ REL-4/g) || []).length, 2);
});

// Drives the INSTALLED electron-builder (app-builder-lib getPublishConfigs +
// createUpdateInfoTasks) over the real electron-builder.yml publish block.
// Skips where node_modules is absent (a fresh worktree); run it with
// NODE_PATH pointing at an installed rc-shell/node_modules to measure.
let abl = null;
try {
  abl = {
    pm: require("app-builder-lib/out/publish/PublishManager"),
    uib: require("app-builder-lib/out/publish/updateInfoBuilder"),
    mx: require("app-builder-lib/out/util/macroExpander"),
    core: require("app-builder-lib/out/core"),
    yaml: require("js-yaml"),
    ver: require("app-builder-lib/package.json").version,
  };
} catch (_) { abl = null; }

test("electron-builder (installed): 1.0.0-beta.1 -> beta.yml, 1.0.0 -> latest.yml",
  { skip: abl ? false : "app-builder-lib not installed here" }, async () => {
    const cfg = abl.yaml.load(BUILDER_YML_SRC);
    for (const [version, want] of CHANNEL_TABLE.feed_file_for_version) {
      const pre = /-([0-9A-Za-z-]+)/.exec(version);
      const appInfo = { version, channel: pre ? pre[1] : null, productName: "x",
        sanitizedProductName: "x", productFilename: "x", buildVersion: version, id: "x", companyName: null };
      const info = { config: cfg, appInfo, metadata: { dependencies: { "electron-updater": "6.8.11" } } };
      const packager = {
        config: cfg, info, appInfo, platform: abl.core.Platform.WINDOWS,
        platformSpecificBuildOptions: {}, expandMacro: (s, arch) => abl.mx.expandMacro(s, arch, appInfo),
        getResource: async () => null,
      };
      const configs = await abl.pm.getPublishConfigs(packager, null, null, false);
      const tasks = await abl.uib.createUpdateInfoTasks({
        packager, target: { outDir: "out" }, file: "Amberstone-Setup.exe", arch: null,
        safeArtifactName: null, updateInfo: { sha512: "x" } }, configs);
      const names = tasks.map((t) => path.basename(t.file));
      assert.deepStrictEqual(names, [want], version + " (app-builder-lib " + abl.ver + ")");
    }
  });
