// Patch-impact card (Session view). Renders core.patch_impact: the cross-patch
// Daemon Slayer snapshot diff (tools/ds_patch_diff) intersected with the
// champions the operator ACTUALLY plays, from the local rewind corpus. Answers
// "what moved for MY champs this patch" instead of restating the patch note.
// Computed entirely locally (no Riot / Claude dependency) - the Haiku-to-ZERO
// north star.
//
// Backend wire:
//   GET /api/patch-impact[?mode=sr|aram|arena][&top=N][&min_games=N]
//   Response: { ok, mode, old_patch, new_patch, n_matches, changed_items,
//     reason, champions:[{champion_id, champion, name, games, wins, winrate,
//       play_share, change_count, champion_changes:[{field,old,new}],
//       ability_changes:[{key,field,old,new}],
//       build_changes:[{archetype,old,new}],
//       item_changes:[{item_id,name,fields:[{field,old,new}]}]}, ...] }
//
// DESCRIPTIVE ONLY. The card says what moved, never whether the champion got
// better - a build-order reshuffle is not a buff, and claiming so would launder
// a snapshot diff into advice the data does not support. Champions with zero
// changes keep their row and render the "-" sentinel rather than vanishing, so
// the card does not reflow between patches.
//
// Discipline mirrors playstyle_labels.js / session_hygiene.js: pure ESM, ASCII
// only, single cache + TTL, inflight guard, sig-dedup, no DOM writes outside
// renderPatchImpact(), degraded text on error. Detail rides in title= tooltips
// so a long change list can never overflow the row.

import { escHtml } from '../lib/helpers.js';
import { createGuardedFetch } from '../lib/guarded_fetch.js';

const _MOUNT = 'patch-impact-card';
const _TTL_MS = 5 * 60 * 1000;
const _MAX_ROWS = 10;
const _MAX_TIP = 6;     // detail lines per tooltip; the rest is summarised
let _cache = null;
let _ts = 0;
const _GUARD = createGuardedFetch();
let _sig = '';

// Escape via the shared 5-char helper: the output lands in double-quoted
// title= attributes as well as text, so quotes must be escaped too (CodeQL
// js/incomplete-html-attribute-sanitization).
function _esc(s) {
  return escHtml(s);
}

// S144-U-422: one reader per payload value (the champ_benchmarks.js U-421
// pattern), so a value that is not a number or not text paints no NaN, no
// "[object Object]", no false 0 / 1 (Number("") / Number(true)) and no
// count wrapped by "| 0" (1e10 read 1410065408).
// _finite: a finite number or a numeric string, else null. _count: a number
// >= 0, rounded down, else null. _text: a non-empty string, else null.
// _patch: a patch label, a non-empty string or a finite number, else null.
// _list: an array, else empty (a string or an object has no rows).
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

function _text(v) {
  return (typeof v === 'string' && v.trim() !== '') ? v : null;
}

function _patch(v) {
  if (typeof v === 'number') return isFinite(v) ? String(v) : null;
  return _text(v);
}

function _list(v) {
  return Array.isArray(v) ? v : [];
}

function _isRow(r) {
  return !!r && typeof r === 'object' && !Array.isArray(r);
}

// A change row as an object; a null or scalar row reads as an empty one.
function _obj(r) {
  return _isRow(r) ? r : {};
}

// S144-T-3043: a win rate is a percent; one outside 0..100 is not available.
function _winrate(v) {
  const w = _finite(v);
  return (w !== null && w >= 0 && w <= 100) ? w : null;
}

// S144-T-3042: why an answer has no champion row (the diff failed, no readable
// match history, ...), or null. The route never caches such an answer.
function _whyEmpty(payload) {
  return _list(payload.champions).some(_isRow) ? null : _text(payload.reason);
}

// The champion's painted / spoken name, or null.
function _who(c) {
  return _text(c.name) || _text(c.champion);
}

// A change value may be a number, a string, a list (build order), or null.
// Anything else (an object, NaN) is not a value and paints the "-".
function _fmtVal(v) {
  if (v == null) return '-';
  if (Array.isArray(v)) return `${v.length} item${v.length === 1 ? '' : 's'}`;
  if (typeof v === 'number') return isFinite(v) ? String(v) : '-';
  if (typeof v === 'string' || typeof v === 'boolean') return String(v);
  return '-';
}

// A missing winrate is dim, never "bad" - Number(null) is 0, so the reader
// has to refuse null / "" / true before the threshold, or an absent value
// reads as a 0% (or 1%) champion.
function _wrClass(wr) {
  const w = _winrate(wr);
  if (w === null) return 'pi-dim';
  return w >= 50 ? 'pi-good' : 'pi-bad';
}

function _tip(lines) {
  const shown = lines.slice(0, _MAX_TIP);
  if (lines.length > shown.length) {
    shown.push(`+ ${lines.length - shown.length} more`);
  }
  return shown.join('\n');
}

// Each chip is one section of the diff. Tone is neutral everywhere: none of
// these say better or worse, only that the section moved.
function _chips(c) {
  const out = [];
  // S144-U-422: a junk row reads as an empty one and a junk key / field /
  // name as its fallback word, never "undefined", "null" or object text.
  const field = (r) => _text(r.field) || 'value';
  const stat = _list(c.champion_changes).map(_obj);
  if (stat.length) {
    out.push(['stat', stat.length, _tip(stat.map(
      (r) => `${field(r)}: ${_fmtVal(r.old)} -> ${_fmtVal(r.new)}`))]);
  }
  const abil = _list(c.ability_changes).map(_obj);
  if (abil.length) {
    out.push(['ability', abil.length, _tip(abil.map(
      (r) => `${_text(r.key) ? `${r.key} ` : ''}${field(r)}: ` +
        `${_fmtVal(r.old)} -> ${_fmtVal(r.new)}`))]);
  }
  const build = _list(c.build_changes).map(_obj);
  if (build.length) {
    out.push(['build', build.length, _tip(build.map(
      (r) => `${_text(r.archetype) || 'build'}: ` +
        `${_fmtVal(r.old)} -> ${_fmtVal(r.new)}`))]);
  }
  const items = _list(c.item_changes).map(_obj);
  if (items.length) {
    out.push(['item', items.length, _tip(items.map(
      (r) => `${_text(r.name) || 'unknown item'}: ` +
        `${_list(r.fields).map((f) => field(_obj(f))).join(', ') || 'stats'}`))]);
  }
  return out.map(([kind, n, tip]) =>
    `<span class="pi-chip pi-${kind}" title="${_esc(tip)}">` +
    `${n} ${_esc(kind)}</span>`).join('');
}

// S144-U-399: words a screen reader speaks in place of a painted mark,
// never painted (.pi-sr is a 1px clipped absolute box).
function _sr(text) {
  return `<span class="pi-sr">${_esc(text)}</span>`;
}

// A painted "-" sentinel, aria-hidden, spoken "not available".
function _dash() {
  return `<span aria-hidden="true">-</span>${_sr('not available')}`;
}

function _plural(n, word) {
  return `${n} ${word}${n === 1 ? '' : 's'}`;
}

// S144-U-402: the play share in words, the same words the champion cell's
// title= tooltip shows ("4% of your games this mode"); null when absent or
// not a finite number (then the run leaves it out). S144-U-422: "" and
// true are not a share (Number() read them 0 and 1), and a share is a
// percent, so one outside 0..100 is left out too.
function _shareWords(c) {
  const n = _finite(c.play_share);
  return (n !== null && n >= 0 && n <= 100)
    ? `${n}% of your games this mode` : null;
}

// The row as ONE spoken run: "Jinx, 81 games, 4% of your games this mode,
// 65% win rate, 1 stat change, 2 item changes" / "Tristana, 61 games, 3% of
// your games this mode, 71% win rate, no changes". One run,
// because Chromium pads an absolute box with spaces, so words split over
// painted and hidden spans read "65% , win rate".
function _rowWords(c, wrShown) {
  const sections = [
    ['stat', c.champion_changes], ['ability', c.ability_changes],
    ['build', c.build_changes], ['item', c.item_changes],
  ].map(([kind, rows]) => [kind, _list(rows)])
    .filter(([, rows]) => rows.length)
    .map(([kind, rows]) => _plural(rows.length, `${kind} change`));
  const share = _shareWords(c);
  const games = _count(c.games);
  return [
    _who(c) || 'unknown champion',
    games !== null ? _plural(games, 'game') : 'games not available',
    ...(share ? [share] : []),
    wrShown != null ? `${wrShown} win rate` : 'win rate not available',
    sections.length ? sections.join(', ') : 'no changes',
  ].join(', ');
}

// S144-U-402: a spoken change value. The painted tooltip's "-" for an
// absent value is "none"; a list of numbers (per-rank values) is said as
// its values joined by "/"; any other list (a build order) is a counted
// "2 items" with the right plural.
function _sayVal(v) {
  if (v == null) return 'none';
  if (Array.isArray(v)) {
    if (v.length && v.every((x) => typeof x === 'number' && isFinite(x))) {
      return v.join('/');
    }
    return _plural(v.length, 'item');
  }
  if (typeof v === 'number') return isFinite(v) ? String(v) : 'not available';
  if (typeof v === 'string' || typeof v === 'boolean') return String(v);
  return 'not available';
}

// A diff field key in words: "stats.attackdamage" -> "stats attackdamage",
// "base_damage" -> "base damage" (a screen reader says "." as "dot"). A key
// that is not text or a number is "value", never "[object Object]".
function _sayField(f) {
  const t = (typeof f === 'string' || typeof f === 'number') ? String(f) : '';
  return t.replace(/[._]+/g, ' ').trim() || 'value';
}

// S144-U-402: the per-section change detail the chips carry in title= only,
// as spoken lines: "stat: stats attackdamage from 59 to 57", "ability: Q
// cooldown from 0.9 to 0.8", "build: balanced from 2 items to 2 items",
// "item: Blade of the Ruined King, gold total changed". Capped like the
// tooltip, _MAX_TIP lines per section, then "and 3 more stat changes".
function _detailLines(c) {
  const sections = [
    ['stat', c.champion_changes,
      (r) => `${_sayField(r.field)} from ${_sayVal(r.old)} to ${_sayVal(r.new)}`],
    ['ability', c.ability_changes,
      (r) => `${_text(r.key) ? `${r.key} ` : ''}${_sayField(r.field)} ` +
        `from ${_sayVal(r.old)} to ${_sayVal(r.new)}`],
    ['build', c.build_changes,
      (r) => `${_sayField(r.archetype)} from ${_sayVal(r.old)} to ${_sayVal(r.new)}`],
    ['item', c.item_changes,
      (r) => `${_text(r.name) || 'unknown item'}, ` +
        `${_list(r.fields).map((f) => _sayField(_obj(f).field)).join(', ') || 'stats'} changed`],
  ];
  const out = [];
  sections.forEach(([kind, rows, say]) => {
    if (!Array.isArray(rows) || !rows.length) return;
    rows.slice(0, _MAX_TIP).forEach((r) => out.push(`${kind}: ${say(_obj(r))}`));
    if (rows.length > _MAX_TIP) {
      out.push(`and ${_plural(rows.length - _MAX_TIP, `more ${kind} change`)}`);
    }
  });
  return out;
}

// The detail as a visually hidden list nested in the row's listitem, named
// "What changed for Jinx"; empty string for a champion with no changes.
function _detailList(c) {
  const lines = _detailLines(c);
  if (!lines.length) return '';
  const who = _who(c) || 'unknown champion';
  return `<ul class="pi-sr pi-detail" role="list" ` +
    `aria-label="${_esc(`What changed for ${who}`)}">` +
    lines.map((l) => `<li>${_esc(l)}</li>`).join('') + '</ul>';
}

function _champRow(c) {
  const chips = _chips(c);
  const cell = chips || '<span class="pi-none">-</span>';
  // S144-U-422: a junk win rate is the dim "-" (was "NaN%", or "1%" for
  // true); a junk games count paints "-" (was "0g" / "-3g" / a wrapped
  // int); the tooltip shows the share only when the run can say it.
  const w = _winrate(c.winrate);
  const wrShown = w !== null ? `${w.toFixed(0)}%` : null;
  const wr = wrShown != null ? wrShown : '-';
  const shareWords = _shareWords(c);
  const share = shareWords ? ` title="${_esc(shareWords)}"` : '';
  const games = _count(c.games);
  // The painted cells (name + "81g" | "65%" | chips or the "-" sentinel)
  // stay drawn but aria-hidden; the hidden run above speaks them, and the
  // hidden detail list (S144-U-402) speaks what the chip tooltips hold.
  return (
    `<div class="pi-row" role="listitem">` +
      _sr(_rowWords(c, wrShown)) +
      _detailList(c) +
      `<div class="pi-champ" aria-hidden="true"${share}>` +
        `${_esc(_who(c) || '-')}` +
        `<span class="pi-games">${games !== null ? `${games}g` : '-'}</span></div>` +
      `<div class="pi-wr ${_wrClass(c.winrate)}" aria-hidden="true">${wr}</div>` +
      `<div class="pi-chips" aria-hidden="true">${cell}</div>` +
    `</div>`
  );
}

function _head(payload) {
  const toP = _patch(payload.new_patch);
  const fromP = _patch(payload.old_patch);
  const to = toP ? _esc(toP) : _dash();
  const from = fromP ? _esc(fromP) : _dash();
  return `<div class="session-card-head">PATCH ${to}` +
    `<span class="pi-from">from ${from}</span></div>`;
}

function patchImpactHtml(payload) {
  if (!payload || payload.ok === false) {
    return '<div class="session-card-head">PATCH</div>' +
      '<div class="pi-empty">Patch impact unavailable.</div>';
  }
  // S144-U-422: a null or non-object row carries nothing to paint and is
  // skipped (it used to throw, and the card read "unavailable"); a
  // champions value that is not a list is the empty state.
  const champs = _list(payload.champions).filter(_isRow);
  if (!champs.length) {
    const reason = _whyEmpty(payload);
    if (reason) {
      return _head(payload) +
        `<div class="pi-empty">Nothing to compare yet (${_esc(reason)})</div>`;
    }
    return _head(payload) +
      '<div class="pi-empty">No played champion has enough games yet - ' +
      `<span aria-hidden="true">"-"</span>${_sr('not available')} ` +
      'until the corpus clears.</div>';
  }
  const shown = champs.slice(0, _MAX_ROWS);
  const rows = shown.map(_champRow).join('');
  const more = champs.length > shown.length
    ? `<div class="pi-more">+ ${_plural(champs.length - shown.length,
      'more champion')} not shown</div>` : '';
  // S144-U-422: an unreadable count or mode is left out of the caption
  // instead of painted "0", wrapped (1e10 read 1410065408) or written as
  // markup / object text; a count of one is singular.
  const n = _count(payload.n_matches);
  const mode = _text(payload.mode);
  const corpus = [n !== null ? String(n) : null, mode ? _esc(mode) : null,
    n === 1 ? 'match' : 'matches'].filter(Boolean).join(' ');
  const ci = _count(payload.changed_items);
  const changed = ci !== null
    ? `${_plural(ci, 'item')} changed patch-wide; only the ones in your ` +
      'build orders count here.'
    : 'Patch-wide item changes count here only when they are in your ' +
      'build orders.';
  return (
    _head(payload) +
    `<div class="pi-rows" role="list" aria-label="Changes for your champions">` +
    `${rows}</div>${more}` +
    // S144-U-402: the painted "x" is said "crossed with", not the letter.
    `<div class="pi-caption">Snapshot diff <span aria-hidden="true">x</span>` +
    `${_sr('crossed with')} your own ${corpus}. ${changed} ` +
    `Descriptive - it says what moved, not ` +
    `whether the champion got better.</div>`
  );
}

// S144-U-422: the repaint key is what the card paints and speaks, so a
// refetch that changes only a win rate, a name, a play share, the mode, a
// count or a change line repaints instead of leaving the stale value on
// screen (the old key read only champion_id, games and change_count; the
// card paints change_count nowhere, the change lists themselves are keyed).
function _signature(payload) {
  return patchImpactHtml(payload);
}

// S144-U-634: the fetch runs through the shared guarded GET
// (web/js/lib/guarded_fetch.js). Before, a module-wide in-flight flag was
// cleared only when the request answered, and main.js renders this card
// only when the Session view is activated: a request that never answered
// kept the card hidden for the page life (every later visit returned at the
// flag), and a failed answer painted the degraded line and asked nobody to
// render again, so it stayed until the operator left the view and came
// back. Now a request settles as failed after 15 s (the degraded line
// paints), the card is held off 15 s, then asks again on its own, at most
// 3 times in a row.
// True-audit: only ok: true is an answer (S144-T-3039); one stamped in the
// future, the wall clock having stepped back, is stale (S144-T-3040); a good
// card outlives a failed refresh (S144-T-3041) and an answer that only states
// why it is empty, which is asked again on the next visit (S144-T-3042).
export function renderPatchImpact() {
  const mount = document.getElementById(_MOUNT);
  if (!mount) return;
  const age = Date.now() - _ts;
  if (_cache && age >= 0 && age < _TTL_MS) { _paint(mount, _cache); return; }
  _GUARD.get('live', '/api/patch-impact',
    (data) => data.ok === true,
    (data) => {
      if (!_whyEmpty(data)) {
        _cache = data; _ts = Date.now();
      } else if (_cache) {
        return;
      }
      // A painter error degrades the card, as the old fetch catch did.
      try { _paint(mount, data); } catch (_e) { _degraded(mount); }
    },
    renderPatchImpact,
    () => { if (!_cache) _degraded(mount); });
}

function _paint(mount, data) {
  const sig = _signature(data);
  if (sig === _sig) return;
  _sig = sig;
  mount.hidden = false;
  mount.innerHTML = patchImpactHtml(data);
}

function _degraded(mount) {
  _sig = '';
  mount.hidden = false;
  mount.innerHTML = '<div class="session-card-head">PATCH</div>' +
    '<div class="pi-empty">Patch impact unavailable.</div>';
}

export function _resetPatchImpact() {
  _cache = null; _ts = 0; _sig = '';
  _GUARD.reset();
}

export const __test = {
  _fmtVal, _wrClass, _tip, _chips, _champRow, _head, patchImpactHtml,
  _signature, _MAX_ROWS, _MAX_TIP, _esc, _rowWords, _shareWords, _sayVal,
  _sayField, _detailLines, _detailList,
};
