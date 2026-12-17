// web/js/lib/guarded_fetch.js
//
// S144-U-633: one guarded GET for the panel modules that cache an answer per
// key and are re-asked by their caller's render (draft_score.js,
// draft_elo.js; S144-U-634: the Session view cards session_hygiene.js,
// playstyle_labels.js and patch_impact.js). The rule is the champ-select
// one (champ_select.js _csvGuardedOnceFetch, S144-U-628 / U-629), shared
// here so a panel module that has no champ-select render to schedule can
// use it too.
//
// Before, each such module marked its key in flight and cleared the mark
// only when the request answered:
//   - a request that never answered pinned its key for the page life;
//   - a failed answer (non-2xx, network error, a body the module rejects)
//     cleared the mark but asked nobody to render again, so a quiet page
//     never asked again, and a busy page re-asked on every render with no
//     back-off.
// Now:
//   - a request settles as failed after timeoutMs and is aborted;
//   - a failed key is held off for failTtlMs, then onRetry() runs once (the
//     module's caller re-renders and re-asks), at most retryMax times in a
//     row per key; after that the key is still re-askable once its back-off
//     has passed, by whatever render asks for it next;
//   - a superseded request's late answer is dropped (per-request token).
//
// Discipline: pure ESM, ASCII only, no DOM access.

export const GUARDED_TIMEOUT_MS = 15 * 1000;
export const GUARDED_FAIL_TTL_MS = 15 * 1000;
export const GUARDED_RETRY_MAX = 3;

// RM-2174: a non-2xx answer is dropped unread, and in Chromium an unread
// body keeps its loader and data pipe alive, so release it. Same contract as
// helpers.js releaseBody (returns null, never throws), kept inline because
// this module imports nothing (the standalone node harnesses load it alone).
function _releaseBody(resp) {
  try {
    if (resp && resp.body && !resp.bodyUsed && typeof resp.body.cancel === "function") {
      const p = resp.body.cancel();
      if (p && typeof p.catch === "function") p.catch(() => {});
    }
  } catch (_e) { /* locked or already released */ }
  return null;
}

// A JSON body counts only when it is a plain object (an array, null, a
// scalar or an unparseable body is a failure).
function _isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

export function createGuardedFetch(opts) {
  const o = opts || {};
  const timeoutMs = Number.isFinite(o.timeoutMs) ? o.timeoutMs : GUARDED_TIMEOUT_MS;
  const failTtlMs = Number.isFinite(o.failTtlMs) ? o.failTtlMs : GUARDED_FAIL_TTL_MS;
  const retryMax = Number.isFinite(o.retryMax) ? o.retryMax : GUARDED_RETRY_MAX;
  const inflight = new Map(); // key -> request token
  const fail = new Map();     // key -> {at, fails}

  function busy(key) {
    if (inflight.has(key)) return true;
    const f = fail.get(key);
    return !!f && (Date.now() - f.at) < failTtlMs;
  }

  // Ask url for key unless the key is in flight or backing off. isGood(body)
  // says whether a 2xx plain-object body is an answer; onGood(body) stores
  // it (the module's own cache) and repaints; onRetry() runs once after a
  // failure's back-off. onFail() (optional, S144-U-634) runs on every
  // failed settle, before the back-off, so a card can paint its degraded
  // line at once. Returns true when a request was started.
  function get(key, url, isGood, onGood, onRetry, onFail) {
    if (busy(key)) return false;
    const req = {};
    inflight.set(key, req);
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    let timer = null;
    const settle = (body) => {
      if (inflight.get(key) !== req) return;
      inflight.delete(key);
      if (timer !== null) { clearTimeout(timer); timer = null; }
      let good = false;
      if (body !== null) {
        try { good = !!isGood(body); } catch (_e) { good = false; }
      }
      if (good) {
        fail.delete(key);
        if (typeof onGood === "function") onGood(body);
        return;
      }
      const prev = fail.get(key);
      const fails = ((prev && prev.fails) | 0) + 1;
      fail.set(key, { at: Date.now(), fails: fails });
      if (typeof onFail === "function") {
        try { onFail(); } catch (_e) { /* a painter error is not a retry */ }
      }
      if (fails <= retryMax && typeof onRetry === "function") {
        setTimeout(() => {
          // A key that answered (or is already asked again) meanwhile
          // needs no nudge.
          if (inflight.has(key) || !fail.has(key)) return;
          onRetry();
        }, failTtlMs + 100);
      }
    };
    timer = setTimeout(() => {
      timer = null;
      settle(null);
      if (ctl) ctl.abort();
    }, timeoutMs);
    let p;
    try {
      p = fetch(url, ctl ? { cache: "no-store", signal: ctl.signal }
                         : { cache: "no-store" });
    } catch (_err) {
      settle(null);
      return true;
    }
    Promise.resolve(p)
      .then((r) => (r && r.ok) ? r.json() : _releaseBody(r))
      .then((j) => settle(_isObj(j) ? j : null))
      .catch(() => settle(null));
    return true;
  }

  function reset() {
    inflight.clear();
    fail.clear();
  }

  return { get, busy, reset };
}
