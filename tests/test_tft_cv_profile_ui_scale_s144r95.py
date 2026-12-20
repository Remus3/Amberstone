"""S144-R-95: the live TFT OCR reader honours the client's UI scale.

The profile key is resolution plus UI scale (docs/TFT_PROGRAM.md section 3.2
stage 2). The client writes the scale as a field inside the ``GraphicsSettings``
struct of its settings file; ``load_client_profile`` never read it, so a client
at any other scale was cropped with the 1.0 regions as an exact profile.

Every ini here is synthetic text; the operator's own file is never read.
"""
from __future__ import annotations

import json
import os

import pytest

from tests._repo_walk import REPO_ROOT
from tft import tft_ocr_reader as reader_mod
from tft.cv import profile as P

_SECTION = "[/Script/TFTSettings.TFTUserSettings]"
_TRACKED = P.CONFIG_DIR / "2560x1440.json"


def _struct(field: str) -> str:
    return f"GraphicsSettings=(bDynamicShadowsEnabled=True,RenderResolutionScale=100{field})"


def _ini(field: str = ",UIScale=1.000000", *, section: str = _SECTION) -> str:
    return (f"{section}\n{_struct(field)}\n"
            "ResolutionSizeX=2560\nResolutionSizeY=1440\nFullscreenMode=2\n")


def _write(path, text: str):
    path.write_bytes(text.encode("utf-8"))
    return path


@pytest.fixture
def ini(tmp_path):
    return tmp_path / "GameUserSettings.ini"


# -- the scale reaches the profile lookup ------------------------------------

def test_unauthored_scale_has_no_profile(ini):
    # Before: the 2560x1440@ui1 profile, exact, at full confidence.
    assert P.load_client_profile(_write(ini, _ini(",UIScale=0.800000"))) is None


@pytest.mark.parametrize("field", [",UIScale=1.000000", ""])
def test_scale_one_or_no_field_keeps_the_authored_profile(ini, field):
    p = P.load_client_profile(_write(ini, _ini(field)))
    assert p is not None and p.exact
    assert p.key == "2560x1440@ui1"


def test_profile_authored_at_the_scale_is_chosen(ini, tmp_path):
    doc = json.loads(_TRACKED.read_text(encoding="utf-8"))
    doc["ui_scale"] = 0.8
    doc.pop("profile", None)
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    _write(cfg / "2560x1440.json", json.dumps(doc))
    got = P.load_client_profile(_write(ini, _ini(",UIScale=0.800000")), config_dir=cfg)
    assert got is not None and got.exact and got.key == "2560x1440@ui0.8"
    assert P.load_client_profile(_write(ini, _ini()), config_dir=cfg) is None


# -- ui_scale_from_ini -------------------------------------------------------

@pytest.mark.parametrize(("field", "want"), [
    (",UIScale=0.800000", 0.8),
    (",UIScale=1.25,AutomaticGraphicsMode=2", 1.25),
    (", UIScale = 2 ", 2.0),
    (",UIScale=4.000000", 4.0),
])
def test_scale_is_read_from_the_struct(field, want):
    assert P.ui_scale_from_ini(_ini(field)) == pytest.approx(want)


def test_scale_is_read_as_the_first_struct_field_and_over_crlf():
    text = f"{_SECTION}\r\nGraphicsSettings=(UIScale=0.900000,bX=True)\r\n"
    assert P.ui_scale_from_ini(text) == pytest.approx(0.9)


_ARABIC_ONE = chr(0x0661)


@pytest.mark.parametrize("value", [
    "nan", "inf", "-1", "0", "0.000000", "1e400", "4.5", "", "1.", "0.8x",
    "9" * 5000, _ARABIC_ONE,
])
def test_junk_scale_is_treated_as_absent(ini, value):
    text = _ini(f",UIScale={value}")
    assert P.ui_scale_from_ini(text) is None
    p = P.load_client_profile(_write(ini, text))
    assert p is not None and p.key == "2560x1440@ui1"


@pytest.mark.parametrize("text", [
    _ini(",UIScale=0.800000", section="[/Script/Engine.GameUserSettings]"),
    f"{_struct(',UIScale=0.800000')}\n{_SECTION}\n",
    f"{_SECTION}\nUIScale=0.800000\n",
    f"{_SECTION}\nOtherSettings=(UIScale=0.800000)\n",
    f"{_SECTION}\nMyGraphicsSettings=(UIScale=0.800000)\n",
    _ini(",MenuUIScale=0.800000"),
    _ini(",UIScaleMax=0.800000"),
])
def test_scale_outside_its_own_field_is_not_read(text):
    assert P.ui_scale_from_ini(text) is None


def test_a_repeated_struct_takes_the_last_line():
    text = f"{_SECTION}\n{_struct(',UIScale=0.8')}\n{_struct(',UIScale=1.2')}\n"
    assert P.ui_scale_from_ini(text) == pytest.approx(1.2)


@pytest.mark.parametrize("text", [None, b"UIScale=0.8", 5])
def test_non_str_text_is_none(text):
    assert P.ui_scale_from_ini(text) is None


# -- the reader follows a settings change ------------------------------------

class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def monotonic(self) -> float:
        return self.now


class _Engine:
    def available(self) -> bool:
        return True


@pytest.fixture
def live(monkeypatch, ini):
    """(reader, clock, ini, loads): a reader on a synthetic settings file."""
    clock = _Clock()
    loads: list = []
    real = P.load_client_profile

    def counted(*args, **kwargs):
        loads.append(args)
        return real(*args, **kwargs)

    monkeypatch.setattr(reader_mod, "time", clock)
    monkeypatch.setattr(P, "client_ini_path", lambda: ini)
    monkeypatch.setattr(P, "load_client_profile", counted)
    return reader_mod.TftOcrReader(engine=_Engine()), clock, ini, loads


def test_reader_drops_the_profile_after_the_scale_changes(live):
    reader, clock, ini, loads = live
    _write(ini, _ini())
    assert reader._get_profile().key == "2560x1440@ui1"
    _write(ini, _ini(",UIScale=0.800000,bChanged=True"))
    clock.now += reader_mod._PROFILE_RECHECK_S - 0.1
    assert reader._get_profile() is not None      # inside the interval: no look
    clock.now += 0.2
    assert reader._get_profile() is None
    _write(ini, _ini())
    clock.now += reader_mod._PROFILE_RECHECK_S
    assert reader._get_profile().key == "2560x1440@ui1"
    assert len(loads) == 3


def test_same_size_rewrite_is_seen_by_its_mtime(live):
    reader, clock, ini, _loads = live
    _write(ini, _ini())
    assert reader._get_profile() is not None
    before = ini.stat()
    _write(ini, _ini(",UIScale=0.800000"))
    os.utime(ini, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
    assert ini.stat().st_size == before.st_size
    clock.now += reader_mod._PROFILE_RECHECK_S
    assert reader._get_profile() is None


def test_unchanged_settings_are_not_read_again(live):
    reader, clock, ini, loads = live
    _write(ini, _ini())
    for _ in range(5):
        assert reader._get_profile() is not None
        clock.now += reader_mod._PROFILE_RECHECK_S
    assert len(loads) == 1


def test_a_vanished_file_keeps_the_last_answer(live):
    # The client rewrites the file; a look that lands in the gap must not put
    # a 0.8 client back on the 1.0 regions.
    reader, clock, ini, _loads = live
    _write(ini, _ini(",UIScale=0.800000"))
    assert reader._get_profile() is None
    ini.unlink()
    clock.now += reader_mod._PROFILE_RECHECK_S
    assert reader._get_profile() is None


def test_a_file_that_appears_later_is_read(live):
    reader, clock, ini, _loads = live
    assert reader._get_profile().key == "2560x1440@ui1"   # no file: the default
    _write(ini, _ini(",UIScale=0.800000"))
    clock.now += reader_mod._PROFILE_RECHECK_S
    assert reader._get_profile() is None


def test_an_injected_profile_is_never_replaced(live):
    _reader, clock, ini, loads = live
    _write(ini, _ini(",UIScale=0.800000"))
    mine = object()
    reader = reader_mod.TftOcrReader(engine=_Engine(), profile=mine)
    assert reader._get_profile() is mine
    clock.now += 10 * reader_mod._PROFILE_RECHECK_S
    assert reader._get_profile() is mine
    assert loads == []


def test_a_failing_load_reads_absent_and_never_raises(live, monkeypatch):
    reader, _clock, ini, _loads = live
    _write(ini, _ini())

    def boom():
        raise RuntimeError("synthetic")

    monkeypatch.setattr(P, "load_client_profile", boom)
    assert reader._get_profile() is None


# -- the spec names the measured shape ---------------------------------------

def test_spec_stage_two_names_the_struct_field():
    text = (REPO_ROOT / "docs" / "TFT_PROGRAM.md").read_text(encoding="utf-8")
    stage = text.split("\n2. **Profile.**", 1)[1].split("\n3. **Layout classifier.**", 1)[0]
    assert "FullscreenMode=1" not in stage
    assert "GraphicsSettings" in stage and "UIScale" in stage
