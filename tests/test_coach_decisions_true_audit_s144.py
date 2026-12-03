# arch: true-audit s144 - coach decisions banner POST path + render + poll hardening | section=web | frozen=no
"""Node-driven true-audit tests for ``web/js/panels/coach_decisions.js``.

S144-T-1860..1865. Each test imports the REAL module under a minimal fake DOM
and a stubbed ``globalThis.fetch`` and drives it through its real surface:
the exported renders, the poll the module registers with ``setInterval`` and
the click listeners on the buttons it draws. Nothing here pins source text.
Timers run 20x faster than wall time (the prelude scales ``setTimeout``).

  1860  the POST path keeps ":" raw. Every live decision id carries ":" and
        dashboard/routes_diag.py compares the raw path segment with the
        pending id (no percent-decoding), so "%3A" got 404 on every click.
  1861  the buttons are the decision's own string options plus SKIP; no
        options means SKIP alone (the route rejects CONTEST / GIVE for a
        decision that does not list them), and a non-string option never
        throws out of the render.
  1862  a junk pending entry (null, a string, an array, a non-string or
        blank id) is skipped instead of throwing out of the render, and a
        repeated id draws one row.
  1863  a POST that never answers is rolled back after the timeout, the
        banner hides exactly when it holds no row, an empty pending list no
        longer wipes the row that is fading out, and a throwing localStorage
        no longer fails the click.
  1864  a poll asked for before a choice was recorded never resurrects the
        answered decision, and a poll that never answers is given up so the
        next poll fetches fresh instead of rejoining the hung request.
  1865  renderRecentCoachCalls skips junk entries, never throws on a
        non-string choice, and builds its class from a sanitised token.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "coach_decisions.js"

_PRELUDE = r"""
const SCALE = 20;
const realST = globalThis.setTimeout;
globalThis.setTimeout = (f, ms, ...a) => realST(f, Math.max(0, (ms || 0) / SCALE), ...a);
const intervals = [];
globalThis.setInterval = (f, ms) => { intervals.push({f, ms}); return intervals.length; };
const settle = (ms = 30) => new Promise(r => realST(r, ms));
const out = (o) => process.stdout.write(JSON.stringify(o));

class FakeNode {
  constructor(tag) {
    this.tagName = tag; this.children = []; this.parent = null;
    this.dataset = {}; this.hidden = false; this.className = '';
    this.listeners = {}; this.disabled = false; this.type = '';
    this._text = ''; this._html = '';
    const self = this;
    this.classList = {
      add(c) { const s = self.className.split(' ').filter(Boolean);
               if (!s.includes(c)) s.push(c); self.className = s.join(' '); },
      remove(c) { self.className = self.className.split(' ')
                    .filter(x => x && x !== c).join(' '); },
      contains(c) { return self.className.split(' ').includes(c); },
    };
  }
  appendChild(c) { c.parent = this; this.children.push(c); return c; }
  remove() {
    if (!this.parent) return;
    const i = this.parent.children.indexOf(this);
    if (i >= 0) this.parent.children.splice(i, 1);
    this.parent = null;
  }
  set innerHTML(v) {
    for (const c of this.children) c.parent = null;
    this.children = []; this._html = String(v);
  }
  get innerHTML() { return this._html; }
  set textContent(v) { this._text = String(v); }
  get textContent() { return this._text; }
  addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); }
  click() { for (const f of this.listeners.click || []) f(); }
  querySelectorAll(tag) {
    const found = [];
    const walk = (n) => { for (const c of n.children) { if (c.tagName === tag) found.push(c); walk(c); } };
    walk(this);
    return found;
  }
}
const els = {};
const mk = (id, tag) => { const n = new FakeNode(tag); n.id = id; els[id] = n; return n; };
const section = mk('coach-decisions', 'section'); section.hidden = true;
const list = mk('coach-decisions-list', 'ol');
if (globalThis.__WITH_RECENT) {
  mk('recent-coach-calls', 'section'); mk('recent-coach-calls-list', 'ol');
  mk('recent-coach-calls-empty', 'p');
}
globalThis.document = {
  hidden: false,
  getElementById: (id) => els[id] || null,
  createElement: (tag) => new FakeNode(tag),
};
let token = null;
globalThis.localStorage = { getItem: (k) => (k === 'rc_dash_token' ? token : null) };
const resp = (body, ok = true, status = 200) => {
  const r = { ok, status, json: () => Promise.resolve(body) };
  r.clone = () => resp(body, ok, status);
  return r;
};
const calls = [];
let handler = (url, init) => Promise.resolve(resp({pending: []}));
globalThis.fetch = (url, init) => { calls.push({url: String(url), init: init || {}}); return handler(url, init); };
const hang = () => new Promise(() => {});
const rows = () => list.children.map(li => li.dataset.id);
const buttons = (i = 0) => list.children[i].children[1].children;
const choices = (i = 0) => buttons(i).map(b => b.dataset.choice);
const posts = () => calls.filter(c => c.init.method === 'POST');
const dec = (id, over) => Object.assign({id, type: 'objective_contest', title: 'Dragon in 45s',
  subtitle: 'Missing: Vi (river)', options: ['contest', 'give'], created_at_unix: 1}, over || {});
// A stand-in for dashboard/routes_diag.py _serve_decision_choice_post: the raw
// path segment must equal a pending id (it never percent-decodes).
let pendingIds = new Set();
const route = (url, init) => {
  const seg = String(url).slice('/api/decisions/'.length);
  if (!pendingIds.has(seg)) return Promise.resolve(resp({error: 'id not pending'}, false, 404));
  pendingIds.delete(seg);
  return Promise.resolve(resp({ok: true, id: seg}));
};
"""


def _node() -> str:
    exe = shutil.which("node")
    if not exe:
        pytest.skip("node not on PATH")
    return exe


def _run(body: str, *, recent: bool = False) -> dict:
    uri = MODULE.as_uri()
    pre = "globalThis.__WITH_RECENT = " + ("true" if recent else "false") + ";"
    script = (
        pre + _PRELUDE
        + "(async () => {"
        + body.replace("__URI__", uri)
        + "})().catch(e => { process.stdout.write(JSON.stringify({__err: String(e && e.stack || e)})); });"
    )
    proc = subprocess.run(
        [_node(), "--input-type=module", "-e", script],
        check=False, capture_output=True, text=True, timeout=60, cwd=str(REPO),
    )
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    assert "__err" not in data, data.get("__err")
    return data


_IMPORT = "const M = await import('__URI__'); await settle();"


# -- characterization ---------------------------------------------------------

def test_a_pending_decision_renders_one_row_with_its_options_and_skip():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('objective_contest:Dragon:300')]);
      const li = list.children[0];
      out({rows: rows(), hidden: section.hidden, type: li.dataset.type,
           title: li.children[0].children[0].textContent,
           sub: li.children[0].children[1].textContent,
           choices: choices(), labels: buttons().map(b => b.textContent),
           polls: intervals.map(i => i.ms)});
    """)
    assert d["rows"] == ["objective_contest:Dragon:300"]
    assert d["hidden"] is False
    assert d["type"] == "objective_contest"
    assert d["title"] == "Dragon in 45s"
    assert d["sub"] == "Missing: Vi (river)"
    assert d["choices"] == ["contest", "give", "skip"]
    assert d["labels"] == ["CONTEST", "GIVE", "SKIP"]
    assert d["polls"] == [1500]


def test_a_rejected_post_rolls_the_row_back():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => Promise.resolve(resp({error: 'x'}, false, 400));
      buttons()[0].click(); await settle();
      out({rows: rows(), disabled: buttons().map(b => b.disabled),
           cls: list.children[0].className, posts: posts().length});
    """)
    assert d["rows"] == ["a:1"]
    assert d["disabled"] == [False, False, False]
    assert "resolving" not in d["cls"]
    assert d["posts"] == 1


def test_the_token_header_rides_the_post_when_set():
    d = _run(_IMPORT + """
      token = 'tok-1';
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => Promise.resolve(resp({ok: true}));
      buttons()[2].click(); await settle();
      const p = posts()[0];
      out({hdr: p.init.headers['X-RC-Token'], body: p.init.body,
           ctype: p.init.headers['Content-Type']});
    """)
    assert d["hdr"] == "tok-1"
    assert json.loads(d["body"]) == {"choice": "skip"}
    assert d["ctype"] == "application/json"


# -- S144-T-1860 ----------------------------------------------------------------

def test_1860_post_path_keeps_colon_raw_so_the_route_finds_the_id():
    d = _run(_IMPORT + """
      const id = 'objective_contest:Dragon:300';
      pendingIds = new Set([id]);
      M.renderCoachDecisions([dec(id)]);
      handler = route;
      buttons()[0].click(); await settle(60);
      out({url: posts()[0].url, rows: rows(), hidden: section.hidden,
           left: [...pendingIds]});
    """)
    assert d["url"] == "/api/decisions/objective_contest:Dragon:300"
    assert d["left"] == []          # the route recorded it
    assert d["rows"] == []          # and the row faded out
    assert d["hidden"] is True


def test_1860_other_reserved_characters_are_still_encoded():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a/b?c#d e%:1')]);
      handler = () => Promise.resolve(resp({ok: true}));
      buttons()[0].click(); await settle();
      out({url: posts()[0].url});
    """)
    assert d["url"] == "/api/decisions/a%2Fb%3Fc%23d%20e%25:1"


# -- S144-T-1861 ----------------------------------------------------------------

def test_1861_no_options_offers_skip_alone():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1', {options: []}), dec('b:2', {options: undefined}),
                              dec('c:3', {options: 'contest'})]);
      out({c0: choices(0), c1: choices(1), c2: choices(2)});
    """)
    assert d == {"c0": ["skip"], "c1": ["skip"], "c2": ["skip"]}


def test_1861_junk_options_are_dropped_and_never_throw():
    d = _run(_IMPORT + """
      let err = null;
      try {
        M.renderCoachDecisions([dec('a:1', {options: [5, null, '', '  ', 'x'.repeat(33),
          'safe', 'safe', {}, 'punish']})]);
      } catch (e) { err = String(e); }
      out({err, rows: rows(), c: list.children.length ? choices() : null});
    """)
    assert d["err"] is None
    assert d["rows"] == ["a:1"]
    assert d["c"] == ["safe", "punish", "skip"]


def test_1861_a_listed_skip_keeps_its_place_and_is_not_doubled():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1', {options: ['reset', 'skip', 'force']})]);
      out({c: choices()});
    """)
    assert d["c"] == ["reset", "skip", "force"]


# -- S144-T-1862 ----------------------------------------------------------------

@pytest.mark.parametrize("junk", ["null", "'str'", "[1, 2]", "{id: 5}", "{id: ''}",
                                   "{id: null}", "{title: 'no id'}", "7"])
def test_1862_a_junk_entry_is_skipped_not_thrown(junk):
    d = _run(_IMPORT + """
      let err = null;
      try { M.renderCoachDecisions([__JUNK__, dec('b:2')]); } catch (e) { err = String(e); }
      out({err, rows: rows(), hidden: section.hidden});
    """.replace("__JUNK__", junk))
    assert d["err"] is None
    assert d["rows"] == ["b:2"]
    assert d["hidden"] is False


def test_1862_a_junk_entry_in_a_poll_no_longer_freezes_stale_rows():
    d = _run("""
      handler = () => Promise.resolve(resp({pending: [dec('old:1')]}));
    """ + _IMPORT + """
      const before = rows();
      handler = () => Promise.resolve(resp({pending: [null, dec('new:2')]}));
      await intervals[0].f(); await settle();
      out({before, after: rows()});
    """)
    assert d["before"] == ["old:1"]
    assert d["after"] == ["new:2"]


def test_1862_a_repeated_id_draws_one_row():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('b:2'), dec('b:2', {title: 'dup'})]);
      out({rows: rows(), title: list.children[0].children[0].children[0].textContent});
    """)
    assert d["rows"] == ["b:2"]
    assert d["title"] == "Dragon in 45s"


def test_1862_an_all_junk_list_hides_the_banner():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1')]);
      const shown = section.hidden;
      M.renderCoachDecisions([null, {id: 3}]);
      out({shown, hidden: section.hidden, rows: rows()});
    """)
    assert d["shown"] is False
    assert d["hidden"] is True
    assert d["rows"] == []


# -- S144-T-1863 ----------------------------------------------------------------

def test_1863_a_hung_post_is_rolled_back_after_the_timeout():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => hang();
      buttons()[0].click(); await settle(20);
      const during = buttons().map(b => b.disabled);
      await settle(8000 / SCALE + 120);
      out({during, after: buttons().map(b => b.disabled),
           cls: list.children[0].className,
           signal: !!posts()[0].init.signal});
    """)
    assert d["during"] == [True, True, True]
    assert d["after"] == [False, False, False]
    assert "resolving" not in d["cls"]
    assert d["signal"] is True


def test_1863_after_a_hung_post_an_empty_list_hides_the_banner():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => hang();
      buttons()[0].click();
      await settle(8000 / SCALE + 120);
      M.renderCoachDecisions([]);
      out({hidden: section.hidden, rows: rows()});
    """)
    assert d["rows"] == []
    assert d["hidden"] is True


def test_1863_an_empty_list_does_not_wipe_the_row_fading_out():
    d = _run(_IMPORT + """
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => Promise.resolve(resp({ok: true}));
      buttons()[0].click();
      for (let i = 0; i < 5; i++) await Promise.resolve();
      M.renderCoachDecisions([]);
      const during = {rows: rows(), hidden: section.hidden};
      await settle(240 / SCALE + 40);
      out({during, after: {rows: rows(), hidden: section.hidden}});
    """)
    assert d["during"] == {"rows": ["a:1"], "hidden": False}
    assert d["after"] == {"rows": [], "hidden": True}


def test_1863_a_throwing_local_storage_does_not_fail_the_click():
    d = _run(_IMPORT + """
      globalThis.localStorage = { getItem() { throw new Error('SecurityError'); } };
      M.renderCoachDecisions([dec('a:1')]);
      handler = () => Promise.resolve(resp({ok: true}));
      buttons()[0].click(); await settle(60);
      out({posts: posts().length,
           hdr: posts().length ? ('X-RC-Token' in posts()[0].init.headers) : 'none',
           rows: rows()});
    """)
    assert d["posts"] == 1
    assert d["hdr"] is False
    assert d["rows"] == []


# -- S144-T-1864 ----------------------------------------------------------------

def test_1864_a_poll_asked_before_the_choice_never_resurrects_it():
    d = _run("""
      handler = () => Promise.resolve(resp({pending: [dec('a:1')]}));
    """ + _IMPORT + """
      const first = rows();
      let release;
      handler = (url, init) => (init && init.method === 'POST')
        ? Promise.resolve(resp({ok: true}))
        : new Promise(r => { release = () => r(resp({pending: [dec('a:1')]})); });
      const p = intervals[0].f();
      await settle(5);
      buttons()[0].click();
      await settle(240 / SCALE + 40);
      const faded = rows();
      release(); await p; await settle();
      out({first, faded, after: rows(), hidden: section.hidden});
    """)
    assert d["first"] == ["a:1"]
    assert d["faded"] == []
    assert d["after"] == []
    assert d["hidden"] is True


def test_1864_a_hung_poll_is_given_up_and_the_next_poll_fetches_fresh():
    d = _run("""
      handler = () => hang();
    """ + _IMPORT + """
      await settle(6000 / SCALE + 60);
      handler = (url, init) => Promise.resolve(resp({pending: [dec('fresh:1')]}));
      await intervals[0].f(); await settle();
      const gets = calls.filter(c => c.url === '/api/decisions');
      out({rows: rows(), gets: gets.length, signal: !!gets[gets.length - 1].init.signal});
    """)
    assert d["rows"] == ["fresh:1"]
    assert d["gets"] == 2
    assert d["signal"] is True


def test_1864_after_a_timeout_every_poll_keeps_bypassing_the_hung_entry():
    # dedupFetch never evicts the never-settling first request, so a poll
    # that went back to the coalesced path would rejoin it and stall again.
    d = _run("""
      handler = () => hang();
    """ + _IMPORT + """
      await settle(6000 / SCALE + 60);
      handler = () => Promise.resolve(resp({pending: [dec('a:1')]}));
      await intervals[0].f(); await settle();
      handler = () => Promise.resolve(resp({pending: [dec('b:2')]}));
      await intervals[0].f(); await settle();
      const gets = calls.filter(c => c.url === '/api/decisions');
      out({signals: gets.map(g => !!g.init.signal), rows: rows()});
    """)
    assert d["signals"] == [False, True, True]
    assert d["rows"] == ["b:2"]


def test_1864_one_poll_in_flight_at_a_time_on_the_bypass_path():
    # On the bypass path nothing coalesces, so without the in-flight guard
    # every 1.5 s tick against a stalled route would open another request.
    d = _run("""
      handler = () => hang();
    """ + _IMPORT + """
      await settle(6000 / SCALE + 60);
      const before = calls.length;
      intervals[0].f(); intervals[0].f(); intervals[0].f();
      await settle(20);
      out({opened: calls.length - before});
    """)
    assert d["opened"] == 1

# -- S144-T-1865 ----------------------------------------------------------------

def test_1865_recent_calls_skip_junk_and_never_throw_on_a_bad_choice():
    d = _run(_IMPORT + """
      let err = null;
      try {
        M.renderRecentCoachCalls([null, 'x', {id: 'a:1', choice: 5, title: 'T'},
          {id: 'b:2', choice: 'Cross Map<b>'}, {id: 'c:3', choice: 'contest', title: {}}]);
      } catch (e) { err = String(e); }
      const L = els['recent-coach-calls-list'].children;
      out({err, n: L.length, cls: L.map(li => li.className),
           text: L.map(li => li.children[2].textContent),
           titles: L.map(li => li.children[1].textContent),
           hidden: els['recent-coach-calls'].hidden});
    """, recent=True)
    assert d["err"] is None
    assert d["n"] == 3
    assert d["cls"] == ["recent-coach-call rcc-choice-skip",
                        "recent-coach-call rcc-choice-cross-map-b",
                        "recent-coach-call rcc-choice-contest"]
    assert d["text"] == ["SKIP", "CROSS MAP<B>", "CONTEST"]
    assert d["titles"] == ["T", "b:2", "c:3"]
    assert d["hidden"] is False


def test_1865_an_all_junk_log_reads_as_empty():
    d = _run(_IMPORT + """
      M.renderRecentCoachCalls([null, 3]);
      out({hidden: els['recent-coach-calls'].hidden,
           empty: els['recent-coach-calls-empty'].hidden});
    """, recent=True)
    assert d == {"hidden": True, "empty": False}
