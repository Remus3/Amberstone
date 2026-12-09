// rc-gep/test/packaging.test.mjs
//
// s185 C41 (REL-6, ADR-021 D1): the ow-electron-builder config in
// rc-gep/package.json must stay in step with the code it packages. Pins:
//   - the declared GEP game ids equal src/features.js (TFT 28164 + 28162,
//     League 5426, League launcher 10902 with end_game only);
//   - the win icon path exists and is the RC-original .ico;
//   - the files list ships src/, renderer/ and src/preload.cjs (the consent
//     preload) and ships no test, README, spool or credential file;
//   - the version equals core/version.py RC_VERSION (REL-1 single source);
//   - asar on, productName "Amberstone", committed config never opts out of
//     Overwolf signing (requireSigning false is a CLI-only staging override).
// Run: node --test
//
// ASCII only.

import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import {
  TFT_GAME_IDS,
  LOL_GAME_IDS,
  LOL_LAUNCHER_GAME_ID,
  LOL_LAUNCHER_FEATURES,
} from "../src/features.js";
import { RENDERER_INDEX, PRELOAD_PATH } from "../src/window.js";

const GEP_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const REPO_ROOT = path.resolve(GEP_ROOT, "..");
const PKG = JSON.parse(fs.readFileSync(path.join(GEP_ROOT, "package.json"), "utf8"));
const BUILD = PKG.build;

// --- a minimal electron-builder `files` matcher ------------------------------
// electron-builder applies the patterns in order: a file ships when the last
// pattern that matches it is a positive one. Only `**` and `*` are used in
// package.json, so a small glob-to-regex translation is exact for this list.
function globToRegExp(glob) {
  let re = "";
  for (let i = 0; i < glob.length; i += 1) {
    const c = glob[i];
    if (c === "*" && glob[i + 1] === "*") {
      // "**/" matches zero or more directories; a trailing "**" matches all.
      if (glob[i + 2] === "/") {
        re += "(?:.*/)?";
        i += 2;
      } else {
        re += ".*";
        i += 1;
      }
    } else if (c === "*") {
      re += "[^/]*";
    } else if ("\\^$+?.()|{}[]".includes(c)) {
      re += "\\" + c;
    } else {
      re += c;
    }
  }
  return new RegExp("^" + re + "$");
}

function ships(relPath, patterns) {
  let included = false;
  for (const p of patterns) {
    const negated = p.startsWith("!");
    const rx = globToRegExp(negated ? p.slice(1) : p);
    if (rx.test(relPath)) included = !negated;
  }
  return included;
}

// Every file under rc-gep/, minus install and build output.
function walk(dir, out = []) {
  for (const ent of fs.readdirSync(dir, { withFileTypes: true })) {
    if (["node_modules", "dist", "out", ".git"].includes(ent.name)) continue;
    const full = path.join(dir, ent.name);
    if (ent.isDirectory()) walk(full, out);
    else out.push(path.relative(GEP_ROOT, full).split(path.sep).join("/"));
  }
  return out;
}
const ALL_FILES = walk(GEP_ROOT);
const SHIPPED = ALL_FILES.filter((f) => ships(f, BUILD.files));

test("matcher positive control: a pattern list with no negation ships a test file", () => {
  assert.equal(ships("test/x.test.mjs", ["test/**"]), true);
  assert.equal(ships("test/x.test.mjs", ["test/**", "!**/*.test.*"]), false);
  assert.equal(ships("src/a.js", ["src/**/*"]), true);
  assert.equal(ships("renderer/data/mock_data.js", ["renderer/**/*"]), true);
});

test("the walk found the tree (an empty enumeration would pass vacuously)", () => {
  assert.ok(ALL_FILES.includes("src/main.js"));
  assert.ok(ALL_FILES.some((f) => f.startsWith("test/")));
  assert.ok(SHIPPED.length >= 10, "shipped " + SHIPPED.length);
});

test("declared GEP game ids equal src/features.js", () => {
  const games = PKG.amberstone && PKG.amberstone.gepGames;
  assert.ok(games, "package.json amberstone.gepGames missing");
  assert.deepEqual(games.tft, [...TFT_GAME_IDS]);
  assert.deepEqual(games.tft, [28164, 28162]);
  assert.deepEqual(games.lol, [...LOL_GAME_IDS]);
  assert.deepEqual(games.lol, [5426]);
  assert.equal(games.lolLauncher.id, LOL_LAUNCHER_GAME_ID);
  assert.equal(games.lolLauncher.id, 10902);
  assert.deepEqual(games.lolLauncher.features, [...LOL_LAUNCHER_FEATURES]);
  assert.deepEqual(games.lolLauncher.features, ["end_game"]);
});

test("Overwolf packages request GEP only", () => {
  assert.deepEqual(PKG.overwolf.packages, ["gep"]);
});

test("win icon path exists and is the RC-original .ico", () => {
  const icon = BUILD.win.icon;
  assert.equal(typeof icon, "string");
  assert.match(icon, /\.ico$/);
  const resolved = path.resolve(GEP_ROOT, icon);
  assert.ok(fs.existsSync(resolved), "icon missing: " + resolved);
  assert.equal(resolved, path.join(REPO_ROOT, "rc-shell", "assets", "icon.ico"));
  // ICO header: reserved 0, type 1.
  const head = fs.readFileSync(resolved).subarray(0, 4);
  assert.deepEqual([...head], [0, 0, 1, 0]);
});

test("files ships src, renderer and the consent preload", () => {
  for (const f of ALL_FILES) {
    if (f.startsWith("src/") || f.startsWith("renderer/")) {
      assert.ok(SHIPPED.includes(f), "not shipped: " + f);
    }
  }
  assert.ok(SHIPPED.includes("src/preload.cjs"));
  assert.ok(SHIPPED.includes("src/main.js"));
  assert.ok(SHIPPED.includes("package.json"));
  // The paths window.js loads at runtime are inside the shipped set.
  const rel = (p) => path.relative(GEP_ROOT, p).split(path.sep).join("/");
  assert.ok(SHIPPED.includes(rel(PRELOAD_PATH)), rel(PRELOAD_PATH));
  assert.ok(SHIPPED.includes(rel(RENDERER_INDEX)), rel(RENDERER_INDEX));
});

test("files excludes tests, docs, spool and credentials", () => {
  for (const f of SHIPPED) {
    assert.equal(f.startsWith("test/"), false, f);
    assert.doesNotMatch(f, /\.test\./, f);
    assert.doesNotMatch(f, /README\.md$/, f);
    assert.doesNotMatch(f, /(^|\/)spool\//, f);
    assert.doesNotMatch(f, /\.jsonl$/, f);
    assert.doesNotMatch(f, /\.rc-token$|credentials/, f);
    assert.notEqual(f, ".gitignore");
  }
  // The negations still fire for files that do not exist in the tree today.
  for (const f of ["src/x.test.js", "renderer/a.js.map", "spool/events.jsonl",
    ".rc-token", "src/ow.credentials.json"]) {
    assert.equal(ships(f, BUILD.files), false, f);
  }
});

test("version equals core/version.py RC_VERSION", () => {
  const src = fs.readFileSync(path.join(REPO_ROOT, "core", "version.py"), "utf8");
  const m = src.match(/^RC_VERSION\s*=\s*"([^"]+)"/m);
  assert.ok(m, "RC_VERSION not found");
  assert.equal(PKG.version, m[1]);
  // No build-config override of the package.json version.
  assert.equal("buildVersion" in BUILD, false);
  assert.equal("extraMetadata" in BUILD, false);
});

test("asar on, product name Amberstone, NSIS x64, never publishes", () => {
  assert.equal(BUILD.asar, true);
  assert.equal(BUILD.productName, "Amberstone");
  assert.equal(PKG.productName, "Amberstone");
  assert.equal(typeof BUILD.appId, "string");
  assert.notEqual(BUILD.appId, "com.amberstone.shell", "must not collide with rc-shell");
  assert.equal(PKG.author.name, "Amberstone");
  const target = BUILD.win.target[0];
  assert.equal(target.target, "nsis");
  assert.deepEqual(target.arch, ["x64"]);
  assert.equal("publish" in BUILD, false);
  for (const s of ["pack:dir", "build:ow-electron"]) {
    assert.match(PKG.scripts[s], /--publish=never/, s);
  }
});

test("committed config never opts out of Overwolf signing", () => {
  const ow = BUILD.overwolf || {};
  assert.notEqual(ow.requireSigning, false);
  for (const s of Object.values(PKG.scripts)) {
    assert.doesNotMatch(s, /requireSigning|OW_REQUIRE_SIGNING/);
  }
});

test("ow-electron is a devDependency and the runtime imports 'electron'", () => {
  assert.equal((PKG.dependencies || {})["@overwolf/ow-electron"], undefined);
  assert.ok(PKG.devDependencies["@overwolf/ow-electron"]);
  assert.ok(PKG.devDependencies["@overwolf/ow-electron-builder"]);
  // The npm wrapper's main export is the binary PATH; importing it at runtime
  // yields no app object (and the packaged asar does not carry it).
  for (const f of SHIPPED.filter((x) => /\.(m?js|cjs)$/.test(x))) {
    const text = fs.readFileSync(path.join(GEP_ROOT, f), "utf8");
    assert.doesNotMatch(text, /(import\(|from |require\()\s*["']@overwolf\/ow-electron["']/, f);
  }
});
