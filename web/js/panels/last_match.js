/* s219: Last Match panel.
 *
 * Renders the post-game review for the most recent match: a League match
 * captured in data/match_history.db, or, when a TFT game ended later, that
 * game (kind "tft", #lm-tft; its round-by-round half is tft_postmatch.js).
 * Wired into main.js via
 * applyView("last-match") -> wireLastMatchOnce() + fetchAndRenderLastMatch().
 *
 * Data shape from /api/last-match (see dashboard/builders._build_last_match):
 *   {
 *     found, match: {id, mode, champion, grade, kda_str, kda_ratio,
 *                    duration_s, kills/deaths/assists, cs, cs_per_min,
 *                    gold, gold_per_min, kp_pct, gold_share_pct, ds_picks: [...]},
 *     history_count, quick_review: {right, wrong_team, my_chronic}
 *   }
 * Each Quick Review item is {text, why} - `why` becomes the data-tt-html
 * tooltip on hover so the analysis stays explainable.
 *
 * Champion deep-link: clicking the champion name stashes the champion to
 * sessionStorage.rc-history-focus-champion and routes to view-history
 * (mirrors the s218 Home Tonight's Pick "Jinx" name behavior).
 *
 * Deep Review button: stashes the match id to
 * sessionStorage.rc-replay-focus-match and routes to view-replay so
 * the Replay page auto-selects this match. The Replay view itself
 * is the s220 S5 "deep review" target (per-frame scrubber + event
 * ribbon over Match-V5 timeline).
 */

// CHAMPS.byId is async-hydrated from /data/champions_index.json by
// the items_index.js loader. Until that fetch resolves, byId is {} -
// the team-comp row renderer falls back to a numeric id label so it
// stays informative rather than blank. ITEMS.version drives item
// icon paths so we stay current with the patch.
import { CHAMPS, ITEMS, DDRAGON_FALLBACK_VERSION, _resolveChampId } from '../lib/items_index.js';
// Item C (s220): rich DDragon item tooltips via the shared app-wide
// data-tt-html plumbing - same lib champ_select.js uses (s213).
import { itemTooltipHtml, preloadLolDescriptions } from '../lib/lol_descriptions.js';
import { requestView } from '../lib/state.js';
// s220 PGR S2: phases-that-mattered (WPA decomposition of the timeline).
import { fetchAndRenderPhases, clearPhases, waitPhases } from './post_game_phases.js';
import { matchFamily } from '../lib/match_family.js';
// Item 275 PGR S2: "your build, graded by your career" - career item-WPA
// + skill-WPA chips on this match's actual loadout.
import { renderPgrBuildWpa, waitPgrBuildWpa } from './pgr_build_wpa.js';
// PGR reframe S3: win-prob "phases that mattered" graph (inline SVG of the
// team win-probability curve over game time). Consumes /api/post-game-wpa.
import { renderPgrWinprob, clearWinprob, waitWinprob } from './pgr_winprob.js';
// PGR reframe S4: lane / role comparison (operator vs same-role enemy,
// final stats). Consumes the /api/last-match roster already in hand.
import { renderPgrLaneCompare } from './pgr_lane_compare.js';
// PGR reframe S5: descriptive loadout strip (mode-aware runes/augments +
// summoner spells). Consumes enriched.runes / arena_augments / spells.
import { renderPgrLoadout, waitPgrLoadout } from './pgr_loadout.js';
// Task 7 (spec 7.2): PGR player-snapshot adapter. Presentational-only
// component (Task 5); _buildPgrSnapshotModel assembles its model
// client-side from the last-match `m` + the /api/post-game-rubric
// payload already fetched by _setHeroRoleGrade - no new fetch.
import { renderPlayerSnapshot } from './player_snapshot.js';
import { releaseBody } from '../lib/helpers.js';
import { mountTftPostmatch } from './tft_postmatch.js';
import { isTftPost } from '../lib/tft_view_phase.js';
// S144-U-825: the benchmark cohort in words on the Gold% / KP% / Damage tooltips.
import { setCellCohortTooltip } from '../lib/bench_cohort.js';
// S144-U-895: a folded game (URF, ARAM Mayhem) named by its own name.
import { foldedModeWord } from '../lib/mode_words.js';
import { rosterScoreTip } from '../lib/roster_score_tip.js';

// Numeric summoner-spell id -> DDragon filename. Covers SR + ARAM common
// set and the Arena (CHERRY) pair. Source: DDragon summoner.json
// (data/meta/ddragon_summoner_spells.json); every entry is pinned to it by
// tests/snapshot_panels/test_pgr_arena_summoner_spells.py (S144-U-533).
// Extend if a new spell ships.
const SUMMONER_SPELL_BY_ID = {
  1:  "SummonerBoost",           // Cleanse
  3:  "SummonerExhaust",
  4:  "SummonerFlash",
  6:  "SummonerHaste",           // Ghost
  7:  "SummonerHeal",
  11: "SummonerSmite",
  12: "SummonerTeleport",
  13: "SummonerMana",            // Clarity
  14: "SummonerDot",             // Ignite
  21: "SummonerBarrier",
  30: "SummonerPoroRecall",
  31: "SummonerPoroThrow",
  32: "SummonerSnowball",        // legacy ARAM Mark
  39: "SummonerSnowURFSnowball_Mark", // current ARAM Mark
  54: "Summoner_UltBookPlaceholder",
  55: "Summoner_UltBookSmitePlaceholder", // ult-book smite
  2201: "SummonerCherryHold",    // Flee (Arena)
  2202: "SummonerCherryFlash",   // Flash (Arena)
};

function _ddragonVersion() {
  // Unpinned s219 v3: local mirror auto-refreshes via tools/ddragon_mirror_refresh.py
  // (item 101, RC-DDragonMirrorRefresh daily); ITEMS.version drives all asset
  // URLs. Hardcoded fallback only fires before items_index.json loads.
  return (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
}

// onerror chain: try local at current ITEMS.version first; on 404 fall
// back to the official DDragon CDN at the same version. Mirrors the
// active_match.js cdnRetry pattern. Stays in place as a safety net for
// the gap between a new patch on DDragon and the next RC-DDragonMirrorRefresh
// run (daily 03:30).
function _onErrCdnFallback(ver, kind, id) {
  // kind = "item" | "spell" - only used to build the CDN url.
  // id is the BARE item id / spell key: this appends ".png" itself (RM-967).
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/${kind}/${id}.png`;
  return (
    `if(this.dataset.cdn){this.style.visibility='hidden';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`
  );
}

// The shared DDragon item-icon URL builder: local mirror, by item id, patch
// from ITEMS.version. Exported for the Replay scrubber's item column
// (dev.js, RM-857) so that panel carries no second builder.
export function _itemIconUrl(iid) {
  return iid ? `/data/ddragon/${_ddragonVersion()}/img/item/${iid}.png` : "";
}
// S144-U-539: an icon names its item from the items index (ITEMS.byId,
// web/data/items_index.json) on alt and title, escaped, so a roster row is
// never seven anonymous icons while /api/dictionary/items is absent. An
// explicit title wins; an id the index does not know stays unnamed.
function _itemName(iid) {
  const n = ITEMS && ITEMS.byId ? ITEMS.byId[String(iid)] : "";
  return typeof n === "string" ? n.trim() : "";
}
function _itemImgTag(iid, cls = "", title = "") {
  if (!iid) return "";
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/item/${iid}.png`;
  const onErr = _onErrCdnFallback(ver, "item", iid);
  const name = (title ? String(title) : "") || _itemName(iid);
  const safeName = name ? _escHtml(name) : "";
  const safeTitle = safeName ? `title="${safeName}"` : "";
  // Item C (s220): rich DDragon tooltip via the app-wide data-tt-html
  // plumbing (mirrors champ_select.js). itemTooltipHtml() returns ""
  // until /api/dictionary/items lands; the rc:lol-descriptions-ready
  // listener triggers a re-render so icons pick up the attr next paint.
  const lolHtml = itemTooltipHtml(iid);
  const ttAttr = lolHtml ? ` data-tt-html="${lolHtml.replace(/"/g, "&quot;")}"` : "";
  return `<img class="${cls}" src="${localUrl}" alt="${safeName}" ${safeTitle}${ttAttr} loading="lazy" onerror="${onErr}">`;
}

function _summonerIconUrl(sid) {
  const key = SUMMONER_SPELL_BY_ID[sid];
  return key ? `/data/ddragon/${_ddragonVersion()}/img/spell/${key}.png` : "";
}
function _summonerImgTag(sid, cls = "") {
  const key = SUMMONER_SPELL_BY_ID[sid];
  if (!key) return "";
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/spell/${key}.png`;
  const onErr = _onErrCdnFallback(ver, "spell", key);
  return `<img class="${cls}" src="${localUrl}" alt="spell ${sid}" loading="lazy" onerror="${onErr}">`;
}

let _wired = false;
// Item C (s220): cached so the rc:lol-descriptions-ready listener can
// re-render once the DDragon item-description fetch resolves.
let _lastData = null;
// S144-U-944: true once renderLastMatch has painted anything (a review or
// an empty state), so a failed live fetch knows whether the view still
// shows the index.html "loading..." placeholder.
let _lmPainted = false;
// S144-U-1088: request generations. A /api/last-match answer renders unless a
// newer request's answer already has (_reviewShown), so a good answer still
// lands when the newer request fails. Only the newest render's grade may paint
// the snapshot card. So a slow answer for the game before never lands on the
// new one. _gradeFor is the match id whose grade the card shows, null when it
// shows none.
// Guard: tests/snapshot_panels/test_pgr_late_answer_never_repaints_s144u1088.py.
// S144-U-1089: _gradeData is that grade's answer, null when there was none. A
// request that fails (refused, a 5xx, a body that is not JSON, a review that
// names an error instead of a game) says nothing about the game, so the review and the grade on the page stay.
// Guard: tests/snapshot_panels/test_pgr_failed_refresh_keeps_review_s144u1089.py.
let _reviewGen = 0;
let _reviewShown = 0;
let _gradeGen = 0;
let _gradeFor = null;
let _gradeData = null;

// s-PGR-S2 (#9 augments): id -> {name, icon_url, rarity} from
// /api/dictionary/augments (the patch-versioned cherry_augments
// snapshot). Async like CHAMPS.byId - empty until the fetch lands;
// _loadAugments() re-renders once so the roster picks up icons. Only
// ARAM Mayhem (KIWI) / Arena (CHERRY) rosters carry non-zero ids;
// SR roster augments are all 0 so nothing renders + the grid stays
// the pre-S2 8-column layout (byte-identical).
//
// S144-U-445 (b): only a GOOD dictionary is kept (for the page's life) and
// sets _augLoaded. A failed one (non-2xx - the route answers 404 / 500 on a
// missing or unreadable file -, a network error or a synchronous fetch
// throw, a body that is not JSON or not {augments: {...}}, or no answer
// after _AUG_TIMEOUT_MS, aborted) is NOT kept: the roster keeps its plain
// layout (no empty augment column) and a render after _AUG_FAIL_TTL_MS
// asks again. It used to be kept as an empty "loaded" dictionary until a
// page reload (no icons, an empty augment column), and a request that
// never answered left it unloaded with no re-ask. Only the request the
// slot still names may settle it, so a late answer does not land.
const _AUG_FAIL_TTL_MS = 30 * 1000;
const _AUG_TIMEOUT_MS = 15 * 1000;
let _AUGMENTS = {};
let _augLoaded = false;
let _augFailedAt = null;
let _augReq = null;

function _parseAugments(d) {
  const ok = (v) => !!v && typeof v === "object" && !Array.isArray(v);
  return (ok(d) && ok(d.augments)) ? d.augments : null;
}

function _loadAugments() {
  if (_augLoaded || _augReq) return;
  if (typeof _augFailedAt === "number"
      && (Date.now() - _augFailedAt) < _AUG_FAIL_TTL_MS) return;
  const ctl = (typeof AbortController === "function")
    ? new AbortController() : null;
  const req = { timer: null };
  _augReq = req;
  // Once, for the request the slot still names.
  const settle = (table) => {
    if (_augReq !== req) return;
    _augReq = null;
    if (req.timer !== null) {
      clearTimeout(req.timer);
      req.timer = null;
    }
    if (!table) {
      _augFailedAt = Date.now();
      return;
    }
    _AUGMENTS = table;
    _augLoaded = true;
    _augFailedAt = null;
    if (_lastData) renderLastMatch(_lastData);
  };
  req.timer = setTimeout(() => {
    req.timer = null;
    if (_augReq !== req) return;
    if (ctl) ctl.abort();
    settle(null);
  }, _AUG_TIMEOUT_MS);
  const opts = { headers: { "Accept": "application/json" } };
  if (ctl) opts.signal = ctl.signal;
  let sent;
  try {
    sent = fetch("/api/dictionary/augments", opts);
  } catch (err) {
    sent = Promise.reject(err);
  }
  Promise.resolve(sent)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((d) => settle(_parseAugments(d)), () => settle(null))
    .catch(() => settle(null));
}

function _augRarityShort(rarity) {
  // cherry rarity is kBronze/kSilver/kGold/kPrismatic/kEventChoice.
  const r = String(rarity || "").replace(/^k/, "");
  return r === "EventChoice" ? "Event" : r;
}

// Per-player augment icon strip. Filters the trailing 0s the LCU
// pads playerAugment{1..6} with; skips ids missing from the dict
// (Mayhem-only ids occasionally absent from the Arena cherry set) so
// an unknown id degrades to nothing rather than a broken image.
function _augIconsHtml(augArr) {
  if (!_augLoaded || !Array.isArray(augArr)) return "";
  const ids = augArr.filter((x) => Number(x) > 0);
  if (!ids.length) return "";
  const cells = ids.map((id) => {
    const info = _AUGMENTS[String(id)];
    if (!info || !info.icon_url) return "";
    const rar = _augRarityShort(info.rarity);
    const nm = info.name || `augment ${id}`;
    const title = rar ? `${nm} (${rar})` : nm;
    return `<img class="lm-tc-aug" src="${info.icon_url}" alt=""` +
      ` title="${_escHtml(title)}" data-rarity="${_escHtml(rar.toLowerCase())}"` +
      ` loading="lazy" onerror="this.style.display='none'">`;
  }).join("");
  return cells;
}

// s219 v6: rank-tier comparison sample averages per game mode.
// Hand-curated placeholder data - backend aggregates from
// rewind_history.db are a future settings page follow-up. Keys are
// the dropdown values; values are {mode: {cs, cs_per_min, kda, kp,
// damage, tanked, vision, healing}} expressing what an "average
// <tier>" looks like in that mode. ARAM values are smaller because
// the mode runs ~12min average vs SR's ~30min.
const _RANK_TIER_AVERAGES = {
  iron:        { ARAM:{cs:35, cs_per_min:2.9, kda:1.6, kp:55, damage:11000, tanked:18000, vision:0, healing:1500},
                 SR:  {cs:140,cs_per_min:4.7, kda:1.7, kp:50, damage:14000, tanked:21000, vision:18,healing:2500} },
  bronze:      { ARAM:{cs:42, cs_per_min:3.5, kda:1.9, kp:58, damage:13000, tanked:21000, vision:0, healing:1800},
                 SR:  {cs:165,cs_per_min:5.5, kda:2.0, kp:53, damage:16500, tanked:23000, vision:21,healing:2800} },
  silver:      { ARAM:{cs:48, cs_per_min:4.0, kda:2.1, kp:60, damage:15000, tanked:23000, vision:0, healing:2100},
                 SR:  {cs:185,cs_per_min:6.2, kda:2.2, kp:55, damage:18500, tanked:25000, vision:24,healing:3000} },
  gold:        { ARAM:{cs:55, cs_per_min:4.6, kda:2.4, kp:62, damage:17500, tanked:25000, vision:0, healing:2400},
                 SR:  {cs:205,cs_per_min:6.8, kda:2.5, kp:58, damage:21000, tanked:27000, vision:27,healing:3300} },
  platinum:    { ARAM:{cs:62, cs_per_min:5.2, kda:2.7, kp:64, damage:20000, tanked:27000, vision:0, healing:2700},
                 SR:  {cs:225,cs_per_min:7.5, kda:2.8, kp:60, damage:23500, tanked:29000, vision:30,healing:3600} },
  emerald:     { ARAM:{cs:68, cs_per_min:5.7, kda:3.0, kp:66, damage:22500, tanked:29000, vision:0, healing:2900},
                 SR:  {cs:240,cs_per_min:8.0, kda:3.1, kp:62, damage:25500, tanked:30500, vision:33,healing:3800} },
  diamond:     { ARAM:{cs:75, cs_per_min:6.2, kda:3.3, kp:68, damage:25000, tanked:31000, vision:0, healing:3200},
                 SR:  {cs:260,cs_per_min:8.7, kda:3.4, kp:64, damage:28000, tanked:32000, vision:36,healing:4100} },
  master:      { ARAM:{cs:80, cs_per_min:6.7, kda:3.6, kp:70, damage:27500, tanked:33000, vision:0, healing:3500},
                 SR:  {cs:280,cs_per_min:9.3, kda:3.7, kp:66, damage:30500, tanked:33500, vision:39,healing:4400} },
  grandmaster: { ARAM:{cs:85, cs_per_min:7.1, kda:3.9, kp:72, damage:30000, tanked:35000, vision:0, healing:3800},
                 SR:  {cs:300,cs_per_min:10.0,kda:4.0, kp:68, damage:33000, tanked:35000, vision:42,healing:4700} },
  challenger:  { ARAM:{cs:90, cs_per_min:7.5, kda:4.2, kp:74, damage:32500, tanked:37000, vision:0, healing:4100},
                 SR:  {cs:320,cs_per_min:10.7,kda:4.3, kp:70, damage:36000, tanked:37000, vision:45,healing:5000} },
};
const _RANK_LS_KEY = "rc-pgr-rank-tier";

/** One-time DOM wiring - click handlers, etc. Idempotent. */
export function wireLastMatchOnce() {
  if (_wired) return;
  _wired = true;

  // Item C (s220): warm the DDragon item/rune description cache on
  // first mount so the first Comp-tab render already has tooltips.
  // Idempotent - no-op once the cache is ready.
  preloadLolDescriptions();
  // s-PGR-S2 (#9): warm the augment id->icon dict so the first roster
  // render already shows augment icons (ARAM Mayhem / Arena).
  _loadAugments();

  const champEl = document.getElementById("lm-champion-name");
  if (champEl) {
    const goHistory = () => {
      const champ = champEl.dataset.champion || "";
      if (!champ) return;
      try { sessionStorage.setItem("rc-history-focus-champion", champ); } catch (_) {}
      // S144-U-622: a manual pick, so the next launch keeps History.
      requestView("history");
    };
    champEl.addEventListener("click", goHistory);
    champEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); goHistory(); }
    });
  }

  const reviewBtn = document.getElementById("lm-go-to-review");
  if (reviewBtn) {
    reviewBtn.addEventListener("click", () => {
      const mid = reviewBtn.dataset.matchId || "";
      // s220 S5: stash + route to the existing Replay view (VIEW_IDS
      // contains "replay", not "review" - the pre-S5 wire targeted
      // a never-built "review" id and silently fell back to home).
      if (mid) {
        try { sessionStorage.setItem("rc-replay-focus-match", mid); } catch (_) {}
      }
      requestView("replay");
    });
  }

  // Rank-tier comparison dropdown: restore from localStorage + persist
  // on change. The values displayed depend on the current match's
  // mode, so we re-render via the panel's cached last match data.
  const rankSel = document.getElementById("lm-rank-select");
  if (rankSel) {
    try {
      const saved = localStorage.getItem(_RANK_LS_KEY) || "";
      if (saved) rankSel.value = saved;
    } catch (_) {}
    rankSel.addEventListener("change", () => {
      try { localStorage.setItem(_RANK_LS_KEY, rankSel.value); } catch (_) {}
      _renderRankCompare(rankSel.value);
    });
    // S144-U-937: another window of the origin (the rc-shell overlay's DS
    // Settings rank selector) writes the same key; the native storage event
    // reaches only OTHER windows, so follow it here - the select and the
    // tier-average cells - instead of waiting for the next data render.
    window.addEventListener("storage", (e) => {
      if (e && e.storageArea && e.storageArea !== window.localStorage) return;
      if (e && e.key != null && e.key !== _RANK_LS_KEY) return;
      let v = "";
      try { v = localStorage.getItem(_RANK_LS_KEY) || ""; } catch (_) {}
      if (!Array.from(rankSel.options).some((o) => o.value === v)) v = "";
      if (rankSel.value !== v) rankSel.value = v;
      _renderRankCompare(v);
    });
  }

  // s220 PGR S4: Tab nav (Build / Graph / AI Analysis + Review-nav).
  // Defaults to Build on first render; persists active tab to
  // localStorage so the operator's last choice survives a reload.
  // Legacy values (pre-S4: comp / chart / timeline / insights) migrate
  // via _migrateLegacyTab below.
  const tabsRoot = document.getElementById("lm-tabbed-section");
  if (tabsRoot) {
    try {
      const saved = localStorage.getItem(_TAB_LS_KEY);
      // s220 PGR S4: tabs reframed 4 -> 3 (build / graph / ai-analysis).
      // Map legacy values so an operator who last viewed "timeline"
      // lands on the new panel that hosts those visuals (graph) rather
      // than blanking out. "review" is a nav tab (-> deep-review page),
      // never a persistable panel.
      const migrated = _migrateLegacyTab(saved);
      if (migrated && _VALID_TABS.includes(migrated)) {
        _activateTab(migrated);
        if (migrated !== saved) {
          try { localStorage.setItem(_TAB_LS_KEY, migrated); } catch (_) {}
        }
      }
    } catch (_) {}
    tabsRoot.querySelectorAll(".lm-tab[data-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const which = btn.dataset.tab || "";
        _activateTab(which);
        try { localStorage.setItem(_TAB_LS_KEY, which); } catch (_) {}
      });
    });
    const list = document.getElementById("lm-tabs-list");
    if (list) list.addEventListener("keydown", _onTabKeydown);
  }
}

// S144-U-771: the arrow-key half of the roving tabindex, the S144-U-403
// Build Insights pattern (WAI-ARIA APG tabs, horizontal, MANUAL
// activation): Left / Right move focus with wrap, Home / End jump to the
// ends, and Enter or Space (the native button click) selects. Manual, so
// both tab strips on the dashboard behave the same. Modified keys and
// Up / Down are left to the browser.
function _onTabKeydown(e) {
  const tabs = Array.from(e.currentTarget.querySelectorAll(".lm-tab[data-tab]"));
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

const _TAB_LS_KEY = "rc-pgr-tab";
// s220 PGR S4: canonical tab ids. Update _migrateLegacyTab in lock-step
// when adding a new tab or splitting an existing one.
const _VALID_TABS = ["build", "graph", "ai-analysis"];

// s220 PGR S4: legacy localStorage migration. Pre-S4 saved values were
// comp / chart / timeline / insights. The S4 reframe folds Chart +
// Timeline into Graph and Insights + Timeline-WPA into AI Analysis.
function _migrateLegacyTab(saved) {
  if (!saved) return null;
  switch (saved) {
    case "comp":     return "build";
    case "chart":    return "graph";
    case "timeline": return "graph";         // visuals half landed in Graph
    case "insights": return "ai-analysis";
    default:         return saved;            // already a new id or unknown
  }
}

function _activateTab(which) {
  const tabsRoot = document.getElementById("lm-tabbed-section");
  if (!tabsRoot) return;
  // S144-U-771: the selected tab says so (aria-selected) and is the one
  // Tab stop of the tablist (roving tabindex), not only drawn active.
  tabsRoot.querySelectorAll(".lm-tab[data-tab]").forEach((t) => {
    const on = t.dataset.tab === which;
    t.classList.toggle("is-active", on);
    t.setAttribute("aria-selected", on ? "true" : "false");
    t.tabIndex = on ? 0 : -1;
  });
  tabsRoot.querySelectorAll(".lm-tab-panel[data-tab-panel]").forEach((p) => {
    const match = p.dataset.tabPanel === which;
    p.classList.toggle("is-active", match);
    if (match) p.removeAttribute("hidden");
    else p.setAttribute("hidden", "");
  });
}

// UI scale v2.1 pages #14/15/16 audit ritual mock fixture dispatcher
// (item 183, 2026-05-25). When body.dataset.uiMock === "1" the
// /api/last-match fetch short-circuits to a local fixture under
// /data/ui_mock/. ?mode=aram loads last_match_aram.json (ARAM 10-player
// shape, queue 450 mapId 12, augments empty); ?mode=arena loads
// last_match_arena.json (Arena 6x2=12 player CHERRY shape, queue 1750
// mapId 30, 4 augments per player so data-aug='1' widens the row grid);
// otherwise falls through to live /api/last-match for the SR baseline
// captured by item 182.
let _lmMockPromise = null;
function _lmIsMock() {
  return !!(document.body && document.body.dataset.uiMock === "1");
}
function _lmMockUrl() {
  // ?mode=<sr|aram|arena> URL flag picks the matching fixture (mirrors
  // the _csMockLoad pattern in main.js L3263 from items 165 + 181). sr
  // added C3 (page #14) so the SR Post Game Review has CI-durable
  // snapshot coverage like aram/arena. tft (RM-952) loads a real kind
  // "tft" payload so the TFT card has an audit path without a fresh game.
  // brawl (RM-974) loads a URF game (match_db mode "BRAWL") built by
  // RC's own builders, so the Brawl PGR has the same audit path.
  let url = null;
  try {
    const params = new URLSearchParams(window.location.search || "");
    const m = (params.get("mode") || "").toLowerCase();
    if (m === "sr")  url = "/data/ui_mock/last_match_sr.json";
    else if (m === "aram")  url = "/data/ui_mock/last_match_aram.json";
    else if (m === "arena") url = "/data/ui_mock/last_match_arena.json";
    else if (m === "tft")   url = "/data/ui_mock/last_match_tft.json";
    // S144-U-384: the same game merged with its match-history record (trait
    // tiers, level, gold, rounds), the one fixture that draws active and
    // inactive trait chips.
    else if (m === "tft_merged") url = "/data/ui_mock/last_match_tft_merged.json";
    else if (m === "brawl") url = "/data/ui_mock/last_match_brawl.json";
    // S144-U-920: an ARAM Mayhem game (queue 2400, game mode KIWI, stored
    // as ARAM): augments and no rune page, the one mock whose ARAM roster
    // widens to the augment column.
    else if (m === "mayhem") url = "/data/ui_mock/last_match_mayhem.json";
  } catch (_) {}
  return url;
}
function _lmMockLoad(url) {
  if (_lmMockPromise) return _lmMockPromise;
  _lmMockPromise = fetch(url, { cache: "no-store" })
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .catch(() => null);
  return _lmMockPromise;
}

/** Fetch latest match + render into DOM. Safe to call repeatedly. */
export function fetchAndRenderLastMatch() {
  // s220: baseline window is operator-configurable from Settings
  // (shared localStorage key rc-pgr-baseline). Clamp client-side too;
  // the server re-clamps defensively.
  let _b = 20;
  try { _b = parseInt(localStorage.getItem("rc-pgr-baseline") || "20", 10); } catch (_) {}
  if (isNaN(_b)) _b = 20;
  _b = Math.max(5, Math.min(50, _b));
  const gen = ++_reviewGen;
  if (!_lmPainted) _showWaiting();
  // Item 183 + C3: UI scale v2.1 audit ritual short-circuit. When the
  // dev mock toggle is on AND ?mode=sr|aram|arena|tft|brawl is present, render the
  // local fixture instead of the live /api/last-match feed - so pages
  // #14/#15/#16 PGR SR/ARAM/Arena audit captures stand on authored data
  // even when the operator's most-recent live match differs in mode.
  if (_lmIsMock()) {
    const mockUrl = _lmMockUrl();
    if (mockUrl) {
      _lmMockLoad(mockUrl)
        .then((data) => {
          if (data) _renderAnswer(data, gen);
          else _liveFetch(_b, gen);
        });
      return;
    }
  }
  _liveFetch(_b, gen);
}

// S144-U-1100: until the first answer every part above the tabs is drawn with
// the room of its full self and reads "loading...", so the tabs do not drop as
// the answers land. Guard:
// tests/snapshot_panels/test_pgr_keeps_its_place_s144u1100.py.
function _showWaiting() {
  const card = document.getElementById("pgr-snapshot-card");
  if (card) renderPlayerSnapshot(card, _emptyPgrSnapshotModel("loading..."));
  const wrap = document.getElementById("lm-takeaway");
  const text = document.getElementById("lm-takeaway-text");
  if (wrap && text) {
    text.textContent = "loading...";
    wrap.setAttribute("aria-busy", "true");
    wrap.hidden = false;
  }
  const rank = document.getElementById("lm-rank-select");
  _renderRankCompare(rank ? rank.value : "");
  waitPgrBuildWpa();
  waitPgrLoadout();
  // S144-U-1101: and the two panels above the AI Analysis lists.
  waitPhases();
  waitWinprob();
  _tftEmpty("waiting");
}

function _renderAnswer(data, gen) {
  if (gen < _reviewShown) return;
  _reviewShown = gen;
  renderLastMatch(data);
}

function _liveFetch(_b, gen) {
  fetch(`/api/last-match?baseline=${_b}`, { headers: { "Accept": "application/json" } })
    .then((r) => r.json().then((data) => {
      // S144-U-1089: a store that could not be read answers with a 5xx, or a
      // 200 that finds nothing and names an error; a real "no match" names
      // none. With no game on the page the message still says why it is empty.
      const failed = r.status >= 500 || !!(data && !data.found && data.error);
      if (failed && _lastData && _lastData.found) {
        console.warn(`[last-match] fetch failed: HTTP ${r.status}`);
        return;
      }
      _renderAnswer(data, gen);
    }))
    .catch((err) => {
      if (gen !== _reviewGen) return;
      // Surface in console; leave any pre-existing rendered state in place.
      // S144-U-944: with nothing painted yet (a refused connection or a body
      // that is not JSON on the first visit) the view would read
      // "loading..." with no end, so paint the empty state the archived
      // review (historical_pgr.js) paints on the same failure. Guard:
      // tests/snapshot_panels/test_last_match_fetch_failed_s144u944.py.
      try { console.warn("[last-match] fetch failed:", err); } catch (_) {}
      if (!_lmPainted) { _setEmptyState("fetch failed"); _tftEmpty("failed"); }
    });
}

function renderLastMatch(data) {
  _lastData = data;
  _lmPainted = true;
  _gradeGen += 1;
  // RM-616 / s134 QA D4: the newest game was TFT - render its own card and
  // hide the LoL body, instead of a stale other-mode match.
  _noGame = "";
  if (data && data.found && data.kind === "tft") {
    _renderTftLastMatch(data);
    return;
  }
  _showTftMount(false);
  if (!data || !data.found) {
    _setEmptyState(data && data.error);
    _tftEmpty(data && data.error ? "failed" : "none");
    return;
  }
  const m = data.match || {};
  const qr = data.quick_review || {};
  const enriched = m.enriched || null;
  // S144-U-913: one family read for the whole review (see _reviewFamily).
  const family = _reviewFamily(m, enriched);

  _setHero(m, enriched);
  _setStatsGrid(m, enriched);
  // s219 v3: the BUILD section was dropped - final inventory + summoner
  // spells now live in the Team Composition card (operator's own row);
  // DS picks belong on champ-select + active-match, not post-game. The
  // dead _setEnrichedBuild + _setDsPicks renderers were removed (RC2 E11).
  _setTeamComp(enriched, family);
  // s220 PGR S3: aggregator-G-style operator 0-100 match-score block in the
  // hero. Runs after _setTeamComp so the roster + scores are computed;
  // _setHeroScore reuses _rosterScores so the number is consistent
  // with the per-row chip + MVP card.
  _setHeroScore(m, enriched);
  // Item 131 Slice A: per-role grade chip - fetches the operator's
  // S+/S/A/B/C/D grade for this match from /api/post-game-rubric
  // (sibling to _rosterScores; role-aware vs lobby-relative).
  _setHeroRoleGrade(m);
  // Item 275 PGR S2: "your build, graded by your career" WPA strip under
  // the hero - career item-WPA + skill-WPA chips on this match's loadout.
  // Fail-soft: hides itself if the corpus / routes are unavailable.
  try { renderPgrBuildWpa(data); } catch (_e) { /* PGR never errors on the strip */ }
  // PGR reframe S5: descriptive loadout strip (runes/augments + spells).
  // Fail-soft: hides if the dicts / loadout are unavailable.
  try { renderPgrLoadout(data); } catch (_e) { /* PGR never errors on the loadout */ }
  // PGR reframe S4: lane / role comparison renders from the same
  // /api/last-match roster. Fail-soft: hides for ARAM / Arena / no opponent.
  try { renderPgrLaneCompare(data); } catch (_e) { /* PGR never errors on lane compare */ }
  _setChart(enriched, family);
  _setTimeline(enriched);
  _setPhases(m, enriched);
  _setQuickReview(qr);
  // R30 page-3 design review: lift the single most actionable quick_review
  // signal into the takeaway headline above the hero (autopsy-first).
  _setTakeaway(qr);
  _setReviewButton(m);
  _setMeta(m, data.history_count, enriched);

  // s219 v4: cache the current match's mode for the rank-compare
  // panel + re-render with the saved tier choice.
  _lastMatchMode = _modeText(m.mode);
  let savedTier = "";
  try { savedTier = localStorage.getItem(_RANK_LS_KEY) || ""; } catch (_) {}
  // s220: Settings is the canonical home for this knob (shared key).
  // Keep the inline dropdown in lock-step on every render so a change
  // made in Settings reflects here without a hard reload.
  const _rs = document.getElementById("lm-rank-select");
  if (_rs && _rs.value !== savedTier) _rs.value = savedTier;
  _renderRankCompare(savedTier);
}

// Cache so the dropdown can re-render without refetching /api/last-match.
let _lastMatchMode = "";

// Audit 2026-07-09 (Lane 2.3): _RANK_TIER_AVERAGES are hand-curated
// reference values, NOT a measured rewind_history.db aggregate. Tag the
// grid with a caption so the invented tier averages are never read as
// measured numbers. The note sits as a sibling AFTER the grid (not a grid
// child) so it does not disturb the named grid-area layout. Idempotent.
function _ensureRankEstimateNote() {
  const container = document.querySelector(".lm-hero-rank-compare");
  if (!container) return null;
  let note = document.getElementById("lm-rank-estimate-note");
  if (!note) {
    note = document.createElement("div");
    note.id = "lm-rank-estimate-note";
    note.className = "lm-rank-estimate-note";
    note.textContent = "estimate / reference - not measured";
    container.insertAdjacentElement("afterend", note);
  }
  return note;
}

function _renderRankCompare(tier) {
  // s219 v6: 8 individual cells (4 row 1 + 4 row 2 minus the selector
  // in col 1 row 1). Populates by ID rather than rewriting the whole
  // container, so the HTML structure + grid placement stays stable.
  const cells = {
    "lm-rank-kda":    "",
    "lm-rank-vision": "",
    "lm-rank-cs":     "",
    "lm-rank-tank":   "",
    "lm-rank-kp":     "",
    "lm-rank-damage": "",
    "lm-rank-cspm":   "",
    "lm-rank-heal":   "",
  };
  const set = (vals) => {
    Object.keys(cells).forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.textContent = vals[id] != null ? vals[id] : "-";
    });
  };
  // R30 page-3 design review: collapse the empty tier-compare. With no
  // tier picked the 8 cells were all dashes (the averages are a manual
  // Settings knob), so the grid wasted ~40% of the hero. Collapse to the
  // selector + a compact prompt; the cells return once a rank is chosen.
  const container = document.querySelector(".lm-hero-rank-compare");
  const emptyEl = document.getElementById("lm-rank-empty");
  const _setEmpty = (isEmpty) => {
    if (container) container.classList.toggle("is-empty", isEmpty);
    if (emptyEl) emptyEl.hidden = !isEmpty;
    // The estimate/reference caption shows only alongside rendered
    // averages (a selected tier), hidden in the collapsed empty state.
    const note = _ensureRankEstimateNote();
    if (note) note.hidden = isEmpty;
  };

  if (!tier) { set({}); _setEmpty(true); return; }
  const tierData = _RANK_TIER_AVERAGES[tier];
  if (!tierData) { set({}); _setEmpty(true); return; }
  const mode = (_lastMatchMode || "").toUpperCase();
  const modeKey = mode in tierData
    ? mode
    : (mode === "ARAM" || mode === "KIWI" ? "ARAM" : "SR");
  const avg = tierData[modeKey] || tierData.SR;
  if (!avg) { set({}); _setEmpty(true); return; }
  _setEmpty(false);
  // S144-U-1100: the averages are per mode, so none is shown before the first
  // answer names the mode.
  if (!_lmPainted) { set({}); return; }
  set({
    "lm-rank-kda":    avg.kda.toFixed(1),
    "lm-rank-vision": String(avg.vision),
    "lm-rank-cs":     String(avg.cs),
    "lm-rank-tank":   _fmtThousands(avg.tanked),
    "lm-rank-kp":     `${avg.kp}%`,
    "lm-rank-damage": _fmtThousands(avg.damage),
    "lm-rank-cspm":   avg.cs_per_min.toFixed(1),
    "lm-rank-heal":   _fmtThousands(avg.healing),
  });
}

// R30 page-3 design review: autopsy takeaway headline. gemini's view-job
// for the PGR is "what do I change next game?" - so the most actionable
// quick_review signal is lifted to a single line above the hero instead
// of being buried in the AI Analysis tab's third column. Priority: a
// recurring weakness (my_chronic) > a real this-match team issue
// (wrong_team) > a standout positive (right). The filler rows
// dashboard/builders_last_match.py emits when nothing trips are skipped so
// the headline never shows filler: "No chronic pattern detected (yet)"
// (my_chronic is never empty), "No team-level red flags this match",
// "Team data unavailable", the Arena "Team checks do not apply" line
// (ARENA_TEAM_ROW) and "No standout positives" (S144-U-504: the first two
// were missing, so a clean game headlined "Fix next game: No chronic
// pattern detected (yet)" as a warning).
function _isTakeawayPlaceholder(text) {
  const t = (text || "").toLowerCase();
  return t.startsWith("no chronic pattern detected") ||
         t.startsWith("no team-level red flags") ||
         t.startsWith("team data unavailable") ||
         t.startsWith("no standout positives") ||
         t.startsWith("team checks do not apply");
}
function _firstRealTakeaway(items) {
  if (!Array.isArray(items)) return null;
  for (const it of items) {
    if (it && it.text && !_isTakeawayPlaceholder(it.text)) return it;
  }
  return null;
}
function _pickTakeaway(qr) {
  const chronic = _firstRealTakeaway(qr.my_chronic);
  if (chronic) return { label: "Fix next game", item: chronic, kind: "warn" };
  const wrong = _firstRealTakeaway(qr.wrong_team);
  if (wrong) return { label: "This game", item: wrong, kind: "warn" };
  const right = _firstRealTakeaway(qr.right);
  if (right) return { label: "Strength", item: right, kind: "good" };
  return null;
}
function _setTakeaway(qr) {
  const wrap = document.getElementById("lm-takeaway");
  const labelEl = document.getElementById("lm-takeaway-label");
  const textEl = document.getElementById("lm-takeaway-text");
  if (!wrap || !labelEl || !textEl) return;
  wrap.removeAttribute("aria-busy");
  const pick = _pickTakeaway(qr || {});
  if (!pick) {
    wrap.hidden = true;
    wrap.dataset.kind = "";
    textEl.textContent = "";
    textEl.removeAttribute("title");
    textEl.removeAttribute("data-tt");
    return;
  }
  labelEl.textContent = pick.label;
  textEl.textContent = pick.item.text;
  // S144-U-852: a cleared why clears the app tooltip's copy (data-tt) too,
  // so the next hover never shows the old pick's why.
  if (pick.item.why) textEl.title = pick.item.why;
  else { textEl.removeAttribute("title"); textEl.removeAttribute("data-tt"); }
  wrap.dataset.kind = pick.kind;
  wrap.hidden = false;
}

// S144-U-457: every read of a stored game mode (m.mode, enriched.game_mode)
// goes through this one reader. match_history.db keeps the mode as TEXT
// (performance_tracker's category: "SR", "ARAM", "ARENA", "BRAWL"; the
// enriched block carries the LCU gameMode, "CLASSIC", "URF", ...); only a
// string with something in it after
// trimming is a mode, painted trimmed. Anything else is "": the meta line
// leaves the mode out instead of a dangling "-", "5", "true" or
// "[object Object]", the hero tag paints the no-data "-", and the
// rank-compare cache, _pgrInferMode, the team-totals mode gate and the
// phase gate never call .toUpperCase() on a value that is not text.
function _modeText(v) {
  return _textOf(v);
}

// S144-U-895: the mode WORD the meta line and the hero tag paint. RC stores
// a URF / ARURF / One for All / Nexus Blitz / Ultimate Spellbook game as
// "BRAWL" (the name of a different Riot mode RC never touches) and ARAM
// Mayhem as "ARAM"; the LCU gameMode (enriched.game_mode) names the game
// where RC folded it (lib/mode_words.js), else the stored mode stands. It
// never fills a missing stored mode. Display only: _lastMatchMode,
// _pgrInferMode and the phase gate keep reading the stored mode.
function _modeWord(m, enriched) {
  const stored = _modeText(m && m.mode);
  if (!stored) return "";
  return foldedModeWord(stored, enriched && enriched.game_mode) || stored;
}

// S144-U-460: the hero's stored champion name, KDA string and grade are TEXT
// too, read through the same rule: a string with something in it after
// trimming, painted trimmed, else "". So 5, true, a list or an object never
// paints as a name, a KDA or a grade, the History link is armed only on a
// real name, and a grade that is not text reads the no-data "-" instead of
// throwing out of _setHero (which left the rest of the review stale).
function _textOf(v) {
  return typeof v === "string" ? v.trim() : "";
}

function _setMeta(m, historyCount, enriched) {
  // s219 v4: trimmed to mode - "X ago" - baseline-count. Duration
  // already lives in the hero stats inline; the "LCU detail ingested"
  // debug callout was operator-noise. The N in "baseline - N prior
  // games" will become operator-configurable from the Settings page
  // (window currently fixed at 20 via _build_last_match's LIMIT 20
  // SQL clause; once Settings ships a knob it'll propagate here).
  const meta = document.getElementById("lm-meta");
  if (!meta) return;
  const parts = [_modeWord(m, enriched), _matchAgo(m.timestamp)];
  if (typeof historyCount === "number" && historyCount > 0) {
    parts.push(`baseline - ${historyCount} prior game${historyCount === 1 ? "" : "s"}`);
  }
  meta.textContent = parts.filter(Boolean).join(" - ");
}

// S144-U-344: the hero name is a "show this champion in History" control
// only while it names a real champion. Armed: role=button, Tab stop, the
// tooltip and data-champion (the CSS pointer + hover underline key off
// [role="button"]). Disarmed on the no-data "-" and the no-champion "?"
// paints, which open nothing. The archive view's name is never armed.
const _CHAMP_LINK_TT = "Open History filtered to this champion";
function _setChampLink(el, champ) {
  if (champ) {
    el.dataset.champion = champ;
    el.setAttribute("role", "button");
    el.tabIndex = 0;
    el.dataset.tt = _CHAMP_LINK_TT;
  } else {
    el.dataset.champion = "";
    el.removeAttribute("role");
    el.removeAttribute("tabindex");
    delete el.dataset.tt;
  }
}

function _setHero(m, enriched) {
  const portrait = document.getElementById("lm-portrait");
  const champEl = document.getElementById("lm-champion-name");
  const modeTag = document.getElementById("lm-mode-tag");
  const kdaText = document.getElementById("lm-kda-text");
  const kdaRatio = document.getElementById("lm-kda-ratio");
  const grade = document.getElementById("lm-grade-badge");
  const result = document.getElementById("lm-result-badge");
  const heroBox = document.querySelector(".lm-hero");

  const name = _textOf(m.champion);
  const champion = name || "?";
  const champKey = _resolveChampKey(champion);
  if (portrait) {
    portrait.src = champKey ? `/icons/champions/${champKey}.png` : "";
    portrait.alt = champion;
  }
  if (champEl) {
    champEl.textContent = champion;
    _setChampLink(champEl, name);
  }
  if (modeTag) modeTag.textContent = _modeWord(m, enriched) || "-";
  if (kdaText) kdaText.textContent = _textOf(m.kda_str) || "-/-/-";
  if (kdaRatio) {
    const r = m.kda_ratio;
    kdaRatio.textContent = (typeof r === "number") ? `${r.toFixed(2)} KDA` : "-";
  }
  const g = _textOf(m.grade).toUpperCase();
  if (grade) {
    grade.textContent = g || "-";
    grade.dataset.grade = (g && g !== "-") ? g : "";
  }
  if (heroBox) {
    heroBox.dataset.grade = (g && g !== "-") ? g : "";
  }
  // W/L badge - only shown when LCU enrichment is in. Arena (CHERRY)
  // has 4 sub-teams and `win` semantics differ; suppress there until
  // we model subteam_placement.
  if (result) {
    // S144-U-911: the family read the rest of the review makes (a CHERRY
    // game with no queue id is Arena here too). S144-U-913: through
    // _reviewFamily, so the store word ARENA counts when the enrichment
    // names no queue or game mode.
    const isArenaSubteamMode = !!enriched
      && _reviewFamily(m, enriched) === "arena";
    if (enriched && enriched.win != null && !isArenaSubteamMode) {
      const won = !!enriched.win;
      let label = won ? "VICTORY" : "DEFEAT";
      // s220 surrender tag: distinguish an FF'd result from a
      // played-out one; early surrender = remake. data-surrender lets
      // CSS refine the badge in the later UI-audit pass without
      // coupling now (the text suffix already works standalone).
      if (enriched.ended_in_early_surrender) label += " (REMAKE)";
      else if (enriched.ended_in_surrender) label += " (FF)";
      result.textContent = label;
      result.dataset.result = won ? "win" : "loss";
      result.dataset.surrender = enriched.ended_in_early_surrender ? "early"
        : (enriched.ended_in_surrender ? "yes" : "");
      result.hidden = false;
    } else if (enriched && isArenaSubteamMode) {
      // Surface the sub-team placement as a numeric pill if available
      result.textContent = "ARENA";
      result.dataset.result = "neutral";
      result.hidden = false;
    } else {
      result.hidden = true;
      result.dataset.result = "";
    }
  }
}

// S144-U-518: Arena's real team is the roster's subteam_id. team_id is only
// the 100 / 200 half of the lobby (every map-30 game in
// data/rewind_history.db and the recorded Arena LCU detail), so a team_id
// split listed a whole half as "allies". With no subteam sent (a payload
// from before S144-U-515) team_id stands in. place maps each team to its placement (the roster's
// subteam_placement, else the operator's enriched.subteam_placement); a team
// placed in the top half of the lobby won (all 2414 recorded map-30 rows).
// Returns null outside Arena. historical_pgr.js carries the same helper.
// S144-U-913: `family` is the review's _reviewFamily read.
function _tcArenaSides(enriched, roster, family) {
  if (family !== "arena") return null;
  const me = roster.find((r) => r && r.is_me) || null;
  const mySub = me ? (Number(me.subteam_id) || 0) : 0;
  const sideOf = mySub > 0
    ? (r) => Number(r.subteam_id) || 0
    : (r) => r.team_id;
  const mySide = mySub > 0 ? mySub : enriched.team_id;
  const place = {};
  roster.forEach((r) => {
    const p = Number(r.subteam_placement) || 0;
    if (p > 0 && !place[sideOf(r)]) place[sideOf(r)] = p;
  });
  if (!place[mySide]) {
    const p = Number(enriched.subteam_placement) || 0;
    if (p > 0) place[mySide] = p;
  }
  const nTeams = new Set(roster.map(sideOf)).size;
  const won = (r) => {
    const p = place[sideOf(r)] || 0;
    return p > 0 && p <= nTeams / 2;
  };
  // The other teams team by team, in placement order (first appearance
  // when unplaced), so a duo / trio sits together in the list.
  const order = (list) => {
    const first = new Map();
    list.forEach((r, i) => { if (!first.has(sideOf(r))) first.set(sideOf(r), i); });
    const key = (r) => place[sideOf(r)] || 99;
    return list.map((r, i) => ({ r, i }))
      .sort((a, b) => key(a.r) - key(b.r)
        || first.get(sideOf(a.r)) - first.get(sideOf(b.r)) || a.i - b.i)
      .map((x) => x.r);
  };
  // S144-U-532: in the ordered list each team's rows open on a label row,
  // "#<p> OF <n>" (win in the top half, loss below, the ally head's rule)
  // or "TEAM <k>" (k its place in the list) when no placement is sent.
  const withLabels = (list, rowHtml) => {
    let prev = null;
    let k = 0;
    return list.map((r) => {
      let head = "";
      if (sideOf(r) !== prev) {
        prev = sideOf(r);
        k += 1;
        const p = place[prev] || 0;
        const res = p > 0 ? (p <= nTeams / 2 ? "win" : "loss") : "";
        head = `<li class="lm-tc-team-label" data-result="${res}">`
          + (p > 0 ? `#${p} OF ${nTeams}` : `TEAM ${k}`) + "</li>";
      }
      return head + rowHtml(r);
    }).join("");
  };
  return { sideOf, mySide, place, nTeams, won, order, withLabels };
}

function _setTeamComp(enriched, family) {
  const table = document.getElementById("lm-tc-table");
  const allyList = document.getElementById("lm-tc-ally-list");
  const enemyList = document.getElementById("lm-tc-enemy-list");
  const allyResult = document.getElementById("lm-tc-ally-result");
  const enemyResult = document.getElementById("lm-tc-enemy-result");
  const pending = document.getElementById("lm-tc-pending");
  if (!table || !allyList || !enemyList) return;
  if (!enriched || !enriched.roster || !enriched.roster.length) {
    table.hidden = true;
    if (pending) pending.hidden = false;
    return;
  }
  table.hidden = false;
  if (pending) pending.hidden = true;

  const myTeamId = enriched.team_id;
  const roster = enriched.roster || [];
  const arena = _tcArenaSides(enriched, roster, family);
  const sideOf = arena ? arena.sideOf : (r) => r.team_id;
  const mySide = arena ? arena.mySide : myTeamId;
  const ally  = roster.filter((r) => sideOf(r) === mySide);
  const enemyAll = roster.filter((r) => sideOf(r) !== mySide);
  const enemy = arena ? arena.order(enemyAll) : enemyAll;

  // s-PGR-S2 (#9): only widen the row grid to an augments column when
  // the dict is loaded AND someone actually has augments (Mayhem /
  // Arena). SR rosters (all-0 augments) keep the pre-S2 8-col layout
  // exactly - data-aug drives the CSS grid-template + the cell emit.
  // S144-U-445 (b): a roster with augments asks again for a dictionary
  // that failed (inside the back-off this is a no-op); it re-renders on
  // landing.
  const rosterHasAug = roster.some((r) => Array.isArray(r.augments) && r.augments.some((x) => Number(x) > 0));
  if (rosterHasAug && !_augLoaded) _loadAugments();
  const hasAug = _augLoaded && rosterHasAug;
  table.dataset.aug = hasAug ? "1" : "";

  // Win/loss per team (enriched.teams is more reliable than per-row win).
  const teamWin = {};
  (enriched.teams || []).forEach((t) => { teamWin[t.team_id] = !!t.win; });

  // s220: per-player overall score -> per-SIDE rank (1..N within each
  // team). The best on each side shows MVP (that side won) / SVP (lost);
  // the rest show #2..#N. Ranking is per-side, not lobby-wide, so the
  // visible numbers stay contiguous (no gaps where the badge slots are).
  const scores = _rosterScores(roster);
  // In Arena a side's MVP / SVP follows its best player's team placement.
  const rankSide = (list, won) => {
    const sorted = [...list].sort((a, b) =>
      (scores[b.participant_id] || 0) - (scores[a.participant_id] || 0));
    const topWon = arena ? (sorted.length > 0 && arena.won(sorted[0])) : won;
    const meta = {};
    sorted.forEach((r, i) => {
      const sc = scores[r.participant_id] || 0;
      meta[r.participant_id] = (i === 0)
        ? { badge: topWon ? "MVP" : "SVP", rank: 1, score: sc }
        : { badge: "", rank: i + 1, score: sc };
    });
    // s220 PGR S3: surface the top entry so _renderMvpCard can paint
    // a dedicated MVP/SVP card above the roster list (aggregator G pattern).
    return { meta, top: sorted[0] || null };
  };
  const enemyTid  = enemy.length ? enemy[0].team_id : null;
  const allySide  = rankSide(ally,  !!teamWin[myTeamId]);
  const enemySide = rankSide(enemy, enemyTid != null ? !!teamWin[enemyTid] : false);
  const allyMeta  = allySide.meta;
  const enemyMeta = enemySide.meta;
  const metaFor = (r) =>
    ((sideOf(r) === mySide ? allyMeta : enemyMeta)[r.participant_id])
    || { badge: "", rank: 0, score: 0 };
  // S144-U-1078: the tooltip names the list the rank was counted in.
  const tipFor = (r) => rosterScoreTip(metaFor(r), {
    size: (sideOf(r) === mySide ? ally : enemy).length,
    arena: !!arena,
    others: !!arena && sideOf(r) !== mySide,
    place: arena ? arena.place[sideOf(r)] : 0,
    teams: arena ? arena.nTeams : 0,
  });
  const tcRow = (r) => _renderTcRow(r, metaFor(r), hasAug, tipFor(r));
  allyList.innerHTML  = ally.map(tcRow).join("")  || `<li class="lm-tc-empty">-</li>`;
  enemyList.innerHTML = (arena ? arena.withLabels(enemy, tcRow) : enemy.map(tcRow).join(""))
    || `<li class="lm-tc-empty">-</li>`;
  // s220 PGR S3: per-side MVP / SVP card above each roster.
  _renderMvpCard("lm-tc-ally-mvp",  allySide.top,
    allySide.top  ? allyMeta[allySide.top.participant_id]   : null);
  _renderMvpCard("lm-tc-enemy-mvp", enemySide.top,
    enemySide.top ? enemyMeta[enemySide.top.participant_id] : null);

  // Arena: the ally head reads the placement, the enemy head how many teams
  // it lists (one VICTORY / DEFEAT cannot speak for several teams).
  if (arena) {
    const p = arena.place[mySide] || 0;
    if (allyResult) {
      allyResult.textContent = p > 0 ? `#${p} OF ${arena.nTeams}` : "-";
      allyResult.dataset.result = p > 0 ? (p <= arena.nTeams / 2 ? "win" : "loss") : "";
    }
    if (enemyResult) {
      const n = arena.nTeams - 1;
      enemyResult.textContent = n > 0 ? `${n} TEAM${n === 1 ? "" : "S"}` : "-";
      enemyResult.dataset.result = "";
    }
    return;
  }
  const myWin = teamWin[myTeamId];
  if (myWin != null && allyResult) {
    allyResult.textContent = myWin ? "VICTORY" : "DEFEAT";
    allyResult.dataset.result = myWin ? "win" : "loss";
  } else if (allyResult) {
    allyResult.textContent = "-"; allyResult.dataset.result = "";
  }
  const enemyTeamId = enemy.length ? enemy[0].team_id : null;
  const enemyWin = enemyTeamId != null ? teamWin[enemyTeamId] : null;
  if (enemyWin != null && enemyResult) {
    enemyResult.textContent = enemyWin ? "VICTORY" : "DEFEAT";
    enemyResult.dataset.result = enemyWin ? "win" : "loss";
  } else if (enemyResult) {
    enemyResult.textContent = "-"; enemyResult.dataset.result = "";
  }
}

function _renderTcRow(r, sm, showAug, tip) {
  // Resolve championId -> name via CHAMPS.byId (async-hydrated by items_index.js)
  const slug = (CHAMPS && CHAMPS.byId && CHAMPS.byId[String(r.champion_id)]) || "";
  const portrait = slug ? `/icons/champions/${slug}.png` : "";
  const name = _escHtml(r.game_name || "-");
  const tag = r.tag_line ? `<span class="lm-tc-tag">#${_escHtml(r.tag_line)}</span>` : "";
  const meRow = r.is_me ? " lm-tc-row-me" : "";
  const kda = `${r.kills}/${r.deaths}/${r.assists}`;
  const itemsHtml = (r.items || []).map((iid, idx) => {
    const cls = idx === 6 ? "lm-tc-item lm-tc-item-trinket" : "lm-tc-item";
    if (!iid) return `<div class="${cls} lm-tc-item-empty"></div>`;
    return _itemImgTag(iid, cls);
  }).join("");
  const sp1 = r.summoner1, sp2 = r.summoner2;
  const summHtml = [sp1, sp2].map((sid) => {
    const t = _summonerImgTag(sid, "lm-tc-summ");
    return t || `<div class="lm-tc-summ lm-tc-summ-empty"></div>`;
  }).join("");
  // s220: score / MVP-SVP cell, left of level. The single best player
  // per side shows MVP (won) / SVP (lost); everyone else shows their
  // rank on that side. Underlying score + factors live in the hover tooltip.
  // s220 PGR S3: cell stacks the badge/rank text + the numeric 0-100
  // score, so each row shows its score directly instead of hiding it
  // inside the tooltip (aggregator G pattern).
  const m = sm || { badge: "", rank: 0, score: 0 };
  const sNum = (typeof m.score === "number") ? Math.round(m.score) : 0;
  const scoreCell = m.badge
    ? `<div class="lm-tc-score" data-kind="${m.badge.toLowerCase()}" data-tt="${tip}">
         <span class="lm-tc-score-badge">${m.badge}</span>
         <span class="lm-tc-score-value">${sNum}</span>
       </div>`
    : `<div class="lm-tc-score" data-kind="rank" data-tt="${tip}">
         <span class="lm-tc-score-badge">#${m.rank || "-"}</span>
         <span class="lm-tc-score-value">${sNum}</span>
       </div>`;
  // s-PGR-S2 (#9): augment strip between summoners + CS, emitted only
  // when the table is in augment mode (showAug) so the grid column
  // count stays uniform across every row + both panels. Empty <div>
  // for a player with no augments keeps alignment.
  const augCell = showAug
    ? `<div class="lm-tc-augs">${_augIconsHtml(r.augments)}</div>`
    : "";
  // s220 (#H): champ level shows just the number (no "L" prefix).
  // s220 (#F): summoner spells now sit before CS (swapped).
  return `<li class="lm-tc-row${meRow}" data-team="${r.team_id}">
    <img class="lm-tc-portrait" src="${portrait}" alt="${slug || ''}" loading="lazy" onerror="this.style.visibility='hidden'">
    <div class="lm-tc-name">${name}${tag}</div>
    ${scoreCell}
    <span class="lm-tc-lvl" title="champion level">${r.champ_level || 0}</span>
    <span class="lm-tc-kda" title="kills / deaths / assists">${kda}</span>
    <div class="lm-tc-summs">${summHtml}</div>
    ${augCell}
    <span class="lm-tc-cs" title="creep score">${r.cs || 0} CS</span>
    <div class="lm-tc-items">${itemsHtml}</div>
  </li>`;
}

// s220 PGR S3: score-tier mapping for the hero 0-100 score. Thresholds
// chosen so a typical OK match lands "OK" + a real carry game lands
// "Excellent" - calibrated against the existing _rosterScores 100-point
// scale. data-tier attribute drives the color in last_match.css.
function _scoreTier(score) {
  const n = Number(score) || 0;
  if (n >= 80) return { label: "Excellent", key: "excellent" };
  if (n >= 65) return { label: "Good",      key: "good" };
  if (n >= 50) return { label: "OK",        key: "ok" };
  return            { label: "Bad",       key: "bad" };
}

// s220 PGR S3: paint the operator's 0-100 match score in the hero.
// Source: _rosterScores - same heuristic as the per-row chip + MVP
// card so the three numbers are mutually consistent. Hidden when
// LCU enrichment is absent (no roster -> no score).
//
// Task 7 de-dup (spec 7.2): the player-snapshot card above now carries
// this signal via its dial, so the standalone hero display is SUPPRESSED
// (always hidden). Its MVP-badge sibling survives untouched - _rosterScores
// / _renderMvpCard still compute + paint the roster rows + MVP/SVP cards;
// only this hero-level chip's DOM write is skipped.
function _setHeroScore(_m, _enriched) {
  const wrap = document.getElementById("lm-hero-score");
  if (wrap) { wrap.hidden = true; wrap.dataset.tier = ""; }
}

// S144-U-688: the rewind store's id of this match ("<platformId>_<gameId>",
// /api/last-match match.match_id). /api/post-game-rubric, /api/post-game-wpa
// and the Replay rows all key on it; match.id is the match_history ROW id,
// which the rewind store never holds (measured 2026-12-04: 0 of 354 rows
// resolved by it), so a fetch keyed on it always missed. "" when the match
// names none: no fetch, the empty card.
function _lmRewindMatchId(m) {
  const k = m && m.match_id;
  return (typeof k === "string" && k.trim()) ? k.trim() : "";
}

// Item 131 Slice A wire: per-role grading rubric FETCH. Fetches
// /api/post-game-rubric for the operator's row in this match. The grade
// is role-aware (sourced from core/post_game_rubric.py).
//
// Task 7 de-dup (spec 7.2): the standalone chip DISPLAY is SUPPRESSED
// (kept in the DOM, always hidden) - the player-snapshot card folds the
// grade into its dial. The fetch itself is KEPT (this is the sole rubric
// fetch on the page); its success payload feeds _buildPgrSnapshotModel +
// renderPlayerSnapshot into #pgr-snapshot-card, right where the old code
// called _setRubricComponents(data).
function _setHeroRoleGrade(m) {
  const wrap    = document.getElementById("lm-hero-role-grade");
  const roleEl  = document.getElementById("lm-hero-role-grade-role");
  const valueEl = document.getElementById("lm-hero-role-grade-value");
  const tierEl  = document.getElementById("lm-hero-role-grade-tier");
  if (wrap) { wrap.hidden = true; wrap.dataset.tier = ""; }
  const cardEl = document.getElementById("pgr-snapshot-card");
  const matchId = _lmRewindMatchId(m);
  if (!matchId) {
    if (roleEl)  roleEl.textContent = "-";
    if (valueEl) valueEl.textContent = "-";
    if (tierEl)  tierEl.textContent = "-";
    _setRubricComponents(null);
    _gradeFor = null;
    _gradeData = null;
    if (cardEl) renderPlayerSnapshot(cardEl, _emptyPgrSnapshotModel());
    return;
  }
  // S144-U-1088: another game's grade never stands under this one while its
  // own is on the way; a repaint of the same game keeps the grade it has.
  const gen = _gradeGen;
  if (_gradeFor !== matchId) {
    _gradeFor = null;
    _gradeData = null;
    if (cardEl) renderPlayerSnapshot(cardEl, _emptyPgrSnapshotModel("loading..."));
  }
  const paint = (data) => {
    if (!data || !data.ok) {
      _setRubricComponents(null);
      if (cardEl) renderPlayerSnapshot(cardEl, _emptyPgrSnapshotModel());
      return;
    }
    const score = Math.round(Number(data.total_score) || 0);
    const grade = String(data.percentile_grade || "-");
    const role  = String(data.role || "-");
    if (roleEl)  roleEl.textContent  = role;
    if (valueEl) valueEl.textContent = String(score);
    if (tierEl)  tierEl.textContent  = grade;
    if (wrap)    wrap.dataset.tier   = grade;
    _setRubricComponents(data);
    if (cardEl) renderPlayerSnapshot(cardEl, _buildPgrSnapshotModel(m, data));
  };
  const url = `/api/post-game-rubric?match_id=${encodeURIComponent(matchId)}`;
  fetch(url, { headers: { "Accept": "application/json" } })
    .then((r) => {
      if (r.status >= 500) throw (releaseBody(r), new Error(`HTTP ${r.status}`));
      return r.json();
    })
    .then((data) => {
      if (gen !== _gradeGen) return;
      _gradeFor = matchId;
      // Kept only once it has drawn, so an answer that cannot be drawn is
      // never drawn again by the catch below.
      _gradeData = null;
      paint(data);
      if (data && data.ok) _gradeData = data;
    })
    .catch((err) => {
      if (gen !== _gradeGen) return;
      _gradeFor = matchId;
      try { console.warn("[post-game-rubric] fetch failed:", err); } catch (_) {}
      paint(_gradeData);
    });
}

// LIFT 2a (2026-06-22): per-role score decomposition. The
// /api/post-game-rubric payload carries components{} + weights_used{}
// alongside the total. Each component value lives in [0, 2*weight]
// (core/post_game_rubric.py:_component_score): the median game lands at
// exactly `weight`, a 2x-saturated axis at `2*weight`. So per-axis
// saturation = comp / (2*weight), clamped [0,1] (0.5 == median, 1.0 ==
// maxed). Painted as 5 horizontal bars in a FIXED display order. The
// component key differs from the weight key for vision (vision ->
// vision_score) and dpm (dpm -> damage_per_min); _AXES holds that map.
// Idempotent full innerHTML rebuild; shown only for a non-empty
// components object, hidden + cleared otherwise (never throws).
const _AXES = [
  { comp: "kda",                weight: "kda",             label: "KDA" },
  { comp: "cs_per_min",         weight: "cs_per_min",      label: "CS/min" },
  { comp: "obj_participation",  weight: "obj_participation", label: "OBJ" },
  { comp: "vision",             weight: "vision_score",    label: "Vision" },
  { comp: "dpm",                weight: "damage_per_min",  label: "DPM" },
];

// Task 7 de-dup (spec 7.2): the standalone 5-bar decomposition is
// SUPPRESSED - the player-snapshot card's 4 bars (INCOME/COMBAT/
// OBJECTIVES/VISION) fold in the same components{}/weights_used{}
// signal via _buildPgrSnapshotModel's _pgrSaturation. This function is
// kept (its call sites + signature stay, and its axis-saturation
// formula is the one _buildPgrSnapshotModel reuses) but always no-ops
// its DOM write so the standalone block never double-renders.
function _setRubricComponents(_data) {
  const host = document.getElementById("lm-rubric-components");
  if (!host) return;
  host.hidden = true;
  host.innerHTML = "";
}

// Task 7 (spec 7.2): shared axis-saturation formula - identical to the
// one _setRubricComponents used before its DOM write was suppressed.
// sat = comp / (2*weight), clamped [0,1]; *100 for a 0..100 bar score.
// S144-U-729: null when the rubric did not grade the axis - its weight is
// absent or not > 0 (the data/post_game_rubric_weights.json override can
// set 0), or its component is absent / non-numeric. The card paints null
// as "-" and never names an ungraded axis as a strong or weak tag; it
// used to read 0, a measured "0" on an axis the grade never judged.
function _pgrSaturation(comps, weights, compKey, weightKey) {
  const rawComp = comps ? comps[compKey] : null;
  const rawW = weights ? weights[weightKey] : null;
  if (rawComp == null || rawW == null) return null;
  const comp = Number(rawComp);
  const w = Number(rawW);
  if (!Number.isFinite(comp) || !Number.isFinite(w) || !(w > 0)) return null;
  let sat = comp / (2 * w);
  if (sat < 0) sat = 0;
  if (sat > 1) sat = 1;
  return sat * 100;
}

// Task 7 (spec 7.2): dial band thresholds - 65/35 mirrors the rest of
// the PGR's score-tier conventions (_scoreTier's own 65 "Good" floor).
function _pgrDialBand(value) {
  if (value >= 65) return "good";
  if (value >= 35) return "ok";
  return "poor";
}

// S144-U-913: the review's ONE family read - "sr", "aram" or "arena" -
// lib/match_family.js matchFamily over the enriched queue id and the enriched
// game mode, the store row's mode word (core/match_db.py SR / ARAM / ARENA /
// BRAWL / TFT) standing in only when the enriched game mode is blank. The
// result pill, the Team Comp grouping, the team totals chart and the PGR
// card's View Profile all read it; before, only the card fell back to the
// store word, so an Arena game with no enriched queue id or game mode was
// Arena on the card and Summoner's Rift everywhere else (a VICTORY / DEFEAT
// pill, the lobby split on team_id 100 / 200). historical_pgr.js carries the
// same helper. dashboard/builders_last_match.py _is_arena_game reads the
// store word too.
function _reviewFamily(m, enriched) {
  const gameMode = _modeText(enriched && enriched.game_mode) || _modeText(m && m.mode);
  return matchFamily(enriched && enriched.queue_id, gameMode);
}

// Task 7 (spec 7.2): mode inference from the last-match `m` for
// profile_ref.mode. S144-U-911 / S144-U-913: the review's _reviewFamily.
function _pgrInferMode(m) {
  return _reviewFamily(m, m && m.enriched);
}

// Task 7 (spec 7.2): the empty/failure-path model - rendered whenever
// the rubric fetch has no usable payload (no match id / !ok / network
// error). Mirrors dashboard/routes_player_snapshot.py's own empty shape
// (see player_snapshot.js's model contract docstring) so the card's
// existing empty-state rendering (the "-" sentinel, reserved height)
// applies unchanged.
function _emptyPgrSnapshotModel(label = "No grade yet") {
  return {
    header: { name: null, rank_tier: null, rank_lp: null, level: null,
              streak: null, champion_id: null, result: null },
    dial: { value: 0, band: "poor", label },
    minis: [], bars: [], tags: [],
    profile_ref: { mode: null, window: null, match_id: null },
    confidence: "insufficient", sample_n: 0, empty: true,
  };
}

// Task 7 (spec 7.2): PGR player-snapshot adapter. Assembles the
// renderPlayerSnapshot model from the last-match `m` (already in scope
// at the call site) + the /api/post-game-rubric `rubric` payload
// _setHeroRoleGrade just fetched. No new fetch - both objects are
// already in hand at the call site (the success branch of the rubric fetch in
// `_setHeroRoleGrade`, where `_setRubricComponents(data)` runs).
//
// bars (spec 4.4 PGR): INCOME = cs_per_min saturation; COMBAT = mean of
// kda + dpm saturation; OBJECTIVES = obj_participation saturation;
// VISION = vision saturation. All source_truth (computed straight off
// the rubric, not inferred/estimated).
//
// dial: value = round(rubric.total_score); band by 65/35; label = the
// rubric's own percentile_grade (S+/S/A/B/C/D) - keeps the dial's big
// number in lock-step with the grade the operator already knows from
// the (now-hidden) role-grade chip.
//
// header: result + champion_id come from the last-match `m.enriched`
// (win: boolean, champion_id: numeric DDragon id - see the SR fixture
// web/data/ui_mock/last_match_sr.json's enriched block). A per-match
// card has no rank/level/name context, so those stay null (the "-"
// sentinel is correct here per feedback_no_reflow_on_data_absence).
//
// minis: KDA from `m.kda_ratio` (source_truth); Win-Rate is null/"-"
// (single match, no window - never fabricate a rate off n=1); K-P from
// `m.kp_pct` (this last-match payload's own team-kills-derived field,
// source_truth - see _setStatsGrid's identical use of m.kp_pct).
//
// tags: 1 to 3, derived from the rubric's 5 components - the strongest
// saturation -> a "strong" tag, the weakest -> a "weak" tag, plus a
// neutral role tag (rubric.role, e.g. "ADC"/"JG").
// S144-U-1079: a saturation of _PGR_MEDIAN is the role's median game, so
// the strong tag needs an axis above it and the weak tag one below it. The
// rubric grades a game with no lane roles as a mid laner's; there the card
// claims no role, strength or weakness.
const _PGR_AXIS_TAG = {
  kda: "Sharp Combat", cs_per_min: "Strong Farm",
  obj_participation: "Objective Focus", vision: "Vision Control",
  dpm: "High Damage",
};
const _PGR_AXIS_TAG_WEAK = {
  kda: "Combat Shy", cs_per_min: "Farm Behind",
  obj_participation: "Objective Absent", vision: "Visionless",
  dpm: "Low Damage",
};

const _PGR_MEDIAN = 50;

// Game modes on the "sr" family that send no lane role: 0 of the 29 URF, 4
// Nexus Blitz and 1 Practice Tool games in data/rewind_history.db hold one
// (nor do the 2081 ARAM and 134 Arena games).
const _PGR_NO_ROLE_GAME_MODES = Object.freeze(
  ["URF", "ARURF", "NEXUSBLITZ", "PRACTICETOOL"]);

function _pgrHasLaneRole(m, enriched) {
  return _reviewFamily(m, enriched) === "sr"
    && !_PGR_NO_ROLE_GAME_MODES.includes(
      _modeText(enriched && enriched.game_mode).toUpperCase());
}

// S144-U-1087: rubric components a family's map gives the player nothing to
// do about: no ward in ARAM; no ward, minion wave, tower or neutral objective
// in Arena. They have no score ("-"), where they read a measured 0. The same
// list as the Home card's, core/player_gpi.py unplayed_axes (farming is
// cs_per_min here).
const _PGR_UNPLAYED = Object.freeze({
  aram: Object.freeze(["vision"]),
  arena: Object.freeze(["cs_per_min", "obj_participation", "vision"]),
});

function _buildPgrSnapshotModel(m, rubric) {
  const match = m || {};
  const enriched = match.enriched || null;
  const comps = (rubric && rubric.components) || {};
  const weights = (rubric && rubric.weights_used) || {};
  const unplayed = _PGR_UNPLAYED[_reviewFamily(match, enriched)] || [];
  const sat = (comp, weight) => (unplayed.includes(comp)
    ? null : _pgrSaturation(comps, weights, comp, weight));

  const satCs   = sat("cs_per_min", "cs_per_min");
  const satKda  = sat("kda", "kda");
  const satObj  = sat("obj_participation", "obj_participation");
  const satDpm  = sat("dpm", "damage_per_min");
  const satVis  = sat("vision", "vision_score");
  // S144-U-729: COMBAT is the mean of its GRADED halves only; null when
  // neither KDA nor DPM was graded.
  const combatHalves = [satKda, satDpm].filter((s) => s !== null);
  const satCombat = combatHalves.length
    ? combatHalves.reduce((a, b) => a + b, 0) / combatHalves.length
    : null;

  const bars = [
    { key: "income",     label: "INCOME",     score: satCs,     provenance: "source_truth" },
    { key: "combat",     label: "COMBAT",     score: satCombat, provenance: "source_truth" },
    { key: "objectives", label: "OBJECTIVES", score: satObj,    provenance: "source_truth" },
    { key: "vision",     label: "VISION",     score: satVis,    provenance: "source_truth" },
  ];

  const dialValue = Math.round(Number(rubric && rubric.total_score) || 0);
  const dial = {
    value: dialValue,
    band: _pgrDialBand(dialValue),
    label: String((rubric && rubric.percentile_grade) || "-"),
  };

  const win = enriched && enriched.win != null ? !!enriched.win : null;
  const result = (win === true) ? "win" : (win === false) ? "loss" : null;
  const championId = (enriched && enriched.champion_id != null)
    ? enriched.champion_id : null;
  const header = {
    name: null, rank_tier: null, rank_lp: null, level: null, streak: null,
    champion_id: championId, result: result,
  };

  const kdaVal = (typeof match.kda_ratio === "number")
    ? match.kda_ratio.toFixed(2) : "-";
  const kpVal = (typeof match.kp_pct === "number")
    ? `${Math.round(match.kp_pct)}%` : "-";
  const minis = [
    { key: "kda", value: kdaVal, provenance: "source_truth" },
    { key: "winrate", value: "-", provenance: "source_truth" },
    { key: "kp", value: kpVal, provenance: "source_truth" },
  ];

  // S144-U-729: only GRADED axes (non-null saturation) can name the strong
  // or weak tag; a slot with no axis to name is omitted (the card contract:
  // "a slot is omitted, never invented").
  const hasRole = _pgrHasLaneRole(match, enriched);
  const axisScores = !hasRole ? [] : [
    ["kda", satKda], ["cs_per_min", satCs], ["obj_participation", satObj],
    ["vision", satVis], ["dpm", satDpm],
  ].filter((pair) => pair[1] !== null);
  let strongest = axisScores[0] || null;
  let weakest = axisScores[0] || null;
  for (const pair of axisScores) {
    if (pair[1] > strongest[1]) strongest = pair;
    if (pair[1] < weakest[1]) weakest = pair;
  }
  const roleTag = hasRole ? String((rubric && rubric.role) || "").trim() : "";
  const tags = [{ label: roleTag || "This Match", tone: "neutral" }];
  if (strongest && strongest[1] > _PGR_MEDIAN) {
    tags.unshift({ label: _PGR_AXIS_TAG[strongest[0]], tone: "strong" });
  }
  if (weakest && weakest[1] < _PGR_MEDIAN) {
    tags.push({ label: _PGR_AXIS_TAG_WEAK[weakest[0]], tone: "weak" });
  }

  const hasRubric = !!(rubric && rubric.ok);
  return {
    header, dial, minis, bars, tags,
    profile_ref: { mode: _pgrInferMode(match), window: null, match_id: match.id || null },
    confidence: hasRubric ? "high" : "insufficient",
    sample_n: 1,
    empty: !hasRubric,
  };
}

// s220 PGR S3: render a aggregator-G-style MVP / SVP card above one team's
// roster list. `top` is the highest-scoring row on that side; `sm` is
// its meta (badge/rank/score) from rankSide. data-kind drives the
// visual flavor (mvp -> gold-tinted, svp -> accent-tinted). Hidden
// when there is no top entry or no badge (defensive).
function _renderMvpCard(cardId, top, sm) {
  const card = document.getElementById(cardId);
  if (!card) return;
  if (!top || !sm || !sm.badge) {
    card.hidden = true; card.dataset.kind = ""; card.innerHTML = "";
    return;
  }
  const slug = (CHAMPS && CHAMPS.byId && CHAMPS.byId[String(top.champion_id)]) || "";
  const portrait = slug ? `/icons/champions/${slug}.png` : "";
  const score = Math.round(Number(sm.score) || 0);
  const name  = _escHtml(top.game_name || "-");
  const kind  = sm.badge.toLowerCase();
  const tier  = _scoreTier(score);
  card.innerHTML = `
    <img class="lm-tc-mvp-portrait" src="${portrait}" alt="" loading="lazy"
         onerror="this.style.visibility='hidden'" />
    <svg class="lm-tc-mvp-crown" viewBox="0 0 24 16" aria-hidden="true">
      <path d="M2 14 L4 4 L8 9 L12 2 L16 9 L20 4 L22 14 Z"></path>
    </svg>
    <div class="lm-tc-mvp-meta">
      <span class="lm-tc-mvp-badge">${sm.badge}</span>
      <span class="lm-tc-mvp-name">${name}</span>
    </div>
    <div class="lm-tc-mvp-score" data-tier="${tier.key}">
      <span class="lm-tc-mvp-score-value">${score}</span>
      <span class="lm-tc-mvp-score-tier">${tier.label}</span>
    </div>
  `;
  card.hidden = false;
  card.dataset.kind = kind;
}

// s220: per-player overall score -> { participant_id: score } map.
// _setTeamComp turns this into a per-side 1..N rank + MVP/SVP badge.
// Transparent heuristic (surfaced in each row's hover tooltip): a
// weighted blend of KDA, damage to champs, gold, CS, vision, and
// damage tanked, each normalized to the lobby max so it's comparable
// across roles + modes. Not Riot's MVP formula (proprietary) - a
// defensible proxy from the roster fields we already ship.
function _rosterScores(roster) {
  const rows = roster || [];
  if (!rows.length) return {};
  const maxOf = (sel) => {
    let mx = 1;
    for (const r of rows) { const v = Number(sel(r)) || 0; if (v > mx) mx = v; }
    return mx;
  };
  const mDmg  = maxOf((r) => r.damage_to_champs);
  const mGold = maxOf((r) => r.gold);
  const mCs   = maxOf((r) => r.cs);
  const mVis  = maxOf((r) => r.vision_score);
  const mTank = maxOf((r) => r.damage_taken);
  const scored = rows.map((r) => {
    const k = +r.kills || 0, d = +r.deaths || 0, a = +r.assists || 0;
    const kdaN = Math.min(((k + a) / Math.max(d, 1)) / 6, 1);
    const score = 100 * (
      0.30 * kdaN +
      0.28 * ((+r.damage_to_champs || 0) / mDmg) +
      0.16 * ((+r.gold || 0) / mGold) +
      0.12 * ((+r.cs || 0) / mCs) +
      0.08 * ((+r.vision_score || 0) / mVis) +
      0.06 * ((+r.damage_taken || 0) / mTank)
    );
    return { pid: r.participant_id, score };
  });
  const out = {};
  scored.forEach((e) => { out[e.pid] = e.score; });
  return out;
}

// OQ12 slice B: normalized carry-metric benchmark sub-line. metricObj is
// one of carry_normalized.{kp_pct,gold_share_pct,dmg_share_pct} from
// /api/last-match: {value,p25,p50,p75,n,band}. Renders "HIGH - p50 26"
// under the stat value; band high/low tints via lm-bench-high/-low (avg
// is neither). Old payloads LACK carry_normalized entirely - any null
// value/p50 keeps the sub-line hidden. Idempotent (re-render safe):
// band classes are stripped up front, hidden+text reset on the null arm.
// S144-U-824: `share` marks a cell whose value line is NOT the benchmarked
// percent (Damage paints raw damage dealt, the band rates the share of
// team damage), so the line names the share and its unit: "HIGH - 28%
// share, p50 23%"; a share that is not a finite number keeps the band and
// median, "HIGH - share p50 23%". The share line is painted as two
// unbreakable groups (.lm-bench-part), so a narrow column (1280 to 1440
// wide windows) breaks it once, before "p50", never mid-phrase.
function _paintBench(el, band, metricObj, share) {
  const tag = band.toUpperCase();
  const p50 = Math.round(metricObj.p50);
  if (!share) {
    el.textContent = `${tag} - p50 ${p50}`;
    return;
  }
  const v = metricObj.value;
  const head = (typeof v === "number" && Number.isFinite(v))
    ? `${tag} - ${Math.round(v)}% share,` : `${tag} - share`;
  el.textContent = "";
  [head, `p50 ${p50}%`].forEach((t, i) => {
    if (i) el.appendChild(document.createTextNode(" "));
    const part = document.createElement("span");
    part.className = "lm-bench-part";
    part.textContent = t;
    el.appendChild(part);
  });
}

function _setBenchSub(elId, metricObj, share = false) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.classList.remove("lm-bench-high", "lm-bench-low");
  if (metricObj && metricObj.value != null && metricObj.p50 != null) {
    const band = (metricObj.band === "high" || metricObj.band === "low")
                  ? metricObj.band : "avg";
    _paintBench(el, band, metricObj, share);
    if (band === "high") el.classList.add("lm-bench-high");
    else if (band === "low") el.classList.add("lm-bench-low");
    el.hidden = false;
  } else {
    el.hidden = true;
    el.textContent = "";
  }
}

// OQ12: add the benchmark cohort to each bench-carrying stat cell's data-tt
// tooltip. S144-U-825: the cohort is a row in words ("Compared with mid
// laners in games of 30 min or longer (455 player games).", lib/
// bench_cohort.js), never the raw "MIDDLE|long" key, and each cell counts
// its OWN metric's samples (an Arena bench holds 108 KP samples but 216
// gold / damage ones). The pristine tooltip is stashed in data-tt-base on
// first touch so repeated renders re-compose instead of accreting
// (renderer-idempotency rule).
function _extendBenchTooltips(cn, cells) {
  const benchKey = cn ? cn.bench_key : null;
  for (const [id, metric] of cells) {
    const el = document.getElementById(id);
    const m = (cn && cn[metric]) || null;
    setCellCohortTooltip(el && el.closest(".lm-hero-stat"), benchKey,
                         m ? m.n : null);
  }
}

function _setStatsGrid(m, enriched) {
  // s219 v6: section 2 of hero - 2 rows x 4 cols. Row 1: Gold% / Vision /
  // CS / Tanked. Row 2: KP% / Damage / CS/min / Heal+Shield.
  const cs       = document.getElementById("lm-cs");
  const cspm     = document.getElementById("lm-cs-per-min");
  const kp       = document.getElementById("lm-kp");
  const gshare   = document.getElementById("lm-gold-share");
  const vision   = document.getElementById("lm-vision");
  const tankDmg  = document.getElementById("lm-tank-dmg");
  const damage   = document.getElementById("lm-damage");
  const healing  = document.getElementById("lm-healing");

  if (cs)   cs.textContent   = (m.cs != null && m.cs > 0) ? String(m.cs) : "-";
  if (cspm) cspm.textContent = (typeof m.cs_per_min === "number")
                                ? m.cs_per_min.toFixed(1) : "-";
  if (kp)   kp.textContent   = (typeof m.kp_pct === "number")
                                ? `${Math.round(m.kp_pct)}%` : "-";
  if (gshare) gshare.textContent = (typeof m.gold_share_pct === "number")
                                ? `${Math.round(m.gold_share_pct)}%` : "-";

  // Enriched-only stats - Vision / Damage / Tanked / Heal+Shield.
  const e   = enriched || {};
  const dmg = e.damage  || {};
  const sup = e.support || {};
  const vs  = e.vision  || {};

  if (vision)  vision.textContent  = (vs.score != null) ? String(vs.score) : "-";
  if (tankDmg) tankDmg.textContent = (dmg.taken)
                                      ? _fmtThousands(dmg.taken) : "-";
  if (damage)  damage.textContent  = (dmg.dealt_to_champs)
                                      ? _fmtThousands(dmg.dealt_to_champs) : "-";
  if (healing) {
    const hs = sup.heal_plus_shield || 0;
    healing.textContent = hs > 0 ? _fmtThousands(hs) : "-";
  }

  // OQ12 slice B: benchmark sub-lines under Gold% / KP% / Damage.
  const cn = m.carry_normalized || null;
  _setBenchSub("lm-kp-bench",         cn ? cn.kp_pct         : null);
  _setBenchSub("lm-gold-share-bench", cn ? cn.gold_share_pct : null);
  _setBenchSub("lm-dmg-bench",        cn ? cn.dmg_share_pct  : null, true);
  _extendBenchTooltips(cn, [["lm-kp-bench", "kp_pct"],
                            ["lm-gold-share-bench", "gold_share_pct"],
                            ["lm-dmg-bench", "dmg_share_pct"]]);
}

// s219 v5: Chart tab - team-aggregate ally vs enemy bars.
// Derived from enriched.roster (per-player KDA/damage/gold/vision)
// + enriched.teams (tower/dragon/baron/inhibitor kills). Each row is
// a pair of bars normalized to the larger value so the visual diff
// reads instantly. Pit objectives (Dragons / Barons / Heralds / Void Grubs) follow
// the MAP (_LM_MAP_PIT_ROWS); tower kills show in all 5v5 modes, vision
// wherever it is non-zero or a ward can be placed (_LM_NO_WARD_MAPS).
//
// RM-976: the pit rows used to follow isSr (= not ARAM, not Arena), so a
// Nexus Blitz game (mapId 21, a Brawl mode) drew "Dragons 0 vs 0" and
// "Barons 0 vs 0" for a map with neither pit. Measured over
// data/rewind_history.db: the NEXUSBLITZ games carry 0 dragon and 0 baron
// kills on every team row but real herald kills, so map 21 keeps Heralds.
// Any other known map draws no pit row; a payload with no map_id keeps the
// old isSr default.
//
// RM-977: Void Grubs (teams[].horde_kills, LCU hordeKills) is a Rift pit
// row too. builders_lcu_enrich emits it but the chart never drew it. Drawn
// only when a team row carries the key, so a payload enriched before the
// key existed shows no row instead of a fake "0 vs 0".
const _LM_MAP_PIT_ROWS = Object.freeze({
  11: Object.freeze(["dragon", "baron", "herald", "grubs"]),
  21: Object.freeze(["herald"]),
});

// S144-U-513: no ward can be placed on the Howling Abyss (map 12) or in
// Arena (map 30): 0 of 20804 map-12 and 0 of 2414 map-30 rows in
// data/rewind_history.db place one, and most of those games score 0 vision
// on every player, so the chart drew "Vision 0 vs 0". On these maps the
// Vision row is dropped when both totals are 0; a non-zero total still
// draws (a few recorded games score vision there). With no map_id the
// ARAM / Arena queue or game mode stands in for the map.
const _LM_NO_WARD_MAPS = Object.freeze([12, 30]);

// S144-U-515: Arena (map 30) has no tower: 0 of the 322 map-30 team rows
// in data/rewind_history.db record a tower kill, so the chart drew
// "Towers 0 vs 0". Arena's real team is the roster's subteam_id (team_id is
// only a 100 / 200 half of the lobby in every recorded game), and the
// enemy bar is the per-team average of the other teams, marked "vs avg",
// so two players are not compared with the rest of the lobby summed.
const _LM_NO_TOWER_MAPS = Object.freeze([30]);

function _setChart(enriched, family) {
  const wrap = document.getElementById("lm-chart-wrap");
  const list = document.getElementById("lm-chart-list");
  const pending = document.getElementById("lm-chart-pending");
  if (!wrap || !list) return;
  if (!enriched || !enriched.roster || !enriched.roster.length) {
    wrap.hidden = true;
    if (pending) pending.hidden = false;
    return;
  }
  wrap.hidden = false;
  if (pending) pending.hidden = true;

  // Build rows. Suppress mode-irrelevant rows.
  // S144-U-911: the family from the core-pinned queue table, so a 720 / 920 /
  // Mayhem-variant game with a blank game mode and no map id is not drawn
  // the Rift's pit rows. S144-U-913: `family` is the review's _reviewFamily.
  const isArena  = family === "arena";
  const isSr     = family === "sr";

  const myTid = enriched.team_id;
  const roster = enriched.roster || [];
  const meRow = roster.find((r) => r && r.is_me) || null;
  const mySub = isArena && meRow ? (Number(meRow.subteam_id) || 0) : 0;
  const sideOf = mySub > 0
    ? (r) => Number(r.subteam_id) || 0
    : (r) => r.team_id;
  const mySide = mySub > 0 ? mySub : myTid;
  const ally  = roster.filter((r) => sideOf(r) === mySide);
  const enemy = roster.filter((r) => sideOf(r) !== mySide);
  const teams = enriched.teams || [];
  const myTeam = teams.find((t) => t.team_id === myTid) || {};
  const enemyTeam = teams.find((t) => t.team_id !== myTid) || {};

  // Arena: the enemy bar is the average of the other teams (S144-U-515).
  const otherTeams = isArena ? new Set(enemy.map(sideOf)).size : 0;
  const avgOthers = otherTeams > 1;
  const enemyDiv = avgOthers ? otherTeams : 1;

  const sum = (arr, fn) => arr.reduce((a, r) => a + (Number(fn(r)) || 0), 0);
  const enemySum = (fn) => Math.round(sum(enemy, fn) / enemyDiv);

  const rows = [
    { label: "Kills",   ally: sum(ally, r => r.kills),   enemy: enemySum(r => r.kills) },
    { label: "Deaths",  ally: sum(ally, r => r.deaths),  enemy: enemySum(r => r.deaths) },
    { label: "Assists", ally: sum(ally, r => r.assists), enemy: enemySum(r => r.assists) },
    { label: "Damage",  ally: sum(ally, r => r.damage_to_champs), enemy: enemySum(r => r.damage_to_champs), fmt: _fmtThousands },
    { label: "Damage Tkn", ally: sum(ally, r => r.damage_taken), enemy: enemySum(r => r.damage_taken), fmt: _fmtThousands },
    { label: "Gold",    ally: sum(ally, r => r.gold), enemy: enemySum(r => r.gold), fmt: _fmtThousands },
  ];
  const mapId = Number(enriched.map_id) || 0;
  const noWards = mapId > 0 ? _LM_NO_WARD_MAPS.includes(mapId) : !isSr;
  const vision = { label: "Vision",  ally: sum(ally, r => r.vision_score), enemy: enemySum(r => r.vision_score) };
  if (!noWards || vision.ally > 0 || vision.enemy > 0) rows.push(vision);
  const noTowers = mapId > 0 ? _LM_NO_TOWER_MAPS.includes(mapId) : isArena;
  if (!noTowers && (myTeam.tower_kills != null || enemyTeam.tower_kills != null)) {
    rows.push({ label: "Towers", ally: myTeam.tower_kills || 0, enemy: enemyTeam.tower_kills || 0 });
  }
  const pits = mapId > 0
    ? (_LM_MAP_PIT_ROWS[mapId] || [])
    : (isSr ? _LM_MAP_PIT_ROWS[11] : []);
  if (pits.includes("dragon")) {
    rows.push({ label: "Dragons", ally: myTeam.dragon_kills || 0, enemy: enemyTeam.dragon_kills || 0 });
  }
  if (pits.includes("baron")) {
    rows.push({ label: "Barons",  ally: myTeam.baron_kills  || 0, enemy: enemyTeam.baron_kills  || 0 });
  }
  if (pits.includes("herald")) {
    rows.push({ label: "Heralds", ally: myTeam.rift_herald_kills || 0, enemy: enemyTeam.rift_herald_kills || 0 });
  }
  if (pits.includes("grubs") && (myTeam.horde_kills != null || enemyTeam.horde_kills != null)) {
    rows.push({ label: "Void Grubs", ally: myTeam.horde_kills || 0, enemy: enemyTeam.horde_kills || 0 });
  }

  const vsCell = avgOthers
    ? `<div class="lm-chart-vs" title="Your team vs the average of the other ${otherTeams} teams">vs avg</div>`
    : `<div class="lm-chart-vs">vs</div>`;
  list.innerHTML = rows.map((r) => {
    const max = Math.max(r.ally, r.enemy, 1);
    const allyPct  = Math.round((r.ally  / max) * 100);
    const enemyPct = Math.round((r.enemy / max) * 100);
    const fmtFn = r.fmt || ((v) => String(v));
    return `<li class="lm-chart-row">
      <div class="lm-chart-label">${_escHtml(r.label)}</div>
      <div class="lm-chart-bar lm-chart-bar-ally">
        <span class="lm-chart-bar-fill" style="width:${allyPct}%"></span>
        <span class="lm-chart-bar-value">${_escHtml(fmtFn(r.ally))}</span>
      </div>
      ${vsCell}
      <div class="lm-chart-bar lm-chart-bar-enemy">
        <span class="lm-chart-bar-fill" style="width:${enemyPct}%"></span>
        <span class="lm-chart-bar-value">${_escHtml(fmtFn(r.enemy))}</span>
      </div>
    </li>`;
  }).join("");
}

function _fmtThousands(n) {
  const v = Number(n) || 0;
  if (v >= 1000) return `${(v / 1000).toFixed(1)}k`;
  return String(v);
}

// s220 Item E (phase 1): Timeline tab - per-minute gold/XP/CS
// differential sparklines + an objective-event ribbon. Diffs are
// ally - enemy (positive = operator's team ahead). Data comes from
// enriched.timeline (dashboard.builders._enrich_timeline_from_lcu);
// absent until a game completes post-agent-redeploy -> placeholder.
function _setTimeline(enriched) {
  const wrap    = document.getElementById("lm-tl-wrap");
  const charts  = document.getElementById("lm-tl-charts");
  const ribbon  = document.getElementById("lm-tl-ribbon");
  const pending = document.getElementById("lm-tl-pending");
  if (!wrap || !charts || !ribbon) return;
  const tl = enriched && enriched.timeline;
  const series = tl && tl.series;
  if (!tl || !series || !Array.isArray(series.gold) || series.gold.length < 2) {
    wrap.hidden = true;
    if (pending) pending.hidden = false;
    return;
  }
  wrap.hidden = false;
  if (pending) pending.hidden = true;

  const fin = tl.final || {};
  const specs = [
    { key: "gold", label: "GOLD", thousands: true  },
    { key: "xp",   label: "XP",   thousands: true  },
    { key: "cs",   label: "CS",   thousands: false },
  ];
  charts.innerHTML = specs.map((sp) => {
    const data = series[sp.key] || [];
    const finalV = (typeof fin[sp.key] === "number")
      ? fin[sp.key] : (data[data.length - 1] || 0);
    const lead = finalV > 0 ? "ally" : (finalV < 0 ? "enemy" : "even");
    return `<div class="lm-tl-chart" data-lead="${lead}">
      <div class="lm-tl-chart-top">
        <span class="lm-tl-chart-label">${sp.label} DIFF</span>
        <span class="lm-tl-chart-final">${_escHtml(_fmtSigned(finalV, sp.thousands))}</span>
      </div>
      ${_tlSparkline(data)}
    </div>`;
  }).join("");

  const evs = Array.isArray(tl.events) ? tl.events : [];
  if (!evs.length) {
    ribbon.innerHTML = `<li class="lm-tl-ev-empty">no objective events recorded</li>`;
  } else {
    ribbon.innerHTML = evs.map((e) => {
      const team  = (e && e.team) || "neutral";
      const clock = _escHtml(String(e && e.clock || ""));
      const label = _escHtml(String(e && e.label || ""));
      const side  = team === "ally" ? "Ally"
                  : (team === "enemy" ? "Enemy" : "");
      return `<li class="lm-tl-ev" data-team="${team}">
        <span class="lm-tl-ev-clock">${clock}</span>
        <span class="lm-tl-ev-label">${label}</span>
        <span class="lm-tl-ev-side">${side}</span>
      </li>`;
    }).join("");
  }
}

// Inline SVG sparkline with a zero baseline. preserveAspectRatio=none
// so it stretches to the card width; stroke/area use currentColor so
// the parent .lm-tl-chart[data-lead] rule tints the whole thing by who
// ended ahead. vector-effect keeps the 2px stroke crisp despite the
// non-uniform scale.
function _tlSparkline(data) {
  const n = (data && data.length) || 0;
  const W = 100, H = 40, PAD = 3;
  if (n < 2) {
    return `<svg class="lm-tl-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true"></svg>`;
  }
  let maxAbs = 1;
  for (const v of data) {
    const a = Math.abs(Number(v) || 0);
    if (a > maxAbs) maxAbs = a;
  }
  const half = (H / 2) - PAD;
  const xAt = (i) => ((i / (n - 1)) * W);
  const yAt = (v) => (H / 2) - ((Number(v) || 0) / maxAbs) * half;
  let line = "";
  for (let i = 0; i < n; i++) {
    line += (i === 0 ? "M" : "L") + xAt(i).toFixed(2) + " " + yAt(data[i]).toFixed(2) + " ";
  }
  const midY = (H / 2).toFixed(2);
  const area = `${line}L${W} ${midY} L0 ${midY} Z`;
  return `<svg class="lm-tl-spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
    <line class="lm-tl-spark-zero" x1="0" y1="${midY}" x2="${W}" y2="${midY}"></line>
    <path class="lm-tl-spark-area" d="${area}"></path>
    <path class="lm-tl-spark-line" d="${line.trim()}"></path>
  </svg>`;
}

function _fmtSigned(v, thousands) {
  const n = Number(v) || 0;
  const sign = n > 0 ? "+" : (n < 0 ? "-" : "");
  const abs = Math.abs(n);
  const body = thousands ? _fmtThousands(abs) : String(Math.round(abs));
  return `${sign}${body}`;
}

function _setPhases(m, enriched) {
  // s220 PGR S2: trigger the WPA fetch for this match, keyed on the rewind
  // store's id (S144-U-688, _lmRewindMatchId). operator's side may live on
  // m.tracked_side or enriched.tracked_side - check both.
  const matchId = _lmRewindMatchId(m);
  let operatorTeam = 0;
  if (m && (m.tracked_side === 100 || m.tracked_side === 200)) {
    operatorTeam = m.tracked_side;
  } else if (enriched && (enriched.tracked_side === 100 || enriched.tracked_side === 200)) {
    operatorTeam = enriched.tracked_side;
  } else if (enriched && (enriched.team_id === 100 || enriched.team_id === 200)) {
    // The live /api/last-match payload carries tracked_side=null but
    // enriched.team_id IS the operator's side (corroborated by the is_me
    // participant). Fall back to it so the ally/enemy mapping is correct.
    operatorTeam = enriched.team_id;
  }
  // Skip non-SR modes - the WPA model is trained on SR timelines.
  const mode = _modeText(m && m.mode);
  if (mode && !/CLASSIC|SR|RANKED|DRAFT|NORMAL/i.test(mode)) {
    clearPhases();
    try { clearWinprob(); } catch (_e) { /* PGR never errors on the graph */ }
    return;
  }
  fetchAndRenderPhases(matchId, operatorTeam);
  // PGR reframe S3: win-prob graph fetches the same /api/post-game-wpa
  // (its own cache/mock path) and draws the curve. Fail-soft.
  try { renderPgrWinprob(matchId, operatorTeam); } catch (_e) { /* PGR never errors on the graph */ }
}

function _setQuickReview(qr) {
  _renderQrColumn("lm-qr-right", qr.right);
  _renderQrColumn("lm-qr-wrong", qr.wrong_team);
  _renderQrColumn("lm-qr-chronic", qr.my_chronic);
}

function _renderQrColumn(elementId, items) {
  const ul = document.getElementById(elementId);
  if (!ul) return;
  if (!items || !items.length) {
    ul.innerHTML = '<li class="lm-qr-empty">no signal</li>';
    return;
  }
  const html = items.map((it) => {
    const text = String(it && it.text || "");
    const why  = String(it && it.why  || "");
    const safeText = _escHtml(text);
    const safeWhy  = _escHtml(why);
    return `<li data-tt-html="${safeWhy.replace(/"/g, "&quot;")}">${safeText}</li>`;
  }).join("");
  ul.innerHTML = html;
}

function _setReviewButton(m) {
  const btn = document.getElementById("lm-go-to-review");
  if (!btn) return;
  // S144-U-688: Replay's rows carry the rewind key, so that is the id the
  // focus hand-off stashes; the button still opens Replay without one.
  btn.dataset.matchId = _lmRewindMatchId(m);
  btn.disabled = !m.id;
}

/* -- RM-616: TFT Post Game Review ------------------------------------- */

// Toggle the TFT card (#lm-tft) against the LoL body (#lm-body).
function _showTftMount(on) {
  const tft = document.getElementById("lm-tft");
  const body = document.getElementById("lm-body");
  if (tft) {
    tft.hidden = !on;
    if (!on) tft.innerHTML = "";
  }
  if (body) body.hidden = !!on;
}

// RM-2242: while the page has no game to show and the last one played was TFT,
// it is the TFT card, empty, with the room of its full self - never the League
// body. _noGame says why it is empty ("" = a game is on the page); the League
// empty state is always painted underneath, so it is there when TFT is over.
const _TFT_NO_GAME = {
  waiting: "loading...",
  none: "The finished game shows here once it is stored.",
  failed: "The review did not load.",
};
let _noGame = "";
let _tftPost = false;

function _tftEmpty(why) {
  _noGame = why;
  if (_tftPost) {
    _renderTftLastMatch({ match: { missing_note: _TFT_NO_GAME[why] }, empty: true });
  }
}

// RM-2242: a repaint of the same game leaves its round-by-round blocks
// (tft_postmatch.js) where they are: they hold the card's only controls.
function _setTftCard(host, m, html) {
  const box = host.querySelector(".tftpm");
  if (!box || box.dataset.game !== String(m.game_id)) {
    host.innerHTML = html;
    return;
  }
  [...host.children].forEach((n) => { if (n !== box) n.remove(); });
  box.insertAdjacentHTML("beforebegin", html);
}

/** Follow /api/state's tft_context; a no-op while it says the same. */
export function syncTftReview(latest) {
  const on = isTftPost(latest);
  if (on === _tftPost) return;
  _tftPost = on;
  if (!_noGame) return;
  if (on) { _tftEmpty(_noGame); return; }
  _showTftMount(false);
  const meta = document.getElementById("lm-meta");
  if (meta && _noGame === "waiting") meta.textContent = "loading...";
  else if (_noGame !== "waiting") _setEmptyState((_lastData && _lastData.error)
    || (_noGame === "failed" ? "fetch failed" : ""));
}

function _ordinal(n) {
  const v = Number(n) || 0;
  const t = v % 100;
  if (t >= 11 && t <= 13) return `${v}th`;
  return `${v}${({ 1: "st", 2: "nd", 3: "rd" })[v % 10] || "th"}`;
}

// S144-U-449: a TFT vital painted only when it is a JSON number holding a
// whole number inside the game's own bounds - HP 0..100 (tft_placement keeps
// local_hp only there), level 1..10 (tft_state_reader / _known_vital), gold
// 0..999 (never negative; a ceiling no real game reaches). Anything else - a
// numeric string, a bool, an object, a fraction, an out-of-range number - is
// "-" (the fact row speaks it "not recorded"), never a false value.
const _TFT_HP = [0, 100];
const _TFT_LEVEL = [1, 10];
const _TFT_GOLD = [0, 999];

function _tftWhole(v, [lo, hi]) {
  if (typeof v !== "number" || !Number.isInteger(v) || v < lo || v > hi) return "-";
  return String(v);
}

// S144-U-450: a placement is a JSON whole number a TFT lobby can hold, 1..8
// (tft/tft_placement.py _placement keeps it only there); a lobby size is one
// in 2..8. Anything else - a numeric string, a bool, an object, a fraction,
// an out-of-range number - is no placement (null), never a guessed ordinal.
const _TFT_PLACE = [1, 8];
const _TFT_LOBBY = [2, 8];
const _TFT_TOP_DEFAULT_LOBBY = 8;

function _tftWholeOrNull(v, [lo, hi]) {
  return (typeof v === "number" && Number.isInteger(v) && v >= lo && v <= hi) ? v : null;
}

// "3rd of 8"; "3rd" alone when the lobby size is not honest or is below the
// placement (the store counts lobby_size as the players it could parse);
// "Placement unknown" with no top-four tint when the placement is not honest.
// The tint keeps the 8-player top-four rule when the lobby size is unknown.
function _tftPlacementView(placement, lobbySize) {
  const place = _tftWholeOrNull(placement, _TFT_PLACE);
  if (place === null) return { text: "Placement unknown", top: false };
  let lobby = _tftWholeOrNull(lobbySize, _TFT_LOBBY);
  if (lobby !== null && lobby < place) lobby = null;
  const half = Math.floor((lobby === null ? _TFT_TOP_DEFAULT_LOBBY : lobby) / 2);
  return {
    text: lobby === null ? _ordinal(place) : `${_ordinal(place)} of ${lobby}`,
    top: place <= half,
  };
}

// S144-U-448: the round the game ended on for this player, named as the TFT
// HUD names it ("6-3"), never the client's raw match-history round counter
// (last_round 35). The counter is 1-based: stage 1 holds four rounds
// (1-1..1-4), every later stage seven - the rule tft/tft_final_board.py
// stage_from_last_round applies, measured on three recorded QA games
// (33 = 6-1, 35 = 6-3, 41 = 7-2). A "S-R" string is kept as given. Anything
// else - a counter that is not a whole number in 1..60 (through 9-7), a
// numeric string, a bool, an object - is "-" (spoken "not recorded").
const _TFT_LAST_ROUND_MAX = 60;
const _TFT_STAGE_ROUND_RE = /^([1-9])-([1-7])$/;

function _tftLastRound(v) {
  if (typeof v === "string") {
    const m = _TFT_STAGE_ROUND_RE.exec(v.trim());
    if (!m || (m[1] === "1" && Number(m[2]) > 4)) return "-";
    return `${m[1]}-${m[2]}`;
  }
  if (typeof v !== "number" || !Number.isInteger(v)
      || v < 1 || v > _TFT_LAST_ROUND_MAX) return "-";
  if (v <= 4) return `1-${v}`;
  return `${2 + Math.floor((v - 5) / 7)}-${((v - 5) % 7) + 1}`;
}

// S144-U-452: a board unit's star level and cost are named only when each is
// a JSON whole number inside the game's bounds - star 1..4 (the bound the
// dashboard board applies, active_match.js _amTftBoard), cost 1..5
// (tft/tft_placement.py _history_unit keeps rarity 0..4; the recorded EOG
// corpus measures price 1..5). Anything else is left out, never painted as
// "true-star" or "12 cost"; with neither the meta reads "-".
const _TFT_STAR = [1, 4];
const _TFT_COST = [1, 5];

function _tftUnitMeta(u) {
  const star = _tftWholeOrNull(u.star, _TFT_STAR);
  const cost = _tftWholeOrNull(u.cost, _TFT_COST);
  return [star === null ? "" : `${star}-star`, cost === null ? "" : `${cost} cost`]
    .filter(Boolean).join(" - ");
}

// A board / item / lobby-unit row is read only when it is a plain object.
function _tftIsRow(r) {
  return !!r && typeof r === "object" && !Array.isArray(r);
}

// A name is painted only when it is non-blank text.
function _tftText(v) {
  return (typeof v === "string" && v.trim()) ? v : "";
}

// S144-U-453: a trait's unit count is a JSON whole number 1..15 - at least
// one unit carries a listed trait (0 is tft/tft_placement.py
// _history_traits' "missing" filler) and no board holds more than 15 units
// (level 10, the bound _TFT_LEVEL applies, plus every extra-slot effect).
// Anything else is no count (null): the chip reads "-", the label leaves it
// out. Chip text and label read the same count and the same name.
const _TFT_TRAIT_UNITS = [1, 15];

function _tftTraitName(t) {
  return _tftText(t.name) || _tftText(t.id) || "?";
}

// S144-U-381: "<name>, <n> unit(s), active|inactive" for a trait whose state
// is known (t.active true / false); the visible name comes first. A unit
// count that is not honest (S144-U-453) is left out rather than read as "-".
function _tftTraitLabel(t) {
  const bits = [_tftTraitName(t)];
  const n = _tftWholeOrNull(t.units, _TFT_TRAIT_UNITS);
  if (n !== null) bits.push(`${n} ${n === 1 ? "unit" : "units"}`);
  bits.push(t.active ? "active" : "inactive");
  return bits.join(", ");
}

// RM-952: an eog-only record carries set_number null and set_core_name
// "TFTSet18" (measured), so read the number out of the client token rather
// than print it. A core name with no set number still shows as given.
// S144-U-454: a set number is a JSON whole number 1..999 (the bound
// tft/tft_set.py parse_set_id applies); anything else falls through to the
// core name. The core name is read only when it is text: a "TFTSet<n>"
// token names Set <n> only for n in 1..999 and is otherwise left out, other
// text shows trimmed, and a core name that is not text is left out ("").
const _TFT_SET = [1, 999];

function _tftSetLabel(m) {
  const n = _tftWholeOrNull(m.set_number, _TFT_SET);
  if (n !== null) return `Set ${n}`;
  const core = typeof m.set_core_name === "string" ? m.set_core_name.trim() : "";
  const hit = /^TFTSet(\d+)/i.exec(core);
  if (!hit) return core;
  const fromCore = _tftWholeOrNull(Number(hit[1]), _TFT_SET);
  return fromCore === null ? "" : `Set ${fromCore}`;
}

// S144-U-454: a game length is a JSON whole number of seconds 1..10800
// (builders_last_match writes int(game_length_s), 0 when missing; no TFT
// game runs three hours). Anything else is "-", never "0:01" from true,
// "Infinity:NaN" or a numeric string passed as a length.
const _TFT_DURATION = [1, 10800];

function _tftDuration(s) {
  return _tftWholeOrNull(s, _TFT_DURATION) === null ? "-" : _fmtDuration(s);
}

// S144-U-455: the store writes ended_at_effective as tft/tft_placement.py
// _TS_FMT "%Y-%m-%d %H:%M:%S" in local time. The meta line says how long ago
// only for a string of exactly that shape (a "T" separator also reads) whose
// fields name a real local time, from 2019 on (TFT shipped in 2019), at most
// 300 s in the future (clock skew reads "just now"). Anything else returns
// "" and the meta line reads "TFT" alone, never "just now" for a future or
// junk stamp, a roll-over day or the dangling "TFT - -".
// S144-U-456: the same rule reads the LoL / ARAM / Arena / brawl meta line
// (_matchAgo), with League's own first year.
const _TFT_FIRST_YEAR = 2019;

function _tftAgo(ts) {
  return _stampAgo(ts, _TFT_FIRST_YEAR);
}

// Shared by _tftAgo and _matchAgo: "" unless ts is a string of exactly the
// "%Y-%m-%d %H:%M:%S" shape (or with a "T") whose fields round-trip as a
// real local time, in firstYear or later, at most _CLOCK_SKEW_S ahead.
const _STAMP = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$/;
const _CLOCK_SKEW_S = 300;

function _stampAgo(ts, firstYear) {
  const hit = typeof ts === "string" ? _STAMP.exec(ts) : null;
  if (!hit) return "";
  const [y, mo, d, h, mi, s] = hit.slice(1).map(Number);
  const when = new Date(y, mo - 1, d, h, mi, s);
  if (when.getFullYear() !== y || when.getMonth() !== mo - 1
      || when.getDate() !== d || when.getHours() !== h
      || when.getMinutes() !== mi || when.getSeconds() !== s) return "";
  if (y < firstYear) return "";
  const delta = (Date.now() - when.getTime()) / 1000;
  if (delta < -_CLOCK_SKEW_S) return "";
  return _agoText(Math.max(0, delta));
}

// Payload: /api/last-match kind "tft" (dashboard/builders_last_match.py
// _build_tft_last_match). Augments and the HP curve are not recorded by the
// client (measured s134), so they say so instead of rendering empty.
// RM-2239: data.mount, when given, is another view's element for the same card
// (renderTftReviewCard below); the live review's own nodes are then untouched.
// Returns the meta line's words.
function _renderTftLastMatch(data) {
  const m = data.match || {};
  const ago = _tftAgo(m.timestamp);
  const metaTxt = ago ? `TFT - ${ago}` : "TFT";
  if (!data.mount) {
    _showTftMount(true);
    const meta = document.getElementById("lm-meta");
    if (meta) meta.textContent = metaTxt;
  }
  const host = data.mount || document.getElementById("lm-tft");
  if (!host) return metaTxt;
  const { text: placeTxt, top } = _tftPlacementView(m.placement, m.lobby_size);
  const setTxt = _tftSetLabel(m);
  const facts = [
    ["Final HP", _tftWhole(m.hp_final, _TFT_HP)],
    ["Level", _tftWhole(m.level, _TFT_LEVEL)],
    ["Gold left", _tftWhole(m.gold_left, _TFT_GOLD)],
    ["Last round", _tftLastRound(m.last_round)],
    ["Duration", _tftDuration(m.duration_s)],
  ];
  // S144-U-382: a <dl> of term / value pairs, so a screen reader hears each
  // fact as one pair instead of a run of loose words. An unknown value ("-")
  // is marked data-empty; its words are added on the DOM below.
  const factsHtml = facts.map(([k, v]) => [k, v, v === "-"]).map(([k, v, empty]) => `
      <div class="lm-tft-fact">
        <dt class="lm-tft-fact-label">${_escHtml(k)}</dt>
        <dd class="lm-tft-fact-value" data-empty="${empty ? "1" : ""}">${_escHtml(v)}</dd>
      </div>`).join("");
  // S144-U-452: the board is read one row at a time; a row that is not a
  // unit is skipped, never the end of the whole review.
  // RM-2240: why level, gold left and last round read "-", when they do.
  // RM-2242: it sits in the head line, so it takes no room of its own.
  const missing = _tftText(m.missing_note);
  const missingHtml = missing ? `<p class="lm-tft-note" data-note="missing">${_escHtml(missing)}</p>` : "";
  // An empty card (_tftEmpty) claims nothing about a game it does not have.
  const none = (words) => (data.empty ? "-" : words);
  const board = (Array.isArray(m.board) ? m.board : []).filter(_tftIsRow);
  const boardHtml = board.length ? board.map((u) => {
    const items = (Array.isArray(u.items) ? u.items : []).filter(_tftIsRow)
      .map((it) => _tftText(it.name) || _tftText(it.name_id)).filter(Boolean).join(", ");
    const bits = _tftUnitMeta(u);
    return `
      <li class="lm-tft-unit">
        <span class="lm-tft-unit-name">${_escHtml(_tftText(u.name) || _tftText(u.character_id) || "?")}</span>
        <span class="lm-tft-unit-meta">${_escHtml(bits || "-")}</span>
        <span class="lm-tft-unit-items">${_escHtml(items || "no items")}</span>
      </li>`;
  }).join("") : `<li class="lm-tft-note">${none("no board recorded")}</li>`;
  // S144-U-453: trait rows, lobby rows and augments are read one at a time;
  // one that is not a row (or not text) is skipped, never the end of the
  // whole review.
  const traits = (Array.isArray(m.traits) ? m.traits : []).filter(_tftIsRow);
  const tiersKnown = traits.some((t) => t.active === true || t.active === false);
  const counted = m.traits_from_board === true && traits.length > 0;
  const traitsHtml = traits.length ? traits.map((t) => {
    const act = t.active === true ? "1" : (t.active === false ? "0" : "");
    const n = _tftWholeOrNull(t.units, _TFT_TRAIT_UNITS);
    return `<li class="lm-tft-trait" data-active="${act}">${_escHtml(_tftTraitName(t))} ${_escHtml(n === null ? "-" : String(n))}</li>`;
  }).join("") : `<li class="lm-tft-note">${none("no traits recorded")}</li>`;
  // The count is only as full as the set's own data; the payload says when not.
  const gap = _tftText(m.traits_note);
  const gapHtml = gap ? `<p class="lm-tft-note" data-note="traits">${_escHtml(gap)}</p>` : "";
  const augs = (Array.isArray(m.augments) ? m.augments : []).map(_tftText).filter(Boolean);
  const augHtml = (m.augments_recorded && augs.length)
    ? `<ul class="lm-tft-traits" aria-labelledby="lm-tft-h-augments">${augs.map((a) => `<li class="lm-tft-trait">${_escHtml(a)}</li>`).join("")}</ul>`
    : `<p class="lm-tft-note">${none("Not recorded by the client for this game.")}</p>`;
  const lobbyRows = (Array.isArray(m.lobby) ? m.lobby : []).filter(_tftIsRow).map((p) => {
    const units = (Array.isArray(p.units) ? p.units : []).filter(_tftIsRow)
      .map((u) => _tftText(u.name)).filter(Boolean).join(", ");
    const isMe = p.is_local === true;
    const who = isMe ? " (you)" : "";
    // S144-U-449: no honest level (1..10, a whole number) leaves the clause out.
    const lvlTxt = _tftWhole(p.level, _TFT_LEVEL);
    const lvl = lvlTxt === "-" ? "" : ` - L${lvlTxt}`;
    // S144-U-450: no honest placement (1..8, a whole number) reads "?".
    const place = _tftWholeOrNull(p.placement, _TFT_PLACE);
    const pl = place === null ? "?" : _ordinal(place);
    return `<li data-local="${isMe ? "1" : "0"}">${_escHtml(`${pl}${who}${lvl} - ${units || "no board"}`)}</li>`;
  }).join("");
  // S144-U-773: each list is named by the h3 of its own section, so moving
  // by list lands on "Final board", "Traits" or "Lobby", not a bare "list".
  // A head names a list only when its section holds one: Augments only when
  // the client recorded augments (its id is set on the DOM below), HP curve
  // never. Ids only; no CSS reads them.
  _setTftCard(host, m, `
    <div class="lm-tft-hero"${data.empty ? "" : ` data-top="${top ? "1" : "0"}"`}>
      <span class="lm-tft-place">${_escHtml(data.empty ? "No game yet" : placeTxt)}</span>
      <span class="lm-tft-sub">${_escHtml(["TFT", setTxt].filter(Boolean).join(" - "))}</span>
      ${missingHtml}
    </div>
    <dl class="lm-tft-facts" aria-label="Match facts">${factsHtml}</dl>
    <section class="lm-tft-section">
      <h3 id="lm-tft-h-board">Final board</h3>
      <ul class="lm-tft-board" aria-labelledby="lm-tft-h-board">${boardHtml}</ul>
    </section>
    <section class="lm-tft-section">
      <h3 id="lm-tft-h-traits">${tiersKnown || data.empty ? "Traits" : "Traits (unit counts)"}</h3>
      <ul class="lm-tft-traits" data-list="traits" aria-labelledby="lm-tft-h-traits">${traitsHtml}</ul>
      ${gapHtml}
    </section>
    <section class="lm-tft-section">
      <h3>Augments</h3>
      ${augHtml}
    </section>
    <section class="lm-tft-section">
      <h3>HP curve</h3>
      <p class="lm-tft-note" data-note="hp">${none("Not recorded yet - per-round history is not captured.")}</p>
    </section>
    <section class="lm-tft-section">
      <h3 id="lm-tft-h-lobby">Lobby</h3>
      <ul class="lm-tft-lobby" aria-labelledby="lm-tft-h-lobby">${lobbyRows || `<li class="lm-tft-note">${none("no lobby recorded")}</li>`}</ul>
    </section>`);
  const augList = host.querySelector('ul[aria-labelledby="lm-tft-h-augments"]');
  const augH3 = augList ? augList.closest(".lm-tft-section").querySelector("h3") : null;
  if (augH3) augH3.id = "lm-tft-h-augments";
  // S144-U-382: an unknown fact keeps its visible "-" but hides it from a
  // screen reader, which hears a visually hidden "not recorded" instead.
  host.querySelectorAll('.lm-tft-facts .lm-tft-fact-value[data-empty="1"]').forEach((dd) => {
    const dash = document.createElement("span");
    dash.setAttribute("aria-hidden", "true");
    dash.textContent = "-";
    const words = document.createElement("span");
    words.className = "lm-tft-sr";
    words.textContent = data.empty ? "no game yet" : "not recorded";
    dd.replaceChildren(dash, words);
  });
  // S144-U-381: a trait's active / inactive state is drawn only as style
  // (accent border vs faint text), so a chip whose state is known names it
  // in words, for a screen reader (aria-label) and on hover (title). Set on
  // the DOM, so no attribute text passes through the markup template.
  const chips = host.querySelectorAll('[data-list="traits"] > .lm-tft-trait');
  chips.forEach((li, i) => {
    const t = traits[i];
    if (!t || (t.active !== true && t.active !== false)) return;
    const label = _tftTraitLabel(t);
    li.setAttribute("aria-label", label);
    li.title = label;
  });
  const traitsHead = host.querySelector("#lm-tft-h-traits");
  if (traitsHead && counted) traitsHead.textContent = gap
    ? "Traits (partial count from the final board)" : "Traits (counted from the final board)";
  if (data.mount) _ownTftIds(host);
  if (!data.empty) mountTftPostmatch(host, m, data.detail);
  return metaTxt;
}

// Both cards can be in the document at once, so a mounted copy's heads and the
// lists they name carry its own ids.
function _ownTftIds(host) {
  const own = (id) => id.replace(/^lm-tft-h-/, `${host.id}-h-`);
  host.querySelectorAll('[id^="lm-tft-h-"]').forEach((el) => { el.id = own(el.id); });
  host.querySelectorAll('[aria-labelledby^="lm-tft-h-"]').forEach((el) => {
    el.setAttribute("aria-labelledby", own(el.getAttribute("aria-labelledby")));
  });
}

/** RM-2239: the TFT review card of any stored game, painted into `host` (an
 * element with an id). `match` = the `review` of GET /api/tft/match/<id>,
 * `detail` = that whole reply, for the round-by-round blocks.
 * Returns the words for that view's meta line. */
export function renderTftReviewCard(host, match, detail) {
  return _renderTftLastMatch({ match, mount: host, detail });
}

function _setEmptyState(errMsg) {
  _showTftMount(false);
  const heroBox = document.querySelector(".lm-hero");
  if (heroBox) heroBox.dataset.grade = "";
  const meta = document.getElementById("lm-meta");
  if (meta) {
    meta.textContent = errMsg
      ? `no match data - ${errMsg}`
      : "no matches captured yet";
  }
  const champEl = document.getElementById("lm-champion-name");
  if (champEl) { champEl.textContent = "-"; _setChampLink(champEl, ""); }
  ["lm-mode-tag","lm-kda-text","lm-kda-ratio","lm-grade-badge",
   "lm-cs","lm-cs-per-min","lm-kp","lm-gold-share",
   "lm-vision","lm-tank-dmg","lm-damage","lm-healing",
   "lm-rank-kda","lm-rank-vision","lm-rank-cs","lm-rank-tank",
   "lm-rank-kp","lm-rank-damage","lm-rank-cspm","lm-rank-heal"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.textContent = "-";
  });
  const result = document.getElementById("lm-result-badge");
  if (result) { result.hidden = true; result.dataset.result = ""; }
  // s220 PGR S3: clear the hero match-score block + the MVP/SVP cards.
  const heroScore = document.getElementById("lm-hero-score");
  if (heroScore) { heroScore.hidden = true; heroScore.dataset.tier = ""; }
  const heroScoreVal  = document.getElementById("lm-hero-score-value");
  const heroScoreTier = document.getElementById("lm-hero-score-tier");
  if (heroScoreVal)  heroScoreVal.textContent  = "-";
  if (heroScoreTier) heroScoreTier.textContent = "-";
  // Item 131 Slice A: clear the per-role grade chip.
  const heroRole = document.getElementById("lm-hero-role-grade");
  if (heroRole) { heroRole.hidden = true; heroRole.dataset.tier = ""; }
  ["lm-hero-role-grade-role", "lm-hero-role-grade-value",
   "lm-hero-role-grade-tier"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.textContent = "-";
  });
  // Task 7 (spec 7.2): clear the player-snapshot card alongside the
  // legacy chips it folds in - no stale card on the no-data path.
  _gradeFor = null;
  _gradeData = null;
  const snapshotCard = document.getElementById("pgr-snapshot-card");
  if (snapshotCard) renderPlayerSnapshot(snapshotCard, _emptyPgrSnapshotModel());
  // S144-U-1100: no game, so the parts that only speak of one leave the page.
  _setTakeaway(null);
  renderPgrBuildWpa(null);
  renderPgrLoadout(null);
  clearPhases();
  clearWinprob();
  ["lm-tc-ally-mvp", "lm-tc-enemy-mvp"].forEach((id) => {
    const c = document.getElementById(id);
    if (c) { c.hidden = true; c.dataset.kind = ""; c.innerHTML = ""; }
  });
  const tcTable = document.getElementById("lm-tc-table");
  if (tcTable) { tcTable.hidden = true; tcTable.dataset.aug = ""; }
  const chartWrap = document.getElementById("lm-chart-wrap");
  if (chartWrap) chartWrap.hidden = true;
  const tlWrap = document.getElementById("lm-tl-wrap");
  if (tlWrap) tlWrap.hidden = true;
  ["lm-tc-pending","lm-chart-pending"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.hidden = false;
  });
  ["lm-qr-right","lm-qr-wrong","lm-qr-chronic"].forEach((id) => {
    const ul = document.getElementById(id);
    if (ul) ul.innerHTML = '<li class="lm-qr-empty">no signal yet</li>';
  });
}

/* -- helpers --------------------------------------------------------- */

function _fmtDuration(s) {
  const t = Number(s) || 0;
  if (t <= 0) return "-";
  const mm = Math.floor(t / 60);
  const ss = Math.floor(t % 60);
  return `${mm}:${ss.toString().padStart(2, "0")}`;
}

function _fmtGold(g) {
  const n = Number(g) || 0;
  if (n >= 1000) return `${(n / 1000).toFixed(1)}k`;
  return String(n);
}

// S144-U-456: match_history.db rows are stamped by core/match_db.py
// datetime.now().strftime("%Y-%m-%d %H:%M:%S") in local time, and so do the
// last_match_*.json ui_mock fixtures (S144-U-491 / -496 / -499 / -502); a
// "T" separator still reads. The meta line says how long ago only for an
// honest stamp from 2009 on (League shipped in 2009), at most 300 s ahead;
// anything else returns "" and the meta line leaves the time out, never
// "just now" for a future or junk stamp, a roll-over day or a dangling "-".
const _MATCH_FIRST_YEAR = 2009;

function _matchAgo(ts) {
  return _stampAgo(ts, _MATCH_FIRST_YEAR);
}

// The shared "ago" thresholds; _matchAgo and the TFT _tftAgo both read them.
function _agoText(delta) {
  if (delta < 60) return "just now";
  if (delta < 3600) return `${Math.floor(delta / 60)}m ago`;
  if (delta < 86400) return `${Math.floor(delta / 3600)}h ago`;
  const days = Math.floor(delta / 86400);
  return `${days}d ago`;
}

// S144-U-621: the champion display name ("Wukong", "Kai'Sa") to its DDragon
// file id ("MonkeyKing", "Kaisa") through the items_index resolver. The old
// probe of window._resolveChampId always missed (nothing sets that global),
// so every name fell to the letter strip below, which is kept only for a
// name the index does not hold yet.
function _resolveChampKey(name) {
  const cid = _resolveChampId(name);
  if (cid) return cid;
  if (!name) return "";
  return String(name).replace(/[^A-Za-z]/g, "");
}

function _scorerUnit(scorer) {
  // Mirror of scorer_units.js scorerUnit - kept local to avoid an
  // import cycle on the rare chance that file moves.
  switch ((scorer || "").toLowerCase()) {
    case "ehp":     return "ehp";
    case "hybrid":  return "%";
    case "ability": return "adps";
    case "burst":   return "burst";
    case "hps":     return "hps";
    case "dps":
    default:        return "dps";
  }
}

function _escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Item C (s220): re-render once the DDragon item-description cache
// lands so Comp-tab item icons pick up their data-tt-html rich
// tooltip (itemTooltipHtml returns "" until the fetch resolves).
// Module scope mirrors champ_select.js's rc:lol-descriptions-ready
// handler - fires at most twice (items + runes), idempotent renders.
document.addEventListener("rc:lol-descriptions-ready", () => {
  if (_lastData) renderLastMatch(_lastData);
});
// S144-U-539: the same re-render once the items index lands, so a roster
// drawn before ITEMS.byId was ready picks up its item names.
document.addEventListener("rc:items-ready", () => {
  if (_lastData) renderLastMatch(_lastData);
});
// S144-U-621: and once the champion index or the rename map lands, so the
// roster and MVP portraits (CHAMPS.byId) and the hero portrait
// (_resolveChampKey) of a review drawn first pick up their champion.
document.addEventListener("rc:champs-ready", () => {
  if (_lastData) renderLastMatch(_lastData);
});
document.addEventListener("rc:champ-aliases-ready", () => {
  if (_lastData) renderLastMatch(_lastData);
});

// RM-967: the icon tag builders, exposed for web/js/panels/pgr_cdn_fallback.test.mjs
// (same shape as dev.js __test). Not a runtime API.
// S144-U-729: the snapshot adapter, for pgr_snapshot_ungraded_axis.test.mjs.
export const __test = {
  _itemImgTag, _summonerImgTag, _pgrSaturation, _buildPgrSnapshotModel,
};
