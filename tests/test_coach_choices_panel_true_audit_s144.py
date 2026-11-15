# arch: s144 true-audit - coach choice chip panel hardening | section=web | frozen=no
"""True-audit (s144 lane 8) of web/js/panels/coach_choices.js, the RIGHT NOW
A/B/C chip panel.

Each class pins one finding (S144-T-1943..1948):

- renderCoachChoices runs inside main.js's envelope handler ahead of
  renderLead / renderCallouts / renderItemBuild / renderMinimap, so a throw
  here cuts every later panel short. A null entry or a non-string key /
  label / source_tag / rebranch_to used to throw a TypeError.
- More than three chips, or two chips with one key, broke the A/B/C <->
  Alt+1/2/3 mapping (the second "A" chip overwrote the first in the hotkey
  table and one click marked both selected).
- The repaint signature omitted expected_outcome (the chip tooltip stayed
  stale when only the outcome changed) and joined raw fields with ":" / "|",
  so two different chip sets could share one signature.
- A failed POST (non-2xx, network error) still showed the "PICKED" ack and
  the same key could never be re-sent.
- A throwing or absent localStorage aborted the POST entirely, and the POST
  carried no timeout.
- game_context carried whatever the state held (objects, NaN, megabyte
  strings) instead of the bounded snapshot the route accepts.

Browser-free: the module is imported in node with a stub document; window is
left undefined so the Alt+digit bind stays off.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "panels" / "coach_choices.js"

_PRELUDE = r"""
const mount = { innerHTML: "", hidden: true, _chips: [],
  querySelectorAll(sel) { return sel === ".rc-chip" ? mount._chips : []; } };
globalThis.document = {
  getElementById: (id) => (id === "rn-choices" ? mount : null),
  createElement: () => ({ className: "", textContent: "",
    classList: { add() {} }, remove() { this.removed = true; } }),
};
globalThis.requestAnimationFrame = (fn) => fn();
const calls = [];
let fetchImpl = async () => ({ ok: true, status: 200 });
globalThis.fetch = (url, opts) => { calls.push({ url, opts }); return fetchImpl(url, opts); };
let store = { getItem: () => null };
Object.defineProperty(globalThis, "localStorage", { configurable: true,
  get() { if (store === "throw") throw new Error("SecurityError"); return store; } });
function mkChip(key) {
  return { dataset: { key, label: "Contest", confidence: "mid", source: "" },
    bubbles: [], classList: { toggle() {} }, appendChild(b) { this.bubbles.push(b); } };
}
const tick = () => new Promise((r) => setTimeout(r, 5));
const chipCount = () => (mount.innerHTML.match(/class="rc-chip"/g) || []).length;
const m = await import("__URI__");
const I = m._internals;
"""


def _run(script: str) -> dict:
    node = shutil.which("node")
    if not node:  # pragma: no cover - node is present on Legion
        pytest.skip("node not on PATH")
    full = (_PRELUDE + script).replace("__URI__", MODULE.resolve().as_uri())
    res = subprocess.run(
        [node, "--input-type=module", "-e", full],
        capture_output=True, text=True, cwd=str(REPO), timeout=30, check=False,
    )
    assert res.returncode == 0, f"node failed: {res.stderr.strip()}"
    return json.loads(res.stdout.strip().splitlines()[-1])


# -- S144-T-1943: malformed entries never throw out of the render -----------


def test_null_entry_does_not_throw_and_valid_chip_still_paints():
    out = _run("""
let err = null;
try { m.renderCoachChoices({ coach: { choices: [null, 7, "x", [], { key: "A", label: "Go" }] } }); }
catch (e) { err = String(e); }
console.log(JSON.stringify({ err, n: chipCount(), hidden: mount.hidden,
  html: mount.innerHTML }));
""")
    assert out["err"] is None
    assert out["n"] == 1
    assert out["hidden"] is False
    assert 'data-key="A"' in out["html"]


def test_non_string_fields_do_not_throw_or_paint_object_text():
    out = _run("""
let err = null;
try { m.renderCoachChoices({ coach: { choices: [{ key: "B", label: 5,
  source_tag: 7, rebranch_to: 3, rebranch_when: "enemy shows",
  expected_outcome: {}, trigger: [], confidence: {} }] } }); }
catch (e) { err = String(e); }
console.log(JSON.stringify({ err, n: chipCount(), html: mount.innerHTML }));
""")
    assert out["err"] is None
    assert out["n"] == 1
    assert ">5<" in out["html"]
    assert "[object" not in out["html"]


def test_non_string_key_does_not_throw():
    out = _run("""
let err = null;
try { m.renderCoachChoices({ coach: { choices: [{ key: 1, label: "Go" }] } }); }
catch (e) { err = String(e); }
console.log(JSON.stringify({ err, n: chipCount() }));
""")
    assert out["err"] is None
    assert out["n"] == 1


def test_all_malformed_entries_hide_the_mount():
    out = _run("""
m.renderCoachChoices({ coach: { choices: [{ key: "A", label: "Go" }] } });
const shown = !mount.hidden;
m.renderCoachChoices({ coach: { choices: [null, 3] } });
console.log(JSON.stringify({ shown, hidden: mount.hidden, html: mount.innerHTML }));
""")
    assert out["shown"] is True
    assert out["hidden"] is True
    assert out["html"] == ""


# -- S144-T-1944: at most three chips, one per key ---------------------------


def test_more_than_three_choices_are_capped_at_three():
    out = _run("""
m.renderCoachChoices({ coach: { choices: ["A","B","C","D","E"].map((k) => ({ key: k, label: "L" + k })) } });
console.log(JSON.stringify({ n: chipCount(), d: mount.innerHTML.includes('data-key="D"') }))
""")
    assert out["n"] == 3
    assert out["d"] is False


def test_duplicate_key_paints_one_chip_first_wins():
    out = _run("""
m.renderCoachChoices({ coach: { choices: [{ key: "A", label: "first" }, { key: "a", label: "second" }, { key: "B", label: "third" }] } });
console.log(JSON.stringify({ n: chipCount(), first: mount.innerHTML.includes("first"),
  second: mount.innerHTML.includes("second") }));
""")
    assert out == {"n": 2, "first": True, "second": False}


# -- S144-T-1945: the repaint signature covers what is painted ---------------


def test_signature_changes_when_only_expected_outcome_changes():
    out = _run("""
const a = I._chipsSignature([{ key: "A", label: "Go", expected_outcome: "win lane" }]);
const b = I._chipsSignature([{ key: "A", label: "Go", expected_outcome: "lose lane" }]);
console.log(JSON.stringify({ same: a === b }));
""")
    assert out["same"] is False


def test_signature_has_no_delimiter_collision():
    out = _run("""
const a = I._chipsSignature([{ key: "A", label: "x:mid", confidence: "high" }]);
const b = I._chipsSignature([{ key: "A", label: "x", confidence: "mid:high" }]);
console.log(JSON.stringify({ same: a === b }));
""")
    assert out["same"] is False


def test_outcome_only_change_repaints_the_tooltip():
    out = _run("""
m.renderCoachChoices({ coach: { choices: [{ key: "A", label: "Go", expected_outcome: "old tip" }] } });
m.renderCoachChoices({ coach: { choices: [{ key: "A", label: "Go", expected_outcome: "new tip" }] } });
console.log(JSON.stringify({ html: mount.innerHTML }));
""")
    assert 'title="new tip"' in out["html"]


def test_identical_choices_do_not_repaint():
    out = _run("""
const ch = [{ key: "A", label: "Go", expected_outcome: "tip" }];
m.renderCoachChoices({ coach: { choices: ch } });
mount.innerHTML = "SENTINEL";
m.renderCoachChoices({ coach: { choices: JSON.parse(JSON.stringify(ch)) } });
console.log(JSON.stringify({ html: mount.innerHTML }));
""")
    assert out["html"] == "SENTINEL"


# -- S144-T-1946: the ack tells the truth and a failed pick can be retried ---


def test_successful_post_acks_picked_and_dedupes_a_repeat():
    out = _run("""
const chip = mkChip("A"); mount._chips = [chip];
I._activateChip(mount, chip, {}); await tick();
I._activateChip(mount, chip, {}); await tick();
console.log(JSON.stringify({ n: calls.length, texts: chip.bubbles.map((b) => b.textContent) }));
""")
    assert out == {"n": 1, "texts": ["PICKED"]}


def test_http_error_never_acks_picked_and_can_retry():
    out = _run("""
fetchImpl = async () => ({ ok: false, status: 500 });
const chip = mkChip("A"); mount._chips = [chip];
I._activateChip(mount, chip, {}); await tick();
I._activateChip(mount, chip, {}); await tick();
console.log(JSON.stringify({ n: calls.length, texts: chip.bubbles.map((b) => b.textContent) }));
""")
    assert out["n"] == 2
    assert "PICKED" not in out["texts"]
    assert out["texts"] and all(t == "NOT SAVED" for t in out["texts"])


def test_network_error_never_acks_picked_and_can_retry():
    out = _run("""
fetchImpl = async () => { throw new TypeError("Failed to fetch"); };
const chip = mkChip("B"); mount._chips = [chip];
I._activateChip(mount, chip, {}); await tick();
I._activateChip(mount, chip, {}); await tick();
console.log(JSON.stringify({ n: calls.length, texts: chip.bubbles.map((b) => b.textContent) }));
""")
    assert out["n"] == 2
    assert "PICKED" not in out["texts"]


def test_failed_post_does_not_unselect_a_newer_pick():
    out = _run("""
let release;
fetchImpl = () => new Promise((r) => { release = r; });
const a = mkChip("A"), b = mkChip("B"); mount._chips = [a, b];
I._activateChip(mount, a, {});
fetchImpl = async () => ({ ok: true, status: 200 });
I._activateChip(mount, b, {}); await tick();
release({ ok: false, status: 500 }); await tick();
I._activateChip(mount, b, {}); await tick();
console.log(JSON.stringify({ n: calls.length }));
""")
    # A's late failure must not clear B's selection, so re-pressing B is
    # still deduped: A once, B once.
    assert out["n"] == 2


# -- S144-T-1947: storage and transport failures --------------------------


def test_throwing_local_storage_still_posts_without_token():
    out = _run("""
store = "throw";
const ok = await I._postSelection(mkChip("A"), {});
const h = calls[0] ? calls[0].opts.headers : null;
console.log(JSON.stringify({ ok, n: calls.length, token: h ? ("X-RC-Token" in h) : null }));
""")
    assert out == {"ok": True, "n": 1, "token": False}


def test_absent_local_storage_still_posts():
    out = _run("""
store = undefined;
const ok = await I._postSelection(mkChip("A"), {});
console.log(JSON.stringify({ ok, n: calls.length }));
""")
    assert out == {"ok": True, "n": 1}


def test_stored_token_is_sent():
    out = _run("""
store = { getItem: (k) => (k === "rc_dash_token" ? "tok123" : null) };
await I._postSelection(mkChip("A"), {});
console.log(JSON.stringify({ h: calls[0].opts.headers }));
""")
    assert out["h"]["X-RC-Token"] == "tok123"
    assert out["h"]["Content-Type"] == "application/json"


def test_hung_post_times_out_and_reports_failure():
    out = _run("""
fetchImpl = (url, opts) => new Promise((_, rej) => {
  opts.signal.addEventListener("abort", () => rej(new Error("aborted")));
});
const t0 = Date.now();
const ok = await I._postSelection(mkChip("A"), {}, 30);
console.log(JSON.stringify({ ok, hasSignal: !!calls[0].opts.signal, ms: Date.now() - t0 }));
""")
    assert out["ok"] is False
    assert out["hasSignal"] is True
    assert out["ms"] < 5000


def test_post_default_timeout_is_bounded():
    out = _run("""
console.log(JSON.stringify({ t: I.POST_TIMEOUT_MS }));
""")
    assert 1000 <= out["t"] <= 15000


# -- S144-T-1948: game_context is the bounded snapshot the route accepts ----


def test_game_context_is_typed_and_bounded():
    out = _run("""
const ctx = I._gameContextSnapshot({ mode_key: 7,
  coach: { champion: "x".repeat(500), kda: { a: 1 }, cs: -4, level: 6, game_time_s: 2e6 },
  liveclient: { level: { deep: 1 }, game_time_s: Infinity, kda: "3/1/2", cs: NaN } });
console.log(JSON.stringify(ctx));
""")
    assert out["mode_key"] == ""
    assert out["champion"] == "x" * 40
    assert out["kda"] == "3/1/2"
    assert out["level"] == 6
    assert out["game_time_s"] == 0
    assert out["cs"] == 0


def test_game_context_characterization_keeps_source_priority():
    out = _run("""
const ctx = I._gameContextSnapshot({ mode_key: "sr",
  coach: { champion: "Ahri", level: 3, game_time_s: 10, kda: "1/0/0", cs: 50 },
  liveclient: { champion: "Lux", level: 7, game_time_s: 600.5, kda: "2/0/0", cs: 90 } });
console.log(JSON.stringify(ctx));
""")
    assert out == {"mode_key": "sr", "champion": "Ahri", "level": 7,
                   "game_time_s": 600.5, "kda": "1/0/0", "cs": 50}


def test_game_context_of_null_state_is_complete():
    out = _run("""
console.log(JSON.stringify(I._gameContextSnapshot(null)));
""")
    assert out == {"mode_key": "", "champion": "", "level": 0,
                   "game_time_s": 0, "kda": "", "cs": 0}
