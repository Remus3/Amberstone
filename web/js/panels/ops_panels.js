// Ops panels - ADDENDUM A concepts 3 (Seam Map), 4 (Drift Strip), 5 (Gated Queue),
// plus the Y-08 match-ingest freshness card (bottom of this file).
//
// Real panels fed by real routes: /api/ops/seam-map, /api/ops/drift-strip,
// /api/ops/gated-queue and /api/ops/ingest-freshness. All compute lives in
// core/ops_panels.py; this module only renders and never derives a number
// beyond the gated footer's open + done sum, so a disagreement between panel
// and engine is impossible by construction rather than by discipline.
//
// Render contract: renderOpsPanels() fetches all four concurrently and paints
// into #seam-map-panel / #drift-strip-panel / #gated-queue-panel /
// #ingest-freshness-panel. Idempotent - the first three fully replace their
// body and the ingest card rewrites a fixed skeleton in place, so repeated
// calls converge rather than append (feedback_dashboard_render_idempotency).
//
// Failure posture: each card degrades INDEPENDENTLY. A dead, hung or junk
// route paints that one card as unavailable and leaves the others live,
// because these panels exist to report trouble and a blank grid would hide
// exactly what they are for. A failed fetch NEVER renders as an
// empty-but-healthy state - "no seams" and "could not read seams" are
// different claims and are rendered differently.
//
// s144 true-audit (web/js/panels/ops_panels_hardening.test.mjs):
// - S144-T-1894: a payload of an unexpected shape (the mock server's generic
//   {} answer, an array, a non-array list, a non-string seam or mode) used to
//   throw out of its render and reject renderOpsPanels, so every card after
//   it went unpainted. Each card now checks its shape and each render is
//   caught on its own.
// - S144-T-1895: every fetch has a timeout (FETCH_TIMEOUT_MS) that holds even
//   for a fetch that ignores its abort signal, and each card paints as soon
//   as its own route answers instead of waiting for all four.
// - S144-T-1896: a failed fetch paints a fixed friendly reason ("route did
//   not answer", "route timed out", "route answered non-JSON", "HTTP <n>");
//   the raw error goes to console.warn, never into the card. A route reason
//   is painted only as one capped line of text.
// - S144-T-1897: row states are looked up as OWN keys only, so "toString" or
//   "constructor" is an unknown state, not a function painted as text.
// - S144-T-1898: a missing or non-count number is said ("not reported", "?"),
//   never painted as undefined / NaN / Infinity.
// - S144-T-1899: a call while a run is in flight shares that run, so ticks
//   never stack fetches and an older answer never paints over a newer one.

import { releaseBody } from "../lib/helpers.js";

const ENDPOINTS = Object.freeze({
  seam:  "/api/ops/seam-map",
  drift: "/api/ops/drift-strip",
  gated: "/api/ops/gated-queue",
  ingest: "/api/ops/ingest-freshness",
});

// /ops.html polls every 30 s; a route that has not answered in 10 s is
// reported as timed out so the run always ends well inside one poll period.
export const FETCH_TIMEOUT_MS = 10000;

const NO_ANSWER = "route did not answer";
const BAD_SHAPE = "route answered an unexpected shape";
const REASON_MAX = 160;

function _el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}

function _isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function _own(map, key) {
  return typeof key === "string" && Object.prototype.hasOwnProperty.call(map, key);
}

// One line of display text, or the fallback: a string (control characters
// folded to spaces, trimmed, non-empty) or a finite number. Anything else -
// an object, array, bool, null, NaN - is the fallback, never String()-coerced.
function _str(v, fallback) {
  if (typeof v === "number") return Number.isFinite(v) ? String(v) : fallback;
  if (typeof v !== "string") return fallback;
  const s = v.replace(/[\u0000-\u001f\u007f]+/g, " ").trim();
  return s || fallback;
}

// A failure reason as one capped line; a missing or junk one is NO_ANSWER.
function _reason(v) {
  const s = _str(typeof v === "string" ? v : undefined, NO_ANSWER);
  return s.length > REASON_MAX ? s.slice(0, REASON_MAX - 3) + "..." : s;
}

// A count the backend reports: a non-negative safe integer, else null.
function _count(v) {
  return Number.isSafeInteger(v) && v >= 0 ? v : null;
}

function _body(id) {
  const host = document.getElementById(id);
  if (!host) return null;
  let body = host.querySelector(".ops-body");
  if (!body) {
    body = _el("div", "ops-body");
    host.appendChild(body);
  }
  body.replaceChildren();
  return body;
}

function _fail(id, reason) {
  const body = _body(id);
  if (!body) return;
  body.appendChild(_el("p", "ops-fail", "unavailable - " + _reason(reason)));
}

// Why a payload cannot be rendered as a card listing `listKey`, or null.
function _badPayload(data, listKey) {
  if (!_isObj(data)) return BAD_SHAPE;
  if (data.ok === false) return _reason(data.reason);
  if (!Array.isArray(data[listKey])) return BAD_SHAPE;
  return null;
}

// ------------------------------------------------------------------ fetch
class RouteError extends Error {
  constructor(reason, cause) {
    super(reason);
    this.name = "RouteError";
    this.reason = reason;
    this.cause = cause;
  }
}

function _timeoutMs(v) {
  return typeof v === "number" && Number.isFinite(v) && v > 0 ? v : FETCH_TIMEOUT_MS;
}

async function _get(url, timeoutMs) {
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  let timer = null;
  // Settles first on expiry (before the abort), so a fetch that rejects on
  // abort still reads as a timeout, and one that ignores the abort still ends.
  const expired = new Promise((_resolve, reject) => {
    timer = setTimeout(() => {
      reject(new RouteError("route timed out"));
      if (ctl) ctl.abort();
    }, timeoutMs);
  });
  const opts = { cache: "no-store" };
  if (ctl) opts.signal = ctl.signal;
  try {
    let res;
    try {
      res = await Promise.race([fetch(url, opts), expired]);
    } catch (e) {
      throw e instanceof RouteError ? e : new RouteError(NO_ANSWER, e);
    }
    if (!res || !res.ok) { releaseBody(res);  // RM-2174
      const st = res && Number.isSafeInteger(res.status) ? res.status : "?";
      throw new RouteError("HTTP " + st);
    }
    try {
      return await Promise.race([res.json(), expired]);
    } catch (e) {
      throw e instanceof RouteError ? e : new RouteError("route answered non-JSON", e);
    }
  } finally {
    clearTimeout(timer);
  }
}

function _warn(url, err) {
  if (typeof console === "undefined" || typeof console.warn !== "function") return;
  const cause = err && err.cause !== undefined ? err.cause : err;
  console.warn("[ops_panels]", url, String(cause));
}

// ---------------------------------------------------------------- seam map
const GATES = ["flag", "transport", "route"];

export function renderSeamMap(data) {
  const body = _body("seam-map-panel");
  if (!body) return;
  const bad = _badPayload(data, "seams");
  if (bad) return _fail("seam-map-panel", bad);

  const rows = data.seams.filter(_isObj).map((r) => ({
    name: _str(r.seam, "?"),
    inert: r.inert === true,
    gates: GATES.map((g) => r[g]),
    reason: _str(r.reason, ""),
  }));

  const wired = _count(data.wired_count);
  const inert = _count(data.inert_count);
  const cap = _el("p", "ops-cap");
  cap.textContent = wired !== null && inert !== null
    ? `${wired} wired, ${inert} inert of ${rows.length}`
    : `${rows.length} seam(s); wired / inert counts not reported`;
  body.appendChild(cap);

  const table = _el("table", "seams");
  const thead = _el("thead");
  const hrow = _el("tr");
  ["DS seam", "flag set", "transport carries", "route consumes"].forEach((h, i) => {
    hrow.appendChild(_el("th", i ? "gate" : null, h));
  });
  thead.appendChild(hrow);
  table.appendChild(thead);

  const tbody = _el("tbody");
  // Inert first: the panel's job is the problem, not the inventory.
  rows.sort((a, b) => (b.inert - a.inert) || a.name.localeCompare(b.name));
  for (const r of rows) {
    const tr = _el("tr", r.inert ? "inert" : null);
    tr.appendChild(_el("td", "seam", r.name));
    for (const v of r.gates) {
      // The literal word is carried in text, never colour alone.
      const cls = v === "yes" ? "g-yes" : v === "no" ? "g-no" : "g-na";
      tr.appendChild(_el("td", "gate " + cls, v === "no" ? "NO" : _str(v, "-")));
    }
    if (r.reason) tr.title = r.reason;
    tbody.appendChild(tr);
  }
  table.appendChild(tbody);
  body.appendChild(table);
}

// ------------------------------------------------------------- drift strip
const PILL_CLASS = Object.freeze({ ok: "pill", amber: "pill amber", red: "pill red" });

export function renderDriftStrip(data) {
  const body = _body("drift-strip-panel");
  if (!body) return;
  const bad = _badPayload(data, "pills");
  if (bad) return _fail("drift-strip-panel", bad);

  const strip = _el("div", "strip");
  for (const p of data.pills) {
    if (!_isObj(p)) continue;
    const pill = _el("div", _own(PILL_CLASS, p.state) ? PILL_CLASS[p.state] : "pill unknown");
    pill.appendChild(_el("span", "k", _str(p.label, "-")));
    pill.appendChild(_el("span", "v", _str(p.value, "-")));
    const why = _str(p.reason, "");
    if (why) pill.title = why;
    strip.appendChild(pill);
  }
  body.appendChild(strip);

  const amber = _count(data.amber_count);
  body.appendChild(_el("p", "ops-cap",
    amber === null ? "agreement not reported"
      : amber === 0 ? "all sources agree"
        : `${amber} pill(s) out of agreement`));
}

// ------------------------------------------------------------- gated queue
export function renderGatedQueue(data) {
  const body = _body("gated-queue-panel");
  if (!body) return;
  const bad = _badPayload(data, "buckets");
  if (bad) return _fail("gated-queue-panel", bad);

  const q = _el("div", "q");
  for (const b of data.buckets) {
    if (!_isObj(b)) continue;
    const open = _count(b.open);
    const done = _count(b.done);
    if (!(open > 0) && !(done > 0)) continue;
    const mode = _str(b.mode, "?");
    const modeCls = mode.toLowerCase().replace(/[^a-z]/g, "");
    q.appendChild(_el("span", modeCls ? "mode " + modeCls : "mode", mode));
    q.appendChild(_el("span", "what", _str(b.label, "-")));
    q.appendChild(_el("span", "n",
      `${open === null ? "?" : open} open / ${done === null ? "?" : done} done`));
  }
  body.appendChild(q);

  const totalOpen = _count(data.total_open);
  const totalDone = _count(data.total_done);
  const sum = totalOpen !== null && totalDone !== null ? totalOpen + totalDone : null;
  const foot = _el("div", "countdown");
  foot.appendChild(_el("span", "cd-label", "Open, gated on a real game"));
  const right = _el("span");
  right.appendChild(_el("span", "big", totalOpen === null ? "?" : String(totalOpen)));
  right.appendChild(_el("span", "cd-label",
    ` of ${sum !== null && Number.isSafeInteger(sum) ? sum : "?"} rows`));
  foot.appendChild(right);
  body.appendChild(foot);
}

// ------------------------------------------------------ ingest freshness (Y-08)
// Did the last game reach the rewind DB. Fed by /api/ops/ingest-freshness
// (core/ops_panels.py compute_ingest_freshness); read-only, no actions.
//
// Unlike the three cards above this one does NOT wipe its body: the row list
// is fixed (INGEST_KEYS, same order as the backend's INGEST_ROW_KEYS), built
// once, and each later render only rewrites text and classes that changed.
// So a fresh tree, a failed fetch and a full payload all show the same five
// rows (no reflow), and a repaint never replaces a node under the cursor.

export const INGEST_KEYS = ["last_receipt", "tally", "lag", "catchup", "retry_backlog"];

const INGEST_LABELS = Object.freeze({
  last_receipt: "Last game ingest",
  tally: "Recent receipts",
  lag: "Last game vs rewind DB",
  catchup: "Catchup last run",
  retry_backlog: "fetch_retry backlog",
});

// State carried as a word, never colour alone.
const STATE_WORD = Object.freeze({ ok: "ok", amber: "check", red: "fail", unknown: "unknown" });

export function ingestCardModel(data) {
  const failed = !_isObj(data) || data.ok === false || !Array.isArray(data.rows);
  // A Map, not an object: a row key of "__proto__" or "toString" is just an
  // unknown key, never a prototype write or an inherited hit.
  const byKey = new Map();
  if (!failed) {
    for (const r of data.rows) {
      if (_isObj(r) && typeof r.key === "string") byKey.set(r.key, r);
    }
  }
  const rows = INGEST_KEYS.map((key) => {
    const r = byKey.get(key);
    const state = r && _own(STATE_WORD, r.state) ? r.state : "unknown";
    return {
      key,
      label: _str(r && r.label, INGEST_LABELS[key]),
      value: _str(r && r.value, "-"),
      state,
      word: STATE_WORD[state],
    };
  });
  const basis = failed
    ? "unavailable - " + _reason(_isObj(data) ? data.reason : undefined)
    : _str(data.basis, "no basis reported");
  return { failed, basis, rows };
}

function _setText(node, text) {
  if (node && node.textContent !== text) node.textContent = text;
}

function _setClass(node, cls) {
  if (node && node.className !== cls) node.className = cls;
}

function _ingestSkeleton(host) {
  let body = host.querySelector(".ing-body");
  if (body) return body;
  body = _el("div", "ops-body ing-body");
  const list = _el("div", "ing");
  for (const key of INGEST_KEYS) {
    const row = _el("div", "ing-row");
    row.setAttribute("data-k", key);
    row.appendChild(_el("span", "ing-k", INGEST_LABELS[key]));
    row.appendChild(_el("span", "ing-v", "-"));
    row.appendChild(_el("span", "ing-s s-unknown", "unknown"));
    list.appendChild(row);
  }
  body.appendChild(list);
  body.appendChild(_el("p", "ops-cap ing-basis", "loading..."));
  host.appendChild(body);
  return body;
}

export function renderIngestFreshness(data) {
  const host = document.getElementById("ingest-freshness-panel");
  if (!host) return;
  const body = _ingestSkeleton(host);
  const model = ingestCardModel(data);
  for (const r of model.rows) {
    const row = body.querySelector(`[data-k="${r.key}"]`);
    if (!row) continue;
    _setText(row.querySelector(".ing-k"), r.label);
    _setText(row.querySelector(".ing-v"), r.value);
    const s = row.querySelector(".ing-s");
    _setText(s, r.word);
    _setClass(s, "ing-s s-" + r.state);
  }
  const basis = body.querySelector(".ing-basis");
  _setText(basis, model.basis);
  _setClass(basis, model.failed ? "ops-cap ing-basis ing-fail" : "ops-cap ing-basis");
}

// --------------------------------------------------------------- entrypoint
const CARDS = [
  [ENDPOINTS.ingest, renderIngestFreshness,
    (reason) => renderIngestFreshness({ ok: false, reason })],
  [ENDPOINTS.seam, renderSeamMap, (reason) => _fail("seam-map-panel", reason)],
  [ENDPOINTS.drift, renderDriftStrip, (reason) => _fail("drift-strip-panel", reason)],
  [ENDPOINTS.gated, renderGatedQueue, (reason) => _fail("gated-queue-panel", reason)],
];

// One card: fetch, then paint the answer or the failure. Never rejects.
async function _card(url, render, failWith, timeoutMs) {
  let data;
  try {
    data = await _get(url, timeoutMs);
  } catch (e) {
    _warn(url, e);
    try { failWith(e instanceof RouteError ? e.reason : NO_ANSWER); } catch (e2) { _warn(url, e2); }
    return;
  }
  try {
    render(data);
  } catch (e) {
    _warn(url, e);
    try { failWith("could not render the answer"); } catch (e2) { _warn(url, e2); }
  }
}

let _inflight = null;

// Paint all four cards; resolves once every card has painted its answer or
// its failure, and never rejects. A call while a run is in flight returns
// that run. `opts.timeoutMs` (a positive finite number) overrides the
// per-route timeout; anything else keeps FETCH_TIMEOUT_MS.
export function renderOpsPanels(opts) {
  if (_inflight) return _inflight;
  const timeoutMs = _timeoutMs(_isObj(opts) ? opts.timeoutMs : undefined);
  _inflight = Promise.all(CARDS.map(([url, render, failWith]) =>
    _card(url, render, failWith, timeoutMs)))
    .then(() => undefined, (e) => { _warn("renderOpsPanels", e); })
    .finally(() => { _inflight = null; });
  return _inflight;
}
