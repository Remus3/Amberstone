"""True-audit S144-T-2197: tools/compare_101qq_vs_ddragon.py on junk input.

The tool aligns a captured third-party Tencent 101.qq.com payload to
DDragon champion keys and, with ``--out``, rewrites
``data/external/101qq_id_map.json``, the id map the live duo-synergy
consumer ``core/smoothed_rates_101qq.py`` loads. Every input is a file RC
did not shape: the capture, the DDragon cache index and champion.json, and
the operator's hand-written override file. Each test below was red on the
pre-audit file:

  * a list-topped or non-text ``_index.json`` raised out of the resolver,
    and a ``latest_pulled`` of ``../x`` read a champion.json outside the
    cache;
  * a malformed, non-UTF-8, list-topped or wrong-shaped champion.json
    raised out of ``load_ddragon_keys``, and a non-ASCII digit key
    (U+00B2) was taken as a champion id;
  * a non-UTF-8 override raised, a list / string override raised
    TypeError inside ``build_alignment``, and a null / blank / numeric
    override name was written into the id map;
  * an error envelope (``data`` null) and an envelope wrapping a dict
    reported ``code`` / ``data`` / ``message`` as champion ids;
  * a float id read ``1.0``, a bool read ``True``, a padded id kept its
    spaces and a nested object was reported as an id;
  * a non-UTF-8 or too-deep capture raised a traceback out of ``main``;
  * ``--out`` with nothing aligned overwrote the prior id map with ``{}``
    and exited 0.
"""
from __future__ import annotations

import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import pytest

from tools import compare_101qq_vs_ddragon as cmp_mod

_WRAPPED = (Path(__file__).resolve().parent / "fixtures" / "qq101"
            / "hero_rank_double_wrapped.json")


def _champ_json(entries: dict) -> str:
    return json.dumps({"type": "champion", "data": entries})


def _cache(root: Path, versions: dict[str, str], index: object = None) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for ver, body in versions.items():
        (root / ver).mkdir()
        (root / ver / "champion.json").write_text(body, encoding="utf-8")
    if index is not None:
        text = index if isinstance(index, str) else json.dumps(index)
        (root / "_index.json").write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def cache_root(tmp_path, monkeypatch):
    root = tmp_path / "ddragon"
    monkeypatch.setattr(cmp_mod, "_DDRAGON_CACHE_ROOT", root)
    monkeypatch.setattr(cmp_mod, "_OPERATOR_OVERRIDE", tmp_path / "override.json")
    return root


_ASHE = {"Ashe": {"key": "22", "name": "Ashe"}}


# -- the DDragon cache resolver -------------------------------------------

@pytest.mark.parametrize("index", [[], '"16.10.1"', {"latest_pulled": 16},
                                   {"latest_pulled": None}])
def test_resolver_falls_back_past_a_wrong_shaped_index(cache_root, index):
    _cache(cache_root, {"16.9.1": "{}", "16.10.1": "{}"}, index=index)
    assert cmp_mod._ddragon_champion_json() == cache_root / "16.10.1" / "champion.json"


def test_resolver_never_leaves_the_cache_on_a_traversal_index(cache_root, tmp_path):
    _cache(cache_root, {"16.10.1": "{}"}, index={"latest_pulled": "../evil"})
    (tmp_path / "evil").mkdir()
    (tmp_path / "evil" / "champion.json").write_text("{}", encoding="utf-8")
    assert cmp_mod._ddragon_champion_json() == cache_root / "16.10.1" / "champion.json"


def test_resolver_ignores_a_non_ascii_digit_version_dir(cache_root):
    _cache(cache_root, {"16.10.1": "{}", "9" + chr(0x0669) + ".1.1": "{}"})
    assert cmp_mod._ddragon_champion_json() == cache_root / "16.10.1" / "champion.json"


def test_resolver_keeps_the_index_pin(cache_root):
    _cache(cache_root, {"16.9.1": "{}", "16.10.1": "{}"},
           index={"latest_pulled": "16.9.1"})
    assert cmp_mod._ddragon_champion_json() == cache_root / "16.9.1" / "champion.json"


# -- load_ddragon_keys -----------------------------------------------------

@pytest.mark.parametrize("body", ["{not json", "[]", '"x"', '{"data": []}',
                                  '{"data": "x"}', "[" * 100000])
def test_unreadable_champion_json_reads_as_no_ddragon(cache_root, body):
    _cache(cache_root, {"16.10.1": body})
    assert cmp_mod.load_ddragon_keys() == {"by_id": {}, "by_name_lower": {}}


def test_non_utf8_champion_json_reads_as_no_ddragon(cache_root):
    _cache(cache_root, {"16.10.1": "{}"})
    (cache_root / "16.10.1" / "champion.json").write_bytes(b'{"data": \xff}')
    assert cmp_mod.load_ddragon_keys() == {"by_id": {}, "by_name_lower": {}}


def test_a_bad_champion_entry_is_skipped_not_raised(cache_root):
    entries = dict(_ASHE)
    entries["Junk"] = ["not", "a", "dict"]
    entries["Squared"] = {"key": chr(0x00B2)}
    entries["Jinx"] = {"key": 222}
    _cache(cache_root, {"16.10.1": _champ_json(entries)})
    keys = cmp_mod.load_ddragon_keys()
    assert keys["by_id"] == {"22": "Ashe", "222": "Jinx"}
    assert "junk" not in keys["by_name_lower"]
    assert keys["by_name_lower"]["squared"] == "Squared"


# -- the operator override -------------------------------------------------

@pytest.mark.parametrize("body", [b'["1"]', b'"123"', b"\xff\xfe", b"7"])
def test_a_wrong_shaped_override_file_reads_as_none(cache_root, tmp_path, body):
    (tmp_path / "override.json").write_bytes(body)
    assert cmp_mod.load_override() == {}


def test_override_drops_a_blank_or_non_text_name(cache_root, tmp_path):
    (tmp_path / "override.json").write_text(json.dumps(
        {"1": None, "2": "", "3": "   ", "4": 22, " 5 ": " Ashe "}), encoding="utf-8")
    assert cmp_mod.load_override() == {"5": "Ashe"}


@pytest.mark.parametrize("override", ["123", ["1"], None, 5])
def test_build_alignment_never_raises_on_a_wrong_shaped_override(override):
    result = cmp_mod.build_alignment([{"championid1": "1"}],
                                     {"by_id": {}, "by_name_lower": {}}, override)
    assert result["aligned"] == {}
    assert result["unmatched"] == ["1"]


def test_build_alignment_never_writes_a_null_override_name():
    ddragon = {"by_id": {"1": "Annie"}, "by_name_lower": {}}
    result = cmp_mod.build_alignment([{"championid1": "1"}], ddragon, {"1": None})
    assert result["aligned"] == {"1": "Annie"}


# -- the capture -----------------------------------------------------------

@pytest.mark.parametrize("envelope", [
    {"code": 1, "data": None, "message": "error"},
    {"code": 0, "data": "x", "message": "success"},
    {"code": 0, "data": 5, "message": "success"},
])
def test_an_error_envelope_carries_no_champion_ids(envelope):
    assert cmp_mod._collect_ids(cmp_mod.unwrap_envelope(envelope)) == []


def test_an_envelope_wrapping_a_dict_yields_its_keys():
    wrapped = {"code": 0, "data": {"22": [], "147": []}, "message": "success"}
    assert cmp_mod._collect_ids(cmp_mod.unwrap_envelope(wrapped)) == ["22", "147"]


def test_record_ids_are_normalised_and_junk_is_dropped():
    records = [
        {"championid1": 22.0, "championid2": True},
        {"championid1": " 147 ", "championid2": {"a": 1}},
        {"championid1": 22, "championid2": float("nan")},
        {"championid1": "", "championid2": -3},
        {"championid1": ["x"], "championid2": 1.5},
        "not a record",
    ]
    assert cmp_mod._collect_ids(records) == ["22", "147"]


def test_dict_shape_keys_are_stripped_and_deduplicated():
    assert cmp_mod._collect_ids({" 22": [], "22": [], " ": []}) == ["22"]


# -- main ------------------------------------------------------------------

def _main(args: list[str]) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        rc = cmp_mod.main(args)
    return rc, out.getvalue(), err.getvalue()


def test_a_non_utf8_capture_is_an_error_not_a_traceback(tmp_path):
    cap = tmp_path / "cap.json"
    cap.write_bytes(b'{"code": \xff}')
    rc, _, err = _main(["--json", str(cap)])
    assert rc == 1
    assert "ERROR" in err


def test_a_too_deep_capture_is_an_error_not_a_traceback(tmp_path):
    cap = tmp_path / "cap.json"
    cap.write_text("[" * 100000, encoding="utf-8")
    rc, _, err = _main(["--json", str(cap)])
    assert rc == 1
    assert "ERROR" in err


def test_out_refuses_to_replace_the_map_when_nothing_aligned(cache_root, tmp_path):
    cap = tmp_path / "cap.json"
    cap.write_text(json.dumps([{"championid1": "999999"}]), encoding="utf-8")
    out = tmp_path / "101qq_id_map.json"
    before = b'{\n  "22": "Ashe"\n}'
    out.write_bytes(before)
    rc, _, err = _main(["--json", str(cap), "--out", str(out)])
    assert rc == 1
    assert "refusing" in err
    assert out.read_bytes() == before


def test_out_refuses_when_the_ddragon_cache_is_absent(cache_root, tmp_path):
    out = tmp_path / "101qq_id_map.json"
    rc, _, _ = _main(["--json", str(_WRAPPED), "--out", str(out)])
    assert rc == 1
    assert not out.exists()


def test_out_still_writes_a_real_alignment(cache_root, tmp_path):
    _cache(cache_root, {"16.10.1": _champ_json(_ASHE)})
    cap = tmp_path / "cap.json"
    cap.write_text(json.dumps({"code": 0, "message": "success", "data": [
        {"championid1": "22", "championid2": "999999"}]}), encoding="utf-8")
    out = tmp_path / "101qq_id_map.json"
    rc, stdout, _ = _main(["--json", str(cap), "--out", str(out)])
    assert rc == 0
    assert json.loads(out.read_text(encoding="utf-8")) == {"22": "Ashe"}
    assert json.loads(stdout.split("Wrote id_map")[0])["summary"]["unmatched_count"] == 1
