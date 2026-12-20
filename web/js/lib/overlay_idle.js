// overlay_idle.js - RC2 Phase 4.2 overlay auto-hide (idle recede).
//
// The non-intrusive overlay should stop competing with the game when nothing
// is happening. After no coach-content change AND no pointer or key activity
// on the HUD for ~IDLE_DELAY_MS the renderer stamps data-rc-idle="1" on the
// body and overlay.css eases the widgets to a gentle 0.85 opacity (s136-T12:
// was 0.12, which left a quiet TFT HUD near-invisible); the next coach change,
// a mouse move over a widget or a key press snaps it back to full. This is an
// OPACITY recede, not display:none - a hard hide mid-game would remove coaching the operator may
// need at a glance.
//
// What counts as "something happening" (S144-T-1901..1905, true-audit s144):
//   - a change in a watched mount's rendered TEXT (text nodes plus each item
//     icon's alt), not a DOM mutation. The
//     #am-call-body live render cleared and re-appended its lines on every
//     state tick (until S144-U-975 gated it on its words), so counting
//     mutations kept the HUD awake for the whole game and the recede never
//     happened in-game;
//   - the layout's own chrome (overlay_layout.js re-appends its drag handle and
//     hotkey hint INTO the rn-* mounts after a renderer rebuild drops them) is
//     not content and is left out of the text signature;
//   - pointer MOVES only over an .ovx-widget. The overlay window spans the whole
//     display with mouse moves forwarded ({forward:true}), so every cursor move
//     over the game reached this page and woke the HUD. A pointerdown still
//     wakes it anywhere (it only reaches the page while the overlay is
//     interactive, which is overlay activity by definition).
//   - any keydown (S144-U-934). The overlay window takes keyboard focus only
//     on the operator's explicit ACTIVE intent (rc-shell effectiveFocusable),
//     so a key press reaching the page is overlay activity by the same rule
//     as a pointerdown. The launcher menu is keyboard operable (Enter / Space
//     on its icon, Tab through its rows, Escape out); without this a
//     keyboard-driven session receded to 0.85 mid-interaction. Capture
//     phase, so no target handler can swallow it. A programmatic focus (the
//     menu's own focus restore across a repaint) is not a key press and
//     does not wake it.
//
// The quiet window is timed on a MONOTONIC clock (performance.now) so a wall-
// clock step neither freezes nor fires the recede; a clock that does step back
// (an injected or fallback clock) restarts the window instead of holding the
// HUD awake for the length of the step.
//
// Overlay-scoped + additive: initOverlayIdle is a no-op outside
// body[data-shell="overlay"] (and main.js only calls it on the overlay route),
// it touches only a body data attribute (the live .ov-pulse change-glow path is
// untouched), and the dim is pure CSS. A second init returns the live handle
// instead of wiring a second interval / observer set; stop() releases every
// observer, listener and timer and clears the attribute. The pure decisions
// (isIdle / planIdle / contentSig / isHudPointerEvent) and the DOM apply
// (applyIdleAttr) are split out so node tests drive them with no jsdom
// (tests/test_overlay_idle_rc2.py, web/js/lib/overlay_idle.test.mjs).

// Body attribute the CSS idle rule keys on (overlay.css section 6).
const IDLE_ATTR = "data-rc-idle";
// Quiet-time before the HUD recedes. 8s: long enough that a steadily-updating
// coach (state ticks that change content) never dims, short enough that a
// genuinely idle lane recedes within a few seconds.
const IDLE_DELAY_MS = 8000;
// How often the idle check loop runs (cheap; just a time compare + maybe one
// attribute write).
const IDLE_TICK_MS = 1000;
// The overlay dock mounts whose content changes count as "something happening"
// (mirrors overlay_pulse.js TARGETS): a new coach call, a build rebuild, a
// callout / lead / choice update.
const IDLE_MOUNT_IDS = [
  "am-call-body",
  "am-build-body",
  "rn-lead",
  "rn-choices",
  "rn-callouts",
];
// Layout chrome overlay_layout.js injects into widget mounts (_makeHandle,
// _makeHotkeyHint) - never rendered coach content (same set as overlay_pulse).
const CHROME_SEL = ".ovx-handle, .ovx-hotkey-hint";
// The HUD element the idle dim applies to (overlay.css section 6).
const HUD_SEL = ".ovx-widget";

const ELEMENT_NODE = 1;
const TEXT_NODE = 3;
const CDATA_SECTION_NODE = 4;

/**
 * Milliseconds on a monotonic clock. performance.now() never steps with the
 * system clock; Date.now() is only the fallback for a host without it.
 * @returns {number}
 */
function monotonicNowMs() {
  const perf = globalThis.performance;
  if (perf && typeof perf.now === "function") {
    const t = perf.now();
    if (Number.isFinite(t)) return t;
  }
  return Date.now();
}

/**
 * Has the overlay been quiet (no activity) for at least delayMs?
 * Pure - the single decision the loop and the test share.
 * @param {number} lastActivityMs - timestamp of the last content change / hover.
 * @param {number} nowMs - current timestamp.
 * @param {number} [delayMs] - quiet threshold (defaults to IDLE_DELAY_MS).
 * @returns {boolean} true iff idle. A non-finite lastActivityMs/nowMs reads as
 *   "just active" (not idle) so a never-stamped overlay never starts dimmed.
 */
function isIdle(lastActivityMs, nowMs, delayMs) {
  if (!Number.isFinite(lastActivityMs) || !Number.isFinite(nowMs)) {
    return false;
  }
  const d = Number.isFinite(delayMs) && delayMs > 0 ? delayMs : IDLE_DELAY_MS;
  return nowMs - lastActivityMs >= d;
}

/**
 * Pure next idle-state from a prev state + the current time. Carries
 * lastActivityMs forward unchanged (only an activity event resets it) and
 * recomputes idle. The driver maps {idle} onto the body attribute.
 * @param {{lastActivityMs:number, idle:boolean}} prev
 * @param {number} nowMs
 * @param {number} [delayMs]
 * @returns {{lastActivityMs:number, idle:boolean}}
 */
function planIdle(prev, nowMs, delayMs) {
  const p = prev && typeof prev === "object" ? prev : {};
  const last = Number.isFinite(p.lastActivityMs) ? p.lastActivityMs : NaN;
  return { lastActivityMs: last, idle: isIdle(last, nowMs, delayMs) };
}

/**
 * Set / clear the idle attribute on the body element. Idempotent + null-safe.
 * @param {Element|null} body
 * @param {boolean} idle
 * @returns {boolean} the applied idle value (false on a null body).
 */
function applyIdleAttr(body, idle) {
  if (!body || typeof body.setAttribute !== "function") {
    return false;
  }
  if (idle) {
    body.setAttribute(IDLE_ATTR, "1");
  } else if (typeof body.removeAttribute === "function") {
    body.removeAttribute(IDLE_ATTR);
  }
  return !!idle;
}

function _isChrome(node) {
  return node.nodeType === ELEMENT_NODE &&
    typeof node.matches === "function" && node.matches(CHROME_SEL);
}

/**
 * The rendered text of a mount, in document order, with layout chrome left
 * out. Two renders that paint the same words have the same signature however
 * many nodes they replaced. Pure over any {nodeType, data, childNodes} tree.
 * @param {Node|null} mount
 * @returns {string}
 */
function contentSig(mount) {
  if (!mount || typeof mount !== "object") return "";
  let out = "";
  const stack = [mount];
  while (stack.length) {
    const n = stack.pop();
    if (!n || typeof n !== "object") continue;
    if (n.nodeType === TEXT_NODE || n.nodeType === CDATA_SECTION_NODE) {
      out += typeof n.data === "string" ? n.data : "";
      continue;
    }
    if (n !== mount && _isChrome(n)) continue;
    // An item icon carries its meaning in alt, not in a text node (the DS
    // build rows are <img alt=name> only), so a build swap must still read as
    // a change. alt, not src: the DDragon CDN retry rewrites src, not meaning.
    if (n.nodeType === ELEMENT_NODE && typeof n.tagName === "string" &&
        n.tagName.toUpperCase() === "IMG") {
      out += "[img " + (typeof n.alt === "string" ? n.alt : "") + "]";
    }
    const kids = n.childNodes;
    if (!kids || typeof kids.length !== "number") continue;
    for (let i = kids.length - 1; i >= 0; i -= 1) stack.push(kids[i]);
  }
  return out;
}

/**
 * Is this pointer event over the HUD (an .ovx-widget or inside one)? A move
 * over the bare overlay page is a move over the GAME underneath it.
 * @param {Event|null} e
 * @returns {boolean}
 */
function isHudPointerEvent(e) {
  const t = e && typeof e === "object" ? e.target : null;
  if (!t || t.nodeType !== ELEMENT_NODE || typeof t.closest !== "function") {
    return false;
  }
  return !!t.closest(HUD_SEL);
}

// Live handle per body, so a repeat init never stacks a second interval,
// observer set or listener pair on the same page.
const _handles = new WeakMap();

/**
 * Wire the idle recede on the overlay shell. No-op (returns 0) outside the
 * overlay surface or with no DOM. Returns the live handle
 * {wired, timer, tick, bump, stop, state}; a repeat call returns the same one.
 * opts (tests): {doc, win, now, delayMs}.
 */
function initOverlayIdle(opts) {
  const o = opts && typeof opts === "object" ? opts : {};
  const doc = o.doc || (typeof document !== "undefined" ? document : null);
  const win = o.win || (typeof window !== "undefined" ? window : null);
  const body = doc ? doc.body : null;
  if (!body || !body.dataset || body.dataset.shell !== "overlay") {
    return 0;
  }
  const live = _handles.get(body);
  if (live) return live;

  const now = typeof o.now === "function" ? o.now : monotonicNowMs;
  const delayMs = Number.isFinite(o.delayMs) && o.delayMs > 0 ? o.delayMs : IDLE_DELAY_MS;
  const st = { lastActivityMs: now(), idle: false };
  let stopped = false;
  // A stale attribute (an earlier init on this body) must not start the HUD dim.
  applyIdleAttr(body, false);

  function bump() {
    if (stopped) return;
    st.lastActivityMs = now();
    if (st.idle) {
      st.idle = false;
      applyIdleAttr(body, false);
    }
  }

  const observers = [];
  if (typeof MutationObserver === "function") {
    for (const id of IDLE_MOUNT_IDS) {
      const mount = doc.getElementById(id);
      if (!mount) continue;
      let lastSig = contentSig(mount);
      const obs = new MutationObserver(() => {
        const sig = contentSig(mount);
        if (sig === lastSig) return; // same words repainted: not activity
        lastSig = sig;
        bump();
      });
      obs.observe(mount, { childList: true, subtree: true, characterData: true });
      observers.push(obs);
    }
  }
  function onPointerMove(e) {
    if (isHudPointerEvent(e)) bump();
  }
  function onPointerDown() {
    bump();
  }
  function onKeyDown() {
    bump();
  }
  doc.addEventListener("pointermove", onPointerMove, true);
  doc.addEventListener("pointerdown", onPointerDown, true);
  doc.addEventListener("keydown", onKeyDown, true);

  function tick() {
    if (stopped) return;
    const t = now();
    // A clock that stepped back restarts the quiet window rather than holding
    // the HUD awake until it catches up.
    if (Number.isFinite(t) && Number.isFinite(st.lastActivityMs) && t < st.lastActivityMs) {
      st.lastActivityMs = t;
    }
    const idle = isIdle(st.lastActivityMs, t, delayMs);
    if (idle !== st.idle) {
      st.idle = idle;
      applyIdleAttr(body, idle);
    }
  }
  const setI = win && typeof win.setInterval === "function" ? win.setInterval.bind(win) : setInterval;
  const clearI = win && typeof win.clearInterval === "function" ? win.clearInterval.bind(win) : clearInterval;
  const timer = setI(tick, IDLE_TICK_MS);

  const handle = { wired: observers.length, timer, tick, bump, stop, state: st };
  function stop() {
    if (stopped) return;
    stopped = true;
    for (const obs of observers) obs.disconnect();
    doc.removeEventListener("pointermove", onPointerMove, true);
    doc.removeEventListener("pointerdown", onPointerDown, true);
    doc.removeEventListener("keydown", onKeyDown, true);
    clearI(timer);
    st.idle = false;
    applyIdleAttr(body, false);
    if (_handles.get(body) === handle) _handles.delete(body);
  }
  _handles.set(body, handle);
  return handle;
}

// Dual export: ESM for the browser (import { initOverlayIdle }), CJS for the
// node test (require). The browser never sees `module`; node takes the CJS export.
if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    IDLE_ATTR, IDLE_DELAY_MS, IDLE_TICK_MS, IDLE_MOUNT_IDS,
    isIdle, planIdle, applyIdleAttr, initOverlayIdle,
    contentSig, isHudPointerEvent, monotonicNowMs,
  };
}
export {
  IDLE_ATTR, IDLE_DELAY_MS, IDLE_TICK_MS, IDLE_MOUNT_IDS,
  isIdle, planIdle, applyIdleAttr, initOverlayIdle,
  contentSig, isHudPointerEvent, monotonicNowMs,
};
