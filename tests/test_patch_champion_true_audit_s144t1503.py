"""True-audit of scripts/patch_champion.py (S144-T-1503..1512).

The patcher rewrites the tracked data/meta_build/aram_champion_builds.json
that the coaches read in-process. Every test here was red against the
pre-audit module:

- S144-T-1503 validate_build raised on a non-dict entry, a None / int
  full_build and a non-str item, and read a str full_build as a clean
  build (it iterated the characters); a present but unknown aram_tier
  was never flagged.
- S144-T-1504 a repeated item was never flagged and its crit was counted
  once per copy, so three Galeforce read as 60 crit and passed the IE gate.
- S144-T-1505 `list` printed only the S / A / B / C / D / ? buckets, so a
  champion with any other tier vanished; an unhashable tier raised.
- S144-T-1506 a patch file with bad JSON, a non-object body or a non-str
  champion raised a traceback; a padded champion name wrote a phantom
  entry next to the real one.
- S144-T-1507 a champion naming a metadata key (leading underscore)
  overwrote the metadata (`_tiers`) or raised (`_note`, a str).
- S144-T-1508 the patch alone was validated, so a partial patch (only a
  build_note) was refused as "full_build is empty" though the merged
  entry was fine, and a merged entry that WAS broken was never checked.
- S144-T-1509 apply-all caught only SystemExit, so one malformed file
  aborted the run with a traceback and every later patch was skipped;
  a run with skipped files exited 0.
- S144-T-1510 a missing, malformed or non-object builds file raised a
  traceback from every subcommand.
- S144-T-1511 `show` called a champion with an empty entry "not found";
  `validate` exited 0 however many issues it printed.
- S144-T-1512 importing the module ran logging.basicConfig (root logger
  side effect); there was no main(argv) to call.
- S144-T-1513 (verifier round 1) a patch or builds file nested ~200k deep
  raised RecursionError; a patch carrying a lone surrogate raised
  UnicodeEncodeError at the save; a patch carrying NaN / -Infinity / 1e400
  exited 0 and wrote a bare NaN / Infinity token into the tracked JSON.
- S144-T-1514 (verifier round 1) `validate` skipped a non-object champion
  entry silently instead of reporting it.
- S144-T-1515 (verifier round 2) a file nested ~10k-16k deep parsed but
  raised RecursionError at the save or `show` (json.dumps recurses less deep
  than json.loads); reads now refuse anything past MAX_NESTING, a patch that
  would push the builds file past it is refused, and a NUL in a patch path
  exits 1.
"""
from __future__ import annotations

import json
import logging
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import patch_champion as pc  # noqa: E402

_BUILDS = {
    "_note": "metadata string",
    "_tiers": {"S": "best"},
    "Ahri": {"aram_tier": "S", "build_note": "old",
             "full_build": ["Luden's Echo", "Shadowflame"]},
}


@pytest.fixture
def builds(tmp_path, monkeypatch):
    path = tmp_path / "aram_champion_builds.json"
    path.write_bytes(json.dumps(_BUILDS, indent=2).encode("utf-8"))
    monkeypatch.setattr(pc, "BUILDS_FILE", path)
    return path


def _read(path: pathlib.Path) -> dict:
    return json.loads(path.read_bytes().decode("utf-8"))


def _patch(tmp_path: pathlib.Path, name: str, body) -> pathlib.Path:
    path = tmp_path / name
    text = body if isinstance(body, str) else json.dumps(body)
    path.write_bytes(text.encode("utf-8"))
    return path


# --- S144-T-1503 validate_build never raises and reads shape honestly ----

@pytest.mark.parametrize("data", [["x"], "x", None, 5])
def test_validate_build_flags_a_non_dict_entry(data):
    issues = pc.validate_build("A", data)
    assert issues == ["entry is not an object"]


@pytest.mark.parametrize("fb", [None, 5, {"a": 1}])
def test_validate_build_flags_a_non_list_full_build(fb):
    assert "full_build is not a list" in pc.validate_build("A", {"full_build": fb})


def test_a_str_full_build_is_not_read_as_characters():
    issues = pc.validate_build("A", {"full_build": "Infinity Edge"})
    assert issues == ["full_build is not a list"]


@pytest.mark.parametrize("item", [3031, ["x"], None, {"a": 1}])
def test_a_non_str_item_is_flagged_not_raised(item):
    issues = pc.validate_build("A", {"full_build": [item, "Galeforce"]})
    assert f"Non-string item in full_build: {item!r}" in issues


def test_an_unknown_tier_is_flagged_and_an_absent_one_is_not():
    assert "Unknown aram_tier: 'Z'" in pc.validate_build(
        "A", {"aram_tier": "Z", "full_build": ["Galeforce"]})
    assert pc.validate_build("A", {"full_build": ["Galeforce"]}) == []
    assert "Unknown aram_tier: ['S']" in pc.validate_build(
        "A", {"aram_tier": ["S"], "full_build": ["Galeforce"]})


# --- S144-T-1504 duplicates flagged, crit counted once per unique item ---

def test_a_repeated_item_is_flagged_and_counted_once_for_crit():
    issues = pc.validate_build(
        "A", {"full_build": ["Infinity Edge", "Galeforce", "Galeforce", "Galeforce"]})
    assert "Duplicate item in full_build: 'Galeforce'" in issues
    assert any(i.startswith("IE without sufficient crit: only 20%") for i in issues)


def test_a_clean_crit_build_still_validates_clean():
    fb = ["Infinity Edge", "Galeforce", "Rapid Firecannon", "The Collector"]
    assert pc.validate_build("A", {"full_build": fb}) == []


# --- S144-T-1505 list shows every tier ------------------------------------

def test_list_shows_a_champion_with_an_unknown_tier(builds, caplog):
    data = _read(builds)
    data["Zed"] = {"aram_tier": "Z"}
    data["Lux"] = {"aram_tier": ["S"]}
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    with caplog.at_level(logging.INFO, logger="patch_champion"):
        assert pc.main(["list"]) == 0
    text = caplog.text
    assert "Ahri" in text
    assert "Zed" in text
    assert "Lux" in text


# --- S144-T-1506 malformed patch files exit 1 with one line ---------------

@pytest.mark.parametrize("body", [
    "{bad", "[1, 2]", "", {"full_build": ["Galeforce"]},
    {"champion": ["Ahri"]}, {"champion": 5}, {"champion": "   "},
])
def test_a_malformed_patch_exits_1_and_keeps_the_builds(builds, tmp_path, body):
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", body)
    assert pc.main(["apply", str(patch)]) == 1
    assert builds.read_bytes() == before


def test_a_patch_with_undecodable_bytes_exits_1(builds, tmp_path):
    patch = tmp_path / "p.json"
    patch.write_bytes(b'{"champion": "\xff"}')
    assert pc.main(["apply", str(patch)]) == 1


def test_a_padded_champion_name_patches_the_real_entry(builds, tmp_path):
    patch = _patch(tmp_path, "p.json", {"champion": "  Ahri ", "build_note": "new"})
    assert pc.main(["apply", str(patch)]) == 0
    data = _read(builds)
    assert "  Ahri " not in data
    assert data["Ahri"]["build_note"] == "new"


def test_a_missing_patch_file_exits_1(builds, tmp_path):
    assert pc.main(["apply", str(tmp_path / "absent.json")]) == 1


# --- S144-T-1507 metadata keys are never patched --------------------------

@pytest.mark.parametrize("champ", ["_tiers", "_note", "_new"])
def test_a_metadata_key_champion_is_refused(builds, tmp_path, champ):
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", {"champion": champ, "full_build": ["Galeforce"]})
    assert pc.main(["apply", str(patch), "--force"]) == 1
    assert builds.read_bytes() == before


def test_a_non_object_existing_entry_is_refused(builds, tmp_path):
    data = _read(builds)
    data["Teemo"] = "not an object"
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", {"champion": "Teemo", "full_build": ["Nashor's Tooth"]})
    assert pc.main(["apply", str(patch), "--force"]) == 1
    assert builds.read_bytes() == before


# --- S144-T-1508 the MERGED entry is validated ----------------------------

def test_a_partial_patch_on_a_good_entry_applies(builds, tmp_path):
    patch = _patch(tmp_path, "p.json", {"champion": "Ahri", "build_note": "new"})
    assert pc.main(["apply", str(patch)]) == 0
    data = _read(builds)
    assert data["Ahri"]["build_note"] == "new"
    assert data["Ahri"]["full_build"] == ["Luden's Echo", "Shadowflame"]


def test_a_partial_patch_on_a_broken_entry_is_refused(builds, tmp_path):
    data = _read(builds)
    data["Vayne"] = {"full_build": ["Infinity Edge", "Long Sword"]}
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", {"champion": "Vayne", "build_note": "x"})
    assert pc.main(["apply", str(patch)]) == 1
    assert builds.read_bytes() == before
    assert pc.main(["apply", str(patch), "--force"]) == 0
    assert _read(builds)["Vayne"]["build_note"] == "x"


def test_a_new_champion_patch_applies(builds, tmp_path):
    patch = _patch(tmp_path, "p.json", {"champion": "Lux", "aram_tier": "A",
                                       "full_build": ["Luden's Echo"]})
    assert pc.main(["apply", str(patch)]) == 0
    assert _read(builds)["Lux"] == {"aram_tier": "A", "full_build": ["Luden's Echo"]}


# --- S144-T-1509 apply-all survives a bad file and reports it -------------

def test_apply_all_continues_past_a_malformed_file_and_exits_1(builds, tmp_path):
    pdir = tmp_path / "patches"
    pdir.mkdir()
    _patch(pdir, "a.json", "{bad")
    _patch(pdir, "b.json", [1])
    _patch(pdir, "c.json", {"champion": "Lux", "full_build": ["Luden's Echo"]})
    assert pc.main(["apply-all", str(pdir)]) == 1
    assert _read(builds)["Lux"]["full_build"] == ["Luden's Echo"]


def test_apply_all_all_good_exits_0(builds, tmp_path):
    pdir = tmp_path / "patches"
    pdir.mkdir()
    _patch(pdir, "a.json", {"champion": "Lux", "full_build": ["Luden's Echo"]})
    _patch(pdir, "b.json", {"champion": "Ahri", "build_note": "n"})
    assert pc.main(["apply-all", str(pdir)]) == 0
    data = _read(builds)
    assert data["Lux"]["full_build"] == ["Luden's Echo"]
    assert data["Ahri"]["build_note"] == "n"


def test_apply_all_on_a_missing_dir_exits_1(builds, tmp_path):
    assert pc.main(["apply-all", str(tmp_path / "nope")]) == 1


# --- S144-T-1510 a bad builds file exits 1 with one line ------------------

@pytest.mark.parametrize("raw", [b"{bad", b"[]", b"\xff\xfe", b""])
@pytest.mark.parametrize("cmd", [["list"], ["show", "Ahri"], ["validate"]])
def test_a_bad_builds_file_exits_1(builds, raw, cmd):
    builds.write_bytes(raw)
    assert pc.main(cmd) == 1


def test_a_missing_builds_file_exits_1(builds):
    builds.unlink()
    assert pc.main(["validate"]) == 1


def test_apply_on_a_bad_builds_file_exits_1_and_writes_nothing(builds, tmp_path):
    builds.write_bytes(b"{bad")
    patch = _patch(tmp_path, "p.json", {"champion": "Lux", "full_build": ["Galeforce"]})
    assert pc.main(["apply", str(patch)]) == 1
    assert builds.read_bytes() == b"{bad"


# --- S144-T-1511 show / validate exit codes -------------------------------

def test_show_finds_a_champion_with_an_empty_entry(builds):
    data = _read(builds)
    data["Teemo"] = {}
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    assert pc.main(["show", "Teemo"]) == 0


def test_show_of_an_absent_champion_exits_1(builds):
    assert pc.main(["show", "Nobody"]) == 1


def test_validate_exits_1_when_issues_exist_and_0_when_clean(builds):
    assert pc.main(["validate"]) == 0
    data = _read(builds)
    data["Vayne"] = {"full_build": ["Long Sword"]}
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    assert pc.main(["validate"]) == 1


# --- S144-T-1512 no import-time logging side effect -----------------------

def test_import_does_not_configure_the_root_logger():
    src = pathlib.Path(pc.__file__).read_text(encoding="utf-8")
    head = src.split("def main(", 1)[0]
    assert "logging.basicConfig(" not in head


def test_main_without_a_subcommand_prints_help_and_returns_2(capsys):
    assert pc.main([]) == 2
    assert "usage" in capsys.readouterr().out.lower()


def test_a_failed_save_exits_1_with_one_line(builds, tmp_path, monkeypatch):
    def denied(_builds):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(pc, "save_builds", denied)
    patch = _patch(tmp_path, "p.json", {"champion": "Lux", "full_build": ["Galeforce"]})
    assert pc.main(["apply", str(patch)]) == 1


# --- verifier round 1: no traceback, no bare NaN token --------------------

def _nested(depth: int) -> str:
    return '{"champion": "Lux", "x": ' + "[" * depth + "]" * depth + "}"


def test_a_deeply_nested_patch_exits_1(builds, tmp_path):
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", _nested(200000))
    assert pc.main(["apply", str(patch)]) == 1
    assert builds.read_bytes() == before


def test_a_deeply_nested_builds_file_exits_1(builds):
    builds.write_bytes(("[" * 200000 + "]" * 200000).encode("ascii"))
    assert pc.main(["validate"]) == 1


@pytest.mark.parametrize("body", [
    r'{"champion": "Lux", "build_note": "\ud800"}',
    r'{"champion": "\ud800x", "full_build": ["Galeforce"]}',
    '{"champion": "Lux", "full_build": ["Galeforce"], "score": NaN}',
    '{"champion": "Lux", "full_build": ["Galeforce"], "score": -Infinity}',
    '{"champion": "Lux", "full_build": ["Galeforce"], "score": 1e400}',
])
def test_an_unwritable_value_exits_1_and_writes_nothing(builds, tmp_path, body):
    before = builds.read_bytes()
    patch = _patch(tmp_path, "p.json", body)
    assert pc.main(["apply", str(patch), "--force"]) == 1
    assert builds.read_bytes() == before
    assert b"NaN" not in builds.read_bytes()


def test_validate_reports_a_non_object_champion_entry(builds, caplog):
    data = _read(builds)
    data["Teemo"] = "not an object"
    builds.write_bytes(json.dumps(data).encode("utf-8"))
    with caplog.at_level(logging.WARNING, logger="patch_champion"):
        assert pc.main(["validate"]) == 1
    assert "entry is not an object" in caplog.text


def test_a_surrogate_champion_name_is_refused_before_any_log_line(tmp_path):
    patch = _patch(tmp_path, "p.json", r'{"champion": "\ud800x", "full_build": []}')
    with pytest.raises(pc.RefusedError, match="not encodable"):
        pc._load_patch(patch)


# --- verifier round 2: the encode-side depth window and a NUL path --------

def _deep_object(depth: int) -> str:
    """A JSON object ``depth`` levels deep in total (outer object = 1)."""
    return '{"a": ' * depth + "1" + "}" * depth


@pytest.mark.parametrize("depth", [10000, 12000, 16000])
def test_a_mid_depth_patch_exits_1_without_a_traceback(builds, tmp_path, depth):
    before = builds.read_bytes()
    body = '{"champion": "Lux", "full_build": ["Galeforce"], "x": ' + _deep_object(depth) + "}"
    patch = _patch(tmp_path, "p.json", body)
    assert pc.main(["apply", str(patch), "--force"]) == 1
    assert builds.read_bytes() == before


@pytest.mark.parametrize("depth", [12000, 16000])
def test_a_mid_depth_builds_file_exits_1_on_show(builds, depth):
    builds.write_bytes(('{"Ahri": {"x": ' + _deep_object(depth) + "}}").encode("ascii"))
    assert pc.main(["show", "Ahri"]) == 1


def test_the_nesting_cap_boundary(builds, tmp_path):
    # patch depth d lands at builds depth d + 1: d = cap - 1 fits, d = cap does not
    cap = pc.MAX_NESTING
    ok = '{"champion": "Lux", "full_build": ["Galeforce"], "x": ' + _deep_object(cap - 2) + "}"
    assert pc._nesting_depth(json.loads(ok)) == cap - 1
    assert pc.main(["apply", str(_patch(tmp_path, "ok.json", ok))]) == 0
    assert pc.main(["validate"]) == 0
    over = '{"champion": "Zed", "full_build": ["Galeforce"], "x": ' + _deep_object(cap - 1) + "}"
    before = builds.read_bytes()
    assert pc.main(["apply", str(_patch(tmp_path, "over.json", over))]) == 1
    assert builds.read_bytes() == before
    too_deep = '{"champion": "Zed", "x": ' + _deep_object(cap) + "}"
    with pytest.raises(pc.RefusedError, match="nested deeper than"):
        pc._load_patch(_patch(tmp_path, "deep.json", too_deep))


def test_a_nul_in_the_patch_path_exits_1(builds):
    assert pc.main(["apply", "a\x00b.json"]) == 1
