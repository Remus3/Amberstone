// Team Context panel - 5+5 champ-select enrichment row.
//
// Renders the FU02 team-context payload (mains, rank, mastery on locked,
// recent winrate) for both ally and enemy rosters during ChampSelect.
// Until `core/riot_api.py` ships the actual fan-out, every cell renders
// in skeleton mode (champion icon + name placeholder, dashes for the
// enrichment fields). The shape and DOM are stable across that
// transition - the same rows will fill in field-by-field as the
// progressive-reveal poll cadence lands payload.partial=False.
//
// Render rules:
// 1. Hidden when lcu.phase !== "ChampSelect". A missing or non-object
//    coach.team_context shows the "waiting for enrichment..." placeholder.
// 2. Idempotent (sig-on-container) - no flicker on every 500ms /api/state poll.
//    The sig carries the champion-index version, so the icons repaint once
//    the DDragon index lands even when the payload has not changed.
// 3. Ranked-queue obfuscation gate: when payload.queue_id in {420, 440},
//    summoner_name field is force-blanked at the render layer regardless
//    of what the backend stored. The FU02 ticket calls this out as a
//    Riot-policy compliance requirement (loading-screen reveal only).
// 4. Soft-fail: any single empty field renders as "-" with a .skel class
//    so the user can see the row exists but the data hasn't landed.
// 5. Never throws on a malformed payload (S144-T-850..854). web/js/main.js
//    calls renderTeamContext and then renderScreenRead inside ONE try at
//    every /api/state ingest site, so a throw here also silenced the
//    screen-read panel. Every field is checked at this boundary: text
//    fields must be strings, counts finite and in range, lists real arrays;
//    anything else renders as the skeleton, never as "[object Object]".
//
// Every value reaches the DOM through textContent or an element property;
// nothing is written as markup.

import { CHAMPS, _resolveChampId } from '../lib/items_index.js';
import { idempotentRender, makeSig } from '../lib/idempotent_render.js';

// Queue IDs where Riot obfuscates summoner names until loading screen.
// Match-V5 docs queue list - Ranked Solo (420), Ranked Flex (440).
const _RANKED_BLANK_QUEUES = new Set([420, 440]);

// Friendly rate-limit copy. The backend marks an entry
// riot_status === "rate_limited" when Riot throttled its lookups
// (dashboard/routes_team_context.py); the fan-out retries while
// payload.partial is true, then gives up and keeps the mark.
const RL_RETRYING = "Riot API rate limited - retrying";
const RL_GAVE_UP = "Riot API rate limited - some data unavailable";

// Status-line separator (7-bit ASCII; S144-T-856 replaced a U+00B7 dot).
const _SEP = " | ";

function _isObj(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

// A text field: a non-empty string, else "".
function _text(v) {
  return typeof v === "string" ? v : "";
}

// A finite number strictly above zero, else null.
function _positive(v) {
  return (typeof v === "number" && Number.isFinite(v) && v > 0) ? v : null;
}

// A positive integer queue id, else 0. A numeric string is accepted (the
// ranked gate has always coerced one); anything else is "no queue".
function _queueId(v) {
  const n = typeof v === "string" && v.trim() !== "" ? Number(v) : v;
  return (typeof n === "number" && Number.isSafeInteger(n) && n > 0) ? n : 0;
}

// The ranked name-blanking gate. It blanks whenever the strict id OR the
// legacy `queue_id | 0` coercion names a ranked queue, so the privacy gate
// never blanks LESS than it did before the S144-T-857 hardening (a 420.5
// or a 2**32 + 420 still blanks; a junk value only fails toward hiding).
function _rankedQueue(v) {
  let legacy = 0;
  try { legacy = v | 0; } catch (_) { legacy = 0; }
  return _RANKED_BLANK_QUEUES.has(_queueId(v)) || _RANKED_BLANK_QUEUES.has(legacy);
}

// The roster list, slot entries normalized to objects ({} = skeleton).
function _entries(v) {
  if (!Array.isArray(v)) return [];
  return v.slice(0, 5).map((e) => (_isObj(e) ? e : {}));
}

function _isRateLimited(entry) {
  return _isObj(entry) && entry.riot_status === "rate_limited";
}

function _anyRateLimited(entries) {
  return Array.isArray(entries) && entries.some(_isRateLimited);
}

// The LCU agent posts locked_champion as the DISPLAY name ("Kai'Sa",
// "Dr. Mundo"); the icon file is keyed by the DDragon id ("Kaisa",
// "DrMundo"). Resolve it through the champion index like every other
// panel, and URL-encode an unresolved name so it can never add a path
// segment, a query or a fragment (S144-T-848).
function _champImg(name) {
  if (!name) return "";
  const cid = _resolveChampId(name) || encodeURIComponent(name);
  const ver = encodeURIComponent(String(CHAMPS.version || "latest"));
  return `/data/ddragon/${ver}/img/champion/${cid}.png`;
}

function _span(cls, text) {
  const el = document.createElement("span");
  el.className = cls;
  el.textContent = text;
  return el;
}

function _hideOnError() {
  this.style.display = "none";
}

function _renderSlot(entry, blankNames) {
  // entry: TeamContextEntry shape - see core/coaching_payload.py
  const wrap = document.createElement("div");
  wrap.className = "tc-slot";
  const champ = _text(entry.locked_champion);
  const champImg = _champImg(champ);

  const icon = document.createElement("div");
  icon.className = "tc-slot-icon" + (champ ? "" : " skel");
  if (champImg) {
    // A real element, not markup: no inline handler (S144-T-855).
    const img = document.createElement("img");
    img.src = champImg;
    img.alt = champ;
    img.addEventListener("error", _hideOnError);
    icon.appendChild(img);
  } else {
    icon.textContent = "?";
  }
  wrap.appendChild(icon);

  const meta = document.createElement("div");
  meta.className = "tc-slot-meta";

  // Top line: summoner name (or champion-only when blanked) + rank chip.
  const head = document.createElement("div");
  head.className = "tc-slot-head";
  const summoner = blankNames ? "" : _text(entry.summoner_name);
  const nameEl = _span("tc-slot-name", summoner || champ || "-");
  if (!summoner) nameEl.classList.add("skel");
  head.appendChild(nameEl);

  const rankText = _text(entry.rank);
  if (rankText) {
    head.appendChild(_span("tc-slot-rank", rankText));
  } else if (_isRateLimited(entry)) {
    // Riot throttled this player's lookups: the dash would read as "no rank".
    const rank = _span("tc-slot-rank tc-slot-rl", "rate limited");
    rank.title = "Riot API rate limited for this player";
    head.appendChild(rank);
  } else {
    head.appendChild(_span("tc-slot-rank skel", "-"));
  }
  meta.appendChild(head);

  // Sub line: champion (always - even when name is blanked, champion is
  // safe to show) + mastery on locked.
  const sub = document.createElement("div");
  sub.className = "tc-slot-sub";
  if (champ) sub.appendChild(_span("tc-slot-champ", champ));
  const v = _positive(entry.mastery_on_locked);
  if (v !== null) {
    // Truncate to k for compact display: 287_000 -> "287k", 12_400 -> "12k".
    const m = _span("tc-slot-mastery",
      (v >= 1000 ? Math.round(v / 1000) + "k" : String(v)) + " m");
    m.title = v.toLocaleString("en-US") + " mastery points on " + (champ || "locked champ");
    sub.appendChild(m);
  }
  meta.appendChild(sub);

  // Bottom line: mains + winrate. Both skeleton until FU02 fan-out lands.
  const tail = document.createElement("div");
  tail.className = "tc-slot-tail";
  const mains = Array.isArray(entry.mains)
    ? entry.mains.filter((x) => typeof x === "string" && x).slice(0, 3)
    : [];
  if (mains.length) {
    tail.appendChild(_span("tc-slot-mains", "mains: " + mains.join(", ")));
  } else {
    tail.appendChild(_span("tc-slot-mains skel", "mains: -"));
  }
  // A recent win rate is a FRACTION in (0, 1]; a percent-shaped 55 or a
  // non-finite value is not data (S144-T-852).
  const wr = _positive(entry.win_rate_recent);
  if (wr !== null && wr <= 1) {
    tail.appendChild(_span("tc-slot-wr", Math.round(wr * 100) + "% wr"));
  }
  // [wins, losses] over the last 7 games: two non-negative integers.
  const st = entry.w_l_streak_7;
  if (Array.isArray(st) && st.length >= 2
      && Number.isSafeInteger(st[0]) && Number.isSafeInteger(st[1])
      && st[0] >= 0 && st[1] >= 0 && (st[0] || st[1])) {
    const streak = _span("tc-slot-streak", st[0] + "W " + st[1] + "L");
    streak.title = "Last 7 games";
    tail.appendChild(streak);
  }
  meta.appendChild(tail);

  wrap.appendChild(meta);
  return wrap;
}

function _renderTeam(containerId, entries, blankNames) {
  const host = document.getElementById(containerId);
  if (!host) return;
  host.textContent = "";
  const slots = _entries(entries);
  // Pad to 5 placeholders so the grid stays aligned even with partial data.
  while (slots.length < 5) slots.push({});
  slots.forEach((entry) => host.appendChild(_renderSlot(entry, blankNames)));
}

function renderTeamContext(state) {
  const block = document.getElementById("cs-team-context-block");
  if (!block) return;
  // Gate 1: only during ChampSelect.
  const phase = state && state.lcu && state.lcu.phase;
  if (phase !== "ChampSelect") {
    block.hidden = true;
    return;
  }
  // Gate 2: a payload object present in coach (S144-T-854: a string, a
  // bool or a list is not a payload and must not read as "ready").
  const tc = state && state.coach && state.coach.team_context;
  if (!_isObj(tc)) {
    // Render a single "waiting on enrichment..." placeholder so the user
    // knows the panel exists (FU04 screenshot evidence).
    block.hidden = false;
    block.dataset.sig = "";   // force re-render when payload lands
    const status = document.getElementById("tc-status");
    if (status) {
      status.textContent = "waiting for enrichment...";
      status.classList.remove("tc-status-rl");
    }
    const allies = document.getElementById("tc-allies");
    const enemies = document.getElementById("tc-enemies");
    if (allies && !allies._waitingPainted) {
      _renderTeam("tc-allies", [], false);
      allies._waitingPainted = true;
    }
    if (enemies && !enemies._waitingPainted) {
      _renderTeam("tc-enemies", [], false);
      enemies._waitingPainted = true;
    }
    return;
  }

  // We have a payload - clear the waiting paint flag so future renders
  // commit on every change.
  const a = document.getElementById("tc-allies");
  const e = document.getElementById("tc-enemies");
  if (a) a._waitingPainted = false;
  if (e) e._waitingPainted = false;

  block.hidden = false;
  const allies = _entries(tc.allies);
  const enemies = _entries(tc.enemies);
  // Sig: ensures we don't repaint on identical poll cycles. partial flag
  // included so the "partial -> final" transition forces a repaint; the
  // champion-index version so the icons resolve once it loads (S144-T-849).
  const sig = makeSig(
    tc.refreshed_at, tc.partial, tc.queue_id,
    CHAMPS.ready ? CHAMPS.version : "",
    JSON.stringify(allies),
    JSON.stringify(enemies),
  );
  if (idempotentRender(block, sig)) return;

  const queueId = _queueId(tc.queue_id);
  const blankNames = _rankedQueue(tc.queue_id);
  _renderTeam("tc-allies", allies, blankNames);
  _renderTeam("tc-enemies", enemies, blankNames);

  const status = document.getElementById("tc-status");
  if (status) {
    const bits = [];
    // A Riot rate limit is NOT missing data: say so instead of letting the
    // throttled rows read as empty. Raw status stays in the RC log.
    const throttled = _anyRateLimited(allies) || _anyRateLimited(enemies);
    if (throttled) {
      bits.push(tc.partial ? RL_RETRYING : RL_GAVE_UP);
      status.classList.add("tc-status-rl");
    } else {
      status.classList.remove("tc-status-rl");
      if (tc.partial) bits.push("partial");
      else            bits.push("ready");
    }
    if (blankNames) bits.push("ranked - names hidden");
    if (queueId) bits.push("queue " + queueId);
    status.textContent = bits.join(_SEP);
  }
}

export { renderTeamContext };
