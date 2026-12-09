// rc-shell/test/legal.test.js
//
// RM-2165: the Riot Games legal disclaimer in the shell. src/legal.js holds
// the text (pinned to docs/AMBERSTONE_PUBLIC_APP.md section 5 by
// tests/test_riot_disclaimer_surfaces_rm2165.py) and builds the options for
// the "About Amberstone" message box main.js shows. NO electron.
// Run with: npm test

"use strict";

const test = require("node:test");
const assert = require("node:assert");

const legal = require("../src/legal");

test("the disclaimer names the product and Riot's trademark line", () => {
  assert.match(legal.RIOT_DISCLAIMER, /^Amberstone isn't endorsed by Riot Games /);
  assert.match(legal.RIOT_DISCLAIMER, /registered trademarks of Riot Games, Inc\.$/);
  assert.ok(/^[\x20-\x7e]+$/.test(legal.RIOT_DISCLAIMER), "ASCII, one line");
});

test("about dialog shows the disclaimer verbatim as its detail", () => {
  const opts = legal.aboutDialogOptions("0.4.0");
  assert.strictEqual(opts.type, "info");
  assert.strictEqual(opts.title, "About Amberstone");
  assert.strictEqual(opts.message, "Amberstone Shell 0.4.0");
  assert.strictEqual(opts.detail, legal.RIOT_DISCLAIMER);
  assert.deepStrictEqual(opts.buttons, ["OK"]);
  assert.strictEqual(opts.noLink, true);
});

test("about dialog without a version still names the shell", () => {
  assert.strictEqual(legal.aboutDialogOptions("").message, "Amberstone Shell");
  assert.strictEqual(legal.aboutDialogOptions(undefined).message, "Amberstone Shell");
});
