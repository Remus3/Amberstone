"""s144 true-audit (cycle 835): tools/calibrate_vision.py shows the boxes the live OCR crops.

The tool drew data/vision_regions.json as stored. The live path
(core.vision_tesseract) prefers the active HUD profile, strips ``_`` metadata
keys and rescales each box to the frame, so the overlay could show boxes the
OCR never reads. One bad box, or no frame, also ended the run in a traceback.

No test touches :8889 or :8888: the opener is a fake and every path is tmp_path.
"""
from __future__ import annotations

import base64
import http.client
import importlib.util
import io
import json
import subprocess
import time
import urllib.error

import pytest
from PIL import Image

from core import vision_profiles
from core import vision_tesseract as vt
from tests._module_view import bind_urlopen
from tests._repo_walk import REPO_ROOT

_TOOL = REPO_ROOT / "tools" / "calibrate_vision.py"
_RED = (255, 0, 0)


def _load():
    spec = importlib.util.spec_from_file_location("calibrate_vision_s144t835", _TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _frame(size=(1920, 1080), red=None, **extra):
    img = Image.new("RGB", size, (0, 0, 0))
    if red:
        img.paste(_RED, red)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return {"b64": base64.b64encode(buf.getvalue()).decode("ascii"), "ts": time.time(),
            "width": size[0], "height": size[1], "format": "png", **extra}


@pytest.fixture
def rig(tmp_path, monkeypatch):
    """The tool over a tmp root, a legacy region file and a fake opener."""
    mod = _load()
    (tmp_path / "data").mkdir()
    regions_file = tmp_path / "data" / "vision_regions.json"
    monkeypatch.setattr(mod, "ROOT", tmp_path)
    monkeypatch.setattr(mod, "_get_vision_token", lambda: "t" * 8)
    monkeypatch.setattr(vt, "_REGIONS_FILE", regions_file)
    monkeypatch.setattr(vision_profiles, "load_profile",
                        lambda config_key=None: {"source": "legacy_seed", "regions": {}})

    class Rig:
        frame = _frame()
        ocr = {"fields": {}}
        urls: list = []
        crops = tmp_path / "data" / "debug_crops"
        data = tmp_path / "data"

        @staticmethod
        def regions(table):
            regions_file.write_text(json.dumps(table), encoding="utf-8")

        @staticmethod
        def run():
            vt.reload_regions()
            return mod.main()

    Rig.urls = []

    def fake_open(url, *, timeout, context=None):
        target = url if isinstance(url, str) else url.full_url
        Rig.urls.append(target)
        answer = Rig.frame if target.endswith("/latest-frame") else Rig.ocr
        if isinstance(answer, Exception):
            raise answer
        raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        return io.BytesIO(raw)

    def no_live_call(*_args, **_kwargs):
        msg = "the tool went past core.loopback_http.open_local"
        raise urllib.error.URLError(msg)

    monkeypatch.setattr(mod, "open_local", fake_open)
    bind_urlopen(monkeypatch, mod, no_live_call)
    yield Rig
    vt.reload_regions()


def test_boxes_are_scaled_to_the_frame_as_the_live_crop_is(rig):
    rig.regions({"gold": [1000, 1000, 1100, 1040]})
    rig.frame = _frame((960, 540), red=(500, 500, 550, 520))
    assert rig.run() == 0
    crop = Image.open(rig.crops / "gold.png")
    assert crop.size == (50, 20)
    assert crop.getcolors() == [(1000, _RED)]


def test_the_active_profile_wins_over_the_legacy_file(rig, monkeypatch):
    rig.regions({"gold": [0, 0, 10, 10]})
    monkeypatch.setattr(vision_profiles, "load_profile", lambda config_key=None: {
        "source": "profile", "base": [2560, 1440], "regions": {"mana": [100, 100, 140, 120]}})
    rig.frame = _frame((2560, 1440))
    assert rig.run() == 0
    assert [p.name for p in rig.crops.iterdir()] == ["mana.png"]
    assert Image.open(rig.crops / "mana.png").size == (40, 20)


def test_metadata_keys_are_not_boxes(rig):
    rig.regions({"_base": [1920, 1080], "_minimap_sr": [1, 1, 9, 9], "gold": [0, 0, 10, 10]})
    assert rig.run() == 0
    assert [p.name for p in rig.crops.iterdir()] == ["gold.png"]


@pytest.mark.parametrize("bad", [
    [50, 10, 20, 30], [10, 30, 20, 30], [10, 10, 10, 30], [1, 2, 3], ["a", 1, 2, 3],
    [1900, 0, 1921, 10], [-1, 0, 9, 9], [None, 0, 9, 9],
], ids=["inverted", "no-height", "no-width", "short", "text", "off-frame", "negative", "null"])
def test_one_bad_box_is_named_and_the_rest_are_drawn(rig, capsys, bad):
    rig.regions({"broken": bad, "gold": [0, 0, 10, 10]})
    assert rig.run() == 1
    assert [p.name for p in rig.crops.iterdir()] == ["gold.png"]
    assert (rig.data / "debug_frame_annotated.jpg").is_file()
    assert "broken" in capsys.readouterr().out.split("skipped", 1)[1]


def test_a_region_name_cannot_write_outside_the_crop_dir(rig):
    rig.regions({"../escaped": [0, 0, 10, 10], "gold": [0, 0, 10, 10]})
    assert rig.run() == 1
    assert not (rig.data / "escaped.png").exists()
    assert [p.name for p in rig.crops.iterdir()] == ["gold.png"]


def test_a_crop_of_a_removed_region_does_not_linger(rig):
    rig.crops.mkdir()
    (rig.crops / "old_field.png").write_bytes(b"x")
    (rig.crops / "notes.txt").write_bytes(b"keep")
    rig.regions({"gold": [0, 0, 10, 10]})
    assert rig.run() == 0
    assert sorted(p.name for p in rig.crops.iterdir()) == ["gold.png", "notes.txt"]


def _http_error(code):
    return urllib.error.HTTPError("http://127.0.0.1:8889/latest-frame", code, "no", {}, io.BytesIO(b"{}"))


@pytest.mark.parametrize("frame", [
    _http_error(404), urllib.error.URLError("refused"), http.client.IncompleteRead(b"{"), b"not json", [], {"ts": 1}, {"b64": 5},
    {"b64": "!!!"}, {"b64": base64.b64encode(b"not an image").decode()},
], ids=["404", "down", "cut-short", "not-json", "list", "no-b64", "b64-int", "b64-junk", "not-image"])
def test_no_usable_frame_is_a_message_and_keeps_the_last_files(rig, capsys, frame):
    rig.regions({"gold": [0, 0, 10, 10]})
    kept = rig.data / "debug_frame.jpg"
    kept.write_bytes(b"last good")
    rig.frame = frame
    assert rig.run() == 1
    assert "no usable frame" in capsys.readouterr().out
    assert kept.read_bytes() == b"last good"


def test_an_unset_token_is_a_message_not_an_import_error(monkeypatch, capsys):
    def unset():
        msg = "vision token not configured"
        raise RuntimeError(msg)

    monkeypatch.setattr("core.vision_token.get_vision_token", unset)
    assert _load().main() == 1
    assert "vision token not configured" in capsys.readouterr().out


@pytest.mark.parametrize(("ts", "marked"), [
    (0, True), (None, True), ("x", True), (time.time() - 3600, True), (time.time() + 1e6, True),
    ("now", False),
], ids=["zero", "null", "text", "hour-old", "future", "fresh"])
def test_a_stale_frame_is_marked(rig, capsys, ts, marked):
    rig.regions({"gold": [0, 0, 10, 10]})
    rig.frame = _frame(ts=time.time() if ts == "now" else ts)
    assert rig.run() == 0
    assert ("STALE" in capsys.readouterr().out) is marked


def test_a_failed_ocr_read_is_not_a_clean_exit(rig, capsys):
    rig.regions({"gold": [0, 0, 10, 10]})
    rig.ocr = urllib.error.URLError("refused")
    assert rig.run() == 1
    assert "OCR failed" in capsys.readouterr().out
    assert (rig.crops / "gold.png").is_file()


def test_the_ocr_call_uses_the_shared_loopback_opener(rig):
    rig.regions({"gold": [0, 0, 10, 10]})
    assert rig.run() == 0
    assert rig.urls == ["http://127.0.0.1:8889/latest-frame", "https://127.0.0.1:8888/api/ocr"]


@pytest.mark.parametrize("rel", [
    "data/debug_frame.jpg", "data/debug_frame_annotated.jpg", "data/debug_crops/gold.png"])
def test_captured_frames_are_gitignored(rel):
    """The outputs are captures of a game screen (player names); the repo is public."""
    out = subprocess.run(["git", "check-ignore", "-q", "--no-index", rel],
                         cwd=REPO_ROOT, timeout=30, check=False,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert out.returncode == 0
