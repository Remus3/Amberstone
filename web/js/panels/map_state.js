// Map State panel - zone pill, game phase, spell CDs, gold diff.
import { el, safe } from '../lib/helpers.js';
import { state } from '../lib/state.js';
import { ITEM_COSTS } from '../lib/items_index.js';
import { teamItemValueDiff } from '../lib/item_value.js';
import { liveFeedBlock } from '../lib/live_directive_gate.js';

// S144-U-264: the Map State panel shell and its MM handle are retired; the
// panel rendered in no view and every part it held was already gone.
// Guard: tests/snapshot_panels/test_minimap_panel_shell_retired.py.

// S144-U-267: the write-only game-clock state slot and the wrapper that
// rewrote it every envelope are retired (nothing read it once
// the game time chip left, S144-U-261); renderMinimap stamps the phase
// below straight from game_time_s. state.spellCds is created by
// lib/state.js, not here (S144-U-268).
// Guard: tests/snapshot_panels/test_game_clock_state_retired.py.

// Three phases mapped to body[data-phase] so CSS can tint subtly:
//   early  < 15:00   (calm blue)
//   mid    15-25:00  (engaged gold)
//   late   25:00+    (urgent coral)
// Read by the header tint (web/css/panels/base.css) and the stage-gated
// STATS groups (web/css/panels/map_state.css). S144-U-254: the match-phase
// strip and its marker that this also drove are retired - they sat in the
// #minimap panel, which renders in no view (S144-U-246).
// S144-T-1958: a non-finite game time (NaN, +/-Infinity) leaves the phase
// as it was instead of stamping "late", and _fmtMMSS prints the "-" no-data
// sentinel instead of "NaN:NaN" / "Infinity:NaN" in the header clock.
let _lastPhase = null;
function _applyGamePhase(gtS) {
  if (!Number.isFinite(gtS)) return;
  const phase = gtS < 900 ? "early" : gtS < 1500 ? "mid" : "late";
  if (phase !== _lastPhase) {
    _lastPhase = phase;
    document.body.dataset.phase = phase;
  }
}
// S144-U-725: whole elapsed seconds (floor), the game HUD's own rule and the
// one the Live Client summary, the coach "M:SS" strings and the TFT overlay
// clock use; rounding put the header a second ahead half of every second.
function _fmtMMSS(s) {
  if (typeof s !== "number" || !Number.isFinite(s)) return "-";
  s = Math.max(0, Math.floor(s));
  const m = Math.floor(s / 60), ss = s % 60;
  return `${m}:${ss.toString().padStart(2, "0")}`;
}
// Tick every second - pull current cd from state.spellCds and update
// each header self-spell cell's display. S144-T-1961: a cell that comes
// off cooldown drops its " - Ns" title suffix too.
function _tickSpellCooldowns() {
  if (document.hidden) return;
  document.querySelectorAll(".self-spell[data-cd-key]").forEach(cell => {
    const key = cell.dataset.cdKey;
    const rem = _currentSpellCd(key);
    const label = cell.querySelector(".cd-label");
    const baseTitle = String(cell.title || "").split(" - ")[0];
    // S144-U-985: every write is a change-only write. classList.add /
    // remove rewrite the class attribute even when nothing moves, and a
    // textContent set swaps the text node for the same words; toggle with a
    // force argument is a no-op when the class is already right.
    if (rem > 0) {
      cell.classList.toggle("on-cd", true);
      const words = rem >= 60 ? Math.round(rem / 60) + "m" : String(rem);
      if (label && label.textContent !== words) label.textContent = words;
      const title = baseTitle + ` - ${rem}s`;
      if (cell.title !== title) cell.title = title;
    } else {
      // If the cell was on cooldown last tick, briefly flash "ready".
      if (cell.classList.contains("on-cd")) {
        cell.classList.add("cd-ready-flash");
        setTimeout(() => cell.classList.remove("cd-ready-flash"), 1100);
      }
      cell.classList.toggle("on-cd", false);
      if (label && label.textContent !== "") label.textContent = "";
      if (cell.title !== baseTitle) cell.title = baseTitle;
    }
  });
}
setInterval(_tickSpellCooldowns, 1000);

// Zone of Influence (ZOI) pressure at your own position - drives the header
// zone pill and body[data-zone]. S144-U-258 retired the minimap canvas stack
// this math also painted (it rendered in no view), so only the one-point
// read below is left.
//
// Net pressure = sum ally_pressure - sum enemy_pressure, plus a weak
// diagonal baseline. Each champion contributes a compact-support "bubble"
// of influence - 1 at the champ, falling smoothly to exactly 0 at radius R:
//   d^2 = (dist / RADIUS)^2
//   contribution = (1 - d^2)^2   when d < R,   else 0
// Same-team champs in proximity stack (sum); the opposing team subtracts.
// Re-runs on every state envelope.
// S144-T-1962: a tunable is taken only when it is a finite number in range
// (radius > 0, deadband and baseline >= 0); zoi-R=0 divided by zero, a
// negative deadband inverted the pill and "Infinity" parsed as a number.
const ZOI = (() => {
  const q = new URLSearchParams(location.search);
  const pf = (k, d, minExclusive) => {
    const v = parseFloat(q.get(k));
    if (!Number.isFinite(v)) return d;
    return (minExclusive ? v > 0 : v >= 0) ? v : d;
  };
  return {
    // Each champion influences within ~0.35 of map width. Tunable.
    radius: pf("zoi-R", 0.32, true),
    // Deadband around net=0 reads as the DMZ on the zone pill.
    deadband: pf("zoi-DB", 0.10, false),
    // Baseline diagonal bias - top-left to bottom-right split (SR map).
    // Blue base is bot-left, red base is top-right. Champion pressure
    // warps this default. Keep weak so ganks + split-push still read.
    baselineStrength: pf("zoi-BL", 0.55, false),
  };
})();
// Phase-aware radius - early game champs are lane-contained, late game
// they rotate freely. Called with game_time_s from the state envelope.
// S144-T-1958: a non-finite clock takes the default radius, not the 30-min one.
function _zoiRadius(gtS) {
  if (!Number.isFinite(gtS)) return ZOI.radius;
  if (gtS < 600)  return 0.22;   // <10:00 - tight lanes
  if (gtS < 1200) return 0.28;   // 10-20 - grouping phase
  if (gtS < 1800) return 0.34;   // 20-30 - rotations
  return 0.40;                    // 30+ - pure teamfight / split
}
// Compact-support influence bubble. d2 is (dist/R)^2 - already normalized
// by the caller. Outside the bubble (d2 >= 1) the champion contributes
// nothing, so the DMZ forms naturally in gaps and is pushed/pulled by
// wherever bubbles actually reach.
function _bubbleKernel(d2) {
  if (d2 >= 1) return 0;
  const t = 1 - d2;
  return t * t;
}

// S144-U-244: no position for you (dead, missing from the allies, or no
// positions at all) resets the header zone pill to its "-" placeholder and
// drops body[data-zone]. Adding .hidden alone kept the last call ("DEEP
// ENEMY") on the static pill and in its aria-live region, and the
// no-positions return kept the pill lit and the red zone tint on.
// S144-U-983: the zone pill's words and class are written only on change
// (a same-value write is still a mutation every tick in an aria-live pill).
const _putText = (n, w) => { if (n.textContent !== w) n.textContent = w; };
const _putClass = (n, c) => { if (n.className !== c) n.className = c; };
// S144-U-984: body[data-zone] / [data-myteam] and the ?debug=1 readout too
// (a same-value dataset write and DOMTokenList.add / remove each rewrite
// the attribute; toggle(name, force) writes only on a real change).
// Guard: tests/snapshot_panels/test_zone_body_attrs_write_once_s144u984.py.
const _putData = (k, v) => {
  if (document.body.dataset[k] !== v) document.body.dataset[k] = v;
};
function _clearZone() {
  delete document.body.dataset.zone;
  const zonePill = el("zone-pill"), zoneLabel = el("zone-label");
  if (zonePill) _putClass(zonePill, "zone-pill hidden");
  if (zoneLabel) _putText(zoneLabel, "-");
  // S144-U-245: the ?debug=1 readout explains the pill, so it goes with it.
  const dbg = el("zoi-debug");
  if (dbg) {
    dbg.classList.toggle("hidden", true);
    _putText(dbg, "");
  }
}

// The header zone pill (via _updateZone), computed at once even in a hidden
// tab - a few champions' worth of math, nothing to paint. S144-U-258 retired
// the never-rendered minimap canvas stack this used to draw into;
// S144-U-289 renamed it from its canvas-era name to what it still does.
// Guard: tests/snapshot_panels/test_minimap_canvas_stack_retired.py.
function _isPlainObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}
// S144-T-1960: a position is usable only with finite numeric x and y. A
// Live Client role string ("MIDDLE"), a non-finite or string coordinate
// became NaN pressure and painted a confident "DMZ" call.
function _isPos(v) {
  return _isPlainObj(v)
    && typeof v.x === "number" && Number.isFinite(v.x)
    && typeof v.y === "number" && Number.isFinite(v.y);
}
// S144-T-1959: my_team arrives as the Live Client team name ("ORDER" /
// "CHAOS", measured in data/aram_coaching_data.json) as well as "blue" /
// "red". Only "red" flipped the baseline, so a CHAOS player in their own
// base read "DEEP ENEMY"; a non-string value threw. Anything else is blue,
// the previous default.
function _teamSide(t) {
  const s = typeof t === "string" ? t.trim().toLowerCase() : "";
  return (s === "red" || s === "chaos") ? "red" : "blue";
}
function _deadSet(respawns) {
  if (!_isPlainObj(respawns)) return new Set();
  return new Set(Object.entries(respawns)
    .filter(([, s]) => typeof s === "number" && s > 0)
    .map(([n]) => n));
}
function _livePositions(map, dead) {
  if (!_isPlainObj(map)) return {};
  return Object.fromEntries(
    Object.entries(map).filter(([n, v]) => !dead.has(n) && _isPos(v)));
}

function renderZonePill(p) {
  const pos = _isPlainObj(p) ? p.positions : null;
  if (!_isPlainObj(pos) || (!pos.allies && !pos.enemies)) {
    _clearZone();
    return;
  }
  const myTeam = _teamSide(p.my_team);
  _putData("myteam", myTeam);

  // Drop positions for dead champions - they're not exerting pressure.
  // *_respawns keys -> remaining seconds; >0 = dead, skip contribution.
  const allies = _livePositions(pos.allies, _deadSet(p.ally_respawns));
  const enemies = _livePositions(pos.enemies, _deadSet(p.enemy_respawns));

  const selfKey = _champKey(p.champion);
  let selfPos = null;
  for (const name of Object.keys(allies)) {
    if (_champKey(name) === selfKey) selfPos = allies[name];
  }
  _updateZone(p, allies, enemies, myTeam, selfKey, selfPos);
}

function _champKey(name) {
  return String(name || "").toLowerCase().replace(/[^a-z0-9]/g, "");
}

// Pressure at your own position drives the header zone pill (and
// body[data-zone]); no position resets both (S144-U-244).
function _updateZone(p, allies, enemies, myTeam, selfKey, selfPos) {
  if (!selfPos) {
    _clearZone();
    return;
  }
  const myIsRed = myTeam === "red";
  const baselineSign = myIsRed ? -1 : 1;
  let netAtSelf = (selfPos.y - selfPos.x) * ZOI.baselineStrength * baselineSign;
  const _R = _zoiRadius(p.game_time_s);
  for (const key of Object.keys(allies)) {
    const q = allies[key]; if (!q || _champKey(key) === selfKey) continue;
    const dx = selfPos.x - q.x, dy = selfPos.y - q.y;
    const d2 = (dx*dx + dy*dy) / (_R * _R);
    netAtSelf += _bubbleKernel(d2);
  }
  for (const key of Object.keys(enemies)) {
    const q = enemies[key]; if (!q) continue;
    const dx = selfPos.x - q.x, dy = selfPos.y - q.y;
    const d2 = (dx*dx + dy*dy) / (_R * _R);
    netAtSelf -= _bubbleKernel(d2);
  }
  // ?debug=1 - show ZOI pressure readouts under the Active Match map.
  if (/[?&]debug=1/.test(location.search)) {
    const dbg = el("zoi-debug");
    if (dbg) {
      dbg.classList.toggle("hidden", false);
      _putText(dbg,
        `R=${_zoiRadius(p.game_time_s).toFixed(2)} \u00B7 baseline ${ZOI.baselineStrength}` +
        ` \u00B7 deadband ${ZOI.deadband} \u00B7 self-pressure ${netAtSelf.toFixed(2)}`);
    }
  }
  const zonePill = el("zone-pill"), zoneLabel = el("zone-label");
  if (zonePill && zoneLabel) {
    // S144-U-983: each branch's className drops .hidden; no separate remove.
    if (netAtSelf < -ZOI.deadband) {
      // Deep-enemy-territory escalation: < -3*DB is the "you are
      // clearly deeper than just adjacent to enemy influence" bar.
      // Empirically: sr_gank_scenario (3 enemies stacked, 1 isolated ally)
      // clears the bar; teamfight (5v5) does NOT.
      const deep = netAtSelf < -ZOI.deadband * 3;
      _putText(zoneLabel, deep ? "\u26D4 DEEP ENEMY" : "\u26A0 ENEMY ZONE");
      _putClass(zonePill, "zone-pill zone-enemy" + (deep ? " zone-deep" : ""));
      _putData("zone", deep ? "deep" : "enemy");
    } else if (netAtSelf > ZOI.deadband) {
      _putText(zoneLabel, "\u2713 SAFE");
      _putClass(zonePill, "zone-pill zone-safe");
      _putData("zone", "safe");
    } else {
      _putText(zoneLabel, "- DMZ");
      _putClass(zonePill, "zone-pill zone-dmz");
      _putData("zone", "dmz");
    }
  }
}

function renderItemValueDiff(p) {
  const wrap = el("gold-diff");
  const fill = el("gold-diff-fill");
  const lbl = el("gold-diff-val");
  if (!wrap || !fill || !lbl) return;
  // R117 F1: the dormant team_gold_diff bar can never be fed live - enemy gold
  // is activePlayer-only over the Live Client API - so repurpose it as the
  // item-value differential, the one economy lens computable from the public
  // allPlayers[].items roster. Honest user-facing label is "item value".
  // S144-U-1006: held through a dropped tick, like the other live-block panels.
  const lc = liveFeedBlock(state.latest) || (p && p.liveclient) || null;
  // S144-U-255: the bar now renders (Active Match MAP pane), so gate it to the
  // two-team modes. Arena pits your duo against every other duo and TFT has no
  // League items, so an ally-vs-rest sum there is not a team lead.
  const mode = document.body.dataset.mode || "";
  const diff = (mode === "arena" || mode === "tft") ? null : teamItemValueDiff(lc, ITEM_COSTS);
  if (diff == null) {
    wrap.classList.add("hidden");
    return;
  }
  wrap.classList.remove("hidden");
  // Clamp to +/-10k for the fill bar scale.
  const clamp = Math.max(-10000, Math.min(10000, diff));
  const pct = Math.abs(clamp) / 10000;
  // Left edge is 50% (center). Fill extends right (ahead) or left (behind).
  if (clamp >= 0) {
    fill.style.left = "50%";
    fill.style.right = `${50 - pct * 50}%`;
    fill.classList.remove("behind");
    fill.classList.add("ahead");
  } else {
    fill.style.right = "50%";
    fill.style.left = `${50 - pct * 50}%`;
    fill.classList.remove("ahead");
    fill.classList.add("behind");
  }
  const signed = clamp >= 0 ? `+${clamp.toLocaleString()}` : clamp.toLocaleString();
  lbl.textContent = signed;
  lbl.className = clamp >= 0 ? "gd-ahead" : "gd-behind";
}

function renderMinimap(p) {
  // S144-T-1957: a junk envelope is skipped instead of throwing out of the
  // caller's envelope dispatch (main.js runs the Active Match feed after it).
  if (!p || typeof p !== "object") return;
  _applyGamePhase(p.game_time_s);
  // S144-U-262: the Dragon / Baron / Herald rows of this panel, their 1 s
  // countdown tick and the per-envelope raw-text writes that fed it are
  // retired: the panel renders in no view (S144-U-246), so the tick
  // rewrote nodes with no layout box for the page's life. The overlay's
  // objective chips (objective_chips.js) carry their own spawn cycle.
  // Guard: tests/snapshot_panels/test_minimap_objective_rows_retired.py.
  // Keep self-spell CDs current - feeds the header summoner-spell pill.
  _snapshotSpells(p.ally_spells);
  _tickSpellCooldowns();
  renderItemValueDiff(p);
  renderZonePill(p);
  // S144-U-261: the tower / team score / game time chips left this panel
  // 2026-04-23 (header row 2 carries those signals); their MM slots, the
  // guarded writes here and in the old 1 s objective tick, and their
  // item_build.css icon tints are retired with them.
  // Guard: tests/snapshot_panels/test_minimap_dead_chip_writes_retired.py.

  // S144-U-256: the MAP STATE heartbeat line under the minimap image is
  // retired. It sat in #minimap, which renders in no view, yet every
  // envelope rewrote it and restarted its heart through a forced reflow,
  // and the first one started a 1 s age timer for the page's life.
  // Guard: tests/snapshot_panels/test_minimap_state_line_retired.py.
  // S144-U-264: the staleness stamp for the retired shell's sweep row is
  // gone with the shell (main.js applyStaleness sweeps the kept three).
}

// Lightweight ephemeral burst above the KDA pill - kill/assist/death
// surfaces briefly then fades. One-shot DOM elements so overlaps

// Live spell-cooldown state. Each key is champion|spell, value is
// {remaining: seconds, anchor: Date.now()}. On state re-emit we
// snapshot, on tick we recompute visible remaining time. lib/state.js
// creates state.spellCds; it is not re-assigned here (S144-U-268).
function _spellKey(champ, spell) {
  return (champ || "") + "|" + (spell || "");
}
// A timer above an hour is junk (summoner spells top out at minutes); it is
// capped so the label never reads "16666667m".
const MAX_SPELL_CD_S = 3600;
// S144-T-1956: a non-finite or negative timer reads as ready (0). NaN was
// stored as is and then never replaced (NaN never compares > 2), so the
// cell read ready for the page's life; Infinity painted "Infinitym".
function _cleanCd(v) {
  if (typeof v !== "number" || !Number.isFinite(v) || v <= 0) return 0;
  return Math.min(v, MAX_SPELL_CD_S);
}
function _ownRecord(key) {
  const cds = state.spellCds;
  if (!cds || typeof key !== "string"
      || !Object.prototype.hasOwnProperty.call(cds, key)) return null;
  const rec = cds[key];
  return _isPlainObj(rec) ? rec : null;
}
function _snapshotSpells(spellsMap) {
  // Merge fresh spell cooldowns from the state payload.
  // Only overwrite when the incoming timer is meaningfully different
  // (more than 2 s off the current decayed value) to avoid resetting a
  // smooth tick on every 3s re-emit. S144-T-1955: the gate compared the
  // stored record with ITSELF, so a fresh cooldown that arrived within 2 s
  // of the last anchor was dropped and the cell read ready.
  // S144-T-1957: a junk shape (non-object map, non-array slot list, null
  // or non-object slot, blank or non-string spell) is skipped, not thrown.
  if (!_isPlainObj(spellsMap) || !_isPlainObj(state.spellCds)) return;
  const now = Date.now();
  for (const champ of Object.keys(spellsMap)) {
    const slots = spellsMap[champ];
    if (!Array.isArray(slots)) continue;
    for (const s of slots) {
      if (!_isPlainObj(s) || typeof s.spell !== "string" || !s.spell.trim()) continue;
      const key = _spellKey(champ, s.spell);
      const incoming = _cleanCd(s.cd_remaining_s);
      if (!_ownRecord(key) || Math.abs(incoming - _currentSpellCd(key)) > 2) {
        state.spellCds[key] = { remaining: incoming, anchor: now };
      }
    }
  }
}
function _currentSpellCd(key) {
  const rec = _ownRecord(key);
  if (!rec || !Number.isFinite(rec.remaining) || !Number.isFinite(rec.anchor)) return 0;
  const elapsed = (Date.now() - rec.anchor) / 1000;
  return Math.max(0, Math.round(Math.min(rec.remaining, MAX_SPELL_CD_S) - elapsed));
}


export {
  renderMinimap,
  _tickSpellCooldowns,
  _applyGamePhase,
  _snapshotSpells, _fmtMMSS,
  // RM-1211: main.js calls _spellKey; unexported, its call threw a
  // ReferenceError. renderZonePill is a test seam: the zone-pill snapshot
  // tests drive it; main.js reaches it only through renderMinimap.
  _spellKey, renderZonePill,
  // S144-U-255: test seam for the relocated item-value bar.
  renderItemValueDiff,
};
