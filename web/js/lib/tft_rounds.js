// web/js/lib/tft_rounds.js
//
// RM-2242: one stored TFT round (GET /api/tft/live `series`, GET
// /api/tft/match/<id> `rounds_db.rounds`) as plain values, for the match page
// and the review alike. A field nothing read is null.
//
// A game recorded from the client's files alone (tft/sources/recorder.py) has
// `hp_start`, the HP as each combat begins, and no stage, gold or level; its
// `hp_end` is only ever the 0 of an elimination. A round without a stage is
// named by its number, never a guessed stage.

const _isObj = (v) => !!v && typeof v === "object" && !Array.isArray(v);

function _whole(v, lo, hi) {
  return Number.isInteger(v) && v >= lo && v <= hi ? v : null;
}

function _label(r) {
  if (typeof r.label === "string" && r.label.trim()) return r.label.trim();
  if (_whole(r.stage, 1, 9) && _whole(r.round, 1, 7)) return `${r.stage}-${r.round}`;
  return Number.isInteger(r.round_seq) ? String(r.round_seq) : "?";
}

/** The rounds in play order: [{label, hpStart, hpEnd, gold, level, verdict}]. */
export function tftRounds(rows) {
  return (Array.isArray(rows) ? rows : []).filter(_isObj).map((r) => ({
    label: _label(r),
    hpStart: _whole(r.hp_start, 0, 100),
    hpEnd: _whole(r.hp_end, 0, 100),
    gold: _whole(r.gold_start, 0, 999),
    level: _whole(r.level, 1, 11),
    verdict: typeof r.verdict === "string" ? r.verdict : "",
  }));
}
