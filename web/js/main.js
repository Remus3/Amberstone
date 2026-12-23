// Amberstone - Phase 3 dashboard. ES module - no outer IIFE.
// Subscribes to the supervisor's /push WebSocket relay (which in turn
// receives file-watcher pushes from agents/agent2_backend/file_ingest.py
// while the live-client forwarder is still deferred).
//
// Envelope shapes handled:
//   {type: "heartbeat", t: <epoch>}
//   {type: "health",    source: "health",              payload: <health.json>}
//   {type: "state",     source: "<name>.json", mode: "<tag>", payload: {...}}
//
// Staleness policy per spec S5:
//   Right Now / Next: refresh 1-2s -> stale at ~4s -> severe at ~12s.
//   Next             ~8s refresh                  -> ~16s / ~48s.
//   Item Build:      event-driven                 -> 90s / 5min.

import { _to12, el, safe, logLine, _opGlyph, htmlToText, renderTooltipHtml, releaseBody, releaseUnlessOk, wholeWordsHtml } from './lib/helpers.js';
import { state, CADENCE, VIEW_IDS, VIEW_LABELS, _VIEW, VIEW_NAV_EVENT } from './lib/state.js';
import { ITEMS, CHAMPS, DDRAGON_FALLBACK_VERSION, _resolveItemId, _resolveChampId, _resolveSpell, champDisplayName } from './lib/items_index.js';
import { makeStreamGate, rawPushSuperseded } from './lib/idempotent_render.js';
import { applyTheme, resolveBootTheme } from './lib/theme.js';
import {
  armScrollAway, dismissStrandedLayers, layerOpened, modalClosing,
  modalLayerRendered, modalOpened, registerEscapeLayer,
} from './lib/escape_layers.js';
import { isSpaceActivated, isTypingTarget } from './panels/review_player_model.js';

// -- Panel modules ---------------------------------------------------------
import { RN, renderRightNow, renderDigest, renderGameSense, renderStats } from './panels/right_now.js';
import { renderCoachChoices } from './panels/coach_choices.js';
import { renderCallouts, renderLead } from './panels/callouts.js';
import { startPersonalContextPolling } from './panels/personal_context.js';
// S144-U-265: the never-rendered NEXT panel module is retired.
import { IB, renderItemBuild } from './panels/item_build.js';
import { renderMinimap, _fmtMMSS } from './panels/map_state.js';
// RM-1211: the self-spell cooldown key is called below but was never exported
// or imported - each call threw a ReferenceError. (Its sibling, the tab-return
// ZOI redraw, left with the retired minimap canvases, S144-U-258.)
// Guard: tests/test_web_js_unimported_calls_s144q43.py.
import { _spellKey } from './panels/map_state.js';
import { renderAugmentReco } from './panels/augment_reco.js';
import { healthDotView } from './lib/health_dot_text.js';
import { wrapTooltipText } from './lib/tooltip_wrap.js';
import { handleChampSelect, renderChampSelectView, csMockFixtureUrl } from './panels/champ_select.js';
import { csAdaptationRequest } from './lib/cs_adaptation.js';
import { renderTeamContext } from './panels/team_context.js';
import { renderScreenRead } from './panels/screen_read.js';
import { renderActiveMatch, activeMatchEnabled, amMockFixtureUrl, amHeldGameClockSeconds, amForgetHeldGameClock } from './panels/active_match.js';
import { wirePillSpeech } from './lib/header_pill_say.js';
import { renderAramBalance } from './panels/aram_balance.js';
// HZ-D1 Phase 4: overlay-only DS fight-model pane. Piggybacks every
// active-match dispatch below; self-gates on body[data-shell="overlay"]
// so it is a cheap no-op on the 1920 dashboard.
import { renderOverlayDsControls } from './panels/overlay_ds_controls.js';
// QA1: overlay-only trinket/control-ward READY glyph cue. Self-gates on
// body[data-shell="overlay"]; a cheap no-op on the 1920 dashboard.
import { renderStatsPanel } from './panels/stats_panel.js';
import { isDistribution } from './lib/distribution.js';
import { renderMinimapRect } from './panels/minimap_rect.js';
// ZOI w-mmrect fill (item 567 slice 3): the influence shading INSIDE the box.
import { renderMinimapZoi } from './panels/minimap_zoi.js';
// QA4: overlay-only objective respawn-timer chips (dragon/baron/herald).
import { renderObjectiveChips } from './panels/objective_chips.js';
// OQ16 (OQ3 variant A): overlay-only peripheral objective gauge cluster
// (DRAKE/BARON/ELDER/SUMMS ring dials). Self-gates on the overlay shell +
// SR mode; a cheap no-op on the 1920 dashboard.
import { renderObjectiveGauges } from './panels/objective_gauges.js';
import { renderNextBuy } from './panels/next_buy.js';
import { wireLastMatchOnce, syncTftReview, fetchAndRenderLastMatch as _fetchLastMatchNow } from './panels/last_match.js';
// RM-2253: the game-end edge in _viewAutoDerive asks for the review and the
// same pass then switches to last-match, whose applyView asks again: two
// /api/last-match requests for one game end. Calls made in one synchronous
// pass are one request; a later call (the 10 s retry, a view switch on
// another tick) always sends its own. Guard:
// tests/snapshot_panels/test_league_review_survives_stream_down_rm2253.py.
let _lastMatchAskedThisPass = false;
function fetchAndRenderLastMatch() {
  if (_lastMatchAskedThisPass) return;
  _lastMatchAskedThisPass = true;
  queueMicrotask(() => { _lastMatchAskedThisPass = false; });
  _fetchLastMatchNow();
}
import { refreshBranchReview } from './panels/branch_review.js';
// HIST2: detached historical PGR (archive view for a clicked History /
// Session match row). Separate DOM + state from last_match.js - never
// clobbers the live PGR.
import { wireHistoricalPgrOnce, renderHistoricalPgr } from './panels/historical_pgr.js';
// RM-2239: History's TFT tab and Home's strip of the last TFT placements.
import { showTftHistory, tftHistoryOpen, refreshTftHistory, refreshTftStrip } from './panels/tft_history.js';
import { createLobbyDuoSynergy, lobbyDuoSynergyHtml } from './panels/lobby_duo_synergy.js';
// S144-U-268: loaded for its module-scope /api/decisions poll; main.js calls
// none of its exports (guard: tests/test_web_js_unused_named_imports_s144u268.py).
import './panels/coach_decisions.js';
import { _settingsRefresh, renderSpendGates, _replayViewWireOnce, _replayViewRefresh } from './panels/dev.js';
import { renderBuildInsights } from './panels/build_insights.js';
// S144-U-896: the folded-mode words (S144-U-895), for the match-row names.
import { foldedModeWord, lcuQueueId } from './lib/mode_words.js';
import { queueName } from './lib/queue_names.js';
// HZ-D1: overlay-shell change-pulse hook (inert unless ?overlay=1).
import { initOverlayPulse } from './overlay_pulse.js';
// Task 6 (spec 7.1): Home player-snapshot adapter over the Task-5
// presentational card.
import { renderPlayerSnapshot } from './panels/player_snapshot.js';
// Haiku-to-ZERO 2026-07-23: Session-view corpus retrospectives - the
// "Should I Queue" readiness card + the per-champion playstyle fingerprint.
// Both self-fetch their thin routes over the operator's OWN rewind corpus
// (no Riot/Claude dependency) and self-show on render.
import { renderSessionHygiene } from './panels/session_hygiene.js';
import { renderPlaystyleLabels } from './panels/playstyle_labels.js';
import { renderPatchImpact } from './panels/patch_impact.js';
// Task 8 (spec 7.1): View Profile -> GPI radar mount. showPlayerGpi is the
// self-fetch + render entry point (`showPlayerGpi` in player_gpi.js) - first production
// mount of that panel.
import { showPlayerGpi } from './panels/player_gpi.js';
// RC2 4.2: overlay auto-hide (idle recede). Inert unless ?overlay=1.
import { initOverlayIdle } from './lib/overlay_idle.js';
import { initOverlayLayout } from './lib/overlay_layout.js';
// S144-U-932: the stored global overlay opacity is painted at the shell stamp.
import { applyOverlayPageOpacity } from './lib/overlay_settings.js';
// S134 N9: the TFT overlay panels (vitals / board / lobby HP). Self-gates on the
// overlay shell and on /api/state.mode_key == "tft"; fed the full state below.
import { renderTftOverlay } from './lib/overlay_tft.js';
import { noteLiveFeed, liveFeedBlock, liveMatchPhase, holdTftRound } from './lib/live_directive_gate.js';
// RM-2238: a TFT match the Riot Client launched has no League gameflow phase.
import { newTftViewMemo, tftMatchUnnamed, tftViewLcu } from './lib/tft_view_phase.js';
import { syncTftLobby } from './panels/tft_lobby.js';  // RM-2242
// s182 S4: the in-game Comp Book card, in the reserved TFT planner slot above.
import { registerTftCompsPanel } from './lib/overlay_tft_comps.js';
// RC2 E1: per-panel visibility gate (separate in-game / out-of-game toggles).
import { initPanelVisibility, applyPanelVisibility } from './panels/panel_visibility.js';
// S144-U-645: the ADAPTATION panel and streak-row fetches share the guarded GET.
import { createGuardedFetch } from './lib/guarded_fetch.js';

  // Overlay shell flag (HZ-D1, docs/ELECTRON_OVERLAY.md sec 6+7).
  // Stamped FIRST - before the view router boots and before any state
  // envelope renders - so web/css/overlay.css owns the layout from the
  // first painted frame. The Electron overlay window is transparent
  // over the live game; a 1920-grid flash inside it would read as a
  // glitch, so the stamp cannot wait for the boot IIFE at the bottom
  // of this module.
  if (/[?&]overlay=1/.test(location.search)) {
    document.body.dataset.shell = "overlay";
    // Item-378 tail: panel-set subset rendering. rc-shell's Alt+Shift+C
    // cycle reloads the overlay window at ?overlay=1&panelset=NAME
    // (overlay_state.js PANEL_SETS contract: coach / build / threat).
    // Only a canonical name stamps; absent/unknown keeps the S1 full
    // compact subset, so the plain overlay URL is backward compatible.
    const psm = location.search.match(/[?&]panelset=(coach|build|threat)(?:&|$)/);
    if (psm) {
      document.body.dataset.panelset = psm[1];
    }
    // RC2 4.1: DPI + resolution-aware content zoom. The Electron shell sizes the
    // overlay WINDOW by the work-area scale (rc-shell resolveOverlayMetrics) and
    // passes the same scale here as ovscale so the dock CONTENT zooms to fill it
    // (overlay.css --rc-overlay-scale). Clamp to the shell's [0.8,1.6] band and
    // ignore garbage; absent/1 -> the CSS default 1 (a true baseline no-op).
    const ovm = location.search.match(/[?&]ovscale=([0-9.]+)/);
    if (ovm) {
      const s = parseFloat(ovm[1]);
      if (Number.isFinite(s) && s >= 0.8 && s <= 1.6) {
        document.body.style.setProperty("--rc-overlay-scale", String(s));
      }
    }
    // S144-U-932: paint the stored global opacity from the first frame, the
    // value the #ovset-opacity slider shows. Before this only a slider write set
    // the var, so a reloaded plain-browser overlay painted at 1 under a slider
    // reading less. No-op inside the rc-shell (its window opacity is the authority).
    applyOverlayPageOpacity();
  }

  // DS2 theme swap. Precedence (web/js/lib/theme.js resolveBootTheme):
  //   ?theme=<whitelisted>  wins, session only - it never writes localStorage
  //   else localStorage "rc-theme" (whitelisted; garbage is rejected)
  //   else the operator default "arcane" (2026-07-23; was "terminal").
  // A stamped data-theme selects the matching :root[data-theme="..."] block in
  // web/css/themes.css; "hextech" leaves NO attribute so base.css :root (the
  // gold Hextech palette) owns it. The inline <head> guard in index.html has
  // already applied the same value pre-paint; this is a harmless re-apply.
  // The Settings DISPLAY picker (#set-theme, panels/dev.js) is the live writer.
  applyTheme(resolveBootTheme());

  const WS_HOST = location.hostname || "legion-pc.local";
  const WS_PORT = 8891;
  // WS host selection (mixed-content + TLS aware). The :8891 push server is
  // PLAIN ws (no TLS) and is co-located with RC on this machine (1-PC, ADR-011).
  // From an HTTPS page a plain ws:// to a NON-localhost host is blocked as mixed
  // content - which threw a SecurityError synchronously at boot (new WebSocket)
  // and aborted the rest of init, leaving the in-game overlay (origin
  // https://rc-host:8888) stuck on its placeholders while a 127.0.0.1 browser
  // worked. ws://127.0.0.1 is EXEMPT from the block (trustworthy origin) AND
  // reaches the local :8891 - so on an HTTPS non-localhost page route the WS to
  // 127.0.0.1 instead of wss:// (which would need TLS on :8891 and otherwise
  // spams ssl_client handshake failures). http dev pages keep their own host.
  let wsHost = WS_HOST;
  if (location.protocol === "https:" && WS_HOST !== "127.0.0.1" && WS_HOST !== "localhost") {
    wsHost = "127.0.0.1";
  }
  const WS_URL = `ws://${wsHost}:${WS_PORT}/push`;

  // HTML-escape any untrusted string before interpolating into innerHTML
  // (LCU/match player names, user-typed tags, advisory/coach text). Escapes
  // the 5 markup-significant chars so a name like '"><img onerror=...>' can
  // no longer break out of text content or an attribute value. Output is
  // unchanged for benign content - the browser renders the entities back to
  // the original glyphs (e.g. Bel'Veth's apostrophe). No escapeHtml lived in
  // lib/helpers.js, so this is the local copy (DEEP-AUDIT cycle13 JS-A).
  function escapeHtml(s) {
    if (s == null) return "";
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  // S144-U-461: a stored champion name, game mode or grade is TEXT
  // (match_history.db columns; core/post_game_rubric.py `_grade_bucket`
  // grades S / A / B / C / D / F, "S+" reads S). `_textOf` keeps honest text
  // (trimmed) and reads anything else - a number, true, a list, an object -
  // as "", so 5 never paints "5" and ["Jinx"] never resolves to Jinx.
  // `_gradeKey` is the one grade key for the Session / History rows, the
  // History grade filter and the Home RECENT / THIS WEEK badges: the
  // upper-cased first letter of honest text when it is a grade, else "-".
  function _textOf(v) {
    return typeof v === "string" ? v.trim() : "";
  }
  // S144-U-467: the one played-time label for the Session strip and the
  // History session rows - "2h 3m" from an hour up, "28m" below one.
  function _playedLabel(sec) {
    const hh = Math.floor(sec / 3600), mm = Math.floor((sec % 3600) / 60);
    return hh > 0 ? `${hh}h ${mm}m` : `${mm}m`;
  }
  // S144-U-467: a History session row's played time. `_build_history` sends
  // duration_label as whole minutes ("123m"); the row reads time_played_s
  // (an honest whole number of seconds) the way the Session strip does, so
  // the two views name the same session the same way, and falls back to
  // the label text only when the seconds are missing or junk.
  function _historySessionPlayed(s) {
    const sec = s ? s.time_played_s : null;
    if (Number.isInteger(sec) && sec >= 0) return _playedLabel(sec);
    return _textOf(s ? s.duration_label : "");
  }
  function _gradeKey(g) {
    const c = _textOf(g).charAt(0).toUpperCase();
    return (c && "SABCDF".indexOf(c) >= 0) ? c : "-";
  }

  // -- LCU helper (s171 restore) --------------------------------------
  // ``lcuCmd`` / ``lcuPollResult`` were referenced 22 times in main.js
  // (Find Match / Cancel / Change Lobby Mode / queue switcher / etc.)
  // but never declared in this module - the function existed only in
  // champ_select.js's module scope where main.js's callsites can't
  // reach it. Result: every operator click on a lobby button threw
  // ReferenceError silently. Restored here as plain module-local
  // helpers so the existing call sites work without import churn.
  function lcuCmd(cmdObj) {
    return fetch("/api/lcu-cmd", {
      method: "POST", cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(cmdObj),
    }).then((r) => (r && r.ok ? r.json() : releaseBody(r))).catch(() => null);
  }
  function lcuPollResult(id, onResult) {
    if (!id) { onResult && onResult({ ok: false, err: "no_queue_id" }); return; }
    let tries = 0;
    const tick = () => {
      tries += 1;
      fetch("/api/lcu-cmd-result?id=" + id, { cache: "no-store" })
        .then((r) => r.json().then((j) => ({ status: r.status, body: j })))
        .then(({ status, body }) => {
          if (status === 200 && body && body.result) {
            onResult && onResult(body.result);
          } else if (tries < 6) {
            setTimeout(tick, 500);
          } else {
            onResult && onResult({ ok: false, err: "timeout" });
          }
        })
        .catch(() => {
          if (tries < 6) setTimeout(tick, 500);
          else onResult && onResult({ ok: false, err: "fetch_failed" });
        });
    };
    setTimeout(tick, 300);
  }
  // ``_lvQueueChangeError`` is the surface used when change_queue_type
  // returns ok:false. Writes into the #lv-queue-sub line if present and
  // drops a console.warn so the failure is at least diagnosable. (The
  // legacy #lobby-overlay _setLobbyStatus fallback was removed in E11.)
  function _lvQueueChangeError(err) {
    const msg = "Queue change failed: " + (err || "unknown");
    const sub = document.getElementById("lv-queue-sub");
    if (sub) sub.textContent = msg;
    console.warn("[lobby]", msg);
  }

  // -- DOM refs --------------------------------------------------------
  // el() imported from lib/helpers.js; _to12 likewise.
  const statusPill = el("status-pill");
  const modePill = el("mode-pill");
  // S144-U-759: the clock paints into #game-time-val; #game-time also holds
  // the visually hidden spoken line ("Game clock 18:06") that
  // wirePillSpeech keeps in step with every row-1 pill value.
  const gameTime = el("game-time-val");
  const kdaEl = el("kda");
  const hbEl = el("heartbeat");
  wirePillSpeech(document);
  const frameCountEl = el("frame-count");
  el("ws-url").textContent = WS_URL;
  // RM-1432: the footer connection label ellipsizes in a narrow window
  // (input_activity.css .footer-conn); its title keeps the whole text.
  el("ws-url").parentElement.title = "RC | " + WS_URL;

  const AD = {
    root: el("adaptation"),
    status: el("adapt-status"),
    champ: el("adapt-champ"),
    baseline: el("adapt-baseline"),
    recent: el("adapt-recent"),
    kda: el("adapt-kda"),
    counters: el("adapt-counters"),
    items: el("adapt-items"),
    streaksHot: el("streaks-hot"),
    streaksCold: el("streaks-cold"),
    flagVal: el("adapt-flag-val"),
  };
  const LAT = { footer: el("input-latency-footer") };
  const ANLZ = { footer: el("analyze-footer"), btn: el("analyze-now") };
  const ACT = {
    line: el("activity-line"),
    count: el("activity-count"),
  };

  // -- Activity ticker (queue events) ----------------------------------
  // Pulls /api/activity every 10s + after each /api/input response, so
  // the autonomous framework's work stays visible to the operator.
  // S144-U-651: the ask below is bounded and latched. It used to be a bare
  // fetch whose failure was swallowed, so a hung ask stayed pending for
  // good while every 10 s tick started another behind it, a failed or hung
  // ask left the last good rows and count on screen as if current, and an
  // `events` value that is not a list painted junk rows. Now the ask (and
  // its body read) is aborted after ACTIVITY_POLL_TIMEOUT_MS, one ask is
  // out at a time (a call while one is out is skipped; the next tick
  // catches up), and a failed, hung or malformed answer paints
  // paintActivityUnavailable until the next answer repaints the ticker.
  // Its own constant, not STATE_POLL_TIMEOUT_MS: that one is declared far
  // below and the first call here runs before it is initialised.
  const ACTIVITY_POLL_TIMEOUT_MS = 8000;
  let askingActivity = false;
  function paintActivityUnavailable() {
    if (ACT.line) {
      ACT.line.textContent = "(activity unavailable - retrying)";
    }
    if (ACT.count) ACT.count.textContent = "?";
  }
  async function refreshActivity() {
    if (askingActivity) return;
    askingActivity = true;
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), ACTIVITY_POLL_TIMEOUT_MS)
                      : null;
    try {
      const resp = await fetch("/api/activity?limit=6",
                               ctl ? { signal: ctl.signal } : undefined)
        .then(releaseUnlessOk);  // RM-2174
      if (!resp.ok) { paintActivityUnavailable(); return; }
      const data = await resp.json();
      const events = (data && typeof data === "object")
                   ? (data.events == null ? [] : data.events) : null;
      if (!Array.isArray(events)) { paintActivityUnavailable(); return; }
      if (ACT.line) {
        ACT.line.innerHTML = "";
        const top = events.slice(0, 3);
        if (!top.length) {
          ACT.line.textContent = "(no events yet)";
        } else {
          for (const e of top) {
            const span = document.createElement("span");
            span.className = `activity-event event-${e.event || "?"}`;
            const ts = _to12((e.ts || "").slice(11, 19));   // 12hr AM/PM
            const op = (e.op || "").slice(0, 34);
            // Op-type glyph prefix for fast pattern-match of recent events.
            const glyph = _opGlyph(e.op);
            // AUDIT 2026-04-28 (P-audit4-m04): build the row with
            // createElement + textContent so a future event payload that
            // overrides ts/op/event with HTML can't inject markup. The
            // dashboard runs in an unsandboxed kiosk-mode Edge - any XSS
            // here can same-origin call /api/* on the supervisor.
            const g = document.createElement("span"); g.className = "ev-glyph"; g.textContent = glyph;
            const t = document.createElement("span"); t.className = "ev-ts";    t.textContent = ts;
            const o = document.createElement("span"); o.className = "ev-op";    o.textContent = op;
            const k = document.createElement("span"); k.className = "ev-kind";  k.textContent = e.event || "";
            span.append(g, t, o, k);
            span.title = `agent${e.owner_agent || "?"} \u00b7 ${e.task_id} \u00b7 click for detail`;
            span.dataset.taskId = e.task_id || "";
            // Round 41: expose op as data attr so CSS can pink-tag advisories.
            span.dataset.op = e.op || "";
            if (e.op && e.op.includes("advisory")) {
              span.classList.add("op-advisory");
            }
            if (e.task_id) {
              span.addEventListener("click", () => openTaskModal(e.task_id));
            }
            ACT.line.appendChild(span);
          }
        }
      }
      if (ACT.count) {
        const snap = data.snapshot || {};
        const total = snap.total || 0;
        const done = (snap.by_status && snap.by_status.completed) || 0;
        ACT.count.textContent = `${done}/${total}`;
      }
    } catch (_e) {
      /* failed, timed out or malformed; next tick will retry */
      paintActivityUnavailable();
    } finally {
      if (timer !== null) clearTimeout(timer);
      askingActivity = false;
    }
  }
  // _opGlyph imported from lib/helpers.js
  refreshActivity();
  setInterval(refreshActivity, 10000);

  // -- Task detail modal ----------------------------------------------
  const TMODAL = {
    root: el("task-modal"),
    closeBtn: el("task-modal-close"),
    id: el("tm-id"),
    op: el("tm-op"),
    owner: el("tm-owner"),
    status: el("tm-status"),
    priority: el("tm-priority"),
    ts: el("tm-ts"),
    events: el("tm-events"),
  };

  // RM-1424: refocus (Escape, a keyboard press on the close button) hands
  // focus back to the opener; a pointer close never parks it there.
  function closeTaskModal(refocus) {
    if (!TMODAL.root) return;
    modalClosing(TMODAL.root, refocus === true);
    TMODAL.root.classList.add("hidden");
  }

  async function openTaskModal(taskId) {
    if (!TMODAL.root || !taskId) return;
    TMODAL.id.textContent = taskId;
    TMODAL.op.textContent = "...";
    TMODAL.owner.textContent = TMODAL.status.textContent = "...";
    TMODAL.priority.textContent = TMODAL.ts.textContent = "...";
    TMODAL.events.innerHTML = "";
    TMODAL.root.classList.remove("hidden");
    // RM-1424: focus moves into the modal; the opener is remembered.
    modalOpened(TMODAL.root, TMODAL.closeBtn);
    try {
      const resp = await fetch(`/api/task/${encodeURIComponent(taskId)}`);
      if (!resp.ok) { releaseBody(resp);
        TMODAL.op.textContent = `HTTP ${resp.status}`;
        return;
      }
      const d = await resp.json();
      TMODAL.id.textContent = d.id || taskId;
      TMODAL.op.textContent = d.op || "-";
      TMODAL.owner.textContent = d.owner_agent != null ? `agent${d.owner_agent}` : "-";
      TMODAL.status.textContent = d.status || "-";
      TMODAL.priority.textContent = (d.priority != null) ? String(d.priority) : "-";
      TMODAL.ts.textContent = d.created_at || "-";
      // Events, newest at top
      TMODAL.events.innerHTML = "";
      const events = (d.events || []).slice().reverse();
      if (!events.length) {
        TMODAL.events.textContent = "(no events)";
      } else {
        for (const ev of events) {
          const row = document.createElement("div");
          row.className = "tm-event-row ev-" + (ev.event || "unknown");
          const ts = (ev.ts || "").slice(11, 19);
          row.innerHTML =
            `<span class="tm-ts">${ts}</span>` +
            `<span class="tm-kind"></span>` +
            `<span class="tm-body"></span>`;
          row.children[1].textContent = ev.event || "";
          row.children[2].textContent = `\u2192 ${ev.status || ""}`;
          TMODAL.events.appendChild(row);
        }
      }
    } catch (e) {
      TMODAL.op.textContent = "fetch error";
    }
  }

  // A click with detail 0 came from the keyboard (Enter / Space on the button).
  if (TMODAL.closeBtn) {
    TMODAL.closeBtn.addEventListener("click", (e) => closeTaskModal(e.detail === 0));
  }
  if (TMODAL.root) {
    TMODAL.root.addEventListener("click", (e) => {
      if (e.target === TMODAL.root) closeTaskModal(false);   // click backdrop
    });
  }
  // RM-1067: the Escape that closes the modal is consumed so the general
  // Escape chain and the Replay player stand down on it - one press, one
  // action. RM-1070: the shared dispatcher gives the press to the layer
  // painted on top, so a menu or picker open over the modal closes first.
  registerEscapeLayer({
    name: "task-modal",
    el: () => TMODAL.root,
    isOpen: () => !!TMODAL.root && !TMODAL.root.classList.contains("hidden"),
    close: () => closeTaskModal(true),
    // RM-1364: the page's shortcuts stand down behind it.
    modal: true,
  });

  // -- Insight-card COPY button ----------------------------------------
  const ADAPT_COPY_BTN = el("adapt-copy");
  if (ADAPT_COPY_BTN) {
    ADAPT_COPY_BTN.addEventListener("click", async () => {
      // Look up current champion/mode/enemies from latest state frame.
      const latest = state.latest || {};
      // Prefer any payload with a champion field (ARAM/SR have it).
      let champ = "";
      let enemies = [];
      for (const p of Object.values(latest)) {
        if (p && typeof p === "object") {
          if (!champ && p.champion) champ = String(p.champion);
          if (Array.isArray(p.enemy_comp) && !enemies.length) {
            enemies = p.enemy_comp.filter(Boolean);
          }
        }
      }
      if (!champ) {
        ADAPT_COPY_BTN.textContent = "NO CHAMP";
        setTimeout(() => { ADAPT_COPY_BTN.textContent = "COPY CARD"; }, 1500);
        return;
      }
      const modeMap = {
        sr: "sr_ranked", aram: "aram", arena: "arena",
        brawl: "brawl", tft: "aram", client: "aram",
      };
      const mode = modeMap[state.mode] || "aram";
      const enemyParam = enemies.length
        ? `&enemies=${encodeURIComponent(enemies.join(","))}` : "";
      const originalText = ADAPT_COPY_BTN.textContent;
      ADAPT_COPY_BTN.disabled = true;
      try {
        const resp = await fetch(
          `/api/insight-card?champion=${encodeURIComponent(champ)}&mode=${mode}${enemyParam}`,
        );
        if (!resp.ok) { releaseBody(resp); throw new Error(`HTTP ${resp.status}`); }
        const payload = await resp.json();
        const card = payload.card || "";
        if (!card) {
          ADAPT_COPY_BTN.textContent = "NO DATA";
        } else {
          // Clipboard API. On iPad Chrome kiosk this requires a secure
          // context or user gesture - the button click qualifies.
          try {
            await navigator.clipboard.writeText(card);
            ADAPT_COPY_BTN.textContent = `COPIED (${payload.chars}c)`;
          } catch (_e) {
            // Fallback: fill a hidden textarea and execCommand.
            const ta = document.createElement("textarea");
            ta.value = card;
            ta.style.position = "fixed"; ta.style.top = "-100px";
            document.body.appendChild(ta);
            ta.select();
            document.execCommand("copy");
            document.body.removeChild(ta);
            ADAPT_COPY_BTN.textContent = `COPIED (${payload.chars}c)`;
          }
        }
      } catch (_e) {
        ADAPT_COPY_BTN.textContent = "ERR";
      } finally {
        setTimeout(() => {
          ADAPT_COPY_BTN.textContent = originalText;
          ADAPT_COPY_BTN.disabled = false;
        }, 2000);
      }
    });
  }

  if (ANLZ.btn) {
    ANLZ.btn.addEventListener("click", async () => {
      ANLZ.btn.disabled = true;
      const modeTag = state.mode;
      const modeMap = {
        sr: "sr_ranked", aram: "aram", arena: "arena",
        brawl: "brawl", tft: null, client: null,
      };
      const mode = modeMap[modeTag] || null;
      // S144-U-1041: the button and its footer text are hidden on every view,
      // so the toast says the run started and how it ended. The bound covers
      // the body read and sits past the route's own 30 s.
      const ctl = new AbortController();
      const timer = setTimeout(() => ctl.abort(), 35000);
      let said = "Analyze Now gave no result";
      _sayInToast("Analyze Now is running", false);
      try {
        const body = mode ? { mode } : {};
        const resp = await fetch("/api/analyze", {
          method: "POST",
          signal: ctl.signal,
          headers: { "Content-Type": "application/json", ...(localStorage.getItem("rc_dash_token") ? {"X-RC-Token": localStorage.getItem("rc_dash_token")} : {}) },
          body: JSON.stringify(body),
        }).then(releaseUnlessOk);  // RM-2174
        if (resp.ok) {
          refreshEnv();  // surface last_run_ago
          said = _analyzeOutcome(await resp.json()) || said;
        }
      } catch (_e) {
        // non-fatal; env poll will catch up
      } finally {
        clearTimeout(timer);
        _sayInToast(said, true);
        setTimeout(() => { ANLZ.btn.disabled = false; }, 1500);
      }
    });
  }

  // state, CADENCE imported from lib/state.js

  // -- Helpers ---------------------------------------------------------
  // The visible connection state now lives in the heartbeat pill's color:
  // green when connected, muted gray when offline/pending.
  // S144-U-758: colour was the state's only carrier and the pill read as
  // one loose "<heart> -" text node. The painted pill is unchanged (heart +
  // clock); a visually hidden .hb-sr line before the clock names the link
  // and its state, and the "-" placeholder is aria-hidden until a beat.
  const _HB_SAY = {
    connecting: "Live link connecting",
    connected: "Live link connected",
    closed: "Live link lost, reconnecting",
    error: "Live link error, reconnecting",
  };
  let _hbLink = "offline";
  let _hbClock = "";
  function _hbSpeak() {
    if (!hbEl) return;
    const sr = hbEl.querySelector(".hb-sr");
    const tm = hbEl.querySelector(".hb-time");
    if (!sr || !tm) return;
    const head = _HB_SAY[_hbLink] || "Live link offline";
    sr.textContent = _hbClock ? `${head}, last update ` : `${head}, no update yet`;
    tm.textContent = _hbClock || "-";
    if (_hbClock) tm.removeAttribute("aria-hidden");
    else tm.setAttribute("aria-hidden", "true");
  }
  function _hbBeat(clock) {
    _hbClock = typeof clock === "string" ? clock.trim() : "";
    _hbSpeak();
  }
  function setStatus(label, cls) {
    if (statusPill) {
      statusPill.title = label;
      statusPill.className = `pill ${cls}`;
    }
    if (hbEl) {
      hbEl.classList.toggle("hb-connected", cls === "connected");
      hbEl.classList.toggle("hb-offline", cls !== "connected");
      hbEl.title = label;
      _hbLink = label;
      _hbSpeak();
    }
  }
  function _pulseStatus() {
    if (!statusPill) return;
    statusPill.classList.remove("pill-pulse");
    void statusPill.offsetWidth;
    statusPill.classList.add("pill-pulse");
  }

  // -- Transition log (s158) -----------------------------------------
  // Capture every mode/view change so flicker is debuggable from the
  // dashboard itself without opening DevTools. Three sinks:
  //   1. console.log (always) - visible in F12.
  //   2. window.__rcDebugLog ring buffer (last 50) - inspectable.
  //   3. Floating overlay #rc-dbg (when location.search includes dbg=1
  //      or localStorage.rcDebug==='1') - always-on screen tail of
  //      the last 8 lines, monospace, mode pill bottom right corner.
  // The overlay is wired once on first call.
  if (!window.__rcDebugLog) window.__rcDebugLog = [];
  const _RC_DEBUG_ON = (() => {
    try {
      if (location.search.includes("dbg=1")) return true;
      return localStorage.getItem("rcDebug") === "1";
    } catch (_) { return false; }
  })();
  function _rcDbgEnsureOverlay() {
    if (!_RC_DEBUG_ON) return null;
    let ov = document.getElementById("rc-dbg");
    if (ov) return ov;
    ov = document.createElement("div");
    ov.id = "rc-dbg";
    ov.style.cssText = [
      "position:fixed", "right:8px", "bottom:32px",
      "max-width:520px", "max-height:160px", "overflow:hidden",
      "padding:6px 8px", "z-index:9999",
      "background:rgba(0,0,0,0.78)", "color:#cfd8dc",
      "border:1px solid #455a64", "border-radius:6px",
      "font:11px/1.35 ui-monospace,Consolas,monospace",
      "white-space:pre", "pointer-events:none",
    ].join(";");
    document.body.appendChild(ov);
    return ov;
  }
  function _rcDbgPaint() {
    const ov = _rcDbgEnsureOverlay();
    if (!ov) return;
    const tail = window.__rcDebugLog.slice(-8);
    ov.textContent = tail.map((e) => {
      const t = new Date(e.t).toISOString().slice(11, 23);
      const meta = e.meta
        ? " " + Object.entries(e.meta).map(([k, v]) => `${k}=${v}`).join(" ")
        : "";
      return `${t} ${e.kind}: ${e.from || "-"} \u2192 ${e.to}${meta}`;
    }).join("\n");
  }
  function _rcLogTransition(kind, from, to, meta) {
    const entry = { t: Date.now(), kind, from: from || null, to, meta: meta || null };
    window.__rcDebugLog.push(entry);
    if (window.__rcDebugLog.length > 50) window.__rcDebugLog.shift();
    const metaStr = meta
      ? " " + Object.entries(meta).map(([k, v]) => `${k}=${v}`).join(" ")
      : "";
    console.log(`[rc-${kind}] ${from || "-"} \u2192 ${to}${metaStr}`);
    _rcDbgPaint();
  }

  // Has setMode stamped the DOM at least once this page life? state.mode is
  // SEEDED to "client" (lib/state.js), so a fresh render that resolves to
  // "client" - the normal out-of-game case - hit the tag===state.mode early
  // return and never stamped anything: document.title stayed on index.html's
  // static "Amberstone - Phase 3", and the mode pill + body[data-mode]
  // kept their markup defaults. It only looked correct on a long-lived page
  // because some earlier real mode flip had stamped it. Observed 2026-08-02 on
  // a freshly relaunched rc-shell companion.
  let _modeStamped = false;

  function setMode(tag) {
    if (!tag) return;
    const changed = tag !== state.mode;
    // The first call always stamps, even when it agrees with the seed; after
    // that, an unchanged tag is still a no-op (the health + state envelopes
    // both call this on their own cadence and must not repaint every tick).
    if (!changed && _modeStamped) return;
    // s158: transition log so flicker is observable without DevTools tracing.
    // Stamps every actual mode change into a ring buffer + console.log + (when
    // ?dbg=1) the floating overlay. Deliberately still gated on `changed` - the
    // first-render stamp is not a transition, and logging a client->client
    // entry would put noise in the buffer that exists to make flicker visible.
    if (changed) _rcLogTransition("mode", state.mode, tag);
    _modeStamped = true;
    state.mode = tag;
    modePill.textContent = (tag || "client").toUpperCase();
    modePill.className = `mode-pill ${tag}`;
    // 2026-05-25 item 201 fix: stamp a baseline document.title on every
    // mode flip so the browser tab doesn't carry the prior game's
    // champion + game_time after the operator returns to lobby
    // (renderHeader, which authors the enriched title, bails on
    // !driveNow for client/sr-without-coach-data). Coach ticks for
    // in-game modes overwrite this with "RC - <champ> - <MODE> - <t>".
    try { document.title = "RC \u00b7 " + (tag || "client").toUpperCase(); } catch (_) {}
    // S144-U-264: the Map State panel's mode class hook is retired with the
    // never-rendered panel shell.
    // body[data-mode] drives mode-scoped layout rules (in-game Adaptation
    // shrink, aftergame panel reassignment, TFT map-state swap, etc.).
    document.body.dataset.mode = tag;
    // Panel title swaps per mode (queue #3 aftergame reassignment).
    //   in-game (sr/aram/arena/brawl/tft):
    //     RIGHT NOW / STATS
    //   client (lobby + aftergame):
    //     SESSION SUMMARY / GAME SENSE
    // S144-U-264: the Map State title (MAP STATE / WHAT WENT) is retired
    // with its never-rendered panel shell; S144-U-265 retired the NEXT /
    // ADVICE title with the never-rendered NEXT panel.
    const inGame = ["sr","aram","arena","brawl","tft"].includes(tag);
    const titles = inGame
      ? { rn: "RIGHT NOW", adapt: "STATS" }
      : { rn: "SESSION SUMMARY", adapt: "GAME SENSE" };
    const rnT    = el("rn-panel-title");    if (rnT)    rnT.textContent    = titles.rn;
    const adaptT = el("adapt-panel-title"); if (adaptT) adaptT.textContent = titles.adapt;
    // RC2 E1: the in-game <-> out-game context just flipped (mode changed), so
    // re-resolve the per-panel visibility for the new context. Self-guards on
    // the overlay shell + fail-opens, so this is a cheap no-op there.
    try { applyPanelVisibility(); } catch (_) {}
  }

  // -- View router (2026-04-26) --------------------------------------
  // VIEW_IDS, VIEW_LABELS, _VIEW imported from lib/state.js.
  function _viewFromHash() {
    const h = (location.hash || "").replace(/^#/, "").trim();
    return VIEW_IDS.includes(h) ? h : null;
  }
  function _viewFromStorage() {
    try { return localStorage.getItem("rc-view-manual") || null; }
    catch (_) { return null; }
  }
  function _viewSaveManual(id) {
    try {
      if (id) localStorage.setItem("rc-view-manual", id);
      else    localStorage.removeItem("rc-view-manual");
    } catch (_) {}
    _VIEW.manual = id;
  }
  // Auto-derive view from observed state. Returns one of VIEW_IDS.
  // MIRROR: dashboard/view_router_state.py is a pytest-only Python mirror
  // of this transition table (audit #11 / 4.D). If you change the logic
  // here, change it there too - both must agree on the same table.
  function _viewAutoDerive(lcu, mode) {
    const phase = lcu && lcu.phase;
    // item 281: is a real game live? Cross-mode signal = liveclient
    // non-empty. Mirrors the `live` param in dashboard/view_router_state.py.
    // Guards a stale in-game mode flag (e.g. health.aram_mode left true while
    // sitting in an ARAM lobby) from promoting a phantom active-match that
    // renders an old coach payload as a live 14:54 match. An explicit
    // GameStart/InProgress phase is itself a live signal (game may be loading
    // before LiveClient answers), so those paths are not gated on `live`.
    const _lcLive = (state.latest && state.latest.liveclient) || null;
    const live = !!(_lcLive && Object.keys(_lcLive).length);
    // Hoisted above the sticky block (was declared just before its first
    // read, further down) so the null-phase sticky arm can use it. Mirrors
    // IN_GAME_MODES in dashboard/view_router_state.py.
    const inGame = ["sr", "aram", "arena", "brawl", "tft"].includes(mode);
    // s171 post-CS sticky guard: once we've entered ChampSelect, the
    // dashboard should never drop back to home/lobby until the game has
    // cleanly resolved. LCU briefly emits phase=null or stale phase=Lobby
    // during the CS->GameStart->InProgress flip; track the highest
    // game-state we've observed so transient blips don't flush the view.
    //
    // s209: dropped the "game-start" sticky tier - loading view retired,
    // GameStart is treated as in-progress (advances sticky directly).
    // CS->null inference now advances to "in-progress" so the gap renders
    // active-match instead of the now-deleted loading screen.
    if (phase === "ChampSelect")                _VIEW.gameStarted = "champ-select";
    else if (phase === "GameStart")             _VIEW.gameStarted = "in-progress";
    else if (phase === "InProgress")            _VIEW.gameStarted = "in-progress";
    else if (phase === "EndOfGame" || phase === "PreEndOfGame"
            || phase === "WaitingForStats" || phase === "TerminatedInError"
            || phase === "Lobby" || phase === "Matchmaking"
            || phase === "ReadyCheck" || phase === "None") {
      // Only clear the sticky guard on a STABLE post-game phase. Treat
      // Lobby/Matchmaking/ReadyCheck/None as "post-game" when the prior
      // session-state was in-progress.
      if (_VIEW.gameStarted === "in-progress"
          && (phase === "EndOfGame" || phase === "PreEndOfGame"
              || phase === "WaitingForStats" || phase === "TerminatedInError"
              || phase === "Lobby")) {
        _VIEW.gameStarted = null;
        // PGR (last-match view) otherwise only refetches on view-navigation
        // (applyView L615 is its sole caller). If the operator sat on the
        // PGR page through the game it kept showing the prior match. Re-fire
        // the fetch once on this game-end edge (fires exactly once: the
        // sticky is now null) + one delayed retry to cover the LCU
        // end-of-game ingest lag, so the just-played match surfaces without
        // a manual reload. Guarded on still being on the last-match view.
        // Auto-show the Post Game Review on game-end: set the last-match view
        // as a manual selection so the just-played review surfaces without a
        // click, even when the operator was on active-match through the game.
        // Safe from a view-fight: post-game auto-derive is the non-urgent
        // "home" (mode=client/!live), so a later manual "home" is NOT force-
        // cleared by the _midFlight stale-manual guard; the next game's
        // champ-select (urgent) auto-clears this stale last-match manual and
        // advances normally. One delayed retry covers the LCU end-of-game
        // ingest lag so the just-played match surfaces without a reload.
        try { _viewSaveManual("last-match"); } catch (_) {}
        try { fetchAndRenderLastMatch(); } catch (_) {}
        try {
          setTimeout(function () {
            if (_VIEW.current === "last-match") fetchAndRenderLastMatch();
          }, 10000);
        } catch (_) {}
      }
      // s171.8: dodge handling - ChampSelect -> Lobby/Matchmaking/etc.
      // means user backed out before game start. Clear the sticky guard
      // so the auto-derive doesn't keep them on the now-stale CS view.
      else if (_VIEW.gameStarted === "champ-select"
               && (phase === "Lobby" || phase === "Matchmaking"
                   || phase === "ReadyCheck" || phase === "None")) {
        _VIEW.gameStarted = null;
      }
    }
    // s209: ChampSelect ended but phase isn't a stable state - must be
    // the gap between CS ending and InProgress firing. Advance sticky
    // straight to "in-progress" so the gap renders active-match (the
    // loading view used to live here pre-s209). Gated on `live`: lcu.phase
    // is a polled/relayed value that blips null on any agent/relay/poll
    // failure, which happens frequently DURING champ select - without the
    // gate a single blip flipped the view to the in-game page (active-match)
    // ~half the time and could stick there. A genuine CS->game flip is still
    // caught by the ungated GameStart/InProgress arms below, so this loses no
    // real promotion.
    else if (_VIEW.gameStarted === "champ-select" && !phase && live) {
      _VIEW.gameStarted = "in-progress";
    }
    // 2026-07-20: the item-281 null-phase in-game promotion below (which
    // returns "active-match" off `!phase && inGame && live`) has to ARM the
    // sticky too, not just render. Without this, a page session that never
    // observed an explicit ChampSelect/GameStart/InProgress phase runs the
    // whole game with gameStarted === null, so the post-game arm above is
    // skipped and the operator lands on home instead of the Post Game
    // Review. That is the common case, not a blip: tools/lcu_agent.py
    // capture_state finishes 8-11s behind in-game (LCU calls run slow under
    // League CPU pressure) while dashboard/_liveclient.lcu_summary drops any
    // snapshot older than 5s and returns {}, so /api/state.lcu carries no
    // `phase` for much of a live game - and any mid-game reload (ADR-008
    // asset-hash auto-reload) or tab opened mid-game starts from null.
    // Same gate the derivation already trusts: a real live game (liveclient
    // non-empty) in a real in-game mode.
    else if (!phase && live && inGame) {
      _VIEW.gameStarted = "in-progress";
    }
    // s209: GameStart routes directly to active-match. The loading
    // view was retired (games load too fast for it to be useful);
    // active-match panels render their own "waiting for liveclient"
    // empty state until data arrives.
    if (phase === "GameStart" && activeMatchEnabled()) return "active-match";
    // s159: Active Match is mid-game-only. s171.2: tightened gate -
    // require LCU phase=InProgress explicitly. Previously fell back to
    // the legacy `state.mode in {sr,aram,arena,brawl,tft}` heuristic,
    // but that mode_key sticks at "sr" through ChampSelect for the
    // next game, which wrongly promoted active-match (with stale
    // coach data from the previous game) during champ-select.
    // The mode-key fallback now only fires when LCU phase is unknown
    // (empty/null) - i.e. the LCU agent isn't reporting - AND mode
    // says in-game, which is the rare crash-recovery path.
    if (activeMatchEnabled() && phase === "InProgress") {
      return "active-match";
    }
    // item 281: require a live game for the null-phase in-game promotion.
    if (activeMatchEnabled() && !phase && inGame && live) {
      return "active-match";
    }
    // s164: ChampSelect routes to the dedicated full-page view.
    if (phase === "ChampSelect") return "champ-select";
    if (phase === "InProgress") return "last-match";  // panels are in-game in game mode
    // s209 sticky guard: in-progress sticky carries through transient
    // null/Lobby blips so the view doesn't flush mid-game.
    if (_VIEW.gameStarted === "in-progress") {
      return activeMatchEnabled() ? "active-match" : "last-match";
    }
    if (_VIEW.gameStarted === "champ-select") return "champ-select";
    if (phase === "Lobby" || phase === "Matchmaking" || phase === "ReadyCheck") return "lobby";
    // item 281: no live game + a stale in-game mode flag falls back to home,
    // not the in-game last-match grid (mirror: `or not live` in the Python).
    if (mode === "client" || mode === "lobby" || !mode || !live) return "home";
    return "last-match";  // in-game default -> main panels
  }
  // Should we auto-promote past a manual selection? Only for urgent
  // game-state events where missing the actual view is harmful.
  function _viewIsUrgent(targetView) {
    return targetView === "lobby"   // pre-queue lobby
        || targetView === "champ-select"  // s164: full-page CS
        || targetView === "active-match"  // s209: in-game (was loading->active)
        || targetView === "last-match";  // game InProgress fallback
  }
  // S144-U-1000: the state payload onState last drove the header with, so
  // a view change can repaint the header at once (see applyView).
  let _hdrLastPayload = null;
  function applyView(viewId) {
    if (!VIEW_IDS.includes(viewId)) viewId = "home";
    if (viewId === _VIEW.current) {
      // RM-1439: the view is unchanged but the manual flag may not be
      // (a menu pick of the shown view, Auto clear while auto = shown), so
      // the AUTO prefix is rewritten here too. A no-op when already right.
      // Guard: tests/snapshot_panels/test_view_label_same_view_pick.py.
      _viewUpdateTitleLabel(viewId);
      _viewUpdateMenuActive(viewId);
      return;
    }
    _rcLogTransition("view", _VIEW.current, viewId,
      { manual: !!_VIEW.manual, mode: state.mode });
    _VIEW.current = viewId;
    document.body.dataset.view = viewId;
    // S144-U-312: the view decides whether the Home panel is on screen, so
    // its aria-hidden is re-synced here (see _homeSyncAriaHidden).
    try { _homeSyncAriaHidden(); } catch (_) {}
    // RM-1368: close the transient layers the old view left open with no
    // box (the Home Find Match picker and its <body> scrim, the Lobby mode
    // menu and lane popup). Their dismiss() never moves focus; the stranded
    // focus is dropped next. Guard:
    // tests/snapshot_panels/test_view_change_closes_layers.py.
    try { dismissStrandedLayers(); } catch (_) {}
    _hideKeybindsList();
    _viewDropStrandedFocus();
    // S144-U-1043: in a very short window the page scrolls, not the view
    // (base.css), so a new view would open part-way down.
    if (window.scrollY > 0) window.scrollTo(0, 0);
    _viewUpdateTitleLabel(viewId);
    _viewUpdateMenuActive(viewId);
    // S144-U-1000: renderHeader gates the clock / CS / WIN% pills and the
    // tab title on the view, but ran only on a state tick, so a view change
    // kept the old view's header until the next one (out of a game the SSE
    // stream is quiet and the poll is about 4 s; the s144u931 cycle
    // measured a blank clock 3 s after a return to Active Match). The
    // header is repainted here from the last payload it drew; its writes
    // are change-only (S144-U-983..999), so a repaint of the same words is
    // no mutation. Guard: tests/snapshot_panels/
    // test_header_on_view_change_s144u1000.py.
    try { if (_hdrLastPayload) renderHeader(_hdrLastPayload); } catch (_) {}
    try { syncTftReview(state.latest); syncTftLobby(viewId, state.latest); } catch (_) {}  // RM-2242
    // Lazy-fetch view content (wire-once + fetch on first activate)
    if (viewId === "lobby")       { _lobbyViewWireOnce(); _lobbyViewRefresh(); }
    // Home: re-fetch on activation so a #home nav repaints the panel. The
    // startup tick (_homeWireStartup -> _homeFetchAndRender) can run BEFORE
    // the ?ui_mock=1 flag IIFE sets body.dataset.uiMock, so that first
    // fetch hits the live /api/home/summary and caches lastFetchAt, which
    // would otherwise suppress the mock fixture render. Clearing the cache
    // guard + re-fetching here makes navigating to home land the mock
    // fixture (mirrors the item-188 active-match on-activate dispatcher).
    if (viewId === "home") {
      try {
        if (_homeIsMock()) { _HOME.fetching = false; _HOME.lastFetchAt = 0; }
        _homeFetchAndRender();
      } catch (_) {}
    }
    if (viewId === "champ-select") { renderChampSelectView(_csResolveLcu()); }
    // Item 188: kick the Active Match mock dispatcher on view-change so
    // navigating to #active-match with ?ui_mock=1&mode=<X> renders even
    // before the next state envelope tick fires.
    // S144-U-484: the same nine-renderer list as the envelope branch.
    if (viewId === "active-match" && _amIsMock() && _amMockUrl()) {
      if (!_amMockDispatch()) _amMockLoad();
    }
    if (viewId === "session")     { _sessionFetchAndRender(); renderSessionHygiene(); renderPlaystyleLabels(); renderPatchImpact(); }
    if (viewId === "history")     { _historyWireOnce(); _historyFetchAndRender(); }
    if (viewId === "last-match")  {
      wireLastMatchOnce(); fetchAndRenderLastMatch();
      // B4-e (RM-189): the DECISION BRANCHES card. Post-game only by
      // construction - this view is never rendered in the ?overlay=1 shell,
      // and refreshBranchReview re-checks the live gate anyway.
      try { refreshBranchReview(state.latest); } catch (_) {}
    }
    if (viewId === "historical-pgr") {
      // HIST2: render the detached archive PGR for the match the operator
      // clicked. The timestamp was stashed by the History / Session row
      // click (rc-hpgr-match-ts). Consume + clear it so a later plain
      // navigation to this view (e.g. a stale hash) re-renders the same
      // match rather than blanking. Falls back to the panel's current ts
      // (window getter) if the key was already consumed by a prior apply.
      wireHistoricalPgrOnce();
      let _hts = null;
      try { _hts = sessionStorage.getItem("rc-hpgr-match-ts"); } catch (_) {}
      if (_hts) { try { sessionStorage.removeItem("rc-hpgr-match-ts"); } catch (_) {} }
      else if (typeof window._hpgrCurrentTs === "function") _hts = window._hpgrCurrentTs();
      renderHistoricalPgr(_hts || "");
    }
    if (viewId === "replay")      { _replayViewWireOnce(); _replayViewRefresh(); }
    if (viewId === "user-builds") {
      _userBuildsWireOnce();
      _userBuildsFetchAndRender();
      // Dev override: ?ub_form=mock auto-opens the form pane with the
      // first mock-fixture build pre-loaded so headless-Chrome audit
      // captures land on the rune-builder + spell-chooser rendered.
      try {
        const p = new URLSearchParams(location.search || "");
        if (p.get("ub_form") === "mock" && document.body.dataset.uiMock === "1") {
          fetch("/data/ui_mock/user_builds.json", { cache: "no-store" })
            .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
            .then((d) => {
              const first = d && d.builds && d.builds[0];
              if (!first) return;
              // S144-U-716: this is the newest pick, so a remembered-champion
              // restore still in flight is dropped (it closed this editor),
              // and the input names the champion the editor edits (it kept
              // the remembered one, or stayed empty). The remembered
              // champion itself is left as it was. The editor's own list
              // repaint re-keys the list. Guard:
              // tests/snapshot_panels/test_user_builds_mock_form_beats_restore_s144u716.py.
              ++_UB.pickSeq;
              _UB.champion = d.champion || "Tristana";
              _UB.champName = _UB.champion;
              _UB.unknown = null;
              const ubInp = _ubEl("ub-champion-input");
              if (ubInp) ubInp.value = _UB.champName;
              setTimeout(() => _userBuildsOpenForm(first), 100);
            }).catch(() => {});
        }
      } catch (_) {}
    }
    if (viewId === "build-insights") { renderBuildInsights(); }
    if (viewId === "settings")    { _settingsRefresh(); _settingsLobbyWireOnce(); _syncAutoAcceptUI(); renderSpendGates(); _settingsFilterWireOnce(); }
  }
  // RM-1367: the old view is now display:none, so focus inside it sits on
  // a control with no box. Chromium drops it only at the next frame; until
  // then the hidden control owns the keyboard (an Enter right after Back
  // clicked the Lobby mode trigger and opened its menu on Replay). Blur only,
  // in the same task: focus is never pulled anywhere, and a rendered control
  // (the header view trigger) keeps it. Activation code below that focuses a
  // control on the new view still does so.
  // Guard: tests/snapshot_panels/test_view_change_stranded_focus.py.
  function _viewDropStrandedFocus() {
    const a = document.activeElement;
    if (!a || a === document.body || typeof a.blur !== "function") return;
    if (a.getClientRects().length === 0) a.blur();
  }
  function _viewUpdateTitleLabel(viewId) {
    const el = document.getElementById("view-current-label");
    // RM-1436: the "AUTO" prefix and the view name are two spans, so a
    // narrow header (web/css/panels/header.css, max-width 720px) drops the
    // whole prefix before it cuts the name. textContent is unchanged.
    if (el) {
      const text = (VIEW_LABELS[viewId] || viewId).toUpperCase();
      const prefix = "AUTO " + String.fromCharCode(0xB7) + " ";
      // RM-1439: called on every same-view resolve too, so leave the
      // nodes alone when the label already reads right.
      const want = _VIEW.manual ? text : prefix + text;
      if (el.textContent === want && el.querySelector(".title-current-name")) return;
      const name = document.createElement("span");
      name.className = "title-current-name";
      name.textContent = text;
      if (_VIEW.manual) {
        el.replaceChildren(name);
      } else {
        const auto = document.createElement("span");
        auto.className = "title-current-auto";
        auto.textContent = prefix;
        el.replaceChildren(auto, name);
      }
    }
    // s162: (R) AUTO header pill removed. Operator clears manual via the
    // "(R) Auto (clear manual)" entry in the title dropdown menu.
  }
  function _viewUpdateMenuActive(viewId) {
    // RM-1084: aria-current names the current view to a screen reader,
    // so the menu's cue is not colour-only.
    document.querySelectorAll(".view-menu-item").forEach((b) => {
      const cur = b.dataset.view === viewId;
      b.classList.toggle("active", cur);
      if (cur) b.setAttribute("aria-current", "page");
      else b.removeAttribute("aria-current");
    });
  }
  // RM-1321: with refocus set (Escape, a keyboard row pick) focus that was
  // inside the menu goes back to the trigger: hiding the menu would otherwise
  // leave it on a display:none row or drop it to <body>. The outside-click and
  // focusout closers pass no refocus, so they never pull focus back, and
  // neither does a pointer pick: focus parked on the trigger would take the
  // next Space from the Replay player and reopen the menu.
  // Without refocus, focus still inside the menu is dropped here rather than
  // left to the browser's fixup at the next frame: a Space landing before that
  // frame went to the hidden row, played nothing, and its keyup clicked the row
  // again, re-picking the view and parking focus on the trigger.
  function _viewMenuClose(refocus) {
    const m = document.getElementById("view-menu");
    const t = document.getElementById("view-trigger");
    const hadFocus = !!m && m.contains(document.activeElement);
    if (m) { m.classList.add("hidden"); m.setAttribute("aria-hidden", "true"); }
    if (t) t.setAttribute("aria-expanded", "false");
    if (!hadFocus) return;
    if (refocus === true && t) t.focus();
    else document.activeElement.blur();
  }
  // RM-1555: a press on a menu's non-focusable chrome (a divider, a
  // section heading, the lane label, the padding between rows) keeps focus
  // where it was. The browser's mousedown default dropped it to <body>; the
  // focusout closers ignore a null related target, so the menu stayed open,
  // and the Escape that then closed it found no focus inside to hand back to
  // the opener. A press on a focusable control inside the menu is left alone.
  // Used by the view menu, the Lobby mode menu, the Home Find Match picker
  // and the Lobby lane popup. Guard:
  // tests/snapshot_panels/test_menu_chrome_click_keeps_focus.py.
  const _MENU_FOCUSABLE = "button, a[href], input, select, textarea, [tabindex]";
  function _holdFocusOnMenuChrome(menu) {
    if (!menu) return;
    menu.addEventListener("mousedown", (e) => {
      const f = e.target instanceof Element ? e.target.closest(_MENU_FOCUSABLE) : null;
      if (f && menu.contains(f)) return;
      e.preventDefault();
    });
  }
  // RM-1321: the current view's row, the first row when none is current.
  function _viewMenuFocusCurrent() {
    const m = document.getElementById("view-menu");
    if (!m) return;
    const row = m.querySelector(".view-menu-item.active") || m.querySelector(".view-menu-item");
    if (row) row.focus();
  }
  function _viewMenuToggle(viaKeyboard) {
    const m = document.getElementById("view-menu");
    const t = document.getElementById("view-trigger");
    if (!m || !t) return;
    const open = m.classList.contains("hidden");
    if (open) {
      m.classList.remove("hidden");
      m.setAttribute("aria-hidden", "false");
      t.setAttribute("aria-expanded", "true");
      // Positioning is fully CSS-driven now (v5): the menu is a child
      // of .header-row-1 (which is position:relative), and CSS sets
      // top: 100% + margin-top: 6px + left: 0. No zoom math, no
      // getBoundingClientRect. Clear any stale inline coords from
      // earlier v3/v4 fixed-positioning attempts so they don't stick.
      m.style.top = ""; m.style.left = "";
      // S144-U-379: announce the open (escape_layers.js layerOpened), so
      // the Daemon Slayer item card (overlay_tooltip.js, painted over every
      // layer) stands down: a shown card hides, a pending one is dropped
      // and none shows while the menu is open, so it never covers the rows
      // or takes the Escape meant for the menu. Pin:
      // tests/snapshot_panels/test_item_tooltip_under_view_menu.py.
      layerOpened("view-menu");
      // RM-1321: the menu is appended at the end of <body>, so Tab from
      // the trigger never reached it. A keyboard open moves into it; a pointer
      // open leaves focus on the trigger, and the trigger's keydown below
      // takes Tab / ArrowDown from there.
      if (viaKeyboard === true) _viewMenuFocusCurrent();
    } else {
      _viewMenuClose();
    }
  }
  function _viewWireOnce() {
    if (_VIEW._wired) return;
    _VIEW._wired = true;
    const trig = document.getElementById("view-trigger");
    const menu = document.getElementById("view-menu");
    // (v7) Reparent the menu to <body> so no header/row positioning
    // quirk can shift it. Combined with CSS position: fixed + hardcoded
    // top, the menu lands at viewport y = 70 * body-zoom regardless
    // of the cascade above it.
    if (menu && menu.parentElement !== document.body) {
      document.body.appendChild(menu);
    }
    _holdFocusOnMenuChrome(menu);
    // A click with detail 0 is a keyboard activation (Enter / Space).
    if (trig) trig.addEventListener("click", (e) => { e.stopPropagation(); _viewMenuToggle(e.detail === 0); });
    if (trig && menu) {
      const noMods = (e) => !(e.ctrlKey || e.altKey || e.metaKey);
      // A held Enter must not repeat across the focus moves below: it would
      // open the menu and then pick the row focus just landed on, which pins
      // a manual view, and then reopen from the refocused trigger.
      const heldActivation = (e) => {
        if (!e.repeat || (e.key !== "Enter" && e.key !== " ")) return false;
        e.preventDefault();
        return true;
      };
      trig.addEventListener("keydown", (e) => {
        if (!noMods(e) || heldActivation(e)) return;
        const isOpen = !menu.classList.contains("hidden");
        if (e.key === "ArrowDown" && !e.shiftKey) {
          e.preventDefault();
          if (isOpen) _viewMenuFocusCurrent();
          else _viewMenuToggle(true);
        } else if (e.key === "Tab" && isOpen) {
          // Shift+Tab leaves the pair. The trigger can be the first control
          // on the page, when no focusout related target would close it.
          if (e.shiftKey) { _viewMenuClose(false); return; }
          e.preventDefault();
          _viewMenuFocusCurrent();
        }
      });
      menu.addEventListener("keydown", (e) => {
        if (!noMods(e) || heldActivation(e)) return;
        const rows = Array.from(menu.querySelectorAll(".view-menu-item"));
        const i = rows.indexOf(document.activeElement);
        if (i < 0) return;
        let next = -1;
        if (e.key === "ArrowDown") next = (i + 1) % rows.length;
        else if (e.key === "ArrowUp") next = (i - 1 + rows.length) % rows.length;
        else if (e.key === "Home") next = 0;
        else if (e.key === "End") next = rows.length - 1;
        else if (e.key === "Tab" && e.shiftKey && i === 0) {
          // Tab order reads as if the menu sat under its trigger.
          e.preventDefault();
          trig.focus();
          return;
        } else if (e.key === "Tab" && !e.shiftKey && i === rows.length - 1) {
          // Not prevented: the browser's Tab runs from the refocused
          // trigger, landing on the control after it.
          _viewMenuClose(true);
          return;
        }
        if (next < 0) return;
        e.preventDefault();
        rows[next].focus();
      });
      // RM-1321: focus leaving the trigger + menu pair closes the menu;
      // moving between them keeps it open. A focusout with no related target
      // (window blur, a click on bare page) is left to the click / Escape
      // closers. No refocus: focus stays where it went.
      const onViewMenuFocusOut = (e) => {
        const next = e.relatedTarget;
        if (!next || next === trig || menu.contains(next)) return;
        if (!menu.classList.contains("hidden")) _viewMenuClose(false);
      };
      trig.addEventListener("focusout", onViewMenuFocusOut);
      menu.addEventListener("focusout", onViewMenuFocusOut);
    }
    document.addEventListener("click", (e) => {
      if (menu && !menu.contains(e.target) && e.target !== trig) _viewMenuClose();
    });
    // RM-1067: only an OPEN menu takes the Escape, and it consumes it so
    // the zen exit and the Replay player's release-focus do not also run
    // on the same press. RM-1070: through the shared dispatcher, which
    // picks the topmost open layer.
    registerEscapeLayer({
      name: "view-menu",
      el: () => menu,
      isOpen: () => !!menu && !menu.classList.contains("hidden"),
      close: () => _viewMenuClose(true),
    });
    document.querySelectorAll(".view-menu-item").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        const v = btn.dataset.view;
        // detail 0 is a keyboard activation; see _viewMenuClose.
        _viewMenuClose(e.detail === 0);
        if (v === "auto") {
          _viewSaveManual(null);
          location.hash = "";
        } else {
          _viewSaveManual(v);
          location.hash = "#" + v;
        }
        _viewResolveAndApply();
      });
    });
    // s162: prominent (R) AUTO pill removed. The dropdown's "(R) Auto
     // (clear manual)" item already triggers the same path through the
    // view-menu-item click handler above (data-view="auto" branch).
    window.addEventListener("hashchange", _viewResolveAndApply);
    // S144-U-622: a panel's requestView (lib/state.js) is a manual pick,
    // saved like a view-menu pick so the next no-hash launch keeps it.
    document.addEventListener(VIEW_NAV_EVENT, (e) => {
      const v = e && e.detail && e.detail.view;
      if (!VIEW_IDS.includes(v)) return;
      _viewSaveManual(v);
      _viewResolveAndApply();
    });
    // Initial manual state from localStorage
    _VIEW.manual = _viewFromStorage();
    // Banner buttons
    const accept = document.getElementById("view-banner-accept");
    if (accept) accept.addEventListener("click", () => {
      const target = accept.dataset.target;
      if (target) {
        _viewSaveManual(null);
        location.hash = "#" + target;
        _viewResolveAndApply();
      }
      _viewBannerHide();
    });
    const dismiss = document.getElementById("view-banner-dismiss");
    if (dismiss) dismiss.addEventListener("click", () => {
      _VIEW.bannerDismissed = accept && accept.dataset.target;
      _viewBannerHide();
    });
  }
  function _viewBannerShow(target, text) {
    const b = document.getElementById("view-banner");
    const t = document.getElementById("view-banner-text");
    const accept = document.getElementById("view-banner-accept");
    if (!b || !accept) return;
    if (t) t.textContent = text;
    accept.dataset.target = target;
    b.classList.remove("hidden");
  }
  // S144-U-350: hiding the banner while one of its buttons holds focus
  // (Enter on Switch / dismiss, or a state tick hiding it under a focused
  // button) hands focus to the view menu trigger beside it instead of
  // dropping it to <body>. Checked BEFORE the hide; focus outside the
  // banner is never moved (this runs on every tick). The focus-visible
  // heuristic carries the modality: a keyboard close rings the trigger, a
  // mouse click does not. Guard:
  // tests/snapshot_panels/test_view_banner_focus_return.py.
  function _viewBannerHide() {
    const b = document.getElementById("view-banner");
    if (!b) return;
    const hadFocus = b.contains(document.activeElement);
    b.classList.add("hidden");
    if (!hadFocus) return;
    const t = document.getElementById("view-trigger");
    if (t && t.getClientRects().length > 0) t.focus();
  }
  const _tftViewMemo = newTftViewMemo();  // RM-2238
  // Resolve current view from hash -> manual -> auto, then apply.
  // Also handle the auto-promote banner when manual blocks an urgent
  // auto target.
  function _viewResolveAndApply(latestLcu) {
    // HZ-D1 overlay shell: the in-game overlay window always pins the
    // active-match surface. Hash / manual sticky / auto derivation are
    // all bypassed - the overlay has no nav chrome, so any other view
    // would strand the HUD on a surface overlay.css hides anyway.
    if (document.body.dataset.shell === "overlay") {
      applyView("active-match");
      return;
    }
    const lcu = tftViewLcu(_tftViewMemo,  // RM-2238
      latestLcu || (state.latest && state.latest.lcu) || {}, state.latest, state.mode);
    if (_tftViewMemo.aborted) _VIEW.gameStarted = null;  // a TFT start that came to nothing
    const auto = _viewAutoDerive(lcu, state.mode);
    const hashView = _viewFromHash();
    let manual = hashView || _VIEW.manual;
    // s209: auto-clear a stale manual game-state selection whenever the
    // auto-derived view is ALSO a game-state surface (lobby / champ-select
    // / active-match / last-match). Pre-s209 only the in-game surfaces
    // triggered the clear, which left operators stuck on a stale "lobby"
    // manual when phase advanced to ChampSelect - they saw the SWITCH
    // banner instead of the actual CS page. hashView (?#lobby etc) wins
    // since it's URL-level.
    //
    // Sticky-allowed during in-game: session / history / replay /
    // user-builds / settings / dev. The operator may intentionally
    // pull these up mid-game to check past stats or tweak settings;
    // those aren't in _staleManual so they stay sticky.
    const _midFlight = (auto === "lobby"
                      || auto === "champ-select"
                      || auto === "active-match"
                      || auto === "last-match");
    const _staleManual = (manual === "home" || manual === "lobby"
                       || manual === "champ-select"
                       || manual === "active-match"
                       || manual === "last-match");
    // A hash pointing at a *game-state* surface (e.g. #lobby set by the
    // Home Find-Match route at the lcuCmd callsite, or a menu-nav to
    // lobby) is itself stale once the live game advances to a DIFFERENT
    // game-state surface. The s209 stale-manual clear used to bail
    // whenever ANY hash was present (`!hashView`), which froze the
    // operator on #lobby through the whole lobby->champ-select->active-
    // match flow - the urgent-promote banner showed but it never auto-
    // switched. Treat a stale game-state hash like a stale manual: clear
    // it AND the URL hash so the flow auto-advances. Non-game-state
    // hashes (#settings/#history/#replay/#session/#user-builds) stay
    // sticky exactly as before - the operator pulled those up on purpose.
    const _hashIsStaleGameState = !!hashView && hashView !== auto
                      && (hashView === "home" || hashView === "lobby"
                          || hashView === "champ-select"
                          || hashView === "active-match"
                          || hashView === "last-match");
    if (_midFlight && _staleManual && (!hashView || _hashIsStaleGameState)) {
      _viewSaveManual(null);
      if (_hashIsStaleGameState) { try { location.hash = ""; } catch (_) {} }
      _VIEW.bannerDismissed = null;
      manual = null;
    }
    if (manual) {
      // Manual sticky - apply it
      applyView(manual);
      // Banner if auto wants to promote to an urgent target we're not on
      if (_viewIsUrgent(auto) && auto !== manual && auto !== _VIEW.bannerDismissed) {
        let urgentLead = "Game in progress";
        if (auto === "lobby" || auto === "champ-select") urgentLead = "Champ Select active";
        _viewBannerShow(auto,
          urgentLead + " - switch to " + (VIEW_LABELS[auto] || auto) + "?");
      } else {
        _viewBannerHide();
      }
    } else {
      _VIEW.bannerDismissed = null;
      applyView(auto);
      _viewBannerHide();
    }
  }



  // -- WHAT WENT view (aftergame Map State replacement) --------------



  // don't collapse. No hits on the main render path.
  function showKdaBurst(kind) {
    const burst = document.createElement("span");
    burst.className = "kda-burst kda-burst-" + kind;
    burst.textContent = kind === "kill" ? "KILL" : kind === "assist" ? "ASSIST" : "DEATH";
    // Anchor inside the KDA element so position:absolute is relative to it.
    kdaEl.appendChild(burst);
    requestAnimationFrame(() => burst.classList.add("show"));
    setTimeout(() => burst.remove(), 1600);
  }

  // S144-U-983: the header pills write words and classes only on change (a
  // same-value write is still a mutation every tick; classList.toggle with a
  // force argument is a no-op when the class is already where it should be).
  const _putText = (n, w) => { w = String(w); if (n.textContent !== w) n.textContent = w; };
  const _putClass = (n, c) => { if (n.className !== c) n.className = c; };
  // S144-U-985: what the #self-spells pair last drew (see renderHeader).
  let _selfSpellsSig = null;

  function renderHeader(p) {
    // In lobby / matchmaking / champ-select / aftergame (state.mode === "client")
    // there's no live game; in-game pills (CS/KDA/level/gold/vision/ult/game-time)
    // would just show stale values from the prior game. Hide the lot and return.
    // Exception: keep KDA visible in aftergame so the operator can review the
    // just-finished match - but blank the in-game-only pills.
    // Hide in-game pills whenever the operator-facing surface isn't an
    // in-game view. The active view is the most reliable signal -
    // state.mode can be "sr" with empty lcu (live LCU not forwarding
    // lobby data), and lcu.phase can be undefined for the same reason,
    // but if the operator is on the lobby/home/session/etc view they
    // never want WIN% / ZOI / CS / vision / game-time pills cluttering
    // the header.
    const _activeView = (_VIEW && _VIEW.current) || null;
    // s219: last-match is now the Post Game Review page (operator
    // doesn't want live in-game pills cluttering the header there).
    // Only active-match is treated as in-game for the pill-visibility
    // gate. View-router still recognises last-match elsewhere.
    const _isInGameView = (_activeView === "active-match");
    if (state.mode === "client" || !_isInGameView) {
      const inGamePills = [
        "lvl-pill", "vis-pill", "cs-pill",
        // s162: hide WIN% + ZOI + game-time in pre-game per operator.
        "win-pill", "zone-pill", "game-time",
      ];
      for (const id of inGamePills) {
        const e = el(id);
        if (e) e.classList.toggle("hidden", true);
      }
      if (gameTime) _putText(gameTime, "");
      // S144-U-1004: between games the held live clock is forgotten, so the
      // next game's first clock-less tick never shows the last game's time.
      if (state.mode === "client") amForgetHeldGameClock();
      // S144-U-999: this return skipped the title line at the end, so off
      // Active Match the tab kept its last in-game words ("RC . Jinx . SR .
      // 5:30") while the clock moved on and the header beside it showed no
      // clock. The tab now reads setMode's mode baseline here, written only
      // when its words change. Guard: tests/snapshot_panels/
      // test_tab_title_off_active_match_s144u999.py.
      const _offTitle = "RC \u00b7 " + (state.mode || "client").toUpperCase();
      if (document.title !== _offTitle) document.title = _offTitle;
      return;
    }
    // S144-U-726: the live feed's clock first (the overlay's source), the
    // coach's seconds second - a TFT coach row's game_time_s is its last
    // advice write and read 17:54 beside the game's 18:06. One order with
    // the Active Match subtitle (active_match.js amGameClockSeconds).
    // S144-U-991: the words are kept in _clock so the tab title below names
    // the same clock as the pill.
    // S144-U-1004: held per mode, so a tick whose live summary is empty (a
    // relay stall) never runs the clock back to the coach's last write.
    const _gts = amHeldGameClockSeconds(p, state.latest && state.latest.liveclient, state.mode);
    let _clock = null;
    if (_gts !== null) {
      _clock = _fmtMMSS(_gts);
    } else if (p.game_time != null) {
      _clock = safe(p.game_time);
    } else if (typeof p.game_time_s === "number") {
      _clock = _fmtMMSS(p.game_time_s);  // non-finite: "-"
    }
    // S144-U-1003: the off-view branch above blanks the pill and adds
    // .hidden; back on Active Match the pill is the clock or its static "-"
    // placeholder (a live TFT row has no clock and read as an empty box
    // until a reload), and the shown pill drops .hidden (a no-op toggle
    // when absent, so no mutation). Guard: tests/snapshot_panels/
    // test_header_clock_pill_on_return_s144u1003.py.
    const _gtPill = el("game-time");
    if (_gtPill) _gtPill.classList.toggle("hidden", false);
    if (_clock !== null) _putText(gameTime, _clock);
    else if (gameTime && gameTime.textContent === "") _putText(gameTime, "-");
    const lvlPill = el("lvl-pill"), lvlVal = el("lvl-val");
    const visPill = el("vis-pill"), visVal = el("vis-val");
    if (lvlPill && lvlVal) {
      if (typeof p.level === "number") {
        _putText(lvlVal, p.level);
        lvlPill.classList.toggle("hidden", false);
        // Power-spike highlight at 6, 11, 16 (classic caster/tank spikes).
        // RM-2164: never in a distributed build (Overwolf bars power-spike alerts).
        lvlPill.classList.toggle("spike", !isDistribution()
          && (p.level === 6 || p.level === 11 || p.level === 16));
      } else lvlPill.classList.toggle("hidden", true);
    }
    if (visPill && visVal) {
      if (typeof p.vision_score === "number") {
        _putText(visVal, p.vision_score);
        visPill.classList.toggle("hidden", false);
      } else visPill.classList.toggle("hidden", true);
    }
    // RM-2164: the own-ult cooldown pill is deleted (no producer ever fed it,
    // and an ultimate timer is the forbidden class).
    const csPill = el("cs-pill"), csVal = el("cs-val");
    if (csPill && csVal) {
      if (typeof p.cs === "number" || typeof p.minions_killed === "number") {
        const cs = Math.round(p.cs ?? p.minions_killed);
        // S144-U-983: one write of the final words (the bare count used to
        // be written first and replaced by the CS/m words in every tick).
        let csText = String(cs);
        csPill.classList.toggle("hidden", false);
        // CS/m suffix when we have a game clock. ~7-8 CS/m is solid mid-game.
        if (typeof p.game_time_s === "number" && p.game_time_s > 60) {
          const cspm = (cs / (p.game_time_s / 60));
          csText = cs + " \u00b7 " + cspm.toFixed(1) + "/m";
          // Color-code by benchmark.
          _putClass(csPill, "cs-pill cs-" + (
            cspm >= 8 ? "excellent" :
            cspm >= 6 ? "good" :
            cspm >= 4 ? "fair" : "low"
          ));
        }
        _putText(csVal, csText);
      } else csPill.classList.toggle("hidden", true);
    }
    // Mode-sensitive visibility: KDA/CS are hidden in TFT (no individual
    // K/D/A + creep score in that mode).
    const isTft = state.mode === "tft";
    kdaEl.classList.toggle("hidden", isTft);
    if (isTft && csPill) csPill.classList.toggle("hidden", true);
    let kdaRatioClass = "";
    if (p.kda != null) {
      // KDA pill shows only the raw x/y/z. Ratio is still computed for
      // color class (carry/even/struggle) but no longer rendered as text -
      // the color communicates performance band at a glance.
      const m = /^(\d+)\/(\d+)\/(\d+)$/.exec(safe(p.kda));
      if (m) {
        const K = +m[1], D = +m[2], A = +m[3];
        const r = D === 0 ? (K + A) : (K + A) / D;
        kdaRatioClass = r >= 3 ? "kda-carry" : r >= 1.5 ? "kda-even" : "kda-struggle";
      }
      const newText = safe(p.kda);
      if (kdaEl.textContent !== newText && kdaEl.textContent !== "-") {
        // Diff prior vs new K/D/A to decide which event fired.
        const mPrev = /(\d+)\/(\d+)\/(\d+)/.exec(kdaEl.textContent);
        const mNext = /(\d+)\/(\d+)\/(\d+)/.exec(newText);
        let evt = null;
        if (mPrev && mNext) {
          if (+mNext[1] > +mPrev[1]) evt = "kill";
          else if (+mNext[2] > +mPrev[2]) evt = "death";
          else if (+mNext[3] > +mPrev[3]) evt = "assist";
        }
        kdaEl.classList.remove("kda-flash", "kda-evt-kill", "kda-evt-assist", "kda-evt-death");
        void kdaEl.offsetWidth;
        kdaEl.classList.add("kda-flash");
        if (evt) kdaEl.classList.add("kda-evt-" + evt);
        if (evt) showKdaBurst(evt);
      }
      _putText(kdaEl, newText);
      // Apply KDA ratio band class (S144-U-983: toggles, so a kept band is not re-written).
      for (const c of ["kda-carry", "kda-even", "kda-struggle"]) kdaEl.classList.toggle(c, c === kdaRatioClass);
    }
    // Live win probability pill - hidden if state doesn't provide it.
    // S144-U-702: only a finite 0..100 value is a win probability (the
    // producer, calc_win_pct, clamps to 5..95); anything else - absent,
    // null, a string, 9999, -42 - puts the pill back to its boot
    // placeholder ("-", no band). The static-pill rule keeps a .hidden pill
    // on screen, so the old else-branch left a stale "58%" and its band.
    const winPill = el("win-pill");
    const winVal = el("win-pct-val");
    if (winPill && winVal) {
      const wp = p.win_pct;
      if (typeof wp === "number" && Number.isFinite(wp) && wp >= 0 && wp <= 100) {
        const v = Math.round(wp);
        _putText(winVal, v + "%");
        // AUDIT 2026-04-28 (proposal 3.5): 5-band gradient instead of 4
        // so a 26% loss reads visibly different from a 12% loss.
        // S144-U-983: the band className also drops .hidden (no separate remove).
        _putClass(winPill, "win-pill win-" + (
          v >= 70 ? "strong" :   // green
          v >= 55 ? "lead"   :   // lime
          v >= 45 ? "even"   :   // amber
          v >= 30 ? "behind" :   // orange
                    "losing"      // red
        ));
      } else {
        _putText(winVal, "-");
        _putClass(winPill, "win-pill hidden");
      }
    }

    // (2026-07-04) HP/MP bar + gold writers removed with header row 2 -
    // the elements no longer exist; p.hp_pct / p.mp_pct / p.gold stay in
    // the payload for the overlay HUD + active-match surfaces.
    // Round 45: live champion from state payload overrides the fallback.
    if (p.champion) setChampionPill(p.champion, "live");
    // Render user's own summoner spells from ally_spells[my-champion].
    // Always-visible per the static-pill rule: when no spell data is
    // available (client mode, pre-game, unknown champion), render two
    // placeholder cells labelled "D" and "F" so the slot stays occupied
    // and positionally stable.
    const selfSpellsEl = el("self-spells");
    const selfSpellsData = (p.ally_spells || {})[p.champion];
    // Skip the DOM build entirely when the slot is hidden by CSS - the
    // header `display: none !important` rule kills layout/paint anyway,
    // but every coach tick was still creating + destroying spell cells
    // that never rendered. Cheap getComputedStyle check on a stable
    // element is fine here (we don't iterate it).
    // S144-U-985: when shown, the pair is rebuilt only when what it draws
    // changes (champion, spell names, resolved icon, DDragon version). The
    // per-tick innerHTML rebuild re-fetched both icons every tick
    // (Cache-Control no-store) and threw away the cooldown ticker's
    // .on-cd / .cd-label / title paint (map_state.js _tickSpellCooldowns)
    // until its next 1 s pass, so a spell on cooldown blinked to ready.
    const selfSpellsShown = !!selfSpellsEl && getComputedStyle(selfSpellsEl).display !== "none";
    // classList.remove rewrites the class attribute even when the class is
    // absent, so it runs only when .hidden is really there.
    if (selfSpellsShown && selfSpellsEl.classList.contains("hidden")) {
      selfSpellsEl.classList.remove("hidden");
    }
    const selfSpellsSig = !selfSpellsShown ? null
      : (selfSpellsData && selfSpellsData.length)
        ? JSON.stringify([p.champion, (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION,
          selfSpellsData.slice(0, 2).map(s => {
            const sname = typeof s === "string" ? s : (s && s.spell);
            const spell = _resolveSpell(sname);
            return [sname, spell ? spell.img : "", spell ? spell.name : ""];
          })])
        : "placeholder";
    if (selfSpellsShown && _selfSpellsSig !== selfSpellsSig) {
      _selfSpellsSig = selfSpellsSig;
      selfSpellsEl.innerHTML = "";
      if (selfSpellsData && selfSpellsData.length) {
        selfSpellsData.slice(0, 2).forEach(s => {
          const sname = typeof s === "string" ? s : (s && s.spell);
          const spell = _resolveSpell(sname);
          const cell = document.createElement("span");
          cell.className = "self-spell";
          cell.dataset.cdKey = _spellKey(p.champion, sname);
          if (spell) {
            const img = document.createElement("img");
            img.src = `/data/ddragon/${(ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION}/img/spell/${spell.img}`;
            img.alt = spell.name;
            cell.title = spell.name;
            cell.appendChild(img);
            const cdLabel = document.createElement("b");
            cdLabel.className = "cd-label";
            cell.appendChild(cdLabel);
          } else {
            cell.textContent = (sname || "?")[0];
          }
          selfSpellsEl.appendChild(cell);
        });
      } else {
        // D / F placeholders - matches League's default hotkey convention
        // for summoner spells so the reader's mental model is consistent.
        ["D", "F"].forEach(letter => {
          const cell = document.createElement("span");
          cell.className = "self-spell placeholder";
          cell.textContent = letter;
          cell.title = `summoner ${letter} - no data`;
          selfSpellsEl.appendChild(cell);
        });
      }
    }
    // Dynamic page title - mode + champion, falls back to mode-only.
    // S144-U-991: the clock is the header pill's own words (_clock above);
    // the title used to read the coach's raw p.game_time string, so an SR or
    // Arena coach (game_time_s only) left the tab with no clock and an ARAM
    // row named the coach's last write beside a newer live clock. It is
    // written only when its words change: each document.title assignment
    // replaces the <title> text node even when the words are the same.
    const modeTag = (state.mode || "").toUpperCase();
    const parts = ["RC"];
    if (p.champion) parts.push(p.champion);
    if (modeTag) parts.push(modeTag);
    if (_clock && _clock !== "-") parts.push(_clock);
    const _title = parts.join(" \u00b7 ");
    if (document.title !== _title) document.title = _title;
  }

  // Round 45: champion-pill fallback. When live-client isn't populating
  // p.champion, the Phase 3 supervisor's /api/locked-champion endpoint
  // probes LCU -> match_db -> recent user-notes. Poll every 15s.
  const champPill = el("champion-pill");
  let championPillState = { name: null, source: null };


  // S144-U-986: the pill is written only when what it draws changes.
  // renderHeader calls this on every /api/state tick and the fallback
  // poller every 15 s; each call used to rebuild the portrait <img> and
  // name <span> and re-set class and title, so the portrait was a new
  // request every tick under Cache-Control no-store (an <img> loads even
  // while the pill is display:none). _champPillSig is the drawn content
  // (name, resolved id, DDragon version); class and title are change-only.
  let _champPillSig = null;
  function _putChampPillLook(cls, title) {
    if (champPill.className !== cls) champPill.className = cls;
    if (champPill.title !== title) champPill.title = title;
  }
  function setChampionPill(name, source) {
    if (!champPill) return;
    if (!name) {
      if (champPill.firstElementChild || champPill.textContent !== "-") {
        champPill.textContent = "-";
      }
      _putChampPillLook("champion-pill stale", "champion - none identified");
      championPillState = { name: null, source: null };
      _champPillSig = null;
      return;
    }
    // Don't downgrade a live read to a fallback.
    if (championPillState.source === "live" && source !== "live"
        && championPillState.name === name) return;
    const cid = _resolveChampId(name);
    const sig = JSON.stringify([name, cid || "", cid ? CHAMPS.version : ""]);
    if (sig === _champPillSig && champPill.querySelector(".champ-name")) {
      _putChampPillLook("champion-pill" + (source === "live" ? "" : " fallback"),
                        `champion - via ${source}`);
      championPillState = { name, source };
      return;
    }
    _champPillSig = sig;
    champPill.innerHTML = "";
    if (cid) {
      const img = document.createElement("img");
      img.className = "champ-portrait";
      img.src = `/data/ddragon/${CHAMPS.version}/img/champion/${cid}.png`;
      img.alt = name;
      img.onerror = () => { img.remove(); };
      champPill.appendChild(img);
    }
    const label = document.createElement("span");
    label.className = "champ-name";
    // Display-name sanitiser: strip apostrophes (K'Sante -> KSante, Kai'Sa
    // -> KaiSa) and keep only the first token of " & " compounds
    // (Nunu & Willump -> Nunu). Internal `name` is unchanged; only the
    // rendered label shortens so the pill width can be sized for a more
    // reasonable max like "Renata Glasc" / "Twisted Fate" (12 chars).
    label.textContent = String(name)
      .split(/\s*&\s*/)[0]
      .replace(/[''`]/g, "")
      .trim();
    champPill.appendChild(label);
    _putChampPillLook("champion-pill" + (source === "live" ? "" : " fallback"),
                      `champion - via ${source}`);
    championPillState = { name, source };
  }
  // S144-U-653: the ask below is bounded and latched. It used to be a bare
  // fetch whose failure was swallowed, so a hung ask stayed pending for
  // good while every 15 s tick started another behind it; a failed, hung
  // or unparseable answer left the "via <source>" title as if just
  // confirmed; a non-string champion was painted as text ("42",
  // "[object Object]"); an answered "no champion" kept the last fallback
  // name; and an answer landing after a live read replaced the live pill.
  // Now the ask (and its body read) is aborted after
  // CHAMPION_FALLBACK_TIMEOUT_MS, one ask is out at a time, a failed, hung
  // or malformed answer keeps the last known name (already styled as a
  // fallback) and says so in the title, an answered no-champion clears a
  // fallback pill, and a live pill is never touched by this poller.
  // Its own constant, not STATE_POLL_TIMEOUT_MS: that one is declared far
  // below and the first call here runs before it is initialised.
  const CHAMPION_FALLBACK_TIMEOUT_MS = 8000;
  let askingChampionFallback = false;
  function _championPillIsLive() {
    return championPillState.source === "live" && !!championPillState.name;
  }
  function markChampionFallbackUnavailable() {
    if (!champPill || _championPillIsLive()) return;
    const title = championPillState.name
      ? `champion - via ${championPillState.source} - last known, ` +
        "fallback unavailable - retrying"
      : "champion fallback unavailable - retrying";
    if (champPill.title !== title) champPill.title = title;
  }
  async function refreshChampionFallback() {
    // Only fetch if we don't already have a live-driven champion name,
    // OR the current pill is empty.
    if (_championPillIsLive()) return;
    if (askingChampionFallback) return;
    askingChampionFallback = true;
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    const timer = ctl
                ? setTimeout(() => ctl.abort(), CHAMPION_FALLBACK_TIMEOUT_MS)
                : null;
    try {
      const resp = await fetch("/api/locked-champion",
                               ctl ? { signal: ctl.signal } : undefined)
        .then(releaseUnlessOk);  // RM-2174
      if (!resp.ok) { markChampionFallbackUnavailable(); return; }
      const data = await resp.json();
      // A live read that landed while this ask was out wins.
      if (_championPillIsLive()) return;
      if (!data || typeof data !== "object" || Array.isArray(data)) {
        markChampionFallbackUnavailable();
        return;
      }
      const champ = data.champion;
      if (champ === null || champ === undefined || champ === "") {
        setChampionPill(null);
        return;
      }
      if (typeof champ !== "string" || !champ.trim()) {
        markChampionFallbackUnavailable();
        return;
      }
      const src = (typeof data.source === "string" && data.source.trim())
                ? data.source.trim() : "fallback";
      setChampionPill(champ.trim(), src);
    } catch (_) {
      markChampionFallbackUnavailable();
    } finally {
      if (timer !== null) clearTimeout(timer);
      askingChampionFallback = false;
    }
  }
  setInterval(refreshChampionFallback, 15000);
  refreshChampionFallback();     // kick one immediately

  // -- State dispatcher ------------------------------------------------
  function onState(env) {
    const p = env.payload || {};
    state.latest[env.mode] = p;
    noteLiveFeed(state.latest);  // S144-U-1005: before any renderer asks the B4 gate

    // Record the /api/state mode_key + when we saw it. mode_key is the
    // canonical preflip/in-game resolver (build_state.resolve_mode_key +
    // cs_retention); onHealth defers to it so a raw-health "client" can't
    // flap body[data-mode] during ARAM/Arena-lobby preflip.
    state.lastStateMode = env.mode || "";
    state.lastStateModeTs = Date.now();

    // 2026-04-26: faster mode-switch - onState envelopes carry the source
    // mode in env.mode (mode_key from /api/state). Previously mode flipped
    // ONLY on the next health envelope (~5s gap from MetricsCache cadence).
    // Treating env.mode as authoritative for in-game tags shaves 3-5s off
    // every game-start and game-end transition. Health envelope still
    // wins for "client" since some early-state envelopes can carry stale
    // file modes during transitions.
    if (env.mode && env.mode !== state.mode &&
        ["aram","arena","brawl","sr","tft"].includes(env.mode)) {
      setMode(env.mode);
    }

    // Decide which mode's coaching data drives the panels.
    // Priority: tft > aram > arena > brawl > sr > client
    const mode = state.mode;
    const fileMode = env.mode;
    const driveNow = (
      (mode === "game" && (fileMode === "aram" || fileMode === "arena" ||
                            fileMode === "brawl" || fileMode === "sr" ||
                            fileMode === "tft")) ||
      fileMode === mode
    );
    if (!driveNow && !(fileMode === "sr" && state.latest.sr)) {
      // Still log it.
      logLine(env.source, safe(p.action) || "(state update)");
      return;
    }

    _hdrLastPayload = p;  // S144-U-1000
    renderHeader(p);
    renderRightNow(p);
    renderCoachChoices(state.latest || p);
    renderLead(state.latest || p);
    renderCallouts(state.latest || p);
    renderItemBuild(p);
    renderAugmentReco(p);
    renderMinimap(p);
    // s159: feed the Active Match scaffold on every state envelope so
    // the pane stays current when the view is active. Cheap pass - the
    // module's render is null-safe when DOM nodes are missing. lcuPhase
    // is left out of ctx for step 1; the state envelope carries the
    // per-mode coach payload only, not the full /api/state lcu block.
    // Item 188 (2026-05-25): UI scale v2.1 pages #11/12/13 audit ritual
    // mock fixture short-circuit. When body.dataset.uiMock === "1" AND
    // ?mode=<sr|aram|arena> is present, render the local Active Match
    // fixture instead of the live state envelope so the per-mode audit
    // captures stand on authored coach + liveclient + cooldowns data
    // even when the operator is between games.
    if (_amIsMock() && _amMockUrl()) {
      // S144-U-484: one renderer list (_amMockDispatch) for this branch, the
      // fixture landing re-fire and the #active-match view-change kick.
      if (!_amMockDispatch()) {
        _amMockLoad();  // .then re-fires the dispatch on landing
        renderActiveMatch({}, { mode: "", lcuPhase: "", liveclient: null });
      }
    } else {
      // S144-U-1006: the panels draw from the held block, so one empty tick
      // never blinks them.
      const lcRaw = (state.latest && state.latest.liveclient) || null;
      const lcNow = liveFeedBlock(state.latest);
      renderActiveMatch(p, {
        mode: state.mode,
        // RM-2238: an unnamed TFT match; S144-U-1007: a blank phase mid-game is a blink
        lcuPhase: tftMatchUnnamed(_tftViewMemo, (state.latest.lcu || {}).phase, state.latest, state.mode)
          ? "InProgress" : liveMatchPhase(state.latest),
        // S144-U-899: the queue id names a folded game between games.
        queueId: lcuQueueId(state.latest && state.latest.lcu),
        // UX-2 (2026-05-20): thread the raw liveclient block so the
        // active_match build pane can render per-enemy threat donuts
        // sourced from /api/damage-mix. Null-safe; renderActiveMatch
        // skips the THREATS strip when liveclient is missing/empty.
        liveclient: lcNow,
        feedHeld: lcNow !== lcRaw,
      });
      // ARAM balance-adjustment grid (aram_balance.js): renders Riot's
      // per-champion ARAM modifiers for self + ally + enemy. Self-gated
      // on ARAM mode; hides itself in every other mode. p carries the
      // operator's champion slug; liveclient carries the roster.
      renderAramBalance(p, {
        mode: state.mode,
        liveclient: lcNow,
      });
      // HZ-D1 Phase 4: overlay-only DS fight-model pane. Live envelope
      // p carries champion/level/items; mode is the rc mode string.
      // Self-gated on body[data-shell="overlay"] - no-op on the 1920
      // dashboard.
      renderOverlayDsControls(p, { mode: state.mode });
      // Slice 4b (2026-06-28): the API-backed stats mini-panel rides the
      // overlay-gated dispatch off the live block. Self-gates on
      // body[data-shell="overlay"] - no-op on 1920.
      // Riot compliance 2026-08-11: the enemy summoner-spell tap-tracker and the
      // ultimate power-spike cue were REMOVED here. Riot's third-party rules ban
      // tracking enemy summoner-spell cooldowns and any notification that a power
      // spike has hit. Do not reinstate either; see docs/OVERLAY_COMPLIANCE_PLAN.md.
      renderStatsPanel(lcNow, { mode: state.mode });
      // RC Overlay Doctrine w-mmrect (ZOI foundation): the settings-driven
      // minimap outline box rides the same overlay-gated dispatch off the
      // top-level minimap_rect (game.cfg-derived). Null-safe; hides off the
      // overlay shell / out of a minimap mode.
      renderMinimapRect((state.latest && state.latest.minimap_rect) || null);
      // ZOI w-mmrect fill (item 567 slice 3): the influence shading rides the
      // same overlay-gated dispatch off the top-level zoi block. Null-safe;
      // clears off the overlay shell / out of a ZOI mode.
      renderMinimapZoi((state.latest && state.latest.zoi) || null);
      // QA4: objective respawn chips off the same liveclient block
      // (lc.objective_events + lc.game_time_s). Null-safe; hides when no respawn.
      renderObjectiveChips(lcNow);
      // OQ16: peripheral objective gauge cluster rides the same overlay-gated
      // dispatch off mode_key + the liveclient block. Null-safe; hides
      // entirely outside a live SR game.
      renderObjectiveGauges({
        mode: state.mode,
        liveclient: lcNow,
      });
      // NEXT BUY: gold-to-next-DS-item + the free trinket upgrade nudge, off
      // the same liveclient block (gold + sr_items + owned_items +
      // game_time_s). Null-safe; hides outside a live game with a build path.
      renderNextBuy({ liveclient: lcNow });
    }
    // s164: re-fire champ-select view on every state envelope when it's
    // active. lcu envelopes are one-shot from FakeSocket, so a render
    // that bailed on !CHAMPS.ready (champion-name index loads async)
    // would never re-run otherwise. State ticks every 2s - fine.
    if (_VIEW.current === "champ-select") renderChampSelectView(_csResolveLcu());
    renderStats(p);
    renderGameSense(p);
    renderDigest(p);
    maybeRefreshAdaptation(p);
  }

  function onHealth(env) {
    const p = env.payload || {};
    // Prefer a specific mode tag (aram_mode, tft_mode etc.) when present.
    let tag = "client";
    if (p.aram_mode)     tag = "aram";
    else if (p.arena_mode) tag = "arena";
    else if (p.brawl_mode) tag = "brawl";
    else if (p.tft_mode)   tag = "tft";
    else if (p.has_game)   tag = "sr";
    else                   tag = (p.mode || "client").toLowerCase();
    // The health envelope's mode flags are NOT a reliable mode authority:
    // the WS /push health mirror (file_ingest) can fail/lag in the :8891
    // supervisor and /api/health is never preflip-mirrored, so during
    // ARAM/Arena-lobby + champ-select preflip onHealth computes "client"
    // while onState correctly carries the preflip mode_key. Both write
    // body[data-mode] on independent cadences -> it flaps aram<->client and
    // every mode-gated surface (the mode pill + the panel titles;
    // formerly also the row-2 header pills) flickered on/off every
    // cycle, on all views (shared header). /api/state.mode_key is the canonical
    // resolver - defer the "client" downgrade to it whenever onState
    // recently asserted a preflip/in-game mode. The staleness window
    // still lets a genuine return-to-client through once /api/state
    // stops asserting a game (its mode_key resolves to "client" too).
    if (tag === "client"
        && ["aram", "arena", "brawl", "sr", "tft"].includes(state.lastStateMode)
        && (Date.now() - (state.lastStateModeTs || 0)) < 8000) {
      logLine("health",
        `pid=${p.pid} alive=${p.alive} mode=client(deferred\u2192${state.lastStateMode}) reload_ok=${p.last_reload_ok}`);
      return;
    }
    // RM-897: a TFT ui_mock audit page has no game behind it, so every
    // health envelope (the 2 s HTTP fallback poll, the WS mirror) reports
    // "client" and would undo the fixture's setMode("tft") stamp within
    // seconds, painting the BUILD widget again. Hold the fixture's mode.
    if (tag === "client" && _amIsMock() && _amMockData && _amMockData.mode === "tft") {
      logLine("health",
        `pid=${p.pid} alive=${p.alive} mode=client(held tft: ui_mock) reload_ok=${p.last_reload_ok}`);
      return;
    }
    setMode(tag);
    logLine("health", `pid=${p.pid} alive=${p.alive} mode=${tag} reload_ok=${p.last_reload_ok}`);
  }

  // -- Staleness sweep -------------------------------------------------
  // S144-U-978: the sweep runs every 500 ms but a label's words change at
  // most once a second, so every write is made only when it changes
  // something. A textContent or className set with the same value still
  // swaps the text node / queues a class record for every observer on the
  // page (the overlay field's among them, S144-U-977), and classList.remove
  // followed by add() of the class just removed flipped a stale panel's
  // class away and back twice a second. classList.toggle(name, force) runs
  // no update when the class is already where force puts it.
  function _setStalenessLabel(elm, text, cls) {
    if (elm.textContent !== text) elm.textContent = text;
    if (elm.className !== cls) elm.className = cls;
  }
  function applyStaleness() {
    const now = Date.now() / 1000;
    for (const [panelKey, elm, rootElm] of [
      ["right_now",  RN.staleness, RN.root],
      ["item_build", IB.staleness, IB.root],
      // S144-U-264 / S144-U-265: the never-rendered Map State shell's and
      // NEXT panel's rows are retired.
    ]) {
      const touched = state.lastTouch[panelKey];
      let klass = "";
      let text = "-";
      if (touched) {
        const age = Math.round(now - touched);
        const c = CADENCE[panelKey];
        klass = "fresh";
        if (age >= c.severe) klass = "severe";
        else if (age >= c.stale) klass = "stale";
        text = age + "s";
      }
      rootElm.classList.toggle("stale", klass === "stale");
      rootElm.classList.toggle("severe", klass === "severe");
      _setStalenessLabel(elm, text, klass ? "staleness " + klass : "staleness");
    }
  }
  setInterval(applyStaleness, 500);

  // -- Adaptation panel (fetches /api/adaptation on state change) ------
  //
  // S144-U-645: both fetches run through web/js/lib/guarded_fetch.js. Both
  // routes are proxied to the agents supervisor (:8890), so a supervisor
  // that is down answers 502 on every ask. Before, each fetch held ONE
  // module-wide in-flight flag, cleared only when the request answered, and
  // the only asker is the state handler (one call per state tick):
  //   - a request that never answered pinned the flag for the page life
  //     ("fetching..." and "-" for good, champion changes included);
  //   - a failed answer asked nobody again on a quiet page, and a busy page
  //     re-asked it on every 2 s tick with no back-off;
  //   - a champion change while a request was in flight was dropped, and the
  //     old champion's answer painted when it landed.
  // Now each key (champion|mode|enemies; the trending mode) is guarded on
  // its own: a hung request fails after 15 s, a failed key is held off for
  // 15 s and then asked again by the fetch itself (at most 3 in a row), and
  // an answer for a key the page no longer wants is dropped (want*).
  const ADAPT = {
    lastKey: "",             // dedupe requests when the same (champ, mode) repeats
    fetchedAt: 0,
    wantKey: "",             // the key the page asked for last
    wantArgs: null,          // its [champion, modeTag, enemies], for a retry
  };
  const TRENDS = {
    lastMode: "",
    fetchedAt: 0,
    wantMode: "",
    wantTag: "",
  };
  const _adaptGuard = createGuardedFetch();
  const _trendsGuard = createGuardedFetch();

  function renderTrendEntry(e) {
    const sign = e.delta >= 0 ? "+" : "";
    return `${e.champion} ${sign}${e.delta.toFixed(2)}`;
  }

  function renderStreaks(data) {
    if (!AD.streaksHot || !AD.streaksCold) return;
    if (!data || (!data.hot?.length && !data.cold?.length)) {
      AD.streaksHot.innerHTML = '<span class="dim">(no recent-window sample yet)</span>';
      AD.streaksCold.textContent = "";
      return;
    }
    AD.streaksHot.textContent = (data.hot || []).map(renderTrendEntry).join("  \u00b7  ")
      || '(none)';
    AD.streaksCold.textContent = (data.cold || []).map(renderTrendEntry).join("  \u00b7  ")
      || '(none)';
  }

  async function fetchTrending(modeTag) {
    const modeMap = {
      sr: "sr_ranked", aram: "aram", arena: "arena",
      brawl: "brawl", tft: "aram", client: "aram",
    };
    const mode = modeMap[modeTag] || "aram";
    TRENDS.wantMode = mode;
    TRENDS.wantTag = modeTag;
    // Only refetch when mode changes or more than 30s old.
    if (mode === TRENDS.lastMode && Date.now() - TRENDS.fetchedAt < 30000) return;
    // S144-U-645: a failed answer leaves the prior render in place; the
    // guard asks again after its back-off (see ADAPT above).
    _trendsGuard.get(
      mode,
      `/api/trending?mode=${mode}&n=3`,
      () => true,
      (data) => {
        if (mode !== TRENDS.wantMode) return;   // a left mode's late answer
        TRENDS.lastMode = mode;
        TRENDS.fetchedAt = Date.now();
        renderStreaks(data);
      },
      () => fetchTrending(TRENDS.wantTag),
    );
  }

  function formatCounterLine(c) {
    const sign = c.delta >= 0 ? "+" : "";
    const pct = (c.delta * 100).toFixed(0);
    let line = `vs ${c.opponent}  ${sign}${pct}%  (n=${c.sample}, observed ${(c.observed_wr*100).toFixed(0)}%)`;
    if (c.kda_ratio != null && c.kda_delta != null && Math.abs(c.kda_delta) >= 0.3) {
      const ksign = c.kda_delta >= 0 ? "+" : "";
      line += `  \u00b7  KDA ${c.kda_ratio.toFixed(2)} (${ksign}${c.kda_delta.toFixed(2)})`;
    }
    return line;
  }

  function renderAdaptation(data) {
    const adaptPanel = document.querySelector(".panel-adaptation");
    if (!data || !data.present) {
      AD.status.textContent = "no data";
      AD.status.className = "counter";
      AD.champ.textContent = data && data.champion ? data.champion : "-";
      AD.baseline.textContent = "-";
      AD.recent.textContent = "-";
      if (AD.kda) AD.kda.textContent = "-";
      AD.counters.textContent = "-";
      if (adaptPanel) adaptPanel.classList.add("adapt-empty");
      return;
    }
    if (adaptPanel) adaptPanel.classList.remove("adapt-empty");
    AD.status.textContent = `${data.games_played} game${data.games_played === 1 ? "" : "s"}`;
    AD.champ.textContent = `${data.champion}  (${data.mode})`;
    AD.baseline.textContent = `${(data.win_rate * 100).toFixed(1)}%  ${data.wins}W-${data.losses}L`;
    // Trend arrow: recent vs baseline WR - glance read for hot/cold streak.
    let arrow = "", cls = "";
    if (data.recent_win_rate != null && data.win_rate != null) {
      const delta = data.recent_win_rate - data.win_rate;
      if (delta >=  0.08) { arrow = " \u2191"; cls = "trend-up"; }
      else if (delta <= -0.08) { arrow = " \u2193"; cls = "trend-down"; }
      else { arrow = " ~"; cls = "trend-flat"; }
    }
    const recentPart = data.recent_win_rate != null
      ? `${(data.recent_win_rate * 100).toFixed(0)}% over last ${data.recent_sample_size}`
      : "-";
    AD.recent.textContent = recentPart + arrow;
    AD.recent.className = cls;

    // Typical KDA - shown once we have >=5 samples; otherwise placeholder.
    if (AD.kda) {
      const kda = data.avg_kda;
      if (kda && (kda.sample || 0) >= 5) {
        let line =
          `${kda.ratio.toFixed(2)}  (${kda.k.toFixed(1)}/${kda.d.toFixed(1)}/${kda.a.toFixed(1)}, n=${kda.sample})`;
        const rkda = data.recent_kda;
        if (rkda && (rkda.sample || 0) >= 5) {
          const dr = rkda.delta_ratio || 0;
          const arrow = dr > 0.3 ? "\u2191" : (dr < -0.3 ? "\u2193" : "\u00b7");
          const sign = dr >= 0 ? "+" : "";
          line += `  \u00b7  recent ${rkda.ratio.toFixed(2)} ${arrow} (${sign}${dr.toFixed(2)})`;
        }
        AD.kda.textContent = line;
      } else {
        AD.kda.textContent = "-";
      }
    }

    // --- Counters section ---
    AD.counters.innerHTML = "";
    const counters = (data.counters || []).slice(0, 5);
    if (!counters.length) {
      AD.counters.textContent = "(no activated matchups vs current enemies)";
    } else {
      for (const c of counters) {
        const div = document.createElement("div");
        div.className = "counter-line " + (c.delta >= 0 ? "positive" : "negative");
        div.textContent = formatCounterLine(c);
        AD.counters.appendChild(div);
      }
    }

    // --- Historic items section ---
    if (AD.items) {
      AD.items.innerHTML = "";
      const items = (data.top_items || []).slice(0, 5);
      if (!items.length) {
        AD.items.textContent = "(no significant item-outcome signals)";
      } else {
        for (const it of items) {
          const div = document.createElement("div");
          div.className = "counter-line " + (it.delta >= 0 ? "positive" : "negative");
          const sign = it.delta >= 0 ? "+" : "";
          const pct = (it.delta * 100).toFixed(0);
          const observed = (it.observed_wr * 100).toFixed(0);
          const name = it.name || ("item " + it.item_id);
          div.textContent = `${name}  ${sign}${pct}%  (n=${it.matches}, observed ${observed}%)`;
          AD.items.appendChild(div);
        }
      }
    }
  }

  async function fetchAdaptation(champion, modeTag, enemies) {
    // Trending is mode-dependent only - fire regardless of champion.
    fetchTrending(modeTag);
    if (!champion || champion === "Unknown") {
      ADAPT.wantKey = "";       // no champion: drop any late answer
      ADAPT.wantArgs = null;
      renderAdaptation({ present: false });
      return;
    }
    // Map the dashboard's mode tag to the analyzer's mode.
    const modeMap = {
      sr: "sr_ranked", aram: "aram", arena: "arena",
      brawl: "brawl", tft: "aram",       // tft has no adaptation DB; fall back
      client: "aram",
    };
    const mode = modeMap[modeTag] || "aram";
    const enemyParam = enemies && enemies.length
      ? `&enemies=${encodeURIComponent(enemies.join(","))}`
      : "";
    const key = `${champion}|${mode}|${enemies ? enemies.join(",") : ""}`;
    ADAPT.wantKey = key;
    ADAPT.wantArgs = [champion, modeTag, enemies];

    // Skip if same key within the last 8s - no need to hammer the endpoint.
    if (key === ADAPT.lastKey && (Date.now() - ADAPT.fetchedAt) < 8000) return;
    // S144-U-645: a key in flight or backing off is not asked again here.
    if (_adaptGuard.busy(key)) return;
    AD.status.textContent = "fetching...";
    _adaptGuard.get(
      key,
      `/api/adaptation?champion=${encodeURIComponent(champion)}&mode=${mode}${enemyParam}`,
      () => true,
      (data) => {
        if (key !== ADAPT.wantKey) return;      // a left champion's late answer
        ADAPT.lastKey = key;
        ADAPT.fetchedAt = Date.now();
        renderAdaptation(data);
      },
      () => { if (ADAPT.wantArgs) fetchAdaptation(...ADAPT.wantArgs); },
      // A friendly degraded word, never an http code or a fetch error
      // (CLAUDE.md error handling).
      () => { if (key === ADAPT.wantKey) AD.status.textContent = "unavailable"; },
    );
  }

  // Different coaching-JSON shapes use different keys; try a few.
  function _adaptChamp(src) {
    return (src && (src.champion || src.champ || src.my_champion
                    || src.my_champ)) || "";
  }
  function _adaptEnemies(src) {
    const raw = (src && (src.enemy_comp || src.enemies || src.enemy_team
                         || src.enemy_champions)) || [];
    return Array.isArray(raw) ? raw.filter(Boolean) : [];
  }

  function maybeRefreshAdaptation(payload) {
    let champ = _adaptChamp(payload);
    let enemies = _adaptEnemies(payload);
    // S144-U-684: the Active Match ui_mock page has no game behind it, so
    // state.mode stays "client" for every League fixture (RM-897 holds the
    // fixture mode for TFT only) and fetchTrending mapped that to ARAM: a
    // brawl / sr / arena audit render painted ARAM streaks. On the fixture
    // path ask the landed fixture's mode, and nothing before it lands.
    let modeTag = state.mode;
    if (_amIsMock() && _amMockUrl()) {
      const fx = _amMockData && typeof _amMockData.mode === "string"
        ? _amMockData.mode : "";
      if (!fx) return;
      modeTag = fx;
      // S144-U-685: the champion and enemy team come from the fixture too.
      // The empty /api/state payload named nobody, so every League audit
      // render painted "no data"; a stray live payload must not mix into
      // the game the fixture depicts. The coach block first (the shape the
      // live payload has), its liveclient block as the fallback.
      const coach = _amMockData.coach || {};
      const lc = _amMockData.liveclient || {};
      champ = _adaptChamp(coach) || _adaptChamp(lc);
      enemies = _adaptEnemies(coach);
      if (!enemies.length) enemies = _adaptEnemies(lc);
    }
    fetchAdaptation(champ, modeTag, enemies);
  }


  // -- Session view fetchers (2026-04-26) ---------------------------
  // UI scale v2.1 page #5 audit ritual step 5 state-coverage mock fixture
  // (2026-05-23). When body.dataset.uiMock === "1" the fetch short-
  // circuits to /data/ui_mock/session.json instead of /api/session/summary.
  let _sessionMockPromise = null;
  function _sessionMockLoad() {
    if (_sessionMockPromise) return _sessionMockPromise;
    _sessionMockPromise = fetch("/data/ui_mock/session.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .catch(() => null);
    return _sessionMockPromise;
  }
  function _sessionIsMock() {
    return document.body && document.body.dataset.uiMock === "1";
  }
  function _sessionFetchAndRender() {
    const promise = _sessionIsMock()
      ? _sessionMockLoad()
      : fetch("/api/session/summary", { cache: "no-store" })
          .then((r) => (r && r.ok ? r.json() : releaseBody(r)));
    promise
      .then((d) => {
        if (!d) return _sessionTrendGiveUp();
        const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
        // S144-U-463: dashboard/builders.py `_agg_session` sends the labels
        // and KDA as text, games as an integer, avg_kda as a number and the
        // grade / mode tallies as an object of name -> integer count. Junk
        // paints what a missing value paints, and a non-number avg_kda no
        // longer throws out of the render (the rows below never ran).
        { const w = el("session-window"); if (w) w.innerHTML = wholeWordsHtml(_textOf(d.window_label) || "-"); }
        set("session-games",
          (Number.isInteger(d.games) && d.games >= 0) ? String(d.games) : "0");
        set("session-time", _playedLabel(d.time_played_s | 0));
        set("session-start", _textOf(d.started_at) || "-");
        set("session-last", _textOf(d.last_at) || "-");
        set("session-kda", _textOf(d.total_kda) || "-");
        set("session-avg", (typeof d.avg_kda === "number" && Number.isFinite(d.avg_kda))
          ? d.avg_kda.toFixed(2) : "-");
        // S144-U-466: `_agg_session` keys each tally in the order a name
        // first appears in the newest-first rows, so the live strip read
        // "B x1 A x3 S x2" and "ARENA 1 . ARAM 3 . SR 2". The
        // grade line now reads best grade first (S A B C D F, then any other
        // honest name) and the mode line most-played first; ties keep the
        // builder's order.
        const tally = (o, fmt, sep, order) => {
          if (!o || typeof o !== "object" || Array.isArray(o)) return "-";
          const parts = [];
          for (const [k, n] of Object.entries(o)) {
            const name = _textOf(k);
            if (name && Number.isInteger(n) && n > 0) parts.push([name, n]);
          }
          parts.sort(order);
          return parts.length ? parts.map(([k, n]) => fmt(k, n)).join(sep) : "-";
        };
        const gradeOrder = (g) => {
          const i = "SABCDF".indexOf(_gradeKey(g));
          return i < 0 ? 6 : i;
        };
        set("session-grades", tally(d.grades, (g, n) => `${g}\u00D7${n}`, " ",
          (a, b) => gradeOrder(a[0]) - gradeOrder(b[0])));
        set("session-modes", tally(d.modes, (m, n) => `${m} ${n}`, " \u00B7 ",
          (a, b) => b[1] - a[1]));
        const champUl = document.getElementById("session-champs");
        const champCard = document.getElementById("session-champs-card");
        if (champUl) {
          champUl.innerHTML = "";
          // R30 page-4 design review: REPLAYED CHAMPIONS - only champs played
          // 2+ times this session (the aggregate rows that aren't already 1:1
          // in the Matches list). The card hides when there are no repeats so
          // a varied session doesn't duplicate its own match log.
          // S144-U-462: the row paints the integer count the filter tested
          // and the champion / KDA only as honest text.
          const replayed = (Array.isArray(d.champions) ? d.champions : [])
            .filter((c) => c && (c.games | 0) >= 2);
          replayed.forEach((c) => {
            const li = document.createElement("li");
            li.className = "history-match-row";
            li.innerHTML = `<span style="flex:1">${escapeHtml(_textOf(c.champion) || "?")}</span>` +
              `<span class="dim">${c.games | 0}g</span>` +
              `<span style="margin-left:10px">${escapeHtml(_textOf(c.kda) || "-")}</span>`;
            champUl.appendChild(li);
          });
          if (champCard) champCard.hidden = replayed.length === 0;
        }
        const matchUl = document.getElementById("session-matches");
        if (matchUl) {
          matchUl.innerHTML = "";
          (d.matches || []).forEach((m) => {
            // S144-U-779: a wired row is the control inside a bare <li>.
            const { item, row: li } = _matchRowShell(_textOf(m.timestamp));
            li.className = "history-match-row";
            const grade = _gradeKey(m.grade);
            li.innerHTML = `<span class="home-recent-grade ${grade}">${grade}</span>` +
              `<span class="hmr-name">${escapeHtml(_textOf(m.champion) || "?")} \u00B7 ${escapeHtml(_matchRowModeWord(m) || "?")}</span>` +
              `<span class="dim hmr-kda">${escapeHtml(_textOf(m.kda))}</span>` +
              `<span class="dim hmr-time">${wholeWordsHtml(_textOf(m.timestamp))}</span>`;
            // HIST1: clicking a Session match row opens its detached
            // historical PGR (keyed on the row timestamp; S144-U-462: only
            // an honest-text timestamp arms the link).
            _wireMatchRowToHistoricalPgr(li, _textOf(m.timestamp));
            matchUl.appendChild(item);
          });
          if (!matchUl.children.length) matchUl.innerHTML = '<li class="home-empty">no matches in session</li>';
        }
        // R30 page-4: tilt/fatigue trend from the same matches (grade order).
        _renderSessionTrend(d.matches || [], d.time_played_s | 0);
      })
      .catch(_sessionTrendGiveUp);
  }
  // S144-U-1099: a first answer that fails gives the trend's kept room back; a
  // trend already on the page stays.
  function _sessionTrendGiveUp() {
    const wrap = document.getElementById("session-trend");
    if (wrap && wrap.hasAttribute("aria-busy")) { wrap.hidden = true; wrap.removeAttribute("aria-busy"); }
  }

  // R30 page-4 design review: session tilt/fatigue trend. gemini's job for
  // the Session view is tracking daily tilt + fatigue + cumulative limits;
  // this derives a chronological grade trajectory (oldest->newest) from the
  // matches already in hand and reads it as cooling off / fresh dip / heating
  // up / steady - fatigue-flagged when a long session is also declining. No
  // backend call; pure presentation over /api/session/summary data.
  const _GRADE_RANK = { S: 5, A: 4, B: 3, C: 2, D: 1, F: 0 };
  function _gradeLetter(g) {
    return _textOf(g).toUpperCase().charAt(0);
  }
  function _gradeRank(g) {
    const k = _gradeLetter(g);
    return (k in _GRADE_RANK) ? _GRADE_RANK[k] : null;
  }
  function _avg(arr) {
    return arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0;
  }
  function _renderSessionTrend(matches, timePlayedS) {
    const wrap = document.getElementById("session-trend");
    const labelEl = document.getElementById("session-trend-label");
    const textEl = document.getElementById("session-trend-text");
    const strip = document.getElementById("session-trend-strip");
    if (!wrap || !labelEl || !textEl || !strip) return;
    wrap.removeAttribute("aria-busy");
    // matches arrive newest-first; chronological = oldest-first.
    const chrono = (Array.isArray(matches) ? matches.slice().reverse() : []);
    const graded = chrono
      .map((m) => ({ g: _gradeLetter(m.grade), r: _gradeRank(m.grade) }))
      .filter((x) => x.r != null);
    if (graded.length < 2) {            // small-sample: no trend to read
      wrap.hidden = true;
      wrap.dataset.kind = "";
      return;
    }
    strip.innerHTML = graded
      .map((x) => `<li class="session-trend-chip ${escapeHtml(x.g)}">${escapeHtml(x.g)}</li>`)
      .join("");
    const ranks = graded.map((x) => x.r);
    const mid = Math.floor(graded.length / 2);
    const earlyAvg = _avg(ranks.slice(0, mid));
    const lateAvg = _avg(ranks.slice(-mid));
    const lastRank = ranks[ranks.length - 1];
    const minRank = Math.min(...ranks);
    const lastGrade = graded[graded.length - 1].g;
    // Sliding: the later half drops a grade. A fresh dip (S144-U-1076): only the
    // last game is at the session low, and it sits below the early average.
    const sliding = lateAvg - earlyAvg <= -0.75;
    const declining = sliding || (graded.length >= 3 && lastRank === minRank && lastRank < earlyAvg);
    const improving = !declining && (lateAvg - earlyAvg >= 0.75);
    const longSession = (timePlayedS | 0) >= 9000;   // 2.5h+
    let kind, label, text;
    if (declining) {
      kind = "warn";
      if (longSession) {
        label = "Fatigue check";
        const hrs = Math.floor((timePlayedS | 0) / 3600);
        text = `${hrs}h+ in and ${sliding ? `your grades are sliding (last game ${lastGrade})` : `your last game (${lastGrade}) is your session low`} - a break may reset the tilt.`;
      } else {
        label = sliding ? "Cooling off" : "Fresh dip";
        text = sliding ? `Recent games are grading below your session start (last game ${lastGrade}).` : `Your last game (${lastGrade}) is your session low.`;
      }
    } else if (improving) {
      kind = "good";
      label = "Heating up";
      text = `Your recent games are outgrading your start (last game ${lastGrade}) - ride it.`;
    } else {
      kind = "neutral";
      label = "Steady";
      text = `Averaging around ${"FDCBAS"[Math.round(_avg(ranks))]} across ${graded.length} games - no tilt signal.`;
    }
    labelEl.textContent = label;
    textEl.textContent = text;
    wrap.dataset.kind = kind;
    wrap.hidden = false;
  }

  // -- History view fetchers (2026-04-26) ---------------------------
  // UI scale v2.1 page #4 audit ritual step 5 state-coverage mock fixture
  // (2026-05-23). When body.dataset.uiMock === "1" the fetch short-
  // circuits to /data/ui_mock/history.json instead of /api/history.
  // Scope tabs still drive the fetch but the mock fixture filters
  // sessions[] by scope on the client side so the UX is identical.
  const _HISTORY = {
    scope: "14d", selectedSession: null,
    // LIFT 4: flat newest-first list of every match in the loaded scope
    // (each carries a _sessionDate tag) + the active client-side filters
    // searched GLOBALLY across that list (not just one selected session).
    allMatches: [],
    filterResult: "",        // "" | "win" | "loss"
    filterGrades: new Set(),  // empty == all grades
  };
  let _historyMockPromise = null;
  function _historyMockLoad() {
    if (_historyMockPromise) return _historyMockPromise;
    // S144-U-211: a failed fixture load is not cached, so the next visit
    // to the view fetches again (a cached null read as a failure for good).
    const p = fetch("/data/ui_mock/history.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .catch(() => null)
      .then((j) => {
        if (!j && _historyMockPromise === p) _historyMockPromise = null;
        return j;
      });
    _historyMockPromise = p;
    return p;
  }
  function _historyIsMock() {
    return document.body && document.body.dataset.uiMock === "1";
  }
  function _historyMockSliceForScope(payload, scope) {
    if (!payload || !payload.scopes) return null;
    const slice = payload.scopes[scope] || payload.scopes["14d"] || null;
    return slice;
  }
  // OQ8 (QA37): per-session W-L rollup, computed at render from the
  // session's own matches (server + ui_mock rows both carry `win`).
  // Strict booleans only - win === null (pre-ingest, undecided) is
  // neither a W nor an L (builders.py no-guessed-outcome rule).
  // RM-610: one resolved-result rule for every History tally. The server
  // stamps m.result via core.resolved_wr.classify (win / loss / remake /
  // unknown); rows without it (ui_mock) fall back to the strict-boolean
  // win rule. Only "win" and "loss" enter a W-L or a win rate.
  function _historyResult(m) {
    if (!m) return "unknown";
    if (typeof m.result === "string" && m.result) return m.result;
    if (m.win === true) return "win";
    if (m.win === false) return "loss";
    return "unknown";
  }
  function _sessionWL(s) {
    const ms = (s && s.matches) || [];
    const wins = ms.filter((m) => _historyResult(m) === "win").length;
    const losses = ms.filter((m) => _historyResult(m) === "loss").length;
    return { wins, losses, label: (wins + losses) ? `${wins}W-${losses}L` : "" };
  }
  // S144-U-342: the one owner of a History session row's picked state - the
  // .active highlight and aria-pressed move together on every path that
  // picks a session (click, Enter / Space, the Home deep-links, a repaint).
  function _historyMarkSessionRow(ul, idx) {
    if (!ul) return;
    ul.querySelectorAll(".history-session-row").forEach((r) => {
      const on = String(r.dataset.sessionIdx) === String(idx);
      r.classList.toggle("active", on);
      r.setAttribute("aria-pressed", on ? "true" : "false");
    });
  }
  // S144-U-1029: the index in `sessions` of the session `was`, or -1. A
  // session is the same one while its first or its last game is: a new game
  // moves last_at, and the edge of a scope cuts started_at. Its date names it
  // only when a row carries neither, because one day can hold two sessions.
  // Guard: tests/snapshot_panels/test_history_shows_the_session_you_picked_s144u1029.py.
  function _historyFindSession(sessions, was) {
    if (!was) return -1;
    const first = _textOf(was.started_at), last = _textOf(was.last_at), date = _textOf(was.date);
    return sessions.findIndex((s) => (first || last)
      ? !!((first && _textOf(s.started_at) === first) || (last && _textOf(s.last_at) === last))
      : !!date && _textOf(s.date) === date);
  }
  // S144-U-211: a History fetch that fails (an HTTP error, a rejected
  // fetch, a body that is not JSON, a reply with no sessions array) says
  // the sessions did not load. An HTTP error used to return without
  // painting and a rejected fetch was swallowed, so the list stayed on
  // "loading..." for good; a reply with no sessions array read "no
  // sessions in scope", a false statement about the store. The previous
  // scope's sessions, matches and season stats are dropped so a failed
  // scope pick never shows the old scope under the new tab. Entering the
  // view, or picking a scope, fetches again.
  // Guard: tests/snapshot_panels/test_history_list_fetch_failure.py.
  function _historyFetchFailed() {
    _HISTORY._sessions = [];
    _HISTORY.allMatches = [];
    _HISTORY.seasonStats = {};
    _HISTORY.selectedSession = null;
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    set("history-session-count", "-");
    const ul = document.getElementById("history-session-list");
    if (ul) {
      ul.innerHTML = "";
      const li = document.createElement("li");
      li.className = "home-empty";
      li.textContent = "sessions did not load - reopen History to retry";
      ul.appendChild(li);
    }
    _historySetSeasonStats({}, false);
    _historyPopulateFilterOptions();
    const matchUl = document.getElementById("history-match-list");
    if (matchUl) {
      matchUl.innerHTML = "";
      const li = document.createElement("li");
      li.className = "home-empty";
      li.textContent = "no sessions loaded";
      matchUl.appendChild(li);
    }
    set("history-detail-head", "SELECT A SESSION");
    set("history-filter-count", "");
  }
  // S144-U-1032: a link into History, stored by the control that opened it: a
  // Home card names a match by its timestamp, the Tonight's Pick and Post Game
  // Review names a champion. It stays stored until its answer is painted, so a
  // fetch that fails can look again; picking a scope by hand drops it.
  const _HISTORY_LINK_TS = "rc-history-focus-ts", _HISTORY_LINK_CHAMP = "rc-history-focus-champion";
  // A champion as one key, so the store's "Miss Fortune" answers "MissFortune".
  const _historyChampKey = (v) => champDisplayName(_textOf(v)).toLowerCase().replace(/[^a-z0-9]/g, "");
  // The link pending: its kind, whether a match is one it names, and the line
  // to show when no scope holds one. Null when there is none.
  function _historyPendingLink() {
    let ts = "", champ = "";
    try {
      ts = _textOf(sessionStorage.getItem(_HISTORY_LINK_TS));
      champ = _textOf(sessionStorage.getItem(_HISTORY_LINK_CHAMP));
    } catch (_) {}
    if (ts) {
      return { ts, champ: "", names: (m) => _textOf(m.timestamp) === ts, none: "that match is not in History" };
    }
    if (!champ) return null;
    const key = _historyChampKey(champ);
    return { ts: "", champ: champDisplayName(champ), names: (m) => _historyChampKey(m.champion) === key,
      none: `no ${champDisplayName(champ)} match in History` };
  }
  function _historyDropLink() {
    try {
      sessionStorage.removeItem(_HISTORY_LINK_TS);
      sessionStorage.removeItem(_HISTORY_LINK_CHAMP);
    } catch (_) {}
  }
  // The newest session holding a match the link names, or -1.
  const _historyLinkedSession = (sessions, link) =>
    sessions.findIndex((s) => (s.matches || []).some(link.names));
  // The scope in force, for the fetch and for the tabs (S144-U-815:
  // aria-pressed moves with .active, so it reaches assistive tech as a state).
  function _historySetScope(scope) {
    _HISTORY.scope = scope;
    document.querySelectorAll("#history-scope-tabs .view-tab").forEach((x) => {
      const on = x.dataset.scope === scope;
      x.classList.toggle("active", on);
      x.setAttribute("aria-pressed", on ? "true" : "false");
    });
    showTftHistory(false);
  }
  // One scope's reply, or null when it did not load.
  function _historyFetchScope(scope) {
    return (_historyIsMock()
      ? _historyMockLoad().then((p) => _historyMockSliceForScope(p, scope))
      : fetch("/api/history?scope=" + encodeURIComponent(scope), { cache: "no-store" })
          .then((r) => (r && r.ok ? r.json() : releaseBody(r))))
      .catch(() => null);
  }
  // S144-U-1032: {scope, d} to paint. With a link pending it is the first scope
  // that holds what the link names: the one in force, then the narrowest. When
  // none does it is the scope in force. A scope that does not load ends the
  // search (d is null), since the match may be in it. Guard:
  // tests/snapshot_panels/test_history_link_finds_its_scope_s144u1032.py.
  async function _historyFindScope(link, seq) {
    const here = _HISTORY.scope;
    const first = await _historyFetchScope(here);
    if (!link) return { scope: here, d: first };
    let scope = here, d = first;
    for (const next of ["14d", "season", "prior_season", "all"].filter((x) => x !== here).concat("")) {
      if (seq !== _HISTORY.fetchSeq || !d || !Array.isArray(d.sessions)) return { scope: here, d: null };
      if (_historyLinkedSession(d.sessions, link) >= 0) return { scope, d };
      if (next) { scope = next; d = await _historyFetchScope(next); }
    }
    return { scope: here, d: first };
  }
  // S144-U-1091: while the cards hold another scope than the one in force they
  // only keep its room (home.css, aria-busy), so the old sessions never stand
  // under the new tab. `painted` is the scope a reply just put on the page, or
  // null when it did not load; no argument asks at a fetch. Guard:
  // tests/snapshot_panels/test_history_scope_waits_for_its_sessions_s144u1091.py.
  function _historyMarkWaiting(painted) {
    if (painted !== undefined) _HISTORY.painted = painted;
    const grid = document.querySelector("#view-history .history-grid");
    if (!grid) return;
    grid.ariaBusy = painted === undefined && _HISTORY.painted !== undefined
      && _HISTORY.painted !== _HISTORY.scope ? "true" : null;
  }
  function _historyFetchAndRender() {
    // S144-U-211: only the newest request paints. A scope picked before
    // the previous reply landed used to let the older reply replace the
    // newer scope's sessions under the newer scope's tab.
    const seq = (_HISTORY.fetchSeq = (_HISTORY.fetchSeq || 0) + 1);
    const link = _historyPendingLink();
    // RM-2239: a link names a League match, so it leaves the TFT tab.
    if (link && tftHistoryOpen()) _historySetScope(_HISTORY.scope);
    if (tftHistoryOpen()) refreshTftHistory();
    _historyMarkWaiting();
    // A scope that did not load reads as null here, so only a FETCH failure
    // paints the did-not-load line; a throw while painting is swallowed below,
    // as before, and never replaces sessions already painted.
    _historyFindScope(link, seq)
      .then(({ scope, d }) => {
        if (seq !== _HISTORY.fetchSeq) return;
        const loaded = !!d && Array.isArray(d.sessions);
        _historyMarkWaiting(loaded ? scope : null);
        if (!loaded) { _historyFetchFailed(); return; }
        if (scope !== _HISTORY.scope) _historySetScope(scope);
        const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
        set("history-session-count", (d.sessions || []).length + " session" + ((d.sessions||[]).length===1?"":"s"));
        const ul = document.getElementById("history-session-list");
        // S144-U-1029: the pick follows its session, not its place in the
        // list. A scope without that session has no pick.
        const old = _HISTORY._sessions || [];
        const kept = _HISTORY.selectedSession == null ? -1
          : _historyFindSession(d.sessions, old[_HISTORY.selectedSession]);
        _HISTORY.selectedSession = kept < 0 ? null : kept;
        if (ul) {
          // S144-U-342: a reply landing while keyboard focus is on a
          // session row (a scope picked, then Tab into the list before the
          // reply) would throw focus to <body> with the rebuild. Re-focus
          // the rebuilt row of the same session, else the row at its place;
          // focus outside the list is never taken.
          const ae = document.activeElement;
          const refocus = (ae && ae.parentElement && ae.parentElement.parentElement === ul
            && ae.classList.contains("history-session-row"))
            ? Number(ae.dataset.sessionIdx) || 0
            : null;
          ul.innerHTML = "";
          (d.sessions || []).forEach((s, idx) => {
            // S144-U-778: the <li> stays a plain list item and holds the
            // control. role=button on the <li> itself replaced its listitem
            // role, so the SESSIONS list owned no item (Chromium AX: 5
            // buttons, 0 listitems; axe `list`). The row class, data-*,
            // .active, role, tabindex, aria-pressed and the name all live on
            // the inner div, so every .history-session-row rule paints the
            // same box. Guard:
            // tests/snapshot_panels/test_history_session_rows_listitems_s144u778.py.
            const item = document.createElement("li");
            const li = document.createElement("div");
            li.className = "history-session-row";
            li.dataset.sessionIdx = idx;
            li.dataset.sessionDate = String(s.date || "");
            // OQ8: W-L chip (empty label when the session has no decided
            // matches - the span is simply omitted, no 0W-0L noise).
            const wl = _sessionWL(s);
            const played = _historySessionPlayed(s);
            li.innerHTML = `<span style="flex:1">${wholeWordsHtml(s.date)}</span>` +
              (wl.label
                ? `<span class="hs-wl"><b class="hs-w">${wl.wins}W</b>-<b class="hs-l">${wl.losses}L</b></span>`
                : "") +
              `<span class="dim">${escapeHtml(s.games)}g</span>` +
              `<span class="dim" style="margin-left:8px">${escapeHtml(played)}</span>`;
            // S144-U-342: a session row is a keyboard control. It was a
            // click-only <li> (pointer cursor, hover border, no role, no
            // tabindex), so from the keyboard no session could be picked
            // and the MATCHES card stayed on SELECT A SESSION. Named by the
            // visible date first, then the W-L, game count and duration.
            const nGames = String(s.games == null ? "" : s.games);
            li.setAttribute("role", "button");
            li.setAttribute("tabindex", "0");
            li.setAttribute("aria-pressed", "false");
            li.setAttribute("aria-label",
              `${String(s.date || "")}, ${wl.label ? wl.label + ", " : ""}` +
              `${nGames} ${nGames === "1" ? "game" : "games"}` +
              `${played ? ", " + played : ""} - show its matches`);
            const pick = () => {
              _HISTORY.selectedSession = idx;
              _historyMarkSessionRow(ul, idx);
              _historyRenderMatches(s);
              const head = document.getElementById("history-detail-head");
              const wlLabel = _sessionWL(s).label;
              if (head) head.innerHTML = `<span>${wholeWordsHtml(`MATCHES \u00b7 ${s.date} \u00b7 ${s.games}g${wlLabel ? " \u00b7 " + wlLabel : ""}`)}</span>`;
            };
            li.addEventListener("click", pick);
            li.addEventListener("keydown", (e) => {
              if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); }
            });
            item.appendChild(li);
            ul.appendChild(item);
          });
          if (!ul.children.length) ul.innerHTML = '<li class="home-empty">no sessions in scope</li>';
          // The session the MATCHES card goes on showing (_historyApplyFilters
          // re-renders the kept selectedSession) stays the pressed row.
          _historyMarkSessionRow(ul, _HISTORY.selectedSession);
          if (refocus !== null) {
            const rows = ul.querySelectorAll(".history-session-row");
            const back = rows[_historyFindSession(d.sessions, old[refocus])]
              || rows[Math.min(refocus, rows.length - 1)];
            if (back) { try { back.focus({ preventScroll: true }); } catch (_) {} }
          }
        }
        // Season stats panel. R30 page-5 design review: cache the whole-scope
        // stats so the filtered-aggregate view (_historyApplyFilters) can
        // restore them when filters clear. win_rate is already a percent
        // (0-100) from builders.py season_stats (wins*100/decided; rewind
        // tracked_win, no Riot key dependency).
        const ss = d.season_stats || {};
        _HISTORY.seasonStats = ss;
        _historySetSeasonStats(ss, false);

        // LIFT 4: stash a flat, newest-first list of every match in the
        // loaded scope so the client-side filters search GLOBALLY across
        // all sessions, then (re)populate the champion / mode <select>s
        // from the distinct values across that list.
        _HISTORY._sessions = d.sessions || [];
        _HISTORY.allMatches = (d.sessions || []).flatMap((s) =>
          (s.matches || []).map((m) => ({ ...m, _sessionDate: s.date })));
        _historyPopulateFilterOptions();
        _historyApplyFilters();

        // s218 v6 / v7: open what the link names. Pick the session that holds
        // it, then scroll to and briefly highlight its rows: the one match of a
        // Home card, every match on a linked champion. S144-U-1031: a session is
        // found by its matches, never by its date, which is its first game's.
        if (link && ul) {
          _historyDropLink();
          const matchUl = document.getElementById("history-match-list");
          const head = document.getElementById("history-detail-head");
          const targetIdx = _historyLinkedSession(_HISTORY._sessions, link);
          _HISTORY.selectedSession = targetIdx < 0 ? null : targetIdx;
          _historyMarkSessionRow(ul, _HISTORY.selectedSession);
          if (targetIdx < 0) {
            // S144-U-1032: no scope holds it. Another session would read as the
            // one asked for, so the card says it is not there.
            const li = document.createElement("li");
            li.className = "home-empty";
            li.textContent = link.none;
            if (matchUl) matchUl.replaceChildren(li);
            if (head) head.textContent = "MATCHES";
            set("history-filter-count", "");
            return;
          }
          const session = _HISTORY._sessions[targetIdx];
          _historyRenderMatches(session);
          const wlLabel = _sessionWL(session).label;
          if (head) head.innerHTML = `<span>${wholeWordsHtml(`MATCHES \u00b7 ${session.date} \u00b7 ${session.games}g${wlLabel ? " \u00b7 " + wlLabel : ""}${link.champ ? " \u00b7 " + link.champ : ""}`)}</span>`;
          const rows = matchUl ? Array.from(matchUl.querySelectorAll(".history-match-row"))
            .filter((_, i) => link.names(session.matches[i])) : [];
          requestAnimationFrame(() => {
            rows.forEach((row) => {
              row.classList.add("is-focused");
              setTimeout(() => row.classList.remove("is-focused"), 3500);
            });
            if (!rows.length) return;
            // S144-U-311: hand keyboard focus to the deep-linked row
            // (role=button, tabindex=0), so a card opened from the keyboard
            // lands on its match, not on <body>.
            if (link.ts) { try { rows[0].focus({ preventScroll: true }); } catch (_) {} }
            rows[0].scrollIntoView({ behavior: "smooth", block: "center" });
          });
        }
      })
      .catch(() => {});
  }
  // S144-U-896: the mode word a Session / History match row paints after the
  // champion. The store files an ARAM Mayhem game under "ARAM" and a URF /
  // One for All / ... game under "BRAWL"; the row's game_mode (the stored LCU
  // gameMode, dashboard/builders.py _load_match_rows) names that game
  // ("ARAM MAYHEM", "URF"). The stored mode stays the authority and the
  // filter key: a game_mode never renames a mode RC did not fold.
  // Guard: tests/snapshot_panels/test_match_row_mode_words_s144u896.py.
  function _matchRowModeWord(m) {
    const stored = _textOf(m.mode);
    return foldedModeWord(stored, m.game_mode) || stored;
  }
  // S144-U-779: the list item of a Session / History MATCHES row. A row
  // with an honest-text timestamp opens its match (HIST1,
  // _wireMatchRowToHistoricalPgr gives it role=button), and an explicit
  // role on the <li> itself replaced its listitem role, so both MATCHES
  // lists owned no item (Chromium AX: Session 6 buttons, 0 listitems; axe
  // `list`). Such a row is an inner <div> that fills a bare <li>, and the
  // row class, data-*, result classes, role, tabindex and listeners all go
  // on the div, so every .history-match-row rule paints the same box (the
  // S144-U-778 session-row shape). A row with no timestamp opens nothing,
  // is no control, and stays the plain <li> row it was. Returns the <li>
  // to append (item) and the element to fill and wire (row). Guard:
  // tests/snapshot_panels/test_match_rows_listitems_s144u779.py.
  function _matchRowShell(ts) {
    const item = document.createElement("li");
    if (!ts) return { item, row: item };
    const row = document.createElement("div");
    item.appendChild(row);
    return { item, row };
  }
  // LIFT 4: single source of truth for a History match <li>. Both the
  // session-click path (_historyRenderMatches) and the global filtered
  // path (_historyApplyFilters) build rows through here so they are
  // byte-identical. Stamps data-result (win/loss) PLUS data-champion /
  // .mode / .grade so the client-side filter can match on the dataset.
  // S144-U-779: returns the <li>; a wired row is the <div> inside it.
  function _historyMatchRowEl(m) {
    const { item, row: li } = _matchRowShell(_textOf(m.timestamp));
    li.className = "history-match-row";
    // s218 v6: stamp timestamp on the row so the Recent-5 deep-link
    // (sessionStorage "rc-history-focus-ts") can scroll + highlight
    // the matching row after the session is selected. S144-U-463: only an
    // honest-text timestamp (trimmed, the same key the Home card stores
    // and the row link opens) keys the row; 5 or an object keys nothing.
    const matchTs = _textOf(m.timestamp);
    if (matchTs) li.dataset.matchTs = matchTs;
    // WIN-CAPTURE keystone (item 77): expose the loaded win/loss as a
    // data-result attr + result-win/result-loss class so the
    // result-first row + the later Hextech tint can key off it. win is
    // true/false when known, null for pre-LCU-ingest rows (no tint).
    // RM-610: a remake / unknown-result row stays listed, untinted, with a
    // REMAKE / ? badge, and is excluded from every W-L and win rate.
    const res = _historyResult(m);
    if (res === "win") { li.dataset.result = "win"; li.classList.add("result-win"); }
    else if (res === "loss") { li.dataset.result = "loss"; li.classList.add("result-loss"); }
    else li.dataset.result = res;
    const badge = (res === "remake")
      ? `<span class="hx-chip" title="Remake - not counted in W-L or win rate">REMAKE</span>`
      : (res === "unknown")
        ? `<span class="hx-chip" title="Result unknown - not counted in W-L or win rate">?</span>`
        : "";
    const grade = _gradeKey(m.grade);
    const champT = _textOf(m.champion);
    const modeT = _textOf(m.mode);
    // LIFT 4 filter keys (champion / mode / grade) live on the dataset.
    li.dataset.champion = champT;
    li.dataset.mode = modeT;
    li.dataset.grade = grade;
    li.innerHTML = `<span class="home-recent-grade ${grade}">${grade}</span>` +
      `<span class="hmr-name">${escapeHtml(champT || "?")} \u00B7 ${escapeHtml(_matchRowModeWord(m) || "?")}</span>` +
      badge +
      `<span class="dim hmr-kda">${escapeHtml(_textOf(m.kda))}</span>` +
      `<span class="dim hmr-time">${wholeWordsHtml(_textOf(m.timestamp))}</span>`;
    // HIST1: clicking a History match row opens its detached historical
    // PGR (keyed on the row timestamp; S144-U-462: only an honest-text
    // timestamp arms the link).
    _wireMatchRowToHistoricalPgr(li, _textOf(m.timestamp));
    return item;
  }
  function _historyRenderMatches(session) {
    const ul = document.getElementById("history-match-list");
    if (!ul) return;
    ul.innerHTML = "";
    (session.matches || []).forEach((m) => { ul.appendChild(_historyMatchRowEl(m)); });
    if (!ul.children.length) ul.innerHTML = '<li class="home-empty">no matches in session</li>';
  }

  // HIST1 + HIST2: route a Session / History match-row click to the
  // detached historical PGR. Stashes the row timestamp (the natural key -
  // match_history.db rows have no surfaced integer id on these views) so
  // the historical-pgr view-activate hook fetches /api/last-match?match_ts=
  // for exactly that match. Mirrors the Home Recent-5 click pattern but
  // targets the new archive view instead of History. A row with no
  // timestamp is left inert (no id to open).
  function _wireMatchRowToHistoricalPgr(li, ts) {
    if (!li || !ts) return;
    // S144-U-343: the stylesheet owns the pointer (.history-match-row-clickable).
    li.classList.add("history-match-row-clickable");
    li.setAttribute("role", "button");
    li.setAttribute("tabindex", "0");
    const open = () => {
      try { sessionStorage.setItem("rc-hpgr-match-ts", ts); } catch (_) {}
      if (typeof _viewSaveManual === "function") _viewSaveManual("historical-pgr");
      try { location.hash = "#historical-pgr"; } catch (_) {}
      if (typeof _viewResolveAndApply === "function") _viewResolveAndApply();
      else if (typeof applyView === "function") applyView("historical-pgr");
    };
    li.addEventListener("click", open);
    li.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
    });
  }
  // LIFT 4: refill the champion / mode <select>s from the DISTINCT
  // champion / mode values across the loaded scope (sorted), each kept
  // under an "All" default. Preserves the current selection if it still
  // exists after a fresh payload lands.
  function _historyPopulateFilterOptions() {
    const fill = (id, values, allLabel) => {
      const sel = document.getElementById(id);
      if (!sel) return;
      const prev = sel.value;
      const sorted = Array.from(new Set(values.filter((v) => v != null && v !== "")))
        .sort((a, b) => String(a).localeCompare(String(b)));
      sel.innerHTML = "";
      const optAll = document.createElement("option");
      optAll.value = ""; optAll.textContent = allLabel;
      sel.appendChild(optAll);
      sorted.forEach((v) => {
        const o = document.createElement("option");
        o.value = v; o.textContent = v;
        sel.appendChild(o);
      });
      if (prev && sorted.indexOf(prev) >= 0) sel.value = prev;
      else sel.value = "";
    };
    fill("history-filter-champion", _HISTORY.allMatches.map((m) => _textOf(m.champion)), "All champions");
    fill("history-filter-mode",     _HISTORY.allMatches.map((m) => _textOf(m.mode)),     "All modes");
  }

  // LIFT 4: compute the filtered subset of _HISTORY.allMatches from the
  // active champion / mode / result / grade controls. If ANY filter is
  // active, render that flat subset (newest-first) into
  // #history-match-list via the shared row helper and flip the detail
  // head to FILTERED. If NO filter is active, restore the selected
  // R30 page-5 design review: aggregate a match subset into the same shape
  // as the scope season_stats (total / win_rate / avg_kda / favorite) so the
  // SEASON STATS card can show a FILTERED matchup view. win is true/false/
  // null (pre-LCU); avg_kda parses the "K/D/A" string into (K+A)/max(D,1).
  function _historyAggStats(matches) {
    let wins = 0, losses = 0, kdaSum = 0, kdaN = 0;
    const champCount = {};
    (matches || []).forEach((m) => {
      const res = _historyResult(m);
      if (res === "win") wins += 1;
      else if (res === "loss") losses += 1;
      const champ = _textOf(m.champion);
      if (champ) champCount[champ] = (champCount[champ] || 0) + 1;
      const p = String(m.kda || "").split("/").map((x) => parseInt(x, 10));
      if (p.length === 3 && p.every((n) => !isNaN(n))) {
        kdaSum += (p[0] + p[2]) / Math.max(p[1], 1);
        kdaN += 1;
      }
    });
    const decided = wins + losses;
    const favorite = Object.keys(champCount)
      .sort((a, b) => champCount[b] - champCount[a])[0] || "-";
    return {
      total: matches ? matches.length : 0,
      win_rate: decided ? (wins / decided) * 100 : null,
      avg_kda: kdaN ? kdaSum / kdaN : null,
      favorite,
    };
  }
  // R30 page-5: paint the stats card from a stats object. isFiltered
  // retitles the head to the filtered view (label). S144-U-468: unfiltered,
  // the card is builders.py _build_history's season_stats, one whole-store
  // (rewind) block sent alike on every scope tab, so the head names that
  // window "ALL GAMES" instead of "SEASON STATS" under a 14 Days tab.
  function _historySetSeasonStats(stats, isFiltered, label) {
    const s = stats || {};
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    set("history-season-total", s.total != null ? s.total : "-");
    set("history-season-kda", s.avg_kda != null ? Number(s.avg_kda).toFixed(2) : "-");
    set("history-season-fav", s.favorite || "-");
    set("history-season-wr", s.win_rate != null ? Number(s.win_rate).toFixed(1) + "%" : "-");
    const head = document.getElementById("history-season-head");
    if (!head) return;
    head.textContent = isFiltered ? (label || "FILTERED STATS") : "ALL GAMES";
    head.closest(".history-card").toggleAttribute("data-filtered", !!isFiltered);
  }
  // session's matches (or the click-a-session placeholder).
  function _historyApplyFilters() {
    const ul = document.getElementById("history-match-list");
    if (!ul) return;
    const champ = (document.getElementById("history-filter-champion") || {}).value || "";
    const mode  = (document.getElementById("history-filter-mode") || {}).value || "";
    const result = _HISTORY.filterResult || "";
    const grades = _HISTORY.filterGrades;
    const anyActive = !!(champ || mode || result || (grades && grades.size));

    const head = document.getElementById("history-detail-head");
    const cnt = document.getElementById("history-filter-count");

    if (!anyActive) {
      if (cnt) cnt.textContent = "";
      // R30 page-5: restore the whole-scope SEASON STATS when filters clear.
      _historySetSeasonStats(_HISTORY.seasonStats || {}, false);
      const sIdx = _HISTORY.selectedSession;
      const sessions = _HISTORY._sessions || [];
      if (sIdx != null && sessions[sIdx]) {
        _historyRenderMatches(sessions[sIdx]);
        const wlLabel = _sessionWL(sessions[sIdx]).label;
        if (head) head.innerHTML = `<span>${wholeWordsHtml(`MATCHES \u00b7 ${sessions[sIdx].date} \u00b7 ${sessions[sIdx].games}g${wlLabel ? " \u00b7 " + wlLabel : ""}`)}</span>`;
      } else {
        // R30 page-5: advertise that the filters above query GLOBALLY across
        // every match in the scope, not only within a clicked session.
        // S144-U-1030: a scope with no games has nothing to filter or select.
        const n = (_HISTORY.allMatches || []).length;
        const which = n === 1 ? "the 1 match" : `across all ${n} matches`;
        ul.innerHTML = n
          ? `<li class="home-empty">Filter ${which} above, or click a session for its detail.</li>`
          : '<li class="home-empty">no matches in scope</li>';
        if (head) head.textContent = n ? "SELECT A SESSION" : "MATCHES";
      }
      return;
    }

    // Newest-first: allMatches is already newest-first if sessions are,
    // but sort defensively by timestamp desc so the filtered view is
    // deterministic regardless of source order.
    const subset = _HISTORY.allMatches
      .filter((m) => {
        if (champ && _textOf(m.champion) !== champ) return false;
        if (mode && _textOf(m.mode) !== mode) return false;
        if (result === "win" && _historyResult(m) !== "win") return false;
        if (result === "loss" && _historyResult(m) !== "loss") return false;
        if (grades && grades.size && !grades.has(_gradeKey(m.grade))) return false;
        return true;
      })
      .slice()
      .sort((a, b) => _textOf(b.timestamp).localeCompare(_textOf(a.timestamp)));

    ul.innerHTML = "";
    subset.forEach((m) => { ul.appendChild(_historyMatchRowEl(m)); });
    if (!ul.children.length) {
      ul.innerHTML = `<li class="home-empty">${_HISTORY.allMatches.length
        ? "no matches match these filters" : "no matches in scope"}</li>`;
    }
    if (head) head.textContent = `FILTERED \u00b7 ${subset.length} match${subset.length === 1 ? "" : "es"}`;
    if (cnt) cnt.textContent = `${subset.length} match${subset.length === 1 ? "" : "es"}`;
    // R30 page-5: turn the filter into matchup analysis - SEASON STATS now
    // reflects the filtered subset (games / win-rate / avg-KDA / most-played),
    // retitled to the active champion when one is picked.
    const label = champ ? `${champ.toUpperCase()} STATS` : "FILTERED STATS";
    _historySetSeasonStats(_historyAggStats(subset), true, label);
  }

  function _historyWireOnce() {
    if (_HISTORY._wired) return;
    _HISTORY._wired = true;
    // S144-U-1032: a scope picked by hand wins over a link still looking.
    document.querySelectorAll("#history-scope-tabs .view-tab").forEach((b) => {
      b.addEventListener("click", () => {
        _historyDropLink();
        if (b.dataset.scope === "tft") showTftHistory(true);
        else _historySetScope(b.dataset.scope);
        _historyFetchAndRender();
      });
    });
    // LIFT 4: wire the filter toolbar. champion / mode selects re-filter
    // on change; the W/L result toggle is single-select; grade chips
    // toggle independently (none-active == all grades). S144-U-346:
    // aria-pressed moves with .active on every toggle, so the filter that
    // is on reaches assistive tech, not just the fill and outline.
    const champSel = document.getElementById("history-filter-champion");
    if (champSel) champSel.addEventListener("change", _historyApplyFilters);
    const modeSel = document.getElementById("history-filter-mode");
    if (modeSel) modeSel.addEventListener("change", _historyApplyFilters);
    const _setToggle = (x, on) => {
      x.classList.toggle("active", on);
      x.setAttribute("aria-pressed", on ? "true" : "false");
    };
    document.querySelectorAll("#history-filter-result .history-filter-rbtn").forEach((b) => {
      b.addEventListener("click", () => {
        _HISTORY.filterResult = b.dataset.result || "";
        document.querySelectorAll("#history-filter-result .history-filter-rbtn")
          .forEach((x) => _setToggle(x, x === b));
        _historyApplyFilters();
      });
    });
    document.querySelectorAll(".history-filter-grade").forEach((b) => {
      b.addEventListener("click", () => {
        const g = b.dataset.grade;
        if (_HISTORY.filterGrades.has(g)) { _HISTORY.filterGrades.delete(g); _setToggle(b, false); }
        else { _HISTORY.filterGrades.add(g); _setToggle(b, true); }
        _historyApplyFilters();
      });
    });
  }

  // -- User Builds view (Phase 8 step 6 - 2026-05-04) ---------------
  // CRUD over data/daemon_slayer/user_builds.json via
  // /api/sr-draft/user-builds (action-keyed POST: list/add/update/delete).
  // Builds saved here APPEND to the engine-generated SR-draft profiles
  // in the champ-select chooser; engine never reads or writes them.
  const _UB = {
    champion:  null,    // DDragon id the store keys on (S144-U-711)
    champName: null,    // its display name, for every painted text
    unknown:   null,    // committed text that names no champion
    pickSeq:   0,       // newest pick; an older resolution is dropped
    pickPending: null,  // the newest pick's promise until it settles (S144-U-752)
    renderSeq: 0,       // newest list render; an older answer is dropped
    builds:    [],      // builds for the current champion (raw shape)
    editingId: null,    // build.id when editing, null when adding
    saving:    false,
    listChamp: null,    // champion whose answered rows are painted (S144-U-951)
  };
  // Summoner-spell chooser state (rendered inside the form pane).
  // Canonical 11-spell catalog covers Cleanse / Exhaust / Flash / Ghost
  // / Heal / Smite / Teleport / Clarity / Ignite / Barrier / Snowball.
  // _ubFormatSpells uses the same mapping; keep ids in sync if extended.
  const _UB_SPELLS = [
    { id: 4,  name: "Flash",    img: "SummonerFlash.png"   },
    { id: 14, name: "Ignite",   img: "SummonerDot.png"     },
    { id: 7,  name: "Heal",     img: "SummonerHeal.png"    },
    { id: 6,  name: "Ghost",    img: "SummonerHaste.png"   },
    { id: 21, name: "Barrier",  img: "SummonerBarrier.png" },
    { id: 3,  name: "Exhaust",  img: "SummonerExhaust.png" },
    { id: 1,  name: "Cleanse",  img: "SummonerBoost.png"   },
    { id: 12, name: "Teleport", img: "SummonerTeleport.png"},
    { id: 11, name: "Smite",    img: "SummonerSmite.png"   },
    { id: 13, name: "Clarity",  img: "SummonerMana.png"    },
    { id: 32, name: "Snowball", img: "SummonerSnowball.png"},
  ];
  // Rune-page + spell-chooser shared state. _RP_TREES cached lazily from
  // /api/dictionary/runes on first form-open. Patch path follows the
  // hydrated items index so the mirror's stale dirs can be pruned;
  // pre-hydration guesses 404 into the existing onerror CDN chain.
  const _RP_DDRAGON_BASE = "/data/ddragon/" + ((ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION) + "/img/";
  let   _RP_TREES = null;
  const _RP = {
    primaryTree:    null,  // tree.key e.g. "Domination"
    secondaryTree:  null,
    keystone:       null,  // rune.name (display, also stored as keystone)
    primaryMinors:  [],    // rune.name list (intended 1 per row, not enforced)
    secondaryMinors: [],   // rune.name list (intended 2 max)
  };
  const _SP = { active: "d" };  // which slot the spell-grid click writes to
  function _ubEl(id) { return document.getElementById(id); }
  // S144-U-711: a build is stored under the champion's DDragon ID ("LeeSin",
  // "MonkeyKing"), the key champ select asks /api/loadout/list for
  // (champ_select.js _csChampName); the page shows the DISPLAY name ("Lee
  // Sin", "Wukong"). The list is [{name, slug}] from /api/champions
  // (dashboard/routes_champions.py), sorted by name, cached once it has
  // rows (an empty answer is retried on the next ask). Before, the typed
  // text was the key, so a build saved for any of the 21 champions whose id
  // is not their name, or typed in another case, never reached the chooser.
  // Guard: tests/snapshot_panels/test_user_builds_champion_key_s144u711.py.
  function _ubChampionsList() {
    if (window.__ubChampionsCache) return Promise.resolve(window.__ubChampionsCache);
    return fetch("/api/champions", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((d) => {
        const rows = [];
        if (d && typeof d === "object") {
          for (const c of Object.values(d)) {
            if (!c || typeof c !== "object") continue;
            const slug = typeof c.slug === "string" ? c.slug.trim() : "";
            const nm = typeof c.name === "string" ? c.name.trim() : "";
            if (slug) rows.push({ name: nm || slug, slug });
          }
        }
        rows.sort((a, b) => a.name.localeCompare(b.name));
        if (rows.length) window.__ubChampionsCache = rows;
        return rows;
      })
      .catch(() => []);
  }
  // Letters and digits only, lower case: "Lee Sin", "lee sin" and "LeeSin"
  // meet at "leesin", "Kai'Sa" and "Kaisa" at "kaisa".
  function _ubChampFold(s) {
    return String(s == null ? "" : s).toLowerCase().replace(/[^a-z0-9]/g, "");
  }
  // {slug, name} for typed text: a display name first, then a DDragon id.
  // An empty text is null. A text no champion matches is null, unless the
  // list is empty (no /api/champions answer): then there is nothing to
  // resolve against and the text itself is used, as before.
  function _ubResolveChamp(text, rows) {
    const t = String(text == null ? "" : text).trim();
    if (!t) return null;
    if (!rows || !rows.length) return { slug: t, name: t };
    const k = _ubChampFold(t);
    if (!k) return null;
    return rows.find((c) => _ubChampFold(c.name) === k)
      || rows.find((c) => _ubChampFold(c.slug) === k) || null;
  }
  function _ubPopulateDatalist() {
    const dl = _ubEl("ub-champion-datalist");
    if (!dl) return;
    _ubChampionsList().then((rows) => {
      dl.innerHTML = "";
      for (const c of rows) {
        const opt = document.createElement("option");
        opt.value = c.name;
        dl.appendChild(opt);
      }
    });
  }
  function _ubFormatSpells(pair) {
    if (!Array.isArray(pair) || pair.length !== 2) return "-";
    const NAMES = {
      1: "Cleanse", 3: "Exhaust", 4: "Flash", 6: "Ghost", 7: "Heal",
      11: "Smite", 12: "Teleport", 13: "Clarity", 14: "Ignite",
      21: "Barrier", 32: "Snowball",
    };
    const a = NAMES[pair[0]] || pair[0];
    const b = NAMES[pair[1]] || pair[1];
    return `${a}/${b}`;
  }
  // S144-U-826: the row names a role in the Lobby lane picker's words
  // (LANE_NAMES, RM-1556), never the stored Riot enum ("UTILITY" is the
  // client's name for Support). The store keeps the enum; a role outside
  // the five is shown as stored. Pinned by
  // tests/snapshot_panels/test_user_builds_role_words_s144u826.py.
  const _UB_ROLE_WORDS = {
    TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Middle",
    BOTTOM: "Bottom", UTILITY: "Support",
  };
  function _ubFormatSubLine(b) {
    const parts = [];
    if (b.role) parts.push(_UB_ROLE_WORDS[b.role] || b.role);
    if (b.runes && b.runes.keystone) parts.push(b.runes.keystone);
    parts.push(_ubFormatSpells(b.summoner_spells));
    parts.push(`${(b.items || []).length} item${(b.items || []).length === 1 ? "" : "s"}`);
    return parts.join(" \u00b7 ");
  }
  // R30 page-7: resolve a build item (a curated NAME, or already a ddragon
  // id) to its numeric item id for the row icon. Returns null when a name
  // does not resolve (icon skipped).
  function _ubItemIconId(it) {
    if (it == null) return null;
    if (typeof it === "number") return it;
    const s = String(it).trim();
    if (/^\d+$/.test(s)) return s;            // already a ddragon id
    return _resolveItemId(s);                 // resolve an item name -> id
  }
  // S144-U-549: a build-row item icon names its item from the items index
  // (ITEMS.byId) on alt and title, set as text; when the index does not
  // know the id, a build stored by NAME keeps that stored name, and an id
  // the index does not know stays unnamed (alt "", no title).
  function _ubNameItemIcon(img, stored) {
    const n = (ITEMS && ITEMS.byId) ? ITEMS.byId[img.dataset.itemId] : "";
    let name = (typeof n === "string") ? n.trim() : "";
    if (!name && typeof stored === "string" && !/^\d+$/.test(stored.trim())) {
      name = stored.trim();
    }
    img.alt = name;
    if (name) img.title = name;
    // S144-U-852: clear the app tooltip's copy with the title.
    else { img.removeAttribute("title"); img.removeAttribute("data-tt"); }
  }
  // R30 page-7: item icons - read the build's items at a glance, not just
  // the "N items" count. Names resolve to ids via _resolveItemId
  // (unresolved skipped); local mirror src + CDN onerror fallback,
  // mirroring the last_match / home item-icon convention. Returns the
  // strip, or null when no item resolves to an icon.
  function _ubItemStrip(b) {
    const items = (b && Array.isArray(b.items)) ? b.items : [];
    if (!items.length) return null;
    const ver = (typeof CHAMPS !== "undefined" && CHAMPS && CHAMPS.version)
      ? CHAMPS.version : DDRAGON_FALLBACK_VERSION;
    const icons = document.createElement("div");
    icons.className = "ub-build-items";
    for (const it of items.slice(0, 7)) {
      const iid = _ubItemIconId(it);
      if (!iid) continue;
      const im = document.createElement("img");
      im.className = "ub-build-item-icon";
      im.loading = "lazy";
      im.dataset.itemId = String(iid);
      _ubNameItemIcon(im, it);
      im.src = `/data/ddragon/${ver}/img/item/${iid}.png`;
      im.onerror = () => {
        if (!im.dataset.cdnRetry) {
          im.dataset.cdnRetry = "1";
          im.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${iid}.png`;
        } else {
          im.style.visibility = "hidden";
        }
      };
      icons.appendChild(im);
    }
    return icons.children.length ? icons : null;
  }
  // S144-U-549: rows drawn before the items index landed could not resolve
  // a NAME-stored item (no icon) nor name an id. On rc:items-ready each
  // row's icon strip alone is re-drawn in place; the row, its label and its
  // Edit / Delete buttons are kept, so keyboard focus is not dropped.
  // Guard: tests/snapshot_panels/test_user_builds_item_names.py.
  document.addEventListener("rc:items-ready", () => {
    document.querySelectorAll("#ub-build-list .ub-build-row[data-ub-index]")
      .forEach((li) => {
        const b = _UB.builds[Number(li.dataset.ubIndex)];
        const meta = li.querySelector(".ub-build-meta");
        if (!b || !meta) return;
        const old = meta.querySelector(".ub-build-items");
        const strip = _ubItemStrip(b);
        if (old && strip) old.replaceWith(strip);
        else if (old) old.remove();
        else if (strip) meta.appendChild(strip);
      });
  });
  function _userBuildsFetchAndRender() {
    const champ = _UB.champion;
    const list  = _ubEl("ub-build-list");
    const lbl   = _ubEl("ub-list-label");
    const cnt   = _ubEl("ub-count");
    const hint  = _ubEl("ub-hint");
    if (!list) return;
    const seq = ++_UB.renderSeq;
    const uiMockOn = (document.body && document.body.dataset.uiMock === "1");
    // S144-U-711: a committed name that is no champion asks nothing (it
    // would key a store row no champ select ever reads) and says so.
    if (!champ && _UB.unknown) {
      const shown = _UB.unknown.length > 32
        ? _UB.unknown.slice(0, 31) + "..." : _UB.unknown;
      list.innerHTML = "";
      const li = document.createElement("li");
      li.className = "home-empty";
      li.textContent = "pick a champion from the list above.";
      list.appendChild(li);
      if (lbl) lbl.textContent = "No champion selected";
      if (cnt) cnt.textContent = "-";
      if (hint) hint.textContent = `No champion is named "${shown}". Pick one from the list.`;
      _UB.builds = [];
      _UB.listChamp = null;
      return;
    }
    if (!champ && !uiMockOn) {
      // S144-U-965: the arrow is aria-hidden (read as words only), inside
      // one sentence span so the .home-empty column flex box keeps it on
      // the sentence's line. Mirrors the static row in web/index.html.
      list.innerHTML = '<li class="home-empty"><span>pick a champion above'
        + '<span class="ub-pick-arrow" aria-hidden="true"> \u2191</span></span></li>';
      if (lbl) lbl.textContent = "No champion selected";
      if (cnt) cnt.textContent = "-";
      if (hint) hint.textContent = "Pick a champion to view their saved builds.";
      _UB.builds = [];
      _UB.listChamp = null;
      return;
    }
    const renderChamp = champ || "Tristana";
    const champName = _UB.champName || champ;
    if (lbl) lbl.textContent = champ ? champName.toUpperCase() : "TRISTANA (MOCK)";
    if (hint) hint.textContent = champ
      ? `Builds here append to the engine's 3 SR-draft profiles for ${champName}.`
      : "Dev UI mock fixture - toggle off in Settings to see live data.";
    // S144-U-951: a champion switch clears the previous champion's rows at
    // once (their Edit / Delete belong to that champion) and says the new
    // list is loading; a re-render of the painted champion (after a save,
    // a delete or an edit toggle) keeps its rows until the answer lands.
    // Under ?ui_mock=1 the fixture rows stand for any champion (the
    // ?ub_form=mock audit hook keys a champion over them), so they stay.
    if (!uiMockOn && champ !== _UB.listChamp) {
      _UB.builds = [];
      _UB.listChamp = null;
      list.innerHTML = '<li class="home-empty">loading builds...</li>';
      if (cnt) cnt.textContent = "...";
    }
    const liveFetch = champ
      ? _ubGetBuilds(champ)
      : Promise.resolve({ ok: true, builds: [] });
    liveFetch
      .then(async (got) => {
        let builds = got.builds;
        let mockUsed = false;
        if (!builds.length && uiMockOn) {
          try {
            const mockResp = await fetch("/data/ui_mock/user_builds.json",
                                         { cache: "no-store" });
            const mockJson = mockResp && mockResp.ok ? await mockResp.json() : releaseBody(mockResp);
            builds = (mockJson && Array.isArray(mockJson.builds)) ? mockJson.builds : [];
            mockUsed = builds.length > 0;
          } catch (_) {}
        }
        // A newer render (another pick) owns the list now.
        if (seq !== _UB.renderSeq) return;
        // S144-U-951: a failed answer is never painted as "no builds yet".
        if (!got.ok && !mockUsed) {
          _UB.builds = [];
          _UB.listChamp = null;
          if (cnt) cnt.textContent = "?";
          list.innerHTML = '<li class="home-empty">builds unavailable right now.</li>';
          return;
        }
        _UB.builds = builds;
        _UB.listChamp = champ;
        if (cnt) cnt.textContent = `${builds.length} build${builds.length === 1 ? "" : "s"}${mockUsed ? " (mock)" : ""}`;
        list.innerHTML = "";
        if (!builds.length) {
          list.innerHTML = '<li class="home-empty">no builds yet - click + Add build above.</li>';
          return;
        }
        builds.forEach((b, idx) => {
          const li = document.createElement("li");
          li.className = "ub-build-row";
          li.dataset.ubIndex = String(idx);
          if (_UB.editingId === b.id) li.classList.add("editing");

          const meta = document.createElement("div");
          meta.className = "ub-build-meta";
          const lab = document.createElement("span");
          lab.className = "ub-build-label";
          lab.textContent = b.label || "(unnamed)";
          const sub = document.createElement("span");
          sub.className = "ub-build-sub";
          sub.textContent = _ubFormatSubLine(b);
          meta.appendChild(lab);
          meta.appendChild(sub);
          const strip = _ubItemStrip(b);
          if (strip) meta.appendChild(strip);

          const editBtn = document.createElement("button");
          editBtn.type = "button";
          editBtn.className = "ub-btn ub-btn-ghost ub-btn-tiny";
          editBtn.textContent = "Edit";
          editBtn.addEventListener("click", () => _userBuildsOpenForm(b));

          const delBtn = document.createElement("button");
          delBtn.type = "button";
          delBtn.className = "ub-btn ub-btn-danger ub-btn-tiny";
          delBtn.textContent = "Delete";
          delBtn.addEventListener("click", () => _userBuildsDelete(b));

          li.appendChild(meta);
          li.appendChild(editBtn);
          li.appendChild(delBtn);
          list.appendChild(li);
        });
      })
      .catch(() => {
        if (seq !== _UB.renderSeq) return;
        _UB.builds = [];
        _UB.listChamp = null;
        if (cnt) cnt.textContent = "?";
        list.innerHTML = '<li class="home-empty">failed to load builds.</li>';
      });
  }
  // S144-U-951: the list GET. A non-2xx answer, a body that is not an
  // object holding a builds array, a network error and a request that has
  // not answered after UB_FETCH_TIMEOUT_MS (aborted; the guarded_fetch.js
  // figure) all settle as {ok: false}, so the list says it is unavailable
  // instead of "no builds yet" or the previous champion's rows for good.
  async function _ubGetBuilds(champ) {
    const UB_FETCH_TIMEOUT_MS = 15 * 1000;
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), UB_FETCH_TIMEOUT_MS)
                      : null;
    try {
      const init = { cache: "no-store" };
      if (ctl) init.signal = ctl.signal;
      const r = await fetch(
        `/api/sr-draft/user-builds?champion=${encodeURIComponent(champ)}`, init);
      if (!r || !r.ok) { releaseBody(r); return { ok: false, builds: [] }; }
      const d = await r.json();
      if (!d || typeof d !== "object" || !Array.isArray(d.builds)) {
        return { ok: false, builds: [] };
      }
      return { ok: true, builds: d.builds };
    } catch (_) {
      return { ok: false, builds: [] };
    } finally {
      if (timer) clearTimeout(timer);
    }
  }
  // -- Summoner-spell chooser (icon grid) -----------------------------
  function _spellById(id) {
    const n = parseInt(id, 10);
    return _UB_SPELLS.find((s) => s.id === n) || null;
  }
  function _spellIconUrl(img) {
    return img ? (_RP_DDRAGON_BASE + "spell/" + img) : "";
  }
  function _ubSpellRenderCurrent() {
    const dId = parseInt(_ubEl("ub-f-spell-d").value, 10);
    const fId = parseInt(_ubEl("ub-f-spell-f").value, 10);
    const dSp = _spellById(dId);
    const fSp = _spellById(fId);
    const dIcon = _ubEl("ub-sp-d-icon");
    const fIcon = _ubEl("ub-sp-f-icon");
    if (dIcon) { dIcon.src = _spellIconUrl(dSp && dSp.img); dIcon.alt = (dSp && dSp.name) || ""; }
    if (fIcon) { fIcon.src = _spellIconUrl(fSp && fSp.img); fIcon.alt = (fSp && fSp.name) || ""; }
    const dName = _ubEl("ub-sp-d-name");
    const fName = _ubEl("ub-sp-f-name");
    if (dName) dName.textContent = (dSp && dSp.name) || "-";
    if (fName) fName.textContent = (fSp && fSp.name) || "-";
    // RM-1133: aria-pressed announces which slot the next pick fills; the
    // .active border alone left a screen reader two identical buttons.
    for (const s of ["d", "f"]) {
      const slotEl = _ubEl(`ub-sp-slot-${s}`);
      slotEl.classList.toggle("active", _SP.active === s);
      slotEl.setAttribute("aria-pressed", _SP.active === s ? "true" : "false");
    }
  }
  function _ubSpellRenderGrid() {
    const g = _ubEl("ub-sp-grid");
    if (!g || g.dataset.wired === "1") return;
    g.dataset.wired = "1";
    g.innerHTML = "";
    for (const sp of _UB_SPELLS) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ub-sp-cell";
      b.title = `${sp.name} (id ${sp.id})`;
      b.dataset.spellId = String(sp.id);
      const img = document.createElement("img");
      img.src = _spellIconUrl(sp.img);
      img.alt = sp.name;
      const cap = document.createElement("span");
      cap.className = "ub-sp-cell-name";
      cap.textContent = sp.name;
      b.appendChild(img);
      b.appendChild(cap);
      b.addEventListener("click", () => _ubSpellPick(sp.id));
      g.appendChild(b);
    }
  }
  function _ubSpellSlotActivate(slot) {
    _SP.active = (slot === "f") ? "f" : "d";
    _ubSpellRenderCurrent();
  }
  function _ubSpellPick(id) {
    const slot   = _SP.active === "f" ? "f" : "d";
    const otherSlot = slot === "d" ? "f" : "d";
    const slotInput  = _ubEl(`ub-f-spell-${slot}`);
    const otherInput = _ubEl(`ub-f-spell-${otherSlot}`);
    if (!slotInput) return;
    const prev = parseInt(slotInput.value, 10);
    const other = parseInt(otherInput && otherInput.value, 10);
    if (id === other && otherInput) {
      // Swap so the operator can hot-swap by picking the other spell.
      otherInput.value = prev;
    }
    slotInput.value = id;
    // Auto-flip the active slot so two picks in a row populate both.
    _SP.active = otherSlot;
    _ubSpellRenderCurrent();
  }

  // -- Rune Page builder (5-tree tabs + keystone + minor picker) -----
  function _runeIconUrl(rel) {
    return rel ? (_RP_DDRAGON_BASE + rel) : "";
  }
  // DDragon rune shortDesc is HTML; for a plain-text title= hover we strip all
  // tags + decode the few entities DDragon emits, then collapse whitespace.
  // Null-safe. Same contract as build_insights.js _stripHtml: both delegate to
  // lib/helpers.htmlToText (fixpoint tag strip, &amp; decoded last - CodeQL
  // js/double-escaping + js/incomplete-multi-character-sanitization). The
  // caller assigns the result to a .title property, so it stays text.
  function _stripHtml(s) {
    return htmlToText(s);
  }
  function _ubRpFetchTrees() {
    if (_RP_TREES) return Promise.resolve(_RP_TREES);
    return fetch("/api/dictionary/runes", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((d) => {
        _RP_TREES = Array.isArray(d) ? d : [];
        return _RP_TREES;
      })
      .catch(() => { _RP_TREES = []; return _RP_TREES; });
  }
  function _ubRpTreeByName(name) {
    if (!name || !_RP_TREES) return null;
    return _RP_TREES.find((t) => t.key === name || t.name === name) || null;
  }
  function _ubRpRenderTabs() {
    const tabs = _ubEl("ub-rp-tabs");
    if (!tabs) return;
    tabs.innerHTML = "";
    for (const t of (_RP_TREES || [])) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ub-rp-tab";
      b.dataset.tree = t.key;
      b.setAttribute("role", "tab");
      // RM-1084: aria-selected follows the .active paint, so the selected
      // tree is announced as selected, not just drawn that way.
      const on = _RP.primaryTree === t.key;
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.classList.toggle("active", on);
      const img = document.createElement("img");
      img.src = _runeIconUrl(t.icon);
      img.alt = t.name;
      const cap = document.createElement("span");
      cap.textContent = t.name;
      b.appendChild(img);
      b.appendChild(cap);
      // RM-1086: each tab names the rows pane it drives.
      b.id = `ub-rp-tab-${t.key}`;
      b.setAttribute("aria-controls", "ub-rp-primary-rows");
      b.addEventListener("click", () => _ubRpPickPrimary(t.key));
      tabs.appendChild(b);
    }
    _ubRpTabStops(tabs, "ub-rp-primary-rows");
  }
  // RM-1085: the roving-tabindex half of the two tree tablists. The
  // selected enabled tab (else the first enabled one) is the bar's single Tab
  // stop; the rows pane is labelled by the selected tab.
  function _ubRpTabStops(bar, panelId) {
    const tabs = Array.from(bar.querySelectorAll("button"));
    const live = tabs.filter((b) => !b.disabled);
    const sel = live.find((b) => b.getAttribute("aria-selected") === "true");
    const stop = sel || live[0] || null;
    for (const b of tabs) b.tabIndex = (b === stop) ? 0 : -1;
    const panel = _ubEl(panelId);
    if (!panel) return;
    if (sel) panel.setAttribute("aria-labelledby", sel.id);
    else panel.removeAttribute("aria-labelledby");
    if (bar.dataset.kbWired !== "1") {
      bar.addEventListener("keydown", _ubRpOnTabKeydown);
      bar.dataset.kbWired = "1";
    }
  }
  // RM-1085: arrow keys for the tree tablists. WAI-ARIA APG tabs, MANUAL
  // activation: arrows only move focus, Enter / Space pick (native button
  // click). Not automatic, because a tree pick clears that pane's keystone
  // and minor runes, so arrowing across the bar must not pick every tree it
  // passes. Disabled tabs (the secondary copy of the primary tree) are
  // skipped; modified keys and Up / Down are left to the browser.
  function _ubRpOnTabKeydown(e) {
    const tabs = Array.from(e.currentTarget.querySelectorAll("button"))
      .filter((b) => !b.disabled);
    const at = tabs.indexOf(e.target);
    if (at < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
    let next = -1;
    if (e.key === "ArrowRight") next = (at + 1) % tabs.length;
    else if (e.key === "ArrowLeft") next = (at - 1 + tabs.length) % tabs.length;
    else if (e.key === "Home") next = 0;
    else if (e.key === "End") next = tabs.length - 1;
    if (next < 0) return;
    e.preventDefault();
    tabs[next].focus();
  }
  // RM-1085: every pick rebuilds the builder with innerHTML, which threw
  // keyboard focus to <body>. Capture a stable key (pane id plus data-tree /
  // data-rune / data-row) before the rebuild and re-focus by it after. Null
  // when focus was not inside a pane, so the restore never steals focus.
  const _UB_RP_PANES = ["ub-rp-tabs", "ub-rp-primary-rows", "ub-rp-sec-trees", "ub-rp-secondary-rows"];
  function _ubRpCaptureFocus() {
    const el = document.activeElement;
    if (!el || el.tagName !== "BUTTON") return null;
    const pane = _UB_RP_PANES.find((id) => {
      const p = _ubEl(id);
      return p && p.contains(el);
    });
    if (!pane) return null;
    return { pane, tree: el.dataset.tree || "", rune: el.dataset.rune || "", row: el.dataset.row || "" };
  }
  function _ubRpRestoreFocus(key) {
    if (!key) return;
    const pane = _ubEl(key.pane);
    if (!pane) return;
    const hit = Array.from(pane.querySelectorAll("button")).find((b) =>
      (b.dataset.tree || "") === key.tree
      && (b.dataset.rune || "") === key.rune
      && (b.dataset.row || "") === key.row);
    if (hit && !hit.disabled) hit.focus();
  }
  function _ubRpRenderSecTrees() {
    const row = _ubEl("ub-rp-sec-trees");
    if (!row) return;
    row.innerHTML = "";
    for (const t of (_RP_TREES || [])) {
      const isPrimary = (t.key === _RP.primaryTree);
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ub-rp-sec-tab";
      b.dataset.tree = t.key;
      b.disabled = isPrimary;
      // RM-1084: #ub-rp-sec-trees is a role="tablist"; its buttons are its
      // tabs (the tablist had no tab children before).
      const on = _RP.secondaryTree === t.key;
      b.setAttribute("role", "tab");
      b.setAttribute("aria-selected", on ? "true" : "false");
      b.classList.toggle("active", on);
      b.classList.toggle("disabled", isPrimary);
      const img = document.createElement("img");
      img.src = _runeIconUrl(t.icon);
      img.alt = t.name;
      const cap = document.createElement("span");
      cap.textContent = t.name;
      b.appendChild(img);
      b.appendChild(cap);
      b.id = `ub-rp-sec-tab-${t.key}`;
      b.setAttribute("aria-controls", "ub-rp-secondary-rows");
      b.addEventListener("click", () => { if (!isPrimary) _ubRpPickSecondary(t.key); });
      row.appendChild(b);
    }
    _ubRpTabStops(row, "ub-rp-secondary-rows");
  }
  function _ubRpBuildRow(rune, kind, rowIdx) {
    const c = document.createElement("button");
    c.type = "button";
    c.className = `ub-rp-rune ub-rp-rune-${kind}`;
    c.dataset.rune = rune.name;
    c.dataset.row  = String(rowIdx);
    const isKeystone = (kind === "keystone");
    const sel = (
      isKeystone ? (_RP.keystone === rune.name) :
      kind === "primary" ? _RP.primaryMinors.includes(rune.name) :
      _RP.secondaryMinors.includes(rune.name)
    );
    c.classList.toggle("selected", sel);
    // Descriptive hover: "Name - effect". rune comes from /api/dictionary/runes
    // so it already carries shortDesc (HTML) - strip to plain text for the
    // title. DOM property assignment, so no HTML-escaping needed.
    c.title = rune.name + (rune.shortDesc ? " - " + _stripHtml(rune.shortDesc) : "");
    const img = document.createElement("img");
    img.src = _runeIconUrl(rune.icon);
    img.alt = rune.name;
    const cap = document.createElement("span");
    cap.textContent = rune.name;
    c.appendChild(img);
    c.appendChild(cap);
    c.addEventListener("click", () => {
      if (isKeystone) _ubRpPickKeystone(rune.name);
      else if (kind === "primary") _ubRpToggleMinor("primary", rowIdx, rune.name);
      else _ubRpToggleMinor("secondary", rowIdx, rune.name);
    });
    return c;
  }
  function _ubRpRenderRows(treeName, containerId, kind) {
    const cont = _ubEl(containerId);
    if (!cont) return;
    cont.innerHTML = "";
    const tree = _ubRpTreeByName(treeName);
    if (!tree) {
      cont.innerHTML = '<div class="ub-rp-empty">pick a tree above</div>';
      return;
    }
    tree.slots.forEach((slot, i) => {
      // For the SECONDARY pane, skip the keystone slot (row 0); the
      // secondary tree only contributes minor runes per the game's rules.
      if (kind === "secondary" && i === 0) return;
      const rowEl = document.createElement("div");
      rowEl.className = "ub-rp-row";
      rowEl.dataset.rowIdx = String(i);
      for (const rune of slot.runes) {
        const cellKind = (kind === "primary" && i === 0) ? "keystone" : kind;
        rowEl.appendChild(_ubRpBuildRow(rune, cellKind, i));
      }
      cont.appendChild(rowEl);
    });
  }
  function _ubRpRenderSummary() {
    const s = _ubEl("ub-rp-summary");
    if (!s) return;
    const bits = [];
    if (_RP.keystone) bits.push(`Keystone: ${_RP.keystone}`);
    if (_RP.primaryTree) {
      const mins = _RP.primaryMinors.filter(Boolean);
      bits.push(`Primary: ${_RP.primaryTree}${mins.length ? " (" + mins.join(" + ") + ")" : ""}`);
    }
    if (_RP.secondaryTree) {
      const mins = _RP.secondaryMinors.filter(Boolean);
      bits.push(`Secondary: ${_RP.secondaryTree}${mins.length ? " (" + mins.join(" + ") + ")" : ""}`);
    }
    s.textContent = bits.length ? bits.join("  -  ") : "Pick a tree tab, then a keystone.";
  }
  function _ubRpSyncTextFields() {
    const k = _ubEl("ub-f-keystone");
    const p = _ubEl("ub-f-primary");
    const sc = _ubEl("ub-f-secondary");
    if (k)  k.value = _RP.keystone     || "";
    if (p)  p.value = _RP.primaryTree  || "";
    if (sc) sc.value = _RP.secondaryTree || "";
  }
  function _ubRpRenderAll() {
    const focusKey = _ubRpCaptureFocus();
    _ubRpRenderTabs();
    _ubRpRenderRows(_RP.primaryTree,   "ub-rp-primary-rows",   "primary");
    _ubRpRenderSecTrees();
    _ubRpRenderRows(_RP.secondaryTree, "ub-rp-secondary-rows", "secondary");
    _ubRpRenderSummary();
    _ubRpSyncTextFields();
    _ubRpRestoreFocus(focusKey);
  }
  function _ubRpPickPrimary(treeName) {
    if (_RP.primaryTree === treeName) return;
    _RP.primaryTree = treeName;
    // Reset keystone + primary minors when the tree changes.
    _RP.keystone = null;
    _RP.primaryMinors = [];
    // If the new primary == current secondary, clear secondary so they
    // can never be the same tree (game rule).
    if (_RP.secondaryTree === treeName) {
      _RP.secondaryTree = null;
      _RP.secondaryMinors = [];
    }
    _ubRpRenderAll();
  }
  function _ubRpPickSecondary(treeName) {
    if (treeName === _RP.primaryTree) return;
    _RP.secondaryTree = treeName;
    _RP.secondaryMinors = [];
    _ubRpRenderAll();
  }
  function _ubRpPickKeystone(name) {
    _RP.keystone = (_RP.keystone === name) ? null : name;
    _ubRpRenderAll();
  }
  function _ubRpToggleMinor(side, rowIdx, name) {
    // Single-pick per row in the primary pane; up to 2 total in the
    // secondary pane with no per-row enforcement (visual freedom matches
    // the operator's stated "tabs + driven fields" scope).
    if (side === "primary") {
      const tree = _ubRpTreeByName(_RP.primaryTree);
      if (!tree) return;
      const rowNames = (tree.slots[rowIdx] || {}).runes.map((r) => r.name);
      // Remove any prior pick from THIS row, then add the new one.
      _RP.primaryMinors = _RP.primaryMinors.filter((n) => !rowNames.includes(n));
      if (!_RP.primaryMinors.includes(name)) _RP.primaryMinors.push(name);
    } else {
      const arr = _RP.secondaryMinors;
      if (arr.includes(name)) {
        _RP.secondaryMinors = arr.filter((n) => n !== name);
      } else if (arr.length >= 2) {
        // Replace the oldest to keep at 2.
        _RP.secondaryMinors = [arr[1], name];
      } else {
        _RP.secondaryMinors = [...arr, name];
      }
    }
    _ubRpRenderAll();
  }
  function _ubRpResetFromBuild(b) {
    const r = (b && b.runes) || {};
    _RP.primaryTree     = r.primary   || null;
    _RP.secondaryTree   = r.secondary || null;
    _RP.keystone        = r.keystone  || null;
    _RP.primaryMinors   = Array.isArray(r.minor_primary)   ? r.minor_primary.slice()   : [];
    _RP.secondaryMinors = Array.isArray(r.minor_secondary) ? r.minor_secondary.slice() : [];
  }

  function _userBuildsOpenForm(buildOrNull) {
    const pane  = _ubEl("ub-form-pane");
    const title = _ubEl("ub-form-title");
    if (!pane) return;
    if (!_UB.champion) {
      _ubFormStatus("Pick a champion first.", "error");
      return;
    }
    pane.hidden = false;
    _UB.editingId = (buildOrNull && buildOrNull.id) || null;
    // S144-U-577: the title names the build by its label. The store id is
    // an internal token the operator never sees (coaches/sr_user_builds.py
    // _gen_id), so "Edit build (3fa81c...)" named nothing a player knows.
    if (title) {
      const lab = (buildOrNull && typeof buildOrNull.label === "string")
        ? buildOrNull.label.trim() : "";
      title.textContent = !_UB.editingId ? "Add build"
        : (lab ? `Edit build: ${lab}` : "Edit build");
    }

    const b = buildOrNull || {};
    const sp = b.summoner_spells || [4, 14];
    _ubEl("ub-f-label").value     = b.label || "";
    _ubEl("ub-f-role").value      = b.role || "";
    _ubEl("ub-f-spell-d").value   = (sp[0] != null) ? sp[0] : 4;
    _ubEl("ub-f-spell-f").value   = (sp[1] != null) ? sp[1] : 14;
    _ubEl("ub-f-items").value     = (b.items || []).join("\n");
    _ubEl("ub-f-notes").value     = b.notes || "";
    _ubRpResetFromBuild(b);
    _SP.active = "d";
    _ubSpellRenderGrid();
    _ubSpellRenderCurrent();
    _ubFormStatus("", null);
    _ubRpFetchTrees().then(_ubRpRenderAll);
    // Wire the spell-slot click handlers once. _userBuildsWireOnce
    // wires top-level toolbar buttons; the slot buttons live INSIDE the
    // form pane that opens lazily, so wire here gated by a dataset flag.
    for (const slot of ["d", "f"]) {
      const el = _ubEl(`ub-sp-slot-${slot}`);
      if (el && el.dataset.wired !== "1") {
        el.dataset.wired = "1";
        el.addEventListener("click", () => _ubSpellSlotActivate(slot));
      }
    }
    // Re-highlight rows so the editing one gets the active border.
    _userBuildsFetchAndRender();
    // Focus the label field for fast typing - now, not from a timer. The old
    // 50 ms setTimeout fired after the rune trees could already be up and
    // focus already moved into the builder, and threw it back to the label
    // (C6, s154). The pane is unhidden above, so focus() lands at once.
    const labelField = _ubEl("ub-f-label");
    if (labelField) labelField.focus();
  }
  function _userBuildsCloseForm() {
    const pane = _ubEl("ub-form-pane");
    if (pane) pane.hidden = true;
    _UB.editingId = null;
    _userBuildsFetchAndRender();
  }
  function _ubFormStatus(msg, kind) {
    const s = _ubEl("ub-form-status");
    if (!s) return;
    if (!msg) { s.hidden = true; s.textContent = ""; s.className = "ub-form-status"; return; }
    s.hidden = false;
    s.textContent = msg;
    s.className = "ub-form-status" + (kind === "ok" ? " ok" : kind === "error" ? " error" : "");
  }
  function _ubReadForm() {
    const items = (_ubEl("ub-f-items").value || "")
      .split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
    const dRaw = parseInt(_ubEl("ub-f-spell-d").value, 10);
    const fRaw = parseInt(_ubEl("ub-f-spell-f").value, 10);
    const d = Number.isFinite(dRaw) ? dRaw : 4;
    const f = Number.isFinite(fRaw) ? fRaw : 14;
    return {
      label:    (_ubEl("ub-f-label").value || "").trim(),
      role:     (_ubEl("ub-f-role").value  || "").trim() || null,
      runes: {
        keystone:        _RP.keystone     || (_ubEl("ub-f-keystone").value  || "").trim(),
        primary:         _RP.primaryTree  || (_ubEl("ub-f-primary").value   || "").trim(),
        secondary:       _RP.secondaryTree || (_ubEl("ub-f-secondary").value || "").trim(),
        minor_primary:   _RP.primaryMinors.slice(),
        minor_secondary: _RP.secondaryMinors.slice(),
      },
      summoner_spells: [d, f],
      items:    items,
      notes:    (_ubEl("ub-f-notes").value || "").trim(),
    };
  }
  // S144-U-581: the store keeps the first MAX_ITEMS items and cuts each
  // name to MAX_ITEM_NAME_LEN characters (coaches/sr_user_builds.py
  // _normalize_record), silently. The caps ride on #ub-f-items as
  // data-max-items / data-max-item-len; a list over either is refused here
  // so what is saved is what was typed. Characters are code points, as the
  // store counts them (Python len), not UTF-16 units.
  function _ubItemsCapError(items) {
    const ta = _ubEl("ub-f-items");
    if (!ta) return null;
    const maxItems = parseInt(ta.dataset.maxItems, 10);
    const maxLen   = parseInt(ta.dataset.maxItemLen, 10);
    if (Number.isFinite(maxItems) && items.length > maxItems) {
      return `Too many items: ${items.length} listed; a build keeps at most ${maxItems}.`;
    }
    if (Number.isFinite(maxLen)) {
      for (let i = 0; i < items.length; i++) {
        const n = Array.from(items[i]).length;
        if (n > maxLen) {
          return `Item ${i + 1} is ${n} characters; an item name keeps at most ${maxLen}.`;
        }
      }
    }
    return null;
  }
  function _userBuildsSave() {
    if (_UB.saving) return;
    if (!_UB.champion) { _ubFormStatus("Pick a champion first.", "error"); return; }
    const build = _ubReadForm();
    if (!build.label) { _ubFormStatus("Label is required.", "error"); return; }
    if (!build.items.length) { _ubFormStatus("At least one item required.", "error"); return; }
    const capErr = _ubItemsCapError(build.items);
    if (capErr) { _ubFormStatus(capErr, "error"); return; }
    const action = _UB.editingId ? "update" : "add";
    const body   = { action, champion: _UB.champion };
    if (_UB.editingId) { body.id = _UB.editingId; body.patch = build; }
    else               { body.build = build; }
    _UB.saving = true;
    _ubFormStatus(action === "add" ? "Saving..." : "Updating...", null);
    fetch("/api/sr-draft/user-builds", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify(body),
    })
      .then(async (r) => {
        const txt = await r.text();
        let json = null;
        try { json = JSON.parse(txt); } catch (_) {}
        if (!r.ok || !json || json.ok !== true) {
          const msg = (json && json.error) || `HTTP ${r.status}`;
          _ubFormStatus(`Save failed: ${msg}`, "error");
          return;
        }
        _ubFormStatus("Saved \u2713", "ok");
        _UB.editingId = null;
        const pane = _ubEl("ub-form-pane");
        if (pane) pane.hidden = true;
        _userBuildsFetchAndRender();
      })
      .catch((e) => _ubFormStatus(`Save failed: ${e}`, "error"))
      .finally(() => { _UB.saving = false; });
  }
  function _userBuildsDelete(build) {
    if (!build || !build.id) return;
    if (!confirm(`Delete build "${build.label}" for ${_UB.champName || _UB.champion}?`)) return;
    fetch("/api/sr-draft/user-builds", {
      method:  "POST",
      headers: { "Content-Type": "application/json" },
      body:    JSON.stringify({
        action:   "delete",
        champion: _UB.champion,
        id:       build.id,
      }),
    })
      .then(async (r) => {
        const json = await r.json().catch(() => null);
        if (!r.ok || !json || json.ok !== true) {
          alert(`Delete failed: ${(json && json.error) || ("HTTP " + r.status)}`);
          return;
        }
        if (_UB.editingId === build.id) _userBuildsCloseForm();
        else _userBuildsFetchAndRender();
      })
      .catch((e) => alert(`Delete failed: ${e}`));
  }
  // S144-U-711: resolve typed text to a champion, then key the page on its
  // DDragon id. `how` is "commit" (a change: Enter, blur), "type" (a pause
  // in typing, or a datalist pick) or "restore" (the remembered champion).
  // A commit or restore shows the display name in the input; typing never
  // respells what is being typed ("Nunu" on the way to "Nunu & Willump").
  // Text that names no champion is reported on a commit, waited out while
  // typing, and dropped on a restore. The id is what is remembered; a
  // display name remembered before this change still resolves.
  function _ubChampionPicked(text, how) {
    const seq = ++_UB.pickSeq;
    const p = _ubChampionPickResolve(text, how, seq);
    _UB.pickPending = p;
    const settled = () => { if (_UB.pickPending === p) _UB.pickPending = null; };
    p.then(settled, settled);
    return p;
  }
  // S144-U-752: resolves once no champion pick is pending; a pick started
  // while waiting is waited out too. Never rejects.
  function _ubPickSettled() {
    const p = _UB.pickPending;
    if (!p) return Promise.resolve();
    const next = () => _ubPickSettled();
    return p.then(next, next);
  }
  // S144-U-752: "+ Add build" opens the editor for the champion the pick
  // SETTLES on. A pick waits on /api/champions until that list is cached (and
  // always when it does not answer), and opening at once read the champion
  // before the pick set it: "Pick a champion first." under a typed champion,
  // or the editor opened for the previous one and shut when the pick landed.
  // With no pick pending it opens in the click's own task, as before.
  // Guard: tests/snapshot_panels/test_user_builds_add_waits_for_pick_s144u752.py.
  function _ubAddClicked() {
    if (!_UB.pickPending) { _userBuildsOpenForm(null); return; }
    _ubPickSettled().then(() => _userBuildsOpenForm(null));
  }
  function _ubChampionPickResolve(text, how, seq) {
    return _ubChampionsList().then((rows) => {
      if (seq !== _UB.pickSeq) return;
      const t = String(text == null ? "" : text).trim();
      const hit = _ubResolveChamp(t, rows);
      if (!hit && t && how !== "commit") return;   // mid-word, or a stale memory
      if (!hit && !t && how === "restore") return;
      if (hit && how !== "type") {
        const inp = _ubEl("ub-champion-input");
        if (inp && inp.value !== hit.name) inp.value = hit.name;
      }
      const unknown = hit ? null : (t || null);
      const slug = hit ? hit.slug : null;
      _UB.champName = hit ? hit.name : null;
      if (slug === _UB.champion && unknown === _UB.unknown) return;
      _UB.champion = slug;
      _UB.unknown = unknown;
      if (slug) {
        try { localStorage.setItem("rc-ub-last-champ", slug); } catch (_) {}
      }
      // Close any open form when the champion changes - editingId is
      // scoped to the previous champion's builds.
      const pane = _ubEl("ub-form-pane");
      if (pane) pane.hidden = true;
      _UB.editingId = null;
      _userBuildsFetchAndRender();
    });
  }
  function _userBuildsWireOnce() {
    if (window.__userBuildsWired) return;
    window.__userBuildsWired = true;
    _ubPopulateDatalist();
    const inp = _ubEl("ub-champion-input");
    if (inp) {
      let last = null;
      try { last = localStorage.getItem("rc-ub-last-champ"); } catch (_) {}
      if (last) _ubChampionPicked(last, "restore");
      inp.addEventListener("change", () => {
        clearTimeout(window.__ubChampDebounce);
        _ubChampionPicked(inp.value, "commit");
      });
      inp.addEventListener("input",  () => {
        // Datalist selections fire 'input' once chosen; debounce a bit
        // so we don't flood the API while typing.
        clearTimeout(window.__ubChampDebounce);
        window.__ubChampDebounce = setTimeout(() => {
          _ubChampionPicked(inp.value, "type");
        }, 300);
      });
    }
    const addBtn = _ubEl("ub-add-btn");
    if (addBtn) addBtn.addEventListener("click", _ubAddClicked);
    const closeBtn = _ubEl("ub-form-close");
    if (closeBtn) closeBtn.addEventListener("click", _userBuildsCloseForm);
    const cancelBtn = _ubEl("ub-form-cancel");
    if (cancelBtn) cancelBtn.addEventListener("click", _userBuildsCloseForm);
    const saveBtn = _ubEl("ub-form-save");
    if (saveBtn) saveBtn.addEventListener("click", _userBuildsSave);
  }


  // -- Home / lobby landing view (2026-04-26) ---------------------------
  // Shown when the user is sitting in client mode with no game/champ-
  // select active (i.e. between matches or just after RC boot). Pulls
  // /api/home/summary every 20s. Hides during ChampSelect / InProgress
  // so the main panel grid is unobstructed.
  // HOME mode-tab filter (operator ruling 2026-07-04): SR/ARAM/ARENA tabs so
  // modes do not taint each other's stats. Persisted per-browser in
  // localStorage; whitelisted so a stale/foreign value degrades to ALL.
  function _homeModeTabLoad() {
    try {
      const t = localStorage.getItem("rc-home-mode-tab");
      if (t === "SR" || t === "ARAM" || t === "ARENA" || t === "ALL") return t;
    } catch (_) {}
    return "ALL";
  }
  const _HOME = { lastFetchAt: 0, intervalMs: 20000, fetching: false,
                  modeTab: _homeModeTabLoad() };
  function _homeShouldShow(lcu) {
    if (state.mode !== "client") return false;
    if (lcu && (lcu.phase === "ChampSelect"
                || lcu.phase === "InProgress"
                || lcu.phase === "GameStart")) return false;
    return true;
  }
  // S144-U-547: a RECENT card item icon names its item from the items index
  // (ITEMS.byId, web/data/items_index.json) on alt and title, set as text;
  // an id the index does not know stays unnamed (alt "", no title). Icons
  // drawn before the index landed are named IN PLACE on rc:items-ready, so
  // the cards are not rebuilt and a focused card keeps its focus.
  // Guard: tests/snapshot_panels/test_home_recent_item_names.py.
  function _homeNameItemIcon(img) {
    const n = (ITEMS && ITEMS.byId) ? ITEMS.byId[img.dataset.itemId] : "";
    const name = (typeof n === "string") ? n.trim() : "";
    img.alt = name;
    if (name) img.title = name;
    else { img.removeAttribute("title"); img.removeAttribute("data-tt"); }
  }
  document.addEventListener("rc:items-ready", () => {
    document.querySelectorAll(
      "#home-recent-list .home-recent-item-icon[data-item-id]")
      .forEach(_homeNameItemIcon);
  });
  // S144-U-734: the 20 s summary tick rebuilds #home-recent-list, which
  // destroyed a focused card and threw keyboard focus to <body>. Snapshot
  // the focused ARMED card's key (data-match-ts) and position before the
  // rebuild; restore onto the card with that key, else the armed card at the
  // same position. Null when focus was not on a card, so a refresh never
  // steals focus. Pattern: web/js/lib/overlay_layout.js _captureMenuFocus.
  // Guard: tests/snapshot_panels/test_home_recent_card_focus_across_refresh_s144u734.py.
  const _HOME_ARMED_CARD = '.home-recent-card[role="button"]';
  function _homeRecentFocusSnap(ul) {
    const a = document.activeElement;
    if (!a || a === document.body || !ul.contains(a)) return null;
    if (!a.matches || !a.matches(_HOME_ARMED_CARD)) return null;
    const pos = Array.from(ul.querySelectorAll(_HOME_ARMED_CARD)).indexOf(a);
    return { ts: a.dataset.matchTs || "", pos };
  }
  function _homeRecentFocusRestore(ul, snap) {
    if (!snap) return;
    const cards = Array.from(ul.querySelectorAll(_HOME_ARMED_CARD));
    if (!cards.length) return;
    const el = cards.find((c) => snap.ts && c.dataset.matchTs === snap.ts)
            || cards[Math.min(Math.max(snap.pos, 0), cards.length - 1)];
    try { el.focus({ preventScroll: true }); } catch (_) { el.focus(); }
  }
  // S144-U-987: the 20 s summary tick re-sent the same rows, and every
  // render rebuilt every card: a new champion portrait and item icon request
  // per card per tick (the dashboard answers no-store). The cards are
  // rebuilt only when what they draw changes: the shown rows, the DDragon
  // version and each row's resolved portrait id (the champions index can
  // land after the first paint); item names are set in place on
  // rc:items-ready (S144-U-547). Any other writer of the list (the
  // did-not-load line) replaces its first child, which re-arms the rebuild.
  // A sig that cannot be taken rebuilds.
  // Guard: tests/snapshot_panels/test_home_portraits_write_once_s144u987.py.
  function _homeRecentSig(shown) {
    const ver = (typeof CHAMPS !== "undefined" && CHAMPS && CHAMPS.version) ? CHAMPS.version : DDRAGON_FALLBACK_VERSION;
    try {
      return JSON.stringify([ver, shown,
        shown.map((m) => _resolveChampId(_textOf(m && m.champion)) || "")]);
    } catch (_) { return null; }
  }
  // S144-U-989: a Home paint that ran before the champions index landed drew
  // raw-name portrait URLs ("Kai'Sa.png", "Renata%20Glasc.png"; both 404, so
  // onerror hid them) until the next 20 s tick. On rc:champs-ready (and
  // rc:champ-aliases-ready) the RECENT portraits, the item icons when the
  // DDragon version moved, and the Tonight's Pick portrait are re-pointed IN
  // PLACE: no card rebuild, so a focused card keeps its focus, and the sig is
  // re-taken so the next tick does not rebuild either.
  // S144-U-988: a portrait whose src changes is shown again (an earlier
  // failed load hid it, and nothing reset that); a new src that fails hides
  // it again through its own onerror.
  // Guard: tests/snapshot_panels/test_home_portraits_index_late_s144u989.py.
  function _homeVer() {
    return (typeof CHAMPS !== "undefined" && CHAMPS && CHAMPS.version) ? CHAMPS.version : DDRAGON_FALLBACK_VERSION;
  }
  function _homePortraitSrc(champT, ver) {
    const cid = _resolveChampId(champT) || encodeURIComponent(champT);
    return `/data/ddragon/${ver}/img/champion/${cid}.png`;
  }
  function _homeSetPortrait(img, src) {
    if (img.getAttribute("src") === src) return;
    img.style.visibility = "";
    img.src = src;
  }
  // S144-U-997: the hero motif (#home-hero-bg) is written through here only,
  // so it is written only when its file changes, an empty src clears it, and
  // the champion it names is kept on the node for the late-index re-point.
  // Guard: tests/snapshot_panels/test_home_hero_motif_write_once_s144u997.py.
  function _homeSetMotif(bg, champT, src) {
    bg.__rcChamp = champT;
    if (bg.__rcMotifSrc === src) return;
    bg.__rcMotifSrc = src;
    bg.style.backgroundImage = src ? `url("${src}")` : "";
  }
  function _homeRepaintPortraits() {
    const ver = _homeVer();
    const ul = document.getElementById("home-recent-list");
    if (ul && ul.firstChild && ul.__rcRecentFirst === ul.firstChild
        && Array.isArray(ul.__rcRecentShown)) {
      ul.querySelectorAll("img.home-recent-img").forEach((img) => {
        if (typeof img.__rcChamp === "string") {
          _homeSetPortrait(img, _homePortraitSrc(img.__rcChamp, ver));
        }
      });
      if (ul.__rcRecentVer !== ver) {
        ul.querySelectorAll(".home-recent-item-icon[data-item-id]").forEach((ii) => {
          delete ii.dataset.cdnRetry;
          _homeSetPortrait(ii, `/data/ddragon/${ver}/img/item/${ii.dataset.itemId}.png`);
        });
        ul.__rcRecentVer = ver;
      }
      ul.__rcRecentSig = _homeRecentSig(ul.__rcRecentShown);
    }
    const pick = document.getElementById("home-coach-pick-img");
    if (pick && typeof pick.__rcChamp === "string" && pick.__rcChamp) {
      _homeSetPortrait(pick, _homePortraitSrc(pick.__rcChamp, ver));
    }
    const motif = document.getElementById("home-hero-bg");
    if (motif && typeof motif.__rcChamp === "string" && motif.__rcChamp) {
      _homeSetMotif(motif, motif.__rcChamp, _homePortraitSrc(motif.__rcChamp, ver));
    }
  }
  document.addEventListener("rc:champs-ready", _homeRepaintPortraits);
  document.addEventListener("rc:champ-aliases-ready", _homeRepaintPortraits);
  function _homeRenderRecent(rows) {
    const ul = document.getElementById("home-recent-list");
    if (!ul) return;
    const shown = Array.isArray(rows) ? rows.slice(0, 3) : [];
    const sig = _homeRecentSig(shown);
    if (sig !== null && ul.firstChild && ul.__rcRecentSig === sig
        && ul.__rcRecentFirst === ul.firstChild) return;
    ul.__rcRecentSig = null;
    ul.__rcRecentShown = null;
    const focusSnap = _homeRecentFocusSnap(ul);
    ul.innerHTML = "";
    if (!rows || !rows.length) {
      ul.innerHTML = '<div class="home-empty">no matches yet</div>';
      ul.__rcRecentSig = sig;
      ul.__rcRecentShown = shown;
      ul.__rcRecentVer = _homeVer();
      ul.__rcRecentFirst = ul.firstChild;
      return;
    }
    // V1 redesign 2026-04-29: render each match as a visual card with a
    // colored stripe on the left, champion name + mode/time meta, KDA pill,
    // and grade badge on the right. Click routes to the History view.
    // HOME_QA A5/B1: the stripe now encodes the real WIN/LOSS (m.win), not a
    // grade tier - win -> "win" (green), loss -> "loss" (red), unknown
    // (win==null on pre-ingest rows) -> "neutral" (dim, no guessed result).
    // Round 2: RECENT 3 (operator ruling) - the backend already LIMITs to
    // 3; this clamp guards stale/mock payloads that still carry 5.
    for (const m of rows.slice(0, 3)) {
      const card = document.createElement("div");
      card.className = "home-recent-card";
      // S144-U-465: the builder writes no match_id; a stored one is kept
      // only as honest text or a positive integer ("[object Object]" was
      // stamped here). Guard: test_home_recent_card_items_honest.py.
      const midV = m.match_id;
      card.dataset.matchId = (Number.isSafeInteger(midV) && midV > 0)
        ? String(midV) : _textOf(midV);
      const gradeRaw = _gradeKey(m.grade);
      const champT = _textOf(m.champion);
      const stripeCls = (m.win === true) ? "win"
                      : (m.win === false) ? "loss"
                      : "neutral";
      // HOME round-2 (M4): compact 3-part meta - mode, short "14m"
      // duration, CS rate. The dropped detail (time-of-day, total CS)
      // moves onto the card title (hover) below.
      // S144-U-464: the length, CS total and CS rate are read only when each
      // is an honest number (dashboard/builders_home.py writes int / int /
      // float). A string rate threw here; "900" painted "15m"; a 0 rate
      // beside a real total painted a made-up "0.0/min" (0 = not recorded).
      // Guard: tests/snapshot_panels/test_home_recent_card_numbers_honest.py.
      const durS = m.duration_s;
      const dur = (typeof durS === "number" && Number.isFinite(durS)
                   && durS > 0)
        ? `${Math.floor(durS / 60)}m`
        : "";
      // S144-U-463: the timestamp is honest text or nothing; a number,
      // list or object threw here and skipped the rest of the Home render.
      const ts = _textOf(m.timestamp);
      const tsShort = _to12(ts.split(" ")[1]?.slice(0,5) || "");
      // s218: mode subtype hook - when backend supplies mode_subtype
      // (e.g. "Classic" / "Mayhem" for ARAM 450/920), join it to the
      // mode label. Pure passthrough for now since match_history.db
      // doesn't capture queue_id yet. TODO(s218-dummy-data): drop the
      // mode_subtype branch once ingest stops returning null.
      const modeLabel = [_textOf(m.mode), _textOf(m.mode_subtype)]
        .filter(Boolean).join(" ");
      // CS rate chip - DB already carries cs + cs_per_min per match.
      const csN = (Number.isInteger(m.cs) && m.cs > 0) ? m.cs : 0;
      const rate = m.cs_per_min;
      const csChip = (csN && typeof rate === "number"
                      && Number.isFinite(rate) && rate > 0)
        ? `${rate.toFixed(1)}/min`
        : "";
      const metaParts = [modeLabel, dur, csChip].filter(Boolean).join(" \u00b7 ");
      // Full meta string (adds time-of-day + total CS) rides the card
      // tooltip so the compact row loses no information.
      const fullMeta = [modeLabel, tsShort, dur,
        csN ? [`${csN} CS`, csChip].filter(Boolean).join(" \u00b7 ") : ""]
        .filter(Boolean).join(" \u00b7 ");
      card.title = fullMeta;

      const stripe = document.createElement("div");
      stripe.className = `home-recent-stripe ${stripeCls}`;
      // Champion portrait (DDragon icon, locally mirrored). Falls back
      // to a "?" placeholder if the file is missing. Use _resolveChampId
      // so display names like "Kai'Sa" / "Wukong" / "Renata Glasc" map to
      // their DDragon file ids ("Kaisa" / "MonkeyKing" / "Renata") instead
      // of trying to load a 404'ing URL-encoded version of the raw name.
      const ver = _homeVer();
      const img = document.createElement("img");
      img.className = "home-recent-img";
      img.alt = "";
      img.loading = "lazy";
      img.__rcChamp = champT;  // S144-U-989 in-place re-point
      img.src = _homePortraitSrc(champT, ver);
      img.onerror = () => { img.style.visibility = "hidden"; };
      const main = document.createElement("div");
      main.className = "home-recent-main";
      const champ = document.createElement("span");
      champ.className = "home-recent-champ";
      champ.textContent = champT || "?";
      const meta = document.createElement("span");
      meta.className = "home-recent-meta";
      meta.textContent = metaParts;
      main.append(champ, meta);
      // End-of-match build strip. s219 LCU-ingest supplies items[] for
      // ingested matches; matches predating the pipeline send [] and
      // render as empty hatched slots (graceful - never fabricated).
      // Icons resolve from the local DDragon mirror (same source as the
      // champion portrait above), CDN fallback when the mirror lags the
      // live patch - mirrors the active_match / last_match convention.
      const itemStrip = document.createElement("div");
      itemStrip.className = "home-recent-items";
      // S144-U-465: items are read only from a real list (builders_home.py
      // `_lcu_build_items` writes six ints, 0 = empty, or []), and an icon
      // paints only for a positive integer id. A string "3031" painted four
      // one-character icons; an object with a length painted its values.
      const itemsL = Array.isArray(m.items) ? m.items : [];
      const slotCount = itemsL.length ? itemsL.length : 6;
      for (let i = 0; i < Math.min(slotCount, 6); i++) {
        const slot = document.createElement("span");
        slot.className = "home-recent-item-slot";
        const iid = itemsL[i];
        if (Number.isSafeInteger(iid) && iid > 0) {
          const ii = document.createElement("img");
          ii.className = "home-recent-item-icon";
          ii.src = `/data/ddragon/${ver}/img/item/${iid}.png`;
          ii.dataset.itemId = String(iid);
          _homeNameItemIcon(ii);
          ii.loading = "lazy";
          ii.onerror = () => {
            if (!ii.dataset.cdnRetry) {
              ii.dataset.cdnRetry = "1";
              ii.src = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/item/${iid}.png`;
            } else {
              ii.style.visibility = "hidden";
            }
          };
          slot.appendChild(ii);
        } else {
          slot.classList.add("empty");
        }
        itemStrip.appendChild(slot);
      }
      const kda = document.createElement("span");
      kda.className = "home-recent-kda";
      kda.textContent = _textOf(m.kda) || "-";
      const grade = document.createElement("span");
      grade.className = `home-recent-grade-badge ${gradeRaw}`;
      grade.textContent = gradeRaw;
      card.append(stripe, img, main, itemStrip, kda, grade);

      // s218 v6: click -> History view focused on this match.
      // Saves the timestamp to sessionStorage so _historyFetchAndRender
      // can auto-select the matching session + scroll the match row
      // into view + highlight it briefly. Was previously gated on
      // m.match_id (rewind_history.db ids) which the local match_history
      // capture doesn't populate - the click handler never fired.
      // S144-U-311: a wired card is a keyboard control too (role=button,
      // tabindex=0, Enter / Space run the same open as the click) - the
      // _wireMatchRowToHistoricalPgr precedent. A card with no timestamp
      // stays inert. Guard: tests/snapshot_panels/test_home_recent_card_keyboard.py.
      // S144-U-316: home.css gives only [role="button"] cards the pointer
      // cursor and hover lift, so no inline cursor here.
      // S144-U-463: only an honest-text timestamp arms the card, and the
      // trimmed text is the stored key (the History row's data-match-ts).
      if (ts) {
        card.setAttribute("role", "button");
        card.setAttribute("tabindex", "0");
        card.dataset.matchTs = ts;  // S144-U-734 focus key
        const open = () => {
          try { sessionStorage.setItem("rc-history-focus-ts", ts); } catch (_) {}
          if (typeof _viewSaveManual === "function") _viewSaveManual("history");
          try { location.hash = "#history"; } catch (_) {}
          if (typeof _viewResolveAndApply === "function") _viewResolveAndApply();
          else if (typeof applyView === "function") applyView("history");
        };
        card.addEventListener("click", open);
        card.addEventListener("keydown", (e) => {
          if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); }
        });
      }
      ul.appendChild(card);
    }
    _homeRecentFocusRestore(ul, focusSnap);
    ul.__rcRecentSig = sig;
    ul.__rcRecentShown = shown;
    ul.__rcRecentVer = _homeVer();
    ul.__rcRecentFirst = ul.firstChild;
  }
  function _homeRenderWeek(rows) {
    // V2 redesign 2026-04-29: replace bullet list with horizontal bar
    // chart. Each row's name cell carries a CSS gradient bar whose
    // width = (games / max_games), giving instant "what did I play
    // most" comparison across the top champs.
    const host = document.getElementById("home-week-list");
    if (!host) return;
    // Round 2: top 3 (operator ruling, matches RECENT 3) - backend
    // already [:3]s; clamp guards stale/mock payloads, and maxGames
    // scales the bars over the shown set only.
    const shown = Array.isArray(rows) ? rows.slice(0, 3) : [];
    // S144-U-990: the Home tick re-paints from the same rows every 20 s.
    // The chart is rebuilt only when the shown rows change; a reading
    // position inside it survives a still tick. Any other writer of the
    // list (the did-not-load line) replaces its first child, which re-arms
    // the rebuild. A sig that cannot be taken rebuilds.
    // Guard: tests/snapshot_panels/test_home_week_write_once_s144u990.py.
    let sig = null;
    try { sig = JSON.stringify(shown); } catch (_) { sig = null; }
    if (sig !== null && host.firstChild && host.__rcWeekSig === sig
        && host.__rcWeekFirst === host.firstChild) return;
    host.__rcWeekSig = null;
    host.innerHTML = "";
    if (!shown.length) {
      host.innerHTML = '<div class="home-empty">no games this week</div>';
      host.__rcWeekSig = sig;
      host.__rcWeekFirst = host.firstChild;
      return;
    }
    const maxGames = Math.max(1, ...shown.map(r => r.games || 0));
    for (const r of shown) {
      const row = document.createElement("div");
      row.className = "home-week-bar-row";
      const gradeRaw = _gradeKey(r.best_grade);
      // s218: hue tint by best grade - subtle spectrum from green (S/A)
      // through neutral (B/C) to red (D/F). Applied via class so the
      // tint colors live in CSS variables.
      row.classList.add(`grade-tint-${gradeRaw}`);
      const pct = Math.round(((r.games || 0) / maxGames) * 100);

      const name = document.createElement("span");
      name.className = "home-week-bar-name";
      name.style.setProperty("--bar-pct", pct + "%");
      name.textContent = _textOf(r.champion) || "?";

      const games = document.createElement("span");
      games.className = "home-week-bar-games";
      const gn = r.games || 0;
      games.textContent = `${gn} game${gn === 1 ? "" : "s"}`;

      // s218: KDA cell now shows "1.8  22/10/18" - average + raw totals
      // pulled from per-champion aggregation. Falls back to avg only if
      // the backend hasn't supplied breakdown fields (pre-s218).
      const kda = document.createElement("span");
      kda.className = "home-week-bar-kda";
      const avgStr = (r.avg_kda != null) ? r.avg_kda.toFixed(1) : "-";
      if (r.kills != null && r.deaths != null && r.assists != null) {
        kda.innerHTML = `<b>${avgStr}</b> <span class="home-week-bar-kda-raw">${r.kills}/${r.deaths}/${r.assists}</span>`;
      } else {
        kda.textContent = avgStr;
      }

      // s218: CS chip - AVERAGE CS per game + CS/min average over the
      // week's games on this champion. Operator clarified average, not
      // total. Hidden when zero (Arena / Brawl don't track CS the same
      // way and many sessions surface 0).
      const cs = document.createElement("span");
      cs.className = "home-week-bar-cs";
      if (r.cs_total != null && r.cs_total > 0 && r.games > 0) {
        const csAvg = Math.round(r.cs_total / r.games);
        cs.textContent = `${csAvg} CS \u00b7 ${(r.cs_per_min || 0).toFixed(1)}/min`;
      } else {
        cs.textContent = "";
      }

      const grade = document.createElement("span");
      grade.className = `home-recent-grade-badge ${gradeRaw}`;
      grade.textContent = gradeRaw;
      // No inline sizing - the .home-week-bar-row .home-recent-grade-badge
      // selector in CSS handles the inline-row variant (28x28 / 13px).
      row.append(name, games, kda, cs, grade);
      host.appendChild(row);
    }
    host.__rcWeekSig = sig;
    host.__rcWeekFirst = host.firstChild;
  }
  // R30: recent-form momentum verdict for the idle home headline - the
  // DIRECTION read home was missing (the old fallback was a decorative
  // "Ready when you are"). PRIMARY signal = the always-recorded last-20 W/L
  // (newest-first results), graded vs the operator's own L20 baseline so it
  // reads as momentum, not the aggregate the pip strip already shows. KDA
  // trend is the fallback (recent rows sometimes lack K/A -> a degenerate
  // 0.0); the greeting is the last resort when there is nothing to judge.
  function _homeMomentumVerdict() {
    const r = (((_HOME && _HOME.last20) || {}).results) || [];
    if (r.length >= 5) {
      const w = r.slice(0, 5).filter((x) => x === "W").length;
      const wr = (_HOME.last20 || {}).win_rate;
      const base = (wr != null) ? wr : 50;
      const recentPct = w * 20;  // w of 5 -> percent
      if (w >= 4 || recentPct >= base + 20)
        return { text: `On a heater - ${w}W in your last 5`, dir: "up" };
      if (w <= 1 || recentPct <= base - 20)
        return { text: `Rough patch - ${w}W in your last 5`, dir: "down" };
      return { text: `Holding steady - ${w}W in your last 5`, dir: "flat" };
    }
    const pts = (((_HOME && _HOME.trends) || {}).kda || [])
      .map((p) => (p && p.value != null) ? p.value : null)
      .filter((v) => v != null && v > 0);
    if (pts.length >= 3) {
      const latest = pts[pts.length - 1];
      const baseK = pts.slice(0, -1).reduce((s, v) => s + v, 0)
                    / (pts.length - 1);
      const delta = latest - baseK;
      // Round 2 (operator): compact verbiage - the long "KDA down X.X
      // over 14d" form wrapped the headline in the narrowed portrait
      // column and reflowed the hero. Direction is carried by the word +
      // the +/- sign + the dir class (never hue alone).
      if (delta >= 0.3)
        return { text: `Form climbing - KDA +${delta.toFixed(1)} in 14d`,
                 dir: "up" };
      if (delta <= -0.3)
        return { text: `Form cooling - KDA -${Math.abs(delta).toFixed(1)} `
                       + "in 14d", dir: "down" };
      return { text: `Form steady - ${latest.toFixed(1)} KDA in 14d`,
               dir: "flat" };
    }
    return { text: "Ready when you are", dir: "flat" };
  }
  function _homeRenderToday(t, streaks) {
    // V1 redesign 2026-04-29: populate the hero banner instead of the
    // previous TODAY card grid. The headline is a one-line read of today's
    // volume + perf direction; chips below carry the detailed numbers.
    // V3 (2026-04-30, suggestion #7): when streaks exist, surface them
    // in the sub-text instead of the bland "no games yet today".
    // HOME_QA FE1: the greeting line (#home-hero-time) was removed - it read
    // as filler above the useful sub-line; the sub-line (games today +
    // streak) is the identity read now.
    // S144-U-994: the sub-line and headline words and the headline's
    // direction class are written only when they change (_putText); a
    // same-value write threw the text node away every 20 s Home tick.
    const set = (id, val) => { const el = document.getElementById(id); if (el) _putText(el, val); };
    const games = (t && t.games) || 0;
    const avg = t && t.avg_kda;

    // Streak-aware sub-text: prefer the most useful active streak when
    // available, otherwise fall back to today's game count line.
    const streakParts = [];
    if (streaks) {
      const pd = streaks.play_days || 0;
      const gg = streaks.good_grades || 0;
      if (pd >= 2) streakParts.push(`${pd}-day play streak`);
      if (gg >= 2) streakParts.push(`${gg} S/A in a row`);
    }
    let sub;
    if (games > 0) {
      sub = `${games} game${games===1?"":"s"} today`;
      if (streakParts.length) sub += " \u00b7 " + streakParts.join(" \u00b7 ");
    } else if (streakParts.length) {
      sub = streakParts.join(" \u00b7 ");
    } else {
      sub = "no games yet today";
    }
    set("home-hero-sub", sub);

    // Headline: idle momentum verdict vs today's summary. HOME_QA FE3/H6:
    // the today-summary headline only shows at >= 3 games today - a 1-2 game
    // day is too small a sample to headline (it just read "1 game - 3.7 avg
    // KDA" off a single game). The idle (0-games) recent-form momentum
    // verdict (R30) is a distinct DIRECTION read and stays; a 1-2 game day
    // hides the headline entirely so the hero leads with the identity + pick.
    // Task 6 (spec 7.1 absorb): the headline is now folded into the
    // player-snapshot card's tag row, so this element is permanently hidden
    // via its index.html `hidden` attribute - the two `hidden = false`
    // branches below were removed (visual-only hide,
    // feedback_field_remove_visual_only); textContent/classList population
    // keeps running unchanged for any other consumer (e.g. the R30 tests
    // still read .textContent / .get_attribute("class")).
    const headline = document.getElementById("home-hero-headline");
    if (headline) {
      let dir = "";
      if (games === 0) {
        // R30: idle landing -> a recent-form momentum verdict (the DIRECTION
        // read) instead of the decorative "Ready when you are" greeting.
        const verdict = _homeMomentumVerdict();
        _putText(headline, verdict.text);
        dir = verdict.dir;
      } else if (games >= 3) {
        const avgStr = avg != null ? avg.toFixed(2) : "-";
        _putText(headline, `${games} game${games===1?"":"s"} \u00b7 ${avgStr} avg KDA`);
        // s218 v7: always .flat. The prior absolute-threshold classifier
        // (>=2.5 up / <1.5 down) had no comparison baseline - a single
        // 1.27-KDA day rendered as "down/red" even though there was
        // nothing to compare against. Real up/down should wait until
        // a yesterday/avg-of-last-N baseline is wired.
        dir = "flat";
      } else {
        // 1-2 games today: too small to headline - hide it.
        _putText(headline, "");
      }
      // Exactly one direction class (none on a 1-2 game day); toggle with a
      // force argument is a no-op when the class is already right.
      for (const c of ["up", "down", "flat"]) headline.classList.toggle(c, c === dir);
    }

    // Chips. R30: home-hero-kda is NO LONGER set from today's KDA here - it
    // is painted from the 14-day KDA trend latest by _homeRenderTrends (which
    // runs after this), so the chips share ONE timeframe instead of the old
    // mixed read (today "0/0/0" next to a 14d CS/GOLD).
    // (HOME round-2 M9: the legacy home-hero-avg/grades/modes and
    // home-today-* set() calls were dead - those ids left the DOM in the
    // V3 redesign - so they and their gradeStr/modeStr feeds are removed.)
  }
  // UI scale v2.1 page #6 audit ritual step 5 state-coverage mock fixture
  // (2026-05-23). When body.dataset.uiMock === "1" the fetch short-
  // circuits to /data/ui_mock/home.json instead of /api/home/summary.
  let _homeMockPromise = null;
  function _homeMockLoad() {
    if (_homeMockPromise) return _homeMockPromise;
    // S144-U-212: a failed fixture load is not cached, so the next poll or
    // visit fetches again (a cached null read as a failure for good).
    const p = fetch("/data/ui_mock/home.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .catch(() => null)
      .then((j) => {
        if (!j && _homeMockPromise === p) _homeMockPromise = null;
        return j;
      });
    _homeMockPromise = p;
    return p;
  }
  function _homeIsMock() {
    return document.body && document.body.dataset.uiMock === "1";
  }
  // RC 2.0 E9: paint the rank-identity badge in the home hero greeting.
  // `rank` is the home payload's rank dict (core/lcu_ranked shape):
  //   {ranked, tier, division, lp, win_rate_pct, display, ...}
  // Graceful: a null payload or ranked=false shows "Unranked" - we never
  // fabricate a rank. data-tier drives the CSS accent colour.
  function _homeRenderRank(rank) {
    const box = document.getElementById("home-hero-rank");
    if (!box) return;
    const tierEl = document.getElementById("home-hero-rank-tier");
    const wrEl = document.getElementById("home-hero-rank-wr");
    // Task 6 (spec 7.1 absorb): the rank badge is now shown in the
    // player-snapshot card header - this box stays hidden (its `hidden`
    // attribute is authored in index.html and no longer un-set here); the
    // textContent/dataset population below keeps running unchanged
    // (visual-only hide, feedback_field_remove_visual_only).
    // S144-U-994: data-tier and both spans are written only when they
    // change; a same-value write is still a mutation every 20 s Home tick.
    const ranked = !!(rank && rank.ranked);
    const tier = ranked ? String(rank.tier || "").toLowerCase() : "";
    if (box.dataset.tier !== tier) box.dataset.tier = tier;
    if (tierEl) _putText(tierEl, (rank && rank.display) || "Unranked");
    if (wrEl) {
      _putText(wrEl,
        (ranked && rank.win_rate_pct != null) ? `${rank.win_rate_pct}% WR` : "");
    }
  }
  // LIFT 3: paint the last-20 W/L pip strip + recent-form WR below the
  // rank badge in the home hero. `last20` is the home payload's last20
  // dict ({results:["W"/"L",...], wins, losses, win_rate}). Hidden when
  // there is no decided history. Idempotent full innerHTML rebuild.
  // Operator ruling (mode-tabs round 2): when the strip is empty because
  // the ACTIVE MODE TAB filtered it away (e.g. ARAM - rewind carries no
  // Mayhem rows), RESERVE its vertical slot (.is-reserved, visibility
  // hidden) so the hero height does not jump between tabs. Only a
  // no-data-at-all ALL-tab empty collapses the row entirely.
  function _homeRenderWlStrip(last20) {
    const box = document.getElementById("home-hero-rank-wl");
    if (!box) return;
    // S144-U-992: the Home tick re-paints from the same payload every 20 s.
    // The strip's class, hidden state and nodes are written only when they
    // differ from what is drawn, so a reading position on the form line
    // survives a still tick. Nodes put there by anything else (the first
    // child is not the one drawn) are painted over on the next call.
    // Guard: tests/snapshot_panels/test_home_wl_strip_write_once_s144u992.py.
    const paint = (html, reserved, hidden) => {
      if (box.classList.contains("is-reserved") !== reserved) {
        box.classList.toggle("is-reserved", reserved);
      }
      if (box.__rcWlHtml !== html || box.__rcWlFirst !== box.firstChild) {
        box.__rcWlHtml = null;
        box.innerHTML = html;
        box.__rcWlHtml = html;
        box.__rcWlFirst = box.firstChild;
      }
      if (box.hidden !== hidden) box.hidden = hidden;
    };
    const results = (last20 && Array.isArray(last20.results))
      ? last20.results : [];
    if (!results.length) {
      const filtered = !!(_HOME.modeTab && _HOME.modeTab !== "ALL");
      paint("", filtered, !filtered);
      return;
    }
    const pips = results.slice(0, 20).map((r) => {
      const win = r === "W";
      const cls = win ? "home-wl-pip is-win" : "home-wl-pip is-loss";
      const label = win ? "W" : "L";
      return `<span class="${cls}" data-result="${label}" `
        + `title="${label}"></span>`;
    }).join("");
    const wins = (last20.wins != null) ? last20.wins : 0;
    const losses = (last20.losses != null) ? last20.losses : 0;
    const wr = (last20.win_rate != null) ? last20.win_rate : 0;
    // Operator ruling (HOME mode-tabs slice, 2026-07-04): the "L20" tag is
    // trimmed - "last 20" is inferred from the 20-pip strip itself.
    const form = `${wins}-${losses} (${wr}%)`;
    paint(`<span class="home-wl-pips">${pips}</span>`
      + `<span class="home-wl-form tabular-nums">${form}</span>`, false, false);
  }
  // Task 6 (spec 7.1): Home player-snapshot adapter. Fetches the
  // rewind_history.db-pure model (Task 4, dashboard/routes_player_snapshot.py)
  // per active mode tab and merges the LCU-live rank fields from the
  // home-summary payload already in hand (the route deliberately leaves
  // header.rank_tier/rank_lp/level/name null so it stays deterministic -
  // see routes_player_snapshot.py's own docstring). `rank` here is the
  // home payload's core.lcu_ranked shape ({ranked, tier, division, lp,
  // win_rate_pct, display}) - there is no rank_tier/rank_lp key on it
  // literally, so `display` (e.g. "Gold II") maps to header.rank_tier and
  // `lp` maps to header.rank_lp. name/level are not available anywhere in
  // the frontend payload (no summonerName/summonerLevel reaches main.js
  // from the LCU envelope) - they stay null; the card's own "-" sentinel
  // covers that with no reflow (feedback_no_reflow_on_data_absence).
  // ALL has no single mode to request - the card hides entirely there.
  // S144-U-998: each call stamps a generation and only the newest call's
  // reply (or failure) paints. A tab pick and the 20 s poll each fire one
  // request, so an SR reply landing after an ARAM pick's reply used to
  // paint SR's model (or its "coaching paused" failure card) under the
  // ARAM tab. The ALL tab bumps the generation too, so a reply still in
  // flight never writes into the hidden card that the next mode tab shows.
  // Guard: tests/snapshot_panels/test_home_snapshot_stale_reply_s144u998.py.
  // S144-U-1001: a tab pick waits two round trips (the summary, then this
  // snapshot) before the card repaints, and the card used to keep the
  // previous mode's model all that time - SR's dial under the ARAM tab, SR's
  // card under ALL until the ALL summary landed, ARAM's old card un-hidden
  // by a pick of SR after ALL. _homeSnapshotForTab runs at the pick itself
  // (and again from _renderHomeSnapshot): it supersedes any reply in flight,
  // hides the card at once on ALL, and paints the card's own empty
  // "loading..." state (reserved height, no reflow) when the mode the card
  // shows (_HOME.snapMode) is not the picked one. A same-mode refetch (the
  // 20 s poll, a re-click of the active tab) keeps its painted card.
  // Guard: tests/snapshot_panels/test_home_snapshot_mode_switch_s144u1001.py.
  function _homeSnapshotForTab(mode, el) {
    const gen = (_HOME.snapGen = (_HOME.snapGen || 0) + 1);
    if (!el) return gen;
    if (mode === "ALL") {
      el.hidden = true;
      return gen;
    }
    el.hidden = false;
    if (_HOME.snapMode !== mode) {
      _HOME.snapMode = null;
      renderPlayerSnapshot(el, {
        empty: true, dial: { label: "loading..." },
        confidence: "insufficient", sample_n: 0,
      });
    }
    return gen;
  }
  function _renderHomeSnapshot(mode, rank) {
    const el = document.getElementById("home-snapshot-card");
    if (!el) return;
    const gen = _homeSnapshotForTab(mode, el);
    if (mode === "ALL") return;
    const apiMode = mode.toLowerCase();
    fetch("/api/player-snapshot?mode=" + encodeURIComponent(apiMode)
          + "&hours=24", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((model) => {
        if (gen !== _HOME.snapGen) return;
        if (!model) {
          model = { empty: true, dial: { label: "coaching paused - retrying" },
                    confidence: "insufficient", sample_n: 0 };
        }
        if (model.header && rank && rank.ranked) {
          model.header.rank_tier = rank.display || model.header.rank_tier;
          model.header.rank_lp = (rank.lp != null) ? rank.lp : model.header.rank_lp;
        }
        _HOME.snapMode = mode;
        renderPlayerSnapshot(el, model);
      })
      .catch(() => {
        if (gen !== _HOME.snapGen) return;
        _HOME.snapMode = mode;
        renderPlayerSnapshot(el, {
          empty: true, dial: { label: "coaching paused - retrying" },
          confidence: "insufficient", sample_n: 0,
        });
      });
  }
  // S144-U-212: a Home summary fetch that fails (an HTTP error, a rejected
  // fetch, a body that is not JSON, a reply with no recent array) says the
  // summary did not load. An HTTP error used to return without painting and
  // a rejected fetch was swallowed, so RECENT 3 and THIS WEEK stayed on
  // "loading..." under a hero reading "no games yet today", and a reply
  // with no recent array read "no matches yet" - both false statements
  // about the match store. A tab that already painted from a good reply
  // keeps that paint (a failed 20 s poll of the same scope); otherwise the
  // previous tab's cards, pick and chips are dropped so a failed tab switch
  // never shows the old tab under the new one. The 20 s poll, a view entry
  // and a tab pick all fetch again, hence "retrying".
  // Guard: tests/snapshot_panels/test_home_summary_fetch_failure.py.
  function _homeFetchFailed() {
    if (_HOME.paintedTab === _HOME.modeTab) return;
    _HOME.paintedTab = null;
    _HOME.streaks = {};
    _HOME.trends = {};
    _HOME.last20 = {};
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    set("home-hero-sub", "summary did not load - retrying");
    const headline = document.getElementById("home-hero-headline");
    if (headline) {
      headline.classList.remove("up", "down", "flat");
      headline.textContent = "";
    }
    set("home-hero-kda", "-");
    set("home-hero-cs", "-");
    document.querySelectorAll(".home-hero-chip .home-hero-spark")
      .forEach((svg) => { svg.innerHTML = ""; });
    _homeRenderWlStrip(null);
    const paint = (id, text) => {
      const host = document.getElementById(id);
      if (!host) return;
      host.innerHTML = "";
      const div = document.createElement("div");
      div.className = "home-empty";
      div.textContent = text;
      host.appendChild(div);
    };
    paint("home-recent-list", "matches did not load - retrying");
    paint("home-week-list", "week did not load - retrying");
    const bg = document.getElementById("home-hero-bg");
    if (bg) _homeSetMotif(bg, "", "");
    _homeRenderCoach(null);
    // The snapshot card is its own fetch; re-aim it at the active tab so a
    // failed tab switch never leaves the previous tab's card (rank unknown).
    _renderHomeSnapshot(_HOME.modeTab, null);
  }
  // S144-U-1093: a tab pick asks for its summary, and until the answer lands
  // the hero, the pick and the two lists only keep the room of the tab before
  // (home.css, aria-busy), so its games never stand under the new tab. Set at
  // a pick only: the 20 s refresh and the retry of a failed tab hide nothing.
  // Guard: tests/snapshot_panels/test_home_tab_waits_for_its_summary_s144u1093.py.
  function _homeMarkWaiting(on) {
    document.querySelectorAll("#home-hero, #home-combo, #home-overlay .home-body")
      .forEach((el) => { el.ariaBusy = on ? "true" : null; });
  }
  function _homeFetchAndRender() {
    if (_HOME.fetching) return;
    _HOME.fetching = true;
    refreshTftStrip();
    const tab = _HOME.modeTab;
    // RM-508: request generation. applyView("home") / a mode-tab switch clear
    // the in-flight guard and refetch, so two requests can be outstanding; an
    // OLDER response landing last (the startup tick's live /api/home/summary
    // racing the mock fixture) used to repaint over the newer render - the
    // CI "flake" that wiped the W/L strip. Only the newest request renders.
    const gen = (_HOME.gen = (_HOME.gen || 0) + 1);
    // Mode-tab filter: a non-ALL tab appends ?mode=<tab> (backend contract:
    // bad/absent mode = unfiltered, payload echoes mode_filter). The mock
    // path ignores the filter - tabs still switch active state and the mock
    // payload just re-renders (acceptable fixture behavior).
    const promise = _homeIsMock()
      ? _homeMockLoad()
      : fetch("/api/home/summary"
              + (_HOME.modeTab !== "ALL" ? "?mode=" + _HOME.modeTab : ""),
              { cache: "no-store" }).then(releaseUnlessOk)  // RM-2174
          .then((r) => (r && r.ok ? r.json() : releaseBody(r)));
    // S144-U-212: a rejected fetch reads as null here, so only a FETCH
    // failure paints the did-not-load lines; a throw while painting is
    // swallowed below, as before, and never replaces a good paint.
    promise
      .catch(() => null)
      .then((data) => {
        if (gen !== _HOME.gen) return;  // superseded - never paint stale data
        _HOME.fetching = false;
        _homeMarkWaiting(false);
        if (!data || !Array.isArray(data.recent)) { _homeFetchFailed(); return; }
        _HOME.lastFetchAt = Date.now();
        _HOME.paintedTab = tab;
        // Cache streaks for any later reader (the hero sub-line reads them
        // via the _homeRenderToday call below).
        _HOME.streaks = data.streaks || {};
        // R30: cache trends + last20 so the idle momentum headline
        // (_homeRenderToday -> _homeMomentumVerdict) can read the recorded W/L
        // recent-form (primary) and the 14-day KDA series (fallback). Set
        // BEFORE _homeRenderToday runs below.
        _HOME.trends = data.trends || {};
        _HOME.last20 = data.last20 || {};
        _homeRenderRank(data.rank || null);
        _homeRenderWlStrip(data.last20 || null);
        _homeRenderToday(data.today || {}, data.streaks || {});
        _homeRenderRecent(data.recent || []);
        _homeRenderWeek(data.this_week || []);
        _homeUpdateHeroMotif(data);
        _homeRenderTrends(data.trends || {});
        _homeRenderCoach(data.tonight_pick);
        // S144-U-1096: ALL with no games means no mode has any (home.css).
        if (tab === "ALL" || data.recent.length) document.querySelector("#home-overlay .home-body").toggleAttribute("data-none", !data.recent.length);
        // Task 6: snapshot card; this covers the load and every tab switch.
        _renderHomeSnapshot(_HOME.modeTab, data.rank || null);
      })
      .catch(() => { if (gen === _HOME.gen) _HOME.fetching = false; });
  }
  // HOME mode tabs: apply a tab - whitelist, persist, sync every tab
  // button's active/aria-selected state, stamp the overlay dataset hook
  // (#home-overlay[data-mode-tab] - test + debugging surface), then force
  // an immediate refetch under the new filter. Clearing fetching +
  // lastFetchAt mirrors the applyView("home") guard reset above so the
  // refetch passes both the in-flight guard and the renderHomePanel
  // first-fetch gate. At startup (_homeWireStartup) this fires the first
  // fetch itself; the unconditional startup tick then no-ops on the
  // fetching flag, so there is no double-fetch at boot.
  function _homeApplyModeTab(tab) {
    tab = (tab === "SR" || tab === "ARAM" || tab === "ARENA") ? tab : "ALL";
    _HOME.modeTab = tab;
    try { localStorage.setItem("rc-home-mode-tab", tab); } catch (_) {}
    document.querySelectorAll(".home-mode-tab").forEach((btn) => {
      const on = btn.dataset.hmode === tab;
      btn.classList.toggle("active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
    });
    const overlay = document.getElementById("home-overlay");
    if (overlay) overlay.dataset.modeTab = tab;
    // S144-U-1001: reset the snapshot card at the pick, not two replies on.
    _homeSnapshotForTab(tab, document.getElementById("home-snapshot-card"));
    if (_HOME.paintedTab !== undefined) _homeMarkWaiting(_HOME.paintedTab !== tab);  // S144-U-1095: the pick is authored waiting
    _HOME.fetching = false;
    _HOME.lastFetchAt = 0;
    _homeFetchAndRender();
  }
  // V3 (suggestion #5, redesign 2026-04-30): paint sparklines INTO the
  // hero chips (inline next to each chip's value), replacing the prior
  // standalone .home-trends row. Each chip carries data-metric on its
  // wrapper so the right SVG gets the right series.
  function _homeRenderTrends(trends) {
    // HOME_QA FE4/H8: the Gold/min chip was dropped from the hero (it was the
    // least-actionable of the three), so only KDA + CS/min chips paint here.
    // The backend still ships trends.gold_per_min in the payload; it is just
    // no longer surfaced as a chip.
    const series = ["cs_per_min", "kda"];
    for (const metric of series) {
      const chip = document.querySelector(`.home-hero-chip[data-metric="${metric}"]`);
      if (!chip) continue;
      const points = trends[metric] || [];
      const svg = chip.querySelector(".home-hero-spark");
      if (!svg) continue;
      // R30: paint the chip values from their latest non-null trend point so
      // the chip row is one consistent timeframe (14-day latest day with
      // data). Previously the KDA chip alone was driven by today's KDA
      // (_homeRenderToday); on an idle day that read "0/0/0" next to a
      // populated CS - a mixed-timeframe row that looked broken.
      // S144-U-993: the Home tick re-paints from the same payload every 20 s.
      // The chip value and its sparkline are written only when they differ
      // from what is drawn, so a reading position on the value survives a
      // still tick. A series with no value reads "-" (the chip's own
      // sentinel), never the last number drawn. Sparkline nodes put there
      // by anything else (first or last child not the ones drawn) are drawn
      // over on the next call.
      // Guard: tests/snapshot_panels/test_home_trend_chips_write_once_s144u993.py.
      const latest = [...points].reverse().find(p => p && p.value != null);
      const valId = metric === "cs_per_min" ? "home-hero-cs"
                  : metric === "kda" ? "home-hero-kda" : null;
      const valEl = valId ? document.getElementById(valId) : null;
      const valText = latest != null ? latest.value.toFixed(1) : "-";
      if (valEl && valEl.textContent !== valText) valEl.textContent = valText;
      const draw = (nodes) => {
        const key = nodes.map((n) => n.join("|")).join(";");
        if (svg.__rcSparkKey === key && svg.__rcSparkFirst === svg.firstChild
            && svg.__rcSparkLast === svg.lastChild) return;
        svg.__rcSparkKey = null;
        svg.innerHTML = "";
        const NS = "http://www.w3.org/2000/svg";
        for (const [tag, ...attrs] of nodes) {
          const el = document.createElementNS(NS, tag);
          for (let i = 0; i < attrs.length; i += 2) el.setAttribute(attrs[i], attrs[i + 1]);
          svg.appendChild(el);
        }
        svg.__rcSparkKey = key;
        svg.__rcSparkFirst = svg.firstChild;
        svg.__rcSparkLast = svg.lastChild;
      };
      // Build SVG path. Skip if fewer than two values.
      const vals = points.map(p => (p && p.value != null) ? p.value : null);
      const realVals = vals.filter(v => v != null);
      if (realVals.length < 2) { draw([]); continue; }
      const minV = Math.min(...realVals);
      const maxV = Math.max(...realVals);
      const span = (maxV - minV) || 1;
      const W = 60, H = 18;
      const xs = points.map((_, i) => 2 + (i / (points.length - 1)) * (W - 4));
      const ys = vals.map(v => v == null ? null : H - ((v - minV) / span) * (H - 4) - 2);
      // Polyline path skipping nulls. S144-U-1075: a day with no game on
      // either side is a 3 px dash (a lone "M" paints nothing).
      let d = "", started = false;
      for (let i = 0; i < points.length; i++) {
        if (ys[i] == null) { started = false; continue; }
        const y = ys[i].toFixed(1), lone = ys[i - 1] == null && ys[i + 1] == null;
        d += lone ? ` M${(xs[i] - 1.5).toFixed(1)} ${y} L${(xs[i] + 1.5).toFixed(1)} ${y}`
          : (started ? " L" : " M") + xs[i].toFixed(1) + " " + y; started = true; }
      // Area path (fill under curve)
      let area = "";
      started = false;
      let areaStartX = 0;
      for (let i = 0; i < points.length; i++) {
        if (ys[i] == null) {
          if (started) area += " L" + xs[i-1].toFixed(1) + " " + H + " Z";
          started = false; continue;
        }
        if (!started) { areaStartX = xs[i]; area += " M" + xs[i].toFixed(1) + " " + H + " L" + xs[i].toFixed(1) + " " + ys[i].toFixed(1); started = true; }
        else area += " L" + xs[i].toFixed(1) + " " + ys[i].toFixed(1);
      }
      if (started) area += " L" + xs[points.length - 1].toFixed(1) + " " + H + " Z";
      // SVG nodes (createElementNS so they render): area, line, then the
      // last data point highlighted.
      const nodes = [
        ["path", "class", "spark-area", "d", area],
        ["path", "class", "spark-line", "d", d],
      ];
      const lastIdx = ys.findLastIndex ? ys.findLastIndex(v => v != null)
                                        : (function(){ for (let j = ys.length-1; j>=0; j--) if (ys[j]!=null) return j; return -1; })();
      if (lastIdx >= 0) {
        nodes.push(["circle", "class", "spark-dot",
          "cx", xs[lastIdx].toFixed(1), "cy", ys[lastIdx].toFixed(1), "r", "2"]);
      }
      draw(nodes);
    }
  }
  // V3 (suggestion #1): Tonight's Pick card. Lives inside #home-combo.
  // HOME_QA A8/C3: the Last Build half + the Weekly Digest were removed, so
  // #home-combo now holds ONLY #home-coach-pick and shows iff a pick exists.
  function _homeRenderCoach(pick) {
    const combo = document.getElementById("home-combo");
    const pickCard = document.getElementById("home-coach-pick");
    if (!combo || !pickCard) return;
    const ver = (typeof CHAMPS !== "undefined" && CHAMPS && CHAMPS.version) ? CHAMPS.version : DDRAGON_FALLBACK_VERSION;
    // Tonight's pick. S144-U-462: the builder (dashboard/builders_home.py
    // `_home_tonight_pick`) sends the champion, reason and grade as text and
    // the modes as a list of names; the card shows only for an honest
    // champion, and every other read keeps honest text only.
    const pickChamp = pick ? _textOf(pick.champion) : "";
    // S144-U-995: every word, attribute and hidden flag on the card is
    // written only when it changes (_putText); a same-value write threw the
    // text node away every 20 s Home tick (14 writes over two still ticks).
    if (pickChamp) {
      if (pickCard.hidden) pickCard.hidden = false;
      const img = document.getElementById("home-coach-pick-img");
      const champ = document.getElementById("home-coach-pick-champ");
      const reason = document.getElementById("home-coach-pick-reason");
      if (img) {
        // S144-U-987: re-assigning the same src re-ran the image load (a
        // new portrait request every 20 s tick, no-store), so src and alt
        // are written only when they change. S144-U-988: a changed src is
        // shown again after an earlier failed load hid it.
        img.__rcChamp = pickChamp;  // S144-U-989 in-place re-point
        _homeSetPortrait(img, _homePortraitSrc(pickChamp, ver));
        if (img.alt !== pickChamp) img.alt = pickChamp;
        img.onerror = () => { img.style.visibility = "hidden"; };
      }
      if (champ) {
        _putText(champ, pickChamp);
        if (champ.dataset.champion !== pickChamp) champ.dataset.champion = pickChamp;
        const champLabel = `${pickChamp}, open in History`;
        if (champ.getAttribute("aria-label") !== champLabel) champ.setAttribute("aria-label", champLabel);
        // s218 v7: clicking the champion name jumps to History filtered
        // by this champion. RM-1545: the name is a <button>, wired ONCE
        // and reading the champion off data-champion, so the 20 s Home
        // tick only rewrites its text: the old cloneNode-and-replace
        // destroyed the node on every render and threw a keyboard user's
        // focus to <body>.
        if (!champ.dataset.wired) {
          champ.dataset.wired = "1";
          champ.addEventListener("click", () => {
            const name = champ.dataset.champion || "";
            if (!name) return;
            try { sessionStorage.setItem("rc-history-focus-champion", name); } catch (_) {}
            if (typeof _viewSaveManual === "function") _viewSaveManual("history");
            try { location.hash = "#history"; } catch (_) {}
            if (typeof _viewResolveAndApply === "function") _viewResolveAndApply();
            else if (typeof applyView === "function") applyView("history");
          });
        }
      }
      if (reason) {
        // A grade is kept whole ("S+" stays "S+") when its first letter is
        // a grade; a string mode list no longer throws out of the render.
        const modeStr = (Array.isArray(pick.modes) ? pick.modes : [])
          .map(_textOf).filter(Boolean).join("/");
        const gradeT = _gradeKey(pick.grade) !== "-" ? _textOf(pick.grade) : "";
        _putText(reason, [
          _textOf(pick.reason), modeStr, gradeT ? `best ${gradeT}` : "",
        ].filter(Boolean).join(" \u00B7 ") || "-");
      }
      // item 281: Good/Bad/Ugly tips wired from the this_week aggregate
      // (_home_pick_tips). The backend returns "" for a tip it suppressed
      // (small-sample Good/Bad over 1-2 games).
      // Operator ruling (round 2, supersedes the R30 row-hide): all three
      // rows ALWAYS occupy their slots - a suppressed tip renders the dim
      // "-" no-data sentinel instead of hiding, so the card height never
      // shifts with the sample size (same no-reflow principle as the
      // reserved L20 strip).
      const setTip = (id, val) => {
        const el = document.getElementById(id);
        if (!el) return;
        // S144-U-462: a tip is honest text or the "-" sentinel.
        const tip = _textOf(val);
        const has = !!tip && tip !== "-";
        const row = el.closest(".home-pick-tip-row");
        if (row && row.hidden) row.hidden = false;
        _putText(el, has ? tip : "-");
        el.classList.toggle("is-empty", !has);
      };
      setTip("home-pick-good", pick.tips && pick.tips.good);
      setTip("home-pick-bad", pick.tips && pick.tips.bad);
      setTip("home-pick-ugly", pick.tips && pick.tips.ugly);
    } else if (!pickCard.hidden) {
      pickCard.hidden = true;
    }
    // HOME_QA A8: #home-combo now wraps ONLY the pick card, so it shows iff
    // the pick is present (the old trends-visibility inference referenced a
    // #home-trends.hidden property that was never set).
    if (combo.hidden !== pickCard.hidden) combo.hidden = pickCard.hidden;
  }
  // Champion motif on the hero bg. Picks the most-played champion from
  // this_week (or the most-recent match as a fallback) and sets the
  // local DDragon icon as the hero background. Local-only - no CDN
  // round-trip. S144-U-997: a payload with no champion (a mode tab with
  // no games) clears the motif; it used to return early and keep the
  // previous payload's champion beside a RECENT list reading "no matches
  // yet". Written only when its file changes (_homeSetMotif).
  function _homeUpdateHeroMotif(data) {
    const bg = document.getElementById("home-hero-bg");
    if (!bg) return;
    let champ = null;
    const wk = (data && data.this_week) || [];
    if (wk.length && wk[0]) champ = _textOf(wk[0].champion);
    if (!champ) {
      const r = (data && data.recent) || [];
      if (r.length && r[0]) champ = _textOf(r[0].champion);
    }
    if (!champ) { _homeSetMotif(bg, "", ""); return; }
    _homeSetMotif(bg, champ, _homePortraitSrc(champ, _homeVer()));
  }
  function renderHomePanel(lcu) {
    const overlay = document.getElementById("home-overlay");
    if (!overlay) return;
    // s162 (2026-05-10): hard-gate on view. Pre-fix the home-overlay
    // un-hid based on phase regardless of active view, which caused it
    // to leak into Lobby / Dev / etc when handleLcuEnvelope started
    // actually firing renderHomePanel after the champ_select.js
    // ReferenceError fix. Home-overlay is the home-view surface - only
    // show when the home view is active.
    const onHomeView = document.body.dataset.view === "home";
    if (!onHomeView) {
      overlay.classList.add("hidden");
      _homeSyncAriaHidden(overlay);
      return;
    }
    if (!_homeShouldShow(lcu)) {
      overlay.classList.add("hidden");
      _homeSyncAriaHidden(overlay);
      return;
    }
    overlay.classList.remove("hidden");
    _homeSyncAriaHidden(overlay);
    if (!_HOME.lastFetchAt) _homeFetchAndRender();
  }
  // S144-U-312: aria-hidden on #home-overlay follows what the CSS really
  // shows, not _homeShouldShow. home.css forces the panel visible on the
  // Home view (body[data-view="home"] .home-overlay, display flex
  // !important) whatever the `hidden` class says, and header.css hides it
  // on every other view, so the old phase-driven value left the whole
  // visible Home (launcher tiles, mode tabs, RECENT cards) an aria-hidden
  // subtree holding focusable controls. Called wherever an input changes:
  // renderHomePanel (the class) and applyView (body[data-view]). Guard:
  // tests/snapshot_panels/test_home_overlay_aria_hidden.py.
  function _homeSyncAriaHidden(overlay) {
    const el = overlay || document.getElementById("home-overlay");
    if (!el) return;
    const shown = getComputedStyle(el).display !== "none";
    el.setAttribute("aria-hidden", shown ? "false" : "true");
  }
  // RM-1312: the control that opened the Home Find Match picker.
  let _HFM_OPENER = null;
  // s218 v5: Home-unique Find Match picker show/hide. Lazily creates
  // a backdrop dimmer on first show; both close on outside-click +
  // Escape. Wired once on first call.
  function _homeFindMatchPickerShow() {
    const picker = document.getElementById("home-find-match-picker");
    if (!picker) return;
    let backdrop = document.getElementById("home-find-match-backdrop");
    if (!backdrop) {
      backdrop = document.createElement("div");
      backdrop.id = "home-find-match-backdrop";
      backdrop.className = "home-find-match-backdrop";
      backdrop.addEventListener("click", _homeFindMatchPickerHide);
      document.body.appendChild(backdrop);
      // Escape closes the picker. Registered once, with the backdrop.
      // RM-1067: consumed, so the general Escape chain does not also
      // exit zen on the same press. RM-1070: the shared dispatcher gives
      // the press to the topmost open layer, so the picker closes before a
      // task modal open underneath it.
      registerEscapeLayer({
        name: "find-match-picker",
        el: () => picker,
        isOpen: () => !picker.classList.contains("hidden"),
        close: () => _homeFindMatchPickerHide(true),
        dismiss: () => _homeFindMatchPickerHide(false),
      });
      // RM-1312: keyboard focus leaving the picker (Tab past the last
      // item, Shift+Tab off the first) closes it, so the popover and its
      // scrim never hang over the page while the keyboard user works
      // behind them. Moving between items keeps it open. A focusout with
      // no related target (window blur, a click on the scrim) is left to
      // the click / Escape closers. No refocus: focus stays where Tab put
      // it. Guard: tests/snapshot_panels/test_home_find_match_picker_focus.py.
      picker.addEventListener("focusout", (e) => {
        const next = e.relatedTarget;
        if (!next || picker.contains(next)) return;
        if (!picker.classList.contains("hidden")) _homeFindMatchPickerHide(false);
      });
      _holdFocusOnMenuChrome(picker);
    }
    const wasOpen = !picker.classList.contains("hidden");
    backdrop.classList.remove("hidden");
    picker.classList.remove("hidden");
    picker.setAttribute("aria-hidden", "false");
    // RM-1312: opening moves focus to the first queue item (role="menu")
    // so the next Tab walks the picker, not the controls behind the scrim.
    // The opener is remembered so Escape can hand focus back to it.
    if (!wasOpen) {
      const ae = document.activeElement;
      _HFM_OPENER = (ae && ae !== document.body && !picker.contains(ae)) ? ae : null;
      const first = picker.querySelector(".lq-mode-item");
      if (first) first.focus();
    }
  }
  // refocus (Escape): focus that was inside the picker goes back to the
  // control that opened it, since hiding the picker would otherwise leave
  // it on a display:none item or drop it to <body>. The scrim, focusout and
  // item-pick closers pass no refocus.
  function _homeFindMatchPickerHide(refocus) {
    const picker = document.getElementById("home-find-match-picker");
    const backdrop = document.getElementById("home-find-match-backdrop");
    const hadFocus = !!picker && picker.contains(document.activeElement);
    if (picker) {
      picker.classList.add("hidden");
      picker.setAttribute("aria-hidden", "true");
    }
    if (backdrop) backdrop.classList.add("hidden");
    const opener = _HFM_OPENER;
    _HFM_OPENER = null;
    if (refocus === true && hadFocus && opener && opener.isConnected) opener.focus();
  }
  // V3 (2026-04-29): unconditional startup wiring + fetch tick. Click
  // handlers and the data poll now run regardless of whether
  // renderHomePanel ever fires (the previous design left them dormant
  // when LCU was offline). Runs once via DOMContentLoaded.
  function _homeWireStartup() {
    const overlay = document.getElementById("home-overlay");
    if (!overlay || overlay._wiredV3) return;
    overlay._wiredV3 = true;
    // Action tiles -> save as manual override + navigate (same flow the
     // dropdown menu uses). Without _viewSaveManual the next LCU poll's
     // _viewResolveAndApply auto-derives back to "home" within 2s.
    overlay.querySelectorAll(".home-action-tile[data-target]").forEach((tile) => {
      tile.addEventListener("click", (e) => {
        const t = tile.dataset.target;
        if (!t) return;
        const isFindMatch = tile.dataset.flow === "find-match-launch";
        // s218 v5: Find Match opens its own Home-unique picker instead
        // of routing - operator picks a queue first, then we fire the
        // LCU change_queue_type cmd and only THEN route to lobby. The
        // lobby view's #lv-mode-menu is left alone; the Home picker is
        // a standalone copy mirrored from the same queue list.
        if (isFindMatch) {
          e.stopPropagation();
          _homeFindMatchPickerShow();
          return;
        }
        if (typeof _viewSaveManual === "function") _viewSaveManual(t);
        try { location.hash = "#" + t; } catch (_) {}
        if (typeof _viewResolveAndApply === "function") _viewResolveAndApply();
        else if (typeof applyView === "function") applyView(t);
      });
    });
    // R30: the hero Find Match CTA opens the same Home queue picker the
    // (hidden) action-row Find Match tile used - home's "immediate next
    // action". Wired once via the _wiredV3 guard above.
    const heroCta = document.getElementById("home-hero-cta");
    if (heroCta) {
      heroCta.addEventListener("click", (e) => {
        e.stopPropagation();
        _homeFindMatchPickerShow();
      });
    }
    // s218 v5: wire the Home-unique Find Match picker (item clicks +
    // backdrop close + Escape close). Backdrop is created lazily on
    // first show so the DOM stays clean when the picker isn't used.
    const pickerEl = document.getElementById("home-find-match-picker");
    if (pickerEl) {
      pickerEl.querySelectorAll(".lq-mode-item[data-hfm-qid]").forEach((item) => {
        item.addEventListener("click", (e) => {
          e.stopPropagation();
          const qid = parseInt(item.dataset.hfmQid, 10) || 0;
          const special = item.dataset.hfmSpecial || "";
          // s234 (#89): poll the LCU result + surface failures via the
          // lobby-view error channel (we route there next). Previously the
          // result was swallowed (`() => {}` / fire-and-forget), so Practice
          // Tool / ARAM Mayhem / Arena failed silently - the operator had no
          // signal to capture. _lvQueueChangeError is module-scope.
          if (special === "practice") {
            try {
              lcuCmd({ cmd: "lobby.create_practice_tool" }).then((res) => {
                if (typeof lcuPollResult === "function") {
                  lcuPollResult(res && res.id, (r) => {
                    if (r && r.ok === false)
                      _lvQueueChangeError("Practice Tool: " + (r.err || "failed"));
                  });
                }
              });
            } catch (_) {}
          } else if (qid > 0) {
            try {
              lcuCmd({ cmd: "change_queue_type", queue_id: qid }).then((res) => {
                if (typeof lcuPollResult === "function") {
                  lcuPollResult(res && res.id, (r) => {
                    if (r && r.ok === false) _lvQueueChangeError(r.err);
                  });
                }
              });
            } catch (_) {}
          }
          const hadFocus = pickerEl.contains(document.activeElement);
          _homeFindMatchPickerHide();
          // Route to Pre-Game Lobby after the LCU command is dispatched.
          if (typeof _viewSaveManual === "function") _viewSaveManual("lobby");
          try { location.hash = "#lobby"; } catch (_) {}
          if (typeof _viewResolveAndApply === "function") _viewResolveAndApply();
          else if (typeof applyView === "function") applyView("lobby");
          // RM-1313: hiding the picker leaves focus on a display:none
          // item, so it dropped to <body> on the Lobby view. Focus that was
          // in the picker moves to the Lobby "Change Lobby Mode" trigger
          // (the RM-1252 item-pick rule), only once the route applied and
          // the trigger is rendered. A pointer pick does not match
          // :focus-visible there, so no ring is painted for a mouse user.
          // Guard: tests/snapshot_panels/test_home_find_match_pick_focus.py.
          if (hadFocus && document.body.dataset.view === "lobby") {
            const trig = document.getElementById("lv-mode-trigger");
            if (trig && trig.getClientRects().length > 0) trig.focus();
          }
        });
      });
    }
    // HOME mode tabs (SR/ARAM/ARENA filter): clicks apply + persist; the
    // startup apply below restores a persisted non-ALL tab and fires the
    // first fetch itself, so the unconditional tick below no-ops on the
    // in-flight fetching guard (no double-fetch at boot).
    overlay.querySelectorAll(".home-mode-tab").forEach((btn) => {
      btn.addEventListener("click",
        () => _homeApplyModeTab(btn.dataset.hmode));
    });
    _homeApplyModeTab(_HOME.modeTab);
    // HOME_QA C1: the advisory mirror (_homeMirrorAlerts) + its Tonight's
    // Pick Section 3 were removed - the footer health-dot + advisory badge
    // already carry that signal. Only the home summary fetch + tick remain.
    // Initial fetch + recurring tick.
    _homeFetchAndRender();
    setInterval(_homeFetchAndRender, _HOME.intervalMs);
    // Personal context (item 124): top-3 recurring death patterns from
    // rewind_history.db, mounted inside the Right Now panel body.
    // 60s polling with mtime-keyed backend cache.
    startPersonalContextPolling();
  }
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", _homeWireStartup);
  } else {
    _homeWireStartup();
  }

  // -- Lobby view (2026-04-26 v2) ----------------------------------
  // Full-grid lobby surface (QUEUE / PARTY / TIPS / RECENT IN QUEUE)
  // that replaces the post-match-duped 5-panel layout. Reuses the
  // same lcu.lobby data feed as the inline #lobby-overlay; this view
  // is the richer presentation when the user explicitly navigates
  // here OR auto-mode resolves to lobby.
  const _LV = {
    wired: false,
    activeSlot: null,    // "primary" | "secondary" | null - which lane-pref slot the popup is anchored to
    prefPrimary:   "UNSELECTED",
    prefSecondary: "UNSELECTED",
    needsPick:     false,    // true when primary just changed FROM fill -> role; secondary needs re-pick
    laneConflict:  false,    // RM-1759: self primary == a party member's primary (_renderPartyMembers)
    partyOpen:     true,     // operator default per s162 spec
    partyToggleInflight: false,  // s209: gate refresh from clobbering optimistic click
    lastLcuPartyType: null,      // s209: track external LCU changes vs operator clicks
    autoAccept:    false,    // s162 v2: Auto Accept default off
    mainsTab:      null,     // s162 v4: "you" | "party" | null (auto from party_size)
    mainsFirstAt:  0,        // S144-U-1107: first render that found no champion index (clock ms)
    duo:           null,     // RM-881 (b): lobby duo-synergy controller (_lvDuoCtl)
    findHoldUntil: 0,        // RM-1139: Find Match double-fire hold (clock ms)
    findHoldSeq:   0,        // RM-1139: only the click that set the hold clears it
  };
  const _LV_FIND_HOLD_MS = 1500;
  function _lvFindHeld() {
    return Date.now() < _LV.findHoldUntil;
  }
  function _lvSetFindHold(seq, on) {
    if (seq !== _LV.findHoldSeq) return;
    _LV.findHoldUntil = on ? Date.now() + _LV_FIND_HOLD_MS : 0;
    const cur = document.getElementById("lv-find-match");
    if (!cur) return;
    if (on) cur.setAttribute("aria-disabled", "true");
    else cur.removeAttribute("aria-disabled");
  }
  // s162 v15: action-button glyph constants. Crown swapped to the
  // actual League captain-icon (CommunityDragon mirror, downloaded
  // to /icons/lobby/captain-icon-crown.png) so the Party panel
  // matches the in-client lobby treatment exactly. Copy swapped to
  // Phosphor `copy-simple` SVG - thin stroke matches the action
  // button border-soft treatment, currentColor inherits hover.
  const _LV_ICON_CROWN = '<img class="lv-crown-img" src="/icons/lobby/captain-icon-crown.png" alt="" />';
  const _LV_ICON_COPY = (
    '<svg class="lv-copy-svg" viewBox="0 0 256 256" aria-hidden="true">' +
      '<path d="M216 32H88a8 8 0 0 0-8 8v40H40a8 8 0 0 0-8 8v128a8 8 0 0 0 8 8h128a8 8 0 0 0 8-8v-40h40a8 8 0 0 0 8-8V40a8 8 0 0 0-8-8ZM160 208H48V96h112Zm48-48h-32V88a8 8 0 0 0-8-8H96V48h112Z"/>' +
    '</svg>'
  );
  // S144-U-955: a Lobby copy button reads "copied" only once the clipboard
  // took the text. writeText returns a promise; the three copy handlers
  // (YOUR MAINS, PARTY MAINS, the PARTY row username) marked is-copied on
  // the next line, so a refused write (page not focused, permission denied,
  // no clipboard API) still read as copied and its rejection went
  // unhandled. A refused write now marks is-copy-failed for the same time.
  // Guard: tests/snapshot_panels/test_lobby_copy_buttons_tell_the_truth_s144u955.py.
  const _LV_COPY_MARK_MS = 1200;
  // S144-U-956: the outcome was colour only, so a screen reader heard
  // nothing after the click. The one polite status line in the Lobby view
  // (#lv-copy-say, outside the lists the repaint rebuilds) says it in the
  // button's own words: "Copy summary of X" -> "Copied summary of X." or
  // "Not copied: summary of X. Try again." The line is emptied first and
  // written on the next task, so the same outcome twice is two changes
  // (the S144-U-766 coach-chip pattern). Guard:
  // tests/snapshot_panels/test_lobby_copy_outcome_is_said_s144u956.py.
  let _lvCopySaySeq = 0;
  const _lvCopySay = (btn, ok) => {
    const say = document.getElementById("lv-copy-say");
    if (!say) return;
    const name = String(btn.getAttribute("aria-label") || "").trim();
    const subject = name.replace(/^copy\s*/i, "");
    const msg = ok
      ? (subject ? `Copied ${subject}.` : "Copied.")
      : (subject ? `Not copied: ${subject}. Try again.` : "Not copied. Try again.");
    const seq = ++_lvCopySaySeq;
    say.textContent = "";
    setTimeout(() => {
      if (seq === _lvCopySaySeq) say.textContent = msg;
    }, 50);
  };
  const _lvCopyText = (btn, text) => {
    const mark = (cls) => {
      clearTimeout(btn._lvCopyTimer);
      btn.classList.remove("is-copied", "is-copy-failed");
      btn.classList.add(cls);
      btn._lvCopyTimer = setTimeout(() => btn.classList.remove(cls), _LV_COPY_MARK_MS);
      _lvCopySay(btn, cls === "is-copied");
    };
    let write;
    try {
      write = Promise.resolve(navigator.clipboard.writeText(String(text)));
    } catch (err) {
      write = Promise.reject(err);
    }
    write.then(() => mark("is-copied"), () => mark("is-copy-failed"));
  };
  // S144-U-955: a MAINS copy button's accessible name says whose line it
  // copies ("Copy summary of Vayne" on YOUR MAINS, "Copy summary of Brawler
  // on Lee Sin" on PARTY MAINS); every row used to be a bare "Copy". The
  // same rule S144-U-352 gave the PARTY row actions.
  const _lvCopyName = (player, champ) => {
    const who = String(player || "").trim();
    const what = String(champ || "").trim();
    const subject = [who && who !== "-" ? who : "", what].filter(Boolean).join(" on ");
    return subject ? `Copy summary of ${subject}` : "Copy summary";
  };
  // S144-U-194: a MAINS RECENT KDA ("24/14/20") may break after a slash.
  // UAX 14 keeps a number/slash/number run unbreakable, so at a 320 px
  // window an 8-character monospace KDA (72.5 px) ran 11 px past its
  // 61 px RECENT cell (more than half of the rewind DB's KDAs are 7 or 8
  // characters). A <wbr> after each slash only breaks where the KDA does
  // not fit; from 360 px up it stays one line. Guard:
  // tests/snapshot_panels/test_lobby_mains_recent_cell.py.
  function _lvKdaHtml(kda) {
    return escapeHtml(kda || "-").replace(/\//g, "/<wbr>");
  }
  // S144-U-814: the RECENT result word. A row with no last match (every
  // served PARTY MAINS card - dashboard/_party_mains.py sends none - and a
  // YOUR MAINS champion with no stored game, last_match {}) reads "-"
  // under .is-empty, which header.css paints --text-dim like the "-" KDA
  // beside it. Before, the class was "lv-mc-result-" with an empty suffix,
  // no rule matched, and the "-" was the brightest text in its row.
  function _lvResultHtml(result) {
    const word = String(result || "").trim();
    if (!word) return '<span class="lv-mc-result is-empty">-</span>';
    return '<span class="lv-mc-result lv-mc-result-' +
      escapeHtml(word.toLowerCase()) + '">' + escapeHtml(word) + '</span>';
  }
  // s162 v2: full uppercase per operator spec ("TOP | JUNGLE | MIDDLE
  // | BOTTOM | SUPPORT | FILL"). UTILITY is the LCU's enum value for
  // the support role; "SUPPORT" is the operator-facing label.
  const LANE_LABELS = {
    TOP: "TOP", JUNGLE: "JUNGLE", MIDDLE: "MIDDLE",
    BOTTOM: "BOTTOM", UTILITY: "SUPPORT", FILL: "FILL",
    UNSELECTED: "-",
  };
  const LANE_ICONS = {
    TOP: "/icons/positions/top.png",
    JUNGLE: "/icons/positions/jungle.png",
    MIDDLE: "/icons/positions/middle.png",
    BOTTOM: "/icons/positions/bottom.png",
    UTILITY: "/icons/positions/utility.png",
    FILL: "/icons/positions/fill.png",
  };
  // SR map queue ids - controls strip is SR-only. ARAM (450/920/2400),
  // Arena (1750 live / 1700/1710 legacy) hide the strip entirely.
  // s162 (2026-05-10): SR map queue ids - controls strip is SR-only.
  // Includes Swiftplay (480) - added 2026-05-10 from operator's live
  // mode list. Brawl modes (NEXUSBLITZ/etc) removed since Brawl is no
  // longer a selectable queue per Riot. ARAM (450/920/2400) + Arena
  // (1750) hide the strip entirely. 2026-05-24 (#89): Arena live queue
  // confirmed 1750 (was 1700 pre-16.10).
  const SR_QUEUE_IDS = new Set([
    400, 420, 430, 440, 480, 700,    // Normal Draft, Ranked Solo, Normal Blind, Ranked Flex, Swiftplay, Clash
    830, 840, 850, 870, 880, 890,    // Co-op vs AI variants (Intro/Beginner/Intermediate)
  ]);
  // UI scale v2.1 page #7 audit ritual step 5 state-coverage mock fixture
  // (2026-05-23). When body.dataset.uiMock === "1" the lobby view's
  // _lobbyViewRefresh consumes /data/ui_mock/lobby.json (shape mirrors
  // lcu envelope's `lobby` + `config` blocks) instead of the live
  // state.latest.lcu feed - so the Pre-Game Lobby surface renders
  // without an actively forwarding LCU agent during the audit pass.
  let _lobbyMockPromise = null;
  let _lobbyMockData = null;
  // S144-U-797: true once the fixture fetch has answered or failed, so
  // _renderMains can tell "still loading" from "no fixture rows".
  let _lobbyMockSettled = false;
  function _lobbyIsMock() {
    return !!(document.body && document.body.dataset.uiMock === "1");
  }
  function _lobbyMockLoad() {
    if (_lobbyMockPromise) return _lobbyMockPromise;
    _lobbyMockPromise = fetch("/data/ui_mock/lobby.json", { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((data) => {
        _lobbyMockData = data || null;
        _lobbyMockSettled = true;
        // Once the mock lands, re-fire the lobby refresh so the placeholder
        // render that fired before the fetch resolved gets replaced.
        if (_VIEW && _VIEW.current === "lobby") {
          try { _lobbyViewRefresh(); } catch (_) {}
        }
        return _lobbyMockData;
      })
      .catch(() => { _lobbyMockData = null; _lobbyMockSettled = true; return null; });
    return _lobbyMockPromise;
  }
  function _lobbyResolveLcu() {
    if (_lobbyIsMock()) {
      if (_lobbyMockData) {
        return {
          phase: _lobbyMockData.phase || "Lobby",
          lobby: _lobbyMockData.lobby || null,
          config: _lobbyMockData.config || {},
          // S144-U-798: the PARTY MAINS cards, in the lcu.party_mains card
          // shape dashboard/_party_mains.py serves.
          party_mains: Array.isArray(_lobbyMockData.party_mains)
            ? _lobbyMockData.party_mains : [],
        };
      }
      // Fire the load on first call; the .then re-fires refresh on landing.
      _lobbyMockLoad();
    }
    return (state.latest && state.latest.lcu) || {};
  }
  // UI scale v2.1 page #8 audit ritual step 5 state-coverage mock fixture
  // (2026-05-23). When body.dataset.uiMock === "1" and the view is
  // champ-select, the renderChampSelectView call sites consume
  // /data/ui_mock/champ_select_sr.json (shape mirrors lcu envelope's
  // `phase` + `champ_select` blocks) instead of the live state.latest.lcu
  // feed - so the Champ Select surface renders without an active LCU
  // ChampSelect phase during the audit pass.
  let _csMockPromise = null;
  let _csMockData = null;
  function _csIsMock() {
    return !!(document.body && document.body.dataset.uiMock === "1");
  }
  function _csMockLoad() {
    if (_csMockPromise) return _csMockPromise;
    // 2026-05-23 item 165: mock fixture picker - ?mode=aram URL flag
    // loads the ARAM fixture (Mark / Snowball + bench), else SR.
    // 2026-05-25 page #10: ?mode=arena URL flag loads the Arena 6x2
    // fixture (6 sub-teams, augments scaffold, Flash + Heal spells).
    // RM-970: the ?mode= -> fixture map lives in champ_select.js
    // (CS_MOCK_FIXTURES), so the build chooser and the capability-gap chip
    // read the fixture this page renders.
    const mockUrl = csMockFixtureUrl(window.location.search || "");
    _csMockPromise = fetch(mockUrl, { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((data) => {
        _csMockData = data || null;
        if (_VIEW && _VIEW.current === "champ-select") {
          try { renderChampSelectView(_csResolveLcu()); } catch (_) {}
        }
        return _csMockData;
      })
      .catch(() => { _csMockData = null; return null; });
    return _csMockPromise;
  }
  function _csResolveLcu(realLcu) {
    if (_csIsMock()) {
      if (_csMockData) {
        return {
          phase: _csMockData.phase || "ChampSelect",
          champ_select: _csMockData.champ_select || null,
          config: _csMockData.config || {},
        };
      }
      _csMockLoad();
    }
    return realLcu || (state.latest && state.latest.lcu) || {};
  }

  // UI scale v2.1 pages #11/12/13 audit ritual + Live UI capture mock
  // fixture dispatcher (item 188, 2026-05-25). When body.dataset.uiMock
  // === "1" AND URL ?mode=<sr|aram|arena> is set, the renderActiveMatch
  // call-site short-circuits to /data/ui_mock/active_match_<mode>.json
  // (full coach payload + liveclient block +
  // forced phase=InProgress so the active_match.js isLive freshness gate
  // passes). Mirrors _csMockLoad (items 165 + 181) + _lmMockLoad
  // (item 183) + _lobbyMockLoad (item 163) patterns.
  // S134: ?mode=tft is the TFT payload RC really served (no :2999 feed, every
  // TFT field empty); ?mode=tft_live is the same no-feed game with the TFT
  // coach file's stage / level / health / gold filled. RM-944:
  // ?mode=tft_round is a recorded row of the standalone-client shape (board,
  // lobby, round-file as-of), the one state whose BOARD / LOBBY panes and
  // overlay lobby carry data. All three render the active_match.js no-feed
  // fallback (amLiveFallbackModel).
  let _amMockPromise = null;
  let _amMockData = null;
  function _amIsMock() {
    return !!(document.body && document.body.dataset.uiMock === "1");
  }
  // RM-941: the TFT overlay panels (lib/overlay_tft.js) stamp
  // body[data-ovx-game] from /api/state.mode_key, and the audit page's
  // /api/state is empty, so it stamped "lol" and the TFT ui_mock overlay
  // painted the League field (w-ovds, w-call) no live TFT overlay shows.
  // While a TFT fixture is up, this is the state renderTftOverlay reads.
  function _amMockTftState() {
    if (!_amIsMock() || !_amMockData || _amMockData.mode !== "tft") return null;
    return {
      mode_key: "tft",
      coach: _amMockData.coach || {},
      liveclient: _amMockData.liveclient || {},
    };
  }
  // The ?mode= -> fixture map lives in active_match.js (AM_MOCK_FIXTURES), so
  // the page and its capability-gap chip read the same fixture (RM-969).
  // RM-969 also adds ?mode=brawl: the served brawl shape (URF) for the
  // live-reachable MODE_BRAWL, which had no audit path.
  function _amMockUrl() {
    return amMockFixtureUrl(window.location.search || "");
  }
  // S144-U-484: the ONE list of renderers the Active Match ui_mock fixture
  // feeds. The state-envelope branch of onState, the _amMockLoad landing
  // re-fire and the #active-match view-change kick all call it, so a widget
  // added to the mock path cannot paint from one site and wait at another.
  // Every renderer self-gates (shell, mode, mount, data), as on the live
  // path. Returns false, rendering nothing, until the fixture has landed.
  function _amMockDispatch() {
    const d = _amMockData;
    if (!d) return false;
    const coach = d.coach || {};
    const mode = d.mode || "sr";
    const lc = d.liveclient || null;
    const phase = d.phase || "InProgress";
    renderActiveMatch(coach, {
      mode: mode,
      lcuPhase: phase,
      liveclient: lc,
      // S144-U-670: the CALL pane's idle line asks the B4 gate about the
      // game this fixture depicts, not the page's own /api/state.
      gate: { mode_key: mode, liveclient: lc || {}, lcu: { phase: phase } },
    });
    // HZ-D1 Phase 4: overlay-only DS fight-model pane (self-gated on
    // body[data-shell="overlay"]).
    renderOverlayDsControls(coach, { mode: mode });
    renderStatsPanel(lc, { mode: mode });
    // ZOI w-mmrect (item 567): the settings-driven minimap outline and its
    // influence shading (no-op off the overlay shell / when absent).
    renderMinimapRect(d.minimap_rect || null);
    renderMinimapZoi(d.zoi || null);
    renderObjectiveChips(lc);
    // OQ16: the objective gauge cluster; it stays hidden without a
    // game_time_s in the fixture's liveclient (SR-live-only by construction).
    renderObjectiveGauges({ mode: mode, liveclient: lc });
    // NEXT BUY rule lines; self-hide without sr_items / gold.
    renderNextBuy({ liveclient: lc });
    // ARAM balance grid, so the documented ?ui_mock=1&mode=aram#active-match
    // audit / preview path renders it; the panel self-gates on ARAM.
    renderAramBalance(coach, { mode: mode, liveclient: lc });
    return true;
  }
  function _amMockLoad() {
    if (_amMockPromise) return _amMockPromise;
    const url = _amMockUrl();
    if (!url) {
      _amMockPromise = Promise.resolve(null);
      return _amMockPromise;
    }
    _amMockPromise = fetch(url, { cache: "no-store" })
      .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
      .then((data) => {
        _amMockData = data || null;
        // RM-897: a live TFT game stamps body[data-mode]="tft" through
        // setMode() from the state envelope; the mock path carries no
        // envelope, so the TFT-scoped rules (overlay BUILD hide, header
        // SR-pill collapse) never applied on the audit path. Stamp the
        // fixture's mode for TFT only - widening it to the League fixtures
        // changes every existing ui_mock audit and is filed separately.
        // onHealth holds this stamp against the no-game "client" downgrade.
        if (_amMockData && _amMockData.mode === "tft") {
          setMode("tft");
          renderTftOverlay(_amMockTftState());  // RM-941; no-op off the overlay shell
        }
        // Re-fire the whole mock dispatch on landing so the placeholder
        // render that fired before fetch resolved gets replaced, and every
        // widget the envelope branch paints is up now, not at the next
        // envelope (S144-U-484: the stats panel, objective chips / gauges,
        // next-buy and ARAM balance used to wait about 5 s for the poll).
        if (_VIEW && _VIEW.current === "active-match" && _amMockData) {
          try {
            _amMockDispatch();
          } catch (_) {}
        }
        return _amMockData;
      })
      .catch(() => { _amMockData = null; return null; });
    return _amMockPromise;
  }

  function _fmtMasteryPoints(pts) {
    const n = pts | 0;
    // From 999,500 up the K form would round to "1000 K".
    if (n >= 999500) return (n / 1000000).toFixed(1).replace(/\.0$/, "") + " M points";
    if (n >= 1000)    return Math.round(n / 1000) + " K points";
    return n + (n === 1 ? " point" : " points");
  }
  function _fmtK(n) {
    const v = n | 0;
    if (v >= 1000) return (v / 1000).toFixed(v >= 10000 ? 0 : 1).replace(/\.0$/, "") + "K";
    return String(v);
  }
  function _fmtPct(num, den) {
    if (!den) return "-";
    return Math.round((num / den) * 100) + "%";
  }
  function _mainsTabState() {
    // Default tab driven by party composition. Solo -> YOUR. Party -> PARTY.
    // S144-U-798: through _lobbyResolveLcu, so the ?ui_mock=1 page takes the
    // party size from lobby.json, as the party panel beside it does.
    const lcu = _lobbyResolveLcu();
    const lobby = lcu.lobby || null;
    const partySize = (lobby && lobby.party_size) | 0;
    if (_LV.mainsTab) return _LV.mainsTab;          // operator-toggled wins
    return partySize > 1 ? "party" : "you";
  }
  // s171: server-backed Mains cache. The agent doesn't forward
  // main_champs in the LCU envelope - it lives in match_history.db on
  // Legion, joined with live LCU mastery. /api/mains is the resolver.
  // Cache TTL 60s; per-puuid keyed so party-tab queries can be added
  // later without invalidating the operator's own cache.
  //
  // S144-U-646: the fetch runs through web/js/lib/guarded_fetch.js, keyed
  // per puuid. Before, the key was marked in flight and cleared only when
  // the request answered, and every answer was read as `r.ok ? json : null`:
  //   - a request that never answered pinned the key for the page life
  //     (the card kept its placeholder and nobody asked again);
  //   - a failed answer (a 500, a 2xx body with no main_champs list) was
  //     CACHED as an empty list for the TTL, so the card read "no mains"
  //     for a minute;
  //   - a network error asked nobody to render again (a quiet page never
  //     asked again) and a busy page re-asked it on every lobby render.
  // Now only a body carrying a main_champs list is an answer; a failed key
  // is held off for 15 s, then the card asks again on its own (at most 3
  // in a row); a failure keeps the last list, or, with none, marks the slot
  // `failed` so _renderMains paints the degraded line.
  const _MAINS = { byPuuid: Object.create(null) };
  const _MAINS_TTL_MS = 60 * 1000;
  const _mainsGuard = createGuardedFetch();
  function _mainsRerender() {
    if (_VIEW.current === "lobby" && _mainsTabState() === "you") _renderMains();
  }
  function _mainsFetch(puuid, onLand) {
    const key = puuid || "";
    const slot = _MAINS.byPuuid[key];
    const now  = Date.now();
    if (slot && slot.cache && (now - slot.fetchedAt) < _MAINS_TTL_MS) {
      onLand && onLand(slot.cache);
      return;
    }
    const url = "/api/mains" + (puuid ? `?puuid=${encodeURIComponent(puuid)}` : "");
    _mainsGuard.get(
      key,
      url,
      (data) => Array.isArray(data.main_champs),
      (data) => {
        _MAINS.byPuuid[key] = { cache: { champions: data.main_champs },
                                fetchedAt: Date.now(), failed: false };
        try { onLand && onLand(_MAINS.byPuuid[key].cache); } catch (_) {}
      },
      _mainsRerender,
      () => {
        const cur = _MAINS.byPuuid[key];
        if (cur && cur.cache) return;   // a failed refresh keeps the last list
        _MAINS.byPuuid[key] = { cache: null, fetchedAt: 0, failed: true };
        _mainsRerender();
      },
    );
  }
  function _renderMains() {
    // s209: bail until the champion-name index has loaded - otherwise
    // `_resolveChampId(c.name)` returns null and the fallback URL
    // `/icons/champions/<name>.png` 404s for any name with spaces
    // ("Lee Sin", "Master Yi", "Miss Fortune"). The CHAMPS-ready event
    // listener (wired below) re-fires this renderer once the index
    // lands; the 2s state envelope also retries by default.
    // S144-U-1107: until then the card reads "loading..." in the room of its
    // rows, for 15 s at most.
    if (!CHAMPS.ready) {
      if (!_LV.mainsFirstAt) _LV.mainsFirstAt = Date.now();
      _renderMainChamps(null, Date.now() - _LV.mainsFirstAt > 15000);
      return;
    }
    const lcu = (state.latest && state.latest.lcu) || {};
    const tab = _mainsTabState();
    // Tab visual state. S144-U-775: the selected tab is also the one Tab
    // stop of the tablist (roving tabindex), and the shared panel
    // (#lv-mc-panel) is labelled by it.
    const tabYou   = document.getElementById("lv-mc-tab-you");
    const tabParty = document.getElementById("lv-mc-tab-party");
    if (tabYou && tabParty) {
      tabYou.classList.toggle("is-selected",   tab === "you");
      tabYou.classList.toggle("is-deselected", tab !== "you");
      tabYou.setAttribute("aria-selected",     tab === "you" ? "true" : "false");
      tabYou.tabIndex = tab === "you" ? 0 : -1;
      tabParty.classList.toggle("is-selected",   tab === "party");
      tabParty.classList.toggle("is-deselected", tab !== "party");
      tabParty.setAttribute("aria-selected",     tab === "party" ? "true" : "false");
      tabParty.tabIndex = tab === "party" ? 0 : -1;
      const mcPanel = document.getElementById("lv-mc-panel");
      if (mcPanel) {
        mcPanel.setAttribute("aria-labelledby",
          tab === "party" ? "lv-mc-tab-party" : "lv-mc-tab-you");
      }
    }
    // E11: drive the tab-aware column layout from a data-tab attribute on
    // the list + category-header containers. The CSS switches
    // grid-template-columns and which category labels show per tab.
    const mcList = document.getElementById("lv-mainchamps-list");
    if (mcList) mcList.dataset.tab = tab;
    const mcCats = document.querySelector(".lv-mainchamps-categories");
    if (mcCats) mcCats.dataset.tab = tab;
    if (tab === "you") {
      // s171: prefer server-side /api/mains (joined match_history.db +
      // LCU mastery); fall back to lcu.main_champs when sim fixtures
      // injected one.
      if (Array.isArray(lcu.main_champs) || (lcu.main_champs && lcu.main_champs.champions)) {
        const mc = Array.isArray(lcu.main_champs)
          ? { champions: lcu.main_champs } : lcu.main_champs;
        _renderMainChamps(mc);
        return;
      }
      // S144-U-797: the ui_mock page paints the lobby fixture's own
      // main_champs (the /api/mains row shape), as every other Lobby card
      // reads lobby.json through _lobbyResolveLcu. It never asks
      // /api/mains: on the live dashboard that answer is the operator's
      // real mains, painted into a mock page. Until the fixture settles the
      // card keeps its placeholder; the fixture's landing re-fires
      // _lobbyViewRefresh. A fixture with no main_champs falls through.
      if (_lobbyIsMock()) {
        if (_lobbyMockData && Array.isArray(_lobbyMockData.main_champs)) {
          _renderMainChamps({ champions: _lobbyMockData.main_champs });
          return;
        }
        if (!_lobbyMockSettled) {
          _lobbyMockLoad();
          _renderMainChamps(null);
          return;
        }
      }
      const slot = _MAINS.byPuuid[""];
      const cached = slot && slot.cache;
      if (cached) {
        _renderMainChamps(cached);
      } else {
        // S144-U-646: a failed answer paints the degraded line.
        _renderMainChamps(null, !!(slot && slot.failed));
      }
      // Always fire a hydrate - re-renders on land. RM-2045: the reply can land
      // AFTER a state envelope carrying lcu.main_champs drew its own rows (state
      // wins, see above), so a late reply re-reads the state and stands down
      // rather than paint its (possibly empty) list over them.
      _mainsFetch("", (data) => {
        if (_mainsTabState() !== "you") return;
        const now = (state.latest && state.latest.lcu) || {};
        if (Array.isArray(now.main_champs)
            || (now.main_champs && now.main_champs.champions)) return;
        _renderMainChamps(data);
      });
    } else {
      _renderPartyMains(_lobbyResolveLcu().lobby || null);
    }
  }
  // s162 v9: shared helpers for the YOUR MAINS + PARTY MAINS rows so
  // both panels render the same Overall + Averaged structure.
  function _kdaScore(totalKda) {
    // total_kda string is "K/D/A" - return (K + A) / D as 2-decimal
    // string. D=0 returns "Perfect"; missing/malformed returns "-".
    if (!totalKda || typeof totalKda !== "string") return "-";
    const parts = totalKda.split("/").map((s) => parseFloat(s));
    if (parts.length !== 3 || parts.some((n) => isNaN(n))) return "-";
    const [k, d, a] = parts;
    if (d === 0) return "Perfect";
    return ((k + a) / d).toFixed(2);
  }
  function _mcOverallHtml(ov) {
    const wins = ov.wins | 0;
    const losses = ov.losses | 0;
    const totalKda = ov.total_kda || "-";
    const kdaScore = _kdaScore(totalKda);
    // E11: YOUR MAINS OVERALL is a single-column 3-row stack per operator:
    //   [N Games]
    //   [W - L]
    //   [N.NN KDA]
    // The raw K/D/A triplet line (lv-mc-total-kda) was dropped - the
    // aggregate KDA score below carries the ratio.
    return (
      '<span class="lv-mc-overall">' +
        _mcGamesCellHtml(ov) +
        '<span class="lv-mc-wl">' +
          '<span class="lv-mc-w">' + wins + 'W</span>' +
          ' - ' +
          '<span class="lv-mc-l">' + losses + 'L</span>' +
        '</span>' +
        '<span class="lv-mc-kda-score">' + kdaScore + ' KDA</span>' +
      '</span>'
    );
  }
  function _mcGamesCellHtml(ov) {
    // s162 v9: games count = sum of all PVP modes (rift + aram + arena).
    // Falls back to ov.games when no per-mode breakdown is wired yet.
    // Tooltip shows a 3x3 mode breakdown (titles / counts / WR%).
    const modes = ov.modes || null;
    let total = ov.games | 0;
    if (modes) {
      total = ((modes.rift && modes.rift.games | 0) || 0) +
              ((modes.aram && modes.aram.games | 0) || 0) +
              ((modes.arena && modes.arena.games | 0) || 0);
    }
    if (!total) {
      return '<span class="lv-mc-games">-</span>';
    }
    const said = total + (total === 1 ? ' Game' : ' Games');
    if (!modes) {
      return '<span class="lv-mc-games">' + said + '</span>';
    }
    const cell = (g, w) => {
      const games = g | 0;
      const wins = w | 0;
      const wr = games > 0 ? Math.round((wins / games) * 100) + "%" : "-";
      return { games, wr };
    };
    const r = cell((modes.rift && modes.rift.games)  || 0, (modes.rift && modes.rift.wins)  || 0);
    const a = cell((modes.aram && modes.aram.games)  || 0, (modes.aram && modes.aram.wins)  || 0);
    const x = cell((modes.arena && modes.arena.games)|| 0, (modes.arena && modes.arena.wins)|| 0);
    const tip =
      '<div class="lv-mc-games-tip">' +
        '<div class="lv-mc-games-tip-row lv-mc-games-tip-head">' +
          '<span>RIFT</span><span>ARAM</span><span>ARENA</span>' +
        '</div>' +
        '<div class="lv-mc-games-tip-row">' +
          '<span>' + r.games + '</span>' +
          '<span>' + a.games + '</span>' +
          '<span>' + x.games + '</span>' +
        '</div>' +
        '<div class="lv-mc-games-tip-row lv-mc-games-tip-wr">' +
          '<span>' + r.wr + '</span>' +
          '<span>' + a.wr + '</span>' +
          '<span>' + x.wr + '</span>' +
        '</div>' +
      '</div>';
    // Encode HTML for the data-tt-html attribute. The tooltip renderer
    // uses innerHTML when this attr is set; keep the markup self-contained.
    const safeTip = tip.replace(/"/g, "&quot;");
    return '<span class="lv-mc-games" data-tt-html="' + safeTip + '">' + said + '</span>';
  }
  // s162 v10: 5-tier KP% color bands. Numbers reflect what aggregator B /
  // aggregator A / aggregator D consensus on what's a "carry-engaged" vs
  // "passive" kill-participation rate at solo-queue ranked play.
  //   >=70%  S - elite; almost always a carry/jungler stat
  //   60-69 A - strong; reliable on objectives + skirmishes
  //   50-59 B - average for laners
  //   40-49 C - fades; missing skirmishes / over-farm
  //   <40   D - passive; rarely shows up to fights
  function _kpTierClass(kp) {
    if (kp == null || isNaN(kp)) return "";
    if (kp >= 70) return "lv-mc-kp-s";
    if (kp >= 60) return "lv-mc-kp-a";
    if (kp >= 50) return "lv-mc-kp-b";
    if (kp >= 40) return "lv-mc-kp-c";
    return "lv-mc-kp-d";
  }
  function _mcFormHtml(av) {
    // E11: YOUR MAINS FORM column - trimmed to the 3 substats the operator
    // keeps: KP% (color-tiered), CS/m, DMG. Vision, raw CS count, and the
    // AVG-5 grade were dropped. 3-cell row (.lv-mc-form switches the grid
    // to a single 3-up track).
    const kp     = (av.kp     != null) ? Math.round(Number(av.kp)) : null;
    const dmg    = (av.dmg    != null) ? _fmtK(av.dmg) : "-";
    const cspm   = (av.cs_per_min != null) ? Number(av.cs_per_min).toFixed(1) : "-";
    const kpVal  = kp != null ? kp + "%" : "-";
    const kpCls  = _kpTierClass(kp);
    return (
      '<span class="lv-mc-averaged lv-mc-form">' +
        '<span class="lv-mc-avg-cell">' +
          '<span class="lv-mc-avg-val ' + kpCls + '">' + kpVal + '</span>' +
          '<span class="lv-mc-avg-lbl">KP%</span>' +
        '</span>' +
        '<span class="lv-mc-avg-cell">' +
          '<span class="lv-mc-avg-val">' + cspm + '</span>' +
          '<span class="lv-mc-avg-lbl">CS/m</span>' +
        '</span>' +
        '<span class="lv-mc-avg-cell">' +
          '<span class="lv-mc-avg-val">' + dmg + '</span>' +
          '<span class="lv-mc-avg-lbl">Dmg</span>' +
        '</span>' +
      '</span>'
    );
  }
  // S144-U-1107: a list that has no rows to show holds their room. The line
  // is laid over hidden rows (header.css .lv-due).
  function _lvDueHtml(says) {
    return '<li class="home-empty lv-due">' + says + '</li>';
  }
  function _mcDueRowHtml() {
    return '<li class="lv-mc-row is-placeholder">' +
      '<span class="lv-mc-champ"><span class="lv-mc-icon"></span>' +
        '<span class="lv-mc-copy-due"></span></span>' +
      '<span class="lv-mc-recent">' + _lvResultHtml("") +
        '<span class="lv-mc-kda">-</span></span>' +
      _mcOverallHtml({}) + _mcFormHtml({}) + '</li>';
  }
  function _renderMainChamps(mc, failed) {
    const list = document.getElementById("lv-mainchamps-list");
    if (!list) return;
    if (!mc || !Array.isArray(mc.champions) || !mc.champions.length) {
      // S144-U-1107: the line stands over four hidden rows, the count the
      // answer draws, so the cards keep their place when it lands. No list
      // yet is "loading...", never "you have none".
      const says = failed ? "Main champions unavailable."
        : (mc ? "no main champions yet" : "loading...");
      const emptySig = "empty:" + says;
      if (list.dataset.mcSig === emptySig) return;
      list.dataset.mcSig = emptySig;
      list.innerHTML = _mcDueRowHtml().repeat(4) + _lvDueHtml(says);
      return;
    }
    const champs = mc.champions.slice(0, 4);
    const selfName = _selfShortName() || "";
    // S144-U-797: every state poll re-runs this; an unchanged list is left
    // alone, so a focused Copy button keeps keyboard focus (the
    // innerHTML-repaint trap, S144-U-735). _renderPartyMains writes its
    // own "party"-tagged sig (S144-U-798), which never matches this one.
    let sig = "";
    try { sig = JSON.stringify([selfName, champs]); } catch (_) { sig = ""; }
    if (sig && list.dataset.mcSig === sig) return;
    if (sig) list.dataset.mcSig = sig; else delete list.dataset.mcSig;
    list.innerHTML = "";
    champs.forEach((c, i) => {
      const rank = i + 1;
      const champKey = _resolveChampId(c.name) || c.name || "";
      const iconUrl = c.icon || ("/icons/champions/" + champKey + ".png");
      const lm = c.last_match || {};
      const result = (lm.result || "").trim();
      const ov = c.overall || {};
      const av = c.averaged || {};
      const overallHtml = _mcOverallHtml(ov);
      const formHtml    = _mcFormHtml(av);
      const li = document.createElement("li");
      li.className = "lv-mc-row";
      li.dataset.rank = String(rank);
      li.dataset.colorIdx = "0";   // s162 v5: YOUR MAINS always uses self (lavender)
      // E11: YOUR MAINS columns = [icon] | RECENT | OVERALL | FORM.
      // The Mastery column was dropped (rewind-DB self data carries no
      // mastery); the champion name lives above via the panel title.
      li.innerHTML = (
        '<span class="lv-mc-champ">' +
          '<span class="lv-mc-icon">' +
            '<img src="' + escapeHtml(iconUrl) + '" alt="' + escapeHtml(c.name || "") + '" ' +
              'onerror="this.style.display=\'none\'" />' +
          '</span>' +
          '<button type="button" class="lv-mc-copy" data-copy-rank="' + rank + '" ' +
                  'title="Copy summary for League chat" ' +
                  'aria-label="' + escapeHtml(_lvCopyName("", c.name)) + '">' + _LV_ICON_COPY + '</button>' +
        '</span>' +
        '<span class="lv-mc-recent">' +
          _lvResultHtml(result) +
          '<span class="lv-mc-kda">' + _lvKdaHtml(lm.kda) + '</span>' +
        '</span>' +
        overallHtml +
        formHtml
      );
      list.appendChild(li);
    });
    // Wire copy buttons (lazy - re-attached on every render)
    list.querySelectorAll(".lv-mc-copy").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const rank = parseInt(btn.dataset.copyRank, 10);
        const c = champs[rank - 1];
        if (!c) return;
        const ov = c.overall || {};
        const games = ov.games | 0;
        const wins  = ov.wins  | 0;
        const wr = (games > 0) ? Math.round((wins / games) * 100) : null;
        // E11: self copy string drops the (absent) mastery term.
        // "Summoner - Champion - ## Games All-Time - ##% WR"
        const said = `${games} ${games === 1 ? "Game" : "Games"}`;
        const txt = `${selfName || "-"} - ${c.name} - ${said} All-Time${wr != null ? " - " + wr + "% WR" : ""}`;
        _lvCopyText(btn, txt);
      });
    });
  }
  function _rankClass(tier) {
    return "lv-rank-" + String(tier || "unranked").toLowerCase().replace(/\s+/g, "");
  }
  // s162 v12: role shorthand normalizer. Operator standard:
  //   TOP / MID / BOT / JNG / SUP / FILL
  // Real LCU data uses TOP/MIDDLE/BOTTOM/JUNGLE/UTILITY/FILL; older
  // fixtures used JGL / SUPP. This collapses every variant to the
  // 3-letter operator label.
  function _roleShort(role) {
    if (!role) return "-";
    const r = String(role).toUpperCase();
    if (r === "JUNGLE" || r === "JGL" || r === "JG" || r === "JUNGLER" || r === "JNG") return "JNG";
    if (r === "UTILITY" || r === "SUPPORT" || r === "SUPP" || r === "SUP") return "SUP";
    if (r === "MIDDLE" || r === "MID") return "MID";
    if (r === "BOTTOM" || r === "ADC" || r === "BOT") return "BOT";
    return r;
  }
  function _fullPartyMember(m) {
    return m.riot_id || (m.game_name && m.tag_line ? `${m.game_name}#${m.tag_line}` : (m.summoner_name || "Unknown"));
  }
  function _resolvePartyMember(m) {
    // s162 v4: party panel display drops the #tag - operator wants just
    // the game name. Copy actions still write the full riot_id via
    // _fullPartyMember.
    return _fullPartyMember(m).split("#")[0];
  }
  function _selfShortName() {
    const lcu = _lobbyResolveLcu();   // S144-U-798: the mock page's members
    const members = (lcu.lobby && lcu.lobby.members) || [];
    const self = members.find((m) => m.is_self);
    if (!self) return "";
    return _fullPartyMember(self).split("#")[0];
  }
  function _partyOtherShortName(idx) {
    // idx 0 = first non-self member, etc.
    const lcu = _lobbyResolveLcu();   // S144-U-798: the mock page's members
    const members = (lcu.lobby && lcu.lobby.members) || [];
    const others = members.filter((m) => !m.is_self);
    const m = others[idx];
    if (!m) return "";
    return _fullPartyMember(m).split("#")[0];
  }
  // s162 v4: position the relocated NORMAL DRAFT + PARTY titles in the
  // section-head row so they sit EXACTLY above the centers of their
  // respective panels. CSS calc() math drifts when the section-head's
  // measured width differs from the lobby-view-grid's measured width
  // (browser rounding, scrollbar reservations, etc.) - so anchor to
  // the actual rendered DOMRects.
  // s162 v4: cross-panel selection sync - clicking a Party row OR a
  // PARTY MAINS card highlights both with white border. Document click
  // outside clears.
  function _selectPartyMember(idx) {
    document.querySelectorAll(".lobby-member-row.is-selected, .lv-mc-row.is-selected")
      .forEach((el) => el.classList.remove("is-selected"));
    if (idx == null) return;
    document.querySelectorAll(`.lobby-member-row[data-member-idx="${idx}"]`)
      .forEach((el) => el.classList.add("is-selected"));
    document.querySelectorAll(`.lv-mc-row[data-member-idx="${idx}"]`)
      .forEach((el) => el.classList.add("is-selected"));
  }
  if (typeof document !== "undefined") {
    document.addEventListener("click", () => _selectPartyMember(null));
  }
  // s162 v13: SR draft party caps at 5 members. The PARTY panel
  // always renders 5 row slots - filled slots show real members,
  // unfilled slots show dashed placeholder rows. When a member
  // joins or leaves the party, the LCU agent re-pushes the lobby
  // envelope; this renderer auto-populates / depopulates accordingly.
  const PARTY_MAX_SLOTS = 5;
  // ---- RM-326: idempotent lobby renders + focus carry ---------------
  // The lobby view re-renders on every state envelope (setInterval
  // pollLcu, 2000 - plus the SSE and HTTP-fallback paths, which all
  // funnel through handleLcuEnvelope -> _maybeRefreshLobbyView). Both
  // interactive lists used to clear innerHTML unconditionally and
  // re-create every row, so anything the operator was holding - keyboard
  // focus on a copy / promote / kick / reorder button, or a mid-flight
  // 1200ms is-copied confirmation against a 2000ms rebuild - was
  // destroyed on that cadence, and INVISIBLY: the panel just quietly
  // stopped being keyboard-usable.
  //
  // Same shape and same fix as the early return in `renderChampSelectView`
  // (panels/champ_select.js: `if (section.dataset.csvSig === sig) return;`, added because the
  // operator saw the build chooser flicker every ~3s): compute a
  // signature over everything the renderer reads and skip the rebuild
  // when nothing observable changed.
  //
  // Focus carry is the second half, for the rebuilds that DO have to
  // happen (a member joined, an entry moved). Capture the focused
  // control's stable identity first, re-focus the matching control after.
  // Fields are compared one by one rather than through a built selector
  // so a riot_id's "#" needs no escaping.
  function _lvFocusToken(container) {
    if (typeof document === "undefined") return null;
    const el = document.activeElement;
    if (!el || !el.dataset || !container) return null;
    if (!container.contains(el) || !el.dataset.action) return null;
    return {
      action: el.dataset.action,
      ign: el.dataset.ign || "",
      idx: el.dataset.idx || "",
    };
  }
  function _lvRestoreFocus(container, tok) {
    if (!tok || !container) return false;
    const nodes = container.querySelectorAll("[data-action]");
    for (let i = 0; i < nodes.length; i++) {
      const n = nodes[i];
      if ((n.dataset.action || "") !== tok.action) continue;
      // Party rows key on data-ign (stable across a re-render); Top 8
      // rows carry no ign, so they key on the positional data-idx.
      if (tok.ign) { if ((n.dataset.ign || "") !== tok.ign) continue; }
      else if ((n.dataset.idx || "") !== tok.idx) continue;
      if (n.disabled) continue;
      try { n.focus(); } catch (_) { return false; }
      return true;
    }
    return false;
  }
  // RM-881 (b) (QA23): the lobby re-fires /api/duo-synergy when the party
  // size reaches 2 in an SR queue. It fetches once per party episode (the 2 s
  // refresh never re-fires it) and renders into #lv-duo-synergy under the
  // PARTY roster; solo hides the block. Under ui_mock it reads the page's
  // own duo_synergy.json fixture. Logic + tests: panels/lobby_duo_synergy.js.
  function _lvDuoIconUrl(name) {
    const cid = _resolveChampId(name);
    return cid ? `/data/ddragon/${CHAMPS.version}/img/champion/${cid}.png` : "";
  }
  function _lvDuoRender(st) {
    const box = document.getElementById("lv-duo-synergy");
    if (!box) return;
    const html = lobbyDuoSynergyHtml(st, _lvDuoIconUrl);
    // Repaint only on a real change (an innerHTML rebuild drops focus).
    if (box.dataset.sig !== html) {
      box.innerHTML = html;
      box.dataset.sig = html;
      // A missing portrait keeps its slot as a blank tile (no broken glyph,
      // no reflow), as the other champion images here drop themselves.
      box.querySelectorAll("img.lv-duosyn-icon").forEach((img) => {
        img.addEventListener("error", () => {
          const blank = document.createElement("span");
          blank.className = "lv-duosyn-icon is-blank";
          blank.setAttribute("aria-hidden", "true");
          img.replaceWith(blank);
        }, { once: true });
      });
    }
    box.hidden = html === "";
  }
  // Created on first use and kept on _LV, so a refresh that runs before this
  // line is evaluated cannot hit a const temporal-dead-zone error.
  function _lvDuoCtl() {
    if (!_LV.duo) {
      _LV.duo = createLobbyDuoSynergy({
        isMock: () => _lobbyIsMock(),
        // SR only, like the lane-pair control: ARAM / Arena have no bot lane.
        isDuoQueue: (qid) => SR_QUEUE_IDS.has(qid),
        onChange: _lvDuoRender,
      });
    }
    return _LV.duo;
  }
  // S144-U-470: a party member's two lanes, read from the keys the LCU
  // shaper really sends. lcu/snapshot_shape.py _slim_lobby_member (the
  // only producer of lobby.members[]) emits position_preferences =
  // {first_preference, second_preference}; this file read prefs.first /
  // prefs.primary, so every live teammate painted "-" and a shared
  // primary never raised the conflict. camelCase (the raw LCU spelling)
  // and the legacy first / primary keys stay as fallbacks. A lane is an
  // upper-cased string or null.
  function _lvMemberLanes(m) {
    const prefs = (m && (m.position_preferences || m.positionPreferences)) || null;
    const pick = (...vals) => {
      for (const v of vals) {
        if (typeof v === "string" && v) return v.toUpperCase();
      }
      return null;
    };
    if (!prefs || typeof prefs !== "object") return { first: null, second: null };
    return {
      first:  pick(prefs.first_preference, prefs.firstPreference,
                   prefs.first, prefs.primary),
      second: pick(prefs.second_preference, prefs.secondPreference,
                   prefs.second, prefs.secondary),
    };
  }
  // S144-U-471: the party row's rank cell says only what the payload
  // says. lcu/snapshot_shape.py _slim_lobby_member (the only producer of
  // lobby.members[]) sends NO rank at all and summoner_level 0 when the
  // level is unknown, so the old "LVL <n> : Unranked" fallback claimed
  // Unranked over every live teammate (Diamond players included) and
  // "LVL 0" over a missing level. Now:
  //   - a non-empty tier (not NONE / UNRANKED) paints the rank pip;
  //   - a rank object with no tier (the producer said: no tier) reads
  //     "LVL <n> : Unranked";
  //   - no rank object reads "LVL <n>", no rank claim;
  //   - <n> is a positive whole level, else the cell reads "-".
  // Returns {pip, tier, division, lp} or {pip: false, text}.
  function _lvMemberRankCell(m) {
    const rank = (m && m.rank && typeof m.rank === "object" && !Array.isArray(m.rank))
      ? m.rank : null;
    const tier = (rank && typeof rank.tier === "string") ? rank.tier.trim().toUpperCase() : "";
    if (tier && tier !== "NONE" && tier !== "UNRANKED") {
      const division = (typeof rank.division === "string") ? rank.division.trim() : "";
      const lp = (typeof rank.lp === "number" && Number.isFinite(rank.lp) && rank.lp >= 0)
        ? Math.floor(rank.lp) : null;
      return { pip: true, tier, division, lp };
    }
    const lvlOf = (v) => (typeof v === "number" && Number.isFinite(v) && v >= 1)
      ? Math.floor(v) : null;
    const lvl = lvlOf(m && m.summoner_level) || lvlOf(m && m.level);
    const head = lvl ? "LVL " + lvl : "";
    const text = rank ? (head ? head + " : Unranked" : "Unranked") : (head || "-");
    return { pip: false, text };
  }
  // Signature over every field _renderPartyMembers reads. Covers the
  // conflict pre-pass too - it derives purely from the prefs + is_self
  // values already included here.
  function _lvPartySig(lobby, top8Keys) {
    const members = (lobby && lobby.members) || [];
    const parts = [
      (lobby && lobby.is_leader) ? "L1" : "L0",
      "P" + (_LV.prefPrimary || ""),
      "S" + (_LV.prefSecondary || ""),
      "N" + members.length,
    ];
    members.forEach((m) => {
      const lanes = _lvMemberLanes(m);
      const rank = m.rank || {};
      const key = m.riot_id || m.summoner_name || "";
      parts.push([
        m.riot_id || "", m.game_name || "", m.tag_line || "",
        m.summoner_name || "",
        m.is_self ? 1 : 0, m.is_leader ? 1 : 0,
        lanes.first || "",
        lanes.second || "",
        rank.tier || "", rank.division || "",
        rank.lp == null ? "" : rank.lp,
        m.summoner_level == null ? "" : m.summoner_level,
        m.level == null ? "" : m.level,
        m.assessed_role || "", m.preferred_role || "",
        Array.isArray(m.top_role_champs) ? m.top_role_champs.join("+") : "",
        top8Keys.has(key) ? 1 : 0,
      ].join("~"));
    });
    return parts.join("|");
  }
  // RM-1759: the self lane conflict on #lv-lane-primary - class, flag
  // and name together. The name is re-stamped here because each lobby
  // tick runs _renderLanePref BEFORE _renderPartyMembers.
  function _lvSetLaneConflict(on) {
    _LV.laneConflict = !!on;
    const primaryBtn = document.getElementById("lv-lane-primary");
    if (!primaryBtn) return;
    primaryBtn.classList.toggle("is-conflict", _LV.laneConflict);
    primaryBtn.setAttribute("aria-label",
      _laneTriggerName("primary", _LV.prefPrimary, false, false));
  }
  function _renderPartyMembers(lobby) {
    const ul  = document.getElementById("lv-members-list");
    const members = (lobby && lobby.members) || [];
    const iAmLeader = !!(lobby && lobby.is_leader);
    if (!ul) return;
    if (!members.length) {
      // RM-1759: no party, no conflict (it was left stale here).
      _lvSetLaneConflict(false);
      // RM-326: the empty state is static, so re-writing it every 2s is
      // pure churn. Stamp it with a sentinel signature and skip.
      if (ul.dataset.lvPartySig !== "empty") {
        ul.innerHTML = '<li class="home-empty">no party members to show yet</li>';
        ul.dataset.lvPartySig = "empty";
      }
      return;
    }
    const isSolo = members.length === 1;
    // s162 v10: which party members are in the operator's curated
    // Top 8? Those rows get .is-top8-mate so their green hue mirrors
    // the matching Top 8 row.
    const top8List = _top8Load();
    const top8Keys = new Set();
    top8List.forEach((e) => {
      if (e.riot_id) top8Keys.add(e.riot_id);
      if (e.summoner_name) top8Keys.add(e.summoner_name);
    });
    // s162 v15: Primary-lane conflict detection - pre-pass before the
    // render loop. For each pair of members (incl. self) where their
    // resolved Primary == another's Primary AND it's not FILL/UNSELECTED,
    // mark BOTH as conflicting. Self-involvement -> 'self' (red); two
    // other members conflicting (no self) -> 'other' (orange).
    // S144-U-831: keyed by the member's index in lobby.members, never by
    // its name key - two teammates can share riot_id || summoner_name
    // (a game name with no tag line), and a name key then lent one
    // twin's conflict to the other.
    const conflictMap = new Map();
    let selfHasConflict = false;
    {
      // Build a list of {key, primary, isSelf} for every party member.
      const probe = [];
      members.forEach((m, idx) => {
        const key = idx;
        const primary = m.is_self
          ? _LV.prefPrimary
          : _lvMemberLanes(m).first;
        probe.push({ key, primary, isSelf: !!m.is_self });
      });
      for (let i = 0; i < probe.length; i++) {
        for (let j = i + 1; j < probe.length; j++) {
          const a = probe[i], b = probe[j];
          if (!a.primary || !b.primary) continue;
          if (a.primary === "FILL" || a.primary === "UNSELECTED") continue;
          if (a.primary !== b.primary) continue;
          const involvesSelf = a.isSelf || b.isSelf;
          const kind = involvesSelf ? "self" : "other";
          // Self always wins over other for the same key.
          const upgrade = (cur, next) => (cur === "self" || next === "self") ? "self" : (cur || next);
          conflictMap.set(a.key, upgrade(conflictMap.get(a.key), kind));
          conflictMap.set(b.key, upgrade(conflictMap.get(b.key), kind));
          if (involvesSelf) selfHasConflict = true;
        }
      }
    }
    // Surface the self-conflict state on the QUEUE Primary button so
    // the operator sees both ends of the conflict in one glance.
    _lvSetLaneConflict(selfHasConflict);
    // RM-326: idempotent render gate. Everything above this line is
    // cheap bookkeeping with side effects OUTSIDE the list (the
    // #lv-lane-primary conflict class), so it keeps running every tick;
    // only the row rebuild below is skipped when nothing changed.
    const _partySig = _lvPartySig(lobby, top8Keys);
    if (ul.dataset.lvPartySig === _partySig) return;
    ul.dataset.lvPartySig = _partySig;
    // RM-326: something DID change, so this rebuild is unavoidable -
    // carry keyboard focus across it instead of dropping it to <body>.
    const _partyFocus = _lvFocusToken(ul);
    ul.innerHTML = "";
    let otherIdx = 0;  // index among non-self members; cross-refs PARTY MAINS card idx
    // s162 v13: iterate up to PARTY_MAX_SLOTS, rendering placeholders
    // for slots beyond members.length. Real-member branch unchanged.
    for (let slot = 0; slot < PARTY_MAX_SLOTS; slot++) {
      const m = members[slot];
      if (!m) {
        const phLi = document.createElement("li");
        phLi.className = "lobby-member-row is-placeholder";
        phLi.innerHTML = (
          '<span class="lv-party-section-name"><span class="lv-party-empty">-</span></span>' +
          '<span class="lv-party-section-prefs"></span>' +
          '<span class="lv-party-section-peak"></span>' +
          '<span class="lv-party-section-rank"></span>' +
          '<span class="lv-party-section-topchamps"></span>' +
          '<span class="lobby-member-actions">' +
            '<span class="lv-member-action-spacer" aria-hidden="true"></span>' +
            '<span class="lv-member-action-spacer" aria-hidden="true"></span>' +
            '<span class="lv-member-action-spacer" aria-hidden="true"></span>' +
            '<span class="lv-member-action-spacer" aria-hidden="true"></span>' +
          '</span>'
        );
        ul.appendChild(phLi);
        continue;
      }
      // Real-member branch - same logic that used to live inside the
      // members.forEach((m) => { ... }) callback below.
      ((m) => {
      const li = document.createElement("li");
      const memberKey = m.riot_id || m.summoner_name;
      const isTop8Mate = !!memberKey && top8Keys.has(memberKey);
      let cls = "lobby-member-row";
      if (m.is_self) cls += " is-self";
      if (isTop8Mate)  cls += " is-top8-mate";
      li.className = cls;
      if (!m.is_self) {
        li.dataset.memberIdx = String(otherIdx);
        // s162 v5: color palette per non-self member (good/gold/teal/coral)
        li.dataset.colorIdx = String(otherIdx + 1);
        otherIdx++;
      } else {
        li.dataset.colorIdx = "0";  // self -> lavender
      }
      const ign = _resolvePartyMember(m);
      // s162 v4: Section 1 is just the name. YOU pip removed; the
      // is-self row already gets a border accent. LEADER pip moved to
      // the right-side action group as a crown button.
      // s162 v10: col 2 renders the member's LCU-pulled Primary +
      // Secondary lane preferences. Updates on state push.
      // s162 v15: self row now mirrors col 2 from the QUEUE panel's
      // lane picker (_LV.prefPrimary / _LV.prefSecondary) so the self
      // row visually matches the other party rows. Updates whenever
      // _setLanePref re-renders the party panel.
      let pPrimary, pSecondary;
      if (m.is_self) {
        pPrimary   = _LV.prefPrimary;
        pSecondary = _LV.prefSecondary;
      } else {
        const lanes = _lvMemberLanes(m);
        pPrimary   = lanes.first;
        pSecondary = lanes.second;
      }
      // s162 v15: conflict check populated by the outer-loop pre-pass
      // (computed once per render, not per row). S144-U-831: conflictMap
      // keys are member indexes, and slot IS this member's index; values
      // are 'self' (red) or 'other' (orange), absent = no conflict.
      const conflictKind = conflictMap.get(slot) || null;
      const prefIcon = (slot, lane, isPrimary) => {
        const conflictCls = (isPrimary && conflictKind)
          ? (conflictKind === "self" ? " is-conflict-self" : " is-conflict-other")
          : "";
        // S144-U-827: one name for alt / aria-label, title and data-tt.
        const name = escapeHtml(_lvPrefName(slot, lane, isPrimary ? conflictKind : null, !!m.is_self));
        if (!lane || lane === "UNSELECTED") {
          // role="img" so the "-" span may carry its name (aria-label is
          // prohibited on a role-less span, S144-U-353).
          return `<span class="lv-party-pref-empty${conflictCls}" role="img" aria-label="${name}" title="${name}" data-tt="${name}">-</span>`;
        }
        const url  = LANE_ICONS[lane] || "";
        return `<img class="lv-party-pref-icon${conflictCls}" src="${url}" alt="${name}" title="${name}" data-tt="${name}" />`;
      };
      const section1 =
        '<span class="lv-party-section-name">' +
          `<span class="lobby-member-name">${escapeHtml(ign)}</span>` +
        '</span>' +
        '<span class="lv-party-section-prefs">' +
          prefIcon("Primary", pPrimary, true) + prefIcon("Secondary", pSecondary, false) +
        '</span>';
      // Section 2: current rank / div / LP - shown in BOTH solo and
      // party 2+. S144-U-471: _lvMemberRankCell decides; without a
      // sent rank the cell reads "LVL NNN" and claims no rank.
      let section2;
      const rankCell = _lvMemberRankCell(m);
      if (rankCell.pip) {
        const rankCls = _rankClass(rankCell.tier);
        const div = rankCell.division ? " " + rankCell.division : "";
        const lp = (rankCell.lp != null) ? ` ${rankCell.lp} LP` : "";
        section2 =
          '<span class="lv-party-section-rank">' +
            `<span class="lobby-member-pip lobby-member-pip-rank ${escapeHtml(rankCls)}">${escapeHtml(rankCell.tier + div + lp)}</span>` +
          '</span>';
      } else {
        section2 = `<span class="lv-party-section-rank"><span class="lv-party-empty">${escapeHtml(rankCell.text)}</span></span>`;
      }
      // s162 v4: Section 3 - preferred role pip (was peak rank). Based
      // on match history; LCU agent + rewind_history.db will populate
      // m.preferred_role in Phase B.
      // s162 v15: self row also renders its DB/history-assessed role
      // pip (m.assessed_role || m.preferred_role for self). When the
      // user is solo we still render the pip - empty becomes "-".
      const roleVal = m.is_self
        ? (m.assessed_role || m.preferred_role || null)
        : (m.preferred_role || null);
      let section3;
      if (roleVal) {
        section3 =
          '<span class="lv-party-section-peak">' +
            `<span class="lobby-member-pip lobby-member-pip-role">${_roleShort(roleVal)}</span>` +
          '</span>';
      } else {
        section3 = '<span class="lv-party-section-peak"><span class="lv-party-empty">-</span></span>';
      }
      // s162 v6: 4 always-present action slots per row so widths line
      // up across all party rows regardless of role permissions.
      // Slots: [spacer] [copy] [promote OR crown OR spacer] [kick OR spacer].
      // Crown shares slot 3 with promote so the leader's crown sits in
      // the same column as the promote icon on every other row.
      const fullIgn = _fullPartyMember(m);
      const actions = [];
      // Slot 1 - spacer (reserved column for future left-side action)
      actions.push('<span class="lv-member-action-spacer" aria-hidden="true"></span>');
      // Slot 2 - copy (always present)
      actions.push(`<button type="button" class="lv-member-action" data-action="copy" data-ign="${escapeHtml(fullIgn)}" title="Copy username" aria-label="Copy username of ${escapeHtml(ign)}">${_LV_ICON_COPY}</button>`);
      // Slot 3 - leader crown OR promote OR spacer
      if (m.is_leader) {
        // S144-U-353: role="img" so the slot's own name is not dropped
        // (aria-label is prohibited on a role-less span); the inner
        // <img> is alt="" so the crown is announced once.
        actions.push(`<span class="lv-member-action lv-member-leader-crown" role="img" title="Party leader" aria-label="Party leader">${_LV_ICON_CROWN}</span>`);
      } else if (!isSolo && iAmLeader && !m.is_self) {
        actions.push(`<button type="button" class="lv-member-action" data-action="promote" data-ign="${escapeHtml(fullIgn)}" title="Promote to leader" aria-label="Promote ${escapeHtml(ign)} to leader">&#x2B06;</button>`);
      } else {
        actions.push('<span class="lv-member-action-spacer" aria-hidden="true"></span>');
      }
      // Slot 4 - kick / spacer
      if (!isSolo && iAmLeader && !m.is_self && !m.is_leader) {
        actions.push(`<button type="button" class="lv-member-action" data-action="kick" data-ign="${escapeHtml(fullIgn)}" title="Kick from party" aria-label="Kick ${escapeHtml(ign)} from party">&#x2715;</button>`);
      } else {
        actions.push('<span class="lv-member-action-spacer" aria-hidden="true"></span>');
      }
      const section4 = `<span class="lobby-member-actions">${actions.join("")}</span>`;
      // s162 v5: 6-col layout - name (1) | icon-spacer (2) | role (3)
      // | rank (4) | top-2-champs-for-role (5) | actions (6).
      // s162 v7: 3 -> 2 champs so the topchamps cell narrows and Role
      // + Rank columns line up vertically with the Top 8 panel.
      const champs = Array.isArray(m.top_role_champs) ? m.top_role_champs : [];
      const shortChamps = champs.slice(0, 2)
        .map((n) => String(n || "").split(/[ '&]/)[0].slice(0, 5))
        .filter(Boolean);
      const sectionTopChamps = '<span class="lv-party-section-topchamps">' +
        (shortChamps.length ? shortChamps.join(" | ") : "-") +
        '</span>';
      li.innerHTML = section1 + section3 + section2 + sectionTopChamps + section4;
      ul.appendChild(li);
      })(m);   // close v13 real-member IIFE - invokes with current m
    }
    // s162 v4: click party row -> highlight matching PARTY MAINS card
    // (and the row itself). Clicks on action buttons are ignored.
    ul.querySelectorAll(".lobby-member-row[data-member-idx]").forEach((row) => {
      row.addEventListener("click", (e) => {
        if (e.target.closest(".lv-member-action")) return;
        e.stopPropagation();
        _selectPartyMember(row.dataset.memberIdx);
      });
    });
    // Wire action clicks
    ul.querySelectorAll(".lv-member-action").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const action = btn.dataset.action;
        const ign = btn.dataset.ign;
        if (action === "copy") {
          _lvCopyText(btn, ign);
          return;
        }
        if (action === "promote") {
          if (!window.confirm(`Promote ${ign} to leader?`)) return;
          // s171: actually push the promote (was Phase B placeholder).
          lcuCmd({ cmd: "lobby.promote_leader", riot_id: ign }).then((res) => {
            lcuPollResult(res && res.id, (r) => {
              if (r && r.ok === false) _lvQueueChangeError(`Promote ${ign}: ${r.err || "failed"}`);
            });
          });
          return;
        }
        if (action === "kick") {
          if (!window.confirm(`Kick ${ign} from party?`)) return;
          lcuCmd({ cmd: "lobby.kick_member", riot_id: ign }).then((res) => {
            lcuPollResult(res && res.id, (r) => {
              if (r && r.ok === false) _lvQueueChangeError(`Kick ${ign}: ${r.err || "failed"}`);
            });
          });
          return;
        }
      });
    });
    // RM-326: re-focus the control the operator was on before the rebuild.
    _lvRestoreFocus(ul, _partyFocus);
  }
  function _renderPartyMains(lobby) {
    const list = document.getElementById("lv-mainchamps-list");
    if (!list) return;
    // s162 v4: PARTY MAINS shows up to 4 party-member cards (NOT
    // including self). When solo (party_size === 1) all 4 render as
    // 50%-opacity dashed placeholders. Phase B wires real data from
    // each member's top-1 mastery via lcu.party_mains.
    // S144-U-798: read through _lobbyResolveLcu, so the ?ui_mock=1 page
    // paints lobby.json's party_mains (the live path is unchanged). An
    // envelope lcu.party_mains list still wins there, as an envelope
    // lcu.main_champs does on YOUR MAINS (S144-U-797): the sim-fixture path.
    const env = (state.latest && state.latest.lcu) || {};
    const lcu = _lobbyResolveLcu();
    const partyMains = (Array.isArray(env.party_mains) && env.party_mains.length)
      ? env.party_mains
      : (Array.isArray(lcu.party_mains) ? lcu.party_mains : []);
    const partySize = (lobby && lobby.party_size) | 0;
    const useData = partySize > 1;
    // S144-U-798 (c): every state poll re-runs this; an unchanged list is
    // left alone, so a focused Copy button keeps keyboard focus and a
    // selected card keeps its highlight (the innerHTML-repaint trap,
    // S144-U-735). The "party" tag keeps this signature from ever matching
    // a YOUR MAINS one, so a tab switch always rebuilds.
    const shown = [];
    for (let i = 0; i < 4; i++) {
      const c = useData ? partyMains[i] : null;
      shown.push(c ? [c, _partyOtherShortName(i)] : null);
    }
    let sig = "";
    try { sig = JSON.stringify(["party", shown]); } catch (_) { sig = ""; }
    if (sig && list.dataset.mcSig === sig) return;
    if (sig) list.dataset.mcSig = sig; else delete list.dataset.mcSig;
    list.innerHTML = "";
    for (let i = 0; i < 4; i++) {
      const c = useData ? partyMains[i] : null;
      const rank = i + 1;
      const li = document.createElement("li");
      if (c) {
        const champKey = _resolveChampId(c.name) || c.name || "";
        const iconUrl = c.icon || ("/icons/champions/" + champKey + ".png");
        const lm = c.last_match || {};
        const result = (lm.result || "").trim();
        li.className = "lv-mc-row";
        li.dataset.rank = String(rank);
        li.dataset.memberIdx = String(i);  // for click-to-select sync with party panel
        li.dataset.colorIdx  = String(i + 1);  // matches the party-panel non-self color
        const playerName = c.player || _partyOtherShortName(i) || "-";
        // E11: PARTY MAINS columns = [icon] | player+champ | MASTERY | RECENT.
        // Overall/Form dropped (always empty for party members - no
        // per-member match_history join). Mastery is the prominent stat.
        li.innerHTML = (
          '<span class="lv-mc-champ">' +
            '<span class="lv-mc-icon">' +
              `<img src="${escapeHtml(iconUrl)}" alt="${escapeHtml(c.name || "")}" onerror="this.style.display='none'" />` +
            '</span>' +
            `<button type="button" class="lv-mc-copy" data-copy-rank="${rank}" ` +
                    'title="Copy summary for League chat" ' +
                    `aria-label="${escapeHtml(_lvCopyName(playerName, c.name))}">` + _LV_ICON_COPY + '</button>' +
          '</span>' +
          '<span class="lv-mc-party-id">' +
            `<span class="lv-mc-summoner-name">${escapeHtml(playerName)}</span>` +
            `<span class="lv-mc-party-champ">${escapeHtml(c.name || "-")}</span>` +
          '</span>' +
          '<span class="lv-mc-mastery lv-mc-mastery-party">' +
            `<b class="lv-mc-mastery-level">Mastery ${c.mastery_level != null ? c.mastery_level : "-"}</b>` +
            `<span class="lv-mc-mastery-points">${_fmtMasteryPoints(c.mastery_points)}</span>` +
          '</span>' +
          '<span class="lv-mc-recent">' +
            _lvResultHtml(result) +
            `<span class="lv-mc-kda">${_lvKdaHtml(lm.kda)}</span>` +
          '</span>'
        );
        // Wire copy for this party member:
        // "Summoner - Champion - Mastery N : ## K points"
        const copyBtn = li.querySelector(".lv-mc-copy");
        if (copyBtn) copyBtn.addEventListener("click", (e) => {
          e.stopPropagation();
          const points = _fmtMasteryPoints(c.mastery_points);
          const txt = `${playerName || "-"} - ${c.name} - Mastery ${c.mastery_level || "?"} : ${points}`;
          _lvCopyText(copyBtn, txt);
        });
      } else {
        // No data -> dashed placeholder (E11: 4-cell PARTY structure).
        li.className = "lv-mc-row is-placeholder";
        li.dataset.rank = String(rank);
        li.innerHTML = (
          '<span class="lv-mc-champ">' +
            '<span class="lv-mc-icon"></span>' +
            `<button type="button" class="lv-mc-copy" data-copy-rank="${rank}" ` +
                    'title="Copy summary for League chat" aria-label="Copy summary" disabled>' + _LV_ICON_COPY + '</button>' +
          '</span>' +
          '<span class="lv-mc-party-id">' +
            '<span class="lv-mc-summoner-name">-</span>' +
            '<span class="lv-mc-party-champ">-</span>' +
          '</span>' +
          '<span class="lv-mc-mastery lv-mc-mastery-party">' +
            '<b class="lv-mc-mastery-level">-</b>' +
            '<span class="lv-mc-mastery-points">- points</span>' +
          '</span>' +
          '<span class="lv-mc-recent">' +
            '<span class="lv-mc-result">-</span>' +
            '<span class="lv-mc-kda">-</span>' +
          '</span>'
        );
      }
      list.appendChild(li);
    }
    // s162 v4: PARTY MAINS card click -> cross-highlight matching party
    // row. Clicks on the copy button (if not disabled) bubble through
    // before this; we ignore action-button targets.
    list.querySelectorAll(".lv-mc-row[data-member-idx]").forEach((card) => {
      card.addEventListener("click", (e) => {
        if (e.target.closest(".lv-mc-copy")) return;
        e.stopPropagation();
        _selectPartyMember(card.dataset.memberIdx);
      });
    });
  }
  // RM-1556: the lane trigger's accessible name. Its content alone named
  // only "-", an uppercase lane alt, the needs-pick CSS glyph or nothing,
  // and never which slot it sets; data-tt is the app tooltip, not a name.
  // The names match the popup cells' alts (index.html #lv-lane-popup).
  const LANE_NAMES = {
    TOP: "Top", JUNGLE: "Jungle", MIDDLE: "Middle",
    BOTTOM: "Bottom", UTILITY: "Support", FILL: "Fill",
  };
  // RM-1759: a party lane conflict (#lv-lane-primary.is-conflict) is
  // named on the primary, not only drawn.
  function _laneTriggerName(slot, pref, isFillLocked, needsPick) {
    const head = (slot === "primary" ? "Primary" : "Secondary") + " lane: ";
    if (isFillLocked) return head + "Fill, follows the primary lane";
    if (needsPick) return head + "not set, pick one";
    const conflict = (slot === "primary" && _LV.laneConflict)
      ? ", conflicts with a party member" : "";
    return head + (LANE_NAMES[pref] || "not set") + conflict;
  }
  // S144-U-827: a party row's lane cell is named with the trigger's
  // words ("Primary lane: Jungle"), never "Primary: JUNGLE" from the
  // uppercase LANE_LABELS, and its conflict outline (s162 v15) is named
  // too. conflictKind is the _renderPartyMembers conflictMap value:
  // "self" = the operator's primary is involved, "other" = two
  // teammates share one. Only a primary carries a conflict.
  function _lvPrefName(slot, lane, conflictKind, isSelf) {
    const head = slot + " lane: ";
    const word = (lane && lane !== "UNSELECTED") ? (LANE_NAMES[lane] || lane) : "not set";
    let conflict = "";
    if (slot === "Primary" && conflictKind) {
      if (isSelf) conflict = ", conflicts with a party member";
      else if (conflictKind === "self") conflict = ", same as your primary lane";
      else conflict = ", conflicts with another party member";
    }
    return head + word + conflict;
  }
  function _renderLanePref(slot, pref, noLcuData) {
    const btn = document.getElementById(slot === "primary" ? "lv-lane-primary" : "lv-lane-secondary");
    if (!btn) return;
    // s162 v2: new HTML uses .lq-lane-icon / .lq-lane-empty inside the
    // shared .lq-btn-line2-icon wrapper.
    const img = btn.querySelector(".lq-lane-icon");
    const empty = btn.querySelector(".lq-lane-empty");
    btn.classList.remove("is-disabled", "is-fill-locked", "needs-pick");
    btn.dataset.pref = pref || "UNSELECTED";
    const isFillLocked = (slot === "secondary" && _LV.prefPrimary === "FILL");
    const needsPick = (slot === "secondary" && _LV.needsPick && _LV.prefPrimary !== "FILL"
                       && (!pref || pref === "UNSELECTED"));
    btn.setAttribute("aria-label", _laneTriggerName(slot, pref, isFillLocked, needsPick));
    // RM-1759: the Fill-locked secondary opens nothing (its click
    // handler returns), so it is announced unavailable. aria-disabled,
    // not native disabled, so it keeps keyboard focus.
    if (isFillLocked) btn.setAttribute("aria-disabled", "true");
    else btn.removeAttribute("aria-disabled");
    if (noLcuData) {
      btn.classList.add("is-disabled");
      btn.disabled = true;
    } else {
      btn.disabled = false;
    }
    if (isFillLocked) {
      btn.classList.add("is-fill-locked");
      if (img) { img.src = LANE_ICONS.FILL; img.alt = LANE_LABELS.FILL; img.hidden = false; }
      if (empty) empty.hidden = true;
      return;
    }
    if (needsPick) {
      btn.classList.add("needs-pick");
      if (img) img.hidden = true;
      if (empty) { empty.textContent = ""; empty.hidden = false; }
      return;
    }
    if (pref && pref !== "UNSELECTED" && LANE_ICONS[pref]) {
      if (img) { img.src = LANE_ICONS[pref]; img.alt = LANE_LABELS[pref]; img.hidden = false; }
      if (empty) empty.hidden = true;
    } else {
      if (img) img.hidden = true;
      if (empty) { empty.textContent = "-"; empty.hidden = false; }
    }
  }
  // RM-1320: the lane trigger button for a slot ("primary" / "secondary").
  function _laneTrigger(slot) {
    return document.getElementById(slot === "secondary" ? "lv-lane-secondary" : "lv-lane-primary");
  }
  function _openLanePopup(slot) {
    const popup = document.getElementById("lv-lane-popup");
    if (!popup) return;
    _LV.activeSlot = slot;
    const cur = (slot === "primary") ? _LV.prefPrimary : _LV.prefSecondary;
    let curCell = null;
    popup.querySelectorAll(".lobby-lane-popup-cell").forEach((c) => {
      const isCur = c.dataset.pref === cur;
      c.classList.toggle("is-current", isCur);
      // S144-U-815: the lane in force is a state, not only a colour.
      if (isCur) c.setAttribute("aria-current", "true");
      else c.removeAttribute("aria-current");
      if (isCur) curCell = c;
    });
    const lbl = document.getElementById("lv-lane-popup-label");
    if (lbl) lbl.innerHTML = "&nbsp;";
    popup.classList.remove("is-below");
    popup.classList.remove("hidden");
    popup.setAttribute("aria-hidden", "false");
    // RM-1428: the popup opens above the lane pair, but where the view
    // stacks to one column the pair sits 79 px under the view's top and the
    // popup needs 105, so its top fell ABOVE the view's scroll origin, cut
    // off where no scroll could reach. Measured in content space, so a view
    // merely scrolled down still opens above and scrolls back to it.
    const view = document.getElementById("view-lobby");
    if (view && view.contains(popup)) {
      const contentTop = popup.getBoundingClientRect().top
        - (view.getBoundingClientRect().top + view.clientTop) + view.scrollTop;
      if (contentTop < 0) popup.classList.add("is-below");
    }
    ["primary", "secondary"].forEach((s) => {
      const t = _laneTrigger(s);
      if (t) t.setAttribute("aria-expanded", s === slot ? "true" : "false");
    });
    // RM-1320: the popup sits BEFORE the triggers in DOM order, so Tab
    // from a trigger never reached it. Opening moves focus to the slot's
    // current lane (the first cell when it has none); a pointer open lands
    // there without matching :focus-visible, so no ring is painted.
    const target = curCell || popup.querySelector(".lobby-lane-popup-cell");
    if (target) target.focus();
    // RM-1428: the focus scroll shows the cell only; the label row above
    // it can still sit past the view's edge, so the whole popup comes in.
    popup.scrollIntoView({ block: "nearest", inline: "nearest" });
    // RM-1422: measured after the focus above, so a focus that scrolled
    // the cell into view is part of the open, not a scroll away from it.
    armScrollAway("lobby-lane-popup");
  }
  // refocus (Escape, a lane pick): focus that was inside the popup goes back
  // to the slot's trigger, since hiding the popup would otherwise leave it on
  // a display:none cell or drop it to <body>. The outside-click and focusout
  // closers pass no refocus, so they never pull focus back. "in-place" (a
  // scroll carried the popup out of sight, RM-1422) hands focus back the
  // same way without scrolling the trigger into view.
  function _closeLanePopup(refocus) {
    const popup = document.getElementById("lv-lane-popup");
    if (!popup) return;
    const hadFocus = popup.contains(document.activeElement);
    const opener = _laneTrigger(_LV.activeSlot);
    popup.classList.add("hidden");
    popup.setAttribute("aria-hidden", "true");
    _LV.activeSlot = null;
    ["primary", "secondary"].forEach((s) => {
      const t = _laneTrigger(s);
      if (t) t.setAttribute("aria-expanded", "false");
    });
    if ((refocus === true || refocus === "in-place") && hadFocus && opener
        && !opener.disabled) {
      opener.focus(refocus === "in-place" ? { preventScroll: true } : undefined);
    }
  }
  function _setLanePref(slot, pref) {
    // s162 v8: Primary and Secondary cannot share the same role. If
    // the operator picks a role for one slot that already lives in
    // the OTHER slot, swap: the other slot inherits whatever the
    // edited slot used to hold. Only applies to specific roles -
    // FILL has its own auto-mirror semantics below.
    const isSpecific = (pref && pref !== "UNSELECTED" && pref !== "FILL");
    if (slot === "primary") {
      const wasFill = (_LV.prefPrimary === "FILL");
      const oldPrimary = _LV.prefPrimary;
      if (isSpecific && _LV.prefSecondary === pref) {
        // Conflict: secondary holds the same role we're picking for
        // primary. Swap - secondary inherits the old primary value.
        _LV.prefSecondary = oldPrimary;
        _LV.prefPrimary = pref;
        _LV.needsPick = false;
      } else {
        _LV.prefPrimary = pref;
        if (wasFill && pref !== "FILL") {
          // FILL -> specific role: secondary becomes "needs-pick"
          _LV.prefSecondary = "UNSELECTED";
          _LV.needsPick = true;
        } else if (pref === "FILL") {
          // Primary FILL -> secondary auto-pinned to FILL
          _LV.prefSecondary = "FILL";
          _LV.needsPick = false;
        } else {
          _LV.needsPick = false;
        }
      }
    } else {
      const oldSecondary = _LV.prefSecondary;
      if (isSpecific && _LV.prefPrimary === pref) {
        // Conflict: primary holds the same role we're picking for
        // secondary. Swap - primary inherits the old secondary value.
        _LV.prefPrimary = oldSecondary;
        _LV.prefSecondary = pref;
      } else {
        _LV.prefSecondary = pref;
      }
      _LV.needsPick = false;
    }
    // s171: actually push to LCU. The local view updates optimistically
    // above; lcuPollResult surfaces errors (non-leader, not-in-lobby,
    // etc.) on the queue-error status line.
    lcuCmd({ cmd: "lobby.set_position_prefs",
             primary:   _LV.prefPrimary,
             secondary: _LV.prefSecondary }).then((res) => {
      lcuPollResult(res && res.id, (r) => {
        if (r && r.ok === false) _lvQueueChangeError("Lane prefs: " + (r.err || "failed"));
      });
    });
    _renderLanePref("primary",   _LV.prefPrimary,   false);
    _renderLanePref("secondary", _LV.prefSecondary, false);
    // RM-1320: a pick hands focus back to the slot's trigger.
    _closeLanePopup(true);
    // s162 v15: re-render the PARTY panel so the self-row mirror
    // updates AND the conflict-detection pre-pass re-runs against
    // the new self primary.
    const _lcu = (state.latest && state.latest.lcu) || {};
    if (_lcu.lobby) _renderPartyMembers(_lcu.lobby);
  }
  // S144-U-916: the per-queue lobby tip table lost its only
  // reader, the #lv-tips block, in the s162 lobby redesign and is gone; a
  // tip surface, if wanted back, reads lib/queue_names.js and the
  // lib/cs_adaptation.js family table, never a second hand-kept list.
  // s162 v2: status text removed from the lobby card per operator. Stub
  // s209: re-render mains when CHAMPS index loads (first-paint fix for
  // names with spaces - see _renderMains CHAMPS.ready bail). Idempotent
  // when CHAMPS lands before the lobby view is mounted; the listener
  // fires once globally.
  document.addEventListener("rc:champs-ready", () => {
    if (_VIEW.current === "lobby") _renderMains();
    // RM-1089: the duo block repaints only on a controller state change,
    // so a duo response that beat the index kept blank tiles. Re-render it
    // once with the resolved portraits (the signature check makes this a
    // no-op when nothing changed).
    if (_LV.duo) _lvDuoRender(_LV.duo.state());
  });
  function _lobbyViewWireOnce() {
    if (_LV.wired) return;
    _LV.wired = true;
    // Instant-paint seed: reflect the last-known auto-accept value before
    // the first state envelope arrives. state.lcu.config.auto_accept (the
    // agent CONFIG) overrides this within ~1-2s via _syncAutoAcceptFromConfig.
    try {
      const _aaSeed = localStorage.getItem("rc-lobby-auto-accept");
      if (_aaSeed === "1" || _aaSeed === "0") _LV.autoAccept = (_aaSeed === "1");
    } catch (_) {}
    // ---- Find Match ----
    // s171: surface non-leader 400s and other LCU failures inline so
    // the operator knows why "Find Match" silently no-op'd. Previously
    // the result was swallowed by the empty `(_r) => {}` callback.
    // RM-1139: the 1.5s double-fire hold lives on _LV and is shown as
    // aria-disabled, not disabled. Disabling the focused button threw
    // keyboard focus to <body>, and the lobby refresh wrote
    // find.disabled = !enabled, re-arming the button inside the hold.
    // _LV.findHoldSeq lets only the click that set the hold clear it.
    const find = document.getElementById("lv-find-match");
    if (find) find.addEventListener("click", () => {
      if (find.disabled || _lvFindHeld()) return;
      const seq = ++_LV.findHoldSeq;
      _lvSetFindHold(seq, true);
      lcuCmd({ cmd: "start_matchmaking" }).then((res) => {
        lcuPollResult(res && res.id, (r) => {
          if (r && r.ok === false) _lvQueueChangeError("Find Match: " + (r.err || "failed"));
        });
      });
      setTimeout(() => { _lvSetFindHold(seq, false); }, _LV_FIND_HOLD_MS);
    });
    // ---- Cancel Queue ----
    const cancel = document.getElementById("lv-cancel-match");
    if (cancel) cancel.addEventListener("click", () => {
      // RM-1208: aria-disabled = held during a queue pop; inert.
      if (cancel.disabled || cancel.getAttribute("aria-disabled") === "true") return;
      lcuCmd({ cmd: "cancel_matchmaking" }).then((res) => {
        lcuPollResult(res && res.id, (r) => {
          if (r && r.ok === false) _lvQueueChangeError("Cancel: " + (r.err || "failed"));
        });
      });
    });
    // ---- Party Open/Closed toggle (s171 wired; s209 inflight-guarded) ----
    // Pushes lobby.set_party_type to LCU. Optimistically updates the
    // toggle visual + locks `_LV.partyToggleInflight` so the 2s state
    // envelope can't clobber the click with stale LCU truth. Reverts
    // only on explicit LCU failure - sim/transient "no_queue_id" keeps
    // the optimistic state (acceptable: nothing actually pushed).
    const partyToggle = document.getElementById("lv-party-toggle");
    if (partyToggle) partyToggle.addEventListener("click", () => {
      if (partyToggle.disabled) return;
      const nextOpen = !_LV.partyOpen;
      _LV.partyOpen = nextOpen;
      // Persist the preference (shared with the Settings "Party default"
      // select via rc-lobby-party-default - last-write-wins, survives
      // reload). Preference only: not auto-applied on lobby entry.
      try { localStorage.setItem("rc-lobby-party-default", nextOpen ? "open" : "closed"); } catch (_) {}
      _LV.partyToggleInflight = true;
      const stateEl = document.getElementById("lv-party-toggle-state");
      partyToggle.classList.remove("is-open", "is-closed");
      partyToggle.classList.add(nextOpen ? "is-open" : "is-closed");
      if (stateEl) stateEl.textContent = nextOpen ? "Open" : "Closed";
      lcuCmd({ cmd: "lobby.set_party_type",
               party_type: nextOpen ? "open" : "closed" }).then((res) => {
        lcuPollResult(res && res.id, (r) => {
          _LV.partyToggleInflight = false;
          // Only revert on a real LCU error. "no_queue_id" means the
          // agent was unreachable (sim mode or LCU offline) - keep the
          // operator's optimistic state since nothing was actually
          // applied either way.
          if (r && r.ok === false && r.err !== "no_queue_id") {
            _LV.partyOpen = !nextOpen;
            partyToggle.classList.remove("is-open", "is-closed");
            partyToggle.classList.add(!nextOpen ? "is-open" : "is-closed");
            if (stateEl) stateEl.textContent = !nextOpen ? "Open" : "Closed";
            _lvQueueChangeError("Party type: " + (r.err || "failed"));
          }
        });
      });
    });
    // ---- Auto Accept toggle (s171: wired) ----
    // Pushes set_config to the LCU agent so the agent's CONFIG flag
    // mirrors the dashboard. Previously the agent defaulted to True
    // and the dashboard toggle was visual-only, so auto-accept was
    // silently always on regardless of the UI state.
    const autoAccept = document.getElementById("lv-auto-accept");
    if (autoAccept) autoAccept.addEventListener("click", () => {
      if (autoAccept.disabled) return;
      _setAutoAccept(!_LV.autoAccept);
    });
    // ---- Lane pref slot clicks -> open popup ----
    const primary   = document.getElementById("lv-lane-primary");
    const secondary = document.getElementById("lv-lane-secondary");
    if (primary) primary.addEventListener("click", (e) => {
      e.stopPropagation();
      if (primary.disabled) return;
      _openLanePopup("primary");
    });
    if (secondary) secondary.addEventListener("click", (e) => {
      e.stopPropagation();
      if (secondary.disabled) return;
      if (_LV.prefPrimary === "FILL") return;
      _openLanePopup("secondary");
    });
    const popup = document.getElementById("lv-lane-popup");
    if (popup) {
      const lbl = document.getElementById("lv-lane-popup-label");
      // RM-1320: the label names the hovered lane, else the focused one,
      // so a keyboard user reads the lane name too, not only a mouse user.
      const showLabel = (cell) => {
        if (!lbl) return;
        if (cell) lbl.textContent = LANE_LABELS[cell.dataset.pref] || "-";
        else lbl.innerHTML = "&nbsp;";
      };
      const focusedCell = () => {
        const ae = document.activeElement;
        return (ae && popup.contains(ae) && ae.classList.contains("lobby-lane-popup-cell")) ? ae : null;
      };
      popup.querySelectorAll(".lobby-lane-popup-cell").forEach((cell) => {
        cell.addEventListener("mouseenter", () => showLabel(cell));
        cell.addEventListener("mouseleave", () => showLabel(focusedCell()));
        cell.addEventListener("focus", () => showLabel(cell));
        cell.addEventListener("blur", () => showLabel(null));
        cell.addEventListener("click", (e) => {
          e.stopPropagation();
          if (!_LV.activeSlot) return;
          _setLanePref(_LV.activeSlot, cell.dataset.pref);
        });
      });
      popup.addEventListener("click", (e) => e.stopPropagation());
      _holdFocusOnMenuChrome(popup);
      // RM-1320: Escape closes the popup through the one dispatcher
      // (escape_layers.js) and hands focus back to the slot's trigger.
      registerEscapeLayer({
        name: "lobby-lane-popup",
        el: () => popup,
        isOpen: () => !popup.classList.contains("hidden"),
        close: () => _closeLanePopup(true),
        dismiss: () => _closeLanePopup(false),
        scrollAway: () => _closeLanePopup("in-place"),
      });
      // RM-1320: keyboard focus leaving the popup (Tab past the last
      // cell, Shift+Tab off the first) closes it; moving between cells keeps
      // it open. A focusout with no related target (window blur, a click on
      // a non-focusable spot) is left to the outside-click / Escape closers.
      // No refocus: focus stays where Tab put it.
      popup.addEventListener("focusout", (e) => {
        const next = e.relatedTarget;
        if (!next || popup.contains(next)) return;
        if (!popup.classList.contains("hidden")) _closeLanePopup(false);
      });
    }
    // ---- Change Lobby Mode dropdown (Row 4) ----
    const modeTrigger = document.getElementById("lv-mode-trigger");
    const modeMenu    = document.getElementById("lv-mode-menu");
    if (modeTrigger && modeMenu) {
      // RM-1251 / RM-1252: every close goes through this helper. With
      // refocus set (Escape, an item pick) focus that was inside the menu
      // goes back to the trigger: hiding the menu would otherwise leave it
      // on a display:none item or drop it to <body>. The outside-click
      // closer passes no refocus, so it never steals focus from where the
      // click put it. "in-place" (a scroll carried the menu out of sight,
      // RM-1422) refocuses without scrolling the trigger into view.
      const closeModeMenu = (refocus) => {
        const hadFocus = modeMenu.contains(document.activeElement);
        modeMenu.classList.add("hidden");
        modeMenu.setAttribute("aria-hidden", "true");
        modeTrigger.setAttribute("aria-expanded", "false");
        if (refocus && hadFocus) {
          modeTrigger.focus(refocus === "in-place" ? { preventScroll: true } : undefined);
        }
      };
      // Escape closes the menu through the one dispatcher (escape_layers.js),
      // which consumes the press so zen survives it.
      registerEscapeLayer({
        name: "lobby-mode-menu",
        el: () => modeMenu,
        isOpen: () => !modeMenu.classList.contains("hidden"),
        close: () => closeModeMenu(true),
        dismiss: () => closeModeMenu(false),
        scrollAway: () => closeModeMenu("in-place"),
      });
      modeTrigger.addEventListener("click", (e) => {
        e.stopPropagation();
        const isOpen = !modeMenu.classList.contains("hidden");
        if (isOpen) {
          closeModeMenu(false);
        } else {
          // Highlight the current queue. S144-U-251: read the lobby through
          // _lobbyResolveLcu(), as the card above does, so under ?ui_mock=1
          // the menu marks the fixture's queue instead of Practice Tool
          // (qid 0 from an empty state.latest.lcu). Outside ui_mock it
          // returns the same state.latest.lcu object as before.
          const lcu = _lobbyResolveLcu();
          const lobby = lcu.lobby || null;
          const curQid = (lobby && lobby.queue_id) | 0;
          // S144-U-815: aria-current moves with .is-current, so the queue
          // in force is a state, not only a colour.
          modeMenu.querySelectorAll(".lq-mode-item").forEach((it) => {
            const isCur = parseInt(it.dataset.qid, 10) === curQid;
            it.classList.toggle("is-current", isCur);
            if (isCur) it.setAttribute("aria-current", "true");
            else it.removeAttribute("aria-current");
          });
          modeMenu.classList.remove("hidden");
          modeMenu.setAttribute("aria-hidden", "false");
          modeTrigger.setAttribute("aria-expanded", "true");
          // RM-1429: the menu hangs under its trigger, which at 1280x720
          // sits low enough that the menu's bottom 28 px (Ranked Flex among
          // them) opened past the view's bottom edge. Nearest scrolls only
          // as far as the menu needs, and runs before the RM-1422 arm so
          // the open's own scroll is part of the open.
          modeMenu.scrollIntoView({ block: "nearest", inline: "nearest" });
          armScrollAway("lobby-mode-menu");
        }
      });
      modeMenu.querySelectorAll(".lq-mode-item").forEach((item) => {
        item.addEventListener("click", (e) => {
          e.stopPropagation();
          const qid = parseInt(item.dataset.qid, 10);
          const special = item.dataset.special;
          if (special === "practice") {
            // Practice Tool: needs a different LCU command (customGameLobby
            // PRACTICETOOL). s234 (#89): surface failures via lcuPollResult
            // like the change_queue_type sibling below - the practice
            // create can fail (e.g. must leave a matchmade lobby first) and
            // the operator needs that error visible, not swallowed.
            lcuCmd({ cmd: "lobby.create_practice_tool" }).then((res) => {
              lcuPollResult(res && res.id, (r) => {
                if (r && r.ok === false)
                  _lvQueueChangeError("Practice Tool: " + (r.err || "failed"));
              });
            });
          } else if (qid > 0) {
            // s171: surface failures via lcuPollResult so non-leader
            // 400s and "already in matchmaking" rejections don't vanish.
            lcuCmd({ cmd: "change_queue_type", queue_id: qid }).then((res) => {
              lcuPollResult(res && res.id, (r) => {
                if (r && r.ok === false) _lvQueueChangeError(r.err);
              });
            });
          }
          closeModeMenu(true);
        });
      });
      // RM-1253: keyboard focus leaving the trigger + menu pair (Tab past
      // the last item, Shift+Tab off the trigger) closes the menu, so an
      // open dropdown never hangs over the party rows while the keyboard
      // user works elsewhere. Moving between the trigger and the items keeps
      // it open. A focusout with no related target (window blur, a click on
      // bare page) is left to the click / Escape closers. No refocus: focus
      // stays where Tab put it. Guard:
      // tests/snapshot_panels/test_lobby_mode_menu_focusout.py.
      const onModeFocusOut = (e) => {
        const next = e.relatedTarget;
        if (!next || next === modeTrigger || modeMenu.contains(next)) return;
        if (!modeMenu.classList.contains("hidden")) closeModeMenu(false);
      };
      modeTrigger.addEventListener("focusout", onModeFocusOut);
      modeMenu.addEventListener("focusout", onModeFocusOut);
      _holdFocusOnMenuChrome(modeMenu);
    }
    // ---- Mains tab toggle (YOUR MAINS / PARTY MAINS) ----
    const tabYou   = document.getElementById("lv-mc-tab-you");
    const tabParty = document.getElementById("lv-mc-tab-party");
    if (tabYou) tabYou.addEventListener("click", () => {
      _LV.mainsTab = "you";
      _renderMains();
    });
    if (tabParty) tabParty.addEventListener("click", () => {
      _LV.mainsTab = "party";
      _renderMains();
    });
    // S144-U-775: the arrow-key half of the roving tabindex (WAI-ARIA APG
    // tabs, horizontal, MANUAL activation, as the Post Game Review and
    // Build Insights strips): Left / Right move focus with wrap, Home / End
    // jump to the ends, Enter or Space (the native button click) selects.
    // Modified keys and Up / Down are left to the browser.
    const mcTabList = document.querySelector(".lv-mainchamps-tabs");
    if (mcTabList) mcTabList.addEventListener("keydown", (e) => {
      const tabs = Array.from(mcTabList.querySelectorAll(".lv-mc-tab"));
      const at = tabs.indexOf(e.target);
      if (at < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
      let next = -1;
      if (e.key === "ArrowRight") next = (at + 1) % tabs.length;
      else if (e.key === "ArrowLeft") next = (at - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") next = 0;
      else if (e.key === "End") next = tabs.length - 1;
      if (next < 0) return;
      e.preventDefault();
      tabs[next].focus();
    });
    // ---- Document click closes any open popup/dropdown ----
    // RM-1555: a click inside the mode menu (a section heading) is not an
    // outside click; the menu stays open, as the view menu and the lane popup
    // (which stops its own clicks) do. An item click stops propagation.
    document.addEventListener("click", (e) => {
      if (_LV.activeSlot) _closeLanePopup();
      if (modeMenu && !modeMenu.classList.contains("hidden")
          && !modeMenu.contains(e.target)) {
        modeMenu.classList.add("hidden");
        modeMenu.setAttribute("aria-hidden", "true");
        if (modeTrigger) modeTrigger.setAttribute("aria-expanded", "false");
      }
    });
  }
  function _lobbyViewRefresh() {
    const lcu = _lobbyResolveLcu();
    const lobby = lcu.lobby || null;
    const wn = document.getElementById("lv-window");
    // s162 v14: hide the sub-label entirely when the panel is healthy
    // ("live" was redundant noise next to "Pre-Game Lobby"). Show it
    // only on error/empty states so it always means something.
    if (wn) {
      if (lobby) {
        wn.textContent = "";
        wn.hidden = true;
        wn.classList.remove("is-error");
      } else {
        wn.textContent = "awaiting LCU lobby data feed";
        wn.hidden = false;
        wn.classList.add("is-error");
      }
    }

    // S144-U-909: the queue's name comes from the one table champ select,
    // the Replay list and the Active Match idle line read
    // (lib/queue_names.js), so 900 reads ARURF, 720 ARAM Clash and every
    // ARAM Mayhem variant ARAM Mayhem here too. The envelope's own
    // queue_name (lcu/snapshot_shape.py) is the fallback for an id the
    // table does not name (the TFT / Swarm queues).
    const qName = document.getElementById("lv-queue-name");
    if (qName) qName.textContent = lobby
      ? (queueName(lobby.queue_id) || lobby.queue_name
        || ("queue " + (lobby.queue_id || "?"))).toUpperCase()
      : "-";

    // s162 controls strip - populate from LCU when forwarded; fall back
    // to defaults (party Open, prefs greyed) when no data.
    // s214 (2026-05-15): strip stays visible on every queue so
    // Accept / Party / Cancel / Find Match work in ARAM + Arena.
    // The lane-pair below is the SR-only piece, hidden separately.
    const controls = document.getElementById("lv-queue-controls");
    const qid = (lobby && lobby.queue_id) | 0;
    if (controls) controls.classList.remove("hidden");
    const lanePair = controls && controls.querySelector(".lq-lane-pair");
    if (lanePair) {
      // s214: hide lane-pair when queue id isn't actively confirmed
      // SR. Pre-data (qid===0 / awaiting LCU feed) hides them too so
      // ARAM operators don't see Primary/Secondary placeholders.
      const showLanes = qid !== 0 && SR_QUEUE_IDS.has(qid);
      lanePair.classList.toggle("hidden", !showLanes);
    }
    // Party Open / Closed - LCU exposes lobby.party_type ("open" | "closed").
    // s209: only sync the toggle visual when (a) it's our first observation
    // of the LCU state, (b) the LCU value changed externally since the last
    // tick (lobby leader toggled it elsewhere), or (c) no operator click is
    // in-flight. Without this guard the 2s refresh races the click handler
    // and reverts every toggle within a single envelope cycle.
    const partyType = (lobby && (lobby.party_type || "").toLowerCase()) || "open";
    const partyToggle = document.getElementById("lv-party-toggle");
    const partyStateEl = document.getElementById("lv-party-toggle-state");
    if (partyToggle && partyStateEl) {
      const lcuChanged = (_LV.lastLcuPartyType != null
                          && _LV.lastLcuPartyType !== partyType);
      const firstSync = (_LV.lastLcuPartyType == null);
      if (!_LV.partyToggleInflight && (firstSync || lcuChanged)) {
        _LV.partyOpen = (partyType !== "closed");
        partyToggle.classList.remove("is-open", "is-closed", "is-disabled");
        partyToggle.classList.add(_LV.partyOpen ? "is-open" : "is-closed");
        partyStateEl.textContent = _LV.partyOpen ? "Open" : "Closed";
      }
      partyToggle.disabled = false;
      _LV.lastLcuPartyType = partyType;
    }
    // s162 v2: Auto Accept toggle - LCU exposes auto-accept on
    // lobby.local_member.auto_fill_protected_for_promos / etc., or via
    // /lol-matchmaking/v1/ready-check/auto-accept. Phase A: read from
    // _LV.autoAccept (operator-toggled). Phase B: read live state.
    const autoAccept = document.getElementById("lv-auto-accept");
    const autoAcceptStateEl = document.getElementById("lv-auto-accept-state");
    if (autoAccept && autoAcceptStateEl) {
      autoAccept.classList.remove("is-on", "is-off", "is-disabled");
      autoAccept.classList.add(_LV.autoAccept ? "is-on" : "is-off");
      autoAcceptStateEl.textContent = _LV.autoAccept ? "On" : "Off";
      autoAccept.disabled = false;
    }
    // Lane prefs from LCU (when forwarded). Shape:
    //   lobby.local_member.position_preferences = {
    //     first_preference, second_preference  // "TOP"|...|"FILL"|"UNSELECTED"
    //   }
    const lm = (lobby && (lobby.local_member || lobby.localMember)) || null;
    const prefs = lm && (lm.position_preferences || lm.positionPreferences) || null;
    if (prefs) {
      _LV.prefPrimary   = (prefs.first_preference  || prefs.firstPreference  || "UNSELECTED").toUpperCase();
      _LV.prefSecondary = (prefs.second_preference || prefs.secondPreference || "UNSELECTED").toUpperCase();
      _LV.needsPick = false;
    }
    _renderLanePref("primary",   _LV.prefPrimary,   !lobby);
    _renderLanePref("secondary", _LV.prefSecondary, !lobby);

    // s162 v2: Find Match always visible (2-line "Find" / "Match"),
    // gold pulse via .is-searching class when LCU reports searching.
    // Cancel Queue always visible too, disabled until searching. Both
    // buttons keep their static labels - visual state communicates
    // status (no inline status text).
    const find = document.getElementById("lv-find-match");
    const cancel = document.getElementById("lv-cancel-match");
    const searching = lobby && lobby.search_state === "Searching";
    const found = lobby && (lobby.search_state === "MatchFound" || lcu.phase === "ReadyCheck");
    // RM-1139: a search flip disables whichever of the pair holds
    // focus, which threw it to <body>. Hand it to the other button when
    // that one is enabled (Find -> Cancel on search start, Cancel -> Find
    // on search end); focus that was not on the pair is never moved.
    const focusWasFind = !!find && document.activeElement === find;
    const focusWasCancel = !!cancel && document.activeElement === cancel;
    if (find) {
      const enabled = !searching && !found;
      find.disabled = !enabled;
      find.classList.toggle("is-searching", !!searching);
      if (_lvFindHeld()) find.setAttribute("aria-disabled", "true");
      else find.removeAttribute("aria-disabled");
    }
    if (cancel) {
      // RM-1208: a queue pop (MatchFound / ReadyCheck) used to disable
      // BOTH buttons, so the handoff below had no enabled partner and
      // focus fell to <body>. During the pop Cancel Queue is held
      // aria-disabled instead (focusable, inert, reads as disabled), so
      // it keeps focus or takes it from Find Match.
      cancel.disabled = !searching && !found;
      if (found) cancel.setAttribute("aria-disabled", "true");
      else cancel.removeAttribute("aria-disabled");
    }
    if (focusWasFind && find.disabled && cancel && !cancel.disabled) {
      cancel.focus({ preventScroll: true });
    } else if (focusWasCancel && cancel.disabled && find && !find.disabled) {
      find.focus({ preventScroll: true });
    }

    // s162 v4: Party panel render. Solo (1 member) collapses YOU/LEADER
    // pips and shows just the IGN + copy. Party 2+ shows full IGN +
    // YOU/LEADER pips + rank / peak / most-played role + per-row
    // action pips (copy / promote / kick) right-aligned.
    _renderPartyMembers(lobby);
    _lvDuoCtl().update(lobby);

    // s162 v4: Your Mains / Party Mains panel - tab-switched.
    _renderMains();

    // s162 v5: panel repurposed to "My Top 8" (operator-curated short
    // list, server-backed at /api/top8).
    _renderTop8();
    _top8WireSearchOnce();
  }
  // ---- s162 v5 / s171 reworked: My Top 8 panel ----
  // s171: persistence moved from localStorage (origin-dependent, wiped
  // on Chrome cache-clear, drifts when hitting Legion under different
  // hostnames/IPs) to server-side at /api/top8 on Legion. The cache
  // hydrates from /api/top8 on first call; subsequent reads are sync
  // off the cache so the existing render path stays untouched. A change
  // shows at once and is sent by _top8Persist.
  const TOP8_KEY = "rc-top8-list";
  const TOP8_MAX = 8;
  // s170 wipe: riot_ids that came from sim fixtures.
  const _TOP8_FAKE_RIOT_IDS = new Set([
    "FrenLuvr#NA1",
    "Brawler#NA1",
    "SmurfLord#PRO",
    "WardBot#SUP",
    "CarryHarder#NA1",
    "SkillIssue#TT",
    "NoobieMcGee#NEW",
    "SamplePlayer Sock#NA1",
  ]);
  // In-memory cache hydrated from /api/top8. Starts uninitialized so
  // the first _top8Load() triggers a fetch + re-render once landed.
  // S144-U-1108: cache stays null until an answer with a list in it lands;
  // failedAt is the clock ms of a read that brought none (0 = none failed).
  // POST /api/top8 replaces the whole list, so a list that was not read must
  // never pass for an empty one.
  // S144-U-1112: saving = a save is out; unsent = the list changed while it
  // was; saveFailed = the newest list is not on the server yet.
  const _TOP8 = { cache: null, hydrating: false, hydrateP: null, failedAt: 0,
                  saving: false, unsent: false, saveFailed: false, retry: 0 };
  const _TOP8_RETRY_MS = 15 * 1000;
  // S144-U-798 (b): the ?ui_mock=1 page's Top 8 is lobby.json "top8", in
  // the row shape /api/top8 serves. A page-local copy: reorder / tag / add /
  // remove edit it in place, and _top8Save never sends it to /api/top8 or
  // localStorage, so mock rows cannot reach the operator's real list.
  const _TOP8_MOCK = { list: null };
  function _top8MockList() {
    if (!_lobbyIsMock()) return null;
    if (_TOP8_MOCK.list) return _TOP8_MOCK.list;
    _lobbyResolveLcu();   // fires the lobby.json load on first call
    if (_lobbyMockData && Array.isArray(_lobbyMockData.top8)) {
      _TOP8_MOCK.list = JSON.parse(JSON.stringify(_lobbyMockData.top8));
      return _TOP8_MOCK.list;
    }
    // Still loading: paint the empty slots, ask nothing (the lobby.json
    // load re-fires the lobby refresh). Settled with no top8: the live path.
    return _lobbyMockSettled ? null : [];
  }
  function _top8IsMockList(list) {
    return _lobbyIsMock() && (list === _TOP8_MOCK.list || !_lobbyMockSettled);
  }
  function _top8Hydrate(onReady) {
    if (_TOP8.cache != null) { onReady && onReady(_TOP8.cache); return; }
    if (_TOP8.hydrating) {
      if (onReady) _TOP8.hydrateP.then(onReady);
      return;
    }
    _TOP8.hydrating = true;
    _TOP8.hydrateP = fetch("/api/top8", { cache: "no-store",
                                          signal: AbortSignal.timeout(10000) })
      .then((r) => r.ok ? r.json() : releaseBody(r))
      .then((data) => {
        if (!data || !Array.isArray(data.entries)) throw new Error("no Top 8 list");
        let entries = data.entries;
        let migrated = false;
        // Migration: if server is empty but localStorage has entries
        // from a pre-s171 dashboard session, push them up so the
        // operator doesn't lose their Top 8 across the upgrade.
        if (entries.length === 0) {
          try {
            const raw = localStorage.getItem(TOP8_KEY);
            if (raw) {
              const arr = JSON.parse(raw);
              if (Array.isArray(arr) && arr.length) {
                entries = arr.filter((e) => {
                  const rid = e && (e.riot_id || e.summoner_name);
                  return !(rid && _TOP8_FAKE_RIOT_IDS.has(rid));
                });
                migrated = entries.length > 0;
              }
            }
          } catch (_) {}
        }
        _TOP8.cache = entries;
        _TOP8.hydrating = false;
        _TOP8.failedAt = 0;
        if (migrated) _top8Persist();
        return entries;
      })
      .catch(() => {
        // Asked again by the next refresh after _TOP8_RETRY_MS, or by an add.
        _TOP8.failedAt = Date.now();
        _TOP8.hydrating = false;
        return null;
      });
    if (onReady) _TOP8.hydrateP.then(onReady);
  }
  // S144-U-1112: send the page's list. One save at a time, so an older list
  // is never written last, and an answer to an older list replaces nothing. A
  // save that fails is sent again after _TOP8_RETRY_MS, or with the next change.
  function _top8Persist() {
    clearTimeout(_TOP8.retry);
    _TOP8.unsent = _TOP8.saving;
    if (_TOP8.saving) return;
    _TOP8.saving = true;
    fetch("/api/top8", {
      method: "POST", cache: "no-store", signal: AbortSignal.timeout(10000),
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ entries: _TOP8.cache }),
    })
      .then((r) => r.ok ? r.json() : releaseBody(r))
      .then((data) => {
        if (!data || !Array.isArray(data.entries)) throw new Error("Top 8 not saved");
        if (!_TOP8.unsent) _TOP8.cache = data.entries;
        return false;
      })
      .catch(() => true)
      .then((failed) => {
        _TOP8.saving = false;
        _TOP8.saveFailed = failed;
        if (_TOP8.unsent) _top8Persist();
        else if (failed) _TOP8.retry = setTimeout(_top8Persist, _TOP8_RETRY_MS);
        _renderTop8();
      });
  }
  function _top8Load() {
    // s162 v5: sim fixtures can pre-populate via lcu.top8 - fixture
    // wins so dev preview renders without polluting persisted state.
    const lcu = (state.latest && state.latest.lcu) || {};
    if (Array.isArray(lcu.top8)) return lcu.top8;
    const mockList = _top8MockList();
    if (mockList) return mockList;
    // s171: cache-first; hydrate async on cache miss and let the next
    // _renderTop8 tick land the real list (caller fires render again
    // when the promise resolves).
    if (_TOP8.cache == null) {
      if (!_TOP8.hydrating
          && (!_TOP8.failedAt || Date.now() - _TOP8.failedAt >= _TOP8_RETRY_MS)) {
        _top8Hydrate(() => { try { _renderTop8(); } catch (_) {} });
      }
      return [];
    }
    return _TOP8.cache;
  }
  function _top8Save(list) {
    // S144-U-798 (b): the mock list was edited in place; it goes nowhere.
    if (_top8IsMockList(list)) return;
    _TOP8.cache = Array.isArray(list) ? list : [];
    _top8Persist();
    // s171 backup: also write the localStorage copy so a temporarily
    // dead /api/top8 (RC restart, etc.) still has a fallback the next
    // time the server is up + migrate-on-empty re-pushes.
    try { localStorage.setItem(TOP8_KEY, JSON.stringify(_TOP8.cache)); } catch (_) {}
  }
  function _top8FormatRank(rank) {
    if (!rank || !rank.tier) return "Unranked";
    const div = rank.division ? " " + rank.division : "";
    const lp  = rank.lp != null ? ` ${rank.lp} LP` : "";
    return `${rank.tier}${div}${lp}`;
  }
  // RM-326: signature over every field _renderTop8 reads, including the
  // in-party tint (partyKeys) and the end-slot disabled states, which are
  // positional and therefore already implied by the fixed-length layout.
  function _top8Sig(list, partyKeys) {
    const parts = ["N" + list.length];
    for (let i = 0; i < TOP8_MAX; i++) {
      const e = list[i];
      if (!e) { parts.push(""); continue; }
      const rank = e.rank || {};
      parts.push([
        e.riot_id || "", e.summoner_name || "",
        e.games_with_me == null ? "" : e.games_with_me,
        e.preferred_role || "",
        rank.tier || "", rank.division || "",
        rank.lp == null ? "" : rank.lp,
        e.summoner_level == null ? "" : e.summoner_level,
        e.level == null ? "" : e.level,
        e.user_tag || "",
        e.is_online ? 1 : 0,
        (partyKeys.has(e.riot_id) || partyKeys.has(e.summoner_name)) ? 1 : 0,
      ].join("~"));
    }
    return parts.join("|");
  }
  // RM-327: after a reorder the moved entry sits at a NEW index, and the
  // button that moved it was destroyed by the re-render. Put focus on the
  // control that governs the entry at its new home, so a repeat
  // activation keeps walking the SAME entry instead of grabbing whatever
  // slid into the old slot and swapping it straight back. Falls back to
  // the sibling direction (then invite) when the entry has landed on an
  // end slot where this direction is disabled, so the operator is never
  // dumped to <body>.
  function _top8FocusAction(action, idx) {
    const ul = document.getElementById("lv-top8-list");
    if (!ul) return;
    const row = ul.querySelector('.lv-top8-row[data-idx="' + idx + '"]');
    if (!row) return;
    let btn = row.querySelector('[data-action="' + action + '"]');
    if (!btn || btn.disabled) {
      const alt = (action === "up") ? "down" : "up";
      const altBtn = row.querySelector('[data-action="' + alt + '"]');
      btn = (altBtn && !altBtn.disabled)
        ? altBtn : row.querySelector('[data-action="invite"]');
    }
    if (btn && !btn.disabled) { try { btn.focus(); } catch (_) {} }
  }
  // S144-U-1107: true while there is no Top 8 list to show yet.
  function _top8Waiting() {
    const lcu = (state.latest && state.latest.lcu) || {};
    if (Array.isArray(lcu.top8)) return false;
    if (_lobbyIsMock() && (_TOP8_MOCK.list || !_lobbyMockSettled)) {
      return !_TOP8_MOCK.list;
    }
    return _TOP8.cache == null;
  }
  function _renderTop8() {
    const list = _top8Load();
    const waiting = _top8Waiting();
    const ul = document.getElementById("lv-top8-list");
    if (!ul) return;
    const saveState = document.getElementById("lv-top8-save-state");
    const saveSays = _TOP8.saveFailed ? "not saved yet" : "";
    if (saveState.textContent !== saveSays) saveState.textContent = saveSays;
    // s162 v5: which Top 8 entries are currently in the party?
    // S144-U-798 (b): through _lobbyResolveLcu, so the ?ui_mock=1 page
    // matches the Top 8 against the party it paints (lobby.json).
    const lcuOuter = _lobbyResolveLcu();
    const partyMembers = (lcuOuter.lobby && Array.isArray(lcuOuter.lobby.members))
      ? lcuOuter.lobby.members : [];
    const partyKeys = new Set();
    partyMembers.forEach((m) => {
      if (m.riot_id) partyKeys.add(m.riot_id);
      if (m.summoner_name) partyKeys.add(m.summoner_name);
    });
    // RM-326: idempotent render gate (same pattern as the party list).
    // Skipping the rebuild also skips _wireTop8Actions below, which is
    // load-bearing: re-wiring surviving nodes would stack a duplicate
    // click listener on every button on every 2s tick.
    const says = !waiting ? ""
      : (_TOP8.failedAt ? "My Top 8 unavailable right now." : "loading...");
    const _t8Sig = says + _top8Sig(list, partyKeys);
    if (ul.dataset.lvTop8Sig === _t8Sig) return;
    ul.dataset.lvTop8Sig = _t8Sig;
    const _t8Focus = _lvFocusToken(ul);
    ul.innerHTML = "";
    for (let i = 0; i < TOP8_MAX; i++) {
      const entry = list[i];
      const li = document.createElement("li");
      if (entry) {
        const inParty = partyKeys.has(entry.riot_id) || partyKeys.has(entry.summoner_name);
        const isOnline = !!entry.is_online;
        // s162 v7: offline rows get a soft red tint via .is-offline.
        // is-in-party tint takes precedence - being in your party
        // implies online.
        let cls = "lv-top8-row";
        if (inParty) cls += " is-in-party";
        else if (!isOnline) cls += " is-offline";
        li.className = cls;
        li.dataset.idx = String(i);
        // s162 v10: per-member color-idx removed - single green hue
        // mirrors PARTY panel's .is-top8-mate.
        const fullId = entry.riot_id || entry.summoner_name || "-";
        const name = String(fullId).split("#")[0];
        const games = entry.games_with_me != null ? `${entry.games_with_me} G` : "-";
        const role  = _roleShort(entry.preferred_role);
        const rankTxt = _top8FormatRank(entry.rank);
        // s162 v9: extend Party-panel rank tier color coding (.lv-rank-*)
        // to the Top 8 rank cell. _rankClass() returns "lv-rank-iron"
        // etc., or "lv-rank-unranked" when no tier.
        const rankCls = _rankClass(entry.rank ? entry.rank.tier : null);
        // s162 v16: when an entry is unranked, mirror the PARTY panel's
        // empty fallback ("LVL ### : Unranked") rather than a plain
        // "Unranked" pill - gives a consistent treatment across the
        // two panels and surfaces summoner_level when LCU forwards it.
        const isUnranked = !entry.rank || !entry.rank.tier;
        let rankCellHtml;
        if (isUnranked) {
          const lvl = (entry.summoner_level != null) ? entry.summoner_level
                    : (entry.level != null ? entry.level : "-");
          rankCellHtml = `<span class="lv-top8-rank-empty">LVL ${lvl} : Unranked</span>`;
        } else {
          rankCellHtml = `<span class="lv-top8-rank-pip ${rankCls}">${rankTxt}</span>`;
        }
        const tag   = entry.user_tag || "+ tag";
        // S144-U-353: the tag button names the member whose tag it edits,
        // starting with the tag it shows (WCAG 2.5.3); untagged rows read
        // "Add tag for <name>" instead of one shared "+ tag".
        const tagLabel = entry.user_tag
          ? `${entry.user_tag}, edit tag for ${name}`
          : `Add tag for ${name}`;
        const dotCls   = isOnline ? "lv-top8-dot-on" : "lv-top8-dot-off";
        const dotTitle = isOnline ? "Online" : "Offline";
        li.innerHTML = (
          `<span class="lv-top8-cell lv-top8-name" title="${escapeHtml(fullId)}">${escapeHtml(name)}</span>` +
          `<span class="lv-top8-cell lv-top8-games">${games}</span>` +
          `<span class="lv-top8-cell lv-top8-role">${role}</span>` +
          `<span class="lv-top8-cell lv-top8-rank">${rankCellHtml}</span>` +
          // RM-980: a real <button> (was a click-only <span>, tabIndex -1),
          // so the tag is keyboard-reachable; the inner span carries the
          // ellipsis so the button can stay overflow:visible for its overlay.
          `<button type="button" class="lv-top8-cell lv-top8-tag" data-action="edit-tag" data-idx="${i}" title="Click to edit tag" aria-label="${escapeHtml(tagLabel)}"><span class="lv-top8-tag-text">${escapeHtml(tag)}</span></button>` +
          // S144-U-354: the dot is the row's only online / offline word, so
          // it is a named image (the title alone left it out of the tree).
          `<span class="lv-top8-dot ${dotCls}" role="img" aria-label="${dotTitle}" title="${dotTitle}"></span>` +
          `<button type="button" class="lv-member-action" data-action="invite" data-idx="${i}" title="Invite to lobby" aria-label="Invite ${escapeHtml(name)} to lobby">&#x2795;</button>` +
          '<span class="lv-top8-reorder">' +
            `<button type="button" class="lv-top8-reorder-btn" data-action="up"   data-idx="${i}" ${i === 0 ? "disabled" : ""} title="Move up" aria-label="Move ${escapeHtml(name)} up">&#x25B2;</button>` +
            `<button type="button" class="lv-top8-reorder-btn" data-action="down" data-idx="${i}" ${i >= list.length - 1 ? "disabled" : ""} title="Move down" aria-label="Move ${escapeHtml(name)} down">&#x25BC;</button>` +
          '</span>' +
          `<button type="button" class="lv-member-action" data-action="remove" data-idx="${i}" title="Remove from Top 8" aria-label="Remove ${escapeHtml(name)} from Top 8">&#x2715;</button>`
        );
      } else {
        li.className = "lv-top8-row is-placeholder";
        li.innerHTML = (
          '<span class="lv-top8-cell">-</span>' +
          '<span class="lv-top8-cell">-</span>' +
          '<span class="lv-top8-cell">-</span>' +
          '<span class="lv-top8-cell">-</span>' +
          '<span class="lv-top8-cell">-</span>' +
          '<span class="lv-top8-dot lv-top8-dot-off" role="img" aria-label="Empty slot" title="Empty slot"></span>' +
          '<span class="lv-top8-spacer-reorder"></span>' +
          '<span class="lv-top8-spacer-reorder"></span>' +
          '<span class="lv-top8-spacer-remove"></span>'
        );
      }
      ul.appendChild(li);
    }
    if (says) ul.insertAdjacentHTML("beforeend", _lvDueHtml(says));
    _wireTop8Actions();
    // RM-326: carry focus across the rebuild. A reorder overrides this
    // immediately afterwards via _top8FocusAction (RM-327), because the
    // moved entry's control lives at a different data-idx than the one
    // that was focused.
    _lvRestoreFocus(ul, _t8Focus);
  }
  function _wireTop8Actions() {
    const ul = document.getElementById("lv-top8-list");
    if (!ul) return;
    ul.querySelectorAll("[data-action]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const action = btn.dataset.action;
        const idx = parseInt(btn.dataset.idx, 10);
        const list = _top8Load();
        if (action === "edit-tag") {
          const cur = (list[idx] && list[idx].user_tag) || "";
          const next = window.prompt(`User tag for ${list[idx]?.riot_id || "this entry"}:`, cur);
          if (next == null) return;
          list[idx].user_tag = next.trim();
          _top8Save(list);
          _renderTop8();
          return;
        }
        if (action === "remove") {
          const target = list[idx];
          if (!target) return;
          if (!window.confirm(`Remove ${target.riot_id || target.summoner_name} from your Top 8?`)) return;
          list.splice(idx, 1);
          _top8Save(list);
          _renderTop8();
          return;
        }
        if (action === "up" && idx > 0) {
          [list[idx - 1], list[idx]] = [list[idx], list[idx - 1]];
          _top8Save(list);
          _renderTop8();
          // RM-327: follow the moved entry to its new index.
          _top8FocusAction("up", idx - 1);
          return;
        }
        if (action === "down" && idx < list.length - 1) {
          [list[idx + 1], list[idx]] = [list[idx], list[idx + 1]];
          _top8Save(list);
          _renderTop8();
          // RM-327: follow the moved entry to its new index.
          _top8FocusAction("down", idx + 1);
          return;
        }
        if (action === "invite") {
          const target = list[idx];
          if (!target) return;
          const label = target.riot_id || target.summoner_name;
          // S144-U-798 (b): a mock row is a synthetic player; never send
          // the live client an invite for one (an alert, as the add row's
          // duplicate check uses).
          if (_top8IsMockList(list)) {
            window.alert(`Mock data: invite to ${label} not sent.`);
            return;
          }
          if (!window.confirm(`Invite ${label} to lobby?`)) return;
          // s171: actually push the invite. Falls back to summoner_id
          // when the entry was added with a numeric id rather than
          // a riot_id ("Name#TAG").
          lcuCmd({ cmd: "lobby.invite_player",
                   riot_id: target.riot_id || "",
                   summoner_id: target.summoner_id || target.summonerId || 0 }).then((res) => {
            lcuPollResult(res && res.id, (r) => {
              if (r && r.ok === false) _lvQueueChangeError(`Invite ${label}: ${r.err || "failed"}`);
            });
          });
          return;
        }
      });
    });
  }
  function _top8WireSearchOnce() {
    if (window.__top8SearchWired) return;
    window.__top8SearchWired = true;
    const input = document.getElementById("lv-top8-search-input");
    const addBtn = document.getElementById("lv-top8-search-add");
    if (!input || !addBtn) return;
    let addWaits = false;
    function tryAdd() {
      const raw = (input.value || "").trim();
      if (!raw) return;
      const list = _top8Load();
      if (_top8Waiting()) {
        // S144-U-1108: a save replaces the whole list, so the add waits for
        // the saved one to be read.
        if (addWaits || (_lobbyIsMock() && !_lobbyMockSettled)) return;
        addWaits = true;
        _top8Hydrate(() => {
          addWaits = false;
          _renderTop8();
          if (_TOP8.cache != null) { tryAdd(); return; }
          window.alert(`Your Top 8 could not be read, so ${raw} was not added. Try again.`);
        });
        return;
      }
      // Reject duplicates by riot_id / summoner_name
      const exists = list.some((e) => (e.riot_id || e.summoner_name) === raw);
      if (exists) {
        window.alert(`${raw} is already in your Top 8.`);
        return;
      }
      // 9th-add gate
      if (list.length >= TOP8_MAX) {
        const names = list.map((e, i) => `${i + 1}. ${e.riot_id || e.summoner_name}`).join("\n");
        const choice = window.prompt(
          `You need to remove someone from your Top 8, who will it be?\n\n${names}\n\nEnter the number 1-${TOP8_MAX} to remove, or cancel.`,
          ""
        );
        if (choice == null) return;
        const n = parseInt(choice, 10);
        if (!(n >= 1 && n <= TOP8_MAX)) {
          window.alert("Invalid selection. Add cancelled.");
          return;
        }
        list.splice(n - 1, 1);
      }
      // Append (oldest stays at top per add-time sort)
      list.push({
        riot_id: raw,
        summoner_name: raw.split("#")[0],
        added_at: Date.now(),
        user_tag: "",
        is_online: false,        // Phase B: pull from LCU
        games_with_me: null,
        preferred_role: null,
        rank: null,
      });
      _top8Save(list);
      input.value = "";
      _renderTop8();
    }
    addBtn.addEventListener("click", (e) => { e.stopPropagation(); tryAdd(); });
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") tryAdd(); });
  }
  // Trigger a refresh of view-lobby on every state envelope when it's
  // the active view (so members/queue update without a manual nav).
  function _maybeRefreshLobbyView() {
    if (_VIEW.current === "lobby") _lobbyViewRefresh();
  }
  // s162 (2026-05-10): orchestration wrapper for LCU envelopes. Every
  // path that receives an lcu snapshot (SSE /api/state-stream, HTTP
  // /api/state fallback, FakeSocket lcu replay in sim mode) calls this
  // instead of handleChampSelect directly. Reason: handleChampSelect
  // lives in panels/champ_select.js where renderLobbyPanel / etc. are
  // out of scope. Calling them from there throws ReferenceError ->
  // silently caught by upstream try/catch -> lobby view never refreshes.
  // This wrapper runs in main.js's module scope where all the cross-
  // cutting renders ARE defined.
  function handleLcuEnvelope(lcu) {
    handleChampSelect(lcu);     // champ-select overlay + state.latest.lcu cache
    // RM-1211: the pre-game ADAPTATION fetch. handleChampSelect used to
    // call fetchAdaptation itself, which is out of its scope - a
    // ReferenceError that skipped every line below once a champion was
    // picked. fetchAdaptation is async and never throws synchronously.
    const _adapt = csAdaptationRequest(lcu, CHAMPS);
    if (_adapt) fetchAdaptation(_adapt.champion, _adapt.modeTag, _adapt.enemies);
    _syncAutoAcceptFromConfig(lcu);  // reflect agent CONFIG -> both controls
    renderHomePanel(lcu);       // home-view phase chip
    _viewResolveAndApply(lcu);  // re-derive view based on new phase
    try { syncTftReview(state.latest); syncTftLobby(_VIEW.current, state.latest); } catch (_) {}  // RM-2242
    _maybeRefreshLobbyView();   // re-render view-lobby if it's the active surface
    if (_VIEW.current === "champ-select") renderChampSelectView(_csResolveLcu(lcu));  // s164
  }

  // -- Auto Accept (saved-preference-backed, lobby <-> settings synced) ---
  // RM-1222: source of truth is the SAVED preference,
  // data/auto_accept_pref.json, written by POST /api/lcu/auto-accept. RC's
  // in-process ready-check loop reads it before every accept, and the LCU
  // agent seeds its CONFIG from it at boot and re-reads it every tick, so
  // state.lcu.config.auto_accept (what both controls render) shows the
  // saved choice. The lobby Auto Accept toggle and the Settings "Auto
  // Accept" checkbox are two views of the same flag, synced both ways.
  // localStorage rc-lobby-auto-accept is only an instant-paint mirror for
  // the gap before the first state envelope.
  function _syncAutoAcceptUI() {
    const on = !!_LV.autoAccept;
    const lt = document.getElementById("lv-auto-accept");
    const ls = document.getElementById("lv-auto-accept-state");
    if (lt) { lt.classList.remove("is-on", "is-off"); lt.classList.add(on ? "is-on" : "is-off"); }
    if (ls) ls.textContent = on ? "On" : "Off";
    const sc = document.getElementById("set-lobby-auto-accept");
    if (sc) sc.checked = on;
  }
  function _syncAutoAcceptFromConfig(lcu) {
    try {
      const cfg = (lcu && lcu.config)
                || (state.latest && state.latest.lcu && state.latest.lcu.config)
                || {};
      if (!_LV.autoAcceptInflight && typeof cfg.auto_accept === "boolean") {
        _LV.autoAccept = cfg.auto_accept;
        try { localStorage.setItem("rc-lobby-auto-accept", cfg.auto_accept ? "1" : "0"); } catch (_) {}
      }
      _syncAutoAcceptUI();
    } catch (_) {}
  }
  // RM-1222: SAVE FIRST. The click paints the new state under the inflight
  // guard, then saves; only a landed save is mirrored and pushed to the
  // agent (set_config, which only makes it take effect before the agent's
  // next preference read). A failed or unreachable save puts the previous
  // state back on both controls and says so - the control never shows a
  // choice that was not stored. _LV.autoAcceptSeq drops the answer to an
  // older click once a newer one is in flight.
  function _setAutoAccept(nextOn) {
    nextOn = !!nextOn;
    const prevOn = !!_LV.autoAccept;
    const seq = (_LV.autoAcceptSeq = (_LV.autoAcceptSeq || 0) + 1);
    _LV.autoAccept = nextOn;
    _LV.autoAcceptInflight = true;   // guard the save + envelope round-trip
    _syncAutoAcceptUI();
    _saveAutoAcceptPref(nextOn).then((saved) => {
      if (seq !== _LV.autoAcceptSeq) return;
      if (!saved) {
        _LV.autoAccept = prevOn;
        _LV.autoAcceptInflight = false;
        _syncAutoAcceptUI();
        _autoAcceptSaveFailed();
        return;
      }
      try { localStorage.setItem("rc-lobby-auto-accept", nextOn ? "1" : "0"); } catch (_) {}
      try {
        Promise.resolve(lcuCmd({ cmd: "set_config", auto_accept: nextOn })).then((res) => {
          if (typeof lcuPollResult === "function") {
            lcuPollResult(res && res.id, () => { _LV.autoAcceptInflight = false; });
          } else {
            _LV.autoAcceptInflight = false;
          }
        }, () => { _LV.autoAcceptInflight = false; });
      } catch (_) { _LV.autoAcceptInflight = false; }
    });
  }
  // POST the choice to /api/lcu/auto-accept (core.auto_accept_pref).
  // Resolves true only for a 200 whose body echoes the stored choice;
  // never rejects. PKG-6 WA7: a gated control endpoint - send the token.
  function _saveAutoAcceptPref(nextOn) {
    try {
      let tok = null;
      try { tok = localStorage.getItem("rc_dash_token"); } catch (_) {}
      return fetch("/api/lcu/auto-accept", {
        method: "POST", cache: "no-store",
        headers: { "Content-Type": "application/json", ...(tok ? { "X-RC-Token": tok } : {}) },
        body: JSON.stringify({ enabled: nextOn }),
      }).then((r) => (r && r.ok ? r.json() : releaseBody(r)))
        .then((j) => !!(j && j.ok === true && j.enabled === nextOn))
        .catch(() => false);
    } catch (_) { return Promise.resolve(false); }
  }
  // Save-failure notice. A fixed toast, not the controls' own text: both
  // controls re-render from _LV on every envelope and would overwrite it.
  // role=status announces it politely; the raw error stays server-side.
  function _autoAcceptSaveFailed() {
    try {
      let t = document.getElementById("auto-accept-save-toast");
      if (!t) {
        t = document.createElement("div");
        t.id = "auto-accept-save-toast";
        t.className = "rebuild-toast is-bad";
        t.setAttribute("role", "status");
        document.body.appendChild(t);
      }
      t.textContent = "Auto Accept not saved - try again";
      t.classList.add("show");
      clearTimeout(t._hideT);
      t._hideT = setTimeout(() => t.classList.remove("show"), 5000);
    } catch (_) {}
    console.warn("[lobby] auto-accept preference was not saved");
  }
  // Settings-page Auto Accept checkbox listener. Wired from the
  // settings-view show hook (guaranteed to run when the operator opens
  // Settings, even if they never visited the lobby view this session).
  // R30 page-9 design review: settings quick-filter. Shows only the cards
  // whose head or any row text contains the query (case-insensitive); empty
  // restores all. Pure client-side DOM toggle over the static cards.
  let _settingsFilterWired = false;
  function _settingsFilterWireOnce() {
    if (_settingsFilterWired) return;
    const inp = document.getElementById("settings-filter-input");
    if (!inp) return;
    _settingsFilterWired = true;
    inp.addEventListener("input", () => _settingsApplyFilter(inp.value));
  }
  function _settingsApplyFilter(q) {
    const query = (q || "").trim().toLowerCase();
    const body = document.getElementById("settings-body");
    if (!body) return;
    const cards = body.querySelectorAll(".settings-card");
    let shown = 0;
    cards.forEach((card) => {
      const match = !query || (card.textContent || "").toLowerCase().includes(query);
      card.hidden = !match;
      if (match) shown += 1;
    });
    const cnt = document.getElementById("settings-filter-count");
    if (cnt) cnt.textContent = query ? `${shown} card${shown === 1 ? "" : "s"}` : "";
  }
  function _settingsLobbyWireOnce() {
    if (_LV.settingsLobbyWired) return;
    _LV.settingsLobbyWired = true;
    const sc = document.getElementById("set-lobby-auto-accept");
    if (sc) sc.addEventListener("change", () => { _setAutoAccept(!!sc.checked); });
  }

  // -- Lobby overlay (2026-04-26) - REMOVED E11 ------------------------
  // The superseded inline #lobby-overlay "current lobby" card (and its
  // renderLobbyPanel / _renderLobbyMembers / _setLobbyStatus /
  // _wireLobbyButtonsOnce cluster) was deleted in the E11 lobby QA slice.
  // The dedicated #view-lobby surface (rendered by _lobbyViewRefresh) is
  // the sole lobby view now. Party-size shape lives on lcu.lobby.
  // Pull /api/env periodically so the adaptation flag, warm indicator,
  // and latency footer stay in sync. Refresh every 15s in the background.
  // S144-U-652: this fired a bare fetch with no timeout and no latch, so a
  // hung ask stayed pending for good while every 15 s tick started another
  // behind it; a non-200 answer was read as an empty env and painted
  // "0 (hints NOT wired)", a cold dot, "latency -" and "analyze idle" as if
  // current; and a hung or unparseable answer only repainted the flag, so
  // the footers and the "refreshing" notice kept the last good values. Now
  // the ask (and its body read) is aborted after ENV_POLL_TIMEOUT_MS, one
  // ask is out at a time (a call while one is out is skipped; the next tick
  // catches up), and a failed, hung or non-object answer paints
  // paintEnvUnavailable until the next answer repaints every field. Its own
  // constant: STATE_POLL_TIMEOUT_MS is declared below this first call.
  // The latency / analyze / notice separators are " - " (were U+00B7; the
  // precommit gate refuses the glyph on the re-indented lines).
  const ENV_POLL_TIMEOUT_MS = 8000;
  let askingEnv = false;
  function paintEnvUnavailable() {
    AD.flagVal.textContent = "?";
    AD.flagVal.className = "";
    const warmEl = document.getElementById("warm-indicator");
    if (warmEl) {
      warmEl.classList.remove("warm", "pending");
      warmEl.title = "status unavailable - retrying";
    }
    if (LAT.footer) {
      LAT.footer.textContent = "latency ?";
      LAT.footer.classList.remove("slow", "severe");
    }
    if (ANLZ.footer) {
      ANLZ.footer.textContent = "analyze ?";
      ANLZ.footer.classList.remove("pending", "running");
    }
    const adaptNotice = document.getElementById("adapt-notice");
    if (adaptNotice) {
      adaptNotice.classList.remove("pending", "running");
      adaptNotice.classList.add("hidden");
    }
  }
  async function refreshEnv() {
    if (askingEnv) return;
    askingEnv = true;
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), ENV_POLL_TIMEOUT_MS)
                      : null;
    let env;
    try {
      const resp = await fetch("/api/env", ctl ? { signal: ctl.signal } : undefined)
        .then(releaseUnlessOk);  // RM-2174
      if (!resp.ok) { paintEnvUnavailable(); return; }
      env = await resp.json();
    } catch (_e) {
      paintEnvUnavailable();
      return;
    } finally {
      if (timer) clearTimeout(timer);
      askingEnv = false;
    }
    if (!env || typeof env !== "object" || Array.isArray(env)) {
      paintEnvUnavailable();
      return;
    }
    try {
      const v = env.RC_COACH_ADAPTATION || "";
      AD.flagVal.textContent = v === "1" ? "1 (coaches using hints)" : "0 (hints NOT wired)";
      AD.flagVal.className = v === "1" ? "on" : "";
      const warmInfo = env.warm_agent7 || {};
      const warmEl = document.getElementById("warm-indicator");
      if (warmEl) {
        warmEl.classList.remove("warm", "pending");
        if (warmInfo.warm) warmEl.classList.add("warm");
        const turns = warmInfo.turns || 0;
        const idle = warmInfo.idle_sec;
        warmEl.title = warmInfo.warm
          ? `warm - ${turns} turn(s), idle ${idle}s`
          : "cold (first send will warm)";
      }
      // Latency footer
      const lat = env.input_latency || {};
      if (LAT.footer) {
        if (lat.n && lat.avg_ms != null) {
          LAT.footer.textContent = `latency avg ${Math.round(lat.avg_ms)}ms - p95 ${Math.round(lat.p95_ms)}ms - n=${lat.n}`;
          LAT.footer.classList.remove("slow", "severe");
          if (lat.avg_ms >= 2500) LAT.footer.classList.add("severe");
          else if (lat.avg_ms >= 1500) LAT.footer.classList.add("slow");
        } else {
          LAT.footer.textContent = "latency -";
          LAT.footer.classList.remove("slow", "severe");
        }
      }
      // Auto-analyze status footer + adaptation panel notice
      const az = env.auto_analyze || {};
      const adaptNotice = document.getElementById("adapt-notice");
      if (ANLZ.footer) {
        ANLZ.footer.classList.remove("pending", "running");
        if (az.state === "running") {
          ANLZ.footer.classList.add("running");
          const s = Math.round(az.running_sec || 0);
          ANLZ.footer.textContent = `analyze running (${s}s)`;
        } else if (az.state === "pending") {
          ANLZ.footer.classList.add("pending");
          const r = Math.max(0, Math.round(az.fires_in_sec || 0));
          const mm = Math.floor(r / 60);
          const ss = String(r % 60).padStart(2, "0");
          ANLZ.footer.textContent = `analyze in ${mm}:${ss}`;
        } else {
          const ago = az.last_run_ago_sec;
          if (ago != null) {
            const mm = Math.floor(ago / 60);
            const ss = String(Math.round(ago % 60)).padStart(2, "0");
            const summ = az.last_summary || {};
            const champs = summ.champion_buckets;
            ANLZ.footer.textContent = champs != null
              ? `analyze idle - last ${mm}:${ss} ago - ${champs} buckets`
              : `analyze idle - last ${mm}:${ss} ago`;
          } else {
            ANLZ.footer.textContent = "analyze idle";
          }
        }
      }
      if (adaptNotice) {
        adaptNotice.classList.remove("pending", "running", "hidden");
        if (az.state === "running") {
          adaptNotice.classList.add("running");
          adaptNotice.textContent = "refreshing historic data - new match being incorporated";
        } else if (az.state === "pending") {
          const r = Math.max(0, Math.round(az.fires_in_sec || 0));
          const mm = Math.floor(r / 60);
          const ss = String(r % 60).padStart(2, "0");
          adaptNotice.classList.add("pending");
          adaptNotice.textContent = `stats 1 match stale - refreshing in ${mm}:${ss}`;
        } else {
          adaptNotice.classList.add("hidden");
        }
      }
    } catch (_e) {
      paintEnvUnavailable();
    }
  }
  refreshEnv();
  setInterval(refreshEnv, 15000);

  // S144-U-257: the minimap image poll that lived here is retired. It
  // asked the supervisor's minimap crop route (500 ms on the fast
  // stream, 2 s otherwise) for the live crop image of the Map State panel (#minimap), which
  // renders in no view, so since S144-U-227 its panel gate kept it from
  // ever sending. The Active Match MAP pane keeps its own base-image
  // fallback to that route (panels/active_match.js), an <img> src.
  // Guard: tests/snapshot_panels/test_minimap_crop_image_retired.py.

  // S144-U-256: the vision-tracker overlay poll that lived here is retired.
  // Every 500 ms it asked /api/vision-state to draw enemy dots over the
  // minimap image (retired by S144-U-257) and, in ARAM / KIWI, to write the MAP STATE line;
  // both sat in #minimap, which renders in no view, so since S144-U-227
  // its panel gate kept it from ever sending. The Active Match MAP pane
  // keeps its own poll of that route (panels/active_match.js).

  // Fleet Health sub-view was removed (no markup in index.html since
  // before s171). The dead poll of /api/health/peer + sig-based
  // renderFleet block lived here through 2026-05-19. Backend endpoint
  // stays - /api/health/all still rolls up peer heartbeats. If a fleet
  // view is ever re-added, restore via git history (this commit's
  // parent).

  // Input bar to /api/input (with chat history)
  const INPUT = {
    form: document.getElementById("input-form"),
    text: document.getElementById("input-text"),
    send: document.getElementById("input-send"),
    history: document.getElementById("input-history"),
    turns: document.getElementById("history-turns"),
    clearBtn: document.getElementById("history-clear"),
    warmDot: document.getElementById("warm-indicator"),
  };
  const HISTORY_CAP = 8;

  function appendTurn(userText, env, elapsedMs, isError) {
    const turn = document.createElement("div");
    turn.className = "history-turn" + (isError ? " turn-error" : "");
    if (env.sim_mode) turn.classList.add("turn-sim");
    if (env.refused)  turn.classList.add("turn-refused");
    const user = document.createElement("div");
    user.className = "turn-user";
    user.textContent = userText;
    const reply = document.createElement("div");
    reply.className = "turn-reply";
    reply.textContent = env.reply || "(empty reply)";

    // Round 42: inline proposed-changes preview for ui_feedback replies.
    let diffBlock = null;
    const changes = env.proposed_changes || [];
    if (changes.length) {
      diffBlock = document.createElement("div");
      diffBlock.className = "ui-proposal-diff";
      for (const c of changes) {
        const head = document.createElement("div");
        head.className = "ui-proposal-head";
        head.textContent =
          `${c.file}${c.summary ? "  \u00b7  " + c.summary : ""}  ` +
          `(${(c.content || "").length} chars)`;
        const pre = document.createElement("pre");
        pre.className = "ui-proposal-snippet";
        // Show first 600 chars + last 200 so the user gets both ends.
        const full = c.content || "";
        if (full.length > 900) {
          pre.textContent = full.slice(0, 600)
            + "\n\n\u22ef (" + (full.length - 800) + " chars elided) \u22ef\n\n"
            + full.slice(-200);
        } else {
          pre.textContent = full;
        }
        diffBlock.appendChild(head);
        diffBlock.appendChild(pre);
      }
    }

    const meta = document.createElement("div");
    meta.className = "turn-meta";
    const parts = [];
    parts.push(`intent: ${env.intent || "-"}`);
    if (env.spawn_path) parts.push(env.spawn_path);
    if (!isError && elapsedMs != null) parts.push(`${Math.round(elapsedMs)}ms`);
    if (env.filed && env.filed.length) {
      parts.push(`filed ${env.filed.length} task${env.filed.length > 1 ? "s" : ""}`);
    }
    if (env.bypass_dev) parts.push("bypass-dev");
    for (const p of parts) {
      const chip = document.createElement("span");
      chip.className = "turn-chip";
      chip.textContent = p;
      meta.appendChild(chip);
    }
    turn.appendChild(user);
    turn.appendChild(reply);
    if (diffBlock) turn.appendChild(diffBlock);
    turn.appendChild(meta);
    INPUT.turns.appendChild(turn);
    // Cap to last N turns.
    while (INPUT.turns.children.length > HISTORY_CAP) {
      INPUT.turns.removeChild(INPUT.turns.firstChild);
    }
    INPUT.history.classList.remove("hidden");
    // Auto-scroll to bottom.
    INPUT.history.scrollTop = INPUT.history.scrollHeight;
  }

  INPUT.clearBtn.addEventListener("click", () => {
    INPUT.turns.innerHTML = "";
    INPUT.history.classList.add("hidden");
  });

  // Round 42: in-memory conversation thread used for sim-mode context.

  async function _pollTaskUntilDone(taskId, maxMs = 5000, stepMs = 400) {
    const start = performance.now();
    while (performance.now() - start < maxMs) {
      try {
        const resp = await fetch(`/api/task/${encodeURIComponent(taskId)}`);
        if (resp.ok) {
          const data = await resp.json();
          if (data.status === "completed") return { ok: true, data };
          if (data.status === "failed") return { ok: false, data };
        } else releaseBody(resp);  // RM-2174
      } catch { /* ignore and retry */ }
      await new Promise(r => setTimeout(r, stepMs));
    }
    return { ok: false, timeout: true };
  }

  INPUT.form.addEventListener("submit", async (evt) => {
    evt.preventDefault();
    const text = INPUT.text.value.trim();
    if (!text) return;
    INPUT.send.disabled = true;
    INPUT.warmDot.classList.add("pending");
    const t0 = performance.now();
    const body = { text };
    try {
      const resp = await fetch("/api/input", {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(localStorage.getItem("rc_dash_token") ? {"X-RC-Token": localStorage.getItem("rc_dash_token")} : {}) },
        body: JSON.stringify(body),
      });
      const ms = Math.round(performance.now() - t0);
      if (!resp.ok) { releaseBody(resp);
        appendTurn(text, { intent: "error", reply: `HTTP ${resp.status}`, filed: [] }, ms, true);
        return;
      }
      const env = await resp.json();
      appendTurn(text, env, ms, false);
      INPUT.text.value = "";
      INPUT.text.dispatchEvent(new Event("input"));

      refreshEnv();       // warm indicator
      refreshActivity();  // show the filed tasks in ticker

      // Round 42: auto-reload when a ui-proposal completes.
      // Without bypass the task is still deterministic auto-dispatched;
      // with bypass it's user_override=true so the frozen-file guard
      // doesn't gate it. Poll briefly and reload on success.
      const filedTasks = env.filed || [];
      const looksLikeUIProposal =
        !env.refused && filedTasks.length &&
        (env.proposed_changes && env.proposed_changes.length);
      if (looksLikeUIProposal) {
        const tid = filedTasks[0];
        const status = document.createElement("div");
        status.className = "ui-proposal-status";
        status.textContent = `applying task ${tid}...`;
        INPUT.turns.lastChild.appendChild(status);
        const out = await _pollTaskUntilDone(tid);
        if (out.ok) {
          status.textContent = "applied - reloading...";
          setTimeout(() => window.location.reload(), 400);
        } else if (out.timeout) {
          status.textContent =
            `still dispatching (task ${tid}) - refresh manually when ready`;
        } else {
          status.textContent =
            `apply failed (task ${tid}) - open it for error detail`;
          status.classList.add("ui-proposal-failed");
        }
      }
    } catch (e) {
      const ms = Math.round(performance.now() - t0);
      appendTurn(text, { intent: "error", reply: String(e), filed: [] }, ms, true);
    } finally {
      INPUT.send.disabled = false;
      INPUT.warmDot.classList.remove("pending");
    }
  });

  // -- Connection ------------------------------------------------------
  // Audit P-audit3-l01: exponential backoff with jitter.
  const BACKOFF_MS = [1500, 3000, 6000, 12000, 30000];
  let backoffIdx = 0;
  function nextBackoff() {
    const base = BACKOFF_MS[Math.min(backoffIdx, BACKOFF_MS.length - 1)];
    backoffIdx = Math.min(backoffIdx + 1, BACKOFF_MS.length - 1);
    const jitter = (Math.random() - 0.5) * 0.5 * base;
    return Math.max(500, Math.round(base + jitter));
  }

  function connect() {
    setStatus("connecting", "pending");
    const ws = new WebSocket(WS_URL);
    ws.onopen = () => {
      setStatus("connected", "connected");
      backoffIdx = 0;
      logLine("ws", "connected");
    };
    ws.onclose = () => {
      setStatus("closed", "stale");
      logLine("ws", "disconnected, reconnecting", "warn");
      setTimeout(connect, nextBackoff());
    };
    ws.onerror = () => setStatus("error", "stale");
    ws.onmessage = (evt) => {
      let env;
      try { env = JSON.parse(evt.data); } catch (e) { return; }
      // S144-U-1011: a raw coach file never draws over a fresh /api/state row.
      // Not a frame either, so it cannot hold the HTTP fallback off.
      if (env.type === "state" && rawPushSuperseded(state)) return _pulseStatus();
      state.frames += 1;
      frameCountEl.textContent = state.frames + " frames";
      if (env.type === "heartbeat") {
        // 12hr AM/PM clock (user 2026-04-29), as on every wall clock in the app.
        // S144-U-758: only the clock is written; _hbSpeak names the link.
        const hbT = new Date((env.t || Date.now()/1000) * 1000);
        _hbBeat(_to12(hbT));
        hbEl.classList.remove("hb-pulse");
        void hbEl.offsetWidth;
        hbEl.classList.add("hb-pulse");
        return;
      }
      if (env.type === "health") { _pulseStatus(); return onHealth(env); }
      if (env.type === "state")  { _pulseStatus(); return onState(env); }
      // s162: lcu envelope - drives the lobby view + champ-select overlay.
      // Live operation gets lcu via the SSE/HTTP /api/state.lcu path; sim
      // mode delivers it here so a fixture can preview the flow.
      if (env.type === "lcu")    { _pulseStatus(); return handleLcuEnvelope(env.payload); }
      // Unknown envelope - log raw.
      logLine("ws", JSON.stringify(env).slice(0, 200));
    };
  }

  // -- Advisory badge -----------------------------------------------
  // Polls /api/advisories every 20s. When there are ready (un-completed)
  // advisories the badge lights with a count + pulses. Tap to cycle
  // through messages as a dismissible toast.
  // S144-U-654: the badge ships with the `hidden` attribute (web/index.html;
  // its visible pill was retired 2026-04-29 and the footer health dot
  // carries the advisory signal) and no code removes it - refresh() toggles
  // a CLASS - so while the attribute is on the poll does not ask: a 20 s
  // /api/advisories ask for a box that is never drawn was pure load.
  // Removing the attribute revives the poll with no JS change. When it asks,
  // the ask and its body read are aborted after ADVISORY_POLL_TIMEOUT_MS,
  // one ask is out at a time (inflight latch cleared in finally), and a
  // failed, hung or malformed answer (no "advisories" list) keeps the last
  // count but says so in the title. Non-object entries are skipped.
  const ADVISORY_POLL_TIMEOUT_MS = 8000;
  (function setupAdvisoryBadge() {
    const badge = el("advisory-badge");
    const countEl = el("advisory-count");
    if (!badge || !countEl) return;
    let latest = [];
    let seenIds = new Set();
    let inflight = false;
    function _markStale() {
      badge.title = "advisories - last check failed, showing the last answer"
        + " - retrying";
    }
    async function refresh() {
      if (badge.hidden || inflight) return;
      inflight = true;
      const ctl = typeof AbortController === "function"
        ? new AbortController() : null;
      const timer = ctl
        ? setTimeout(() => ctl.abort(), ADVISORY_POLL_TIMEOUT_MS) : null;
      try {
        const r = await fetch("/api/advisories", ctl
          ? { cache: "no-store", signal: ctl.signal }
          : { cache: "no-store" }).then(releaseUnlessOk);  // RM-2174
        if (!r.ok) { _markStale(); return; }
        const j = await r.json();
        const ads = (j && typeof j === "object") ? j.advisories : undefined;
        if (!Array.isArray(ads)) { _markStale(); return; }
        const fresh = ads.filter(
          a => a && typeof a === "object" && a.status === "ready");
        latest = fresh;
        badge.removeAttribute("title");
        badge.removeAttribute("data-tt");  // S144-U-852: the tooltip's copy
        countEl.textContent = fresh.length;
        if (fresh.length > 0) {
          badge.classList.remove("hidden");
          // Pulse whenever there's a new id we haven't acknowledged.
          const hasNew = fresh.some(a => !seenIds.has(a.id));
          badge.classList.toggle("pulse", hasNew);
        } else {
          badge.classList.add("hidden");
          badge.classList.remove("pulse");
        }
      } catch (_) {
        _markStale();   // failed, aborted (hung) or unparseable
      } finally {
        if (timer) clearTimeout(timer);
        inflight = false;
      }
    }
    function openLatest() {
      for (const a of latest) seenIds.add(a.id);
      badge.classList.remove("pulse");
      if (latest.length) {
        const a = latest[latest.length - 1];
        _showAdvisoryToast(a);
      }
    }
    badge.addEventListener("click", openLatest);
    badge.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openLatest(); }
    });
    // Lightweight advisory toast - coral card that slides in from the
    // bottom-right, tap to dismiss, auto-fades after 8s.
    function _showAdvisoryToast(a) {
      let t = document.getElementById("advisory-toast");
      if (!t) {
        t = document.createElement("div");
        t.id = "advisory-toast";
        t.className = "advisory-toast";
        t.addEventListener("click", () => t.classList.remove("show"));
        document.body.appendChild(t);
      }
      t.innerHTML = `<b>\u26a0 ${escapeHtml(a.champion || "")} \u00b7 ${escapeHtml(a.mode || "")}</b><p>${escapeHtml(a.message || "")}</p><span class="toast-dismiss">tap to dismiss</span>`;
      t.classList.add("show");
      clearTimeout(t._t);
      t._t = setTimeout(() => t.classList.remove("show"), 8000);
    }
    setInterval(refresh, 20000);
    refresh();
  })();

  // Restore persisted preferences (zen / ui-mock) from prior session.
  // Also builds a footer chip listing the active flags. The Shift+L
  // header-lock mechanism was removed 2026-04-23 - it broke the UI
  // composition when hidden pills were temporarily un-hidden during
  // measurement, which displaced the visible pills' captured positions.
  // The natural flex layout is stable enough once the advisory badge
  // height is normalised. The zoom slider was removed in UI scale v2
  // (2026-05-23) - the per-element 25% bump replaced the body { zoom }
  // approach; the legacy rc-zoom key is cleared on Shift+R / chip-click
  // resets as defense-in-depth for stale browser state.
  (function restorePrefs() {
    try {
      // Zen is OFF by default (2026-04-24). Only enabled when the user
      // has explicitly opted in (stored as "1" via the Z hotkey). First
      // visit + null storage -> all four panels visible.
      // One-time migration: browsers carrying the previous zen-on-by-
      // default preference get their cached "1" wiped so they see the
      // new default on the next load. After this, Z-toggles persist
      // normally.
      if (!localStorage.getItem("rc-zen-default-v2")) {
        localStorage.removeItem("rc-zen");
        localStorage.setItem("rc-zen-default-v2", "1");
      }
      const savedZen = localStorage.getItem("rc-zen");
      const zenOn = savedZen === "1";
      if (zenOn) document.body.dataset.zen = "1";
      // UI scale v2: restore the dev mock-data flag if the operator
      // enabled it before. body[data-ui-mock="1"] is read by each
      // panel's renderer to choose mock-fixture vs empty-state rendering.
      const savedMock = localStorage.getItem("rc-ui-mock");
      if (savedMock === "1") document.body.dataset.uiMock = "1";
      // Dev override: ?ui_mock=1 on the URL forces mock mode for this
      // session without touching localStorage. Lets headless-Chrome
      // audit captures hit the populated mock state.
      // UI scale v2.1 page #7 follow-up (2026-05-23): when ?ui_mock=1
      // is paired with a #view hash, ALSO clear the rc-view-manual
      // sticky so the operator's prior manual view doesn't override the
      // audit-capture hash route. Chrome PWA app-mode occasionally
      // launches the URL with hash stripped at script-load time; clearing
      // the sticky lets the auto-derive land on the hash target without
      // the manual side winning the next state envelope.
      try {
        const params = new URLSearchParams(location.search || "");
        if (params.get("ui_mock") === "1") {
          document.body.dataset.uiMock = "1";
          // PWA app-mode quirk: window.location.hash is occasionally
          // empty at script-load time even when the URL bar carries #X.
          // Parse the fragment from the full href as a fallback so the
          // audit-capture hash route survives the PWA reload race.
          let h = (location.hash || "").replace(/^#/, "").trim();
          if (!h) {
            const href = location.href || "";
            const hashIdx = href.indexOf("#");
            if (hashIdx >= 0) h = href.slice(hashIdx + 1).trim();
          }
          if (h && VIEW_IDS.includes(h)) {
            // Clear the prior manual sticky so the audit hash wins.
            try { localStorage.removeItem("rc-view-manual"); } catch (_) {}
            // Force-restore location.hash for downstream _viewFromHash
            // reads when the PWA stripped the fragment from the initial
            // location.hash property. _viewWireOnce + _viewResolveAndApply
            // run AFTER this IIFE so the corrected hash is observable.
            try { if (!location.hash) location.hash = "#" + h; } catch (_) {}
          }
        }
      } catch (_) {}
      // Scrub any legacy header-lock pinned styles so a stored lock from
      // before the feature was removed doesn't leak into the flex layout.
      const staleLock = localStorage.getItem("rc-header-lock");
      if (staleLock) {
        localStorage.removeItem("rc-header-lock");
        document.body.dataset.headerLock = "";
        const hdr = document.querySelector("header");
        if (hdr) for (const c of hdr.children) { c.style.left = ""; c.style.top = ""; }
      }
      _refreshPrefsChip();
    } catch (_) {}
  })();

  // "Reset saved prefs": the footer chip click and the Shift+R key (both
  // labelled so) run this one reset. S144-U-938: it also clears rc-ui-mock,
  // the one flag the chip shows; without it the reload painted the chip
  // straight back. S144-U-940: Shift+R now clears the same set (it left
  // rc-ui-mock, so the chip came back after a Shift+R reset).
  function _resetSavedPrefs() {
    try {
      localStorage.removeItem("rc-zen");
      localStorage.removeItem("rc-header-lock");
      localStorage.removeItem("rc-ui-mock");
    } catch (_) {}
    window.location.reload();
  }

  // Footer prefs chip - shows the dev mock-data flag when the operator
  // is running with it ON. Recomputed from live state on each call so
  // a toggle updates the chip immediately rather than reflecting the
  // value at page-load time only.
  function _refreshPrefsChip() {
    // s161: zen flag dropped from the prefs chip - operator wanted
    // the "ZEN:OFF" pill removed from the footer.
    // UI scale v2 (2026-05-23): zoom flag dropped - the page-zoom
    // slider is gone, replaced by per-element 25% bump. The dev
    // mock-data flag takes its slot as the surviving diagnostic.
    const mock = localStorage.getItem("rc-ui-mock");
    const flags = [];
    if (mock === "1") flags.push("ui-mock:on");
    let chip = document.querySelector("footer .prefs-chip");
    if (!flags.length) {
      if (chip) chip.remove();
      return;
    }
    if (!chip) {
      // Insert immediately before the mode-pill so the footer order is
      // VOICE -> ZEN -> CLIENT (per user 2026-04-29). Falls back to the
      // legacy spacer position if the mode-pill isn't in the DOM.
      const anchor = document.getElementById("mode-pill")
                  || document.querySelector("footer .spacer");
      if (!anchor) return;
      // S144-U-939: a native button, so Tab reaches it and Enter / Space run
      // the reset (it was a <span> with a click listener: mouse-only). The
      // box, cursor, --hit-min click band and focus ring live in
      // web/css/panels/input_activity.css `footer .prefs-chip`.
      chip = document.createElement("button");
      chip.type = "button";
      chip.className = "prefs-chip";
      chip.title = "click to reset saved prefs";
      chip.addEventListener("click", _resetSavedPrefs);
      anchor.parentNode.insertBefore(chip, anchor);
    }
    chip.textContent = flags.join(" \u00b7 ");
  }
  // S144-U-938: the chip follows the flag when it changes after boot - the
  // Settings mock toggle (panels/dev.js) fires rc:prefs-changed, and a
  // toggle in another window of the origin (rc-shell keeps the companion
  // and the overlay open together) arrives as a native storage event (key
  // null = localStorage.clear()). Before this the chip refreshed only at
  // boot and on a Z press.
  function _refreshPrefsChipSafe() {
    try { _refreshPrefsChip(); } catch (_) {}
  }
  document.addEventListener("rc:prefs-changed", _refreshPrefsChipSafe);
  window.addEventListener("storage", (e) => {
    if (e && e.storageArea && e.storageArea !== window.localStorage) return;
    if (e && e.key !== null && e.key !== "rc-ui-mock") return;
    _refreshPrefsChipSafe();
  });

  // Post-auto-reload banner - lets user know the rebuild landed.
  try {
    if (sessionStorage.getItem("rc-just-reloaded") === "1") {
      sessionStorage.removeItem("rc-just-reloaded");
      const t = document.createElement("div");
      t.className = "rebuild-toast";
      t.textContent = "UI updated";
      document.body.appendChild(t);
      requestAnimationFrame(() => t.classList.add("show"));
      setTimeout(() => t.remove(), 2500);
    }
  } catch (_) {}

  // Boot zen mode / no-map if URL says so.
  if (/[?&]zen=1/.test(location.search)) {
    document.body.dataset.zen = "1";
  }

  // Boot view router (2026-04-26): wire dropdown, restore manual view
  // from localStorage / URL hash, apply initial view. Auto-derive runs
  // again on every state envelope (see onState dispatcher).
  _viewWireOnce();
  _viewResolveAndApply();
  // HZ-D1: wire the overlay change-pulse observers. No-op unless the
  // shell flag stamped at module top is set (?overlay=1); the mounts
  // are static HTML so wiring once at boot is sufficient.
  if (document.body.dataset.shell === "overlay") initOverlayPulse();
  // RC2 4.2: overlay auto-hide. Self-gates on the overlay shell; recedes the
  // dock opacity after ~8s of no coach change + no pointer activity, snaps back
  // on the next change / hover. Pure CSS dim - the change-pulse path is untouched.
  if (document.body.dataset.shell === "overlay") initOverlayIdle();
  // RC Overlay Doctrine (docs/OVERLAY_DOCTRINE.md): the movable, position-
  // persistent widget field. Lifts each cue mount to an absolutely-positioned
  // Hextech widget the operator drags + saves. Self-gates on the overlay shell.
  if (document.body.dataset.shell === "overlay") {
    // s182 S4: join the TFT field's planner slot BEFORE the layout places the
    // widgets. Static Comp Book card; its own fetch schedule (lib/overlay_tft_comps.js).
    registerTftCompsPanel();
    initOverlayLayout();
  }
  // RC2 E1: build the Panel Visibility settings card + apply the persisted
  // per-context (in-game / out-of-game) panel toggles. Self-guards on the
  // overlay shell (overlay.css owns that surface). Wires its own re-apply.
  initPanelVisibility();
  // Task 8 (spec 7.1), per-context fix (critfix): View Profile -> GPI radar.
  // Delegated (document-level) click listener so it survives EITHER
  // player-snapshot card surface's idempotent re-render (#home-snapshot-card
  // / #pgr-snapshot-card both rebuild innerHTML on model change, which would
  // drop a per-button listener). A SINGLE shared "#player-gpi-radar"
  // container broke cross-view: it lived inside #home-overlay, which is
  // display:none on every view except Home (home.css .home-overlay.hidden),
  // so the PGR card's click silently mounted the radar into an invisible
  // node (radar.hidden = false has no visible effect under a display:none
  // ancestor). Fix: resolve the ".player-gpi-radar" container RELATIVE to
  // the clicked button's own view scope (#home-overlay for the Home card,
  // the enclosing .view-section for every other view-hosted card) so each
  // view mounts into its OWN, genuinely-visible container. The "|| document"
  // fallback keeps the isolated-fixture tests working (a bare fixture div
  // outside any scope still resolves the first ".player-gpi-radar" in
  // document order). Keeps the "|| sr" dataset.mode fallback - load-bearing
  // for the PGR empty model where profile_ref.mode is null -> data-mode="".
  document.addEventListener("click", (e) => {
    const btn = e.target && e.target.closest
      ? e.target.closest(".ps-viewprofile") : null;
    if (!btn) return;
    const scope = btn.closest("#home-overlay, .view-section") || document;
    const radar = scope.querySelector(".player-gpi-radar");
    if (!radar) return;
    radar.hidden = false;
    showPlayerGpi(btn.dataset.mode || "sr", radar.id);
  });

  // -- Keyboard shortcuts -------------------------------------------
  // RM-1323: a letter shortcut belongs to the page, never to a control that
  // reads the letter keys itself (text entry, a <select>'s type-ahead), and it
  // must not act behind an open menu, wherever focus is: on a row, on the
  // trigger, or on the body after a click on a menu's label. Rendered is what
  // counts, not the class: a Lobby menu left open by a view change is not
  // displayed, and must not kill the shortcuts in the next view.
  // RM-1364: the same holds behind an open modal (the task modal; RM-1427
  // retired the digest popout): A clicked ANALYZE NOW, Z flipped zen and
  // Shift+R reloaded the page under it. escape_layers.js modalLayerRendered().
  function _menuRendered() {
    return Array.from(document.querySelectorAll('[role="menu"]'))
      .some((m) => m.getClientRects().length > 0);
  }
  // RM-1765: the owner is decided by input TYPE, not by tag. A checkbox, a
  // radio, a range or a button-type input reads no letter key, so it keeps
  // the shortcuts; the tag test killed every one of them while a Settings
  // toggle or slider had focus. Same test as the Replay player's
  // (review_player_model.js isTypingTarget), so the two handlers agree.
  function _letterShortcutsYield(tgt) {
    if (tgt && tgt.nodeType === 1 && isTypingTarget({
      tag: tgt.tagName, type: tgt.getAttribute("type"),
      editable: !!tgt.isContentEditable,
    })) return true;
    return _menuRendered() || modalLayerRendered();
  }
  function _promptRendered() {
    const input = el("input-text");
    return !!input && input.getClientRects().length > 0;
  }
  // RM-1366: the open menu owns a plain (or Shift+) Space on every view. A
  // right-click on a bare spot fires no click, so the menu stays open with focus
  // on the body, and the browser then scrolled the view behind it (Settings 718
  // px at 1920x920). Held, and nothing else: the menu stays open. A control the
  // focus activates or types into keeps its Space, and Ctrl / Alt / Meta + Space
  // pass (the Replay player's play chord). Same test as the player's hold
  // (review_player_model.js hotkeyAction), so the two cannot drift apart.
  function _spaceHeldBehindMenu(e) {
    if (e.key !== " " && e.key !== "Spacebar") return false;
    if (e.defaultPrevented || e.ctrlKey || e.altKey || e.metaKey) return false;
    const t = e.target && e.target.nodeType === 1 ? e.target : null;
    const desc = t ? {
      tag: t.tagName, type: t.getAttribute("type"), editable: !!t.isContentEditable,
      role: t.getAttribute("role"), href: t.hasAttribute("href"),
    } : null;
    if (isTypingTarget(desc) || isSpaceActivated(desc)) return false;
    return _menuRendered();
  }
  document.addEventListener("keydown", (e) => {
    if (_spaceHeldBehindMenu(e)) e.preventDefault();
  });
  document.addEventListener("keydown", (e) => {
    // RM-1322: a held key is one press. Each single-shot shortcut below (a
    // reload, a kickoff, a toggle) skips its ACTION on an autorepeat; the
    // branches that call preventDefault still call it. The autorepeat Escape
    // never gets here unconsumed (escape_layers.js); Ctrl+K is safe to
    // repeat.
    // Shift+R resets saved preferences (_resetSavedPrefs: zen, header
    // lock, dev mock-data flag) + reloads. The zoom key
    // was retired in UI scale v2 (2026-05-23); body { zoom } is gone
    // from base.css and no code path writes rc-zoom anymore.
    // S144-U-940: the bare chord only, as for A / F / Z / H / ? below.
    // Ctrl+Shift+R is the browser's hard reload and Alt+Shift+R the
    // overlay's reset-layout binding; neither may wipe the saved prefs.
    if (e.shiftKey && (e.key === "R" || e.key === "r")
        && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (_letterShortcutsYield(e.target)) return;
      if (e.repeat) return;
      _resetSavedPrefs();
      return;
    }
    // A triggers the ANALYZE NOW footer button - quick kickoff. The button is
    // hidden; the toast says what the run did (S144-U-1041).
    if ((e.key === "a" || e.key === "A") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (_letterShortcutsYield(e.target)) return;
      const btn = el("analyze-now");
      if (btn && !btn.disabled) {
        if (!e.repeat) btn.click();
        e.preventDefault();
        return;
      }
    }
    // F toggles browser fullscreen (monitor-2 use case).
    if ((e.key === "f" || e.key === "F") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (_letterShortcutsYield(e.target)) return;
      if (!e.repeat) {
        if (document.fullscreenElement) document.exitFullscreen();
        else document.documentElement.requestFullscreen().catch(() => {});
      }
      e.preventDefault();
      return;
    }
    // Z toggles "zen" mode - hides the Adaptation panel (the Next panel and
    // the Map State shell are retired, S144-U-264 / S144-U-265) so the grid
    // re-composes around Right Now + Item Build. Uses body data
    // attribute so CSS does the rest. Zen is the default view, so we
    // persist "0" on opt-out (not "" - restorePrefs treats null as on).
    if ((e.key === "z" || e.key === "Z") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (_letterShortcutsYield(e.target)) return;
      if (!e.repeat) {
        const turningOn = document.body.dataset.zen !== "1";
        document.body.dataset.zen = turningOn ? "1" : "";
        try { localStorage.setItem("rc-zen", turningOn ? "1" : "0"); } catch (_) {}
        _refreshPrefsChip();
      }
      e.preventDefault();
      return;
    }
    // Esc: close modal -> dismiss reply toast -> exit Zen mode (in order).
    // A press a layer already consumed (the escape_layers.js dispatcher;
    // RM-1067, RM-1070) is not acted on again here.
    if (e.key === "Escape") {
      if (e.defaultPrevented) return;
      const modal = el("task-modal");
      if (modal && !modal.classList.contains("hidden")) {
        modal.classList.add("hidden");
        e.preventDefault();
        return;
      }
      const reply = document.querySelector(".input-reply:not(.hidden)");
      if (reply) {
        reply.classList.add("hidden");
        e.preventDefault();
        return;
      }
      if (document.body.dataset.zen === "1") {
        document.body.dataset.zen = "";
        e.preventDefault();
        return;
      }
    }
    // Ctrl+K / Cmd+K focuses the prompt input. RM-1421: only a prompt the
    // operator can see (#input-bar is display: none on every view), or the
    // chord is taken from the browser for a focus() that does nothing.
    // RM-1423: and never behind an open modal or menu.
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
      if (_promptRendered() && !_menuRendered() && !modalLayerRendered()) {
        const input = el("input-text");
        input.focus(); input.select(); e.preventDefault();
      }
    }
    // "?" or "H" opens the shortcuts list, and closes it again.
    if ((e.key === "?" || e.key === "h" || e.key === "H") && !e.ctrlKey && !e.metaKey && !e.altKey) {
      if (_letterShortcutsYield(e.target)) return;
      if (e.repeat) return;
      if (_keybindsListShown()) _hideKeybindsList();
      else showKeybindsToast();
    }
  });
  // S144-U-1039: an empty status region from boot (the overlay shell makes it
  // on the first press), filled while shown and emptied after the fade, so a
  // screen reader hears it once and never finds it left behind.
  function _keybindsToast() {
    let toast = document.getElementById("keybinds-toast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "keybinds-toast";
      toast.className = "keybinds-toast";
      toast.setAttribute("role", "status");
      document.body.appendChild(toast);
    }
    return toast;
  }
  if (document.body.dataset.shell !== "overlay") _keybindsToast();
  function showKeybindsToast() {
    const toast = _keybindsToast();
    // Only keys that act: Ctrl+K while it has a prompt to focus (RM-1421),
    // Z while the grid it rearranges is rendered.
    const grid = document.querySelector(".coaching-grid");
    const zen = !!grid && grid.getClientRects().length > 0;
    toast.innerHTML = `
      <b>Keybinds</b>
      <div><kbd>Esc</kbd> close menu or pop-up</div>
      <div data-key="ctrl-k"${_promptRendered() ? "" : " hidden"}><kbd>Ctrl</kbd>+<kbd>K</kbd> focus prompt</div>
      <div><kbd>F</kbd> toggle fullscreen</div>
      <div><kbd>A</kbd> run Analyze Now</div>
      <div><kbd>Shift</kbd>+<kbd>R</kbd> reset saved prefs</div>
      <div data-key="zen"${zen ? "" : " hidden"}><kbd>Z</kbd> toggle Zen (hide side panels)</div>
      <div><kbd>?</kbd> or <kbd>H</kbd> show or hide this</div>
    `;
    _showToast(toast, 15000);
  }
  // S144-U-1042: the list stays 15 s, and ? / H, Escape or a view change (its
  // rows are the old view's) closes it sooner. None of them closes plain words.
  function _keybindsListShown() {
    const toast = document.getElementById("keybinds-toast");
    return !!toast && toast.classList.contains("show") && !!toast.firstElementChild;
  }
  function _hideKeybindsList() {
    if (_keybindsListShown()) _hideToast(_keybindsToast());
  }
  registerEscapeLayer({
    name: "shortcuts-list",
    el: () => document.getElementById("keybinds-toast"),
    isOpen: _keybindsListShown,
    close: _hideKeybindsList,
  });
  // Plain words in the same toast, so it never covers the shortcuts list or is
  // covered by it. Without `fades` they stay until the next words, and come
  // back when a list opened over them closes.
  function _sayInToast(words, fades) {
    const toast = _keybindsToast();
    toast._stays = fades ? "" : words;
    toast.textContent = words;
    _showToast(toast, fades ? 3500 : 0);
  }
  // POST /api/analyze answers one mode's summary, or {per_mode: {...}} where a
  // mode may carry `error`, or `skipped` (it has no store). "" = nothing ran.
  function _analyzeOutcome(reply) {
    const runs = Object.values((reply && reply.per_mode) || [reply]);
    if (!runs.some((r) => r && !r.error && !r.skipped)) return "";
    return runs.some((r) => !r || r.error)
      ? "Analyze Now is done, but not for every mode" : "Analyze Now is done";
  }
  // Up for `ms`; 0 = until something else is said.
  function _showToast(toast, ms) {
    toast.classList.add("show");
    clearTimeout(toast._t);
    if (ms) toast._t = setTimeout(() => _hideToast(toast), ms);
  }
  function _hideToast(toast) {
    if (toast._stays) { _sayInToast(toast._stays, false); return; }
    clearTimeout(toast._t);
    toast.classList.remove("show");
    toast._t = setTimeout(() => { toast.textContent = ""; }, 250);
  }

  // -- Auto-hide cursor after idle ---------------------------------
  // For monitor-2 fullscreen display the cursor is distracting. Hide it
  // after 2s of no mousemove; show it back on any movement or keypress.
  (function setupCursorHide() {
    let hideT = null;
    function show() {
      document.body.classList.remove("cursor-hidden");
      clearTimeout(hideT);
      hideT = setTimeout(() => document.body.classList.add("cursor-hidden"), 2000);
    }
    document.addEventListener("mousemove", show, { passive: true });
    document.addEventListener("keydown", show, { passive: true });
    document.addEventListener("touchstart", show, { passive: true });
    show();
  })();

  // Input clear button - shows only when the field has content.
  (function setupInputClear() {
    const input = el("input-text"), clear = el("input-clear");
    if (!input || !clear) return;
    const sync = () => clear.classList.toggle("hidden", !input.value);
    input.addEventListener("input", sync);
    clear.addEventListener("click", () => {
      input.value = "";
      input.focus();
      sync();
    });
    sync();
  })();

  try {
    connect();
  } catch (e) {
    // A WebSocket construction failure (e.g. a mixed-content ws:// blocked on a
    // non-localhost HTTPS origin) must NEVER abort boot - the HTTP /api/state
    // poll fallback below keeps the overlay + dashboard panels live regardless.
    console.warn("ws connect failed at boot; using HTTP poll fallback:", e);
  }

  // -- HTTP fallback polling -----------------------------------------
  // If the WebSocket stays disconnected for more than a few seconds,
  // poll /api/state and /api/health directly so the panels keep
  // showing live info. This covers WS drops (iPad WiFi hiccup, server
  // restart, transient network drop during a match).
  //
  // Bug history (2026-04-25): the fallback was synthesising
  // onState({mode: st.mode || "client"}) - but /api/state returns the
  // mode under `mode_key`, not `mode`, so st.mode was ALWAYS undefined
  // and the fallback always declared mode="client". Same for the
  // health-envelope wrapping: /api/state's `health` is flat (alive,
  // pid, mode, has_game, ...) but onHealth needs the mode flags
  // (aram_mode, arena_mode, tft_mode) which only live in /api/health
  // (which IS the raw health.json). Now we read /api/state for the
  // mode_key + coach payload, and /api/health for the mode flags;
  // both go through their respective handlers correctly.
  // S144-U-647 / S144-U-648: the bound on every background /api/state poll
  // below (the HTTP fallback pair, pollLcu, pollMinimap). Declared ahead of
  // the first poller so no tick can read it before it is initialised.
  const STATE_POLL_TIMEOUT_MS = 8000;

  (function setupHttpFallback() {
    let lastFrameTs = Date.now();
    let lastFrames = 0;
    // S144-U-648: one pair at a time, bounded. The pair used two bare
    // fetches with no latch and no timeout, so against a wedged server (the
    // case this fallback exists for) a pair that never answered stayed
    // pending for good and every 2 s tick started another one. Now both
    // requests and both body reads share one AbortController aborted after
    // STATE_POLL_TIMEOUT_MS, the abort rejects into the silent catch below,
    // and the `inflight` latch (cleared in the finally) keeps a second pair
    // from starting while one is pending.
    let inflight = false;
    async function pollIfStale() {
      if (state.frames !== lastFrames) {
        lastFrames = state.frames;
        lastFrameTs = Date.now();
        return;
      }
      // Tier 4 #16: skip when /api/state-stream pushed something within
      // the last 4s - SSE has already delivered the same payload.
      if (Date.now() - state.lastSseTs < 4000) return;
      const ageMs = Date.now() - lastFrameTs;
      if (ageMs < 4000) return;
      if (inflight) return;
      inflight = true;
      const ctl = (typeof AbortController === "function")
                ? new AbortController() : null;
      const timer = ctl ? setTimeout(() => ctl.abort(), STATE_POLL_TIMEOUT_MS)
                        : null;
      const init = ctl ? { cache: "no-store", signal: ctl.signal }
                       : { cache: "no-store" };
      try {
        const [stResp, hlResp] = await Promise.all([
          fetch("/api/state", init).then(releaseUnlessOk),  // RM-2174
          fetch("/api/health", init).then(releaseUnlessOk),
        ]);
        if (hlResp.ok) {
          const hp = await hlResp.json();
          // /api/health returns raw health.json - contains aram_mode,
          // arena_mode, tft_mode, has_game, mode flags onHealth needs.
          onHealth({ type: "health", source: "health-http", payload: hp });
        }
        if (stResp.ok) {
          const st = holdTftRound(await stResp.json());  // S144-U-1010: a TFT LCU blink
          state.lastStateHttpTs = Date.now();  // S144-U-1011
          const fileMode = st.mode_key || "client";
          // The "coach" sub-object is the state envelope's payload.
          const coachPayload = st.coach || st;
          // 2026-05-25 item 201 fix: stamp the top-level /api/state
          // siblings into state.latest BEFORE onState() so renderActiveMatch
          // sees fresh liveclient. Without this the
          // CDS rail rendered "no live game" mid-game and the threat-donut
          // strip got null liveclient.
          state.latest.liveclient = st.liveclient || null;
          // S134 T1: the B4 gate (lib/live_directive_gate.js) reads mode_key
          // off this cache; without it the liveclient arm never fired here.
          state.latest.mode_key = st.mode_key || null;
          state.latest.tft_context = st.tft_context || null;  // RM-2238: the view router
          // RM-898: the B4 gate's no-feed arm reads lcu.phase off this
          // cache too. handleLcuEnvelope below caches it only AFTER onState,
          // so the first InProgress tick was gated on the PREVIOUS phase and
          // a pre-game imperative stayed painted for one tick. Stamp it now.
          if (st.lcu) state.latest.lcu = st.lcu;
          // Item-378 tail (chip task_8a4ebe04): the W3A deterministic keys
          // are /api/state TOP-LEVEL siblings too; renderCoachChoices /
          // renderLead / renderCallouts read them off state.latest, so
          // without this stamp all three mounts stay permanently dark.
          state.latest.coach = st.coach || null;
          state.latest.lead_projection = st.lead_projection || null;
          state.latest.callouts = st.callouts || null;
          // ZOI w-mmrect (item 567): thread the game.cfg-derived minimap rect
          // (a top-level /api/state sibling) so renderMinimapRect can paint it.
          state.latest.minimap_rect = st.minimap_rect || null;
          state.latest.zoi = st.zoi || null;  // ZOI w-mmrect fill (item 567 slice 3)
          onState({ type: "state", source: "state-http",
                    mode: fileMode, payload: coachPayload });
          // S134 N9: TFT overlay panels read the FULL state (liveclient +
          // coach + mode_key); no-op off the overlay shell, never throws.
          // RM-941: a TFT ui_mock page paints its fixture, not the empty
          // no-game state (which would hand the field back to League).
          renderTftOverlay(_amMockTftState() || st);
          // 2026-04-25: cold-start champ-select prep - surface adaptation
          // history during champ-select via the LCU snapshot.
          handleLcuEnvelope(st.lcu);
          renderTeamContext(st);
          renderScreenRead(st);
        }
      } catch (_) { /* ignore - WS may come back */ }
      finally {
        if (timer !== null) clearTimeout(timer);
        inflight = false;
      }
    }
    setInterval(pollIfStale, 2000);
  })();

  // -- /api/state-stream SSE subscription (Tier 4 #16, 2026-05-01) --
  // Server-pushes /api/state on every change + a 15s heartbeat, so the
  // dashboard doesn't need to schedule its own /api/state polls. When
  // a fresh SSE event lands we update state.lastSseTs; the LCU poller
  // and HTTP fallback below check that timestamp and skip while SSE
  // is alive (<4s old). EventSource auto-reconnects on disconnect
  // (browser honors the server-sent `retry: 2000` hint), and the
  // server caps each connection at 600s before forcing a reconnect.
  (function setupStateStream() {
    if (typeof EventSource === "undefined") return;
    let es = null;
    // RC2 6.3: stream-level render dedup. The server emits on hash-change PLUS
    // a 15s forced heartbeat (byte-identical payload); at the L4 0.5s tick a
    // near-duplicate can arrive too. Skip the full render pipeline when the
    // payload is identical to the last rendered one, while still refreshing
    // liveness (state.lastSseTs) so the HTTP-fallback + LCU pollers stay
    // suppressed. Idempotent renders already no-op on the DOM; this skips the
    // wasted work entirely (matters more at the halved cadence).
    const sseGate = makeStreamGate();
    function connectSse() {
      try {
        es = new EventSource("/api/state-stream");
      } catch (_) { return; }
      es.onmessage = (ev) => {
        try {
          const st = holdTftRound(JSON.parse(ev.data));  // S144-U-1010
          if (!st) return;
          state.lastSseTs = Date.now();
          if (!sseGate.changed(ev.data)) return;  // identical heartbeat/dupe
          // Pipe through the same handlers the WS / HTTP-fallback paths use.
          const fileMode = st.mode_key || "client";
          const coachPayload = st.coach || st;
          // 2026-05-25 item 201 fix: see HTTP-fallback site above.
          state.latest.liveclient = st.liveclient || null;
          state.latest.mode_key = st.mode_key || null;  // S134 T1: B4 gate
          state.latest.tft_context = st.tft_context || null;  // RM-2238: the view router
          if (st.lcu) state.latest.lcu = st.lcu;  // RM-898: see HTTP-fallback site
          // Item-378 tail: see HTTP-fallback site above.
          state.latest.coach = st.coach || null;
          state.latest.lead_projection = st.lead_projection || null;
          state.latest.callouts = st.callouts || null;
          state.latest.minimap_rect = st.minimap_rect || null;  // ZOI w-mmrect (item 567)
          state.latest.zoi = st.zoi || null;  // ZOI w-mmrect fill (item 567 slice 3)
          onState({ type: "state", source: "state-sse",
                    mode: fileMode, payload: coachPayload });
          renderTftOverlay(_amMockTftState() || st);  // S134 N9 + RM-941: see the HTTP-fallback site.
          if (st.lcu) handleLcuEnvelope(st.lcu);
          renderTeamContext(st);
          renderScreenRead(st);
        } catch (_) { /* malformed event - skip */ }
      };
      es.onerror = () => {
        // EventSource auto-reconnects per the server's `retry: 2000`
        // hint; nothing to do here besides clear our handle so a new
        // ES is created on next page load if this one is permanently
        // closed.
        if (es && es.readyState === 2 /* CLOSED */) { es = null; }
      };
    }
    connectSse();
  })();

  // S144-U-647: one bounded /api/state read for the two latched pollers
  // below (pollLcu, pollMinimap). Each holds an `inflight` latch that
  // clears only in its `finally`; with a bare fetch a request that never
  // answered pinned the poller for the page life (a frozen Lobby view, or
  // a dark minimap / lead / callouts overlay). Now the request and its
  // body read are aborted after STATE_POLL_TIMEOUT_MS, the abort rejects
  // into the poller's own silent catch, and the next 2 s tick asks again.
  // Resolves to the parsed body, or null on a non-2xx answer.
  // STATE_POLL_TIMEOUT_MS is declared above setupHttpFallback.
  async function _fetchStatePoll() {
    const ctl = (typeof AbortController === "function")
              ? new AbortController() : null;
    const timer = ctl ? setTimeout(() => ctl.abort(), STATE_POLL_TIMEOUT_MS)
                      : null;
    try {
      const init = ctl ? { cache: "no-store", signal: ctl.signal }
                       : { cache: "no-store" };
      const r = await fetch("/api/state", init).then(releaseUnlessOk);  // RM-2174
      return r.ok ? holdTftRound(await r.json()) : null;  // S144-U-1010
    } finally {
      if (timer !== null) clearTimeout(timer);
    }
  }

  // -- Independent LCU / champ-select poller (2026-04-26) ------------
  // Fallback path: SSE (above) normally pushes /api/state including
  // `lcu`, so this polling loop short-circuits while SSE is fresh.
  // Still needed when SSE is unavailable (browser without EventSource,
  // server slot pool exhausted, mid-reconnect window).
  (function setupLcuPoller() {
    let inflight = false;
    async function pollLcu() {
      if (document.hidden) return;
      if (inflight) return;
      // Skip when SSE delivered something within the last 4s.
      if (Date.now() - state.lastSseTs < 4000) return;
      inflight = true;
      try {
        const st = await _fetchStatePoll();
        if (st) {
          // RM-2238 / RM-2253: the router (handleLcuEnvelope below) reads
          // liveclient and tft_context with the phase, so every sibling is
          // stamped FIRST, as the SSE and HTTP-fallback sites do. With the
          // ended game's live block still cached, EndOfGame resolved to an
          // unpinned review and the next poll went Home (RM-2238 fixed TFT
          // rows only; RM-2253 is the League modes).
          // 2026-05-25 item 201 fix: stamp siblings here too so the
          // independent LCU poller path also keeps state.latest fresh.
          state.latest.tft_context = st.tft_context || null;
          state.latest.liveclient = st.liveclient || null;
          state.latest.mode_key = st.mode_key || null;  // S134 T1: B4 gate
          // Item-378 tail: see HTTP-fallback site above.
          state.latest.coach = st.coach || null;
          state.latest.lead_projection = st.lead_projection || null;
          state.latest.minimap_rect = st.minimap_rect || null;  // ZOI w-mmrect (item 567)
          state.latest.zoi = st.zoi || null;  // ZOI w-mmrect fill (item 567 slice 3)
          state.latest.callouts = st.callouts || null;
          if (st.lcu) handleLcuEnvelope(st.lcu);
          renderTeamContext(st);
          renderScreenRead(st);
        }
      } catch (_) { /* silent */ }
      finally { inflight = false; }
    }
    setInterval(pollLcu, 2000);
    pollLcu();   // fire once on load
  })();

  // -- Dedicated minimap (ZOI) poller (2026-06-29) ------------------
  // The w-mmrect outline + ZOI fill + dots are /api/state TOP-LEVEL
  // siblings computed in build_state - they are NOT carried by the :8891
  // WS push (the raw coaching file) that drives the live overlay. The
  // three zoi-bearing fetch paths above (HTTP-fallback / LCU poller / SSE)
  // ALL short-circuit while the WS/SSE feed is fresh (state.frames moved,
  // or lastSseTs < 4s), so during a healthy in-game session
  // state.latest.zoi never lands a non-null value and the ZOI shading
  // never paints - the STATIC rect survived from an early capture, the
  // DYNAMIC zoi/dots did not (operator: never once visible). This
  // UNCONDITIONAL 2s poll keeps the three minimap fields fresh independent
  // of the WS/SSE gates and repaints. Overlay-only + minimap-mode-only;
  // the renderers are idempotent (sig-dedup) so the steady-state cost is
  // ~nil and the server build_state is itself ~1s-cached.
  (function setupMinimapPoller() {
    let inflight = false;
    // CLEAR-ON-EXIT (2026-07-20, arena stale-box bug). The narrow gate below is
    // CORRECT and must NOT widen - arena / tft have no minimap and their
    // renderers must never fire there. The defect was that nothing ran when
    // that gate went FALSE: this poll is the ONLY unconditional in-game feed of
    // the three minimap siblings, so on an aram -> arena flip
    // state.latest.minimap_rect kept the LAST ARAM rect and the UNGATED onState
    // dispatch (renderMinimapRect(state.latest.minimap_rect ...) up in the state
    // dispatcher) repainted it every frame - an ARAM box sat over the Arena
    // minimap for a whole game (measured live, rounds 1-9). So on EXIT: drop the
    // siblings + hide both widgets, once per transition.
    //
    // renderMinimapZoi debounces TRANSIENT nulls - it clears its canvas only
    // after _NULL_CLEAR_STREAK consecutive null ticks (panels/minimap_zoi.js) so
    // a one-frame data hiccup inside a minimap mode cannot blank the overlay. A
    // mode EXIT is definitive, not transient, so satisfy that debounce
    // deliberately here. renderMinimapRect needs no repeat: the signature of a
    // null rect is "" which never equals a painted signature, so its sig-dedup
    // guard passes the first null straight through to mount.hidden = true.
    const MM_ZOI_NULL_TICKS = 3;   // >= minimap_zoi._NULL_CLEAR_STREAK
    let mmCleared = false;         // latch - one clear per exit transition
    function clearMinimapWidgets() {
      state.latest.minimap_rect = null;
      state.latest.minimap_dots = null;
      state.latest.zoi = null;
      renderMinimapRect(null);
      for (let i = 0; i < MM_ZOI_NULL_TICKS; i += 1) renderMinimapZoi(null);
    }
    async function pollMinimap() {
      if (typeof document === "undefined" || !document.body) return;
      if (document.body.dataset.shell !== "overlay") return;
      if (document.hidden || inflight) return;
      inflight = true;
      try {
        const st = await _fetchStatePoll();
        if (st) {
          // S7 split (2026-07-17): the minimap surfaces (rect / dots / ZOI) are
          // legitimately SR/ARAM/brawl-only - arena + tft have no minimap ZOI, so
          // their stamping + renderers stay behind the NARROW gate below. The four
          // coaching mounts (rn-lead / rn-callouts / rn-choices / w-spike) were
          // WRONGLY piggybacked onto that same gate: they are DATA-gated ([hidden]
          // until their sibling is non-empty) and THIS 2s poll is the only
          // unconditional in-game feed that stamps those siblings, so an in-game
          // arena/tft overlay starved them and they stayed dark. A second WIDER
          // gate (adds arena + tft) feeds the coaching siblings + renders only -
          // the minimap block must NOT widen or its renderers would start firing
          // on a mode with no minimap. Coaching renderers are fail-soft + data-
          // gated, so an absent sibling just keeps the mount hidden (no crash).
          if (st && ["sr", "aram", "brawl"].includes(st.mode_key)) {
            mmCleared = false;   // re-arm so a LATER exit clears again
            state.latest.minimap_rect = st.minimap_rect || null;
            state.latest.minimap_dots = st.minimap_dots || null;
            state.latest.zoi = st.zoi || null;
            renderMinimapRect(state.latest.minimap_rect);
            renderMinimapZoi(state.latest.zoi);
          } else if (st && !mmCleared && !_amIsMock()) {
            // Left the minimap modes (arena / tft / client / post-game). Only a
            // POSITIVE out-of-set mode_key clears: a failed or empty fetch (st
            // falsy) deliberately does nothing, so a transient poll error never
            // blanks a live minimap (feedback_no_reflow_on_data_absence).
            // ?ui_mock=1 is exempt: there the widgets are painted from the local
            // fixture (_amMockData.minimap_rect / .zoi), NOT from /api/state -
            // which the audit harness serves EMPTY - so clearing off live state
            // would blank the very box the UI-audit capture exists to show.
            mmCleared = true;
            clearMinimapWidgets();
          }
          if (st && ["sr", "aram", "brawl", "arena", "tft"].includes(st.mode_key)) {
            // E6 (2026-07-06): lead_projection / callouts / coach.choices /
            // liveclient are /api/state TOP-LEVEL siblings likewise ABSENT from
            // the :8891 WS push, so the gated pollers (HTTP-fallback / LCU / SSE)
            // short-circuit on a fresh in-game feed and these four overlay
            // widgets never populate (operator: dark in-game, render only in the
            // ui_mock fixtures). Refresh them off THIS same unconditional 2s
            // /api/state fetch. Renderers are idempotent (sig-dedup) + overlay-
            // shell self-gated; spike is level-crossing one-shot.
            state.latest.lead_projection = st.lead_projection || null;
            state.latest.callouts = st.callouts || null;
            state.latest.coach = st.coach || null;
            state.latest.liveclient = st.liveclient || null;
            state.latest.mode_key = st.mode_key || null;  // S134 T1: B4 gate
            // RM-898: the three renders below gate on lcu.phase in a
            // no-feed mode; this poller never runs handleLcuEnvelope.
            if (st.lcu) state.latest.lcu = st.lcu;
            renderLead(st);
            renderCallouts(st);
            renderCoachChoices(st);
          }
        }
      } catch (_) { /* silent */ }
      finally { inflight = false; }
    }
    setInterval(pollMinimap, 2000);
    pollMinimap();   // fire once on load
  })();

  // -- Voice TTS toggle ---------------------------------------------
  // (2026-04-25, revised same-day) Speech now uses the browser's
  // window.speechSynthesis (Web Speech API) so audio plays on the
  // device viewing the dashboard - iPad, Legion, whatever -
  // not on the server. The old server-side speak endpoint had no
  // other caller and was removed in RM-762.
  // State persisted in localStorage; off by default.
  (function setupVoiceToggle() {
    const btn = document.getElementById("voice-toggle");
    const picker = document.getElementById("voice-picker");
    // S144-U-877: the Settings view's Voice group (web/index.html) is the
    // same voice. Its picker was an empty select no script filled, and its
    // box only wrote rc-voice-on, which nothing reads back (voice starts
    // off on every load), so ticking it did nothing. Both are driven here:
    // the Settings picker carries the footer picker's options and choice,
    // and the Settings box shows and toggles the live on / off state.
    const setOn = document.getElementById("set-voice-on");
    const setPicker = document.getElementById("set-voice-name");
    const pickers = [picker, setPicker].filter(Boolean);
    if (!btn) return;
    const synth = window.speechSynthesis || null;
    const supported = !!(synth && typeof synth.speak === "function");
    let on = false;
    let chosenName = "";
    // TTS default OFF for now (operator 2026-07-11): do NOT restore a persisted
    // "on" - voice starts OFF on every load regardless of a prior rc-voice-on=1.
    // Restore this read to re-enable persistence:
    // try { on = localStorage.getItem("rc-voice-on") === "1"; } catch (_) {}
    on = false;
    try { chosenName = localStorage.getItem("rc-voice-name") || ""; } catch (_) {}
    if (!supported) on = false;
    let _voices = [];
    function pickVoiceObj() {
      if (!chosenName || !_voices.length) return null;
      return _voices.find(v => v.name === chosenName) || null;
    }
    function makeUtterance(text) {
      const u = new SpeechSynthesisUtterance(text);
      u.rate = 1.05; u.volume = 1.0;
      const v = pickVoiceObj();
      if (v) u.voice = v;
      return u;
    }
    function populatePicker() {
      if (!pickers.length || !synth) return;
      _voices = synth.getVoices() || [];
      // Sort: en-* voices first, then alpha by name.
      _voices.sort((a, b) => {
        const ae = (a.lang || "").startsWith("en") ? 0 : 1;
        const be = (b.lang || "").startsWith("en") ? 0 : 1;
        if (ae !== be) return ae - be;
        return (a.name || "").localeCompare(b.name || "");
      });
      for (const p of pickers) {
        p.innerHTML = "";
        const def = document.createElement("option");
        def.value = ""; def.textContent = "(default)";
        p.appendChild(def);
        _voices.forEach(v => {
          const opt = document.createElement("option");
          opt.value = v.name;
          opt.textContent = `${v.name} \u00b7 ${v.lang}${v.default ? " \u2605" : ""}`;
          if (v.name === chosenName) opt.selected = true;
          p.appendChild(opt);
        });
        if (!_voices.length) {
          def.textContent = "(no voices loaded yet)";
        }
      }
    }
    if (pickers.length && synth) {
      populatePicker();
      // Voice list often loads asynchronously; refire when it changes.
      synth.onvoiceschanged = populatePicker;
      const onPick = (e) => {
        chosenName = e.target.value || "";
        // S144-U-877: a pick in either picker shows in the other.
        for (const p of pickers) {
          if (p !== e.target && p.value !== chosenName) p.value = chosenName;
        }
        try { localStorage.setItem("rc-voice-name", chosenName); } catch (_) {}
        if (on) {
          // Speak a sample with the new voice immediately.
          try {
            synth.cancel();
            const sample = chosenName ? `Voice changed to ${chosenName.split(' ').slice(-1)[0]}`
                                      : "Voice reset to default";
            synth.speak(makeUtterance(sample));
          } catch (_) {}
        }
      };
      for (const p of pickers) p.addEventListener("change", onPick);
    }
    function paint() {
      if (!supported) {
        btn.textContent = "\ud83d\udd07 VOICE";
        btn.title = "Voice unsupported in this browser";
        btn.disabled = true;
        if (picker) picker.style.display = "none";
        // S144-U-877: the Settings controls are off too, and the picker
        // says why instead of being an empty list.
        if (setOn) { setOn.checked = false; setOn.disabled = true; }
        if (setPicker) {
          setPicker.disabled = true;
          if (!setPicker.options.length) {
            const o = document.createElement("option");
            o.value = ""; o.textContent = "(voice not supported in this browser)";
            setPicker.appendChild(o);
          }
        }
        return;
      }
      btn.textContent = on ? "\ud83d\udd0a VOICE" : "\ud83d\udd07 VOICE";
      btn.title = on ? "Voice on - speaks Right Now headline changes" : "Voice off";
      btn.classList.toggle("active", on);
      if (picker) picker.style.display = on ? "" : "none";
      if (setOn && setOn.checked !== on) setOn.checked = on;
    }
    // S144-U-877: the Settings box turns voice on or off as the footer
    // button does (its change carries the new state; the click toggles).
    if (setOn) {
      setOn.addEventListener("change", () => {
        if (supported && setOn.checked !== on) btn.click();
        else paint();
      });
    }
    btn.addEventListener("click", () => {
      if (!supported) return;
      on = !on;
      try { localStorage.setItem("rc-voice-on", on ? "1" : "0"); } catch (_) {}
      paint();
      if (on) {
        try {
          synth.cancel();
          synth.speak(makeUtterance("voice on"));
        } catch (_) {}
      } else {
        try { synth.cancel(); } catch (_) {}
      }
    });
    paint();
    if (!supported) return;

    // Watch the Right Now action element for text changes; debounce so
    // partial-render flickers don't trigger speech.
    const actionEl = document.getElementById("rn-action");
    if (!actionEl) return;
    let lastSpoken = "";
    let lastSpokenTs = 0;
    let pending = null;
    const _MIN_INTERVAL_MS = 4000;
    const _DEDUP_MS = 60000;
    function maybeSpeak() {
      if (!on) return;
      const txt = (actionEl.textContent || "").replace(/^[\u25b6\u25ba\u26a0\ufe0f\s]+/, "").trim();
      if (!txt || txt === "-") return;
      if (/awaiting|loading|no advice/i.test(txt)) return;
      const now = Date.now();
      if (txt === lastSpoken && (now - lastSpokenTs) < _DEDUP_MS) return;
      if ((now - lastSpokenTs) < _MIN_INTERVAL_MS) return;
      lastSpoken = txt;
      lastSpokenTs = now;
      try {
        synth.cancel();   // stop any in-flight utterance
        synth.speak(makeUtterance(txt.slice(0, 200)));
      } catch (_) { /* swallow synth glitches */ }
    }
    new MutationObserver(() => {
      if (pending) clearTimeout(pending);
      pending = setTimeout(maybeSpeak, 800);
    }).observe(actionEl, { childList: true, subtree: true, characterData: true });
  })();

  // -- Console error pipe -------------------------------------------
  // (2026-04-25) Wires `window.onerror`, `unhandledrejection`, and
  // `console.error` to a server POST so JS exceptions in the live
  // dashboard land in RC's daily log without the user having to open
  // DevTools. Most "the panel went blank / nothing's updating" bugs
  // leave a JS trace; this makes them visible from the Legion side.
  // Throttled to <=2 posts/sec so a render-loop crash can't flood RC's
  // log file. The original console.error is preserved (DevTools still
  // shows it) - we just tee a copy server-side.
  (function setupConsoleErrorPipe() {
    let lastSend = 0;
    let dropCount = 0;
    // localStorage fallback queue (NOTE-008): when /api/console-error is
    // unreachable the browser used to silently lose the error, exactly
    // when the user most needs visibility. Now we queue failed posts
    // (capped at 50 entries / 100 KB) and flush them on the next
    // successful post. Survives tab reloads.
    const QUEUE_KEY = "rc-console-error-queue";
    const QUEUE_MAX = 50;
    const QUEUE_BYTES = 100 * 1024;
    function readQueue() {
      try {
        const raw = localStorage.getItem(QUEUE_KEY);
        return raw ? JSON.parse(raw) : [];
      } catch (_) { return []; }
    }
    function writeQueue(arr) {
      try {
        let trimmed = arr.slice(-QUEUE_MAX);
        let s = JSON.stringify(trimmed);
        // Drop oldest until under byte cap (handles long stack strings).
        while (s.length > QUEUE_BYTES && trimmed.length > 1) {
          trimmed = trimmed.slice(1);
          s = JSON.stringify(trimmed);
        }
        localStorage.setItem(QUEUE_KEY, s);
      } catch (_) { /* localStorage full / disabled - ignore */ }
    }
    function _dropQueuedEntry(entry) {
      // Heuristic identity: timestamp + message-prefix. Survives JSON
      // round-trip (object identity wouldn't). Collisions are unlikely
      // and benign - at worst we drop a near-duplicate which will replay
      // on the next pipe success.
      const cur = readQueue();
      const target = (entry.message || "").slice(0, 100);
      const idx = cur.findIndex(
        (e) => e.ts === entry.ts && (e.message || "").slice(0, 100) === target,
      );
      if (idx >= 0) {
        cur.splice(idx, 1);
        writeQueue(cur);
      }
    }
    function flushQueueAfterSuccess() {
      const queued = readQueue();
      if (!queued.length) return;
      // BACKLOG fix (2026-05-12): the original implementation called
      // `localStorage.removeItem(QUEUE_KEY)` BEFORE issuing replay fetches.
      // If the endpoint went down mid-flush (or any single fetch failed)
      // the queue was already gone - fire-and-forget meant every queued
      // entry was lost. Now the queue stays intact; each entry is dropped
      // individually on its own confirmed 2xx response. Persistent outages
      // leave entries queued for the next pipe-success flush (capped at
      // QUEUE_MAX=50 so localStorage can't grow unbounded).
      queued.forEach((entry, i) => {
        setTimeout(() => {
          try {
            fetch("/api/console-error", {
              method: "POST", cache: "no-store",
              headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ ...entry, _replay: true }),
            }).then((r) => {
              releaseBody(r); if (r && r.ok) _dropQueuedEntry(entry);  // RM-2174
              // Non-2xx -> leave queued; next flush will retry.
            }).catch(() => {
              // Network failure -> leave queued; next flush will retry.
            });
          } catch (_) {}
        }, i * 100);  // 10 Hz max replay so we don't trip the server throttle
      });
    }
    function send(payload) {
      const now = Date.now();
      if (now - lastSend < 500) {     // 2 Hz cap
        dropCount += 1;
        return;
      }
      lastSend = now;
      const body = {
        ...payload,
        url: location.href,
        ts: now / 1000,
        dropped_since_last: dropCount,
      };
      dropCount = 0;
      try {
        fetch("/api/console-error", {
          method: "POST", cache: "no-store",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }).then((r) => {
          releaseBody(r); if (r && r.ok) {  // RM-2174: the reply is never read
            flushQueueAfterSuccess();
          } else {
            // Non-2xx counts as a failure for queueing purposes.
            const q = readQueue(); q.push(body); writeQueue(q);
          }
        }).catch(() => {
          // Network failure / endpoint down - queue for next success.
          const q = readQueue(); q.push(body); writeQueue(q);
        });
      } catch (_) { /* don't recurse on send errors */ }
    }
    window.addEventListener("error", (e) => {
      const err = e.error || {};
      send({
        kind:    "window.error",
        message: e.message || err.message || "(no message)",
        source:  e.filename || "",
        lineno:  e.lineno || 0,
        colno:   e.colno  || 0,
        stack:   err.stack || "",
      });
    });
    window.addEventListener("unhandledrejection", (e) => {
      const r = e.reason;
      const isErr = r && typeof r === "object" && (r.message || r.stack);
      send({
        kind:    "unhandledrejection",
        message: typeof r === "string" ? r
                 : (isErr ? r.message : "(promise rejection)"),
        source:  "", lineno: 0, colno: 0,
        stack:   (isErr && r.stack) || "",
      });
    });
    // Tee console.error -> pipe. We don't tee console.warn/log - too
    // noisy and most real bugs surface as either thrown errors or
    // explicit console.error calls in our own code.
    const origErr = console.error.bind(console);
    console.error = function (...args) {
      origErr(...args);
      try {
        const msg = args.map((a) => {
          if (typeof a === "string") return a;
          if (a instanceof Error)    return a.message + "\n" + a.stack;
          try { return JSON.stringify(a); } catch (_) { return String(a); }
        }).join(" ");
        send({ kind: "console.error", message: msg.slice(0, 600),
               source: "", lineno: 0, colno: 0, stack: "" });
      } catch (_) {}
    };
  })();

  // -- Auto-reload on CSS/JS changes ---------------------------------
  // Polls /api/ui-version; when the hash changes, reload the page.
  // Keeps iPad in sync with Legion edits without needing manual refresh.
  (function autoReload() {
    let known = null;
    let rcVer = null;
    function stampFooter(uiHash) {
      // 2026-04-28: stamp BOTH the RC app version and the ui asset hash
      // in the footer so a quick glance tells you which build is live.
      let host = document.querySelector("footer .ui-version");
      if (!host) {
        host = document.createElement("span");
        host.className = "ui-version";
        const spacer = document.querySelector("footer .spacer");
        if (spacer) spacer.parentNode.insertBefore(host, spacer);
      }
      const v = rcVer ? `RC ${rcVer}` : "";
      const u = uiHash ? `ui ${uiHash}` : "";
      host.textContent = [v, u].filter(Boolean).join(" \u00b7 ");
      // RM-1013: the CSS ellipsizes a stamp too long for the footer row;
      // the title keeps the full stamp readable on hover.
      host.title = host.textContent;
    }
    // S144-U-649: both asks below are bounded and latched. check() used to
    // AWAIT a bare /api/health fetch before it asked /api/ui-version, so a
    // hung /api/health held the stamp and the auto-reload for good while
    // every 4 s tick started another pending ask; a hung /api/ui-version
    // piled up the same way; and a version that landed after the first
    // stamp (a failed first /api/health) never reached the footer. Now
    // each ask is aborted after STATE_POLL_TIMEOUT_MS (declared above
    // setupHttpFallback; it covers the body read), each holds an inflight
    // latch cleared in its finally, the version ask runs beside the
    // ui-version poll instead of in front of it, and a late version
    // repaints the stamp. Resolves to the parsed body, or null on a
    // non-2xx answer.
    let askingVer = false;
    let checking = false;
    async function _getJsonBounded(url) {
      const ctl = (typeof AbortController === "function")
                ? new AbortController() : null;
      const timer = ctl ? setTimeout(() => ctl.abort(), STATE_POLL_TIMEOUT_MS)
                        : null;
      try {
        const init = ctl ? { cache: "no-store", signal: ctl.signal }
                         : { cache: "no-store" };
        const r = await fetch(url, init).then(releaseUnlessOk);  // RM-2174
        return r.ok ? await r.json() : null;
      } finally {
        if (timer !== null) clearTimeout(timer);
      }
    }
    async function fetchRcVersion() {
      if (askingVer) return;
      askingVer = true;
      try {
        const h = await _getJsonBounded("/api/health");
        if (h && h.rc_version) {
          rcVer = h.rc_version;
          if (known !== null) stampFooter(known);
        }
      } catch (_) {
        /* a failed or aborted ask: the next tick asks again */
      } finally {
        askingVer = false;
      }
    }
    async function check() {
      if (rcVer === null) fetchRcVersion();
      if (checking) return;
      checking = true;
      try {
        const j = await _getJsonBounded("/api/ui-version");
        if (!j) return;
        if (known === null) {
          known = j.v;
          stampFooter(j.v);
          return;
        }
        if (j.v && j.v !== known) {
          try { sessionStorage.setItem("rc-just-reloaded", "1"); } catch (_) {}
          window.location.reload();
        }
      } catch (_) {
        /* ignore */
      } finally {
        checking = false;
      }
    }
    setInterval(check, 4000);
    check();
  })();

  // -- App-wide tooltip system ---------------------------------------
  // Replaces browser-native `title` tooltips across the whole UI:
  //   - larger readable font matching the muted-augments pill aesthetic
  //   - thin white border for pop-off-panel contrast
  //   - pinned to the cursor (offset ~14px), not the anchor, so it sits
  //     right next to where the eye is already looking
  //   - viewport-edge-aware: flips left/up from the cursor side if the
  //     tip would clip past the right/bottom edge
  //   - native `title` is stashed in `data-tt` on first hover and the DOM
  //     `title` is cleared so Chromium's delayed popup never shadows ours.
  // Event delegation on document.body - catches dynamically-rendered
  // elements too (champion-pill, item tiles, etc.) without re-init.
  // S144-U-849: a keyboard focus (:focus-visible) shows the same tooltip,
  // anchored under the focused control instead of at the cursor; focusout,
  // Escape or a click hides it. The focus path reads a native title and
  // never strips it, so a screen-reader user keeps the control's name.
  (function initTooltips() {
    const tip = document.createElement("div");
    tip.className = "app-tooltip";
    document.body.appendChild(tip);
    let activeEl = null;
    let byFocus = false;     // S144-U-849: shown for keyboard focus
    let hideTimer = null;
    const MARGIN = 6;        // viewport-edge breathing room
    const OFFSET = 6;        // gap between cursor and tip (small -> "just beneath cursor")
    let cursorX = 0, cursorY = 0;
    let plainWords = null;   // S144-U-1046: the tip's unwrapped words
    const TT_SEL = "[title], [data-tt], [data-tt-html]";

    // S144-U-851: a hover lifts the native title (so the browser's own
    // tooltip never doubles the app tip) only while the pointer is inside
    // the control, and puts it back when the pointer leaves. A title is a
    // control's accessible description (or its name), so stripping it for
    // good took the words from a screen reader after one mouse pass. While
    // lifted, the words ride on aria-description (only when the control
    // has no description of its own).
    const lifted = new Set();          // controls whose title is lifted now
    const restoredAs = new WeakMap();  // control -> the title we put back
    const AD_MARK = "data-tt-ad";      // aria-description set by this code
    // S144-U-852: the data-tt this code COPIED from a title. When a panel
    // later clears that title (a pick with no "why") and data-tt still
    // holds the copy, the copy is stale: drop it, so the next hover or
    // focus never shows words that are no longer on screen. A data-tt the
    // panel wrote itself is never in this map, so it is never dropped.
    const copied = new WeakMap();
    function dropStaleCopy(el) {
      // S144-U-858: an empty title is no title (a panel writes "" to clear).
      if (el.getAttribute("title") || lifted.has(el) || !copied.has(el)) {
        return;
      }
      const c = copied.get(el);
      copied.delete(el);
      restoredAs.delete(el);
      if (el.getAttribute("data-tt") === c) el.removeAttribute("data-tt");
    }
    function capture(el) {
      dropStaleCopy(el);
      if (el.hasAttribute("title")) {
        const t = el.getAttribute("title");
        // A title we put back that nobody has changed since is not newer
        // than data-tt: keep data-tt (a panel may have updated it).
        const ours = restoredAs.get(el);
        if (t && !(ours !== undefined && ours === t &&
                   el.hasAttribute("data-tt"))) {
          if (el.getAttribute("data-tt") !== t) copied.set(el, t);
          el.setAttribute("data-tt", t);
        }
        restoredAs.delete(el);
        if (t) el.removeAttribute("title");  // S144-U-875: "" stays
        // S144-U-856: a re-lift (the panel retitled a lifted control)
        // rewrites the aria-description this code set; a panel's own
        // description is still never touched.
        if (t && (el.hasAttribute(AD_MARK) ||
                  (!el.hasAttribute("aria-description") &&
                   !el.hasAttribute("aria-describedby")))) {
          el.setAttribute("aria-description", t);
          el.setAttribute(AD_MARK, "");
        }
        if (t) {
          lifted.add(el);
          watchTitle(el);
        }
      }
      return el.getAttribute("data-tt") || "";
    }
    // S144-U-856: a panel that writes a NEW title while the control's title
    // is lifted (pointer inside) or while its tip is shown by focus. The
    // tooltip never saw it: the tip and the aria-description kept the old
    // words, and the new title brought the browser's own tooltip up beside
    // the app tip. Watch the title of each control lifted or shown: lift a
    // new one again, and let the shown tip re-read its words.
    const retitled = (typeof MutationObserver === "function")
      ? new MutationObserver((recs) => {
          const seen = new Set();
          for (const r of recs) {
            const el = r.target;
            if (seen.has(el)) continue;
            const nt = el.getAttribute("title");
            if (nt === "") {
              seen.add(el);
              titleEmptied(el);
              continue;
            }
            if (!nt) continue;
            seen.add(el);
            if (lifted.has(el)) capture(el);
            if (el === activeEl && tip.classList.contains("show") &&
                !el.hasAttribute("data-tt-html")) {
              const t = el.getAttribute("title") ||
                        el.getAttribute("data-tt") || "";
              if (t) {
                setWords(t);
                requestAnimationFrame(place);
              }
            }
          }
        })
      : null;
    // S144-U-858: a panel that EMPTIES the title (title = "", the TFT board
    // cue when no unit is below) cleared its words. The observer skipped
    // it: a shown tip kept the old words, and title="" counted as a live
    // title, so the data-tt copy came back on the next hover. Drop the
    // lift and this code's aria-description, drop the copy, and hide a
    // shown tip with no words left (a data-tt the panel wrote is kept).
    function titleEmptied(el) {
      if (lifted.has(el)) {
        lifted.delete(el);
        if (el.hasAttribute(AD_MARK)) {
          el.removeAttribute(AD_MARK);
          el.removeAttribute("aria-description");
        }
      }
      dropStaleCopy(el);
      if (el === activeEl && tip.classList.contains("show") &&
          !el.hasAttribute("data-tt-html")) {
        const t = el.getAttribute("data-tt") || "";
        if (t) {
          setWords(t);
          requestAnimationFrame(place);
        } else {
          hide();
        }
      }
    }
    function watchTitle(el) {
      if (retitled) {
        retitled.observe(el, { attributes: true, attributeFilter: ["title"] });
      }
    }
    function restoreTitle(el) {
      lifted.delete(el);
      if (el.hasAttribute(AD_MARK)) {
        el.removeAttribute(AD_MARK);
        el.removeAttribute("aria-description");
      }
      if (el.hasAttribute("title")) return;  // a panel set a fresh one
      const t = el.getAttribute("data-tt");
      if (!t) return;
      el.setAttribute("title", t);
      restoredAs.set(el, t);
    }
    // S144-U-872: a titled control inside a titled control (a Home match
    // card's item icon). A pointer that lands straight on the inner one
    // lifted only its title; with it gone, the nearest titled ancestor's
    // words became the browser's own tooltip beside the app tip. Lift
    // every titled ancestor too, as crossing its own area first does, up
    // to a title="" (no advisory text, so nothing above it can show).
    // restoreLeft puts each back once the pointer is out of it.
    function liftAncestors(el) {
      for (let a = el.parentElement; a; a = a.parentElement) {
        if (!a.hasAttribute("title")) continue;
        if (!a.getAttribute("title")) return;
        capture(a);
      }
    }
    // S144-U-874: the control a hover or focus on `node` belongs to. A
    // node with no words (data-tt="", data-tt-html="") is no tooltip node,
    // the same as an untitled one: walk on up to the nearest node with
    // words, so its tip shows (and its title is lifted) instead of the
    // browser's own tooltip. A title="" node stops the walk: the HTML "no
    // advisory text", so show() finds no words there, as the browser does.
    // S144-U-875: and a hover keeps that title="" (capture never strips
    // an empty title), so a titled ancestor's words never reach the
    // browser's own tooltip over it, and the panel's "" is not lost.
    function tipTarget(node) {
      let el = node && node.closest ? node.closest(TT_SEL) : null;
      while (el) {
        dropStaleCopy(el);
        if (el.hasAttribute("title") || el.getAttribute("data-tt") ||
            el.getAttribute("data-tt-html")) {
          return el;
        }
        const up = el.parentElement;
        el = up ? up.closest(TT_SEL) : null;
      }
      return null;
    }
    // Put back every lifted title the pointer is no longer inside.
    function restoreLeft(into) {
      for (const el of Array.from(lifted)) {
        if (!(into && el.isConnected && el.contains(into))) restoreTitle(el);
      }
    }
    // Word-wrap content at 6 words per line. Keeps the tooltip visually
    // narrow + predictable instead of relying on CSS max-width which
    // produced awkward wrap points near screen edges. s218: explicit
    // "\n" boundaries stay rows. S144-U-833: the wrap lives in
    // lib/tooltip_wrap.js and never splits a parenthetical group, so a
    // "(455 player games)." count stays with its words.
    function wrapSixWords(text) {
      return wrapTooltipText(text);
    }
    function setWords(text) {
      plainWords = text;
      tip.textContent = wrapSixWords(text);
    }
    // S144-U-1046: the small form, for a focus tip with no room at full
    // size. Its rows fill the window's width instead of breaking at six
    // words (.app-tooltip.compact in base.css).
    function setCompact(on) {
      if (tip.classList.contains("compact") === on) return;
      tip.classList.toggle("compact", on);
      if (plainWords !== null) {
        tip.textContent = on ? plainWords : wrapSixWords(plainWords);
      }
    }
    // The box a focus tip stays clear of: the control with the tip words
    // and, when it sits in a label, the label's own words (they name it).
    function anchorBox(el) {
      const r = el.getBoundingClientRect();
      const box = { left: r.left, top: r.top, bottom: r.bottom };
      const label = el.closest("label");
      for (const n of label && label !== el ? label.children : []) {
        const c = n.getBoundingClientRect();
        if (!c.height) continue;
        box.top = Math.min(box.top, c.top);
        box.bottom = Math.max(box.bottom, c.bottom);
      }
      return box;
    }
    // The top for a focus tip `h` high: under the control, else above it,
    // else null. It is never painted over the control it describes.
    function clearTop(ar, h) {
      const below = ar.bottom + OFFSET;
      if (below + h <= window.innerHeight - MARGIN) return below;
      const above = ar.top - OFFSET - h;
      return above >= MARGIN ? above : null;
    }
    // RM-2279: where the browser scrolls a Tab stop to depends on the page
    // above it (a wider face makes the page longer), so whether a tip had
    // room was luck: at 320x256 one Settings tip was left out on Linux and
    // shown on Windows. Once per focus, when neither side has room but the
    // control and the tip fit in the window together, scroll the page the
    // least that gives one side room. Later scrolls never nudge, so a tip
    // the user scrolls out of room is still left out.
    let nudge = false;
    function nudgeFor(ar, h) {
      const vh = window.innerHeight;
      if (ar.bottom - ar.top + OFFSET + h + 2 * MARGIN > vh) return false;
      // Whole pixels, away from zero (RM-2292): the browser drops the fraction,
      // and a tip 0.39 px short of room stayed hidden.
      const down = Math.ceil(ar.bottom + OFFSET + h - (vh - MARGIN));  // room below
      const up = Math.floor(ar.top - OFFSET - h - MARGIN);  // room above (< 0)
      const before = window.scrollY;
      window.scrollBy({ top: Math.abs(up) < down ? up : down, behavior: "instant" });
      return window.scrollY !== before;
    }
    // Placement (2026-04-24 rewrite): tooltip always sits immediately
    // below-right of the cursor, with viewport-edge clamping that pulls
    // it back inside if the natural position would clip. Previous build
    // used quadrant-based flipping (left of cursor in right half of
    // screen, above cursor in bottom half) which felt like the tip
    // "jumped" between anchor positions; user wants a single consistent
    // direction relative to cursor. UI scale v2 (2026-05-23) retired
    // the body { zoom } feature, so the zoom-compensation divisor that
    // sat in this function is gone - all coords are now in plain
    // viewport CSS pixels.
    function place() {
      if (byFocus && !(activeEl && activeEl.isConnected)) { hide(); return; }
      tip.style.left = "-9999px"; tip.style.top = "-9999px";
      setCompact(false);
      let tr = tip.getBoundingClientRect();
      // S144-U-849: a focus tip sits under its control's left edge, or
      // above it when the viewport has no room below. S144-U-1046: with
      // room on neither side it takes the small form, and with no room for
      // that either it is not painted (a later scroll may make room).
      let ar = null, clear = null;
      if (byFocus) {
        ar = anchorBox(activeEl);
        clear = clearTop(ar, tr.height);
        if (clear === null) {
          setCompact(true);
          tr = tip.getBoundingClientRect();
          clear = clearTop(ar, tr.height);
        }
        if (clear === null && nudge && nudgeFor(ar, tr.height)) {
          ar = anchorBox(activeEl);
          clear = clearTop(ar, tr.height);
        }
        nudge = false;
      }
      tip.style.visibility = byFocus && clear === null ? "hidden" : "";
      const trW = tr.width;
      const trH = tr.height;
      const vw  = window.innerWidth;
      const vh  = window.innerHeight;
      // Default: just below-right of the cursor.
      let left = cursorX + OFFSET;
      let top  = cursorY + OFFSET;
      if (byFocus) {
        left = ar.left;
        if (clear !== null) top = clear;
      }
      // Edge clamp: if the natural position runs off the right or bottom,
      // pull back inside the viewport. Reading order is preserved (still
      // grows down + right whenever there's room) without flipping above
      // or to the left of the cursor unless absolutely required by space.
      if (left + trW > vw - MARGIN) left = vw - trW - MARGIN;
      if (top  + trH > vh - MARGIN) top  = vh - trH - MARGIN;
      if (left < MARGIN) left = MARGIN;
      if (top  < MARGIN) top  = MARGIN;
      tip.style.left = left + "px";
      tip.style.top  = top  + "px";
    }
    function show(el, focus) {
      // s162 v9: rich tooltips. If `data-tt-html` is set, render it as
      // rich markup - rebuilt from an allowlist (div / span / b / i / br
      // + class) by lib/helpers.renderTooltipHtml, never via innerHTML, so
      // attribute text cannot execute (CodeQL js/xss-through-dom). Falls
      // back to plain `data-tt`/`title` text-only path otherwise.
      // S144-U-849: the focus path reads the title without stripping it.
      const html = el.getAttribute("data-tt-html");
      if (focus) dropStaleCopy(el);  // S144-U-852
      const text = focus
        ? (el.getAttribute("title") || el.getAttribute("data-tt") || "")
        : capture(el);
      if (!html && !text) return false;
      activeEl = el;
      byFocus = !!focus;
      nudge = byFocus;
      watchTitle(el);  // S144-U-856: a new title re-reads the shown tip
      if (html) {
        plainWords = null;
        renderTooltipHtml(tip, html);
      } else {
        setWords(text);
      }
      tip.classList.add("show");
      requestAnimationFrame(place);
      if (!focus && unplaced) {
        unplaced.observe(document.body, { childList: true, subtree: true });
      }
      return true;
    }
    function hide() {
      activeEl = null;
      byFocus = false;
      tip.classList.remove("show");
    }
    // RM-2213: a panel that moves or removes the hovered control. Blink's
    // BoundaryEventDispatchTracksNodeRemoval (on in the Electron 45.0.0
    // rc-shell ships; Playwright driver 1.59.0 launches it disabled, 1.65.3
    // leaves it on) keeps the removed node's nearest ancestor as "where the
    // pointer was": the control gets no mouseout, and no mouseover fires at
    // all when that ancestor is what the pointer is over now. The tip then
    // stayed up (and followed the pointer) and the lifted title was never
    // put back. Ask the page, once it has settled, what is under the
    // resting pointer. A same-spot move keeps the tip without a blink.
    function recheckPointer() {
      const under = document.elementFromPoint(cursorX, cursorY);
      if (lifted.size) restoreLeft(under);
      if (!activeEl || byFocus) return;
      if (under && activeEl.isConnected && activeEl.contains(under)) return;
      clearTimeout(hideTimer);
      const el = tipTarget(under);
      if (el && show(el)) liftAncestors(el);
      else hide();
    }
    const unplaced = (typeof MutationObserver === "function")
      ? new MutationObserver((recs) => {
          const held = Array.from(lifted);
          if (activeEl && !byFocus) held.push(activeEl);
          if (!held.length) { unplaced.disconnect(); return; }
          const hit = (n) => held.some((el) => n.contains(el));
          if (recs.some((r) => Array.from(r.removedNodes).some(hit))) {
            requestAnimationFrame(recheckPointer);
          }
        })
      : null;
    // Track cursor continuously - mousemove fires during hover so the tip
    // follows the pointer if the user drags the cursor inside the anchor.
    // A focus-shown tip stays on its control.
    document.body.addEventListener("mousemove", e => {
      cursorX = e.clientX; cursorY = e.clientY;
      if (activeEl && !byFocus) place();
    });
    document.body.addEventListener("mouseover", e => {
      cursorX = e.clientX; cursorY = e.clientY;
      // S144-U-860: a re-render that REMOVES the hovered control fires no
      // mouseout on it; Chrome only fires mouseover on whatever is under
      // the resting pointer now. An untitled node there returned early
      // below, so the tip stayed up naming a control that is gone (and
      // followed the pointer). Hide a tip whose control left the page
      // first, and put back the titles the pointer has left (the removed
      // node's included).
      if (activeEl && !activeEl.isConnected) {
        if (lifted.size) restoreLeft(e.target);
        hide();
      }
      const el = tipTarget(e.target);
      if (!el) return;
      if (el === activeEl) {
        // S144-U-873: a move inside the shown control (from its label
        // span onto its own padding, or back in within the 80 ms) fires
        // a mouseout that armed the hide; keep the tip up.
        if (!byFocus) clearTimeout(hideTimer);
        // Back inside the shown control: lift a title put back on the
        // way out, so the browser's tooltip does not double the app tip.
        if (el.hasAttribute("title")) capture(el);
        liftAncestors(el);
        return;
      }
      // S144-U-876: a control with no words (title="") cancelled the
      // hide its neighbour's mouseout armed, so the neighbour's tip stayed
      // up over it. Only a tip that shows takes the pending hide away.
      if (show(el)) {
        clearTimeout(hideTimer);
        liftAncestors(el);
      }
    });
    document.body.addEventListener("mouseout", e => {
      if (lifted.size) restoreLeft(e.relatedTarget);
      const el = e.target.closest && e.target.closest(TT_SEL);
      if (!el) return;
      if (byFocus) return;  // the pointer does not own a focus-shown tip
      clearTimeout(hideTimer);
      hideTimer = setTimeout(hide, 80);
    });
    // S144-U-1046: words held in data-tt (or on an ancestor) are drawn for
    // the eye only: a screen reader never got them, and a tip with no room
    // is not drawn at all. Put them on the focused control, as its
    // aria-description, while it has focus. A control with a title or a
    // description of its own is left alone.
    let described = null;    // { el, src }: src holds the words
    const reworded = (typeof MutationObserver === "function")
      ? new MutationObserver(() => { if (described) sayWords(); })
      : null;
    function sayWords() {
      const { el, src } = described;
      let t = src.getAttribute("title") || src.getAttribute("data-tt") || "";
      if (src.getAttribute("data-tt-html")) {
        // Rich markup: the words show() has just drawn, one space between
        // its blocks. (innerText is empty while the tip is not painted.)
        const bits = [];
        const walk = document.createTreeWalker(tip, NodeFilter.SHOW_TEXT);
        while (walk.nextNode()) bits.push(walk.currentNode.data);
        t = bits.join(" ");
      }
      const words = t.split(/\s+/).filter(Boolean).join(" ");
      if (words) el.setAttribute("aria-description", words);
      else el.removeAttribute("aria-description");
    }
    function undescribe() {
      if (!described) return;
      if (reworded) reworded.disconnect();
      described.el.removeAttribute("aria-description");
      described = null;
    }
    function describe(el, src) {
      undescribe();
      if (el.getAttribute("title") || el.hasAttribute("aria-description") ||
          el.hasAttribute("aria-describedby")) return;
      described = { el, src };
      sayWords();
      if (reworded && !src.getAttribute("data-tt-html")) {
        reworded.observe(src, { attributes: true, attributeFilter: ["title", "data-tt"] });
      }
    }
    document.addEventListener("focusout", undescribe);
    // S144-U-849: keyboard focus. Only a :focus-visible focus shows the
    // tip, so a mouse click that focuses a control adds no second one.
    document.addEventListener("focusin", e => {
      const t = e.target;
      if (!t || !t.matches || !t.matches(":focus-visible")) return;
      const el = tipTarget(t);
      if (!el) return;
      // S144-U-876: a Tab onto a control with no words lets the last
      // focus tip go (the focusout hide stays armed).
      if (show(el, true)) {
        clearTimeout(hideTimer);
        describe(t, el);
      }
    });
    document.addEventListener("focusout", () => {
      if (!byFocus) return;
      clearTimeout(hideTimer);
      hideTimer = setTimeout(() => { if (byFocus) hide(); }, 0);
    });
    // Bubble phase: lib/escape_layers.js owns the ONE capture-phase Escape
    // listener. It only prevents the default, so this still sees the press.
    document.addEventListener("keydown", e => {
      if (e.key === "Escape" && activeEl) hide();
    });
    // Kill any stuck tip when the anchor scrolls / resizes / user clicks.
    // A focus-shown tip follows its control through a scroll (a Tab stop
    // scrolled into view must not lose its tip).
    window.addEventListener("scroll", () => {
      if (byFocus && activeEl && activeEl.contains(document.activeElement)) {
        place();
      } else {
        hide();
      }
    }, true);
    window.addEventListener("resize", hide);
    document.body.addEventListener("click", hide, true);
  })();

  // ----- AUDIT 2026-04-28 - proposals 3.3, 3.6 + 4.4, 2.1 -----
  // Sticky-header compression on scroll + skeleton loaders + health
  // rollup dot + cost-tile poll. All passive - no-ops if the target
  // elements are absent.
  (function rcAuditUiEnhancements() {
    const header = document.querySelector("header");
    const COMPRESS_AT = 200;
    if (header) {
      // 3.3 - compress on scroll-Y > 200, restore below.
      window.addEventListener("scroll", () => {
        const y = window.scrollY || document.documentElement.scrollTop || 0;
        if (y > COMPRESS_AT) header.dataset.compressed = "1";
        else delete header.dataset.compressed;
      }, { passive: true });

      // 4.4 - health rollup dot ("claude cost pill" - tooltip carries
      // Claude $/day + supervisor + vision health). 2026-04-29: moved
      // from the header to the footer (right of mode-pill) per user -
      // it was visually distracting in the header.
      try {
        let dot = document.querySelector(".health-dot");
        if (!dot) {
          dot = document.createElement("span");
          dot.className = "health-dot yellow";
          dot.title = "Loading...";
          dot.setAttribute("data-tt", "Loading...");
          const footer = document.querySelector("footer");
          const modePill = document.getElementById("mode-pill");
          if (modePill && modePill.parentNode === footer) {
            // Insert right after mode-pill (so order is mode -> dot -> next pill).
            modePill.parentNode.insertBefore(dot, modePill.nextSibling);
          } else if (footer) {
            footer.appendChild(dot);
          } else {
            // Last-ditch fallback to header so the JS doesn't no-op.
            header.appendChild(dot);
          }
        }
        // S144-U-650: the ask below is bounded and latched. It used to be a
        // bare fetch whose failure was swallowed, so a hung ask stayed
        // pending for good while every 15 s tick started another, and a
        // failed or hung ask left the dot as it was - "Loading..." before
        // the first answer, or a confident green with the last good
        // tooltip while the health route was down. Now the ask (and its
        // body read) is aborted after STATE_POLL_TIMEOUT_MS (declared above
        // setupHttpFallback), one ask is out at a time, and a failed,
        // malformed or timed-out ask paints the Y-13 "unknown" ring until
        // the next answer repaints the dot.
        // S144-U-829: the dot is a named image; its tooltip lines are its
        // accessible name too, so the verdict is never colour only.
        dot.setAttribute("role", "img");
        const setDotWords = (lines) => {
          dot.title = lines.join("\n");
          dot.setAttribute("data-tt", dot.title);
          dot.setAttribute("aria-label", lines.join(". "));
        };
        if (!dot.hasAttribute("aria-label")) {
          dot.setAttribute("aria-label", "Health: checking");
        }
        let askingHealth = false;
        const paintHealthUnknown = () => {
          dot.classList.remove("green","yellow","red","unknown");
          dot.classList.add("unknown");
          setDotWords(["Health: unknown",
                       "The last check failed or timed out"]);
        };
        const refreshHealth = () => {
          if (askingHealth) return;
          askingHealth = true;
          const ctl = (typeof AbortController === "function")
                    ? new AbortController() : null;
          const timer = ctl ? setTimeout(() => ctl.abort(), STATE_POLL_TIMEOUT_MS)
                            : null;
          fetch("/api/health/all", ctl ? { signal: ctl.signal } : undefined)
            .then(r => r.ok ? r.json() : releaseBody(r))  // RM-2174
            .then(j => {
              if (!j || typeof j !== "object") { paintHealthUnknown(); return; }
              // S144-U-829: the verdict and every sub-probe in words
              // (lib/health_dot_text.js). A block it cannot read says
              // "not read", never a "?", a raw key or a default value.
              const view = healthDotView(j);
              // Y-13: "unknown" is a real status; drop it like the others.
              dot.classList.remove("green","yellow","red","unknown");
              dot.classList.add(view.cls);
              setDotWords(view.lines);
            })
            .catch(() => { paintHealthUnknown(); })
            .finally(() => {
              if (timer !== null) clearTimeout(timer);
              askingHealth = false;
            });
        };
        refreshHealth();
        setInterval(refreshHealth, 15000);
      } catch (e) { /* never let the dot break the dashboard */ }
    }

    // 3.7 - Hot-reload poller (2026-04-30). Polls /api/asset-stamp
    // every 3s; on mtime increase, hard-reload the page so CSS/JS
    // edits Legion-side land on a secondary display without
    // an alt-tab. Disabled if `localStorage.rc_hot_reload === '0'`.
    (function _hotReloadInit() {
      try {
        if (localStorage.getItem("rc_hot_reload") === "0") return;
      } catch (_) {}
      let baseline = null;
      // S144-U-650: one bounded ask at a time. A hung /api/asset-stamp ask
      // used to stay pending for good while every 3 s tick started another
      // behind it; now the ask and its body read are aborted after
      // STATE_POLL_TIMEOUT_MS and the latch is cleared in the finally.
      let asking = false;
      const tick = async () => {
        if (document.hidden || asking) return;
        asking = true;
        const ctl = (typeof AbortController === "function")
                  ? new AbortController() : null;
        const timer = ctl ? setTimeout(() => ctl.abort(), STATE_POLL_TIMEOUT_MS)
                          : null;
        try {
          const r = await fetch("/api/asset-stamp", ctl
            ? { cache: "no-store", signal: ctl.signal } : { cache: "no-store" })
            .then(releaseUnlessOk);  // RM-2174
          if (!r.ok) return;
          const j = await r.json();
          const m = +j.mtime || 0;
          if (!baseline) { baseline = m; return; }
          if (m > baseline + 0.5) {
            // Avoid reload storms while the file is mid-write.
            setTimeout(() => location.reload(), 250);
          }
        } catch (_) {
          /* network blip or timeout; try again next tick */
        } finally {
          if (timer !== null) clearTimeout(timer);
          asking = false;
        }
      };
      tick();
      setInterval(tick, 3000);
    })();
    // (The 3.6 loading-skeleton block that lived here was removed
    // 2026-07-01: dormant dead code - nothing ever set its opt-in attribute
    // and its strip event was never dispatched anywhere. The "-" sentinel is
    // the approved no-data display. Guard: tests/test_rc_skel_removed.py.)
  })();
