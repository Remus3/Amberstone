// lolmath all-champion build sweep (headless). Writes lolmath_sweep.json.
//
// Usage: node sweep.mjs [limitN] [--patch=<label>]
//   limitN   optional positive integer, for a smoke test. A limited run writes
//            to <os tmpdir>/lolmath_sweep.smoke.json and never touches the
//            tracked snapshot next to this file.
//   --patch  the game patch the sweep was scraped at (e.g. 26.21 or 16.21.1),
//            recorded as patch_label. Omitted = "unlabelled".
// Env: RC_CHROMIUM_EXE optional browser executable; unset = playwright's own
// bundled chromium for the installed playwright revision.
//
// Exit codes: 0 written, 1 sweep failed / refused to write, 2 bad arguments.
//
// Hardened by lane 8 true-audit S144-T-1906..1913 (tests: sweep.test.mjs, gated
// by tests/test_lolmath_sweep_node_suite.py). playwright is imported lazily in
// main() so the helpers below import and test without node_modules.
import { renameSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const SNAPSHOT_NAME = 'lolmath_sweep.json';
export const SMOKE_NAME = 'lolmath_sweep.smoke.json';
const CONC = 5;
const SLUG_RE = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const PATCH_RE = /^[0-9]{1,3}\.[0-9]{1,3}(\.[0-9]{1,4})?$/;
const USAGE = 'usage: node sweep.mjs [limitN] [--patch=<label>]';

export class UsageError extends Error {}

// Parse argv (without node and the script). Throws UsageError naming the bad
// part; never falls back to a full sweep on a malformed limit (S144-T-1909).
export function parseArgs(argv) {
  let limit = 0;
  let patch = 'unlabelled';
  let sawLimit = false;
  for (const arg of argv) {
    if (typeof arg === 'string' && arg.startsWith('--patch=')) {
      const label = arg.slice('--patch='.length);
      if (!PATCH_RE.test(label)) {
        throw new UsageError(`bad --patch label ${JSON.stringify(label)} (want e.g. 26.21); ${USAGE}`);
      }
      patch = label;
    } else if (!sawLimit && typeof arg === 'string' && !arg.startsWith('--')) {
      if (!/^[1-9][0-9]{0,3}$/.test(arg)) {
        throw new UsageError(`bad limit ${JSON.stringify(arg)} (want a positive integer); ${USAGE}`);
      }
      limit = Number(arg);
      sawLimit = true;
    } else {
      throw new UsageError(`unknown argument ${JSON.stringify(arg)}; ${USAGE}`);
    }
  }
  return { limit, patch };
}

// Where the snapshot goes. fileURLToPath decodes %20 and keeps the path
// absolute; URL.pathname did neither (S144-T-1906). A smoke run goes to the
// temp dir so it can never clobber the tracked snapshot (S144-T-1910).
export function outputPathFor({ limit }, moduleUrl = import.meta.url) {
  if (limit) return join(tmpdir(), SMOKE_NAME);
  return fileURLToPath(new URL(`./${SNAPSHOT_NAME}`, moduleUrl));
}

// Browser executable: an explicit override, else playwright's own resolution
// (never a hard-coded revision directory, S144-T-1911).
export function resolveChromiumExe(env) {
  const exe = typeof env.RC_CHROMIUM_EXE === 'string' ? env.RC_CHROMIUM_EXE.trim() : '';
  return exe || undefined;
}

// Roster slugs from the index page's hrefs: only /itemop/<slug>/ links whose
// slug is a plain lower-case token, de-duplicated in first-seen order
// (S144-T-1912). Anything else never reaches the next page.goto.
export function cleanSlugs(hrefs) {
  const out = [];
  const seen = new Set();
  for (const href of Array.isArray(hrefs) ? hrefs : []) {
    if (typeof href !== 'string') continue;
    const m = href.match(/\/itemop\/([^/]+)\/?$/);
    if (!m) continue;
    const slug = m[1].toLowerCase();
    if (!SLUG_RE.test(slug) || seen.has(slug)) continue;
    seen.add(slug);
    out.push(slug);
  }
  return out;
}

// Fold one retried row into results: replace when the retry found at least as
// many build items, append if the slug is somehow absent (the old code would
// have read results[-1] and thrown).
export function mergeRetry(results, fresh) {
  const i = results.findIndex(r => r.slug === fresh.slug);
  if (i < 0) {
    results.push(fresh);
  } else if (fresh.build_order.length >= results[i].build_order.length) {
    results[i] = fresh;
  }
  return results;
}

// Why this sweep must not be written, or null. An empty roster or a sweep with
// no ok row means the site changed shape or blocked us; writing it would
// replace a good snapshot with a useless one (S144-T-1910).
export function snapshotProblem(results, rosterSize) {
  if (!rosterSize) return 'empty roster - the index page yielded no champion slugs';
  if (results.length !== rosterSize) return `scraped ${results.length} of ${rosterSize} roster slugs`;
  if (!results.some(r => r.status === 'ok')) return 'no ok rows - every champion page failed or came back short';
  return null;
}

// The snapshot object. Shape kept to the three keys the readers
// (g2_remeasure_probe.py, g7_comp_harness.py) were written against; the
// patch label is the caller's, never a hard-coded one (S144-T-1913).
export function buildSnapshot(results, patch) {
  const sorted = [...results].sort((a, b) => a.slug.localeCompare(b.slug));
  return { patch_label: patch, count: sorted.length, results: sorted };
}

function sleepMs(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

// Atomic JSON write: serialize first, write a sibling temp file, rename over
// the target (S144-T-1907). A reader with the target open makes the Windows
// rename fail with EPERM / EACCES / EBUSY; retry a bounded few times (about
// 750 ms worst case), then raise. The temp file never survives a failure.
export function writeJsonAtomic(target, obj) {
  const body = `${JSON.stringify(obj, null, 1)}\n`;
  const tmp = `${target}.${process.pid}.tmp`;
  writeFileSync(tmp, body, { encoding: 'utf-8' });
  try {
    for (let attempt = 0; ; attempt++) {
      try {
        renameSync(tmp, target);
        return;
      } catch (e) {
        if (attempt >= 5 || !['EPERM', 'EACCES', 'EBUSY'].includes(e.code)) throw e;
        sleepMs(50 * (attempt + 1));
      }
    }
  } catch (e) {
    rmSync(tmp, { force: true });
    throw e;
  }
}

const EXTRACT = () => {
  const r = { build_order: [], enemies: [], runes: [], nyi: '' };
  const items = el => [...el.querySelectorAll('img')]
    .filter(i => /item|loot/i.test(i.src || ''))
    .map(i => (i.alt || i.title || '').trim())
    .filter(a => a && a !== 'No Item');
  let bo = [...document.querySelectorAll('*')].find(e =>
    /BUILD ORDER/i.test(e.textContent || '') &&
    e.querySelectorAll('img').length >= 5 && e.querySelectorAll('img').length <= 14);
  if (bo) r.build_order = items(bo);
  r.enemies = [...document.querySelectorAll('img')]
    .filter(i => /champion|tiles|centered/i.test(i.src || ''))
    .map(i => (i.alt || '').trim()).filter(Boolean).slice(0, 6);
  r.runes = [...document.querySelectorAll('img')]
    .filter(i => /perk|rune/i.test(i.src || ''))
    .map(i => (i.alt || '').trim()).filter(Boolean).slice(0, 9);
  const bt = document.body.innerText || '';
  const m = bt.match(/Not Yet Implemented[\s\S]{0,400}/i);
  if (m) r.nyi = m[0].replace(/\s+/g, ' ').trim().slice(0, 400);
  return r;
};

async function scrape(ctx, slug) {
  const page = await ctx.newPage();
  try {
    await page.goto(`https://lolmath.net/itemop/${slug}/`, { waitUntil: 'domcontentloaded', timeout: 25000 });
    await page.waitForFunction(() => {
      const bo = [...document.querySelectorAll('*')].find(e =>
        /BUILD ORDER/i.test(e.textContent || '') &&
        e.querySelectorAll('img').length >= 5);
      if (!bo) return false;
      return [...bo.querySelectorAll('img')]
        .filter(i => /item|loot/i.test(i.src || '') && (i.alt || '').trim() && (i.alt || '').trim() !== 'No Item')
        .length >= 5;
    }, { timeout: 20000 }).catch(() => {});
    await page.waitForTimeout(800);
    const d = await page.evaluate(EXTRACT);
    const status = d.build_order.length >= 5 ? 'ok' : (d.build_order.length ? 'partial' : 'empty');
    process.stderr.write(`${slug}:${status}:${d.build_order.length} `);
    return { slug, status, ...d };
  } catch (e) {
    process.stderr.write(`${slug}:ERR `);
    return { slug, status: 'error', err: String(e).slice(0, 120), build_order: [], enemies: [], runes: [], nyi: '' };
  } finally {
    // A crashed context makes close() reject; that must not replace the row.
    await page.close().catch(() => {});
  }
}

export async function main(argv = process.argv.slice(2), env = process.env) {
  let opts;
  try {
    opts = parseArgs(argv);
  } catch (e) {
    if (!(e instanceof UsageError)) throw e;
    process.stderr.write(`${e.message}\n`);
    return 2;
  }
  const out = outputPathFor(opts);
  const { chromium } = await import('playwright');
  const executablePath = resolveChromiumExe(env);
  const browser = await chromium.launch({ headless: true, ...(executablePath ? { executablePath } : {}) });
  try {
    const ctx = await browser.newContext();
    // harvest roster slugs
    const idx = await ctx.newPage();
    let slugs;
    try {
      await idx.goto('https://lolmath.net/itemop/', { waitUntil: 'domcontentloaded', timeout: 25000 });
      await idx.waitForTimeout(2500);
      slugs = cleanSlugs(await idx.evaluate(() =>
        [...document.querySelectorAll('a[href*="/itemop/"]')].map(a => a.getAttribute('href') || '')));
    } finally {
      await idx.close().catch(() => {});
    }
    if (opts.limit) slugs = slugs.slice(0, opts.limit);
    process.stderr.write(`\nROSTER ${slugs.length} slugs\n`);

    const results = [];
    let i = 0;
    async function worker() {
      while (i < slugs.length) {
        const s = slugs[i++];
        results.push(await scrape(ctx, s));
      }
    }
    await Promise.all(Array.from({ length: CONC }, worker));
    // retry pass: re-scrape any non-ok once
    const bad = results.filter(r => r.status !== 'ok').map(r => r.slug);
    if (bad.length) {
      process.stderr.write(`\nRETRY ${bad.length}: ${bad.join(',')}\n`);
      for (const s of bad) mergeRetry(results, await scrape(ctx, s));
    }
    const problem = snapshotProblem(results, slugs.length);
    if (problem) {
      process.stderr.write(`\nREFUSED to write ${out}: ${problem}\n`);
      return 1;
    }
    writeJsonAtomic(out, buildSnapshot(results, opts.patch));
    process.stderr.write(`\nWROTE ${out} (${results.length})\n`);
    return 0;
  } finally {
    await browser.close().catch(() => {});
  }
}

const invoked = process.argv[1] ? pathToFileURL(resolve(process.argv[1])).href : '';
if (invoked === import.meta.url) {
  main().then(
    code => { process.exitCode = code; },
    e => {
      process.stderr.write(`\nsweep failed: ${String((e && e.stack) || e).slice(0, 2000)}\n`);
      process.exitCode = 1;
    },
  );
}
