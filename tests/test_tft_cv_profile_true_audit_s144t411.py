"""Lane 8 true-audit s144 cycle 411: tft/cv/profile.py hardening (S144-T-1416..1425).

The TFT HUD region profile is read on RC's live path: ``TftOcrReader`` loads it
once per reader through ``load_client_profile`` (the client's own
GameUserSettings.ini, a file RC did not author) and every frame then calls
``Profile.fits`` / ``scale`` / ``box`` / ``group``; ``tft.cv.layout`` scores the
panel probes against every frame. A region document that loads must therefore
be one that every frame can use, and ``load_profile`` / ``load_client_profile``
must keep their "never raises" contract on any input.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

import pytest

from tft.cv import profile as P

ROOT = Path(__file__).resolve().parent.parent
PROFILE_FILE = ROOT / "config" / "tft_regions" / "2560x1440.json"
SIZE = (2560, 1440)


def _doc() -> dict:
    return json.loads(PROFILE_FILE.read_text(encoding="ascii"))


def _mut(fn) -> dict:
    d = copy.deepcopy(_doc())
    fn(d)
    return d


def _write(dirpath: Path, name: str, doc) -> Path:
    path = dirpath / name
    text = doc if isinstance(doc, str) else json.dumps(doc)
    path.write_bytes(text.encode("utf-8"))
    return path


# ---------------------------------------------------------------------------
# characterization: the tracked profile still loads and behaves as before


def test_tracked_profile_loads_exact_and_scaled():
    p = P.load_profile()
    assert p is not None and p.exact and p.key == "2560x1440@ui1"
    assert (p.base_w, p.base_h, p.ui_scale) == (2560, 1440, 1.0)
    s = P.load_profile((1920, 1080))
    assert s is not None and not s.exact and s.conf_factor == P.SCALED_CONF_FACTOR
    assert s.box("gold", (1280, 720)) == p.box("gold", (1280, 720))
    assert P.load_profile((2560, 1080)) is None


def test_tracked_profile_survives_the_stricter_validator():
    """Backfill: the one tracked region document passes every new check."""
    p = P.parse_profile(_doc(), source=PROFILE_FILE.name)
    assert len(p.group("shop", SIZE)) == 5 and set(p.panels) >= {"shop", "own_hp"}


# ---------------------------------------------------------------------------
# S144-T-1416: a non-finite number never loads


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
@pytest.mark.parametrize("where", [
    lambda d, v: d["fields"]["gold"].update(box=[v, 0, 10, 10]),
    lambda d, v: d.update(base=[v, 1440]),
    lambda d, v: d.update(ui_scale=v),
    lambda d, v: d["fields"]["shop"]["group"].update(step=[v, 0]),
    lambda d, v: d["panels"]["shop"]["probes"][0].update(tol=v),
    lambda d, v: d["panels"]["shop"]["probes"][0].update(max_std=v),
    lambda d, v: d["panels"]["shop"]["probes"][0].update(rgb=[v, 0, 0]),
])
def test_non_finite_number_is_a_value_error(where, bad):
    d = _doc()
    where(d, bad)
    with pytest.raises(ValueError):
        P.parse_profile(d)


def test_nan_box_never_reaches_the_per_frame_scale(tmp_path):
    # Before: the NaN box loaded, and every frame's prof.box("gold") raised
    # "cannot convert float NaN to integer" out of the OCR read.
    _write(tmp_path, "2560x1440.json",
           json.dumps(_mut(lambda d: d["fields"]["gold"].update(box=[math.nan, 0, 10, 10]))))
    assert P.load_profile(config_dir=tmp_path) is None


def test_json_nan_token_in_file_is_rejected(tmp_path):
    text = PROFILE_FILE.read_text(encoding="ascii").replace('"ui_scale": 1.0', '"ui_scale": NaN')
    assert "NaN" in text
    _write(tmp_path, "2560x1440.json", text)
    # Before: a NaN ui_scale loaded and matched EVERY requested ui_scale.
    assert P.load_profile(config_dir=tmp_path) is None
    assert P.load_profile((2560, 1440), ui_scale=1.25, config_dir=tmp_path) is None


@pytest.mark.parametrize("exponent", [400, 5000])
def test_huge_int_is_a_value_error_not_overflow(exponent):
    # 10 ** 5000 is past the int -> str digit limit, so even its repr raises;
    # the message must still say what was wrong.
    big = 10 ** exponent
    with pytest.raises(ValueError, match="out of range"):
        P.parse_profile(_mut(lambda d: d.update(base=[big, 1440])))


def test_huge_int_inside_a_rendered_list_keeps_the_callers_message():
    # On Python 3.12 reprlib raises on an int past the str digit limit even
    # inside a list (CI 3.12.16; 3.14 renders a placeholder), and that
    # ValueError replaced the "box must be" message the caller was raising.
    big = 10 ** 5000
    with pytest.raises(ValueError, match="box must be"):
        P._box([big, 1, 2, 3, 4])
    for v in (big, [big, 1], {"k": big}):
        assert len(P._short(v)) <= 80


# ---------------------------------------------------------------------------
# S144-T-1417: parse_profile raises only ValueError; load_profile never raises


@pytest.mark.parametrize("mutate", [
    lambda d: d["fields"]["odds"].update(group=[1, 2]),
    lambda d: d["fields"]["odds"].update(group="slots"),
    lambda d: d["panels"]["shop"].update(min_match=None),
    lambda d: d["panels"]["shop"].update(min_match=math.inf),
    lambda d: d["panels"]["shop"].update(min_match=[2]),
    lambda d: d["panels"]["shop"].update(probes=5),
    lambda d: d["panels"]["shop"].update(probes={"box": [0, 0, 1, 1]}),
    lambda d: d["panels"]["own_hp"].update(cover=None),
    lambda d: d["panels"]["own_hp"].update(cover_min="1"),
    lambda d: d["fields"]["shop"]["group"].update(first=[[0, 0, 1, 1]]),
    lambda d: d["fields"]["shop"]["group"].update(count=None),
])
def test_wrong_shape_is_a_value_error(mutate):
    with pytest.raises(ValueError):
        P.parse_profile(_mut(mutate))


@pytest.mark.parametrize("mutate", [
    lambda d: d["fields"]["odds"].update(group=[1, 2]),
    lambda d: d["panels"]["shop"].update(min_match=None),
    lambda d: d.update(base=[10 ** 400, 1440]),
])
def test_load_profile_skips_wrong_shape_file(tmp_path, mutate):
    _write(tmp_path, "2560x1440.json", _mut(mutate))
    assert P.load_profile(config_dir=tmp_path) is None


def test_deeply_nested_file_is_skipped_not_raised(tmp_path):
    _write(tmp_path, "2560x1440.json", "[" * 100000)
    assert P.load_profile(config_dir=tmp_path) is None


def test_deeply_nested_value_is_a_value_error():
    deep: list = []
    for _ in range(100000):  # deep enough that a plain repr() raises RecursionError
        deep = [deep]
    with pytest.raises(ValueError) as ei:
        P.parse_profile(_mut(lambda d: d["fields"]["gold"].update(box=deep)))
    assert "[[[" in str(ei.value) and len(str(ei.value)) < 300


# ---------------------------------------------------------------------------
# S144-T-1418: counts and sizes are integers, never silently truncated


@pytest.mark.parametrize("mutate", [
    lambda d: d["panels"]["shop"].update(min_match=1.7),
    lambda d: d["panels"]["shop"].update(min_match=True),
    lambda d: d["panels"]["own_hp"].update(cover_min=True),
    lambda d: d.update(base=[2560.5, 1440]),
    lambda d: d.update(base=[True, 1440]),
])
def test_fractional_or_bool_count_is_a_value_error(mutate):
    with pytest.raises(ValueError):
        P.parse_profile(_mut(mutate))


def test_integral_float_count_is_accepted():
    p = P.parse_profile(_mut(lambda d: (d["panels"]["shop"].update(min_match=3.0),
                                        d.update(base=[2560.0, 1440.0]))))
    assert p.panels["shop"].min_match == 3 and isinstance(p.panels["shop"].min_match, int)
    assert (p.base_w, p.base_h) == (2560, 1440) and isinstance(p.base_w, int)


# ---------------------------------------------------------------------------
# S144-T-1419: out-of-range scale / tolerance values


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(ui_scale=0),
    lambda d: d.update(ui_scale=-1),
    lambda d: d["panels"]["shop"]["probes"][0].update(tol=-5),
    lambda d: d["panels"]["shop"]["probes"][0].update(max_std=-1),
])
def test_out_of_range_value_is_a_value_error(mutate):
    with pytest.raises(ValueError):
        P.parse_profile(_mut(mutate))


# ---------------------------------------------------------------------------
# S144-T-1420: every box lies on the base canvas


@pytest.mark.parametrize("mutate", [
    lambda d: d["fields"]["gold"].update(box=[5000, 5000, 5100, 5100]),
    lambda d: d["fields"]["gold"].update(box=[-10, 0, 10, 10]),
    lambda d: d["fields"]["gold"].update(box=[2500, 0, 2600, 10]),
    lambda d: d["fields"]["shop"]["group"].update(step=[2000, 0]),
    lambda d: d["panels"]["shop"]["probes"][0].update(box=[0, 1430, 10, 1450]),
])
def test_box_off_the_base_canvas_is_a_value_error(mutate):
    # Before: an off-canvas box loaded and scale() clamped it to a 1-pixel
    # sliver at the frame edge, so OCR read an edge column as the field.
    with pytest.raises(ValueError):
        P.parse_profile(_mut(mutate))


def test_box_on_the_canvas_edge_is_accepted():
    p = P.parse_profile(_mut(lambda d: d["fields"]["gold"].update(box=[0, 0, 2560, 1440])))
    assert p.box("gold", SIZE) == (0, 0, 2560, 1440)


# ---------------------------------------------------------------------------
# S144-T-1421: names are strings; a field is a box OR a group


@pytest.mark.parametrize("mutate", [
    lambda d: d["fields"]["gold"].update(panel=5),
    lambda d: d.update(profile={"a": 1}),
    lambda d: d["fields"]["gold"].update(group={"first": {"x": [0, 0, 1, 1]}, "count": 1}),
])
def test_non_string_name_or_ambiguous_field_is_a_value_error(mutate):
    with pytest.raises(ValueError):
        P.parse_profile(_mut(mutate))


def test_mixed_type_panel_names_are_a_value_error_not_type_error():
    # Before: str(5) went into the panel set beside "nope", and the undeclared-
    # panel report raised; with a raw 5 the sort would raise TypeError.
    d = _mut(lambda d: (d["fields"]["gold"].update(panel=5),
                        d["fields"]["level"].update(panel="nope")))
    with pytest.raises(ValueError):
        P.parse_profile(d)


def test_empty_profile_key_falls_back_to_the_derived_key():
    assert P.parse_profile(_mut(lambda d: d.update(profile=""))).key == "2560x1440@ui1"
    assert P.parse_profile(_mut(lambda d: d.pop("profile"))).key == "2560x1440@ui1"


# ---------------------------------------------------------------------------
# S144-T-1422: load_profile / load_client_profile never raise on junk input


@pytest.mark.parametrize("res", [
    ("a", "b"), (1, 2, 3), (math.nan, 1440), (10 ** 400, 1), (True, True),
    (2560.9, 1440.2), (0, 1440), (-2560, -1440), (getattr(P, "MAX_DIM", 16384) + 1, 1440), "2560x1440", 5,
])
def test_load_profile_junk_resolution_is_none(res):
    assert P.load_profile(res) is None


@pytest.mark.parametrize("ui", ["x", None, math.nan, -1.0, 0, True])
def test_load_profile_junk_ui_scale_is_none(ui):
    assert P.load_profile((2560, 1440), ui_scale=ui) is None


@pytest.mark.parametrize("res", [
    (2 * getattr(P, "MAX_DIM", 16384), 2 * getattr(P, "MAX_DIM", 16384) * 9 // 16),
    (1920, 1080, 5),
    [1920],
])
def test_load_profile_bad_16_9_resolution_is_none(res):
    # These pass the aspect check against the 2560x1440 profile, so only the
    # bound / shape check stands between them and a scaled profile.
    assert P.load_profile(res) is None


def test_load_profile_integral_float_resolution_is_accepted():
    p = P.load_profile((2560.0, 1440.0))
    assert p is not None and p.exact


@pytest.mark.parametrize("text", [
    "ResolutionSizeX=%s\nResolutionSizeY=1\n" % ("9" * 400),
    "ResolutionSizeX=99999999\nResolutionSizeY=1080\n",
    "ResolutionSizeX=%s\nResolutionSizeY=1080\n" % ("9" * 5000),
])
def test_absurd_ini_resolution_is_none(text):
    assert P.resolution_from_ini(text) is None


def test_absurd_ini_never_raises_out_of_load_client_profile(tmp_path):
    ini = _write(tmp_path, "g.ini", "ResolutionSizeX=%s\nResolutionSizeY=1\n" % ("9" * 400))
    # Before: OverflowError ("integer division result too large for a float").
    p = P.load_client_profile(ini)
    assert p is not None and p.exact  # falls back to the 2560x1440 default


@pytest.mark.parametrize("text", [None, b"ResolutionSizeX=1920\nResolutionSizeY=1080\n", 5])
def test_non_str_ini_text_is_none(text):
    assert P.resolution_from_ini(text) is None


def test_ini_pairs_x_and_y_from_one_section():
    text = ("[A]\nResolutionSizeX=1920\nResolutionSizeY=1080\n"
            "[B]\nResolutionSizeX=2560\n")
    # Before: (2560, 1080) - X from one section, Y from another.
    assert P.resolution_from_ini(text) == (1920, 1080)
    assert P.resolution_from_ini("[A]\nResolutionSizeX=2560\n[B]\nResolutionSizeY=1440\n") is None


def test_ini_crlf_and_non_ascii_digits():
    assert P.resolution_from_ini("ResolutionSizeX=1920\r\nResolutionSizeY=1080\r\n") == (1920, 1080)
    digits = "".join(chr(0x0660 + d) for d in (1, 9, 2, 0))  # Arabic-Indic 1920
    arabic = f"ResolutionSizeX={digits}\nResolutionSizeY=1080\n"
    assert P.resolution_from_ini(arabic) is None


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-be", "utf-8-sig"])
def test_bom_encoded_ini_is_read(tmp_path, encoding):
    raw = "ResolutionSizeX=1920\nResolutionSizeY=1080\n".encode(encoding)
    if encoding == "utf-16-be":
        raw = b"\xfe\xff" + raw
    ini = tmp_path / "g.ini"
    ini.write_bytes(raw)
    p = P.load_client_profile(ini)
    # Before: a UTF-16 ini decoded as UTF-8 read no keys, and the 2560x1440
    # default was returned as an EXACT profile for a 1920x1080 client.
    assert p is not None and not p.exact


def test_directory_ini_path_falls_back(tmp_path):
    p = P.load_client_profile(tmp_path)
    assert p is not None and p.exact


# ---------------------------------------------------------------------------
# S144-T-1423: only <W>x<H>.json files whose base matches their name load


def test_file_whose_base_disagrees_with_its_name_is_skipped(tmp_path):
    _write(tmp_path, "1920x1080.json", _doc())  # base is 2560x1440
    assert P.load_profile((1920, 1080), config_dir=tmp_path) is None
    assert P.load_profile((2560, 1440), config_dir=tmp_path) is None


def test_non_profile_json_names_are_not_candidates(tmp_path, caplog):
    _write(tmp_path, "index.json", _doc())
    _write(tmp_path, "2560x1440.bak.json", _doc())
    with caplog.at_level("WARNING", logger="rc.tft.cv.profile"):
        assert P.load_profile((1920, 1080), config_dir=tmp_path) is None
    # Never even opened: a non-profile file is not read, parsed or logged.
    assert "index.json" not in caplog.text and "bak" not in caplog.text


def test_well_named_other_profile_still_scales(tmp_path):
    _write(tmp_path, "2560x1440.json", _doc())
    p = P.load_profile((3840, 2160), config_dir=tmp_path)
    assert p is not None and not p.exact and p.source == "2560x1440.json"


# ---------------------------------------------------------------------------
# S144-T-1424: scale() never fabricates a crop for a non-positive frame


@pytest.mark.parametrize("size", [(0, 0), (-5, 720), (1280, 0), (True, 720), (1280.0, 720)])
def test_scale_rejects_bad_frame_size(size):
    p = P.load_profile()
    with pytest.raises(ValueError):
        p.scale((10, 10, 20, 20), *size)


# ---------------------------------------------------------------------------
# S144-T-1425: a junk value never bloats the log line


def test_error_message_caps_the_value_repr():
    big = list(range(100000))
    with pytest.raises(ValueError) as ei:
        P.parse_profile(_mut(lambda d: d["fields"]["gold"].update(box=big)))
    assert len(str(ei.value)) < 300
