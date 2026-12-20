// On-demand VLM coach pill (s240, AUTONOMOUS_AUDIT opportunity #3).
//
// Operator clicks "SCREEN READ" -> POST /api/command {screen_read} ->
// backend does ONE Sonnet pass over the frame RC already holds and
// writes data/screen_read.json -> the state-builder stamps it onto
// /api/state.screen_read -> this module renders it on a DEDICATED pill
// (separate from #rn-immediate, so an on-demand read the operator wants
// to dwell on is NOT clobbered by the next ~2s coach tick). Button and pill
// sit in the Active Match view head (S144-Q-517).
//
// Mirrors the s184.1 archetype-nudge chip pattern: a self-contained
// state-fed pill with a one-time-bound action, called from the same
// /api/state consumption points in main.js.
//
// Lifetime (S144-T-881..886, true-audit):
// - A click paints "reading the screen..." at once and holds it until the
//   backend's pending marker (or a terminal doc) lands. A poll that still
//   carries the doc shown at click time - or no doc at all - does not
//   repaint over the click (it used to re-arm the button and repaint the
//   old read within one tick).
// - The POST is checked. A refused (401 / 403), failed or hung request is
//   shown on the pill and re-arms the button; it used to be swallowed, so a
//   missing dashboard token looked like a click that did nothing.
// - Every pending doc arms a watchdog. data/screen_read.json survives a
//   restart, so a read cut off mid-flight left a pending doc that disabled
//   the button for good; past PENDING_TIMEOUT_MS the pill says the read did
//   not finish and the button is armed again. The terminal doc is sticky by
//   design and is never timed out.
// - The pill only ever shows text this module wrote or the model's note:
//   an unknown error code or status maps to a generic line (never a raw API
//   error), and a non-text field is never rendered.

import { el, releaseBody } from '../lib/helpers.js';

const SR = {
  btn:  el("rn-sr-btn"),
  pill: el("rn-sr-pill"),
};

// A pending doc older than this on the client is treated as abandoned. The
// backend's worst case is the frame fetch plus the 20 s Sonnet request
// bound (modes/shared_vision.py _REQUEST_TIMEOUT_S); 45 s is past both.
const PENDING_TIMEOUT_MS = 45000;
// The POST itself only writes the pending marker and starts a thread.
const POST_TIMEOUT_MS = 10000;
// Mirrors dashboard/_screen_read.py _TEXT_CAP.
const TEXT_CAP = 280;
// Tolerated future-stamp jitter when labelling the age of a read.
const FUTURE_SKEW_S = 5;

const PENDING_TEXT = "reading the screen...";
const RETRY_TITLE = "click SCREEN READ to try again";

let _lastSig = "";      // signature of the doc painted last ("" = none)
let _watchdog = 0;      // pending watchdog timer id (0 = none armed)
let _awaitSig = null;   // while a click waits: the doc signature shown at click time
let _localError = false; // the pill shows a failure this module raised (POST / watchdog)

// Friendly text per terse backend error code. Unknown codes never reach
// the pill as they are (CLAUDE.md error-handling rule).
function _errText(code) {
  switch (code) {
    case "no_fresh_frame":
      return "no live frame - is a game running + the vision agent up?";
    case "no_api_key":
      return "vision key missing (API-Key-Claude.txt)";
    case "vision_failed":
    case "worker_failed":
      return "vision call failed - try again";
    case "empty_note":
      return "no read produced - try again";
    default:
      return "screen read unavailable - try again";
  }
}

// The state field as {status, text, error, ts}, or null when no read was
// ever triggered (no doc, or a doc without a status).
function _normalize(sr) {
  if (!sr || typeof sr !== "object" || Array.isArray(sr)) return null;
  if (sr.status == null || sr.status === "") return null;
  const str = (v) => (typeof v === "string" ? v.trim() : "");
  return {
    status: str(sr.status),
    text: str(sr.text).slice(0, TEXT_CAP),
    error: str(sr.error),
    ts: typeof sr.ts === "number" && Number.isFinite(sr.ts) && sr.ts > 0 ? sr.ts : 0,
  };
}

function _age(ts) {
  if (!ts) return "";
  const d = Date.now() / 1000 - ts;
  if (!Number.isFinite(d) || d < -FUTURE_SKEW_S) return "";
  const s = Math.max(0, Math.round(d));
  if (s < 60) return `${s}s ago`;
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

function _setReading(on) {
  if (!SR.btn) return;
  SR.btn.disabled = !!on;
  SR.btn.classList.toggle("is-reading", !!on);
}

// cls is a full literal ("rn-sr-pill is-ok") so a grep for the state
// classes finds every site (tests/test_screen_read_dom.py).
function _paint(cls, text, title) {
  SR.pill.hidden = false;
  SR.pill.className = cls;
  SR.pill.textContent = text;
  SR.pill.title = title;
  _showAge(0);
}

// A read stays on the pill until the next click, so its age is printed
// after the text (right_now.css, from data-age). An attribute, not text: the
// pill is a status line, and a ticking age must not be announced again.
function _showAge(ts) {
  const a = _age(ts);
  if (!a) delete SR.pill.dataset.age;
  else if (SR.pill.dataset.age !== a) SR.pill.dataset.age = a;
}

function _showPending() {
  _paint("rn-sr-pill is-pending", PENDING_TEXT, "one Sonnet pass over the current frame");
  _setReading(true);
}

function _showError(text) {
  _paint("rn-sr-pill is-error", text, RETRY_TITLE);
  _setReading(false);
}

function _disarmWatchdog() {
  if (_watchdog) clearTimeout(_watchdog);
  _watchdog = 0;
}

// The pending doc (or the click) never turned terminal. _lastSig is left
// on that doc, so the same doc arriving again does not flip back to
// pending; a new doc repaints normally.
function _stall() {
  _watchdog = 0;
  _awaitSig = null;
  _localError = true;
  _showError("the last read did not finish - try again");
}

function _armWatchdog() {
  _disarmWatchdog();
  _watchdog = setTimeout(_stall, PENDING_TIMEOUT_MS);
}

function _token() {
  try {
    const t = localStorage.getItem("rc_dash_token");
    return typeof t === "string" && t ? t : "";
  } catch (_) {
    return "";   // storage disabled - send no token; a gated server replies 401
  }
}

async function _trigger() {
  if (!SR.pill || !SR.btn || SR.btn.disabled) return;
  _awaitSig = _lastSig;
  _localError = false;
  _showPending();
  _armWatchdog();

  const headers = { "Content-Type": "application/json" };
  const tok = _token();
  if (tok) headers["X-RC-Token"] = tok;
  let ctrl = null;
  let killer = 0;
  if (typeof AbortController === "function") {
    ctrl = new AbortController();
    killer = setTimeout(() => ctrl.abort(), POST_TIMEOUT_MS);
  }
  let failure = "";
  try {
    const init = {
      method: "POST", cache: "no-store", headers,
      body: JSON.stringify({ command: "screen_read" }),
    };
    if (ctrl) init.signal = ctrl.signal;
    const res = await fetch("/api/command", init);
    releaseBody(res); if (!res || !res.ok) {  // RM-2174: the reply is never read
      const st = res ? res.status : 0;
      failure = st === 401 || st === 403
        ? "screen read refused - dashboard token missing or rejected"
        : "screen read request failed - try again";
    }
  } catch (_) {
    failure = "screen read request failed - try again";
  } finally {
    if (killer) clearTimeout(killer);
  }
  // Only this click's optimistic state is rolled back: once the backend's
  // pending marker has landed, the render path and its watchdog own it.
  if (failure && _awaitSig !== null) {
    _awaitSig = null;
    _localError = true;
    _disarmWatchdog();
    _showError(failure);
  }
}

// Bind once at module load. The button is declared in index.html; this
// listener is harmless until the panel is on screen.
if (SR.btn && !SR.btn.dataset.bound) {
  SR.btn.addEventListener("click", _trigger);
  SR.btn.dataset.bound = "1";
}

export function renderScreenRead(stateObj) {
  if (!SR.pill || !SR.btn) return;
  const d = _normalize(stateObj && typeof stateObj === "object" ? stateObj.screen_read : null);

  if (!d) {
    // A click is waiting for its pending marker - keep "reading...";
    // a failed POST or a stalled read stays visible until the next click
    // or the next doc (with no doc yet it would vanish on the next poll).
    if (_awaitSig !== null || _localError) return;
    // Never triggered this session (or stale empty doc) - keep the pill
    // hidden and the button armed.
    _disarmWatchdog();
    if (!SR.pill.hidden) SR.pill.hidden = true;
    _setReading(false);
    _lastSig = "";
    return;
  }

  // 2s/500ms poll cadence - skip DOM writes when nothing changed so the
  // button hover/focus state isn't torn down every tick.
  const sig = JSON.stringify([d.status, d.ts, d.text, d.error]);
  if (_awaitSig !== null) {
    if (sig === _awaitSig) return;   // still the doc shown at click time
    _awaitSig = null;
  }
  if (sig === _lastSig) {
    if (!_localError && d.status !== "pending") _showAge(d.ts);
    return;
  }
  _lastSig = sig;
  _localError = false;

  if (d.status === "pending") {
    _showPending();
    _armWatchdog();
    return;
  }

  // Terminal - clear the watchdog + re-arm the button.
  _disarmWatchdog();
  if (d.status === "ok" && d.text) {
    const a = _age(d.ts);
    _paint("rn-sr-pill is-ok", d.text, `VLM coach${a ? " - " + a : ""}`);
    _showAge(d.ts);
    _setReading(false);
    return;
  }
  const code = d.error || (d.status === "ok" ? "empty_note" : "");
  _showError(_errText(code));
  _showAge(d.ts);
}

// Test/diagnostic seam - reset the dedup signature so the next render
// writes the DOM unconditionally (mirrors _resetArchetypeNudgeSig).
export function _resetScreenReadSig() { _lastSig = ""; _awaitSig = null; _localError = false; }
