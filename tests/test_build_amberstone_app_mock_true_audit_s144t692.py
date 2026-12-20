"""True-audit pass over tools/build_amberstone_app_mock.py (S144-T-2778..2781).

The shaper is the public-app compliance scrub (docs/AMBERSTONE_PUBLIC_APP.md
section 2), so its output must be a WHITELIST: only the named fields, each a
plain scalar or a list of plain ids, never a nested structure copied from the
fixture. Pinned here:

- S144-T-2778: a nested dict / list inside a passed-through field (a board
  entry, a carry item, a unit cost, a trait count, a post-game number) no
  longer reaches the module, so a win-rate style key the forbidden-key scan
  does not name (``top4_pct``) cannot ride through it.
- S144-T-2779: the scan also refuses augment data held as a VALUE (an augment
  api id in a board or item list) and any key naming ``top4``.
- S144-T-2780: flags are True only for a real ``true`` (``"false"`` was
  painted true), a games count is a whole non-negative int (``True`` passed as
  1), and a malformed row (non-dict comp, unit, trait; comp with no text id)
  is skipped instead of crashing the build.
- S144-T-2781: ``main`` reports a missing, unreadable or refused fixture as one
  ``error:`` line and exit 2, never a traceback.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

import tools.build_amberstone_app_mock as gen


def _sources() -> tuple[dict, dict]:
    return (
        json.loads(gen.COMPBOOK_SRC.read_text(encoding="utf-8")),
        json.loads(gen.POSTGAME_SRC.read_text(encoding="utf-8")),
    )


def _comp(**over: object) -> dict:
    base: dict = {
        "comp_id": "c-1",
        "origin": "solver",
        "label": "L",
        "carry": {"unit_api": "U1", "name": "Ahri", "cost": 4, "items": ["I1"], "item_names": ["Item"]},
        "boards": {"early": ["U1"], "mid": ["U1"], "late": ["U1"]},
        "units": {"U1": {"name": "Ahri", "cost": 4}},
        "trait_targets": [{"trait": "T", "count": 3}],
        "three_star": ["U1"],
        "sample": {"games": 6},
        "notes": "",
        "inferred": False,
    }
    base.update(over)
    return base


def _book(*comps: dict) -> dict:
    return {"book": {"set_id": "S", "set_content_version": "v", "selected_comp_id": "c-1", "comps": list(comps)}}


# --- characterization: the tracked fixtures still produce the tracked module ---


def test_tracked_module_is_byte_identical_after_the_hardening():
    assert gen.OUT.read_bytes() == gen.expected_text().encode("ascii")


# --- S144-T-2778: no nested structure passes through the whitelist ---


def test_nested_board_entry_with_unnamed_rate_key_is_not_copied():
    comp = _comp(boards={"early": ["U1", {"api": "U2", "top4_pct": 0.8}], "mid": [], "late": []})
    shaped = gen.shape_compbook(_book(comp))["comps"][0]
    assert shaped["boards"]["early"] == ["U1"]
    assert "top4_pct" not in json.dumps(shaped)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("unit_api", {"wr": 0.6}),
        ("cost", [1, 2]),
        ("items", ["I1", {"pick_pct": 3}]),
    ],
)
def test_carry_fields_are_scalars_or_id_lists(field: str, value: object):
    carry = {"unit_api": "U1", "name": "Ahri", "cost": 4, "items": ["I1"], "item_names": ["Item"]}
    carry[field] = value
    shaped = gen.shape_compbook(_book(_comp(carry=carry)))["comps"][0]["carry"]
    assert shaped["unit_api"] is None or isinstance(shaped["unit_api"], str)
    assert shaped["cost"] is None or isinstance(shaped["cost"], int)
    assert all(set(i) == {"api", "name"} and all(isinstance(v, str) for v in i.values()) for i in shaped["items"])
    text = json.dumps(shaped)
    assert "pick_pct" not in text
    assert '"wr"' not in text
    assert shaped[field] != value


def test_unit_and_trait_target_numbers_are_scalars():
    comp = _comp(
        units={"U1": {"name": {"x": 1}, "cost": {"wr": 1}}},
        trait_targets=[{"trait": ["T"], "count": {"pct": 1}}],
        three_star=["U1", {"x": 1}],
    )
    shaped = gen.shape_compbook(_book(comp))["comps"][0]
    assert shaped["units"] == {"U1": {"name": "U1", "cost": None}}
    assert shaped["trait_targets"] == [{"trait": None, "count": None}]
    assert shaped["three_star"] == ["U1"]


def test_post_game_numbers_and_board_fields_are_scalars():
    _, pg = _sources()
    pg = copy.deepcopy(pg)
    pg["match"]["placement"] = {"top4_pct": 1}
    pg["match"]["board"][0]["star"] = [2]
    pg["match"]["board"][0]["items"].append({"name": {"x": 1}})
    pg["match"]["traits"][0]["units"] = {"pct": 1}
    shaped = gen.shape_post_game(pg)
    assert shaped["placement"] is None
    assert shaped["board"][0]["star"] is None
    assert None not in shaped["board"][0]["items"]
    assert all(isinstance(i, str) for i in shaped["board"][0]["items"])
    assert shaped["traits"][0]["units"] is None
    assert "top4_pct" not in json.dumps(shaped)


# --- S144-T-2779: augment values and top4 keys are refused by the scan ---


def test_scan_refuses_an_augment_value():
    assert gen.forbidden_keys({"boards": {"late": ["TFT9_Augment_Example"]}}) == ["boards.late[0]"]


def test_build_mock_refuses_an_augment_id_in_a_board():
    cb, pg = _sources()
    cb = copy.deepcopy(cb)
    cb["book"]["comps"][0]["boards"]["late"].append("TFT_Augment_Example")
    with pytest.raises(ValueError, match=r"augment.*compbook\.comps\[0\]\.boards\.late\["):
        gen.build_mock(cb, pg)


def test_scan_refuses_a_top4_key_without_rate_suffix():
    assert gen.forbidden_keys({"a": {"top4_pct": 1}}) == ["a.top4_pct"]


def test_scan_still_passes_legitimate_values():
    ok = {"name": "Ashe", "notes": "Line from my own games", "origin": "solver", "lobby_size": 8}
    assert gen.forbidden_keys(ok) == []


# --- S144-T-2780: flags, counts, malformed rows ---


@pytest.mark.parametrize("raw", ["false", "true", 1, "yes", None])
def test_inferred_and_active_are_true_only_for_real_true(raw: object):
    shaped = gen.shape_compbook(_book(_comp(inferred=raw)))["comps"][0]
    assert shaped["inferred"] is False
    _, pg = _sources()
    pg = copy.deepcopy(pg)
    pg["match"]["traits"][0]["active"] = raw
    assert gen.shape_post_game(pg)["traits"][0]["active"] is False


def test_real_true_flags_stay_true():
    assert gen.shape_compbook(_book(_comp(inferred=True)))["comps"][0]["inferred"] is True


@pytest.mark.parametrize(("raw", "want"), [(True, None), (-1, None), (2.5, None), ("6", None), (0, 0), (6, 6)])
def test_games_is_a_whole_non_negative_int(raw: object, want: object):
    shaped = gen.shape_compbook(_book(_comp(sample={"games": raw})))["comps"][0]
    assert shaped["games"] == want
    assert shaped["games"] is not True


def test_malformed_rows_are_skipped_not_fatal():
    book = _book(
        "not-a-comp",
        _comp(comp_id=None),
        _comp(comp_id=""),
        _comp(comp_id="c-2", carry="x", units={"U1": "x"}, trait_targets=["x"], boards="x", sample="x"),
    )
    shaped = gen.shape_compbook(book)
    assert [c["comp_id"] for c in shaped["comps"]] == ["c-2"]
    assert shaped["selected_comp_id"] == "c-2"
    c = shaped["comps"][0]
    assert c["carry"]["items"] == []
    assert c["units"] == {"U1": {"name": "U1", "cost": None}}
    assert c["trait_targets"] == []
    assert c["boards"] == {"early": [], "mid": [], "late": []}
    pg = {"match": {"board": ["x", {"items": ["x"], "traits": ["x"]}], "traits": ["x"]}}
    shaped_pg = gen.shape_post_game(pg)
    assert shaped_pg["board"] == [{"name": "", "star": None, "cost": None, "items": [], "traits": []}]
    assert shaped_pg["traits"] == []


@pytest.mark.parametrize("resp", [None, [], "x", {"book": "x"}, {"book": {"comps": "x"}}])
def test_non_object_compbook_response_shapes_empty(resp: object):
    assert gen.shape_compbook(resp)["comps"] == []


@pytest.mark.parametrize("resp", [None, [], "x", {"match": "x"}])
def test_non_object_post_game_response_shapes_empty(resp: object):
    shaped = gen.shape_post_game(resp)
    assert shaped["board"] == []
    assert shaped["mode"] == "TFT"


# --- S144-T-2781: main reports a bad fixture as one error line, exit 2 ---


def test_main_reports_missing_fixture(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture):
    monkeypatch.setattr(gen, "COMPBOOK_SRC", tmp_path / "absent.json")
    monkeypatch.setattr(gen, "OUT", tmp_path / "out.js")
    assert gen.main(["--check"]) == 2
    assert gen.main([]) == 2
    err = capsys.readouterr().err
    assert err.startswith("error: ")
    assert "Traceback" not in err
    assert not (tmp_path / "out.js").exists()


def test_main_reports_bad_json_and_refused_scrub(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture
):
    cb, _ = _sources()
    bad = tmp_path / "bad.json"
    bad.write_bytes(b"{not json")
    monkeypatch.setattr(gen, "OUT", tmp_path / "out.js")
    monkeypatch.setattr(gen, "POSTGAME_SRC", bad)
    assert gen.main([]) == 2
    cb = copy.deepcopy(cb)
    cb["book"]["comps"][0]["boards"]["late"].append("TFT_Augment_Example")
    refused = tmp_path / "cb.json"
    refused.write_bytes(json.dumps(cb).encode("ascii"))
    monkeypatch.setattr(gen, "POSTGAME_SRC", gen.ROOT / "web" / "data" / "ui_mock" / "last_match_tft_merged.json")
    monkeypatch.setattr(gen, "COMPBOOK_SRC", refused)
    assert gen.main(["--check"]) == 2
    err = capsys.readouterr().err
    assert err.count("error: ") == 2
    assert "boards.late[" in err
    assert not (tmp_path / "out.js").exists()
