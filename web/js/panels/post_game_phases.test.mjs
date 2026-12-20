// web/js/panels/post_game_phases.test.mjs
//
// S144-T-1830..1835: lane-8 true audit of the Post Game Review
// "phases that mattered" strip (web/js/panels/post_game_phases.js). Before
// this file nothing executed the panel: no test imported it. Findings pinned
// here, each through the public API (renderPhases / fetchAndRenderPhases /
// clearPhases) so the test reads what the operator would see:
//   1830  a fetch that resolved AFTER clearPhases() (a mode switch to a
//         non-SR match) or after a newer fetchAndRenderPhases() call drew the
//         stale match's phases over the newer state; a non-2xx answer was
//         parsed and drawn as if it were a payload.
//   1831  a non-array top_phases (a string, an object) or a null row threw a
//         TypeError AFTER the wrap was un-hidden, so one bad row cost all
//         three, and a direct renderPhases() call raised; a non-string type
//         printed "[object Object]".
//   1832  a null / blank / missing probability printed "0%" or "NaN%" and an
//         out-of-range one printed "150%".
//   1833  a non-finite game_time printed "Infinity:NaN", an infinite wpa
//         printed "+Infinity%", and a tiny negative wpa printed "-0.0%".
//   1834  an actor team that is not 100 / 200 read as "Enemy", and an
//         operator team that is not 100 / 200 made every row "Enemy".
//   1835  the footer printed "[object Object] events analyzed" for a junk
//         event_count, and "n=?" on every trained-model render (the route
//         never sends n_samples).
//
// ASCII only. Run with `node --test` (gated by tests/test_web_panels_node_suite.py).

import test from "node:test";
import assert from "node:assert";

function _esc(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function installDom() {
  const wrap = { id: "lm-wpa-wrap", hidden: true };
  const list = { id: "lm-wpa-list", innerHTML: "" };
  const foot = { id: "lm-wpa-foot", textContent: "" };
  const byId = { "lm-wpa-wrap": wrap, "lm-wpa-list": list, "lm-wpa-foot": foot };
  const saved = globalThis.document;
  globalThis.document = {
    getElementById: (id) => byId[id] || null,
    createElement: () => {
      let html = "";
      return {
        set textContent(v) {
          html = _esc(v);
        },
        get innerHTML() {
          return html;
        },
      };
    },
  };
  return { wrap, list, foot, restore: () => (globalThis.document = saved) };
}

// Deferred fetch stub: each call returns a promise the test settles by hand.
function installFetch() {
  const calls = [];
  const saved = globalThis.fetch;
  globalThis.fetch = (url) =>
    new Promise((resolve, reject) => {
      calls.push({ url, resolve, reject });
    });
  return { calls, restore: () => (globalThis.fetch = saved) };
}

function resp(body, ok = true) {
  return { ok, status: ok ? 200 : 500, json: () => Promise.resolve(body) };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

function quietWarn() {
  const saved = console.warn;
  console.warn = () => {};
  return () => (console.warn = saved);
}

const { renderPhases, fetchAndRenderPhases, clearPhases } = await import(
  "./post_game_phases.js"
);

function phase(extra = {}) {
  return {
    game_time: 754,
    type: "CHAMPION_KILL",
    wpa: 0.1234,
    prob_before: 0.5,
    prob_after: 0.6234,
    actor_team: 100,
    subtype: null,
    ...extra,
  };
}

function payload(rows, extra = {}) {
  return { ok: true, top_phases: rows, event_count: 48, model: "fallback", ...extra };
}

function rowsOf(list) {
  return (list.innerHTML.match(/<li /g) || []).length;
}

function spanText(html, cls) {
  const m = new RegExp(`<span class="${cls}">([^<]*)</span>`).exec(html);
  return m ? m[1] : null;
}

function render(p, team = 100) {
  const dom = installDom();
  try {
    renderPhases(p, team);
    return { wrap: dom.wrap, list: dom.list, foot: dom.foot };
  } finally {
    dom.restore();
  }
}

// ---------------------------------------------------------------- characterization

test("characterization: a clean phase renders its clock, label, wpa, prob and side", () => {
  const { wrap, list, foot } = render(payload([phase()]), 100);
  assert.strictEqual(wrap.hidden, false);
  assert.strictEqual(rowsOf(list), 1);
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-clock"), "12:34");
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-label"), "Kill");
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-wpa"), "+12%");
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-prob"), "50% -&gt; 62%");
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-side"), "Ally");
  assert.ok(list.innerHTML.includes('data-sign="pos"'));
  assert.strictEqual(foot.textContent, "48 events analyzed - fallback estimator");
});

test("characterization: team 200 flips the visual sign and labels a team-100 actor Enemy", () => {
  const { list } = render(payload([phase()]), 200);
  assert.ok(list.innerHTML.includes('data-sign="neg"'));
  assert.ok(list.innerHTML.includes('data-side="enemy"'));
});

test("characterization: ok=false or empty phases hides the wrap and clears the list", () => {
  for (const p of [{ ok: false }, payload([]), null, undefined]) {
    const { wrap, list } = render(p);
    assert.strictEqual(wrap.hidden, true);
    assert.strictEqual(list.innerHTML, "");
  }
});

test("characterization: building and dragon subtypes keep their labels", () => {
  const { list } = render(
    payload([
      phase({ type: "BUILDING_KILL", subtype: "INHIBITOR_BUILDING" }),
      phase({ type: "BUILDING_KILL", subtype: "TOWER_BUILDING" }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: "FIRE_DRAGON" }),
    ]),
  );
  const labels = [...list.innerHTML.matchAll(/lm-wpa-label">([^<]*)</g)].map((m) => m[1]);
  assert.deepStrictEqual(labels, ["Inhibitor", "Tower", "Dragon"]);
});

test("S144-T-1831: an elite kill names its monster when the subtype carries it, Atakhan included", () => {
  const { list } = render(
    payload([
      phase({ type: "ELITE_MONSTER_KILL", subtype: "BARON_NASHOR" }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: "RIFTHERALD" }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: "HORDE" }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: "ATAKHAN" }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: null }),
      phase({ type: "ELITE_MONSTER_KILL", subtype: 7 }),
    ]),
  );
  const labels = [...list.innerHTML.matchAll(/lm-wpa-label">([^<]*)</g)].map((m) => m[1]);
  assert.deepStrictEqual(labels, ["Baron", "Herald", "Grubs", "Atakhan", "Objective", "Objective"]);
});

test("characterization: a label from the payload is escaped", () => {
  const { list } = render(payload([phase({ type: "<img src=x onerror=1>" })]));
  assert.ok(!list.innerHTML.includes("<img"), list.innerHTML);
});

// ---------------------------------------------------------------- S144-T-1830

test("S144-T-1830: a fetch resolving after clearPhases() never redraws the panel", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    fetchAndRenderPhases("NA1_1", 100);
    clearPhases();
    f.calls[0].resolve(resp(payload([phase()])));
    await flush();
    assert.strictEqual(dom.wrap.hidden, true);
    assert.strictEqual(dom.list.innerHTML, "");
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-1830: an older fetch resolving last never overwrites the newer match", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    fetchAndRenderPhases("NA1_1", 100);
    fetchAndRenderPhases("NA1_2", 100);
    f.calls[1].resolve(resp(payload([phase({ type: "BUILDING_KILL", subtype: "TOWER_BUILDING" })])));
    await flush();
    f.calls[0].resolve(resp(payload([phase()])));
    await flush();
    assert.strictEqual(spanText(dom.list.innerHTML, "lm-wpa-label"), "Tower");
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-1830: an older fetch FAILING last never hides the newer match", async () => {
  const dom = installDom();
  const f = installFetch();
  const unwarn = quietWarn();
  try {
    fetchAndRenderPhases("NA1_1", 100);
    fetchAndRenderPhases("NA1_2", 100);
    f.calls[1].resolve(resp(payload([phase()])));
    await flush();
    f.calls[0].reject(new Error("net down"));
    await flush();
    assert.strictEqual(dom.wrap.hidden, false);
    assert.strictEqual(rowsOf(dom.list), 1);
  } finally {
    unwarn();
    f.restore();
    dom.restore();
  }
});

test("S144-T-1830: a non-2xx answer is a failure, never drawn as a payload", async () => {
  const dom = installDom();
  const f = installFetch();
  const unwarn = quietWarn();
  try {
    fetchAndRenderPhases("NA1_1", 100);
    f.calls[0].resolve(resp(payload([phase()]), false));
    await flush();
    assert.strictEqual(dom.wrap.hidden, true);
    assert.strictEqual(dom.list.innerHTML, "");
  } finally {
    unwarn();
    f.restore();
    dom.restore();
  }
});

test("S144-T-1830: an empty match id clears and voids an in-flight fetch", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    fetchAndRenderPhases("NA1_1", 100);
    fetchAndRenderPhases("", 100);
    f.calls[0].resolve(resp(payload([phase()])));
    await flush();
    assert.strictEqual(dom.wrap.hidden, true);
    assert.strictEqual(f.calls.length, 1);
  } finally {
    f.restore();
    dom.restore();
  }
});

// ---------------------------------------------------------------- S144-T-1831

test("S144-T-1831: a non-array top_phases hides the panel and never raises", () => {
  for (const tp of ["abc", { length: 2 }, 7, true]) {
    let out;
    assert.doesNotThrow(() => {
      out = render({ ok: true, top_phases: tp, event_count: 3 });
    }, `top_phases=${JSON.stringify(tp)}`);
    assert.strictEqual(out.wrap.hidden, true);
    assert.strictEqual(out.list.innerHTML, "");
  }
});

test("S144-T-1831: a null or non-object row is skipped, the good rows still render", () => {
  let out;
  assert.doesNotThrow(() => {
    out = render(payload([null, phase(), "x", 5, phase({ wpa: -0.2 })]));
  });
  assert.strictEqual(out.wrap.hidden, false);
  assert.strictEqual(rowsOf(out.list), 2);
  assert.ok(out.list.innerHTML.includes(">#1<") && out.list.innerHTML.includes(">#2<"));
});

test("S144-T-1831: only bad rows hides the panel instead of showing an empty list", () => {
  const out = render(payload([null, "x"]));
  assert.strictEqual(out.wrap.hidden, true);
  assert.strictEqual(out.list.innerHTML, "");
});

test("S144-T-1831: a non-string event type reads as Event, never [object Object]", () => {
  const { list } = render(payload([phase({ type: { a: 1 } })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-label"), "Event");
});

// ---------------------------------------------------------------- S144-T-1832

test("S144-T-1832: a null / blank / missing probability reads as unknown, never 0% or NaN%", () => {
  for (const v of [null, "", undefined, "abc", true, Infinity]) {
    const { list } = render(payload([phase({ prob_before: v, prob_after: v })]));
    const prob = spanText(list.innerHTML, "lm-wpa-prob");
    assert.ok(!/0%|NaN|Infinity|100%/.test(prob), `prob=${String(v)} -> ${prob}`);
    assert.strictEqual(prob, "? -&gt; ?");
  }
});

test("S144-T-1832: an out-of-range probability is clamped into 0..100%", () => {
  const { list } = render(payload([phase({ prob_before: -0.4, prob_after: 1.5 })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-prob"), "0% -&gt; 100%");
});

test("S144-T-1832: a numeric-string probability still renders", () => {
  const { list } = render(payload([phase({ prob_before: "0.25", prob_after: "0.75" })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-prob"), "25% -&gt; 75%");
});

// ---------------------------------------------------------------- S144-T-1833

test("S144-T-1833: a non-finite or junk game_time prints the no-data clock, never Infinity:NaN", () => {
  for (const v of [Infinity, -Infinity, NaN, "late", null, {}]) {
    const { list } = render(payload([phase({ game_time: v })]));
    assert.strictEqual(spanText(list.innerHTML, "lm-wpa-clock"), "-", `game_time=${String(v)}`);
  }
});

test("S144-T-1833: a zero game_time is a real 0:00, not the no-data clock", () => {
  const { list } = render(payload([phase({ game_time: 0 })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-clock"), "0:00");
});

test("S144-T-1833: an infinite wpa never prints Infinity", () => {
  const { list } = render(payload([phase({ wpa: Infinity })]));
  const wpa = spanText(list.innerHTML, "lm-wpa-wpa");
  assert.ok(!/Infinity|NaN/.test(wpa), wpa);
  assert.ok(list.innerHTML.includes('data-sign="zero"'), list.innerHTML);
});

test("S144-T-1833: a wpa that rounds to zero prints 0.0% with no sign and a zero tint", () => {
  for (const v of [-0.0004, 0.0004]) {
    const { list } = render(payload([phase({ wpa: v })]));
    assert.strictEqual(spanText(list.innerHTML, "lm-wpa-wpa"), "0.0%", `wpa=${v}`);
    assert.ok(list.innerHTML.includes('data-sign="zero"'), `wpa=${v}`);
  }
});

test("S144-T-1833: a wpa just under 10% that rounds up drops the decimal like 10%", () => {
  const { list } = render(payload([phase({ wpa: 0.0996 })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-wpa"), "+10%");
});

test("S144-T-1833: a numeric-string wpa keeps its sign and tint", () => {
  const { list } = render(payload([phase({ wpa: "-0.05" })]));
  assert.strictEqual(spanText(list.innerHTML, "lm-wpa-wpa"), "-5.0%");
  assert.ok(list.innerHTML.includes('data-sign="neg"'));
});

// ---------------------------------------------------------------- S144-T-1834

test("S144-T-1834: an actor team that is not 100 / 200 reads as neutral, never Enemy", () => {
  for (const v of ["abc", 300, -1, {}, "0"]) {
    const { list } = render(payload([phase({ actor_team: v })]), 100);
    assert.ok(list.innerHTML.includes('data-side="neutral"'), `actor_team=${String(v)}`);
    assert.strictEqual(spanText(list.innerHTML, "lm-wpa-side"), "");
  }
});

test("S144-T-1834: an operator team that is not 100 / 200 labels nothing and flips nothing", () => {
  for (const team of [150, "x", 0, null]) {
    const { list } = render(payload([phase({ actor_team: 200, wpa: 0.2 })]), team);
    assert.ok(list.innerHTML.includes('data-side="neutral"'), `team=${String(team)}`);
    assert.ok(list.innerHTML.includes('data-sign="pos"'), `team=${String(team)}`);
  }
});

test("S144-T-1834: a string operator team '200' labels and flips like 200", () => {
  const { list } = render(payload([phase({ actor_team: "200", wpa: 0.2 })]), "200");
  assert.ok(list.innerHTML.includes('data-side="ally"'));
  assert.ok(list.innerHTML.includes('data-sign="neg"'));
});

// ---------------------------------------------------------------- S144-T-1835

test("S144-T-1835: a junk event_count never prints [object Object] or a negative count", () => {
  for (const v of [{ a: 1 }, -3, 2.5, "lots", Infinity]) {
    const { foot } = render(payload([phase()], { event_count: v }));
    assert.strictEqual(foot.textContent, "? events analyzed - fallback estimator", `event_count=${String(v)}`);
  }
});

test("S144-T-1835: a missing event_count falls back to the events list length", () => {
  const { foot } = render(payload([phase()], { event_count: undefined, events: [1, 2, 3] }));
  assert.strictEqual(foot.textContent, "3 events analyzed - fallback estimator");
});

test("S144-T-1835: a trained model without n_samples never prints n=?", () => {
  const { foot } = render(payload([phase()], { model: "trained", model_version: 1 }));
  assert.strictEqual(foot.textContent, "48 events analyzed - model v1");
});

test("S144-T-1835: a trained model with n_samples still prints it", () => {
  const { foot } = render(payload([phase()], { model: "trained", model_version: 2, n_samples: 1200 }));
  assert.strictEqual(foot.textContent, "48 events analyzed - model v2 (n=1200)");
});

// ---------------------------------------------------------------- S144-T-3080
// The route's wpa and probabilities are the team-100 win chance. On a team-200
// game only the colour was flipped, so a swing against the operator read
// "+12%", "50% -> 62%" in red, against the win-prob graph next to it.

test("S144-T-3080: on team 200 the wpa and both probabilities read as the operator's own", () => {
  for (const team of [200, "200"]) {
    const { list } = render(payload([phase(), phase({ wpa: -0.05, prob_before: 0.45, prob_after: 0.4 })]), team);
    const wpa = [...list.innerHTML.matchAll(/lm-wpa-wpa">([^<]*)</g)].map((m) => m[1]);
    const prob = [...list.innerHTML.matchAll(/lm-wpa-prob">([^<]*)</g)].map((m) => m[1]);
    const sign = [...list.innerHTML.matchAll(/data-sign="([^"]*)"/g)].map((m) => m[1]);
    assert.deepStrictEqual(wpa, ["-12%", "+5.0%"]);
    assert.deepStrictEqual(prob, ["50% -&gt; 38%", "55% -&gt; 60%"]);
    assert.deepStrictEqual(sign, ["neg", "pos"]);
  }
});

test("S144-T-3080: on team 200 unknown, zero and out-of-range numbers keep their contract", () => {
  const { list } = render(
    payload([
      phase({ wpa: null, prob_before: null, prob_after: "" }),
      phase({ wpa: 0.0004, prob_before: -0.4, prob_after: 1.5 }),
    ]),
    200,
  );
  const wpa = [...list.innerHTML.matchAll(/lm-wpa-wpa">([^<]*)</g)].map((m) => m[1]);
  const prob = [...list.innerHTML.matchAll(/lm-wpa-prob">([^<]*)</g)].map((m) => m[1]);
  assert.deepStrictEqual(wpa, ["?", "0.0%"]);
  assert.deepStrictEqual(prob, ["? -&gt; ?", "100% -&gt; 0%"]);
});

// ---------------------------------------------------------------- S144-T-3081

test("S144-T-3081: with no known operator side the footer says whose win chance it is", () => {
  for (const team of [0, null, 150, "x"]) {
    const { list, foot } = render(payload([phase()]), team);
    assert.strictEqual(spanText(list.innerHTML, "lm-wpa-prob"), "50% -&gt; 62%");
    assert.strictEqual(foot.textContent, "48 events analyzed - fallback estimator - blue side win chance");
  }
  for (const team of [100, 200]) {
    const { foot } = render(payload([phase()]), team);
    assert.strictEqual(foot.textContent, "48 events analyzed - fallback estimator");
  }
});

// ---------------------------------------------------------------- S144-U-1028

test("S144-U-1028: one event reads '1 event analyzed', never '1 events analyzed'", () => {
  for (const [n, words] of [[1, "1 event analyzed"], [2, "2 events analyzed"], [null, "? events analyzed"]]) {
    const { foot } = render(payload([phase()], { event_count: n }), 100);
    assert.strictEqual(foot.textContent, `${words} - fallback estimator`);
  }
});
