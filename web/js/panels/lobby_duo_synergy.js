// Lobby duo-synergy block (RM-881 (b), QA23 "lobby re-fire of duo synergy").
//
// /api/duo-synergy (dashboard/routes_duo_synergy.py) serves the bot + support
// pairing rows, but since item 213 replaced the champ-select duo grid nothing in
// web/ called it. This module re-fires it from the lobby: when the party size
// reaches 2 (a duo or bigger party has formed) in a Summoner's Rift queue (the
// only map with a bot + support pairing) the controller fetches the route
// ONCE for that party episode, and again only when the party drops back to solo
// and re-forms or the operator's first lane preference changes its role. The 2 s
// lobby refresh therefore never spams the route.
//
// In the lobby no champion is locked or hovered, so the route resolves mode
// "none": the top bot and top support picks. The RC_DUO_SYNERGY_LIVE kill switch
// lives server-side (core/smoothed_rates_101qq.py) and is untouched; with it off
// the route still answers from the static seed.
//
// Discipline: pure ESM, DOM-free (node --test importable), ASCII only, fail-soft.
// A failed fetch renders a friendly line and never the raw error (CLAUDE.md
// "Error handling"). The champion icon URL is injected by the caller so this
// module does not import the DDragon index (which fetches at import time).

import { releaseBody } from "../lib/helpers.js";

const ROUTE = "/api/duo-synergy";
const MOCK_URL = "/data/ui_mock/duo_synergy.json";
const TOP_N = 4;

function _esc(s) {
  return String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function _partySize(lobby) {
  if (!lobby || typeof lobby !== "object") return 0;
  const n = Number(lobby.party_size);
  if (Number.isFinite(n) && n > 0) return n;
  return Array.isArray(lobby.members) ? lobby.members.length : 0;
}

// LCU lane preference -> the route's my_role. UTILITY is the LCU's support enum;
// every other lane (and no preference yet) takes the route's own default, bot.
function roleForPref(pref) {
  return String(pref || "").toUpperCase() === "UTILITY" ? "sup" : "bot";
}

function _myRole(lobby) {
  const lm = lobby && (lobby.local_member || lobby.localMember);
  const prefs = lm && (lm.position_preferences || lm.positionPreferences);
  const first = prefs && (prefs.first_preference || prefs.firstPreference);
  return roleForPref(first);
}

// The request a lobby calls for, or null while solo / before the lobby lands /
// in a queue with no bot lane. isDuoQueue(queue_id) is the caller's queue gate
// (main.js passes its SR_QUEUE_IDS, the set that gates the lane-pair control):
// ARAM and Arena have no bot + support pairing, so they never fetch it.
export function duoSynergyQuery(lobby, isDuoQueue = () => true) {
  if (_partySize(lobby) < 2) return null;
  if (!isDuoQueue(Number(lobby.queue_id) || 0)) return null;
  const params = new URLSearchParams({ my_role: _myRole(lobby),
                                       top_n: String(TOP_N) });
  return `${ROUTE}?${params.toString()}`;
}

// Controller. update(lobby) returns the in-flight promise when it fires a
// request and null otherwise; state() is {status, payload}; status is one of
// idle | loading | ready | error.
//
// Hardening (true-audit cycle 545):
// - An episode is keyed on the SOURCE too (live route or ui_mock fixture), so
//   toggling ui_mock with a party up re-reads from the other source instead
//   of keeping the old one's rows.
// - A failed episode RETRIES once per RETRY_MS. Before, one blip (RC
//   restarting, a 500 while the route warmed) pinned "unavailable" for the
//   whole party episode. The cooldown is longer than the 2 s refresh, so a
//   route that stays down is asked at most twice a minute, never per refresh.
// - A request is bounded by FETCH_TIMEOUT_MS (aborted where AbortController
//   exists). Before, a request that never answered left "loading" forever
//   and, being the episode's one request, was never retried.
// - Only a JSON object with ok === true lands; a truthy stand-in ("false", 1,
//   a bare string, an array) is the degraded state, not an empty "ready".
const RETRY_MS = 30000;
const FETCH_TIMEOUT_MS = 10000;

function _finitePos(v, dflt) {
  const n = Number(v);
  return Number.isFinite(n) && n > 0 ? n : dflt;
}

export function createLobbyDuoSynergy(opts = {}) {
  const fetchImpl = opts.fetchImpl || ((u, o) => fetch(u, o));
  const isMock = opts.isMock || (() => false);
  const onChange = opts.onChange || (() => {});
  const isDuoQueue = opts.isDuoQueue || (() => true);
  const now = opts.now || (() => Date.now());
  const retryMs = _finitePos(opts.retryMs, RETRY_MS);
  const timeoutMs = _finitePos(opts.timeoutMs, FETCH_TIMEOUT_MS);
  let st = { status: "idle", payload: null };
  let firedFor = null;   // source + query the current party episode fetched
  let erroredAt = 0;     // now() when the episode's last request failed;
                         // read only while status is "error", set with it
  let seq = 0;           // drops a response that a later update superseded

  function _set(next) {
    st = next;
    try { onChange(st); } catch (_) { /* a render bug must not stop the poll */ }
  }

  // fetchImpl(url) bounded by timeoutMs: the timer aborts the request where
  // AbortController exists and always rejects the race, and is cleared on
  // every settle so no timer outlives its request.
  function _boundedFetch(url) {
    const ctl = typeof AbortController === "function" ? new AbortController() : null;
    const init = ctl ? { cache: "no-store", signal: ctl.signal } : { cache: "no-store" };
    let timer = null;
    const expired = new Promise((_, reject) => {
      timer = setTimeout(() => {
        if (ctl) {
          try { ctl.abort(); } catch (_) { /* the reject below still lands */ }
        }
        reject(new Error("duo synergy request timed out"));
      }, timeoutMs);
    });
    const req = Promise.resolve()
      .then(() => fetchImpl(url, init))
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)));
    return Promise.race([req, expired]).finally(() => clearTimeout(timer));
  }

  function update(lobby) {
    const q = duoSynergyQuery(lobby, isDuoQueue);
    if (q === null) {
      firedFor = null;
      seq += 1;
      if (st.status !== "idle") _set({ status: "idle", payload: null });
      return null;
    }
    const mock = Boolean(isMock());
    const key = (mock ? "mock|" : "live|") + q;
    if (key === firedFor) {
      const due = st.status === "error" && now() - erroredAt >= retryMs;
      if (!due) return null;
    }
    firedFor = key;
    const mine = ++seq;
    _set({ status: "loading", payload: null });
    const fail = () => {
      if (mine !== seq) return;
      erroredAt = now();
      _set({ status: "error", payload: null });
    };
    return _boundedFetch(mock ? MOCK_URL : q)
      .then((data) => {
        if (mine !== seq) return;
        const good = data !== null && typeof data === "object" &&
          !Array.isArray(data) && data.ok === true;
        if (good) _set({ status: "ready", payload: data });
        else fail();
      })
      .catch(fail);
  }

  return { update, state: () => st };
}

// A pair rate is a fraction in [0, 1]. Anything else (a percent-unit 54.7, a
// negative, a non-number) renders "-" rather than "5470.0%". 0 stays "-": a
// Laplace-smoothed rate is never 0, so a 0 is a missing value, not a result.
function _pct(rate) {
  if (typeof rate === "boolean" || rate === null || rate === "") return "-";
  const n = Number(rate);
  return Number.isFinite(n) && n > 0 && n <= 1 ? `${(n * 100).toFixed(1)}%` : "-";
}

// A cell's champion name: a non-empty string after trimming, else "".
function _champName(cell) {
  const c = cell && typeof cell === "object" ? cell.champ : null;
  return typeof c === "string" ? c.trim() : "";
}

// The caller's icon resolver may throw (its DDragon index not loaded yet) or
// hand back a non-string; either is "no icon", never a broken render.
function _iconSrc(iconUrlFor, name) {
  let src = "";
  try { src = iconUrlFor(name); } catch (_) { return ""; }
  return typeof src === "string" ? src : "";
}

// A row's renderable cells: an array's object cells that name a champion,
// capped at TOP_N (the request asks for TOP_N; a mock or a server that sends
// more must not grow the lobby block).
function _cells(row) {
  if (!Array.isArray(row)) return [];
  return row.filter((c) => _champName(c) !== "").slice(0, TOP_N);
}

function _cellHtml(cell, iconUrlFor) {
  const name = _champName(cell);
  const src = _iconSrc(iconUrlFor, name);
  const img = src
    ? `<img class="lv-duosyn-icon" src="${_esc(src)}" alt="" loading="lazy" />`
    : `<span class="lv-duosyn-icon is-blank" aria-hidden="true"></span>`;
  return `<li class="lv-duosyn-cell" title="${_esc(name)}">${img}` +
    `<span class="lv-duosyn-name">${_esc(name)}</span>` +
    `<span class="lv-duosyn-wr">${_pct(cell.smoothed_rate)}</span></li>`;
}

function _rowHtml(kind, label, cells, iconUrlFor) {
  return `<div class="lv-duosyn-row lv-duosyn-row-${kind}">` +
    `<span class="lv-duosyn-role">${label}</span>` +
    `<ul class="lv-duosyn-cells">${cells.map((c) => _cellHtml(c, iconUrlFor)).join("")}</ul>` +
    `</div>`;
}

// Block body for a controller state. "" means: hide the block (solo).
export function lobbyDuoSynergyHtml(state, iconUrlFor) {
  const s = state || {};
  const icon = typeof iconUrlFor === "function" ? iconUrlFor : () => "";
  const head = `<div class="lv-duosyn-title">DUO PICKS</div>`;
  if (s.status === "loading") {
    return head + `<div class="lv-duosyn-note">loading duo picks...</div>`;
  }
  if (s.status === "error") {
    return head + `<div class="lv-duosyn-note">duo picks unavailable right now</div>`;
  }
  if (s.status !== "ready" || !s.payload || typeof s.payload !== "object") return "";
  const top = _cells(s.payload.top_row);
  const bottom = _cells(s.payload.bottom_row);
  if (!top.length && !bottom.length) {
    return head + `<div class="lv-duosyn-note">no duo picks yet</div>`;
  }
  return head +
    _rowHtml("bot", "BOT", top, icon) +
    _rowHtml("sup", "SUPPORT", bottom, icon);
}

export const __test = {
  roleForPref, _partySize, _myRole, _esc, _pct, _cells, _champName,
  RETRY_MS, FETCH_TIMEOUT_MS, TOP_N,
};
