// Augment recommendation panel (CLAUDE #88 foregrounding, 2026-05-18).
//
// Foregrounds the data-driven Arena/Mayhem augment ranking that the
// backend (core/augment_recommender.py + augment_external_source.py,
// wired through coaches/arena_coach.py:_augment_recommendation) already
// ships. Until now the only surface was the #augments-pill `title`
// hover tooltip - useless mid-game on a glance-only secondary monitor.
// This renders the ranking as a prominent, always-visible block inside
// the in-game ITEM BUILD panel, mirroring the #ib-ds-block show/hide
// pattern (a self-contained toggled build-section - no reflow of the
// other info panels, which is why augments were moved off item-build
// to the header pill in the first place; the *recommendation* is a
// distinct, augment-select-scoped signal, not the owned-glance).
//
// Reads the coach payload `p` fields the arena coach stamps (and, since
// RM-860, the ARAM coach in a Mayhem game - KIWI routes to the ARAM coach):
//   p.aug_reco          [{id,name,rarity,score,conf,n_own,ext_wr,own_wr,syn}]
//   p.aug_reco_top      name of the #1 pick
//   p.aug_reco_conf     blend weight = how much own-history is trusted
//   p.aug_reco_mode     "mayhem" | "arena"
//   p.aug_reco_stage    Mayhem stage (1-5) or null
//   p.aug_reco_n_matches own augment-bearing games scanned
//   p.aug_reco_external  whether the external Mayhem prior was used
//   p.augment_select    true while the in-game augment panel is open
//
// Presence of a non-empty p.aug_reco IS the mode gate - the recommender
// only emits it for Arena/Mayhem, so no separate state.mode check is
// needed (keeps this module decoupled from the mode authority).
//
// The competitive "why" (opportunity #1/#4): every row shows own WR vs
// the external Mayhem prior + synergy with already-picked augments + the
// sample size behind it - the causal explanation Overlay App Z6/Aggregator B/Overlay App E
// structurally cannot give for Arena augments (a niche they all skip).

import { el } from '../lib/helpers.js';

const AR = {
  block: el("ib-aug-reco-block"),
  top:   el("ib-aug-reco-top"),
  list:  el("ib-aug-reco-list"),
  meta:  el("ib-aug-reco-meta"),
};

let _lastSig = "";

// HTML-escape augment names + rarity before innerHTML interpolation. The
// names come from core/augment_external_source.py (external Mayhem prior)
// + the arena coach payload, not a fixed enum, so escape defensively at
// this boundary (covers both element content and the title attribute).
function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function _hide() {
  if (!AR.block) return;
  if (!AR.block.hidden) AR.block.hidden = true;
  AR.block.classList.remove("is-active");
  _lastSig = "";
}

// Rarity -> the CSS pip class in augment_reco.css. The coaches pass the
// augment meta table's rarity through as-is (core/augment_recommender.py
// AugmentScore.rarity <- core/augment_external_source.py
// AugmentMetaTable.rarity), and that table carries the raw CommunityDragon
// cherry-augments token. Every token in the tracked snapshots is kSilver /
// kGold / kPrismatic / kEventChoice / kBronze (kBronze only in the
// 16.10.1-stamped copies a degraded meta load can still serve). Lower-cased
// raw, they matched no rule and every real pip fell back to grey (RM-860 UI
// audit). Plain tokens (the snapshot fixtures) map too. kEventChoice is not
// a power tier (augment slot / anvil / "Abstain From ..." event cards), so
// it gets its own "event" class rather than a tier colour it does not have.
// The tier is also written as a word beside the name (_RARITY_WORD, RM-2190),
// so it does not rest on the pip's colour alone.
// A null rarity (id missing from the meta table) renders no pip. An unknown
// future token keeps the neutral grey pip: the bare .ar-rar rule with NO
// extra class, so a payload token can never land as class names of its own
// ("is-top hidden" used to become two classes; S144-T-1873). Tests pin every
// emitted token.
const _RARITY_CLASS = {
  ksilver: "silver", silver: "silver",
  kgold: "gold", gold: "gold",
  kprismatic: "prismatic", prismatic: "prismatic",
  kbronze: "bronze", bronze: "bronze",
  keventchoice: "event", eventchoice: "event", event: "event",
};

// Tier class -> the word shown in the name cell. Each starts with a different
// letter: in a narrow pane the word shrinks to its initial (augment_reco.css
// .ar-rar-word). An unknown token has no word, so no tier is claimed for it.
const _RARITY_WORD = {
  silver: "Silver", gold: "Gold", prismatic: "Prismatic", bronze: "Bronze",
  event: "Event",
};

// null / "" -> no pip; an unknown token -> "" (the neutral pip); a known
// token -> its tier class.
function _rarityClass(v) {
  if (v == null || v === "") return null;
  const k = typeof v === "string" ? v.toLowerCase() : "";
  return Object.hasOwn(_RARITY_CLASS, k) ? _RARITY_CLASS[k] : "";
}

// Payload numbers arrive over the WebSocket, so only a real finite number
// counts: a bool, a numeric string, an object or NaN / Infinity is junk
// (S144-T-1870), never coerced into "100%", "NaN%" or "[object Object]".
function _num(v) {
  return (typeof v === "number" && Number.isFinite(v)) ? v : null;
}

// A rate on the 0..1 scale (win-rate, confidence); anything outside is junk.
function _rate(v) {
  const n = _num(v);
  return (n != null && n >= 0 && n <= 1) ? n : null;
}

// A non-negative whole count (sample size, matches scanned, stage).
function _count(v) {
  const n = _num(v);
  return (n != null && n >= 0 && Number.isInteger(n)) ? n : null;
}

function _pct(v) {
  const n = _rate(v);
  return n == null ? "-" : `${Math.round(n * 100)}%`;
}

// Synergy is a shrunk (pair_wr - own_wr) delta on the win-rate scale -
// small, signed, and 0 until something has been picked this game. Render
// as signed percentage points; blank when neutral so the column doesn't
// add noise on the first pick. A delta that rounds to 0.0 is neutral too:
// it used to print "+0.0" / "-0.0" in a signed colour (S144-T-1871).
function _syn(v) {
  const n = _num(v);
  if (n == null) return "";
  const pp = (n * 100).toFixed(1);
  if (Number(pp) === 0) return "";
  return n > 0 ? `+${pp}` : `${pp}`;
}

// The blended score at one precision for every row (RM-2190): the coaches send
// up to four decimals, so 0.6234 used to sit above 0.5. Three match the
// precision of the win-rates behind it. A value that rounds to zero loses its
// minus sign. This string is what the repaint signature carries.
function _score(v) {
  const n = _num(v);
  if (n == null) return "-";
  const s = n.toFixed(3);
  return Number(s) === 0 ? "0.000" : s;
}

function _str(v) {
  return (typeof v === "string" && v.trim()) ? v.trim() : "";
}

// Display name: the payload name, else the id, else "?" - never a coerced
// object or array (S144-T-1872).
function _name(r) {
  const s = _str(r.name);
  if (s) return s;
  if (_num(r.id) != null) return String(r.id);
  return _str(r.id) || "?";
}

// One payload row -> the plain values its line renders. Anything that is
// not a plain object is not a row (S144-T-1868): a null in the list used to
// throw out of the signature map and abort the rest of main.js's state tick.
function _row(r) {
  if (!r || typeof r !== "object" || Array.isArray(r)) return null;
  const syn = _syn(r.syn);
  return {
    name: _name(r),
    rar: _rarityClass(r.rarity),
    score: _score(r.score),
    nOwn: _count(r.n_own),
    own: _pct(r.own_wr),
    ext: _pct(r.ext_wr),
    syn,
    synPos: syn !== "" && r.syn > 0,
  };
}

// s189-S4: a row whose own sample is below this many games is marked "low
// sample" in text. The recommender shrinks own history by n/(n+K) with
// K = core/smoothed_rates.py DEFAULT_K = 5, so below 5 games the external
// prior outweighs the player's own record and the own win-rate is mostly
// noise. An unknown count (junk n_own) is shown as "n=?" and not claimed
// either way.
export const LOW_SAMPLE_N = 5;

// One row of the ARIA table in web/index.html (#ib-aug-reco-block): role=row
// with one role=cell per .ar-head column header, in the same order (rank,
// augment, score, you / prior, games, synergy). The column meanings live in
// the visible header row, not in hover-only title tooltips (s189-S4).
function _rowHtml(v, i) {
  const rk = i + 1;
  const name = _esc(v.name);
  const pip = v.rar == null ? "" : `<i class="ar-rar${v.rar ? ` ${_esc(v.rar)}` : ""}"></i>`;
  const word = v.rar ? `<span class="ar-rar-word">${_esc(_RARITY_WORD[v.rar])}</span>` : "";
  const low = v.nOwn != null && v.nOwn < LOW_SAMPLE_N;
  const synCell = v.syn
    ? `<span class="ar-syn ${v.synPos ? "pos" : "neg"}" role="cell">${_esc(v.syn)}</span>`
    : `<span class="ar-syn" role="cell"></span>`;
  // The low-sample marker is a word, so it does not rely on colour; the
  // hidden " sample" completes it for a screen reader ("low sample").
  const lowTag = low
    ? `<span class="ar-low">low<span class="ar-vh"> sample</span></span>`
    : "";
  return (
    `<div class="ar-row${rk === 1 ? " is-top" : ""}${low ? " is-low" : ""}" role="row">` +
      `<span class="ar-rank" role="cell">${rk}</span>` +
      // The title stays only so a name cut by the ellipsis can be read in full.
      `<span class="ar-name" role="cell" title="${name}">` + pip + `<span class="ar-name-txt">${name}</span>` + word + `</span>` +
      // Every interpolated value came off the WebSocket payload, so it is
      // escaped even though only finite numbers survive _row (CodeQL js/xss).
      `<span class="ar-score" role="cell">${_esc(v.score)}</span>` +
      `<span class="ar-wr" role="cell">` +
        `${v.own}<span class="ar-sep">/</span>${v.ext}</span>` +
      `<span class="ar-n" role="cell"><span class="ar-n-val">n=${_esc(v.nOwn == null ? "?" : v.nOwn)}</span>${lowTag}</span>` +
      synCell +
    `</div>`
  );
}

// Meta-line separator: a middle dot written as an escape, so this source
// stays 7-bit ASCII (S144-T-1874); the rendered text is unchanged.
const _SEP = " \u00b7 ";

export function renderAugmentReco(p) {
  if (!AR.block) return;
  const raw = (p && Array.isArray(p.aug_reco)) ? p.aug_reco : [];
  const shown = raw.map(_row).filter(Boolean).slice(0, 5);
  if (!shown.length) { _hide(); return; }

  const active   = p.augment_select === true;
  const topName  = _str(p.aug_reco_top) || shown[0].name;
  const confN    = _rate(p.aug_reco_conf);
  const conf     = confN == null ? "-" : `${Math.round(confN * 100)}%`;
  const mode     = _str(p.aug_reco_mode) || "?";
  const stage    = _count(p.aug_reco_stage) || null;
  const nMatches = _count(p.aug_reco_n_matches);
  const ext      = p.aug_reco_external === true;

  // Idempotency - the block lives on the 2s state cadence; without a
  // signature guard the rows would tear down + rebuild every tick (the
  // dashboard-render-idempotency rule). The signature covers EVERY value the
  // block renders: it once carried only id / score / syn per row, so a new
  // win-rate, sample size, rarity or row name kept the stale row on screen
  // (S144-T-1869).
  const sig = JSON.stringify([active, topName, conf, mode, stage, nMatches, ext, shown]);
  if (sig === _lastSig && !AR.block.hidden) {
    AR.block.classList.toggle("is-active", active);
    return;
  }
  _lastSig = sig;

  // Top pick - the headline. "PICK NOW" only while the augment panel is
  // genuinely open; otherwise it's the standing recommendation. A junk
  // confidence reads "conf -", never "conf NaN%" or "conf 350%".
  if (AR.top) {
    AR.top.innerHTML =
      `<span class="ar-top-cue">${active ? "PICK NOW" : "TOP PICK"}</span>` +
      `<span class="ar-top-name">${_esc(topName)}</span>` +
      `<span class="ar-top-conf" title="Confidence = blend weight: how much your own history is trusted vs the external Mayhem prior. Low early by design.">conf ${conf}</span>`;
  }

  // Ranked rows - rank, name, score, own/ext WR, sample size, synergy. The
  // low-sample flag derives from nOwn, which `shown` (and so the sig) holds.
  if (AR.list) AR.list.innerHTML = shown.map(_rowHtml).join("");

  // A junk stage or match count is dropped rather than printed as
  // "stage [object Object]" or "-2 own games" (S144-T-1870).
  if (AR.meta) {
    const parts = [mode];
    if (stage) parts.push(`stage ${stage}`);
    if (nMatches != null) parts.push(`${nMatches} own game${nMatches === 1 ? "" : "s"}`);
    parts.push(ext ? "external prior" : "own-only");
    AR.meta.textContent = parts.join(_SEP);
  }

  AR.block.classList.toggle("is-active", active);
  AR.block.hidden = false;
}

// Test/diagnostic helper - reset the dedup signature so the next render
// writes to the DOM unconditionally.
export function _resetAugmentRecoSig() { _lastSig = ""; }
