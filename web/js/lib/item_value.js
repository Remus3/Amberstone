// web/js/lib/item_value.js
//
// R117 F1 - team item-value differential (the economy lens the live scoreboard
// hides). Enemy GOLD is activePlayer-only over the Live Client API, but
// allPlayers[].items is public for all 10, so summing each player's on-board
// item gold-worth (ITEM_COSTS) and diffing ally-team vs enemy-team is the one
// economy signal computable client-side. Pure (no DOM / fetch) so it unit-tests
// under `node --test` and the caller (map_state.renderItemValueDiff) stays a
// thin render. Fail-soft: any missing, junk or non-finite input yields null so
// the bar hides, preserving the pre-R117 dormant behavior; nothing here throws
// on a malformed :2999 envelope (a throw would abort map_state.renderMinimap
// before renderZonePill). ASCII only.

// A string field, else "" - a numeric / object name or team from a malformed
// payload never reaches a string method or a team comparison.
function _str(v) {
  return typeof v === "string" ? v : "";
}

// The one non-empty team every matched row is on, else null (no match, or
// matches on two teams - ambiguous). Rows with a blank team are ignored.
function _singleTeam(rows) {
  let team = null;
  for (const pl of rows) {
    const t = _str(pl.team);
    if (!t) continue;
    if (team === null) team = t;
    else if (t !== team) return null;
  }
  return team;
}

// Resolve the active player's team from the liveclient roster. Mirrors
// core.enemy_aware_stats.active_player_team (s144 true-audit): an EXACT full
// Riot ID match (a roster riotId or summonerName equal to the active player's
// summonerName / riotId) wins first; only without one does the game-name
// match run ("Name#TAG" vs a bare "Name"), and game-name matches on BOTH teams
// (a shared game name with a different tag) read null, never the first row
// found - that resolved the operator onto the enemy team and flipped the
// bar's sign (S144-T-1917). Kept local to avoid a panel->panel import.
export function _resolveMyTeam(lc) {
  if (!lc || typeof lc !== "object") return null;
  const ap = (lc.activePlayer && typeof lc.activePlayer === "object") ? lc.activePlayer : {};
  const me = _str(ap.summonerName) || _str(ap.riotIdGameName);
  if (!me) return null;
  const meFull = new Set([me, _str(ap.riotId)].filter(Boolean));
  const roster = (Array.isArray(lc.allPlayers) ? lc.allPlayers : [])
    .filter((pl) => pl && typeof pl === "object");

  const exact = roster.filter(
    (pl) => meFull.has(_str(pl.riotId)) || meFull.has(_str(pl.summonerName)));
  if (exact.length > 0) return _singleTeam(exact);

  const meGame = me.split("#", 1)[0];
  const byName = roster.filter((pl) => {
    const rid = _str(pl.riotIdGameName) || _str(pl.summonerName);
    if (!rid) return false;
    return rid === me || me.startsWith(rid + "#") || rid === meGame;
  });
  return _singleTeam(byName);
}

// Sum one player's on-board item value from ITEM_COSTS.byId. Unknown ids
// contribute 0 (a truthful undercount beats a fabricated total - the same
// discipline as active_match._amCompletedItemCount), and so does a cost that
// is not a finite positive number (JSON.parse reads "1e400" as Infinity).
// Item id field is itemID with an itemId alias, coerced to a string (mirrors
// _extractBpEnemies). A stack (`count`) is valued once.
export function _playerItemValue(pl, itemCosts) {
  if (!pl || !itemCosts || !itemCosts.byId) return 0;
  let v = 0;
  for (const it of (Array.isArray(pl.items) ? pl.items : [])) {
    const id = String((it && (it.itemID || it.itemId)) || "");
    if (!id) continue;
    const c = itemCosts.byId[id];
    if (typeof c === "number" && Number.isFinite(c) && c > 0) v += c;
  }
  return v;
}

// Ally-team item value minus enemy-team item value. null (bar hides) when the
// roster / costs / active-player team cannot be resolved, or the result is
// not finite (an overflowing sum); a plain number otherwise. Positive = ally
// ahead on item gold-worth. A row with no known team (blank, missing or
// non-string) counts for neither side - it used to be summed as enemy value
// (S144-T-1919).
export function teamItemValueDiff(lc, itemCosts) {
  if (!lc || typeof lc !== "object") return null;
  if (!itemCosts || !itemCosts.ready || !itemCosts.byId) return null;
  const all = Array.isArray(lc.allPlayers) ? lc.allPlayers : [];
  if (all.length === 0) return null;
  const myTeam = _resolveMyTeam(lc);
  if (!myTeam) return null;
  let ally = 0;
  let enemy = 0;
  for (const pl of all) {
    if (!pl || typeof pl !== "object") continue;
    const team = _str(pl.team);
    if (!team) continue;
    const v = _playerItemValue(pl, itemCosts);
    if (team === myTeam) ally += v;
    else enemy += v;
  }
  const diff = ally - enemy;
  return Number.isFinite(diff) ? diff : null;
}
