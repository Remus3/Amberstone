// web/js/panels/pgr_winprob.test.mjs
//
// S144-T-1824..1829: lane-8 true audit of the Post Game Review win-prob graph
// (web/js/panels/pgr_winprob.js). Before this file the panel had grep-only
// guards (tests/test_pgr_winprob_panel_dom.py); nothing executed its maths or
// its fetch path. Findings pinned here:
//   1824  a non-numeric or infinite game_time passed the `!= null` filter, so
//         Math.min / Math.max went NaN and EVERY point of the curve read
//         "NaN,NaN" (an empty chart under a live card header).
//   1825  a blank / boolean prob_after passed the same filter and Number("")
//         is 0, so the curve dived to 0% (100% for a team-200 player) at that
//         event; a top_phases row with prob_after null drew its dot at 0%.
//   1826  payload.event_count reached innerHTML unescaped and unchecked.
//   1827  operatorTeam "200" (a string) mirrored the curve (Number()) but the
//         header read "team-100 win probability" (strict ===): the label and
//         the plotted series disagreed.
//   1828  a fetch that resolved AFTER clearWinprob() (a mode switch to a
//         non-SR match) or after a newer renderPgrWinprob() call redrew the
//         stale match's graph over the newer state.
//   1829  a non-2xx answer was parsed and rendered as if it were a payload.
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
  const mount = { id: "pgr-winprob-mount", innerHTML: "", hidden: true };
  const saved = globalThis.document;
  globalThis.document = {
    body: { dataset: {} },
    getElementById: (id) => (id === "pgr-winprob-mount" ? mount : null),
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
  return { mount, restore: () => (globalThis.document = saved) };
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

// A baseline document for the pure-builder tests (the escaper may use the DOM);
// installDom() swaps in a mount-carrying one and restores this one.
installDom();

const { __test: W, renderWinprob, renderPgrWinprob, clearWinprob } = await import(
  "./pgr_winprob.js"
);

function ev(t, p, extra = {}) {
  return { game_time: t, prob_after: p, wpa: 0, type: "CHAMPION_KILL", ...extra };
}

function polyPoints(svg) {
  const m = /<polyline class="pwp-line" points="([^"]*)"/.exec(svg);
  assert.ok(m, "no polyline in svg");
  return m[1].trim().split(/\s+/).map((pair) => pair.split(",").map(Number));
}

const Y_TOP = 12;
const Y_BOT = 12 + (180 - 12 - 22);

// ---------------------------------------------------------------- characterization

test("characterization: a clean 3-event series draws 3 points, team-100 unmirrored", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev(600, 1.0), ev(1200, 0.0)], [], 100, []);
  const pts = polyPoints(svg);
  assert.strictEqual(pts.length, 3);
  assert.strictEqual(pts[1][1], Y_TOP); // prob 1.0 at the top
  assert.strictEqual(pts[2][1], Y_BOT); // prob 0.0 at the bottom
});

test("characterization: team 200 mirrors the curve about 50%", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev(600, 1.0)], [], 200, []);
  const pts = polyPoints(svg);
  assert.strictEqual(pts[1][1], Y_BOT);
});

test("characterization: fewer than 2 events renders nothing", () => {
  assert.strictEqual(W._svgHtml([ev(0, 0.5)], [], 100, []), "");
});

// ---------------------------------------------------------------- S144-U-1077

function areas(svg) {
  return [...svg.matchAll(/<polygon class="pwp-area pwp-area-(\w+)" points="([^"]*)"/g)]
    .map((m) => [m[1], m[2]]);
}

test("S144-U-1077: the fill is cut where the curve crosses 50%", () => {
  // Up to 100% at 10:00, down to 0% at 20:00: the crossing is at 15:00.
  const game = [ev(0, 0.5), ev(600, 1.0), ev(1200, 0.0)];
  const above = "40.0,85.0 40.0,85.0 314.0,12.0 451.0,85.0 588.0,85.0 588.0,85.0";
  const below = "40.0,85.0 40.0,85.0 314.0,85.0 451.0,85.0 588.0,158.0 588.0,85.0";
  assert.deepStrictEqual(areas(W._svgHtml(game, [], 100, [])),
    [["ally", above], ["enemy", below]]);
  // Team 200 sees the same game upside down, so the two parts trade minutes.
  assert.deepStrictEqual(areas(W._svgHtml(game, [], 200, [])),
    [["ally", below.replace("158.0", "12.0")],
     ["enemy", above.replace("12.0", "158.0")]]);
});

test("S144-U-1077: a side the curve never visits draws no fill", () => {
  const sides = (a, b) =>
    areas(W._svgHtml([ev(0, a), ev(600, b)], [], 100, [])).map((x) => x[0]);
  assert.deepStrictEqual(sides(0.5, 0.7), ["ally"]);
  assert.deepStrictEqual(sides(0.5, 0.3), ["enemy"]);
  assert.deepStrictEqual(sides(0.5, 0.5), []);
});

// ---------------------------------------------------------------- S144-T-1824

test("S144-T-1824: a non-numeric game_time never turns the curve into NaN", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev("abc", 0.6), ev(600, 0.7)], [], 100, []);
  assert.ok(!svg.includes("NaN"), svg);
  assert.strictEqual(polyPoints(svg).length, 2);
});

test("S144-T-1824: an infinite game_time is dropped, not plotted", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev(Infinity, 0.6), ev(600, 0.7)], [], 100, []);
  assert.ok(!svg.includes("NaN") && !svg.includes("Infinity"), svg);
  assert.strictEqual(polyPoints(svg).length, 2);
});

test("S144-T-1824: a top_phases row with a non-numeric game_time draws no NaN dot", () => {
  const svg = W._svgHtml(
    [ev(0, 0.5), ev(600, 0.7)],
    [{ game_time: "late", prob_after: 0.6, wpa: 0.1 }],
    100,
    [],
  );
  assert.ok(!svg.includes("NaN"), svg);
  assert.ok(!svg.includes("pwp-dot"), "the bad row must not draw a dot");
});

// ---------------------------------------------------------------- S144-T-1825

test("S144-T-1825: a blank prob_after is dropped, never read as 0%", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev(300, ""), ev(600, 0.7)], [], 100, []);
  const pts = polyPoints(svg);
  assert.strictEqual(pts.length, 2);
  assert.ok(pts.every(([, y]) => y < Y_BOT), "a point fell to 0%");
});

test("S144-T-1825: a boolean prob_after is dropped, never read as 0% or 100%", () => {
  const svg = W._svgHtml([ev(0, 0.5), ev(300, true), ev(400, false), ev(600, 0.7)], [], 100, []);
  assert.strictEqual(polyPoints(svg).length, 2);
});

test("S144-T-1825: a top_phases row without prob_after draws no dot at 0%", () => {
  const svg = W._svgHtml(
    [ev(0, 0.5), ev(600, 0.7)],
    [{ game_time: 300, prob_after: null, wpa: 0.2, type: "BUILDING_KILL" }],
    100,
    [],
  );
  assert.ok(!svg.includes("pwp-dot"), svg);
});

test("S144-T-1825: _myWinProb reads null / blank as unknown (0.5), never 0", () => {
  assert.strictEqual(W._myWinProb(null, 100), 0.5);
  assert.strictEqual(W._myWinProb("", 200), 0.5);
  assert.strictEqual(W._myWinProb(0.25, 200), 0.75);
});

test("S144-T-1825: one swing shared by top_phases and events draws one dot", () => {
  const svg = W._svgHtml(
    [ev(0, 0.5), ev("300", 0.8, { wpa: 0.2 }), ev(600, 0.7)],
    [{ game_time: 300, prob_after: 0.8, wpa: 0.2 }],
    100,
    [],
  );
  assert.strictEqual((svg.match(/<circle /g) || []).length, 1, svg);
});

test("S144-T-1825: two top_phases rows at one numeric time draw one dot", () => {
  const svg = W._svgHtml(
    [ev(0, 0.5), ev(600, 0.7)],
    [
      { game_time: 300, prob_after: 0.8, wpa: 0.2 },
      { game_time: "300", prob_after: 0.8, wpa: 0.2 },
    ],
    100,
    [],
  );
  assert.strictEqual((svg.match(/<circle /g) || []).length, 1, svg);
});

// ---------------------------------------------------------------- S144-T-1826

test("S144-T-1826: event_count markup never reaches innerHTML", () => {
  const dom = installDom();
  try {
    const html = W._cardHtml(
      { ok: true, events: [ev(0, 0.5), ev(600, 0.7)], event_count: "<img src=x onerror=1>" },
      100,
    );
    assert.ok(html, "card must still render");
    assert.ok(!html.includes("<img"), html);
    assert.ok(html.includes(" 2 events "), "falls back to the plotted event count");
  } finally {
    dom.restore();
  }
});

test("S144-T-1826: a numeric event_count is still shown", () => {
  const dom = installDom();
  try {
    const html = W._cardHtml({ ok: true, events: [ev(0, 0.5), ev(600, 0.7)], event_count: 48 }, 100);
    assert.ok(html.includes(" 48 events "), html);
  } finally {
    dom.restore();
  }
});

// ---------------------------------------------------------------- S144-T-1827

test("S144-T-1827: operatorTeam '200' labels the curve the way it is plotted", () => {
  const dom = installDom();
  try {
    const html = W._cardHtml({ ok: true, events: [ev(0, 0.5), ev(600, 0.9)] }, "200");
    assert.ok(html.includes("your win probability"), html);
    assert.ok(html.includes("pwp-sided"), html);
  } finally {
    dom.restore();
  }
});

test("S144-T-1827: an unknown side reads team-100 and is not mirrored", () => {
  const dom = installDom();
  try {
    const html = W._cardHtml({ ok: true, events: [ev(0, 0.5), ev(600, 0.9)] }, 300);
    assert.ok(html.includes("team-100 win probability"), html);
    assert.strictEqual(W._myWinProb(0.9, 300), 0.9);
  } finally {
    dom.restore();
  }
});

// ---------------------------------------------------------------- S144-T-1828 / 1829

const GOOD_A = { ok: true, events: [ev(0, 0.5), ev(600, 0.7)], event_count: 11 };
const GOOD_B = { ok: true, events: [ev(0, 0.5), ev(600, 0.3)], event_count: 22 };

test("S144-T-1828: a fetch resolving after clearWinprob() never redraws the graph", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    renderPgrWinprob("MATCH_A", 100);
    assert.strictEqual(f.calls.length, 1);
    clearWinprob();
    f.calls[0].resolve(resp(GOOD_A));
    await flush();
    assert.strictEqual(dom.mount.hidden, true);
    assert.strictEqual(dom.mount.innerHTML, "");
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-1828: an older fetch resolving last never overwrites the newer match", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    renderPgrWinprob("MATCH_A", 100);
    renderPgrWinprob("MATCH_B", 100);
    f.calls[1].resolve(resp(GOOD_B));
    await flush();
    assert.ok(dom.mount.innerHTML.includes(" 22 events "), dom.mount.innerHTML);
    f.calls[0].resolve(resp(GOOD_A));
    await flush();
    assert.ok(dom.mount.innerHTML.includes(" 22 events "), "stale MATCH_A redrew the panel");
    assert.strictEqual(dom.mount.hidden, false);
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-1828: an older fetch FAILING last never hides the newer match", async () => {
  const dom = installDom();
  const f = installFetch();
  const warn = console.warn;
  console.warn = () => {};
  try {
    renderPgrWinprob("MATCH_A", 100);
    renderPgrWinprob("MATCH_B", 100);
    f.calls[1].resolve(resp(GOOD_B));
    await flush();
    f.calls[0].reject(new Error("network"));
    await flush();
    assert.strictEqual(dom.mount.hidden, false);
    assert.ok(dom.mount.innerHTML.includes(" 22 events "));
  } finally {
    console.warn = warn;
    f.restore();
    dom.restore();
  }
});

test("S144-T-1828: the current fetch still renders (positive control)", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    renderPgrWinprob("MATCH_A", 100);
    assert.ok(f.calls[0].url.includes("match_id=MATCH_A"));
    f.calls[0].resolve(resp(GOOD_A));
    await flush();
    assert.strictEqual(dom.mount.hidden, false);
    assert.ok(dom.mount.innerHTML.includes("pwp-card"));
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-T-1829: a non-2xx answer is never rendered as a payload", async () => {
  const dom = installDom();
  const f = installFetch();
  try {
    renderPgrWinprob("MATCH_C", 100);
    f.calls[0].resolve(resp(GOOD_A, false));
    await flush();
    assert.strictEqual(dom.mount.hidden, true);
    assert.strictEqual(dom.mount.innerHTML, "");
  } finally {
    f.restore();
    dom.restore();
  }
});

test("S144-U-1089: a failed refresh keeps this match's graph, never another's", async () => {
  const dom = installDom();
  const f = installFetch();
  const warn = console.warn;
  console.warn = () => {};
  const failed = (status) => ({ ...resp(null, false), status });
  try {
    renderPgrWinprob("MATCH_D", 100);
    f.calls[0].resolve(resp(GOOD_A));
    await flush();
    const drawn = dom.mount.innerHTML;
    assert.ok(drawn.includes("pwp-card"));

    renderPgrWinprob("MATCH_D", 100);
    f.calls[1].resolve(failed(503));
    await flush();
    assert.strictEqual(dom.mount.hidden, false);
    assert.strictEqual(dom.mount.innerHTML, drawn);

    renderPgrWinprob("MATCH_D", 100);
    f.calls[2].reject(new Error("network"));
    await flush();
    assert.strictEqual(dom.mount.innerHTML, drawn);

    renderPgrWinprob("MATCH_E", 100);
    f.calls[3].resolve(failed(503));
    await flush();
    assert.strictEqual(dom.mount.hidden, true);

    // The graph of the match before is not brought back either.
    renderPgrWinprob("MATCH_D", 100);
    f.calls[4].resolve(failed(503));
    await flush();
    assert.strictEqual(dom.mount.hidden, true);
  } finally {
    console.warn = warn;
    f.restore();
    dom.restore();
  }
});

// ---------------------------------------------------------------- fail-soft

test("fail-soft: a non-array events field hides the panel without throwing", () => {
  const dom = installDom();
  try {
    dom.mount.innerHTML = "SENTINEL";
    dom.mount.hidden = false;
    renderWinprob({ ok: true, events: "not-a-list" }, 100);
    assert.strictEqual(dom.mount.hidden, true);
    assert.strictEqual(dom.mount.innerHTML, "");
  } finally {
    dom.restore();
  }
});

test("S144-U-1028: one event reads '1 event', never '1 events'", () => {
  const dom = installDom();
  try {
    for (const [n, words] of [[1, " 1 event . "], [2, " 2 events . "]]) {
      const html = W._cardHtml({ ok: true, events: [ev(0, 0.5), ev(600, 0.7)], event_count: n }, 100);
      assert.ok(html.includes(words), html);
    }
  } finally {
    dom.restore();
  }
});
