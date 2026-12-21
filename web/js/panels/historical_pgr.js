/* HIST2: detached historical Post Game Review panel.
 *
 * A clicked match row on the Session / History page routes to the
 * #view-historical-pgr view with the row's timestamp. This panel renders
 * that specific match's PGR "as if it had just ended", from
 *   GET /api/last-match?match_ts=<YYYY-MM-DD HH:MM:SS>
 * (parameterized in dashboard/builders_last_match._build_last_match).
 *
 * CRITICAL - no clobber: this module owns an ENTIRELY SEPARATE DOM
 * subtree (every id is hpgr- prefixed) and its own module-level state.
 * It NEVER reads or writes any lm- element or the live PGR panel's
 * _lastData singleton, so opening a historical match cannot mutate or
 * clobber the live #view-last-match PGR (the operator's real most-recent
 * game). The live PGR keeps showing the latest match; this frame is a
 * read-only archive view with a BACK action.
 *
 * It reuses the lm-* CSS classes (visual identity) + the shared CHAMPS /
 * ITEMS / itemTooltipHtml libs, and a focused subset of the live PGR
 * render shape (hero identity + stats grid + ally/enemy rosters). The
 * heavy fail-soft sub-panels (career-WPA / win-prob / lane-compare) are
 * deliberately omitted - they key on the live-latest match, not an
 * arbitrary historical match_ts, and are out of scope for the archive
 * view.
 */
import { CHAMPS, ITEMS, DDRAGON_FALLBACK_VERSION, _resolveChampId } from '../lib/items_index.js';
import { itemTooltipHtml, preloadLolDescriptions } from '../lib/lol_descriptions.js';
import { requestView } from '../lib/state.js';
// S144-U-825: the benchmark cohort in words on the KP% / Damage tooltips.
import { setCellCohortTooltip } from '../lib/bench_cohort.js';
// S144-U-895: a folded game (URF, ARAM Mayhem) named by its own name.
import { foldedModeWord } from '../lib/mode_words.js';
import { rosterScoreTip } from '../lib/roster_score_tip.js';
import { matchFamily } from '../lib/match_family.js';
// RM-2239: a stored TFT game opens here too, in the live review's TFT card.
import { fetchTftMatch, paintTftReview, showTftHistory, tftIdFromKey } from './tft_history.js';

// Numeric summoner-spell id -> DDragon filename (SR + ARAM common set and
// the Arena pair; S144-U-533 pins every entry to DDragon summoner.json).
// Mirrors the last_match.js map; kept local to avoid an export churn.
const SUMMONER_SPELL_BY_ID = {
  1: "SummonerBoost", 3: "SummonerExhaust", 4: "SummonerFlash",
  6: "SummonerHaste", 7: "SummonerHeal", 11: "SummonerSmite",
  12: "SummonerTeleport", 13: "SummonerMana", 14: "SummonerDot",
  21: "SummonerBarrier", 30: "SummonerPoroRecall", 31: "SummonerPoroThrow",
  32: "SummonerSnowball", 39: "SummonerSnowURFSnowball_Mark",
  54: "Summoner_UltBookPlaceholder", 55: "Summoner_UltBookSmitePlaceholder",
  2201: "SummonerCherryHold", 2202: "SummonerCherryFlash",
};

function _ddragonVersion() {
  return (ITEMS && ITEMS.version) || DDRAGON_FALLBACK_VERSION;
}

function _onErrCdnFallback(ver, kind, id) {
  // id is the BARE item id / spell key: this appends ".png" itself (RM-967).
  const cdnUrl = `https://ddragon.leagueoflegends.com/cdn/${ver}/img/${kind}/${id}.png`;
  return (
    `if(this.dataset.cdn){this.style.visibility='hidden';}` +
    `else{this.dataset.cdn='1';this.src='${cdnUrl}';}`
  );
}

// S144-U-539: an icon names its item from the items index (ITEMS.byId) on
// alt and title, escaped (mirrors last_match.js); an unknown id stays unnamed.
function _itemName(iid) {
  const n = ITEMS && ITEMS.byId ? ITEMS.byId[String(iid)] : "";
  return typeof n === "string" ? n.trim() : "";
}

function _itemImgTag(iid, cls = "") {
  if (!iid) return "";
  const ver = _ddragonVersion();
  const localUrl = `/data/ddragon/${ver}/img/item/${iid}.png`;
  const onErr = _onErrCdnFallback(ver, "item", iid);
  const name = _itemName(iid);
  const safeName = name ? _escHtml(name) : "";
  const titleAttr = safeName ? ` title="${safeName}"` : "";
  const lolHtml = itemTooltipHtml(iid);
  const ttAttr = lolHtml ? ` data-tt-html="${lolHtml.replace(/"/g, "&quot;")}"` : "";
  return `<img class="${cls}" src="${localUrl}" alt="${safeName}"${titleAttr}${ttAttr} loading="lazy" onerror="${onErr}">`;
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
// The match_ts currently shown in the detached frame. Separate from the
// live PGR; exposed via window so main.js's view-activate hook + a stale-
// guard can read it without importing this module's internals.
let _currentTs = null;
// The answer painted for _currentTs, or null while nothing of that match is on
// screen (loading, failed, not found). The index events below repaint it.
let _lastData = null;
// The one request in flight: {ts, ctl, timer}. A superseded one is aborted and
// whatever it still says is dropped (S144-T-3113).
let _ask = null;
// S144-T-3118: a request with no answer by then is given up.
const _ASK_TIMEOUT_MS = 30 * 1000;
// S144-T-3116: the one line for an answer the review cannot read. The server's
// own words go to the console, never the page.
const _UNREAD = "the match could not be read";

/** One-time DOM wiring - the BACK button + DDragon tooltip warm. Idempotent. */
export function wireHistoricalPgrOnce() {
  if (_wired) return;
  _wired = true;
  preloadLolDescriptions();
  // Expose the current-ts getter so main.js's applyView fallback can
  // re-render the same match on a bare re-activate (the stash key having
  // already been consumed). Panels may write window; main.js does not
  // export its closures, so this is the handoff surface.
  try { window._hpgrCurrentTs = historicalPgrCurrentTs; } catch (_) {}
  const back = document.getElementById("hpgr-back");
  if (back) {
    back.addEventListener("click", () => {
      // Return to History. We do NOT touch the live PGR state here - it
      // was never mutated, so the operator's most-recent game is intact.
      // S144-U-622: a manual pick, so the next launch opens History.
      // RM-2239: a TFT review goes back to the TFT tab it is listed on.
      if (tftIdFromKey(_currentTs)) showTftHistory(true);
      requestView("history");
    });
  }
}

/** The timestamp of the match currently mounted in the detached frame. */
export function historicalPgrCurrentTs() {
  return _currentTs;
}

/**
 * Fetch the historical match by timestamp + render into the detached
 * frame. `matchTs` is "YYYY-MM-DD HH:MM:SS". Safe to call repeatedly: a
 * match already being fetched is not asked for twice, and re-opening the
 * match on screen keeps its review until the new answer lands.
 */
export function renderHistoricalPgr(matchTs) {
  const ts = String(matchTs || "").trim();
  if (ts && _ask && _ask.ts === ts) return;
  _dropAsk();
  // S144-T-3114: another match never opens under the previous review.
  if (ts !== _currentTs) _lastData = null;
  _currentTs = ts || null;
  if (!ts) { _setEmptyState("no match selected"); return; }
  if (!_lastData) _setLoading();
  let _b = 20;
  try { _b = parseInt(localStorage.getItem("rc-pgr-baseline") || "20", 10); } catch (_) {}
  if (isNaN(_b)) _b = 20;
  _b = Math.max(5, Math.min(50, _b));
  const qs = `?baseline=${_b}&match_ts=${encodeURIComponent(ts)}`;
  const ask = { ts, ctl: new AbortController(), timer: null };
  _ask = ask;
  ask.timer = setTimeout(() => {
    if (_ask !== ask) return;
    _dropAsk();
    _askFailed("fetch failed", "no answer in time");
  }, _ASK_TIMEOUT_MS);
  // In mock mode the harness intercepts /api/last-match* and returns the
  // fixture; the match_ts param rides along so the same plumbing is
  // exercised. No separate mock-url branch needed - page.route handles it.
  // RM-2239: a "tft:<id>" key names a stored TFT game instead of a timestamp.
  const tftId = tftIdFromKey(ts);
  (tftId ? fetchTftMatch(tftId, ask.ctl.signal) : fetch(`/api/last-match${qs}`, {
    headers: { "Accept": "application/json" }, signal: ask.ctl.signal,
  }))
    .then((r) => r.json().then((data) => ({ ok: r.ok, data })))
    .then(({ ok, data }) => {
      if (_ask !== ask) return;
      _settleAsk();
      _take(ok, data);
    })
    .catch((err) => {
      if (_ask !== ask) return;
      _settleAsk();
      _askFailed("fetch failed", err);
    });
}

// The request in flight has answered: stop its clock.
function _settleAsk() {
  if (_ask) clearTimeout(_ask.timer);
  _ask = null;
}

// Give up the request in flight, if any.
function _dropAsk() {
  const ask = _ask;
  _settleAsk();
  if (ask) ask.ctl.abort();
}

// S144-T-3116: a failed ask paints its line only when no review of this match
// is on screen; a failed re-ask keeps the review.
function _askFailed(line, why) {
  try { console.warn("[historical-pgr] fetch failed:", why); } catch (_) {}
  if (!_lastData) _setEmptyState(line);
}

function _isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function _take(ok, data) {
  if (ok && _isObj(data) && data.found && _isObj(data.match)) {
    _lastData = data;
    try {
      _render(data);
    } catch (err) {
      // Never leave half a review up, nor keep an answer that cannot paint.
      _lastData = null;
      _askFailed(_UNREAD, err);
    }
  } else if (_isObj(data) && data.found === false
             && (ok ? !data.error : data.error === "not_found" && data.store !== "error")) {
    _lastData = null;
    _setEmptyState("");
  } else {
    _askFailed(_UNREAD, (_isObj(data) && data.error) || "not a match answer");
  }
}

// RM-2239: the view shows one of two bodies, the League review or the TFT card.
function _showTft(line) {
  const on = !!tftIdFromKey(_currentTs);
  const body = document.getElementById("hpgr-body");
  const tft = document.getElementById("hpgr-tft");
  if (body) body.hidden = on;
  if (!tft) return null;
  tft.hidden = !on;
  tft.textContent = "";
  if (on && line) {
    const p = document.createElement("p");
    p.className = "lm-tft-note";
    p.textContent = line;
    tft.appendChild(p);
  }
  return on ? tft : null;
}

function _renderTft(host, data) {
  const words = paintTftReview(host, data);
  const meta = document.getElementById("hpgr-meta");
  if (meta) meta.textContent = `${words} - archived match`;
}

function _render(data) {
  const tft = _showTft("");
  if (tft) { _renderTft(tft, data); return; }
  const m = data.match;
  const enriched = _isObj(m.enriched) ? m.enriched : null;
  _setHero(m, enriched);
  _setStatsGrid(m, enriched);
  _setHeroScore(enriched);
  _setTeamComp(enriched, _reviewFamily(m, enriched));
  _setMeta(m, enriched);
}

// S144-T-3117: the roster entries that are entries; [] when there are none.
function _rosterOf(enriched) {
  const r = enriched && enriched.roster;
  return Array.isArray(r) ? r.filter(_isObj) : [];
}

// S144-T-3117: a count off the payload as a whole number, else 0, so a
// missing or junk field never reaches the row markup as its own text.
function _int(v) {
  const n = Number(v);
  return Number.isFinite(n) ? Math.trunc(n) : 0;
}

// S144-U-457: the same reader as last_match.js _modeText. The stored mode is
// TEXT; only a string with something in it after trimming is a mode, painted
// trimmed. Anything else is "", so the meta line leaves the mode out instead
// of a dangling "-", "5", "true" or "[object Object]", and the hero tag
// paints the no-data "-".
function _modeText(v) {
  return _textOf(v);
}

// S144-U-913: the same family read as last_match.js _reviewFamily (see
// there): matchFamily over the enriched queue id and game mode, the store
// row's mode word standing in only for a blank enriched game mode. So an
// Arena game with no enriched queue id or game mode reads Arena on the
// result pill and in the Team Comp grouping here too.
function _reviewFamily(m, enriched) {
  const gameMode = _modeText(enriched && enriched.game_mode) || _modeText(m && m.mode);
  return matchFamily(enriched && enriched.queue_id, gameMode);
}

// S144-U-895: the same mode word as last_match.js _modeWord - the game's
// own name where RC folded it ("URF", never "BRAWL"), else the stored mode.
function _modeWord(m, enriched) {
  const stored = _modeText(m && m.mode);
  if (!stored) return "";
  return foldedModeWord(stored, enriched && enriched.game_mode) || stored;
}

// S144-U-460: the same reader as last_match.js _textOf, for the hero's
// stored champion name, KDA string and grade: a string with something in it
// after trimming, painted trimmed, else "". So 5, true, a list or an object
// never paints as a name, a KDA or a grade, and a grade that is not text
// reads the no-data "-" instead of throwing out of _setHero (which blanked
// the review to "fetch failed").
function _textOf(v) {
  return typeof v === "string" ? v.trim() : "";
}

function _setMeta(m, enriched) {
  const meta = document.getElementById("hpgr-meta");
  if (!meta) return;
  const parts = [_modeWord(m, enriched), _matchAgo(m.timestamp), "archived match"];
  meta.textContent = parts.filter(Boolean).join(" - ");
}

function _setHero(m, enriched) {
  const portrait = document.getElementById("hpgr-portrait");
  const champEl = document.getElementById("hpgr-champion-name");
  const modeTag = document.getElementById("hpgr-mode-tag");
  const kdaText = document.getElementById("hpgr-kda-text");
  const kdaRatio = document.getElementById("hpgr-kda-ratio");
  const grade = document.getElementById("hpgr-grade-badge");
  const result = document.getElementById("hpgr-result-badge");
  const heroBox = document.getElementById("hpgr-hero");

  const champion = _textOf(m.champion) || "?";
  const champKey = _resolveChampKey(champion);
  if (portrait) {
    portrait.src = champKey ? `/icons/champions/${champKey}.png` : "";
    portrait.alt = champion;
  }
  if (champEl) champEl.textContent = champion;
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
  if (heroBox) heroBox.dataset.grade = (g && g !== "-") ? g : "";
  if (result) {
    // S144-U-911: the shared family read (a CHERRY game with no queue id is
    // Arena here too), as in last_match.js. S144-U-913: _reviewFamily, so
    // the store word ARENA counts for a blank enrichment.
    const isArenaSubteamMode = !!enriched
      && _reviewFamily(m, enriched) === "arena";
    if (enriched && enriched.win != null && !isArenaSubteamMode) {
      const won = !!enriched.win;
      let label = won ? "VICTORY" : "DEFEAT";
      if (enriched.ended_in_early_surrender) label += " (REMAKE)";
      else if (enriched.ended_in_surrender) label += " (FF)";
      result.textContent = label;
      result.dataset.result = won ? "win" : "loss";
      result.hidden = false;
    } else if (enriched && isArenaSubteamMode) {
      result.textContent = "ARENA";
      result.dataset.result = "neutral";
      result.hidden = false;
    } else {
      result.hidden = true;
      result.dataset.result = "";
    }
  }
}

// OQ12 slice B (hpgr-local duplicate of last_match.js's helper):
// normalized carry-metric benchmark sub-line. metricObj is one of
// carry_normalized.{kp_pct,dmg_share_pct}: {value,p25,p50,p75,n,band}.
// Old payloads LACK carry_normalized - any null value/p50 keeps the
// sub-line hidden. Idempotent (re-render safe).
// S144-U-824: `share` marks the Damage cell, whose value line is raw damage
// dealt while the band rates the share of team damage, so the line names
// the share and its unit ("HIGH - 28% share, p50 23%"; a share that is not
// a finite number reads "HIGH - share p50 23%"), as last_match.js does.
function _setBenchSub(elId, metricObj, share = false) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.classList.remove("lm-bench-high", "lm-bench-low");
  if (metricObj && metricObj.value != null && metricObj.p50 != null) {
    const band = (metricObj.band === "high" || metricObj.band === "low")
                  ? metricObj.band : "avg";
    const tag = band.toUpperCase();
    const p50 = Math.round(metricObj.p50);
    const v = metricObj.value;
    if (!share) {
      el.textContent = `${tag} - p50 ${p50}`;
    } else {
      // Two unbreakable groups (.lm-bench-part): a narrow column breaks
      // the line once, before "p50", never mid-phrase.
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
    if (band === "high") el.classList.add("lm-bench-high");
    else if (band === "low") el.classList.add("lm-bench-low");
    el.hidden = false;
  } else {
    el.hidden = true;
    el.textContent = "";
  }
}

function _setStatsGrid(m, enriched) {
  const cs       = document.getElementById("hpgr-cs");
  const cspm     = document.getElementById("hpgr-cs-per-min");
  const kp       = document.getElementById("hpgr-kp");
  const vision   = document.getElementById("hpgr-vision");
  const tankDmg  = document.getElementById("hpgr-tank-dmg");
  const damage   = document.getElementById("hpgr-damage");
  const healing  = document.getElementById("hpgr-healing");

  if (cs)   cs.textContent   = (m.cs != null && m.cs > 0) ? String(m.cs) : "-";
  if (cspm) cspm.textContent = (typeof m.cs_per_min === "number") ? m.cs_per_min.toFixed(1) : "-";
  if (kp)   kp.textContent   = (typeof m.kp_pct === "number") ? `${Math.round(m.kp_pct)}%` : "-";

  const e   = enriched || {};
  const dmg = e.damage  || {};
  const sup = e.support || {};
  const vs  = e.vision  || {};

  if (vision)  vision.textContent  = (vs.score != null) ? String(vs.score) : "-";
  if (tankDmg) tankDmg.textContent = (dmg.taken) ? _fmtThousands(dmg.taken) : "-";
  if (damage)  damage.textContent  = (dmg.dealt_to_champs) ? _fmtThousands(dmg.dealt_to_champs) : "-";
  if (healing) {
    const hs = sup.heal_plus_shield || 0;
    healing.textContent = hs > 0 ? _fmtThousands(hs) : "-";
  }

  _setBench(m.carry_normalized);
}

// OQ12 slice B: benchmark sub-lines under KP% / Damage (the hpgr grid
// has no Gold% cell - the gold bench stays FUTURE). null clears them.
function _setBench(cn) {
  _setBenchSub("hpgr-kp-bench",  cn ? cn.kp_pct        : null);
  _setBenchSub("hpgr-dmg-bench", cn ? cn.dmg_share_pct : null, true);
  // S144-U-825: each benchmarked cell's tooltip names the cohort in words,
  // with its own metric's sample count (the live PGR does the same).
  for (const [id, metric] of [["hpgr-kp-bench", "kp_pct"],
                              ["hpgr-dmg-bench", "dmg_share_pct"]]) {
    const el = document.getElementById(id);
    const mo = (cn && cn[metric]) || null;
    setCellCohortTooltip(el && el.closest(".lm-hero-stat"),
                         cn ? cn.bench_key : null, mo ? mo.n : null);
  }
}

function _scoreTier(score) {
  const n = Number(score) || 0;
  if (n >= 80) return { label: "Excellent", key: "excellent" };
  if (n >= 65) return { label: "Good",      key: "good" };
  if (n >= 50) return { label: "OK",        key: "ok" };
  return            { label: "Bad",       key: "bad" };
}

function _setHeroScore(enriched) {
  const wrap    = document.getElementById("hpgr-hero-score");
  const valueEl = document.getElementById("hpgr-hero-score-value");
  const tierEl  = document.getElementById("hpgr-hero-score-tier");
  if (!wrap || !valueEl || !tierEl) return;
  const roster = _rosterOf(enriched);
  const me = roster.find((r) => r.is_me);
  if (!me) {
    wrap.hidden = true; wrap.dataset.tier = "";
    valueEl.textContent = "-"; tierEl.textContent = "-";
    return;
  }
  const scores = _rosterScores(roster);
  const sc = scores[me.participant_id] || 0;
  const tier = _scoreTier(sc);
  valueEl.textContent = String(Math.round(sc));
  tierEl.textContent  = tier.label;
  wrap.dataset.tier   = tier.key;
  wrap.hidden = false;
}

// S144-U-518: the same Arena grouping as last_match.js _tcArenaSides (see
// there for the measurement): the real team is subteam_id, team_id only a
// 100 / 200 half of the lobby; team_id stands in when no subteam is sent.
// Returns null outside Arena.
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
    return p > 0 ? p <= nTeams / 2 : null;
  };
  const order = (list) => {
    const first = new Map();
    list.forEach((r, i) => { if (!first.has(sideOf(r))) first.set(sideOf(r), i); });
    const key = (r) => place[sideOf(r)] || 99;
    return list.map((r, i) => ({ r, i }))
      .sort((a, b) => key(a.r) - key(b.r)
        || first.get(sideOf(a.r)) - first.get(sideOf(b.r)) || a.i - b.i)
      .map((x) => x.r);
  };
  // S144-U-532: each team's rows open on a label row (see last_match.js).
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
  const table = document.getElementById("hpgr-tc-table");
  const allyList = document.getElementById("hpgr-tc-ally-list");
  const enemyList = document.getElementById("hpgr-tc-enemy-list");
  const allyResult = document.getElementById("hpgr-tc-ally-result");
  const enemyResult = document.getElementById("hpgr-tc-enemy-result");
  const pending = document.getElementById("hpgr-tc-pending");
  if (!table || !allyList || !enemyList) return;
  const roster = _rosterOf(enriched);
  if (!roster.length) {
    table.hidden = true;
    _setPending(pending, "");
    return;
  }
  table.hidden = false;
  if (pending) pending.hidden = true;

  const myTeamId = enriched.team_id;
  const arena = _tcArenaSides(enriched, roster, family);
  const sideOf = arena ? arena.sideOf : (r) => r.team_id;
  const mySide = arena ? arena.mySide : myTeamId;
  const ally  = roster.filter((r) => sideOf(r) === mySide);
  const enemyAll = roster.filter((r) => sideOf(r) !== mySide);
  const enemy = arena ? arena.order(enemyAll) : enemyAll;

  const teamWin = {};
  (Array.isArray(enriched.teams) ? enriched.teams : []).filter(_isObj)
    .forEach((t) => { teamWin[t.team_id] = !!t.win; });
  // S144-T-3117: a side with no team row reads the result all its players
  // share; null when nobody says or they differ (a recovered game carries no
  // team ids, so both teams sit on one side), and then nobody is MVP or SVP.
  const winOf = (tid, list) => {
    if (teamWin[tid] != null) return teamWin[tid];
    const said = new Set(list.map((x) => x.win).filter((w) => typeof w === "boolean"));
    return said.size === 1 ? said.has(true) : null;
  };

  const scores = _rosterScores(roster);
  // In Arena a side's MVP / SVP follows its best player's team placement.
  const rankSide = (list, won) => {
    const sorted = [...list].sort((a, b) =>
      (scores[b.participant_id] || 0) - (scores[a.participant_id] || 0));
    const topWon = arena && sorted.length ? arena.won(sorted[0]) : won;
    const meta = {};
    sorted.forEach((r, i) => {
      const sc = scores[r.participant_id] || 0;
      meta[r.participant_id] = (i === 0 && topWon != null)
        ? { badge: topWon ? "MVP" : "SVP", rank: 1, score: sc }
        : { badge: "", rank: i + 1, score: sc };
    });
    return meta;
  };
  const myWin = winOf(myTeamId, ally);
  const enemyWin = enemy.length ? winOf(enemy[0].team_id, enemy) : null;
  const allyMeta  = rankSide(ally,  myWin);
  const enemyMeta = rankSide(enemy, enemyWin);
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
  const tcRow = (r) => _renderTcRow(r, metaFor(r), tipFor(r));
  allyList.innerHTML  = ally.map(tcRow).join("")  || `<li class="lm-tc-empty">-</li>`;
  enemyList.innerHTML = (arena ? arena.withLabels(enemy, tcRow) : enemy.map(tcRow).join(""))
    || `<li class="lm-tc-empty">-</li>`;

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
  if (myWin != null && allyResult) {
    allyResult.textContent = myWin ? "VICTORY" : "DEFEAT";
    allyResult.dataset.result = myWin ? "win" : "loss";
  } else if (allyResult) {
    allyResult.textContent = "-"; allyResult.dataset.result = "";
  }
  if (enemyWin != null && enemyResult) {
    enemyResult.textContent = enemyWin ? "VICTORY" : "DEFEAT";
    enemyResult.dataset.result = enemyWin ? "win" : "loss";
  } else if (enemyResult) {
    enemyResult.textContent = "-"; enemyResult.dataset.result = "";
  }
}

function _renderTcRow(r, sm, tip) {
  const slug = (CHAMPS && CHAMPS.byId && CHAMPS.byId[String(r.champion_id)]) || "";
  const portrait = slug ? `/icons/champions/${slug}.png` : "";
  const name = _escHtml(_textOf(r.game_name) || "-");
  const tagLine = _textOf(r.tag_line);
  const tag = tagLine ? `<span class="lm-tc-tag">#${_escHtml(tagLine)}</span>` : "";
  const meRow = r.is_me ? " lm-tc-row-me" : "";
  const kda = `${_int(r.kills)}/${_int(r.deaths)}/${_int(r.assists)}`;
  const itemsHtml = (Array.isArray(r.items) ? r.items : []).map(_int).map((iid, idx) => {
    const cls = idx === 6 ? "lm-tc-item lm-tc-item-trinket" : "lm-tc-item";
    if (!iid) return `<div class="${cls} lm-tc-item-empty"></div>`;
    return _itemImgTag(iid, cls);
  }).join("");
  const summHtml = [r.summoner1, r.summoner2].map((sid) => {
    const t = _summonerImgTag(sid, "lm-tc-summ");
    return t || `<div class="lm-tc-summ lm-tc-summ-empty"></div>`;
  }).join("");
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
  return `<li class="lm-tc-row${meRow}" data-team="${_int(r.team_id)}">
    <img class="lm-tc-portrait" src="${portrait}" alt="${slug || ''}" loading="lazy" onerror="this.style.visibility='hidden'">
    <div class="lm-tc-name">${name}${tag}</div>
    ${scoreCell}
    <span class="lm-tc-lvl" title="champion level">${_int(r.champ_level)}</span>
    <span class="lm-tc-kda" title="kills / deaths / assists">${kda}</span>
    <div class="lm-tc-summs">${summHtml}</div>
    <span class="lm-tc-cs" title="creep score">${_int(r.cs)} CS</span>
    <div class="lm-tc-items">${itemsHtml}</div>
  </li>`;
}

// Same heuristic as last_match.js _rosterScores so the historical frame's
// per-row chip + hero score stay consistent with the live PGR's scoring.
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
  const out = {};
  rows.forEach((r) => {
    const k = +r.kills || 0, d = +r.deaths || 0, a = +r.assists || 0;
    const kdaN = Math.min(((k + a) / Math.max(d, 1)) / 6, 1);
    out[r.participant_id] = 100 * (
      0.30 * kdaN +
      0.28 * ((+r.damage_to_champs || 0) / mDmg) +
      0.16 * ((+r.gold || 0) / mGold) +
      0.12 * ((+r.cs || 0) / mCs) +
      0.08 * ((+r.vision_score || 0) / mVis) +
      0.06 * ((+r.damage_taken || 0) / mTank)
    );
  });
  return out;
}

// The line under the hero while no roster is drawn. Its own text, kept from
// index.html on first touch, speaks of a match that was read, so a match
// still loading or never read says so instead (S144-T-3114, S144-T-3115).
function _setPending(el, text) {
  if (!el) return;
  if (el.dataset.base == null) el.dataset.base = el.textContent;
  el.textContent = text || el.dataset.base;
  el.hidden = false;
}

function _setLoading() {
  _setEmptyState("");
  const meta = document.getElementById("hpgr-meta");
  if (meta) meta.textContent = "loading...";
  _showTft("loading...");
  _setPending(document.getElementById("hpgr-tc-pending"), "Loading the team roster...");
}

function _setEmptyState(errMsg) {
  const heroBox = document.getElementById("hpgr-hero");
  if (heroBox) heroBox.dataset.grade = "";
  const meta = document.getElementById("hpgr-meta");
  if (meta) {
    meta.textContent = errMsg
      ? `match unavailable - ${errMsg}`
      : "match not found in history";
  }
  _showTft(errMsg ? "This game's review did not load." : "No review is stored for this game.");
  const champEl = document.getElementById("hpgr-champion-name");
  if (champEl) champEl.textContent = "-";
  ["hpgr-mode-tag", "hpgr-kda-text", "hpgr-kda-ratio", "hpgr-grade-badge",
   "hpgr-cs", "hpgr-cs-per-min", "hpgr-kp", "hpgr-vision", "hpgr-tank-dmg",
   "hpgr-damage", "hpgr-healing"].forEach((id) => {
    const el = document.getElementById(id);
    if (el) el.textContent = "-";
  });
  // S144-T-3115: nothing of the match that was here before stays.
  const portrait = document.getElementById("hpgr-portrait");
  if (portrait) { portrait.removeAttribute("src"); portrait.alt = ""; }
  const grade = document.getElementById("hpgr-grade-badge");
  if (grade) grade.dataset.grade = "";
  _setBench(null);
  const result = document.getElementById("hpgr-result-badge");
  if (result) { result.hidden = true; result.dataset.result = ""; }
  const heroScore = document.getElementById("hpgr-hero-score");
  if (heroScore) { heroScore.hidden = true; heroScore.dataset.tier = ""; }
  const table = document.getElementById("hpgr-tc-table");
  if (table) table.hidden = true;
  _setPending(document.getElementById("hpgr-tc-pending"),
              "Team roster unavailable - there is no match to show.");
}

/* -- helpers (mirror the live PGR panel) ---------------------------- */

function _fmtThousands(n) {
  const v = Number(n) || 0;
  if (v >= 1000) return `${(v / 1000).toFixed(1)}k`;
  return String(v);
}

// S144-U-456: the same rule as last_match.js _matchAgo. match_history.db
// rows are stamped "%Y-%m-%d %H:%M:%S" in local time (core/match_db.py). Only
// a string of exactly that shape (or with a "T") whose fields round-trip as
// a real local time, from 2009 on (League shipped in 2009), at most 300 s
// ahead, says how long ago; anything else returns "" and the meta line
// leaves the time out, never "just now" for a future or junk stamp.
const _STAMP = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})$/;
const _MATCH_FIRST_YEAR = 2009;
const _CLOCK_SKEW_S = 300;

function _matchAgo(ts) {
  const hit = typeof ts === "string" ? _STAMP.exec(ts) : null;
  if (!hit) return "";
  const [y, mo, d, h, mi, s] = hit.slice(1).map(Number);
  const when = new Date(y, mo - 1, d, h, mi, s);
  if (when.getFullYear() !== y || when.getMonth() !== mo - 1
      || when.getDate() !== d || when.getHours() !== h
      || when.getMinutes() !== mi || when.getSeconds() !== s) return "";
  if (y < _MATCH_FIRST_YEAR) return "";
  const raw = (Date.now() - when.getTime()) / 1000;
  if (raw < -_CLOCK_SKEW_S) return "";
  const delta = Math.max(0, raw);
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

function _escHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// Re-render once the DDragon item-description cache lands so item icons
// pick up their rich tooltip. Mirrors last_match.js; idempotent.
document.addEventListener("rc:lol-descriptions-ready", () => {
  if (_lastData) _render(_lastData);
});
// S144-U-539: and once the items index lands, for the item names.
document.addEventListener("rc:items-ready", () => {
  if (_lastData) _render(_lastData);
});
// S144-U-621: and once the champion index or the rename map lands, for the
// roster and hero portraits. Mirrors last_match.js.
document.addEventListener("rc:champs-ready", () => {
  if (_lastData) _render(_lastData);
});
document.addEventListener("rc:champ-aliases-ready", () => {
  if (_lastData) _render(_lastData);
});

// RM-967: the icon tag builders, exposed for web/js/panels/pgr_cdn_fallback.test.mjs
// (same shape as dev.js __test). Not a runtime API.
export const __test = { _itemImgTag, _summonerImgTag };
