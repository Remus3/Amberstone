# arch: s144 true-audit - panel visibility gate DOM-wrapper hardening | section=web | frozen=no
"""True-audit (s144 lane 8) of web/js/panels/panel_visibility.js, the
per-mode PANEL VISIBILITY gate (settings card + body[data-mode] apply).

The pure core is pinned by web/js/panels/panel_visibility.test.mjs; this
file drives the DOM wrapper in node against a minimal fake document and
fake Web Storage, so no browser is needed. Each class pins one finding
(S144-T-1966..1970):

- When localStorage refused the write (quota, private mode) or the read
  (SecurityError), a checkbox toggle did NOTHING: _saveBlob dropped the
  blob and applyPanelVisibility re-read storage, so the panel stayed shown
  while the box read unchecked - against the comment's "the in-DOM state
  still applied this session".
- initPanelVisibility ran the settings-card build and the boot apply in
  ONE try, so a card build that threw skipped the apply and every hidden
  pref was ignored until the next mode change, silently.
- GAME_MODE_TAGS was Object.freeze(new Set(...)), which does not freeze a
  Set: any importer could add "client" to the exported in-game tag set.
- Stored contexts and panel prefs were read through the prototype chain,
  so a polluted Object.prototype key hid a panel from an empty blob.
- Each checkbox's accessible name carried the raw context id
  ("Coach Decisions - in-game-sr") instead of the tab's label.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "panel_visibility.js"

# A minimal DOM + Web Storage stand-in: just the calls the module makes.
_PRELUDE = r"""
class El {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = [];
    this.attrs = {}; this.dataset = {}; this.listeners = {}; this.className = "";
    this.id = ""; this._text = ""; }
  set textContent(v) { this._text = String(v); this.children = []; }
  get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); }
  appendChild(c) { this.children.push(c); return c; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; }
  addEventListener(t, fn) { (this.listeners[t] ||= []).push(fn); }
  fire(t, ev) { for (const fn of this.listeners[t] || []) fn(ev || { target: this }); }
  focus() { globalThis.document.activeElement = this; }
  *walk() { for (const c of this.children) { yield c; yield* c.walk(); } }
  _match(sel) { return sel.startsWith(".") ? this.className.split(/\s+/).includes(sel.slice(1))
    : this.tagName === sel.toUpperCase(); }
  querySelectorAll(sel) { return [...this.walk()].filter((e) => e._match(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
}
function makeStore(o) {
  const m = new Map();
  return {
    getItem(k) { if (o.getThrows) throw new Error("SecurityError"); return m.has(k) ? m.get(k) : null; },
    setItem(k, v) { if (o.setThrows) throw new Error("QuotaExceededError"); m.set(k, String(v)); },
    _m: m, _o: o,
  };
}
const body = new El("body");
globalThis.document = { body, activeElement: null, createElement: (t) => new El(t),
  getElementById: (id) => [...body.walk()].find((e) => e.id === id) || null };
globalThis.localStorage = makeStore({});
globalThis.sessionStorage = makeStore({});
const add = (tag, id, parent) => { const e = new El(tag); e.id = id; (parent || body).appendChild(e); return e; };
const KEY = "rc-panel-visibility";
const box = (panelId) => document.getElementById("panel-visibility-card")
  .querySelectorAll("input").find((c) => c.dataset.pvPanel === panelId);
const toggle = (panelId, on) => { const cb = box(panelId); cb.checked = on; cb.fire("change"); return cb; };
const warns = [];
console.warn = (...a) => warns.push(a.map(String).join(" "));
body.dataset.mode = "sr";
const settings = add("div", "settings-body");
const coach = add("div", "coach-decisions");
const trend = add("div", "session-trend");
"""


def _run(script: str) -> dict:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    full = _PRELUDE + script.replace("__URI__", MODULE.resolve().as_uri())
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30, check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout.strip().splitlines()[-1])


# -- characterization: the documented behaviour stays ----------------------


class TestCharacterization:
    def test_toggle_hides_persists_and_reshows(self):
        out = _run("""
const m = await import("__URI__");
m.initPanelVisibility();
toggle("coach-decisions", false);
const hidden = coach.dataset.pvHidden || null;
const stored = JSON.parse(localStorage.getItem(KEY))["in-game-sr"]["coach-decisions"];
toggle("coach-decisions", true);
console.log(JSON.stringify({ hidden, stored, after: coach.dataset.pvHidden || null,
  trend: trend.dataset.pvHidden || null }));
""")
        assert out == {"hidden": "1", "stored": False, "after": None, "trend": None}

    def test_pref_is_per_context(self):
        out = _run("""
localStorage.setItem(KEY, JSON.stringify({ "in-game-aram": { "coach-decisions": false } }));
const m = await import("__URI__");
m.initPanelVisibility();
const sr = coach.dataset.pvHidden || null;
body.dataset.mode = "aram";
m.applyPanelVisibility();
const aram = coach.dataset.pvHidden || null;
body.dataset.mode = "client";
m.applyPanelVisibility();
console.log(JSON.stringify({ sr, aram, out: coach.dataset.pvHidden || null }));
""")
        assert out == {"sr": None, "aram": "1", "out": None}

    def test_overlay_shell_is_left_alone(self):
        out = _run("""
localStorage.setItem(KEY, JSON.stringify({ "in-game-sr": { "coach-decisions": false } }));
body.dataset.shell = "overlay";
const m = await import("__URI__");
m.applyPanelVisibility();
console.log(JSON.stringify({ hidden: coach.dataset.pvHidden || null }));
""")
        assert out == {"hidden": None}

    def test_card_builds_once_with_five_tabs(self):
        out = _run("""
const m = await import("__URI__");
m.initPanelVisibility();
m.buildPanelVisibilitySettings();
const cards = settings.children.filter((c) => c.id === "panel-visibility-card").length;
const tabs = document.getElementById("panel-visibility-card").querySelectorAll(".pv-tab")
  .map((t) => t.dataset.pvTab);
console.log(JSON.stringify({ cards, tabs }));
""")
        assert out == {
            "cards": 1,
            "tabs": ["in-game-sr", "in-game-aram", "in-game-arena", "in-game-tft", "out-game"],
        }


# -- S144-T-1966: a refused storage write or read never drops the toggle ----


class TestStorageRefusedKeepsTheToggle:
    def test_write_refused_still_hides_the_panel_this_session(self):
        out = _run("""
localStorage._o.setThrows = true;
const m = await import("__URI__");
m.initPanelVisibility();
const cb = toggle("coach-decisions", false);
const hidden = coach.dataset.pvHidden || null;
body.dataset.mode = "aram";
m.applyPanelVisibility();
const aram = coach.dataset.pvHidden || null;
body.dataset.mode = "sr";
m.applyPanelVisibility();
console.log(JSON.stringify({ box: cb.checked, hidden, aram, back: coach.dataset.pvHidden || null }));
""")
        assert out == {"box": False, "hidden": "1", "aram": None, "back": "1"}

    def test_read_refused_still_hides_the_panel_this_session(self):
        out = _run("""
localStorage._o.getThrows = true;
localStorage._o.setThrows = true;
const m = await import("__URI__");
m.initPanelVisibility();
toggle("coach-decisions", false);
console.log(JSON.stringify({ hidden: coach.dataset.pvHidden || null }));
""")
        assert out == {"hidden": "1"}

    def test_a_second_toggle_builds_on_the_unsaved_first(self):
        out = _run("""
localStorage._o.setThrows = true;
const m = await import("__URI__");
m.initPanelVisibility();
toggle("coach-decisions", false);
toggle("session-trend", false);
console.log(JSON.stringify({ coach: coach.dataset.pvHidden || null,
  trend: trend.dataset.pvHidden || null }));
""")
        assert out == {"coach": "1", "trend": "1"}

    def test_rows_redrawn_on_a_tab_switch_show_the_unsaved_state(self):
        out = _run("""
localStorage._o.setThrows = true;
const m = await import("__URI__");
m.initPanelVisibility();
toggle("coach-decisions", false);
const card = document.getElementById("panel-visibility-card");
const tabs = card.querySelectorAll(".pv-tab");
tabs[1].fire("click");
tabs[0].fire("click");
console.log(JSON.stringify({ box: box("coach-decisions").checked }));
""")
        assert out == {"box": False}

    def test_storage_wins_again_once_a_write_lands(self):
        out = _run("""
localStorage._o.setThrows = true;
const m = await import("__URI__");
m.initPanelVisibility();
toggle("coach-decisions", false);
localStorage._o.setThrows = false;
toggle("session-trend", false);
const stored = JSON.parse(localStorage.getItem(KEY))["in-game-sr"];
// another writer (a second dashboard window) changes the stored prefs:
localStorage.setItem(KEY, JSON.stringify({ "in-game-sr": {} }));
m.applyPanelVisibility();
console.log(JSON.stringify({ stored, coach: coach.dataset.pvHidden || null }));
""")
        assert out["stored"]["coach-decisions"] is False
        assert out["stored"]["session-trend"] is False
        assert out["coach"] is None


# -- S144-T-1967: a card build failure never skips the boot apply -----------


class TestInitIsolatesTheTwoSteps:
    def test_build_throwing_still_applies_stored_prefs(self):
        out = _run("""
localStorage.setItem(KEY, JSON.stringify({ "in-game-sr": { "coach-decisions": false } }));
settings.appendChild = () => { throw new Error("boom"); };
const m = await import("__URI__");
m.initPanelVisibility();
console.log(JSON.stringify({ hidden: coach.dataset.pvHidden || null,
  warned: warns.some((w) => w.includes("boom")) }));
""")
        assert out == {"hidden": "1", "warned": True}

    def test_apply_throwing_never_escapes_init(self):
        out = _run("""
const m = await import("__URI__");
const real = document.getElementById;
document.getElementById = (id) => { if (id === "coach-decisions") throw new Error("apply-boom"); return real(id); };
m.initPanelVisibility();
console.log(JSON.stringify({ card: !!real("panel-visibility-card"),
  warned: warns.some((w) => w.includes("apply-boom")) }));
""")
        assert out == {"card": True, "warned": True}


# -- S144-T-1968: the exported in-game tag set is really read-only ----------


class TestGameModeTagsReadOnly:
    def test_add_delete_clear_refused_and_set_unchanged(self):
        out = _run("""
const m = await import("__URI__");
const tries = {};
for (const [k, f] of [["add", () => m.GAME_MODE_TAGS.add("client")],
                      ["delete", () => m.GAME_MODE_TAGS.delete("sr")],
                      ["clear", () => m.GAME_MODE_TAGS.clear()]]) {
  try { f(); tries[k] = "ok"; } catch (e) { tries[k] = e.constructor.name; }
}
console.log(JSON.stringify({ tries, tags: [...m.GAME_MODE_TAGS].sort(),
  has: m.GAME_MODE_TAGS.has("aram"), size: m.GAME_MODE_TAGS.size,
  isSet: m.GAME_MODE_TAGS instanceof Set }));
""")
        assert out == {
            "tries": {"add": "TypeError", "delete": "TypeError", "clear": "TypeError"},
            "tags": ["aram", "arena", "brawl", "sr", "tft"],
            "has": True,
            "size": 5,
            "isSet": True,
        }


# -- S144-T-1969: stored prefs are read own-property only -------------------


class TestOwnPropertyReads:
    def test_polluted_context_key_is_not_a_pref(self):
        out = _run("""
const m = await import("__URI__");
Object.prototype["in-game-sr"] = { "coach-decisions": false };
const v = m.readVisibility("{}")["in-game-sr"]["coach-decisions"];
delete Object.prototype["in-game-sr"];
console.log(JSON.stringify({ v }));
""")
        assert out == {"v": True}

    def test_polluted_legacy_key_is_not_migrated(self):
        out = _run("""
const m = await import("__URI__");
Object.prototype["in-game"] = { "coach-decisions": false };
const v = m.readVisibility("{}")["in-game-aram"]["coach-decisions"];
delete Object.prototype["in-game"];
console.log(JSON.stringify({ v }));
""")
        assert out == {"v": True}

    def test_polluted_panel_key_is_not_a_pref(self):
        out = _run("""
const m = await import("__URI__");
Object.prototype["session-trend"] = false;
const v = m.readVisibility('{"in-game-sr": {}}')["in-game-sr"]["session-trend"];
delete Object.prototype["session-trend"];
console.log(JSON.stringify({ v }));
""")
        assert out == {"v": True}


# -- S144-T-1970: each checkbox is named with the tab's label ---------------


class TestCheckboxAccessibleName:
    def test_label_uses_the_tab_label_not_the_context_id(self):
        out = _run("""
const m = await import("__URI__");
m.initPanelVisibility();
const card = document.getElementById("panel-visibility-card");
const sr = box("coach-decisions").getAttribute("aria-label");
card.querySelectorAll(".pv-tab")[4].fire("click");
const og = box("coach-decisions").getAttribute("aria-label");
console.log(JSON.stringify({ sr, og, ctx: box("coach-decisions").dataset.pvContext }));
""")
        assert out == {
            "sr": "Coach Decisions - SR",
            "og": "Coach Decisions - OUT-OF-GAME",
            "ctx": "out-game",
        }
