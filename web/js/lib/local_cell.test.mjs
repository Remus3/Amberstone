// web/js/lib/local_cell.test.mjs
//
// S144-T-1714: the browser matched cs.my_team rows against cs.local_cell with
// a bare `p.cellId === cs.local_cell`, so the server's -1 "no local cell"
// sentinel adopted a cell -1 row as the operator, and an absent local_cell
// adopted a row with no cellId. Three sites shared that root cause:
// champ_select.js _csvResolveRole (role chip), the champ_select.js item-168
// summoner-spell lookup, and ds_matchup.js _myRole (headline lane). All three
// now resolve the cell through lib/local_cell.js findLocalCell.
//
// champ_select.js is not importable in node (it pulls the whole view graph),
// so - as the repo's other champ_select guards do - _csvResolveRole is
// extracted from the source by balanced braces and run against the real
// helper. The item-168 lookup sits mid-way through a large render function,
// so it is pinned by the source guard at the end instead. Run with
// `node --test`. ASCII only.

import test from "node:test";
import assert from "node:assert";
import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

import { localCellId, findLocalCell } from "./local_cell.js";
import { queueIdOf, queueName } from "./queue_names.js";
import { CS_ADAPT_MODE } from "./cs_adaptation.js";
import { __test as dsm } from "../panels/ds_matchup.js";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const WEB_JS = path.resolve(HERE, "..");
const CS_SRC = readFileSync(path.join(WEB_JS, "panels", "champ_select.js"), "utf8");

function fnSpan(name) {
  const i = CS_SRC.indexOf(`function ${name}(`);
  assert.ok(i >= 0, `${name} not found in champ_select.js`);
  const j = CS_SRC.indexOf("{", CS_SRC.indexOf(")", i));
  let depth = 0;
  for (let k = j; k < CS_SRC.length; k++) {
    const c = CS_SRC[k];
    if (c === "{") depth++;
    else if (c === "}") { depth--; if (depth === 0) return CS_SRC.slice(i, k + 1); }
  }
  throw new Error(`unbalanced ${name}`);
}

function constSpan(name) {
  const i = CS_SRC.indexOf(`const ${name} = `);
  assert.ok(i >= 0, `${name} not found in champ_select.js`);
  return CS_SRC.slice(i, CS_SRC.indexOf("};", i) + 2);
}

// S144-U-754: _csvResolveRole reads its row value through _csvStr since
// S144-U-712, so the extracted resolver carries that helper too.
// S144-U-935: since S144-U-905 it reads the queue family through
// _csvQueueFamily (queueIdOf over CS_ADAPT_MODE) and the Mayhem badge through
// queueName, so the extracted resolver carries that helper and is handed the
// REAL table and name helpers champ_select.js imports - never a stub table.
const csvResolveRole = new Function(
  "findLocalCell", "queueIdOf", "queueName", "CS_ADAPT_MODE",
  constSpan("_ROLE_FROM_LCU") + "\n" + fnSpan("_csvStr") + "\n" +
  fnSpan("_csvQueueFamily") + "\n" + fnSpan("_csvResolveRole") +
  "\nreturn _csvResolveRole;")(findLocalCell, queueIdOf, queueName, CS_ADAPT_MODE);

// The -1 sentinel next to a real cell -1 row: the row must NOT be adopted.
const SENTINEL_CS = {
  queue_id: 420,
  local_cell: -1,
  my_team: [
    { cellId: -1, assignedPosition: "top" },
    { cellId: 1, assignedPosition: "jungle" },
  ],
};

// No local_cell at all next to a row with no cellId.
const ABSENT_CS = {
  queue_id: 420,
  my_team: [{ assignedPosition: "middle" }],
};

const REAL_CS = {
  queue_id: 420,
  local_cell: 0,
  my_team: [
    { cellId: 0, assignedPosition: "top" },
    { cellId: 1, assignedPosition: "jungle" },
  ],
};

// -- the helper ------------------------------------------------------------

test("localCellId accepts only a non-negative integer cell id", () => {
  assert.strictEqual(localCellId({ local_cell: 0 }), 0);
  assert.strictEqual(localCellId({ local_cell: 4 }), 4);
  for (const bad of [-1, -2, null, undefined, "0", "3", true, false, 1.5,
    Number.NaN, Infinity, [], {}]) {
    assert.strictEqual(localCellId({ local_cell: bad }), null, String(bad));
  }
  assert.strictEqual(localCellId(null), null);
  assert.strictEqual(localCellId(undefined), null);
});

test("findLocalCell matches no row for the -1 sentinel or an absent cell", () => {
  assert.strictEqual(findLocalCell(SENTINEL_CS), null);
  assert.strictEqual(findLocalCell(ABSENT_CS), null);
  assert.strictEqual(findLocalCell({ local_cell: null, my_team: [{ cellId: null }] }), null);
  assert.strictEqual(findLocalCell(null), null);
});

test("findLocalCell returns the real local row, cell 0 included", () => {
  assert.strictEqual(findLocalCell(REAL_CS), REAL_CS.my_team[0]);
  assert.strictEqual(findLocalCell({ ...REAL_CS, local_cell: 1 }), REAL_CS.my_team[1]);
  // A string cellId is not the integer cell.
  assert.strictEqual(findLocalCell({ local_cell: 2, my_team: [{ cellId: "2" }] }), null);
});

test("findLocalCell tolerates a missing or non-array my_team and junk rows", () => {
  assert.strictEqual(findLocalCell({ local_cell: 0 }), null);
  assert.strictEqual(findLocalCell({ local_cell: 0, my_team: { cellId: 0 } }), null);
  const row = { cellId: 0 };
  assert.strictEqual(findLocalCell({ local_cell: 0, my_team: [null, 7, "x", row] }), row);
});

// -- champ_select.js _csvResolveRole ----------------------------------------

test("_csvResolveRole: the -1 sentinel does not adopt a cell -1 row's role", () => {
  assert.strictEqual(csvResolveRole(SENTINEL_CS), "-");
});

test("_csvResolveRole: an absent local_cell does not adopt a cell-less row", () => {
  assert.strictEqual(csvResolveRole(ABSENT_CS), "-");
});

test("_csvResolveRole: a real local cell still resolves its role", () => {
  assert.strictEqual(csvResolveRole(REAL_CS), "TOP");
  assert.strictEqual(csvResolveRole({ ...REAL_CS, local_cell: 1 }), "JNG");
  // Mode badges are untouched by the cell guard.
  assert.strictEqual(csvResolveRole({ ...SENTINEL_CS, queue_id: 2400 }), "MAYHEM");
  // S144-U-935: the family comes from the real table (S144-U-905), so an
  // ARAM-family queue outside the old 450 / 920 / 2400 list badges too.
  assert.strictEqual(csvResolveRole({ ...SENTINEL_CS, queue_id: 720 }), "ARAM");
  assert.strictEqual(csvResolveRole({ ...SENTINEL_CS, queue_id: 1700 }), "ARENA");
});

// -- ds_matchup.js _myRole ----------------------------------------------------

test("ds_matchup _myRole: the -1 sentinel does not adopt a cell -1 row's role", () => {
  assert.strictEqual(dsm._myRole(SENTINEL_CS), "");
});

test("ds_matchup _myRole: a real local cell and cs.my_position still resolve", () => {
  assert.strictEqual(dsm._myRole(REAL_CS), dsm._normRole("top"));
  assert.ok(dsm._myRole(REAL_CS));
  assert.strictEqual(dsm._myRole({ ...SENTINEL_CS, my_position: "bottom" }),
    dsm._normRole("bottom"));
});

// -- source guard: one resolver for the local cell ---------------------------

function walkJs(dir, out) {
  for (const ent of readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, ent.name);
    if (ent.isDirectory()) walkJs(p, out);
    else if (ent.name.endsWith(".js")) out.push(p);
  }
  return out;
}

test("only lib/local_cell.js reads cs.local_cell in web/js", () => {
  const files = walkJs(WEB_JS, []);
  // Anchor: the walk must see the modules this guard is about.
  const rel = files.map((f) => path.relative(WEB_JS, f).split(path.sep).join("/"));
  for (const must of ["lib/local_cell.js", "panels/champ_select.js", "panels/ds_matchup.js"]) {
    assert.ok(rel.includes(must), `walk missed ${must}`);
  }
  const offenders = [];
  files.forEach((f, idx) => {
    if (rel[idx] === "lib/local_cell.js") return;
    const src = readFileSync(f, "utf8");
    if (/\.local_cell\b/.test(src)) offenders.push(rel[idx]);
  });
  assert.deepStrictEqual(offenders, []);
});

test("the two panels resolve the local cell through findLocalCell", () => {
  const dsSrc = readFileSync(path.join(WEB_JS, "panels", "ds_matchup.js"), "utf8");
  for (const [name, src] of [["champ_select.js", CS_SRC], ["ds_matchup.js", dsSrc]]) {
    assert.match(src, /import\s*\{[^}]*\bfindLocalCell\b[^}]*\}\s*from\s*['"]\.\.\/lib\/local_cell\.js['"]/,
      `${name} does not import findLocalCell`);
  }
  // champ_select: the role chip and the item-168 summoner lookup.
  assert.ok((CS_SRC.match(/\bfindLocalCell\(cs\)/g) || []).length >= 2,
    "champ_select.js must resolve both local-cell sites through findLocalCell(cs)");
  assert.match(dsSrc, /\bfindLocalCell\(cs\)/);
});
