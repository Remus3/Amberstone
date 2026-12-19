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
 * the two route fetches are module-cached and reused across renders; only
 * the match's items + champion_id change per render. Fail-soft: a missing
 * route / empty corpus hides the strip rather than erroring the PGR.
 */
import { ITEMS, DDRAGON_FALLBACK_VERSION } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';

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
function _confSegments(n) {
  const nn = Number(n) || 0;
  const shrink = nn / (nn + 5);
  let filled = Math.round(shrink * 5);
  if (filled < 1) filled = 1;
  if (filled > 5) filled = 5;
  return filled;
}
function _signedPP(wpa) {
  const pp = Number(wpa) * 100;
  return (pp >= 0 ? '+' : '') + pp.toFixed(1);
}

// --- module-cached career WPA (match-invariant) ---------------------
const _CAREER = { itemById: null, skillByChamp: null, promise: null };

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === '1');
}

function _indexItems(items) {
  const out = {};
  (items || []).forEach((it) => {
    if (it && it.item_id != null) out[it.item_id] = it;
  });
  return out;
}
function _indexSkills(items) {
  // champion_id -> [rows], one per basic slot.
  const out = {};
  (items || []).forEach((it) => {
    if (!it || it.champion_id == null) return;
    (out[it.champion_id] = out[it.champion_id] || []).push(it);
  });
  return out;
}

function _loadCareer() {
  if (_CAREER.promise) return _CAREER.promise;
  const item = fetch('/api/item-wpa?min_n=20', { cache: 'no-store' })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((d) => (d && d.ok && Array.isArray(d.items) ? d.items : []))
    .catch(() => []);
  const skill = fetch('/api/skill-wpa?min_n=20', { cache: 'no-store' })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((d) => (d && d.ok && Array.isArray(d.items) ? d.items : []))
    .catch(() => []);
  _CAREER.promise = Promise.all([item, skill]).then(([its, sks]) => {
    _CAREER.itemById = _indexItems(its);
    _CAREER.skillByChamp = _indexSkills(sks);
    return _CAREER;
  });
  return _CAREER.promise;
}

// --- html builders --------------------------------------------------
function _chipHtml(wpa, n) {
  const cls = Number(wpa) >= 0 ? 'pbw-pos' : 'pbw-neg';
  const filled = _confSegments(n);
  let segs = '';
  for (let i = 0; i < 5; i++) {
    segs += `<span class="pbw-seg ${cls}${i < filled ? ' is-on' : ''}"></span>`;
  }
  return (
    `<span class="pbw-chip ${cls}" title="career WPA over ${Number(n) || 0} buys">` +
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
  const chip = row ? _chipHtml(row.wpa, row.n) : _NO_DATA_CHIP;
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
  let bestWpa = -Infinity;
  rows.forEach((r) => { if (Number(r.wpa) > bestWpa) bestWpa = Number(r.wpa); });
  const order = { Q: 0, W: 1, E: 2 };
  rows.sort((a, b) => (order[a.skill] ?? 9) - (order[b.skill] ?? 9));
  const cells = rows.map((r) => {
    const best = Number(r.wpa) === bestWpa ? ' is-best' : '';
    return (
      `<div class="pbw-skill${best}">` +
      `<span class="pbw-skill-key">${r.skill}</span>` +
      `${_chipHtml(r.wpa, r.n)}</div>`
    );
  }).join('');
  return _rowHtml('skill', 'Max order', cells);
}

function _strH(match, itemById, skillByChamp) {
  const en = (match && match.enriched) || {};
  const items = (Array.isArray(en.items) ? en.items : [])
    .slice(0, _BUILD_SLOTS)
    .filter((iid) => iid && !_SKIP_ITEM_IDS.has(iid));
  if (!items.length && en.champion_id == null) return '';
  const champ = _textOf(match && match.champion);
  const itemCells = items.map((iid) => _itemCellHtml(iid, itemById)).join('');
  const skillRow = en.champion_id != null
    ? _skillRowHtml(en.champion_id, skillByChamp) : '';
  return _cardHtml(champ, itemCells, skillRow);
}

function _cardHtml(champ, itemCells, skillRow) {
  return (
    `<div class="pbw-card">` +
    `<div class="pbw-head">` +
    `<span class="pbw-title">YOUR BUILD - GRADED BY YOUR CAREER</span>` +
    `<span class="pbw-sub">${champ ? _escHtml(champ) + ' . ' : ''}career WPA over your match history (descriptive, not meta)</span>` +
    `</div>` +
    _rowHtml('item', 'Items', itemCells) +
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
    '<span class="pbw-wait">loading...</span>' + cell.repeat(_BUILD_SLOTS),
    _skillRowHtml(null, {}));
  mount.setAttribute('aria-busy', 'true');
  mount.hidden = false;
}

/** Render the build-WPA strip for the reviewed match. Idempotent.
 *  `data` is the /api/last-match payload (or its mock fixture). */
// S144-U-535: the last payload drawn, so the strip can re-draw once the
// items index lands (rc:items-ready) if it drew before ITEMS was ready.
let _lastData = null;
let _itemsWired = false;

function _wireItemsReady() {
  if (_itemsWired || typeof document === 'undefined') return;
  _itemsWired = true;
  document.addEventListener('rc:items-ready', () => {
    if (_lastData) renderPgrBuildWpa(_lastData);
  });
}

export function renderPgrBuildWpa(data) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  _lastData = data;
  _wireItemsReady();
  if (!data || !data.found || !data.match) {
    mount.removeAttribute('aria-busy');
    mount.innerHTML = '';
    mount.hidden = true;
    return;
  }
  const match = data.match;
  // Mock fixtures may carry embedded career maps so the audit renders
  // without a populated corpus; otherwise fetch the live career routes.
  const embedded = _isMock() && match.enriched
    && (match.enriched.career_item_wpa || match.enriched.career_skill_wpa);
  const draw = (itemById, skillByChamp) => {
    // A newer render owns the strip.
    if (_lastData !== data) return;
    mount.removeAttribute('aria-busy');
    try {
      const html = _strH(match, itemById || {}, skillByChamp || {});
      mount.innerHTML = html;
      mount.hidden = !html;
    } catch (_e) {
      mount.innerHTML = '';
      mount.hidden = true;
    }
  };
  if (embedded) {
    draw(_indexItems(match.enriched.career_item_wpa || []),
         _indexSkills(match.enriched.career_skill_wpa || []));
    return;
  }
  _loadCareer().then((c) => draw(c.itemById, c.skillByChamp))
    .catch(() => draw({}, {}));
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
