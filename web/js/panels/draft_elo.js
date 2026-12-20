// Draft Elo chip panel (UX wave 2, 2026-05-20).
//
// Renders a small inline chip with the team-vs-team predicted WR + the
// rating delta + a sample-density indicator. Backend wire:
// GET /api/draft-elo?ally=...&enemy=...[&breakdown=1]
// (dashboard/routes_draft_elo.py).
//
// Designed as a sidecar to spike_curve.js - it answers a different
// question (draft-strength prior from match history, not power-curve
// time-series from DS engine math). Together they read for "the team
// you drafted" + "the team's per-minute combat strength".
//
// Per-row contribution hover strip (2026-05-20 BACKLOG/ROADMAP 109(b),
// Draft Tool L pair-list + Diff15 pattern): on hover of the chip the
// overlay renders the top-3 pair Elo deltas (which ally-pair /
// enemy-pair / matchup contributed most to predicted WR), labelled by
// kind + champ portraits + signed delta + sample density. The overlay
// is HOVER-ONLY (CSS :hover toggles display:block) - NEVER persistent.
// Field consensus per the multi-agent research wave is that persistent
// sidebars clutter at 1920x1080.
//
// S144-T-3012..3016 (true-audit): the chip paints only what the answer says.
// No readable win rate is the empty shell, never a made-up 50%; a malformed
// contribution row is dropped alone and cannot write markup; a delta that
// rounds to nothing is a plain 0; an unreadable count is "-"; only ok: true
// is an answer, and one stamped in the future is asked again.
//
// Discipline: pure render, sig-dedup gate, ASCII only.

import { CHAMPS, DDRAGON_FALLBACK_VERSION } from "../lib/items_index.js";
import { registerEscapeLayer } from "../lib/escape_layers.js";
import { createGuardedFetch } from "../lib/guarded_fetch.js";

const _DE_CACHE = Object.create(null); // cacheKey -> response JSON
// S144-U-633: the shared guarded GET (web/js/lib/guarded_fetch.js). Before,
// a request that never answered pinned its draft in flight for the game
// (the chip stayed on its empty shell), and a failed answer asked nobody to
// render again: a quiet Active Match stream never re-asked, a busy one
// re-asked on every 2 s state tick with no back-off. Now a request settles
// as failed after 15 s, a failed draft is held off 15 s and then asks the
// caller to render once more, at most 3 times in a row.
const _DE_GUARD = createGuardedFetch();
const _DE_SIG = Object.create(null);
const _DE_TS = Object.create(null); // cacheKey -> Date.now()
const _DE_TTL_MS = 5 * 60 * 1000; // matches backend cache TTL

function _cacheKey(allyIds, enemyIds, queue) {
  const a = (allyIds || []).slice().sort().join(",");
  const e = (enemyIds || []).slice().sort().join(",");
  const q = (queue == null || queue === "") ? "" : String(queue);
  return `${a}|${e}|${q}`;
}

export function fetchDraftElo(allyIds, enemyIds, queue, onLand) {
  if (!Array.isArray(allyIds) || allyIds.length !== 5) return;
  if (!Array.isArray(enemyIds) || enemyIds.length !== 5) return;
  const key = _cacheKey(allyIds, enemyIds, queue);
  // A negative age is a stamp from before the wall clock stepped back.
  const age = Date.now() - _DE_TS[key];
  const fresh = !!_DE_CACHE[key] && age >= 0 && age < _DE_TTL_MS;
  if (fresh || _DE_GUARD.busy(key)) return;
  const qs = new URLSearchParams({
    ally:     allyIds.join(","),
    enemy:    enemyIds.join(","),
    breakdown: "1",
  });
  if (queue) qs.set("queue", String(queue));
  const land = () => { if (typeof onLand === "function") onLand(); };
  _DE_GUARD.get(key, "/api/draft-elo?" + qs.toString(),
    (data) => data.ok === true,
    (data) => {
      _DE_CACHE[key] = data;
      _DE_TS[key] = Date.now();
      land();
    },
    land);
}

export function getCachedDraftElo(allyIds, enemyIds, queue) {
  return _DE_CACHE[_cacheKey(allyIds, enemyIds, queue)] || null;
}

// S144-U-620: the sig-dedup gate keys what the chip PAINTS - its state,
// its two band attributes and its markup - not a fingerprint of the payload.
// The old fingerprint keyed top_contributions as count + rounded sum of
// |delta|, so a row whose kind, champions or n changed (all painted) kept
// the old rows; keying the markup also covers a portrait that changes when
// the champion index lands (the S144-U-425 precedent).
function _signature(state, band, sBand, html) {
  return [state, band || "", sBand || "", html].join("|");
}

// Payload readers. _finite: a finite number or numeric text, else null.
// _count: a whole number >= 0, else null. _signed: rounded with its sign, a
// plain "0" when it rounds to nothing, "-" when there is no number.
function _finite(v) {
  if (typeof v === "string" && v.trim() !== "") v = Number(v);
  return (typeof v === "number" && Number.isFinite(v)) ? v : null;
}

function _count(v) {
  const x = _finite(v);
  return (x !== null && x >= 0 && Number.isInteger(x)) ? x : null;
}

function _signed(v) {
  if (v === null) return "-";
  const r = Math.round(v);
  return (r > 0 ? "+" : "") + r;
}

const _dash = (n) => (n === null ? "-" : String(n));

function _wrBand(wr) {
  // Three-tier color band: red <0.42, amber 0.42..0.58, green >0.58
  // (mirrors the personal_vs threat band thresholds for visual
  // consistency).
  if (wr < 0.42) return "red";
  if (wr > 0.58) return "green";
  return "amber";
}

function _sampleBand(minSolo, minPair) {
  // Low confidence if any solo champ has <10 games OR any pair has <5, or
  // either count is unknown (null compares as 0).
  if (minSolo < 10) return "low";
  if (minPair < 5)  return "low";
  if (minSolo < 30) return "mid";
  return "high";
}

// Pluggable champion lookups. The default reads the CHAMPS export of
// items_index.js (byId: numeric key -> DDragon slug; nameById: slug ->
// display name; version: the DDragon patch the portraits live under).
// S144-U-620: the default used to probe a window-global CHAMPS (or one under
// window.RC), which nothing in web/ sets, so on the dashboard every row drew the
// fallback box holding the bare numeric key. Tests + headless fixtures can
// still inject ``championSlugLookup`` / ``championNameLookup`` /
// ``versionLookup``.
function _defaultSlugLookup(cid) {
  const byId = CHAMPS && CHAMPS.byId;
  return (byId && byId[String(cid)]) || "";
}

function _defaultNameLookup(slug) {
  const nameById = CHAMPS && CHAMPS.nameById;
  return (nameById && nameById[slug]) || slug;
}

function _defaultVersionLookup() {
  return (CHAMPS && CHAMPS.version) || DDRAGON_FALLBACK_VERSION;
}

// Attribute-safe text (a display name like "Kai'Sa" or "Nunu & Willump").
function _attr(v) {
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/"/g, "&quot;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

const _KIND_LABEL = new Map([
  ["ally-pair", "ALLY"], ["enemy-pair", "ENEMY"], ["matchup", "VS"],
]);

// One contribution row in the hover overlay. ``c`` is the
// Contribution dict from /api/draft-elo (kind, a, b, delta, n). The sign
// of the delta, rounded to integer rating points, drives the color class:
//   > 0  -> helps ally (green)
//   < 0  -> hurts ally (red)
//   0    -> neither, the chip's own text color
// "" when the row has no kind, no two champion ids or no delta.
function _contribRow(c, slugLookup, ver, nameLookup) {
  if (!c || typeof c.kind !== "string") return "";
  const a = _count(c.a);
  const b = _count(c.b);
  const delta = _finite(c.delta);
  if (!a || !b || delta === null) return "";
  const n = _dash(_count(c.n));
  const pts = Math.round(delta);
  const cls = pts === 0 ? "" : (pts > 0 ? " de-contrib-up" : " de-contrib-down");
  const kind = _attr(c.kind);
  const kindLabel = _KIND_LABEL.get(c.kind) || kind;
  const nameOf = (typeof nameLookup === "function")
                 ? nameLookup : _defaultNameLookup;
  const portrait = (cid) => {
    const slug = slugLookup(cid);
    if (!slug) return `<span class="de-portrait-fallback">${cid}</span>`;
    const alt = _attr(nameOf(slug) || slug);
    return `<img class="de-portrait" src="/data/ddragon/${_attr(ver)}/img/champion/${_attr(slug)}.png" alt="${alt}" onerror="this.style.display='none'">`;
  };
  const portA = portrait(a);
  const portB = portrait(b);
  return (
    `<div class="de-contrib-row" data-kind="${kind}">`
    + `<span class="de-contrib-kind">${kindLabel}</span>`
    + portA + portB
    + `<span class="de-contrib-delta${cls}">${_signed(delta)}</span>`
    + `<span class="de-contrib-n" title="${n} game${n === 1 ? "" : "s"}">n=${n}</span>`
    + `</div>`
  );
}

function _renderOverlay(contribs, slugLookup, ver, nameLookup) {
  if (!Array.isArray(contribs)) return "";
  const rows = contribs.map(
    (c) => _contribRow(c, slugLookup, ver, nameLookup)).join("");
  if (!rows) return "";
  return (
    `<div class="draft-elo-contributions" data-de-contrib-state="ready">`
    + `<div class="de-contrib-head">TOP CONTRIBUTIONS</div>`
    + rows
    + `</div>`
  );
}

export function renderDraftElo(parentEl, payload, opts) {
  if (!parentEl) return;
  const sigKey = parentEl.id || "_de_default";
  // Dedup, but only if the DOM still reflects the stamped sig. The outer
  // active_match.js hide path clears parentEl.innerHTML behind our back, so a
  // re-show with identical data must repaint an externally-emptied mount
  // instead of early-returning into a blank (but visible) chip.
  const fresh = (sig) => {
    if (_DE_SIG[sigKey] === sig && parentEl.innerHTML !== "") return false;
    _DE_SIG[sigKey] = sig;
    return true;
  };

  // No readable win rate is no answer: the empty shell, not an even draft.
  const wr = (payload && payload.ok === true)
    ? _finite(payload.predicted_wr) : null;
  if (wr === null || wr < 0 || wr > 1) {
    const emptyHtml = '<div class="de-empty"></div>';
    if (!fresh(_signature("empty", "", "", emptyHtml))) return;
    parentEl.dataset.deState = "empty";
    delete parentEl.dataset.deBand;
    delete parentEl.dataset.deSampleBand;
    parentEl.innerHTML = emptyHtml;
    return;
  }

  const sample = payload.sample || {};
  const minSolo = _count(sample.min_solo);
  const minPair = _count(sample.min_pair);
  const band = _wrBand(wr);
  const sBand = _sampleBand(minSolo, minPair);

  const pct = Math.round(wr * 100);
  const scoreStr = _signed(_finite(payload.team_score));
  const solo = _dash(minSolo);
  const pair = _dash(minPair);

  // Test/inject hooks: lets headless fixtures bypass the imported CHAMPS
  // index without monkey-patching it.
  const slugLookup = (opts && opts.championSlugLookup)
                     || _defaultSlugLookup;
  const versionLookup = (opts && opts.versionLookup)
                        || _defaultVersionLookup;
  const nameLookup = (opts && opts.championNameLookup) || null;
  const ver = versionLookup();

  const overlayHtml = _renderOverlay(
    payload.top_contributions,
    slugLookup,
    ver,
    nameLookup,
  );
  const html = (
    `<span class="de-label">DRAFT</span>`
    + `<span class="de-wr de-band-${band}">${pct}%</span>`
    + `<span class="de-score">${scoreStr}</span>`
    + `<span class="de-sample de-sample-${sBand}" `
    + `title="solo min ${solo}, pair min ${pair} - confidence ${sBand}">`
    + `n=${solo}/${pair}</span>`
    + overlayHtml
  );
  if (!fresh(_signature("ready", band, sBand, html))) return;
  parentEl.dataset.deState = "ready";
  parentEl.dataset.deBand = band;
  parentEl.dataset.deSampleBand = sBand;
  parentEl.innerHTML = html;
}

export function _resetDraftElo() {
  for (const k of Object.keys(_DE_CACHE)) delete _DE_CACHE[k];
  _DE_GUARD.reset();
  for (const k of Object.keys(_DE_TS)) delete _DE_TS[k];
  for (const k of Object.keys(_DE_SIG)) delete _DE_SIG[k];
}

// 2026-05-20 UI polish: ESC dismisses any visible
// .draft-elo-contributions overlay. The CSS contract is hover-only
// per HoverOnlyContractTests in tests/test_draft_elo_panel_dom.py
// (no click-to-pin, no pinned class, no click-event bindings;
// pointer-events:none on overlay so it cannot be clicked anyway).
// ESC is an orthogonal escape hatch for the operator who hovered
// over the chip while reading the rest of the page and wants the
// overlay gone without moving the cursor.
//
// Mechanism: ESC walks every .draft-elo-contributions and sets inline
// style.display = "none". Inline style wins over the :hover stylesheet
// rule via the cascade. On the chip's next mouseleave we clear the
// inline style so the hover-to-show contract resumes on the next
// hover cycle. This adds no click bindings, no pinned class, and
// no persistent JS state - the existing contract guards stay green.
if (typeof document !== "undefined" && !document.__deEscBound) {
  document.__deEscBound = true;
  // RM-1068: a press that dismissed an overlay is consumed so main.js's
  // Escape chain does not also exit zen; with no overlay showing the press
  // passes through untouched. RM-1070: through the shared dispatcher,
  // which gives one press to the topmost open layer.
  const shown = () => Array.from(
    document.querySelectorAll(".draft-elo-contributions")
  ).filter((o) => getComputedStyle(o).display !== "none");
  registerEscapeLayer({
    name: "draft-elo-contributions",
    el: () => shown()[0] || null,
    isOpen: () => shown().length > 0,
    close: () => shown().forEach((o) => {
      o.style.display = "none";
      // Clear the inline override on mouseleave of the parent chip so
      // the next hover cycle reveals the overlay again. one-shot.
      const chip = o.closest(".draft-elo-chip");
      if (chip) {
        const clear = () => {
          o.style.display = "";
          chip.removeEventListener("mouseleave", clear);
        };
        chip.addEventListener("mouseleave", clear);
      }
    }),
  });
}

export const __test = {
  _cacheKey,
  _signature,
  _wrBand,
  _sampleBand,
  _DE_TTL_MS,
  _contribRow,
  _renderOverlay,
};
