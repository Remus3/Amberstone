# arch: s144 true-audit - map_state.js header spell CDs / zone pill / clock hardening | section=web | frozen=no
"""True-audit (s144 lane 8) of web/js/panels/map_state.js.

main.js calls renderMinimap(p) on every state envelope (after renderHeader,
before the Active Match feed) and formats the header game clock with
_fmtMMSS; the module also ticks the header self-spell cooldown cells once a
second. Each class below pins one finding (S144-T-1955..1962):

- 1955 _snapshotSpells compared a stored record with ITSELF (its anchor
  value against its own decayed value), not the incoming timer the comment
  names, so a fresh cooldown that arrived within 2 s of the last anchor was
  dropped and the cell read "ready" while the spell was down.
- 1956 a non-finite or negative cd_remaining_s was stored as is: NaN
  poisoned the record for the page's life (NaN never compares > 2, so no
  later timer replaced it) and Infinity painted "Infinitym" / "- Infinitys";
  an inherited key ("constructor") was read as a record.
- 1957 a junk spells shape threw out of renderMinimap (a null slot, a
  truthy non-array slot list, a string map), which cut renderItemValueDiff,
  renderZonePill and main.js's Active Match feed short for that envelope.
- 1958 a non-finite game_time_s printed "NaN:NaN" / "Infinity:NaN" in the
  header clock, stamped body[data-phase] "late" and picked the 30-min ZOI
  radius.
- 1959 my_team arrives as the Live Client name ("ORDER" / "CHAOS",
  measured in data/aram_coaching_data.json), but only "red" flipped the
  map baseline, so a CHAOS player standing in their own base read
  "DEEP ENEMY"; a non-string my_team threw.
- 1960 a junk position (a Live Client role string, a non-finite x / y)
  became NaN pressure and painted a confident "DMZ" call.
- 1961 a cell that came off cooldown kept its "<name> - Ns" title.
- 1962 the ?zoi-R / zoi-DB / zoi-BL tunables took Infinity, zero and
  negatives (zoi-R=0 divides by zero; a negative deadband inverts the pill).

Browser-free: the module is imported in node behind a minimal DOM stub.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "map_state.js"
STATE = REPO / "web" / "js" / "lib" / "state.js"

_PRELUDE = r"""
const mk = (id) => {
  const cl = new Set();
  return {id, className: "", textContent: "", title: "", dataset: {}, style: {},
    classList: {add: (...c) => c.forEach((x) => cl.add(x)),
                remove: (...c) => c.forEach((x) => cl.delete(x)),
                // S144-U-984: map_state.js hides / shows #zoi-debug with
                // toggle(name, force), the DOM semantics stubbed here.
                toggle: (c, f) => {
                  const on = f === undefined ? !cl.has(c) : Boolean(f);
                  if (on) cl.add(c); else cl.delete(c);
                  return on;
                },
                contains: (c) => cl.has(c)},
    querySelector: () => null};
};
const els = {};
for (const id of ["zone-pill", "zone-label", "zoi-debug", "gold-diff",
                  "gold-diff-fill", "gold-diff-val"]) els[id] = mk(id);
const cells = [];
globalThis.document = {hidden: false, body: {dataset: {mode: "sr"}},
  getElementById: (id) => els[id] || null, querySelectorAll: () => cells};
globalThis.location = {search: "__SEARCH__"};
globalThis.setInterval = () => 0;
globalThis.setTimeout = () => 0;
const m = await import("__URI__");
const {state} = await import("__STATE__");
const cell = (key, title) => {
  const c = mk("c"); c.dataset.cdKey = key; c.title = title || "Flash";
  const lab = {textContent: ""}; c.querySelector = () => lab; c.lab = lab;
  cells.push(c); return c;
};
const tryit = (f) => { try { return {ok: f()}; }
  catch (e) { return {err: e.constructor.name + ": " + e.message}; } };
const zone = () => ({label: els["zone-label"].textContent,
  cls: els["zone-pill"].className, zone: document.body.dataset.zone ?? null,
  myteam: document.body.dataset.myteam ?? null});
const out = (o) => { process.stdout.write(JSON.stringify(o)); process.exit(0); };
"""


def _run(script: str, search: str = "") -> dict:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    full = (
        _PRELUDE.replace("__URI__", MODULE.resolve().as_uri())
        .replace("__STATE__", STATE.resolve().as_uri())
        .replace("__SEARCH__", search)
        + script
    )
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30, check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout)


# -- characterization: documented behaviour that must stay ------------------

def test_fmt_and_phase_characterization():
    r = _run(
        "const ph = (s) => { m._applyGamePhase(s); return document.body.dataset.phase; };"
        "out({f: [m._fmtMMSS(0), m._fmtMMSS(65), m._fmtMMSS(-5), m._fmtMMSS(1799.6)],"
        " p: [ph(0), ph(899), ph(900), ph(1499), ph(1500)]});"
    )
    # S144-U-725: whole elapsed seconds (floor), the game HUD's count.
    assert r["f"] == ["0:00", "1:05", "0:00", "29:59"]
    assert r["p"] == ["early", "early", "mid", "mid", "late"]


def test_spell_cd_characterization_ticks_and_labels():
    r = _run(
        "m._snapshotSpells({Jinx: [{spell: 'Flash', cd_remaining_s: 120},"
        " {spell: 'Heal', cd_remaining_s: 30}]});"
        "const a = cell('Jinx|Flash', 'Flash'), b = cell('Jinx|Heal', 'Heal');"
        "m._tickSpellCooldowns();"
        "out({a: [String(a.lab.textContent), a.title, a.classList.contains('on-cd')],"
        " b: [String(b.lab.textContent), b.title]});"
    )
    assert r["a"] == ["2m", "Flash - 120s", True]
    assert r["b"] == ["30", "Heal - 30s"]


def test_zone_pill_blue_red_characterization():
    r = _run(
        "const p = (team, x, y) => ({champion: 'Ahri', my_team: team, game_time_s: 900,"
        " positions: {allies: {Ahri: {x, y}}, enemies: {}}});"
        "m.renderZonePill(p('blue', 0.9, 0.1)); const blueTop = zone();"
        "m.renderZonePill(p('blue', 0.1, 0.9)); const blueBot = zone();"
        "m.renderZonePill(p('red', 0.9, 0.1)); const redTop = zone();"
        "out({blueTop, blueBot, redTop});"
    )
    assert r["blueTop"]["zone"] == "deep"
    assert r["blueBot"]["zone"] == "safe"
    assert r["redTop"]["zone"] == "safe"
    assert r["redTop"]["myteam"] == "red"


# -- S144-T-1955: the overwrite gate compares the INCOMING timer -----------

def test_fresh_cooldown_within_two_seconds_is_taken():
    r = _run(
        "m._snapshotSpells({Lux: [{spell: 'Flash', cd_remaining_s: 0}]});"
        "m._snapshotSpells({Lux: [{spell: 'Flash', cd_remaining_s: 300}]});"
        "out({rem: state.spellCds['Lux|Flash'].remaining});"
    )
    assert r["rem"] == 300


def test_small_jitter_keeps_the_smooth_anchor():
    r = _run(
        "state.spellCds['Lux|Flash'] = {remaining: 100, anchor: Date.now() - 5000};"
        "m._snapshotSpells({Lux: [{spell: 'Flash', cd_remaining_s: 96}]});"
        "const keep = state.spellCds['Lux|Flash'].remaining;"
        "m._snapshotSpells({Lux: [{spell: 'Flash', cd_remaining_s: 80}]});"
        "out({keep, take: state.spellCds['Lux|Flash'].remaining});"
    )
    # current = 95; 96 is within 2 s (kept), 80 is not (taken).
    assert r == {"keep": 100, "take": 80}


# -- S144-T-1956: non-finite / negative / runaway timers --------------------

@pytest.mark.parametrize("junk", ["NaN", "Infinity", "-Infinity", "-30"])
def test_junk_timer_is_stored_as_ready_and_never_poisons(junk):
    r = _run(
        f"m._snapshotSpells({{Ahri: [{{spell: 'Flash', cd_remaining_s: {junk}}}]}});"
        "const first = state.spellCds['Ahri|Flash'].remaining;"
        "m._snapshotSpells({Ahri: [{spell: 'Flash', cd_remaining_s: 200}]});"
        "out({first, then: state.spellCds['Ahri|Flash'].remaining});"
    )
    assert r == {"first": 0, "then": 200}


def test_runaway_timer_is_capped():
    r = _run(
        "m._snapshotSpells({Zed: [{spell: 'Ignite', cd_remaining_s: 1e12}]});"
        "const c = cell('Zed|Ignite', 'Ignite'); m._tickSpellCooldowns();"
        "out({rem: state.spellCds['Zed|Ignite'].remaining, lab: c.lab.textContent});"
    )
    assert r["rem"] == 3600
    assert r["lab"] == "60m"


def test_poisoned_or_inherited_record_reads_ready():
    r = _run(
        "state.spellCds['Vi|Flash'] = {remaining: NaN, anchor: Date.now()};"
        "const a = cell('Vi|Flash'), b = cell('constructor'), c = cell('toString');"
        "m._tickSpellCooldowns();"
        "out({a: [a.lab.textContent, a.title], b: b.lab.textContent, c: c.lab.textContent,"
        " on: [a, b, c].map((x) => x.classList.contains('on-cd'))});"
    )
    assert r["a"] == ["", "Flash"]
    assert r["b"] == "" and r["c"] == ""
    assert r["on"] == [False, False, False]


def test_poisoned_record_is_replaced_by_the_next_timer():
    # A NaN record written before this fix (or by any other writer) must not
    # block the next real timer: NaN never compares > 2.
    r = _run(
        "state.spellCds['Vi|Flash'] = {remaining: NaN, anchor: Date.now()};"
        "m._snapshotSpells({Vi: [{spell: 'Flash', cd_remaining_s: 200}]});"
        "out({rem: state.spellCds['Vi|Flash'].remaining});"
    )
    assert r["rem"] == 200


def test_inherited_record_is_not_read():
    r = _run(
        "state.spellCds = Object.create("
        "{'Kai|Flash': {remaining: 50, anchor: Date.now()}});"
        "const c = cell('Kai|Flash'); m._tickSpellCooldowns();"
        "const lab = c.lab.textContent;"
        "m._snapshotSpells({Kai: [{spell: 'Flash', cd_remaining_s: 0}]});"
        "out({lab, own: Object.prototype.hasOwnProperty.call(state.spellCds, 'Kai|Flash')});"
    )
    assert r == {"lab": "", "own": True}


def test_runaway_record_label_is_capped():
    r = _run(
        "state.spellCds['Zed|Ignite'] = {remaining: 1e12, anchor: Date.now()};"
        "const c = cell('Zed|Ignite', 'Ignite'); m._tickSpellCooldowns();"
        "out({lab: c.lab.textContent, title: c.title});"
    )
    assert r == {"lab": "60m", "title": "Ignite - 3600s"}


# -- S144-T-1957: junk spells shapes never throw out of renderMinimap ------

@pytest.mark.parametrize("junk", [
    "{Jinx: [null]}", "{Jinx: 'Flash'}", "'abc'", "{Jinx: {spell: 'Flash'}}",
    "{Jinx: 5}", "[[null]]", "{Jinx: [{spell: {}}, {spell: 7}, {spell: '  '}]}",
])
def test_junk_spells_never_throw(junk):
    r = _run(
        f"const a = tryit(() => m._snapshotSpells({junk}));"
        "const b = tryit(() => m.renderMinimap({champion: 'Ahri', my_team: 'blue',"
        f" game_time_s: 600, ally_spells: {junk},"
        " positions: {allies: {Ahri: {x: 0.1, y: 0.9}}, enemies: {}}}));"
        "out({a, b, keys: Object.keys(state.spellCds), z: zone()});"
    )
    assert "err" not in r["a"], r
    assert "err" not in r["b"], r
    # the zone pill (after the spell snapshot) still rendered this envelope
    assert r["z"]["zone"] == "safe", r
    assert all("[object Object]" not in k and k.split("|")[1].strip()
               for k in r["keys"]), r["keys"]


@pytest.mark.parametrize("junk", ["null", "undefined", "5", "'x'"])
def test_render_minimap_junk_envelope_never_throws(junk):
    r = _run(f"out(tryit(() => m.renderMinimap({junk})));")
    assert "err" not in r, r


# -- S144-T-1958: non-finite game time --------------------------------------

@pytest.mark.parametrize("junk", ["NaN", "Infinity", "-Infinity"])
def test_non_finite_clock(junk):
    r = _run(
        "m._applyGamePhase(100);"
        f"m._applyGamePhase({junk});"
        "const ph = document.body.dataset.phase;"
        f"m.renderMinimap({{game_time_s: {junk}}});"
        f"out({{f: m._fmtMMSS({junk}), ph, ph2: document.body.dataset.phase}});"
    )
    assert r == {"f": "-", "ph": "early", "ph2": "early"}


def test_non_finite_clock_keeps_default_zoi_radius():
    # Three enemies 0.34 away: outside the default radius (0.32), inside the
    # 30-min one (0.40), where they sum to about -0.23 (enemy zone).
    r = _run(
        "const p = (gt) => ({champion: 'Ahri', my_team: 'blue', game_time_s: gt,"
        " positions: {allies: {Ahri: {x: 0.5, y: 0.5}},"
        " enemies: {Zed: {x: 0.84, y: 0.5}, Lux: {x: 0.5, y: 0.84},"
        " Vi: {x: 0.16, y: 0.5}}}});"
        "m.renderZonePill(p(NaN)); const nan = zone();"
        "m.renderZonePill(p(2400)); const late = zone();"
        "out({nan, late});"
    )
    assert r["late"]["zone"] in ("enemy", "deep"), r
    assert r["nan"]["zone"] == "dmz", r


# -- S144-T-1959: Live Client team names ------------------------------------

def test_chaos_is_the_red_side():
    r = _run(
        "const p = (team) => ({champion: 'Ahri', my_team: team, game_time_s: 900,"
        " positions: {allies: {Ahri: {x: 0.9, y: 0.1}}, enemies: {}}});"
        "m.renderZonePill(p('CHAOS')); const chaos = zone();"
        "m.renderZonePill(p('ORDER')); const order = zone();"
        "m.renderZonePill(p(' Red ')); const red = zone();"
        "out({chaos, order, red});"
    )
    assert r["chaos"]["zone"] == "safe" and r["chaos"]["myteam"] == "red"
    assert r["order"]["zone"] == "deep" and r["order"]["myteam"] == "blue"
    assert r["red"]["myteam"] == "red"


@pytest.mark.parametrize("junk", ["100", "200", "{}", "['red']", "true"])
def test_non_string_team_never_throws(junk):
    r = _run(
        f"const t = tryit(() => m.renderZonePill({{champion: 'Ahri', my_team: {junk},"
        " positions: {allies: {Ahri: {x: 0.1, y: 0.9}}, enemies: {}}}));"
        "out({t, z: zone()});"
    )
    assert "err" not in r["t"], r
    assert r["z"]["myteam"] == "blue"


# -- S144-T-1960: junk positions --------------------------------------------

@pytest.mark.parametrize("junk", [
    "'MIDDLE'", "{x: NaN, y: 0.5}", "{x: '0.5', y: 0.5}", "{x: 0.5}",
    "{x: Infinity, y: 0.5}", "[0.5, 0.5]",
])
def test_junk_self_position_clears_the_pill(junk):
    r = _run(
        "m.renderZonePill({champion: 'Ahri', my_team: 'blue',"
        " positions: {allies: {Ahri: {x: 0.9, y: 0.1}}, enemies: {}}});"
        "const before = zone();"
        f"m.renderZonePill({{champion: 'Ahri', my_team: 'blue',"
        f" positions: {{allies: {{Ahri: {junk}}}, enemies: {{}}}}}});"
        "out({before, after: zone()});"
    )
    assert r["before"]["zone"] == "deep"
    assert r["after"]["zone"] is None and r["after"]["label"] == "-", r


def test_junk_other_position_is_skipped_not_nan():
    r = _run(
        "m.renderZonePill({champion: 'Ahri', my_team: 'blue', game_time_s: 900,"
        " positions: {allies: {Ahri: {x: 0.1, y: 0.9}, Lux: 'BOTTOM'},"
        " enemies: {Zed: {x: NaN, y: 0.9}, Vi: 'JUNGLE'}}});"
        "out(zone());"
    )
    assert r["zone"] == "safe", r


# -- S144-T-1961: the cooldown suffix leaves the title ----------------------

def test_title_suffix_cleared_when_ready():
    r = _run(
        "state.spellCds['Vi|Flash'] = {remaining: 5, anchor: Date.now()};"
        "const c = cell('Vi|Flash', 'Flash'); m._tickSpellCooldowns();"
        "const on = c.title;"
        "state.spellCds['Vi|Flash'] = {remaining: 0, anchor: Date.now()};"
        "m._tickSpellCooldowns();"
        "out({on, off: c.title});"
    )
    assert r == {"on": "Flash - 5s", "off": "Flash"}


# -- S144-T-1962: URL tunables ----------------------------------------------

@pytest.mark.parametrize("search", [
    "?zoi-R=0&zoi-DB=-5&zoi-BL=Infinity",
    "?zoi-R=-1&zoi-DB=NaN&zoi-BL=-0.55",
    "?zoi-R=Infinity&zoi-DB=Infinity&zoi-BL=1e999",
])
def test_junk_tunables_fall_back(search):
    # With defaults (BL 0.55, DB 0.10) a blue player at (0.9, 0.1) and no
    # champions reads deep enemy; at (0.5, 0.5) it reads DMZ.
    r = _run(
        "const p = (x, y) => ({champion: 'Ahri', my_team: 'blue',"
        " positions: {allies: {Ahri: {x, y}}, enemies: {}}});"
        "m.renderZonePill(p(0.9, 0.1)); const top = zone();"
        "m.renderZonePill(p(0.5, 0.5)); const mid = zone();"
        "out({top, mid});",
        search=search,
    )
    assert r["top"]["zone"] == "deep", r
    assert r["mid"]["zone"] == "dmz", r


def test_valid_tunables_still_apply():
    r = _run(
        "m.renderZonePill({champion: 'Ahri', my_team: 'blue',"
        " positions: {allies: {Ahri: {x: 0.9, y: 0.1}}, enemies: {}}});"
        "out(zone());",
        search="?zoi-BL=0.05&zoi-DB=0.10",
    )
    # (0.1 - 0.9) * 0.05 = -0.04: inside the deadband.
    assert r["zone"] == "dmz", r
