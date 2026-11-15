// ops/audit/lolmath_ds_sweep/sweep.test.mjs
//
// Behaviour tests for the lolmath all-champion build sweep (sweep.mjs). Run
// with `node --test`; gated in pytest by tests/test_lolmath_sweep_node_suite.py.
//
// Lane 8 true-audit (S144-T-1906..1913). Before this audit sweep.mjs had no
// test and could not even be imported without playwright installed (a
// top-level `import { chromium } from 'playwright'`), so every helper below
// was untestable. Measured defects pinned here:
//  - the output path came from URL.pathname, which is percent-encoded: in a
//    checkout whose path holds a space it named the "%20"-encoded spelling,
//    a directory that does not exist, so a full sweep scraped every champion
//    and then died with ENOENT on the write (S144-T-1906);
//  - the tracked snapshot was written in place, non-atomically (S144-T-1907);
//  - a malformed limit ("abc", "-3", "2.5") silently ran a full sweep or
//    dropped champions from the end of the roster (S144-T-1909);
//  - a smoke run (`node sweep.mjs 3`) overwrote the tracked 172-champion
//    snapshot with 3 rows, and an empty roster (index page re-shaped)
//    overwrote it with zero rows (S144-T-1910);
//  - the chromium path was hard-coded to one playwright revision
//    (chromium-1217) under LOCALAPPDATA, "undefined\\ms-playwright..." on a
//    host without it (S144-T-1911);
//  - slugs harvested from remote hrefs went unvalidated into the next URL
//    (S144-T-1912);
//  - every snapshot was labelled patch '26.12' whatever patch it was scraped
//    at (S144-T-1913).

import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';

import {
  SNAPSHOT_NAME,
  buildSnapshot,
  cleanSlugs,
  mergeRetry,
  outputPathFor,
  parseArgs,
  resolveChromiumExe,
  snapshotProblem,
  writeJsonAtomic,
} from './sweep.mjs';

// ---- S144-T-1906: output path ------------------------------------------

test('output path decodes a space in the checkout path (no %20)', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath sweep '));
  try {
    const moduleUrl = pathToFileURL(join(dir, 'sweep.mjs')).href;
    assert.match(moduleUrl, /%20/, 'precondition: the module URL is percent-encoded');
    const out = outputPathFor({ limit: 0 }, moduleUrl);
    assert.equal(out, join(dir, SNAPSHOT_NAME));
    assert.doesNotMatch(out, /%20/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('the full-sweep output path is absolute, next to the module', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-abs-'));
  try {
    const out = outputPathFor({ limit: 0 }, pathToFileURL(join(dir, 'sweep.mjs')).href);
    assert.equal(out, join(dir, 'lolmath_sweep.json'));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- S144-T-1910: a smoke run never targets the tracked snapshot -------

test('a limited (smoke) run writes to the temp dir, never the tracked snapshot', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-smoke-'));
  try {
    const moduleUrl = pathToFileURL(join(dir, 'sweep.mjs')).href;
    const out = outputPathFor({ limit: 3 }, moduleUrl);
    assert.notEqual(out, join(dir, SNAPSHOT_NAME));
    assert.equal(out, join(tmpdir(), 'lolmath_sweep.smoke.json'));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('snapshotProblem refuses an empty roster', () => {
  assert.match(snapshotProblem([], 0), /roster/);
});

test('snapshotProblem refuses a sweep with no ok rows', () => {
  const rows = [
    { slug: 'a', status: 'error', build_order: [] },
    { slug: 'b', status: 'partial', build_order: ['X'] },
  ];
  assert.match(snapshotProblem(rows, 2), /ok/);
});

test('snapshotProblem refuses a result count that does not match the roster', () => {
  const rows = [{ slug: 'a', status: 'ok', build_order: ['1', '2', '3', '4', '5'] }];
  assert.match(snapshotProblem(rows, 2), /1 of 2/);
});

test('snapshotProblem accepts a sweep with at least one ok row per roster slug', () => {
  const rows = [
    { slug: 'a', status: 'ok', build_order: ['1', '2', '3', '4', '5'] },
    { slug: 'b', status: 'partial', build_order: ['1'] },
  ];
  assert.equal(snapshotProblem(rows, 2), null);
});

// ---- S144-T-1909 / S144-T-1913: argument validation --------------------

test('parseArgs: no arguments is a full, unlabelled sweep', () => {
  assert.deepEqual(parseArgs([]), { limit: 0, patch: 'unlabelled' });
});

test('parseArgs: a positive integer limit and a patch label', () => {
  assert.deepEqual(parseArgs(['3', '--patch=26.21']), { limit: 3, patch: '26.21' });
  assert.deepEqual(parseArgs(['--patch=16.21.1']), { limit: 0, patch: '16.21.1' });
});

for (const bad of ['abc', '-3', '2.5', '0', '3x', '', '1e3', '0x10']) {
  test(`parseArgs rejects the limit ${JSON.stringify(bad)}`, () => {
    assert.throws(() => parseArgs([bad]), /limit/);
  });
}

for (const bad of ['--patch=', '--patch=latest', '--patch=26', '--patch=26.21;rm']) {
  test(`parseArgs rejects ${JSON.stringify(bad)}`, () => {
    assert.throws(() => parseArgs([bad]), /patch/);
  });
}

test('parseArgs rejects an unknown flag and a second positional', () => {
  assert.throws(() => parseArgs(['--force']), /unknown/);
  assert.throws(() => parseArgs(['3', '4']), /unknown/);
});

test('buildSnapshot carries the given patch label, never a hard-coded one', () => {
  const snap = buildSnapshot([{ slug: 'b' }, { slug: 'a' }], '26.21');
  assert.equal(snap.patch_label, '26.21');
  assert.equal(snap.count, 2);
  assert.deepEqual(snap.results.map(r => r.slug), ['a', 'b']);
  assert.deepEqual(Object.keys(snap), ['patch_label', 'count', 'results']);
});

// ---- S144-T-1911: browser executable -----------------------------------

test('resolveChromiumExe uses RC_CHROMIUM_EXE when set', () => {
  assert.equal(resolveChromiumExe({ RC_CHROMIUM_EXE: '/opt/x/chrome' }), '/opt/x/chrome');
});

test('resolveChromiumExe defers to playwright when unset (no hard-coded revision)', () => {
  assert.equal(resolveChromiumExe({}), undefined);
  assert.equal(resolveChromiumExe({ LOCALAPPDATA: '<localappdata>' }), undefined);
  assert.equal(resolveChromiumExe({ RC_CHROMIUM_EXE: '   ' }), undefined);
});

// ---- S144-T-1912: slug validation --------------------------------------

test('cleanSlugs keeps valid champion slugs, lower-cased and de-duplicated', () => {
  const hrefs = ['/itemop/Aatrox/', 'https://lolmath.net/itemop/ahri', '/itemop/aatrox',
    '/itemop/kog-maw/', '/itemop/nunu_willump/'];
  assert.deepEqual(cleanSlugs(hrefs), ['aatrox', 'ahri', 'kog-maw', 'nunu_willump']);
});

test('cleanSlugs drops traversal, query, fragment, encoded and empty slugs', () => {
  const hrefs = ['/itemop/../', '/itemop/./', '/itemop/%2e%2e/', '/itemop/a?b=1',
    '/itemop/a#x', '/itemop/', '/other/aatrox/', '', null, 42, '/itemop/a b/',
    '/itemop/' + 'x'.repeat(65) + '/'];
  assert.deepEqual(cleanSlugs(hrefs), []);
});

// ---- retry merge (characterization) ------------------------------------

test('mergeRetry replaces a row only when the retry is at least as long', () => {
  const rows = [{ slug: 'a', build_order: ['1', '2'] }, { slug: 'b', build_order: [] }];
  mergeRetry(rows, { slug: 'a', build_order: ['1'] });
  assert.deepEqual(rows[0].build_order, ['1', '2']);
  mergeRetry(rows, { slug: 'b', build_order: ['1', '2', '3'] });
  assert.deepEqual(rows[1].build_order, ['1', '2', '3']);
});

test('mergeRetry appends a retried slug that is somehow missing, never writes index -1', () => {
  const rows = [{ slug: 'a', build_order: [] }];
  mergeRetry(rows, { slug: 'z', build_order: ['1'] });
  assert.equal(rows.length, 2);
  assert.equal(rows[1].slug, 'z');
  assert.equal(rows[-1], undefined);
});

// ---- S144-T-1907: atomic write ------------------------------------------

test('writeJsonAtomic replaces the target whole and leaves no temp file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-atomic-'));
  try {
    const target = join(dir, 'lolmath_sweep.json');
    writeFileSync(target, '{"old": true}');
    writeJsonAtomic(target, { patch_label: '26.21', count: 0, results: [] });
    const body = readFileSync(target, 'utf-8');
    assert.deepEqual(JSON.parse(body), { patch_label: '26.21', count: 0, results: [] });
    assert.ok(!body.includes('\r'), 'LF only');
    assert.deepEqual(readdirSync(dir), ['lolmath_sweep.json']);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('writeJsonAtomic leaves the old target intact when the write fails', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-atomic-fail-'));
  try {
    const target = join(dir, 'lolmath_sweep.json');
    writeFileSync(target, '{"old": true}');
    const cyclic = {};
    cyclic.self = cyclic;
    assert.throws(() => writeJsonAtomic(target, cyclic));
    assert.equal(readFileSync(target, 'utf-8'), '{"old": true}');
    assert.deepEqual(readdirSync(dir), ['lolmath_sweep.json']);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('writeJsonAtomic gives up on a rename that keeps failing and removes its temp file', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-atomic-rename-'));
  try {
    // The target is a non-empty directory, so every rename attempt fails.
    const target = join(dir, 'lolmath_sweep.json');
    mkdirSync(target);
    writeFileSync(join(target, 'keep.txt'), 'x');
    const t0 = Date.now();
    assert.throws(() => writeJsonAtomic(target, { a: 1 }));
    assert.ok(Date.now() - t0 < 5000, 'the retry is bounded');
    assert.deepEqual(readdirSync(dir), ['lolmath_sweep.json']);
    assert.deepEqual(readdirSync(target), ['keep.txt']);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('writeJsonAtomic never writes through a missing directory silently', () => {
  const dir = mkdtempSync(join(tmpdir(), 'lolmath-atomic-missing-'));
  try {
    assert.throws(() => writeJsonAtomic(join(dir, 'no', 'such', 'x.json'), {}), /ENOENT/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

// ---- import side effects -----------------------------------------------

test('importing the module starts no browser and needs no playwright install', async () => {
  // Reaching this line already proves it: the import above succeeded in a
  // tree with no node_modules. Re-import to be explicit.
  const mod = await import('./sweep.mjs');
  assert.equal(typeof mod.main, 'function');
});
