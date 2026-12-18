// Shared mutable state and view-routing constants.
// Panels import `state` and mutate its properties; they never re-assign the binding.

export const state = {
  mode: "client",      // current game mode tag
  frames: 0,
  logCount: 0,
  lastTouch: {         // epoch seconds per panel (drives staleness indicators)
    right_now: 0,
    item_build: 0,
  },
  latest: Object.create(null), // mode -> latest coaching payload cache
  lastSseTs: 0,        // ms timestamp of last SSE event (dedup vs. HTTP fallback)
  lastStateHttpTs: 0,  // ms timestamp of the last /api/state row the HTTP fallback drew
  // /api/state.mode_key is the canonical preflip/in-game resolver
  // (resolve_mode_key + cs_retention). onState records it here so
  // onHealth can defer to it instead of flapping body[data-mode] when
  // its own health source isn't preflip-mirrored. See onHealth in main.js.
  lastStateMode: "",   // last env.mode (mode_key) seen by onState
  lastStateModeTs: 0,  // ms timestamp of that observation
  spellCds: Object.create(null), // champion|spell -> {remaining, anchor}
};

// Staleness thresholds per panel (seconds from spec S5).
export const CADENCE = {
  right_now:  { stale: 4,   severe: 12 },
  item_build: { stale: 90,  severe: 300 },
  // S144-U-264 / S144-U-265: the retired Map State shell's minimap key
  // and the retired NEXT panel's key are gone.
};

// All navigable view IDs (matches data-view attribute and URL hash).
// s209: dropped "loading" - games load too fast for the screen to be
// useful; ChampSelect now transitions directly to active-match.
export const VIEW_IDS = [
  "home", "lobby", "champ-select", "active-match", "last-match",
  "session", "history", "historical-pgr", "replay",
  "user-builds", "build-insights", "settings",
];

export const VIEW_LABELS = {
  "home": "Home", "lobby": "Pre-Game Lobby",
  "champ-select": "Champ Select",
  "active-match": "Active Match",
  "last-match": "Post Game Review",
  "session": "Session", "history": "History",
  // HIST2: detached historical PGR (archive of a clicked History/Session
  // match row). Manual-only - the auto-derive view-router never selects
  // it; it is reached solely via a row click.
  "historical-pgr": "Post Game Review (Archive)",
  "replay": "Replay",
  "user-builds": "User Builds",
  "build-insights": "Build Insights",
  "settings": "Settings",
};

// S144-U-622: the one way a panel module moves the dashboard to a view as
// the operator's manual pick. main.js keeps its view-router closures
// private, so panels used to probe window._viewSaveManual and
// window._viewResolveAndApply, which nothing assigns: the hash routed the
// view but localStorage rc-view-manual kept the old pick, and the next
// no-hash launch (what rc-shell loads) reopened it (Back from an archive
// review reopened "no match selected"). This sets the hash and asks the
// router, which listens for VIEW_NAV_EVENT in _viewWireOnce and saves the
// id the way its own view menu does. Returns false for an unknown id.
// Guard: tests/snapshot_panels/test_pgr_view_nav_manual_s144u622.py.
export const VIEW_NAV_EVENT = "rc:view-nav";
export function requestView(viewId) {
  if (!VIEW_IDS.includes(viewId)) return false;
  try { location.hash = "#" + viewId; } catch (_) {}
  try {
    document.dispatchEvent(
      new CustomEvent(VIEW_NAV_EVENT, { detail: { view: viewId } }));
  } catch (_) {}
  return true;
}

// S144-T-1971: state.latest and state.spellCds are keyed by strings this
// module does not author (main.js onState writes state.latest[env.mode]
// straight off the SSE JSON), so both carry NO prototype: a "__proto__"
// mode is an ordinary slot instead of re-prototyping the cache onto its
// payload (every absent slot - lcu, liveclient, coach, mode_key - then read
// the payload's field through inheritance), and an Object.prototype key
// never reads as a cached slot. Object.values / JSON.stringify are
// unaffected; nothing calls a method on either object.
//
// S144-T-1972 / S144-T-1973: the registries below are shared by every
// importer and read on every view change and staleness sweep, so they are
// frozen. VIEW_IDS is the only gate applyView and _viewFromHash check an
// id against; a push would have registered a mountless view at runtime,
// past the RM-340 static guard. VIEW_LABELS and CADENCE also lose their
// prototype, so a lookup of an inherited name ("constructor",
// "__proto__") is undefined and falls back instead of handing back the
// Object function or Object.prototype (a .toUpperCase() on it threw). The
// literals above stay plain so the Python registry parsers still read them.
Object.freeze(VIEW_IDS);
Object.freeze(Object.setPrototypeOf(VIEW_LABELS, null));
for (const row of Object.values(CADENCE)) Object.freeze(row);
Object.freeze(Object.setPrototypeOf(CADENCE, null));

// View-router mutable state (current + manual override + banner tracking).
//
// s171 added ``gameStarted`` - a sticky "highest game-state we've seen
// this session" flag (champ-select | in-progress | null). Phase GameStart
// records "in-progress"; no code writes a "game-start" value (S144-T-1974).
// Used by _viewAutoDerive to ride through transient LCU phase=null /
// phase=Lobby blips during the CS->loading->game flip without flushing
// the view back to home/lobby. Cleared on stable post-game phases.
export const _VIEW = {
  current: null,
  manual: null,
  bannerDismissed: null,
  gameStarted: null,
};
