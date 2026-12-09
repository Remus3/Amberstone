// rc-gep/test/window.test.mjs
//
// RM-2154: the desktop window factory, driven with a FAKE BrowserWindow and a
// fake shell (no Electron install). Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import { existsSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

import {
  PRELOAD_PATH,
  RENDERER_INDEX,
  WINDOW_SIZE,
  createDesktopWindow,
  desktopWindowOptions,
  isAllowedExternal,
} from "../src/window.js";

class FakeWindow extends EventEmitter {
  constructor(opts) {
    super();
    this.opts = opts;
    this.loaded = null;
    this.shown = false;
    this.openHandler = null;
    const contents = new EventEmitter();
    contents.setWindowOpenHandler = (fn) => {
      this.openHandler = fn;
    };
    this.webContents = contents;
    FakeWindow.last = this;
  }
  loadFile(p) {
    this.loaded = p;
  }
  show() {
    this.shown = true;
  }
}

function fakeShell() {
  const opened = [];
  return { opened, openExternal: (u) => opened.push(u) };
}

test("window options: 1920x1080 baseline, 1280x720 floor, locked-down renderer", () => {
  const o = desktopWindowOptions();
  assert.equal(o.width, 1920);
  assert.equal(o.height, 1080);
  assert.equal(o.minWidth, 1280);
  assert.equal(o.minHeight, 720);
  assert.deepEqual({ ...WINDOW_SIZE }, { width: 1920, height: 1080, minWidth: 1280, minHeight: 720 });
  assert.equal(o.webPreferences.contextIsolation, true);
  assert.equal(o.webPreferences.nodeIntegration, false);
  assert.equal(o.webPreferences.sandbox, true);
  assert.equal(o.show, false);
});

test("window preload is the sandboxed CommonJS privacy bridge and exists on disk", () => {
  const o = desktopWindowOptions();
  assert.equal(o.webPreferences.preload, PRELOAD_PATH);
  assert.ok(PRELOAD_PATH.endsWith(".cjs"), "a sandboxed preload must be CommonJS");
  assert.ok(existsSync(PRELOAD_PATH), "preload exists on disk");
});

test("createDesktopWindow loads the renderer and shows on ready-to-show", () => {
  const shell = fakeShell();
  const win = createDesktopWindow({ BrowserWindow: FakeWindow, shell });
  assert.equal(win, FakeWindow.last);
  assert.equal(win.loaded, RENDERER_INDEX);
  assert.ok(existsSync(RENDERER_INDEX), "renderer index exists on disk");
  assert.equal(win.shown, false);
  win.emit("ready-to-show");
  assert.equal(win.shown, true);
});

test("new windows are always denied; only amberstone.lol opens, externally", () => {
  const shell = fakeShell();
  const win = createDesktopWindow({ BrowserWindow: FakeWindow, shell });
  assert.deepEqual(win.openHandler({ url: "https://amberstone.lol/privacy" }), { action: "deny" });
  assert.deepEqual(win.openHandler({ url: "https://evil.example/x" }), { action: "deny" });
  assert.deepEqual(shell.opened, ["https://amberstone.lol/privacy"]);
});

test("will-navigate is always prevented", () => {
  const shell = fakeShell();
  const win = createDesktopWindow({ BrowserWindow: FakeWindow, shell });
  let prevented = 0;
  const ev = { preventDefault: () => (prevented += 1) };
  win.webContents.emit("will-navigate", ev, "https://amberstone.lol/terms");
  const foreign = pathToFileURL(path.join(os.tmpdir(), "elsewhere", "page.html")).href;
  assert.notEqual(foreign, pathToFileURL(RENDERER_INDEX).href, "foreign file is not the renderer");
  win.webContents.emit("will-navigate", ev, foreign);
  assert.equal(prevented, 2);
  assert.deepEqual(shell.opened, ["https://amberstone.lol/terms"]);
});

test("isAllowedExternal is a strict prefix allow-list", () => {
  assert.equal(isAllowedExternal("https://amberstone.lol/terms"), true);
  assert.equal(isAllowedExternal("https://amberstone.lol.evil.example/"), false);
  assert.equal(isAllowedExternal("http://amberstone.lol/"), false);
  assert.equal(isAllowedExternal(null), false);
});
