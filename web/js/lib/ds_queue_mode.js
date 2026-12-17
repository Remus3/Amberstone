// web/js/lib/ds_queue_mode.js
//
// S144-U-677: queue_id -> the DS route mode (SR / ARAM / ARENA), for the DS
// cards that read a champ-select-shaped state cs. Active Match feeds them a
// synthetic cs (active_match.js _amDsSyntheticCs) whose queue_id is 420 /
// 450 / 1750 for an SR / ARAM / Arena game, so this maps the live game too.
//
// S144-U-682: the ONE function. ds_relscore.js, ds_knobs.js and
// ds_statcheck.js import dsModeForQueue instead of carrying their own copy
// (ds_queue_mode.test.mjs pins that they read this function).
//
// S144-U-907: the queue -> family is the dashboard's core-pinned table
// (lib/cs_adaptation.js CS_ADAPT_MODE, held equal to core/queue_modes.py by
// tests/test_cs_adaptation_queue_parity_true_audit_s144t508.py), the same
// read as champ select's _csvQueueFamily; this file only names each family's
// DS mode. The hand-kept copy it replaces held ARAM for 450 / 920 / 2400
// only, so 720 ARAM Clash and the ARAM Mayhem variants (2401 / 2403 / 2405 /
// 2410 / 2450) asked the DS routes for SR. An id is read by lib/queue_names.js
// queueIdOf (a positive safe integer or its plain decimal string), so "0450",
// " 450", "450.0" or "0x1c2" is no queue, as in champ select. Anything the
// table does not hold - the rotating Rift queues 900 ARURF / 1020 / 1400 /
// 1900 URF, an unknown id, a non-integer (450.5, [1750], true) - is SR, which
// every DS route accepts. Pure, no DOM. ASCII only.

import { CS_ADAPT_MODE } from "./cs_adaptation.js";
import { queueIdOf } from "./queue_names.js";

// family -> DS route mode. Null prototype: no inherited key is a mode.
const _DS_MODE_BY_FAMILY = Object.freeze(Object.assign(Object.create(null), {
  sr: "SR", aram: "ARAM", arena: "ARENA",
}));

const _hasOwn = (o, k) => Object.prototype.hasOwnProperty.call(o, k);

// A queue id (a number or a digit string) -> its DS mode, else "SR".
export function dsModeForQueue(queueId) {
  const q = queueIdOf(queueId);
  if (q === null || !_hasOwn(CS_ADAPT_MODE, q)) return "SR";
  const fam = CS_ADAPT_MODE[q];
  return (typeof fam === "string" && _hasOwn(_DS_MODE_BY_FAMILY, fam)
    && _DS_MODE_BY_FAMILY[fam]) || "SR";
}

export const __test = { _DS_MODE_BY_FAMILY };
