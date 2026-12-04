// web/js/lib/ds_queue_mode.js
//
// S144-U-677: queue_id -> the DS route mode (SR / ARAM / ARENA), for the DS
// cards that read a champ-select-shaped state cs. Active Match feeds them a
// synthetic cs (active_match.js _amDsSyntheticCs) whose queue_id is 420 /
// 450 / 1750 for an SR / ARAM / Arena game, so this maps the live game too.
//
// S144-U-682: the ONE table. ds_relscore.js, ds_knobs.js and ds_statcheck.js
// import dsModeForQueue instead of carrying their own copy
// (ds_queue_mode.test.mjs pins that they read this function). Anything else,
// ARURF 900 and URF 1900 on the Rift included, is SR, which every DS route
// accepts; so is a non-integer (450.5, [1750], true), which the old
// `queueId | 0` copies turned into a real queue. Pure, no DOM. ASCII only.

const _MODE_BY_QUEUE = Object.freeze({
  450: "ARAM", 920: "ARAM", 2400: "ARAM",
  1750: "ARENA", 1700: "ARENA", 1710: "ARENA",
  400: "SR", 420: "SR", 430: "SR", 440: "SR",
  830: "SR", 840: "SR", 850: "SR",
});

// A numeric queue id (a number or a digit string) -> its DS mode, else "SR".
export function dsModeForQueue(queueId) {
  const q = (typeof queueId === "number" || typeof queueId === "string")
    ? Number(queueId) : NaN;
  return (Number.isInteger(q) && _MODE_BY_QUEUE[q]) || "SR";
}

export const __test = { _MODE_BY_QUEUE };
