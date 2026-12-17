// In-flight fetch dedup primitive (item 186).
//
// Multiple panels (coach_decisions for /api/decisions; champ_select +
// item_build for /api/loadout/list) independently fire the same request on
// parallel render/poll cadences. Each fetch costs ~50-150ms server-side.
// When the requests overlap in time, this helper hands every caller a view of
// ONE network request instead of hitting the network N times.
//
// Contract:
//   - Key = method + URL + request headers + (for a string body) the body.
//     Query-string variants are distinct keys (the caller's URL already
//     encodes them, item 171). Header names are case-folded and sorted, so
//     a plain object, a Headers instance and an array of pairs that say the
//     same thing share a key.
//   - Only a string or URL resource is coalesced. A Request object, a
//     non-string body (FormData, Blob, ArrayBuffer, stream), a non-string
//     method and a call carrying an AbortSignal pass straight through to
//     fetch(): their identity cannot be keyed safely, and one caller's abort
//     must never cancel another caller's request.
//   - The entry is evicted on settle PLUS a small grace TTL so back-to-back
//     identical fetches within the TTL still coalesce (covers the typical
//     50-250ms render-storm window). After the TTL fresh fetches go through
//     normally - this is NOT a cache, and the TTL is capped to keep it so.
//   - EVERY caller, the first included, receives its own response.clone().
//     The master Response is never handed out and never read, so a caller
//     that reads its body (.json() / .text()) cannot consume the body a
//     coalesced or late caller still needs. (S144-T-843: the first caller
//     used to receive the master, and every coalesced caller's clone() then
//     threw "Body has already been consumed".)
//   - Errors propagate to all waiters; eviction is immediate on reject so the
//     next fetch retries fresh (no stuck negative cache).
//   - A request still pending DEDUP_MAX_JOIN_MS after it started is not
//     joined: the next caller starts a fresh request, which takes over the
//     key (the old one's waiters keep waiting on it, and its late settle
//     never evicts the newer entry). Before (S144-U-632), a request that
//     never answered was handed to every later caller for the page life,
//     so a caller's own timeout-and-retry (champ_select's user variants,
//     item_build's list) waited on the same hang forever.
//   - Coalescing a non-GET is only right for a read-only endpoint (the wired
//     POSTs /api/loadout/list and /api/loadout/rune-pages are reads). Never
//     route a mutating request through this helper.
//
// Returns a Promise<Response> just like fetch(). Caller calls .ok / .json() /
// .text() on it normally.

const _inflight = new Map();

// Default TTL after settle: 100ms. Covers the typical render-storm window
// where 2 panels mount + fetch within the same animation frame. Override
// per-call via init.dedupTtlMs (escape hatch for callers with known
// longer-lived coalescing windows); a bad value falls back to the default and
// a huge one is capped (setTimeout overflows past 2^31-1 ms and fires at once).
const _DEFAULT_TTL_MS = 100;
export const DEDUP_MAX_TTL_MS = 10000;

// A pending request older than this is not joined (see the contract above).
// 5 s is 30x the typical 50-150 ms answer, far past the render-storm window
// the coalescing exists for, and below every caller's own timeout (item_build
// 8 s, champ_select 15 s), so a caller's retry always reaches the network.
export const DEDUP_MAX_JOIN_MS = 5000;

// Grace TTL for one call. Test-visible.
export function _dedupTtlFor(init) {
  const raw = init ? init.dedupTtlMs : undefined;
  if (typeof raw !== "number" || !Number.isFinite(raw) || raw < 0) {
    return _DEFAULT_TTL_MS;
  }
  return Math.min(raw, DEDUP_MAX_TTL_MS);
}

// Canonical "name:value" lines for a HeadersInit, or null when the shape is
// not one fetch accepts as plain data (then the call is not coalesced).
function _headersKey(headers) {
  if (headers == null) return "";
  let pairs;
  if (typeof Headers !== "undefined" && headers instanceof Headers) {
    pairs = Array.from(headers.entries());
  } else if (Array.isArray(headers)) {
    pairs = headers;
  } else if (typeof headers === "object") {
    // Plain records only. fetch() reads any other iterable (a Map, a
    // generator) as header pairs, but Object.entries would see it as empty
    // and key it like a header-less call.
    const proto = Object.getPrototypeOf(headers);
    if (proto !== Object.prototype && proto !== null) return null;
    pairs = Object.entries(headers);
  } else {
    return null;
  }
  const lines = [];
  for (const pair of pairs) {
    if (!Array.isArray(pair) || pair.length !== 2) return null;
    lines.push(String(pair[0]).toLowerCase() + ":" + String(pair[1]));
  }
  lines.sort();
  return lines.join("\n");
}

// Stable string key for a (resource, init) call, or null when the call must
// bypass dedup (see the contract above).
function _keyFor(url, init) {
  let href;
  if (typeof url === "string") {
    href = url;
  } else if (typeof URL !== "undefined" && url instanceof URL) {
    href = url.href;
  } else {
    return null;
  }
  if (init != null && typeof init !== "object") return null;
  let method = "GET";
  if (init && init.method != null) {
    if (typeof init.method !== "string") return null;
    method = init.method.toUpperCase();
  }
  if (init && init.signal != null) return null;
  const headersKey = _headersKey(init ? init.headers : null);
  if (headersKey == null) return null;
  let bodyKey = "";
  if (init && init.body != null) {
    if (typeof init.body !== "string") return null;
    bodyKey = init.body;
  }
  // JSON.stringify keeps the parts unambiguous whatever characters they hold.
  return JSON.stringify([method, href, headersKey, bodyKey]);
}

// init minus the non-standard dedupTtlMs key, without mutating the caller's
// object.
function _fetchInit(init) {
  if (init && typeof init === "object" && "dedupTtlMs" in init) {
    const copy = Object.assign({}, init);
    delete copy.dedupTtlMs;
    return copy;
  }
  return init;
}

function _cloneOf(resp) {
  return resp.clone();
}

export function dedupFetch(url, init) {
  const key = _keyFor(url, init);
  if (key == null) {
    // Not safely keyable - just pass through.
    return fetch(url, _fetchInit(init));
  }
  const existing = _inflight.get(key);
  if (existing && (existing.settled
      || Date.now() - existing.startedAt < DEDUP_MAX_JOIN_MS)) {
    return existing.promise.then(_cloneOf);
  }
  const ttlMs = _dedupTtlFor(init);
  const entry = { promise: null, startedAt: Date.now(), settled: false };
  entry.promise = fetch(url, _fetchInit(init)).then(
    (resp) => {
      entry.settled = true;
      // Evict after TTL so back-to-back identical fetches within the grace
      // window still coalesce. The resp held here is the master; it is never
      // returned or read - every caller receives a clone.
      setTimeout(() => {
        if (_inflight.get(key) === entry) _inflight.delete(key);
      }, ttlMs);
      return resp;
    },
    (err) => {
      // Immediate eviction on reject so the next call retries fresh.
      if (_inflight.get(key) === entry) _inflight.delete(key);
      throw err;
    },
  );
  _inflight.set(key, entry);
  return entry.promise.then(_cloneOf);
}

// Test-only - module state introspection.
export function _dedupInflightSize() {
  return _inflight.size;
}

export function _dedupInflightClear() {
  _inflight.clear();
}
