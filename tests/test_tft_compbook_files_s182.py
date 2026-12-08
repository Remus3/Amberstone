"""s182 S3: tft/compbook_files.py - the Comp Book's file I/O (operator comp file + selection).

Rulings (scratchpad tft_comp_builds_rulings.md): R3 the operator comp file is the gitignored
data/tft/comps_set<N>.json with NO stat fields; R9 the selection is the gitignored
data/tft/compbook_selected.json, written atomically (tmp then replace); the tracked comp
selector file is never touched. All I/O is fail-soft (never raises).
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from tft import compbook_files as cf
from tft import engine as tft_engine

REPO = Path(__file__).resolve().parent.parent
GOOD_SOURCE = "operator-measured: my own Set 19 games (RM-616 records), Riot set-data ids only"


def _doc(**over):
    doc = {"_source": GOOD_SOURCE, "schema": 1, "set_id": 19,
           "comps": [{"comp_id": "op-x", "carry": {"unit_api": "DA_19_Ahri", "items": []},
                      "boards": {"early": ["DA_19_Ahri"], "mid": ["DA_19_Ahri"],
                                 "late": ["DA_19_Ahri"]}}]}
    doc.update(over)
    return doc


def _write(root: Path, n: int, doc) -> Path:
    p = cf.curated_path(n, root)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
    return p


# ----------------------------------------------------------------- paths


def test_paths_are_the_gitignored_data_tft_files(tmp_path):
    assert cf.curated_path(19, tmp_path) == tmp_path / "data" / "tft" / "comps_set19.json"
    assert cf.selected_path(tmp_path) == tmp_path / "data" / "tft" / "compbook_selected.json"


def test_default_root_is_the_repo_and_data_tft_is_gitignored():
    assert cf.curated_path(19) == REPO / "data" / "tft" / "comps_set19.json"
    gi = (REPO / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert any(line.strip() in ("data/tft/", "/data/tft/", "data/tft") for line in gi)


def test_module_never_names_the_tracked_comp_selector_or_the_engine():
    src = (REPO / "tft" / "compbook_files.py").read_text(encoding="utf-8")
    assert "comp_state" not in src
    assert tft_engine.ENGINE_NAME.lower() not in src.lower()
    src.encode("ascii")                                  # ASCII only
    assert "\r" not in src


# ------------------------------------------------------------- curated load


def test_load_curated_returns_the_parsed_doc(tmp_path):
    _write(tmp_path, 19, _doc())
    got = cf.load_curated(19, tmp_path)
    assert got["comps"][0]["comp_id"] == "op-x" and got["_source"] == GOOD_SOURCE


def test_load_curated_absent_malformed_or_not_an_object_is_none(tmp_path):
    assert cf.load_curated(19, tmp_path) is None
    _write(tmp_path, 19, "{not json")
    assert cf.load_curated(19, tmp_path) is None
    _write(tmp_path, 19, "[1, 2]")
    assert cf.load_curated(19, tmp_path) is None
    _write(tmp_path, 19, b"\xff\xfe".decode("latin-1"))
    assert cf.load_curated(19, tmp_path) is None


def test_load_curated_bad_set_number_is_none(tmp_path):
    assert cf.load_curated("19", tmp_path) is None
    assert cf.load_curated(-1, tmp_path) is None
    assert cf.load_curated(True, tmp_path) is None


def test_load_curated_oversize_file_is_refused(tmp_path):
    big = _doc(padding="x" * (cf.CURATED_MAX_BYTES + 10))
    _write(tmp_path, 19, big)
    assert cf.load_curated(19, tmp_path) is None


@pytest.mark.parametrize("source", [
    None, "", "my own notes", "some-site.gg says so", "https://example.com/x operator-measured",
    "operator-measured via guide site W", "rc-authored; see aggregator C",
    "operator-measured from metasrc.com", "communitydragon.org rc-authored",
])
def test_load_curated_rejects_a_source_that_fails_provenance(tmp_path, source):
    _write(tmp_path, 19, _doc(_source=source))
    assert cf.load_curated(19, tmp_path) is None


@pytest.mark.parametrize("source", ["operator-measured", "rc-authored: from set data ids",
                                    "Rc-Measured from my games"])
def test_load_curated_accepts_an_rc_own_source(tmp_path, source):
    _write(tmp_path, 19, _doc(_source=source))
    assert cf.load_curated(19, tmp_path) is not None


def test_load_curated_rejects_a_missing_source_key(tmp_path):
    d = _doc()
    del d["_source"]
    _write(tmp_path, 19, d)
    assert cf.load_curated(19, tmp_path) is None


@pytest.mark.parametrize("key", ["top4_rate", "avg_placement", "win_rate", "games_played",
                                 "sample_size", "pick_rate"])
def test_load_curated_rejects_a_stat_field_anywhere(tmp_path, key):
    d = _doc()
    d["comps"][0][key] = 0.5
    _write(tmp_path, 19, d)
    assert cf.load_curated(19, tmp_path) is None
    d2 = _doc()
    d2["comps"][0]["carry"][key] = 1
    _write(tmp_path, 19, d2)
    assert cf.load_curated(19, tmp_path) is None
    d3 = _doc()
    d3["comps"].append({"nested": [{"deep": {key: 1}}]})
    _write(tmp_path, 19, d3)
    assert cf.load_curated(19, tmp_path) is None


def test_curated_problems_names_each_violation():
    assert cf.curated_problems(_doc()) == []
    assert any("_source" in p for p in cf.curated_problems(_doc(_source=None)))
    bad = _doc()
    bad["comps"][0]["avg_placement"] = 3.0
    probs = cf.curated_problems(bad)
    assert probs and any("avg_placement" in p for p in probs)
    assert cf.curated_problems([]) and cf.curated_problems("x")


def test_provenance_constants_equal_the_rm846_guard():
    """The loader re-implements the RM-846 rule-2/3 checks; its constants must equal the guard's."""
    from tests import test_tft_meta_provenance_rm846 as guard
    assert tuple(cf.RC_OWN) == tuple(guard.RC_OWN)
    assert cf.DESCRIPTOR_RE.pattern == guard.DESCRIPTOR_RE.pattern
    assert cf.DESCRIPTOR_RE.flags == guard.DESCRIPTOR_RE.flags
    assert cf.HOST_RE.pattern == guard.HOST_RE.pattern
    assert cf.HOST_RE.flags == guard.HOST_RE.flags
    assert frozenset(cf.STAT_KEYS) == frozenset(guard.STAT_KEYS)
    assert guard.RC_OWN and guard.STAT_KEYS                   # anchored: not an empty comparison


# ----------------------------------------------------------------- selection


def test_selection_round_trips(tmp_path):
    assert cf.load_selected(19, tmp_path) is None            # absent
    assert cf.save_selected(19, "op-x", tmp_path, now=1765000000.0) is True
    assert cf.load_selected(19, tmp_path) == "op-x"
    doc = json.loads(cf.selected_path(tmp_path).read_text(encoding="utf-8"))
    assert doc == {"set_id": 19, "comp_id": "op-x", "at": 1765000000.0}


def test_selection_for_another_set_reads_as_none(tmp_path):
    cf.save_selected(18, "c-aaaaaaaaaa", tmp_path)
    assert cf.load_selected(19, tmp_path) is None
    assert cf.load_selected(18, tmp_path) == "c-aaaaaaaaaa"


def test_selection_can_be_cleared(tmp_path):
    cf.save_selected(19, "op-x", tmp_path)
    assert cf.save_selected(19, None, tmp_path) is True
    assert cf.load_selected(19, tmp_path) is None
    doc = json.loads(cf.selected_path(tmp_path).read_text(encoding="utf-8"))
    assert doc["comp_id"] is None and doc["set_id"] == 19


def test_save_selected_is_atomic_tmp_then_replace(tmp_path, monkeypatch):
    cf.save_selected(19, "op-old", tmp_path)
    seen = {}
    real = os.replace

    def spy(src, target):
        seen["tmp_existed"] = Path(src).exists()
        seen["tmp_name"] = Path(src).name
        seen["target"] = Path(target)
        return real(src, target)

    # the writer is core.polled_json.atomic_write_json, which calls os.replace
    monkeypatch.setattr(os, "replace", spy)
    assert cf.save_selected(19, "op-new", tmp_path) is True
    assert seen["tmp_existed"] is True and seen["tmp_name"] != "compbook_selected.json"
    assert seen["target"] == cf.selected_path(tmp_path)
    assert [p.name for p in cf.selected_path(tmp_path).parent.iterdir()] == ["compbook_selected.json"]


def test_a_failed_replace_leaves_the_old_selection_and_never_raises(tmp_path, monkeypatch):
    cf.save_selected(19, "op-old", tmp_path)

    def boom(src, target):
        raise OSError("disk says no")

    monkeypatch.setattr(os, "replace", boom)
    assert cf.save_selected(19, "op-new", tmp_path) is False
    assert cf.load_selected(19, tmp_path) == "op-old"
    assert [p.name for p in cf.selected_path(tmp_path).parent.iterdir()] == ["compbook_selected.json"]


@pytest.mark.parametrize("bad", ["", "../x", "a/b", "x" * 65, " op", "op x", "\\u00e9", 5, ["a"]])
def test_save_selected_refuses_a_malformed_id(tmp_path, bad):
    assert cf.save_selected(19, bad, tmp_path) is False
    assert not cf.selected_path(tmp_path).exists()


def test_save_selected_unwritable_root_never_raises(tmp_path):
    blocker = tmp_path / "data"
    blocker.write_text("a file where the dir must go", encoding="utf-8")
    assert cf.save_selected(19, "op-x", tmp_path) is False


def test_load_selected_ignores_a_corrupt_or_hostile_file(tmp_path):
    p = cf.selected_path(tmp_path)
    p.parent.mkdir(parents=True)
    for text in ("{oops", "[]", json.dumps({"set_id": 19, "comp_id": "../etc"}),
                 json.dumps({"set_id": "19", "comp_id": "op-x"}),
                 json.dumps({"set_id": 19, "comp_id": 7}), ""):
        p.write_text(text, encoding="utf-8")
        assert cf.load_selected(19, tmp_path) is None
    assert re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", "op-x")
