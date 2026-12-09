// s185 C45b (ADR-021 D2): rc-shell/scripts/exe_version.js writes the exe
// version resource after electron-builder - FileVersion numeric (strings and
// both fixed fields), ProductVersion string = the full semver. The real exe
// is read back by tools/build_shell.py through the Windows VersionInfo; this
// pins the argument contract and the write order against a resedit stand-in.
"use strict";

const test = require("node:test");
const assert = require("node:assert");

const ev = require("../scripts/exe_version");

function fakeResedit(initial) {
  const state = {
    strings: { FileVersion: "1.0.0-beta.1", ProductVersion: "1.0.0.0", ...(initial || {}) },
    fixed: { fileVersionMS: 0x10000, fileVersionLS: 1, productVersionMS: 0x10000, productVersionLS: 0 },
    written: null,
  };
  const pack = (v) => {
    const [a, b, c, d] = v.split(".").map(Number);
    return [(a << 16) | b, (c << 16) | d];
  };
  const vi = {
    fixedInfo: state.fixed,
    getAllLanguagesForStringValues: () => [{ lang: 1033, codepage: 1200 }],
    getStringValues: () => ({ ...state.strings }),
    setStringValues: (_lang, values) => Object.assign(state.strings, values),
    setFileVersion: (v) => {
      [state.fixed.fileVersionMS, state.fixed.fileVersionLS] = pack(v);
      state.strings.FileVersion = v;
    },
    setProductVersion: (v) => {
      [state.fixed.productVersionMS, state.fixed.productVersionLS] = pack(v);
      state.strings.ProductVersion = v; // resedit rewrites the STRING numeric too
    },
    outputToResourceEntries: () => {},
  };
  return {
    state,
    NtExecutable: { from: () => ({ generate: () => new ArrayBuffer(4) }) },
    NtExecutableResource: { from: () => ({ entries: [], outputResource: () => {} }) },
    Resource: { VersionInfo: { fromEntries: () => [vi] } },
  };
}

test("exe_version: the argument contract refuses a non-numeric file version or a non-semver product", () => {
  assert.deepStrictEqual(ev.parseArgs(["a.exe", "--file-version", "1.0.0.2001", "--product-version", "1.0.0-beta.1"]),
    { exe: "a.exe", fileVersion: "1.0.0.2001", productVersion: "1.0.0-beta.1", check: false });
  for (const bad of [["a.exe", "--file-version", "1.0.0-beta.1", "--product-version", "1.0.0-beta.1"],
    ["a.exe", "--file-version", "1.0.0.2001", "--product-version", "1.0"],
    ["--file-version", "1.0.0.2001", "--product-version", "1.0.0"]]) {
    assert.throws(() => ev.parseArgs(bad), /usage/);
  }
});

test("exe_version: the semver ProductVersion string survives resedit's numeric rewrite", (t) => {
  const fs = require("fs");
  t.mock.method(fs, "readFileSync", () => Buffer.alloc(4));
  t.mock.method(fs, "writeFileSync", () => {});
  t.mock.method(fs, "renameSync", () => {});
  const rs = fakeResedit();
  const { have, bad } = ev.run(["x.exe", "--file-version", "1.0.0.2001", "--product-version", "1.0.0-beta.1"], rs);
  assert.deepStrictEqual(bad, []);
  assert.deepStrictEqual(have, { FileVersion: "1.0.0.2001", ProductVersion: "1.0.0-beta.1",
    fixedFileVersion: "1.0.0.2001", fixedProductVersion: "1.0.0.2001" });
});

test("exe_version: --check reports what differs and writes nothing", (t) => {
  const fs = require("fs");
  t.mock.method(fs, "readFileSync", () => Buffer.alloc(4));
  const write = t.mock.method(fs, "writeFileSync", () => {});
  const { bad } = ev.run(["x.exe", "--file-version", "1.0.0.2001", "--product-version", "1.0.0-beta.1", "--check"],
    fakeResedit());
  assert.ok(bad.includes("ProductVersion") && bad.includes("FileVersion"), bad.join(","));
  assert.strictEqual(write.mock.callCount(), 0);
});
