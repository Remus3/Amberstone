// A/B tutoring coach choice block.
//
// Reads state.coach.choices (an array stamped server-side by
// core.coach_choices.parse_choices + synthesize_simple_choices) and
// paints 2-3 chip buttons in #rn-choices, which now sits directly under
// #rn-action and visually occupies the slot that used to host the
// Immediate prose (right_now.js hides #rn-immediate when choices are
// non-empty - item 189, 2026-05-25). Each chip carries:
// - the option key letter A/B/C
// - an ALT+N hotkey hint (1/2/3) shown as a sub-pill on every chip
// - the option label (Contest / Concede / Engage / Disengage / etc)
// - confidence band (low / mid / high) rendered as a 3-segment bar
// - source-tag pill (synth / archetype_sim / winrate_hist / etc)
// On click OR Alt+1/Alt+2/Alt+3 hotkey: POST /api/coach-choice with the
// selection + a tiny game context snapshot, log-only on the server; chip
// visually marks selected with a green ring (and aria-pressed "true",
// S144-U-765) + a brief "PICKED" toast once
// the server took it. A pick the server did not take (non-2xx, network
// error, no answer within POST_TIMEOUT_MS) shows "NOT SAVED" instead and
// drops the selection, so the same key can be sent again. The outcome is
// also said through one polite status line in the group (S144-U-766).
//
// When state.coach.choices is empty or absent, the mount is hidden + no
// DOM is generated. The hotkey handler is a NO-OP when the chip is not on
// screen (S144-U-1040).
//
// Input shape (s144 true-audit): this render runs inside main.js's
// envelope handler ahead of renderLead / renderCallouts / renderItemBuild,
// so it must never throw. Entries that are not plain objects are skipped,
// every field is coerced to display text (_text), at most MAX_CHIPS chips
// paint (the A/B/C <-> Alt+1/2/3 map), and a key already painted is
// skipped (first wins) so one hotkey can never name two chips.

import { stripCoachTags, releaseBody } from '../lib/helpers.js';

import { directivesAllowed } from '../lib/live_directive_gate.js';

const MOUNT_ID = "rn-choices";

// Module-level state: latest rendered state (for game_context snapshot
// inside the keydown handler, which fires outside renderCoachChoices's
// scope) + dedupe key + cache of {A: chipEl, B: chipEl, C: chipEl}.
let _lastSig = "";
let _lastSelectedKey = null;
let _latestState = null;
let _chipByKey = {};
// Bumped on every activation and repaint, so a late POST failure can tell
// whether its pick is still the current one before it drops the selection.
let _pickSeq = 0;

// core/coach_choices.py _MAX_CHOICES; also the A/B/C <-> Alt+1/2/3 range.
const MAX_CHIPS = 3;

// A POST with no answer by then counts as not saved (the route only appends
// one log line, so a healthy answer is milliseconds).
const POST_TIMEOUT_MS = 5000;

// dashboard/routes_coach_choice.py _MAX_CTX_STR / _MAX_CTX_NUM: the bounds
// the route keeps of game_context, so the client never sends more.
const CTX_STR_MAX = 40;
const CTX_NUM_MAX = 1000000;

// A choice field as display text: a string as-is, a finite number as its
// decimal text, anything else (null, object, array, boolean, NaN) as "".
function _text(v) {
  if (typeof v === "string") return v;
  if (typeof v === "number" && Number.isFinite(v)) return String(v);
  return "";
}

// The renderable chips: plain-object entries only, at most MAX_CHIPS, one
// per chip key (first wins), every field as display text. Idempotent, so a
// normalized list normalizes to itself.
function _normalizeChoices(raw) {
  if (!Array.isArray(raw)) return [];
  const out = [];
  const seen = new Set();
  for (const c of raw) {
    if (out.length >= MAX_CHIPS) break;
    if (!c || typeof c !== "object" || Array.isArray(c)) continue;
    const key = (_text(c.key) || "?").slice(0, 1).toUpperCase();
    if (seen.has(key)) continue;
    seen.add(key);
    out.push({
      key,
      label: _text(c.label),
      expected_outcome: _text(c.expected_outcome),
      confidence: _text(c.confidence),
      source_tag: _text(c.source_tag),
      trigger: _text(c.trigger),
      rebranch_when: _text(c.rebranch_when),
      rebranch_to: _text(c.rebranch_to),
    });
  }
  return out;
}

// The repaint key: every painted field (expected_outcome is the chip
// tooltip), JSON-encoded so no field text can impersonate a delimiter.
function _chipsSignature(choices) {
  const list = _normalizeChoices(choices);
  return list.length === 0 ? "" : JSON.stringify(list);
}

function _bandDots(band) {
  const total = 3;
  const filled = band === "high" ? 3 : band === "low" ? 1 : 2;
  let html = "";
  for (let i = 0; i < total; i++) {
    html += `<span class="rc-band-dot${i < filled ? " filled" : ""}"></span>`;
  }
  // The band is the LLM-derived confidence string (untrusted, CodeQL js/xss):
  // escape it for the class and title attributes. low / mid / high render
  // unchanged.
  const b = _esc(band);
  return `<span class="rc-band rc-band-${b}" title="confidence: ${b}">${html}</span>`;
}

// Map chip key A/B/C to the corresponding ALT+digit hotkey 1/2/3.
const _KEY_TO_DIGIT = { A: "1", B: "2", C: "3" };

// HTML-escape for the LLM-derived choice text (label / expected_outcome /
// source_tag / trigger). parse_choices (core/coach_choices.py) only
// length-limits these fields - it does NOT escape markup, so the
// Haiku/Sonnet output is untrusted at this boundary. Escape both the
// element-content and the attribute interpolations (& < > " all matter
// in an HTML attribute).
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function _chipHtml(raw) {
  const c = _normalizeChoices([raw])[0];
  if (!c) return "";
  const k = c.key;
  // Strip the coach bracket-timer tags BEFORE the length slice (these raw
  // fields bypass safe(), so they would otherwise render literal [t]..[/t]).
  const label = stripCoachTags(c.label).slice(0, 80);
  const outcome = stripCoachTags(c.expected_outcome).slice(0, 160);
  const src = c.source_tag.slice(0, 32);
  const trigger = stripCoachTags(c.trigger).slice(0, 120);
  const rebranchWhen = stripCoachTags(c.rebranch_when).slice(0, 120);
  const rebranchTo = c.rebranch_to.slice(0, 1).toUpperCase();
  const confidence = c.confidence;
  const srcPill = src ? `<span class="rc-src">${_esc(src)}</span>` : "";
  const digit = _KEY_TO_DIGIT[k] || "";
  const hotkeyPill = digit
    ? `<span class="rc-hotkey" title="Press Alt+${digit} to pick">Alt+${digit}</span>`
    : "";
  // RC2 5.3: the trigger names the live condition the option assumes, shown
  // as a muted sub-line under the label (overlay HUD hides it - lean glance).
  const triggerLine = trigger
    ? `<span class="rc-trigger">${_esc(trigger)}</span>`
    : "";
  // RC2 5.4: the condition-change branch ("-> B if enemy goes missing"). Both
  // halves are required to render; muted, dashboard-only (overlay HUD hides it).
  const rebranchLine = (rebranchWhen && rebranchTo)
    ? `<span class="rc-rebranch">-&gt; ${_esc(rebranchTo)} if ${_esc(rebranchWhen)}</span>`
    : "";
  return `
    <button type="button" class="rc-chip" data-key="${_esc(k)}" data-label="${_esc(label)}"
            aria-pressed="false" data-confidence="${_esc(confidence)}" data-source="${_esc(src)}"
            title="${_esc(outcome)}">
      <span class="rc-key">${_esc(k)}</span>
      <span class="rc-labelcol">
        <span class="rc-label">${_esc(label)}</span>
        ${triggerLine}
        ${rebranchLine}
      </span>
      ${hotkeyPill}
      ${_bandDots(confidence)}
      ${srcPill}
    </button>`;
}

// The first usable value, in source-priority order: a non-empty string
// capped at CTX_STR_MAX, or a finite number in (0, CTX_NUM_MAX]. The || chain
// this replaces skipped "" and 0 the same way, but passed objects, NaN,
// Infinity, negatives and megabyte strings straight into the POST body.
function _ctxStr(...vals) {
  for (const v of vals) {
    if (typeof v === "string" && v) return v.slice(0, CTX_STR_MAX);
  }
  return "";
}

function _ctxNum(...vals) {
  for (const v of vals) {
    if (typeof v === "number" && Number.isFinite(v) && v > 0 && v <= CTX_NUM_MAX) return v;
  }
  return 0;
}

function _obj(v) {
  return v && typeof v === "object" && !Array.isArray(v) ? v : {};
}

function _gameContextSnapshot(state) {
  const s = _obj(state);
  const coach = _obj(s.coach);
  const lc = _obj(s.liveclient);
  return {
    mode_key:     _ctxStr(s.mode_key),
    champion:     _ctxStr(coach.champion, lc.champion),
    level:        _ctxNum(lc.level, coach.level),
    game_time_s:  _ctxNum(lc.game_time_s, coach.game_time_s),
    kda:          _ctxStr(coach.kda, lc.kda),
    cs:           _ctxNum(coach.cs, lc.cs),
  };
}

// The stored dashboard token, "" when there is none or storage is off
// (a sandboxed or storage-disabled page throws on the localStorage read;
// that must cost the header, never the POST - the shell injects it anyway).
function _storedToken(name) {
  try {
    const ls = globalThis.localStorage;
    const v = ls && typeof ls.getItem === "function" ? ls.getItem(name) : null;
    return typeof v === "string" ? v : "";
  } catch (_e) {
    return "";
  }
}

/**
 * POST one pick to /api/coach-choice.
 *
 * @returns {Promise<boolean>} true only when the server answered 2xx; a
 *   non-2xx, a network error or no answer within timeoutMs is false (and
 *   logged to the console), never a throw.
 */
async function _postSelection(chip, state, timeoutMs = POST_TIMEOUT_MS) {
  const body = {
    choice_key:    chip.dataset.key,
    choice_label:  chip.dataset.label,
    confidence:    chip.dataset.confidence,
    source_tag:    chip.dataset.source,
    game_context:  _gameContextSnapshot(state),
  };
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), timeoutMs) : null;
  try {
    // PKG-6 WA7: a control endpoint behind the RC_DASH_TOKEN gate - send the
    // token like every other gated caller (the shell also injects it).
    const token = _storedToken("rc_dash_token");
    const r = await fetch("/api/coach-choice", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(token ? { "X-RC-Token": token } : {}) },
      body: JSON.stringify(body),
      ...(ctl ? { signal: ctl.signal } : {}),
    });
    releaseBody(r); if (!r || !r.ok) {  // RM-2174: the reply is never read
      console.warn("coach-choice POST failed:", r ? r.status : "no response");
      return false;
    }
    return true;
  } catch (e) {
    console.warn("coach-choice POST error:", e);
    return false;
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

// An attribute write that never throws: this module runs inside main.js's
// envelope handler, so a host without setAttribute costs the attribute only.
function _setAttr(el, name, value) {
  if (el && typeof el.setAttribute === "function") el.setAttribute(name, value);
}

// S144-U-765: the pick is said the way it is drawn - aria-pressed "true"
// exactly on the chip that draws the .rc-selected ring, "false" on the rest
// (an unsaved pick drops both together), so a screen reader hears which
// chip is picked and hears an unsaved pick undo itself.
function _markSelected(mount) {
  if (!mount || typeof mount.querySelectorAll !== "function") return;
  mount.querySelectorAll(".rc-chip").forEach((c) => {
    const on = c.dataset.key === _lastSelectedKey;
    c.classList.toggle("rc-selected", on);
    _setAttr(c, "aria-pressed", on ? "true" : "false");
  });
}

// S144-U-766: the one polite status line inside the group (painted with the
// chips in renderCoachChoices, visually hidden by .rc-choice-say), so the
// save outcome the bubble draws is also said.
const SAY_CLASS = "rc-choice-say";
const SAY_HTML = `<span class="${SAY_CLASS}" role="status" aria-live="polite" aria-atomic="true"></span>`;
// Bumped on every write, so a deferred write never lands over a newer one.
let _saySeq = 0;

// Say the outcome of a pick: "Picked A, <label>." or "Not saved: A,
// <label>. Pick it again to resend." The line is emptied first and written
// on the next task, so the same outcome twice is two changes (a screen
// reader skips a write that leaves the text as it was).
function _sayOutcome(mount, chip, saved) {
  if (!mount || typeof mount.querySelector !== "function" || !chip) return;
  const say = mount.querySelector(`.${SAY_CLASS}`);
  if (!say) return;
  const key = (chip.dataset && chip.dataset.key) || "";
  const label = (chip.dataset && chip.dataset.label) || "";
  const name = label ? `${key}, ${label}` : key;
  const msg = saved ? `Picked ${name}.` : `Not saved: ${name}. Pick it again to resend.`;
  const seq = ++_saySeq;
  say.textContent = "";
  setTimeout(() => {
    if (seq === _saySeq && say.isConnected !== false) say.textContent = msg;
  }, 50);
}

// Brief bubble over the chip so a hotkey-driven pick (no mouse cursor near
// the chip) still shows whether the choice was logged. aria-hidden
// (S144-U-766): the status line says it, and the chip's name never changes.
function _ackBubble(chip, saved) {
  if (typeof document === "undefined" || !chip || typeof chip.appendChild !== "function") return;
  const bubble = document.createElement("span");
  bubble.className = saved ? "rc-ack-bubble" : "rc-ack-bubble rc-ack-fail";
  _setAttr(bubble, "aria-hidden", "true");
  bubble.textContent = saved ? "PICKED" : "NOT SAVED";
  chip.appendChild(bubble);
  if (typeof requestAnimationFrame === "function") {
    requestAnimationFrame(() => bubble.classList.add("show"));
  } else {
    bubble.classList.add("show");
  }
  setTimeout(() => bubble.remove(), 900);
}

function _activateChip(mount, chip, state) {
  if (!chip) return;
  const key = chip.dataset.key;
  if (_lastSelectedKey === key) return;
  _lastSelectedKey = key;
  const seq = ++_pickSeq;
  _markSelected(mount);
  _postSelection(chip, state).then((saved) => {
    // Not logged: drop the selection so the same key can be sent again -
    // unless a newer pick (or a repaint) has superseded this one.
    if (!saved && seq === _pickSeq && _lastSelectedKey === key) {
      _lastSelectedKey = null;
      _markSelected(mount);
    }
    _ackBubble(chip, saved);
    _sayOutcome(mount, chip, saved);
  }).catch(() => {});
}

function _onAltDigitKeydown(ev) {
  if (!ev.altKey) return;
  if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
  // ev.code is layout-stable (e.g. Digit1) vs ev.key which depends on
  // OS layout. Browsers also emit ev.key for Alt+digit on most layouts
  // - check both for robustness.
  let key = null;
  if (ev.code === "Digit1" || ev.key === "1") key = "A";
  else if (ev.code === "Digit2" || ev.key === "2") key = "B";
  else if (ev.code === "Digit3" || ev.key === "3") key = "C";
  if (!key) return;
  const chip = _chipByKey[key];
  // S144-U-1040: a chip with no box is not on screen (the dashboard shows this
  // grid on no view; the overlay can hide the widget), so it is never picked
  // and the key is left to the browser.
  if (!chip || chip.getClientRects().length === 0) return;
  ev.preventDefault();
  ev.stopPropagation();
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  _activateChip(mount, chip, _latestState);
}

// Bind ALT+1/2/3 once at module load. The handler is a NO-OP when no
// choice is on screen, so the bind is safe even before the first coach tick.
if (typeof window !== "undefined" && !window.__rcCoachChoicesAltBound) {
  window.addEventListener("keydown", _onAltDigitKeydown, { capture: true });
  window.__rcCoachChoicesAltBound = true;
}

export function renderCoachChoices(state) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  // Stash the freshest state in module scope so the keydown handler
  // (which fires outside this function's closure) can build a
  // game_context snapshot at the moment the operator hits Alt+N.
  _latestState = state;
  const coach = (state && state.coach) || {};
  // B4 (RM-189): the A/B decision chips are the most literal form of the
  // banned artefact (a notification dictating player action from live game
  // state), and #rn-choices is one of only three mounts the overlay shell
  // keeps visible. Coercing to [] here reuses the existing clear-and-hide
  // branch below rather than adding a second teardown path. The server has
  // already blanked coach.choices; this catches a replayed cached tick.
  const choices = _normalizeChoices(
    (directivesAllowed(state) && Array.isArray(coach.choices)) ? coach.choices : []);
  const sig = _chipsSignature(choices);
  if (choices.length === 0) {
    if (_lastSig !== "") {
      mount.innerHTML = "";
      mount.hidden = true;
      _lastSig = "";
      _lastSelectedKey = null;
      _pickSeq += 1;
      _saySeq += 1;
      _chipByKey = {};
    }
    return;
  }
  if (sig === _lastSig) return;
  _lastSig = sig;
  _lastSelectedKey = null;
  _pickSeq += 1;
  mount.hidden = false;
  // S144-U-765: the 2-3 chips are one choice, so the mount is one group
  // named for it (each chip starts aria-pressed "false" in _chipHtml).
  _setAttr(mount, "role", "group");
  _setAttr(mount, "aria-label", "Coach choices");
  // S144-U-766: the status line paints with the chips (empty), so it is in
  // the accessibility tree before the first pick writes to it.
  _saySeq += 1;
  // S144-U-954: the innerHTML swap destroys a focused chip and drops focus
  // to <body> mid-game. Focus that was on a chip moves to the new chip with
  // the same key, else to the first chip; focus anywhere else is not moved.
  const focusKey = _focusedChipKey(mount);
  mount.innerHTML = choices.map(_chipHtml).join("") + SAY_HTML;
  _chipByKey = {};
  mount.querySelectorAll(".rc-chip").forEach((chip) => {
    _chipByKey[chip.dataset.key] = chip;
    chip.addEventListener("click", () => _activateChip(mount, chip, _latestState));
  });
  if (focusKey !== null) {
    const next = _chipByKey[focusKey] || mount.querySelector(".rc-chip");
    if (next && typeof next.focus === "function") next.focus({ preventScroll: true });
  }
}

// The key of the chip in `mount` that holds focus, or null when focus is
// not on one of its chips.
function _focusedChipKey(mount) {
  if (typeof document === "undefined") return null;
  const ae = document.activeElement;
  if (!ae || typeof ae.closest !== "function") return null;
  const chip = ae.closest(".rc-chip");
  if (!chip || !mount.contains(chip)) return null;
  return (chip.dataset && chip.dataset.key) || "";
}

// Test seam.
export const _internals = {
  _text,
  _normalizeChoices,
  _postSelection,
  _storedToken,
  POST_TIMEOUT_MS,
  MAX_CHIPS,
  _chipsSignature,
  _bandDots,
  _chipHtml,
  _esc,
  _gameContextSnapshot,
  _onAltDigitKeydown,
  _activateChip,
  _KEY_TO_DIGIT,
  MOUNT_ID,
};
