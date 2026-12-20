/* Post-Game "Your Build, Graded by Your Career" WPA strip (item 275, PGR
 * reframe S2 - docs/PGR_REFRAME_S2.md).
 *
 * The connective tissue the reframe spec calls for: ties RC's career WPA
 * lenses (item-WPA + skill-WPA) to THIS match's actual loadout. For the
 * operator's final items of the reviewed match it shows each completed
 * legendary's CAREER item-WPA residual (+/- pp + confidence bar from
 * GET /api/item-wpa), and for the reviewed champion it shows the three
 * basics' CAREER first-maxed skill-WPA (GET /api/skill-wpa), best
 * max-order highlighted.
 *
 * Distinct from the s219-removed DS-picks (those were recommendations);
 * this is a retrospective: "how have these buys / this max order actually
 * paid off for YOU". DESCRIPTIVE personal-corpus lens, not a meta winrate.
 *
 * Career WPA is match-INVARIANT (an aggregate over the whole corpus), so
 * the two route answers are module-cached and reused across renders; only
 * the match's items + champion_id change per render.
 *
 * S144-T-2961..2966 (true-audit):
 *   - each route runs through the shared guarded GET (guarded_fetch.js): a
 *     failed or hung answer is asked again, where it used to be kept as an
 *     empty career (every item "no data") or hold the strip back for the
 *     page life;
 *   - a row is painted only from its own source's answer: a route that has
 *     not answered leaves its row out, and with neither the strip hides
 *     ("no data" means under 20 career buys, never "not known");
 *   - an answer older than _TTL_MS is asked again, so a game finished while
 *     the page is open reaches the grades; the last good one stays painted;
 *   - an answer paints the CURRENT review, so one that lands after the
 *     review was cleared or changed cannot bring the old strip back;
 *   - every id and number is read through one reader; a junk career row is
 *     "no data", never NaN or a false +0.0.
 */
import { ITEMS, DDRAGON_FALLBACK_VERSION } from '../lib/items_index.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const MOUNT_ID = 'pgr-build-wpa-mount';

// Items that never carry a career item-WPA chip even if present in the
// final inventory: trinkets + the empty slot. Components / boots simply
// have no item-WPA entry and fall through to "no chip".
const _SKIP_ITEM_IDS = new Set([0, 3340, 3363, 3364, 3330]);
// S144-U-534: the strip grades the build slots item0..item5 only. The
// producer (builders_lcu_enrich.py) writes item0..item6 in order and item6
// is the trinket slot in every mode: Arcane Sweeper 3348 in Arena, Poro-Snax
// 2052 in ARAM, ids the SR set above never held, so they drew a seventh
// "no data" cell. The slot is read by position; the id set still drops an
// SR trinket wherever it sits.
const _BUILD_SLOTS = 6;

// --- icon + format helpers (mirror build_insights.js) ---------------
// HTML-escape free-form strings (item name, champion display name) before
// they land in innerHTML / attribute context. Item names + champion names
// can carry apostrophes ("Overlord's Bloodmail", Kai'Sa) and are not a
// trusted-markup source. The sibling pgr_loadout.js _escHtml, plus the quote.
// S144-U-535: innerHTML escapes & < > but not the double quote, and the
// result also lands in title="" / alt="" attributes, where a bare quote
// cut the name short; it is escaped too.
function _escHtml(s) {
  const div = document.createElement('div');
  div.textContent = String(s == null ? '' : s);
  return div.innerHTML.replace(/"/g, '&quot;');
}
// S144-U-459: the stored champion is read only as honest text (a trimmed
// string, else ''). String() painted 5 / true / [object Object] as a
// champion, and a blank name a dangling " . ". Mirrors pgr_loadout.js.
function _textOf(v) {
  return typeof v === 'string' ? v.trim() : '';
}
function _ddragonVersion() {
  return (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
}
function _itemImgTag(iid, name = '') {
  if (!iid && iid !== 0) return '';
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/item/${iid}.png`;
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${iid}.png`;
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`;
  return `<img class="pbw-item-icon" src="${localUrl}" alt="${_escHtml(name)}" loading="lazy" onerror="${onErr}">`;
}
// A champion or item id: a positive whole number or its decimal string,
// else null. It lands in an icon URL and an inline handler, so nothing but
// digits passes.
function _id(v) {
  if (typeof v === 'number') return Number.isSafeInteger(v) && v > 0 ? v : null;
  return (typeof v === 'string' && /^[1-9][0-9]{0,8}$/.test(v)) ? Number(v) : null;
}
// A career WPA: an observed minus an expected win rate, so a number in
// -1..1, else null.
function _wpaOf(v) {
  return (typeof v === 'number' && v >= -1 && v <= 1) ? v : null;
}
// A sample size: a whole number above zero, else null.
function _sample(v) {
  return (Number.isSafeInteger(v) && v > 0) ? v : null;
}
// Lit confidence segments, 1..5 for a readable sample, 0 without one.
function _confSegments(n) {
  const nn = _sample(n);
  if (nn === null) return 0;
  const filled = Math.round((nn / (nn + 5)) * 5);
  return Math.min(5, Math.max(1, filled));
}
// The painted grade in tenths of a point. The sign and the colour both read
// this, so a WPA that rounds to zero is +0.0 and never a red -0.0.
function _tenths(wpa) {
  return Math.round(wpa * 1000) || 0;
}
function _signedPP(wpa) {
  const t = _tenths(wpa);
  return (t >= 0 ? '+' : '') + (t / 10).toFixed(1);
}

// --- module-cached career WPA (match-invariant) ---------------------
const _TTL_MS = 5 * 60 * 1000;          // the routes' own cache lifetime
const _GUARD = createGuardedFetch();
// map: the last good answer, indexed (null = none yet); ts: when it landed;
// settled: the route has answered or failed at least once.
const _ITEM_SRC = {
  key: 'item', url: '/api/item-wpa?min_n=20', index: _indexItems,
  map: null, ts: 0, settled: false,
};
const _SKILL_SRC = {
  key: 'skill', url: '/api/skill-wpa?min_n=20', index: _indexSkills,
  map: null, ts: 0, settled: false,
};

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === '1');
}

function _isRow(r) {
  return !!r && typeof r === 'object' && !Array.isArray(r);
}

// item_id -> row, for the rows that carry a readable id and WPA.
function _indexItems(items) {
  const out = Object.create(null);
  (Array.isArray(items) ? items : []).forEach((it) => {
    const iid = _isRow(it) ? _id(it.item_id) : null;
    if (iid !== null && _wpaOf(it.wpa) !== null) out[iid] = it;
  });
  return out;
}
// The three basics. The route grades no other slot, and the letter is
// written as markup, so any other value drops the row.
const _SKILL_ORDER = Object.freeze({ Q: 0, W: 1, E: 2 });
function _isBasic(v) {
  return typeof v === 'string' && Object.prototype.hasOwnProperty.call(_SKILL_ORDER, v);
}
// champion_id -> [rows], one per basic slot.
function _indexSkills(items) {
  const out = Object.create(null);
  (Array.isArray(items) ? items : []).forEach((it) => {
    const cid = _isRow(it) ? _id(it.champion_id) : null;
    if (cid === null || !_isBasic(it.skill) || _wpaOf(it.wpa) === null) return;
    (out[cid] = out[cid] || []).push(it);
  });
  return out;
}

// Ask a source's route unless its answer is fresh, it is in flight or it is
// backing off. A stamp after now (the clock stepped back) is not fresh.
function _ask(src) {
  const age = Date.now() - src.ts;
  if (src.map && age >= 0 && age < _TTL_MS) return;
  _GUARD.get(src.key, src.url,
    (body) => body.ok === true && Array.isArray(body.items),
    (body) => {
      src.map = src.index(body.items);
      src.ts = Date.now();
      src.settled = true;
      _drawCareer();
    },
    () => _ask(src),
    () => { src.settled = true; _drawCareer(); });
}

// --- html builders --------------------------------------------------
// `unit` is what the sample counts: buys of an item, games of a max order.
function _chipHtml(wpa, n, unit) {
  const cls = _tenths(wpa) >= 0 ? 'pbw-pos' : 'pbw-neg';
  const sample = _sample(n);
  const filled = _confSegments(sample);
  let segs = '';
  for (let i = 0; i < 5; i++) {
    segs += `<span class="pbw-seg ${cls}${i < filled ? ' is-on' : ''}"></span>`;
  }
  const over = sample === null ? '' : ` over ${sample} ${unit}`;
  return (
    `<span class="pbw-chip ${cls}" title="career WPA${over}">` +
    `<span class="pbw-chip-val">${_signedPP(wpa)}</span>` +
    `<span class="pbw-chip-conf">${segs}</span></span>`
  );
}

const _NO_DATA_CHIP = '<span class="pbw-chip pbw-na">no data</span>';

function _rowHtml(kind, label, cells) {
  return (
    `<div class="pbw-${kind}-row">` +
    `<span class="pbw-strip-label">${label}</span>${cells}</div>`
  );
}

// S144-U-535: a cell names its item from the career row, else from the
// items index (ITEMS.byId, web/data/items_index.json). The career model is
// built over Summoner's Rift legendaries only (core/item_wpa.py
// load_legendary_ids, map_id 11), so an Arena build (22xxxx / 44xxxx ids),
// a boot or a component has no career row and drew an anonymous icon over
// "no data". An id neither source knows stays unnamed.
function _itemName(iid, row) {
  const own = row ? _textOf(row.name) : '';
  if (own) return own;
  return _textOf(ITEMS && ITEMS.byId ? ITEMS.byId[String(iid)] : '');
}

function _itemCellHtml(iid, itemById) {
  const row = itemById[iid];
  const name = _itemName(iid, row);
  const chip = row ? _chipHtml(row.wpa, row.n, 'buys') : _NO_DATA_CHIP;
  return (
    `<div class="pbw-item" title="${_escHtml(name)}">${_itemImgTag(iid, name)}${chip}</div>`
  );
}

function _skillRowHtml(champId, skillByChamp) {
  const rows = (skillByChamp[champId] || []).slice();
  // S144-U-1100: the row is always there, so the strip is one height.
  if (!rows.length) {
    return _rowHtml('skill', 'Max order', `<div class="pbw-skill">${_NO_DATA_CHIP}</div>`);
  }
  // Best (highest wpa) max-order gets the highlight.
  const bestWpa = Math.max(...rows.map((r) => r.wpa));
  rows.sort((a, b) => _SKILL_ORDER[a.skill] - _SKILL_ORDER[b.skill]);
  const cells = rows.map((r) => {
    const best = r.wpa === bestWpa ? ' is-best' : '';
    return (
      `<div class="pbw-skill${best}">` +
      `<span class="pbw-skill-key">${r.skill}</span>` +
      `${_chipHtml(r.wpa, r.n, 'games')}</div>`
    );
  }).join('');
  return _rowHtml('skill', 'Max order', cells);
}

// A null map is a source with no answer: its row is left out. '' (the strip
// hides) when neither row has anything to show.
function _strH(match, itemById, skillByChamp) {
  const en = (match && match.enriched) || {};
  const items = (itemById && Array.isArray(en.items) ? en.items : [])
    .slice(0, _BUILD_SLOTS)
    .map(_id)
    .filter((iid) => iid !== null && !_SKIP_ITEM_IDS.has(iid));
  const champId = _id(en.champion_id);
  const skillRow = (skillByChamp && champId !== null)
    ? _skillRowHtml(champId, skillByChamp) : '';
  // s201 landing: the skill row is always drawn once its source answered
  // (S144-U-1100, one height), but with no build item and no graded max
  // order there is nothing to grade and the strip hides (S144-T-2966).
  const graded = !!(skillByChamp && champId !== null
    && (skillByChamp[champId] || []).length);
  if (!items.length && !graded) return '';
  const champ = _textOf(match && match.champion);
  const itemCells = items.map((iid) => _itemCellHtml(iid, itemById)).join('');
  const itemRow = items.length ? _rowHtml('item', 'Items', itemCells) : '';
  return _cardHtml(champ, itemRow, skillRow);
}

function _cardHtml(champ, itemRow, skillRow) {
  return (
    `<div class="pbw-card">` +
    `<div class="pbw-head">` +
    `<span class="pbw-title">YOUR BUILD - GRADED BY YOUR CAREER</span>` +
    `<span class="pbw-sub">${champ ? _escHtml(champ) + ' . ' : ''}career WPA over your match history (descriptive, not meta)</span>` +
    `</div>` +
    itemRow +
    skillRow +
    `</div>`
  );
}

/** S144-U-1100: the strip before its first answer, a full one that is hidden
 *  but for its title and "loading..." and only keeps the room. */
export function waitPgrBuildWpa() {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  const cell = `<div class="pbw-item"><span class="pbw-item-icon"></span>${_NO_DATA_CHIP}</div>`;
  mount.innerHTML = _cardHtml('Champ',
    _rowHtml('item', 'Items',
      '<span class="pbw-wait">loading...</span>' + cell.repeat(_BUILD_SLOTS)),
    _skillRowHtml(null, {}));
  mount.setAttribute('aria-busy', 'true');
  mount.hidden = false;
}

// S144-U-535: the last payload asked for, so the strip can re-draw once the
// items index (rc:items-ready) or a career answer lands.
let _lastData = null;
let _itemsWired = false;

function _wireItemsReady() {
  if (_itemsWired || typeof document === 'undefined') return;
  _itemsWired = true;
  document.addEventListener('rc:items-ready', () => {
    if (_lastData) renderPgrBuildWpa(_lastData);
  });
}

function _paint(mount, match, itemById, skillByChamp) {
  let html = '';
  try { html = _strH(match, itemById, skillByChamp); } catch (_e) { html = ''; }
  mount.removeAttribute('aria-busy');
  mount.innerHTML = html;
  mount.hidden = !html;
}

// The reviewed match of the last payload, or null when there is none.
function _reviewed() {
  return (_lastData && _lastData.found && _lastData.match) || null;
}

// Mock fixtures may carry embedded career maps so the audit renders without
// a populated corpus; otherwise the live career routes are asked.
function _embedded(match) {
  const en = match.enriched;
  return !!(_isMock() && en && (en.career_item_wpa || en.career_skill_wpa));
}

// Paint the current review from the career answers, once both routes have
// answered or failed (one paint, so the second row does not push the page).
function _drawCareer() {
  const mount = document.getElementById(MOUNT_ID);
  const match = _reviewed();
  if (!mount || !match || _embedded(match)) return;
  if (!_ITEM_SRC.settled || !_SKILL_SRC.settled) return;
  _paint(mount, match, _ITEM_SRC.map, _SKILL_SRC.map);
}

/** Render the build-WPA strip for the reviewed match. Idempotent.
 *  `data` is the /api/last-match payload (or its mock fixture). */
export function renderPgrBuildWpa(data) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  _lastData = data;
  _wireItemsReady();
  const match = _reviewed();
  if (!match) {
    mount.removeAttribute('aria-busy');
    mount.innerHTML = '';
    mount.hidden = true;
    return;
  }
  if (_embedded(match)) {
    _paint(mount, match, _indexItems(match.enriched.career_item_wpa),
           _indexSkills(match.enriched.career_skill_wpa));
    return;
  }
  _ask(_ITEM_SRC);
  _ask(_SKILL_SRC);
  _drawCareer();
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _confSegments,
  _signedPP,
  _indexItems,
  _indexSkills,
  _itemCellHtml,
  _itemName,
  _skillRowHtml,
  _strH,
  _textOf,
  _SKIP_ITEM_IDS,
  _BUILD_SLOTS,
};
