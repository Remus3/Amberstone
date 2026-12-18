// Formalize the sig-on-container render-dedup pattern used throughout the dashboard.
//
// Usage:
//   if (idempotentRender(container, sig)) return;  // skip - content unchanged
//   // ... rebuild container.innerHTML ...
//
// Returns true when the sig matches (caller should return early).
// Returns false when the sig differs, having already stamped the new sig on the container.
//
// The "direct sig on element" variant (dataset.sig) is used when callers manage
// their own rendering loop; this helper handles the guard + stamp in one call.
export function idempotentRender(container, sig) {
  if (!container) return true;
  if (container.dataset.sig === String(sig)) return true;
  container.dataset.sig = String(sig);
  return false;
}

// Compute a stable content signature from any set of values.
// Lightweight alternative to JSON.stringify for arrays of primitives.
export function makeSig(...parts) {
  return parts.map(p => (p == null ? "" : String(p))).join("|");
}

// Stream-level render gate (RC2 6.3). The per-container idempotentRender
// dedups one element; makeStreamGate dedups a whole push STREAM where the
// entire payload is the unit of change. The SSE intake (main.js) re-runs the
// full render pipeline on every event - including the 15s forced heartbeat
// (byte-identical data) and, at the L4 0.5s tick, near-duplicates. The gate
// holds the last signature so the caller can skip a redundant re-render while
// still updating liveness (state.lastSseTs) on every event.
//
// Usage:
//   const gate = makeStreamGate();
//   es.onmessage = (ev) => {
//     state.lastSseTs = Date.now();      // liveness ALWAYS
//     if (!gate.changed(ev.data)) return; // identical -> skip the pipeline
//     ... render ...
//   };
//
// changed(sig) returns true (and stamps) when sig differs from the last seen,
// false when identical. null/undefined coerce to a stable string (never throw).
export function makeStreamGate() {
  let last = null;
  return {
    changed(sig) {
      const s = sig == null ? "" : String(sig);
      if (s === last) return false;
      last = s;
      return true;
    },
    reset() { last = null; },
  };
}

// S144-U-1011 - the :8891 socket broadcasts each watched coach file as it is on
// disk, tagged with the file's own mode. /api/state serves the same file merged
// with the live block, the TFT round file and the resolved mode, so a raw push
// is a worse copy of a row the page already has: it took the TFT board off the
// screen and turned an ARAM page to SR. It draws only when no row is this
// fresh. 20 s is the stream's 15 s heartbeat plus slack.
// Guards: raw_push_superseded.test.mjs, tests/snapshot_panels/
// test_raw_file_push_never_overdraws_the_state_row_s144u1011.py.
export const STATE_ROW_FRESH_MS = 20000;

/**
 * True when an /api/state row is fresh enough to skip a raw coach-file push.
 *
 * @param {{lastSseTs: number, lastStateHttpTs: number}} st - the row stamps, ms.
 * @param {number} [nowMs] - the clock, for tests.
 * @returns {boolean}
 */
export function rawPushSuperseded(st, nowMs = Date.now()) {
  const last = Math.max(st.lastSseTs || 0, st.lastStateHttpTs || 0);
  const age = nowMs - last;
  return last > 0 && age >= 0 && age < STATE_ROW_FRESH_MS;
}
