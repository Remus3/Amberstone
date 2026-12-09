// Personal context surface (ADR-007 phase 2 follow-up; CLAUDE.md item 124).
//
// Fetches /api/personal-context and paints the top-3 recurring death
// patterns inside the Right Now panel - the same top-3 the mode coaches
// inject into their system prompts via core.death_patterns_loader.
// Hidden when no data; muted empty-state when the route says no_data
// (the report file is missing, malformed or no pattern fired).
//
// Each card: pattern label + count chip + rate% chip stacked over a
// muted single-line description. Card border tint derives from the
// pattern key (positioning -> warn, solo -> info, time-window -> dim).
//
// Refresh cadence: 60s polling, started from the home view wiring in
// main.js. The backend's 60s mtime-keyed cache means most polls are cheap.
//
// Hardening contract (s144 true-audit cycle 314, S144-T-858..863; pinned by
// web/js/panels/personal_context.test.mjs):
// - The payload is normalised into a view model before anything is painted
//   (the panel is its own trust boundary even though the route already
//   sanitises): a null or non-object top3 entry is skipped, at most three
//   cards render, a count is a non-negative integer (card counts up to the
//   loader's cap, role-grade counts up to the route's), a rate is in [0, 1]
//   and a median score is an integer in [0, 100], else the loader's 0.
//   Text fields must be strings; every interpolated value is escaped.
// - The repaint gate is the serialised view model, so a changed label,
//   description, tier distribution or overall count repaints, while
//   generated_at alone does not. The gate is armed only after a paint
//   completes, so a paint that throws part-way is retried by the next poll.
// - The pattern-key tint is an own-property lookup: "constructor",
//   "toString" or "__proto__" as a key tint "default".
// - A missing role-grade mount hides the role-grade card instead of
//   leaving a stale one visible.
// - One fetch at a time: a poll tick never stacks a second request on a
//   hung one, and every fetch (body read included) is aborted after
//   FETCH_TIMEOUT_MS, so a later reply can never paint over a newer one;
//   stopping the poll aborts a pending fetch.

import { releaseBody } from "../lib/helpers.js";

const SECTION_ID = "personal-context-section";
const LIST_ID    = "personal-context-list";
const EMPTY_ID   = "personal-context-empty";
const RG_SECTION_ID  = "personal-context-rolegrade";
const RG_SCORE_ID    = "personal-context-rolegrade-score";
const RG_COUNT_ID    = "personal-context-rolegrade-count";
const RG_TIERS_ID    = "personal-context-rolegrade-tiers";
const RG_BYROLE_ID   = "personal-context-rolegrade-byrole";

const RG_TIER_ORDER = ["S+", "S", "A", "B", "C", "D"];
const RG_CANONICAL_ROLES = ["TOP", "JG", "MID", "ADC", "SUP"];

const REFRESH_INTERVAL_MS = 60 * 1000;
// Well under the poll interval, so a hung request frees its slot before
// the next tick.
const FETCH_TIMEOUT_MS = 15 * 1000;
// Mirrors core/death_patterns_loader.py _TOP_N and MAX_COUNT (the card
// counts come from the loader) and dashboard/routes_personal_context.py
// _MAX_COUNT and _MAX_SCORE (the role-grade counts and scores come from it).
const TOP_N = 3;
const CARD_MAX_COUNT = 10 ** 12;
const RG_MAX_COUNT = 10 ** 9;
const MAX_SCORE = 100;

const EMPTY_TEXT = "No personal context yet - postmortem hasn't run, or you haven't been the victim in any tracked matches.";

let _pollTimer = null;
let _lastSig   = "";
let _inFlight  = null;   // the pending fetch's AbortController, or null

// Map pattern key -> semantic kind for border tinting. New keys fall
// through to "default" which is a single muted tint.
const KIND_BY_KEY = Object.freeze({
  caught_4plus:   "warn",
  solo_1v1_loss:  "info",
  early_pre_3min: "dim",
  solo_pickoff:   "info",
  late_throw:     "dim",
  rapid_repeat:   "warn",
});

function _isObject(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function _own(obj, key) {
  return _isObject(obj) && Object.prototype.hasOwnProperty.call(obj, key)
    ? obj[key]
    : undefined;
}

function _kindFor(key) {
  const kind = _own(KIND_BY_KEY, key);
  return typeof kind === "string" ? kind : "default";
}

// A non-negative integer count up to max, else 0 (the loader's _as_count
// and the route's _count contract).
function _count(v, max = RG_MAX_COUNT) {
  return typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= max
    ? v
    : 0;
}

// A rate in [0, 1], else 0 (the loader's _as_unit contract).
function _unit(v) {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= 1 ? v : 0;
}

// A median score as an integer in [0, 100], else 0 (the route's _score).
function _score(v) {
  return typeof v === "number" && Number.isFinite(v) && v >= 0 && v <= MAX_SCORE
    ? Math.round(v)
    : 0;
}

function _formatPct(rate) {
  if (typeof rate !== "number" || !Number.isFinite(rate)) return "";
  const pct = Math.round(rate * 100);
  return pct + "%";
}

function _formatCount(n) {
  if (typeof n !== "number" || !Number.isFinite(n)) return "0";
  // en-US comma separators for thousands keep the chip short at 1920x1080.
  if (n >= 1000) {
    return n.toLocaleString("en-US");
  }
  return String(n);
}

function _escape(s) {
  return String(s).replace(/[&<>"']/g, (ch) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[ch]));
}

// One top3 entry -> {key, label, desc, count, rate}, or null when the entry
// is not an object.
function _cardModel(p) {
  if (!_isObject(p)) return null;
  const key = typeof p.key === "string" ? p.key : "";
  const label = typeof p.label === "string" && p.label ? p.label : key || "?";
  const desc = typeof p.description === "string" ? p.description : "";
  return { key, label, desc, count: _count(p.count, CARD_MAX_COUNT), rate: _unit(p.rate) };
}

function _cardHtml(p) {
  const c = _cardModel(p);
  return c === null ? "" : _cardModelHtml(c);
}

function _cardModelHtml(c) {
  const kind = _kindFor(c.key);
  return `
    <div class="personal-context-card" data-kind="${_escape(kind)}" data-key="${_escape(c.key)}"
         title="${_escape(c.desc)}">
      <div class="personal-context-row">
        <span class="personal-context-label">${_escape(c.label)}</span>
        <span class="personal-context-count tabular-nums">${_escape(_formatCount(c.count))}</span>
        <span class="personal-context-rate tabular-nums">${_escape(_formatPct(c.rate))}</span>
      </div>
      <div class="personal-context-desc">${_escape(c.desc)}</div>
    </div>`;
}

// One role_grades bucket -> {count, median, tiers: [six counts]}, or null.
function _bucketModel(b) {
  if (!_isObject(b)) return null;
  const dist = b.tier_distribution;
  return {
    count: _count(b.count),
    median: _score(b.median_score),
    tiers: RG_TIER_ORDER.map((t) => _count(_own(dist, t))),
  };
}

// The role_grades section -> {total, median, tiers, roles: [[role, bucket]]},
// or null when the card must stay hidden.
function _roleGradesModel(rg) {
  if (!rg || typeof rg !== "object") return null;
  const overall = _bucketModel(rg.overall);
  const totalScored = (overall && overall.count) || _count(rg.total_matches_scored);
  if (totalScored <= 0) return null;
  const byRole = rg.by_role;
  const roles = [];
  for (const role of RG_CANONICAL_ROLES) {
    const bucket = _bucketModel(_own(byRole, role));
    if (bucket && bucket.count > 0) roles.push([role, bucket]);
  }
  return {
    total: totalScored,
    median: overall ? overall.median : 0,
    tiers: overall ? overall.tiers : RG_TIER_ORDER.map(() => 0),
    roles,
  };
}

// The whole payload -> the view model the panel paints.
function _viewModel(data) {
  if (!_isObject(data) || data.ok !== true) {
    return { state: _isObject(data) && data.reason === "no_data" ? "no_data" : "hidden" };
  }
  const raw = Array.isArray(data.top3) ? data.top3 : [];
  const cards = raw.map(_cardModel).filter((c) => c !== null).slice(0, TOP_N);
  if (cards.length === 0) return { state: "hidden" };
  return { state: "cards", cards, rg: _roleGradesModel(data.role_grades) };
}

// The repaint gate: the serialised view model (never "", so the first
// render always paints).
function _signature(data) {
  return JSON.stringify(_viewModel(data));
}

function _scoreTier(score) {
  if (typeof score !== "number" || isNaN(score)) return "D";
  if (score >= 85) return "S+";
  if (score >= 75) return "S";
  if (score >= 65) return "A";
  if (score >= 50) return "B";
  if (score >= 35) return "C";
  return "D";
}

function _tierChipHtml(tier, count) {
  const safeTier = String(tier);
  const safeCount = _count(count);
  return `<span class="personal-context-rolegrade-tier" data-tier="${_escape(safeTier)}">
    <span class="personal-context-rolegrade-tier-label">${_escape(safeTier)}</span>
    <span class="personal-context-rolegrade-tier-count tabular-nums">${_escape(String(safeCount))}</span>
  </span>`;
}

function _roleRowHtml(role, bucket) {
  const count = _count(_own(bucket, "count"));
  const score = _score(_own(bucket, "median_score"));
  const tier = _scoreTier(score);
  return `<div class="personal-context-rolegrade-role" data-role="${_escape(role)}" data-tier="${_escape(tier)}">
    <span class="personal-context-rolegrade-role-name">${_escape(role)}</span>
    <span class="personal-context-rolegrade-role-score tabular-nums">${_escape(String(score))}</span>
    <span class="personal-context-rolegrade-role-count tabular-nums">${_escape(String(count))}</span>
  </div>`;
}

function _renderRoleGrades(rg) {
  const section = document.getElementById(RG_SECTION_ID);
  if (!section) return;
  const model = _roleGradesModel(rg);
  const scoreEl = document.getElementById(RG_SCORE_ID);
  const countEl = document.getElementById(RG_COUNT_ID);
  const tiersEl = document.getElementById(RG_TIERS_ID);
  const byRoleEl = document.getElementById(RG_BYROLE_ID);
  if (!model || !scoreEl || !countEl || !tiersEl || !byRoleEl) {
    // No data, or a partial mount: never leave an older card visible.
    section.hidden = true;
    return;
  }
  scoreEl.textContent = String(model.median);
  scoreEl.setAttribute("data-tier", _scoreTier(model.median));
  countEl.textContent = model.total === 1 ? "1 match" : `${model.total} matches`;
  tiersEl.innerHTML = RG_TIER_ORDER
    .map((t, i) => _tierChipHtml(t, model.tiers[i]))
    .join("");
  byRoleEl.innerHTML = model.roles
    .map(([role, b]) => _roleRowHtml(role, { count: b.count, median_score: b.median }))
    .join("");
  section.hidden = false;
}

export function renderPersonalContext(data) {
  const section = document.getElementById(SECTION_ID);
  if (!section) return;
  const list  = document.getElementById(LIST_ID);
  const empty = document.getElementById(EMPTY_ID);
  if (!list || !empty) return;

  const model = _viewModel(data);
  const sig = JSON.stringify(model);
  if (sig === _lastSig) return;

  if (model.state !== "cards") {
    if (model.state === "no_data") {
      // Empty state: a muted single chip explaining why nothing is here.
      list.innerHTML = "";
      empty.textContent = EMPTY_TEXT;
      empty.hidden = false;
      section.hidden = false;
    } else {
      // A failed load, an unexpected shape or a top3 with no usable entry.
      section.hidden = true;
      list.innerHTML = "";
      empty.hidden = true;
    }
    _renderRoleGrades(null);
  } else {
    list.innerHTML = model.cards.map(_cardModelHtml).join("");
    empty.hidden = true;
    section.hidden = false;
    _renderRoleGrades(data.role_grades);
  }
  // Armed only once the paint completed, so a throw part-way is retried.
  _lastSig = sig;
}

export async function loadPersonalContext() {
  // One request at a time: a tick that lands while one is pending is a
  // no-op, so a hung request never stacks and replies never cross.
  if (_inFlight !== null) return;
  const ctrl = new AbortController();
  _inFlight = ctrl;
  const timer = setTimeout(() => ctrl.abort(), FETCH_TIMEOUT_MS);
  try {
    const r = await fetch("/api/personal-context", {
      cache: "no-store",
      signal: ctrl.signal,
    });
    if (!r.ok) { releaseBody(r);  // RM-2174
      // 500 or similar: keep prior state, do nothing. The next poll
      // will retry.
      return;
    }
    const data = await r.json();
    renderPersonalContext(data);
  } catch (e) {
    // Network, timeout, parse or paint failure: keep the prior state and
    // let the next poll retry (the same fail-soft contract as the backend).
    console.warn("personal-context refresh failed:", e);
  } finally {
    clearTimeout(timer);
    if (_inFlight === ctrl) _inFlight = null;
  }
}

export function startPersonalContextPolling() {
  if (_pollTimer !== null) return;
  loadPersonalContext();
  _pollTimer = setInterval(loadPersonalContext, REFRESH_INTERVAL_MS);
}

export function stopPersonalContextPolling() {
  if (_pollTimer !== null) {
    clearInterval(_pollTimer);
    _pollTimer = null;
  }
  // A reply still pending when polling stops must not paint afterwards.
  if (_inFlight !== null) {
    _inFlight.abort();
    _inFlight = null;
  }
}

// Test seam.
export const _internals = {
  SECTION_ID,
  LIST_ID,
  EMPTY_ID,
  RG_SECTION_ID,
  RG_SCORE_ID,
  RG_COUNT_ID,
  RG_TIERS_ID,
  RG_BYROLE_ID,
  RG_TIER_ORDER,
  RG_CANONICAL_ROLES,
  REFRESH_INTERVAL_MS,
  FETCH_TIMEOUT_MS,
  KIND_BY_KEY,
  _cardHtml,
  _cardModel,
  _viewModel,
  _roleGradesModel,
  _signature,
  _formatPct,
  _formatCount,
  _kindFor,
  _scoreTier,
  _tierChipHtml,
  _roleRowHtml,
  _renderRoleGrades,
};
