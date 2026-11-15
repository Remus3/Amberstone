# arch: true-audit s144 - ward heat strip render + fetch hardening | section=web | frozen=no
"""Node-driven true-audit tests for ``web/js/panels/ward_heat.js``.

S144-T-1847..1851. Each test imports the REAL module and drives the REAL
render / fetch functions with a minimal mount stub and a stubbed
``globalThis.fetch``; nothing here pins source text. Mirrors the
node-subprocess pattern of tests/test_aram_balance_panel_true_audit_s144.py.

  1847  a ``lanes_uncovered_*`` field that is not an array (a number, an
        object, a string) never raises out of the render (which would end the
        whole Active Match tick); only known lanes count, once each, and the
        repaint signature is built from that same list, so ``["top,jg"]``
        and ``["top", "jg"]`` never share a signature.
  1848  a ward count is a finite number in 0..999, floored; anything else
        reads 0 - ``1e10 | 0`` printed 1410065408 wards, ``2 ** 31``
        printed a "-2147483648 wards" tip, ``2 ** 32 + 1`` read 1, and the
        signature uses the same value as the cell.
  1849  a fetch that never settles is aborted into a failure after the
        timeout (its late answer dropped) instead of pinning the in-flight
        flag forever; a fetch that throws synchronously never pins the flag
        or raises; a fetch in flight across ``_resetWardHeat`` never
        repopulates the cache.
  1850  a failed refresh is retried only after the poll interval (not on
        every tick), and a payload older than the stale window is no longer
        served as live, so a dead route cannot freeze old (or last game's)
        counts on the strip.
  1851  a body is a ward-heat payload only when ``ok === true`` and
        ``counts.ally`` / ``counts.enemy`` are objects; ``ok: "false"`` or a
        body with no counts is never cached and renders the placeholder
        instead of a confident all-zero strip.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "ward_heat.js"

_PRELUDE = (
    "import * as WH from '__URI__';"
    "const {renderWardHeat,fetchWardHeat,getCachedWardHeat,_resetWardHeat,__test}=WH;"
    "const host={id:'am-ward-heat',dataset:{},innerHTML:''};"
    "const settle=(ms=40)=>new Promise(r=>setTimeout(r,ms));"
    "const out=(o)=>process.stdout.write(JSON.stringify(o));"
    "const cells=()=>[...host.innerHTML.matchAll("
    "/data-lane=\"(\\w+)\" data-uncov=\"(\\d)\"[^>]*title=\"([^\"]*)\">"
    "<span class=\"wh-lane\">\\w+<\\/span><span class=\"wh-count\">([^<]*)</g)]"
    ".map(m=>({lane:m[1],uncov:m[2],tip:m[3],count:m[4]}));"
    "const good=(over)=>Object.assign({ok:true,window_s:90,"
    "counts:{ally:{top:1,jg:0,mid:2,bot:0},enemy:{top:0,jg:0,mid:0,bot:3}},"
    "lanes_uncovered_ally:['bot'],lanes_uncovered_enemy:[],buffer_size:6},over||{});"
    "const resp=(body,ok=true)=>({ok,json:()=>Promise.resolve(body)});"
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


# -- S144-T-1847: lanes_uncovered shape ------------------------------------

@pytest.mark.parametrize("junk", ["5", "{}", "'top'", "{length:2}", "null"])
def test_non_array_uncovered_list_never_raises(junk):
    out = _run_node(
        "let err=null;"
        f"try{{renderWardHeat(host,good({{lanes_uncovered_ally:{junk},"
        f"lanes_uncovered_enemy:{junk}}}));}}catch(e){{err=String(e);}}"
        "out({err,state:host.dataset.whState,cells:cells()});"
    )
    assert out["err"] is None
    assert out["state"] == "ready"
    assert len(out["cells"]) == 8
    assert all(c["uncov"] == "0" for c in out["cells"])


def test_only_known_lanes_count_once_each():
    out = _run_node(
        "renderWardHeat(host,good({lanes_uncovered_ally:['top','top','xx',7,null,'MID'],"
        "lanes_uncovered_enemy:['constructor','jg']}));"
        "out({cells:cells()});"
    )
    uncov = [(i, c["lane"]) for i, c in enumerate(out["cells"]) if c["uncov"] == "1"]
    # ally row is cells 0..3, enemy row 4..7.
    assert uncov == [(0, "top"), (5, "jg")]


def test_comma_joined_entry_never_shares_a_signature_with_the_list():
    out = _run_node(
        "renderWardHeat(host,good({lanes_uncovered_ally:['top,jg']}));"
        "const first=cells().filter(c=>c.uncov==='1').length;"
        "renderWardHeat(host,good({lanes_uncovered_ally:['top','jg']}));"
        "const second=cells().filter(c=>c.uncov==='1').map(c=>c.lane);"
        "out({first,second});"
    )
    assert out["first"] == 0
    assert out["second"] == ["top", "jg"]


# -- S144-T-1848: bounded counts --------------------------------------------

@pytest.mark.parametrize("junk", ["1e10", "2**31", "2**32+1", "-3", "'3'", "NaN",
                                  "Infinity", "true", "1000"])
def test_junk_count_reads_zero(junk):
    out = _run_node(
        f"renderWardHeat(host,good({{counts:{{ally:{{top:{junk},jg:0,mid:0,bot:0}},"
        "enemy:{top:0,jg:0,mid:0,bot:0}}}));"
        "out({cell:cells()[0]});"
    )
    assert out["cell"]["count"] == ""
    assert out["cell"]["tip"] == "ally top: 0 wards in last 90s"


def test_real_counts_floor_and_render():
    out = _run_node(
        "renderWardHeat(host,good({counts:{ally:{top:2.7,jg:999,mid:0,bot:1},"
        "enemy:{top:0,jg:0,mid:0,bot:0}}}));"
        "out({counts:cells().slice(0,4).map(c=>c.count)});"
    )
    assert out["counts"] == ["2", "999", "", "1"]


def test_signature_follows_the_rendered_count():
    out = _run_node(
        "renderWardHeat(host,good({counts:{ally:{top:2**32+1,jg:0,mid:0,bot:0},"
        "enemy:{top:0,jg:0,mid:0,bot:0}}}));"
        "const a=cells()[0].count;"
        "renderWardHeat(host,good({counts:{ally:{top:1,jg:0,mid:0,bot:0},"
        "enemy:{top:0,jg:0,mid:0,bot:0}}}));"
        "out({a,b:cells()[0].count});"
    )
    assert out == {"a": "", "b": "1"}


# -- S144-T-1849: hung / throwing / reset fetch ------------------------------

def test_hung_fetch_times_out_and_its_late_answer_is_dropped():
    out = _run_node(
        "__test._WH_CFG.timeoutMs=20;__test._WH_CFG.intervalMs=0;"
        "let calls=0;let resolve;"
        "globalThis.fetch=(u,o)=>{calls++;return new Promise(r=>{resolve=r;});};"
        "fetchWardHeat();await settle(60);"
        "resolve(resp(good()));await settle();"
        "const afterLate=getCachedWardHeat();"
        "fetchWardHeat();"
        "out({calls,afterLate});"
    )
    assert out["afterLate"] is None, "a timed-out fetch's late answer must be dropped"
    assert out["calls"] == 2, "the in-flight flag must clear after the timeout"


def test_timeout_aborts_the_request():
    out = _run_node(
        "__test._WH_CFG.timeoutMs=20;let aborted=false;"
        "globalThis.fetch=(u,o)=>{o.signal.addEventListener('abort',()=>{aborted=true;});"
        "return new Promise(()=>{});};"
        "fetchWardHeat();await settle(60);out({aborted});"
    )
    assert out["aborted"] is True


def test_sync_throwing_fetch_never_raises_or_pins_the_flag():
    out = _run_node(
        "__test._WH_CFG.intervalMs=0;let calls=0;"
        "globalThis.fetch=()=>{calls++;throw new TypeError('boom');};"
        "let err=null;try{fetchWardHeat();fetchWardHeat();}catch(e){err=String(e);}"
        "out({err,calls});"
    )
    assert out == {"err": None, "calls": 2}


def test_reset_drops_an_in_flight_answer():
    out = _run_node(
        "let resolve;globalThis.fetch=()=>new Promise(r=>{resolve=r;});"
        "fetchWardHeat();_resetWardHeat();"
        "resolve(resp(good()));await settle();"
        "out({cached:getCachedWardHeat()});"
    )
    assert out["cached"] is None


# -- S144-T-1850: retry cadence + stale expiry -------------------------------

def test_failed_fetch_is_not_retried_every_tick():
    out = _run_node(
        "let t=1000;__test._clock.now=()=>t;let calls=0;"
        "globalThis.fetch=()=>{calls++;return Promise.resolve(resp(null,false));};"
        "fetchWardHeat();await settle();"
        "t+=500;fetchWardHeat();await settle();"
        "const early=calls;"
        "t+=__test._WH_CFG.intervalMs;fetchWardHeat();await settle();"
        "out({early,late:calls});"
    )
    assert out == {"early": 1, "late": 2}


def test_stale_payload_is_not_served_after_failures():
    out = _run_node(
        "let t=1000;__test._clock.now=()=>t;let fail=false;"
        "globalThis.fetch=()=>Promise.resolve(fail?resp(null,false):resp(good()));"
        "fetchWardHeat();await settle();"
        "const fresh=getCachedWardHeat()!==null;"
        "fail=true;"
        "for(let i=0;i<10;i++){t+=__test._WH_CFG.intervalMs;fetchWardHeat();await settle(5);}"
        "out({fresh,stale:getCachedWardHeat()});"
    )
    assert out["fresh"] is True
    assert out["stale"] is None


def test_good_payload_is_served_within_the_stale_window():
    out = _run_node(
        "let t=1000;__test._clock.now=()=>t;"
        "globalThis.fetch=()=>Promise.resolve(resp(good()));"
        "fetchWardHeat();await settle();"
        "t+=__test._WH_CFG.staleMs-1;"
        "out({ok:getCachedWardHeat()!==null});"
    )
    assert out["ok"] is True


# -- S144-T-1851: payload shape ----------------------------------------------

@pytest.mark.parametrize("body", [
    "good({ok:'false'})", "good({ok:1})", "{ok:true}", "good({counts:[]})",
    "good({counts:{ally:{top:1}}})", "good({counts:{ally:null,enemy:{}}})", "[]",
])
def test_malformed_body_is_never_cached(body):
    out = _run_node(
        f"let landed=0;globalThis.fetch=()=>Promise.resolve(resp({body}));"
        "fetchWardHeat(()=>{landed++;});await settle();"
        f"renderWardHeat(host,{body});"
        "out({cached:getCachedWardHeat(),landed,state:host.dataset.whState,"
        "html:host.innerHTML});"
    )
    assert out["cached"] is None
    assert out["landed"] == 0
    assert out["state"] == "empty"
    assert "no wards yet" in out["html"]


def test_valid_body_is_cached_and_rendered():
    out = _run_node(
        "let landed=0;globalThis.fetch=()=>Promise.resolve(resp(good()));"
        "fetchWardHeat(()=>{landed++;});await settle();"
        "renderWardHeat(host,getCachedWardHeat());"
        "out({landed,state:host.dataset.whState,cells:cells()});"
    )
    assert out["landed"] == 1
    assert out["state"] == "ready"
    assert [c["count"] for c in out["cells"]] == ["1", "", "2", "", "", "", "", "3"]
    assert [c["uncov"] for c in out["cells"]][:4] == ["0", "0", "0", "1"]
