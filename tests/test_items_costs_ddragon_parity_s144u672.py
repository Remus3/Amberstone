"""
tests/test_items_costs_ddragon_parity_s144u672.py
S144-U-672 (session 144, lane uiux): web/data/items_costs.json is the
DDragon gold table, derived from the DS patch's items.json, not hand-edited.

THE DEFECT. The table shipped in the initial commit and was never refreshed
(S144-U-671 repriced only the 49 Arena prismatic items that crossed the
2000 g finished-item cut). Against DDragon 16.23.1 it still carried:
  - 14 wrong prices, e.g. Statikk Shiv 3087 at 2700 (DDragon 3000), Sunfire
    Aegis 3068 at 2700 (2800), Stormrazor 3095 at 3000 (3200), Imperial
    Mandate 4005 at 2250 (2400), the six Arena "Legendary <class> Item"
    placeholders 220001-220006 at 2000 (2250);
  - 8 priced items MISSING, so the dashboard priced them at nothing:
    Doran's Bow 1086, Doran's Helm 1120, Gluttonous Greaves 3008 and its
    Arena twin 223008, Immortal Path 3168, Ultra Hydra 226668, Shardblade
    220012, Augment Level 2147;
  - 2 ids DDragon no longer carries (3097, 550007; gone by 16.22.1).
web/js/lib/items_index.js loads the table into ITEM_COSTS; item_value.js
(team gold value), next_buy_model.js (gold to the next buy) and
active_match.js _amCompletedItemCount (the finished-item cut) price owned
items from it. The served-shape Arena twin (?ui_mock=1&mode=arena_live)
owns 223008 Gluttonous Greaves, which the old table did not price; the sr
ui_mock fixture owns 3087 Statikk Shiv, which it priced 300 g low.

THE FIX. The table is {"byId": {id: gold.total}} for every item in
data/daemon_slayer/<current.txt>/items.json with gold.total above 0, ids in
lexical order, compact separators, ASCII, no trailing newline (the shape
the file always had). This module is the generator: after a DS patch bump
re-run it (the parity test fails and names every drifted id until then):

  python -c "import tests.test_items_costs_ddragon_parity_s144u672 as t; print(t._regenerate())"

The generator lives in the test module on purpose: a new production module
under tools/ would be a new row in every exact production census ratchet
(CPY001, INP001, D213, D103, T201, ...). Precedent:
tests/test_web_ascii_sweep.py _recapture_live_half.

Reverses if: the dashboard stops reading /data/items_costs.json, or the DS
patch-refresh chain stops storing DDragon items.json under
data/daemon_slayer/<patch>/ (then point _ddragon_items at the new source).
"""
import json
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_DS_DIR = _ROOT / "data" / "daemon_slayer"
_COSTS = _ROOT / "web" / "data" / "items_costs.json"
_UI_MOCK = _ROOT / "web" / "data" / "ui_mock"
# Items the old table mispriced or missed; each must sit at its DDragon gold.
_NAMED = ("1086", "1120", "3008", "3068", "3087", "3095", "3168", "4005",
          "220001", "223008", "226668")
_STALE = ("3097", "550007")


def _current_patch(ds_dir: Path = _DS_DIR) -> str:
    return (ds_dir / "current.txt").read_text(encoding="utf-8").strip()


def _ddragon_items(ds_dir: Path = _DS_DIR) -> dict:
    path = ds_dir / _current_patch(ds_dir) / "items.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    data = doc.get("data", doc)
    assert isinstance(data, dict) and data, f"no item data in {path}"
    return data


def _build_costs(items: dict) -> dict:
    by_id = {}
    for iid in sorted(items):
        total = (items[iid].get("gold") or {}).get("total")
        if isinstance(total, int) and not isinstance(total, bool) and total > 0:
            by_id[iid] = total
    return {"byId": by_id}


def _render(costs: dict) -> bytes:
    return json.dumps(costs, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")


def _drift(current: dict, wanted: dict) -> list:
    cur, want = current.get("byId", {}), wanted["byId"]
    out = []
    for iid in sorted(set(cur) | set(want)):
        if iid not in want:
            out.append(f"{iid}: {cur[iid]} -> (dropped)")
        elif iid not in cur:
            out.append(f"{iid}: (missing) -> {want[iid]}")
        elif cur[iid] != want[iid]:
            out.append(f"{iid}: {cur[iid]} -> {want[iid]}")
    return out


def _regenerate(ds_dir: Path = _DS_DIR, costs_path: Path = _COSTS) -> str:
    """Rewrite the cost table from DDragon, atomically; return a summary."""
    wanted = _build_costs(_ddragon_items(ds_dir))
    old = (json.loads(costs_path.read_text(encoding="utf-8"))
           if costs_path.exists() else {})
    lines = _drift(old, wanted)
    tmp = costs_path.with_name(costs_path.name + ".tmp")
    tmp.write_bytes(_render(wanted))
    tmp.replace(costs_path)
    return (f"{len(wanted['byId'])} ids from DDragon "
            f"{_current_patch(ds_dir)}; {len(lines)} changed: {lines}")


def _table() -> dict:
    return json.loads(_COSTS.read_text(encoding="utf-8"))["byId"]


def _owned_ids(doc) -> set:
    out = set()
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if isinstance(node.get("itemID"), int):
                out.add(str(node["itemID"]))
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return out


def test_table_is_the_generator_output_for_the_current_patch():
    dd = _ddragon_items()
    # Anchor: an empty DDragon file would make an empty table "match".
    assert len(dd) > 500, len(dd)
    wanted = _build_costs(dd)
    assert len(wanted["byId"]) > 500, len(wanted["byId"])
    lines = _drift(json.loads(_COSTS.read_text(encoding="utf-8")), wanted)
    assert lines == [], (
        f"items_costs.json drifts from DDragon {_current_patch()}; "
        f"regenerate (module docstring): {lines[:20]}")
    assert _COSTS.read_bytes() == _render(wanted)


def test_every_priced_ddragon_item_is_in_the_table_at_its_gold():
    dd = _ddragon_items()
    costs = _table()
    priced = {i: v["gold"]["total"] for i, v in dd.items()
              if (v.get("gold") or {}).get("total", 0) > 0}
    assert len(priced) > 500, len(priced)
    missing = sorted(set(priced) - set(costs))
    assert missing == [], [(i, dd[i]["name"]) for i in missing]
    wrong = sorted((i, dd[i]["name"], costs[i], g)
                   for i, g in priced.items() if costs[i] != g)
    assert wrong == [], wrong
    stale = sorted(set(costs) - set(priced))
    assert stale == [], stale


def test_named_drifted_items_carry_their_ddragon_price():
    dd = _ddragon_items()
    costs = _table()
    named = [i for i in _NAMED if i in dd]
    # Anchor: if most named items leave DDragon, re-pick the list.
    assert len(named) >= 8, named
    wrong = [(i, dd[i]["name"], costs.get(i), dd[i]["gold"]["total"])
             for i in named if costs.get(i) != dd[i]["gold"]["total"]]
    assert wrong == [], wrong
    assert [i for i in _STALE if i in costs and i not in dd] == []


def test_every_item_a_ui_mock_fixture_owns_is_priced():
    dd = _ddragon_items()
    costs = _table()
    seen = set()
    unpriced = []
    for path in sorted(_UI_MOCK.glob("active_match*.json")):
        for iid in _owned_ids(json.loads(path.read_text(encoding="utf-8"))):
            seen.add(iid)
            # Only items DDragon itself prices; a fixture may hold a 0 g item.
            if (dd.get(iid, {}).get("gold") or {}).get("total", 0) > 0 \
                    and iid not in costs:
                unpriced.append((path.name, iid, dd[iid]["name"]))
    assert len(seen) > 20, sorted(seen)
    assert unpriced == [], unpriced


def test_arena_twin_greaves_and_sr_statikk_are_priced_at_ddragon_gold():
    dd = _ddragon_items()
    costs = _table()
    twin = json.loads((_UI_MOCK / "active_match_arena_live.json")
                      .read_text(encoding="utf-8"))
    assert "223008" in _owned_ids(twin["liveclient"])
    assert costs.get("223008") == dd["223008"]["gold"]["total"]
    sr = json.loads((_UI_MOCK / "active_match_sr.json")
                    .read_text(encoding="utf-8"))
    assert "3087" in _owned_ids(sr)
    assert costs.get("3087") == dd["3087"]["gold"]["total"]


def test_build_costs_rule():
    items = {
        "20": {"gold": {"total": 300}},
        "100": {"gold": {"total": 0}},
        "3": {"gold": {"total": True}},
        "4": {"name": "no gold"},
        "5": {"gold": None},
        "1": {"gold": {"total": 2750}},
    }
    out = _build_costs(items)
    assert out == {"byId": {"1": 2750, "20": 300}}
    assert list(out["byId"]) == ["1", "20"]
    assert _render(out) == b'{"byId":{"1":2750,"20":300}}'


def test_drift_names_every_kind():
    lines = _drift({"byId": {"1": 10, "2": 20, "3": 30}},
                   {"byId": {"1": 10, "2": 25, "4": 40}})
    assert lines == ["2: 20 -> 25", "3: 30 -> (dropped)",
                     "4: (missing) -> 40"]


def test_regenerate_writes_the_rendered_table(tmp_path):
    ds = tmp_path / "ds"
    (ds / "9.9.9").mkdir(parents=True)
    (ds / "current.txt").write_text("9.9.9\n", encoding="utf-8")
    (ds / "9.9.9" / "items.json").write_text(json.dumps(
        {"data": {"1001": {"gold": {"total": 300}},
                  "2": {"gold": {"total": 0}}}}), encoding="utf-8")
    costs = tmp_path / "items_costs.json"
    costs.write_bytes(b'{"byId":{"1001":250,"9":5}}')
    summary = _regenerate(ds, costs)
    assert costs.read_bytes() == b'{"byId":{"1001":300}}'
    assert "1001: 250 -> 300" in summary
    assert "9: 5 -> (dropped)" in summary
    assert not (tmp_path / "items_costs.json.tmp").exists()
