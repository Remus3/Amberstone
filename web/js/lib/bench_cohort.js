// web/js/lib/bench_cohort.js
//
// S144-U-825: the Post Game Review benchmark cohort in words.
//
// The PGR payload's carry_normalized.bench_key is the internal key of the
// benchmark group a Gold% / KP% / Damage band was rated against,
// "<ROLE or MODE>|<duration bucket>" (core/carry_benchmarks.resolve):
// "MIDDLE|long", "ARAM|short", "CHERRY|short", "CLASSIC|all". The live PGR
// appended it to the cell tooltips verbatim, "vs MIDDLE|long (n=455)", a key
// the reader cannot decode, and its n was always the KP sample count, so
// an Arena Gold% / Damage tooltip said n=108 for a 216-sample bench.
//
// benchCohortLine(key, n) names the cohort the way a player would:
//   "Compared with mid laners in games of 30 min or longer (455 player games)."
// n is the sample count of the metric the tooltip belongs to; it counts
// player rows (one player in one game), so it reads "player games", never
// "games" (ARAM|all holds 20434 rows from 2902 recorded matches).
//
// No positive whole count, no line: the server sends n null for a metric the
// cohort has no benchmark for, while bench_key stays set for the metrics that
// have one. The tooltip used to say "Compared with mid laners ..." there too,
// a comparison nobody made.
//
// The bucket words follow the edges of data/coach_reference/
// carry_benchmarks.json "buckets" (short 0..1199 s, mid 1200..1799 s, long
// 1800 s and up), pinned by tests/snapshot_panels/
// test_pgr_bench_cohort_words_s144u825.py. A role or mode this map does not
// know reads "<PART> players" when it is a plain upper-case token; any other
// key, and a missing one, gives null (the tooltip keeps its own text).

const _WHO = Object.freeze({
  TOP: "top laners",
  JUNGLE: "junglers",
  MIDDLE: "mid laners",
  BOTTOM: "bot laners",
  UTILITY: "supports",
  CLASSIC: "Summoner's Rift players",
  ARAM: "ARAM players",
  CHERRY: "Arena players",
  URF: "URF players",
  ARURF: "ARURF players",
  NEXUSBLITZ: "Nexus Blitz players",
  ONEFORALL: "One for All players",
  ULTBOOK: "Ultimate Spellbook players",
  SWIFTPLAY: "Swiftplay players",
});

const _LENGTH = Object.freeze({
  short: "games under 20 min",
  mid: "games of 20 to 30 min",
  long: "games of 30 min or longer",
  all: "games of any length",
});

const _TOKEN = /^[A-Z][A-Z0-9_]*$/;

function _who(part) {
  if (Object.prototype.hasOwnProperty.call(_WHO, part)) return _WHO[part];
  return _TOKEN.test(part) ? `${part} players` : null;
}

// "1 player game", "20,434 player games"; null when n is not a sample count.
function _sample(n) {
  if (!Number.isSafeInteger(n) || n <= 0) return null;
  const count = String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${count} player ${n === 1 ? "game" : "games"}`;
}

export function benchCohortLine(benchKey, n) {
  if (typeof benchKey !== "string") return null;
  const parts = benchKey.split("|");
  if (parts.length !== 2) return null;
  const who = _who(parts[0]);
  const sample = _sample(n);
  if (!who || !sample) return null;
  const len = Object.prototype.hasOwnProperty.call(_LENGTH, parts[1])
    ? _LENGTH[parts[1]] : null;
  return `Compared with ${who}${len ? ` in ${len}` : ""} (${sample}).`;
}

// Re-compose a stat cell's app tooltip (data-tt) from its pristine text
// plus the cohort line on its own row (the tooltip renderer keeps "\n"
// rows). The pristine text is stashed in data-tt-base on first touch, so a
// re-render re-composes instead of accreting; a null line restores it. A
// cell with no text of its own gets the line alone, with no blank first row.
export function setCellCohortTooltip(cell, benchKey, n) {
  if (!cell) return;
  if (cell.dataset.ttBase == null) cell.dataset.ttBase = cell.dataset.tt || "";
  const line = benchCohortLine(benchKey, n);
  cell.dataset.tt = [cell.dataset.ttBase, line].filter(Boolean).join("\n");
}
