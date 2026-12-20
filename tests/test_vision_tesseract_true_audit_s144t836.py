"""s144 true-audit of core/vision_tesseract.py: the OCR region table.

Each test drives the real loader against files in tmp_path; only Tesseract
itself (``_parse_field``) and the live HUD signature are replaced.
"""
from __future__ import annotations

import base64
import io
import json
import threading
import time

import pytest
from PIL import Image

from core import vision_profiles as vp
from core import vision_tesseract as vt
from tests._timing_budget import fleet_test_guard

GOOD = [0, 0, 10, 10]
CFG_A = "1920x1080|MinimapScale=1"
CFG_B = "1920x1080|MinimapScale=3"


def _frame(w=1920, h=1080) -> str:
    buf = io.BytesIO()
    Image.new("RGB", (w, h)).save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


@pytest.fixture
def hud(tmp_path, monkeypatch):
    """Point both region stores at tmp_path; ``hud["key"]`` is the live HUD."""
    state = {"key": CFG_A}
    monkeypatch.setattr(vt, "_REGIONS_FILE", tmp_path / "vision_regions.json")
    monkeypatch.setattr(vp, "_LEGACY_REGIONS", tmp_path / "vision_regions.json")
    monkeypatch.setattr(vp, "PROFILES_DIR", tmp_path / "profiles")
    monkeypatch.setattr(vp, "active_config_key", lambda: state["key"])
    monkeypatch.setattr(vp, "_live_resolution_key", lambda: None)
    monkeypatch.setattr(vt, "_ensure_tesseract", lambda: None)
    monkeypatch.setattr(vt, "_parse_field", lambda _name, crop: crop.size)
    monkeypatch.setattr(vt, "_slow_cache", {})
    monkeypatch.setattr(vt, "_DROP_FIELDS", set())
    vt.reload_regions()
    yield state
    vt.reload_regions()


def _legacy(doc, encoding="utf-8") -> None:
    vt._REGIONS_FILE.write_text(json.dumps(doc), encoding=encoding)


# -- a changed calibration is used without a restart (S144-T-3295) ------------

def test_a_saved_profile_is_used_by_the_next_read(hud):
    _legacy({"gold": GOOD})
    assert vt._regions() == {"gold": GOOD}
    assert vp.save_profile(CFG_A, {"gold": [0, 0, 70, 70]}, [2560, 1440])["ok"]
    assert vt._regions() == {"gold": [0, 0, 70, 70]}
    assert vt._BASE_CACHE == (2560, 1440)


def test_a_hud_change_switches_to_that_huds_profile(hud):
    vp.save_profile(CFG_A, {"gold": [0, 0, 20, 20]}, [1920, 1080])
    vp.save_profile(CFG_B, {"gold": [0, 0, 30, 30]}, [1920, 1080])
    assert vt._regions() == {"gold": [0, 0, 20, 20]}
    hud["key"] = CFG_B
    assert vt._regions() == {"gold": [0, 0, 30, 30]}


def test_a_new_resolution_seed_is_used_by_the_next_read(hud):
    _legacy({"gold": GOOD})
    assert vt._regions() == {"gold": GOOD}
    vp.save_profile("1920x1080", {"gold": [0, 0, 20, 20]}, [1920, 1080])
    assert vt._regions() == {"gold": [0, 0, 20, 20]}


def test_an_edited_legacy_file_is_used_by_the_next_read(hud):
    _legacy({"gold": GOOD})
    assert vt._regions() == {"gold": GOOD}
    _legacy({"gold": [0, 0, 123, 45]})
    assert vt._regions() == {"gold": [0, 0, 123, 45]}


def test_leaving_a_native_profile_restores_the_legacy_base(hud):
    _legacy({"gold": GOOD})
    vp.save_profile(CFG_A, {"gold": [0, 0, 70, 70]}, [2560, 1440])
    vt._regions()
    assert vt._BASE_CACHE == (2560, 1440)
    hud["key"] = CFG_B
    assert vt._regions() == {"gold": GOOD}
    assert vt._BASE_CACHE == (1920, 1080)


def test_unreadable_settings_keep_the_table_in_use(hud):
    vp.save_profile(CFG_A, {"gold": [0, 0, 70, 70]}, [2560, 1440])
    _legacy({"gold": GOOD})
    vt._regions()
    hud["key"] = "unknown"  # game.cfg caught mid-write
    assert vt._regions() == {"gold": [0, 0, 70, 70]}


def test_an_unchanged_calibration_is_loaded_once(hud, monkeypatch):
    vp.save_profile(CFG_A, {"gold": GOOD}, [1920, 1080])
    calls = []
    real = vp.load_profile
    monkeypatch.setattr(vp, "load_profile", lambda: calls.append(1) or real())
    for _ in range(3):
        vt._regions()
    assert len(calls) == 1


def test_a_table_installed_by_hand_is_never_replaced(hud, monkeypatch):
    _legacy({"gold": GOOD})
    vt._regions()
    monkeypatch.setattr(vt, "_REGIONS_CACHE", {"level": GOOD})
    _legacy({"gold": [0, 0, 999, 999]})
    assert vt._regions() == {"level": GOOD}


def test_boxes_and_base_come_from_the_same_table(hud, monkeypatch):
    """A second thread switching the table mid-read must not mix the two."""
    _legacy({"gold": [0, 0, 100, 100]})
    real = vt._decode_img

    def switch_then_decode(b64):
        vp.save_profile(CFG_A, {"gold": [0, 0, 50, 50]}, [960, 540])
        t = threading.Thread(target=vt._regions)
        t.start()
        t.join(fleet_test_guard.budget(10))
        assert not t.is_alive()
        return real(b64)

    monkeypatch.setattr(vt, "_decode_img", switch_then_decode)
    assert vt.read_fast_fields(_frame(), ["gold"]) == {"gold": (100, 100)}


def test_crop_preview_takes_boxes_and_base_from_the_same_table(hud, monkeypatch):
    _legacy({"gold": [0, 0, 100, 100]})
    real = vt._decode_img

    def switch_then_decode(b64):
        vp.save_profile(CFG_A, {"gold": [0, 0, 50, 50]}, [960, 540])
        vt._regions()
        return real(b64)

    monkeypatch.setattr(vt, "_decode_img", switch_then_decode)
    png = base64.b64decode(vt.crop_png_b64(_frame(), "gold"))
    assert Image.open(io.BytesIO(png)).size == (100, 100)


# -- one bad box costs that field, not the whole read (S144-T-3296) -----------

BAD_BOXES = [
    [0, 0, 10], [50, 50, 10, 10], [0, 0, 0, 10], [0, 0, 10, 0],
    ["a", 0, 10, 10], [0, 0, True, 10], [0, 0, float("nan"), 10], [float("nan"), 0, 10, 10],
   
    [0, 0, float("inf"), 10], [0, 0, 10**9, 10], [0, 0, 10**400, 10], None, "box",
]


@pytest.mark.parametrize("bad", BAD_BOXES, ids=range(len(BAD_BOXES)))
def test_a_bad_legacy_box_drops_only_that_field(hud, bad):
    _legacy({"hp": bad, "gold": GOOD})
    assert vt.read_fast_fields(_frame()) == {"gold": (10, 10)}


@pytest.mark.parametrize("bad", BAD_BOXES, ids=range(len(BAD_BOXES)))
def test_a_bad_profile_box_drops_only_that_field(hud, bad):
    vp.save_profile(CFG_A, {"hp": bad, "gold": GOOD}, [1920, 1080])
    assert vt.read_fast_fields(_frame()) == {"gold": (10, 10)}


def test_a_profile_with_no_usable_box_falls_back_to_the_legacy_file(hud):
    _legacy({"gold": GOOD})
    vp.save_profile(CFG_A, {"gold": [0, 0, 7]}, [1920, 1080])
    assert vt._regions() == {"gold": GOOD}


@pytest.mark.parametrize("base", [[0, 0], [1920, 0], [-1, 1080], ["x", 1], [1920]],
                         ids=repr)
def test_a_bad_legacy_base_keeps_the_boxes_at_1080p(hud, base):
    _legacy({"_base": base, "gold": GOOD})
    assert vt.read_fast_fields(_frame()) == {"gold": (10, 10)}
    assert vt._BASE_CACHE == (1920, 1080)


def test_a_bad_profile_base_falls_back_to_the_legacy_file(hud, caplog):
    _legacy({"gold": GOOD})
    vp.save_profile(CFG_A, {"gold": [0, 0, 70, 70]}, [0, 0])
    assert vt.read_fast_fields(_frame()) == {"gold": (10, 10)}
    assert "vision profile ignored: base out of range" in caplog.text


def test_a_regions_file_saved_with_a_bom_is_read(hud):
    _legacy({"gold": [0, 0, 33, 33]}, encoding="utf-8-sig")
    assert vt._regions() == {"gold": [0, 0, 33, 33]}


def test_a_bad_box_stays_in_the_table_for_the_calibration_tool(hud, caplog):
    _legacy({"hp": [0, 0, 10], "gold": GOOD})
    assert vt._regions() == {"hp": [0, 0, 10], "gold": GOOD}
    assert "['hp']" in caplog.text
    assert vt.crop_png_b64(_frame(), "hp") is None


def test_an_edit_that_does_not_parse_keeps_the_last_good_table(hud, monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    _legacy({"_base": [2560, 1440], "gold": GOOD})
    vt._regions()
    vt._REGIONS_FILE.write_text('{"gold": [0, 0,', encoding="utf-8")
    for _ in range(2):
        assert vt._regions() == {"gold": GOOD}
        assert vt._BASE_CACHE == (2560, 1440)
    _legacy({"gold": [0, 0, 44, 44]})
    clock[0] += 3600.0
    assert vt._regions() == {"gold": [0, 0, 44, 44]}


def test_another_huds_table_is_not_kept_when_nothing_is_readable(hud):
    vp.save_profile(CFG_A, {"gold": GOOD}, [2560, 1440])
    vt._regions()
    vt._REGIONS_FILE.write_text("{", encoding="utf-8")
    hud["key"] = CFG_B
    assert vt._regions() == vt._DEFAULT_REGIONS
    assert vt._BASE_CACHE == (1920, 1080)


# -- the slow-field cache ------------------------------------------------------

def _tick(monkeypatch, n: int) -> None:
    monkeypatch.setattr(vt, "_slow_tick_counter", iter([n]))


def test_a_cached_slow_field_is_served_only_when_asked_for(hud, monkeypatch):
    _legacy({"gold": GOOD, "timer": GOOD})
    vt._slow_cache["timer"] = ("1:00", time.monotonic())
    _tick(monkeypatch, 1)
    assert vt.read_fast_fields(_frame(), ["gold"]) == {"gold": (10, 10)}
    _tick(monkeypatch, 1)
    assert vt.read_fast_fields(_frame(), ["timer"]) == {"timer": "1:00"}


def test_a_dropped_slow_field_is_not_served_from_the_cache(hud, monkeypatch):
    _legacy({"gold": GOOD, "timer": GOOD})
    vt._slow_cache["timer"] = ("1:00", time.monotonic())
    monkeypatch.setattr(vt, "_DROP_FIELDS", {"timer"})
    _tick(monkeypatch, 1)
    assert vt.read_fast_fields(_frame()) == {"gold": (10, 10)}


@pytest.mark.parametrize("parallel", [True, False])
def test_a_slow_field_that_no_longer_reads_is_not_served_stale(
        hud, monkeypatch, parallel):
    _legacy({"cs": GOOD, "timer": GOOD})
    now = time.monotonic()
    vt._slow_cache.update(cs=(200, now), timer=("31:00", now))
    monkeypatch.setattr(vt, "_parse_field",
                        lambda name, _crop: 5 if name == "cs" else None)
    _tick(monkeypatch, 0)
    assert vt.read_fast_fields(_frame(), parallel=parallel) == {"cs": 5}
    _tick(monkeypatch, 1)
    assert vt.read_fast_fields(_frame(), parallel=parallel) == {"cs": 5}


@pytest.mark.parametrize("tick", [0, 1], ids=["read", "skip"])
@pytest.mark.parametrize("table", [{"gold": GOOD}, {"gold": GOOD, "timer": [9, 9, 1, 1]}],
                         ids=["no-box", "bad-box"])
def test_a_slow_field_without_a_usable_box_is_not_served_stale(
        hud, monkeypatch, table, tick):
    _legacy(table)
    vt._slow_cache["timer"] = ("1:00", time.monotonic())
    _tick(monkeypatch, tick)
    assert vt.read_fast_fields(_frame(), ["gold", "timer"]) == {"gold": (10, 10)}
    assert vt._slow_cache == {}


def test_a_profile_that_does_not_parse_counts_as_absent(hud):
    _legacy({"gold": GOOD})
    vp.save_profile(CFG_A, {"gold": [0, 0, 70, 70]}, [2560, 1440])
    vt._regions()
    vp.profile_path(CFG_A).write_text("{", encoding="utf-8")
    assert vt._regions() == {"gold": GOOD}
    assert vt._BASE_CACHE == (1920, 1080)


def test_a_read_tick_for_other_fields_keeps_the_cached_value(hud, monkeypatch):
    _legacy({"gold": GOOD, "timer": GOOD})
    vt._slow_cache["timer"] = ("1:00", time.monotonic())
    _tick(monkeypatch, 0)
    vt.read_fast_fields(_frame(), ["gold"])
    assert vt._slow_cache["timer"][0] == "1:00"
