"""True-audit s144t593: tools/champion_loadout_invariants.py.

The shared invariants module behind the item-s8 loadout sweep
(tools/champion_loadout_sweep_item_s8.py, which REWRITES the tracked
data/champion_loadouts.json from classify_row's "strip" calls) and the
loadout guard test (tests/test_loadout_sweep_guard_item_s8.py, which
fails a row on any "strip" call). Every test here builds its own DS root
under tmp_path and points the module at it, so no live data is read.

Findings, one id each:

- S144-T-2400: current.txt is read as one patch name with an optional
  UTF-8 BOM; anything else ('../..', an absolute path, two lines,
  non-UTF-8 bytes) falls back to the newest patch directory. Before, a
  BOM or a second line named a directory that does not exist, '../..'
  or an absolute path read items.json from OUTSIDE the DS root, and
  non-UTF-8 bytes raised UnicodeDecodeError.
- S144-T-2401: the item-facts and Marksman caches are keyed by the file
  they were read from. Before, the first read was served for the life
  of the process whatever DS root or patch was asked for next.
- S144-T-2402: a snapshot with no usable records (``{}``, ``{"data":
  {}}``, ``{"data": []}``, a top-level list, no named item) raises
  ValueError and is not cached. Before, ``{}`` read as "no facts", so
  every fact axis returned no violation and the guard passed on
  nothing; an empty champions.json dropped the Marksman exemption, so
  the sweep stripped Senna-style enchanter rows it exists to keep.
- S144-T-2403: one malformed record (not a dict, a non-text name, a
  non-dict stats block, a text / None / bool / NaN stat, text tags, a
  non-text description) is skipped field by field instead of raising
  TypeError / AttributeError out of the whole load.
- S144-T-2404: the carry axis matches item names the way every other
  axis does (case and surrounding space folded), and a non-text entry
  in a row is skipped. Before, " trinity force" escaped the carry strip
  and a dict entry raised TypeError (unhashable) out of classify_row.
- S144-T-2405: classify_row refuses a bare string for ``items`` with
  TypeError. Before, it iterated the characters and returned no
  violation for a row it never looked at.
- S144-T-2406: an attackrange that is not a finite real number (None,
  text, NaN, inf, bool) is treated as melee (0.0), the documented
  fail-soft of core.daemon_slayer_client.champion_attackrange. Before,
  None or text raised TypeError and inf fired the ranged carry gate.

The characterization tests pin the axis rules the rewrite must keep.
"""
from __future__ import annotations

import importlib
import json
import math
from pathlib import Path

import pytest

inv = importlib.import_module("tools.champion_loadout_invariants")

_NEWEST = "16.22.1"

_ITEMS = {
    "3031": {"name": "Infinity Edge",
             "stats": {"FlatPhysicalDamageMod": 65, "FlatCritChanceMod": 0.25}},
    "3089": {"name": "Rabadon's Deathcap",
             "stats": {"FlatMagicDamageMod": 130}},
    "6655": {"name": "Luden's Echo",
             "stats": {"FlatMagicDamageMod": 100, "FlatMPPoolMod": 600}},
    "3036": {"name": "Lord Dominik's Regards",
             "stats": {"FlatPhysicalDamageMod": 35, "FlatCritChanceMod": 0.25}},
    "6617": {"name": "Moonstone Renewer",
             "stats": {"FlatMagicDamageMod": 25},
             "description": "<stats>8% Heal and Shield Power</stats>"},
    "3083": {"name": "Warmog's Armor", "stats": {"FlatHPPoolMod": 1000}},
    "3190": {"name": "Locket of the Iron Solari",
             "stats": {"FlatHPPoolMod": 200, "FlatArmorMod": 25},
             "tags": ["Aura", "Active"]},
    "3111": {"name": "Mercury's Treads",
             "stats": {"FlatSpellBlockMod": 20}, "tags": ["Boots"]},
    "3078": {"name": "Trinity Force",
             "stats": {"FlatPhysicalDamageMod": 36, "FlatHPPoolMod": 300}},
    "3004": {"name": "Manamune",
             "stats": {"FlatPhysicalDamageMod": 35, "FlatMPPoolMod": 500}},
}

_CHAMPS = {
    "Senna": {"name": "Senna", "tags": ["Marksman", "Support"]},
    "Jinx": {"name": "Jinx", "tags": ["Marksman"]},
    "Lux": {"name": "Lux", "tags": ["Mage", "Support"]},
}


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(json.dumps(obj).encode("utf-8"))


def _make_root(tmp_path: Path, *, current: bytes | None = None,
               items: object = None, champs: object = None) -> Path:
    """A temp DS root: three numeric patch dirs out of lexicographic order,
    the newest (16.22.1) holding items.json / champions.json."""
    root = tmp_path / "daemon_slayer"
    for name in ("16.9.1", "16.10.1", _NEWEST):
        (root / name).mkdir(parents=True)
    _write_json(root / _NEWEST / "items.json",
                {"data": _ITEMS} if items is None else items)
    _write_json(root / _NEWEST / "champions.json",
                {"data": _CHAMPS} if champs is None else champs)
    if current is not None:
        (root / "current.txt").write_bytes(current)
    return root


@pytest.fixture
def root(tmp_path, monkeypatch):
    r = _make_root(tmp_path)
    monkeypatch.setattr(inv, "_DS_DATA_DIR", r)
    monkeypatch.setattr(inv, "_facts_cache", None)
    monkeypatch.setattr(inv, "_marksman_cache", None)
    return r


def _point_at(monkeypatch, r: Path) -> None:
    monkeypatch.setattr(inv, "_DS_DATA_DIR", r)


def _strips(viols):
    return sorted((v.item, v.axis) for v in viols if v.action == "strip")


def _reports(viols):
    return sorted((v.item, v.axis) for v in viols if v.action == "report")


# ---------------------------------------------------------------------------
# S144-T-2400: current.txt is one patch name, else the newest patch dir.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize(("raw", "want"), [
    (b"16.10.1\n", "16.10.1"),
    (b"  16.10.1  \r\n", "16.10.1"),
    (b"\xef\xbb\xbf16.10.1\n", "16.10.1"),
])
def test_current_patch_reads_one_patch_name(tmp_path, monkeypatch, raw, want):
    _point_at(monkeypatch, _make_root(tmp_path, current=raw))
    assert inv._current_patch() == want


@pytest.mark.parametrize("raw", [
    b"../..",
    b"..",
    b"16.10.1\n16.9.1\n",
    b"16.10.1/../..",
    b"\xff\xfe1\x006\x00",
    b"latest",
    b"",
])
def test_current_patch_falls_back_on_anything_else(tmp_path, monkeypatch, raw):
    _point_at(monkeypatch, _make_root(tmp_path, current=raw))
    assert inv._current_patch() == _NEWEST


def test_current_patch_refuses_an_absolute_path(tmp_path, monkeypatch):
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    r = _make_root(tmp_path, current=str(outside).encode("utf-8"))
    _point_at(monkeypatch, r)
    assert inv._current_patch() == _NEWEST


def test_current_patch_missing_file_falls_back(tmp_path, monkeypatch):
    _point_at(monkeypatch, _make_root(tmp_path))
    assert inv._current_patch() == _NEWEST


def test_dotdot_current_never_reads_items_outside_the_ds_root(
        tmp_path, monkeypatch):
    # A decoy items.json two levels up from the DS root: '../..' must not
    # reach it; the facts come from the newest patch dir instead.
    r = _make_root(tmp_path, current=b"../..")
    _write_json(r.parent.parent / "items.json",
                {"data": {"1": {"name": "Decoy Blade",
                                "stats": {"FlatCritChanceMod": 1}}}})
    _point_at(monkeypatch, r)
    monkeypatch.setattr(inv, "_facts_cache", None)
    facts = inv.load_item_facts()
    assert "decoy blade" not in facts
    assert "infinity edge" in facts


def test_bom_current_loads_facts(tmp_path, monkeypatch):
    r = _make_root(tmp_path, current=b"\xef\xbb\xbf" + _NEWEST.encode())
    _point_at(monkeypatch, r)
    monkeypatch.setattr(inv, "_facts_cache", None)
    monkeypatch.setattr(inv, "_marksman_cache", None)
    assert "infinity edge" in inv.load_item_facts()
    assert "senna" in inv.marksman_champions()


# ---------------------------------------------------------------------------
# S144-T-2401: caches are keyed by the file they were read from.
# ---------------------------------------------------------------------------

def test_item_facts_cache_follows_the_ds_root(tmp_path, monkeypatch, root):
    assert "infinity edge" in inv.load_item_facts()
    other = _make_root(
        tmp_path / "b",
        items={"data": {"1": {"name": "Beta Blade",
                              "stats": {"FlatPhysicalDamageMod": 5}}}})
    _point_at(monkeypatch, other)
    facts = inv.load_item_facts()
    assert "beta blade" in facts
    assert "infinity edge" not in facts


def test_marksman_cache_follows_the_ds_root(tmp_path, monkeypatch, root):
    assert "senna" in inv.marksman_champions()
    other = _make_root(
        tmp_path / "b",
        champs={"data": {"Ashe": {"name": "Ashe", "tags": ["Marksman"]}}})
    _point_at(monkeypatch, other)
    mm = inv.marksman_champions()
    assert mm == {"ashe"}


def test_cache_is_reused_for_the_same_file(root):
    first = inv.load_item_facts()
    assert inv.load_item_facts() is first
    mm = inv.marksman_champions()
    assert inv.marksman_champions() is mm


# ---------------------------------------------------------------------------
# S144-T-2402: an unusable snapshot raises, it never reads as "no facts".
# ---------------------------------------------------------------------------

_EMPTY_SHAPES = [
    {},
    {"data": {}},
    {"data": []},
    {"data": None},
    [],
    "items",
    {"data": {"1": {"stats": {"FlatHPPoolMod": 5}}}},
    {"data": {"1": None, "2": "x"}},
]


@pytest.mark.parametrize("doc", _EMPTY_SHAPES)
def test_unusable_items_snapshot_raises_valueerror(tmp_path, monkeypatch, doc):
    _point_at(monkeypatch, _make_root(tmp_path, items=doc))
    monkeypatch.setattr(inv, "_facts_cache", None)
    with pytest.raises(ValueError, match=r"items\.json"):
        inv.load_item_facts()


@pytest.mark.parametrize("doc", [
    {}, {"data": {}}, {"data": []}, [], {"data": {"X": None}},
])
def test_unusable_champions_snapshot_raises_valueerror(
        tmp_path, monkeypatch, doc):
    _point_at(monkeypatch, _make_root(tmp_path, champs=doc))
    monkeypatch.setattr(inv, "_marksman_cache", None)
    with pytest.raises(ValueError, match=r"champions\.json"):
        inv.marksman_champions()


def test_champions_snapshot_with_no_marksman_is_legal(tmp_path, monkeypatch):
    r = _make_root(tmp_path, champs={"data": {"Lux": {"name": "Lux",
                                                       "tags": ["Mage"]}}})
    _point_at(monkeypatch, r)
    monkeypatch.setattr(inv, "_marksman_cache", None)
    assert inv.marksman_champions() == set()


def test_failed_load_is_not_cached(tmp_path, monkeypatch):
    r = _make_root(tmp_path, items={})
    _point_at(monkeypatch, r)
    monkeypatch.setattr(inv, "_facts_cache", None)
    with pytest.raises(ValueError, match="no non-empty 'data' mapping"):
        inv.load_item_facts()
    _write_json(r / _NEWEST / "items.json", {"data": _ITEMS})
    assert "infinity edge" in inv.load_item_facts()


def test_empty_items_snapshot_never_reads_as_a_clean_row(
        tmp_path, monkeypatch):
    # The guard's failure mode: an empty snapshot made classify_row return
    # [] for a tank row carrying a pure crit item.
    _point_at(monkeypatch, _make_root(tmp_path, items={}))
    monkeypatch.setattr(inv, "_facts_cache", None)
    monkeypatch.setattr(inv, "_marksman_cache", None)
    with pytest.raises(ValueError, match="no non-empty 'data' mapping"):
        inv.classify_row("Malphite", "sr", "tank", ["Infinity Edge"],
                         attackrange=125.0)


def test_non_json_snapshot_raises_valueerror(tmp_path, monkeypatch):
    r = _make_root(tmp_path)
    (r / _NEWEST / "items.json").write_bytes(b"{not json")
    _point_at(monkeypatch, r)
    monkeypatch.setattr(inv, "_facts_cache", None)
    with pytest.raises(ValueError, match="Expecting property name"):
        inv.load_item_facts()


# ---------------------------------------------------------------------------
# S144-T-2403: one malformed record never sinks the load.
# ---------------------------------------------------------------------------

def test_malformed_item_records_are_skipped_field_by_field(
        tmp_path, monkeypatch):
    data = dict(_ITEMS)
    data.update({
        "9001": None,
        "9002": "Infinity Edge",
        "9003": 5,
        "9004": {"name": 5, "stats": {"FlatCritChanceMod": 1}},
        "9005": {"name": "Odd Stats", "stats": "lots"},
        "9006": {"name": "Text Stat",
                 "stats": {"FlatPhysicalDamageMod": "10",
                           "FlatMagicDamageMod": None,
                           "FlatCritChanceMod": True,
                           "FlatHPPoolMod": float("nan")}},
        "9007": {"name": "Text Tags", "stats": {"FlatArmorMod": 10},
                 "tags": "Boots"},
        "9008": {"name": "List Desc", "stats": {"FlatArmorMod": 10},
                 "description": ["Heal and Shield Power"]},
        "9009": {"name": "Mixed Tags", "stats": {"FlatArmorMod": 10},
                 "tags": ["Boots", 7, None]},
        "9010": {"name": "Dict Tags", "stats": {"FlatArmorMod": 10},
                 "tags": {"Boots": True, "Aura": True}},
        "9011": {"name": "Int Tags", "stats": {"FlatArmorMod": 10},
                 "tags": 5},
    })
    _point_at(monkeypatch, _make_root(tmp_path, items={"data": data}))
    monkeypatch.setattr(inv, "_facts_cache", None)
    facts = inv.load_item_facts()
    assert facts["infinity edge"].crit is True
    text_stat = facts["text stat"]
    assert not (text_stat.ad or text_stat.ap or text_stat.crit
                or text_stat.hp)
    assert facts["odd stats"] == inv.ItemFacts(*([False] * 12))
    assert facts["text tags"].boots is False
    assert facts["text tags"].armor is True
    assert facts["list desc"].heal_shield is False
    assert facts["mixed tags"].boots is True
    assert facts["dict tags"].boots is False
    assert facts["dict tags"].aura is False
    assert facts["int tags"].armor is True
    assert 5 not in facts and "5" not in facts


def test_malformed_champion_records_are_skipped(tmp_path, monkeypatch):
    champs = dict(_CHAMPS)
    champs.update({
        "Bad1": None,
        "Bad2": "Marksman",
        "Bad3": {"name": 7, "tags": ["Marksman"]},
        "Bad4": {"name": "Bad Four", "tags": "Marksman"},
    })
    _point_at(monkeypatch, _make_root(tmp_path, champs={"data": champs}))
    monkeypatch.setattr(inv, "_marksman_cache", None)
    mm = inv.marksman_champions()
    assert {"senna", "jinx", "bad3"} <= mm
    assert "bad1" not in mm and "bad2" not in mm and "bad four" not in mm
    assert "lux" not in mm


# ---------------------------------------------------------------------------
# S144-T-2404: the carry axis folds case / space like every other axis.
# ---------------------------------------------------------------------------

def test_carry_axis_matches_a_case_or_space_variant(root):
    viols = inv.classify_row(
        "Jinx", "arena", "carry",
        [" trinity force", "TRINITY FORCE", "Trinity Force"],
        attackrange=525.0)
    assert _strips(viols) == [
        (" trinity force", "carry"), ("TRINITY FORCE", "carry"),
        ("Trinity Force", "carry"),
    ]


def test_non_text_row_entries_are_skipped(root):
    viols = inv.classify_row(
        "Malphite", "sr", "tank",
        [None, 5, {"a": 1}, ["x"], "Infinity Edge"], attackrange=125.0)
    assert _strips(viols) == [("Infinity Edge", "tank")]
    viols = inv.classify_row(
        "Jinx", "arena", "carry", [{"a": 1}, None, "Trinity Force"],
        attackrange=525.0)
    assert _strips(viols) == [("Trinity Force", "carry")]


def test_norm_returns_empty_for_non_text():
    assert inv._norm(None) == ""
    assert inv._norm(5) == ""
    assert inv._norm({"a": 1}) == ""
    assert inv._norm("  Infinity EDGE ") == "infinity edge"


# ---------------------------------------------------------------------------
# S144-T-2405: a bare string is not a row.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("bad", ["Infinity Edge", b"Infinity Edge"])
def test_bare_string_items_raise_typeerror(root, bad):
    with pytest.raises(TypeError, match="items"):
        inv.classify_row("Malphite", "sr", "tank", bad, attackrange=125.0)


def test_tuple_items_are_accepted(root):
    viols = inv.classify_row("Malphite", "sr", "tank", ("Infinity Edge",),
                             attackrange=125.0)
    assert _strips(viols) == [("Infinity Edge", "tank")]


# ---------------------------------------------------------------------------
# S144-T-2406: a junk attackrange fails soft to melee.
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("rng", [
    None, "525", float("nan"), math.inf, -math.inf, True, [525],
])
def test_junk_attackrange_is_melee(root, rng):
    viols = inv.classify_row("Jinx", "arena", "carry", ["Trinity Force"],
                             attackrange=rng)
    assert viols == []


@pytest.mark.parametrize(("rng", "fires"), [
    (525, True), (350.0, True), (349.9, False), (0, False),
])
def test_ranged_floor_characterization(root, rng, fires):
    viols = inv.classify_row("Jinx", "arena", "carry", ["Trinity Force"],
                             attackrange=rng)
    assert bool(_strips(viols)) is fires


# ---------------------------------------------------------------------------
# Characterization: the axis rules the rewrite keeps.
# ---------------------------------------------------------------------------

def test_target_len_is_the_operator_rule():
    assert inv.TARGET_LEN == {"sr": 7, "aram": 6, "arena": 6}


def test_unknown_or_blank_archetype_returns_nothing(root):
    for arch in ("", "support", None, "CARRY "):
        viols = inv.classify_row("Jinx", "arena", arch, ["Trinity Force"],
                                 attackrange=525.0)
        if arch == "CARRY ":
            assert _strips(viols) == [("Trinity Force", "carry")]
        else:
            assert viols == []


def test_carry_pinned_downgrades_to_report(root):
    viols = inv.classify_row("Jinx", "arena", "carry", ["Trinity Force"],
                             attackrange=525.0, pinned=True)
    assert _reports(viols) == [("Trinity Force", "carry")]
    assert _strips(viols) == []


def test_tank_axis(root):
    viols = inv.classify_row(
        "Malphite", "sr", "tank",
        ["Infinity Edge", "Warmog's Armor", "Mercury's Treads"],
        attackrange=125.0)
    assert _strips(viols) == [("Infinity Edge", "tank")]


def test_assassin_and_bruiser_heal_shield(root):
    viols = inv.classify_row("Zed", "sr", "assassin", ["Moonstone Renewer"],
                             attackrange=125.0)
    assert _strips(viols) == [("Moonstone Renewer", "assassin")]
    viols = inv.classify_row("Darius", "sr", "bruiser", ["Moonstone Renewer"],
                             attackrange=175.0)
    assert _reports(viols) == [("Moonstone Renewer", "bruiser")]
    assert _strips(viols) == []


def test_mage_axis_strips_only_on_ap_majority(root):
    ap_row = ["Rabadon's Deathcap", "Luden's Echo", "Lord Dominik's Regards"]
    viols = inv.classify_row("Lux", "sr", "mage", ap_row, attackrange=550.0)
    assert _strips(viols) == [("Lord Dominik's Regards", "mage")]
    ad_row = ["Infinity Edge", "Lord Dominik's Regards", "Rabadon's Deathcap"]
    viols = inv.classify_row("Ashe", "sr", "mage", ad_row, attackrange=600.0)
    assert _strips(viols) == []
    assert ("Infinity Edge", "mage") in _reports(viols)


def test_mana_battery_is_not_marksman_offense(root):
    row = ["Rabadon's Deathcap", "Luden's Echo", "Manamune"]
    viols = inv.classify_row("Ezreal", "sr", "mage", row, attackrange=550.0)
    assert viols == []


def test_enchanter_axis(root):
    row = ["Moonstone Renewer", "Rabadon's Deathcap", "Luden's Echo",
           "Warmog's Armor", "Locket of the Iron Solari", "Mercury's Treads",
           "Infinity Edge"]
    viols = inv.classify_row("Lux", "sr", "enchanter", row, attackrange=550.0)
    assert _strips(viols) == [("Infinity Edge", "enchanter"),
                              ("Warmog's Armor", "enchanter")]
    # A Marksman-tagged champion keeps the crit item (report, not strip).
    viols = inv.classify_row("Senna", "sr", "enchanter", row,
                             attackrange=600.0)
    assert _strips(viols) == [("Warmog's Armor", "enchanter")]
    assert ("Infinity Edge", "enchanter") in _reports(viols)


def test_enchanter_pinned_downgrades_everything(root):
    row = ["Rabadon's Deathcap", "Luden's Echo", "Warmog's Armor",
           "Infinity Edge"]
    viols = inv.classify_row("Lux", "sr", "enchanter", row,
                             attackrange=550.0, pinned=True)
    assert _strips(viols) == []
    assert len(_reports(viols)) == 2


def test_unknown_item_is_ignored_on_fact_axes(root):
    viols = inv.classify_row("Malphite", "sr", "tank", ["No Such Item"],
                             attackrange=125.0)
    assert viols == []


def test_facts_or_merge_across_ids_sharing_a_name(tmp_path, monkeypatch):
    data = {
        "3031": {"name": "Infinity Edge",
                 "stats": {"FlatPhysicalDamageMod": 65}},
        "443031": {"name": "Infinity Edge",
                   "stats": {"FlatCritChanceMod": 0.25}},
    }
    _point_at(monkeypatch, _make_root(tmp_path, items={"data": data}))
    monkeypatch.setattr(inv, "_facts_cache", None)
    f = inv.load_item_facts()["infinity edge"]
    assert f.ad and f.crit
