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
// Gated surfaces (each keeps its DOM node, but the gated row is COLLAPSED with
// display:none: the callers paint the "-" no-data sentinel and the stats panel's
// own empty-row pass (right_now.js _hideEmptyStatRows) then hides the row, as for
// any data-less row; the DOM test asserts display:none in a distributed build).
// This is a fixed per-build collapse, not a runtime reflow: the distribution
// state is decided once when the page is served and never changes while it is
// open, so nothing shifts as data arrives or goes away, which is the case the
// no-reflow-on-data-absence rule guards against):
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
