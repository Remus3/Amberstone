"use strict";
/**
 * Descendants of a set of root pids, computed from ONE flat machine-wide
 * process snapshot.
 *
 * Pure: the snapshot arrives as data. Nothing here shells out, and nothing here
 * enumerates a directory - the poller takes exactly one snapshot per slow tick
 * and reuses it for every repo (build contract section 3, src/poll.js).
 *
 * Defensive by construction: a real snapshot is a race against the scheduler,
 * so it routinely contains a row whose parent has already exited, and it can
 * present an apparent CYCLE once the OS reissues a pid. Both are tolerated -
 * every pid is visited at most once and the walk is depth-capped.
 *
 * Pid reuse (S144-T-1933): Windows never re-parents an orphan, so a process
 * whose parent exited keeps that dead parent's pid as its ppid. Once the OS
 * reissues the pid to a NEW process (a lane worker), the old orphan reads as
 * the new process's child. A real child cannot have started before its parent,
 * so a row whose start is EARLIER than its parent's start is not walked. The
 * check only runs when BOTH starts are known (a finite number above 0; poll.js
 * writes 0 for an unreadable CreationDate) and the parent's start is
 * unambiguous - an unknown start never drops a row.
 */

const DEFAULT_MAX_DEPTH = 8;

/** Windows pids are 32-bit (DWORD); anything above is not a pid. */
const MAX_PID = 0xffffffff;

const DIGITS = /^[0-9]+$/;

function isObject(v) {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

/**
 * A usable pid is an integer in 1..MAX_PID. A string is accepted only when it
 * is plain decimal digits - "0x10", "1e2", " 16 " and "" are junk, not pids.
 */
function pidOrNull(v) {
  let n = v;
  if (typeof v === "string") {
    if (!DIGITS.test(v)) return null;
    n = Number(v);
  }
  if (typeof n !== "number" || !Number.isInteger(n)) return null;
  if (n <= 0 || n > MAX_PID) return null;
  return n;
}

/** A start time is KNOWN only as a finite number above 0. */
function knownStart(v) {
  return typeof v === "number" && Number.isFinite(v) && v > 0 ? v : null;
}

/**
 * maxDepth: a non-negative finite number (floored) or a plain decimal string.
 * Anything else - absent, blank, junk, negative, non-finite - is the default,
 * never 0 (a blank string used to read as 0 and zero every count).
 */
function depthLimit(opts) {
  const raw = isObject(opts) ? opts.maxDepth : undefined;
  let n = raw;
  if (typeof raw === "string") {
    if (!DIGITS.test(raw)) return DEFAULT_MAX_DEPTH;
    n = Number(raw);
  }
  if (typeof n !== "number" || !Number.isFinite(n) || n < 0) return DEFAULT_MAX_DEPTH;
  return Math.floor(n);
}

/** Normalise a pid or array of pids into a de-duplicated list of usable pids. */
function rootList(rootPids) {
  const raw = Array.isArray(rootPids) ? rootPids : [rootPids];
  const out = [];
  const seen = new Set();
  for (const r of raw) {
    const pid = pidOrNull(r);
    if (pid === null || seen.has(pid)) continue;
    seen.add(pid);
    out.push(pid);
  }
  return out;
}

/**
 * One pass over the snapshot:
 *   children: ppid -> [row, ...] (rows with a usable pid AND ppid)
 *   startOf:  pid -> known start, or null when unknown or ambiguous (the pid
 *             is listed twice with different starts)
 * Junk rows are skipped.
 */
function buildIndex(snapshot) {
  const children = new Map();
  const startOf = new Map();
  if (!Array.isArray(snapshot)) return { children, startOf };
  for (const raw of snapshot) {
    if (!isObject(raw)) continue;
    const pid = pidOrNull(raw.pid);
    if (pid === null) continue;
    const start = knownStart(raw.startMs);
    if (!startOf.has(pid)) startOf.set(pid, start);
    else if (startOf.get(pid) !== start) startOf.set(pid, null);

    const ppid = pidOrNull(raw.ppid);
    if (ppid === null) continue;
    const row = {
      pid,
      ppid,
      name: typeof raw.name === "string" ? raw.name : null,
      startMs:
        typeof raw.startMs === "number" && Number.isFinite(raw.startMs)
          ? raw.startMs
          : null,
      knownStart: start,
    };
    const bucket = children.get(ppid);
    if (bucket) bucket.push(row);
    else children.set(ppid, [row]);
  }
  return { children, startOf };
}

/** BFS over a prebuilt index; roots excluded from the output. */
function walk(index, roots, maxDepth) {
  if (roots.length === 0 || maxDepth === 0) return [];
  // Seeding `visited` with the roots is what excludes them from the output AND
  // what stops a root that is also a descendant of another root from being
  // emitted twice.
  const visited = new Set(roots);
  const out = [];

  let frontier = roots;
  for (let depth = 1; depth <= maxDepth && frontier.length > 0; depth += 1) {
    const next = [];
    for (const parent of frontier) {
      const kids = index.children.get(parent);
      if (!kids) continue;
      const parentStart = index.startOf.has(parent) ? index.startOf.get(parent) : null;
      for (const kid of kids) {
        if (visited.has(kid.pid)) continue; // cycle / duplicate pid guard
        // Stale orphan of an earlier holder of the parent's pid (pid reuse).
        // Not marked visited: a second row for the same pid under another
        // parent is still judged on its own.
        if (parentStart !== null && kid.knownStart !== null && kid.knownStart < parentStart) {
          continue;
        }
        visited.add(kid.pid);
        out.push({
          pid: kid.pid,
          ppid: kid.ppid,
          name: kid.name,
          startMs: kid.startMs,
          depth,
        });
        next.push(kid.pid);
      }
    }
    frontier = next;
  }
  return out;
}

/**
 * descendants(snapshot, rootPids, { maxDepth = 8 }) -> [ row + depth ], BFS,
 * roots EXCLUDED. Cycle-safe (each pid is visited at most once), tolerant of a
 * snapshot that is missing a parent row, and pid-reuse safe (see the header).
 */
function descendants(snapshot, rootPids, opts) {
  const roots = rootList(rootPids);
  if (roots.length === 0) return [];
  const maxDepth = depthLimit(opts);
  if (maxDepth === 0) return [];
  return walk(buildIndex(snapshot), roots, maxDepth);
}

/**
 * countByRoot(snapshot, rootPids, opts) -> Map<rootPid, number>
 *
 * Each root is walked INDEPENDENTLY, so a process reachable from two roots is
 * counted under both - the number answers "how many processes hang off this
 * lane's worker", which is a per-root question. The snapshot is indexed ONCE
 * for all roots (S144-T-1936), not once per root.
 */
function countByRoot(snapshot, rootPids, opts) {
  const out = new Map();
  const roots = rootList(rootPids);
  if (roots.length === 0) return out;
  const maxDepth = depthLimit(opts);
  const index = buildIndex(snapshot);
  for (const root of roots) {
    out.set(root, walk(index, [root], maxDepth).length);
  }
  return out;
}

module.exports = { DEFAULT_MAX_DEPTH, descendants, countByRoot };
