// Personal best-build card (Overlay App E personal-WR build override, local-data
// half; docs/_archive/COMPETITOR_LIFT_2026-06-16.md). A READ-ONLY ranked list for
// the operator's LOCKED champion: the completed items they actually WIN with
// on that champion, computed from their OWN rewind_history.db - a "your best
// build" read ALONGSIDE the DS engine recommendation, never a change to the
// DS default ranking. Items are scored by confidence-weighted win-rate LIFT
// vs the player's own baseline (core/smoothed_rates shrink) so a 2-0 item
// cannot outrank a 40-26 one.
//
// Backend wire:
//   GET /api/personal-build?champion=<champ>&mode=sr|aram|arena
//   Response (the compute_personal_build dict; NO `ok` field - gate on
//   `items`): {
//     champion, champion_id, mode, games, win_rate, baseline_win_rate,
//     confidence ("ok"|"thin"|"insufficient"|...), items:[{item_id, name,
//     games, wins, win_rate, adj_win_rate, lift, is_boots}],
//     most_common_build:[id...], source, cached, elapsed_ms
//   }
//
// The locked champion comes from cs.my_champion (numeric LCU championId)
// resolved via resolveChampNames (champ_select side). Mode comes from
// cs.queue_id, lowercased to the route's sr|aram|arena vocabulary.
//
// Discipline: pure ESM, ASCII only, sig-dedup gate on the render, no DOM
// writes outside renderPersonalBuild(). Mirrors cc_conditional_pressure.js /
// ds_relscore.js.
//
// S144-U-639: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js). Before, a request that never answered
// pinned its champion in flight for the page life (the card stayed hidden),
// a failed answer asked nobody to render again (champ select renders only
// on an LCU change, so the card stayed hidden until the draft moved, and
// each unrelated re-render re-asked with no back-off), and a 200 carrying a
// transient store state (read_error / no_db, which the route itself does
// not cache) was cached here for 5 min: the card stayed hidden, and a
// refresh past the TTL swapped a painted build for the empty shell. Now a
// request settles as failed after 15 s, only a verdict about the data
// (confidence ok / thin / insufficient, the route's _CACHEABLE_CONFIDENCE)
// is an answer, a failed champion is held off 15 s and then asks the caller
// to render once more, at most 3 times in a row, and a failed refresh keeps
// the answer already cached.
//
// S144-T-2955..2959 (true-audit):
//   - the repaint gate compares the painted markup itself. The old signature
//     held only the champion, each item's id and rounded lift and the usual
//     ids, so a refresh after another game kept the old games count, baseline
//     and "thin sample" note on the card;
//   - the "Try X over your usual Y" line pairs boots with boots and other
//     items with other items: the two never compete for one slot;
//   - a row that is not an object with an id or a name is skipped, a
//     most_common_build that is not a list reads as none, and a number field
//     that is no finite number reads 0 (the baseline: unknown). Any of them
//     used to throw out of the champ-select render or paint NaN;
//   - a usual item outside the ranked list reads its name from the items
//     index, not its raw id;
//   - an answer stamped after now (the clock stepped back) is not fresh.

import { champDisplayName, ITEMS } from '../lib/items_index.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _PBW_CACHE = Object.create(null);     // cacheKey -> response JSON
const _PBW_GUARD = createGuardedFetch();
const _PBW_TS = Object.create(null);
const _PBW_SIG = Object.create(null);
const _PBW_TTL_MS = 5 * 60 * 1000;          // matches backend TTL

// S144-U-910: the mode is the caller's (champ select passes its layout mode,
// _csvDetectMode, already the route's sr | aram | arena vocabulary). The
// hand-kept queue_id -> mode table (_PBW_MODE_MAP) and pbwModeForQueue are
// gone: the table read ids through `| 0`, so " 450" / "0450" / "450.0" /
// "0x1c2" asked aram and " 1750" asked arena on a draft champ select lays
// out as SR, and it was a third copy of the queue families that already
// disagreed with core/queue_modes.py (no 720, no Mayhem variants).

function _cacheKey(champ, mode) {
  return [champ, mode].join("|");
}

// confidence values that are a verdict about the operator's data
// (dashboard/routes_personal_build.py _CACHEABLE_CONFIDENCE). Anything else
// (read_error, no_db, bad_mode, an unknown token) is transient or a fault.
const _PBW_VERDICT = new Set(["ok", "thin", "insufficient"]);

function _isAnswer(data) {
  return Array.isArray(data.items) && _PBW_VERDICT.has(data.confidence);
}

export function fetchPersonalBuild(champ, mode, onLand) {
  if (!champ) return;
  const key = _cacheKey(champ, mode);
  const age = Date.now() - _PBW_TS[key];      // NaN when never answered
  const fresh = _PBW_CACHE[key] && age >= 0 && age < _PBW_TTL_MS;
  if (fresh || _PBW_GUARD.busy(key)) return;
  const qs = new URLSearchParams({ champion: champ, mode });
  const land = () => { if (typeof onLand === "function") onLand(); };
  _PBW_GUARD.get(key, "/api/personal-build?" + qs.toString(),
    _isAnswer,
    (data) => {
      _PBW_CACHE[key] = data;
      _PBW_TS[key] = Date.now();
      land();
    },
    land);
}

export function getCachedPersonalBuild(champ, mode) {
  return _PBW_CACHE[_cacheKey(champ, mode)] || null;
}

export function getPersonalBuildCacheCount() {
  return Object.keys(_PBW_CACHE).length;
}

// A finite number field, else `dflt`.
function _num(v, dflt = 0) {
  return Number.isFinite(v) ? v : dflt;
}

// The rows that can be painted: an object carrying an id or a name.
function _items(payload) {
  if (!payload || !Array.isArray(payload.items)) return [];
  return payload.items.filter((it) => !!it && !!(it.name || it.item_id));
}

// most_common_build as id strings, in served order.
function _usualIds(payload) {
  return payload && Array.isArray(payload.most_common_build)
    ? payload.most_common_build.map((x) => String(x)) : [];
}

// HTML-escape backend item names / champ slug before innerHTML
// interpolation (defense-in-depth at the render boundary).
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function _clampPct(p) {
  return Math.min(100, Math.max(0, _num(p)));
}

// An item's lift in whole percentage points.
function _liftPp(it) {
  return Math.round(_num(it.lift) * 100);
}

// Signed whole-percentage-point lift label: "+9" / "-4" / "0".
function _liftLabel(lift) {
  const pp = _liftPp({ lift });
  return pp > 0 ? `+${pp}` : String(pp);
}

// Set of most_common_build ids (as strings) - the operator's MOST FREQUENT
// completed build, served alongside the win-rate ranking. Surfacing the
// popular build next to the win-rate build exposes the gap between "what you
// build" and "what you win with" (the survivorship-bias read).
function _usualSet(payload) {
  return new Set(_usualIds(payload));
}

// The popular-vs-winning survivorship insight, computed PURELY from the served
// payload (no DOM): an UNDERUSED WINNER (positive lift, NOT in the usual build)
// and/or an OVERUSED LOSER (negative lift, IN the usual build). A >=1pp gate
// drops sub-rounding noise. A swap names two items of one kind (boots for
// boots, any other item for any other item), the pair with the widest gap;
// with no such pair the winner, else the loser, is named alone. Returns
// {kind, text} or null.
function _usualBuildInsight(payload) {
  const items = _items(payload);
  if (!items.length) return null;
  const usual = _usualSet(payload);
  const pp = _liftPp;
  const best = (kind) => {
    let winner = null;   // best positive-lift item NOT in the usual build
    let loser = null;    // most-negative-lift item IN the usual build
    for (const it of items) {
      if (kind !== null && !!it.is_boots !== kind) continue;
      const v = pp(it);
      const inUsual = usual.has(String(it.item_id));
      if (!inUsual && v >= 1 && (!winner || v > pp(winner))) winner = it;
      if (inUsual && v <= -1 && (!loser || v < pp(loser))) loser = it;
    }
    return { winner, loser };
  };
  const gap = (p) => pp(p.winner) - pp(p.loser);
  const pairs = [best(false), best(true)].filter((p) => p.winner && p.loser);
  pairs.sort((a, b) => gap(b) - gap(a));
  const pair = pairs[0] || null;
  const nm = (it) => _esc(it.name || it.item_id || "");
  if (pair) {
    const { winner, loser } = pair;
    return { kind: "swap",
      text: `Try ${nm(winner)} (+${pp(winner)}) over your usual `
        + `${nm(loser)} (${pp(loser)})` };
  }
  const { winner, loser } = best(null);
  if (winner) {
    return { kind: "winner",
      text: `Underused: ${nm(winner)} (+${pp(winner)}) wins but is not `
        + `your usual build` };
  }
  if (loser) {
    return { kind: "loser", text: `Usual but losing: ${nm(loser)} (${pp(loser)})` };
  }
  return null;
}

function _rowHtml(it, usual) {
  const wr = _clampPct(_num(it.adj_win_rate) * 100);
  // Sign drives the bar + lift color. A lift that rounds to 0pp is neutral
  // (muted), NOT red - a red "0" reads as a contradiction.
  const pp = _liftPp(it);
  const sign = pp > 0 ? "pos" : pp < 0 ? "neg" : "zero";
  const games = _num(it.games);
  const inUsual = !!(usual && usual.has(String(it.item_id)));
  return (
    `<div class="pbw-row" data-usual="${inUsual ? 1 : 0}">`
    + `<span class="pbw-usual-pip" title="in your usual build"></span>`
    + `<span class="pbw-row-name">${_esc(it.name || it.item_id || "")}</span>`
    + `<span class="pbw-bar"><span class="pbw-bar-fill" data-sign="${sign}"`
    + ` style="width:${wr}%"></span></span>`
    + `<span class="pbw-lift" data-sign="${sign}">${_liftLabel(it.lift)}</span>`
    + `<span class="pbw-games">${games}g</span>`
    + `</div>`
  );
}

// The name of a usual item: the ranked row's, else the items index's (the row
// was min-sample filtered or past the list's cap), else the raw id.
function _usualName(id, nameById) {
  const ranked = nameById.get(id);
  if (ranked) return ranked;
  const n = ITEMS.byId && Object.hasOwn(ITEMS.byId, id) ? ITEMS.byId[id] : "";
  return typeof n === "string" && n ? n : id;
}

// Render the personal best-build card into the provided element. payload is
// the backend response (may be null on cold-load). Hidden until the locked
// champion has a non-empty, above-threshold item list.
export function renderPersonalBuild(blockEl, payload) {
  if (!blockEl) return;
  const sigKey = blockEl.id || "_pbw_default";
  const items = _items(payload);
  const hide = !items.length;
  const html = hide ? "" : _cardHtml(payload, items);
  // S144-U-426: champ_select.js hides this card itself while no champion is
  // locked, without a render() call. Skip only when the card already shows
  // what this payload paints, so the same champion locked again with the
  // same cached payload brings the card back.
  if (_PBW_SIG[sigKey] === html && blockEl.hidden === hide) return;
  _PBW_SIG[sigKey] = html;
  blockEl.hidden = hide;
  if (!hide) blockEl.innerHTML = html;
}

// The card's markup for a payload with at least one paintable row.
function _cardHtml(payload, items) {
  // S144-U-318 (c): the route echoes the champion it was sent, the DDragon
  // id (MonkeyKing); the head is read by a person, so it names the display
  // name (Wukong), falling back to the echoed string.
  const champ = _esc(champDisplayName(payload.champion || ""));
  const games = _num(payload.games);
  const base = _num(payload.baseline_win_rate, null);
  const baseline = base !== null ? Math.round(base * 100) : null;
  const thin = payload.confidence === "thin";

  const head = (
    `<div class="pbw-head">`
    + `<span class="pbw-head-title">Your best build</span>`
    + `<span class="pbw-head-sub">${champ}: items you win with`
    + (baseline != null ? ` (baseline ${baseline}% / ${games}g)` : "")
    + `</span>`
    + `</div>`
  );
  const note = thin
    ? `<div class="pbw-thin">thin sample - directional only</div>` : "";

  // Popular-vs-winning: the operator's MOST FREQUENT completed build shown
  // next to the win-rate ranking, resolved to names (_usualName).
  const usual = _usualSet(payload);
  const rows = items.map((it) => _rowHtml(it, usual)).join("");
  let usualLine = "";
  if (usual.size) {
    const nameById = new Map(items.map((it) => [String(it.item_id), it.name]));
    // S144-U-1022: each name is one part with its own comma, so the line
    // breaks between names, never inside one that fits the card.
    const names = _usualIds(payload)
      .map((id, i, all) => `<span class="pbw-usual-item">${_esc(_usualName(id, nameById))}`
        + `${i < all.length - 1 ? "," : ""}</span>`);
    usualLine = `<div class="pbw-usual-build">`
      + `<span class="pbw-usual-label">Usual</span> ${names.join(" ")}</div>`;
  }

  const insight = _usualBuildInsight(payload);
  const insightLine = insight
    ? `<div class="pbw-insight" data-kind="${insight.kind}">${insight.text}</div>`
    : "";

  return head + note + usualLine
    + `<div class="pbw-rows">${rows}</div>` + insightLine;
}

// Reset helper for tests (clears in-memory cache + sig stamps).
export function _resetPersonalBuild() {
  for (const k of Object.keys(_PBW_CACHE))    delete _PBW_CACHE[k];
  _PBW_GUARD.reset();
  for (const k of Object.keys(_PBW_TS))       delete _PBW_TS[k];
  for (const k of Object.keys(_PBW_SIG))      delete _PBW_SIG[k];
}

export const __test = {
  _cacheKey,
  _liftLabel,
  _clampPct,
  _usualSet,
  _usualBuildInsight,
  _isAnswer,
  _PBW_TTL_MS,
};
