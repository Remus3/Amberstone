# arch: s144 true-audit - LIVE build-row item override store hardening | section=web | frozen=no
"""True-audit (s144 lane 8) of web/js/lib/item_overrides.js, the per-match
item override store behind the build-module right-click radial (WP-D2).

overlay_item_radial.js writes it with the clicked icon's id, and
active_match.js re-renders the LIVE build row through applyItemOverrides +
filterSilenced on every state tick. Each class pins one finding
(S144-T-1950..1954):

- The store was a plain object, so an id of "__proto__" handed the setters
  Object.prototype (buildEarlier set Object.prototype.shift = NaN for every
  object in the page) and "constructor" handed them the Object function.
- A missing or junk id (undefined, null, an object, a blank string, a
  boolean, 0) minted its own entry ("undefined", "null", "[object Object]",
  "") instead of being ignored.
- The row key ignored a blank or zero id and read it as "", while the icon
  (active_match.js _dsIcon: r.id || r.item_id) acts on item_id, so an
  override on such a row never applied.
- applyItemOverrides returned the SAME array for a 0- or 1-row input,
  against its "Returns a NEW array" contract.
- An entry written into the exported store with a non-number shift or a
  truthy non-boolean deferred corrupted the sort key (string concatenation)
  or sank the row.

Browser-free: the module is pure and imported in node.
"""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
MODULE = REPO / "web" / "js" / "lib" / "item_overrides.js"

_PRELUDE = r"""
const m = await import("__URI__");
const ids = (rows) => rows.map((r) => (r && (r.id || r.item_id)) || null);
const ROWS = () => [{ id: "1001" }, { id: "3006" }, { id: "3031" }];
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


# -- characterization: the documented behaviour stays ----------------------


class TestCharacterization:
    def test_build_earlier_overtakes_one_neighbor(self):
        out = _run("""
m.buildEarlier("3031");
console.log(JSON.stringify(ids(m.applyItemOverrides(ROWS()))));
""")
        assert out == ["1001", "3031", "3006"]

    def test_build_later_and_defer(self):
        out = _run("""
m.buildLater("1001");
const a = ids(m.applyItemOverrides(ROWS()));
m.clearItemOverrides();
m.deferItem("1001");
const b = ids(m.applyItemOverrides(ROWS()));
console.log(JSON.stringify({ a, b }));
""")
        assert out == {"a": ["3006", "1001", "3031"], "b": ["3006", "3031", "1001"]}

    def test_keep_silence_toggle_filter_and_clear(self):
        out = _run("""
m.keepItem(3031); m.silenceItem("3006");
const r = { kept: m.isKept("3031"), sil: m.isSilenced(3006),
  filtered: ids(m.filterSilenced(ROWS())) };
m.keepItem("3031");
r.kept2 = m.isKept("3031");
m.clearItemOverrides();
r.afterClear = { sil: m.isSilenced("3006"), n: Object.keys(m.ITEM_OVERRIDES).length };
console.log(JSON.stringify(r));
""")
        assert out == {
            "kept": True, "sil": True, "filtered": ["1001", "3031"],
            "kept2": False, "afterClear": {"sil": False, "n": 0},
        }

    def test_input_not_mutated_and_ties_stable(self):
        out = _run("""
const rows = ROWS(); const before = JSON.stringify(rows);
const res = m.applyItemOverrides(rows);
console.log(JSON.stringify({ same: JSON.stringify(rows) === before,
  order: ids(res), fresh: res !== rows }));
""")
        assert out == {"same": True, "order": ["1001", "3006", "3031"], "fresh": True}

    def test_non_array_passes_through(self):
        out = _run("""
console.log(JSON.stringify({ a: m.applyItemOverrides(null),
  b: m.filterSilenced("x") }));
""")
        assert out == {"a": None, "b": "x"}


# -- S144-T-1950: no prototype pollution through an id ---------------------


class TestPrototypeIds:
    def test_proto_id_never_touches_object_prototype(self):
        out = _run("""
m.buildEarlier("__proto__"); m.keepItem("__proto__"); m.deferItem("__proto__");
console.log(JSON.stringify({
  shift: Object.prototype.hasOwnProperty("shift"),
  keep: Object.prototype.hasOwnProperty("keep"),
  deferred: Object.prototype.hasOwnProperty("deferred"),
  kept: m.isKept("__proto__"),
}));
""")
        assert out == {"shift": False, "keep": False, "deferred": False, "kept": True}

    def test_constructor_id_never_touches_object_function(self):
        out = _run("""
const fresh = { kept: m.isKept("constructor"), sil: m.isSilenced("toString") };
m.keepItem("constructor"); m.silenceItem("hasOwnProperty");
console.log(JSON.stringify({ fresh,
  objKeep: Object.prototype.hasOwnProperty.call(Object, "keep"),
  fnSil: Object.prototype.hasOwnProperty.call(Object.prototype.hasOwnProperty, "silenced"),
  kept: m.isKept("constructor"),
  rows: ids(m.filterSilenced([{ id: "hasOwnProperty" }, { id: "3006" }])) }));
""")
        assert out == {
            "fresh": {"kept": False, "sil": False}, "objKeep": False,
            "fnSil": False, "kept": True, "rows": ["3006"],
        }

    def test_reads_are_own_property_only(self):
        # Reads never walk the store's prototype chain, even if something
        # re-prototypes the exported object.
        out = _run("""
Object.setPrototypeOf(m.ITEM_OVERRIDES,
  { "3031": { shift: -9, deferred: true, keep: true, silenced: true } });
console.log(JSON.stringify({ kept: m.isKept("3031"), sil: m.isSilenced("3031"),
  order: ids(m.applyItemOverrides(ROWS())), rows: m.filterSilenced(ROWS()).length }));
""")
        assert out == {"kept": False, "sil": False,
                       "order": ["1001", "3006", "3031"], "rows": 3}


# -- S144-T-1951: junk ids are ignored, numeric and string ids share a key --


class TestJunkIds:
    def test_junk_ids_mint_no_entry(self):
        out = _run("""
for (const bad of [undefined, null, {}, [], "", "   ", true, false, 0, -5, 1.5,
                   NaN, Infinity]) {
  m.buildEarlier(bad); m.buildLater(bad); m.deferItem(bad);
  m.keepItem(bad); m.silenceItem(bad);
}
console.log(JSON.stringify({ keys: Object.keys(m.ITEM_OVERRIDES),
  kept: m.isKept(undefined), sil: m.isSilenced(null) }));
""")
        assert out == {"keys": [], "kept": False, "sil": False}

    def test_number_and_string_ids_share_one_entry(self):
        out = _run("""
m.buildEarlier(3031); m.buildEarlier("3031");
console.log(JSON.stringify({ keys: Object.keys(m.ITEM_OVERRIDES),
  shift: m.ITEM_OVERRIDES["3031"].shift }));
""")
        assert out == {"keys": ["3031"], "shift": -2}


# -- S144-T-1952: the row key matches the icon's key ------------------------


class TestRowKey:
    def test_blank_or_zero_id_falls_back_to_item_id(self):
        out = _run("""
const rows = [{ id: "1001" }, { id: "", item_id: "3006" }, { id: 0, item_id: 3031 }];
m.buildEarlier("3031");
const a = ids(m.applyItemOverrides(rows));
m.silenceItem("3006");
const b = ids(m.filterSilenced(rows));
console.log(JSON.stringify({ a, b }));
""")
        assert out == {"a": ["1001", 3031, "3006"], "b": ["1001", 3031]}

    def test_idless_rows_never_share_an_override(self):
        out = _run("""
m.silenceItem(""); m.silenceItem(0);
console.log(JSON.stringify(m.filterSilenced([{ name: "x" }, { id: 0 }, null, { id: "1" }]).length));
""")
        assert out == 4


# -- S144-T-1953: applyItemOverrides always returns a new array -------------


class TestNewArray:
    def test_short_inputs_are_copied(self):
        out = _run("""
const one = [{ id: "1" }], none = [];
const a = m.applyItemOverrides(one), b = m.applyItemOverrides(none);
console.log(JSON.stringify({ a: a !== one, b: b !== none, len: [a.length, b.length] }));
""")
        assert out == {"a": True, "b": True, "len": [1, 0]}


# -- S144-T-1954: malformed entries in the exported store are read safely ---


class TestEntryShape:
    def test_non_number_shift_and_non_boolean_deferred_ignored(self):
        out = _run("""
m.ITEM_OVERRIDES["1001"] = { shift: "5", deferred: "yes", keep: 1, silenced: "no" };
m.ITEM_OVERRIDES["3006"] = { shift: NaN };
m.ITEM_OVERRIDES["3031"] = { shift: -Infinity };
const order = ids(m.applyItemOverrides(ROWS()));
console.log(JSON.stringify({ order, kept: m.isKept("1001"),
  sil: m.isSilenced("1001"), rows: ids(m.filterSilenced(ROWS())).length }));
""")
        assert out == {"order": ["1001", "3006", "3031"], "kept": False,
                       "sil": False, "rows": 3}

    def test_setters_repair_a_malformed_entry(self):
        out = _run("""
m.ITEM_OVERRIDES["3031"] = { shift: "x", keep: "yes" };
m.buildEarlier("3031"); m.keepItem("3031");
m.ITEM_OVERRIDES["3006"] = null;
m.buildLater("3006");
console.log(JSON.stringify({ e: m.ITEM_OVERRIDES["3031"], f: m.ITEM_OVERRIDES["3006"],
  order: ids(m.applyItemOverrides(ROWS())) }));
""")
        assert out == {
            "e": {"shift": -1, "deferred": False, "keep": True, "silenced": False},
            "f": {"shift": 1, "deferred": False, "keep": False, "silenced": False},
            "order": ["1001", "3031", "3006"],
        }
