// web/js/panels/stats_panel.js
//
// Overlay-only "You vs rank average" mini-panel (overlay item 8, rework). A
// vertical two-column compare beside the native HUD: the live game ("You") next
// to a SELECTED rank-tier's average for the current mode + game-time bracket
// ("Avg"). Unlike the pre-rework personal-history lens, the benchmark side is a
// mode-specific rank-tier ESTIMATE (e.g. "an average Gold SR game") for
// self-improvement - so the provenance badge (source()) is load-bearing:
// coaching must never read the estimate as ground truth.
//
// The rank tier is picked in DS Settings (web/js/panels/overlay_ds_controls.js),
// NOT in this panel - the old in-panel role picker is retired and the compare-
// role override moved there too. This panel READS the shared setting
// (rc-pgr-rank-tier via lib/overlay_settings.js) and repaints on change.
//
// Header  = the auto-derived game-time bracket label + the provenance/tier badge.
// Rows    = mode-specific. SR + ARAM: LVL / CS / KDA / KP. Arena: LVL / KDA
//           (no CS), gated to "no benchmark" (there is no Arena seed yet).
//           Brawl (URF / ARURF / One for All / Nexus Blitz): the SR rows,
//           also gated to "no benchmark" - the seed covers SR + ARAM only, and
//           an SR average beside a URF game is not a benchmark (S144-U-274).
//           You cell = live ground truth; Bench cell = the rank-tier average
//           from GET /api/rank-tier-bench. LVL has no bench producer (the seed
//           carries cs/kda/kp only), so its honest "-" is a reserved slot,
//           never a removed row (no reflow). KP is live on both sides since
//           2026-07-20 (dashboard/_liveclient.py emits kill_participation_pct
//           as a percent-suffixed string); it falls back to the same reserved
//           "-" when the producer omits the key (0 team kills).
//
// The scaffold is (re)built when the mode's row set changes; every tick updates
// the cell text IN PLACE (no innerHTML churn) so the panel never flickers.
// Benchmark fetches are cached per (tier, mode, bracket) with a TTL + inflight
// guard so a per-tick repaint never re-hits the route. A fetch error leaves the
// cells at "-" (degraded), never a raw error string (repo Error-Handling rule).
// S144-U-643: the fetch runs through lib/guarded_fetch.js, so a hung request
// settles as failed after 15 s, a failed key is held off for 15 s (a busy
// overlay no longer re-asks it on every tick), then the panel re-renders from
// its last live block on its own, at most 3 times in a row.

import { championTags } from "../lib/champion_tags.js";
import { createGuardedFetch } from "../lib/guarded_fetch.js";
import {
  readBenchmarkRankTier, readRoleOverride, PGR_RANK_KEY, RANK_TIER_EVENT,
} from "../lib/overlay_settings.js";

const _BENCH_URL = "/api/rank-tier-bench";
const _TTL_MS = 5 * 60 * 1000;

// Game-time brackets over the live clock (seconds), mirroring the backend
// core.rank_tier_bench / core.role_bracket_bench boundaries so "You" compares to
// same-length games: < 840s (14:00) = early, else mid. The old >= 35:00 long-game
// bucket is retired (overlay item 8 lock-step); 1500 stays the nominal mid label.
const _BRACKET_EARLY_MAX_S = 840;
const _BRACKET_MID_MAX_S = 1500;

// Mode-specific metric rows (keys) + labels. lvl/cs/kda/kp all have a live
// "You" value; cs/kda/kp have a rank-tier "Avg" value. lvl is You-only (no
// seed metric) and renders an honest "-" on the Avg side.
const _ROW_LABELS = { lvl: "LVL", cs: "CS", kda: "KDA", kp: "KP" };
// S144-U-742: the same metrics in words, for the visually hidden table a
// screen reader walks (the painted "LVL" / "CS" / "KP" read as letters).
const _ROW_SPOKEN = {
  lvl: "Level", cs: "Creep score", kda: "KDA ratio", kp: "Kill participation",
};
const _ROWS_BY_MODE = {
  SR: ["lvl", "cs", "kda", "kp"],
  ARAM: ["lvl", "cs", "kda", "kp"],
  ARENA: ["lvl", "kda"],
  BRAWL: ["lvl", "cs", "kda", "kp"],
};
// Bench modes the rank-tier seed does not cover (core/rank_tier_bench.py
// VALID_MODES is SR + ARAM): no route fetch, every Avg cell "-", the badge
// reads "no benchmark".
const _NO_SEED_MODES = { ARENA: 1, BRAWL: 1 };
// Metrics the seed can fill the benchmark column with (the route's stats keys).
const _BENCH_METRICS = { cs: 1, kda: 1, kp: 1 };
// Human tier labels for the provenance badge (mirrors the DS Settings options).
const _TIER_LABELS = {
  iron: "Iron", bronze: "Bronze", silver: "Silver", gold: "Gold",
  platinum: "Platinum", emerald: "Emerald", diamond: "Diamond",
  master: "Master", grandmaster: "Grandmaster", challenger: "Challenger",
};

// rc mode string (lowercase) -> rank-tier bench mode. Unknown/unset -> SR (the
// overlay is SR-centric). Arena and Brawl have no seed, so they paint "no
// benchmark" without asking the route. "brawl" is the rc mode every Brawl-routed
// queue reaches (dashboard/view_router_state.py IN_GAME_MODES); before
// S144-U-274 it fell to the SR default and a URF game was badged "Gold estimate".
const _MODE_MAP = {
  sr: "SR", classic: "SR", aram: "ARAM", arena: "ARENA", cherry: "ARENA", brawl: "BRAWL",
};

let _role = "mid";        // seeded from the detected lane/class; the DS Settings override wins
let _roleUserSet = false; // true once the operator sets the role override in DS Settings
let _bracket = "mid";
let _lastLc = null;       // the live block on screen, for a settings-change repaint (null when hidden)
let _lastMode = "";       // last rc mode string threaded in
let _syncWired = false;   // one-time storage / custom-event listener guard
const _cache = Object.create(null);     // "tier|mode|bracket" -> response JSON
const _ts = Object.create(null);
// S144-U-643: in-flight, timeout, back-off and self-retry per cache key.
const _guard = createGuardedFetch();

function _benchMode(mode) {
  return _MODE_MAP[String(mode || "").toLowerCase()] || "SR";
}

function _bracketFor(secs) {
  const s = Number(secs) || 0;
  if (s <= 0) return "mid";
  if (s < _BRACKET_EARLY_MAX_S) return "early";
  if (s < _BRACKET_MID_MAX_S) return "mid";
  return "mid";     // >= 25:00 folds into mid (the retired long-game bucket)
}

// Live Client position (the operator's assigned SR lane) -> compare-role key.
const _POS_ROLE = { TOP: "top", JUNGLE: "jungle", MIDDLE: "mid", BOTTOM: "bot", UTILITY: "support" };
// Champion primary class -> compare-role key. The ARAM / no-lane fallback: with
// no assigned position, lean on the champion's class so Kai'Sa / Aphelios
// (Marksman) compare against BOT, not a hardcoded MID (operator 2026-07-06).
// Fuzzy by nature (a Fighter/Tank could be top or jungle) - it is only the
// starting default; the DS Settings role override always wins.
const _CLASS_ROLE = { Marksman: "bot", Support: "support", Mage: "mid", Assassin: "mid", Tank: "top", Fighter: "top" };

// Best-effort detect of the operator's role for the default compare: the SR
// assigned lane first (Live Client position on the is_active player), else the
// champion's class in a laneless mode (ARAM). Returns null when neither resolves
// (the caller then keeps the current default). tagsLookup is injectable for tests;
// it defaults to the async-lazy championTags cache. Retained across the rework
// (the rank-tier seed is laneless today, but the override + detection carry
// forward for per-role data + inform other overlay consumers).
function _detectRole(lc, tagsLookup) {
  if (!lc || typeof lc !== "object") return null;
  const lookup = typeof tagsLookup === "function" ? tagsLookup : championTags;
  const players = Array.isArray(lc.players) ? lc.players : [];
  const me = players.find((p) => p && p.is_active);
  const pos = me && typeof me.position === "string" ? me.position.toUpperCase() : "";
  if (_POS_ROLE[pos]) return _POS_ROLE[pos];
  const champ = lc.champion;
  if (champ) {
    const entry = lookup(champ);
    const cls = entry && (entry.primary || (Array.isArray(entry.tags) ? entry.tags[0] : null));
    if (cls && _CLASS_ROLE[cls]) return _CLASS_ROLE[cls];
  }
  return null;
}

// lc.kda is the "k/d/a" string; the benchmark is the (k+a)/max(d,1) ratio, so the
// You cell computes that same ratio for a like-for-like compare. S144-T-3005:
// only three whole counts make a ratio; anything else is null (the honest "-"),
// not a 0 filled in for the part that did not read.
function _kdaRatio(kda) {
  const m = typeof kda === "string" ? /^\s*(\d+)\s*\/\s*(\d+)\s*\/\s*(\d+)\s*$/.exec(kda) : null;
  if (!m) return null;
  return (Number(m[1]) + Number(m[3])) / Math.max(Number(m[2]), 1);
}

// Live KP normalizer. The producer (dashboard/_liveclient.py) emits a STRING
// with a percent sign ("44%") while the benchmark side is a bare number in
// percent points (kp avg 58 from /api/rank-tier-bench), so strip the sign and
// hand _fmt a number for a like-for-like two-column compare. Returns null on
// an absent / empty / non-numeric value - _liveclient omits the key entirely
// at 0 team kills (KP is undefined there), and that honest "-" is correct.
function _kpPct(v) {
  if (v === null || v === undefined) return null;
  const s = String(v).trim().replace(/%$/, "").trim();
  if (!s) return null;
  const n = Number(s);
  return isFinite(n) ? n : null;
}

// S144-T-3005: only a number or a non-blank numeric string is a value. Number()
// alone reads true as 1 and "" / [] as 0, a figure nobody measured.
function _fmt(v) {
  if (typeof v !== "number" && !(typeof v === "string" && v.trim() !== "")) return "-";
  const n = Number(v);
  if (!isFinite(n)) return "-";
  return Number.isInteger(n) ? String(n) : n.toFixed(1);
}

// The KDA row is a RATIO, so both of its cells always carry one decimal: an
// integral ratio ((5 + 1) / 3 live, or a seed avg authored 2.0, which JSON
// parses to the integer 2) would otherwise print "2" beside a "2.5" (S144-U-530).
// LVL / CS / KP stay on _fmt: they are whole numbers on both sides.
function _fmtRatio(v) {
  return _fmt(v) === "-" ? "-" : Number(v).toFixed(1);
}

// S144-U-742: what a cell of the hidden table says for a painted value. The
// painted "-" is an empty You cell ("no data": KP at 0 team kills, a missing
// level) or an empty Avg cell ("no benchmark": LVL has no seed metric, or no
// tier / no seed / a miss); a KP value is a percent on both sides.
function _spokenCell(side, k, text) {
  if (text === "-") return side === "sp-you" ? "no data" : "no benchmark";
  return k === "kp" ? text + "%" : text;
}

// (Re)build the row scaffold for a mode's metric set. Guarded on the mode key so
// a per-tick repaint of the SAME mode never churns the DOM; a mode whose row set
// differs (Arena drops CS) rebuilds once.
//
// S144-U-742: the painted grid is aria-hidden; a visually hidden real <table>
// (.sp-sr) carries the same values to the accessibility tree - a caption
// naming the benchmark and bracket, a Stat / You / Rank average header row,
// and one row per metric headed by its name in words. _setCell and
// _paintBadge write both, so the two never drift.
function _ensureScaffold(mount, benchMode) {
  if (mount.dataset.built === "1" && mount.dataset.spMode === benchMode) return;
  const keys = _ROWS_BY_MODE[benchMode] || _ROWS_BY_MODE.SR;
  const rows = keys.map(
    (k) =>
      '<div class="sp-row" data-row="' + k + '" aria-hidden="true">' +
        '<span class="sp-metric">' + _ROW_LABELS[k] + "</span>" +
        '<span class="sp-you" data-c="' + k + '">-</span>' +
        '<span class="sp-bench-cell" data-c="' + k + '">-</span>' +
      "</div>"
  ).join("");
  const srRows = keys.map(
    (k) =>
      '<tr><th scope="row">' + _ROW_SPOKEN[k] + "</th>" +
        '<td data-sr="sp-you" data-c="' + k + '">' + _spokenCell("sp-you", k, "-") + "</td>" +
        '<td data-sr="sp-bench-cell" data-c="' + k + '">' +
          _spokenCell("sp-bench-cell", k, "-") + "</td>" +
      "</tr>"
  ).join("");
  mount.innerHTML =
    '<div class="sp-selrow" aria-hidden="true">' +
      '<span class="sp-bracket">-</span>' +
      '<span class="sp-src">-</span>' +
    "</div>" +
    '<div class="sp-colhead" aria-hidden="true">' +
      '<span class="sp-metric"></span>' +
      '<span class="sp-you">You</span>' +
      '<span class="sp-bench-cell">Avg</span>' +
    "</div>" +
    rows +
    '<div class="sp-sr"><table>' +
      "<caption>You vs rank average</caption>" +
      '<thead><tr><th scope="col">Stat</th><th scope="col">You</th>' +
        '<th scope="col">Rank average</th></tr></thead>' +
      "<tbody>" + srRows + "</tbody>" +
    "</table></div>";
  mount.dataset.built = "1";
  mount.dataset.spMode = benchMode;
  // The ARAM/no-lane fallback leans on the champion class, which loads async;
  // re-seed the compare role once that cache lands (until the operator picks).
  if (mount.dataset.tagsWired !== "1") {
    mount.dataset.tagsWired = "1";
    document.addEventListener("rc:champion-tags-ready", () => {
      if (!_roleUserSet && _lastLc) renderStatsPanel(_lastLc, { mode: _lastMode });
    });
  }
}

// Repaint on a shared rank-tier change (DS Settings / PGR / desktop Settings).
// The custom event covers this window; the native storage event covers other
// windows of the origin (e.g. the companion picking a tier).
function _ensureSyncWiring() {
  if (_syncWired || typeof window === "undefined") return;
  _syncWired = true;
  try {
    window.addEventListener(RANK_TIER_EVENT, () => {
      if (_lastLc) renderStatsPanel(_lastLc, { mode: _lastMode });
    });
    window.addEventListener("storage", (e) => {
      if (e && e.key === PGR_RANK_KEY && _lastLc) renderStatsPanel(_lastLc, { mode: _lastMode });
    });
  } catch (_e) {
    // no window (node / test) - the panel still renders, just without live sync.
  }
}

function _setCell(mount, side, k, text) {
  const el = mount.querySelector("." + side + '[data-c="' + k + '"]');
  if (el) el.textContent = text;
  // S144-U-742: the hidden table's matching cell, said in words.
  const sr = mount.querySelector('.sp-sr td[data-sr="' + side + '"][data-c="' + k + '"]');
  if (sr) sr.textContent = _spokenCell(side, k, text);
}

// Paint the benchmark column from whatever is cached for (tier, mode, bracket)
// right now. A miss / off / no-seed blanks the bench cells to "-" so a stale
// column never lingers after a tier switch or a bracket roll (no reflow - the
// row set is fixed for the mode).
function _paintBench(mount, benchMode, tier) {
  const keys = _ROWS_BY_MODE[benchMode] || _ROWS_BY_MODE.SR;
  const data = tier ? _cache[tier + "|" + benchMode + "|" + _bracket] : null;
  const stats = (data && data.stats) || {};
  keys.forEach((k) => {
    if (!_BENCH_METRICS[k]) { _setCell(mount, "sp-bench-cell", k, "-"); return; }
    const cell = stats[k] || {};
    _setCell(mount, "sp-bench-cell", k, k === "kda" ? _fmtRatio(cell.avg) : _fmt(cell.avg));
  });
  _paintBadge(mount, benchMode, tier, data);
}

// The bracket label + the provenance/tier badge. The badge is load-bearing: it
// tells the operator (and keeps coaching honest) that the numbers are an
// estimate, not measured - and names WHY the column is empty when it is.
function _paintBadge(mount, benchMode, tier, data) {
  const bl = mount.querySelector(".sp-bracket");
  if (bl) bl.textContent = _bracket;
  const sb = mount.querySelector(".sp-src");
  if (!sb) return;
  const badge = _badgeText(benchMode, tier, data);
  sb.textContent = badge[0];
  // S144-U-742: the hidden table's caption names the same benchmark in words.
  const cap = mount.querySelector(".sp-sr caption");
  if (cap) cap.textContent = "You vs rank average: " + badge[1] + ", " + _bracket + " game";
}

// [painted badge, spoken badge] for the current tier / mode / route body.
function _badgeText(benchMode, tier, data) {
  if (!tier) return ["set rank", "no rank tier set"];
  const label = _TIER_LABELS[tier] || tier;
  // Arena / Brawl (and any mode the seed does not cover) come back mode:"" / n:0.
  if (_NO_SEED_MODES[benchMode] || (data && !data.mode)) {
    return ["no benchmark", "no benchmark for this mode"];
  }
  // S144-T-3004: no answer yet, or a failed one. The column is "-", so the badge
  // must not name an estimate that is not on screen.
  if (!data) return [label + " -", label + ", averages not loaded"];
  if (data.n === 0) return [label + " -", label + ", no averages"];
  if (data.source === "live") return [label + " live avg", label + " live average"];
  return [label + " estimate", label + " estimate"];
}

function _fetchBench(mount, benchMode, tier) {
  // Reflect whatever is cached right now (blanks to "-" on a miss).
  _paintBench(mount, benchMode, tier);
  // Off (no tier) or a mode with no seed (Arena, Brawl) does not hit the route.
  if (!tier || _NO_SEED_MODES[benchMode]) return;
  const key = tier + "|" + benchMode + "|" + _bracket;
  // S144-T-3006: a negative age means the wall clock stepped back since the
  // answer; ask again rather than trust it until the clock catches up.
  const age = Date.now() - _ts[key];
  if (_cache[key] && age >= 0 && age < _TTL_MS) return;
  const url =
    _BENCH_URL +
    "?tier=" + encodeURIComponent(tier) +
    "&mode=" + encodeURIComponent(benchMode) +
    "&bracket=" + encodeURIComponent(_bracket);
  // A non-2xx, a network error, a hung request, a non-object body or an
  // ok:false body is a failure: the cells stay "-" (degraded, never a raw
  // error string) and the guard re-asks after its back-off.
  _guard.get(
    key, url,
    (data) => data.ok !== false,
    (data) => {
      _cache[key] = data;
      _ts[key] = Date.now();
      if (tier + "|" + benchMode + "|" + _bracket === key) _paintBench(mount, benchMode, tier);
    },
    () => { if (_lastLc) renderStatsPanel(_lastLc, { mode: _lastMode }); },
  );
}

// Self-gated on the overlay shell + a live player block (hp_max present). opts
// carries the rc mode string (main.js threads it); body.dataset.mode is the
// fallback so a bare renderStatsPanel(lc) still resolves the mode.
export function renderStatsPanel(lc, opts) {
  const mount = document.getElementById("am-statspanel");
  if (!mount) return;
  // hp_max is the cheapest "are we actually in a game" gate (0 out of game).
  // S144-T-3003: hiding also forgets the live block. A rank change, the
  // champion tags landing and the benchmark's own retry all repaint from it, and
  // each put a finished game's numbers back on the overlay.
  if (!document.body || document.body.dataset.shell !== "overlay"
      || !lc || !Number(lc.hp_max)) {
    _lastLc = null;
    mount.hidden = true;
    return;
  }
  _ensureSyncWiring();
  _lastLc = lc;
  const mode = (opts && opts.mode) || (document.body && document.body.dataset.mode) || "";
  _lastMode = mode;
  const benchMode = _benchMode(mode);
  // The DS Settings role override wins; else default the compare role to the
  // DETECTED role (SR lane, else the champion's class in ARAM). Retained for
  // per-role data + other consumers (the rank-tier seed is laneless today).
  const override = readRoleOverride();
  if (override) {
    _role = override;
    _roleUserSet = true;
  } else if (!_roleUserSet) {
    const detected = _detectRole(lc);
    if (detected) _role = detected;
  }
  _ensureScaffold(mount, benchMode);
  // Bracket follows the live clock so the benchmark is same-length games.
  _bracket = _bracketFor(lc.game_time_s);
  // You side - live ground truth for every row (lvl / cs / kda / kp). The KP
  // key is optional on the snapshot, so _kpPct -> _fmt keeps the honest "-"
  // when it is absent (Arena never asks: its row set is lvl/kda only).
  const keys = _ROWS_BY_MODE[benchMode] || _ROWS_BY_MODE.SR;
  if (keys.indexOf("lvl") >= 0) _setCell(mount, "sp-you", "lvl", _fmt(lc.level));
  if (keys.indexOf("cs") >= 0) _setCell(mount, "sp-you", "cs", _fmt(lc.cs));
  if (keys.indexOf("kda") >= 0) _setCell(mount, "sp-you", "kda", _fmtRatio(_kdaRatio(lc.kda)));
  if (keys.indexOf("kp") >= 0) _setCell(mount, "sp-you", "kp", _fmt(_kpPct(lc.kill_participation_pct)));
  // Benchmark side - cached rank-tier averages for the selected tier.
  const tier = readBenchmarkRankTier();
  _fetchBench(mount, benchMode, tier);
  mount.hidden = false;
}

// Test seam: drop the built-scaffold flag so a fresh render rebuilds.
export function _resetStatsPanel() {
  _role = "mid";
  _roleUserSet = false;
  _guard.reset();
  const mount = document.getElementById("am-statspanel");
  if (mount) {
    mount.dataset.built = "";
    mount.dataset.spMode = "";
    mount.innerHTML = "";
  }
}

export const __test = {
  _detectRole, _POS_ROLE, _CLASS_ROLE, _benchMode, _bracketFor, _kpPct, _NO_SEED_MODES,
};
