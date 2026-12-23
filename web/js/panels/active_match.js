// Active Match panel module (s159 - step 1 scaffold, s170 - step 2/3 wiring,
//   s171 - step 4 map overlay).
//
// Step 1 (s159) shipped the empty render shell wired into the main dispatcher.
// Step 2/3 (s170) adds per-tick DS rerank by POSTing to /api/ds-preview.
// Step 4 (s171) ships the in-game map pane: static SR/ARAM/Arena/Brawl
//   base image + champion-dot overlay from /api/vision-state (enemies'
//   last_seen_pos / visible / missing_for_s / is_dead) + MIA badge for
//   enemies missing > 12s + gank warning band for enemy JG MIA > 20s.
//
// Auto-promote behavior (gating in main.js _viewAutoDerive):
//   activeMatchEnabled() AND mode in {sr, aram, arena, brawl}
//     -> "active-match"
// Otherwise the existing in-game default ("last-match") wins, so
// nothing changes for users who haven't opted in.

import {
  ITEMS, ITEM_COSTS, CHAMPS, DDRAGON_FALLBACK_VERSION,
  _resolveItemId, _splitItemList, componentProgress,
} from '../lib/items_index.js';
import { scorerUnit } from '../lib/scorer_units.js';
import { installItemTooltip, itemTipKey, syncItemTipAnchor } from '../lib/overlay_tooltip.js';
import { installItemRadial, radialFocusKey, radialRestoreIndex, restoreRadialFocus, syncRadialAnchor } from '../lib/overlay_item_radial.js';
import { tftHpBand, stageOf as tftStageOf, intIn as tftIntIn } from '../lib/overlay_tft.js';
import { mountTftCompBook, unmountTftCompBook } from './tft_comps.js';
import { mountTftRounds, unmountTftRounds } from './tft_match.js';
import { applyItemOverrides, filterSilenced, clearItemOverrides, noteCompletedItems } from '../lib/item_overrides.js';
import { renderThreatDonut } from './threat_donut.js';
import { classifyAction, escHtml, safe, releaseBody } from '../lib/helpers.js';
import { state } from '../lib/state.js';
import { isDistribution } from '../lib/distribution.js';
import { directivesAllowed, withoutLiveDirectives } from '../lib/live_directive_gate.js';
import { renderSpikeCurve, fetchSpikeCurve, getCachedSpikeCurve } from './spike_curve.js';
import { renderSpikeMarkers, fetchSpikeMarkers, getCachedSpikeMarkers } from './spike_markers.js';
import { renderWardHeat, fetchWardHeat, getCachedWardHeat } from './ward_heat.js';
import { renderDraftElo, fetchDraftElo, getCachedDraftElo } from './draft_elo.js';
// CS3 (2026-06-08): DS combat-analysis cluster relocated off champ-select.
// These four read the LIVE champion the operator is playing - fed a synthetic
// champ-select-shaped state (`_amDsSyntheticCs`) built from the live coach
// payload + liveclient enemy - instead of the locked champ-select pick. The
// render fns + their backend routes are UNCHANGED from the champ-select wiring.
import {
  renderDsSweepForChampSelect, setDsSweepScheduler,
} from './ds_sweep.js';
import { renderDsMatchupForChampSelect, setDsMatchupScheduler } from './ds_matchup.js';
// WP-B2 Row3: reuse the ds_knobs /api/ds-knobs data layer (champ-NAME based
// fetch/cache) for the in-game build module's fight-model knob strip.
// QA 2026-07-03 B22 additionally relocates the full renderDsKnobs card
// itself onto this surface (see _amRenderDsCluster).
import { fetchDsKnobs, getCachedDsKnobs, renderDsKnobs } from './ds_knobs.js';
// QA 2026-07-03 B20/B22: ds-profile / ds-knobs / ds-statcheck relocated off
// champ-select onto this Builds/DS surface, joining the CS3 family. Same
// synthetic live-champion cs feed; render fns + backend routes UNCHANGED.
import {
  renderDsProfileForChampSelect, setDsProfileScheduler,
} from './ds_profile.js';
import {
  renderDsStatcheck, setDsStatcheckScheduler,
} from './ds_statcheck.js';
import { renderShaperStrip, shaperFocusKey, restoreShaperFocus } from './ds_shaper.js';
import {
  fetchDsCombo, getCachedDsCombo, parseSeqInput, renderDsCombo,
} from './ds_combo.js';
import { renderDsRelscore } from './ds_relscore.js';
// S144-U-895: the folded-mode words, shared with the Post Game Review.
import { foldedModeWord, foldedQueueWord } from '../lib/mode_words.js';

const _AM = {
  sub:        () => document.getElementById("am-sub"),
  callBody:   () => document.getElementById("am-call-body"),
  buildBody:  () => document.getElementById("am-build-body"),
  mapBody:    () => document.getElementById("am-map-body"),
  spikeCurve: () => document.getElementById("am-spike-curve"),
  spikeMarkers: () => document.getElementById("am-spike-markers"),
  wardHeat:   () => document.getElementById("am-ward-heat"),
  draftElo:   () => document.getElementById("am-draft-elo"),
};

// Mode -> spike-curve backend mode. The backend supports SR/ARAM/ARENA/BRAWL;
// the spike panels skip any other mode (TFT, KIWI variants, etc.) silently, and
// _amThreatMode folds it to SR.
// No prototype: a mode of "constructor" must miss here, not read Object's member.
// S144-U-681: brawl -> SR, not BRAWL. RC's brawl mode_key is URF / ARURF /
// ONEFORALL / GAMEMODEX / NEXUSBLITZ on SR items (Riot's own Brawl, DDragon
// map 35, is MODE_UNSUPPORTED), and coaches/brawl_coach.py _ds_engine_mode
// scores it as SR. The engine reads BRAWL as map 35, so asking BRAWL scored the
// game against the wrong item pool (measured: Ahri's spike curve moved).
const _SPK_MODE_MAP = {
  __proto__: null,
  sr:    "SR",
  classic: "SR",
  aram:  "ARAM",
  arena: "ARENA",
  cherry: "ARENA",
  brawl: "SR",
};

// Item-completion checkpoints. Mirror of dashboard/routes_spike_curve.py
// _ITEM_COMPLETE_MINUTES. The frontend only needs these to render the
// thin vertical tick marks on the sparkline; the backend's curve math
// is independent.
const _SPK_ITEM_MINUTES = [8, 15, 22, 29, 35, 40];

// Memoized normalized-slug -> numeric-key map, derived from CHAMPS.byId
// once per CHAMPS.version. The liveclient championName form ("LeeSin",
// "Kha'Zix") needs the same lowercase + strip-non-alphanumeric pass
// _resolveChampId uses so we hit on names with spaces / apostrophes.
const _SPK_NAME_TO_KEY = {
  ready: false,
  version: "",
  map: {},
};

// C-17 (2026-07-24): the ONE champion-name -> NUMERIC-key resolver for this
// module. Returns the DDragon numeric key (Jinx -> 222) or 0 when the name
// is unknown / the CHAMPS index has not loaded yet.
//
// Do NOT reach for _resolveChampId here: that returns the canonical DDragon
// SLUG ("Jinx"), so parseInt() on it is always NaN. The DS combat-analysis
// cluster on Active Match was dead in mock AND in live games for exactly
// that reason - _amDsSyntheticCs resolved my_champion to 0 and bailed,
// hiding all seven cards. CHAMPS.byId is {numericKeyString -> Slug}, so the
// reverse map below is the only correct route.
//
// The map is rebuilt lazily and memoized until CHAMPS.version changes, and
// normalization is the same lowercase + strip-non-alphanumeric pass
// _resolveChampId uses so the liveclient display forms ("Lee Sin",
// "Kha'Zix") hit the same row as their slugs ("LeeSin", "Khazix").
function _champNumericKey(nameOrSlug) {
  const norm = String(nameOrSlug || "").toLowerCase().replace(/[^a-z0-9]/g, "");
  if (!norm) return 0;
  if (!CHAMPS.byId || !Object.keys(CHAMPS.byId).length) return 0;
  if (!_SPK_NAME_TO_KEY.ready || _SPK_NAME_TO_KEY.version !== CHAMPS.version) {
    _SPK_NAME_TO_KEY.map = {};
    for (const [keyStr, slug] of Object.entries(CHAMPS.byId)) {
      const numKey = parseInt(keyStr, 10);
      if (!numKey || !slug) continue;
      _SPK_NAME_TO_KEY.map[String(slug).toLowerCase().replace(/[^a-z0-9]/g, "")] = numKey;
    }
    _SPK_NAME_TO_KEY.version = CHAMPS.version;
    _SPK_NAME_TO_KEY.ready = true;
  }
  return _SPK_NAME_TO_KEY.map[norm] || 0;
}

// S144-U-217: the Live Client serves `rawChampionName` as a LOCALIZATION KEY,
// "game_character_displayname_Kaisa", not a champion id (measured live
// 2026-07-20; web/js/panels/aram_balance.js _AB_RAW_PREFIX and
// core/focus_board_live.py _RAW_PREFIX strip the same prefix). Unstripped it
// normalizes to "gamecharacterdisplaynamekaisa" and resolves to nothing. The
// stripped key is the DDragon id, so it is tried FIRST: it also carries the id
// for the champions whose display name differs ("Wukong" -> MonkeyKing,
// "Nunu & Willump" -> Nunu), which championName alone never resolves.
const _AM_RAW_CHAMP_PREFIX = /^game_character_displayname_/i;

function _amStrOr(v) {
  return (typeof v === "string") ? v : "";
}

function _amStripRawChamp(raw) {
  return _amStrOr(raw).replace(_AM_RAW_CHAMP_PREFIX, "");
}

// Numeric champion key of one Live Client allPlayers row, or 0.
function _amLiveChampKey(pl) {
  if (!pl || typeof pl !== "object") return 0;
  return _champNumericKey(_amStripRawChamp(pl.rawChampionName))
      || _champNumericKey(_amStrOr(pl.championName));
}

// DDragon id ("MonkeyKing") of one allPlayers row, for icon paths and the
// damage-mix route. From the champion index when it has loaded, else the
// stripped key (itself the DDragon id), else the display name stripped to
// ASCII letters and digits. "" when the row names nobody.
function _amLiveChampSlug(pl) {
  if (!pl || typeof pl !== "object") return "";
  const key = _amLiveChampKey(pl);
  const slug = key ? (CHAMPS.byId || {})[String(key)] : "";
  if (typeof slug === "string" && slug) return slug;
  const alnum = (s) => s.replace(/[^a-zA-Z0-9]/g, "");
  return alnum(_amStripRawChamp(pl.rawChampionName)) || alnum(_amStrOr(pl.championName));
}

// s170 (step 2): per-tick DS rerank cache. Keyed by a coarse "input
// fingerprint" so we don't refetch on every state envelope (~1 Hz)
// when nothing meaningful changed. Cooldown floors the refetch rate
// to once per 4s even when inputs change rapidly, so the DS engine
// doesn't get hammered during e.g. an active item-purchase spree.
const _DS_RERANK = {
  lastKey:   "",
  lastFired: 0,
  lastRows:  null,
  lastTargetStats: null,   // s171.4: live target_armor/_mr/_hp from /api/ds-preview
  lastThreat:  null,       // s171.6: enemy team threat profile
  lastDefensive: null,     // s171.6: ranked defensive picks
  inFlight:  false,
};
const _DS_RERANK_COOLDOWN_MS = 4000;

// S144-U-631: the four build-pane refreshers below (DS rerank, build plan,
// Meta and Ultimate build order) each hold one in-flight flag that only the
// answer cleared, so a request that never answered froze its row on the old
// data for the rest of the game. _amBuildFetch settles a request as failed
// after _AM_BUILD_FETCH_TIMEOUT_MS and aborts it; the next tick past the
// row's cooldown asks again. The flag holds a per-request token, so a
// superseded request never clears a newer one's flag. 30 s sits above the
// routes' worst case (two full plans at the 2.0 s engine timeout).
// start(signal) returns the fetch promise; onAnswer(json | null) runs for an
// HTTP answer (null for a non-2xx), never for a network error or a timeout,
// so a store keeps its last good data across those.
const _AM_BUILD_FETCH_TIMEOUT_MS = 30 * 1000;

function _amBuildFetch(store, start, onAnswer) {
  const req = {};
  store.inFlight = req;
  const ctl = (typeof AbortController === "function")
            ? new AbortController() : null;
  let timer = null;
  const settle = (answered, j) => {
    if (store.inFlight !== req) return;
    store.inFlight = false;
    if (timer !== null) { clearTimeout(timer); timer = null; }
    if (answered) onAnswer(j);
  };
  timer = setTimeout(() => {
    timer = null;
    settle(false, null);
    if (ctl) ctl.abort();
  }, _AM_BUILD_FETCH_TIMEOUT_MS);
  let p;
  try {
    p = Promise.resolve(start(ctl ? ctl.signal : undefined));
  } catch (_) {
    p = Promise.reject(_);
  }
  p.then((r) => (r && r.ok ? r.json() : releaseBody(r)))  // RM-2174
    .then((j) => settle(true, j))
    .catch(() => settle(false, null));
}

function _dsRerankKey(champion, mode, level, items) {
  return `${champion}|${mode}|${level}|${(items || []).join(",")}`;
}

// Returns the most recent rank_for() result for the current inputs,
// scheduling a refetch in the background if the inputs changed or the
// cooldown has elapsed. Non-blocking - caller renders with whatever's
// already cached. The next render() call will pick up the new rows
// once the POST completes.
function _maybeRefreshDsPicks(champion, mode, level, items) {
  if (!champion || !mode) return _DS_RERANK.lastRows;
  const key = _dsRerankKey(champion, mode, level, items);
  const now = Date.now();
  const stale = (key !== _DS_RERANK.lastKey)
              || ((now - _DS_RERANK.lastFired) > _DS_RERANK_COOLDOWN_MS);
  if (!stale || _DS_RERANK.inFlight) return _DS_RERANK.lastRows;
  _DS_RERANK.lastKey   = key;
  _DS_RERANK.lastFired = now;
  _amBuildFetch(_DS_RERANK, (signal) => fetch("/api/ds-preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      champion: champion,
      mode:     mode,
      level:    level | 0,
      items:    items || [],
    }),
    signal,
  }), (j) => {
    if (j && j.ok && Array.isArray(j.ranked)) {
      _DS_RERANK.lastRows = j.ranked;
      _DS_RERANK.lastTargetStats = j.target_stats || null;
      _DS_RERANK.lastThreat = j.threat || null;
      _DS_RERANK.lastDefensive = Array.isArray(j.defensive) ? j.defensive : null;
    }
  });
  return _DS_RERANK.lastRows;
}

// s171.4: build a "vs N armor / M mr / K hp" caption so operator can
// see WHY the DS engine ranked items the way it did. Sourced from the
// /api/ds-preview response's target_stats field. Hidden when no live
// data (target_stats.source === "default-zero" or null).
function _dsTargetStatsCaption() {
  const t = _DS_RERANK.lastTargetStats;
  if (!t || t.source === "default-zero") return "";
  const a = Math.round(t.target_armor || 0);
  const m = Math.round(t.target_mr || 0);
  const hp = Math.round(t.target_max_hp || 0);
  const n = t.n_enemies | 0;
  // P1-L21: the backend's live-enemy path emits source="live-items"
  // (legacy item-only) OR "live-items+base" (P1-L4 champion-base layer
  // active - the in-game default once enemy champions resolve). Both are
  // the live itemization path; match either with a prefix test so the
  // base-layer variant doesn't fall through and render the raw literal.
  const tag = (typeof t.source === "string" && t.source.indexOf("live-items") === 0)
                ? `live - ${n} ${n === 1 ? "enemy" : "enemies"}`
            : t.source === "explicit-override" ? "synthetic"
            : t.source === "mode-level-curve" ? "mode curve" : t.source;
  return `vs ${a} armor - ${m} mr - ${hp} hp - ${tag}`;
}

// WP-C5 (2026-06-29): adaptive build-plan data contract. The Row1 build
// strip consumes /api/build-plan's live[] item states (owned | next | swap |
// partial | future) to annotate each DS icon. This is the data-contract SEAM
// only - the heavy Row1 visual polish is the separate B-series. Non-blocking,
// same cache+cooldown discipline as _maybeRefreshDsPicks (the DS engine is
// reached server-side; this just polls the composed plan).
const _BUILD_PLAN = {
  lastKey:    "",
  lastFired:  0,
  stateById:  null,   // {item_id: state} from the most recent live[]
  counterHints: null, // R102: counter_hints[] from the most recent /api/build-plan
  inFlight:   false,
};
const _BUILD_PLAN_COOLDOWN_MS = 4000;

// Map a build-plan live[] array into an {item_id: state} lookup. Tolerates a
// missing / malformed payload (returns an empty map -> icons render unchanged).
function _buildPlanStateMap(live) {
  const out = {};
  if (Array.isArray(live)) {
    live.forEach((row) => {
      if (row && row.item_id != null && typeof row.state === "string") {
        out[String(row.item_id)] = row.state;
      }
    });
  }
  return out;
}

// R103: pull each enemy's champion NAME and OWNED item-id list out of the live
// allPlayers roster, index-aligned (names[i] <-> items[i]), so /api/build-plan
// can compute situational counter-build hints (C4/C5). My-team players are
// excluded (myTeam from _resolveMyTeam). Item id field is itemID with an itemId
// alias, coerced to strings; a player with no items yields an empty inner list.
// Pure + exported for unit tests (no DOM / fetch). Fail-soft: a non-array roster
// returns empty aligned lists.
export function _extractBpEnemies(allPlayers, myTeam) {
  const names = [];
  const items = [];
  if (!Array.isArray(allPlayers)) return { names, items };
  for (const pl of allPlayers) {
    if (!pl || typeof pl !== "object") continue;
    if (myTeam && pl.team === myTeam) continue;
    const nm = pl.championName || pl.rawChampionName || "";
    if (!nm) continue; // keep names + items index-aligned - skip nameless
    const ids = (Array.isArray(pl.items) ? pl.items : [])
      .map((it) => String((it && (it.itemID || it.itemId)) || ""))
      .filter(Boolean);
    names.push(nm);
    items.push(ids);
  }
  return { names, items };
}

// C2 antiheal (2026-07-16): flat list of MY-team owned item ids, for the
// antiheal counter-hint de-dup (an ally Grievous item suppresses the chip).
// Enemies are excluded (pl.team === myTeam only). itemID with an itemId alias,
// coerced to strings. Pure + exported for unit tests. Fail-soft: a non-array
// roster or a missing myTeam -> [].
export function _extractBpAllyItems(allPlayers, myTeam) {
  const out = [];
  if (!Array.isArray(allPlayers) || !myTeam) return out;
  for (const pl of allPlayers) {
    if (!pl || typeof pl !== "object" || pl.team !== myTeam) continue;
    for (const it of (Array.isArray(pl.items) ? pl.items : [])) {
      const id = String((it && (it.itemID || it.itemId)) || "");
      if (id) out.push(id);
    }
  }
  return out;
}

// C3 fed (2026-07-17): coerce a scoreboard number to a non-negative int; junk ->
// 0 (mirrors the backend fed_threat._as_int fail-soft). Module-local + pure.
function _bpInt(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.max(0, Math.trunc(n)) : 0;
}

// C3 fed (2026-07-17): per-enemy scoreboard rows + levels from the live
// allPlayers roster, index-aligned with _extractBpEnemies' names because it
// applies the IDENTICAL enemy filter (skip my-team, skip nameless). So
// scores[i] / levels[i] line up with enemies[i] server-side, where
// fed_threat.assess_fed_threat reads each row by index (kills - deaths gate +
// per-enemy level in the gold estimate). Each score = {kills,deaths,assists}
// ints (assists carried for scoreboard-row fidelity; the fed gate uses only
// kills - deaths); each level an int. Pure + exported for unit tests. Fail-soft:
// a non-array roster -> empty aligned lists (so the POST omits the fields).
export function _extractBpEnemyStats(allPlayers, myTeam) {
  const scores = [];
  const levels = [];
  if (!Array.isArray(allPlayers)) return { scores, levels };
  for (const pl of allPlayers) {
    if (!pl || typeof pl !== "object") continue;
    if (myTeam && pl.team === myTeam) continue;
    const nm = pl.championName || pl.rawChampionName || "";
    if (!nm) continue; // keep index-aligned with _extractBpEnemies - skip nameless
    const sc = (pl.scores && typeof pl.scores === "object") ? pl.scores : {};
    scores.push({
      kills:   _bpInt(sc.kills),
      deaths:  _bpInt(sc.deaths),
      assists: _bpInt(sc.assists),
    });
    levels.push(_bpInt(pl.level));
  }
  return { scores, levels };
}

// R103: stable fingerprint of the enemy item-id lists so an enemy PURCHASE (a
// new id appended to any inner list) changes the build-plan cache key and re-
// fires the fetch. Pure + exported. Fail-soft on non-array input.
export function _bpEnemyItemsKey(enemyItems) {
  return (Array.isArray(enemyItems) ? enemyItems : [])
    .map((a) => (Array.isArray(a) ? a : []).join("."))
    .join("_");
}

// C3 fed (2026-07-17): fingerprint each enemy's net-KDA + level so an enemy
// SNOWBALLING (a kill / death / level tick, even with no new item) changes the
// build-plan cache key and re-fires the fetch - the exact parity of _bpEnemyItemsKey
// for enemy purchases, so the fed chip can light promptly when a lead crosses
// the cut. Pure + exported. Fail-soft on non-array input.
export function _bpEnemyStatsKey(enemyScores, enemyLevels) {
  const s = Array.isArray(enemyScores) ? enemyScores : [];
  const l = Array.isArray(enemyLevels) ? enemyLevels : [];
  return s.map((r, i) => {
    const k = _bpInt(r && r.kills);
    const d = _bpInt(r && r.deaths);
    return `${k}-${d}-${_bpInt(l[i])}`;
  }).join(".");
}

// Build the /api/build-plan POST body. Pure + exported so the byte-level shape
// is unit-testable (the fetch caller below just JSON.stringify's it). The C3
// enemy_scores / enemy_levels keys are added ONLY when a live scoreboard is
// present (non-empty enemyScores); in champ-select / no live game the body is
// byte-identical to the pre-C3 body, so the route reads their absence as None
// and the fed chip stays dark (no error). enemy_scores is a list of
// {kills,deaths,assists} rows (the _coerce_enemy_scores dict-list shape);
// enemy_levels a list of ints (the _coerce_enemy_levels shape); both are
// index-aligned with enemies.
export function _buildPlanPostBody(champion, mode, level, items, enemies, enemyItems, allyItems, enemyScores, enemyLevels) {
  const body = {
    champion: champion,
    mode:     mode,
    level:    level | 0,
    items:    items || [],
    enemies:  enemies || [],
    // R103: index-aligned per-enemy owned item ids for counter-build hints.
    enemy_items: enemyItems || [],
    // C2 (2026-07-16): flat ally-owned item ids for the antiheal de-dup.
    ally_items: allyItems || [],
  };
  if (Array.isArray(enemyScores) && enemyScores.length) {
    body.enemy_scores = enemyScores;
    body.enemy_levels = Array.isArray(enemyLevels) ? enemyLevels : [];
  }
  return body;
}

// Schedule a background /api/build-plan refresh keyed on champion/mode/level/
// items (same fingerprint as the DS rerank). Non-blocking: returns whatever
// state map is already cached; the next render picks up fresh data once the
// POST completes. Fail-soft - any error leaves the prior map intact.
function _maybeRefreshBuildPlan(champion, mode, level, items, enemies, enemyItems, allyItems, enemyScores, enemyLevels) {
  if (!champion || !mode) return _BUILD_PLAN.stateById;
  // R102: fold the live enemy roster into the fingerprint so a champion swap /
  // late-pick re-fires the plan - counter_hints are enemy-profile derived.
  // R103: also fold each enemy's owned items so an enemy PURCHASE re-fires the
  // plan - situational counter-build hints (C4/C5) depend on live enemy items.
  // C3: also fold each enemy's net-KDA + level so an enemy snowballing re-fires
  // the plan - the fed counter-hint depends on the live scoreboard lead.
  const key = _dsRerankKey(champion, mode, level, items)
            + `|e:${(enemies || []).join(",")}`
            + `|ei:${_bpEnemyItemsKey(enemyItems)}`
            + `|ai:${(allyItems || []).join(",")}`
            + `|es:${_bpEnemyStatsKey(enemyScores, enemyLevels)}`;
  const now = Date.now();
  const stale = (key !== _BUILD_PLAN.lastKey)
              || ((now - _BUILD_PLAN.lastFired) > _BUILD_PLAN_COOLDOWN_MS);
  if (!stale || _BUILD_PLAN.inFlight) return _BUILD_PLAN.stateById;
  _BUILD_PLAN.lastKey   = key;
  _BUILD_PLAN.lastFired = now;
  _amBuildFetch(_BUILD_PLAN, (signal) => fetch("/api/build-plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(_buildPlanPostBody(
      champion, mode, level, items, enemies, enemyItems, allyItems,
      enemyScores, enemyLevels)),
    signal,
  }), (j) => {
    if (j && j.ok && Array.isArray(j.live)) {
      _BUILD_PLAN.stateById = _buildPlanStateMap(j.live);
    }
    // R102: counter_hints is always present ([] when no data). Cache the
    // array (null when absent / malformed) so the COUNTER row honestly hides.
    _BUILD_PLAN.counterHints = (j && Array.isArray(j.counter_hints)) ? j.counter_hints : null;
  });
  return _BUILD_PLAN.stateById;
}

// WP-B2 Row2 (META): the static standard ordered build from /api/build-order.
// Mirrors _maybeRefreshBuildPlan - non-blocking, fail-soft, keyed on the same DS
// rerank fingerprint. Returns the cached order[] (empty until the first POST
// resolves; the next render picks up fresh data).
const _BUILD_ORDER = { lastKey: "", lastFired: 0, order: [], inFlight: false, champion: "" };
const _BUILD_ORDER_COOLDOWN_MS = 8000;

// Incumbent hysteresis (2026-07-06): echo the order currently displayed for THIS
// champion back to /api/build-order so a level/item tick keeps the shown pick
// unless a challenger beats it by the margin - damps the PD -> Kraken flip. Pure.
function _incumbentIds(store, champion) {
  if (store.champion !== champion || !Array.isArray(store.order)) return null;
  const ids = store.order.map((s) => String((s && s.item_id) || "")).filter(Boolean);
  return ids.length ? ids : null;
}

// WP-B3: META + ULTIMATE alt-build rows. The right-click archetype-cycle was
// removed (LEDGER 823): both rows now always request the server-default scorer
// (archetype: "") so the in-game overlay matches the champ-select preview and
// the coach. There is no operator archetype switch on either surface - the
// user_cs / user_ingame write path that polluted the committed precompute is
// gone repo-wide.

function _maybeRefreshBuildOrder(champion, mode, level, items) {
  if (!champion || !mode) return _BUILD_ORDER.order;
  const key = _dsRerankKey(champion, mode, level, items);
  const now = Date.now();
  const stale = (key !== _BUILD_ORDER.lastKey)
              || ((now - _BUILD_ORDER.lastFired) > _BUILD_ORDER_COOLDOWN_MS);
  if (!stale || _BUILD_ORDER.inFlight) return _BUILD_ORDER.order;
  _BUILD_ORDER.lastKey   = key;
  _BUILD_ORDER.lastFired = now;
  const _boBody = {
    champion:  champion,
    mode:      mode,
    level:     level | 0,
    items:     items || [],
    archetype: "",
  };
  const _inc = _incumbentIds(_BUILD_ORDER, champion);
  if (_inc) _boBody.incumbent = _inc;
  _amBuildFetch(_BUILD_ORDER, (signal) => fetch("/api/build-order", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(_boBody),
    signal,
  }), (j) => {
    if (j && j.ok && Array.isArray(j.order)) {
      _BUILD_ORDER.order = j.order;
      _BUILD_ORDER.champion = champion;
    }
  });
  return _BUILD_ORDER.order;
}

// BATCH A Row3 (ULTIMATE): the full DS-optimal endgame build - /api/build-order
// planned FROM SCRATCH (owned items ignored, level 18) so it shows the ideal
// 6-item build the champion should reach vs the live enemy comp, distinct from
// the owned-context Meta row. It does NOT depend on owned items, so it is keyed
// on champion+mode+archetype only (long cooldown, rarely changes).
// GAP NOTE (do NOT re-pitch a "popular meta" row without a new source): RC has
// no popularity-from-aggregate-match-data build endpoint - all three rows are
// DS-simulation-derived (Daemon Slayer = live delta-given-owned, Meta =
// ordered-given-owned, Ultimate = ordered-from-scratch). A true popularity row
// would need a NEW rewind_history.db aggregate endpoint (FUTURE).
const _BUILD_ULT = { lastKey: "", lastFired: 0, order: [], inFlight: false, champion: "" };
const _BUILD_ULT_COOLDOWN_MS = 30000;

function _maybeRefreshUltimateOrder(champion, mode) {
  if (!champion || !mode) return _BUILD_ULT.order;
  const key = `${champion}|${mode}`;
  const now = Date.now();
  const stale = (key !== _BUILD_ULT.lastKey)
              || ((now - _BUILD_ULT.lastFired) > _BUILD_ULT_COOLDOWN_MS);
  if (!stale || _BUILD_ULT.inFlight) return _BUILD_ULT.order;
  _BUILD_ULT.lastKey   = key;
  _BUILD_ULT.lastFired = now;
  const _ultBody = {
    champion:  champion,
    mode:      mode,
    level:     18,
    items:     [],
    archetype: "",
  };
  const _ultInc = _incumbentIds(_BUILD_ULT, champion);
  if (_ultInc) _ultBody.incumbent = _ultInc;
  _amBuildFetch(_BUILD_ULT, (signal) => fetch("/api/build-order", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(_ultBody),
    signal,
  }), (j) => {
    if (j && j.ok && Array.isArray(j.order)) {
      _BUILD_ULT.order = j.order;
      _BUILD_ULT.champion = champion;
    }
  });
  return _BUILD_ULT.order;
}

// WP-B2 Row3 (KNOBS): in-game fight-model knob state. Reuses the ds_knobs.js
// /api/ds-knobs data layer (champ-NAME based). A null knob => auto / no-cap.
const _BM_KNOBS = Object.create(null);   // champ -> {armor, mr, budget, fight_length}
const _BM_KNOB_LEVEL = 11;
let _bmKnobsDebounce = null;

function _bmKnobsFor(champ) {
  if (!_BM_KNOBS[champ]) {
    _BM_KNOBS[champ] = { armor: null, mr: null, budget: null, fight_length: null };
  }
  return _BM_KNOBS[champ];
}

function _bmNumOrNull(raw) {
  const s = String(raw == null ? "" : raw).trim();
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : null;
}

// Row-builder helpers - a labeled row + its horizontal item strip.
function _bmRow(variant, label) {
  const row = document.createElement("div");
  row.className = `bm-row ${variant}`;
  const lab = document.createElement("div");
  lab.className = "bm-row-label";
  lab.textContent = label;
  row.appendChild(lab);
  return row;
}

function _bmStrip() {
  const s = document.createElement("div");
  s.className = "bm-strip";
  return s;
}

// WP-B3: owned membership (id OR lowercased name) - the SAME test _dsIcon uses.
function _bmIsOwned(r, ownedSet) {
  const id = (r && (r.id != null ? r.id : r.item_id)) || "";
  const name = (r && (r.name || r.item_name)) || "";
  return !!(ownedSet && (ownedSet.has(String(id))
            || ownedSet.has(String(name).toLowerCase())));
}

// WP-B3: stable owned-first partition (sort-left). Owned items move to the front
// preserving each sub-list's order, so the plan order of the unowned tail stays
// intact (NOT a full re-sort).
function _bmPartitionOwned(rows, ownedSet) {
  const owned = [];
  const rest = [];
  rows.forEach((r) => (_bmIsOwned(r, ownedSet) ? owned : rest).push(r));
  return owned.concat(rest);
}

function _bmEmptyStrip(msg) {
  const s = _bmStrip();
  s.classList.add("bm-empty");
  s.textContent = msg;
  return s;
}

// S144-U-756: the words a screen reader hears for a build row that paints no
// item and no line ("Meta Build, group, No items"), drawn nowhere: a clipped
// 1 px box (build_module.css .bm-sr), a sibling of the strip so the blank
// strip stays :empty and keeps its 46 px reserve.
function _bmEmptyNote() {
  const s = document.createElement("span");
  s.className = "bm-sr";
  s.textContent = "No items";
  return s;
}

// Render the Row3 knob strip: four inputs (armor / MR / budget / fight-length)
// driving a debounced /api/ds-knobs re-fetch through the reused ds_knobs data
// layer. Knob state persists in _BM_KNOBS across rebuilds, so a natural
// sig-change repaint repopulates the input values (a deliberate set is not lost).
// BATCH A (2026-07-06): UNUSED - the FIGHT MODEL knob row was dropped from the
// build module per the operator EXAMPLE (the full ds-knobs card at csv-ds-knobs
// remains the fight-model surface). Retained (not deleted) to keep the diff
// focused; a follow-up cleanup can prune this + _bmKnobsFor/_bmNumOrNull/_BM_KNOBS.
function _renderBmKnobs(rowEl, champ, mode, items, level) {
  const knobs = _bmKnobsFor(champ || "");
  const lvl = level || _BM_KNOB_LEVEL;
  if (champ) fetchDsKnobs(champ, mode, items, knobs, lvl, null);
  const cached = champ ? getCachedDsKnobs(champ, mode, items, knobs, lvl) : null;
  const auto = (cached && cached.knobs) ? cached.knobs : {};
  const defs = [
    { id: "bm-armor",  key: "armor",        label: "Enemy armor",
      ph: auto.target_armor != null ? `auto ${auto.target_armor}` : "auto" },
    { id: "bm-mr",     key: "mr",           label: "Enemy MR",
      ph: auto.target_mr != null ? `auto ${auto.target_mr}` : "auto" },
    { id: "bm-budget", key: "budget",       label: "Gold cap",  ph: "none" },
    { id: "bm-fight",  key: "fight_length", label: "Fight (s)", ph: "auto" },
  ];
  const strip = document.createElement("div");
  strip.className = "bm-knob-strip";
  defs.forEach((d) => {
    const lab = document.createElement("label");
    lab.className = "bm-knob";
    const span = document.createElement("span");
    span.textContent = d.label;
    const inp = document.createElement("input");
    inp.type = "number";
    inp.id = d.id;
    inp.placeholder = d.ph;
    const v = knobs[d.key];
    inp.value = (v === null || v === undefined) ? "" : v;
    inp.addEventListener("input", () => {
      knobs[d.key] = _bmNumOrNull(inp.value);
      if (_bmKnobsDebounce) clearTimeout(_bmKnobsDebounce);
      _bmKnobsDebounce = setTimeout(() => {
        if (champ) fetchDsKnobs(champ, mode, items, knobs, lvl, null);
      }, 350);
    });
    lab.appendChild(span);
    lab.appendChild(inp);
    strip.appendChild(lab);
  });
  rowEl.appendChild(strip);
}

// State -> visual descriptor for the Row1 icon badge. ``owned`` keeps the
// existing OWNED overlay (handled in _dsIcon by ownedSet), so it is omitted
// here. ``future`` greys the icon; next/swap/partial get a colored band.
// S144-U-602: ``label`` is the band word (the .bm-state band, --fs-xs, inside
// the 44px icon); ``name`` is the full word the accessible name carries.
// "PARTIAL" measures 59px at 16px Lato 700, wider than the 48px cell, so the
// band reads PART. The band ink lives in build_module.css by data-bm-state;
// ``color`` stays here for the icon's 2px state border.
const _BUILD_PLAN_BADGE = {
  next:    { label: "NEXT", name: "next",    color: "#6cf" },
  swap:    { label: "SWAP", name: "swap",    color: "#f59e0b" },
  partial: { label: "PART", name: "partial", color: "#9aa0b5" },
};

// s171: opt-OUT (was opt-in). Active Match is the default in-game
// surface - it renders coach action/immediate/objective/next + DS
// live rerank + the static map with enemy dots. Operator opts OUT via
// ``?am=0`` or ``localStorage.activeMatch === '0'`` to fall back to
// the legacy MAP STATE / RIGHT NOW / NEXT / STATS panels in last-match.
export function activeMatchEnabled() {
  try {
    if (typeof location !== "undefined" && location.search) {
      if (location.search.includes("am=0")) {
        try { localStorage.setItem("activeMatch", "0"); } catch (_) {}
        return false;
      }
      if (location.search.includes("am=1")) {
        try { localStorage.setItem("activeMatch", "1"); } catch (_) {}
        return true;
      }
    }
    const stored = localStorage.getItem("activeMatch");
    if (stored === "0") return false;   // explicit opt-out
    return true;                         // default ON
  } catch (_) {
    return true;
  }
}

// Build-pane body render (extracted 2026-06-28, flicker fix). Previously this ran
// inline in renderActiveMatch and wiped + rebuilt the pane on EVERY state tick
// (~1-2s), so the DS item icons + THREATS damage-mix donuts were destroyed and
// re-fetched each tick - a visible on/off flicker in the overlay build set. Now it
// dedups on a signature of everything the pane paints from (mirrors
// renderOverlayDsControls' _ovdsSig): unchanged -> keep the already-painted nodes
// (no flicker); changed -> rebuild once. _maybeRefreshDsPicks still runs every
// tick (it owns the 4s rerank cooldown), and the DS target-stats caption is part
// of the sig, so enemy itemization shifts still refresh the pane + its donuts.
// Pure guard for the BUILD-panel anti-flicker (2026-06-29). Returns true when
// there is nothing REAL to draw this tick (no live picks AND no meta order) BUT
// the pane already holds a good render - in which case the caller keeps the last
// paint instead of swapping the items out. champion alone (with empty picks +
// meta) only yields the "waiting for live plan..." / "loading standard build..."
// placeholders, so a transient empty-data tick must NOT replace real item icons
// with placeholders (operator: the panel "randomly hides then comes back" - the
// items vanish for a tick). First paint (no content yet) returns false so the
// placeholder state still renders; game-end hides the whole active-match surface
// upstream so this never wedges stale items post-match. Exported for the test.
export function _shouldRetainBuild(champion, picksLen, metaLen, hasContent) {
  const nothingToPaint = !picksLen && !metaLen;
  return nothingToPaint && !!hasContent;
}

// S144-U-215 (queue defect B#3): the hasContent the guard above takes. Only a
// paint _renderAmBuildBody itself made (it stamps data-am-build-sig) is a "good
// render" worth keeping. The index.html scaffold line ("DS engine ranks + owned
// items list will render here mid-game.") is content too, and counting it kept
// that line on screen for the whole game whenever the DS rerank, the Meta order
// and the Ultimate order were all empty - measured on the ?ui_mock=1&mode=complete
// finished build at 31:20, dashboard and overlay. Exported for the test.
export function _amBuildPainted(el) {
  return !!(el && el.innerHTML && el.dataset && el.dataset.amBuildSig !== undefined);
}

// S144-U-679: the BUILD pane's empty line. Its picks and orders are keyed on the
// coach row's champion, and a row the server marks coaching_disabled (the mode's
// live coaching is off by policy, dashboard/_state_builder.py
// _mark_policy_disabled) is the neutral placeholder with no champion, so nothing
// will ever land: "waiting for live data..." was false for the whole game. Only
// the literal true counts. _amBuildEmptyKind names the line a row would get; it
// is stamped on the pane (data-am-build-empty) so the retain guard can tell the
// two lines apart.
export function _amBuildEmptyKind(p) {
  return (p && p.coaching_disabled === true) ? "off" : "waiting";
}

// S144-U-679: the line itself, or null when none is drawn. "off" shows whenever
// the BUILD module is not drawn: owned items alone draw nothing in the pane (no
// module without a champion), and they resolve only once the items index lands,
// so keying "off" on them made the line depend on load timing.
// S144-U-680: the same holds for "waiting". Keyed on the owned names, a row
// with no champion read "waiting" when painted before the items index landed
// (and the retain guard kept it) but drew a status-less pane when painted
// after. "Waiting" is still true once the names resolve - the picks and
// orders arrive with the coach's champion - so it shows whenever the module
// is not drawn; with a drawn module it keeps its old condition (no picks and
// no owned items).
export function _amBuildEmptyLine(p, drawsModule, hasPicksOrOwned) {
  if (_amBuildEmptyKind(p) === "off") {
    return drawsModule ? null : ["BUILD", "off - live coaching is disabled", "off"];
  }
  return (drawsModule && hasPicksOrOwned)
    ? null : ["BUILD", "waiting for live data...", "waiting"];
}

// S144-U-679: the hasContent the retain guard takes. A paint that is only the
// empty line is kept only while it is still the right one: a policy flip either
// way (waiting -> off, off -> waiting) repaints instead of keeping the stale line.
// Every other paint is retained exactly as _amBuildPainted says.
export function _amBuildRetainable(el, p) {
  if (!_amBuildPainted(el)) return false;
  const shown = el.dataset.amBuildEmpty;
  return !shown || shown === _amBuildEmptyKind(p);
}

// S144-U-215: the Daemon Slayer row's text when it has no pick to show. Six
// inventory items is the finished build the coach stops ranking for
// (active_match_complete.json: daemon_slayer_picks [] at six items), so the row
// says so instead of a bare label over a blank strip. Fewer items: "" - the
// strip stays blank and holds its height (a fetch may still land; never a stuck
// "loading..." string). The caller passes _amLiveclientOwnedIds(lc).length:
// the server owned_item_ids drop trinkets and consumables (an undercount shows
// no line) and the roster path drops slot >= 6, but the coach items_display
// fallback can carry the trinket (5 items + trinket = 6), so it never counts -
// not when no liveclient block is present, and not when one is present but the
// server could not match the active player (S144-U-216).
export function _bmLiveEmptyText(ownedCount) {
  return (Number(ownedCount) || 0) >= 6 ? "All six item slots full" : "";
}

// BATCH A (2026-07-06): the in-game BUILD module reshaped to three NAMED,
// family-safe build rows - "Daemon Slayer" (live adaptive DS order), "Meta
// Build" (archetype / popular order) and "Ultimate Build" (DS-optimal, family-
// deduped). These pure helpers assemble + family-dedupe the rows; the DOM render
// (_renderAmBuildBody) consumes them. Exported for active_match_buildrows.test.mjs.
// See docs/UI_OVERLAY_REDESIGN_SPEC_2026-07-06.md (BATCH A).
const _BM_SLOT_CAP = 7;

// Compose the three NAMED build rows from their (already family-safe) sources.
// Each row carries at most _BM_SLOT_CAP items; an empty / missing source yields
// items:[] (NOT a stuck-placeholder flag - the blank-meta fix, so META fills in
// the moment its fetch lands instead of wedging on "loading standard build...").
export function _bmComposeRows({ live, meta, ultimate } = {}) {
  const cap = (arr) => (Array.isArray(arr) ? arr.slice(0, _BM_SLOT_CAP) : []);
  return [
    { label: "Daemon Slayer", items: cap(live) },
    { label: "Meta Build", items: cap(meta) },
    { label: "Ultimate Build", items: cap(ultimate) },
  ];
}

// Collapse a raw DS-optimal delta list to ONE item per unique family (drops the
// 2nd / 3rd Last-Whisper etc.), preserving input order so the highest-delta
// member - which the caller sorts first - is the one kept. familyById maps an
// item-id string to its unique-family key (the engine no-double rule is
// authoritative; there is NO client family-literal map - the family-safe order[]
// supplies the mapping). A null / absent familyById is a fail-open passthrough
// (never blanks the row).
export function _bmFamilyDedupe(rawOptimal, familyById) {
  const rows = Array.isArray(rawOptimal) ? rawOptimal : [];
  if (!familyById) return rows.slice();
  const seen = new Set();
  const out = [];
  for (const r of rows) {
    const id = String((r && (r.item_id != null ? r.item_id : r.id)) || "");
    const fam = familyById[id];
    if (fam) {
      if (seen.has(fam)) continue;
      seen.add(fam);
    }
    out.push(r);
  }
  return out;
}

// S144-U-368: BUILD pane element -> the newest [p, ctx, lc, ownedIds] it was
// rendered with (weak: a pane that leaves the page takes its entry along).
// S144-U-369: only inputs that paint - a tick the retain-last-good guard
// keeps the pane through is not recorded.
const _AM_BUILD_LATEST = new WeakMap();

// S144-U-607: the recipe table behind the owned-component count (_dsIcon,
// componentProgress) lands ASYNC (items_index.js rc:recipes-ready), and the
// signature below holds no recipe input, so a pane painted before it landed
// kept no count, ring or "components owned" name until some other input
// moved the sig. Once the table lands, repaint every BUILD pane on the page
// from its newest inputs (the _bmReRender path; focus is carried by the
// render itself). Wired once, on the first render.
// S144-U-608: the items NAME index (rc:items-ready) is the same gap for a
// name-only inventory: with no liveclient ids, _amOwnedItemIds resolves the
// coach's display names through ITEMS, so a render before the index landed
// held no owned ids (no count, and the sig held only the names). On that
// event the owned ids are re-resolved from the newest inputs before the
// repaint; the sig now carries the ids too (oi, below).
let _amRecipesWired = false;
function _amRepaintBuildPanes(reresolveOwned) {
  document.querySelectorAll("[data-am-build-sig]").forEach((build) => {
    const latest = _AM_BUILD_LATEST.get(build);
    if (!latest) return;
    const [p, ctx, lc, ownedIds] = latest;
    build.dataset.amBuildSig = "";
    _renderAmBuildBody(build, p, ctx, lc,
      reresolveOwned ? _amOwnedItemIds(p, lc) : ownedIds);
  });
}
function _wireAmRecipesReady() {
  if (_amRecipesWired || typeof document === "undefined" || !document
      || typeof document.addEventListener !== "function"
      || typeof document.querySelectorAll !== "function") return;
  _amRecipesWired = true;
  document.addEventListener("rc:recipes-ready", () => _amRepaintBuildPanes(false));
  document.addEventListener("rc:items-ready", () => _amRepaintBuildPanes(true));
}

export function _renderAmBuildBody(build, p, ctx, lc, ownedIds) {
  _wireAmRecipesReady();
  // s170 step 2: per-tick rerank. Coach-emitted picks (state.daemon_slayer_picks)
  // are the fallback; the live rerank goes through /api/ds-preview every 4s when
  // champion/mode/level/items change. Live rerank wins when available.
  const champion = p.champion || "";
  const mode     = (ctx && ctx.mode) ? String(ctx.mode).toUpperCase() : "SR";
  const level    = parseInt(p.level || 0, 10) || 1;
  // ownedIds are numeric-id strings; the OWNED overlay matches by id OR lowercased
  // name so DS rows light up regardless of which currency they carry.
  const ownedNames = _amOwnedItemNames(p, ownedIds);
  const ownedSet = new Set(ownedIds.map(String));
  // S144-U-216: the full-inventory line counts only the liveclient block's own
  // ids, never the name-resolved fallback the caller may have passed.
  const liveOwnedCount = _amLiveclientOwnedIds(lc).length;
  ownedNames.forEach((o) => ownedSet.add(String(o || "").toLowerCase()));
  const livePicks  = _maybeRefreshDsPicks(champion, mode, level, ownedIds);
  const coachPicks = Array.isArray(p.daemon_slayer_picks) ? p.daemon_slayer_picks : [];
  const picks = (livePicks && livePicks.length) ? livePicks : coachPicks;
  // WP-C5: adaptive build-plan item states for the Row1 icon badges. Non-
  // blocking; null until the first /api/build-plan POST resolves (icons just
  // render without a state pip until then).
  // R102: send the live enemy champion NAMES so the backend resolves the enemy
  // profile and returns counter_hints. R103: also send each enemy's OWNED item
  // ids (index-aligned with the names) so the backend can compute situational
  // counter-build hints (C4/C5) and an enemy PURCHASE re-fires the plan. The
  // guard preserves the lc-absent behavior (_extractBpEnemies is itself fail-
  // soft, so {names:[],items:[]} == an absent roster -> honest COUNTER hide).
  const _hasRoster = lc && Array.isArray(lc.allPlayers) && lc.allPlayers.length;
  const _bpMyTeam = _hasRoster ? _resolveMyTeam(lc) : null;
  const _bpRoster = _hasRoster
    ? _extractBpEnemies(lc.allPlayers, _bpMyTeam)
    : { names: [], items: [] };
  // C2 (2026-07-16): my-team owned item ids for the antiheal counter-hint
  // de-dup (an ally Grievous item suppresses the chip). Fail-soft [].
  const _bpAllyItems = _hasRoster
    ? _extractBpAllyItems(lc.allPlayers, _bpMyTeam)
    : [];
  // C3 fed (2026-07-17): per-enemy scoreboard rows + levels, index-aligned with
  // _bpRoster.names (same enemy filter). Empty off a roster -> the POST omits
  // the fields (byte-identical) and the fed chip stays dark.
  const _bpStats = _hasRoster
    ? _extractBpEnemyStats(lc.allPlayers, _bpMyTeam)
    : { scores: [], levels: [] };
  const planStates = _maybeRefreshBuildPlan(
    champion, mode, level, ownedIds, _bpRoster.names, _bpRoster.items,
    _bpAllyItems, _bpStats.scores, _bpStats.levels,
  ) || {};
  // WP-B2 Row2 META feed - the static standard ordered build.
  const metaOrder  = _maybeRefreshBuildOrder(champion, mode, level, ownedIds) || [];
  // BATCH A Row3 ULTIMATE feed - the from-scratch DS-optimal endgame build.
  const ultimateOrder = _maybeRefreshUltimateOrder(champion, mode) || [];
  // BATCH A item-conflict fix: family-dedupe the LIVE (Daemon Slayer) picks for
  // display. Family authority = the engine unique_passive_key forwarded as
  // ``family`` on each ds-preview row, backfilled from the family-safe
  // build-order rows' locked_family (NO client family-literal map - the engine
  // no-double rule is authoritative). Fail-open: no family data -> passthrough
  // (never blanks the row). Collapses two Last-Whisper (LDR + Mortal Reminder +
  // Serylda) to one before display.
  const _familyById = {};
  metaOrder.concat(ultimateOrder).forEach((r) => {
    const id = String((r && (r.item_id != null ? r.item_id : r.id)) || "");
    const fam = (r && (r.locked_family || r.family)) || "";
    if (id && fam) _familyById[id] = fam;
  });
  (Array.isArray(picks) ? picks : []).forEach((r) => {
    const id = String((r && (r.item_id != null ? r.item_id : r.id)) || "");
    const fam = (r && r.family) || "";
    if (id && fam) _familyById[id] = fam;
  });
  const dedupedPicks = _bmFamilyDedupe(
    picks, Object.keys(_familyById).length ? _familyById : null);

  // Retain-last-good guard (2026-06-29): a transient tick can deliver an empty
  // coach payload mid-game (no champion - e.g. the :8891 WS push of a momentarily
  // stale coaching file, or a mode blip). Without this the sig changes,
  // innerHTML is wiped (below), and the `picks||metaOrder||champion` module block
  // is skipped, so the BUILD panel blanks for a tick then returns (operator-
  // reported random flicker). When there is nothing to draw but the pane already
  // holds a good render, keep it - game-end hides the whole active-match surface
  // upstream, so this never wedges a stale pane after the match.
  if (_shouldRetainBuild(champion, picks.length,
        metaOrder.length || ultimateOrder.length, _amBuildRetainable(build, p))) {
    return;
  }
  // S144-U-368: the newest inputs this pane was handed (a signature
  // short-circuit below included); _bmReRender renders from them, never from
  // the inputs of the render that built it. S144-U-369: recorded only past
  // the guard above - a retained empty tick recorded here made a wedge
  // action right after it re-render from nothing, the guard kept the pane,
  // and the chosen override did not show until the next good tick.
  _AM_BUILD_LATEST.set(build, [p, ctx, lc, ownedIds]);
  // RM-1515: one more finished item ends a DEFER. Unread while the cost table
  // or the inventory is missing, or items owned all along would look new.
  if (ITEM_COSTS.ready && ownedIds.length) noteCompletedItems(_amCompletedItemCount(ownedIds));

  // s171.6 defensive state + the enemy roster feed both the render AND the sig.
  const threat = _DS_RERANK.lastThreat;
  const defensive = _DS_RERANK.lastDefensive;
  // S144-U-1071: the THREATS strip as drawn - who is on it (nobody until my
  // team is known) and the items each damage donut is asked for.
  const threatKey = _amThreatEnemies(lc).map((pl) => [
    _amLiveChampSlug(pl), _amStrOr(pl.championName), _amThreatItemIds(pl).sort()]);
  // Idempotency signature - the full set of inputs the pane paints from. The
  // target-stats caption (_dsTargetStatsCaption) reflects enemy itemization, so a
  // meaningful item buy changes the sig and refreshes the donuts; idle ticks do
  // not, so the resolved icon/donut <img> nodes persist (no flicker).
  const sig = JSON.stringify({
    // BATCH A: the DISPLAYED (family-deduped) LIVE picks - a dedupe drop repaints.
    // S144-U-1071: with the "+N" and unit each pick shows, so a rerank that
    // keeps the order still repaints the figures (a change under +1 does not).
    p: dedupedPicks.slice(0, 7).map((r) => [
      (r && (r.id != null ? r.id : (r.item_id != null ? r.item_id : r.name))) || r,
      r ? _dsDeltaText(r) : "", r ? scorerUnit(r.scorer) : ""]),
    c: _dsTargetStatsCaption(),
    o: ownedNames,
    // S144-U-216: the liveclient-sourced count drives the empty LIVE row's
    // "All six item slots full" line; a change repaints it even when the
    // display names (o) stay the same.
    lo: liveOwnedCount,
    // S144-U-608: the owned ids the owned test and the recipe count read
    // (ownedSet). A name-only inventory resolves them once the items index
    // lands, with the names (o) unchanged.
    oi: ownedIds.map(String),
    // WP-B2: Row2 META order ids, so a standard-build change repaints the strip.
    m: metaOrder.slice(0, 7).map((r) => (r && (r.item_id != null ? r.item_id : r.id)) || ""),
    // BATCH A: Row3 ULTIMATE order ids, so the from-scratch build change repaints.
    u: ultimateOrder.slice(0, 7).map((r) => (r && (r.item_id != null ? r.item_id : r.id)) || ""),
    t: threat ? [threat.summary, threat.burst_threat, threat.ad_threat, threat.ap_threat] : 0,
    d: Array.isArray(defensive)
      ? defensive.slice(0, 3).map((r) => (r ? [r.item_id, r.name, r.category, r.reason] : r)) : 0,
    e: threatKey,
    // WP-C5: per-pick build-plan state, so a state transition (e.g. an item
    // becoming NEXT or flipping to SWAP) refreshes the strip's badges.
    bp: dedupedPicks.slice(0, 7).map((r) => {
      const id = (r && (r.id != null ? r.id : r.item_id)) || "";
      return planStates[String(id)] || "";
    }),
    // R102: counter_hints fingerprint, so an async counter-hints land - or a
    // criterion flipping satisfied - repaints the pane instead of waiting for
    // an unrelated input to churn the sig. S144-U-1071: every field the chip
    // draws; "fed Zed 5/1" stayed up after Zed went 9/1.
    ch: Array.isArray(_BUILD_PLAN.counterHints)
      ? _BUILD_PLAN.counterHints.map((h) => (h
        ? [h.criterion, !!h.satisfied, h.severity, h.label, h.detail] : 0))
      : 0,
    // S144-U-679: the empty line's kind (off vs waiting), so a policy flip
    // repaints a pane that otherwise draws from the same empty inputs.
    cd: _amBuildEmptyKind(p),
  });
  // Short-circuit ONLY when the sig matches AND the DOM still holds content. The
  // innerHTML guard is the R27 reshow fix (test_render_dedup_reshow): if an outer
  // hide-path clears innerHTML while the sig stays stamped, a bare sig check would
  // early-return and leave the pane visible-but-empty until data changed.
  if (build.dataset.amBuildSig === sig && build.innerHTML) return; // unchanged + intact - no flicker
  build.dataset.amBuildSig = sig;

  // S144-U-359: a focused SHAPER stepper would be detached by the wipe below
  // and focus would fall to <body> mid-game. Key it now (its accessible name),
  // hand it back once the new strip is attached. Focus outside the pane, or
  // on anything but a stepper, yields no key and is never moved.
  const shaperFocus = (typeof document !== "undefined" && build.contains(document.activeElement))
    ? shaperFocusKey(document) : null;
  // S144-U-361: the same for a focused Daemon Slayer item icon (the radial's
  // menu button), keyed by its item id and its position in the row.
  const itemFocus = (typeof document !== "undefined") ? radialFocusKey(build, document) : null;
  // S144-U-598: and for a focused DEFENSE tile (a Tab stop since S144-U-598).
  const defFocus = (typeof document !== "undefined") ? _defFocusKey(build, document) : null;
  // S144-U-751: and the icon a WP-D1 item card is up (or pending) for, so the
  // card is handed to its rebuilt icon instead of left over a removed one.
  const tipKey = itemTipKey(build);
  // The SHAPER row of the module built below, if one is; the focus hand-back
  // waits for the end of the rebuild (S144-U-375, at the bottom).
  let shaperHost = null;

  build.innerHTML = "";
  delete build.dataset.amBuildEmpty; // S144-U-679: re-stamped below if empty

  // WP-D2: re-render hook for the right-click radial - clears the idempotency
  // sig and repaints so an operator override (shift/defer/keep/silence) shows at
  // once. S144-U-368: it renders from the pane's NEWEST inputs
  // (_AM_BUILD_LATEST), not the ones this render closed over: the ring keeps
  // the hook it opened with across a repaint under it (S144-U-363), and a
  // wedge action after a repaint that carried a buy rendered the bought item
  // unowned again until the next tick.
  const _bmReRender = () => {
    build.dataset.amBuildSig = "";
    const latest = _AM_BUILD_LATEST.get(build) || [p, ctx, lc, ownedIds];
    _renderAmBuildBody(build, ...latest);
  };

  // BATCH A (2026-07-06): the in-game BUILD module reshaped to three NAMED,
  // family-safe build rows via the tested _bmComposeRows helper - "Daemon Slayer"
  // (live adaptive, family-deduped), "Meta Build" (ordered given owned) and
  // "Ultimate Build" (from-scratch DS-optimal endgame), followed by the SHAPER
  // counters. The old "BUILD" title bar (overlay.css) + the FIGHT MODEL knob row
  // are dropped per the operator EXAMPLE (the full knobs card still lives at
  // csv-ds-knobs). An empty source renders an empty (fillable) row - NOT a stuck
  // "loading standard build..." placeholder (the blank-meta fix). target_stats
  // still feeds the sig above, so an enemy itemization shift refreshes the pane.
  if (dedupedPicks.length || metaOrder.length || ultimateOrder.length || champion) {
    const mod = document.createElement("div");
    mod.className = "bm-module";

    const _BM_ROW_VARIANT = {
      "Daemon Slayer":  "bm-live",
      "Meta Build":     "bm-meta",
      "Ultimate Build": "bm-ult",
    };
    const rows = _bmComposeRows({
      live: dedupedPicks,
      meta: metaOrder,
      ultimate: ultimateOrder,
    });
    rows.forEach((rowDef) => {
      const variant = _BM_ROW_VARIANT[rowDef.label] || "";
      const isLive = variant === "bm-live";
      const rowEl = _bmRow(variant, rowDef.label);
      // S144-U-750: each build row is one group named by its label's DOM
      // words ("Daemon Slayer", never the CSS upper case), so a screen reader
      // hears which row an item button is in; the painted label is that name
      // and is not read a second time.
      rowEl.setAttribute("role", "group");
      rowEl.setAttribute("aria-label", rowDef.label);
      rowEl.firstChild.setAttribute("aria-hidden", "true");
      if (rowDef.items.length) {
        const strip = _bmStrip();
        // Mark every build strip an interactive zone so the in-game overlay
        // (rc-shell click-through) captures the cursor here - the right-click
        // radial + meta cycle are otherwise unreachable in PASSIVE
        // (clickthrough_zones.js ZONE_SELECTOR).
        strip.setAttribute("data-rc-zone", "");
        // LIVE applies the operator's per-item overrides BEFORE the owned-first
        // partition (a reorder survives the 4s rerank); Meta/Ultimate are static.
        // filterSilenced: MUTE drops the item from the LIVE rows entirely
        // (operator 2026-07-11), applied after the reorder; the static Meta/
        // Ultimate reference rows are not filtered.
        const seq = isLive
          ? _bmPartitionOwned(filterSilenced(applyItemOverrides(rowDef.items)), ownedSet)
          : _bmPartitionOwned(rowDef.items, ownedSet);
        let nextFlag = false;
        seq.forEach((r) => {
          const id = (r && (r.id != null ? r.id : r.item_id)) || "";
          const isNext = !_bmIsOwned(r, ownedSet) && !nextFlag;
          if (isNext) nextFlag = true;
          // LIVE keeps its real +Ndps deltas + the right-click radial (steers the
          // adaptive plan); Meta/Ultimate are static reference builds (noDelta, no
          // radial - a "+0" on every static item was operator-reported 2026-06-29).
          const opts = isLive
            ? { bm: true, next: isNext, onOverride: _bmReRender }
            : { bm: true, next: isNext, noDelta: true };
          const planState = isLive ? (planStates[String(id)] || "") : "";
          strip.appendChild(_dsIcon(r, ownedSet, planState, opts));
        });
        // Meta-row right-click archetype-cycle removed (LEDGER 823) - both the
        // Meta and Ultimate rows now always render the server-default scorer.
        rowEl.appendChild(strip);
      } else {
        // Reserve the strip height so the row does not reflow when its fetch
        // lands (no-reflow-on-absence); blank, NOT a stuck "loading..." string.
        // S144-U-215: an empty LIVE row beside a full inventory says so
        // (_bmLiveEmptyText) in the same reserved height (build_module.css).
        const emptyText = isLive ? _bmLiveEmptyText(liveOwnedCount) : "";
        rowEl.appendChild(emptyText ? _bmEmptyStrip(emptyText) : _bmStrip());
      }
      // S144-U-756: a row whose strip holds nothing (an empty source, or a
      // Daemon Slayer row whose every item is muted) is not an empty named
      // group: it says "No items". A strip with icons or a line says its own.
      if (!rowEl.lastChild.childNodes.length) rowEl.appendChild(_bmEmptyNote());
      mod.appendChild(rowEl);
    });

    // SHAPER: interactive DMG / SURV / UTIL emphasis counters. renderShaperStrip
    // marks its own strip a data-rc-zone (in-game clickability - the dead-counter
    // fix) and lays the three counters left-to-right with labels below.
    const shaperRow = _bmRow("bm-shaper", "SHAPER");
    renderShaperStrip(shaperRow, champion, mode);
    mod.appendChild(shaperRow);

    build.appendChild(mod);
    shaperHost = shaperRow;
  }
  // OWNED text row removed on the overlay (operator 2026-06-30: not needed -
  // the per-icon OWNED overlay badge + sort-left already convey ownership).
  // ownedNames/ownedSet stay computed above (they drive the icon overlay +
  // partition), this only drops the redundant text line. Visual-only.
  // s171.6: defensive-pick row. Renders only when the enemy team's threat crosses
  // the "worth recommending defense" line (burst>=5 OR ad>=7 OR ap>=7).
  if (threat && Array.isArray(defensive) && defensive.length) {
    const bt = +threat.burst_threat || 0;
    const at = +threat.ad_threat || 0;
    const pt = +threat.ap_threat || 0;
    const surface = (bt >= 5) || (at >= 7) || (pt >= 7);
    if (surface) {
      const defLabel = `DEFENSE - ${threat.summary || "threat detected"}`;
      // S144-U-283: each trailing data section (eyebrow + strip) carries one
      // data-ovx-drop key, so the overlay fit (overlay_layout._fitDropGroups)
      // drops it WHOLE, last section first, when the capped widget cannot hold
      // it - instead of the widget clip slicing it. Inert on the dashboard.
      const defLine = _line(defLabel, "");
      defLine.dataset.ovxDrop = "defense";
      build.appendChild(defLine);
      const defStrip = document.createElement("div");
      defStrip.dataset.ovxDrop = "defense";
      defStrip.style.cssText = "display:flex;gap:8px;flex-wrap:wrap;margin-bottom:8px;";
      defensive.slice(0, 3).forEach((r) => {
        defStrip.appendChild(_defIcon(r, ownedSet));
      });
      build.appendChild(defStrip);
    }
  }
  // R102: COUNTER row - situational counter-build hints from /api/build-plan's
  // counter_hints (resist / antiheal / fed / hp_vs_pen / pen_type / tenacity).
  // Honest no-data hide: only render when the cached array is non-empty. A tick
  // with no enemy profile (or the mock server) returns [] -> null cache -> the
  // row is absent entirely (no reserved slot). Each chip flags satisfied (met)
  // vs gap (buy toward it); high severity gets a stronger border.
  const _ch = (_BUILD_PLAN && Array.isArray(_BUILD_PLAN.counterHints)) ? _BUILD_PLAN.counterHints : null;
  if (_ch && _ch.length) {
    const cLine = _line("COUNTER", "");
    cLine.dataset.ovxDrop = "counter"; // S144-U-283, see DEFENSE above
    build.appendChild(cLine);
    const cStrip = document.createElement("div");
    cStrip.className = "counter-strip";
    cStrip.dataset.ovxDrop = "counter";
    _ch.forEach((h) => cStrip.appendChild(_counterChip(h)));
    build.appendChild(cStrip);
  }
  // UX-2: THREATS strip - per-enemy portrait + inline damage-mix donut. Skips
  // when liveclient/enemies are absent or in shared-vision modes.
  // S144-U-218: the roster comes from _amThreatEnemies, which lists nobody when
  // my team is unresolved (it used to list the whole lobby, me and my duo too).
  if (lc && Array.isArray(lc.allPlayers) && lc.allPlayers.length) {
    const enemies = _amThreatEnemies(lc);
    if (enemies.length) {
      const tLine = _line("THREATS", "");
      tLine.dataset.ovxDrop = "threats"; // S144-U-283, see DEFENSE above
      build.appendChild(tLine);
      const strip = document.createElement("div");
      strip.className = "threat-strip";
      strip.dataset.ovxDrop = "threats";
      // S144-U-390: a list of enemy rows (portrait + named damage-mix donut).
      // No name of its own: the THREATS eyebrow just above is read once.
      strip.setAttribute("role", "list");
      strip.style.cssText = "display:flex;gap:10px;flex-wrap:wrap;margin-bottom:8px;align-items:center;";
      enemies.forEach((pl) => strip.appendChild(_threatRow(pl, mode, level)));
      build.appendChild(strip);
    }
  }
  // Empty pane shouldn't be blank - surface that we're waiting, or, on a
  // policy-off row, that nothing is coming (S144-U-679).
  const emptyLine = _amBuildEmptyLine(p,
    !!(dedupedPicks.length || metaOrder.length || ultimateOrder.length || champion),
    !!(picks.length || ownedNames.length));
  if (emptyLine) {
    build.appendChild(_line(emptyLine[0], emptyLine[1]));
    build.dataset.amBuildEmpty = emptyLine[2];
  }
  // S144-U-375: hand focus back only now that the whole body is rebuilt.
  // focus() lays the page out; run right after the module (before DEFENSE /
  // COUNTER / THREATS came back) it saw a short body, and the dashboard
  // pane's scroller (.am-pane-build) clamped its scrollTop for good - a
  // keyboard user scrolled down lost their place on every repaint.
  if (shaperHost) {
    if (shaperFocus) restoreShaperFocus(shaperHost, shaperFocus);
    if (itemFocus) restoreRadialFocus(build, itemFocus);
    // S144-U-367: an open ring's item icon was rebuilt aria-expanded "false";
    // hand the ring its new icon so it says "true" again.
    syncRadialAnchor(build);
  }
  // S144-U-598: the DEFENSE row is built without the module too, so its
  // hand-back does not wait on shaperHost.
  if (defFocus) _restoreDefFocus(build, defFocus);
  // S144-U-751: last, after any focus hand-back re-armed its icon.
  if (tipKey) syncItemTipAnchor(build, tipKey);
}

// --- S134 T1: live game WITHOUT a :2999 feed (TFT / unresolved mode) ---------
//
// MEASURED 2026-10-25 in a live TFT match: TFT now runs as a standalone
// TFTClient process with NOTHING listening on :2999, so /api/state.liveclient
// stayed {} for the whole match; mode_key was "tft" only while the LCU
// champ-select retention held and fell to "client" after an RC restart. The
// CALL / BUILD / MAP panes are built on the League feed, so they painted SR
// scaffolding through the TFT game: "Drake spawns 5:00 - set up vision" (a B4
// live imperative the server failed to blank, because the game never looked
// live to it), the TOP/JG/MID/BOT ward strip, "0:00 - 0 VISIBLE - 0 MIA", the DS
// item build, and a 2 req/s /api/vision-state poll for a minimap TFT has not got.
//
// amLiveFallbackModel replaces that with an honest state. It never paints a coach
// imperative (action / immediate / econ / rolldown ...: B4 bans live directives,
// and those are what the stale SR payload carried). It paints DESCRIPTIVE TFT
// state when the payload carries it - stage_round (or stage + round), level, hp,
// gold, the tft_live_data shape tft/tft_live_analysis.py produces - as four
// fixed rows, so a partial tick keeps the geometry (no reflow on data absence).
// The producer's zero defaults (level 0, hp 0, stage_round "") are not data.

// Modes whose live state arrives through the League :2999 Live Client API -
// the existing render path owns them.
const _AM_FEED_MODES = new Set(["sr", "classic", "aram", "arena", "brawl"]);

// S144-U-718: one whole-number law for both screens - the overlay's intIn
// (overlay_tft.js). A fraction is no data, never rounded: a 0.4 HP lobby row
// read "out", a 1.6 standing "2nd", a 5.5 level "6".
function _amIntIn(v, lo, hi) {
  return tftIntIn(v, lo, hi);
}

// S144-U-717: the overlay's stage rule (overlay_tft.js stageOf), so both
// screens name the same stage and only one the game has; this used to paint
// any "N-M" string as given ("0-0", "12-34", "1-9").
function _amTftStage(p) {
  return tftStageOf(p);
}

// S134: the per-round board + lobby the backend serves for the standalone TFT
// client (coach.tft_board / coach.tft_players, from the client's
// TFTEoGStats.json - dashboard/_state_builder.py tft_coach_for_standalone).
// Untrusted file data: printable ASCII only, clipped, bounded counts.
function _amText(v, max) {
  if (typeof v !== "string") return null;
  const s = v.replace(/[^\x20-\x7e]/g, "").trim();
  return s ? s.slice(0, max) : null;
}

// A TFT board holds at most 10 units on the field (level 10) plus a few
// summons; 12 bounds a malformed file without dropping a real board.
const _AM_TFT_MAX_UNITS = 12;

function _amTftBoard(p) {
  const raw = Array.isArray(p.tft_board) ? p.tft_board : [];
  const out = [];
  for (const u of raw.slice(0, _AM_TFT_MAX_UNITS)) {
    if (!u || typeof u !== "object" || Array.isArray(u)) continue;
    const name = _amText(u.name, 24);
    if (!name) continue;
    const star = _amIntIn(u.star, 1, 4) || 1;
    // S144-U-795: the clip is the producer's own cap (clean_item_name, 40),
    // so a served game name ("Armor and Magic Resist Booster") is never cut;
    // the items line wraps, unclamped (S144-U-290).
    const items = (Array.isArray(u.items) ? u.items : [])
      .map((i) => _amText(i, 40)).filter(Boolean).slice(0, 3);
    out.push({ name, star, items });
  }
  return out;
}

function _amTftLobby(p) {
  const raw = Array.isArray(p.tft_players) ? p.tft_players : [];
  const out = [];
  let seenYou = false;
  for (const r of raw.slice(0, 8)) {
    if (!r || typeof r !== "object" || Array.isArray(r)) continue;
    // Unknown HP is null, never drawn as 0 / "out". S144-U-719: the HP pool
    // is 0..100, the one bound every other TFT HP reader holds (the overlay
    // chips, overlay_tft.js _lobby; tft/tft_placement.py local_hp;
    // tft/tft_coach_engine.py; the Post Game Review, S144-U-449). The old
    // 0..999 kept a 150 here while the overlay chip read the same row "-".
    const hp = _amIntIn(r.health, 0, 100);
    const place = _amIntIn(r.standing, 1, 8);
    // S144-U-720: a row with a placement keeps it whatever its HP ("-" when
    // unknown, as the overlay chip reads the same row); dropping it left a
    // placement gap and a lobby one player short. A row with neither (the
    // start-of-game file) carries no data and is skipped.
    if (hp === null && place === null) continue;
    const you = r.you === true && !seenYou;
    seenYou = seenYou || you;
    out.push({ place, hp, you });
  }
  // By placement (unknown last); within one placement alive by HP, then
  // unknown HP, then out - the overlay chips' order (overlay_tft.js _lobby).
  // Not trusting the producer's order.
  const rank = (r) => (r.hp === null ? 1 : r.hp === 0 ? 2 : 0);
  out.sort((a, b) => (a.place || 99) - (b.place || 99) || rank(a) - rank(b)
    || (b.hp || 0) - (a.hp || 0));
  return out;
}

const _AM_CLOCK_RE = /^\d{1,2}:\d{2}$/;

// "as of" game clock of the per-round file the board / HP / lobby come from
// (coach.tft_as_of.clock). The client rewrites that file at combat start and
// on eliminations only, so during planning these are the last combat's.
function _amTftAsOf(p) {
  const a = p.tft_as_of;
  if (!a || typeof a !== "object" || Array.isArray(a)) return null;
  return (typeof a.clock === "string" && _AM_CLOCK_RE.test(a.clock)) ? a.clock : null;
}

// S144-U-808: true when the served provenance block (coach.tft_live, stamped
// on every TFT envelope by dashboard/_state_builder.py from
// tft/tft_standalone.py tft_live_status) says the source is the standalone
// client with no Live Client API AND no per-round file yet (eog false) - its
// own line then reads "live data unavailable - vision only", so the strip
// values are screen reads, never "Live". eog true is a round file (board / HP
// from it), even when an older server sent no tft_as_of. A missing or
// malformed block is not provenance (false).
function _amTftVisionOnly(p) {
  const t = p.tft_live;
  if (!t || typeof t !== "object" || Array.isArray(t)) return false;
  return t.live_api === false && t.eog === false && t.source === "tft_standalone";
}

// S144-U-812: true when the served block is tft_live_status's "none" branch
// (no in-game TFT phase or no standalone client seen by the server). Reached
// mid-match when the LCU agent's phase blinks out (amStickyPhase holds
// InProgress, health.tft_mode keeps mode_key "tft"): the server then serves the
// RAW TFT coach file - no standalone fill, no as-of - so its values are the
// last saved read, never "Live". A missing or malformed block is not
// provenance (false).
function _amTftNoSource(p) {
  const t = p.tft_live;
  if (!t || typeof t !== "object" || Array.isArray(t)) return false;
  return t.live_api === false && t.source === "none";
}

// 1 -> "1st", 2 -> "2nd" ... 8 -> "8th".
export function amOrdinal(n) {
  const v = _amIntIn(n, 1, 8);
  if (v === null) return "-";
  return v + (v === 1 ? "st" : v === 2 ? "nd" : v === 3 ? "rd" : "th");
}

/**
 * Pure model for the Active Match panes during a live game that has no :2999
 * feed. Returns null when the existing render path owns the frame (a feed
 * mode, or no live game).
 *
 * @param {string} mode - the dashboard mode tag (state.mode).
 * @param {string} phase - the effective LCU gameflow phase.
 * @param {object} payload - the coach payload (/api/state.coach).
 * TFT always carries the same status row + four stat slots (STAGE / LEVEL /
 * HP / GOLD, "-" when absent), so the feed landing changes text, never
 * geometry.
 *
 * The BUILD pane carries the local board and the MAP pane the 8-player lobby
 * (placement + HP) when the per-round file has landed; before that each shows
 * its one-line empty state in the same pane, so the panes never move.
 *
 * @returns {null|{kind:string, sub:string, status:string[], rows:string[][],
 *   build:string, map:string, board:object[], players:object[],
 *   place:(number|null), hasData:boolean, hpBand:string}}
 */
export function amLiveFallbackModel(mode, phase, payload) {
  if (phase !== "InProgress") return null;
  const m = String(mode || "").toLowerCase();
  if (_AM_FEED_MODES.has(m)) return null;
  const p = (payload && typeof payload === "object" && !Array.isArray(payload)) ? payload : {};
  if (m !== "tft") {
    return {
      kind: "game",
      sub: "GAME IN PROGRESS - mode not detected - live data unavailable",
      status: ["LIVE DATA", "Unavailable - RC has no live feed for this game yet."],
      rows: [],
      build: "Item build needs the live game feed.",
      map: "Map intel needs the live game feed.",
      board: [],
      players: [],
      place: null,
      asOf: null,
      hasData: false,
      hpBand: "",
    };
  }
  const stage = _amTftStage(p);
  const level = _amIntIn(p.level, 1, 10);
  const hpRaw = typeof p.hp === "number" ? p.hp : p.health;
  // RM-947: an hp read outside 1..100 that is not an elimination (below) -
  // the game-start placeholder hp -1 / standing -1 (QA N10) - falls through to
  // the coach health, as the overlay vitals do (overlay_tft.js firstIn). Real
  // run: health 100 beside hp -1 at 1-2 painted 100 -> "-" -> 100.
  const hp = _amIntIn(hpRaw, 1, 100) ?? _amIntIn(p.health, 1, 100);
  const gold = _amIntIn(p.gold, 0, 999);
  const board = _amTftBoard(p);
  const players = _amTftLobby(p);
  const youRow = players.find((r) => r.you);
  const ownPlace = _amIntIn(p.standing, 1, 8);
  const place = ownPlace || (youRow ? youRow.place : null);
  // RM-942: a read hp <= 0 at a valid placement is the elimination (real
  // run: hp -9 at standing 8), "OUT" - not the no-data "-". Without a placement
  // it stays the producer's zero / -1 default.
  // RM-943: the hp pairs with its OWN source's placement: the envelope hp
  // with p.standing, else the lobby you-row's health with its own standing.
  const out = ownPlace !== null
    ? typeof hpRaw === "number" && Number.isFinite(hpRaw) && hpRaw <= 0
    : !!(youRow && youRow.place !== null && youRow.hp === 0);
  const asOf = _amTftAsOf(p);
  const hasData = !!(stage || level || hp || board.length || players.length || place);
  const dash = (v) => (v === null ? "-" : String(v));
  const parts = ["TFT"];
  if (stage) parts.push(`stage ${stage}`);
  // S144-U-721: "of <n>" only when the lobby rows are an honest lobby size -
  // 2..8 rows, no fewer than the placement (the Post Game Review hero's rule,
  // last_match.js _tftPlacementView, S144-U-450). A partial lobby file read
  // "3rd of 2"; no lobby read a guessed "of 8". Else the placement stands alone
  // (as the overlay vitals' "#<place>"). n is the LOBBY head's M.
  const lobbyN = players.length;
  if (place) {
    parts.push(lobbyN >= 2 && lobbyN >= place
      ? `${amOrdinal(place)} of ${lobbyN}` : amOrdinal(place));
  }
  // S144-U-832: no raw LCU enum ("- phase InProgress"). A stage or a
  // placement already says a game is running; with neither, say it in words.
  if (!stage && !place) parts.push("Game in progress");
  if (!hasData) parts.push("live data unavailable");
  return {
    kind: "tft",
    sub: parts.join(" - "),
    status: ["TFT LIVE DATA",
             !hasData ? "Unavailable - no live feed from the TFT client yet."
               // honest provenance: the round file lags planning-phase changes
               : asOf ? `Board, HP and placement as of ${asOf} (last combat start)`
               // S144-U-808: no round file yet on the standalone client
               : _amTftVisionOnly(p) ? "Screen read - board and lobby after the first round"
               // S144-U-812: the server says no live source; raw coach file
               : _amTftNoSource(p) ? "No live source detected - last saved read"
               : "Live"],
    rows: [["STAGE", dash(stage)], ["LEVEL", dash(level)], ["HP", out ? "OUT" : dash(hp)], ["GOLD", dash(gold)]],
    build: "Units appear after the TFT client writes its first round.",
    map: "Lobby placements and HP appear after the first round.",
    board,
    players,
    place,
    asOf,
    hasData,
    // RM-949: the strip HP cell's band - tftHpBand (the overlay vitals' one
    // source) of the HP this strip paints; "" when it reads OUT or "-". It
    // equals the overlay vitals band whenever both paint the same HP text;
    // they differ only where the texts do (a lobby you-row at 0 HP reads OUT
    // here, while the overlay never reads the lobby for its own HP).
    hpBand: out ? "" : tftHpBand(hp),
  };
}

/**
 * Effective LCU phase for the no-feed panes. The LCU agent can drop
 * /api/state.lcu.phase for several seconds mid-game
 * (dashboard/_liveclient.lcu_summary discards snapshots older than 5 s); with
 * no :2999 feed that blink would flip the panes to "no in-game session" and
 * back. A blank phase holds the last InProgress for the SAME mode; any definite
 * phase or a mode change releases it. Mutates memo.
 */
export function amStickyPhase(memo, mode, phase) {
  const m = String(mode || "");
  const ph = (phase === undefined || phase === null) ? "" : String(phase);
  if (ph === "InProgress") {
    memo.mode = m;
    memo.live = true;
    return ph;
  }
  if (ph === "" || ph === "-") {
    if (memo.live && memo.mode === m) return "InProgress";
    memo.live = false;
    return ph;
  }
  memo.live = false;
  return ph;
}

/**
 * S144-U-1009: the LCU phase a TFT game renders by. "Reconnect" is still the
 * match, and TFT has no :2999 feed to say whether the operator is in it, so the
 * server's tft_live block answers: the TFT client is up and the match is live.
 * The League modes get this from live_directive_gate.js liveMatchPhase.
 */
export function amTftReconnectPhase(mode, phase, payload) {
  if (phase !== "Reconnect" || String(mode || "").toLowerCase() !== "tft") return phase;
  const t = payload && payload.tft_live;
  if (!t || typeof t !== "object" || Array.isArray(t)) return phase;
  return t.live_api === true || t.source === "tft_standalone" ? "InProgress" : phase;
}

const _AM_PHASE_MEMO = {};

// S144-U-830: the #am-sub line between games (any LCU phase but InProgress).
// It used to print `${MODE} - phase ${phase} - waiting for in-game data`, so a
// closed client read "CLIENT - phase - - waiting for in-game data" (the
// internal no-game mode key and the "-" of a phase never read) and a served
// phase read as the raw LCU enum ("SR - phase ChampSelect - ..."). Now: a mode
// prefix only for a real game mode, named as the live line and the header pill
// name it; the phase in words; "waiting for the next game" once a game is
// over, else "waiting for in-game data". An unread phase ("" or "-") adds no
// words, and a phase this map does not know reads "Between games", never the
// enum.
const _AM_IDLE_MODE = { sr: "SR", aram: "ARAM", arena: "ARENA", brawl: "BRAWL", tft: "TFT" };
const _AM_IDLE_PHASE = {
  None: "Not in a game",
  Lobby: "In the lobby",
  Matchmaking: "In queue",
  ReadyCheck: "Match found",
  CheckedIntoTournament: "Checked in to a tournament",
  ChampSelect: "Champ select",
  GameStart: "Game loading",
  InProgress: "Game in progress",
  Reconnect: "Reconnecting to the game",
  WaitingForStats: "Game over, stats loading",
  PreEndOfGame: "Game over, stats loading",
  EndOfGame: "Game over",
  TerminatedInError: "Game ended with an error",
};
const _AM_IDLE_AFTER = new Set(["WaitingForStats", "PreEndOfGame", "EndOfGame", "TerminatedInError"]);

// S144-U-899: queueId is the served LCU queue id (lib/mode_words.js
// lcuQueueId). Before a game RC's mode comes from it and folds (an ARAM
// Mayhem lobby is "aram", a One for All queue "sr"), so where that queue
// folds into that mode the line names the game (foldedQueueWord), as the
// live line does from the feed's gameMode. It never fills a missing mode.
//
// S144-U-902: liveGameMode is the Live Client gameMode the game that just
// ended was played under (amLiveGameModeLatch below); the feed and, once the
// player leaves the post-game lobby, the queue id are gone by EndOfGame, so
// a URF game read "BRAWL - Game over" seconds after it read "URF - ...". In
// the after-game phases only, and only where RC folded that mode
// (foldedModeWord), it names the game; the game that ended wins over a
// lobby's queue, since "Game over" speaks of that game.
export function amIdleSubLine(mode, phase, queueId, liveGameMode) {
  const m = String(mode == null ? "" : mode).trim().toLowerCase();
  const ph = String(phase == null ? "" : phase).trim();
  const parts = [];
  if (Object.prototype.hasOwnProperty.call(_AM_IDLE_MODE, m)) {
    const ended = _AM_IDLE_AFTER.has(ph) ? foldedModeWord(m, liveGameMode) : "";
    parts.push(ended || foldedQueueWord(m, queueId) || _AM_IDLE_MODE[m]);
  }
  if (ph && ph !== "-") {
    parts.push(Object.prototype.hasOwnProperty.call(_AM_IDLE_PHASE, ph)
      ? _AM_IDLE_PHASE[ph] : "Between games");
  }
  const tail = _AM_IDLE_AFTER.has(ph) ? "waiting for the next game" : "waiting for in-game data";
  parts.push(parts.length ? tail : tail.charAt(0).toUpperCase() + tail.slice(1));
  return parts.join(" - ");
}

// S144-U-902: the Live Client gameMode of the game in progress, held into
// that game's after-game phases for amIdleSubLine. InProgress latches the
// feed's gameMode for the served mode; a feed blink (no gameMode) keeps the
// last one for the same mode. Reconnect, a blank LCU phase (the agent's
// snapshot blink, see amStickyPhase) and the after-game phases keep it, read
// for the same mode only. Any other phase (lobby, queue, champ select,
// loading, an unknown one) starts a new game and releases it. Mutates memo;
// returns the latched gameMode for this mode, or "".
const _AM_LATCH_KEEP = new Set(["", "-", "Reconnect", ..._AM_IDLE_AFTER]);

export function amLiveGameModeLatch(memo, mode, phase, gameMode) {
  const m = String(mode == null ? "" : mode).trim().toLowerCase();
  const ph = String(phase == null ? "" : phase).trim();
  const gm = typeof gameMode === "string" ? gameMode.trim() : "";
  if (ph === "InProgress") {
    if (gm || memo.mode !== m) {
      memo.mode = m;
      memo.gameMode = gm;
    }
    return memo.gameMode;
  }
  if (_AM_LATCH_KEEP.has(ph)) {
    return memo.mode === m && typeof memo.gameMode === "string" ? memo.gameMode : "";
  }
  memo.mode = "";
  memo.gameMode = "";
  return "";
}

const _AM_LIVE_GAME_MODE = {};

// S144-U-832: the #am-sub line while a game is live. It used to end in the
// raw LCU enum ("SR - Jinx - 31:20 - phase InProgress", and "ARENA - Vayne -
// - - phase InProgress" before a clock). Now: the mode, the champion and the
// clock, the parts it has; the clock is the proof the game is running, so
// without one the line says "Game in progress" in words. A missing champion
// or clock ("" / "-" / not a string) adds no segment, never a bare "-".
//
// S144-U-892: RC folds ARAM Mayhem (Live Client gameMode KIWI, queue 2400)
// into its ARAM mode, so a Mayhem game read "ARAM - Ziggs - 9:47" while
// champ select had just called it MAYHEM. gameMode is the feed's own
// gameData.gameMode (liveclient.game_mode); it only refines the mode word
// where RC folded the mode, and never replaces a mode RC did not fold.
//
// S144-U-894: RC also folds the rotating modes into its own "brawl"
// (core/game_snapshot.py), and "BRAWL" is the name of a different Riot mode
// RC never touches, so a URF game read "BRAWL - Smolder - 11:00". The words
// are the queue names champ select paints (lib/queue_names.js since
// S144-U-901), upper-cased. GAMEMODEX has no game name RC tracks and keeps
// "BRAWL".
//
// S144-U-895: the map moved to lib/mode_words.js foldedModeWord, so the Post
// Game Review names the same game with the same words.

export function amLiveSubLine(mode, champion, clock, gameMode) {
  const word = (v) => {
    const s = typeof v === "string" ? v.trim() : "";
    return s && s !== "-" ? s : "";
  };
  const m = word(mode);
  const named = foldedModeWord(m, gameMode);
  const parts = [named || (m ? m.toUpperCase() : "GAME")];
  const champ = word(champion);
  const time = word(clock);
  if (champ) parts.push(champ);
  if (time) parts.push(time);
  else parts.push("Game in progress");
  return parts.join(" - ");
}

// S144-U-832: the state the #am-sub line paints, as data-am-state on the
// line: "live" while a game is running (the feed line or the no-feed
// fallback), "idle" between games. Tests and tools wait on this attribute,
// never on the painted words, so the words can change without them.
function _amStampSubState(sub, st) {
  if (sub && sub.dataset.amState !== st) sub.dataset.amState = st;
}

// Paint a fallback model into the three panes. Each pane is rebuilt only when its
// own text changes (signature on the node), so a 2 s state tick is a no-op - no
// churn, no focus loss, no layout jump.
function _amRenderLiveFallback(fb, p, ctx) {
  const sub = _AM.sub();
  if (sub && sub.textContent !== fb.sub) sub.textContent = fb.sub;
  _amStampSubState(sub, "live");

  const call = _AM.callBody();
  if (call) {
    const sig = JSON.stringify([fb.status, fb.rows, fb.hpBand]);
    if (call.dataset.amFallbackSig !== sig) {
      _AM_CALL_PAINTED.delete(call);  // S144-U-975
      call.innerHTML = "";
      const head = _line(fb.status[0], fb.status[1]);
      head.dataset.amFallback = fb.kind;
      head.setAttribute("role", "status");
      call.appendChild(head);
      if (fb.rows.length) {
        // Stat strip: label over a large value, fixed four columns
        // (panels/active_match.css .am-tft-stats). S144-U-383: a named
        // description list (each cell a div holding one dt label and one
        // dd value), so a screen reader hears each label with its value.
        const grid = document.createElement("dl");
        grid.className = "am-tft-stats";
        grid.setAttribute("aria-label", "TFT live state");
        for (const [label, value] of fb.rows) {
          const cell = document.createElement("div");
          cell.className = "am-tft-stat";
          if (value === "-") cell.classList.add("is-empty");
          // RM-949: the overlay vitals' low / crit band on the HP cell only.
          if (label === "HP" && fb.hpBand) cell.dataset.band = fb.hpBand;
          const l = document.createElement("dt");
          l.className = "am-tft-stat-label";
          l.textContent = label;
          const v = document.createElement("dd");
          v.className = "am-tft-stat-value";
          if (value === "-") {
            // S144-U-383: an absent value keeps its visible "-" but hides
            // it from a screen reader, which hears "not available" instead.
            const dash = document.createElement("span");
            dash.setAttribute("aria-hidden", "true");
            dash.textContent = "-";
            const words = document.createElement("span");
            words.className = "am-tft-sr";
            words.textContent = "not available";
            v.append(dash, words);
          } else {
            v.textContent = value;
          }
          cell.appendChild(l);
          cell.appendChild(v);
          grid.appendChild(cell);
        }
        call.appendChild(grid);
      }
      _amCallSpeak(call);
      call.dataset.amFallbackSig = sig;
    }
  }

  // League-only strips: the spike curve, spike markers and draft-elo chip
  // already hide themselves outside their modes; the ward-heat strip and the DS
  // cluster do not, so they are dropped here (and restored by the feed path).
  _renderSpikeCurveFromCtx(ctx);
  _renderSpikeMarkersFromCtx(ctx, p, []);
  _renderDraftEloFromCtx(ctx);
  const wh = _AM.wardHeat();
  if (wh && wh.style.display !== "none") wh.style.display = "none";
  _amRenderDsCluster(p, ctx, false);

  // s182 S5: the static Comp Book (panels/tft_comps.js), in a TFT game only.
  // The fallback paints during InProgress, so the phase is "match": the card
  // draws the static list + selection, no fit (R1).
  _amCompBookSync(fb.kind === "tft");
  _amTftLayout(fb.kind === "tft");

  // The static pane head reads BUILD; in TFT that pane holds the board.
  const head = _amBuildHead();
  const wantHead = fb.kind === "tft" ? "BOARD" : "BUILD";
  if (head && head.textContent !== wantHead) head.textContent = wantHead;

  const build = _AM.buildBody();
  const buildSig = JSON.stringify([fb.build, fb.board || [], fb.asOf || null]);
  if (build && build.dataset.amFallbackSig !== buildSig) {
    build.innerHTML = "";
    _amTftStopMore();
    if (fb.kind === "tft") {
      // Board or its empty state in the SAME fixed-height wrapper
      // (active_match.css .am-tft-board-wrap), so the round-1 data landing
      // never resizes the pane grid.
      build.appendChild(_amTftBoardNode(fb.board || [], fb.build, fb.asOf));
    } else {
      const d = document.createElement("div");
      d.className = "am-empty";
      d.textContent = fb.build;
      build.appendChild(d);
    }
    build.dataset.amFallbackSig = buildSig;
  }

  const map = _AM.mapBody();
  if (map) {
    // Stop the /api/vision-state poll - there is no minimap to draw. A later
    // feed-mode render sees attachedMode differ, rebuilds the shell and
    // restarts the poll (_renderAmMap -> _amStartMapPolling).
    if (_AM_MAP.pollHandle != null) {
      clearInterval(_AM_MAP.pollHandle);
      _AM_MAP.pollHandle = null;
    }
    _amMapDropInflight();
    _AM_MAP.vsCache = null;
    _AM_MAP.feed = _amMapFeedTrack();
    // RM-1769: no canvas to fit either - release the fit observer.
    if (_AM_MAP.fitObserver) {
      _AM_MAP.fitObserver.disconnect();
      _AM_MAP.fitObserver = null;
    }
    const tag = "fallback:" + JSON.stringify([fb.map, fb.players || [], fb.asOf || null]);
    if (_AM_MAP.attachedMode !== tag) {
      _AM_MAP.attachedMode = tag;
      map.innerHTML = "";
      if (fb.kind === "tft") {
        map.appendChild(_amTftLobbyNode(fb.players || [], fb.map, fb.asOf));
      } else {
        const d = document.createElement("div");
        d.className = "am-empty";
        d.textContent = fb.map;
        map.appendChild(d);
      }
    }
  }
}

function _amBuildHead() {
  return document.querySelector("#view-active-match .am-pane-build .am-pane-head");
}

// RM-2242: the TFT page is this view's grid in its own layout
// (panels/tft_match.css) plus the rounds pane. The overlay HUD places the panes
// itself and has its own TFT widgets, so it gets neither.
function _amTftLayout(on) {
  const call = document.querySelector("#view-active-match .am-pane-call");
  const grid = call && call.parentNode;
  if (!grid) return;
  if (on && document.body.dataset.shell !== "overlay") {
    if (grid.dataset.game !== "tft") grid.dataset.game = "tft";
    mountTftRounds(grid);
  } else if (grid.dataset.game) {
    delete grid.dataset.game;
    unmountTftRounds();
  }
}

// s182 S5: mount / hide the Comp Book host. RM-2242: created on first use as a
// pane of its own right after the CALL pane, the reading order of the TFT page;
// outside every node this module wipes with innerHTML = "".
function _amCompBookSync(show) {
  try {
    let host = document.getElementById("am-tft-compbook");
    if (!show) {
      if (host && !host.hidden) unmountTftCompBook(host);
      return;
    }
    if (!host) {
      const call = document.querySelector("#view-active-match .am-pane-call");
      if (!call) return;
      host = document.createElement("div");
      host.id = "am-tft-compbook";
      host.className = "tft-compbook-host is-boxed";
      host.hidden = true;
      call.after(host);
    }
    mountTftCompBook(host, { tft_context: { phase: "match" } });
  } catch (e) {
    // The card is a reference extra: a failure never stops the board paint.
    console.warn("tft comp book mount failed:", e);
  }
}

function _amSectionHead(text) {
  const h = document.createElement("div");
  h.className = "am-tft-sec";
  h.textContent = text;
  // RM-1767: the eyebrow is one ellipsised line; the title keeps it whole.
  h.title = text;
  return h;
}

function _amEmptyIn(wrap, text) {
  const d = document.createElement("div");
  d.className = "am-empty";
  d.textContent = text;
  wrap.appendChild(d);
  return wrap;
}

// Local board: one chip per unit - name + star level on the first line, its
// items (or "no items") on the second. Pure DOM, textContent only. An empty
// board renders its empty-state line inside the same fixed-height wrapper.
// S144-U-300: the unit name wraps whole inside its chip (active_match.css
// .am-tft-unit-name), so give it word joints to break at. The client's
// names are joined ("CrimsonRaptor", "MasterYi_AD"): a <wbr> between a
// lower-case letter and a capital, and after an underscore, makes
// "Crimson" / "Raptor" the two lines instead of "CrimsonRapt" / "or". A
// <wbr> carries no character, so textContent stays the name.
function _amTftUnitName(el, name) {
  const parts = String(name).split(/(?<=[a-z])(?=[A-Z])|(?<=_)(?=.)/);
  parts.forEach((part, i) => {
    if (i) el.appendChild(document.createElement("wbr"));
    el.appendChild(document.createTextNode(part));
  });
}

function _amTftBoardNode(board, emptyText, asOf) {
  const wrap = document.createElement("div");
  wrap.className = "am-tft-board-wrap";
  // An over-full board (11+ units) makes this wrapper a keyboard scroll
  // region in Chromium; name it so that Tab stop is not anonymous (audit S4).
  wrap.setAttribute("role", "region");
  wrap.setAttribute("aria-label", "Your board");
  // The pane head already reads BOARD, so the eyebrow carries the count only
  // (audit S3: "board" was said two or three times).
  if (!board.length) {
    wrap.appendChild(_amSectionHead("UNITS"));
    return _amEmptyIn(wrap, emptyText);
  }
  const asOfTxt = asOf ? ` - as of ${asOf}` : "";
  // RM-1771: the eyebrow row also carries "+N BELOW" while chips sit
  // below the fixed box (a narrow window drops columns, RM-1766, so a
  // seven-unit board needs a third row under ~1150 px). It is in the
  // eyebrow's reserved line, so the box never grows; aria-hidden because
  // the list already gives assistive tech every unit.
  const head = document.createElement("div");
  head.className = "am-tft-head";
  head.appendChild(_amSectionHead(`${board.length} UNIT${board.length === 1 ? "" : "S"}${asOfTxt}`));
  const more = document.createElement("span");
  more.className = "am-tft-more";
  more.hidden = true;
  more.setAttribute("aria-hidden", "true");
  head.appendChild(more);
  wrap.appendChild(head);
  const list = document.createElement("ul");
  list.className = "am-tft-board";
  list.setAttribute("aria-label", "Units");
  for (const u of board) {
    const li = document.createElement("li");
    li.className = "am-tft-unit";
    const label = `${u.name}, ${u.star} star${u.items.length ? ", " + u.items.join(", ") : ", no items"}`;
    li.setAttribute("aria-label", label);
    li.title = label;  // the whole label on hover; the items line is never clamped
    const top = document.createElement("div");
    top.className = "am-tft-unit-top";
    const name = document.createElement("span");
    name.className = "am-tft-unit-name";
    _amTftUnitName(name, u.name);
    const star = document.createElement("span");
    star.className = "am-tft-unit-star";
    star.dataset.star = String(u.star);
    star.textContent = "*".repeat(u.star);
    star.setAttribute("aria-hidden", "true");
    top.appendChild(name);
    top.appendChild(star);
    const items = document.createElement("div");
    items.className = "am-tft-unit-items";
    if (!u.items.length) items.classList.add("is-empty");
    // S144-U-1022: each item is one part with its own comma, so the line
    // breaks between items, never inside a name that fits the tile.
    if (!u.items.length) items.textContent = "no items";
    u.items.forEach((it, i) => {
      if (i) items.appendChild(document.createTextNode(" "));
      const part = document.createElement("span");
      part.className = "am-tft-unit-item";
      part.textContent = i < u.items.length - 1 ? it + "," : it;
      items.appendChild(part);
    });
    items.setAttribute("aria-hidden", "true");
    li.appendChild(top);
    li.appendChild(items);
    list.appendChild(li);
  }
  wrap.appendChild(list);
  _amTftWatchMore(wrap, list);
  return wrap;
}

// RM-1771: the "+N BELOW" cue follows the box - a scroll, a window
// resize (columns drop or return) and the first layout after attach. One
// observer at a time: a rebuilt board replaces it, leaving the TFT
// fallback releases it.
const _AM_TFT_MORE = { ro: null };

function _amTftStopMore() {
  if (_AM_TFT_MORE.ro) {
    _AM_TFT_MORE.ro.disconnect();
    _AM_TFT_MORE.ro = null;
  }
}

function _amTftUpdateMore(wrap) {
  const more = wrap.querySelector(".am-tft-more");
  if (!more) return;
  // A chip counts as below until it is wholly inside the visible box. A
  // detached or display:none wrapper measures zero, so nothing is below.
  const r = wrap.getBoundingClientRect();
  const visBottom = r.top + wrap.clientTop + wrap.clientHeight;
  let n = 0;
  if (wrap.isConnected && wrap.clientHeight > 0) {
    for (const u of wrap.querySelectorAll(".am-tft-unit")) {
      if (u.getBoundingClientRect().bottom > visBottom + 0.5) n++;
    }
  }
  const txt = n > 0 ? `+${n} BELOW` : "";
  if (more.textContent !== txt) more.textContent = txt;
  more.title = n > 0 ? `${n} more unit${n === 1 ? "" : "s"} below - scroll the board` : "";
  if (more.hidden !== (n === 0)) more.hidden = n === 0;
}

// S144-U-1056: no unit name is split while its row has room. The stylesheet
// gives equal columns; here each column becomes at least as wide as its
// longest word, with the same column count, so no row is added. "names" is
// the second try: item words may break, unit names still may not. When the
// names alone do not fit, the equal columns stay.
function _amTftSizeColumns(list) {
  list.style.gridTemplateColumns = "";
  delete list.dataset.fit;
  const n = getComputedStyle(list).gridTemplateColumns.trim().split(/\s+/).length;
  list.style.gridTemplateColumns = `repeat(${n}, minmax(min-content, 1fr))`;
  for (const words of ["all", "names"]) {
    list.dataset.fit = words;
    if (list.scrollWidth <= list.clientWidth) return;
  }
  list.style.gridTemplateColumns = "";
  delete list.dataset.fit;
}

// The box's scrollbar takes width from the columns, and an automatic one
// depends on the layout before it. So: size without it first, and only when
// the chips do not fit the box, size again with it on. The result depends
// only on the box width and the words; a second run changes nothing.
function _amTftFitColumns(wrap, list) {
  if (!wrap.isConnected || !list.clientWidth) return;
  wrap.style.overflowY = "hidden";
  _amTftSizeColumns(list);
  if (wrap.scrollHeight > wrap.clientHeight) {
    wrap.style.overflowY = "scroll";
    _amTftSizeColumns(list);
  } else {
    wrap.style.overflowY = "";
  }
}

function _amTftWatchMore(wrap, list) {
  const cue = () => _amTftUpdateMore(wrap);
  const update = () => {
    _amTftFitColumns(wrap, list);
    cue();
  };
  wrap.addEventListener("scroll", cue, { passive: true });
  // A font that lands late can widen a word and leave the list's size alone.
  if (document.fonts && document.fonts.status === "loading") {
    document.fonts.ready.then(update);
  }
  _amTftStopMore();
  if (typeof ResizeObserver === "function") {
    // Fires once on attach and on every size change of the box or the list.
    // The box is watched by its border box, which the fit never changes. A
    // list that changed by itself is fitted in the next frame: resizing it
    // inside its own notification is an error event.
    _AM_TFT_MORE.ro = new ResizeObserver((entries) => {
      if (entries.some((e) => e.target === wrap)) {
        update();
      } else {
        cue();
        requestAnimationFrame(update);
      }
    });
    _AM_TFT_MORE.ro.observe(wrap, { box: "border-box" });
    _AM_TFT_MORE.ro.observe(list);
  } else {
    requestAnimationFrame(update);
  }
}

// Lobby: every player's placement + HP, by placement. Opponents are
// anonymous on purpose (the backend carries no names); the local row is
// marked "You" and highlighted.
function _amTftLobbyNode(players, emptyText, asOf) {
  const wrap = document.createElement("div");
  wrap.className = "am-tft-lobby-wrap";
  if (!players.length) {
    wrap.appendChild(_amSectionHead("LOBBY"));
    return _amEmptyIn(wrap, emptyText);
  }
  const alive = players.filter((r) => r.hp > 0).length;
  // S144-U-720: an unknown-HP row is neither alive nor out; the head names it
  // so "7 of 8 alive" never implies an elimination nobody had.
  const unknown = players.filter((r) => r.hp === null).length;
  const unkTxt = unknown ? `, ${unknown} HP unknown` : "";
  const asOfTxt = asOf ? ` - as of ${asOf}` : "";
  wrap.appendChild(_amSectionHead(
    `LOBBY - ${alive} of ${players.length} alive${unkTxt}${asOfTxt}`));
  const list = document.createElement("ol");
  list.className = "am-tft-lobby";
  list.setAttribute("aria-label", "Lobby placements and HP");
  for (const r of players) {
    const li = document.createElement("li");
    li.className = "am-tft-lob-row";
    if (r.you) li.classList.add("is-you");
    const unk = r.hp === null;
    if (!unk && r.hp <= 0) li.classList.add("is-out");
    const who = r.you ? "You" : "Opponent";
    // the overlay chip's words for the same row (overlay_tft.js _lobby)
    const hpWords = unk ? "HP unknown" : r.hp > 0 ? r.hp + " HP" : "out";
    // S144-U-722: a row with no placement paints "-" in its place cell, but
    // its name never speaks the dash (the overlay's S144-U-386 rule).
    const placeWords = r.place === null ? "Place unknown" : amOrdinal(r.place);
    li.setAttribute("aria-label", `${placeWords}, ${who}, ${hpWords}`);
    const place = document.createElement("span");
    place.className = "am-tft-lob-place";
    place.textContent = amOrdinal(r.place);
    const name = document.createElement("span");
    name.className = "am-tft-lob-who";
    name.textContent = who;
    const bar = document.createElement("span");
    bar.className = "am-tft-lob-bar";
    const fill = document.createElement("span");
    fill.className = "am-tft-lob-fill";
    fill.style.width = `${unk ? 0 : Math.min(r.hp, 100)}%`;
    // The overlay's HP bands (RM-948): data-band carries low / crit, and the
    // red is-low fill is the crit band only - red is the one emergency colour.
    const band = tftHpBand(r.hp);
    if (band) fill.dataset.band = band;
    if (band === "crit") fill.classList.add("is-low");
    bar.appendChild(fill);
    const hp = document.createElement("span");
    hp.className = "am-tft-lob-hp";
    hp.textContent = unk ? "-" : r.hp > 0 ? String(r.hp) : "out";
    for (const el of [place, name, bar, hp]) el.setAttribute("aria-hidden", "true");
    li.appendChild(place);
    li.appendChild(name);
    li.appendChild(bar);
    li.appendChild(hp);
    list.appendChild(li);
  }
  wrap.appendChild(list);
  return wrap;
}

export function renderActiveMatch(payload, ctx) {
  // ctx: { mode: state.mode, lcuPhase: lcu.phase }
  // Defensive: every getter is null-safe so a missing pane in DOM
  // (older HTML cache) doesn't crash the dispatcher chain.
  const p = payload || {};
  const mode = (ctx && ctx.mode) || "-";
  const phase = (ctx && ctx.lcuPhase) || "-";
  // S144-U-902: hold the live game's gameMode into its after-game phases.
  // Before the no-feed fallback below returns, so a phase it paints still
  // releases the latch.
  const _ctxLc = ctx && ctx.liveclient;
  const _endedGameMode = amLiveGameModeLatch(_AM_LIVE_GAME_MODE, mode, phase,
    (_ctxLc && typeof _ctxLc === "object") ? _ctxLc.game_mode : null);

  // S134 T1: a live game with no :2999 feed (TFT, or a mode RC has not
  // resolved) gets the honest no-feed panes instead of the League scaffold.
  const fb = amLiveFallbackModel(mode,
    amStickyPhase(_AM_PHASE_MEMO, mode, amTftReconnectPhase(mode, phase, p)), p);
  if (fb) {
    _amRenderLiveFallback(fb, p, ctx);
    return;
  }
  // Leaving the fallback: clear the placeholders so the feed path repaints the
  // panes it owns. The BUILD pane must be emptied, not just un-signed: its
  // retain-last-good guard (_shouldRetainBuild) would otherwise keep the TFT
  // placeholder on screen into the next League game until DS picks land.
  for (const _pane of [_AM.callBody(), _AM.buildBody()]) {
    if (_pane && _pane.dataset.amFallbackSig !== undefined) {
      _pane.innerHTML = "";
      delete _pane.dataset.amFallbackSig;
      _AM_CALL_PAINTED.delete(_pane);  // S144-U-975
    }
  }
  _amTftStopMore();
  _amCompBookSync(false);
  _amTftLayout(false);
  // The TFT fallback renames the BUILD pane head to BOARD; put it back.
  const _bh = _amBuildHead();
  if (_bh && _bh.textContent !== "BUILD") _bh.textContent = "BUILD";
  // The non-live branch below returns before the MAP pane, so a TFT
  // placeholder there would otherwise survive into the next League game's
  // loading screen. Put back the neutral scaffold text; the next live render
  // rebuilds the shell (attachedMode null never matches a mode).
  const _mp = _AM.mapBody();
  if (_mp && String(_AM_MAP.attachedMode || "").startsWith("fallback:")) {
    _AM_MAP.attachedMode = null;
    _mp.innerHTML = "";
    const _d = document.createElement("div");
    _d.className = "am-empty";
    _d.textContent = "Static mode map + ZOI/threat overlay will render here mid-game.";
    _mp.appendChild(_d);
  }

  // s171.2: freshness gate. The coach payload (state.coach.*) lives in
  // memory across games - when a game ends, the previous game's
  // immediate/action/objective/next stay populated until the next
  // game's coach tick overwrites them. Without a gate, the active-
  // match view shows stale "Recall now-Ryze respawn 47s" prompts from
  // the previous game while the operator is in champ-select for a new
  // one. Treat anything other than phase=InProgress as "between games"
  // and clear the coach panes so the operator isn't misled.
  const isLive = (phase === "InProgress");
  // D3: drop per-match item overrides between games. S144-U-1009: Reconnect is
  // the same match, so they stay.
  if (!isLive && phase !== "Reconnect") clearItemOverrides();

  const sub = _AM.sub();
  if (sub) {
    let _subWords;
    if (isLive) {
      // S144-U-832: mode, champion and clock, never the LCU enum.
      // S144-U-892: the feed's gameMode names a Mayhem game.
      const _lc = ctx && ctx.liveclient;
      const _gm = (_lc && typeof _lc === "object") ? _lc.game_mode : null;
      // S144-U-1006: a held block names the mode but is no clock reading, so
      // this line and the header pill share the S144-U-1004 clock rule.
      const _clockLc = (ctx && ctx.feedHeld) ? null : _lc;
      _subWords = amLiveSubLine(mode, p.champion, _amSubClock(p, _clockLc, mode), _gm);
    } else {
      // Champ-select / loading / between games: no live coach yet.
      // S144-U-830: the phase in words, never "CLIENT - phase - - ...".
      // S144-U-899: a folded queue names the game ("ARAM MAYHEM").
      // S144-U-902: after a game, the game that ended names it ("URF").
      _subWords = amIdleSubLine(mode, phase, ctx && ctx.queueId, _endedGameMode);
    }
    // S144-U-976: write only when the words change, as the no-feed
    // fallback already does. A textContent write with the same words still
    // swaps the text node (a childList mutation), so on every 2 s tick a
    // text selection in the line was dropped and an accessibility read of
    // the old node resolved nothing; the view renders even while another
    // view shows, so this ran on every route.
    if (sub.textContent !== _subWords) sub.textContent = _subWords;
    _amStampSubState(sub, isLive ? "live" : "idle");
  }

  // Step 1 placeholders - surface a few raw fields so the user can
  // confirm data is reaching the view before steps 2-4 fill in the
  // curated layout. Plain text only; no DOM scaffolding promised by
  // the final design (CALL fold, DS icons, static map) yet.
  const call = _AM.callBody();
  if (call) {
    if (!isLive) {
      // Stale-data guard: don't show previous-game prompts during
      // champ-select / loading / aftergame.
      _amPaintCall(call, [["RIGHT NOW",
        phase === "ChampSelect" ? "champ select - no in-game prompts yet"
        : phase === "GameStart" ? "loading screen - game starts soon"
        : phase === "Reconnect" ? "reconnecting - no in-game prompts yet"
        : "no in-game session - waiting for next game", null]]);
      return;
    }
    // safe() strips the coach inline bracket-markup tags ([t]1:50s[/t],
    // [a]ally[/a], [e]enemy[/e]) - an internal authoring convention, not display
    // text (the BARON/DRAKE/HERALD chips carry the real timers). Without this the
    // raw [T]...[/T] markup leaked into the overlay coach card (operator-reported
    // 2026-06-29). Matches right_now.js, which already routes through it.
    // B4 defence in depth (RM-1093, the same gate line as right_now.js; the
    // NEXT panel that carried it too is retired, S144-U-265): while a game
    // is live, read the coach with the server's
    // live-suppressed imperatives blanked. MEASURED: in the no-draft champ
    // select -> game window the server serves a pre-flip (mode_key aram,
    // preflip_active) with the coach unblanked, while the :2999 relay may
    // already answer. objective is not suppressed and keeps painting.
    const gp = directivesAllowed(state.latest) ? p : withoutLiveDirectives(p);
    const action = safe(gp.action);
    const immediate = safe(gp.immediate);
    const next = safe(gp.next);
    const objective = safe(p.objective);
    // s171: ``immediate`` is the most actionable field - the coach's
    // RIGHT NOW prompt (e.g. "Recall now - Ryze + Yi respawn ~47s").
    // It was being dropped from the active-match render even though
    // every coach tick populates it. Now leads the panel above
    // ACTION/OBJECTIVE/NEXT so the operator sees the imminent call
    // first when they glance at the dashboard.
    if (action || immediate || next || objective) {
      const lines = [];
      if (immediate) lines.push(["RIGHT NOW", immediate, null]);
      if (action) {
        // Overlay only (RC Overlay Doctrine section 5/6): stamp the classifyAction
        // band so overlay.css can paint the band glyph + color bar on the PRIMARY
        // action. The dashboard render is left byte-identical (band omitted ->
        // _line's unchanged text branch).
        const inOverlay = !!(document.body && document.body.dataset.shell === "overlay");
        lines.push(["ACTION", action, inOverlay ? classifyAction(action) : null]);
      }
      if (objective) lines.push(["OBJECTIVE", objective, null]);
      if (next)      lines.push(["NEXT",      next, null]);
      _amPaintCall(call, lines);
    } else {
      // Empty coach payload -> surface that we're waiting rather than
      // leave the panel blank. Operator's complaint "no coach prompts
      // because it doesn't know I'm in game" was partly this - the
      // panel rendered nothing while coach tick was lagging.
      // S144-U-662: a coach that HAS ticked but has nothing paintable is
      // not waiting - _amCallIdleLine names which case this is.
      // S144-U-670: the ui_mock dispatch passes ctx.gate (the fixture's own
      // mode / liveclient / phase), so the idle wording describes the game
      // the page depicts; gp above keeps reading state.latest.
      const idle = _amCallIdleLine(p, directivesAllowed(_amIdleGateState(ctx, state.latest)));
      _amPaintCall(call, [[idle[0], idle[1], null]]);
    }
  }

  // Operator fix 2026-06-10: owned items resolved ONCE per render and
  // shared by the DS rerank, the spike pips and the OWNED row. Live
  // coach payloads never carry a `p.items` array (the field is
  // `items_display`, display-name string) - the old read left every DS
  // surface on an empty inventory for the whole game.
  const lc = (ctx && ctx.liveclient) || null;
  const ownedIds = _amOwnedItemIds(p, lc);

  // Spike-curve sparkline (UX win 2026-05-20). Pulls 5+5 champion ids
  // from the liveclient block, maps the current mode to a backend
  // spike-curve mode, and fetches the per-minute team-power curves
  // once per (sorted ids + mode) tuple. Cache is module-scope in
  // spike_curve.js, so re-mounts during a single CS session don't
  // refetch. Skips silently in TFT / lobby / pre-game (mode not in
  // _SPK_MODE_MAP or no liveclient) and in Arena (S144-U-665).
  _renderSpikeCurveFromCtx(ctx);
  _renderSpikeMarkersFromCtx(ctx, p, ownedIds);

  // Ward-Coverage Heat Strip (UX wave 1, 2026-05-20). Pulls a 90s
  // rolling window of inferred ward placements per side x lane. Polls
  // /api/ward-heat at 4s, renders into the MAP head row. Empty buffer
  // -> faint placeholder; lanes with zero recent friendly wards get a
  // red outline ("uncovered"). Mode-gated: ARAM (single-lane bridge) hides
  // the strip - the per-lane breakdown is meaningless there.
  _renderWardHeatTick(ctx);

  // Draft Elo chip (UX wave 2, 2026-05-20). One-shot per 5+5 lock:
  // backend's 5-min cache absorbs re-fetches. Sample-density band +
  // WR color band signal calibrated trust.
  _renderDraftEloFromCtx(ctx);

  const build = _AM.buildBody();
  if (build) _renderAmBuildBody(build, p, ctx, lc, ownedIds);

  const map = _AM.mapBody();
  if (map) {
    // Step 4: render the mode's static base image + champion-dot
    // overlay from /api/vision-state. _renderAmMap is idempotent -
    // re-attaches the shell only on mode change, redraws the canvas
    // every tick.
    const modeLow = String((ctx && ctx.mode) || "sr").toLowerCase();
    _renderAmMap(map, modeLow, p);
  }

  // Riot compliance 2026-08-11: the UX-3 right-rail CD ledger (2026-05-20) was
  // REMOVED here with its panel, its backend and its pane mount. Riot's
  // third-party rules ban tracking enemy summoner-spell cooldowns and forbid
  // ultimate timers outright. Do not reinstate; see
  // docs/OVERLAY_COMPLIANCE_PLAN.md.

  // CS3 (2026-06-08): DS combat-analysis cluster (DPS scaling / 1v1 fight
  // model / combo timeline / relative item power) relocated off champ-select,
  // joined by ds-profile / ds-knobs / ds-statcheck (QA 2026-07-03 B20/B22).
  // Feed each its EXISTING champ-select render path a synthetic cs built from
  // the LIVE champion + the live lane opponent so the panels read the game
  // the operator is actually playing.
  _amRenderDsCluster(p, ctx, isLive);
}

// --- CS3: relocated DS combat-analysis cluster ----------------------

// Build a champ-select-shaped state object from the LIVE active-match data so
// the moved DS panels (ds_sweep / ds_matchup / ds_combo / ds_relscore) can be
// fed their unchanged `*ForChampSelect` render paths. `my_champion` is the
// numeric id of the champion the operator is playing (resolved from the coach
// payload's slug); `their_team` carries the live lane opponent so the matchup
// panel has a champ_b; `queue_id` maps the live mode so the relscore panel
// derives the right DS mode. Returns null when the live champion can't resolve.
function _amDsSyntheticCs(p, ctx) {
  const champSlug = (p && p.champion) || "";
  if (!champSlug) return null;
  const myId = _champNumericKey(champSlug);
  if (myId <= 0) return null;
  const modeLow = String((ctx && ctx.mode) || "sr").toLowerCase();
  // Mode -> a representative queue_id the relscore panel's _modeForQueue maps
  // back to the same DS mode (sr->420, aram->450, arena->1750).
  // S144-U-681: brawl -> 420 (SR) on purpose; see _SPK_MODE_MAP.
  const queueId = (modeLow === "aram") ? 450
                : (modeLow === "arena") ? 1750
                : 420;
  // Live enemy roster for the matchup panel: EVERY enemy champion in the
  // liveclient (team != the active player's team), each carrying its ROLE.
  // Resolved slug -> numeric so renderDsMatchupForChampSelect's
  // resolveChampNames round-trips it.
  //
  // BACKLOG F5/F1 (2026-07-20): this used to break after the first enemy, so
  // the matchup card read whoever happened to lead the roster rather than the
  // operator's actual laner. Roles come from the summarized `liveclient.players`
  // list (the `out["players"]` block of `liveclient_summary()` in
  // dashboard/_liveclient.py), which is built from the SAME
  // allPlayers array under the same isinstance filter and is therefore
  // index-aligned; `position` there is an LCU ROLE STRING, never map
  // coordinates (memory reference_liveclient_no_positions). Role-less modes
  // report NONE, which the panel treats as absent and falls back to pick
  // order. Length is asserted before trusting the alignment.
  const theirTeam = [];
  let myPosition = "";
  const lc = (ctx && ctx.liveclient) || null;
  if (lc && Array.isArray(lc.allPlayers) && lc.allPlayers.length) {
    const myTeam = _resolveMyTeam(lc);
    const roster = Array.isArray(lc.players) ? lc.players : [];
    const aligned = roster.length === lc.allPlayers.length;
    for (let i = 0; i < lc.allPlayers.length; i += 1) {
      const pl = lc.allPlayers[i];
      if (!pl || typeof pl !== "object") continue;
      const meta = aligned ? (roster[i] || null) : null;
      if (meta && meta.is_active) myPosition = String(meta.position || "");
      // S144-U-219: an enemy is a row on a KNOWN team other than mine. The old
      // `myTeam && pl.team === myTeam` passed every row when my team did not
      // resolve, so the card took the operator's own team and headlined the
      // operator's own champion as the lane opponent; now the roster is empty
      // and the matchup card hides (as the THREATS strip does, S144-U-218).
      if (!myTeam || !pl.team || pl.team === myTeam) continue;
      // S144-U-217: rawChampionName is a localization key live; the helper
      // strips it (it used to resolve every live enemy to 0 here).
      const eid = _amLiveChampKey(pl);
      if (eid > 0) {
        theirTeam.push({
          championId: eid,
          assignedPosition: meta ? String(meta.position || "") : "",
        });
      }
    }
  }
  // Owned items as numeric-id strings for the relscore build context.
  const owned = _amOwnedItemIds(p, lc);
  return {
    my_champion: myId,
    my_completed: true,
    queue_id: queueId,
    their_team: theirTeam,
    my_position: myPosition,
    my_owned_items: owned,
    live_level: _amLiveLevel(p, lc),
  };
}

// S144-U-675: the operator's live champion level for the relscore and fight
// model cards (they asked at a fixed 11, the champ-select stand-in): the
// coach row's level, else the liveclient summary's, as an integer 1..18;
// 0 when neither holds one (the cards then keep their 11).
function _amLiveLevel(p, lc) {
  for (const raw of [p && p.level, lc && lc.level]) {
    // A number or a numeric string only: Number(true) and Number([13]) are
    // numbers too.
    if (typeof raw !== "number" && typeof raw !== "string") continue;
    const lv = Number(raw);
    if (Number.isInteger(lv) && lv >= 1 && lv <= 18) return lv;
  }
  return 0;
}

// Find the active player's own allPlayers entry (for owned-item extraction).
function _amActivePlayerEntry(lc) {
  if (!lc || typeof lc !== "object") return null;
  const ap = lc.activePlayer || {};
  const me = ap.summonerName || ap.riotIdGameName || "";
  if (!me) return null;
  for (const pl of (lc.allPlayers || [])) {
    if (!pl || typeof pl !== "object") continue;
    const rid = pl.riotIdGameName || pl.summonerName || "";
    if (rid === me || me.startsWith(rid + "#") || rid === me.split("#", 1)[0]) {
      return pl;
    }
  }
  return null;
}

// Owned-item extraction (operator fix 2026-06-10). Live coach payloads
// carry `items_display` - a comma-joined display-NAME string - and never
// a `p.items` array (that field exists only in the ui_mock fixtures, so
// page audits never caught the dead read). The liveclient block is the
// id-keyed source of truth (itemID per slot); display names are the
// fallback currency, resolved through the ITEMS index. slot >= 6
// (trinket) excluded to match core.enemy_aware_stats's extraction.
function _amOwnedItemIds(p, lc) {
  const ids = _amLiveclientOwnedIds(lc);
  if (ids.length) return ids;
  const names = Array.isArray(p && p.items) ? p.items
    : _splitItemList((p && p.items_display) || "", false);
  for (const nm of names) {
    const iid = _resolveItemId(nm);
    if (iid) ids.push(String(iid));
  }
  return ids;
}

// S144-U-216: the liveclient-sourced half of _amOwnedItemIds - the ids the
// liveclient block itself says the operator owns (server owned_item_ids first,
// else the active player's own roster row, slots 0-5). [] when there is no
// block, or the server could not match the active player and the roster has
// no row for them. The "All six item slots full" line counts THIS, never the
// coach items_display name fallback. Exported for the test.
export function _amLiveclientOwnedIds(lc) {
  const ids = [];
  if (lc && typeof lc === "object") {
    // Live /api/state envelope: the summarized liveclient block carries a
    // server-authoritative id list (owned_item_ids, dashboard/_liveclient.py)
    // but NOT the full allPlayers[].items structure _amActivePlayerEntry needs
    // - so the me.items path silently fell through to lossy items_display
    // name-resolution live. Prefer the server list when present (item 2).
    if (Array.isArray(lc.owned_item_ids) && lc.owned_item_ids.length) {
      for (const id of lc.owned_item_ids) {
        const s = String(id == null ? "" : id).trim();
        if (s) ids.push(s);
      }
      if (ids.length) return ids;
    }
    const me = _amActivePlayerEntry(lc);
    const myItems = (me && Array.isArray(me.items)) ? me.items : [];
    for (const it of myItems) {
      if (!it || typeof it !== "object") continue;
      if (it.slot != null && it.slot >= 6) continue;
      const iid = it.itemID || it.itemId || 0;
      if (iid) ids.push(String(iid));
    }
  }
  return ids;
}

// Display names for the OWNED row: prefer the coach payload's authored
// names; fall back to id -> name through the ITEMS index.
function _amOwnedItemNames(p, ownedIds) {
  if (Array.isArray(p && p.items) && p.items.length) return p.items;
  const disp = _splitItemList((p && p.items_display) || "", false);
  if (disp.length) return disp;
  return (ownedIds || [])
    .map((id) => (ITEMS.byId && ITEMS.byId[id]) || "")
    .filter(Boolean);
}

// Finished-item count for the spike pips. The engine's min(len, 3) proxy
// counted boots + potions + components as finished legendaries (pips
// crossed at minute 1) - and with the dead p.items read it counted 0 all
// game. Completed items are the only ones costing >= 2000g (tier-2 boots
// cap ~1300, components <= ~1600); unknown costs do not count - a
// truthful undercount beats fabricated completion.
const _AM_COMPLETED_GOLD_MIN = 2000;
function _amCompletedItemCount(ownedIds) {
  if (!ITEM_COSTS || !ITEM_COSTS.byId) return 0;
  let n = 0;
  for (const id of (ownedIds || [])) {
    const cost = ITEM_COSTS.byId[id];
    if (typeof cost === "number" && cost >= _AM_COMPLETED_GOLD_MIN) n += 1;
  }
  return n;
}

// Last (p, ctx) the cluster rendered with, so the per-panel fetch on-land
// schedulers can replay the render once a backend response lands (the live
// state envelope also re-fires every ~2s, but the scheduler makes the first
// paint land the moment the fetch resolves instead of one tick late).
const _AM_DS = { p: null, ctx: null, wiredScheduler: false, comboWired: false };

function _amDsReplay() {
  if (_AM_DS.p) _amRenderDsCluster(_AM_DS.p, _AM_DS.ctx, true);
}

function _amRenderDsCluster(p, ctx, isLive) {
  const sweep    = document.getElementById("csv-sugg-ds-sweep");
  const matchup  = document.getElementById("csv-sugg-ds-matchup");
  const combo    = document.getElementById("csv-sugg-ds-combo");
  const relscore = document.getElementById("csv-ds-relscore");
  // QA 2026-07-03 B20/B22: the three cards relocated off champ-select onto
  // this Builds/DS surface, joining the CS3 family above.
  const profile   = document.getElementById("csv-sugg-ds-profile");
  const knobs     = document.getElementById("csv-ds-knobs");
  const statcheck = document.getElementById("csv-ds-statcheck");
  // Between games / pre-live: hide the cluster (no live champion to read).
  const synthetic = isLive ? _amDsSyntheticCs(p, ctx) : null;
  if (!synthetic) {
    [sweep, matchup, combo, relscore, profile, knobs, statcheck]
      .forEach((el) => { if (el) el.hidden = true; });
    return;
  }
  _AM_DS.p = p;
  _AM_DS.ctx = ctx;
  // Wire the on-land schedulers once so the sweep / matchup / profile cards
  // repaint the instant their fetch resolves, and a statcheck knob edit
  // replays the cluster (idempotent - setters replace the callback).
  if (!_AM_DS.wiredScheduler) {
    setDsSweepScheduler(_amDsReplay);
    setDsMatchupScheduler(_amDsReplay);
    setDsProfileScheduler(_amDsReplay);
    setDsStatcheckScheduler(_amDsReplay);
    _AM_DS.wiredScheduler = true;
  }
  // Sweep + matchup + relscore drive off the synthetic cs via their unchanged
  // champ-select render paths (resolve slug, fetch, render the cached payload).
  if (sweep)    renderDsSweepForChampSelect(synthetic, "csv-sugg-ds-sweep");
  if (matchup)  renderDsMatchupForChampSelect(synthetic, "csv-sugg-ds-matchup");
  if (relscore) renderDsRelscore(relscore, synthetic);
  // Combo needs the slug + a host wrapper (the panel renders the input row
  // once then leaves the re-fetch cadence to the host).
  if (combo) _amRenderDsCombo(combo, p, ctx);
  // B20/B22 relocated cards: each existing render fn already gates on
  // cs.my_champion + resolves the slug itself, so the synthetic cs is a
  // drop-in. renderDsKnobs self-re-renders on fetch land; statcheck paints
  // async off its own fetch promise.
  if (profile)   renderDsProfileForChampSelect(synthetic, "csv-sugg-ds-profile");
  if (knobs)     renderDsKnobs(knobs, synthetic);
  if (statcheck) renderDsStatcheck(statcheck, synthetic);
  // L4 capability-gap chip (active-match twin of the item-633 champ-select
  // chip). Rides the SAME /api/ds-preview response (capability_gap field,
  // default-OFF RC_CAPGAP_SURFACE) - no new endpoint. Read-only.
  _amRenderCapabilityGap(p, ctx, isLive);
}

// --- L4 capability-gap chip (active-match twin of item 633) ----------
//
// fetch/cache/render mirrors champ_select.js's _csvFetchCapabilityGap /
// _csvRenderCapabilityGap. The verdict rides on the EXISTING /api/ds-preview
// response (new `capability_gap` field, default-OFF RC_CAPGAP_SURFACE) so no
// new endpoint is added - a deliberate route-around with zero backend change.
// Keyed by my-champion + enemy roster + mode so a roster swap re-fetches. The
// cache stores `false` for a resolved no-gap (or flag-off) response so we do
// not refetch the same key forever.
// S144-U-630 (the S144-U-629 sibling): only a real answer resolves a key.
// Before, a failed answer (the route's 503 "DS engine unavailable", any
// non-2xx) also stored `false`, so the GAP chip never asked again for that
// roster; a network error was re-asked by every state tick with no back-off;
// a request that never answered pinned its key for the page life; and a late
// answer for a roster the page had moved off painted over the current one.
// Now a request settles as failed after _AM_CAPGAP_TIMEOUT_MS (15 s, aborted),
// a failed key is held off for _AM_CAPGAP_FAIL_TTL_MS (15 s) and then asks
// again by itself, at most _AM_CAPGAP_RETRY_MAX times in a row, and an answer
// paints only while its key is the one the latest render asked for.
const _AM_CAPGAP_CACHE = {};
const _AM_CAPGAP_INFLIGHT = {};  // {key: request token}
const _AM_CAPGAP_FAIL = {};      // {key: {at, fails}}
const _AM_CAPGAP_TIMEOUT_MS = 15 * 1000;
const _AM_CAPGAP_FAIL_TTL_MS = 15 * 1000;
const _AM_CAPGAP_RETRY_MAX = 3;
let _amCapgapWant = "";
// S144-U-975: the markup last painted into each chip block, so a tick with
// the same answer leaves the chip's nodes alone (renderCapabilityGapChip).
const _AM_CAPGAP_PAINTED = new WeakMap();

// Axis -> operator-facing label. The backend axis keys are itemization-direct;
// the labels name the COUNTER the operator should buy/play toward. Mirrors
// champ-select's _CSV_CAPGAP_AXIS_LABEL plus the active-match-new zone_control
// + objective_damage axes.
const _AM_CAPGAP_AXIS_LABEL = {
  anti_tank:        "Anti-tank",
  sustain:          "Anti-heal",
  poke:             "Anti-poke",
  zone_control:     "Anti-zone",
  objective_damage: "Anti-siege",
};

function _amCapgapKey(myChamp, enemyNames, mode) {
  return `${myChamp}|${(enemyNames || []).join(",")}|${mode}`;
}

// ?ui_mock=1 Active Match fixtures by ?mode= value - the ONE map. main.js
// _amMockUrl renders the page from it and the capability-gap mock below
// reads the same fixture, so the chip never shows another mode's verdict
// (RM-969: it read active_match_sr.json for every mode).
const AM_MOCK_FIXTURES = {
  sr:        "/data/ui_mock/active_match_sr.json",
  aram:      "/data/ui_mock/active_match_aram.json",
  arena:     "/data/ui_mock/active_match_arena.json",
  // S144-U-668: the served-shape Arena twin (the recorded live coach row,
  // no directive lines, game_time_s only; liveclient_summary() output).
  arena_live: "/data/ui_mock/active_match_arena_live.json",
  mayhem:    "/data/ui_mock/active_match_aram_mayhem.json",
  complete:  "/data/ui_mock/active_match_complete.json",
  brawl:     "/data/ui_mock/active_match_brawl.json",
  tft:       "/data/ui_mock/active_match_tft.json",
  tft_live:  "/data/ui_mock/active_match_tft_live.json",
  tft_round: "/data/ui_mock/active_match_tft_round.json",
};

// Fixture URL for a location.search string, or null (unknown / absent mode).
export function amMockFixtureUrl(search) {
  try {
    const m = (new URLSearchParams(search || "").get("mode") || "").toLowerCase();
    return Object.prototype.hasOwnProperty.call(AM_MOCK_FIXTURES, m)
      ? AM_MOCK_FIXTURES[m] : null;
  } catch (_) {
    return null;
  }
}

function _amFetchCapabilityGap(myChamp, enemyNames, mode, cb) {
  if (!myChamp || !(enemyNames && enemyNames.length) || !mode) return;
  const key = _amCapgapKey(myChamp, enemyNames, mode);
  if (key in _AM_CAPGAP_CACHE || _AM_CAPGAP_INFLIGHT[key]) return;
  const failed = _AM_CAPGAP_FAIL[key];
  if (failed && (Date.now() - failed.at) < _AM_CAPGAP_FAIL_TTL_MS) return;
  // UI mock short-circuit (mirrors the champ-select chip): under ?ui_mock=1
  // the chip seeds from the fixture's capability_gap block so the active-
  // match page renders deterministically for the visual-audit ritual (the
  // live /api/ds-preview path is default-OFF). The fixture is the one the
  // page renders; one with no capability_gap block leaves the chip hidden.
  const isMock = !!(typeof document !== "undefined" && document.body
                    && document.body.dataset.uiMock === "1");
  let mockUrl = null;
  if (isMock) {
    mockUrl = amMockFixtureUrl(
      (typeof window !== "undefined" && window.location) ? window.location.search : "");
    if (!mockUrl) {
      _AM_CAPGAP_CACHE[key] = false;
      return;
    }
  }
  const req = {};
  _AM_CAPGAP_INFLIGHT[key] = req;
  const ctl = (typeof AbortController === "function")
            ? new AbortController() : null;
  let timer = null;
  const settle = (data) => {
    if (_AM_CAPGAP_INFLIGHT[key] !== req) return;
    delete _AM_CAPGAP_INFLIGHT[key];
    if (timer !== null) { clearTimeout(timer); timer = null; }
    // A served DS answer carries ok: true; a fixture has no ok field.
    if (data && typeof data === "object" && (isMock || data.ok === true)) {
      delete _AM_CAPGAP_FAIL[key];
      // null (flag OFF / no gap) -> store `false` so the `in` guard above
      // treats the key as resolved and we stop refetching it.
      _AM_CAPGAP_CACHE[key] = data.capability_gap || false;
      if (_AM_CAPGAP_CACHE[key] && key === _amCapgapWant) {
        try { cb && cb(); } catch (_) {}
      }
      return;
    }
    const fails = ((_AM_CAPGAP_FAIL[key] && _AM_CAPGAP_FAIL[key].fails) | 0) + 1;
    _AM_CAPGAP_FAIL[key] = { at: Date.now(), fails: fails };
    if (fails <= _AM_CAPGAP_RETRY_MAX) {
      setTimeout(() => {
        if (key === _amCapgapWant) _amFetchCapabilityGap(myChamp, enemyNames, mode, cb);
      }, _AM_CAPGAP_FAIL_TTL_MS + 100);
    }
  };
  timer = setTimeout(() => {
    timer = null;
    settle(null);
    if (ctl) ctl.abort();
  }, _AM_CAPGAP_TIMEOUT_MS);
  const signal = ctl ? ctl.signal : undefined;
  const start = isMock
    ? fetch(mockUrl, { cache: "no-store", signal })
    : fetch("/api/ds-preview", {
        method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          champion: myChamp, enemies: enemyNames, mode, level: 6, items: [],
        }),
        signal,
      });
  start
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))  // RM-2174
    .then(settle)
    .catch(() => settle(null));
}

// S144-U-753: the chip's accessible name: "Capability gap: <axis label>", or
// the bare "Capability gap" when the answer names no axis. champ_select.js
// _csvRenderCapabilityGapBlock builds the same name (pinned by
// tests/snapshot_panels/test_capgap_chip_spoken_s144u753.py).
export function capabilityGapName(axisLabel) {
  const a = String(axisLabel || "").trim();
  return a ? `Capability gap: ${a}` : "Capability gap";
}

// Pure render helper (exported for the node test). Sets the block's hidden /
// dataset / innerHTML from a capability_gap payload, mirroring the exact
// markup the champ-select chip emits. A falsy payload (no gap / flag off)
// hides the chip. HTML-escaped to stay XSS-safe + ASCII.
export function renderCapabilityGapChip(block, payload) {
  if (!block) return;
  if (!payload || !payload.applies) { block.hidden = true; return; }
  const axis = String(payload.top_gap || "");
  const axisLabel = _AM_CAPGAP_AXIS_LABEL[axis]
    || (axis ? axis.replace(/_/g, " ") : "Gap");
  const verdict = String(payload.verdict || "");
  block.dataset.capgapAxis = axis || "none";
  // S144-U-753: the chip is one group named by its axis ("Capability gap:
  // Anti-zone", the label's DOM words, never the CSS upper case); the painted
  // head says the same and is not read a second time, so the verdict is the
  // group's only text.
  block.setAttribute("role", "group");
  block.setAttribute("aria-label", capabilityGapName(axis ? axisLabel : ""));
  block.hidden = false;
  const html = `
    <div class="capability-gap-head" aria-hidden="true">
      <span class="capability-gap-badge">GAP</span>
      <span class="capability-gap-axis">${escHtml(axisLabel)}</span>
    </div>
    <div class="capability-gap-verdict">${escHtml(verdict)}</div>`;
  // S144-U-975: the host calls this on every 2 s state tick with the same
  // cached answer; rebuilding the same markup dropped the chip's nodes each
  // tick (a selection, a screen reader's place, an accessibility read of
  // the old node). Same markup as the last paint into this block: keep it.
  if (_AM_CAPGAP_PAINTED.get(block) === html) return;
  block.innerHTML = html;
  _AM_CAPGAP_PAINTED.set(block, html);
}

// S144-U-219: the capability gap's enemy NAME roster - the THREATS strip's
// roster (_amThreatEnemies: players on a known team other than mine, none when
// my team is unresolved), championName first. The old inline filter
// `myTeam && pl.team === myTeam` passed every player against a null team, so
// the gap was asked about all ten champions, the operator's own included.
function _amCapgapEnemyNames(lc) {
  const out = [];
  for (const pl of _amThreatEnemies(lc)) {
    const name = pl.championName || pl.rawChampionName || "";
    if (name) out.push(name);
  }
  return out;
}

// Host: resolve the operator's champion + the live enemy NAME roster + mode,
// then fetch (cache-guarded) + render. Idempotent (innerHTML rebuild each
// tick). Guards hide the chip when the mount, my champion, or the enemy
// roster is unavailable (e.g. CHAMPS index not loaded, between games).
function _amRenderCapabilityGap(p, ctx, isLive) {
  const block = (typeof document !== "undefined")
    ? document.getElementById("am-sugg-capability-gap") : null;
  if (!block) return;
  // S144-U-630: the key the chip wants now; an answer for any other key
  // (an earlier roster, or none between games) stores but never paints.
  _amCapgapWant = "";
  if (!isLive) { block.hidden = true; return; }
  const myChamp = (p && p.champion) || "";
  const lc = (ctx && ctx.liveclient) || null;
  const enemyNames = _amCapgapEnemyNames(lc);
  if (!myChamp || !enemyNames.length) { block.hidden = true; return; }
  const mode = String((ctx && ctx.mode) || "sr").toUpperCase();
  _amCapgapWant = _amCapgapKey(myChamp, enemyNames, mode);
  _amFetchCapabilityGap(myChamp, enemyNames, mode,
    () => renderCapabilityGapChip(block, _AM_CAPGAP_CACHE[_amCapgapKey(myChamp, enemyNames, mode)]));
  const cached = _AM_CAPGAP_CACHE[_amCapgapKey(myChamp, enemyNames, mode)];
  renderCapabilityGapChip(block, cached || null);
}

// Host wrapper for the action-queue combo panel (relocated from champ_select
// _csvRenderDsCombo). Reads the LIVE champion slug, parses the live input,
// fetches the per-hit timeline, repaints. The input listener is wired once so
// the panel never repaints the input (the operator's caret survives).
//
// RM-1330: /api/ds-combo answers 400 to any other mode, and state.mode also
// holds "classic" / "client" / "tft" / "jade" / "unsupported". The engine already
// scored those as SR, so folding them here keeps the numbers the card showed.
// S144-U-681: BRAWL is not passed through either. RC's brawl game is scored
// as SR by its own coach (see _SPK_MODE_MAP), so the card asks SR for it.
const _AM_DS_COMBO_MODES = new Set(["SR", "ARAM", "ARENA"]);

function _amDsComboMode(ctx) {
  const m = String((ctx && ctx.mode) || "SR").toUpperCase();
  return _AM_DS_COMBO_MODES.has(m) ? m : "SR";
}

function _amRenderDsCombo(block, p, ctx) {
  if (!block) return;
  const champion = (p && p.champion) || "";
  if (!champion) { block.hidden = true; return; }
  block.hidden = false;
  const modeUp = _amDsComboMode(ctx);
  const input = document.getElementById("csv-sugg-ds-combo-input");
  if (!input) {
    // First paint: panel builds the (defaulted) input row. Wire it + replay
    // so the next pass reads the input value and fetches.
    renderDsCombo(block, null, { champion });
    const inp = document.getElementById("csv-sugg-ds-combo-input");
    if (inp && !_AM_DS.comboWired) {
      inp.addEventListener("change", () => _amDsReplay());
      inp.addEventListener("input", () => _amDsReplay());
      _AM_DS.comboWired = true;
    }
    _amDsReplay();
    return;
  }
  const seq = parseSeqInput(input.value);
  const opts = {
    champion, level: parseInt((p && p.level) || 0, 10) || 11, items: [],
    seq, target_armor: 80, target_mr: 60, mode: modeUp,
  };
  fetchDsCombo(opts, _amDsReplay);
  renderDsCombo(block, getCachedDsCombo(opts), { champion });
}

// --- s171 step 4: map pane ------------------------------------------

// Static base image per mode. Falls back to /api/minimap-crop?mode=<x>
// when the static asset 404s. 1-PC (ADR-011, 2026-06-10): the dedicated
// off-box minimap stream is retired, so the static asset is PRIMARY for
// every mode the local DDragon mirror ships (map30 included); the crop
// endpoint stays as the onerror fallback - it serves the vision
// server's self-grab /latest-frame crop when a live frame exists.
const _AM_MAP_FILE = {
  sr:    "map11.png",
  aram:  "map12.png",
  arena: "map30.png",
  brawl: null, // no static asset; live crop endpoint only
};

function _amMapImg(mode) {
  if (mode === "brawl") return "/api/minimap-crop?mode=brawl";
  const ver = (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
  return "/data/ddragon/" + ver + "/img/map/" + _AM_MAP_FILE[mode];
}
// World-coordinate map sizes (Howling Abyss is smaller than SR). Same
// values as web/js/panels/replay_minimap.js MAP_WORLD.
const _AM_MAP_WORLD = {
  CLASSIC:    14800,
  ARAM:       13800,
  KIWI:       13800,
  URF:        14800,
  NEXUSBLITZ: 14800,
  ULTBOOK:    14800,
};
// Shared-vision modes: Live Client emits no positions because the
// whole map is visible to both teams. Suppress the dot overlay but
// still surface the summary line (N visible / N dead).
const _AM_SHARED_VISION = new Set(["ARAM", "KIWI"]);
// MIA threshold (s) - render the badge when missing_for_s exceeds this.
const _AM_MIA_THRESHOLD = 12;
// Gank-warning threshold (s) for enemy JG missing outside their jungle.
const _AM_GANK_THRESHOLD = 20;
// The faintest a canvas dot gets: a ghost long missing, and (S144-U-228)
// every last-known dot while the feed is stalled.
const _AM_GHOST_MIN_ALPHA = 0.25;
// S144-U-230: the one red behind the white bold text of the gank band and
// the MIA badge. Translucent, so 15 percent of the map shows through; the
// old rgba(220, 38, 38, 0.85) fell to 4.05:1 over a near-white patch. This
// red holds 5.13:1 over white and 8.14:1 over black (AA is 4.5:1).
const _AM_MAP_ALERT_BG = "rgba(185, 28, 28, 0.85)";
// Cadence: how often we re-poll /api/vision-state. 500ms, so dot
// positions don't lag.
const _AM_TICK_MS = 500;
// S144-U-224: a poll request still unanswered after this is aborted and
// settles as a failure. Under the 10 s stale cut (_AM_MAP_STALE_S), so a
// hang before the first answer says "vision feed did not load" well before
// a live feed could be called stalled.
const _AM_MAP_FETCH_TIMEOUT_MS = 5000;

const _AM_MAP = {
  attachedMode: null,    // last mode we rendered the shell for
  pollHandle:   null,    // setInterval handle
  vsCache:      null,    // last successful /api/vision-state response
  fitObserver:  null,    // ResizeObserver re-fitting the canvas (RM-1769)
  feed:         _amMapFeedTrack(),  // feed-age track (S144-U-221)
  inflight:     null,    // the one open poll request (S144-U-224)
};

function _renderAmMap(host, mode, payload) {
  // Allowed-mode gate. Arena/Brawl supported but rely on the live
  // minimap-crop endpoint since DDragon doesn't ship 30/33 statically.
  const knownMode = (mode in _AM_MAP_FILE) ? mode : "sr";
  if (_AM_MAP.attachedMode !== knownMode) {
    _AM_MAP.attachedMode = knownMode;
    if (_AM_MAP.fitObserver) {
      _AM_MAP.fitObserver.disconnect();
      _AM_MAP.fitObserver = null;
    }
    host.innerHTML = "";
    const shell = document.createElement("div");
    shell.className = "am-map-shell";
    // R30 (2026-06-24): map real-estate rethink. Live Client exposes no
    // champion coordinates (memory reference_liveclient_no_positions), so
    // the static map IMAGE can never plot live positions. It is demoted to
    // a SECONDARY capped figure BELOW the PRIMARY live-text intel (vision
    // status + the per-enemy roster), which carries the real mid-game
    // signal. Column shell: intel grows on top, figure capped below.
    shell.style.cssText = "position:relative;width:100%;height:100%;display:flex;flex-direction:column;gap:10px;min-height:0;";

    // PRIMARY: live text intel (status header + per-enemy roster).
    const intel = document.createElement("div");
    intel.className = "am-map-intel";
    const status = document.createElement("div");
    status.id = "am-map-status";
    status.className = "am-map-status";
    status.textContent = "loading vision...";
    intel.appendChild(status);
    // Per-enemy vision roster (2026-06-10). ARAM/Mayhem emit no champion
    // coordinates (Live Client position "NONE"), so this text column IS
    // the truthful per-enemy signal there: level + zone label for alive
    // enemies, ticking respawn countdown for dead ones, MIA age where
    // fog applies. Dots stay coordinate-gated (no fabricated positions).
    // R30: promoted out of the 46% absolute overlay into the primary intel.
    const roster = document.createElement("div");
    roster.id = "am-map-roster";
    roster.className = "am-map-roster";
    intel.appendChild(roster);
    shell.appendChild(intel);

    // SECONDARY: the static mode map (capped) + the ZOI/threat overlay
    // canvas + the gank band, bounded so it gives spatial context without
    // dominating. position:relative (CSS) anchors the absolute children.
    const figure = document.createElement("div");
    figure.className = "am-map-figure";
    const img = document.createElement("img");
    img.id = "am-map-img";
    img.src = _amMapImg(knownMode);
    img.alt = knownMode + " map";
    img.style.cssText = "max-width:100%;max-height:100%;object-fit:contain;display:block;";
    img.onerror = () => {
      // Fallback to live minimap-crop on local asset miss
      if (!img.dataset.fallback) {
        img.dataset.fallback = "1";
        img.src = "/api/minimap-crop?mode=" + encodeURIComponent(knownMode);
      } else {
        // No base image at all (no local asset + no live frame): keep a
        // visible box so the figure still occupies its slot.
        img.style.display = "none";
        figure.classList.add("am-map-noimg");
        _amFitOverlay();
      }
    };
    img.onload = () => {
      figure.classList.remove("am-map-noimg");
      _amDrawDots(_AM_MAP.vsCache);
    };
    figure.appendChild(img);
    // RM-1769: the canvas starts HIDDEN. An unsized canvas is a default
    // 300 x 150 box at the figure's top-left - off the map image, and past
    // a narrow figure (a horizontal scroller in the pane body). It is shown
    // only once _amFitOverlay has laid it exactly over the image box.
    const canvas = document.createElement("canvas");
    canvas.id = "am-map-overlay";
    canvas.style.cssText = "position:absolute;left:0;top:0;pointer-events:none;display:none;";
    figure.appendChild(canvas);
    const ganker = document.createElement("div");
    ganker.id = "am-map-gank";
    ganker.style.cssText = "position:absolute;left:0;right:0;bottom:0;padding:6px 10px;font-size:var(--fs-xs);color:#fff;background:" + _AM_MAP_ALERT_BG + ";font-weight:700;letter-spacing:0.4px;text-transform:uppercase;display:none;text-align:center;";
    figure.appendChild(ganker);
    shell.appendChild(figure);
    host.appendChild(shell);
    // RM-1769: re-fit (and re-draw) the canvas the moment the figure
    // or the image changes size - a window resize, or the pane re-laying
    // out as other panes fill - not on the next 500 ms vision poll, and
    // even when /api/vision-state never answers.
    if (typeof ResizeObserver === "function") {
      _AM_MAP.fitObserver = new ResizeObserver(() => {
        _amDrawDots(_AM_MAP.vsCache);
      });
      _AM_MAP.fitObserver.observe(figure);
      _AM_MAP.fitObserver.observe(img);
    }
    // Kick off the polling loop if not already running.
    _amStartMapPolling();
  }
  // Re-draw with cached vision state immediately so the user sees
  // something on the tick that triggered the render call.
  if (_AM_MAP.vsCache) _amDrawOverlay(_AM_MAP.vsCache);
}

function _amStartMapPolling() {
  if (_AM_MAP.pollHandle != null) return;
  const tick = () => {
    // Only poll while the active-match view is current - otherwise we
    // burn CPU + bandwidth on hidden surfaces.
    // S144-U-232: while away the page stops watching the feed, so the
    // track is marked unobserved; see _amMapStaleS. A stall already
    // judged stays judged (its age keeps running), so a return never
    // paints a stalled feed's counts as live.
    const view = document.body.dataset.view;
    if (view !== "active-match") {
      const feed = _AM_MAP.feed;
      if (!_amMapIsStale(_amMapStaleS(feed, Date.now()))) {
        feed.unobserved = true;
      }
      return;
    }
    // S144-U-220: a poll that fails with nothing cached says so instead of
    // leaving "loading vision..." up. S144-U-221: with an answer cached the
    // last line is repainted against the feed's age, so a feed that keeps
    // failing reads as stalled instead of repeating its counts (the next
    // tick retries either way).
    // S144-U-222: the cached repaint covers every layer (roster, dots,
    // gank band), so a dead feed's rows and band stand down with the line.
    const failed = () => {
      if (_AM_MAP.vsCache) {
        _amDrawOverlay(_AM_MAP.vsCache);
        return;
      }
      const status = document.getElementById("am-map-status");
      if (status) status.textContent = _AM_MAP_FEED_FAILED;
    };
    // S144-U-224: one request open at a time. The poll used to send one
    // every tick with no timeout, so a server that stopped answering
    // collected an open request per tick (34 to 35 after 15 s) and a hang before
    // the first answer left "loading vision..." up for good. A tick that
    // finds a request still open repaints the cached answer against the
    // feed's age and sends nothing; a request unanswered after
    // _AM_MAP_FETCH_TIMEOUT_MS is aborted and settles as a failure, so the
    // next tick asks again. A request dropped by _amMapDropInflight (the
    // poll stopped) never paints.
    if (_AM_MAP.inflight) {
      if (_AM_MAP.vsCache) _amDrawOverlay(_AM_MAP.vsCache);
      return;
    }
    const ctl = (typeof AbortController === "function")
      ? new AbortController() : null;
    const req = { ctl: ctl, timer: null };
    _AM_MAP.inflight = req;
    // True once, for the request that is still the open one.
    const settle = () => {
      if (_AM_MAP.inflight !== req) return false;
      _AM_MAP.inflight = null;
      // S144-U-232: a request that settles while the view is shown (the
      // one still open on a return, or the first sent after it) observes
      // the track again, whatever the outcome, before its answer or
      // failure paints. One settling while away leaves the mark.
      if (document.body.dataset.view === "active-match") {
        _AM_MAP.feed.unobserved = false;
      }
      if (req.timer !== null) {
        clearTimeout(req.timer);
        req.timer = null;
      }
      return true;
    };
    req.timer = setTimeout(() => {
      req.timer = null;
      if (!settle()) return;
      if (ctl) ctl.abort();
      failed();
    }, _AM_MAP_FETCH_TIMEOUT_MS);
    const opts = { cache: "no-store" };
    if (ctl) opts.signal = ctl.signal;
    fetch("/api/vision-state", opts)
      .then((r) => r.ok ? r.json() : releaseBody(r))  // RM-2174
      .then((vs) => {
        if (!settle()) return;
        if (vs) {
          _amMapNoteFeed(_AM_MAP.feed, vs, Date.now());
          _AM_MAP.vsCache = vs;
          _amDrawOverlay(vs);
        } else {
          failed();
        }
      })
      .catch(() => {
        if (settle()) failed();
      });
  };
  tick();   // fire immediately so the first draw isn't 500ms late
  _AM_MAP.pollHandle = setInterval(tick, _AM_TICK_MS);
}

// S144-U-224: abort and forget the open poll request, so an answer that
// lands after the poll stopped neither fills the reset cache nor paints.
function _amMapDropInflight() {
  const req = _AM_MAP.inflight;
  _AM_MAP.inflight = null;
  if (!req) return;
  if (req.timer !== null) {
    clearTimeout(req.timer);
    req.timer = null;
  }
  if (req.ctl) req.ctl.abort();
}

// mm:ss from the vision-state game clock - the visibly-ticking heartbeat
// in shared-vision modes where no champion coordinates exist.
function _amClock(t) {
  const s = Math.max(0, Math.floor(+t || 0));
  return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0");
}

// S144-U-661: the #am-sub subtitle clock. Every coach serves game_time_s
// (coaches/_base_coach.py mirror_live_stats maps game_seconds onto it) and
// the header #game-time pill (main.js) reads it first; only the ARAM and
// Brawl coaches also write a "M:SS" game_time string. Reading game_time
// alone left a live Arena row's subtitle at "ARENA - Vayne - - -" while the
// header showed a clock. Same source order and rule as the header, so the
// two never disagree; "-" when neither field is usable. S144-U-725: whole
// elapsed seconds (floor), as the game HUD, the coach strings and _amClock
// count them, never rounded a second ahead (18:27.7 reads 18:27).
// S144-U-726: the live feed's clock comes first. The TFT coach file is
// written only when its advice changes (tft/tft_coach_engine.py) and the
// server fills only blank coach keys from the live summary, so a served row
// carried coach game_time_s 1074.7 beside liveclient 1086.8 ("18:06"): the
// header read 17:54 while the overlay read 18:06. Source order, shared with
// the header (main.js renderHeader): lc.game_time_s (the /api/state
// liveclient summary, dashboard/_liveclient.py), then the coach's
// game_time_s; null when neither is a finite number (the caller then falls
// back to the coach's "M:SS" string). The raw Live Client envelope the
// ui_mock fixtures carry (gameData.gameTime) is not read: its coach carries
// the same clock.
export function amGameClockSeconds(p, lc) {
  const ok = (v) => typeof v === "number" && Number.isFinite(v);
  if (lc && typeof lc === "object" && !Array.isArray(lc) && ok(lc.game_time_s)) {
    return lc.game_time_s;
  }
  return p && ok(p.game_time_s) ? p.game_time_s : null;
}

// S144-U-1004: the game clock never runs backwards inside one game. The
// server serves an EMPTY liveclient summary whenever the relay's last frame
// is over 5 s old (dashboard/_liveclient.py liveclient_summary, `age_s > 5`),
// so a relay stall mid-game dropped the header pill and the subtitle back to
// the coach's game_time_s, the clock of its last write: a row that read
// 18:30 from the feed read 18:27 on the next tick, then jumped forward again
// when the feed came back. The last live clock is held per mode; a tick with
// no live clock shows the coach clock only once it has caught up with it.
// The hold is forgotten between games (renderHeader on a "client" row) and
// never crosses modes. No mode (the idle-line probe, the pure helper's own
// tests) means no hold. Guard: tests/snapshot_panels/
// test_game_clock_never_runs_back_s144u1004.py.
let _amHeldClock = null;

export function amHeldGameClockSeconds(p, lc, mode) {
  const s = amGameClockSeconds(p, lc);
  if (typeof mode !== "string" || !mode) return s;
  const live = !!lc && typeof lc === "object" && !Array.isArray(lc)
    && typeof lc.game_time_s === "number" && Number.isFinite(lc.game_time_s);
  if (live) {
    _amHeldClock = { mode, s };
    return s;
  }
  if (s !== null && _amHeldClock && _amHeldClock.mode === mode && s < _amHeldClock.s) {
    return _amHeldClock.s;
  }
  return s;
}

export function amForgetHeldGameClock() {
  _amHeldClock = null;
}

function _amSubClock(p, lc, mode) {
  const s = amHeldGameClockSeconds(p, lc, mode);
  if (s !== null) {
    const t = Math.max(0, Math.floor(s));
    return Math.floor(t / 60) + ":" + String(t % 60).padStart(2, "0");
  }
  const g = p && p.game_time;
  return (typeof g === "string" && g.trim()) ? g.trim() : "-";
}

// S144-U-662: the CALL pane line when a live coach payload has nothing to
// paint (immediate, action, next and objective all empty), as [label, value].
// The Arena coach never writes objective and the server blanks the other
// three while a game is live (B4), so every live Arena tick reached the old
// "waiting for coach tick..." line, which claimed the coach had not ticked
// while the same row carried its clock, round and record. A coach with a
// clock (the one _amSubClock reads) has ticked: it reads "live calls are off
// in game" while the B4 client gate is closed, else "no call this tick". A
// coach with no clock is still waiting.
// S144-U-670: the state the idle line's B4 gate question is asked about. The
// ui_mock dispatch (main.js _amMockDispatch) passes ctx.gate built from the
// fixture it renders, a state-shaped {mode_key, liveclient, lcu}; the live
// path passes none and the cached envelope answers, as before. Only a plain
// object counts; anything else falls back to the envelope.
function _amIdleGateState(ctx, latest) {
  const g = ctx && typeof ctx === "object" && Object.hasOwn(ctx, "gate") ? ctx.gate : null;
  return g && typeof g === "object" && !Array.isArray(g) ? g : latest;
}

// S144-U-678: a row the server marks coaching_disabled (the mode's live
// coaching is off by policy, dashboard/_state_builder.py
// _mark_policy_disabled) has no coach running, so neither "waiting" nor
// "running" is true. Only the literal true counts.
function _amCallIdleLine(p, allowed) {
  if (p && p.coaching_disabled === true) {
    return ["COACH", "off - live coaching is disabled"];
  }
  if (_amSubClock(p) === "-") return ["RIGHT NOW", "waiting for coach tick..."];
  return ["COACH", allowed ? "running - no call this tick"
                           : "running - live calls are off in game"];
}

// S144-U-220: the status line for one /api/vision-state answer. The counts
// only when the tracker knows at least one enemy: the server sends {} when no
// vision state exists (dashboard/routes_diag.py _serve_vision_state) and
// core/vision_tracker.py reports an all-zero summary until it resolves the
// active player's team, and "0 visible - 0 MIA - 0 dead" for either claimed
// every enemy was accounted for. The clock stays when the feed carries one.
const _AM_MAP_NO_ENEMIES = "no enemy vision yet";
// The line for a poll that failed with no answer cached (it said
// "loading vision..." for the rest of the game).
const _AM_MAP_FEED_FAILED = "vision feed did not load";

// S144-U-221: a stalled feed. core/vision_tracker.py stamps every state it
// writes with t_now = time.time() (every 0.75 s); when the Live Client relay
// goes stale it stops writing, and data/vision_state.json keeps its last
// in-game state, which /api/vision-state keeps serving with a 200. The line
// repainted those counts for the rest of the game. The age is measured on
// THIS page's clock from the last poll that brought a new t_now, so a skew
// between the box and the viewer cannot fake a stall. 10 s is the cut the SR
// coach prompt applies to the same file (coach_integration/_sr_prompt.py
// _vision_tracker_locs).
const _AM_MAP_STALE_S = 10;

// Feed-age bookkeeping: { seen, tNow, at, unobserved } - whether any answer
// arrived, the last t_now seen, the page time (ms) it was first seen, and
// (S144-U-232) whether the page stopped watching the feed since.
function _amMapFeedTrack() {
  return { seen: false, tNow: undefined, at: 0, unobserved: false };
}

// Note one successful answer. A new numeric t_now is an advance; an answer
// without a numeric t_now cannot be judged, so its arrival counts as one. A
// non-object is no answer.
function _amMapNoteFeed(track, vs, nowMs) {
  if (!track || !vs || typeof vs !== "object") return;
  const t = vs.t_now;
  const judged = typeof t === "number" && Number.isFinite(t);
  if (!track.seen || !judged || t !== track.tNow) {
    track.seen = true;
    track.tNow = judged ? t : undefined;
    track.at = nowMs;
  }
}

// Seconds since the feed last advanced; null before any answer. Never
// negative (a page clock stepping back reads as fresh).
// S144-U-232: null while the track is unobserved. The poll sends nothing
// while another view is shown, so on return `at` is as old as the time
// away, and the view-change repaint called a feed that wrote the whole time
// "stalled 15s ago" (roster "no feed", gank band down) until the first poll
// after the return landed. The first request to settle on the view clears
// the mark (success, failure or timeout), so a feed that stalled while away
// reads stalled, with its whole age, one request later (at most the 5 s
// request timeout); a stall judged before leaving is never marked.
function _amMapStaleS(track, nowMs) {
  if (!track || !track.seen || track.unobserved) return null;
  return Math.max(0, (nowMs - track.at) / 1000);
}

// S144-U-222: the one stale cut every MAP layer reads - the status line,
// the roster rows and the gank band. A non-number or non-finite age is not a
// stall.
function _amMapIsStale(staleS) {
  return typeof staleS === "number" && Number.isFinite(staleS)
    && staleS >= _AM_MAP_STALE_S;
}

// S144-U-222: one roster row's state and text. While the feed is stalled the
// row claims nothing live - "on bridge" in green, an "MIA 12s" that stopped
// counting and a "DEAD 18s" respawn countdown that never ticked all read a
// frozen answer as live - so it reads "no feed" in a neutral state; the status
// line above names the game time the feed stalled at.
function _amMapRosterState(e, stale) {
  if (stale) return { state: "stale", text: "no feed" };
  e = (e && typeof e === "object") ? e : {};
  if (e.is_dead) {
    const rs = (e.respawn_in_s != null)
      ? " " + Math.ceil(e.respawn_in_s) + "s" : "";
    return { state: "dead", text: "DEAD" + rs };
  }
  if (e.visible) {
    return {
      state: "ok",
      text: String(e.last_seen_zone || "visible").replace(/_/g, " "),
    };
  }
  const ms = (e.missing_for_s != null)
    ? " " + Math.round(e.missing_for_s) + "s" : "";
  return { state: "mia", text: "MIA" + ms };
}

function _amMapStatusText(vs, staleS) {
  const ok = vs && typeof vs === "object" && !Array.isArray(vs);
  const clock = (ok && vs.game_time != null)
    ? _amClock(vs.game_time) + " - " : "";
  const summary = ok ? vs.summary : null;
  if (!summary || typeof summary !== "object" || Array.isArray(summary)) {
    return clock + _AM_MAP_NO_ENEMIES;
  }
  const visible = summary.visible_count | 0;
  const missing = summary.missing_count | 0;
  const dead    = summary.dead_count | 0;
  if (visible + missing + dead <= 0) return clock + _AM_MAP_NO_ENEMIES;
  if (_amMapIsStale(staleS)) {
    const at = (vs.game_time != null) ? " at " + _amClock(vs.game_time) : "";
    return `vision feed stalled${at} - ${Math.floor(staleS)}s ago`;
  }
  const shared = _AM_SHARED_VISION.has(String(vs.game_mode || "").toUpperCase());
  return shared
    ? `${clock}${visible} on bridge - ${dead} dead`
    : `${clock}${visible} visible - ${missing} MIA - ${dead} dead`;
}

// Text layers (status line + per-enemy roster). Deliberately independent
// of the base image: the old draw bailed on !img.naturalWidth, so a
// missing map PNG froze the whole panel on "loading vision..." even
// while /api/vision-state was live and fresh.
function _amUpdateMapText(vs) {
  const status = document.getElementById("am-map-status");
  const roster = document.getElementById("am-map-roster");
  const enemies = (vs && vs.enemies) || {};
  const staleS = _amMapStaleS(_AM_MAP.feed, Date.now());
  const stale = _amMapIsStale(staleS);

  // S144-U-979: this runs on every 500 ms vision tick, fresh answer or
  // cached, so each layer is written only when its words change. The status
  // line used to swap its text node twice a second with the same words, and
  // the roster was thrown away and re-made twice a second with the same
  // rows - a mutation record and a map-pane invalidation each, for nothing.
  if (status) {
    const words = _amMapStatusText(vs, staleS);
    if (status.textContent !== words) status.textContent = words;
  }

  if (roster) {
    const rows = [];
    for (const [name, e] of Object.entries(enemies)) {
      if (!e || typeof e !== "object") continue;
      const rowState = _amMapRosterState(e, stale);
      rows.push({
        state: rowState.state,
        name: String(name).slice(0, 10),
        lvl: e.level ? "lv" + e.level : "",
        text: rowState.text,
      });
    }
    // The rows' words and states, kept on the roster node itself, so a
    // shell rebuilt by _renderAmMap (a fresh, empty roster) always paints.
    const key = JSON.stringify(rows);
    if (roster._amRowsKey !== key) {
      roster._amRowsKey = key;
      const frag = document.createDocumentFragment();
      for (const r of rows) {
        const row = document.createElement("div");
        row.className = "am-mr-row";
        row.dataset.state = r.state;
        const nm = document.createElement("span");
        nm.className = "am-mr-name";
        nm.textContent = r.name;
        row.appendChild(nm);
        if (r.lvl) {
          const lvl = document.createElement("span");
          lvl.className = "am-mr-lvl";
          lvl.textContent = r.lvl;
          row.appendChild(lvl);
        }
        const st = document.createElement("span");
        st.className = "am-mr-state";
        st.textContent = r.text;
        row.appendChild(st);
        frag.appendChild(row);
      }
      roster.replaceChildren(frag);
    }
  }
}

function _amDrawOverlay(vs) {
  // Text layers first - they must tick even when the base image is
  // missing (no local asset + no live crop frame).
  _amUpdateMapText(vs);
  _amDrawDots(vs);
}

// RM-1769: lay the overlay canvas exactly over the rendered image box
// and show it; hide it when there is no image to lie over (still loading,
// or the am-map-noimg branch) or the box is degenerate. Returns the canvas
// pixel size {w, h}, or null when hidden. Pure geometry - the vision text
// layers never depend on it.
function _amFitOverlay() {
  const img    = document.getElementById("am-map-img");
  const canvas = document.getElementById("am-map-overlay");
  if (!canvas) return null;
  const hide = () => { canvas.style.display = "none"; return null; };
  if (!img || img.style.display === "none") return hide();
  if (!img.complete || !img.naturalWidth) return hide();
  const rect = img.getBoundingClientRect();
  const hostRect = img.parentElement.getBoundingClientRect();
  const w = Math.round(rect.width);
  const h = Math.round(rect.height);
  if (w < 4 || h < 4) return hide();
  canvas.style.left   = (rect.left - hostRect.left) + "px";
  canvas.style.top    = (rect.top  - hostRect.top)  + "px";
  canvas.style.width  = w + "px";
  canvas.style.height = h + "px";
  canvas.style.display = "block";
  if (canvas.width  !== w) canvas.width  = w;
  if (canvas.height !== h) canvas.height = h;
  return { w, h };
}

// S144-U-229: the MIA badge's font size in canvas px - the resolved
// --fs-xs floor (web/css/tokens.css), read off the canvas so a theme or a
// scale that moves the token moves the badge with it. The overlay canvas
// is sized 1:1 to CSS px (_amFitOverlay), so a CSS px is a canvas px.
// Falls back to 16 when the token does not resolve to a positive number.
function _amMapBadgeFs(canvas) {
  const fs = parseFloat(
    getComputedStyle(canvas).getPropertyValue("--fs-xs"));
  return fs > 0 ? fs : 16;
}

// S144-U-231: the MIA badge text. The /api/vision-state `enemies` keys are
// Live Client display names (core/vision_tracker.py), so the badge draws
// the whole name - "Nidalee 25s", "Tahm Kench 25s" - the same name the
// gank band prints. Only when the tag is wider than maxW (measure = the
// canvas measureText width) is the name cut and ended with "...", keeping
// at least one letter; the seconds are never cut.
// S144-U-247: "..." is 3 chars, so a cut of a short name is WIDER than the
// whole tag ("Vi 25s" -> "V... 25s"), and the one-letter last resort was
// returned unmeasured. When no candidate fits, the narrowest one is drawn
// (a tie keeps the longer name, the whole tag first), so the badge is
// never wider than the uncut name.
function _amMapBadgeTag(name, secs, maxW, measure) {
  const nm = String(name || "") || "?";
  const tail = ` ${Math.round(secs)}s`;
  let best = nm + tail;
  let bestW = measure(best);
  if (bestW <= maxW) return best;
  for (let n = nm.length - 1; n >= 1; n--) {
    const head = nm.slice(0, n).trimEnd();
    if (!head) continue;
    const cut = head + "..." + tail;
    const cutW = measure(cut);
    if (cutW <= maxW) return cut;
    if (cutW < bestW) { best = cut; bestW = cutW; }
  }
  return best;
}

// S144-U-231: where the MIA badge goes - {bx: the text's left x, top: the
// red box's top y}. Right of the dot with the box's bottom on the dot's
// centre line, pulled inside the far edges, and then (applied last, so it
// wins on a canvas too small for the box) never left of 4 px or above
// 2 px. The old order let the far-edge bound win and start the box at a
// negative coordinate on a canvas under about 26 px tall.
function _amMapBadgeBox(px, py, txtW, boxH, w, h) {
  const bx = Math.max(4, Math.min(w - txtW - 8, px + 8));
  const top = Math.max(2, Math.min(h - boxH - 2, py - boxH));
  return { bx, top };
}

// Dot / MIA-badge / gank-band layer. Called by every vision tick (through
// _amDrawOverlay) and by the fit observer on a resize, with the cached
// state (null before the first answer: fit only, nothing to draw).
function _amDrawDots(vs) {
  const canvas = document.getElementById("am-map-overlay");
  const ganker = document.getElementById("am-map-gank");
  // S144-U-222: a stalled feed raises no gank warning - "missing 25s" off a
  // frozen answer is a number that stopped counting, not a jungler on the
  // way. Taken down before the fit, so a figure with no image to lie over
  // cannot leave a stale band up either.
  const stale = !!vs && _amMapIsStale(_amMapStaleS(_AM_MAP.feed, Date.now()));
  if (stale && ganker) ganker.style.display = "none";
  const fit = _amFitOverlay();
  if (!fit) return;
  const { w, h } = fit;

  const ctx = canvas.getContext("2d");
  ctx.clearRect(0, 0, w, h);
  if (!vs) return;

  const enemies = (vs && vs.enemies) || {};
  const enemyList = Object.entries(enemies);
  const gameModeUp = String((vs && vs.game_mode) || "").toUpperCase();
  const shared = _AM_SHARED_VISION.has(gameModeUp);

  // Shared-vision (ARAM/Mayhem): Live Client emits no positions, so
  // there are no truthful coordinates to dot - the roster column above
  // carries the per-enemy state instead.
  if (shared) {
    if (ganker) ganker.style.display = "none";
    return;
  }

  const mapSize = _AM_MAP_WORLD[gameModeUp] || 14800;
  const badgeFs = _amMapBadgeFs(canvas);
  function project(x, z) {
    // Game origin = bottom-left, z grows up. Canvas y grows down -> flip.
    return [(x / mapSize) * w, h - (z / mapSize) * h];
  }

  // Gank warning: enemy with role-hint "JUNGLE" missing > _AM_GANK_THRESHOLD.
  // The vision_state schema doesn't carry role directly, so detect by
  // smite or by champion category. For now, surface ANY enemy missing
  // over the threshold whose last_seen_zone is "ENEMY_JUNGLE" or null
  // and whose missing_for_s exceeds the threshold.
  let gankAlert = null;

  for (const [name, e] of enemyList) {
    if (e.is_dead) continue;
    const pos = e.last_seen_pos;
    if (!pos || typeof pos.x !== "number") continue;
    const [px, py] = project(pos.x, pos.z);
    const missing = e.missing_for_s || 0;

    // S144-U-228: a stalled feed vouches for no position. Every enemy with a
    // last position is drawn as a faint last-known dot - the ghost floor a
    // long-missing enemy already gets - with no MIA badge, since its seconds
    // stopped counting. A bright ringed dot reads as "seen right now".
    if (stale) {
      ctx.beginPath();
      ctx.arc(px, py, 6, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(240, 126, 139, ${_AM_GHOST_MIN_ALPHA})`;
      ctx.fill();
      ctx.strokeStyle = `rgba(255, 255, 255, ${_AM_GHOST_MIN_ALPHA * 0.7})`;
      ctx.lineWidth = 1;
      ctx.stroke();
      continue;
    }

    if (e.visible) {
      // Bright current-position dot
      ctx.beginPath();
      ctx.arc(px, py, 6, 0, Math.PI * 2);
      ctx.fillStyle = "rgba(240, 126, 139, 0.95)";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 1.5;
      ctx.stroke();
    } else {
      // Ghost dot fading with missing time
      const alpha = Math.max(_AM_GHOST_MIN_ALPHA, 1.0 - missing / 30);
      ctx.beginPath();
      ctx.arc(px, py, 6, 0, Math.PI * 2);
      ctx.fillStyle = `rgba(240, 126, 139, ${alpha})`;
      ctx.fill();
      ctx.strokeStyle = `rgba(255, 255, 255, ${alpha * 0.7})`;
      ctx.lineWidth = 1;
      ctx.stroke();
      // MIA badge. S144-U-229: the tag reads at --fs-xs (it was bold
      // 10px, under the floor); the red box is sized to that font, its
      // bottom at the dot's centre line, and clamped inside the canvas.
      // S144-U-231: the whole name, cut with "..." only when the tag is
      // wider than the canvas (it was cut to 6 chars: "Nidale", "Tahm K").
      if (missing > _AM_MIA_THRESHOLD) {
        ctx.font = `bold ${badgeFs}px sans-serif`;
        ctx.textBaseline = "top";
        const tag = _amMapBadgeTag(name, missing, w - 12,
          (s) => ctx.measureText(s).width);
        const txtW = ctx.measureText(tag).width;
        const boxH = badgeFs + 6;
        const { bx, top } = _amMapBadgeBox(px, py, txtW, boxH, w, h);
        ctx.fillStyle = _AM_MAP_ALERT_BG;
        ctx.fillRect(bx - 3, top, txtW + 6, boxH);
        ctx.fillStyle = "#fff";
        ctx.fillText(tag, bx, top + 3);
      }
      // Gank-watch: jungler-shaped missing pattern
      if (missing > _AM_GANK_THRESHOLD
          && (e.last_seen_zone === "ENEMY_JUNGLE"
              || e.last_seen_zone === "RIVER"
              || e.last_seen_zone === null)) {
        gankAlert = `${name} missing ${Math.round(missing)}s - ward / back off`;
      }
    }
  }

  if (ganker) {
    if (gankAlert) {
      ganker.textContent = "WARN " + gankAlert;
      ganker.style.display = "block";
    } else {
      ganker.style.display = "none";
    }
  }
}

// S144-U-479: the spike-curve "now" marker minute. /api/state.liveclient is
// dashboard/_liveclient.py liveclient_summary(), which sends the game clock
// as game_time_s (whole seconds, 0.._MAX_GAME_S) and never a gameData block;
// only the ?ui_mock=1 Active Match fixtures carry the raw Live Client
// envelope (gameData.gameTime). Reading gameData alone pinned the live marker
// at minute 0 for the whole game. The summary key wins, the raw envelope is
// the fallback, and an absent or junk clock is null (no marker) - never a
// fabricated minute 0. The minute is clamped to the 0..40 axis.
function _amLiveNowMinute(lc) {
  if (!lc || typeof lc !== "object" || Array.isArray(lc)) return null;
  const ok = (v) => typeof v === "number" && Number.isFinite(v) && v >= 0;
  let secs = null;
  if (ok(lc.game_time_s)) {
    secs = lc.game_time_s;
  } else {
    const gd = lc.gameData;
    if (gd && typeof gd === "object" && !Array.isArray(gd) && ok(gd.gameTime)) {
      secs = gd.gameTime;
    }
  }
  if (secs === null) return null;
  return Math.min(40, Math.round(secs / 60));
}

// Spike-curve sparkline render helper (UX win 2026-05-20). Pulls 5+5
// champion ids from liveclient allPlayers, splits by team-of-active-
// player, looks up each champ's DDragon `key` integer via the champ
// index loaded by main.js (window.CHAMP_INDEX, name -> {key, id}),
// fetches /api/spike-curve, and renders. Skips silently when:
//   - mount node missing (older HTML cache)
//   - mode not supported (TFT / KIWI variants that aren't SR/ARAM)
//   - liveclient missing or allPlayers length != 10
//   - any champion name fails to resolve to a numeric key
//
// Re-fetch policy: spike_curve.js memoizes by (sorted ally + enemy ids,
// mode). One champ-select lock + same mode = one network call.
// S144-U-610: this strip and the draft-elo chip need the champion index
// (CHAMPS.byId, items_index.js rc:champs-ready) and an async answer. Both
// used to wait for the next CHANGED state envelope (the SSE gate drops an
// identical one; a quiet stream or the ui_mock page sends none), so a render
// that beat the index kept the empty shell and a landed answer painted
// nothing. Each strip keeps its newest ctx and re-runs from it on either
// landing.
const _AM_LAND = { curve: null, elo: null, wired: false };
function _amCurveReplay() {
  if (_AM_LAND.curve) _renderSpikeCurveFromCtx(_AM_LAND.curve[0]);
}
function _amDraftEloReplay() {
  if (_AM_LAND.elo) _renderDraftEloFromCtx(_AM_LAND.elo[0]);
}
function _wireAmChampsReady() {
  if (_AM_LAND.wired || typeof document === "undefined" || !document
      || typeof document.addEventListener !== "function") return;
  _AM_LAND.wired = true;
  document.addEventListener("rc:champs-ready", () => {
    _amCurveReplay();
    _amDraftEloReplay();
  });
}

function _renderSpikeCurveFromCtx(ctx) {
  _AM_LAND.curve = [ctx];
  _wireAmChampsReady();
  const mount = _AM.spikeCurve();
  if (!mount) return;
  const lc = (ctx && ctx.liveclient) || null;
  const modeLow = String((ctx && ctx.mode) || "").toLowerCase();
  const spkMode = _SPK_MODE_MAP[modeLow];
  // S144-U-665: Arena too. /api/spike-curve answers only a 5 v 5 roster and
  // an Arena lobby is teams of two, so the strip read "power curve
  // unavailable" all game. The spike MARKERS strip is per champion and keeps
  // its ARENA mode (_SPK_MODE_MAP stays whole for it).
  if (!spkMode || spkMode === "ARENA") {
    // Unsupported mode (TFT / lobby / unknown / Arena). Hide the container
    // so it doesn't reserve 40px of empty space.
    if (mount.dataset.spkState !== "hidden") {
      mount.dataset.spkState = "hidden";
      mount.style.display = "none";
      mount.innerHTML = "";
    }
    return;
  }
  mount.style.display = "";

  if (!lc || !Array.isArray(lc.allPlayers) || lc.allPlayers.length !== 10) {
    // No liveclient yet, or wrong-shape team (sub-5v5 modes are not
    // wired through the spike-curve backend). Render the unavailable
    // placeholder; the existing fail-soft path in renderSpikeCurve
    // handles this.
    renderSpikeCurve(mount, null, null, null, null, {});
    return;
  }

  const myTeam = _resolveMyTeam(lc);
  if (!myTeam) {
    renderSpikeCurve(mount, null, null, null, null, {});
    return;
  }

  // Lookup champion numeric keys through the shared _champNumericKey helper
  // (memoized reverse of CHAMPS.byId, which is {numericKey -> Slug}). The
  // liveclient championName may carry spaces / apostrophes ("Lee Sin",
  // "Kha'Zix") that the slug strips; the helper normalizes both sides.
  if (!CHAMPS.byId || !Object.keys(CHAMPS.byId).length) {
    renderSpikeCurve(mount, null, null, null, null, {});
    return;
  }

  const allyIds = [];
  const enemyIds = [];
  for (const pl of lc.allPlayers) {
    if (!pl || typeof pl !== "object") continue;
    // S144-U-217: championName alone misses Wukong / Nunu & Willump, and this
    // strip needs all ten champions; the helper tries the stripped key first.
    const numKey = _amLiveChampKey(pl);
    if (!numKey) continue;
    if (pl.team === myTeam) {
      allyIds.push(numKey);
    } else {
      enemyIds.push(numKey);
    }
  }

  if (allyIds.length !== 5 || enemyIds.length !== 5) {
    renderSpikeCurve(mount, null, null, null, null, {});
    return;
  }

  // Live game time -> minutes (rounded): the summary's game_time_s, else the
  // raw envelope's gameData.gameTime (S144-U-479). null = no "now" marker
  // (the sparkline still renders the curves).
  const nowMinute = _amLiveNowMinute(lc);

  // Cache-or-fetch. fetchSpikeCurve memoizes; a cold fetch and a stale
  // hit's revalidation both repaint through _amCurveReplay when the answer
  // lands (S144-U-610 cold, S144-U-614 stale).
  const cached = getCachedSpikeCurve(allyIds, enemyIds, spkMode, _amCurveReplay);
  if (!cached) {
    fetchSpikeCurve(allyIds, enemyIds, spkMode, _amCurveReplay);
    renderSpikeCurve(mount, null, null, null, nowMinute, {});
    return;
  }

  renderSpikeCurve(
    mount,
    cached.ally,
    cached.enemy,
    cached.peaks,
    nowMinute,
    { item_minutes: _SPK_ITEM_MINUTES, phases: cached.phases },
  );
}

// Live power-spike markers (competitor lift #4, 2026-05-30). Discrete
// level (6/11/16) + item-completion (1/2/3) "now you can fight" markers
// for the OPERATOR's own champion, keyed to live level + owned items.
// Re-fetch: getCachedSpikeMarkers memoizes; the next state tick paints
// once the cache lands (mirrors _renderSpikeCurveFromCtx). The live
// game-clock cursor on the strip is OWED (live-game-only visual).
// Operator fix 2026-06-10: items are the resolved owned-item IDS (the
// old p.items read was empty live) and the item-pip count is the
// FINISHED-item count from ITEM_COSTS, not raw inventory length.
// S144-U-609: the finished-item count reads ITEM_COSTS, which lands ASYNC
// (items_index.js rc:item-costs-ready), and the strip's answer lands async
// too. Both used to wait for the next CHANGED state envelope (the SSE gate
// drops an identical one; a quiet stream or the ui_mock page sends none), so
// a pre-cost render kept a 0 count and a landed answer painted nothing. The
// strip keeps its newest inputs and re-runs from them on either landing.
const _AM_SPM = { args: null, wired: false };
function _amSpikeMarkersReplay() {
  if (_AM_SPM.args) _renderSpikeMarkersFromCtx(..._AM_SPM.args);
}
function _wireAmSpikeCostsReady() {
  if (_AM_SPM.wired || typeof document === "undefined" || !document
      || typeof document.addEventListener !== "function") return;
  _AM_SPM.wired = true;
  document.addEventListener("rc:item-costs-ready", _amSpikeMarkersReplay);
}

function _renderSpikeMarkersFromCtx(ctx, p, ownedIds) {
  _AM_SPM.args = [ctx, p, ownedIds];
  _wireAmSpikeCostsReady();
  const mount = _AM.spikeMarkers();
  if (!mount) return;
  const modeLow = String((ctx && ctx.mode) || "").toLowerCase();
  const spkMode = _SPK_MODE_MAP[modeLow];
  const champ = (p && p.champion) || "";
  const level = parseInt((p && p.level) || 0, 10) || 0;
  // RM-2164: a distributed build never paints (or fetches) the power-spike strip.
  if (isDistribution() || !spkMode || !champ || level <= 0) {
    if (mount.dataset.smState !== "hidden") {
      mount.dataset.smState = "hidden";
      mount.style.display = "none";
      mount.innerHTML = "";
    }
    return;
  }
  mount.style.display = "";
  mount.dataset.smState = "live";
  const items = Array.isArray(ownedIds) ? ownedIds : [];
  const itemCount = _amCompletedItemCount(items);
  const cached = getCachedSpikeMarkers(champ, level, itemCount, spkMode, items);
  if (!cached) {
    fetchSpikeMarkers(champ, level, items, spkMode, itemCount, _amSpikeMarkersReplay);
    renderSpikeMarkers(mount, null);
    return;
  }
  renderSpikeMarkers(mount, cached);
}

// Ward Coverage Heat Strip tick (UX wave 1, 2026-05-20). Fetches a 90s
// rolling window from /api/ward-heat (client-side polled at 4s) and
// renders the cached payload. Cache + sig-dedup live in ward_heat.js.
function _renderWardHeatTick(ctx) {
  const mount = _AM.wardHeat();
  if (!mount) return;
  // ARAM is the single Howling Abyss bridge, so the strip's per-lane
  // TOP/JG/MID/BOT x2-team breakdown is meaningless (6 of 8 cells are
  // permanent dead space - all action is mid). Hide it in ARAM; the MAP
  // intel MIA roster already carries ARAM vision.
  // S144-U-663: Arena too. The producer (core/ward_producer.py) records only
  // Warding Totem / Farsight / Control Ward, all unavailable on map 30, and
  // Arena has no lanes, so the strip read "no wards yet" all game and polled
  // /api/ward-heat for nothing. SR (and Brawl, on SR) keep the strip.
  const modeLow = String((ctx && ctx.mode) || "sr").toLowerCase();
  if (modeLow === "aram" || modeLow === "arena") {
    if (mount.style.display !== "none") mount.style.display = "none";
    return;
  }
  if (mount.style.display === "none") mount.style.display = "";
  // Schedule a background refresh (returns immediately if a fetch is
  // in flight or the cache is fresh).
  fetchWardHeat();
  const cached = getCachedWardHeat();
  renderWardHeat(mount, cached);
}

// Draft Elo chip (UX wave 2, 2026-05-20). Pulls 5+5 champion ids from
// the liveclient block, fetches /api/draft-elo once per (sorted ally +
// sorted enemy + queue) tuple (5-min cache on both ends), renders a
// compact chip in the BUILD pane head. Skips silently when:
//   - mount node missing (older HTML cache)
//   - liveclient missing or allPlayers length != 10
//   - mode unsupported (only SR/ARAM 5v5 produce a useful draft prior;
//     ARAM is still a valid 5v5 prior over the same DB)
//   - any champion fails to resolve to a numeric key
function _renderDraftEloFromCtx(ctx) {
  _AM_LAND.elo = [ctx];
  _wireAmChampsReady();
  const mount = _AM.draftElo();
  if (!mount) return;
  const lc = (ctx && ctx.liveclient) || null;
  const modeLow = String((ctx && ctx.mode) || "").toLowerCase();
  // Only enable in 5v5 modes where the cross-team / pair priors mean
  // anything. Skip TFT/Arena/Brawl (different cross-section).
  const enabled = (modeLow === "sr" || modeLow === "classic" || modeLow === "aram");
  if (!enabled) {
    if (mount.dataset.deState !== "hidden") {
      mount.dataset.deState = "hidden";
      mount.style.display = "none";
      mount.innerHTML = "";
    }
    return;
  }
  mount.style.display = "";
  if (!lc || !Array.isArray(lc.allPlayers) || lc.allPlayers.length !== 10) {
    renderDraftElo(mount, null);
    return;
  }
  const myTeam = _resolveMyTeam(lc);
  if (!myTeam) {
    renderDraftElo(mount, null);
    return;
  }
  if (!CHAMPS.byId || !Object.keys(CHAMPS.byId).length) {
    renderDraftElo(mount, null);
    return;
  }
  const allyIds = [];
  const enemyIds = [];
  for (const pl of lc.allPlayers) {
    if (!pl || typeof pl !== "object") continue;
    // S144-U-217: championName alone misses Wukong / Nunu & Willump, and this
    // strip needs all ten champions; the helper tries the stripped key first.
    const numKey = _amLiveChampKey(pl);
    if (!numKey) continue;
    if (pl.team === myTeam) allyIds.push(numKey);
    else                    enemyIds.push(numKey);
  }
  if (allyIds.length !== 5 || enemyIds.length !== 5) {
    renderDraftElo(mount, null);
    return;
  }
  const cached = getCachedDraftElo(allyIds, enemyIds, null);
  if (!cached) {
    fetchDraftElo(allyIds, enemyIds, null, _amDraftEloReplay);
    renderDraftElo(mount, null);
    return;
  }
  renderDraftElo(mount, cached);
}

// UX-2 (2026-05-20): liveclient team-of-active-player resolver. Mirrors
// core.enemy_aware_stats.active_player_team. The riotIdGameName form
// "Name#Tag" matches both the bare and the suffixed shapes that show
// up across summoner-name vs riotId payloads.
function _resolveMyTeam(lc) {
  if (!lc || typeof lc !== "object") return null;
  const ap = lc.activePlayer || {};
  const me = ap.summonerName || ap.riotIdGameName || "";
  if (!me) return null;
  const all = lc.allPlayers || [];
  for (const pl of all) {
    if (!pl || typeof pl !== "object") continue;
    const rid = pl.riotIdGameName || pl.summonerName || "";
    if (rid === me
        || me.startsWith(rid + "#")
        || rid === me.split("#", 1)[0]) {
      return pl.team || null;
    }
  }
  return null;
}

// S144-U-218: the THREATS strip roster - players on a known team other than
// mine. When my team is unresolved (no allPlayers row carries the activePlayer
// name, or that row has no team) it is EMPTY: the old filter
// `pl.team && pl.team !== myTeam` passed every player against a null team, so
// a 12-player Arena lobby drew 12 threats led by the operator's own champion
// (docs/qa/UI_UX_QUEUE_2026-07-21.md, In-game overlay). Nobody can be told
// apart from the operator then, so the strip is left out rather than wrong.
// The build-plan extractors keep their pinned fail-open (every player when the
// team is unknown); those feed counter hints, not a list drawn as threats.
function _amThreatEnemies(lc) {
  if (!lc || typeof lc !== "object" || !Array.isArray(lc.allPlayers)) return [];
  const myTeam = _resolveMyTeam(lc);
  if (!myTeam) return [];
  return lc.allPlayers.filter(
    (pl) => pl && typeof pl === "object" && pl.team && pl.team !== myTeam,
  );
}

// RM-1330: /api/damage-mix answers 400 to any mode but SR / ARAM / ARENA / BRAWL
// and the donut draws a "?" tile for that. Those four pass through unchanged. This
// fold is a guard for any other value _threatRow is handed: it asks for the mapped
// mode, else SR, so the row keeps its donut.
function _amThreatMode(mode) {
  return _SPK_MODE_MAP[String(mode || "").toLowerCase()] || "SR";
}

// Build the item-id list for /api/damage-mix. Same slot < 6 filter as
// core.enemy_aware_stats.enemy_items_from_liveclient. Skip non-objects
// and zero/missing item ids. The BUILD pane's signature reads it too.
function _amThreatItemIds(pl) {
  const itemIds = [];
  const liveItems = Array.isArray(pl.items) ? pl.items : [];
  for (const it of liveItems) {
    if (!it || typeof it !== "object") continue;
    const slot = it.slot;
    if (slot != null && slot >= 6) continue;
    const iid = it.itemID || it.itemId || 0;
    if (iid) itemIds.push(String(iid));
  }
  return itemIds;
}

// UX-2 (2026-05-20): one enemy row = portrait + donut + champ name. The
// donut is appended via renderThreatDonut so the cache + fetch lifecycle
// is owned by the donut module. Item ids exclude slot >= 6 (trinket)
// since trinkets don't contribute to damage mix - matches the
// `enemy_items_from_liveclient` exclusion.
function _threatRow(pl, mode, level) {
  const row = document.createElement("div");
  row.className = "threat-row";
  row.setAttribute("role", "listitem"); // S144-U-390
  row.style.cssText = "display:inline-flex;align-items:center;gap:4px;";

  // S144-U-217: the label is the game's display name; the DDragon id comes from
  // _amLiveChampSlug, which strips the live localization key. Preferring the raw
  // key here made every live portrait 404 (hidden) and every donut "?".
  const champId = _amLiveChampSlug(pl);
  const champ = _amStrOr(pl.championName) || _amStripRawChamp(pl.rawChampionName) || champId || "?";
  const portrait = document.createElement("img");
  portrait.className = "threat-portrait";
  portrait.alt = champ;
  portrait.title = champ;
  const ver = (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
  portrait.src = `/data/ddragon/${ver}/img/champion/${champId}.png`;
  portrait.style.cssText = "width:28px;height:28px;border-radius:50%;border:1px solid #303040;display:inline-block;vertical-align:middle;";
  portrait.onerror = () => {
    if (!portrait.dataset.cdnRetry) {
      portrait.dataset.cdnRetry = "1";
      portrait.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/champion/${champId}.png`;
    } else {
      portrait.style.display = "none";
    }
  };
  row.appendChild(portrait);

  renderThreatDonut(row, champId, _amThreatItemIds(pl), { level: level | 0 || 11, mode: _amThreatMode(mode) });
  return row;
}

// S144-U-744: the band said in words on the overlay ACTION line. The glyph is
// aria-hidden and the bar is a border, so without a word the band is never
// said. "fight" is the default band (the single caution hue, overlay.css), so
// it reads "caution"; "good" is a push / clear / secure play, so "opportunity".
const _AM_CALL_BAND_SPOKEN = { urgent: "urgent", fight: "caution", good: "opportunity" };

// S144-U-744: the overlay CALL says what each line is. overlay.css drops every
// eyebrow label for data-ink (display:none, so it leaves the accessibility tree
// too) and carries the ACTION band only on an aria-hidden glyph and a bar, so
// a screen reader heard bare lines with no kind and no band. On the overlay
// shell only (the dashboard paints its labels and keeps its rows as they are):
// each row gains a visually hidden .am-call-sr prefix, "<Kind>:" or
// "Action, <band>:", read just before the painted text, which stays the one
// accessible copy of the line (nothing is said twice, and no painted text is
// aria-hidden). The prefix is a div between the label and the value, so the
// `> span:first-child` / `> span:last-child` tier rules keep their spans. A
// row the overlay hides (NEXT) hides it too. The call body's group name,
// "Coach call", is static in web/index.html on both surfaces (S144-U-769).
// S144-U-975: the call lines last painted into the call body, keyed by the
// node. The live League path and the between-games path ran on every 2 s
// state tick and cleared and re-appended the same lines each time (measured
// in s144 uiux cycle 910: the only late node churn on any ui_mock route),
// which dropped a text selection, a screen reader's reading position and
// any accessibility read of the old nodes. The no-feed fallback keeps its
// own dataset signature (_amRenderLiveFallback) and forgets this one when
// it paints, so a return to the same live words repaints them.
const _AM_CALL_PAINTED = new WeakMap();

// S144-U-975: paint [label, value, band] lines into the call body only when
// they (or the shell, which decides the overlay's spoken prefixes) changed.
function _amPaintCall(call, lines) {
  const shell = (document.body && document.body.dataset.shell) || "";
  const sig = JSON.stringify([shell, lines]);
  if (_AM_CALL_PAINTED.get(call) === sig) return;
  call.innerHTML = "";
  for (const [label, value, band] of lines) call.appendChild(_line(label, value, band));
  _amCallSpeak(call);
  _AM_CALL_PAINTED.set(call, sig);
}

function _amCallSpeak(call) {
  if (!call || !(document.body && document.body.dataset.shell === "overlay")) return;
  call.querySelectorAll(":scope > div[data-call-line]").forEach((row) => {
    const lbl = row.firstElementChild;
    if (!lbl || row.querySelector(":scope > .am-call-sr")) return;
    const raw = String(lbl.textContent || "").trim();
    if (!raw) return;
    let kind = raw.charAt(0).toUpperCase() + raw.slice(1).toLowerCase();
    const band = _AM_CALL_BAND_SPOKEN[row.dataset.callBand];
    if (band) kind += `, ${band}`;
    const sr = document.createElement("div");
    sr.className = "am-call-sr";
    sr.textContent = `${kind}:`;
    lbl.after(sr);
  });
}

// Set the CALL band glyph + color bar on a value span (RC Overlay Doctrine
// section 5/6). Stamps row.dataset.callBand (overlay.css keys the bar + glyph
// color off it) and prepends a String.fromCharCode glyph so this file stays
// 7-bit ASCII while the band reads preattentively without recoloring the verb.
function _bandInto(row, valSpan, value, band) {
  row.dataset.callBand = band;
  const g = document.createElement("span");
  g.className = "am-call-glyph";
  g.setAttribute("aria-hidden", "true");
  // U+26A0 warn / U+2713 check / U+25BA play (condensation spec section 1).
  g.textContent = String.fromCharCode(
    band === "urgent" ? 0x26A0 : band === "good" ? 0x2713 : 0x25BA) + " ";
  valSpan.appendChild(g);
  valSpan.appendChild(document.createTextNode(value));
}

// Detect + parse a markdown table that leaked into a coach field value. The
// Haiku macro coach occasionally emits a `| FIELD | DECISION |` table instead of
// the `Label: value` line format; coach_integration/_coach.py::_parse_response
// space-joins the table's continuation lines into ONE field string, so it lands
// here as e.g. "DEFEND & SETUP | FIELD | DECISION | |---|---| | WAVE | hold... |"
// and _line rendered it as a raw-pipe WALL that overflowed the card (operator-
// reported live 2026-07-12). Returns {title, rows:[{label,value}]} when a table
// is found (so _line can lay it out as clean label:value rows), else null.
//
// Robust to the lost newlines: the all-dash SEPARATOR cell is the anchor (the
// header sits before it, the data rows after it), so a space-joined table still
// parses. Requires a real dash-separator cell, so a stray single `|` in normal
// coach prose does NOT false-trigger (that path returns null -> plain text).
export function _parseCoachTable(value) {
  const s = String(value == null ? "" : value);
  if (s.indexOf("|") < 0) return null;
  const cells = s.split("|");
  const isSep = (c) => {
    const t = c.trim();
    return /-{2,}/.test(t) && /^[\s:-]+$/.test(t);
  };
  let sepStart = -1;
  let sepEnd = -1;
  for (let i = 0; i < cells.length; i++) {
    if (isSep(cells[i])) {
      if (sepStart < 0) sepStart = i;
      sepEnd = i;
    }
  }
  if (sepStart < 0) return null; // no separator row -> not a table we reformat
  // Title = the text BEFORE the first pipe (the coach's headline verb), if any.
  const title = s.slice(0, s.indexOf("|")).trim();
  const clean = (arr) => arr.map((c) => c.trim()).filter((c) => c.length > 0);
  // Header cells sit between the title (cells[0]) and the separator; the data
  // cells follow the separator. Column count comes from the header (min 2).
  const header = clean(cells.slice(1, sepStart));
  const data = clean(cells.slice(sepEnd + 1));
  const cols = Math.max(2, header.length || 2);
  const rows = [];
  for (let i = 0; i < data.length; i += cols) {
    const lab = data[i];
    const rest = data.slice(i + 1, i + cols).join(" - ");
    if (rest) rows.push({ label: lab, value: rest });
    else if (lab) rows.push({ label: "", value: lab });
  }
  if (!rows.length) return null;
  return { title, rows };
}

function _line(label, value, band) {
  // C2 UI-audit (docs/UI_SCALE_SPEC_V2.md): the CALL pane RIGHT NOW /
  // ACTION / OBJECTIVE / NEXT coach prompts are the dominant readable
  // content of the in-game view, so the value lands on the --fs-md body
  // token and the eyebrow label on --fs-xs instead of the old sub-floor
  // 13px / 10px - the "RIGHT NOW leads" hierarchy needs the prompt to
  // read at viewing distance.
  const row = document.createElement("div");
  // Identify the line KIND so the overlay CSS can tier / clamp / combat-shed it
  // by type, not a fragile nth-child position - the rows are conditional (only
  // present coach fields render), so OBJECTIVE is not always the 3rd child.
  row.dataset.callLine = String(label).toLowerCase().replace(/\s+/g, "-");
  row.style.cssText = "margin-bottom:10px;font-size:var(--fs-md);line-height:1.45;";
  // RM-945: the eyebrow is --text-dim (the base.css label token), not
  // --text-faint: faint is AA on --surface only, and on .am-pane-call it
  // measured 4.31 to 4.48:1 in arcane / hextech / ember / moonlit
  // (tests/snapshot_panels/test_am_call_eyebrow_contrast.py).
  const lbl = document.createElement("span");
  lbl.style.cssText = "color:var(--text-dim);letter-spacing:0.12em;font-size:var(--fs-xs);font-weight:700;display:block;margin-bottom:2px;";
  lbl.textContent = label;
  row.appendChild(lbl);

  // A leaked markdown table renders as clean label:value rows (strip the
  // |...|---| scaffolding) instead of a raw-pipe wall - the same tactical
  // content (wave / objective / fight-rule), compact and glanceable.
  const table = _parseCoachTable(value);
  if (table) {
    row.dataset.callTable = "1";
    const head = document.createElement("span");
    head.className = "am-call-thead";
    head.style.cssText = "color:var(--text);";
    // The table's headline verb keeps the band glyph + bar (the ACTION channel).
    if (band && table.title) _bandInto(row, head, table.title, band);
    else head.textContent = table.title || label;
    row.appendChild(head);
    const list = document.createElement("div");
    list.className = "am-call-table";
    list.style.cssText = "margin-top:5px;display:flex;flex-direction:column;gap:3px;";
    table.rows.forEach((r) => {
      const sub = document.createElement("div");
      sub.style.cssText = "font-size:var(--fs-sm);line-height:1.35;color:var(--text);";
      if (r.label) {
        const k = document.createElement("span");
        k.style.cssText = "color:var(--text-dim);font-weight:700;letter-spacing:0.04em;margin-right:6px;";
        k.textContent = r.label + ":";
        sub.appendChild(k);
      }
      sub.appendChild(document.createTextNode(r.value));
      list.appendChild(sub);
    });
    row.appendChild(list);
    return row;
  }

  const val = document.createElement("span");
  val.style.cssText = "color:var(--text);";
  // RC Overlay Doctrine section 5/6: the PRIMARY CALL action carries a band
  // GLYPH + color bar (the verb text itself stays white, doctrine line 164).
  // overlay.css keys the bar + glyph color off [data-call-band]; the glyph code
  // points are built with String.fromCharCode so this file stays 7-bit ASCII (no
  // literal glyph bytes) while the band still reads preattentively without
  // recoloring the verb. Only the ACTION line passes a band (overlay-gated at the
  // call site) - every other line + the whole dashboard render stays byte-identical.
  if (band) {
    _bandInto(row, val, value, band);
  } else {
    val.textContent = value;
  }
  row.appendChild(val);
  return row;
}

function _dsDelta(r) {
  return (r.delta_dps != null ? r.delta_dps : (r.deltaDps || 0)) || 0;
}

// The "+N" a pick shows (S144-U-1071: the pane's signature reads it too).
function _dsDeltaText(r) {
  return `+${_dsDelta(r).toFixed(0)}`;
}

// s170 step 2 + s171 fix: render a single DS pick as an icon-with-overlay.
// Item icons live at /data/ddragon/<ver>/img/item/<id>.png on the dashboard
// (local DDragon cache) with the DDragon CDN as fallback when the local
// asset hasn't been pre-fetched. The s170 URL path
// (`perk-images/item-icons/`) was the runes/perks namespace and 404s for
// every item id, so every icon was falling through to the text tile.
// /api/state's `items` field uses item names so we match the OWNED
// overlay by lowercased name. The "+Ndps" overlay is the rerank delta
// from the current inventory baseline.
//
// Icon falls back to a labeled grey tile when the item_id isn't known
// (DS server occasionally returns names without ids during ARAM/Arena
// re-skin resolution) or both DDragon paths 404.
function _dsIcon(r, ownedSet, planState, opts) {
  opts = opts || {};
  const wrap = document.createElement("div");
  wrap.style.cssText = "position:relative;width:48px;text-align:center;";
  const name = r.name || r.item_name || "?";
  const id   = r.id   || r.item_id   || 0;
  const delta = _dsDelta(r);
  const unit  = scorerUnit(r.scorer);
  // ownedSet carries id strings AND lowercased names (2026-06-10).
  const owned = ownedSet && (ownedSet.has(String(id))
                             || ownedSet.has(String(name).toLowerCase()));
  // WP-C5: build-plan state badge. ``future`` dims the icon; next/swap/partial
  // get a colored pip. ``owned`` keeps the existing OWNED overlay below.
  const state = planState || "";
  const badge = (!owned && state) ? _BUILD_PLAN_BADGE[state] : null;
  // WP-B3: in the build-module rows (opts.bm) owned items GREY (redundant-coded:
  // .bm-owned opacity/grayscale + the check glyph below + the sorted-left
  // position), and the first non-owned icon is flagged as the "next" buy.
  if (opts.bm && owned) wrap.classList.add("bm-owned");
  if (opts.bm && opts.next && !owned) wrap.classList.add("bm-next");
  // S144-U-606: a future pick's fallback tile dims by its border and its
  // monogram ink (.bm-future, build_module.css); the icon dims inline below.
  if (!owned && state === "future") wrap.classList.add("bm-future");
  // S144-U-606: a banded fallback tile draws the icon's 2px plan-colour
  // stroke (a 1px --border otherwise), from the one colour source: its 1px
  // border in the plan colour plus a 1px inset shadow. A 2px border would
  // shrink the tile's content box and lift the bottom-row monogram 1px into
  // the band's row (measured).
  const planTile = (tile) => {
    if (badge) {
      tile.style.borderColor = badge.color;
      tile.style.boxShadow = `inset 0 0 0 1px ${badge.color}`;
    }
    return tile;
  };
  // S144-U-750: a wired icon (the LIVE row's build-order menu button) is
  // named by installItemRadial with every channel the cell paints - item,
  // +delta, owned / next buy, band, later, component count - so its painted
  // parts are hidden from the accessibility tree; read inside the button they
  // said each fact twice. A static (Meta / Ultimate) icon has no such name
  // and keeps its parts readable.
  const wired = !!opts.onOverride;
  const quiet = (el) => {
    if (wired) el.setAttribute("aria-hidden", "true");
    return el;
  };
  if (id) {
    const ver = (ITEMS && ITEMS.version) || "latest";
    const img = document.createElement("img");
    img.src = `/data/ddragon/${ver}/img/item/${id}.png`;
    img.alt = name;
    img.title = `${name} (+${(delta || 0).toFixed(0)}${unit})`;
    let border = "1px solid var(--border, #303040)";
    let opacity = "1";
    if (badge) border = `2px solid ${badge.color}`;
    else if (!owned && state === "future") opacity = "0.45";
    // WP-B3: owned greying must DIM here, inline - the inline style beats the
    // .bm-owned stylesheet rule, so the CSS opacity alone never lands.
    if (opts.bm && owned) opacity = "0.4";
    img.style.cssText = `width:44px;height:44px;border-radius:6px;border:${border};opacity:${opacity};display:block;margin:0 auto;`;
    img.onerror = () => {
      if (!img.dataset.cdnRetry) {
        img.dataset.cdnRetry = "1";
        img.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${id}.png`;
      } else {
        // S144-U-604: the cell lays its tile's monogram out round the
        // band and the count (.bm-fb-cell, build_module.css).
        wrap.classList.add("bm-fb-cell");
        img.replaceWith(quiet(planTile(_dsIconFallback(name, id, delta, unit))));
      }
    };
    wrap.appendChild(img);
  } else {
    wrap.classList.add("bm-fb-cell");
    wrap.appendChild(planTile(_dsIconFallback(name, id, delta, unit)));
  }
  if (badge) {
    // S144-U-604: a banded fallback cell moves the band to the top row.
    wrap.classList.add("bm-banded");
    // S144-U-602: the state band is the class .bm-state (build_module.css):
    // --fs-xs, centred on the icon, ink by data-bm-state. It was an inline
    // 9px band half on the icon and half on the +Ndps line.
    const band = document.createElement("div");
    band.className = "bm-state";
    band.setAttribute("data-bm-state", state);
    band.textContent = badge.label;
    wrap.appendChild(band);
  }
  if (owned) {
    // WP-B3: greyed rows use a compact check glyph (the redundant owned
    // channel), not the full OWNED badge. String.fromCharCode keeps the source
    // 7-bit ASCII while rendering the check (repo no-unicode-literal rule).
    // S144-U-601: the one caller (the build rows) always passes opts.bm, so
    // the inline 9px OWNED band a non-bm caller drew is gone.
    // S144-U-605: the check is a band (--fs-xs, build_module.css), so an
    // owned fallback cell moves it to the top row, clear of the monogram.
    wrap.classList.add("bm-banded");
    const ck = document.createElement("div");
    ck.className = "bm-check";
    ck.setAttribute("aria-label", "owned");
    ck.textContent = String.fromCharCode(0x2713);
    wrap.appendChild(ck);
  }
  // WP-B3: partial-component pip + fractional ring - when an unowned planned item
  // already has some of its recipe components owned (componentProgress reads the
  // DDragon `from`-graph). Build-module rows only (opts.bm).
  // S144-U-603: a cell with a count lays out in two rows on the 44px icon -
  // the state band on top, the ring (left) and the --fs-xs count (right)
  // below (.bm-has-pip, build_module.css); the count joins the accessible name.
  let pipWords = "";
  if (opts.bm && !owned && id) {
    const prog = componentProgress(id, ownedSet);
    if (prog.total && prog.owned > 0 && prog.owned < prog.total) {
      wrap.classList.add("bm-has-pip");
      pipWords = `${prog.owned} of ${prog.total} components owned`;
      const pip = document.createElement("div");
      pip.className = "bm-pip";
      pip.textContent = `${prog.owned}/${prog.total}`;
      wrap.appendChild(pip);
      const ring = document.createElement("div");
      ring.className = "bm-ring";
      ring.style.setProperty("--ring-pct",
        `${Math.round(prog.owned / prog.total * 100)}%`);
      wrap.appendChild(ring);
    }
  }
  // noDelta suppresses the "+Ndps" badge for rows with no meaningful delta (the
  // static META standard-build row) so it does not paint a "+0" on every item.
  if (!opts.noDelta) {
    const dlt = document.createElement("div");
    dlt.textContent = _dsDeltaText(r);
    // C2 UI-audit: the +Ndps gain is the key build signal under each icon;
    // bumped off the sub-floor 11px to the --fs-xs token (a 2-4 char number
    // still fits the 48px icon cell). S144-U-281: styled by the .bm-delta
    // class (build_module.css) so the overlay can lift its ink (overlay.css).
    dlt.className = "bm-delta";
    wrap.appendChild(dlt);
  }
  // WP-D1: hover tooltip (name + stats + passive from /api/dictionary/items).
  installItemTooltip(wrap, id, name);
  // WP-D2: right-click radial (Build-Earlier/Later/Defer/Keep/Silence). Only the
  // LIVE row passes opts.onOverride (the re-render hook), so the radial steers the
  // adaptive plan, not the static META reference row.
  // S144-U-361: the wired icon is a keyboard menu button; its name carries
  // what the eye reads off the cell (name, +delta, owned / next buy).
  if (wired) Array.from(wrap.children).forEach(quiet);
  if (opts.onOverride) {
    const bits = [name];
    if (!opts.noDelta) bits.push(`+${(delta || 0).toFixed(0)} ${unit}`);
    // S144-U-612: the next buy and its band are two channels, so a next buy
    // the plan marks swap / partial says both; the band word "next" on the
    // next buy is the same fact and is not named twice.
    const nextBuy = !owned && opts.bm && opts.next;
    if (owned) bits.push("owned");
    else if (nextBuy) bits.push("next buy");
    if (badge && !(nextBuy && state === "next")) bits.push(badge.name);
    // S144-U-613: the future dim (icon opacity, .bm-future tile) is the
    // eye's "the plan holds this for later" cue, so the name says "later";
    // an owned pick has no dim and no word.
    if (!owned && state === "future") bits.push("later");
    if (pipWords) bits.push(pipWords);
    installItemRadial(wrap, id, opts.onOverride, bits.join(", "), name);
  }
  return wrap;
}

// s171.6: defensive pick icon - like _dsIcon but the caption is the
// item's category (lifeline / armor / mr / sustain / tenacity) +
// reason tooltip instead of a +Ndps delta. Amber border so they
// visually distinguish from the offensive DS strip.
function _defIcon(rec, ownedSet) {
  const wrap = document.createElement("div");
  // S144-U-597: at least the old 62px, growing to its category caption.
  wrap.style.cssText = "position:relative;min-width:62px;text-align:center;";
  const name = rec.name || "?";
  const id = rec.item_id || 0;
  // S144-U-597: a defensive pick carries no delta, so the icon AND its
  // fallback tile are titled by the pick's reason (the fallback said
  // "<name> (+0dps)").
  const title = `${name} - ${rec.reason || rec.category || ""}`;
  const fallback = () => {
    const tile = _dsIconFallback(name, id, 0);
    tile.title = title;
    return tile;
  };
  // ownedSet carries id strings AND lowercased names (2026-06-10).
  const owned = ownedSet && (ownedSet.has(String(id))
                             || ownedSet.has(String(name).toLowerCase()));
  if (id) {
    const ver = (ITEMS && ITEMS.version) || "latest";
    const img = document.createElement("img");
    img.src = `/data/ddragon/${ver}/img/item/${id}.png`;
    img.alt = name;
    img.title = title;
    img.style.cssText = "width:44px;height:44px;border-radius:6px;border:2px solid #f59e0b;display:block;margin:0 auto;";
    img.onerror = () => {
      if (!img.dataset.cdnRetry) {
        img.dataset.cdnRetry = "1";
        img.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${id}.png`;
      } else {
        img.replaceWith(fallback());
      }
    };
    wrap.appendChild(img);
  } else {
    wrap.appendChild(fallback());
  }
  if (owned) {
    // S144-U-601: the band is styled by .bm-own-badge (build_module.css) at
    // the --fs-xs floor, centred on the icon; it was an inline 9px.
    const ow = document.createElement("div");
    ow.className = "bm-own-badge";
    ow.textContent = "OWNED";
    wrap.appendChild(ow);
  }
  // S144-U-597: the category caption is styled by .bm-def-cap
  // (build_module.css) at the --fs-xs floor; it was an inline 10px.
  const cap = document.createElement("div");
  cap.className = "bm-def-cap";
  cap.textContent = rec.category || "";
  wrap.appendChild(cap);
  // S144-U-598: the pick's reason was in a native title only, out of reach
  // of a keyboard, touch or screen-reader user. The tile is a Tab stop (not
  // a button: it has no action) named by what the eye reads off it plus the
  // reason, and it carries the WP-D1 item card with the reason as its note,
  // on hover and on keyboard focus (S144-U-362). data-def-item keys the
  // focus carry across a BUILD pane repaint (_defFocusKey).
  wrap.setAttribute("data-def-item", String(id || name));
  wrap.tabIndex = 0;
  wrap.setAttribute("role", "img");
  const bits = [name];
  if (rec.category) bits.push(String(rec.category));
  if (rec.reason) bits.push(String(rec.reason));
  if (owned) bits.push("owned");
  wrap.setAttribute("aria-label", bits.join(", "));
  installItemTooltip(wrap, id, name, rec.reason || "");
  return wrap;
}

// S144-U-598: the focused DEFENSE tile under ``root`` as { id, index }, or
// null when focus is elsewhere (a repaint never pulls focus onto a tile).
function _defFocusKey(root, doc) {
  const ae = doc ? doc.activeElement : null;
  if (!root || !ae || !ae.hasAttribute || !ae.hasAttribute("data-def-item")) return null;
  if (!root.contains(ae)) return null;
  const tiles = Array.from(root.querySelectorAll("[data-def-item]"));
  return { id: ae.getAttribute("data-def-item"), index: tiles.indexOf(ae) };
}

// S144-U-598: focus the same pick's tile after the rebuild, else the tile
// now at the same position (radialRestoreIndex, the S144-U-361 rule); no
// tile left (the DEFENSE row dropped) moves nothing.
function _restoreDefFocus(root, key) {
  if (!root || !key) return;
  const tiles = Array.from(root.querySelectorAll("[data-def-item]"));
  const i = radialRestoreIndex(tiles.map((t) => t.getAttribute("data-def-item")), key);
  if (i >= 0) tiles[i].focus({ preventScroll: true });
}

// R102: one counter-build hint = a compact chip (bold criterion label + a
// dimmer live detail). Fed a single /api/build-plan counter_hints entry
// { criterion, satisfied, severity, label, detail, suggest_class }. Every field
// is null-safe (defaults ""), so a malformed hint never throws. --ok when the
// criterion is already met, else --gap (the actionable buy); --high stiffens
// the border for a high-severity gap. All styling in build_module.css - no
// inline font-size, so the --fs-xs (16px) floor is never undercut. ASCII only.
function _counterChip(h) {
  h = h || {};
  const chip = document.createElement("div");
  chip.className = "counter-chip "
    + (h.satisfied ? "counter-chip--ok" : "counter-chip--gap");
  if (h.severity === "high") chip.classList.add("counter-chip--high");
  const lab = document.createElement("span");
  lab.className = "counter-chip-label";
  lab.textContent = String(h.label || "");
  chip.appendChild(lab);
  const detail = String(h.detail || "");
  if (detail) {
    const det = document.createElement("span");
    det.className = "counter-chip-detail";
    det.textContent = detail;
    chip.appendChild(det);
  }
  return chip;
}

// S144-U-604: the monogram a fallback tile shows at --fs-xs - the initials
// of up to three words, skipping a joining word after the first ("Lord
// Dominik's Regards" LDR, "Blade of The Ruined King" BRK), or the first three
// letters of a one-word name ("Bloodthirster" Blo). An 8-character slice of
// the name (the old 9px label) is wider than the 44px tile at 16px.
const _FB_JOINERS = new Set(["of", "the", "a", "an", "and"]);
function _fbMonogram(name) {
  const words = String(name || "").split(/[\s-]+/)
    .map((w) => w.replace(/[^A-Za-z0-9]/g, ""))
    .filter((w, i) => w && (i === 0 || !_FB_JOINERS.has(w.toLowerCase())));
  if (!words.length) return "?";
  if (words.length === 1) {
    const w = words[0];
    return w.charAt(0).toUpperCase() + w.slice(1, 3).toLowerCase();
  }
  return words.slice(0, 3).map((w) => w.charAt(0).toUpperCase()).join("");
}

// S144-U-594: the tile names the scorer's unit, the one the icon it replaces
// titles (an "ability" pick reads +Nadps either way); a caller with no
// scorer (the defensive row, delta 0) keeps "dps".
// S144-U-604: the tile is the class .bm-fb (build_module.css) and shows the
// monogram (.bm-fb-name) at --fs-xs in --text; it painted the first 8
// characters at an inline 9px in --text-faint. The full name is the tile's
// accessible name (role img), so a cell whose band and count fill both rows
// (the monogram is hidden there) still names its item.
function _dsIconFallback(name, id, delta, unit) {
  const tile = document.createElement("div");
  tile.className = "bm-fb";
  tile.setAttribute("role", "img");
  tile.setAttribute("aria-label", String(name));
  tile.title = `${name} (+${(delta || 0).toFixed(0)}${unit || "dps"})`;
  const mono = document.createElement("span");
  mono.className = "bm-fb-name";
  mono.textContent = _fbMonogram(name);
  tile.appendChild(mono);
  return tile;
}

// --- test seam -------------------------------------------------------------
// Module-private helpers exposed for `node --test`
// (web/js/panels/active_match_dscluster.test.mjs). Not part of the page API.
export const __test = {
  _defIcon,
  _dsIconFallback,
  _fbMonogram,
  _champNumericKey,
  _amLiveChampKey,
  _amLiveChampSlug,
  _amDsSyntheticCs,
  _amLiveLevel,
  _amDsComboMode,
  _amThreatMode,
  _amThreatEnemies,
  _amCapgapEnemyNames,
  _amMapStatusText,
  _amMapIsStale,
  _amMapBadgeTag,
  _amMapBadgeBox,
  _amMapRosterState,
  _AM_MAP_FEED_FAILED,
  _AM_MAP_STALE_S,
  _AM_MAP_FETCH_TIMEOUT_MS,
  _amMapFeedTrack,
  _amMapNoteFeed,
  _amMapStaleS,
  _resolveMyTeam,
  _threatRow,
  _renderSpikeMarkersFromCtx,
  _renderSpikeCurveFromCtx,
  _amLiveNowMinute,
  _amSubClock,
  _amCallIdleLine,
  _amIdleGateState,
};
