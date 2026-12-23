/* TFT-11 (RM-2240, S144-R-52): the round-by-round half of the TFT review.
 *
 * Added below the blocks last_match.js draws in the TFT card (#lm-tft, and the
 * archive's #hpgr-tft), never a second TFT review. Source: GET
 * /api/tft/match/<id> (dashboard/routes_tft.py build_match). `rounds_db` is the
 * per-round store's document and is null for a game nothing recorded during
 * play; its blocks then say so and no export is offered. Unit pairs come from
 * GET /api/tft/engine/pairs, which serves nothing while a game is live
 * (RM-892). Its order and its `insufficient` flag are the server's: a pair
 * under the floor is greyed with its game count, never hidden or re-ranked.
 */
import { releaseUnlessOk } from '../lib/helpers.js';
import { tftRounds } from '../lib/tft_rounds.js';

const _PAIRS_SHOWN = 8;
const _WARM_ASKS = 4;          // the server builds its table after the first ask
const _WARM_WAIT_MS = 5000;
const _NOT_RECORDED = "Not recorded for this game.";
const _VERDICTS = {
  win: ["Win", "1"], loss: ["Loss", "0"], draw: ["Draw", ""],
  pve_win: ["PvE win", "1"], pve_loss: ["PvE loss", "0"],
};
const _FIELDS = {
  final_board_units: "Final board units", final_board_stars: "Final board stars",
  final_board_items: "Final board items", final_level: "Final level",
  final_gold: "Final gold", placement: "Placement",
};
const _AGAINST = {
  earlier: "earlier than usual", later: "later than usual", same: "the usual",
  lower: "lower than usual", higher: "higher than usual",
};

function _isObj(v) {
  return !!v && typeof v === "object" && !Array.isArray(v);
}

function _rows(v) {
  return (Array.isArray(v) ? v : []).filter(_isObj);
}

function _num(v) {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function _text(v) {
  return typeof v === "string" ? v.trim() : "";
}

function _games(n) {
  return `${n} ${n === 1 ? "game" : "games"}`;
}

function _el(tag, cls, text) {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  if (text !== undefined) el.textContent = text;
  return el;
}

function _note(text) {
  return _el("p", "lm-tft-note", text);
}

function _section(host, key, title, ...kids) {
  const box = _el("section", "lm-tft-section tftpm-block");
  box.dataset.block = key;
  const head = _el("h3", "", title);
  head.id = `${host.id}-pm-${key}`;
  box.append(head, ...kids);
  // A list is named by the head of its own section (S144-U-773).
  kids.filter((k) => k.tagName === "OL" || k.tagName === "UL")
    .forEach((k) => k.setAttribute("aria-labelledby", head.id));
  return box;
}

/* -- rounds --------------------------------------------------------- */

// The rounds in play order as plain values; a field nothing read is null.
// One reading of HP for the whole game: after each round where that was read,
// else as each fight began (RM-2242: all a client-file recording holds).
function _roundsOf(doc) {
  const rows = tftRounds(doc && doc.rounds);
  const after = rows.some((r) => r.hpEnd);
  return rows.map((r) => ({ ...r, hp: after ? r.hpEnd : r.hpStart ?? r.hpEnd, after,
    verdict: Object.hasOwn(_VERDICTS, r.verdict) ? _VERDICTS[r.verdict] : null }));
}

function _timeline(host, rounds) {
  const known = rounds.filter((r) => r.verdict || r.hp !== null);
  if (!known.length) return _section(host, "timeline", "Round timeline", _note(_NOT_RECORDED));
  const ol = _el("ol", "tftpm-rounds");
  known.forEach((r) => {
    const li = _el("li", "tftpm-round");
    li.dataset.won = r.verdict ? r.verdict[1] : "";
    li.append(_el("span", "tftpm-round-label", r.label),
      _el("span", "tftpm-round-verdict", r.verdict ? r.verdict[0] : "-"),
      _el("span", "tftpm-round-hp", r.hp === null ? "HP -" : `HP ${r.hp}`));
    ol.append(li);
  });
  const starts = known.some((r) => r.hp !== null) && !known[0].after;
  return _section(host, "timeline", "Round timeline",
    ...(starts ? [_note("HP as each fight begins.")] : []), ol);
}

// One column per round, gold at the start of its planning; a level is written
// under the round it was first seen on.
function _econ(host, rounds) {
  const known = rounds.filter((r) => r.gold !== null);
  if (!known.length) return _section(host, "econ", "Gold and level", _note(_NOT_RECORDED));
  const top = Math.max(1, ...known.map((r) => r.gold));
  const ol = _el("ol", "tftpm-gold");
  let level = null;
  known.forEach((r) => {
    const up = r.level !== null && r.level !== level;
    if (up) level = r.level;
    const li = _el("li", "tftpm-gold-col");
    li.title = `${r.label}: ${r.gold} gold${r.level === null ? "" : `, level ${r.level}`}`;
    const bar = _el("span", "tftpm-gold-bar");
    bar.style.setProperty("--h", `${Math.max(0, Math.min(100, (100 * r.gold) / top))}%`);
    const plot = _el("span", "tftpm-gold-plot");
    plot.append(_el("span", "tftpm-gold-n", String(r.gold)), bar);
    li.append(plot, _el("span", "tftpm-round-label", r.label),
      _el("span", "tftpm-gold-level", up ? `L${r.level}` : ""));
    ol.append(li);
  });
  return _section(host, "econ", "Gold and level",
    _el("p", "tftpm-key", "Gold at the start of each round. L marks the round a level was reached."), ol);
}

/* -- milestones, reading accuracy, export --------------------------- */

function _milestoneName(key) {
  const [, kind, rest] = /^(level|gold_at|hp_at)_(.+)$/.exec(key) || [];
  if (kind === "level") return `Level ${rest}`;
  if (kind) return `${kind === "gold_at" ? "Gold" : "HP"} at ${rest}`;
  return { first_rolldown: "First rolldown", first_slam: "First item built" }[key] || key;
}

function _line(text, thin) {
  const li = _el("li", "tftpm-line", text);
  li.dataset.thin = thin ? "1" : "0";
  return li;
}

function _milestones(host, engine, hasRounds) {
  const title = "Milestones";
  const status = _isObj(engine) ? engine.status : "";
  if (!hasRounds) return _section(host, "milestones", title, _note(_NOT_RECORDED));
  if (status === "warming") return _section(host, "milestones", title, _note("Still being worked out."));
  const rows = _rows(engine && engine.milestones).filter((r) => _text(r.milestone));
  if (!rows.length) {
    return _section(host, "milestones", title,
      _note("No earlier top-four game of this comp to compare with."));
  }
  const ul = _el("ul", "tftpm-lines");
  rows.forEach((r) => {
    const games = _num(r.games);
    const count = games === null ? "" : `, ${_games(games)}`;
    ul.append(_line(`${_milestoneName(r.milestone)}: ${r.this_match} - `
      + `${_AGAINST[r.verdict] || "usual"} (${r.median}${count})`, r.insufficient === true));
  });
  const label = _text(engine.comp && engine.comp.label);
  return _section(host, "milestones", title,
    _el("p", "tftpm-key", `Next to your own top-four games${label ? ` of ${label}` : ""}.`), ul);
}

function _accuracy(host, doc) {
  const title = "Reading accuracy";
  const rows = _rows(doc && doc.accuracy)
    .filter((r) => Object.hasOwn(_FIELDS, r.field) && _num(r.n) > 0 && _num(r.correct) !== null);
  if (!rows.length) return _section(host, "accuracy", title, _note(_NOT_RECORDED));
  const ul = _el("ul", "tftpm-lines");
  rows.forEach((r) => {
    const read = _num(r.coverage) === null ? null : Math.round(r.coverage * r.n);
    ul.append(_line(`${_FIELDS[r.field]}: ${r.correct} right`
      + `${read === null ? "" : ` of ${read} read`}, ${r.n} in the game's own record`));
  });
  return _section(host, "accuracy", title, ul);
}

const _EXPORT_FAILED = {
  scrub_failed: "Not exported: the file would have held player data.",
  not_found: "Not exported: this game's rounds are no longer stored.",
};

function _export(host, id) {
  const btn = _el("button", "tftpm-export", "Export this game");
  btn.type = "button";
  const said = _el("p", "lm-tft-note", "Writes a copy without player names or ids.");
  said.setAttribute("role", "status");
  btn.addEventListener("click", () => {
    if (btn.disabled) return;
    btn.disabled = true;
    said.textContent = "Exporting...";
    fetch(`/api/tft/match/${encodeURIComponent(id)}/export`, {
      method: "POST", headers: { "Content-Type": "application/json" }, body: "{}",
    })
      .then((r) => r.json())
      .then((d) => {
        said.textContent = _isObj(d) && d.ok === true && _text(d.path)
          ? `Saved to ${d.path}` : (_EXPORT_FAILED[d && d.error] || "Not exported. Try again.");
      })
      .catch(() => { said.textContent = "Not exported. Try again."; })
      .finally(() => { btn.disabled = false; });
  });
  return _section(host, "export", "Export", btn, said);
}

/* -- unit pairs ----------------------------------------------------- */

function _pairLine(p, names) {
  const delta = _num(p.delta);
  const how = delta === null ? "no placement change known"
    : `${Math.abs(delta).toFixed(2)} places ${delta < 0 ? "better" : "worse"}`;
  return _line(`${names.get(p.self)} with ${names.get(p.partner)}: `
    + `${delta === 0 ? "no change" : how}, ${_games(_num(p.count) || 0)}`,
  p.insufficient === true);
}

/** The pairs of units that were both on this board, in the server's order. */
export function pairsOnBoard(body, board) {
  const names = new Map(_rows(board).filter((u) => _text(u.character_id))
    .map((u) => [u.character_id, _text(u.name) || u.character_id]));
  const pairs = _rows(body && body.pairs && body.pairs.pairs)
    .filter((p) => names.has(p.self) && names.has(p.partner));
  return { names, pairs };
}

function _pairs(host, body, board) {
  const title = "Unit pairs on this board";
  if (!_isObj(body)) return _section(host, "pairs", title, _note("Unit pairs did not load."));
  if (body.status === "warming") return _section(host, "pairs", title, _note("Still being worked out."));
  if (body.suppressed) {
    return _section(host, "pairs", title, _note("Shown after the game that is running now."));
  }
  const { names, pairs } = pairsOnBoard(body, board);
  if (!pairs.length) {
    return _section(host, "pairs", title, _note("No stored game has these units together yet."));
  }
  const list = (rows) => {
    const ul = _el("ul", "tftpm-lines");
    rows.forEach((p) => ul.append(_pairLine(p, names)));
    return ul;
  };
  const kids = [_el("p", "tftpm-key",
    "How the first unit placed with the second one, next to its own average, over the stored"
    + " lobbies. Greyed pairs have too few games to say."), list(pairs.slice(0, _PAIRS_SHOWN))];
  if (pairs.length > _PAIRS_SHOWN) {
    const rest = _el("details", "tftpm-more");
    const more = list(pairs.slice(_PAIRS_SHOWN));
    more.setAttribute("aria-label", "More unit pairs");
    rest.append(_el("summary", "", `${pairs.length - _PAIRS_SHOWN} more pairs`), more);
    kids.push(rest);
  }
  return _section(host, "pairs", title, ...kids);
}

/* -- the mount ------------------------------------------------------ */

// RM-2242: box -> {key: {sig, node}}. A re-ask rebuilds only the blocks whose
// data changed and never moves one that stays, so the focused control, an open
// pair list and a scrolled one keep their place.
const _drawn = new WeakMap();

function _paintBlocks(box, want) {
  const old = _drawn.get(box) || {};
  const now = {};
  want.forEach(([key, data, make]) => {
    const sig = JSON.stringify(data) || "";
    now[key] = old[key] && old[key].sig === sig ? old[key] : { sig, node: make() };
  });
  _drawn.set(box, now);
  const nodes = want.map(([key]) => now[key].node);
  if (!want.some(([key]) => now[key] === old[key])) {
    box.replaceChildren(...nodes);
    return;
  }
  [...box.children].filter((n) => !nodes.includes(n)).forEach((n) => n.remove());
  nodes.forEach((n, i) => {
    if (box.children[i] !== n) box.insertBefore(n, box.children[i] || null);
  });
}

/** Paint the blocks of one `/api/tft/match/<id>` payload into `box`. */
export function paintTftPostmatch(box, host, detail, pairs, board) {
  const doc = _isObj(detail.rounds_db) ? detail.rounds_db : null;
  const rounds = _roundsOf(doc);
  const want = [["timeline", rounds, () => _timeline(host, rounds)],
    ["econ", rounds, () => _econ(host, rounds)],
    ["milestones", [detail.engine, !!doc], () => _milestones(host, detail.engine, !!doc)],
    ["accuracy", doc, () => _accuracy(host, doc)]];
  if (pairs !== undefined) want.push(["pairs", [pairs, board], () => _pairs(host, pairs, board)]);
  if (doc && _text(detail.id)) {
    want.push(["export", detail.id, () => _export(host, detail.id)]);
  }
  _paintBlocks(box, want);
  const curve = host.querySelector('[data-note="hp"]');
  if (curve && rounds.some((r) => r.hp !== null)) {
    curve.textContent = rounds[0].after
      ? "The round timeline below shows HP after each round."
      : "The round timeline below shows HP as each fight begins.";
  }
}

let _held = null;              // {id, detail, pairs} of the last game painted

function _json(r) {
  releaseUnlessOk(r);
  return r && r.ok ? r.json() : null;
}

function _askPairs(setId) {
  if (!Number.isInteger(setId)) return Promise.resolve(undefined);
  return fetch(`/api/tft/engine/pairs?set=${setId}`, { cache: "no-store" }).then(_json);
}

function _warming(got) {
  return [got.detail.engine, got.pairs].some((x) => _isObj(x) && x.status === "warming");
}

// box -> its newest run of asks: a kept box has one, not one per repaint.
const _run = new WeakMap();

function _load(box, host, match, id, given, left, run) {
  const ask = given ? Promise.resolve(given)
    : fetch(`/api/tft/match/${encodeURIComponent(id)}`, { cache: "no-store" }).then(_json);
  return Promise.all([ask, _askPairs(match.set_number).catch(() => null)])
    .then(([detail, pairs]) => {
      if (!box.isConnected || _run.get(box) !== run) return;
      if (!_isObj(detail) || detail.found !== true) throw new Error("no such game");
      const got = { id, detail, pairs };
      // An unchanged answer leaves the open list and the focus where they are.
      if (!box.firstChild || JSON.stringify(got) !== JSON.stringify(_held)) {
        paintTftPostmatch(box, host, detail, pairs, match.board);
      }
      _held = got;
      if (left > 0 && _warming(got)) {
        setTimeout(() => {
          if (box.isConnected && _run.get(box) === run) {
            _load(box, host, match, id, null, left - 1, run);
          }
        }, _WARM_WAIT_MS);
      }
    })
    .catch(() => {
      if (box.isConnected && !box.firstChild) {
        box.replaceChildren(_note("The round-by-round part of this review did not load."));
      }
    });
}

/** Add the round-by-round blocks under a painted TFT card. `detail` is the
 *  `/api/tft/match/<id>` payload when the caller already has it. */
export function mountTftPostmatch(host, match, detail) {
  const id = _isObj(detail) ? _text(detail.id)
    : (Number.isInteger(match.game_id) && match.game_id > 0 ? String(match.game_id) : "");
  if (!id) return Promise.resolve();
  // last_match.js leaves the blocks of the same game in place on a repaint.
  let box = host.querySelector(".tftpm");
  if (!box) {
    box = _el("div", "tftpm");
    host.append(box);
  }
  box.dataset.game = id;
  const held = _held && _held.id === id ? _held : null;
  if (_isObj(detail)) _held = { id, detail, pairs: held ? held.pairs : undefined };
  if (_isObj(detail) || held) paintTftPostmatch(box, host, _held.detail, _held.pairs, match.board);
  const run = {};
  _run.set(box, run);
  return _load(box, host, match, id, detail || null, _WARM_ASKS, run);
}
