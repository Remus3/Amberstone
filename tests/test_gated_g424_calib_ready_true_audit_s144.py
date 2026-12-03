"""True-audit tests for tools/gated_g424_calib_ready.py (s144 lane 8).

The grader exists to predict what core.vision_profiles does for the live HUD
key. It drifted from that module in four ways, each pinned here:

- S144-T-2078: the base still was found by reading reference META JSON and
  skipping any stem with "__" as a named state. The calibrator loads the
  ``<safe(key)>.jpg`` (load_reference), so a key whose toggle is unset ("?")
  lost its base still, a jpg with no meta was missed, and a meta with no jpg
  was counted.
- S144-T-2079: the profile tier was keyed on the config_key INSIDE each file,
  while load_profile opens the FILE named for the key. A renamed file graded
  CALIBRATED, a profile over the listing cap was missed, and an
  ``unknown.json`` profile (KEY_UNKNOWN) was predicted as legacy.
- S144-T-2080: a missing, blank or non-directory --root graded a confident
  verdict over an empty tree instead of refusing.
- S144-T-2081: a too-deep JSON file escaped as a RecursionError traceback, a
  non-dict hud or layout raised AttributeError, a non-numeric resolution
  parsed as a key, and a REFUSED line could carry non-ASCII.

Parity tests run the real core.vision_profiles functions over the same tmp
tree (PROFILES_DIR / REFERENCE_DIR monkeypatched), so the grader cannot drift
again silently. Every input is hand-built (RM-906: no real ids).
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from core import hud_settings as hs
from core import vision_profiles as vp
from tools import gated_g424_calib_ready as g424

LAY0 = {"GlobalScale": "0.0000", "ShowTeamFramesOnLeft": "0", "MirroredScoreboard": "0",
        "FlipMiniMap": "0", "MinimapScale": "1.6200"}


def _key(res: str = "2560x1440", **over) -> str:
    lay = dict(LAY0, **over)
    return "|".join([res] + [f"{k}={lay[k]}" for k in hs._LAYOUT_KEYS])


def _hud(ck: str, **over) -> dict:
    return {"config_key": ck, "layout": dict(LAY0, **over)}


CAL = _key()


def _profile(root: Path, ck: str, stem=None, body=None) -> Path:
    d = root / g424.PROFILES_REL
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{stem if stem is not None else vp._safe(ck)}.json"
    if body is None:
        body = json.dumps({"config_key": ck, "base": [2560, 1440], "regions": {}})
    p.write_text(body, encoding="utf-8")
    return p


def _still(root: Path, ck: str, *, jpg=True, meta=True, state=None) -> None:
    d = root / g424.REF_REL
    d.mkdir(parents=True, exist_ok=True)
    stem = vp._safe(ck) + (f"__{vp._safe(state)}" if state else "")
    if jpg:
        (d / f"{stem}.jpg").write_bytes(b"\xff\xd8\xff\xe0fake")
    if meta:
        (d / f"{stem}.json").write_text(
            json.dumps({"config_key": ck, "state": state or "base"}), encoding="utf-8")


@pytest.fixture
def real_dirs(tmp_path, monkeypatch):
    """Point the REAL core.vision_profiles at the same tmp tree."""
    monkeypatch.setattr(vp, "PROFILES_DIR", tmp_path / g424.PROFILES_REL)
    monkeypatch.setattr(vp, "REFERENCE_DIR", tmp_path / g424.REF_REL)
    return tmp_path


# ---- S144-T-2078: the base still is the jpg the calibrator loads -----------

def test_base_still_with_unset_toggle_is_seen(tmp_path):
    live = _key(MinimapScale="?")
    assert "__" in vp._safe(live)  # the old named-state heuristic's blind spot
    _still(tmp_path, live)
    out, code = g424.run(tmp_path, hud=_hud(live, MinimapScale="?"))
    assert (out["verdict"], code) == ("READY_TO_CALIBRATE", 3)
    assert live in out["base_stills"]


def test_base_still_jpg_without_meta_counts(tmp_path):
    _still(tmp_path, CAL, meta=False)
    out, code = g424.run(tmp_path, hud=_hud(CAL))
    assert (out["verdict"], code) == ("READY_TO_CALIBRATE", 3)
    assert out["base_stills"] == [CAL]


def test_meta_without_jpg_is_not_a_base_still(tmp_path):
    _still(tmp_path, CAL, jpg=False)
    out, code = g424.run(tmp_path, hud=_hud(CAL))
    assert (out["verdict"], code) == ("NEEDS_REFERENCE", 3)
    assert CAL not in out["base_stills"]


def test_named_state_is_not_a_base_still(tmp_path):
    _still(tmp_path, CAL, state="self_dead")
    out, _code = g424.run(tmp_path, hud=_hud(CAL))
    assert out["verdict"] == "NEEDS_REFERENCE"
    assert out["base_stills"] == []


@pytest.mark.parametrize("layout", [
    dict(jpg=True, meta=True), dict(jpg=True, meta=False),
    dict(jpg=False, meta=True), dict(jpg=False, meta=False)])
@pytest.mark.parametrize("over", [{}, {"MinimapScale": "?"}, {"GlobalScale": ""}])
def test_base_still_parity_with_load_reference(real_dirs, layout, over):
    live = _key(**over)
    if layout["jpg"] or layout["meta"]:
        _still(real_dirs, live, **layout)
    out, _code = g424.run(real_dirs, hud=_hud(live, **over))
    assert (out["verdict"] == "READY_TO_CALIBRATE") is vp.load_reference(live)["ok"]


# ---- S144-T-2079: the profile tier is the FILE load_profile opens ----------

def test_renamed_profile_file_is_not_calibrated(real_dirs):
    _profile(real_dirs, CAL, stem="renamed")
    out, _code = g424.run(real_dirs, hud=_hud(CAL))
    assert out["verdict"] == "NEEDS_REFERENCE"
    assert out["predicted_tier"] == vp.load_profile(CAL)["source"] == "resolution_seed"
    assert CAL not in out["profiles"]


def test_profile_file_holding_another_key_is_profile_tier_not_calibrated(real_dirs):
    other = _key(MinimapScale="0.9300")
    _profile(real_dirs, CAL, body=json.dumps({"config_key": other, "regions": {}}))
    out, _code = g424.run(real_dirs, hud=_hud(CAL))
    assert out["predicted_tier"] == vp.load_profile(CAL)["source"] == "profile"
    assert out["verdict"] == "NEEDS_REFERENCE"
    assert out["profile_file_key_mismatch"] is True


def test_unknown_key_with_unknown_profile_file_predicts_profile(real_dirs):
    _profile(real_dirs, "unknown")
    out, code = g424.run(real_dirs, hud=_hud("unknown"))
    assert (out["verdict"], code) == ("KEY_UNKNOWN", 4)
    assert out["predicted_tier"] == vp.load_profile("unknown")["source"] == "profile"


def test_oversize_live_profile_is_refused_not_missed(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(g424, "MAX_FILE_BYTES", 64)
    _profile(tmp_path, CAL, body=json.dumps({"config_key": CAL, "regions": {"r": [1] * 40}}))
    monkeypatch.setattr(g424, "_read_hud", lambda: _hud(CAL))
    assert g424.main(["--root", str(tmp_path)]) == 2
    assert "REFUSED" in capsys.readouterr().err


@pytest.mark.parametrize("scenario", [
    "none", "exact", "exact_junk", "exact_list", "exact_empty", "exact_deep",
    "seed_file", "seed_file_junk", "seed_file_unseeded_res", "unseeded_res",
    "unknown_none", "unknown_file"])
def test_predicted_tier_parity_with_load_profile(real_dirs, scenario):
    live = CAL
    if scenario.startswith("unknown"):
        live = "unknown"
    if scenario in ("seed_file_unseeded_res", "unseeded_res"):
        live = _key(res="1920x1200")
    if scenario == "exact":
        _profile(real_dirs, live)
    elif scenario == "exact_junk":
        _profile(real_dirs, live, body="{not json")
    elif scenario == "exact_list":
        _profile(real_dirs, live, body="[1, 2]")
    elif scenario == "exact_empty":
        _profile(real_dirs, live, body="")
    elif scenario == "exact_deep":
        _profile(real_dirs, live, body="[" * 100000)
    elif scenario == "seed_file":
        _profile(real_dirs, "2560x1440")
    elif scenario == "seed_file_junk":
        _profile(real_dirs, "2560x1440", body="{bad")
    elif scenario == "seed_file_unseeded_res":
        _profile(real_dirs, "1920x1200", body=json.dumps({"base": [1920, 1200]}))
    elif scenario == "unknown_file":
        _profile(real_dirs, "unknown")
    out, _code = g424.run(real_dirs, hud=_hud(live))
    assert out["predicted_tier"] == vp.load_profile(live)["source"], scenario


# ---- S144-T-2080: a bad --root refuses -------------------------------------

@pytest.mark.parametrize("kind", ["absent", "file", "blank", "empty"])
def test_bad_root_is_refused(tmp_path, monkeypatch, capsys, kind):
    monkeypatch.setattr(g424, "_read_hud", lambda: _hud(CAL))
    if kind == "empty":
        arg = ""  # Path("") is "." - a directory - so is_dir alone passes it
    elif kind == "absent":
        arg = str(tmp_path / "absent")
    elif kind == "file":
        f = tmp_path / "f.txt"
        f.write_text("x", encoding="utf-8")
        arg = str(f)
    else:
        arg = "  "
    assert g424.main(["--root", arg]) == 2
    err = capsys.readouterr().err
    assert err.startswith("REFUSED") and err.isascii()


# ---- S144-T-2081: junk never tracebacks ------------------------------------

def test_deeply_nested_json_is_skipped_not_fatal(tmp_path):
    d = tmp_path / g424.PROFILES_REL
    d.mkdir(parents=True)
    (d / "deep.json").write_text("[" * 100000, encoding="utf-8")
    assert g424.scan_keys(d) == []


@pytest.mark.parametrize("hud", [[], "junk", 7,
                                 {"config_key": CAL, "layout": "junk"},
                                 {"config_key": CAL, "layout": [1, 2]}])
def test_junk_hud_shapes_do_not_traceback(tmp_path, hud):
    out, _code = g424.run(tmp_path, hud=hud)
    assert out["verdict"] in ("KEY_UNKNOWN", "NEEDS_REFERENCE")
    assert all(isinstance(v, str) for v in out["live_layout"].values())


@pytest.mark.parametrize("bad", ["fooxbar|GlobalScale=0", "0x0|GlobalScale=0",
                                 "2560x|GlobalScale=0", "99999x1440|GlobalScale=0"])
def test_parse_key_rejects_a_non_resolution_head(bad):
    assert g424.parse_key(bad) is None


def test_non_numeric_resolution_grades_key_unknown_not_refused(tmp_path):
    out, code = g424.run(tmp_path, hud={"config_key": "fooxbar|GlobalScale=0"})
    assert (out["verdict"], code) == ("KEY_UNKNOWN", 4)


def test_refused_line_is_ascii(tmp_path, monkeypatch, capsys):
    def boom(_root, hud=None):
        raise OSError("caf" + chr(0xE9) + " " + chr(0x2014) + " locked")
    monkeypatch.setattr(g424, "run", boom)
    assert g424.main(["--root", str(tmp_path)]) == 2
    err = capsys.readouterr().err
    assert err.startswith("REFUSED: OSError") and err.isascii()


def test_happy_path_calibrated_with_still(real_dirs):
    _profile(real_dirs, CAL)
    _still(real_dirs, CAL)
    out, code = g424.run(real_dirs, hud=_hud(CAL))
    assert (out["verdict"], code, out["predicted_tier"]) == ("CALIBRATED", 0, "profile")
    assert out["profiles"] == [CAL] and out["base_stills"] == [CAL]
    assert out["profile_file_key_mismatch"] is False
    assert out["layout_matches_a_profile"] is True
