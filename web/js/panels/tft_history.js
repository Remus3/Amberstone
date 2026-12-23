/* RM-2239: the stored TFT games - History's TFT tab and Home's strip.
 *
 * Source: GET /api/tft/matches (dashboard/routes_tft.py build_matches), newest
 * first. TFT has no champion, KDA or win / loss, so its games are listed here
 * by placement and never enter a League list, win rate or KDA.
 *
 * A row or a chip opens that one game in #view-historical-pgr, the archive
 * review League rows open, by the key "tft:<id>" where a League row leaves its
 * timestamp; historical_pgr.js asks for it with fetchTftMatch. No new view.
 */
import { requestView } from '../lib/state.js';
import { releaseBody, releaseUnlessOk } from '../lib/helpers.js';
import { renderTftReviewCard } from './last_match.js';

const _REVIEW_KEY = "rc-hpgr-match-ts";
const _PREFIX = "tft:";
const _LIST_LIMIT = 200;   // the route's own ceiling
const _STRIP_ASK = 8;      // a little over what shows, for a game in progress
const _STRIP_SHOWS = 5;

const _QUEUE_WORDS = {
  normal: "Normal", ranked: "Ranked", hyper_roll: "Hyper Roll", double_up: "Double Up",
};

function _isMock() {
  return !!(document.body && document.body.dataset.uiMock === "1");
}

function _isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

/** The stored-game id inside a "tft:<id>" key, or "". */
export function tftIdFromKey(key) {
  return typeof key === "string" && key.startsWith(_PREFIX) ? key.slice(_PREFIX.length) : "";
}

/** GET one stored game: a promise of a Response-like {ok, json()}. */
export function fetchTftMatch(id, signal) {
  if (_isMock()) {
    return fetch("/data/ui_mock/last_match_tft_merged.json", { signal })
      .then((r) => r.json())
      .then((j) => ({
        ok: true,
        json: () => Promise.resolve({ ok: true, found: true, match: {}, review: j.match }),
      }));
  }
  return fetch(`/api/tft/match/${encodeURIComponent(id)}`, {
    headers: { "Accept": "application/json" }, signal,
  });
}

/** Paint one fetchTftMatch reply into `host` as the TFT review card, never
 *  into the live review's own elements; returns the words for the meta line.
 *  A game only the per-round store knows has no `review`; its summary row
 *  still says what it was, and the card says the rest is not recorded. */
export function paintTftReview(host, data) {
  const review = _isObj(data.review) ? data.review : {
    placement: data.match.placement, set_number: data.match.set_id,
  };
  return renderTftReviewCard(host, review, data);
}

function _open(id) {
  try { sessionStorage.setItem(_REVIEW_KEY, _PREFIX + id); } catch (_) {}
  requestView("historical-pgr");
}

// The finished games of a reply, or null when it is not a list. Only a game
// still being played is left out; one stored without a board says so.
function _finished(d) {
  if (!_isObj(d) || !Array.isArray(d.matches)) return null;
  return d.matches.filter((m) => _isObj(m) && typeof m.id === "string" && m.id
    && m.in_progress !== true);
}

/** The finished stored games, newest first; null when they did not load. */
export function fetchTftGames(limit) {
  const url = _isMock() ? "/data/ui_mock/tft_matches.json" : `/api/tft/matches?limit=${limit}`;
  return fetch(url, { cache: "no-store" })
    .then(releaseUnlessOk)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((d) => {
      const rows = _finished(d);
      // Both stores unreadable is a failure, not an empty history.
      return rows && !rows.length && d.store === "error" ? null : rows;
    })
    .catch(() => null);
}

/* -- one game in words ---------------------------------------------- */

function _place(m) {
  const n = m.placement;
  if (!Number.isInteger(n) || n < 1 || n > 8) return "?";
  return `${n}${({ 1: "st", 2: "nd", 3: "rd" })[n] || "th"}`;
}

// "1" top four, "0" below, "" when the placement is not known.
function _top(m) {
  return _place(m) === "?" ? "" : (m.placement <= 4 ? "1" : "0");
}

function _setAndQueue(m) {
  return [Number.isInteger(m.set_id) && m.set_id > 0 ? `Set ${m.set_id}` : "",
    _QUEUE_WORDS[m.queue_kind] || ""].filter(Boolean).join(" - ");
}

// Local "YYYY-MM-DD HH:MM", the way the League rows show theirs.
function _when(m) {
  const at = typeof m.ended_at === "number" ? m.ended_at : m.started_at;
  if (typeof at !== "number" || !(at > 0)) return "";
  const d = new Date(at * 1000);
  if (Number.isNaN(d.getTime())) return "";
  const two = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}`
    + ` ${two(d.getHours())}:${two(d.getMinutes())}`;
}

// "3-star: Annie, Bard - 2-star: Ekko": the board by star level, strongest
// first; a unit whose star is not known is named on its own at the end.
function _boardText(m) {
  const by = new Map();
  for (const u of Array.isArray(m.board) ? m.board : []) {
    if (!_isObj(u) || typeof u.name !== "string" || !u.name.trim()) continue;
    const star = Number.isInteger(u.star) && u.star >= 1 && u.star <= 4 ? u.star : 0;
    if (!by.has(star)) by.set(star, []);
    by.get(star).push(u.name.trim());
  }
  return [...by.keys()].sort((a, b) => b - a)
    .map((s) => (s ? `${s}-star: ` : "") + by.get(s).join(", ")).join(" - ");
}

function _span(cls, text) {
  const el = document.createElement("span");
  el.className = cls;
  el.textContent = text;
  return el;
}

/* -- History: the TFT tab ------------------------------------------- */

let _listSeq = 0;
let _listShown = null;   // the rows on the page as JSON; null = none painted

/** Show the TFT list in place of the League cards, or the cards again. */
export function showTftHistory(on) {
  const pane = document.getElementById("history-tft");
  const grid = document.querySelector("#view-history .history-grid");
  if (!pane || !grid) return;
  pane.hidden = !on;
  grid.hidden = !!on;
  if (!on) return;
  document.querySelectorAll("#history-scope-tabs .view-tab").forEach((b) => {
    const mine = b.dataset.scope === "tft";
    b.classList.toggle("active", mine);
    b.setAttribute("aria-pressed", mine ? "true" : "false");
  });
}

export function tftHistoryOpen() {
  const pane = document.getElementById("history-tft");
  return !!pane && !pane.hidden;
}

function _listNote(text) {
  const li = document.createElement("li");
  li.className = "home-empty";
  li.textContent = text;
  document.getElementById("history-tft-list").replaceChildren(li);
}

// The <li> stays a list item and holds the control (S144-U-778).
export function tftMatchRow(m) {
  const row = document.createElement("div");
  row.className = "history-match-row history-match-row-clickable tft-match-row";
  row.dataset.tftId = m.id;
  row.dataset.top = _top(m);
  row.setAttribute("role", "button");
  row.setAttribute("tabindex", "0");
  const board = _boardText(m) || "no board recorded";
  row.append(_span("tft-match-place", _place(m)),
    _span("tft-match-what", _setAndQueue(m) || "TFT"),
    _span("tft-match-board", board),
    _span("dim hmr-time", _when(m)));
  const go = () => _open(m.id);
  row.addEventListener("click", go);
  row.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); }
  });
  const li = document.createElement("li");
  li.appendChild(row);
  return li;
}

export function refreshTftHistory() {
  const seq = ++_listSeq;
  return fetchTftGames(_LIST_LIMIT).then((rows) => {
    const ul = document.getElementById("history-tft-list");
    const count = document.getElementById("history-tft-count");
    if (seq !== _listSeq || !ul) return;
    if (!rows) {
      // A failed re-ask keeps the games already on the page.
      if (_listShown === null) {
        _listNote("TFT games did not load. Pick the TFT tab to try again.");
        if (count) count.textContent = "-";
      }
      return;
    }
    const shown = JSON.stringify(rows);
    if (shown === _listShown) return;
    _listShown = shown;
    if (count) {
      count.textContent = rows.length >= _LIST_LIMIT ? `newest ${rows.length}`
        : `${rows.length} ${rows.length === 1 ? "game" : "games"}`;
    }
    if (!rows.length) {
      _listNote("No TFT games stored yet. A finished game shows here.");
      return;
    }
    const held = ul.contains(document.activeElement)
      ? document.activeElement.dataset.tftId : null;
    ul.replaceChildren(...rows.map(tftMatchRow));
    if (held) {
      const back = [...ul.querySelectorAll(".tft-match-row")]
        .find((r) => r.dataset.tftId === held);
      if (back) back.focus({ preventScroll: true });
    }
  });
}

/* -- Home: the last placements -------------------------------------- */

let _stripSeq = 0;
let _stripShown = null;

function _stripNote(text) {
  const li = document.createElement("li");
  li.className = "home-tft-note";
  li.textContent = text;
  document.getElementById("home-tft-list").replaceChildren(li);
}

function _chip(m) {
  const b = document.createElement("button");
  b.type = "button";
  b.className = "home-tft-chip";
  b.dataset.tftId = m.id;
  b.dataset.top = _top(m);
  b.textContent = _place(m);
  const rest = [_setAndQueue(m), _when(m)].filter(Boolean).join(", ");
  b.setAttribute("aria-label", `${_place(m)}${rest ? ", " + rest : ""} - open review`);
  b.title = `${rest || "TFT"} - open review`;
  b.addEventListener("click", () => _open(m.id));
  const li = document.createElement("li");
  li.appendChild(b);
  return li;
}

export function refreshTftStrip() {
  if (!document.getElementById("home-tft-list")) return Promise.resolve();
  const seq = ++_stripSeq;
  return fetchTftGames(_STRIP_ASK).then((all) => {
    const ul = document.getElementById("home-tft-list");
    if (seq !== _stripSeq || !ul) return;
    if (!all) {
      if (_stripShown === null) _stripNote("not available");
      return;
    }
    const rows = all.slice(0, _STRIP_SHOWS);
    const shown = JSON.stringify(rows);
    if (shown === _stripShown) return;
    _stripShown = shown;
    if (!rows.length) { _stripNote("no games yet"); return; }
    const held = ul.contains(document.activeElement)
      ? document.activeElement.dataset.tftId : null;
    ul.replaceChildren(...rows.map(_chip));
    if (held) {
      const back = [...ul.querySelectorAll(".home-tft-chip")]
        .find((b) => b.dataset.tftId === held);
      if (back) back.focus({ preventScroll: true });
    }
  });
}
