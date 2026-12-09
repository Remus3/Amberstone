// s213 v2: champion 2-piece tag lookup for the enemies panel.
//
// Mirrors the lol_descriptions.js pattern - lazy-fetches once on first
// access, dispatches `rc:champion-tags-ready` when the cache lands so
// dependent panels can re-render. Returns `{tags: [t1, t2], primary,
// attack, magic, defense}` per champion display name (shape built by
// dashboard/routes_dictionary.py _champion_tag_entry).
//
// Callers: champ_select.js (enemy-cell tags, rendered through innerHTML and
// a class name built from t.toLowerCase()) and stats_panel.js _detectRole
// (entry.primary / entry.tags[0]).
//
// True-audit s144 (S144-T-1214..1220) contract:
//   * a successful load is cached for the page life and fires the ready
//     event once;
//   * a failed load (non-ok status, network error, timeout, a body that is
//     not JSON or not a usable champion map) is NOT cached: the next call
//     after a backoff retries, and inside the backoff no call re-fetches
//     (championTags runs per enemy cell per render) - the same contract
//     core/ loaders pin in tests/test_rm439_failed_load_not_cached.py;
//   * a failure streak warns ONCE on the console, never silently;
//   * the cache is a null-prototype map read by own key only, so a payload
//     "__proto__" key or a lookup of "constructor" is never a champion;
//   * an entry whose shape the callers would choke on (non-list tags, a
//     non-string or markup-bearing tag, a non-string primary) is dropped at
//     this trust boundary instead of reaching an innerHTML sink;
//   * every request carries a timeout, so a hung fetch cannot hold the
//     in-flight slot forever.

import { releaseBody } from "./helpers.js";

const _ROUTE = "/api/dictionary/champion-tags";

// A tag is rendered as text inside innerHTML AND as a CSS class suffix, so
// it must be a short plain token. The server only emits CC / BURST / AD /
// AP / TANK / BRUISER / ASSASSIN / SUPPORT / ADC / MAGE / FLEX.
const _TAG_RE = /^[A-Za-z0-9_-]{1,24}$/;

const _cfg = {
  now: () => Date.now(),
  retryMs: 10000,     // backoff after a failed load
  timeoutMs: 15000,   // per-request abort
};

function _emptyMap() {
  return Object.create(null);
}

const _CACHE = {
  ready: false,
  loading: null,
  byName: _emptyMap(),
  retryAt: 0,         // _cfg.now() value before which no retry is made
  warned: false,      // one console warning per failure streak
};

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// Shape check for one payload entry. Returns true when every field a
// caller reads is either absent or of the type the caller assumes.
function _validEntry(entry) {
  if (!entry || typeof entry !== "object" || Array.isArray(entry)) return false;
  if (_hasOwn(entry, "tags")) {
    const tags = entry.tags;
    if (!Array.isArray(tags)) return false;
    for (const t of tags) {
      if (typeof t !== "string" || !_TAG_RE.test(t)) return false;
    }
  }
  if (_hasOwn(entry, "primary") && typeof entry.primary !== "string") return false;
  return true;
}

// Build the lookup map from a payload body; returns null when the body is
// not a champion map or carries no usable entry (a failed load).
function _buildMap(data) {
  if (!data || typeof data !== "object" || Array.isArray(data)) return null;
  const byName = _emptyMap();
  let kept = 0;
  for (const name of Object.keys(data)) {
    const entry = data[name];
    if (!_validEntry(entry)) continue;
    // Store under display-name + spelling variants so callers can pass
    // whatever spelling they have. Drop EVERY apostrophe / space (global
    // regex), matching the server's Python str.replace variants in
    // dashboard/routes_dictionary.py - a string pattern would drop only
    // the first (CodeQL js/incomplete-sanitization).
    byName[name] = entry;
    byName[name.replace(/'/g, "")] = entry;
    byName[name.replace(/ /g, "")] = entry;
    byName[name.replace(/'/g, "").replace(/ /g, "")] = entry;
    kept += 1;
  }
  return kept ? byName : null;
}

function _fail(reason) {
  _CACHE.loading = null;
  _CACHE.retryAt = _cfg.now() + _cfg.retryMs;
  if (!_CACHE.warned) {
    _CACHE.warned = true;
    console.warn(`champion-tags load failed (${reason}); retrying in ${_cfg.retryMs} ms`);
  }
}

async function _fetchBody() {
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), _cfg.timeoutMs) : null;
  try {
    // s213 v3: `default` cache mode (vs `force-cache`) so HTTP
    // validation runs - operator-edited counters / DDragon refreshes
    // pick up without a hard refresh. Body is ~50KB so the
    // round-trip is cheap.
    const init = { cache: "default" };
    if (ctl) init.signal = ctl.signal;
    const r = await fetch(_ROUTE, init);
    if (!r || !r.ok) { releaseBody(r); return { error: `HTTP ${r ? r.status : "no response"}` }; }  // RM-2174
    return { body: await r.json() };
  } finally {
    if (timer !== null) clearTimeout(timer);
  }
}

function _load() {
  if (_CACHE.ready) return Promise.resolve(_CACHE.byName);
  if (_CACHE.loading) return _CACHE.loading;
  if (_cfg.now() < _CACHE.retryAt) return Promise.resolve(_CACHE.byName);
  _CACHE.loading = (async () => {
    let res;
    try {
      res = await _fetchBody();
    } catch (err) {
      const kind = err && err.name === "AbortError" ? "timeout" : (err && err.name) || "error";
      _fail(kind);
      return _CACHE.byName;
    }
    if (res.error) {
      _fail(res.error);
      return _CACHE.byName;
    }
    const byName = _buildMap(res.body);
    if (!byName) {
      _fail("no usable champion entries");
      return _CACHE.byName;
    }
    _CACHE.byName = byName;
    _CACHE.ready = true;
    _CACHE.loading = null;
    _CACHE.warned = false;
    if (typeof document !== "undefined" && document && typeof document.dispatchEvent === "function") {
      try {
        document.dispatchEvent(new CustomEvent("rc:champion-tags-ready"));
      } catch (err) {
        console.warn(`champion-tags ready event failed (${(err && err.name) || "error"})`);
      }
    }
    return _CACHE.byName;
  })();
  return _CACHE.loading;
}

// Public - kick off lazy load on first call. Returns null until the
// cache lands; callers re-render on the `rc:champion-tags-ready` event.
export function championTags(name) {
  if (!_CACHE.ready) _load();
  // byName has a null prototype, so a plain index reads own keys only.
  return _CACHE.byName[name] || null;
}

export function preloadChampionTags() { _load(); }

// Test seam: inject the clock and the backoff / timeout spans.
export const __test = {
  configure(opts) {
    for (const k of ["now", "retryMs", "timeoutMs"]) {
      if (opts && _hasOwn(opts, k)) _cfg[k] = opts[k];
    }
  },
};
