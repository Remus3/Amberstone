// Win-rate-by-game-length panel (Build Insights "Game Length" tab). Renders the
// tracked player's win % per match-duration bucket as horizontal bars over the
// operator's OWN rewind corpus - the win-rate-by-game-length surface popularized
// by public stats sites, here personal + descriptive (no global / Riot / Claude
// data). R71 F1 adds a champion filter (picker next to the mode bar; ALL =
// unfiltered) and R71 F2 a computed early/late tendency chip.
//
// Backend wire:
//   GET /api/duration-winrate?mode=<aram|sr|arena>[&champion=<riot int id>]
//   Response: { ok, mode, champion, n, min_bucket_n,
//     buckets: [{label, lo_s, hi_s, wins, games, winrate|null}, ...] }
//   A bucket with games < min_bucket_n returns winrate null -> a muted "-" with
//   no bar (too thin to trust).
//   ?ui_mock=1 -> the selected mode's fixture: ARAM is
//   /data/ui_mock/duration_winrate.json, SR / ARENA
//   /data/ui_mock/duration_winrate_<mode>.json, each the measured payload
//   (renders without a populated rewind DB; mirrors build_insights.js).
//   Only a body with ok: true that names no other mode or champion than the
//   one asked for is an answer (S144-U-567, S144-T-3025, S144-T-3027).
//
// Champion picker: CHAMPS.byId (async-hydrated by items_index.js) maps numeric
// riot id -> DDragon slug string; byName maps normalized lowercase -> slug. The
// datalist offers DISPLAY names (champDisplayName: "Wukong", "Lee Sin", never
// the slug "MonkeyKing" / "LeeSin", S144-U-710); a typed/picked display name or
// slug resolves client-side to the int id for &champion=. If CHAMPS never
// hydrates the datalist stays empty and the panel degrades to ALL-only
// (resolution just misses).
//
// Tendency chip: n-weighted winrate delta = weighted mean of the SECOND half of
// non-null buckets minus the FIRST half (weights = games). It is a descriptive
// lean label (late-leaning / early-leaning / flat), never a win-probability
// claim. Fewer than 2 non-null buckets in either half -> no chip.
//
// Discipline mirrors player_gpi.js / spike_curve.js: pure ESM, ASCII only, per-
// (mode|champ) cache + TTL, guarded fetch (S144-U-637), sig-dedup so an unchanged payload
// skips the rebuild, no DOM writes outside renderDurationWinrate(), degraded-
// mode text on error (never a raw error string - repo Error-Handling rule).

import { CHAMPS, champDisplayName } from '../lib/items_index.js';
import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'bi-duration-mount';
const _PANE = 'bi-duration';         // S144-U-404 mode tab / tabpanel ids
const _MODES = ['aram', 'sr', 'arena'];
const _CACHE = Object.create(null);     // `${mode}|${champ||'all'}` -> response JSON
// S144-U-637: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js), keyed by (mode, champion). Before, a per-key
// in-flight flag was cleared only when the request answered, and
// build_insights.js renders this tab only on activation or a mode press: a
// request that never answered kept its key blank for the page life, a failed
// answer painted the degraded line and never asked again, a failed answer
// for a mode the operator had already left painted over the mode on screen,
// and a failed refresh swapped a painted chart for the degraded line. Now a
// request settles as failed after 15 s, the key is held off 15 s, then the
// tab asks again on its own, at most 3 times in a row.
const _GUARD = createGuardedFetch();
// S144-U-693: a key whose last ask failed and has not answered since, so a
// press inside its back-off paints "unavailable", not a loading line.
const _FAILED = Object.create(null);
const _TS = Object.create(null);
const _TTL_MS = 5 * 60 * 1000;
// Tendency threshold in winrate percentage points - below it the lean is
// noise and the chip reads "flat".
const _CHIP_DELTA = 5;
let _sig = '';
let _mode = 'aram';
let _champId = null;    // riot int id; null = ALL (unfiltered)
let _champName = '';    // resolved DDragon slug (a key, never painted)
let _slugToId = null;   // lazy lowercase-slug -> int id (from CHAMPS.byId)
let _nameToSlug = null; // lazy normalized display name -> slug (S144-U-710)

function _isMock() {
  try { return new URLSearchParams(location.search).get('ui_mock') === '1'; }
  catch (_e) { return false; }
}

// Escape via the shared 5-char helper: the output lands in double-quoted
// value= attributes (champion picker) as well as text, so quotes must be
// escaped too (CodeQL js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

// s185 C31a (CodeQL js/xss-through-dom #112 / #113): a mode reaches _mode
// only as one of the _MODES constants, never as the clicked button's
// attribute text, so no DOM text is re-read into the HTML string.
function _pickMode(v) {
  for (const m of _MODES) if (m === v) return m;
  return null;
}

// A DDragon champion id is a plain slug ("MonkeyKing", "KSante").
const _SAFE_SLUG = /^[A-Za-z0-9_]+$/;

function _key(mode, champ) {
  return `${mode}|${champ || 'all'}`;
}

// S144-U-567: under ?ui_mock=1 each mode reads its own measured fixture
// (ARAM duration_winrate.json, SR / ARENA duration_winrate_<mode>.json); one
// ARAM file for every mode captioned ARAM's games as SR and ARENA ones. The
// mock carries no per-champion payload: a champion filter gets the mode's
// all-champion fixture, which _forRequest() refuses to draw.
function _url(mode, champ) {
  if (_isMock()) {
    return mode === 'aram'
      ? '/data/ui_mock/duration_winrate.json'
      : `/data/ui_mock/duration_winrate_${mode}.json`;
  }
  const base = `/api/duration-winrate?mode=${encodeURIComponent(mode)}`;
  return champ ? `${base}&champion=${encodeURIComponent(champ)}` : base;
}

// S144-U-710: the name a person reads for a slug ("MonkeyKing" -> "Wukong");
// the slug itself when the index holds no display name for it.
function _shown(slug) {
  return slug ? champDisplayName(slug) : '';
}

// Resolve typed/picked text to {id, slug} via CHAMPS; null when unknown or
// CHAMPS has not hydrated yet (caller keeps the current filter - graceful).
// S144-U-710: the datalist offers display names, so a display name resolves
// first ("Wukong", "Nunu & Willump", "Renata Glasc" share no letters run with
// their slugs); a typed slug still resolves through byName / the slug map.
function _resolveChamp(text) {
  const norm = _normName(text);
  if (!norm || !CHAMPS || !CHAMPS.byId) return null;
  if (!_slugToId) {
    _slugToId = Object.create(null);
    _nameToSlug = Object.create(null);
    for (const [id, slug] of Object.entries(CHAMPS.byId)) {
      _slugToId[String(slug).toLowerCase()] = id | 0;
      const shown = _normName(_shown(String(slug)));
      if (shown) _nameToSlug[shown] = String(slug);
    }
  }
  const own = (m, k) => (m && Object.prototype.hasOwnProperty.call(m, k)
    ? m[k] : null);
  const slug = own(_nameToSlug, norm) || own(CHAMPS.byName, norm) ||
    (Object.prototype.hasOwnProperty.call(_slugToId, norm)
      ? CHAMPS.byId[String(_slugToId[norm])] : null);
  // s185 C31a: the typed text only ever selects a key; what is kept (and
  // later painted) is the index's own slug, and only a plain slug.
  if (typeof slug !== 'string' || !_SAFE_SLUG.test(slug)) return null;
  const id = _slugToId[slug.toLowerCase()];
  return id ? { id, slug } : null;
}

// S144-U-398: words a screen reader speaks beside a painted mark, never
// painted (.dw-sr is a 1px clipped absolute box).
function _sr(text) {
  return `<span class="dw-sr">${_esc(text)}</span>`;
}

function _minutes(m) {
  return `${m} minute${m === 1 ? '' : 's'}`;
}

// S144-U-417: the route's numbers reach the page only through these readers,
// never as the payload's own text. _finite is build_insights.js's reader: a
// finite number or a numeric string, else null (a junk string, an object,
// a JSON 1e400 read as Infinity). A count is a number >= 0 rounded down to
// a whole number, else null.
function _finite(v) {
  if (typeof v === 'number') return isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const x = Number(v);
    return isFinite(x) ? x : null;
  }
  return null;
}

function _count(v) {
  const x = _finite(v);
  return (x !== null && x >= 0) ? Math.floor(x) : null;
}

// S144-T-3024: a win rate is a percent, so one outside 0..100 is unreadable.
function _pct(v) {
  const x = _finite(v);
  return (x !== null && x >= 0 && x <= 100) ? x : null;
}

function _games(n) {
  return `${n} game${n === 1 ? '' : 's'}`;
}

// The bucket's length in words from its own bounds (lo_s inclusive, hi_s
// exclusive or null = open-ended; core/duration_winrate.py DEFAULT_BUCKETS),
// so "<15m" reads "under 15 minutes", not "less than 15 m". null when the
// bounds do not make a whole-minute length: the label is then spoken as is.
function _lengthWords(b) {
  const lo = b ? b.lo_s : null;
  const hi = b ? b.hi_s : null;
  const whole = (v) => typeof v === 'number' && Number.isFinite(v) &&
    v >= 0 && v % 60 === 0;
  if (!whole(lo)) return null;
  if (hi === null || hi === undefined) {
    return lo > 0 ? `${_minutes(lo / 60)} and longer` : null;
  }
  if (!whole(hi) || hi <= lo) return null;
  if (lo === 0) return `under ${_minutes(hi / 60)}`;
  return `${lo / 60} to ${_minutes(hi / 60)}`;
}

function _barRow(b) {
  const wr = _pct(b.winrate);
  const hasWr = wr !== null;
  const pct = hasWr ? wr : 0;
  const cls = !hasWr ? 'dw-dim' : (wr >= 50 ? 'dw-good' : 'dw-bad');
  // A winrate or games count that is not a number reads as not available
  // (S144-U-417): no "NaN%", no bar of invalid width, no "n=0" for a count
  // nobody made.
  const games = _count(b.games);
  // The painted value ("56.2%" or the thin bucket's "-") and "n=<games>"
  // stay drawn but aria-hidden; ONE hidden run speaks them ("56.2%, 379
  // games", "not available, 3 games"). One run, because Chromium reads an
  // absolute box as a block and pads it with spaces ("56.2% , 379 games").
  const shown = hasWr ? `${wr.toFixed(1)}%` : '-';
  const said = `${hasWr ? shown : 'not available'}, ` +
    (games === null ? 'game count not available' : _games(games));
  const words = _lengthWords(b);
  // S144-T-3028: a label that is not text paints nothing, not "[object
  // Object]".
  const text = typeof b.label === 'string' ? _esc(b.label) : '';
  const label = words
    ? `<span aria-hidden="true">${text}</span>${_sr(words)}`
    : text;
  return (
    `<div class="dw-row" role="listitem">` +
      `<div class="dw-label">${label}</div>` +
      `<div class="dw-track" aria-hidden="true"><div class="dw-fill ${cls}" style="width:${pct}%"></div></div>` +
      `<div class="dw-val ${cls}"><span aria-hidden="true">${shown}</span>` +
        `<span class="dw-n" aria-hidden="true">n=${games === null ? '-' : games}</span>` +
        `${_sr(said)}</div>` +
    `</div>`
  );
}

function _modeBar() {
  const btns = _MODES.map((m) => {
    const on = m === _mode;
    return `<button type="button" class="dw-mode-btn${on ? ' is-active' : ''}" ` +
      `id="${_PANE}-tab-${_esc(m)}" aria-controls="${_PANE}-panel" ` +
      `tabindex="${on ? 0 : -1}" ` +
      `data-dw-mode="${_esc(m)}" role="tab" aria-selected="${on}">${_esc(m.toUpperCase())}</button>`;
  }).join('');
  return `<div class="dw-modes" role="tablist" aria-label="Mode">${btns}</div>`;
}

// S144-U-404: the chart under the mode tablist is the one tabpanel its tabs
// control, labelled by the selected tab (the tabs share it: a mode swaps the
// panel's content, it does not show another panel).
// S144-U-693: a panel whose answer is still out says so (aria-busy).
function _panel(inner, busy) {
  return `<div id="${_PANE}-panel" role="tabpanel" ` +
    `aria-labelledby="${_PANE}-tab-${_esc(_mode)}"` +
    `${busy ? ' aria-busy="true"' : ''}>${inner}</div>`;
}

function _champPicker() {
  const byId = (CHAMPS && CHAMPS.byId) || {};
  // S144-U-710: offer the names a person reads, in their own order.
  const opts = Object.values(byId).map((s) => _shown(String(s)))
    .sort((a, b) => a.localeCompare(b, 'en'))
    .map((s) => `<option value="${_esc(s)}"></option>`).join('');
  return (
    `<div class="dw-champ${_champId ? ' is-filtered' : ''}">` +
      `<input class="dw-champ-input" type="text" list="dw-champ-list" ` +
      `placeholder="All champions" aria-label="Champion filter" ` +
      `value="${_esc(_shown(_champName))}">` +
      `<button type="button" class="dw-champ-clear" data-dw-champ-clear="1" ` +
      `aria-label="ALL champions, clear the champion filter" ` +
      `title="Clear champion filter">ALL</button>` +
      `<datalist id="dw-champ-list">${opts}</datalist>` +
    `</div>`
  );
}

// n-weighted winrate lean over the fetched buckets. Splits the non-null
// buckets into symmetric halves (odd counts drop the middle bucket) and
// returns null (no chip) when either half has < 2 non-null buckets.
function _tendency(buckets) {
  // Only buckets with a readable winrate and games count lean the chip: a
  // junk value averaged in made every lean NaN, read as "flat" (S144-U-417).
  const rows = (buckets || []).filter((b) =>
    b && _pct(b.winrate) !== null && _count(b.games) !== null);
  const half = Math.floor(rows.length / 2);
  if (half < 2) return null;
  const wmean = (rs) => {
    let w = 0, s = 0;
    rs.forEach((b) => {
      const g = _count(b.games);
      w += g; s += g * _pct(b.winrate);
    });
    return w > 0 ? (s / w) : null;
  };
  const first = wmean(rows.slice(0, half));
  const second = wmean(rows.slice(rows.length - half));
  if (first === null || second === null) return null;
  const delta = second - first;
  if (delta >= _CHIP_DELTA) {
    return { label: 'late-leaning', cls: 'dw-good',
      means: 'your win % rises in longer games' };
  }
  if (delta <= -_CHIP_DELTA) {
    return { label: 'early-leaning', cls: 'dw-bad',
      means: 'your win % falls in longer games' };
  }
  return { label: 'flat', cls: 'dw-dim',
    means: 'your win % holds level as games run longer' };
}

// S144-U-401: the painted word alone ("flat") reached the tree as a bare
// word with its meaning only in title=. It stays painted, aria-hidden,
// beside ONE hidden run that names the chip and says what the word means;
// the title stays for the mouse.
function _chip(buckets) {
  const t = _tendency(buckets);
  if (!t) return '';
  return `<span class="dw-chip ${t.cls}" title="n-weighted win% lean, ` +
    `longer-game buckets vs shorter - a tendency label, not a win ` +
    `probability"><span aria-hidden="true">${t.label}</span>` +
    `${_sr(`Game length tendency: ${t.label}, ${t.means}`)}</span>`;
}

function _head(buckets) {
  return `<div class="dw-head">${_modeBar()}${_champPicker()}${_chip(buckets)}</div>`;
}

// S144-U-567: the route echoes the mode and champion it computed for. A
// payload naming another mode or champion than its request asked for is not
// an answer: the caption would name the asked-for one over another's games.
// A payload that leaves either key out is taken as is (older payloads).
// S144-T-3027: judged when it lands, so it is asked again like any failed
// answer. Before, it was kept for 5 minutes, over a good chart too.
function _forRequest(data, mode, champ) {
  if (Object.prototype.hasOwnProperty.call(data, 'mode') &&
      data.mode !== mode) return false;
  if (Object.prototype.hasOwnProperty.call(data, 'champion')) {
    // A champion that is not a number is not ALL (null): NaN equals neither.
    const c = data.champion === null ? null : (_finite(data.champion) ?? NaN);
    if (c !== champ) return false;
  }
  return true;
}

function _unavailable() {
  return _head(null) +
    _panel(`<div class="dw-empty">Game-length stats unavailable.</div>`);
}

function _html(data) {
  const raw = data && data.buckets;
  const buckets = Array.isArray(raw) ? raw.filter((b) => b && typeof b === 'object') : [];
  // An unreadable n drops the caption's count; the chart still draws when a
  // bucket has games, instead of "not enough games" over hundreds of them.
  const n = _count(data && data.n);
  const anyGames = buckets.some((b) => (_count(b.games) || 0) > 0);
  const who = _champName ? `${_esc(_shown(_champName))} ` : '';
  if (n === 0 || (n === null && !anyGames)) {
    return _head(null) +
      _panel(`<div class="dw-empty">Not enough ${who}${_esc(_mode.toUpperCase())} ` +
      `games tracked yet.</div>`);
  }
  // core/duration_winrate.py MIN_BUCKET_N is the route's default; a real 0
  // makes no bucket too thin, so the thin-bucket sentence is left out
  // (S144-U-419, the perf_curve.js U-418 pattern).
  const rawMin = _count(data && data.min_bucket_n);
  const minN = rawMin === null ? 5 : rawMin;
  const thin = minN > 0 ? ` Buckets under ${_games(minN)} show ` +
    `<span aria-hidden="true">"-"</span>${_sr('not available')} ` +
    `(too thin to trust).` : '';
  const rows = buckets.map(_barRow).join('');
  return (
    _head(buckets) +
    _panel(
    `<div class="dw-chart" role="list" aria-label="Win % by game length">${rows}</div>` +
    `<div class="dw-caption">Win % by game length over your own ` +
    `${who}${_esc(_mode.toUpperCase())} games` +
    (n === null ? '. ' : ` <span aria-hidden="true">(n=${n}).</span>` +
      `${_sr(`(${_games(n)}).`)} `) +
    `The tendency chip is ` +
    `the n-weighted read of the slope: bars rising into longer games = ` +
    `late-leaning / scaling, falling = early-leaning / snowball (a lean ` +
    `label, not a win probability).${thin}</div>`)
  );
}

function _wire(mount) {
  const bar = mount.querySelector('.dw-modes');
  if (bar && !bar._wired) {
    bar._wired = true;
    bar.addEventListener('click', (e) => {
      const btn = e.target && e.target.closest ? e.target.closest('.dw-mode-btn') : null;
      if (!btn) return;
      const m = _pickMode(btn.getAttribute('data-dw-mode'));
      if (m && m !== _mode) { _mode = m; _sig = ''; renderDurationWinrate(); }
    });
    bar.addEventListener('keydown', _onModeKeydown);
  }
  const input = mount.querySelector('.dw-champ-input');
  if (input && !input._wired) {
    input._wired = true;
    // 'change' fires on datalist pick and on blur/Enter after typing.
    input.addEventListener('change', () => {
      const raw = input.value.trim();
      if (!raw) { _setChamp(null, ''); return; }
      const hit = _resolveChamp(raw);
      if (hit) _setChamp(hit.id, hit.slug);
      // Unresolved text keeps the current filter (no fetch, no error text).
      // S144-T-3029: so the box goes back to that filter's name; before, an
      // unknown name stayed over the old chart. Text typed before the
      // champion index landed is kept: it may well be a name.
      if (_hasIndex()) _showFilter(input);
    });
  }
  const clear = mount.querySelector('[data-dw-champ-clear]');
  if (clear && !clear._wired) {
    clear._wired = true;
    clear.addEventListener('click', () => {
      _setChamp(null, '');
      // S144-T-3029: with no filter set nothing repaints, so a name that
      // matched nothing stayed in the box after ALL.
      _showFilter(mount.querySelector('.dw-champ-input'));
    });
  }
}

// S144-U-404: the arrow-key half of the mode tablist's roving tabindex, the
// S144-U-403 pattern (WAI-ARIA APG tabs, horizontal, MANUAL activation):
// Left / Right move focus with wrap, Home / End jump to the ends, Enter or
// Space (the native button click) selects. Not automatic, because selecting
// a mode fetches its route. Modified keys and Up / Down go to the browser.
function _onModeKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll('.dw-mode-btn'));
  const at = tabs.indexOf(e.target);
  if (at < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
  let next = -1;
  if (e.key === 'ArrowRight') next = (at + 1) % tabs.length;
  else if (e.key === 'ArrowLeft') next = (at - 1 + tabs.length) % tabs.length;
  else if (e.key === 'Home') next = 0;
  else if (e.key === 'End') next = tabs.length - 1;
  if (next < 0) return;
  e.preventDefault();
  tabs[next].focus();
}

// S144-U-404: every repaint swaps the mount with innerHTML, which destroys
// the focused control, so a keyboard user who selected a mode landed on
// <body>. Note which mount control held focus (by its stable data attribute)
// and focus its rebuilt twin after the swap.
function _focusSel(mount) {
  const ae = document.activeElement;
  if (!ae || ae === mount || !mount.contains(ae)) return '';
  if (ae.classList.contains('dw-champ-input')) return '.dw-champ-input';
  // s185 C31a: selectors from constants only, never the attribute text.
  const m = _pickMode(ae.getAttribute('data-dw-mode'));
  if (m) return `[data-dw-mode="${m}"]`;
  if (ae.getAttribute('data-dw-champ-clear') !== null) return '[data-dw-champ-clear="1"]';
  return '';
}

function _swap(mount, html) {
  if (_swapKeepingControls(mount, html)) return;
  const sel = _focusSel(mount);
  mount.innerHTML = html;
  _wire(mount);
  const el = sel ? mount.querySelector(sel) : null;
  if (el) el.focus({ preventScroll: true });
}

// S144-U-409: the champion input applies a typed name on 'change', which
// fires on blur, i.e. INSIDE the browser's focus move. When that filter was
// cached, the repaint ran there and replaced the very controls focus was
// moving between, so Tab / Shift+Tab out of the input landed on <body>, and
// a mousedown on ALL lost its click (its button was gone by mouseup). So a
// repaint with controls already on screen never replaces them: the mode tabs
// and the champion picker are updated IN PLACE (same nodes, same listeners,
// focus and pointer state untouched); only the chip and the tabpanel after
// the head are rebuilt. false = no head yet (first paint): caller swaps.
function _swapKeepingControls(mount, html) {
  const head = mount.querySelector(':scope > .dw-head');
  const bar = head && head.querySelector(':scope > .dw-modes');
  const pick = head && head.querySelector(':scope > .dw-champ');
  if (!bar || !pick) return false;
  const tpl = document.createElement('template');
  tpl.innerHTML = html;
  // (':scope' matches nothing in a DocumentFragment, so walk its children.)
  const nhead = Array.from(tpl.content.children)
    .find((c) => c.classList.contains('dw-head'));
  const nbar = nhead && nhead.querySelector(':scope > .dw-modes');
  const npick = nhead && nhead.querySelector(':scope > .dw-champ');
  if (!nbar || !npick || !_syncModes(bar, nbar)) return false;
  _syncPicker(pick, npick);
  for (const c of head.querySelectorAll(':scope > .dw-chip')) c.remove();
  for (const c of nhead.querySelectorAll(':scope > .dw-chip')) head.appendChild(c);
  while (head.nextSibling) head.nextSibling.remove();
  nhead.remove();
  mount.appendChild(tpl.content);
  return true;
}

// Copy the selection state of each rebuilt mode tab onto its live twin.
// false when the two bars do not hold the same tabs (caller swaps whole).
function _syncModes(bar, nbar) {
  const live = Array.from(bar.querySelectorAll('.dw-mode-btn'));
  const neu = Array.from(nbar.querySelectorAll('.dw-mode-btn'));
  const ids = (bs) => bs.map((b) => b.id).join('|');
  if (!live.length || ids(live) !== ids(neu)) return false;
  live.forEach((b, i) => {
    const n = neu[i];
    b.className = n.className;
    b.tabIndex = n.tabIndex;
    b.setAttribute('aria-selected', n.getAttribute('aria-selected'));
  });
  return true;
}

function _normName(s) {
  return String(s || '').toLowerCase().replace(/[^a-z0-9]/g, '');
}

// S144-U-710: two texts naming the same champion - the same letters, or a
// slug and its display name ("MonkeyKing" and "Wukong").
function _sameChamp(a, b) {
  if (_normName(a) === _normName(b)) return true;
  const ra = _resolveChamp(a);
  const rb = _resolveChamp(b);
  return !!(ra && rb && ra.id === rb.id);
}

// The live picker takes the rebuilt one's filtered state, value and options.
// The value is never overwritten while the user is in the input, except to
// spell the same champion canonically ("ahri" + Enter -> "Ahri", as the old
// full rebuild did; "MonkeyKing" + Enter -> "Wukong", S144-U-710), so a fetch
// landing mid-typing never eats keystrokes.
function _syncPicker(pick, npick) {
  pick.className = npick.className;
  const inp = pick.querySelector('.dw-champ-input');
  const ninp = npick.querySelector('.dw-champ-input');
  if (inp && ninp && inp.value !== ninp.value &&
      (document.activeElement !== inp || _sameChamp(inp.value, ninp.value))) {
    inp.value = ninp.value;
  }
  // s185 C31a: the rebuilt options MOVE across as nodes; the live list's
  // markup is never re-serialised and re-parsed as HTML.
  const dl = pick.querySelector('datalist');
  const ndl = npick.querySelector('datalist');
  if (dl && ndl && dl.innerHTML !== ndl.innerHTML) {
    dl.replaceChildren(...Array.from(ndl.childNodes));
  }
}

function _hasIndex() {
  return !!(CHAMPS && CHAMPS.byId) && Object.keys(CHAMPS.byId).length > 0;
}

// The champion box names the filter in force ('' for ALL).
function _showFilter(input) {
  const want = _shown(_champName);
  if (input && input.value !== want) input.value = want;
}

function _setChamp(id, slug) {
  if (id === _champId && slug === _champName) return;
  _champId = id;
  _champName = slug || '';
  _sig = '';
  renderDurationWinrate();
}

function _paint(data) {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  // min_bucket_n is painted in the caption, so it keys the repaint too.
  const sig = _key(_mode, _champId) + '|' +
    JSON.stringify(data && data.buckets) + '|' +
    JSON.stringify(data && data.n) + '|' +
    JSON.stringify(data && data.min_bucket_n);
  if (sig === _sig) return;
  _sig = sig;
  _swap(mount, _html(data));
}

function _degraded() {
  const mount = document.getElementById(_MOUNT);
  if (mount) {
    // Reset the sig: otherwise a refetch after a transient failure whose
    // payload matches the pre-failure sig early-returns in _paint and the
    // degraded text stays stuck on screen.
    _sig = '';
    _swap(mount, _unavailable());
  }
}

// S144-U-693: a key with no answer yet paints the head (its mode button
// selected, the picker as filtered) over a loading line while its request
// is out. Before, it painted nothing, so a pressed mode or a typed champion
// kept the LEFT key's chart (and its chip and caption) under the new
// selection for up to 15 s, and a first open was a blank mount. The
// signature is the loading line's own, so a repeat render (the champion
// index landing) skips the rebuild and the answer always replaces it.
function _loading() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const sig = 'loading|' + _key(_mode, _champId);
  if (sig === _sig) return;
  _sig = sig;
  const who = _champName ? `${_esc(_shown(_champName))} ` : '';
  _swap(mount, _head(null) +
    _panel(`<div class="dw-loading">Loading ${who}` +
      `${_esc(_mode.toUpperCase())} game-length stats...</div>`, true));
}

// CHAMPS hydrates async: if the panel painted before the champions index
// landed, force one re-render (sig reset) so the datalist fills. Only when
// the mount already has content - never an eager first fetch. Re-render via
// renderDurationWinrate() keeps the no-DOM-writes-outside-render rule.
document.addEventListener('rc:champs-ready', () => {
  _slugToId = null;
  _nameToSlug = null;
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) { _sig = ''; renderDurationWinrate(); }
});

/** Render the Game Length tab. Idempotent - safe on every tab activation. */
export function renderDurationWinrate() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const mode = _mode;
  const champ = _champId;
  const key = _key(mode, champ);
  const now = Date.now();
  const cached = _CACHE[key];
  // A stale answer still paints (the sig skips an unchanged rebuild) while
  // the refresh is out, so a mode pressed back to never shows the mode it
  // left under its own selected button.
  if (cached) _paint(cached);
  // S144-T-3026: an answer stamped in the future (the wall clock stepped
  // back) is stale, not fresh until the clock catches up.
  const age = now - _TS[key];
  if (cached && age >= 0 && age < _TTL_MS) return;
  // S144-U-693: the failed mark is restored when no ask starts (in flight,
  // or held off after a failure); a started ask clears it, and its own
  // failure sets it again.
  const wasFailed = !!_FAILED[key];
  _FAILED[key] = false;
  const started = _GUARD.get(key, _url(mode, champ),
    // S144-T-3025: only ok: true is an answer. A body without it was kept
    // for 5 minutes and read "Not enough ARAM games tracked yet."
    (data) => data.ok === true && _forRequest(data, mode, champ),
    (data) => {
      _FAILED[key] = false;
      _CACHE[key] = data; _TS[key] = Date.now();
      // A painter error degrades the tab, as the old fetch catch did.
      if (_key(_mode, _champId) === key) {
        try { _paint(data); } catch (_e) { _degraded(); }
      }
    },
    _retry,
    () => {
      _FAILED[key] = true;
      // Only the key on screen says it failed, and a key with an answer
      // keeps it: a 5 min old personal-corpus chart beats the
      // "unavailable" line.
      if (_key(_mode, _champId) !== key) return;
      if (_CACHE[key]) _paint(_CACHE[key]);
      else _degraded();
    });
  if (!started) _FAILED[key] = wasFailed;
  // S144-U-693: a key with no answer paints now, not when (if) one lands:
  // "unavailable" while its failure is held off, else the loading line.
  if (cached || _key(_mode, _champId) !== key) return;
  if (_FAILED[key]) _degraded();
  else _loading();
}

// The back-off's nudge: re-render only a tab that already holds content,
// so a retry never fetches a tab the user has not opened.
function _retry() {
  const mount = document.getElementById(_MOUNT);
  if (mount && mount.firstChild) renderDurationWinrate();
}

// Test seam (web/js/panels/codeql_js_hardening.test.mjs).
export const __test = {
  _esc, _champPicker, _html, _pickMode, _resolveChamp, _focusSel, _syncPicker,
  _setMode: (v) => { const m = _pickMode(v); if (m) _mode = m; return _mode; },
  _setChampState: (id, slug) => { _champId = id; _champName = slug || ''; },
  _resetSlugIndex: () => { _slugToId = null; },
};
