"use strict";
/**
 * A LIVE lane's remaining checklist (FLEET-KIT v7, MAIN order 2026-10-05 0215,
 * section 4b; FLEET-COMMON item 13 d).
 *
 * A lane writes ops/loop/control/progress/lane-<i>.json in the MAIN checkout
 * (fleet_headless.write_progress + fleet_checklist.lane_task(i)), with
 *   { task, pct, step, eta_s, status, updated, checklist: [{id, task, state, eta_s}] }
 * where checklist holds the REMAINING tasks only, in execution order.
 *
 * The rules this module enforces:
 *   - no file, unparseable, or no "checklist" array  -> status "none"
 *   - "updated" older than 2x its eta_s               -> status "stale", NO items
 *     (an undatable "updated" or a missing eta_s cannot be proven fresh, so it
 *     is stale too - a stale list must never be shown as live)
 *   - "updated" more than that window AHEAD of the clock -> "stale" too: a
 *     future stamp proves nothing about now (S144-T-1017)
 *   - an eta_s past MAX_ETA_S cannot widen the window - "stale" (S144-T-1019)
 *   - otherwise the first ITEM_CAP items in order, plus a count of the rest.
 *
 * Everything is read only in the shape the kit writes it (S144-T-1018,
 * S144-T-1022): "updated" is fleet_headless._iso, an aware datetime's
 * isoformat - YYYY-MM-DDTHH:MM[:SS[.frac]] plus Z or +-HH:MM on a real
 * calendar day (Date.parse alone also takes free-form text, reads an
 * offset-less stamp in the HOST's zone and rolls September 31 over to
 * October 1); a row is fleet_headless._checklist_rows - an id matching the
 * kit's _CHECK_ID, the task whitespace-collapsed to at most TASK_MAX chars,
 * the state to STATE_MAX, at most CHECKLIST_MAX rows. A row the kit could
 * not have written is skipped.
 *
 * Pure: the text and the clock (epoch SECONDS) arrive as parameters. No IO.
 * Rendered text is 7-bit ASCII: the kit's U+2610 box becomes "[ ]".
 */

const ITEM_CAP = 3;

/**
 * eta_s 0 is legal (a final step with nothing left to estimate). Without a
 * floor such a file would be stale the instant it was written, so the window
 * never drops below this many seconds - fleet_lanes' WRITE_GRACE_S.
 */
const MIN_STALE_WINDOW_S = 30;

const BOX = "[ ]";

// fleet_headless._checklist_rows / fleet_checklist row limits (kit v26).
const CHECK_ID = /^[A-Za-z0-9][A-Za-z0-9._-]{0,47}$/;
const TASK_MAX = 120;
const STATE_MAX = 40;
const CHECKLIST_MAX = 20;

// A lane's whole-run ETA past a day is not an ETA: it would keep a dead
// lane's list live for twice that long (S144-T-1019).
const MAX_ETA_S = 86400;
// The renderer never shows a raw number: an item ETA past 999 hours renders
// nothing rather than exponent text (S144-T-1020).
const MAX_ITEM_ETA_S = 999 * 3600;

const ISO_STAMP =
  /^(\d{4})-(\d{2})-(\d{2})T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})$/;

function isObject(v) {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function finiteOrNull(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

/** ops/loop/control/progress/lane-<i>.json - ONE named file per lane index. */
function progressRel(index) {
  return ["ops", "loop", "control", "progress", `lane-${Number(index)}.json`];
}

/**
 * "updated" is ISO 8601 with an offset (fleet_headless._iso). Epoch seconds or
 * null. The shape is gated first; Date.parse then rejects an out-of-range
 * month, hour, minute, second or offset (NaN), but V8 rolls an out-of-range
 * DAY over, so the day is checked against its month here (S144-T-1018).
 */
function parseUpdated(v) {
  if (typeof v !== "string") return null;
  const m = ISO_STAMP.exec(v);
  if (m === null) return null;
  const year = Number(m[1]);
  const month = Number(m[2]);
  const day = Number(m[3]);
  if (month >= 1 && month <= 12 && day > new Date(Date.UTC(year, month, 0)).getUTCDate()) {
    return null;
  }
  const ms = Date.parse(v);
  return Number.isFinite(ms) ? ms / 1000 : null;
}

/** Whitespace-collapsed, capped like fleet_headless._checklist_rows. */
function collapse(text, max) {
  return text.split(/\s+/).filter(Boolean).join(" ").slice(0, max);
}

function cleanRow(r) {
  if (!isObject(r)) return null;
  if (typeof r.id !== "string" || !CHECK_ID.test(r.id)) return null;
  if (typeof r.task !== "string") return null;
  const task = collapse(r.task, TASK_MAX);
  if (task === "") return null;
  const state = typeof r.state === "string" ? collapse(r.state, STATE_MAX) : "";
  const eta = finiteOrNull(r.eta_s);
  return {
    id: r.id,
    task,
    state: state === "" ? null : state,
    eta_s: eta === null ? null : Math.max(0, eta),
  };
}

/**
 * checklistFor({ text, now }) -> { status: "live"|"stale"|"none", items, more }
 * Total: every junk input answers "none" rather than throwing.
 */
function checklistFor(opts) {
  const o = isObject(opts) ? opts : {};
  const none = { status: "none", items: [], more: 0 };
  if (typeof o.text !== "string" || o.text.trim() === "") return none;
  let doc;
  try {
    doc = JSON.parse(o.text);
  } catch (_err) {
    return none;
  }
  if (!isObject(doc) || !Array.isArray(doc.checklist)) return none;

  const now = finiteOrNull(o.now);
  const updated = parseUpdated(doc.updated);
  const eta = finiteOrNull(doc.eta_s);
  if (now === null || updated === null || eta === null || eta < 0 || eta > MAX_ETA_S) {
    return { status: "stale", items: [], more: 0 };
  }
  const window = 2 * Math.max(eta, MIN_STALE_WINDOW_S);
  // Too old, or stamped too far AHEAD of the clock (S144-T-1017).
  if (Math.abs(now - updated) > window) return { status: "stale", items: [], more: 0 };

  const rows = doc.checklist.slice(0, CHECKLIST_MAX).map(cleanRow).filter((r) => r !== null);
  // Each shown item carries its rendered line, so the renderer (which cannot
  // require this module) paints text and never re-derives the format.
  return {
    status: "live",
    items: rows.slice(0, ITEM_CAP).map((r) => Object.assign(r, { text: itemLine(r) })),
    more: Math.max(0, rows.length - ITEM_CAP),
  };
}

/**
 * Python's round(): nearest integer, a tie to the EVEN one. Math.round sends
 * every tie up, so 150 s read "~3m" here and "~2m" in the kit (S144-T-1021).
 * Exact for the |x| < 2^52 this is called with: x - floor(x) is exact there.
 */
function roundHalfEven(x) {
  const f = Math.floor(x);
  const d = x - f;
  if (d > 0.5) return f + 1;
  if (d < 0.5) return f;
  return f % 2 === 0 ? f : f + 1;
}

/**
 * fleet_checklist.fmt_eta units: s under 120 s, m under 120 m, h beyond. An
 * absent or non-finite ETA, or one past MAX_ITEM_ETA_S, renders "".
 */
function fmtEta(etaS) {
  const s = finiteOrNull(etaS);
  if (s === null || s > MAX_ITEM_ETA_S) return "";
  const n = Math.max(0, Math.floor(s));
  if (n < 120) return `~${n}s`;
  if (n < 7200) return `~${roundHalfEven(n / 60)}m`;
  return `~${roundHalfEven(n / 3600)}h`;
}

function asciiOnly(text) {
  return String(text).replace(/[^\x20-\x7e]/g, "");
}

/**
 * `[ ] <ID>: <task> (<state>, ~ETA)` - the state only when it is not
 * "pending", the ETA whenever one is set, the parenthesis only when either is.
 */
function itemLine(row) {
  const r = isObject(row) ? row : {};
  const parts = [];
  if (typeof r.state === "string" && r.state !== "" && r.state !== "pending") parts.push(r.state);
  const eta = fmtEta(r.eta_s);
  if (eta !== "") parts.push(eta);
  const tail = parts.length > 0 ? ` (${parts.join(", ")})` : "";
  const text = `${BOX} ${String(r.id)}: ${String(r.task)}${tail}`;
  return asciiOnly(text).replace(/\s+/g, " ").trim();
}

module.exports = {
  ITEM_CAP,
  MIN_STALE_WINDOW_S,
  MAX_ETA_S,
  MAX_ITEM_ETA_S,
  progressRel,
  checklistFor,
  fmtEta,
  itemLine,
};
