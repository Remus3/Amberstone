// web/js/panels/ds_champ_display_name.test.mjs
//
// S144-U-431: the DS "DPS scaling" sweep card's tooltip / aria-label and the
// DS profile card's header name the champion by its DDragon DISPLAY name
// ("MonkeyKing" -> "Wukong", "Kaisa" -> "Kai'Sa"), the way the champ-select
// cards do since S144-U-318 (champDisplayName), instead of the route slug.
//
// MEASURED on the prior modules (this file, red):
//   - the sweep tooltip read "MonkeyKing DPS vs enemy armor 0-120: ...";
//   - the profile header read "MonkeyKing".
//
// Rules pinned here: a slug the index holds reads its display name; a slug
// it does not hold keeps the slug; no champion keeps the bare "DPS" / an
// empty header; the display name is escaped; the readers dsSweepView /
// dsProfileView still carry the slug (a key, never a display name); and a
// champion index that lands after the first paint repaints the name (the
// display name keys the repaint, not only the view).

import test from "node:test";
import assert from "node:assert";

import { CHAMPS } from "../lib/items_index.js";
import { renderDsSweep, dsSweepView, _resetDsSweep } from "./ds_sweep.js";
import { renderDsProfile, dsProfileView, _resetDsProfile } from "./ds_profile.js";

const NAMES = { MonkeyKing: "Wukong", Kaisa: "Kai'Sa", Nunu: "Nunu & Willump" };

function el(id) {
  return { id, hidden: true, innerHTML: "", dataset: {}, clientWidth: 320 };
}

function withNames(names, fn) {
  const saved = CHAMPS.nameById;
  CHAMPS.nameById = names;
  try { return fn(); } finally { CHAMPS.nameById = saved; }
}

const POINTS = [{ x: 0, dps: 812.4 }, { x: 60, dps: 604.1 }, { x: 120, dps: 486.9 }];

function sweep(champion) {
  return { ok: true, champion, axis: "target_armor", points: POINTS };
}

function prof(champion) {
  return { ok: true, champion, mode: "SR",
           axes: [{ label: "Burst", pct: 72, tier: "high", detail: "Q combo" }] };
}

function aria(html) {
  const m = /aria-label="([^"]*)"/.exec(html);
  return m ? m[1] : null;
}

function title(html) {
  const m = /<title>([^<]*)<\/title>/.exec(html);
  return m ? m[1] : null;
}

function headSub(html) {
  const m = /<span class="dsp-head-sub">([^<]*)<\/span>/.exec(html);
  return m ? m[1] : null;
}

test("sweep tooltip names a champion by its display name", () => {
  withNames(NAMES, () => {
    _resetDsSweep();
    const b = el("csv-sugg-ds-sweep");
    renderDsSweep(b, sweep("MonkeyKing"));
    assert.equal(aria(b.innerHTML), "Wukong DPS vs enemy armor 0-120: 812 down to 487");
    assert.equal(title(b.innerHTML), "Wukong DPS vs enemy armor 0-120: 812 down to 487");
    assert.ok(!b.innerHTML.includes("MonkeyKing"), b.innerHTML);
  });
});

test("sweep tooltip keeps a slug the index does not hold, and no champion stays bare", () => {
  withNames(NAMES, () => {
    _resetDsSweep();
    const b = el("csv-sugg-ds-sweep");
    renderDsSweep(b, sweep("Zyxwv"));
    assert.equal(aria(b.innerHTML), "Zyxwv DPS vs enemy armor 0-120: 812 down to 487");
    _resetDsSweep();
    const c = el("csv-sugg-ds-sweep");
    renderDsSweep(c, sweep(""));
    assert.equal(aria(c.innerHTML), "DPS vs enemy armor 0-120: 812 down to 487");
  });
});

test("sweep tooltip escapes the display name", () => {
  withNames(NAMES, () => {
    _resetDsSweep();
    const b = el("csv-sugg-ds-sweep");
    renderDsSweep(b, sweep("Nunu"));
    assert.equal(aria(b.innerHTML), "Nunu &amp; Willump DPS vs enemy armor 0-120: 812 down to 487");
  });
});

test("sweep reader still carries the slug, not the display name", () => {
  withNames(NAMES, () => {
    assert.equal(dsSweepView(sweep("MonkeyKing")).champ, "MonkeyKing");
  });
});

test("sweep repaints the name when the champion index lands after the first paint", () => {
  _resetDsSweep();
  const b = el("csv-sugg-ds-sweep");
  withNames({}, () => renderDsSweep(b, sweep("Kaisa")));
  assert.equal(aria(b.innerHTML), "Kaisa DPS vs enemy armor 0-120: 812 down to 487");
  withNames(NAMES, () => renderDsSweep(b, sweep("Kaisa")));
  assert.equal(aria(b.innerHTML), "Kai'Sa DPS vs enemy armor 0-120: 812 down to 487");
  // Same payload, same names: no rebuild.
  b.innerHTML = "UNTOUCHED";
  withNames(NAMES, () => renderDsSweep(b, sweep("Kaisa")));
  assert.equal(b.innerHTML, "UNTOUCHED");
});

test("profile header names a champion by its display name", () => {
  withNames(NAMES, () => {
    _resetDsProfile();
    const b = el("csv-sugg-ds-profile");
    renderDsProfile(b, prof("MonkeyKing"));
    assert.equal(headSub(b.innerHTML), "Wukong");
    assert.ok(!b.innerHTML.includes("MonkeyKing"), b.innerHTML);
  });
});

test("profile header keeps an unknown slug, escapes the name, and stays empty with no champion", () => {
  withNames(NAMES, () => {
    _resetDsProfile();
    const b = el("csv-sugg-ds-profile");
    renderDsProfile(b, prof("Zyxwv"));
    assert.equal(headSub(b.innerHTML), "Zyxwv");
    _resetDsProfile();
    const c = el("csv-sugg-ds-profile");
    renderDsProfile(c, prof("Nunu"));
    assert.equal(headSub(c.innerHTML), "Nunu &amp; Willump");
    _resetDsProfile();
    const d = el("csv-sugg-ds-profile");
    renderDsProfile(d, prof(null));
    assert.equal(headSub(d.innerHTML), "");
  });
});

test("profile reader still carries the slug, not the display name", () => {
  withNames(NAMES, () => {
    assert.equal(dsProfileView(prof("MonkeyKing")).champ, "MonkeyKing");
  });
});

test("profile repaints the name when the champion index lands after the first paint", () => {
  _resetDsProfile();
  const b = el("csv-sugg-ds-profile");
  withNames({}, () => renderDsProfile(b, prof("MonkeyKing")));
  assert.equal(headSub(b.innerHTML), "MonkeyKing");
  withNames(NAMES, () => renderDsProfile(b, prof("MonkeyKing")));
  assert.equal(headSub(b.innerHTML), "Wukong");
  b.innerHTML = "UNTOUCHED";
  withNames(NAMES, () => renderDsProfile(b, prof("MonkeyKing")));
  assert.equal(b.innerHTML, "UNTOUCHED");
});
