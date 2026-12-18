// Dev panel - Settings view (incl. spend gates), replay scrubber + past-match minimap.
import { el, releaseBody } from '../lib/helpers.js';
import { matchQueueLabel } from '../lib/queue_names.js';
import { ITEMS, _resolveChampId, champDisplayName } from '../lib/items_index.js';
import { applyTheme, saveTheme, readStoredTheme, queryTheme, DEFAULT_THEME } from '../lib/theme.js';
// s220 PGR S5: Match-V5 timeline event ribbon for the Replay view.
// Sidecar architecture per docs/adr/ADR-009-replay-events-cleanroom.md.
import {
  loadReplayEvents, wireReplayEventsOnce, setReplaySeekHandler, clearReplayEventsFailed,
  setReplayEventsScrubber,
} from './replay_events.js';
// RM-612 (X-12): pure minimap logic (death windows, last-known + age halo).
import { buildModel, stateAt, worldToCanvas, mapArtUrls, monogram, MAP_WORLD } from './replay_minimap.js';
import { loadReviewPlayer } from './review_player.js';
// RM-857: the one DDragon item-icon URL builder (local mirror, ITEMS.version).
import { _itemIconUrl } from './last_match.js';

// -- Settings view (2026-04-26) -----------------------------------
// S144-U-937: the Settings selects whose key another control also writes -
// [select id, localStorage key, value when the key is absent or holds no
// option of the select]. rc-pgr-rank-tier is written by the Post Game Review
// inline select (last_match.js) and by the overlay DS Settings
// (lib/overlay_settings.js writeBenchmarkRankTier, a SECOND window of the
// origin inside rc-shell); rc-lobby-party-default by the lobby Party toggle
// (main.js). The wiring below runs once, so these are re-read on every
// Settings show and on a native storage event from another window.
const _SHARED_SELECTS = [
  ["set-pgr-rank-tier", "rc-pgr-rank-tier", ""],
  ["set-lobby-party-default", "rc-lobby-party-default", "open"],
];

// Reflect the stored value into each shared select (only the one whose key
// is `key`, or all of them when `key` is null: a Settings show, or a storage
// event from localStorage.clear()). A stored value the select has no option
// for reads as the fallback, never a blank select. Never throws.
function _reflectSharedSelects(key) {
  for (const [id, k, fallback] of _SHARED_SELECTS) {
    if (key != null && key !== k) continue;
    const sel = document.getElementById(id);
    if (!sel) continue;
    let v = null;
    try { v = localStorage.getItem(k); } catch (_) {}
    const known = v !== null && Array.from(sel.options).some((o) => o.value === v);
    const want = known ? v : fallback;
    if (sel.value !== want) sel.value = want;
  }
}

function _settingsRefresh() {
  _reflectSharedSelects(null);
  if (window.__settingsWired) return;
  window.__settingsWired = true;
  window.addEventListener("storage", (e) => {
    if (e && e.storageArea && e.storageArea !== window.localStorage) return;
    _reflectSharedSelects(e ? e.key : null);
  });
  const get = (k) => { try { return localStorage.getItem(k); } catch (_) { return null; }};
  const setLS = (k, v) => { try { localStorage.setItem(k, v); } catch (_) {} };
  const cb = (id, key, onSet, invert) => {
    const el = document.getElementById(id);
    if (!el) return;
    // invert=true: checked UNLESS the stored value is "0" (opt-OUT, default
    // ON) - used by the item-1 Phase 5 push toggles. Default (invert falsy):
    // checked only when the stored value is "1" (the item-240 opt-in).
    el.checked = invert ? (get(key) !== "0") : (get(key) === "1");
    el.addEventListener("change", () => {
      setLS(key, el.checked ? "1" : "0");
      if (onSet) onSet(el.checked);
    });
  };
  // S144-U-877: set-voice-on and set-voice-name are main.js
  // setupVoiceToggle's (the live voice state, never the stored key).
  // S144-U-942: the "Force Flash + Snowball in ARAM" box and a set-zen
  // wiring are gone. The first stored rc-force-flash-snowball, which nothing
  // has read since s208 retired the #cs-overlay override for good (ARAM
  // spells are Flash + Snowball by the backend default anyway); index.html
  // has no #set-zen (zen is the Z key's). Guard:
  // tests/snapshot_panels/test_settings_no_dead_controls_s144u942.py.
  // UI scale v2 (2026-05-23, docs/UI_SCALE_SPEC_V2.md): the page-zoom
  // slider was removed in favor of a per-element 25% scale across the
  // token layer. Mock-data toggle replaces it - dev affordance for
  // panel layout work, default OFF.
  // S144-U-938: rc:prefs-changed tells main.js to repaint the footer prefs
  // chip ("ui-mock:on") now, not at the next reload.
  cb("set-ui-mock", "rc-ui-mock", (v) => {
    document.body.dataset.uiMock = v ? "1" : "";
    document.dispatchEvent(new CustomEvent("rc:prefs-changed"));
  });
  // S144-U-941: the box shows the SESSION's mock state, like the theme
  // select below shows a ?theme= override. main.js's boot IIFE sets
  // body[data-ui-mock] from the stored flag OR a session-only ?ui_mock=1
  // param, and cb() above read the stored flag alone, so URL-forced mock
  // rendered fixtures beside an unchecked box. Reflecting writes nothing;
  // a change still applies live and persists.
  const mockCb = document.getElementById("set-ui-mock");
  if (mockCb) mockCb.checked = document.body.dataset.uiMock === "1";
  // item 1 Phase 5 (2026-07-11): champ-select auto-push toggles, relocated
  // from the in-panel build-chooser control. INVERTED (checked unless "0") so
  // they default ON - champ_select._csvGetPushFlags reads the SAME 3 flat keys.
  // Opt-OUT: uncheck a category to stop auto-pushing it on build select.
  cb("set-push-runes",  "rc-cs-push-runes",  null, true);
  cb("set-push-spells", "rc-cs-push-spells", null, true);
  cb("set-push-build",  "rc-cs-push-build",  null, true);
  // s220: Post Game Review knobs. Rank-tier writes the SAME
  // localStorage key the PGR page's inline dropdown uses
  // (rc-pgr-rank-tier) - Settings is the canonical home, the two stay
  // in sync via the shared key (its value is set by _reflectSharedSelects
  // above). Baseline window (rc-pgr-baseline) is
  // read by last_match.js and passed to /api/last-match?baseline=.
  const pgrTier = document.getElementById("set-pgr-rank-tier");
  if (pgrTier) {
    pgrTier.addEventListener("change", () => {
      setLS("rc-pgr-rank-tier", pgrTier.value);
    });
  }
  const pgrBase = document.getElementById("set-pgr-baseline");
  const pgrBaseVal = document.getElementById("set-pgr-baseline-val");
  if (pgrBase) {
    let saved = parseInt(get("rc-pgr-baseline") || "20", 10);
    if (isNaN(saved)) saved = 20;
    saved = Math.max(5, Math.min(50, saved));
    pgrBase.value = saved;
    if (pgrBaseVal) pgrBaseVal.textContent = String(saved);
    pgrBase.addEventListener("input", () => {
      setLS("rc-pgr-baseline", pgrBase.value);
      if (pgrBaseVal) pgrBaseVal.textContent = pgrBase.value;
    });
  }

  // PRE-GAME LOBBY: party-type default. Remembered preference only
  // (rc-lobby-party-default), shared with the lobby Party toggle via the
  // same key - last-write-wins, survives reload. Per the operator's
  // choice this is NOT auto-pushed to LCU on lobby entry; it's just the
  // persisted preference. (The lobby Auto Accept checkbox in this same
  // card is agent-CONFIG-backed and wired in main.js, not here.) Its value
  // is set by _reflectSharedSelects above.
  const lpd = document.getElementById("set-lobby-party-default");
  if (lpd) {
    lpd.addEventListener("change", () => { setLS("rc-lobby-party-default", lpd.value); });
  }

  // DISPLAY: theme picker. web/js/lib/theme.js is the single source of truth
  // (whitelist + precedence + the sole writer of <html data-theme>). The
  // select reflects the SESSION theme, so a ?theme= override shows up here
  // without overwriting the stored preference; a change persists + applies
  // live (pure CSS-variable rebinding, no reload).
  const themeSel = document.getElementById("set-theme");
  if (themeSel) {
    themeSel.value = queryTheme() || readStoredTheme() || DEFAULT_THEME;
    themeSel.addEventListener("change", () => {
      const v = themeSel.value;
      saveTheme(v);
      applyTheme(v);
    });
  }

  // API SPEND GATES (dev): a master dev-mode toggle reveals the per-gate
  // Anthropic kill-switches. The gate rows themselves are server-driven
  // (GATE_META) so they stay in sync; each shows a per-match cost averaged
  // over the last N full matches. Persistent via rc-dev-mode + the gate
  // disabled-set lives server-side in coach_settings.json.
  const devCb = document.getElementById("set-dev-mode");
  const gatesList = document.getElementById("spend-gates-list");
  if (devCb) {
    devCb.checked = get("rc-dev-mode") === "1";
    document.body.dataset.devMode = devCb.checked ? "1" : "";
    if (gatesList) gatesList.hidden = !devCb.checked;
    devCb.addEventListener("change", () => {
      setLS("rc-dev-mode", devCb.checked ? "1" : "0");
      document.body.dataset.devMode = devCb.checked ? "1" : "";
      if (gatesList) gatesList.hidden = !devCb.checked;
      if (devCb.checked) renderSpendGates();
    });
    if (devCb.checked) renderSpendGates();
  }

  // COACHING ACTIONS (RC2 P3.5): the no-hotkey Force vision scan button.
  // POSTs the SAME force_vision command the legacy dashboard's btn-scan
  // used (-> dashboard/_writers.py force_vision_scan -> data/force_scan.json),
  // which is the keyboard-free equivalent of the Ctrl+Tab hotkey
  // (core/hotkeys.py). Token-header aware (mirrors screen_read /
  // loop-control). A client-side 3s cooldown matches CTRL_TAB_COOLDOWN so a
  // double-tap can't spam the marker; the button disables for the window.
  const fsBtn = document.getElementById("set-force-scan-btn");
  const fsStatus = document.getElementById("set-force-scan-status");
  if (fsBtn) {
    let fsLast = 0;
    fsBtn.addEventListener("click", () => {
      const now = Date.now();
      if (fsBtn.disabled || now - fsLast < 3000) return;   // CTRL_TAB_COOLDOWN
      fsLast = now;
      fsBtn.disabled = true;
      if (fsStatus) fsStatus.textContent = "scan requested...";
      fetch("/api/command", {
        method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json", ...(localStorage.getItem("rc_dash_token") ? {"X-RC-Token": localStorage.getItem("rc_dash_token")} : {}) },
        body: JSON.stringify({ command: "force_vision" }),
      })
        .then((r) => { releaseBody(r); if (fsStatus) fsStatus.textContent = (r && r.ok) ? "scan requested" : "request failed"; })
        .catch(() => { if (fsStatus) fsStatus.textContent = "request failed"; })
        .finally(() => { setTimeout(() => { fsBtn.disabled = false; }, 3000); });
    });
  }
}

// Re-entrant: fetch the gate registry + per-match cost and (re)build the
// rows. Called on each Settings view show + after every toggle so the cost
// stays synced. A checked box = gate ENABLED (Anthropic spend allowed);
// unchecking it persists the kill-switch server-side and applies live.
// RM-1204: the rebuild below is an innerHTML repaint, so it carries
// keyboard focus by the row's data-gate key (focus outside the list is
// never moved), and a response older than the newest request is dropped
// so two quick toggles cannot paint a stale state last.
// RM-1205: a hidden list (Dev mode off) is not fetched or filled; a failed
// refresh keeps the rows and says so (role=status hint, data-stale) instead of
// failing silently; a vanished focused gate hands focus to its neighbour row,
// or to the Dev mode toggle when no row is left; and a toggle bumps the
// sequence so a render already in flight cannot repaint over the click.
let _spendGatesSeq = 0;
function _spendGatesStale(host, seq) {
  if (seq !== _spendGatesSeq) return;
  host.dataset.stale = "1";
  let hint = host.querySelector(".spend-gates-stale");
  if (!hint) {
    hint = document.createElement("p");
    hint.className = "spend-gates-stale";
    hint.setAttribute("role", "status");
    host.appendChild(hint);
  }
  hint.textContent = host.querySelector("input[data-gate]")
    ? "Could not refresh from the server - the gate states shown may be out of date."
    : "Spend gates unavailable - could not reach the server.";
}
function renderSpendGates() {
  const host = document.getElementById("spend-gates-list");
  if (!host || host.hidden) return;
  const seq = ++_spendGatesSeq;
  fetch("/api/spend/gates", { cache: "no-store" })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((j) => {
      if (seq !== _spendGatesSeq) return;
      if (!j || !j.gates) { _spendGatesStale(host, seq); return; }
      const pm = j.per_match || {};
      const act = document.activeElement;
      const focusGate = (act && host.contains(act) && act.dataset)
        ? (act.dataset.gate || null) : null;
      const focusIdx = focusGate
        ? Array.from(host.querySelectorAll("input[data-gate]")).indexOf(act) : -1;
      host.innerHTML = "";
      delete host.dataset.stale;
      const mk = (tag, cls) => {
        const n = document.createElement(tag);
        if (cls) n.className = cls;
        return n;
      };
      for (const gate of Object.keys(j.gates)) {
        const g = j.gates[gate];
        const cost = pm[gate] || { usd: 0, tokens: 0, n: 0 };
        const row = mk("label", "settings-row spend-gate-row");
        const cbx = document.createElement("input");
        cbx.type = "checkbox";
        cbx.checked = !g.disabled;
        cbx.dataset.gate = gate;
        cbx.addEventListener("change", () => {
          // RM-1204: repaint from the server after a failed POST too, so
          // the box never keeps a state the server did not store.
          // RM-1205: drop any render already in flight (it predates the
          // click), so it cannot repaint the old state before the POST lands.
          _spendGatesSeq++;
          fetch("/api/coach/toggle", {
            method: "POST",
            headers: { "Content-Type": "application/json", "X-Requested-With": "rc-dashboard" },
            body: JSON.stringify({ mode: gate, disabled: !cbx.checked }),
          }).then(releaseBody).catch(() => {}).then(() => renderSpendGates());  // RM-2174
        });
        const txt = mk("span", "spend-gate-txt");
        const lab = mk("b"); lab.textContent = g.label || gate;
        const exp = mk("span", "dim"); exp.textContent = g.explain || "";
        txt.append(lab, document.createElement("br"), exp);
        const costEl = mk("span", "spend-gate-cost");
        if (cost.n) {
          const usd = mk("b"); usd.textContent = "$" + (cost.usd || 0).toFixed(4);
          const tok = mk("span", "dim");
          tok.textContent = (cost.tokens || 0).toLocaleString("en-US") + " tok/match";
          costEl.append(usd, document.createElement("br"), tok);
        } else {
          const nd = mk("span", "dim"); nd.textContent = "no data";
          costEl.append(nd);
        }
        row.append(cbx, txt, costEl);
        host.appendChild(row);
      }
      if (focusGate) {
        const boxes = Array.from(host.querySelectorAll("input[data-gate]"));
        const same = boxes.find((el) => el.dataset.gate === focusGate);
        const next = same
          || (boxes.length ? boxes[Math.min(Math.max(focusIdx, 0), boxes.length - 1)]
            : document.getElementById("set-dev-mode"));
        if (next) next.focus({ preventScroll: true });
      }
    })
    .catch(() => _spendGatesStale(host, seq));
}

// -- Replay scrubber (audit suggestion 2.3, 2026-04-28) ------------
// Loads recent matches from /api/replay/matches; clicking one fetches
// /api/replay/match/<id> and lets the user scrub through per-minute
// snapshots. Items, level, gold, CS reflect the slider position.
// RM-2102: pendingId is the newest pick's match id while its reply is in
// flight (_replayShowPending clears `match` for that time), else null.
const _REPLAY = { match: null, snapshotIdx: 0, itemsIndex: null, loadSeq: 0, listSeq: 0, pendingId: null };

// S144-U-948: the list and match GETs are aborted after this long (the
// guarded_fetch.js GUARDED_TIMEOUT_MS figure, as replay_events.js uses), so
// a request that never answers rejects into the failure paint the view
// already has instead of holding "loading..." for good.
// Guard: tests/snapshot_panels/test_replay_hung_fetch_s144u948.py.
const REPLAY_FETCH_TIMEOUT_MS = 15 * 1000;
function _replayGetJson(url) {
  const ctl = (typeof AbortController === "function")
            ? new AbortController() : null;
  const timer = ctl ? setTimeout(() => ctl.abort(), REPLAY_FETCH_TIMEOUT_MS) : null;
  return fetch(url, ctl ? { signal: ctl.signal } : undefined)
    .then(r => r.ok ? r.json() : releaseBody(r))
    .finally(() => { if (timer) clearTimeout(timer); });
}

// UI scale v2.1 page #3 audit ritual step 5 state-coverage mock fixture
// (2026-05-23). When body.dataset.uiMock === "1" the three fetch
// sites below short-circuit to /data/ui_mock/replay.json instead of
// the live /api/replay/* endpoints. Cached at module scope so the
// list + match-detail + events ribbon share one fetch per page load.
let _replayMockPromise = null;
function _replayMockLoad() {
  if (_replayMockPromise) return _replayMockPromise;
  // S144-U-210: a failed fixture load is not cached, so the next visit to
  // the view fetches again (a cached null read as a failure for good).
  const p = fetch("/data/ui_mock/replay.json", { cache: "no-store" })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .catch(() => null)
    .then((j) => {
      if (!j && _replayMockPromise === p) _replayMockPromise = null;
      return j;
    });
  _replayMockPromise = p;
  return p;
}
function _replayIsMock() {
  return document.body && document.body.dataset.uiMock === "1";
}
// S144-U-901: the Replay row's queue label is the one shared table's
// (lib/queue_names.js), the label champ select paints; this list used to
// keep its own map ("Ranked Solo", no 1020 / 1300 / 1400 / Mayhem-variant
// rows, so "queue 1020"). S144-U-918: a queue the table does not name reads
// the match's stored game mode ("URF" for a queue-740 game, "Custom ARAM"
// for a queue-0 one), never "queue 740" or a blank label.
const _replayQueueLabel = matchQueueLabel;
function _replayDurStr(s) {
  const m = Math.floor(s / 60), ss = s % 60;
  return `${m}:${String(ss).padStart(2,"0")}`;
}
function _replayDateStr(ts) {
  if (!ts) return "?";
  const d = new Date(ts);
  return d.toLocaleString("en-US", { month:"short", day:"numeric", hour:"2-digit", minute:"2-digit" });
}
// S144-U-655: the replay routes send participants.champion_name of the
// rewind store, the Match-V5 championName - an id-like token ("LeeSin",
// "Kaisa", "MissFortune", "MonkeyKing", "Renata"), not the name a person
// reads. The list row, the grid cell (text, alt, title), the revive caption
// and the canvas monogram paint champDisplayName of the index-resolved id
// ("Lee Sin", "Kai'Sa", "Miss Fortune", "Wukong", "Renata Glasc"), the
// replay_events.js chip rule (S144-U-623). A token the index does not hold
// yet (it loads async) paints as sent; each painted node keeps the token in
// data-champ-token and _replayRelabelChamps rewrites it in place when the
// index lands (same nodes, so focus and the scroll position stay put).
function _replayChampText(token) {
  const t = (typeof token === "string") ? token : "";
  const cid = _resolveChampId(t);
  return cid ? champDisplayName(cid) : t;
}
function _replayRelabelChamps() {
  for (const n of document.querySelectorAll(
      "#replay-match-list [data-champ-token],"
      + " #replay-grid-body [data-champ-token]")) {
    const txt = _replayChampText(n.dataset.champToken) || "?";
    if (n.tagName === "IMG") {
      if (n.alt !== txt) n.alt = txt;
      if (n.title !== txt) n.title = txt;
    } else if (n.textContent !== txt) {
      n.textContent = txt;
    }
  }
  // The canvas caches nothing by name; a redraw repaints the caption and
  // any monogram with the new text.
  _replayMapSchedule();
}
if (typeof document !== "undefined" && document.addEventListener) {
  document.addEventListener("rc:champs-ready", _replayRelabelChamps);
  document.addEventListener("rc:champ-aliases-ready", _replayRelabelChamps);
}
function _replayChampIconUrl(name) {
  if (!name) return "";
  // Use _resolveChampId so display names like "Kai'Sa" / "Wukong" / "Renata
  // Glasc" map to their on-disk DDragon ids ("Kaisa" / "MonkeyKing" /
  // "Renata"). The bare /[^A-Za-z]/ strip preserved capital letters
  // (Kai'Sa -> KaiSa) which never matched the lower-cased file (Kaisa.png).
  const cid = _resolveChampId(name) || String(name).replace(/[^A-Za-z]/g, "");
  return "/icons/champions/" + encodeURIComponent(cid) + ".png";
}
// RM-857: /icons/items/ serves name-slug files (data/icons/aram_items/), so a
// numeric id there 404'd and every replay item icon hid. Use the shared local
// DDragon builder instead ("" for an empty slot, so no request is made).
const _replayItemIconUrl = _itemIconUrl;
function _replayLoadItemsIndex() {
  if (_REPLAY.itemsIndex) return Promise.resolve(_REPLAY.itemsIndex);
  return fetch("/data/items_index.json")
    .then(r => r.ok ? r.json() : releaseBody(r))
    .then(j => { _REPLAY.itemsIndex = j; return j; })
    .catch(() => null);
}
function _replayViewRefresh() {
  // s220 PGR S5: auto-select the focused match when arriving from
  // PGR's "Review ->" button. The button stashes the match id to
  // sessionStorage.rc-replay-focus-match; we consume + clear it so
  // a later manual selection isn't overridden on the next view nav.
  let focusMatchId = null;
  try {
    focusMatchId = sessionStorage.getItem("rc-replay-focus-match") || null;
    if (focusMatchId) sessionStorage.removeItem("rc-replay-focus-match");
  } catch (_) {}
  // S144-U-210: a list fetch that fails (an HTTP error, a rejected fetch,
  // a body that is not JSON, a reply with no matches array) says the
  // matches did not load. It used to reach the empty branch as null and
  // read "no matches in rewind_history.db" (a 500 said the store was
  // empty), and a rejected fetch left "loading..." for good. Entering the
  // view fetches again. Only the newest list request paints: the view left
  // and re-entered before the first reply landed used to let an older
  // failed reply replace the newer list.
  // Guard: tests/snapshot_panels/test_replay_list_fetch_failure.py.
  const listSeq = ++_REPLAY.listSeq;
  const listFailed = () => {
    if (listSeq !== _REPLAY.listSeq) return;
    const ul = document.getElementById("replay-match-list");
    if (!ul) return;
    ul.innerHTML = "";
    const li = document.createElement("li");
    li.className = "home-empty";
    li.textContent = "matches did not load - reopen Replay to retry";
    ul.appendChild(li);
  };
  const matchesPromise = _replayIsMock()
    ? _replayMockLoad().then((m) => (m && Array.isArray(m.matches)) ? { matches: m.matches } : null)
    : _replayGetJson("/api/replay/matches?limit=30");
  // A rejected fetch reads as null here, so only a FETCH failure paints the
  // did-not-load line; a throw while painting rows is logged below, as
  // before, and never replaces rows already painted.
  matchesPromise
    .catch(e => { console.warn("replay matches:", e); return null; })
    .then(j => {
      if (listSeq !== _REPLAY.listSeq) return;
      if (!j || !Array.isArray(j.matches)) { listFailed(); return; }
      const ul = document.getElementById("replay-match-list");
      if (!ul) return;
      ul.innerHTML = "";
      const items = j.matches;
      if (!items.length) {
        ul.innerHTML = '<li class="home-empty">no matches in rewind_history.db</li>';
        return;
      }
      let focusRow = null;
      for (const m of items) {
        // RM-1066: the li stays a listitem (the list keeps its count for a
        // screen reader); the row control is a real button inside it.
        const li = document.createElement("li");
        li.className = "replay-match-item";
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "replay-match-row";
        if (m.tracked && m.tracked.win === true)  btn.classList.add("won");
        if (m.tracked && m.tracked.win === false) btn.classList.add("lost");
        btn.dataset.matchId = m.match_id;
        const champTok = (m.tracked && typeof m.tracked.champion_name === "string")
          ? m.tracked.champion_name : "";
        const verdict = m.tracked && m.tracked.win === true ? "W" :
                        m.tracked && m.tracked.win === false ? "L" : "-";
        const top = document.createElement("span");
        top.className = "replay-match-top";
        const span1 = document.createElement("span");
        span1.className = "replay-match-verdict " + (verdict === "W" ? "won" : verdict === "L" ? "lost" : "");
        span1.textContent = verdict;
        const span2 = document.createElement("span");
        span2.className = "replay-match-champ";
        // S144-U-655: the name a person reads; the token rides along so the
        // index landing can relabel this node in place.
        span2.dataset.champToken = champTok;
        span2.textContent = _replayChampText(champTok) || "?";
        const span3 = document.createElement("span");
        span3.className = "replay-match-queue";
        span3.textContent = _replayQueueLabel(m.queue_id, m.game_mode);
        top.append(span1, span2, span3);
        const bot = document.createElement("span");
        bot.className = "replay-match-bot";
        bot.textContent = `${_replayDateStr(m.game_creation_ts)} - ${_replayDurStr(m.duration_s)} - patch ${m.patch || "?"}`;
        btn.append(top, bot);
        li.append(btn);
        // RM-1018: picking a match gates the whole view, so the row is a
        // keyboard button too (Tab stop, Enter / Space load it like a click).
        // Enter / Space load on keydown and preventDefault, so the native
        // button activation never fires a second load.
        // RM-1062: Ctrl / Alt / Meta + key is left to the recording
        // player (modifier+Space plays from anywhere).
        // S144-U-182: a pick by click or key brings the loaded match into
        // view where the panes stack (_replayRevealMain).
        btn.addEventListener("click", () => _replayLoadMatch(m.match_id, btn, { reveal: true }));
        btn.addEventListener("keydown", (e) => {
          if (e.ctrlKey || e.altKey || e.metaKey) return;
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            _replayLoadMatch(m.match_id, btn, { reveal: true });
          }
        });
        ul.appendChild(li);
        if (focusMatchId && m.match_id === focusMatchId) focusRow = btn;
      }
      // RM-2102: the rebuilt rows carry no mark, so re-apply it from the
      // held state (the pick in flight, else the loaded match); no load.
      _replayMarkHeldRow();
      // s220 PGR S5: auto-load the focused match (from PGR Review ->).
      // Fires AFTER all rows are mounted so .active highlighting works.
      if (focusRow) {
        try { focusRow.scrollIntoView({ block: "nearest" }); } catch (_) {}
        _replayLoadMatch(focusMatchId, focusRow, { reveal: true });
      }
    })
    .catch(e => console.warn("replay matches:", e));
  _replayLoadItemsIndex();
}
// S144-U-182: at 720 px and under the panes stack (primitives.css), the
// match list above the main pane, and the view section scrolls both as one
// page. A pick loaded the match below the list and left the view where it
// was, so the loaded match was out of sight (measured: at 640x307, the 300%
// zoom of the 1920x920 baseline, the main pane began 53 px under the view's
// bottom). Once the match has loaded (the meta line can grow a line), scroll
// the least that shows the main pane's head: its top through the bottom of
// the scrubber. Where that head is taller than the view, its top leads, so
// the meta line shows. Side by side (main pane beside the list) and where
// the head already shows, nothing moves. Focus is not moved: the picked row
// keeps it, so Tab and Shift+Tab walk the list as before.
// Guard: tests/snapshot_panels/test_replay_pick_reveals_main.py.
function _replayRevealMain() {
  const sec = document.getElementById("view-replay");
  const list = sec && sec.querySelector(".replay-list-pane");
  const main = sec && sec.querySelector(".replay-main-pane");
  const slider = document.getElementById("replay-slider");
  if (!list || !main || !slider) return;
  const mr = main.getBoundingClientRect();
  if (!mr.height || mr.top < list.getBoundingClientRect().bottom - 1) return;
  const sr = sec.getBoundingClientRect();
  const top = Math.max(0, sr.top + sec.clientTop);
  const bottom = Math.min(window.innerHeight, sr.top + sec.clientTop + sec.clientHeight);
  const headBottom = slider.getBoundingClientRect().bottom;
  if (mr.top >= top - 1 && headBottom <= bottom + 1) return;
  try {
    if (headBottom - mr.top > bottom - top) {
      main.scrollIntoView({ block: "start", inline: "nearest" });
    } else {
      slider.scrollIntoView({ block: "nearest", inline: "nearest" });
      if (main.getBoundingClientRect().top < top - 1) {
        main.scrollIntoView({ block: "start", inline: "nearest" });
      }
    }
  } catch (_) {}
}
// RM-1062: aria-current names the loaded match for a screen reader. The one
// writer of the row mark: rowEl (or none) gets .active + aria-current,
// every other row in the document loses both.
function _replayMarkRow(rowEl) {
  document.querySelectorAll(".replay-match-row.active, .replay-match-row[aria-current]").forEach(r => {
    if (r === rowEl) return;
    r.classList.remove("active");
    r.removeAttribute("aria-current");
  });
  if (rowEl) { rowEl.classList.add("active"); rowEl.setAttribute("aria-current", "true"); }
}
// RM-2102: _replayViewRefresh rebuilds #replay-match-list on every entry to
// the view, and the rebuilt rows carried no mark, so after a re-entry no row
// named the match the view still held. The mark is applied from state: the
// newest pick still in flight (as the pick itself marks its row before the
// reply lands), else the loaded match (_REPLAY.match); neither (nothing
// picked, or the newest pick failed) marks no row. A pick a newer one
// superseded is never named: pendingId is the newest pick's id, and a late
// reply returns on the loadSeq guard before it can mark.
// Guard: tests/snapshot_panels/test_replay_reentry_keeps_loaded_mark.py.
function _replayMarkHeldRow() {
  const id = _REPLAY.pendingId || (_REPLAY.match && _REPLAY.match.match_id) || null;
  const ul = document.getElementById("replay-match-list");
  let row = null;
  if (id && ul) {
    for (const r of ul.querySelectorAll(".replay-match-row")) {
      if (r.dataset.matchId === id) { row = r; break; }
    }
  }
  _replayMarkRow(row);
  return row;
}
function _replayLoadMatch(matchId, rowEl, opts) {
  const reveal = !!(opts && opts.reveal);
  _replayMarkRow(rowEl);
  // S144-U-183: only the newest pick's reply is applied. Pick A on a slow
  // reply then pick B, and A's late reply used to repaint the meta line,
  // scrubber, map and grid as A under row B, and re-arm the recording lane
  // for A. Guard: tests/snapshot_panels/test_replay_stale_load.py.
  const seq = ++_REPLAY.loadSeq;
  _REPLAY.pendingId = matchId;
  const meta = document.getElementById("replay-meta");
  if (meta) meta.textContent = "loading " + matchId + "...";
  // s220 PGR S5: fire the Match-V5 timeline event ribbon fetch in
  // parallel with the per-frame snapshot fetch below. Both target
  // the same matchId so the ribbon + scrubber are coherent.
  try { loadReplayEvents(matchId); } catch (_) {}
  // S144-U-192: after the ribbon has measured the height it holds while
  // loading (the pending state tells it no match is in the scrubber).
  _replayShowPending();
  // RM-641: local recording lane (hidden unless an RM-637 sidecar names a
  // servable video). The team arrives with the match payload below.
  try { loadReviewPlayer(matchId, null); } catch (_) {}
  const matchPromise = _replayIsMock()
    ? _replayMockLoad().then((m) => {
        if (!m || !Array.isArray(m.matches)) return null;
        return m.matches.find((x) => x.match_id === matchId) || null;
      })
    : _replayGetJson("/api/replay/match/" + encodeURIComponent(matchId));
  // S144-U-184: a newest pick that does not load (a null reply: a 404 or a
  // ui_mock id the fixture lacks; or a rejected fetch) used to leave the
  // meta line on "loading <id>..." for good, with the previous match still
  // in the scrubber, clock, minimap and grid under the highlighted row. It
  // now says so and drops the previous match; picking the row again
  // retries. Guard: tests/snapshot_panels/test_replay_failed_load.py.
  const failed = () => {
    if (seq !== _REPLAY.loadSeq) return;
    _replaySetGridBusy(false);
    _REPLAY.match = null;
    _REPLAY.pendingId = null;
    _REPLAY.snapshotIdx = 0;
    const slider = document.getElementById("replay-slider");
    if (slider) {
      slider.max = "0"; slider.value = "0"; slider.disabled = true;
      // S144-U-730: no frame, no value text (never the last match's minute).
      slider.removeAttribute("aria-valuetext");
    }
    const m = document.getElementById("replay-meta");
    if (m) m.textContent = "could not load " + matchId + " - pick it again to retry";
    _replayShowNoFrames("match did not load");
    // S144-U-186: no ribbon rows for a match that did not load (the events
    // route can still answer for it; its rows had nothing to seek).
    try { clearReplayEventsFailed(); } catch (_) {}
    try { setReplayEventsScrubber(null, 0); } catch (_) {}
    if (reveal && (!rowEl || rowEl.classList.contains("active"))) _replayRevealMain();
  };
  matchPromise
    .then(d => {
      if (seq !== _REPLAY.loadSeq) return;
      if (!d) { failed(); return; }
      _replaySetGridBusy(false);
      _REPLAY.match = d;
      _REPLAY.pendingId = null;
      _REPLAY.snapshotIdx = 0;
      // RM-2102: the newest pick is the marked one when its reply lands
      // (the list may have been rebuilt while it was in flight).
      _replayMarkHeldRow();
      // S144-U-188: the ribbon enables its rows only for the match the
      // scrubber holds, and only when it has frames to seek.
      try { setReplayEventsScrubber(d.match_id, (d.snapshots || []).length); } catch (_) {}
      _replayMapAttach(d);
      const slider = document.getElementById("replay-slider");
      if (slider) {
        slider.max = String(Math.max(0, (d.snapshots || []).length - 1));
        slider.value = "0";
        slider.disabled = !((d.snapshots || []).length);
      }
      const m = document.getElementById("replay-meta");
      if (m) {
        const verdict = (d.participants || []).find(p =>
          p.champion_id === (d.tracked && d.tracked.champion_id));
        const v = verdict
          ? (verdict.team_won === true
              ? " (W)"
              : verdict.team_won === false
                ? " (L)"
                : "")
          : "";
        m.textContent = `${d.match_id} - ${_replayQueueLabel(d.queue_id, d.game_mode)} - ${_replayDurStr(d.duration_s)} - patch ${d.patch || "?"}${v}`;
      }
      {
        const me = (d.participants || []).find(p =>
          p.champion_id === (d.tracked && d.tracked.champion_id));
        try { loadReviewPlayer(matchId, me ? Number(me.team_id) : null); } catch (_) {}
      }
      // S144-U-184: a match stored with no timeline frames (the store holds
      // such rows, e.g. an ARAM Mayhem q2400 game) left the previous
      // match's clock and grid under this one's meta line.
      if ((d.snapshots || []).length) _replayRenderSnapshot(0);
      else _replayShowNoFrames("no timeline frames stored for this match");
      // S144-U-182: reveal only for the pick still showing (a later pick
      // that already loaded keeps its own place).
      if (reveal && (!rowEl || rowEl.classList.contains("active"))) _replayRevealMain();
    })
    .catch(e => {
      console.warn("replay match:", e);
      failed();
    });
}
// S144-U-192: the state of the scrubber, clock, minimap and grid while a
// pick is loading. A pick only rewrote the meta line, so until its match
// reply landed the previous match stayed under "loading <id>...": its
// scrubber still live (a drag moved its clock and grid), its clock, its
// drawn map and its grid rows. Now the scrubber is disabled at 0, the clock
// reads "-", the grid holds one "loading this match..." row and is
// aria-busy, and the ribbon is told no match is in the scrubber. A shown
// map figure stays shown at its own height with a blank canvas, so the map
// row and the grid under it do not collapse while the pick loads; the
// reply then shows or hides it as before.
// Guard: tests/snapshot_panels/test_replay_pending_pick_main_pane.py.
function _replayShowPending() {
  _REPLAY.match = null;
  _REPLAY.snapshotIdx = 0;
  const slider = document.getElementById("replay-slider");
  if (slider) {
    slider.max = "0"; slider.value = "0"; slider.disabled = true;
    // S144-U-730: no frame, no value text (never the last match's minute).
    slider.removeAttribute("aria-valuetext");
  }
  const clock = document.getElementById("replay-clock");
  if (clock) clock.textContent = "-";
  _REPLAY_MAP.model = null;
  const canvas = document.getElementById("replay-map-canvas");
  const ctx = canvas && canvas.getContext ? canvas.getContext("2d") : null;
  if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
  const mapClock = document.getElementById("replay-map-clock");
  if (mapClock) mapClock.textContent = "-";
  const flags = document.getElementById("replay-map-flags");
  if (flags) flags.textContent = "";
  _replayGridNote("loading this match...");
  _replaySetGridBusy(true);
  try { setReplayEventsScrubber(null, 0); } catch (_) {}
}
function _replaySetGridBusy(on) {
  const body = document.getElementById("replay-grid-body");
  const table = body && body.closest("table");
  if (!table) return;
  if (on) table.setAttribute("aria-busy", "true");
  else table.removeAttribute("aria-busy");
}
// S144-U-184: the frame-less state of the clock, minimap and grid, with one
// note row in the grid (the same home-empty row the page opens with).
function _replayShowNoFrames(note) {
  const clock = document.getElementById("replay-clock");
  if (clock) clock.textContent = "-";
  _REPLAY_MAP.model = null;
  const fig = document.getElementById("replay-map-figure");
  if (fig) fig.hidden = true;
  _replayGridNote(note);
}
// The one note row the grid shows in place of player rows (the same
// home-empty row the page opens with), spanning all 7 columns. The text
// sits in a .replay-grid-note box one visible pane wide, so it stays on
// screen where the table scrolls sideways (S144-U-185).
function _replayGridNote(note) {
  const tbody = document.getElementById("replay-grid-body");
  if (!tbody) return;
  tbody.innerHTML = "";
  const tr = document.createElement("tr");
  const td = document.createElement("td");
  td.colSpan = 7;
  td.className = "home-empty";
  const span = document.createElement("span");
  span.className = "replay-grid-note";
  span.textContent = note;
  td.appendChild(span);
  tr.appendChild(td);
  tbody.appendChild(tr);
}
// S144-U-782: the scoreboard's side for a participant row. The rewind store
// writes team_id 100 or 200 for every queue; anything else (an entry whose
// participant row is absent) is no known side, never a guessed Blue.
// Guard: tests/snapshot_panels/test_replay_grid_team_side_s144u782.py.
function _replayTeamSide(p) {
  const t = p && p.team_id;
  if (t === 100) return { rank: 0, letter: "B", name: "Blue", title: "Blue side" };
  if (t === 200) return { rank: 1, letter: "R", name: "Red", title: "Red side" };
  return { rank: 2, letter: "-", name: "Unknown", title: "Side unknown" };
}
// The cell shows the one letter (aria-hidden, hover title) and names the
// side with a visually hidden word, so the Team column reads "Blue" / "Red"
// to a screen reader instead of a bare "B" / "R".
function _replayPaintTeamCell(td, side) {
  const letter = document.createElement("span");
  letter.className = "replay-team-letter";
  letter.setAttribute("aria-hidden", "true");
  letter.title = side.title;
  letter.textContent = side.letter;
  const word = document.createElement("span");
  word.className = "replay-team-name";
  word.textContent = side.name;
  td.append(letter, word);
}
function _replayRenderSnapshot(idx, mapTms) {
  const d = _REPLAY.match;
  if (!d || !d.snapshots || !d.snapshots.length) return;
  const snap = d.snapshots[Math.max(0, Math.min(idx, d.snapshots.length - 1))];
  const clock = document.getElementById("replay-clock");
  if (clock) clock.textContent = `t = ${snap.minute.toFixed(1)}min`;
  // S144-U-730: the scrubber speaks the minute the clock shows, never the
  // bare frame index its value holds.
  const slider = document.getElementById("replay-slider");
  if (slider) slider.setAttribute("aria-valuetext", `${snap.minute.toFixed(1)} min`);
  // RM-612: the slider puts the map on the frame time; a timeline-event seek
  // passes the event's exact clock so the map shows that moment (with halos
  // for sample age) while the grid shows the nearest frame.
  _replayMapSetTime(mapTms != null ? mapTms : snap.timestamp_ms);
  const tbody = document.getElementById("replay-grid-body");
  if (!tbody) return;
  tbody.innerHTML = "";
  const partsByPid = new Map();
  for (const p of d.participants || []) partsByPid.set(p.participant_id, p);
  // Sort: team 100 first, then team 200, then any entry with no known side
  // (S144-U-782: it sorted first, as team 0); preserve participant_id order.
  const entries = (snap.entries || []).slice().sort((a, b) => {
    const ta = _replayTeamSide(partsByPid.get(a.participant_id)).rank;
    const tb = _replayTeamSide(partsByPid.get(b.participant_id)).rank;
    if (ta !== tb) return ta - tb;
    return a.participant_id - b.participant_id;
  });
  // S144-U-185: a frame with no entries (a match stored with frames but no
  // participant rows; the ui_mock ARAM row) left a bare header over an empty
  // body under a live clock. Guard: tests/snapshot_panels/test_replay_empty_frame.py.
  if (!entries.length) {
    _replayGridNote("no player rows stored for this frame");
    return;
  }
  for (const e of entries) {
    const p = partsByPid.get(e.participant_id) || {};
    const tr = document.createElement("tr");
    if (p.team_won === true) tr.classList.add("won");
    if (p.team_won === false) tr.classList.add("lost");
    // S144-U-655: the icon keys on the store token, the text a person reads
    // on its display name (alt and title too); a non-text token paints none.
    const champTok = (typeof p.champion_name === "string") ? p.champion_name : "";
    const teamTd = document.createElement("td");
    teamTd.className = "replay-col-team";
    _replayPaintTeamCell(teamTd, _replayTeamSide(p));
    tr.appendChild(teamTd);
    const cells = [
      ["replay-col-champ",  null, _replayChampIconUrl(champTok), champTok],
      ["replay-col-name",   p.summoner_name || ""],
      ["replay-col-num",    e.level != null ? String(e.level) : "-"],
      ["replay-col-num",    e.total_gold != null ? e.total_gold.toLocaleString("en-US") : "-"],
      ["replay-col-num",    e.cs != null ? String(e.cs) : "-"],
    ];
    for (const c of cells) {
      const td = document.createElement("td");
      td.className = c[0];
      if (c[2]) {
        const img = document.createElement("img");
        img.className = "replay-champ-icon";
        const champTxt = _replayChampText(c[3]);
        img.src = c[2]; img.alt = champTxt;
        img.title = champTxt;
        img.dataset.champToken = c[3];
        const sp = document.createElement("span");
        sp.dataset.champToken = c[3];
        sp.textContent = champTxt;
        td.append(img, sp);
      } else {
        td.textContent = c[1];
      }
      tr.appendChild(td);
    }
    const itemsCell = document.createElement("td");
    itemsCell.className = "replay-col-items";
    for (const itemId of (e.items || []).slice(0, 7)) {
      const src = _replayItemIconUrl(itemId);
      if (!src) continue;
      const img = document.createElement("img");
      img.className = "replay-item-icon";
      img.src = src;
      // RM-857 UI audit: now that the icons render, the accessible name is
      // the item name (was the bare numeric id), same text as the hover title.
      const lookup = _REPLAY.itemsIndex && _REPLAY.itemsIndex.byId;
      const label = (lookup && lookup[String(itemId)]) || ("item " + itemId);
      img.alt = label;
      img.title = label;
      img.onerror = () => { img.style.display = "none"; };
      itemsCell.appendChild(img);
    }
    tr.appendChild(itemsCell);
    tbody.appendChild(tr);
  }
}
// R30 page-6: seek the scrubber to a timeline event's timestamp. Maps the
// event clock (seconds) to the nearest per-frame snapshot by minute, moves
// the slider, and re-renders the grid at that frame - so a timeline click
// is real navigation (the "actionable event timeline", not a passive log).
// S144-U-187: matchId is the ribbon's match; a row whose match is not the
// one in the scrubber (its events landed before its match reply) does not
// seek. Guard: tests/snapshot_panels/test_replay_pending_pick_ribbon.py.
// S144-U-195: tMs is the event's own ms when its row carries one; the map
// goes to that moment (a kill's death window opens at its exact ms, so the
// whole second, up to 999 ms early, showed the victim alive). Without it
// the seek uses clockS * 1000 as before.
// Guard: tests/snapshot_panels/test_replay_kill_seek_exact_ms.py.
function _replaySeekToClock(clockS, matchId, tMs) {
  const d = _REPLAY.match;
  if (!d || !Array.isArray(d.snapshots) || !d.snapshots.length) return;
  if (matchId != null && d.match_id !== matchId) return;
  const exact = (tMs != null && Number.isFinite(Number(tMs)))
    ? Number(tMs) : (Number(clockS) || 0) * 1000;
  const targetMin = exact / 60000;
  let bestIdx = 0, bestDelta = Infinity;
  for (let i = 0; i < d.snapshots.length; i++) {
    const mn = Number(d.snapshots[i].minute) || 0;
    const delta = Math.abs(mn - targetMin);
    if (delta < bestDelta) { bestDelta = delta; bestIdx = i; }
  }
  _REPLAY.snapshotIdx = bestIdx;
  const slider = document.getElementById("replay-slider");
  if (slider && !slider.disabled) slider.value = String(bestIdx);
  _replayRenderSnapshot(bestIdx, exact);
}

// -- RM-612 (X-12, external reference I): past-match minimap -------------
// Canvas-only layer on the scrubber. All position / death-window / halo logic
// is in replay_minimap.js (node-tested); this section only draws. Redraws are
// coalesced to one animation frame and never touch DOM structure, so a
// focused slider or checkbox is never repainted.
const _REPLAY_MAP = {
  model: null, t: 0, allyTeam: 100,
  art: null, artKind: null, icons: new Map(), raf: 0,
};
// Resolve a CSS custom property for canvas use. Every name passed here is
// pinned to an existing definition by tests/test_replay_minimap_crosscheck.py
// (an undefined var would resolve to "" and fail silently).
function _replayMapToken(name) {
  try {
    return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  } catch (_) {
    return "";
  }
}
function _replayMapAttach(d) {
  const fig = document.getElementById("replay-map-figure");
  const model = buildModel(d);
  _REPLAY_MAP.model = model;
  if (!fig) return;
  // Event modes (ARAM Mayhem), Arena, Nexus Blitz (S144-U-915: by the
  // game's family and stored game mode) and matches with no stored
  // positions: no map.
  if (model.hidden) { fig.hidden = true; return; }
  fig.hidden = false;
  const tracked = (d.participants || []).find(p =>
    p.champion_id === (d.tracked && d.tracked.champion_id));
  _REPLAY_MAP.allyTeam = tracked ? tracked.team_id : 100;
  _replayMapLoadArt(model.kind);
}
function _replayMapLoadArt(kind) {
  if (_REPLAY_MAP.artKind === kind) return;
  _REPLAY_MAP.artKind = kind;
  _REPLAY_MAP.art = null;
  // Map art RC already uses: the local DDragon map image, then the tracked SVG.
  const urls = mapArtUrls(kind, ITEMS && ITEMS.version);
  const tryAt = (i) => {
    if (i >= urls.length) return;
    const img = new Image();
    img.onload = () => {
      if (_REPLAY_MAP.artKind !== kind) return;
      _REPLAY_MAP.art = img;
      _replayMapSchedule();
    };
    img.onerror = () => tryAt(i + 1);
    img.src = urls[i];
  };
  tryAt(0);
}
// Cached DDragon champion icon (same /icons/champions/ URL the grid uses).
// Returns null until loaded or on a miss, so the caller draws the monogram.
function _replayMapIcon(name) {
  let rec = _REPLAY_MAP.icons.get(name);
  if (!rec) {
    rec = { img: new Image(), ok: false };
    rec.img.onload = () => { rec.ok = true; _replayMapSchedule(); };
    rec.img.onerror = () => { rec.ok = false; };
    rec.img.src = _replayChampIconUrl(name);
    _REPLAY_MAP.icons.set(name, rec);
  }
  return rec.ok ? rec.img : null;
}
function _replayMapSetTime(tMs) {
  _REPLAY_MAP.t = Math.max(0, Number(tMs) || 0);
  // S144-U-195: the canvas names the moment it shows, in game ms (its
  // caption clock reads whole seconds only).
  const canvas = document.getElementById("replay-map-canvas");
  if (canvas) canvas.dataset.tMs = String(_REPLAY_MAP.t);
  _replayMapSchedule();
}
function _replayMapSchedule() {
  if (_REPLAY_MAP.raf) return;
  const run = () => { _REPLAY_MAP.raf = 0; _replayMapDraw(); };
  _REPLAY_MAP.raf = (typeof requestAnimationFrame === "function")
    ? requestAnimationFrame(run) : setTimeout(run, 16);
}
function _replayMapDraw() {
  const m = _REPLAY_MAP.model, d = _REPLAY.match;
  const canvas = document.getElementById("replay-map-canvas");
  if (!m || m.hidden || !d || !canvas) return;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  const W = canvas.width, H = canvas.height, t = _REPLAY_MAP.t;
  const fg = _replayMapToken("--text");
  const allyColor = _replayMapToken("--signal-info") || fg;
  const enemyColor = _replayMapToken("--signal-bad") || fg;
  const badgeBg = _replayMapToken("--surface");
  ctx.clearRect(0, 0, W, H);
  if (_REPLAY_MAP.art) {
    ctx.save();
    ctx.filter = "saturate(0.55) brightness(0.7)";   // same treatment as grid.css map backdrop
    ctx.drawImage(_REPLAY_MAP.art, 0, 0, W, H);
    ctx.restore();
  }
  const unitsToPx = W / (MAP_WORLD[m.kind] || MAP_WORLD.sr);
  const R = Math.round(W / 30);
  const alive = [], dead = [], revived = [];
  for (const p of d.participants || []) {
    const s = stateAt(m, p.participant_id, t);
    const color = p.team_id === _REPLAY_MAP.allyTeam ? allyColor : enemyColor;
    if (s.dead) {
      if (s.deathPos) dead.push({ s, color });
    } else if (s.visible) {
      alive.push({ p, s, color });
      if (s.revive) revived.push(_replayChampText(p.champion_name) || "?");
    }
  }
  // Death spots: a small cross where the victim fell; the badge itself is
  // hidden for the whole death window.
  for (const { s, color } of dead) {
    const [x, y] = worldToCanvas(s.deathPos, m.kind, W, H);
    const k = R * 0.5;
    ctx.save();
    ctx.globalAlpha = 0.7;
    ctx.strokeStyle = color;
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(x - k, y - k); ctx.lineTo(x + k, y + k);
    ctx.moveTo(x + k, y - k); ctx.lineTo(x - k, y + k);
    ctx.stroke();
    ctx.restore();
  }
  // Age halos under every badge: radius = how far the champion could be from
  // its last sample. Never interpolated, never carried across a death.
  for (const { s, color } of alive) {
    if (!(s.haloUnits > 0)) continue;
    const [x, y] = worldToCanvas(s.pos, m.kind, W, H);
    ctx.save();
    ctx.beginPath();
    ctx.arc(x, y, Math.max(R, s.haloUnits * unitsToPx), 0, Math.PI * 2);
    ctx.globalAlpha = 0.10;
    ctx.fillStyle = color;
    ctx.fill();
    ctx.globalAlpha = 0.45;
    ctx.setLineDash([6, 4]);
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = color;
    ctx.stroke();
    ctx.restore();
  }
  for (const { p, s, color } of alive) {
    const [x, y] = worldToCanvas(s.pos, m.kind, W, H);
    const icon = _replayMapIcon(p.champion_name);
    ctx.save();
    ctx.beginPath();
    ctx.arc(x, y, R, 0, Math.PI * 2);
    ctx.closePath();
    if (badgeBg) { ctx.fillStyle = badgeBg; ctx.fill(); }
    if (icon) {
      ctx.save();
      ctx.clip();
      ctx.drawImage(icon, x - R, y - R, 2 * R, 2 * R);
      ctx.restore();
    } else {
      // operator-exception: canvas monogram (NOT DOM text, no --fs-* token
      // possible). 17px on the 480px backing store renders ~10.6px at the
      // 300px CSS size - the same scale as map_state.js's 11px canvas glyphs -
      // and two letters fit inside the 32px-backing badge circle.
      ctx.fillStyle = fg;
      ctx.font = "bold 17px Lato, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(monogram(_replayChampText(p.champion_name)), x, y + 1);
    }
    ctx.lineWidth = 3;
    ctx.strokeStyle = color;
    if (s.revive) ctx.setLineDash([4, 3]);   // revive suspected: dashed ring
    ctx.stroke();
    ctx.restore();
  }
  const clockEl = document.getElementById("replay-map-clock");
  const clockTxt = "Map at " + _replayDurStr(Math.floor(t / 1000));
  if (clockEl && clockEl.textContent !== clockTxt) clockEl.textContent = clockTxt;
  const flagsEl = document.getElementById("replay-map-flags");
  const flagsTxt = revived.length
    ? "Revive suspected (a sample contradicts the death timer): " + revived.join(", ")
    : "";
  if (flagsEl && flagsEl.textContent !== flagsTxt) flagsEl.textContent = flagsTxt;
}
function _replayViewWireOnce() {
  if (window.__replayWired) return;
  window.__replayWired = true;
  const slider = document.getElementById("replay-slider");
  if (slider) {
    slider.addEventListener("input", () => {
      _REPLAY.snapshotIdx = parseInt(slider.value, 10) || 0;
      _replayRenderSnapshot(_REPLAY.snapshotIdx);
    });
  }
  // s220 PGR S5: wire the event-ribbon filter checkboxes once.
  try { wireReplayEventsOnce(); } catch (_) {}
  // R30 page-6: let a timeline-row click drive the scrubber above.
  try { setReplaySeekHandler(_replaySeekToClock); } catch (_) {}
  _replayGridWatchFit();
}
// S144-U-890: the scoreboard head is sticky to its nearest scroll container.
// The wrap scrolls only sideways (RM-1777; it grows with its rows, S144-U-879),
// so while it is a scroll container the head scrolled away with the pane on a
// 16-player Arena game. Mark whether the table is wider than the wrap; where
// it fits, primitives.css clips the wrap instead (not a scroll container), so
// the head sticks to the pane. Both boxes are watched: a window resize moves
// the wrap, new rows or names move the table.
// Guard: tests/snapshot_panels/test_replay_grid_sticky_head_s144u890.py.
function _replayGridSyncFit(wrap, table) {
  const wide = table.getBoundingClientRect().width > wrap.clientWidth + 0.5;
  const mark = wide ? "true" : "false";
  if (wrap.dataset.xscroll !== mark) wrap.dataset.xscroll = mark;
  _replayGridSyncHead(wrap, table);
}
// S144-U-893: where the table is wider than the wrap (923x1280, 640 and
// under) the wrap stays a scroll container for the sideways scroll, so the
// sticky head can only stick inside it, and it never scrolls on y: on a
// 16-player game the head scrolled away with the page. A sticky box cannot
// follow a y scroller past an x scroller, so here the head is moved down by
// hand: --replay-head-shift is how far the table's top has gone above the
// visible top edge (the highest clipping ancestor's padding edge, or the
// window top), held inside the table so the head never runs past its last
// row nor grows the wrap's scroll area. primitives.css turns it into a
// translateY on the head cells only while data-xscroll is "true"; elsewhere
// the property is removed and the CSS sticky head of S144-U-890 holds.
// Guard: tests/snapshot_panels/test_replay_grid_xscroll_head_s144u893.py.
function _replayGridSyncHead(wrap, table) {
  const head = table.tHead;
  if (wrap.dataset.xscroll !== "true" || !head || !wrap.getClientRects().length) {
    if (wrap.style.getPropertyValue("--replay-head-shift")) {
      wrap.style.removeProperty("--replay-head-shift");
    }
    return;
  }
  let edge = 0;
  for (let el = wrap.parentElement; el && el !== document.documentElement; el = el.parentElement) {
    if (getComputedStyle(el).overflowY === "visible") continue;
    edge = Math.max(edge, el.getBoundingClientRect().top + el.clientTop);
  }
  const tb = table.getBoundingClientRect();
  const room = Math.max(0, tb.height - head.offsetHeight);
  const shift = Math.round(Math.min(room, Math.max(0, edge - tb.top)));
  const value = shift + "px";
  if (wrap.style.getPropertyValue("--replay-head-shift") !== value) {
    wrap.style.setProperty("--replay-head-shift", value);
  }
}
function _replayGridWatchFit() {
  const wrap = document.querySelector(".replay-grid-wrap");
  const table = wrap && wrap.querySelector("table");
  if (!table) return;
  _replayGridSyncFit(wrap, table);
  // S144-U-893: any scroll (the pane, or below 720 px the view section; a
  // scroll event does not bubble, so it is caught on the way down) moves the
  // table under the visible top edge. One read per frame.
  let queued = false;
  document.addEventListener("scroll", () => {
    if (queued || wrap.dataset.xscroll !== "true") return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      _replayGridSyncHead(wrap, table);
    });
  }, { capture: true, passive: true });
  if (typeof ResizeObserver !== "function") return;
  const ro = new ResizeObserver(() => _replayGridSyncFit(wrap, table));
  ro.observe(wrap);
  ro.observe(table);
}

export {
  _settingsRefresh, renderSpendGates,
  _replayViewWireOnce, _replayViewRefresh, _replayLoadMatch,
};

// --- test hooks (web/js/panels/dev_replay_item_icon.test.mjs) ---------
export const __test = { _replayItemIconUrl };
