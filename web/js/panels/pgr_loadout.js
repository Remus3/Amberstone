/* Post-Game descriptive loadout strip (PGR reframe S5 -
 * docs/PGR_REFRAME_S2.md staging S5).
 *
 * The "augment-vs-rune variant" the reframe spec calls for. Mode-aware:
 *   SR / ARAM -> the rune page (keystone + primary minors + secondary
 *                runes) + summoner spells.
 *   Arena     -> the 6 picked augments (the defining Arena loadout) +
 *                summoner spells, INSTEAD of runes (spec line 85).
 *
 * DESCRIPTIVE only - runes / augments / summoner spells have no
 * purchase-frame, so they carry NO WPA residual (item 275 verify-first
 * established the ~0.5-baseline degeneracy). This card complements the
 * career-WPA strip (pgr_build_wpa.js, items + skill max-order) - that one
 * is "graded by your career", this one is "what you actually ran".
 *
 * Icon sources (all already served by RC, no new route):
 *   runes    -> GET /api/dictionary/runes (runesReforged) id -> {name,icon};
 *               icon is the perk-images path under the local ddragon mirror.
 *   spells   -> summoner_spells.js sumImg(id) / sumName(id) -> /icons/spells.
 *   augments -> GET /api/dictionary/augments id -> {name,icon_url,rarity}
 *               (the same dict the PGR roster augment strip uses, s-PGR-S2).
 * The two dict fetches are module-cached (patch-stable). Renders straight
 * from the loaded /api/last-match payload (or its ARAM/Arena mock under
 * ?ui_mock=1&mode=...), so all three mode variants are audit-capturable.
 * Idempotent. Fail-soft: a missing dict / empty loadout hides the card.
 */
import { sumImg, sumName } from '../lib/summoner_spells.js';
import { ITEMS, DDRAGON_FALLBACK_VERSION } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';

const MOUNT_ID = 'pgr-loadout-mount';

// Matches main.js _RP_DDRAGON_BASE - the local mirror that carries the
// perk-images tree. CDN is the onerror fallback (rune icons are unversioned
// on the CDN: /cdn/img/<perk-images-path>). Patch follows the hydrated
// items index so stale mirror dirs can be pruned.
function _runeLocalBase() {
  return '/data/ddragon/' + ((ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION) + '/img/';
}
const _RUNE_CDN_BASE = 'https://ddragon.leagueoflegends.com/cdn/img/';

// --- module-cached patch-stable dictionaries ------------------------
// S144-U-444: a GOOD dictionary is kept for the page's life. A failed one
// (non-2xx - the routes answer 404 / 500 on a missing or unreadable file -,
// a network error, a body that is not JSON or not the route's shape, or no
// answer after _DICT_TIMEOUT_MS, aborted) is NOT kept: the card paints
// without it (blank rune boxes, no augment row, the spell row as usual) and
// a render after _DICT_FAIL_TTL_MS asks again. It used to be cached as an
// empty dictionary until a page reload, and a request that never answered
// held the whole card unpainted for good. Renders while a request is open
// share it; only the request its slot still names may settle it.
const _DICT_FAIL_TTL_MS = 30 * 1000;
const _DICT_TIMEOUT_MS = 15 * 1000;

function _isPlainObject(v) {
  return !!v && typeof v === 'object' && !Array.isArray(v);
}

// /api/dictionary/runes is runesReforged.json: a list of style trees.
function _parseRunes(trees) {
  return Array.isArray(trees) ? _indexRunes(trees) : null;
}

// /api/dictionary/augments is {ok, augments: {id: {name, icon_url, rarity}}};
// an empty table is a real answer (no augments on this patch).
function _parseAugs(d) {
  return _isPlainObject(d) && _isPlainObject(d.augments) ? d.augments : null;
}

function _newDicts() {
  return {
    runes: { url: '/api/dictionary/runes', parse: _parseRunes,
             byId: null, failedAt: null, req: null },
    augments: { url: '/api/dictionary/augments', parse: _parseAugs,
                byId: null, failedAt: null, req: null },
  };
}

let _DICTS = _newDicts();
// The payload of the latest render: only its draw may paint the card.
const _VIEW = { data: null };

// S144-U-552: the output also lands inside double-quoted title="" / alt=""
// / src="" / onerror="" attributes, and innerHTML of a text node leaves the
// double quote raw, so a name holding one was cut short at it and the rest
// spilled into stray attributes (the S144-U-535 pgr_build_wpa.js defect).
function _escHtml(s) {
  const div = document.createElement('div');
  div.textContent = String(s == null ? '' : s);
  return div.innerHTML.replace(/"/g, '&quot;');
}

// S144-U-458: the stored mode and champion are read only as honest text
// (a trimmed string, else ''). String() let a list ["Arena"] or an object
// whose toString says ARENA pass as an Arena match (the rune page vanished
// on an SR match), and painted 5 / true / [object Object] as a champion.
function _textOf(v) {
  return typeof v === 'string' ? v.trim() : '';
}

function _indexRunes(trees) {
  const by = {};
  (Array.isArray(trees) ? trees : []).forEach((tree) => {
    if (tree && tree.id != null) {
      by['style:' + tree.id] = { name: tree.name || '', icon: tree.icon || '' };
    }
    (tree && tree.slots ? tree.slots : []).forEach((slot) => {
      (slot && slot.runes ? slot.runes : []).forEach((rune) => {
        if (rune && rune.id != null) {
          by[String(rune.id)] = { name: rune.name || '', icon: rune.icon || '' };
        }
      });
    });
  });
  return by;
}

// Resolves to the dictionary, or null while it is failed / backing off.
// Never rejects.
function _loadDict(e) {
  if (e.byId) return Promise.resolve(e.byId);
  if (e.req) return e.req.promise;
  if (typeof e.failedAt === 'number'
      && (Date.now() - e.failedAt) < _DICT_FAIL_TTL_MS) {
    return Promise.resolve(null);
  }
  const ctl = (typeof AbortController === 'function')
    ? new AbortController() : null;
  let done = null;
  const req = { timer: null, promise: new Promise((r) => { done = r; }) };
  e.req = req;
  // Once, for the request the slot still names.
  const settle = (byId) => {
    if (e.req !== req) return;
    e.req = null;
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (byId) {
      e.byId = byId;
      e.failedAt = null;
    } else {
      e.failedAt = Date.now();
    }
    done(e.byId);
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (e.req !== req) return;
    if (ctl) ctl.abort();
    settle(null);
  }, _DICT_TIMEOUT_MS);
  // Errors are served no-store (dashboard/_handler.py _send), so a
  // force-cache retry still reaches the route.
  const opts = { cache: 'force-cache' };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch(e.url, opts);
  } catch (err) {
    sent = Promise.reject(err);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((d) => settle(e.parse(d)), () => settle(null))
    .catch(() => settle(null));
  return req.promise;
}

function _loadDicts() {
  return Promise.all([_loadDict(_DICTS.runes), _loadDict(_DICTS.augments)])
    .then(([r, a]) => ({ runeById: r || {}, augById: a || {} }));
}

// Test hook: forget both dictionaries, the open requests and the latest view.
export function _resetPgrLoadoutDicts() {
  for (const e of Object.values(_DICTS)) {
    if (e.req && e.req.timer !== null) clearTimeout(e.req.timer);
  }
  _DICTS = _newDicts();
  _VIEW.data = null;
}

// --- icon tag builders ----------------------------------------------
// S144-U-728: every rune box has a name. A rune the dictionary does not name
// (the dictionary failed, S144-U-444, or lacks the id) says what the box is;
// a box with no icon is a role="img" span, so its name reaches a screen
// reader (a bare span's title is not a name it must read).
function _runeFallbackName(o) {
  const what = o.key ? 'Keystone' : (o.style ? 'Secondary tree' : 'Rune');
  return what + ' - name unavailable';
}

function _runeIconTag(perkId, runeById, opts) {
  const o = opts || {};
  const row = runeById[String(perkId)];
  const icon = row && row.icon;
  const name = (row && row.name) || _runeFallbackName(o);
  const cls = 'pld-rune' + (o.key ? ' pld-rune-key' : '') + (o.style ? ' pld-rune-style' : '');
  if (!icon) {
    return (
      `<span class="${cls} pld-rune-noimg" role="img"` +
      ` aria-label="${_escHtml(name)}" title="${_escHtml(name)}"></span>`
    );
  }
  const local = _runeLocalBase() + icon;
  const cdn = _RUNE_CDN_BASE + icon;
  // The CDN path is a JSON string literal inside the handler, and the whole
  // handler is attribute-escaped, so a quote of either kind in the icon
  // path neither ends the attribute nor the script string.
  const onErr =
    `if(this.dataset.cdn){this.style.display='none';}` +
    `else{this.dataset.cdn='1';this.src=${JSON.stringify(cdn)};}`;
  return (
    `<img class="${cls}" src="${_escHtml(local)}" alt="${_escHtml(name)}"` +
    ` title="${_escHtml(name)}" loading="lazy" onerror="${_escHtml(onErr)}">`
  );
}

function _augTag(augId, augById) {
  const info = augById[String(augId)];
  if (!info || !info.icon_url) return '';
  const name = info.name || `augment ${augId}`;
  const rar = String(info.rarity || '').replace(/^k/, '').toLowerCase();
  return (
    `<div class="pld-aug" data-rarity="${_escHtml(rar)}" title="${_escHtml(name)}">` +
    `<img class="pld-aug-icon" src="${_escHtml(info.icon_url)}" alt=""` +
    ` loading="lazy" onerror="this.style.display='none'">` +
    `<span class="pld-aug-name">${_escHtml(name)}</span></div>`
  );
}

function _spellTag(spellId) {
  const img = sumImg(spellId);
  const nm = sumName(spellId);
  if (!img) return '';
  return (
    `<img class="pld-spell" src="${img}" alt="${_escHtml(nm)}"` +
    ` title="${_escHtml(nm)}" loading="lazy" onerror="this.style.display='none'">`
  );
}

// --- row builders ---------------------------------------------------
function _runeRowHtml(runes, runeById) {
  const r = runes || {};
  const primary = Array.isArray(r.primary) ? r.primary : [];
  const secondary = Array.isArray(r.secondary) ? r.secondary : [];
  const keystone = r.keystone != null ? r.keystone : primary[0];
  if (keystone == null && !primary.length) return '';
  const primMinors = primary.slice(1).filter((x) => x);
  const secRunes = secondary.filter((x) => x);
  const keyTag = keystone != null ? _runeIconTag(keystone, runeById, { key: true }) : '';
  const primTags = primMinors.map((id) => _runeIconTag(id, runeById, {})).join('');
  const styleTag = r.sub_style != null
    ? _runeIconTag('style:' + r.sub_style, runeById, { style: true }) : '';
  const secTags = secRunes.map((id) => _runeIconTag(id, runeById, {})).join('');
  return (
    `<div class="pld-row pld-row-runes">` +
    `<span class="pld-label">Runes</span>` +
    `<div class="pld-icons">` +
    `<span class="pld-group">${keyTag}${primTags}</span>` +
    (secTags || styleTag ? `<span class="pld-sep"></span><span class="pld-group">${styleTag}${secTags}</span>` : '') +
    `</div></div>`
  );
}

function _augRowHtml(augArr, augById) {
  const ids = (Array.isArray(augArr) ? augArr : []).filter((x) => Number(x) > 0);
  const tags = ids.map((id) => _augTag(id, augById)).filter((s) => s).join('');
  if (!tags) return '';
  return (
    `<div class="pld-row pld-row-augs">` +
    `<span class="pld-label">Augments</span>` +
    `<div class="pld-augs">${tags}</div></div>`
  );
}

function _spellRowHtml(sp1, sp2) {
  const tags = [_spellTag(sp1), _spellTag(sp2)].filter((s) => s).join('');
  if (!tags) return '';
  return _spellShellHtml(tags);
}

function _spellShellHtml(tags) {
  return (
    `<div class="pld-row pld-row-spells">` +
    `<span class="pld-label">Spells</span>` +
    `<div class="pld-icons">${tags}</div></div>`
  );
}

/** True when this match's loadout headlines augments (Arena) over runes. */
function _isAugmentMode(match) {
  const en = (match && match.enriched) || {};
  const augs = en.arena_augments;
  if (Array.isArray(augs) && augs.some((x) => Number(x) > 0)) return true;
  return /CHERRY|ARENA/i.test(_textOf(match && match.mode));
}

function _cardHtml(match, dicts) {
  const en = (match && match.enriched) || {};
  const champ = _textOf(match && match.champion);
  const augMode = _isAugmentMode(match);
  const loadoutRow = augMode
    ? _augRowHtml(en.arena_augments, dicts.augById || {})
    : _runeRowHtml(en.runes, dicts.runeById || {});
  const spellRow = _spellRowHtml(en.spell1_id, en.spell2_id);
  if (!loadoutRow && !spellRow) return '';
  const sub = augMode ? 'augments + spells (descriptive)' : 'runes + spells (descriptive)';
  return _shellHtml(champ, sub, loadoutRow + spellRow);
}

function _shellHtml(champ, sub, rows) {
  return (
    `<div class="pld-card">` +
    `<div class="pld-head">` +
    `<span class="pld-title">LOADOUT</span>` +
    `<span class="pld-sub">${champ ? _escHtml(champ) + ' . ' : ''}${sub}</span>` +
    `</div>` +
    rows +
    `</div>`
  );
}

/** S144-U-1100: the card before its first answer, a full one that is hidden
 *  but for its title and "loading..." and only keeps the room. */
export function waitPgrLoadout() {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  const runes = { primary: [1, 1, 1, 1], secondary: [1, 1], sub_style: 1 };
  mount.innerHTML = _shellHtml('Champ', 'runes + spells (descriptive)',
    '<span class="pld-wait">loading...</span>' + _runeRowHtml(runes, {}) +
    _spellShellHtml('<span class="pld-spell"></span>'.repeat(2)));
  mount.setAttribute('aria-busy', 'true');
  mount.hidden = false;
}

/** Render the descriptive loadout strip for the reviewed match. Idempotent.
 *  `data` is the /api/last-match payload (or its mock fixture). */
export function renderPgrLoadout(data) {
  const mount = document.getElementById(MOUNT_ID);
  if (!mount) return;
  _VIEW.data = data;
  if (!data || !data.found || !data.match) {
    mount.removeAttribute('aria-busy');
    mount.innerHTML = '';
    mount.hidden = true;
    return;
  }
  const match = data.match;
  const draw = (dicts) => {
    // A newer render owns the card (an older match, or a hide, must not
    // be painted back when this render's dictionaries land late).
    if (_VIEW.data !== data) return;
    mount.removeAttribute('aria-busy');
    try {
      const html = _cardHtml(match, dicts || {});
      mount.innerHTML = html;
      mount.hidden = !html;
    } catch (_e) {
      mount.innerHTML = '';
      mount.hidden = true;
    }
  };
  _loadDicts().then(draw).catch(() => draw({}));
}

// --- test hooks -----------------------------------------------------
export const __test = {
  _indexRunes,
  _runeIconTag,
  _augTag,
  _spellTag,
  _runeRowHtml,
  _augRowHtml,
  _spellRowHtml,
  _isAugmentMode,
  _textOf,
  _cardHtml,
  _parseRunes,
  _parseAugs,
  _DICT_FAIL_TTL_MS,
  _DICT_TIMEOUT_MS,
};
