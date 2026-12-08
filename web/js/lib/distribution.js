// distribution.js - RM-2164 (docs/AMBERSTONE_PUBLIC_APP.md section 2a RULING E).
//
// A DISTRIBUTED (public) build must not show a power-spike surface: Overwolf's
// LoL policy bars power-spike alerts. The operator's own box is unchanged.
//
// The server marks a distributed bundle by writing DISTRIBUTION_BUILD at the
// bundle root (tools/build_portable.py --distribution, core/distribution.py)
// and stamping `data-distribution="1"` on <body> when it serves index.html
// (dashboard/routes_static.py). Reading it here is synchronous and needs no
// state payload, so there is no first-paint window where a spike surface could
// show, and every transport (SSE, WS, HTTP poll) sees the same answer.
//
// DEFENCE IN DEPTH ONLY, like lib/live_directive_gate.js: the build also
// refuses to ship the scouting modules (RM-2163); the spike surfaces are
// client-rendered from the coaching payload, so this module is the gate.
//
// Gated surfaces (each keeps its DOM row: the slot paints the "-" sentinel or
// stays hidden, never collapses, per the no-reflow-on-data-absence rule):
//   - panels/right_now.js   #st-spike-status (powerspike_status, next_spike), #st-spike-map
//   - panels/active_match.js  #am-spike-markers (panels/spike_markers.js)
//   - main.js               the level-pill "spike" highlight at 6 / 11 / 16

// True when this page was served by a distribution build.
export function isDistribution(doc = globalThis.document) {
  const body = doc && doc.body;
  return !!(body && body.dataset && body.dataset.distribution === "1");
}

// `value` on the personal tool; null (the callers' "-" sentinel) in a
// distributed build.
export function unlessDistribution(value, doc = globalThis.document) {
  return isDistribution(doc) ? null : value;
}
