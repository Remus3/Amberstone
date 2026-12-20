// WP-D2/D3 (OVERLAY_BUILD_MASTER_PLAN Section D): per-item build-order override
// store. In-memory, per-match (cleared on game end + by D3's "reset item status"
// settings control). The D2 radial writes it; the LIVE build row re-renders
// through applyItemOverrides so an operator shift survives the 4s rerank tick.
//
// This store is the whole of what the page does with an override: the reorder,
// the Defer-Once re-entry (noteCompletedItems) and the mute filter. The server
// twin (core/build_planner/replan.py ItemOverrideStore) honors the same shape
// when a caller sends one to /api/build-plan, which no page does today. Entry
// shape: { shift:int, deferred:bool, keep:bool, silenced:bool }.
//
// Keys (s144 true-audit, S144-T-1950..1954): the store has a null prototype
// and every read is own-property only, so an id spelled "__proto__" or
// "constructor" is an ordinary key instead of Object.prototype / the Object
// function. An id is a positive safe integer or a non-blank string; anything
// else (undefined, null, 0, a boolean, an object) is ignored instead of
// minting an "undefined" / "null" / "" entry. A row's key is its first valid
// id of r.id then r.item_id, the same pick as active_match.js _dsIcon
// (r.id || r.item_id), so the radial and the reorder agree on one key. An
// entry is read field by field (finite shift, deferred / keep / silenced only
// when === true), so a hand-written malformed entry cannot corrupt the sort.

export const ITEM_OVERRIDES = Object.create(null);

// Defer-Once bookkeeping (RM-1515), kept off the entry so its shape stays the
// server's: the finished-item count last read (null = not read yet), and per
// deferred key the count its re-entry is measured from (null = the next read).
let _lastCompleted = null;
const _deferBase = Object.create(null);

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// The store key for an id, or null when the id is not one.
function _key(id) {
  if (typeof id === "number") {
    return Number.isSafeInteger(id) && id > 0 ? String(id) : null;
  }
  if (typeof id === "string") return id.trim() ? id : null;
  return null;
}

function _rowKey(r) {
  if (!r || typeof r !== "object") return null;
  const k = _key(r.id);
  return k !== null ? k : _key(r.item_id);
}

function _shiftOf(e) {
  return e && typeof e.shift === "number" && Number.isFinite(e.shift) ? e.shift : 0;
}

function _flag(e, name) { return !!e && typeof e === "object" && e[name] === true; }

// The entry for a key, or undefined. Own-property only.
function _get(k) { return k !== null && _hasOwn(ITEM_OVERRIDES, k) ? ITEM_OVERRIDES[k] : undefined; }

// The entry for an id, created (or repaired from a malformed one) on demand;
// null when the id is not one.
function _ent(id) {
  const k = _key(id);
  if (k === null) return null;
  const old = _get(k);
  const e = {
    shift: _shiftOf(old), deferred: _flag(old, "deferred"),
    keep: _flag(old, "keep"), silenced: _flag(old, "silenced"),
  };
  ITEM_OVERRIDES[k] = e;
  return e;
}

// N - Build-Earlier: shift one slot toward the front (overtakes the nearest
// neighbor); repeated presses accumulate.
export function buildEarlier(id) { const e = _ent(id); if (e) e.shift -= 1; }

// E - Build-Later: shift one slot toward the back.
export function buildLater(id) { const e = _ent(id); if (e) e.shift += 1; }

// S - Defer-Once: sink the item to the back of the visible plan until one more
// full item completes (noteCompletedItems), so the next buy is surfaced.
export function deferItem(id) {
  const e = _ent(id);
  if (!e) return;
  e.deferred = true;
  _deferBase[_key(id)] = _lastCompleted;
}

// The finished-item count on this render (active_match.js _renderAmBuildBody).
// A deferred item re-enters the plan once the count passes the one it was
// deferred at; its other overrides stay. The client half of replan.py
// ItemOverrideStore.reconcile, with two differences: a defer made before any
// count was read starts from the first one, and a sale lowers the start, so
// the next finished item still counts. Anything but a non-negative integer is
// "not read" and changes nothing.
export function noteCompletedItems(count) {
  if (!Number.isSafeInteger(count) || count < 0) return;
  _lastCompleted = count;
  for (const k of Object.keys(_deferBase)) {
    const base = _deferBase[k];
    if (base === null || count < base) {
      _deferBase[k] = count;
    } else if (count > base) {
      const e = _get(k);
      if (e) e.deferred = false;
      delete _deferBase[k];
    }
  }
}

// W - Keep: lock the pick (toggle). D3 makes replan stop re-ranking a kept item.
export function keepItem(id) { const e = _ent(id); if (e) e.keep = !e.keep; }

// Center - Silence: stop suggesting changes to this item (toggle). D3 excludes
// silenced items from swap suggestions + logs the action.
export function silenceItem(id) { const e = _ent(id); if (e) e.silenced = !e.silenced; }

export function isKept(id) { return _flag(_get(_key(id)), "keep"); }
export function isSilenced(id) { return _flag(_get(_key(id)), "silenced"); }

// Clear every override (D3 reset control + the game-end hook), and the count
// read: the last game's must not start the next game's defer.
export function clearItemOverrides() {
  _lastCompleted = null;
  for (const k of Object.keys(_deferBase)) delete _deferBase[k];
  for (const k of Object.keys(ITEM_OVERRIDES)) delete ITEM_OVERRIDES[k];
}

// Pure: reorder a rows array by the stored shifts (deferred items sink last),
// stable on ties so unoverridden plan order is preserved. Each row carries an id
// at r.id or r.item_id. Returns a NEW array (also for 0 or 1 rows); the input is
// not mutated. A non-array is returned as is.
export function applyItemOverrides(rows) {
  if (!Array.isArray(rows)) return rows;
  const keyed = rows.map((r, i) => {
    const ov = _get(_rowKey(r));
    const sh = _shiftOf(ov);
    // Half-step nudge in the shift direction so a single Build-Earlier (shift -1)
    // sorts STRICTLY ahead of the neighbor it overtakes (an integer shift would
    // tie, and the stable tie-break would leave it in place). Defer sinks last.
    // Same formula as core/build_planner/replan.py ItemOverrideStore.apply_ordering.
    const nudge = sh < 0 ? -0.5 : (sh > 0 ? 0.5 : 0);
    const deferBias = _flag(ov, "deferred") ? 1000 : 0;
    return { r, i, eff: i + sh + nudge + deferBias };
  });
  keyed.sort((a, b) => (a.eff - b.eff) || (a.i - b.i));
  return keyed.map((k) => k.r);
}

// Center-Silence (MUTE) now HIDES the item from the LIVE build rows entirely
// (operator 2026-07-11: "mute should remove it visually from the build lists").
// Pure: drops rows whose id is silenced; returns a NEW array, input unmutated.
// Applied to the LIVE row only - the static META / Ultimate reference rows keep
// the full canonical order. Un-mute = clearItemOverrides (the reset control).
// A row with no valid id is never silenced.
export function filterSilenced(rows) {
  if (!Array.isArray(rows)) return rows;
  return rows.filter((r) => !_flag(_get(_rowKey(r)), "silenced"));
}
