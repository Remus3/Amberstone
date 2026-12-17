// DS vs Enemy Comp panel (2026-05-17, OVERNIGHT RUN-1 follow-up; plan S6b B+C).
//
// Renders the contextual, match-specific DS-backed item BUILD ORDER from
// POST /api/build-order (core/build_order.py plan_build_order). Surface:
//   (B) the champ-select merged build section's ordered-sequence strip
//       (#csv-builds-seq) - mode-agnostic (sr/aram/arena). champ_select.js
//       consumes fetchBuildOrder/getCachedBuildOrder directly and renders
//       the strip itself (QA 2026-07-03 B6+B7 merge; the standalone
//       buildOrderCardHtml card was superseded and deleted, LEDGER 765).
//   ((C), the in-game #ds-pill glance via buildOrderPill(state), was
//       removed 2026-07-04 with header row 2.)
//
// Cost discipline: the route is N sequential engine calls (opt-in / NOT
// per-tick - see the plan + archetype_dispatch.with_build_order). A build
// order is a full-game plan, not a per-level snapshot, so we cache per
// (champion|dsMode|archetype|enemy comp) at a FIXED planning level. Net =
// one fetch per key per session - mirrors champ_select.js's
// _csvFetchDsBuilds caching discipline (presence-guarded, inflight-gated).
//
// The hard no-double rule (never two items sharing a unique passive) is
// engine-authoritative - the route already enforces it; this module only
// renders `unique_passive_safe` + any per-slot excluded_family signal.
//
// Fetch lifetime (s144 true-audit cycle 462):
//   - a request that never answers is aborted after BO_FETCH_TIMEOUT_MS and
//     its key released (before, the inflight flag stayed set for the rest of
//     the session, so that key never fetched again and the strip read
//     "computing..." until a page reload);
//   - a failed request (network error, non-2xx, unparsable body, ok !== true,
//     no valid row) backs off for BO_FAIL_BACKOFF_MS instead of re-firing the
//     N-engine-call route on every champ-select render;
//   - the reply cache and the failure stamps are bounded at BO_CACHE_MAX keys
//     (oldest first), since the dashboard stays open for days;
//   - a reply that lands after the timeout, or after _resetBuildOrder, is
//     dropped.
//
// Reply validation: this module is the trust boundary for the route's reply.
// champ_select.js writes each row's item_id, slot, unit, gold and delta into
// HTML attributes and an inline onerror handler WITHOUT escaping (only
// item_name is escaped), so every row is normalized here before it is cached:
// item_id must be a plain positive integer (number or digit string, else the
// row is dropped), slot an integer in 1..BO_SLOTS (else the row's position),
// gold / delta finite numbers (else 0; negative gold reads 0), unit "%" or a
// short alphanumeric token (else "", which the consumer reads as "dps"), item_name
// a string (else ""). A null / non-object row is dropped instead of being
// cached raw (it used to be cached and then throw in the consumer's render).
// The order is capped at BO_SLOTS rows. A reply with no valid row is a
// failure, so only an ok, non-empty order is ever cached (RM-1163: the
// strip's "empty" state stays unreachable; S144-G-26 owns that question).

import { releaseBody } from '../lib/helpers.js';

const BO_PLAN_LEVEL = 13; // full-build planning level (matches the plan's curl example)
// operator 2026-05-31 (#7): lane quest reward funds a 7th item. NOTE: the
// route clamps `slots` to [1, 6] (dashboard/routes_state.py
// _serve_build_order_post, `_payload_int(payload, "slots", 6, 1, 6)`), so a
// 7th slot is NOT planned today - filed S144-T-1704 (true-audit cycle 462).
export const BO_SLOTS = 7;
// The route runs about one engine call per slot at a 2.0 s per-call timeout;
// 45 s is several times that worst case, so only a wedged request trips it.
export const BO_FETCH_TIMEOUT_MS = 45000;
export const BO_FAIL_BACKOFF_MS = 30000;
export const BO_CACHE_MAX = 64;

const _BO_CACHE = Object.create(null); // key -> sanitized route JSON
const _BO_INFLIGHT = Object.create(null); // key -> true while fetching
const _BO_FAILED = Object.create(null); // key -> Date.now() of the last failure
let _boSeq = 0; // monotonic request counter (orders landed replies)
let _boGen = 0; // bumped by _resetBuildOrder; older replies are dropped
// Incumbent hysteresis (2026-07-06): the last order we rendered, echoed back
// on the next fetch so the planner keeps a shown pick unless a challenger
// beats it by the margin (damps a PD -> Kraken flip when an enemy comp
// resolve re-plans). Scoped to (champion, mode, archetype): only the enemy
// comp may differ, so a champion, mode or archetype change never carries a
// build planned for something else in (before cycle 462 it was scoped to the
// champion alone). Only the NEWEST-ISSUED landed reply may replace it, so a
// slow reply for an older enemy comp never overwrites a newer one's order.
let _boLast = { scope: "", seq: 0, order: [] };

const _ITEM_ID_RE = /^[1-9][0-9]{0,6}$/;
// The route's units (core/build_order.py _UNIT_SUFFIX + its "delta" /
// "boots" rows): dps, ehp, % (hybrid), adps, burst, hps, delta, boots.
const _UNIT_RE = /^(?:%|[A-Za-z][A-Za-z0-9]{0,15})$/;

function _isStr(v) {
  return typeof v === "string" && v !== "";
}

function _archOf(archetype) {
  return typeof archetype === "string" ? archetype : "";
}

// Only non-empty strings are enemy names (an object used to become
// "[object Object]" in both the key and the request body).
function _enemyList(enemies) {
  if (!Array.isArray(enemies)) return [];
  const out = [];
  for (const e of enemies) {
    if (typeof e !== "string") continue;
    const s = e.trim();
    if (s) out.push(s);
  }
  return out;
}

// item 213 (2026-05-28): the cache key includes a sorted enemy-comp
// signature so the DS-vs-enemy-comp build LIVE-UPDATES when an enemy
// locks / swaps during champ-select. The backend's _resolve_ds_target_stats
// reads the `enemies` body field to derive target armor / MR / HP, so a
// changed enemy comp legitimately re-ranks the ordered build.
function _enemySig(enemies) {
  const list = _enemyList(enemies);
  return list.length ? JSON.stringify(list.sort()) : "";
}

// JSON-encoded so no separator inside a name can make two keys collide.
function _boKey(champion, dsMode, archetype, enemies) {
  return JSON.stringify([champion, dsMode, _archOf(archetype), _enemySig(enemies)]);
}

function _boScope(champion, dsMode, archetype) {
  return JSON.stringify([champion, dsMode, _archOf(archetype)]);
}

// Drop the oldest keys past BO_CACHE_MAX (keys start with "[", never an
// integer index, so Object.keys is insertion order).
function _trim(map) {
  const keys = Object.keys(map);
  for (let i = 0; i < keys.length - BO_CACHE_MAX; i += 1) delete map[keys[i]];
}

function _itemId(v) {
  if (typeof v === "number") {
    return Number.isInteger(v) && v > 0 && v < 1e7 ? String(v) : "";
  }
  return typeof v === "string" && _ITEM_ID_RE.test(v) ? v : "";
}

function _finite(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : 0;
}

// The route reply -> a fresh object whose `order` holds only normalized rows
// (see the header), or null when the reply is not an ok object.
function _sanitizeReply(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw) || raw.ok !== true) return null;
  const rows = Array.isArray(raw.order) ? raw.order : [];
  const order = [];
  for (const r of rows) {
    if (order.length >= BO_SLOTS) break;
    if (!r || typeof r !== "object" || Array.isArray(r)) continue;
    const id = _itemId(r.item_id);
    if (!id) continue;
    const slot = Number.isInteger(r.slot) && r.slot >= 1 && r.slot <= BO_SLOTS
      ? r.slot : order.length + 1;
    const gold = _finite(r.gold);
    order.push({
      ...r,
      item_id: id,
      slot,
      item_name: typeof r.item_name === "string" ? r.item_name : "",
      delta: _finite(r.delta),
      unit: typeof r.unit === "string" && _UNIT_RE.test(r.unit) ? r.unit : "",
      gold: gold > 0 ? Math.round(gold) : 0,
    });
  }
  return { ...raw, order };
}

// Fire the build-order route once per (champion, dsMode, archetype, enemy
// comp). The onLand callback re-renders the consuming view (champ-select
// passes _csvScheduleRender). champion and dsMode must be non-empty strings;
// a non-string archetype is no archetype.
// QA 2026-07-03 slice A (B6+B7): exported so champ_select.js can drive the
// merged build section's ordered-sequence strip off the same data path.
// S144-U-945: `onFail` (optional) fires once when THIS request fails (the
// same cases that stamp the backoff: network error, non-2xx, unparsable body,
// ok !== true, no valid row, the BO_FETCH_TIMEOUT_MS abort); never on a good
// answer, never for a request dropped by _resetBuildOrder. Before, a failed
// request told nobody, so the strip that asked read "computing..." for good.
// A throwing onFail is logged; the key still backs off.
export function fetchBuildOrder(champion, dsMode, archetype, onLand, enemies, onFail) {
  if (!_isStr(champion) || !_isStr(dsMode)) return;
  const arch = _archOf(archetype);
  const key = _boKey(champion, dsMode, arch, enemies);
  if (_BO_CACHE[key] || _BO_INFLIGHT[key]) return;
  const failedAt = _BO_FAILED[key];
  if (failedAt !== undefined && Date.now() - failedAt < BO_FAIL_BACKOFF_MS) return;
  _BO_INFLIGHT[key] = true;
  const scope = _boScope(champion, dsMode, arch);
  _boSeq += 1;
  const seq = _boSeq;
  const gen = _boGen;
  const body = {
    champion,
    mode: dsMode,
    level: BO_PLAN_LEVEL,
    items: [],
    slots: BO_SLOTS,
  };
  // Echo the order currently displayed for THIS scope as the incumbent.
  if (_boLast.scope === scope && _boLast.order.length) {
    body.incumbent = _boLast.order.slice();
  }
  if (arch) body.archetype = arch;
  // item 213: live enemy comp -> backend target-stat resolution.
  const foes = _enemyList(enemies);
  if (foes.length) body.enemies = foes;

  let done = false;
  let timer = null;
  // First settle wins; true only for that one call.
  const finish = () => {
    if (done) return false;
    done = true;
    clearTimeout(timer);
    if (gen === _boGen) delete _BO_INFLIGHT[key];
    return gen === _boGen;
  };
  const fail = () => {
    if (finish()) {
      _BO_FAILED[key] = Date.now();
      _trim(_BO_FAILED);
      if (typeof onFail === "function") {
        try { onFail(); } catch (e) {
          try { console.warn("[build-order] onFail threw:", e); } catch (_e) {}
        }
      }
    }
  };
  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  timer = setTimeout(() => {
    fail();
    if (ctl) ctl.abort();
  }, BO_FETCH_TIMEOUT_MS);
  const init = {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
  if (ctl) init.signal = ctl.signal;
  try {
    fetch("/api/build-order", init)
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((raw) => {
        if (done || gen !== _boGen) {
          finish();
          return; // timed out or reset: a late answer is dropped
        }
        const data = _sanitizeReply(raw);
        if (data && data.ok && Array.isArray(data.order) && data.order.length) {
          finish();
          delete _BO_FAILED[key];
          _BO_CACHE[key] = data;
          _trim(_BO_CACHE);
          if (seq > _boLast.seq) {
            _boLast = { scope, seq, order: data.order.map((s) => s.item_id) };
          }
          if (typeof onLand === "function") onLand();
        } else {
          fail();
        }
      })
      .catch(fail);
  } catch (_e) {
    fail(); // fetch itself threw synchronously (no fetch, bad init)
  }
}

export function getCachedBuildOrder(champion, dsMode, archetype, enemies) {
  if (!_isStr(champion) || !_isStr(dsMode)) return null;
  return _BO_CACHE[_boKey(champion, dsMode, archetype, enemies)] || null;
}

// S144-U-945: true when the key's last request failed and no answer is cached
// and no retry is in flight - the renderer's "unavailable" state. False for a
// key never asked, one in flight, or one with a cached answer.
export function buildOrderFailed(champion, dsMode, archetype, enemies) {
  if (!_isStr(champion) || !_isStr(dsMode)) return false;
  const key = _boKey(champion, dsMode, archetype, enemies);
  if (_BO_CACHE[key] || _BO_INFLIGHT[key]) return false;
  return _BO_FAILED[key] !== undefined;
}

// Test/diagnostic helper - the number of cached replies.
export function _buildOrderCacheSize() {
  return Object.keys(_BO_CACHE).length;
}

// Test/diagnostic helper - clears the caches, failure backoff and the
// incumbent so the next render fetches unconditionally; a request still in
// flight from before the reset is dropped when it lands.
export function _resetBuildOrder() {
  _boGen += 1;
  for (const k of Object.keys(_BO_CACHE)) delete _BO_CACHE[k];
  for (const k of Object.keys(_BO_INFLIGHT)) delete _BO_INFLIGHT[k];
  for (const k of Object.keys(_BO_FAILED)) delete _BO_FAILED[k];
  _boLast = { scope: "", seq: 0, order: [] };
}
