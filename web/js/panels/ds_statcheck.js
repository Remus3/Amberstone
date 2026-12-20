// ds_statcheck.js - statcheck stat-sandbox panel (competitor lift #5).
//
// Self-contained DS card: a "stat sandbox" for the LOCKED champion.
// The operator edits the TARGET (enemy) stats - armor / MR / HP / bonus HP - and
// the panel shows the resolved CHAMPION stat block (AD / AP / attack speed / crit
// / HP / armor / MR) plus the engine DPS number against that what-if target.
// Reads the /api/ds-statcheck route (which wraps the in-process compute_dps call).
//
// v1 honest contract: the champion-side stats are DISPLAYED read-only (they are
// the resolved stat block from the build, not editable).  The sandbox knobs are
// the TARGET (enemy) stats only.
//
// Mount contract (orchestrator-owned): active_match.js (_amRenderDsCluster,
// the Builds/DS surface since QA 2026-07-03 B20/B22) calls
// renderDsStatcheck(blockEl, cs) on every cluster render with a synthetic
// champ-select context cs ({my_champion, queue_id}; queue 420 / 450 / 1750
// for SR / ARAM / Arena).  We gate on cs.my_champion (the LOCKED champion's
// positive integer id) and stay hidden until a champ is locked.  The numeric
// id is resolved to the champion NAME via resolveChampNames before the fetch
// (the route's champion= param is the DDragon name/slug string).
//
// True-audit S144-T-930 (each pinned in ds_statcheck.test.mjs):
// - the queue map is the shared ../lib/ds_queue_mode.js table (S144-U-682;
//   it was a copy of the ds_knobs / ds_relscore one), so the live Arena queue
//   1750 and ARAM Mayhem 2400 / 920 reach the engine as ARENA / ARAM, not SR;
// - a reply for a superseded request (champion or knobs changed, card
//   cleared) never paints; a hung fetch is aborted after _FETCH_TIMEOUT_MS; a
//   failed one backs off for _FAIL_BACKOFF_MS instead of re-fetching on every
//   cluster render; the reply cache is bounded at _CACHE_MAX entries;
// - only finite numbers render as figures and only a string phase renders
//   (escaped); everything else reads "-" or is skipped;
// - a knob value is a finite number >= 0 or nothing; the champion id is a
//   positive integer or the card stays hidden;
// - the repaint signature is the exact markup, held per readout mount, so a
//   changed field always repaints and a rebuilt card repaints.
//
// S144-T-2987 (pinned in ds_statcheck_answer.test.mjs): a JSON object that is
// not an answer (_isAnswer) is a failure, a failed refresh keeps the last good
// readout, a stamp after now is not trusted (_within), and a champion swap
// drops the previous champion's figures at once.
//
// ESM, ASCII only.  No DOM writes outside renderDsStatcheck.

import { resolveChampNames } from "./cc_conditional_pressure.js";
import { escHtml, releaseBody } from "../lib/helpers.js";
import { dsModeForQueue } from "../lib/ds_queue_mode.js";

// queue_id -> DS mode: dsModeForQueue, the one table every DS card reads
// (S144-U-682; anything else, ARURF 900 and URF 1900 on the Rift included,
// is SR).

const _CACHE_TTL_MS = 300000;
const _FAIL_BACKOFF_MS = 30000;
const _FETCH_TIMEOUT_MS = 8000;
const _CACHE_MAX = 64;
const _KNOB_MAX = 100000;
const _KNOB_KEYS = ["target_armor", "target_mr", "target_hp", "target_bonus_hp"];
const _EMPTY_HTML = '<div class="dss-empty">No stat readout available.</div>';
const _MISS_ERRORS = ["unknown champion", "unknown item"];

let _CACHE = new Map();     // key -> {j, ts}, insertion-ordered for eviction
let _FAIL = new Map();      // key -> ts of the last failure
let _INFLIGHT = new Map();  // key -> promise
let _KNOBS = new Map();     // champId -> {knob: value string}
let _WANT = new WeakMap();  // blockEl -> signature of its latest request
let _PAINTED = new WeakMap(); // readout mount -> markup it holds

// Stat block rows: [response-key, display-label, formatter]
const _STAT_ROWS = [
  ["ad", "Attack Damage", "n1"],
  ["attack_speed", "Attack Speed", "n3"],
  ["crit_chance", "Crit Chance", "pct"],
  ["ap", "Ability Power", "n1"],
  ["hp", "Health", "n0"],
  ["armor", "Armor", "n1"],
  ["mr", "Magic Resist", "n1"],
  ["avg_attack_dmg", "Avg Hit (mit.)", "n1"],
  ["raw_attack_dps", "Raw Atk DPS", "n1"],
  ["per_attack_on_hit_damage", "On-Hit / AA", "n1"],
];

// A reply figure: a finite JSON number, else null (a bool, string, list or
// object never reads as 1.0 / 0.0 / NaN).
function _num(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

// The locked champion: a positive integer (or its digit string), else null.
function _champId(v) {
  let n = NaN;
  if (typeof v === "number") n = v;
  else if (typeof v === "string" && /^\d+$/.test(v.trim())) n = Number(v.trim());
  return Number.isInteger(n) && n > 0 ? n : null;
}

// A knob value: a finite number in [0, _KNOB_MAX] as its canonical string,
// else "" (absent - the route then uses its auto / zero default).
function _knobValue(raw) {
  if (typeof raw !== "string" && typeof raw !== "number") return "";
  const s = String(raw).trim();
  if (!s) return "";
  const n = Number(s);
  if (!Number.isFinite(n) || n < 0 || n > _KNOB_MAX) return "";
  return String(n);
}

function _fmt(kind, v) {
  const n = _num(v);
  if (n == null) return "-";
  if (kind === "pct") return (n * 100).toFixed(0) + "%";
  if (kind === "n3") return n.toFixed(3);
  if (kind === "n2") return n.toFixed(2);
  if (kind === "n0") return n.toFixed(0);
  return n.toFixed(1);
}

function _isObj(v) {
  return v != null && typeof v === "object" && !Array.isArray(v);
}

function getDsStatcheckCacheCount() {
  return _CACHE.size;
}

function _resetDsStatcheck() {
  _CACHE = new Map();
  _FAIL = new Map();
  _INFLIGHT = new Map();
  _KNOBS = new Map();
  _WANT = new WeakMap();
  _PAINTED = new WeakMap();
}

let _schedule = null;
function setDsStatcheckScheduler(fn) {
  _schedule = typeof fn === "function" ? fn : null;
}

// RM-196: the handler reads the champion from the strip's own data-champ at
// FIRE time, never from a closure - the strip is rebuilt (and re-stamped)
// whenever the locked champion changes, see renderDsStatcheck.
function _wireStrip(blockEl) {
  const strip = blockEl.querySelector(".dss-strip");
  if (!strip || strip.dataset.wired === "1") return;
  strip.dataset.wired = "1";
  const inputs = strip.querySelectorAll("input[data-knob]");
  let _t = null;
  const onEdit = () => {
    if (_t) clearTimeout(_t);
    _t = setTimeout(() => {
      const champId = _champId(strip.dataset.champ);
      if (!champId) return;
      const k = {};
      inputs.forEach((inp) => {
        const key = inp.dataset.knob;
        const val = _knobValue(inp.value);
        if (_KNOB_KEYS.includes(key) && val !== "") k[key] = val;
      });
      _KNOBS.set(champId, k);
      // An edit is a deliberate retry: drop this champion's cached replies
      // and failure backoffs so the next render re-fetches.
      const prefix = champId + ":";
      for (const m of [_CACHE, _FAIL]) {
        for (const key of Array.from(m.keys())) {
          if (key.startsWith(prefix)) m.delete(key);
        }
      }
      if (typeof _schedule === "function") _schedule();
    }, 280);
  };
  inputs.forEach((inp) => {
    inp.addEventListener("input", onEdit);
    inp.addEventListener("change", onEdit);
  });
}

// Knob values are re-normalised here (finite, >= 0) and escaped, so no
// value can carry markup into the attribute.
function _knobAttr(knobs, key) {
  return escHtml(_knobValue(knobs && knobs[key]));
}

function _stripHtml(knobs) {
  return (
    '<div class="dss-strip" data-wired="0">' +
    '<label class="dss-knob"><span>Enemy Armor</span>' +
    '<input type="number" min="0" step="5" data-knob="target_armor" value="' +
    _knobAttr(knobs, "target_armor") +
    '" placeholder="auto"></label>' +
    '<label class="dss-knob"><span>Enemy MR</span>' +
    '<input type="number" min="0" step="5" data-knob="target_mr" value="' +
    _knobAttr(knobs, "target_mr") +
    '" placeholder="auto"></label>' +
    '<label class="dss-knob"><span>Enemy HP</span>' +
    '<input type="number" min="0" step="50" data-knob="target_hp" value="' +
    _knobAttr(knobs, "target_hp") +
    '" placeholder="0"></label>' +
    '<label class="dss-knob"><span>Bonus HP</span>' +
    '<input type="number" min="0" step="50" data-knob="target_bonus_hp" value="' +
    _knobAttr(knobs, "target_bonus_hp") +
    '" placeholder="0"></label>' +
    "</div>"
  );
}

function _readoutHtml(j) {
  const out = [];
  const dps = _num(j && j.dps);
  out.push('<div class="dss-dps"><span class="dss-dps-label">DPS</span>');
  out.push('<span class="dss-dps-value">' + (dps == null ? "-" : dps.toFixed(1)) + "</span>");
  const phase = j && typeof j.phase === "string" ? j.phase.trim() : "";
  if (phase) {
    out.push('<span class="dss-phase">' + escHtml(phase) + "</span>");
  }
  out.push("</div>");
  const inputs = (j && j.inputs) || {};
  const armor = _num(inputs.target_armor);
  const mr = _num(inputs.target_mr);
  const aSrc = armor != null && inputs.armor_source === "auto" ? " (auto)" : "";
  const mSrc = mr != null && inputs.mr_source === "auto" ? " (auto)" : "";
  out.push('<div class="dss-target">vs Armor ');
  out.push((armor == null ? "-" : armor.toFixed(0)) + aSrc);
  out.push(" / MR " + (mr == null ? "-" : mr.toFixed(0)) + mSrc + "</div>");
  const stats = (j && j.stats) || {};
  out.push('<div class="dss-rows">');
  _STAT_ROWS.forEach(([key, label, kind]) => {
    if (_num(stats[key]) == null) return;
    out.push(
      '<div class="dss-row"><span class="dss-name">' +
        label +
        '</span><span class="dss-val">' +
        _fmt(kind, stats[key]) +
        "</span></div>",
    );
  });
  out.push("</div>");
  return out.join("");
}

function _bounded(m, key, value) {
  m.delete(key);
  m.set(key, value);
  while (m.size > _CACHE_MAX) m.delete(m.keys().next().value);
}

// Is a stamp less than ttl old? No stamp is not, and neither is one after
// now: the wall clock stepped back, and trusting it would hold the key until
// the clock caught up.
function _within(stamp, ttl) {
  const age = Date.now() - stamp;      // NaN when never stamped
  return age >= 0 && age < ttl;
}

// A body the route means (routes_ds_statcheck.py): ok:true with a DPS number
// or at least one stat the readout shows, or one of its two lookup misses.
// Any other 200 is a failure: cached, it would replace a good readout for
// _CACHE_TTL_MS.
function _isAnswer(j) {
  if (!_isObj(j)) return false;
  if (j.ok === false) return _MISS_ERRORS.includes(j.error);
  if (j.ok !== true) return false;
  const stats = _isObj(j.stats) ? j.stats : {};
  return _num(j.dps) != null || _STAT_ROWS.some(([key]) => _num(stats[key]) != null);
}

// The last answer held for a key, however old, else null.
function _held(key) {
  const hit = _CACHE.get(key);
  return hit ? hit.j : null;
}

// One reply per request key. Resolves the answer (_isAnswer). A failure
// (non-2xx, network error, junk body, timeout) is remembered for
// _FAIL_BACKOFF_MS and resolves the last answer held for the key, else null.
function _fetchStatcheck(champName, mode, knobs, champId) {
  const qs = new URLSearchParams();
  qs.set("champion", champName);
  qs.set("mode", mode);
  for (const k of _KNOB_KEYS) {
    const v = _knobValue(knobs && knobs[k]);
    if (v !== "") qs.set(k, v);
  }
  const url = "/api/ds-statcheck?" + qs.toString();
  const key = champId + ":" + url;
  const hit = _CACHE.get(key);
  if ((hit && _within(hit.ts, _CACHE_TTL_MS))
      || _within(_FAIL.get(key), _FAIL_BACKOFF_MS)) return Promise.resolve(_held(key));
  if (_INFLIGHT.has(key)) return _INFLIGHT.get(key);

  const ctl = typeof AbortController === "function" ? new AbortController() : null;
  let timer = null;
  const timeout = new Promise((resolve) => {
    timer = setTimeout(() => {
      if (ctl) ctl.abort();
      resolve(null);
    }, _FETCH_TIMEOUT_MS);
  });
  let request;
  try {
    const opts = { headers: { Accept: "application/json" } };
    if (ctl) opts.signal = ctl.signal;
    request = Promise.resolve(fetch(url, opts))
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)));
  } catch (_e) {
    request = Promise.resolve(null);
  }
  const p = Promise.race([request, timeout])
    .catch(() => null)
    .then((j) => {
      clearTimeout(timer);
      _INFLIGHT.delete(key);
      if (_isAnswer(j)) {
        _FAIL.delete(key);
        _bounded(_CACHE, key, { j, ts: Date.now() });
        return j;
      }
      _bounded(_FAIL, key, Date.now());
      return _held(key);
    });
  _INFLIGHT.set(key, p);
  return p;
}

function _hide(blockEl, clear) {
  blockEl.hidden = true;
  if (clear) blockEl.innerHTML = "";
  _WANT.delete(blockEl);
}

export function renderDsStatcheck(blockEl, cs) {
  if (!blockEl) return;
  const champId = _champId(cs && cs.my_champion);
  if (!champId) {
    _hide(blockEl, true);
    return;
  }
  const names = resolveChampNames([champId]);
  // resolveChampNames returns a POSITIONAL array of slugs (not an id-keyed
  // map), so the single locked-champ name is names[0].  Indexing by the
  // numeric champId left champName always "" -> the panel never rendered.
  const champName = names.length ? names[0] : "";
  if (!champName) {
    _hide(blockEl, false);
    return;
  }
  blockEl.hidden = false;
  const mode = dsModeForQueue(cs.queue_id);
  const knobs = _KNOBS.get(champId) || {};

  let host = blockEl.querySelector(".dss-host");
  if (!host) {
    blockEl.innerHTML =
      '<div class="dss-host"><div class="dss-title">Stat Sandbox</div>' +
      '<div class="dss-strip-mount"></div><div class="dss-readout-mount"></div></div>';
    host = blockEl.querySelector(".dss-host");
  }
  const stripMount = host.querySelector(".dss-strip-mount");
  // RM-196: re-render + re-wire on a CHAMPION CHANGE, not only on first
  // paint. The active-match mount only hides the block between games (it
  // never renders a falsy champion), so a truthy-to-truthy swap is the
  // normal path and the old once-per-mount gate kept the previous
  // champion's strip, values and handler.
  if (stripMount.dataset.rendered !== "1" ||
      stripMount.dataset.champ !== String(champId)) {
    stripMount.innerHTML = _stripHtml(knobs);
    stripMount.dataset.rendered = "1";
    stripMount.dataset.champ = String(champId);
    const strip = stripMount.querySelector(".dss-strip");
    if (strip) strip.dataset.champ = String(champId);
    _wireStrip(blockEl);
    // The old champion's figures must not sit under the new one's knobs while
    // the new reply is on its way (up to _FETCH_TIMEOUT_MS).
    const stale = host.querySelector(".dss-readout-mount");
    if (stale && _PAINTED.has(stale)) {
      stale.innerHTML = "";
      _PAINTED.delete(stale);
    }
  }

  const sig = champId + "|" + champName + "|" + mode + "|" + JSON.stringify(knobs);
  _WANT.set(blockEl, sig);
  _fetchStatcheck(champName, mode, knobs, champId).then((j) => {
    // Superseded (champion / knobs changed, or the card was cleared) - the
    // reply belongs to a request nobody is waiting for.
    if (_WANT.get(blockEl) !== sig) return;
    const readMount = host.querySelector(".dss-readout-mount");
    if (!readMount) return;
    const html = j && j.ok === true ? _readoutHtml(j) : _EMPTY_HTML;
    if (_PAINTED.get(readMount) === html) return;
    readMount.innerHTML = html;
    _PAINTED.set(readMount, html);
  });
}

export { getDsStatcheckCacheCount, _resetDsStatcheck, setDsStatcheckScheduler };

export const __test = {
  _modeFromQueue: dsModeForQueue,
  _stripHtml,
  _readoutHtml,
  _fmt,
  _num,
  _champId,
  _knobValue,
  _STAT_ROWS,
};
