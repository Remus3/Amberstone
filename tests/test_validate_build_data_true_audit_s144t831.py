"""True-audit pins for scripts/validate_build_data.py (s144 cycle 831).

The validator used to print "OK - clean" for input it had not checked, and its
hand-written item list had fallen behind the DDragon item table.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "validate_build_data.py"
META_BUILD = ROOT / "data" / "meta_build"

CLEAN, CONTAMINATED, NO_VERDICT = 0, 1, 2


def _run(*args: object, hash_seed: str = "0") -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONHASHSEED": hash_seed, "PYTHONIOENCODING": "cp1252"}
    return subprocess.run(
        [sys.executable, str(SCRIPT), *map(str, args)],
        capture_output=True, text=True, encoding="cp1252", timeout=60, check=False,
        env=env, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


@pytest.fixture
def build(tmp_path):
    def write(payload: object, name: str = "builds.json", encoding: str = "utf-8") -> Path:
        path = tmp_path / name
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding=encoding)
        return path
    return write


def _champ(*items: str, **fields: object) -> dict:
    return {"champions": {"Ahri": {"core_items": list(items), **fields}}}


def _check(path: Path, mode: str, code: int, *needles: str) -> str:
    res = _run(path, "--mode", mode)
    assert "Traceback" not in res.stderr, res.stderr
    assert res.returncode == code, res.stdout + res.stderr
    for needle in needles:
        assert needle in res.stdout, res.stdout
    return res.stdout


# ------------------------------------------------------------------ arguments
def test_mode_is_case_insensitive(build):
    _check(build(_champ("Goliath")), "SR", CONTAMINATED, "Goliath")


def test_unknown_mode_is_refused(build):
    res = _run(build(_champ("Goliath")), "--mode", "urf")
    assert res.returncode == NO_VERDICT
    assert "OK" not in res.stdout
    assert "invalid choice" in res.stderr


def test_mode_without_a_value_is_a_usage_error(build):
    res = _run(build(_champ("Goliath")), "--mode")
    assert res.returncode == NO_VERDICT
    assert "Traceback" not in res.stderr


def test_mode_may_come_before_the_path(build):
    assert _run("--mode", "sr", build(_champ("Goliath"))).returncode == CONTAMINATED


def test_no_arguments_and_missing_file(tmp_path):
    assert _run().returncode == NO_VERDICT
    assert _run(tmp_path / "sr_gone.json").returncode == NO_VERDICT


# ------------------------------------------------- nothing checked is no pass
@pytest.mark.parametrize("payload", [
    {"_meta": {"scope": "SR"}, "champions": {}},
    {"_note": "SR"},
    {"champions": [{"core_items": ["Goliath"]}]},
    {"champions": None},
    [1],
    "text",
    None,
    {"Ahri": {"keystone": "Electrocute", "secondary_runes": ["Taste of Blood"]}},
    {"Ahri": {"core_items": []}},
    {"Ahri": {"core_items": [" ", 3]}},
    {"Ahri": {"core_items": ["Luden's Echo"]}, "Annie": ["Goliath"]},
    {"Ahri": {"core_items": ["Luden's Echo"]}, "Annie": {"kit_notes": "x"}},
])
def test_unchecked_input_is_not_reported_clean(build, payload):
    assert "OK" not in _check(build(payload), "sr", NO_VERDICT)


def test_unreadable_files_are_no_verdict(tmp_path):
    bad = tmp_path / "sr_bad.json"
    for raw in (b"{bad", b"\xff\xfe\x00", b""):
        bad.write_bytes(raw)
        _check(bad, "sr", NO_VERDICT, "cannot read")
    _check(tmp_path, "sr", NO_VERDICT, "cannot read")


def test_a_duplicate_champion_is_no_verdict(tmp_path):
    path = tmp_path / "sr_twice.json"
    path.write_text('{"champions": {"A": {"core_items": ["Goliath"]}, "B": {"core_items": ["x"]},'
                    ' "A": {"core_items": ["x"]}}}', encoding="utf-8")
    _check(path, "sr", NO_VERDICT, "duplicate keys ['A']")


def test_a_violation_outranks_an_unchecked_entry(build):
    payload = {"Ahri": {"core_items": ["Goliath"]}, "Annie": None}
    _check(build(payload), "sr", CONTAMINATED, "Goliath", "Annie")


def test_bom_file_is_read(build):
    _check(build(_champ("Goliath"), encoding="utf-8-sig"), "sr", CONTAMINATED)


# -------------------------------------------------------------- mode detection
@pytest.mark.parametrize(("scope", "name", "mode"), [
    ("ARAM top 30 (Howling Abyss regular - NOT Mayhem)", "aram_top30.json", "aram"),
    ("ARAM Mayhem top 30", "x.json", "mayhem"),
    ("Arena tail (107 missing champs)", "x.json", "arena"),
    ("Summoner's Rift", "x.json", "sr"),
    ("SR next 30", "x.json", "sr"),
    ("", "aram_mayhem_builds.json", "mayhem"),
    ("", "sr_champion_builds.json", "sr"),
    (None, "arena_champion_builds.json", "arena"),
    (7, "aram_x.json", "aram"),
    ("SR and Arena", "aram_x.json", "aram"),
])
def test_mode_is_detected(build, scope, name, mode):
    path = build({"_meta": {"scope": scope}, **_champ("Zhonya's Hourglass")}, name)
    assert f"(mode={mode}," in _run(path).stdout


@pytest.mark.parametrize("name", ["misread.json", "paramount.json", "builds.json"])
def test_mode_is_not_guessed_from_part_of_a_word(build, name):
    res = _run(build({"_meta": "SR", **_champ("Goliath")}, name))
    assert res.returncode == NO_VERDICT
    assert "--mode" in res.stdout


# ------------------------------------------------------------------ item rules
@pytest.mark.parametrize(("item", "modes"), [
    # Arena shop only in DDragon, absent from the old list.
    ("Duskblade of Draktharr", {"sr", "aram", "mayhem"}),
    # Arena's name and the other shops' name for one item.
    ("Navori Flickerblades", set()),
    ("Navori Flickerblade", set()),
    ("Liandry's Anguish", set()),
    ("Liandry's Torment", set()),
    ("Hemomancer's Helm", {"sr", "aram", "mayhem"}),
    # Map 11 only through a 66xxxx Arena mirror id.
    ("Gargoyle Stoneplate", {"sr", "aram", "mayhem"}),
    ("Zephyr", {"sr", "aram", "mayhem"}),
    ("Atma's Reckoning", {"sr"}),
    # Not in the Arena shop.
    ("Hexdrinker", {"arena"}),
    # 123430 on map 12 and 3430 "Rite Of Ruin" in Arena.
    ("Rite of Ruin", {"sr", "aram"}),
    # An augment in Arena and in Mayhem.
    ("Goliath", {"sr", "aram"}),
    ("Mystic Punch", {"sr", "aram", "mayhem"}),
    ("Cloak of Starry Night", {"sr", "aram", "mayhem"}),
    ("Opportunity", {"sr", "aram"}),
    ("Galeforce", {"sr", "aram", "mayhem"}),
    # Two ids, one per shop.
    ("Sundered Sky", set()),
    # Not purchasable (it is a transformation) but on every map.
    ("Seraph's Embrace", set()),
    # Unknown to DDragon: not a cross-mode finding.
    ("No Such Item", set()),
])
def test_item_rule_per_mode(build, item, modes):
    path = build(_champ(item))
    for mode in ("sr", "aram", "mayhem", "arena"):
        _check(path, mode, CONTAMINATED if mode in modes else CLEAN)


@pytest.mark.parametrize("entry", [
    {"boots": "goliath"},
    {"full_build": ["Goliath (9.6% pick)"]},
    {"starter": "Goliath"},
    {"core_items": ["Pyromancer\u2019s Cloak"]},
    {"vs_tanks": "Swap in Hemomancer\u2019s Helm 4th"},
    {"vs_tanks": "Swap in Hemomancer's Helm 4th"},
    {"vs_tanks": "swap in hemomancer's helm 4th"},
    {"variants": [{"name": "default", "items": ["Goliath"]}]},
    {"situational": {"vs_dive": "Goliath second"}},
    {"a": {"b": [["Goliath"]]}},
])
def test_item_is_found_wherever_the_entry_names_it(build, entry):
    payload = {"Ahri": {"core_items": ["Zhonya's Hourglass"], **entry}}
    _check(build(payload), "sr", CONTAMINATED, "Ahri")


@pytest.mark.parametrize("entry", [
    {"vs_tanks": "look for an opportunity to flank"},
    {"vs_tanks": "Galeforced"},
    {"vs_tanks": "preGaleforce"},
    {"build_note": "Goliath was dropped"},
    {"_filtered_items": ["Goliath"]},
    {"_synthesis_note": "Goliath filtered"},
    {"variants": [{"items": ["Zhonya's Hourglass"], "_filtered_items": ["Goliath"]}]},
])
def test_prose_and_provenance_are_not_findings(build, entry):
    payload = {"Ahri": {"core_items": ["Zhonya's Hourglass"], **entry}}
    _check(build(payload), "sr", CLEAN, "OK")


@pytest.mark.parametrize(("entry", "code"), [
    ({"boots": "Ionian Boots of Lucidity"}, CLEAN),
    ({"boots": "Boots"}, CONTAMINATED),
    ({"boots": "Boots (tier 1)"}, CONTAMINATED),
    ({"vs_healing": "auto-procs Cull triggers"}, CLEAN),
    ({"build_changing_augments": ["The Brutalizer (Silver)"]}, CLEAN),
    ({"vs_healing": "Bramble Vest anvil"}, CONTAMINATED),
])
def test_arena_names_that_overlap_other_words(build, entry, code):
    payload = {"Ahri": {"core_items": ["Zhonya's Hourglass"], **entry}}
    _check(build(payload), "arena", code)


def test_each_item_is_counted_once_per_champion(build):
    payload = _champ("Goliath", full_build=["Goliath"])
    out = _check(build(payload), "sr", CONTAMINATED, "core_items[0]", "full_build[0]")
    assert "1 violation(s)" in out


def test_output_is_ascii_and_in_a_fixed_order(build):
    items = ["Goliath", "Mystic Punch", "Hemomancer's Helm", "Galeforce", "Runecarver"]
    entry = {"vs_tanks": " or ".join(items), "core_items": items}
    path = build({"\u82b1 \u2717": entry, "\u82b1": {}}, "\u82b1.json")
    runs = [_run(path, "--mode", "sr", hash_seed=seed) for seed in ("1", "2", "3")]
    assert {r.returncode for r in runs} == {CONTAMINATED}
    assert len({r.stdout for r in runs}) == 1
    assert runs[0].stdout.isascii()
    assert "5 violation(s)" in runs[0].stdout, runs[0].stderr


def test_an_error_about_a_non_ascii_path_is_printed(tmp_path):
    _check(tmp_path / "\u82b1.json", "sr", NO_VERDICT, "cannot read")


# ------------------------------------------------------------------ item table
def test_item_table_rows_without_a_usable_name_are_ignored(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import validate_build_data as vbd

    maps = {"11": True, "12": True, "30": True}
    rows = [5, {"name": None, "maps": maps}, {"name": " ", "maps": maps},
            {"name": "<b>Fire at Will</b>", "maps": maps}, {"name": "Relic Shield", "maps": {"11": False}},
            {"name": "Boots", "maps": maps}]
    table = tmp_path / "items.json"
    table.write_text(json.dumps({"data": dict(enumerate(rows))}), encoding="utf-8")
    assert vbd.load_item_maps(table) == {"boots": ("Boots", set(maps))}


@pytest.mark.parametrize("raw", [None, "{bad", "[]", "{}", '{"data": {}}',
                                 '{"data": {"1": {"name": "Boots"}}}'])
def test_no_item_table_is_no_verdict(build, tmp_path, monkeypatch, capsys, raw):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import validate_build_data as vbd

    table = tmp_path / "items.json"
    if raw is not None:
        table.write_text(raw, encoding="utf-8")
    monkeypatch.setattr(vbd, "ITEMS", table)
    assert vbd.main([str(build(_champ("Zhonya's Hourglass"))), "--mode", "sr"]) == NO_VERDICT
    assert "OK" not in capsys.readouterr().out


# ------------------------------------------------------------- canonical files
def test_canonical_files_get_a_verdict():
    """Every canonical file gets a verdict; none is refused as unchecked."""
    for mode in ("sr", "aram", "arena"):
        res = _run(META_BUILD / f"{mode}_champion_builds.json")
        assert res.returncode in {CLEAN, CONTAMINATED}, res.stdout + res.stderr
        assert f"(mode={mode}," in res.stdout
        assert "not checked" not in res.stdout


@pytest.mark.parametrize("name", ["rune_recommendations_sr.json", "matchup_weights.json"])
def test_a_file_without_builds_is_not_called_clean(name):
    res = _run(META_BUILD / name, "--mode", "sr")
    assert res.returncode in {CONTAMINATED, NO_VERDICT}
    assert "not checked" in res.stdout
    assert "OK" not in res.stdout
