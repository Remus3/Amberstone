/* RM-2242 (TFT-12): the TFT half of the Pre-Game Lobby and of Champ Select.
 *
 * The views are the existing ones. While /api/state's tft_context says "lobby"
 * both sections carry data-game="tft": css/panels/tft_lobby.css then hides
 * their League cards, and the view on screen holds this block - the Comp Book,
 * the set RC works from, and the operator's last games. A TFT queue has no
 * champion select, but the client can pass through that phase.
 *
 * No opponent digest and no advice here (RM-892).
 */
import { mountTftCompBook, unmountTftCompBook } from './tft_comps.js';
import { fetchTftGames, tftMatchRow } from './tft_history.js';
import { isTftLobby } from '../lib/tft_view_phase.js';

const _HOSTS = {
  "lobby": "#view-lobby .lobby-view-grid",
  "champ-select": "#view-champ-select .view-section-body",
};
const _GAMES_SHOWN = 8;
const _GAMES_ASK = 12;   // a little over what shows, for a game in progress

const _num = (v) => (Number.isInteger(v) && v > 0 ? v : null);

/**
 * The set facts of one Comp Book answer, "-" for what it does not say. The
 * patch is the one RC's set data was made from; the client's own patch is not
 * served, so it is never called the current patch.
 */
export function tftSetFacts(payload) {
  const p = payload && typeof payload === "object" ? payload : {};
  const book = p.book && typeof p.book === "object" ? p.book : {};
  const set = _num(p.live_set) ?? _num(p.set_id);
  const patch = /^(\d+\.\d+)/.exec(String(book.set_content_version || ""));
  return [
    ["Set", set === null ? "-" : String(set)],
    ["Set data patch", patch ? patch[1] : "-"],
    ["Set data", p.set_complete === true ? "Complete" : _num(p.set_id) && p.book ? "Partial" : "-"],
  ];
}

function _el(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

function _card(cls, title) {
  const card = _el("section", `tftl-card ${cls}`);
  const head = _el("h3", "tftl-title", title);
  head.id = `${cls}-h`;
  card.setAttribute("aria-labelledby", head.id);
  card.appendChild(head);
  return card;
}

function _note(text) {
  return _el("li", "home-empty", text);
}

function _paintSet(list, payload) {
  const facts = tftSetFacts(payload);
  if (!list.children.length) {
    list.append(...facts.map(([k]) => {
      const row = _el("div", "tftl-fact");
      row.append(_el("dt", "", k), _el("dd", "", "-"));
      return row;
    }));
  }
  facts.forEach(([, v], i) => {
    const dd = list.children[i].lastElementChild;
    if (dd.textContent !== v) dd.textContent = v;
  });
}

let _UP = null;   // the one mounted block: {root, book, host}

function _unmount() {
  if (!_UP) return;
  unmountTftCompBook(_UP.book);
  _UP.root.remove();
  _UP = null;
}

function _mount(host) {
  const root = _el("div", "tftl");
  const book = _el("div", "tftl-book tft-compbook-host is-boxed");
  const side = _el("div", "tftl-side");
  const set = _card("tftl-set", "TFT SET");
  const facts = _el("dl", "tftl-facts");
  set.appendChild(facts);
  _paintSet(facts, null);
  const recent = _card("tftl-recent", "LAST TFT GAMES");
  const games = _el("ul", "history-match-list tftl-games");
  games.setAttribute("aria-labelledby", "tftl-recent-h");
  games.appendChild(_note("loading..."));
  recent.appendChild(games);
  side.append(set, recent);
  root.append(book, side);
  host.appendChild(root);
  const up = { root, book, host };
  _UP = up;
  mountTftCompBook(book, { tft_context: { phase: "lobby" } },
    { onPayload: (p) => { if (_UP === up) _paintSet(facts, p); } });
  // A finished game leaves this page first, so one read per mount is enough.
  fetchTftGames(_GAMES_ASK).then((rows) => {
    if (_UP !== up) return;
    if (!rows) games.replaceChildren(_note("TFT games did not load."));
    else if (!rows.length) games.replaceChildren(_note("No TFT games stored yet."));
    else games.replaceChildren(...rows.slice(0, _GAMES_SHOWN).map(tftMatchRow));
  });
}

/**
 * Put the page in step with the state: called on every client snapshot and on
 * every view change. A no-op while nothing changed.
 */
export function syncTftLobby(viewId, latest) {
  const on = isTftLobby(latest);
  for (const view of Object.keys(_HOSTS)) {
    const section = document.getElementById(`view-${view}`);
    if (!section) continue;
    if (on) section.dataset.game = "tft";
    else delete section.dataset.game;
  }
  const host = on && Object.hasOwn(_HOSTS, viewId) ? document.querySelector(_HOSTS[viewId]) : null;
  if (_UP && _UP.host === host) return;
  _unmount();
  if (host) _mount(host);
}
