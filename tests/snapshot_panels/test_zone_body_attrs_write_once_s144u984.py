"""S144-U-984: the zone pill's body attributes and debug readout are written only on change.

tests/snapshot_panels/test_zone_body_attrs_write_once_s144u984.py

web/js/panels/map_state.js renderZonePill runs on every state tick (main.js
onState -> renderMinimap -> renderZonePill: the 2 s /api/state poll and the
SSE stream). S144-U-983 made the zone pill's own words and class write-once,
but on every tick, with nothing changed, it still:

- set body[data-myteam] to the same side whenever the feed carries
  positions (a same-value dataset write is an attribute mutation on <body>);
- set body[data-zone] to the same zone ("deep" / "enemy" / "safe" / "dmz")
  while your position is known (map_state.css keys the right-now tint off
  [data-zone]);
- on the no-position path (every fixture today, and every live tick while
  vision has no minimap), re-ran #zoi-debug classList.add("hidden") on an
  already hidden readout (DOMTokenList.add always rewrites the class
  attribute, so this was a class mutation every tick with ?debug=1 off);
- with ?debug=1, re-ran classList.remove("hidden") and re-set the readout
  text to the same words.

Same write-once family as S144-U-975 .. S144-U-983.

The contract pinned here:

- the same payload rendered again writes nothing to body[data-zone],
  body[data-myteam], #zone-pill or #zoi-debug, for every zone branch and
  the no-position paths, with ?debug=1 off and on;
- a moving payload writes exactly the attributes and text that changed,
  once each (positive control);
- over a real tick window (at least one /api/state tick read, else the
  test fails as unmeasured) nothing in the watched set is written.

Positions are synthetic map fractions (RM-906).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.snapshot_panels.conftest import _WS_STUB

_FIXTURES = Path(__file__).parent / "fixtures"

_BASE = "/?ui_mock=1&mode=sr"

# Observer + reader + payloads, shared by the drive and the tick window.
_SETUP = """async () => {
  const url = performance.getEntriesByType('resource')
    .map((e) => e.name).find((n) => n.includes('/panels/map_state.js'));
  if (!url) return {err: 'map_state.js not loaded'};
  const m = await import(url);
  const zp = document.getElementById('zone-pill');
  const zl = document.getElementById('zone-label');
  const dbg = document.getElementById('zoi-debug');
  if (!zp || !zl || !dbg) return {err: 'a zone node is missing'};
  // Delivered records land in buf (a no-op callback would drop them
  // between ticks); drain() reads buf plus the undelivered queue.
  const buf = [];
  const obs = new MutationObserver((recs) => { buf.push(...recs); });
  obs.observe(document.body, {attributes: true,
    attributeFilter: ['data-zone', 'data-myteam']});
  const deepOpts = {subtree: true, childList: true, characterData: true,
                    attributes: true, attributeFilter: ['class']};
  obs.observe(zp, deepOpts);
  obs.observe(dbg, deepOpts);
  const key = (r) => {
    const t = r.target instanceof Element ? r.target : r.target.parentElement;
    return (t.id || t.tagName) + ':' + r.type
      + (r.attributeName ? ':' + r.attributeName : '');
  };
  const tally = (recs) => {
    const out = {};
    for (const r of recs) out[key(r)] = (out[key(r)] || 0) + 1;
    return out;
  };
  const drain = () => tally(buf.splice(0).concat(obs.takeRecords()));
  const read = () => ({cls: String(zp.className), label: zl.textContent,
    zone: document.body.dataset.zone ?? null,
    myteam: document.body.dataset.myteam ?? null,
    dbgCls: String(dbg.className), dbgText: dbg.textContent});
  const at = (x, y, extra) => ({
    champion: 'Ahri', my_team: 'blue', game_time_s: 900,
    positions: {allies: {Ahri: {x, y}},
                enemies: {Zed: {x: 0.0, y: 0.0}}},
    ...extra,
  });
  const deep = {
    champion: 'Ahri', my_team: 'blue', game_time_s: 900,
    positions: {
      allies: {Ahri: {x: 0.80, y: 0.20}},
      enemies: {Zed: {x: 0.80, y: 0.20}, Lux: {x: 0.80, y: 0.21},
                Jinx: {x: 0.81, y: 0.20}},
    },
  };
  const P = {
    deep,
    enemy: at(0.60, 0.20),
    safe: at(0.20, 0.80),
    dmz: at(0.50, 0.50),
    red: {...deep, my_team: 'red', positions: {
      allies: {Ahri: {x: 0.80, y: 0.20}}, enemies: {Zed: {x: 0.0, y: 0.0}}}},
    nopos: {champion: 'Ahri', my_team: 'blue', game_time_s: 900,
            positions: null},
    dead: {...deep, ally_respawns: {Ahri: 12}},
  };
  window.__u984 = {m, drain, read, P};
  return {ok: true};
}"""

_STILL = """() => {
  const {m, drain, read, P} = window.__u984;
  const out = {};
  for (const [k, p] of Object.entries(P)) {
    m.renderZonePill(p);
    drain();
    const first = read();
    m.renderZonePill(p);
    m.renderZonePill(p);
    out[k] = {first, after: read(), recs: drain()};
  }
  return out;
}"""

_STEPS = [
    ("deep", "safe"),
    ("safe", "nopos"),
    ("nopos", "deep"),
    ("deep", "red"),
    ("enemy", "dmz"),
]

_MOVE = """(steps) => {
  const {m, drain, read, P} = window.__u984;
  const out = {};
  for (const [a, b] of steps) {
    m.renderZonePill(P[a]);
    drain();
    const before = read();
    m.renderZonePill(P[b]);
    out[a + '>' + b] = {before, after: read(), recs: drain()};
  }
  return out;
}"""

# Anchors: each payload really reaches the branch it is named for.
_LABELS = {
    "deep": ("zone-pill zone-enemy zone-deep", "DEEP ENEMY", "deep", "blue"),
    "enemy": ("zone-pill zone-enemy", "ENEMY ZONE", "enemy", "blue"),
    "safe": ("zone-pill zone-safe", "SAFE", "safe", "blue"),
    "dmz": ("zone-pill zone-dmz", "DMZ", "dmz", "blue"),
    "red": ("zone-pill zone-safe", "SAFE", "safe", "red"),
    "nopos": ("zone-pill hidden", "-", None, None),
    "dead": ("zone-pill hidden", "-", None, "blue"),
}


def _drive(mock_server, pw_browser, *, debug: bool):
    mock_server._store["data"] = {}
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    url = _BASE + ("&debug=1" if debug else "") + "#active-match"
    try:
        page.goto(mock_server.url + url, wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("() => document.body.dataset.view === 'active-match'", timeout=10_000)
        ok = page.evaluate(_SETUP)
        still = page.evaluate(_STILL)
        move = page.evaluate(_MOVE, [list(s) for s in _STEPS])
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert ok == {"ok": True}, ok
    return still, move


@pytest.fixture(scope="module", params=[False, True], ids=["plain", "debug"])
def driven(request, mock_server, pw_browser):
    still, move = _drive(mock_server, pw_browser, debug=request.param)
    return request.param, still, move


@pytest.mark.parametrize("case", sorted(_LABELS))
def test_each_payload_reaches_its_branch(driven, case):
    debug, still, _ = driven
    cls, label, zone, myteam = _LABELS[case]
    first = still[case]["first"]
    assert first["cls"] == cls, first
    assert label in first["label"], first
    assert first["zone"] == zone, first
    if myteam is not None:
        assert first["myteam"] == myteam, first
    if debug and zone is not None:
        assert "self-pressure" in first["dbgText"], first
        assert "hidden" not in first["dbgCls"].split(), first
    else:
        assert first["dbgCls"] == "zoi-debug hidden", first
        assert first["dbgText"] == "", first


@pytest.mark.parametrize("case", sorted(_LABELS))
def test_the_same_payload_writes_nothing(driven, case):
    _, still, _ = driven
    s = still[case]
    assert s["after"] == s["first"], s
    assert s["recs"] == {}, f"{case}: same-payload writes {s['recs']}"


def test_a_moving_payload_writes_only_what_changed(driven):
    debug, _, move = driven
    pill = {"zone-pill:attributes:class": 1, "zone-label:childList": 1}
    want = {
        "deep>safe": {"BODY:attributes:data-zone": 1, **pill},
        "safe>nopos": {"BODY:attributes:data-zone": 1, **pill},
        "nopos>deep": {"BODY:attributes:data-zone": 1, **pill},
        "deep>red": {"BODY:attributes:data-zone": 1, "BODY:attributes:data-myteam": 1, **pill},
        "enemy>dmz": {"BODY:attributes:data-zone": 1, **pill},
    }
    if debug:
        # The readout's words move with the pressure; it hides and shows
        # with the position, once each.
        want["deep>safe"]["zoi-debug:childList"] = 1
        want["safe>nopos"]["zoi-debug:childList"] = 1
        want["safe>nopos"]["zoi-debug:attributes:class"] = 1
        want["nopos>deep"]["zoi-debug:childList"] = 1
        want["nopos>deep"]["zoi-debug:attributes:class"] = 1
        want["deep>red"]["zoi-debug:childList"] = 1
        want["enemy>dmz"]["zoi-debug:childList"] = 1
    got = {k: v["recs"] for k, v in move.items()}
    assert got == want, move
    assert move["deep>red"]["after"]["myteam"] == "red", move["deep>red"]
    assert move["safe>nopos"]["after"]["zone"] is None, move["safe>nopos"]


# Tick witness, as in S144-U-983: a window with no /api/state read fails.
_POLLS = """(() => {
  const f = window.fetch;
  window.__u984_polls = 0;
  window.fetch = function (u, ...rest) {
    const s = typeof u === 'string' ? u : (u && u.url) || '';
    if (s.split('?')[0].endsWith('/api/state')) window.__u984_polls++;
    return f.call(this, u, ...rest);
  };
})();"""


def test_a_still_feed_writes_nothing_across_ticks(mock_server, pw_browser):
    data = json.loads((_FIXTURES / "sr.json").read_text(encoding="utf-8"))
    mock_server._store["data"] = data
    ctx = pw_browser.new_context(viewport={"width": 1920, "height": 920})
    page = ctx.new_page()
    page.add_init_script(_WS_STUB)
    page.add_init_script(_POLLS)
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    try:
        page.goto(mock_server.url + _BASE + "#active-match", wait_until="domcontentloaded", timeout=15_000)
        page.wait_for_function("window.__u984_polls >= 2", timeout=15_000)
        page.wait_for_timeout(1500)
        ok = page.evaluate(_SETUP)
        polls0 = page.evaluate("window.__u984_polls")
        page.wait_for_timeout(6000)
        polls = page.evaluate("window.__u984_polls") - polls0
        recs = page.evaluate("() => window.__u984.drain()")
        state = page.evaluate("() => window.__u984.read()")
    finally:
        page.close()
        ctx.close()
    assert not errors, errors[:3]
    assert ok == {"ok": True}, ok
    assert polls >= 1, "no /api/state tick in the window, so nothing was measured"
    assert state["dbgCls"] == "zoi-debug hidden", state
    assert recs == {}, f"still-feed writes across {polls} ticks: {recs}"
