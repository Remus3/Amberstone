// Overlay change-pulse hook (HZ-D1, docs/ELECTRON_OVERLAY.md sec 4B + 7).
//
// The in-game overlay is a passive HUD - the operator plays, they do not
// stare at it. When a mounted overlay panel's rendered content changes
// (new coach call, DS build rebuild landing, a callout firing), its
// container gets the .ov-pulse class for ~1.2s so the one-shot edge-glow
// keyframe in web/css/overlay.css draws peripheral vision. This is the
// "didn't notice mid-game" fix from the overlay plan.
//
// Discipline:
//   - active ONLY when body[data-shell="overlay"]; initOverlayPulse() is
//     a no-op otherwise (and main.js only calls it on the overlay route);
//   - per-container throttle: a render burst (initial fixture landing,
//     SSE reconnect replay) pulses at most once per THROTTLE_MS window,
//     measured on a MONOTONIC clock (a wall-clock step back must not
//     silence the pulse for the length of the step);
//   - observers watch childList + characterData only - NO attribute
//     observation, so toggling the pulse class itself can never feed
//     back into the observer;
//   - the overlay layout's own chrome is not content: overlay_layout.js
//     re-appends its drag handle + hotkey hint INTO the rn-* mounts 150 ms
//     after every renderer rebuild drops them (and rewrites the hint text
//     on a binding change), so a mutation batch made only of that chrome
//     neither glows nor spends the throttle window;
//   - idempotent: a second initOverlayPulse() never wires a duplicate
//     observer on an already-wired mount;
//   - GPU-light: the glow is a one-shot box-shadow animation, no loop.

import { readOverlaySettings } from './lib/overlay_settings.js';

const PULSE_CLASS = "ov-pulse";
const PULSE_MS = 1200;     // matches the 1.2s ov-pulse-edge keyframe
const THROTTLE_MS = 1500;  // min gap between pulses per container

// Layout chrome overlay_layout.js injects into widget mounts (_makeHandle,
// _makeHotkeyHint). Never rendered panel content.
const CHROME_SEL = ".ovx-handle, .ovx-hotkey-hint";

const ELEMENT_NODE = 1;

// RC2 P3.3 LIVE flip (operator-approved 2026-06-22, spec section 5 /
// acceptance A5 motion rationing). right_now.js stamps the S0 pulse-rationing
// decision on #right-now (data-s0-pulse="1" only for the EMERGENCY tier - incl.
// the lethal cue carrying the lethal_incoming passthrough - plus a one-shot
// URGENT cross). The overlay change-pulse now CONSUMES that decision instead of
// firing on ANY mount content change, so a benign content re-render no longer
// glows. Conservative by construction: this can only ever SUPPRESS a pulse that
// fires today (a strict gate added on top of the existing mutation+throttle),
// never add a new one. Fail-soft: a missing #right-now / missing stamp reads as
// "do not pulse" (the safe direction), so a render-order or markup gap silences
// rather than over-fires.
function _s0PulseArmed() {
  const rn = document.getElementById("right-now");
  return !!rn && rn.dataset.s0Pulse === "1";
}

// Observed mount -> the container the glow lands on. container=null
// means the mount element glows itself (the rn-* strip mounts carry
// their own card chrome in overlay mode).
const TARGETS = [
  { mount: "am-call-body",  container: ".am-pane-call" },
  { mount: "am-build-body", container: ".am-pane-build" },
  { mount: "rn-lead",       container: null },
  { mount: "rn-choices",    container: null },
  { mount: "rn-callouts",   container: null },
];

// Mounts already carrying an observer (idempotent init).
const _wired = new WeakSet();

// Milliseconds on a monotonic clock. performance.now() never steps with the
// system clock; Date.now() is only the fallback for a host without it.
function _nowMs() {
  const perf = globalThis.performance;
  if (perf && typeof perf.now === "function") {
    const t = perf.now();
    if (Number.isFinite(t)) return t;
  }
  return Date.now();
}

// The nearest element for a node: itself, or a text node's parent.
function _elementOf(node) {
  if (!node) return null;
  if (node.nodeType === ELEMENT_NODE) return node;
  return node.parentElement || null;
}

// True when the node is, or sits inside, layout chrome within the mount.
// Bounded to the mount so a chrome ancestor OUTSIDE it can never mask real
// content.
function _inChrome(node, mountEl) {
  const el = _elementOf(node);
  if (!el || typeof el.closest !== "function") return false;
  const chrome = el.closest(CHROME_SEL);
  return !!chrome && (typeof mountEl.contains !== "function" || mountEl.contains(chrome));
}

function _isChromeNode(node) {
  return !!node && node.nodeType === ELEMENT_NODE &&
    typeof node.matches === "function" && node.matches(CHROME_SEL);
}

// Does this mutation record change rendered content? A record that edits
// inside chrome, or only adds / removes chrome nodes, does not. Any other
// shape (including an unknown one) counts as content - the pre-filter
// behaviour, so the filter can only ever suppress a chrome-only glow.
function _isContentRecord(rec, mountEl) {
  if (!rec || typeof rec !== "object") return true;
  if (_inChrome(rec.target, mountEl)) return false;
  if (rec.type !== "childList") return true;
  const nodes = [...(rec.addedNodes || []), ...(rec.removedNodes || [])];
  if (nodes.length === 0) return true;
  return nodes.some((n) => !_isChromeNode(n));
}

function _hasContentChange(records, mountEl) {
  if (!Array.isArray(records) || records.length === 0) return true;
  return records.some((r) => _isContentRecord(r, mountEl));
}

function _wire(mountEl, containerEl) {
  const slot = { last: -Infinity, timer: null };
  const obs = new MutationObserver((records) => {
    // Layout chrome re-attached into the mount is not a content change.
    if (!_hasContentChange(records, mountEl)) return;
    // OVL1: the operator can mute the change-pulse. Checked at fire time so the
    // toggle takes effect live without re-wiring the observers.
    if (!readOverlaySettings().pulseNotify) return;
    // RC2 P3.3 LIVE: ration motion to the S0 decision. A benign mount
    // re-render (the common case) leaves data-s0-pulse="0" and is suppressed;
    // only an EMERGENCY tier / one-shot URGENT cross arms the glow.
    if (!_s0PulseArmed()) return;
    const now = _nowMs();
    const elapsed = now - slot.last;
    // A negative gap means the fallback wall clock stepped back: treat the
    // window as passed rather than silencing every pulse until it catches up.
    if (elapsed >= 0 && elapsed < THROTTLE_MS) return;
    slot.last = now;
    containerEl.classList.remove(PULSE_CLASS);
    void containerEl.offsetWidth; // restart the keyframe cleanly
    containerEl.classList.add(PULSE_CLASS);
    if (slot.timer) clearTimeout(slot.timer);
    slot.timer = setTimeout(
      () => containerEl.classList.remove(PULSE_CLASS), PULSE_MS);
  });
  obs.observe(mountEl, {
    childList: true, subtree: true, characterData: true,
  });
  return obs;
}

// Wire observers on the overlay panel mounts. Returns the number of
// mounts carrying an observer after the call (0 when not in overlay mode,
// when no mounts exist or when the host has no MutationObserver - all
// fail-soft, never throws). Repeat calls are idempotent: an already-wired
// mount is counted, never wired twice.
export function initOverlayPulse() {
  if (!document.body || document.body.dataset.shell !== "overlay") return 0;
  if (typeof MutationObserver !== "function") return 0;
  let wired = 0;
  for (const t of TARGETS) {
    const mount = document.getElementById(t.mount);
    if (!mount) continue;
    if (_wired.has(mount)) {
      wired += 1;
      continue;
    }
    // The glow lands on the mount's OWN container. If markup drift ever moves
    // the mount out of it, the mount glows itself - never a foreign element
    // found elsewhere in the document.
    const container = t.container ? (mount.closest(t.container) || mount) : mount;
    _wire(mount, container);
    _wired.add(mount);
    wired += 1;
  }
  return wired;
}
