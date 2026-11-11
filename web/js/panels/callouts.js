// Deterministic objective/spike CALLOUTS + macro LEAD projection.
//
// Haiku-elimination wave 3 (item 265 W3E): both surfaces are computed
// server-side with ZERO LLM and shipped in /api/state as top-level
// state.callouts (list) + state.lead_projection (dict). This module is
// render-only - it never fetches, never posts, never computes; it just
// paints what the deterministic generators already produced.
//
// Two mounts inside the RIGHT NOW panel:
//   #rn-lead     - one macro-read pill (state.lead_projection.line) with a
//                  state-colored accent (ahead=green / behind=amber-red /
//                  even=neutral) + a small state + magnitude tag. Hidden
//                  when lead_projection has no usable line.
//   #rn-callouts - up to 3 compact callout rows; each row = the line + an
//                  ETA chip. ETA: eta_s<=0 -> "NOW" (highlight);
//                  eta_s>0 -> "Mm:Ss" (e.g. 90 -> "1:30"); eta_s null or
//                  junk -> no chip. Hidden when no row has a usable line.
//
// Render is idempotent (sig-dedup on the exact markup it would write, so a
// steady state-tick re-render is a no-op and two different payloads can never
// share a signature) + fail-soft. main.js calls renderLead and renderCallouts
// in the middle of its state handler and its 2s /api/state poller, so a throw
// here would abort every render after it on that tick: a missing mount, a
// malformed state, a null row or a non-string field degrades to "not shown",
// never to a throw. The chip UI for state.coach.choices (coach_choices.js ->
// #rn-choices) is UNCHANGED.

import { directivesAllowed } from '../lib/live_directive_gate.js';

const LEAD_MOUNT_ID = "rn-lead";
const CALLOUTS_MOUNT_ID = "rn-callouts";

const MAX_ROWS = 3;
const LINE_CAP = 120;
const TAG_CAP = 16;
const KIND_CAP = 24;
// Longest ETA the "Mm:Ss" chip shows. Every server ETA is an in-game
// objective / spike timer measured in minutes; anything past 99:59 is junk.
const MAX_ETA_S = 5999;

// Module-level dedup signatures (the exact markup last written) so a steady
// state-tick re-render is a no-op (the deterministic generators bucket
// game_time to ~5s, so the payload is stable across many ticks).
let _lastLeadSig = "";
let _lastCalloutsSig = "";

// --- Shared ---------------------------------------------------------------

// Minimal HTML-escape for the text fields. The deterministic generators
// emit ASCII directive text, but escape defensively so a future change
// to those tables can never inject markup here.
function _escape(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

// A display string from a payload field: only a real string counts (a
// number, bool, object or array is junk, not text), trimmed, then capped.
// "" means absent.
function _text(v, cap) {
  if (typeof v !== "string") return "";
  return v.trim().slice(0, cap);
}

function _isObject(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// --- Lead projection ------------------------------------------------------

const LEAD_STATES = ["ahead", "behind", "even"];

// The lead state the pill shows. Only "ahead" / "behind" / "even" are valid;
// anything else (unknown string, non-string, absent) reads as "even", the
// same neutral state its colour falls to, so the tag never contradicts it.
function _leadState(state) {
  return LEAD_STATES.indexOf(state) !== -1 ? state : "even";
}

// Map the lead state to a CSS state class. Only "ahead" / "behind" /
// "even" are valid; anything else falls to neutral.
function _leadStateClass(state) {
  return `rc-lead-${_leadState(state)}`;
}

// Every class this module owns on the lead mount. overlay_layout.js writes its
// OWN classes onto that same node - ovx-widget (the position:fixed Hextech
// frame), ovx-hidden (the operator's per-widget hide), ovx-dragging - so a
// wholesale `className =` here drops the frame and un-hides a hidden widget
// until the debounced re-place pass repairs it up to 150ms later. Add + remove
// only what we own.
const LEAD_CLASSES = ["rc-lead", "rc-lead-ahead", "rc-lead-behind", "rc-lead-even"];

function _applyLeadClasses(mount, stateClass) {
  for (const c of LEAD_CLASSES) mount.classList.remove(c);
  if (stateClass) mount.classList.add("rc-lead", stateClass);
}

// The pill markup for a lead projection, or "" when it has no usable line.
function _leadHtml(lead) {
  if (!_isObject(lead)) return "";
  const line = _text(lead.line, LINE_CAP);
  if (!line) return "";
  const state = _leadState(lead.state);
  const mag = _text(lead.magnitude, TAG_CAP);
  const tag = mag ? `${state} - ${mag}` : state;
  return `
    <span class="rc-lead-line">${_escape(line)}</span>
    <span class="rc-lead-tag">${_escape(tag)}</span>`;
}

// The lead signature IS the markup it paints ("" = nothing to show); the
// state class is a function of the tag text inside it.
function _leadSig(lead) {
  return _leadHtml(lead);
}

// --- Callouts -------------------------------------------------------------

// Format an ETA in seconds as a chip string. eta_s <= 0 -> "NOW";
// eta_s > 0 -> "Mm:Ss" (e.g. 90 -> "1:30", 605 -> "10:05"); eta_s null /
// undefined / non-finite / not a number (a bool, a numeric string, an array)
// / past 99:59 -> "" (caller omits the chip).
function _fmtEta(eta_s) {
  // Number.isFinite never coerces (unlike the global isFinite), so a bool,
  // "", "90" or [] is rejected here instead of reading as 1 / 0 / 90 / 0.
  if (!Number.isFinite(eta_s)) return "";
  if (eta_s <= 0) return "NOW";
  const total = Math.round(eta_s);
  if (total > MAX_ETA_S) return "";
  const mm = Math.floor(total / 60);
  const ss = total % 60;
  return `${mm}:${ss < 10 ? "0" : ""}${ss}`;
}

// One row's markup, or "" when the row is not an object or has no usable
// line (such a row is skipped, never shown blank, never thrown on).
function _calloutRowHtml(c) {
  if (!_isObject(c)) return "";
  const line = _text(c.line, LINE_CAP);
  if (!line) return "";
  const kind = _text(c.kind, KIND_CAP);
  const etaStr = _fmtEta(c.eta_s);
  const now = etaStr === "NOW";
  const chip = etaStr
    ? `<span class="rc-co-eta${now ? " rc-co-now" : ""}">${_escape(etaStr)}</span>`
    : "";
  return `
    <div class="rc-co-row" data-kind="${_escape(kind)}">
      <span class="rc-co-line">${_escape(line)}</span>
      ${chip}
    </div>`;
}

// The markup for the first MAX_ROWS SHOWABLE rows ("" = nothing to show).
// The cap counts shown rows, so leading junk never hides a real callout.
function _calloutsHtml(callouts) {
  if (!Array.isArray(callouts)) return "";
  const out = [];
  for (const c of callouts) {
    if (out.length >= MAX_ROWS) break;
    const row = _calloutRowHtml(c);
    if (row) out.push(row);
  }
  return out.join("");
}

// The callouts signature IS the markup it paints, so a field never shown
// (tag) causes no rewrite and no two different row sets can collide.
function _calloutsSig(callouts) {
  return _calloutsHtml(callouts);
}

// --- Renderers ------------------------------------------------------------

export function renderLead(state) {
  const mount = document.getElementById(LEAD_MOUNT_ID);
  if (!mount) return;
  // B4 (RM-189): lead_projection's own source calls its table a "per-mode
  // directive table" (the `# Per-mode directive table` block of core/lead_projection.py) and emits lines like
  // "Big lead: dive or roam, snowball it now." Empty object -> _leadSig ""
  // -> the existing clear-and-hide branch below.
  const lead = (directivesAllowed(state) && _isObject(state))
    ? state.lead_projection
    : null;
  const sig = _leadSig(lead);
  if (sig === "") {
    if (_lastLeadSig !== "") {
      mount.innerHTML = "";
      mount.hidden = true;
      _applyLeadClasses(mount, "");
      _lastLeadSig = "";
    }
    return;
  }
  if (sig === _lastLeadSig) return;
  mount.hidden = false;
  _applyLeadClasses(mount, _leadStateClass(lead.state));
  mount.innerHTML = sig;
  _lastLeadSig = sig;
}

export function renderCallouts(state) {
  const mount = document.getElementById(CALLOUTS_MOUNT_ID);
  if (!mount) return;
  // B4 (RM-189): these lines are imperatives ("set up vision", "ward river",
  // "force fights now"), and the lvl/item rows are ALSO the B3 power-spike
  // notification, which survived B3's deletion of web/js/panels/spike_cue.js
  // because it feeds a different mount.
  const callouts = (directivesAllowed(state) && _isObject(state))
    ? state.callouts
    : null;
  const sig = _calloutsSig(callouts);
  if (sig === "") {
    if (_lastCalloutsSig !== "") {
      mount.innerHTML = "";
      mount.hidden = true;
      _lastCalloutsSig = "";
    }
    return;
  }
  if (sig === _lastCalloutsSig) return;
  mount.hidden = false;
  mount.innerHTML = sig;
  _lastCalloutsSig = sig;
}

// Test seam.
export const _internals = {
  _fmtEta,
  _leadSig,
  _leadStateClass,
  _calloutsSig,
  _escape,
  LEAD_MOUNT_ID,
  CALLOUTS_MOUNT_ID,
};
