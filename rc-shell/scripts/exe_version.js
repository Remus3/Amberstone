// rc-shell/scripts/exe_version.js - s185 C45b (ADR-021 D2): the exe version
// resource after electron-builder.
//
// D2: the Windows FileVersion holds four numeric parts and the full semver
// belongs in ProductVersion. electron-builder 26.18 (app-builder-lib
// winPackager signAndEditResources -> util/resEdit) writes FileVersion =
// buildVersion and passes ProductVersion through resedit setProductVersion,
// which rewrites the STRING to four numeric parts too, and no config key
// reaches that string. So tools/build_shell.py runs this after the --dir
// pack and before the installer is made from the packed folder:
//
//   node scripts/exe_version.js <exe> --file-version 1.0.0.2001 --product-version 1.0.0-beta.1
//   node scripts/exe_version.js <exe> --file-version ... --product-version ... --check
//
// Write: fixed FileVersion and ProductVersion = the numeric form (the fixed
// fields hold numbers only); strings FileVersion = numeric, ProductVersion =
// semver. The file is replaced atomically (tmp + rename). Check: exit 1 when
// any of the four differs. Both print one JSON line of what the exe holds.
// Build-time only: not in electron-builder `files`, so it never ships in the
// asar. resedit is app-builder-lib's own dependency (no new install).
"use strict";

const fs = require("fs");
const path = require("path");

const NUMERIC_RE = /^\d{1,5}\.\d{1,5}\.\d{1,5}\.\d{1,5}$/;
const SEMVER_RE = /^[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?$/;

function parseArgs(argv) {
  const out = { exe: null, fileVersion: null, productVersion: null, check: false };
  for (let i = 0; i < argv.length; i += 1) {
    const a = argv[i];
    if (a === "--file-version") {
      out.fileVersion = argv[(i += 1)];
    } else if (a === "--product-version") {
      out.productVersion = argv[(i += 1)];
    } else if (a === "--check") {
      out.check = true;
    } else if (!out.exe) {
      out.exe = a;
    } else {
      throw new Error("unexpected argument " + JSON.stringify(a));
    }
  }
  if (!out.exe || !NUMERIC_RE.test(out.fileVersion || "") || !SEMVER_RE.test(out.productVersion || "")) {
    throw new Error("usage: exe_version.js <exe> --file-version N.N.N.N --product-version X.Y.Z[-pre] [--check]");
  }
  return out;
}

function fixedString(ms, ls) {
  return [ms >>> 16, ms & 0xffff, ls >>> 16, ls & 0xffff].join(".");
}

function load(resedit, exe) {
  const executable = resedit.NtExecutable.from(fs.readFileSync(exe));
  const res = resedit.NtExecutableResource.from(executable);
  const vis = resedit.Resource.VersionInfo.fromEntries(res.entries);
  if (vis.length === 0) {
    throw new Error("no version resource in " + exe);
  }
  const vi = vis[0];
  const langs = vi.getAllLanguagesForStringValues();
  const lang = langs.length > 0 ? langs[0] : { lang: 0x0409, codepage: 1200 };
  return { executable, res, vi, lang };
}

function read(vi, lang) {
  const strings = vi.getStringValues(lang);
  return {
    FileVersion: strings.FileVersion,
    ProductVersion: strings.ProductVersion,
    fixedFileVersion: fixedString(vi.fixedInfo.fileVersionMS, vi.fixedInfo.fileVersionLS),
    fixedProductVersion: fixedString(vi.fixedInfo.productVersionMS, vi.fixedInfo.productVersionLS),
  };
}

function expected(opts) {
  return {
    FileVersion: opts.fileVersion,
    ProductVersion: opts.productVersion,
    fixedFileVersion: opts.fileVersion,
    fixedProductVersion: opts.fileVersion,
  };
}

function mismatches(have, want) {
  return Object.keys(want).filter((k) => have[k] !== want[k]);
}

function run(argv, resedit) {
  const opts = parseArgs(argv);
  const exe = path.resolve(opts.exe);
  const want = expected(opts);
  let { executable, res, vi, lang } = load(resedit, exe);
  if (!opts.check) {
    vi.setFileVersion(opts.fileVersion, lang.lang);
    vi.setProductVersion(opts.fileVersion, lang.lang);
    vi.setStringValues(lang, { FileVersion: opts.fileVersion, ProductVersion: opts.productVersion });
    vi.outputToResourceEntries(res.entries);
    res.outputResource(executable);
    const tmp = exe + ".tmp";
    fs.writeFileSync(tmp, Buffer.from(executable.generate()));
    fs.renameSync(tmp, exe);
    ({ vi, lang } = load(resedit, exe));
  }
  const have = read(vi, lang);
  const bad = mismatches(have, want);
  return { have, bad };
}

if (require.main === module) {
  try {
    const { have, bad } = run(process.argv.slice(2), require("resedit"));
    process.stdout.write(JSON.stringify(have) + "\n");
    if (bad.length) {
      process.stderr.write("exe_version: mismatch in " + bad.join(", ") + "\n");
      process.exit(1);
    }
  } catch (err) {
    process.stderr.write("exe_version: " + (err && err.message ? err.message : String(err)) + "\n");
    process.exit(2);
  }
}

module.exports = { parseArgs, run, expected, mismatches, fixedString };
