# arch: true-audit s144 - ARAM balance panel render + fetch hardening | section=web | frozen=no
"""Node-driven true-audit tests for ``web/js/panels/aram_balance.js``.

S144-T-1838..1845. Each test imports the REAL module and drives the REAL
render / fetch functions with a minimal DOM stub and a stubbed
``globalThis.fetch``; nothing here pins source text. Mirrors the
node-subprocess pattern of tests/test_aram_balance_fetch_failure.py.

  1838  a fractional multiplier renders its real percent: 1.025 is "+2.5%",
        never "+2%" (7 champions carry aramAttackSpeed 1.025 on 16.22.1).
  1839  a fetch that lands after the mode left ARAM never re-shows the panel
        from the arguments captured when the fetch started.
  1840  a fetch that never settles times out into the failure state (and its
        late answer is ignored); a fetch that throws synchronously never
        pins ``fetching`` or raises out of the render.
  1841  a payload whose ``champions`` is an array, or whose ``ok`` is not
        ``true``, is a failure, never a resolved map of "no ARAM changes";
        a non-string patch never reaches the caption.
  1842  a non-number or non-finite modifier renders "?", never NaN% /
        Infinity% / a coerced "+0%".
  1843  a non-string activePlayer name never raises out of the render.
  1844  a champion name that only hits an INHERITED key (``constructor``)
        never becomes a row.
  1845  a player whose team cannot be resolved reads PLAYER, never ALLY.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "aram_balance.js"

_PRELUDE = (
    "import {__test, renderAramBalance} from '__URI__';"
    "const {_AB}=__test;"
    "class El{constructor(t){this.tagName=t;this.children=[];this.className='';"
    "this._t='';this.dataset={};this.style={};this.isFrag=false;}"
    "setAttribute(k,v){this.attrs=this.attrs||{};this.attrs[k]=String(v);}"
    "appendChild(c){if(c.isFrag){this.children.push(...c.children);}"
    "else{this.children.push(c);}return c;}"
    "replaceChildren(...cs){this.children=[];for(const c of cs)this.appendChild(c);}"
    "set textContent(v){this._t=String(v);this.children=[];}"
    "get textContent(){return this._t+this.children.map(c=>c.textContent).join('');}}"
    "const host=new El('div');"
    "globalThis.document={getElementById:(id)=>id==='aram-balance-panel'?host:null,"
    "createElement:(t)=>new El(t),"
    "createDocumentFragment:()=>{const f=new El('#frag');f.isFrag=true;return f;}};"
    "const byClass=(el,cls,acc=[])=>{if(String(el.className).split(' ').includes(cls))"
    "acc.push(el);for(const c of el.children)byClass(c,cls,acc);return acc;};"
    "const texts=(cls)=>byClass(host,cls).map(e=>e.textContent);"
    "const settle=()=>new Promise(r=>setTimeout(r,60));"
    "const out=(o)=>process.stdout.write(JSON.stringify(o));"
)


def _run_node(script: str) -> dict:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    uri = MODULE.resolve().as_uri()
    full = (_PRELUDE + script).replace("__URI__", uri)
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30,
        check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout)


def _render_map(champions: dict, p: dict, ctx_extra: str = "") -> str:
    """Script fragment: seed a resolved map, render once in ARAM."""
    return (
        f"_AB.champions={json.dumps(champions)};_AB.patch='16.22.1';"
        f"renderAramBalance({json.dumps(p)},{{mode:'aram'{ctx_extra}}});"
    )


# -- S144-T-1838: fractional percent --------------------------------------

def test_fractional_multiplier_renders_its_real_percent():
    out = _run_node(
        _render_map(
            {"Kaisa": {"aramAttackSpeed": 1.025, "aramDamageDealt": 1.05,
                       "aramDamageTaken": 0.875, "aramHealing": 0.95}},
            {"champion": "Kaisa"},
        )
        + "out({vals:texts('ab-chip-val')});"
    )
    # Field render order: dealt, taken, healing, ..., attack speed.
    assert out["vals"] == ["+5%", "-12.5%", "-5%", "+2.5%"]


def test_whole_percent_and_flat_ah_keep_their_plain_form():
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": 1.1, "aramAbilityHaste": 3,
                        "aramTenacity": 1.2}},
            {"champion": "Aatrox"},
        )
        + "out({vals:texts('ab-chip-val')});"
    )
    # S144-U-748: the AH unit is the chip label, so the value carries none.
    assert out["vals"] == ["+10%", "+20%", "+3"]


# -- S144-T-1839: stale onLand replay --------------------------------------

def test_fetch_landing_after_mode_left_aram_keeps_the_panel_hidden():
    out = _run_node(
        "let resolve;globalThis.fetch=()=>new Promise(r=>{resolve=r;});"
        "renderAramBalance({champion:'Aatrox'},{mode:'aram'});"
        "const loading=host.textContent;"
        "renderAramBalance({champion:'Aatrox'},{mode:'sr'});"
        "resolve({ok:true,json:()=>Promise.resolve({ok:true,patch:'16.22.1',"
        "champions:{Aatrox:{aramDamageDealt:1.05}}})});"
        "await settle();"
        "out({loading,display:host.style.display,state:host.dataset.abState,"
        "text:host.textContent,champions:_AB.champions});"
    )
    assert "loading" in out["loading"]
    assert out["champions"] == {"Aatrox": {"aramDamageDealt": 1.05}}
    assert out["display"] == "none", "a late fetch must not re-show a non-ARAM panel"
    assert out["state"] == "hidden"
    assert out["text"] == ""


def test_fetch_landing_renders_with_the_latest_roster():
    out = _run_node(
        "let resolve;globalThis.fetch=()=>new Promise(r=>{resolve=r;});"
        "renderAramBalance({champion:'Aatrox'},{mode:'aram'});"
        "renderAramBalance({champion:'Kaisa'},{mode:'aram'});"
        "resolve({ok:true,json:()=>Promise.resolve({ok:true,patch:'16.22.1',"
        "champions:{Aatrox:{aramDamageDealt:1.05},Kaisa:{aramAttackSpeed:1.025}}})});"
        "await settle();"
        "out({names:texts('ab-name')});"
    )
    assert out["names"] == ["Kaisa"]


# -- S144-T-1840: hung / synchronously-throwing fetch ----------------------

def test_hung_fetch_times_out_into_the_failure_state():
    out = _run_node(
        "let sig=null,landed=0;__test._AB_CFG.fetchTimeoutMs=30;"
        "globalThis.fetch=(u,o)=>{sig=o&&o.signal;return new Promise(()=>{});};"
        "__test._abEnsureFetched(()=>{landed++;});"
        "await settle();"
        "out({fetching:_AB.fetching,failed:_AB.failedAt>0,landed,"
        "aborted:!!(sig&&sig.aborted),champions:_AB.champions});"
    )
    assert out["fetching"] is False, "a hung fetch must not pin the panel on loading"
    assert out["failed"] is True
    assert out["landed"] == 1
    assert out["aborted"] is True
    assert out["champions"] is None


def test_answer_arriving_after_the_timeout_is_ignored():
    out = _run_node(
        "let resolve,landed=0;__test._AB_CFG.fetchTimeoutMs=20;"
        "globalThis.fetch=()=>new Promise(r=>{resolve=r;});"
        "__test._abEnsureFetched(()=>{landed++;});"
        "await settle();"
        "resolve({ok:true,json:()=>Promise.resolve({ok:true,patch:'16.22.1',"
        "champions:{Aatrox:{aramDamageDealt:1.05}}})});"
        "await settle();"
        "out({landed,champions:_AB.champions,fetching:_AB.fetching});"
    )
    assert out["champions"] is None
    assert out["landed"] == 1
    assert out["fetching"] is False


def test_synchronous_fetch_throw_never_pins_fetching_or_raises():
    out = _run_node(
        "globalThis.fetch=()=>{throw new TypeError('no fetch');};"
        "let threw=false;"
        "try{renderAramBalance({champion:'Aatrox'},{mode:'aram'});}catch(e){threw=true;}"
        "out({threw,fetching:_AB.fetching,failed:_AB.failedAt>0,"
        "text:host.textContent});"
    )
    assert out["threw"] is False
    assert out["fetching"] is False
    assert out["failed"] is True
    assert "unavailable" in out["text"]


# -- S144-T-1841: payload shape --------------------------------------------

@pytest.mark.parametrize("body", [
    {"ok": True, "patch": "16.22.1", "champions": [{"aramDamageDealt": 1.05}]},
    {"ok": "false", "patch": "16.22.1", "champions": {"Aatrox": {"aramDamageDealt": 1.05}}},
    {"ok": 1, "patch": "16.22.1", "champions": {"Aatrox": {"aramDamageDealt": 1.05}}},
])
def test_wrong_shape_payload_is_a_failure_not_an_empty_map(body):
    out = _run_node(
        "globalThis.fetch=()=>Promise.resolve({ok:true,json:()=>Promise.resolve("
        + json.dumps(body) + ")});"
        "__test._abEnsureFetched(()=>{});await settle();"
        "out({champions:_AB.champions,failed:_AB.failedAt>0});"
    )
    assert out["champions"] is None
    assert out["failed"] is True


@pytest.mark.parametrize("patch", [{"x": 1}, ["16.22.1"], 16.22, True])
def test_non_string_patch_never_reaches_the_caption(patch):
    out = _run_node(
        "globalThis.fetch=()=>Promise.resolve({ok:true,json:()=>Promise.resolve("
        + json.dumps({"ok": True, "patch": patch,
                      "champions": {"Aatrox": {"aramDamageDealt": 1.05}}})
        + ")});"
        "__test._abEnsureFetched(()=>{});await settle();"
        "renderAramBalance({champion:'Aatrox'},{mode:'aram'});"
        "out({patch:_AB.patch,head:texts('ab-head')});"
    )
    assert out["patch"] == ""
    assert out["head"] == ["ARAM balance"]


# -- S144-T-1842: junk modifier values -------------------------------------

def test_junk_modifier_values_render_a_question_mark_not_nan():
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": "x", "aramDamageTaken": True,
                        "aramHealing": {}, "aramShielding": 1e308,
                        "aramTenacity": "1.2", "aramAbilityHaste": []}},
            {"champion": "Aatrox"},
        )
        + "out({vals:texts('ab-chip-val'),"
        "cls:byClass(host,'ab-chip').map(e=>e.className),text:host.textContent});"
    )
    assert out["vals"] == ["?"] * 6
    for cls in out["cls"]:
        assert "ab-good" not in cls and "ab-bad" not in cls
    for junk in ("NaN", "Infinity", "object"):
        assert junk not in out["text"]


def test_flat_ah_that_overflows_when_rounded_renders_a_question_mark():
    # 1e308 is finite, but the one-decimal rounding multiplies it by 10.
    out = _run_node(
        _render_map({"Aatrox": {"aramAbilityHaste": 1e308}}, {"champion": "Aatrox"})
        + "out({vals:texts('ab-chip-val')});"
    )
    assert out["vals"] == ["?"]


# -- S144-T-1843: non-string activePlayer name -----------------------------

def test_non_string_active_player_name_never_raises():
    lc = {
        "activePlayer": {"summonerName": 12345},
        "allPlayers": [
            {"championName": "Kaisa", "team": "ORDER", "riotIdGameName": "Ally"},
        ],
    }
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": 1.05}, "Kaisa": {"aramAttackSpeed": 1.025}},
            {"champion": "Aatrox"},
            ",liveclient:" + json.dumps(lc),
        )
        + "out({names:texts('ab-name')});"
    )
    assert out["names"] == ["Aatrox", "Kaisa"]


# -- S144-T-1844: inherited-key champion name ------------------------------

@pytest.mark.parametrize("name", ["constructor", "toString", "__proto__"])
def test_inherited_key_name_never_becomes_a_row(name):
    lc = {"allPlayers": [{"championName": name, "team": "CHAOS"}]}
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": 1.05}},
            {"champion": "Aatrox"},
            ",liveclient:" + json.dumps(lc),
        )
        + "out({names:texts('ab-name'),text:host.textContent});"
    )
    assert out["names"] == ["Aatrox"]
    assert "function" not in out["text"]


# -- S144-T-1845: unresolvable team ----------------------------------------

def test_unresolved_team_reads_player_not_ally():
    lc = {
        "activePlayer": {},
        "allPlayers": [
            {"championName": "Kaisa", "team": "ORDER"},
            {"championName": "Yasuo", "team": "CHAOS"},
        ],
    }
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": 1.05}, "Kaisa": {"aramAttackSpeed": 1.025},
             "Yasuo": {"aramAttackSpeed": 1.025}},
            {"champion": "Aatrox"},
            ",liveclient:" + json.dumps(lc),
        )
        + "out({kinds:texts('ab-kind')});"
    )
    assert out["kinds"] == ["YOU", "PLAYER", "PLAYER"]


def test_player_without_a_team_reads_player_when_mine_is_known():
    lc = {
        "activePlayer": {"riotIdGameName": "Me"},
        "allPlayers": [
            {"championName": "Aatrox", "team": "ORDER", "riotIdGameName": "Me"},
            {"championName": "Kaisa", "team": "ORDER", "riotIdGameName": "A"},
            {"championName": "Yasuo", "team": "CHAOS", "riotIdGameName": "B"},
            {"championName": "Yone", "riotIdGameName": "C"},
        ],
    }
    out = _run_node(
        _render_map(
            {"Aatrox": {"aramDamageDealt": 1.05}, "Kaisa": {"aramAttackSpeed": 1.025},
             "Yasuo": {"aramAttackSpeed": 1.025}, "Yone": {"aramAttackSpeed": 1.025}},
            {"champion": "Aatrox"},
            ",liveclient:" + json.dumps(lc),
        )
        + "out({kinds:texts('ab-kind'),names:texts('ab-name')});"
    )
    assert out["names"] == ["Aatrox", "Kaisa", "Yasuo", "Yone"]
    assert out["kinds"] == ["YOU", "ALLY", "ENEMY", "PLAYER"]
