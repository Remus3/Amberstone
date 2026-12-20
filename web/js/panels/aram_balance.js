// ARAM balance-adjustment grid panel.
//
// Surfaces Riot's per-champion ARAM modifiers (aramDamageDealt / Taken /
// Healing / Shielding / Tenacity / AttackSpeed multipliers + the additive
// aramAbilityHaste) that RC already loads into the DS snapshot but never
// displayed. Renders SELF always (from the operator's own roster row, else
// the coach payload's champion) plus ally + enemy rows when the liveclient
// roster is present (a player whose side cannot be resolved reads PLAYER,
// never a guessed side).
//
// Render contract (mirrors active_match.js dispatch): renderAramBalance(p,
// ctx) where p is the live coach payload (p.champion is the operator's
// champion slug) and ctx carries { mode, liveclient }. Renders ONLY when
// ctx.mode resolves to ARAM; otherwise hides the container idempotently.
//
// Data source: GET /api/aram-balance, fetched ONCE and cached client-side
// (the map is immutable per patch). Keys are canonical DDragon champ ids
// (e.g. "Aatrox", "TahmKench"); the liveclient championName is a display
// name, so it is bridged to the canonical id via _resolveChampId, which
// (despite its name) returns the canonical NAME - champions_index.json
// byName maps normalized-name -> "Aatrox". See _abCanonicalId.

import { _resolveChampId, champDisplayName } from '../lib/items_index.js';
import { releaseBody } from '../lib/helpers.js';

const _AB_CONTAINER_ID = "aram-balance-panel";

// Cached champions map from /api/aram-balance: { champId: {field: value} }.
// null = not resolved (never fetched, or the last attempt failed); {} = the
// route answered and no champion carries a modifier this patch. The patch is
// cached alongside for the head caption. `failedAt` is the epoch-ms stamp of
// the last failed attempt and is what separates "not yet" from "tried and
// could not" - a failure must never masquerade as a resolved empty map, or
// every row renders the positive claim "no ARAM changes" off a dead route.
// `attempt` numbers each fetch so a superseded one (timed out) can never
// write state when it finally settles. `lastArgs` is the (p, ctx) of the
// most recent render: a landing fetch repaints with THOSE, never with the
// arguments captured when it started, or a fetch landing after the mode
// left ARAM would re-show the panel with a stale roster (S144-T-1839).
const _AB = {
  champions: null,
  patch: "",
  fetching: false,
  failedAt: 0,
  attempt: 0,
  lastArgs: null,
};

// Cooldown between failed attempts. The render tick runs ~every 2s, so an
// ungated retry would turn one dead route into a fetch storm.
const _AB_RETRY_MS = 30000;

// A fetch that never settles must not pin the panel on "loading..." with
// the retry disarmed: it is aborted and counted as a failure after this
// long (S144-T-1840). Mutable only so tests can shorten it.
const _AB_CFG = { fetchTimeoutMs: 10000 };

// The /api/aram-balance reply is accepted only as {ok: true, champions:
// <plain object>}. An array is not a champion map: every lookup into it
// misses, so it would paint "no ARAM changes" on every row (S144-T-1841).
function _abIsMap(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

// Field -> short label + whether it is a flat-additive (AH) vs multiplier.
// Order here is the render order within a row.
const _AB_FIELDS = [
  { key: "aramDamageDealt",  label: "DMG dealt",  flat: false, goodWhenUp: true },
  { key: "aramDamageTaken",  label: "DMG taken",  flat: false, goodWhenUp: false },
  { key: "aramHealing",      label: "Healing",    flat: false, goodWhenUp: true },
  { key: "aramShielding",    label: "Shielding",  flat: false, goodWhenUp: true },
  { key: "aramTenacity",     label: "Tenacity",   flat: false, goodWhenUp: true },
  { key: "aramAttackSpeed",  label: "Atk speed",  flat: false, goodWhenUp: true },
  { key: "aramAbilityHaste", label: "AH",         flat: true,  goodWhenUp: true },
];

const _AB_ARAM_MODES = new Set(["aram", "kiwi"]);

function _abContainer() {
  return document.getElementById(_AB_CONTAINER_ID);
}

function _abIsAram(ctx) {
  const mode = String((ctx && ctx.mode) || "").toLowerCase();
  return _AB_ARAM_MODES.has(mode);
}

// One-shot fetch of the balance map. Returns immediately; the next render
// tick picks up the populated cache. Re-fetches if a prior attempt failed
// (champions stays null) once the retry cooldown has expired and none is in
// flight. Every terminal branch calls onLand so the panel repaints - the
// failure branch has a state of its own to show. Exactly one terminal
// branch runs per attempt: the timeout aborts the request and supersedes
// the attempt, so its late answer is dropped. A fetch that throws
// synchronously is a failure too, never a pinned `fetching` flag or an
// exception out of the render tick; the caller paints that failure itself.
function _abEnsureFetched(onLand) {
  if (_AB.champions !== null || _AB.fetching) return;
  if (_AB.failedAt && (Date.now() - _AB.failedAt) < _AB_RETRY_MS) return;
  const attempt = ++_AB.attempt;
  const ctrl = typeof AbortController === "function" ? new AbortController() : null;
  let timer = null;
  const finish = (ok) => {
    if (attempt !== _AB.attempt || !_AB.fetching) return false;
    if (timer !== null) clearTimeout(timer);
    _AB.fetching = false;
    if (!ok) _AB.failedAt = Date.now();
    return true;
  };
  const land = () => { if (typeof onLand === "function") onLand(); };
  _AB.fetching = true;
  let req;
  try {
    req = fetch("/api/aram-balance",
      ctrl ? { cache: "no-store", signal: ctrl.signal } : { cache: "no-store" });
  } catch (_e) {
    finish(false);
    return;
  }
  timer = setTimeout(() => {
    if (finish(false)) {
      if (ctrl) ctrl.abort();
      land();
    }
  }, _AB_CFG.fetchTimeoutMs);
  Promise.resolve(req)
    .then((r) => (r && r.ok ? r.json() : releaseBody(r)))
    .then((j) => {
      if (attempt !== _AB.attempt || !_AB.fetching) return;
      const good = !!j && j.ok === true && _abIsMap(j.champions);
      if (good) {
        _AB.champions = j.champions;
        // A non-string patch (an object, a number that lost its build
        // digit) never reaches the caption as "[object Object]".
        _AB.patch = typeof j.patch === "string" ? j.patch : "";
        _AB.failedAt = 0;
      }
      if (finish(good)) land();
    })
    .catch(() => {
      if (finish(false)) land();
    });
}

// Live Client `rawChampionName` is a LOCALIZATION KEY, not a name:
// "game_character_displayname_Singed". It normalizes to
// "gamecharacterdisplaynamesinged" and resolves to null, so it must be
// stripped back to the canonical tail before any lookup. Measured live
// 2026-07-20 (ARAM Mayhem, queue 2400): the unstripped form killed every
// ally + enemy row.
const _AB_RAW_PREFIX = /^game_character_displayname_/i;

function _abStripRawName(name) {
  return String(name || "").replace(_AB_RAW_PREFIX, "");
}

// Resolve a liveclient display name (or a coach slug) to the canonical
// DDragon champ id used as the /api/aram-balance map key. The coach
// payload already carries a slug; liveclient names ("Tahm Kench",
// "Kha'Zix") normalize into the same canonical id.
//
// _resolveChampId returns the canonical NAME ("Aatrox"), NOT a numeric id -
// items_index CHAMPS.byName maps normalized-name -> NAME. Feeding that
// return into CHAMPS.byId (an id -> name map) never hit and yielded "",
// which is what emptied this panel for the whole game.
function _abCanonicalId(name) {
  const nm = _abStripRawName(name);
  if (!nm) return "";
  // Direct hit: already a canonical id present in the map.
  if (_AB.champions && Object.prototype.hasOwnProperty.call(_AB.champions, nm)) {
    return nm;
  }
  // A champion legitimately ABSENT from the balance map (no ARAM changes
  // this patch) still resolves here, so it keeps its row; only a name that
  // resolves to nothing at all returns "" and is dropped. The resolver
  // indexes a plain object, so a name like "constructor" hits an INHERITED
  // function: only a non-empty string is a champion id (S144-T-1844).
  const id = _resolveChampId(nm);
  return (typeof id === "string" && id) ? id : "";
}

// The modifier record for a champion id, read as an OWN property of the
// resolved map only - never an inherited key - and only when it is a plain
// object; anything else reads as "no modifiers".
function _abFieldsFor(id) {
  const m = _AB.champions;
  if (!_abIsMap(m) || !Object.prototype.hasOwnProperty.call(m, id)) return {};
  const f = m[id];
  return _abIsMap(f) ? f : {};
}

// A roster row's champion id. championName is the DISPLAY name and resolves
// directly on an English client; rawChampionName is the localization-key
// form, usable only after _abCanonicalId strips its prefix - so it is the
// FALLBACK, never the preference. It is tried when the display name is
// missing AND when it does not resolve: a non-English client localizes
// championName, and every such row used to be dropped (S144-T-3332).
function _abPlayerChampId(pl) {
  return _abCanonicalId(pl.championName || pl.rawChampionName)
    || _abCanonicalId(pl.rawChampionName);
}

// Build the ordered row set: SELF first, then allies, then enemies.
// Each row = { id, kind }. Dedups by canonical id (self wins).
function _abBuildRows(p, ctx) {
  const rows = [];
  const seen = new Set();
  const push = (id, kind) => {
    if (!id || seen.has(id)) return;
    seen.add(id);
    rows.push({ id: id, kind: kind });
  };

  const lc = (ctx && ctx.liveclient) || null;
  const players = (lc && Array.isArray(lc.allPlayers) ? lc.allPlayers : [])
    .filter((pl) => pl && typeof pl === "object");
  const mine = _abOperatorRows(lc, players);
  const myTeam = _abSingleTeam(mine);

  // SELF always. The operator's own roster row is this game's truth; the
  // coach payload is empty until the first tick lands and can still name the
  // last game's champion, which put the operator under ALLY (S144-T-3331).
  // It speaks only when no single own row names a champion.
  push((mine.length === 1 && _abPlayerChampId(mine[0]))
    || _abCanonicalId(p && p.champion), "self");

  for (const pl of players) {
    // A side is claimed only when both teams are known. An unknown team
    // (ours or theirs) reads as a neutral "player": calling all nine
    // others ALLY when the operator's own row cannot be matched put
    // every enemy under the wrong label (S144-T-1845).
    const team = _abStr(pl.team);
    let kind = "player";
    if (myTeam && team) kind = team === myTeam ? "ally" : "enemy";
    push(_abPlayerChampId(pl), kind);
  }
  return rows;
}

// Names are read as strings only: a numeric or object name from a malformed
// payload made `me.startsWith` raise out of the whole render (S144-T-1843).
function _abStr(v) {
  return typeof v === "string" ? v : "";
}

// Who a liveclient entry (activePlayer or a roster row) says it is, lower
// case: `full` = every "name#tag" it carries, `games` = every bare game
// name. summonerName holds the full Riot ID on the current client and the
// bare name on an older one, so each field is read by its shape.
function _abIdentity(o) {
  const full = new Set();
  const games = new Set();
  const src = (o && typeof o === "object") ? o : {};
  for (const v of [src.riotId, src.summonerName, src.riotIdGameName]) {
    const name = _abStr(v).trim().toLowerCase();
    const game = name.split("#", 1)[0];
    if (!game) continue;  // a blank name never matches another blank one
    games.add(game);
    if (name.length > game.length + 1) full.add(name);
  }
  return { full: full, games: games };
}

// The roster rows that can be the operator. An equal full Riot ID settles
// it. Without one a game name decides, but never against a row whose own
// full id names somebody else. The first game-name match used to win, so a
// same-named player listed first swapped ALLY and ENEMY (S144-T-3330).
function _abOperatorRows(lc, players) {
  const me = _abIdentity(lc && lc.activePlayer);
  const shares = (a, b) => [...a].some((x) => b.has(x));
  const ids = players.map((pl) => ({ pl: pl, who: _abIdentity(pl) }));
  const exact = ids.filter((e) => shares(e.who.full, me.full));
  const hits = exact.length ? exact : ids.filter((e) =>
    shares(e.who.games, me.games) && !(me.full.size && e.who.full.size));
  return hits.map((e) => e.pl);
}

// The one team those rows agree on, else "" (none known, or two teams).
function _abSingleTeam(rows) {
  const teams = new Set(rows.map((pl) => _abStr(pl.team)).filter(Boolean));
  return teams.size === 1 ? [...teams][0] : "";
}

// Signed-percent for a multiplier (1.05 -> "+5%", 1.025 -> "+2.5%");
// signed flat for AH (3 -> "+3"; the chip label says "AH"). Returns
// { text, dir } where dir is +1 / -1 / 0. Rounded to ONE decimal: Riot ships 1.025 attack-speed
// multipliers (7 champions on 16.22.1), and whole-percent rounding of the
// float 2.4999... printed "+2%" (S144-T-1838). Anything but a finite
// number - a string, a boolean, an object, an overflow - reads "?" with no
// buff / nerf colour, never NaN% / Infinity% / a coerced "+0%"
// (S144-T-1842).
function _abSigned(n, suffix) {
  if (!Number.isFinite(n)) return { text: "?", dir: 0 };
  const r = Math.round(n * 10) / 10;
  if (!Number.isFinite(r)) return { text: "?", dir: 0 };
  // A -0 prints as "+0" (String(-0) is "0" and -0 >= 0) and its
  // Math.sign is -0, which === 0, so it carries no buff / nerf colour.
  return { text: (r >= 0 ? "+" : "") + r + suffix, dir: Math.sign(r) };
}

// The flat AH value carries no unit: its chip label is already "AH", and
// "+20 AH" painted and read the unit twice, "AH +20 AH" (S144-U-748).
function _abDelta(field, value) {
  if (typeof value !== "number") return { text: "?", dir: 0 };
  if (field.flat) return _abSigned(value, "");
  return _abSigned((value - 1.0) * 100, "%");
}

// A buff vs nerf reads off the field's goodWhenUp + the signed direction.
// "DMG taken -10%" is a BUFF (good) even though the number is negative.
function _abStatusClass(field, dir) {
  if (dir === 0) return "";
  const isGood = field.goodWhenUp ? dir > 0 : dir < 0;
  return isGood ? "ab-good" : "ab-bad";
}

// S144-U-748: the buff / nerf the chip's colour paints, said in words. The
// sign alone cannot say it ("DMG taken -5%" is a buff), so without this a
// screen reader heard the number and never the verdict. Read from the same
// rule that picks the colour, so the two never disagree; a junk value ("?")
// reads "unknown", never "question mark"; a zero change says nothing.
function _abSpokenStatus(field, d) {
  if (d.text === "?") return ", unknown";
  const cls = _abStatusClass(field, d.dir);
  if (cls === "ab-good") return ", buff";
  if (cls === "ab-bad") return ", nerf";
  return "";
}

// Build a stable signature of the rendered content so we skip the DOM
// rewrite when nothing changed (feedback_dashboard_render_idempotency).
function _abSignature(rows) {
  const parts = [];
  for (const row of rows) {
    const fields = _abFieldsFor(row.id);
    const fieldSig = _AB_FIELDS
      .filter((f) => fields[f.key] != null)
      .map((f) => f.key + ":" + fields[f.key])
      .join(",");
    // The painted name is in the signature, not just the id: it moves when
    // champions_index.json lands (champDisplayName falls back to the id
    // before it), and a grid painted before that must repaint (S144-U-746).
    parts.push(row.kind + "|" + row.id + "|" + champDisplayName(row.id)
      + "|" + fieldSig);
  }
  return _AB.patch + "::" + parts.join(";");
}

function _abKindLabel(kind) {
  if (kind === "self") return "YOU";
  if (kind === "enemy") return "ENEMY";
  if (kind === "ally") return "ALLY";
  return "PLAYER";
}

export function renderAramBalance(p, ctx) {
  const host = _abContainer();
  if (!host) return;  // older HTML cache - no container
  _AB.lastArgs = [p, ctx];

  // Mode gate: hide + clear when not ARAM (idempotent).
  if (!_abIsAram(ctx)) {
    if (host.dataset.abState !== "hidden") {
      host.dataset.abState = "hidden";
      host.style.display = "none";
      host.replaceChildren();
      host.dataset.abSig = "";
    }
    return;
  }
  host.style.display = "";
  host.dataset.abState = "live";
  // S144-U-748: one named group in every live state (loading, unavailable,
  // grid). The painted head is CSS-uppercase eyebrow text, so the group
  // carries the natural-case name.
  host.setAttribute("role", "group");
  host.setAttribute("aria-label", "ARAM balance");

  // Fetch the map once; replay this render when it lands.
  // The landing repaint uses the LATEST render's arguments (_AB.lastArgs,
  // recorded above the mode gate), so a fetch that lands after the mode
  // left ARAM stays hidden and one that lands mid-game paints the current
  // roster (S144-T-1839).
  _abEnsureFetched(() => {
    const last = _AB.lastArgs || [p, ctx];
    renderAramBalance(last[0], last[1]);
  });
  if (_AB.champions === null) {
    // Unresolved splits two ways and the operator must be able to tell them
    // apart: still landing, versus tried and could not. Neither may render a
    // grid, because an empty grid reads as "no champion is adjusted".
    const down = _AB.failedAt !== 0;
    const sig = down ? "__unavailable__" : "__loading__";
    if (host.dataset.abSig !== sig) {
      host.dataset.abSig = sig;
      host.replaceChildren(
        _abHead(down ? "ARAM balance unavailable" : "loading ARAM balance..."),
        _abEmpty(down
          ? "Balance data did not load - retrying."
          : "Fetching per-champion ARAM modifiers..."));
    }
    return;
  }

  const rows = _abBuildRows(p, ctx);
  const sig = _abSignature(rows);
  if (host.dataset.abSig === sig) return;  // unchanged - skip rewrite
  host.dataset.abSig = sig;

  const frag = document.createDocumentFragment();
  const caption = _AB.patch ? ("ARAM balance - patch " + _AB.patch) : "ARAM balance";
  frag.appendChild(_abHead(caption));

  if (!rows.length) {
    frag.appendChild(_abEmpty("Waiting for champion data..."));
    host.replaceChildren(frag);
    return;
  }

  const grid = document.createElement("div");
  grid.className = "ab-grid";
  // S144-U-748: a list of champions, each row one item, so a row's chips
  // are heard with its kind and champion, not as loose texts.
  grid.setAttribute("role", "list");
  grid.setAttribute("aria-label", "ARAM changes by champion");
  for (const row of rows) {
    grid.appendChild(_abRow(row));
  }
  frag.appendChild(grid);
  host.replaceChildren(frag);
}

function _abHead(text) {
  const head = document.createElement("div");
  head.className = "ab-head";
  head.textContent = text;
  return head;
}

function _abEmpty(text) {
  const el = document.createElement("div");
  el.className = "ab-empty";
  el.textContent = text;
  return el;
}

function _abRow(row) {
  const el = document.createElement("div");
  el.className = "ab-row ab-row-" + row.kind;
  el.setAttribute("role", "listitem");

  const tag = document.createElement("span");
  tag.className = "ab-kind ab-kind-" + row.kind;
  tag.textContent = _abKindLabel(row.kind);
  el.appendChild(tag);

  // The row keys on the canonical DDragon id (the /api/aram-balance map
  // key); the reader gets the champion's display name, "Wukong" not
  // "MonkeyKing", "Dr. Mundo" not "DrMundo" (S144-U-746, the S144-U-318
  // helper champ select and the GPI radar use). Before the index lands it
  // falls back to the id, and the champs-ready repaint below replaces it.
  const name = document.createElement("span");
  name.className = "ab-name";
  name.textContent = champDisplayName(row.id);
  el.appendChild(name);

  const fields = _abFieldsFor(row.id);
  const deltas = document.createElement("span");
  deltas.className = "ab-deltas";

  let any = false;
  for (const field of _AB_FIELDS) {
    const v = fields[field.key];
    if (v == null) continue;
    any = true;
    const d = _abDelta(field, v);
    const chip = document.createElement("span");
    chip.className = "ab-chip " + _abStatusClass(field, d.dir);
    const lbl = document.createElement("span");
    lbl.className = "ab-chip-label";
    lbl.textContent = field.label;
    const val = document.createElement("span");
    val.className = "ab-chip-val";
    val.textContent = d.text;
    chip.appendChild(lbl);
    chip.appendChild(val);
    // S144-U-748: the verdict in words after the painted value; a 1px
    // clipped .ab-sr box (aram_balance.css), so it paints nothing and the
    // painted text stays the one accessible copy (nothing is aria-hidden).
    const spoken = _abSpokenStatus(field, d);
    if (spoken) {
      const sr = document.createElement("span");
      sr.className = "ab-sr";
      sr.textContent = spoken;
      chip.appendChild(sr);
    }
    deltas.appendChild(chip);
  }
  if (!any) {
    // Resolved fine, just carries no modifiers this patch. Saying so beats
    // a bare "neutral" - the operator must be able to tell an unadjusted
    // champion from a panel that failed to resolve anyone (an unresolvable
    // name produces NO row at all).
    const neutral = document.createElement("span");
    neutral.className = "ab-neutral";
    neutral.textContent = "no ARAM changes";
    deltas.appendChild(neutral);
  }
  el.appendChild(deltas);
  return el;
}

// S144-U-746: when champions_index.json lands, repaint the grid with the
// latest render's arguments. Before it, only a direct map hit (the self
// slug) resolves and its name can only read as the id; the signature
// carries the painted name, so this repaint is never skipped as "unchanged",
// and a panel hidden for another mode stays hidden (the mode gate runs
// first). Guarded so a harness without a DOM document can still import
// the module.
if (typeof document !== "undefined" && document
    && typeof document.addEventListener === "function") {
  document.addEventListener("rc:champs-ready", () => {
    const last = _AB.lastArgs;
    if (last) renderAramBalance(last[0], last[1]);
  });
}

// Test seam: the fetch state machine is driven directly by
// tests/test_aram_balance_fetch_failure.py with a stubbed globalThis.fetch,
// so the failure branches are exercised rather than read.
export const __test = { _AB, _AB_RETRY_MS, _AB_CFG, _abEnsureFetched };
