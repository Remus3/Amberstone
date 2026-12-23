/* RM-2242 (TFT-10): the TFT match page's own pane - HP and gold per round.
 *
 * The page is the Active Match view: active_match.js switches its grid to the
 * TFT layout (css/panels/tft_match.css) and mounts this pane in it. Source:
 * GET /api/tft/live (dashboard/routes_tft.py build_live), the operator's own
 * rounds only; its `opponents` block is never read here (RM-892).
 *
 * Each round is one column: HP grows up from the round's name, gold grows down
 * from it. The pane has one fixed box, so nothing moves when a round lands, and
 * a value nothing recorded reads "-" in its own slot.
 */
import { releaseBody } from '../lib/helpers.js';
import { tftHpBand } from '../lib/overlay_tft.js';
import { tftRounds } from '../lib/tft_rounds.js';

export const TFT_LIVE_URL = "/api/tft/live";
const _MOCK_URL = "/data/ui_mock/tft_live_rounds.json";
const _REFRESH_MS = 10000;
const _TIMEOUT_MS = 8000;
// Room for the pane's own row; css/panels/tft_match.css has the same query.
const ROUNDS_ROW = "(min-width: 1700px) and (min-height: 860px)";
const _GOLD_FULL = 50;   // the bar is full at the interest cap

const _WAITING = "Rounds appear after the TFT client writes its first round.";
const _FAILED = "Round history is not available right now.";
const _KEY = "HP as each fight begins, gold at the start of the round.";
const _KEY_NO_GOLD = "HP as each fight begins. Gold per round is not recorded.";

/**
 * What the pane draws for one /api/tft/live answer. A row an RC that stopped
 * left open is not the game on screen: the server's in_progress says so.
 * @returns {{rounds: object[], key: string, empty: string}}
 */
export function tftRoundsView(payload) {
  const m = payload && typeof payload === "object" ? payload.match : null;
  const rounds = m && m.in_progress === true
    ? tftRounds(payload.series).map((r) => ({ ...r, hp: r.hpStart })) : [];
  if (!rounds.length) return { rounds, key: "", empty: _WAITING };
  return { rounds, key: rounds.some((r) => r.gold !== null) ? _KEY : _KEY_NO_GOLD, empty: "" };
}

/** One round in words, for a screen reader and the hover. */
export function tftRoundWords(r) {
  return [`Round ${r.label}`, r.hp === null ? "HP not recorded" : `${r.hp} HP`,
    r.gold === null ? "gold not recorded" : `${r.gold} gold`,
    r.level === null ? "" : `level ${r.level}`].filter(Boolean).join(", ");
}

function _el(tag, cls, text) {
  const el = document.createElement(tag);
  el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

function _plot(cls, share, band) {
  const plot = _el("span", `tftr-plot ${cls}`);
  const bar = _el("span", "tftr-bar");
  bar.style.height = `${Math.max(0, Math.min(100, share))}%`;
  if (band) bar.dataset.band = band;
  plot.appendChild(bar);
  return plot;
}

function _column(r) {
  const li = _el("li", "tftr-col");
  const words = tftRoundWords(r);
  li.setAttribute("aria-label", words);
  li.title = words;
  li.append(_el("span", "tftr-n", r.hp === null ? "-" : String(r.hp)),
    _plot("tftr-hp", r.hp ?? 0, tftHpBand(r.hp)),
    _el("span", "tftr-label", r.label),
    _plot("tftr-gold", (100 * (r.gold ?? 0)) / _GOLD_FULL, ""),
    _el("span", "tftr-n", r.gold === null ? "-" : String(r.gold)));
  [...li.children].forEach((c) => c.setAttribute("aria-hidden", "true"));
  return li;
}

// Where the list stands is the user's choice: at the newest round, which it
// then follows, or at a place scrolled back to. Only a scroll changes it. A
// resize can shift the list too, but only by cutting its place short at the new
// end, so any other place is the user's. _settle puts the choice back after a
// resize, a move of the pane or a landed round.
function _scrolled(ctl) {
  const box = ctl.box;
  if (ctl.at === null || !box.clientWidth) return;
  const end = box.scrollWidth - box.clientWidth;
  if (Math.abs(box.scrollLeft - Math.min(ctl.at, end)) < 2) return;
  ctl.at = ctl.left = box.scrollLeft;
  ctl.follow = ctl.left >= end - 2;
}

function _settle(ctl) {
  const box = ctl.box;
  // Off screen it has no place; the next resize, when it is shown, sets one.
  if (!box.clientWidth) { ctl.at = null; return; }
  box.scrollLeft = ctl.follow ? box.scrollWidth : ctl.left;
  ctl.at = box.scrollLeft;
}

function _paint(ctl, view) {
  const sig = JSON.stringify(view);
  if (sig === ctl.sig) return;
  ctl.sig = sig;
  _scrolled(ctl);   // a scroll whose event is still to come
  ctl.key.textContent = view.key;
  ctl.names.hidden = !!view.empty;
  if (view.empty) {
    ctl.box.replaceChildren(_el("p", "tftr-empty am-empty", view.empty));
    ctl.follow = true;   // the next game starts at its newest round
    return;
  }
  ctl.list.replaceChildren(...view.rounds.map(_column));
  if (!ctl.list.isConnected) ctl.box.replaceChildren(ctl.list);
  _settle(ctl);
}

function _ask(ctl) {
  if (ctl.busy || ctl.gone || document.hidden) return;
  ctl.busy = true;
  const mock = document.body.dataset.uiMock === "1";
  const ac = new AbortController();
  const timer = setTimeout(() => ac.abort(), _TIMEOUT_MS);
  fetch(mock ? _MOCK_URL : TFT_LIVE_URL, { cache: "no-store", signal: ac.signal })
    .then((r) => (r.ok ? r.json() : releaseBody(r)))
    .then((d) => {
      if (ctl.gone) return;
      if (d && typeof d === "object" && !Array.isArray(d)) {
        ctl.held = true;
        _paint(ctl, tftRoundsView(d));
      } else if (!ctl.held) _paint(ctl, { rounds: [], key: "", empty: _FAILED });
    })
    .catch((e) => {
      console.warn("tft rounds fetch failed:", e);
      // The rounds already drawn stay: they are still this game's.
      if (!ctl.gone && !ctl.held) _paint(ctl, { rounds: [], key: "", empty: _FAILED });
    })
    .finally(() => { clearTimeout(timer); ctl.busy = false; });
}

let _CTL = null;

// The browser gives a box focus only while it has something to scroll. One that
// has focus keeps it when it stops scrolling, until the user moves on.
function _hold(box) {
  box.tabIndex = -1;
}

// Its own grid row, or the end of the BOARD pane, which scrolls under its own
// head. A moved node loses its focus and its scroll place: both are set again.
function _place(ctl) {
  const host = ctl.row.matches ? ctl.grid : ctl.grid.querySelector(".am-pane-build");
  if (!host || ctl.pane.parentNode === host) return;
  _scrolled(ctl);
  const focused = document.activeElement === ctl.box;
  host.appendChild(ctl.pane);
  _settle(ctl);
  if (!focused) return;
  _hold(ctl.box);
  ctl.box.focus({ preventScroll: true });
}

/** Mount the pane in the Active Match grid. Idempotent. */
export function mountTftRounds(grid) {
  if (_CTL && _CTL.grid === grid && _CTL.pane.isConnected) return;
  unmountTftRounds();
  const pane = _el("div", "am-pane am-pane-tftrounds");
  pane.setAttribute("role", "group");
  pane.setAttribute("aria-label", "Rounds");
  const head = _el("div", "am-pane-head tftr-head");
  const key = _el("span", "tftr-key");
  const title = _el("span", "tftr-title", "ROUNDS");
  title.setAttribute("aria-hidden", "true");
  head.append(title, key);
  const body = _el("div", "tftr-body");
  const names = _el("div", "tftr-names");
  names.setAttribute("aria-hidden", "true");
  names.append(_el("span", "tftr-name", "HP"), _el("span", "tftr-name", "GOLD"));
  const list = _el("ol", "tftr-cols");
  list.setAttribute("aria-label", "Rounds played");
  // Many rounds in a narrow window scroll sideways: a named keyboard stop. It
  // is one element for as long as the pane is up, so focus on it stays.
  const box = _el("div", "tftr-scroll");
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", "HP and gold by round");
  body.append(names, box);
  pane.append(head, body);
  _CTL = { grid, pane, key, names, list, box, row: window.matchMedia(ROUNDS_ROW),
    follow: true, left: 0, at: 0,
    sig: "", busy: false, gone: false, held: false, timer: null };
  const ctl = _CTL;
  ctl.move = () => _place(ctl);
  ctl.row.addEventListener("change", ctl.move);
  box.addEventListener("scroll", () => _scrolled(ctl));
  box.addEventListener("focus", () => _hold(box));
  box.addEventListener("blur", () => {
    if (document.activeElement !== box) box.removeAttribute("tabindex");
  });
  ctl.seen = new ResizeObserver(() => { _scrolled(ctl); _settle(ctl); });
  ctl.seen.observe(box);
  _place(ctl);
  _paint(ctl, tftRoundsView(null));
  _ask(ctl);
  ctl.timer = setInterval(() => _ask(ctl), _REFRESH_MS);
}

/** Take the pane away and stop its schedule. */
export function unmountTftRounds() {
  if (!_CTL) return;
  _CTL.gone = true;
  clearInterval(_CTL.timer);
  _CTL.row.removeEventListener("change", _CTL.move);
  _CTL.seen.disconnect();
  _CTL.pane.remove();
  _CTL = null;
}
