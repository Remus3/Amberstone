"""Lane 8 (true-audit) s144 - tft/tft_ocr_reader.py, second pass.

The s134 pass (tests/test_tft_ocr_reader_true_audit_s134.py) fixed the
regions; this pass pins four findings in the reader around them:

- S144-T-2308: read()'s 2 s cache ran on the wall clock, so an NTP or manual
  clock step BACKWARD froze the live OCR thread on its last answer for as long
  as the step (an hour back = an hour of no stage / level / gold / hp reads).
- S144-T-2309: the constructor still built the legacy pytesseract handle
  nothing reads, so a box without pytesseract logged "OCR disabled" at
  WARNING on every TFT game while the reader was in fact ready, and every
  construction re-pointed the process-wide pytesseract binary.
- S144-T-2310: a failure was either silent (a relay frame that would not
  decode: debug only; read_stage_round_only: no log at all) or a WARNING
  every 2 s tick for as long as it lasted. Now: one WARNING per failure
  streak, naming the exception type only, repeats at debug, and a success
  ends the streak.
- S144-T-2311: _ocr_gold handed Tesseract's digit run straight to int(), so
  a run past Python's 4300-digit limit raised ValueError out of the helper.

No live capture, no network, no real Tesseract.
"""
from __future__ import annotations

import base64
import io
import logging
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from PIL import Image  # noqa: E402

from tft import tft_ocr_reader as m  # noqa: E402

_LOGGER = "rc.tft.ocr"


class _Engine:
    """An always-available tft.cv engine seam that reads nothing."""

    def available(self) -> bool:
        return True

    def read(self, img, *, field, allowlist="", psm=7):  # noqa: ANN001
        return ""


class _FakeTess:
    def __init__(self, text: str) -> None:
        self.text = text

    def image_to_string(self, image, config="", **kwargs):  # noqa: ANN001
        return self.text


def _reader() -> m.TftOcrReader:
    # profile=object(): never consulted by these tests (read_frame_fields is
    # stubbed or the frame is absent), and it keeps the client ini unread.
    return m.TftOcrReader(engine=_Engine(), profile=object())


def _warnings(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records
            if r.name == _LOGGER and r.levelno >= logging.WARNING]


def _png_b64() -> str:
    buf = io.BytesIO()
    Image.new("RGB", (16, 9)).save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


# -- S144-T-2308: the read cache runs on a monotonic clock -------------------

def test_wall_clock_step_back_does_not_freeze_the_read_cache(monkeypatch) -> None:
    clock = {"wall": 2_000_000_000.0, "mono": 500.0}
    monkeypatch.setattr(m, "time", SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    grabs: list[int] = []
    monkeypatch.setattr(m, "_capture_full_frame", lambda: grabs.append(1))
    reader = _reader()
    reader.read()
    clock["wall"] -= 3600.0          # NTP steps the wall clock back an hour
    clock["mono"] += 3.0             # ... while 3 real seconds pass
    reader.read()
    assert len(grabs) == 2           # past _OCR_INTERVAL: a fresh read


def test_wall_clock_step_forward_does_not_defeat_the_read_cache(monkeypatch) -> None:
    clock = {"wall": 2_000_000_000.0, "mono": 500.0}
    monkeypatch.setattr(m, "time", SimpleNamespace(
        time=lambda: clock["wall"], monotonic=lambda: clock["mono"]))
    grabs: list[int] = []
    monkeypatch.setattr(m, "_capture_full_frame", lambda: grabs.append(1))
    reader = _reader()
    reader.read()
    clock["wall"] += 3600.0
    clock["mono"] += 0.5             # inside _OCR_INTERVAL: served from cache
    assert reader.read() == {}
    assert len(grabs) == 1


def test_first_read_is_never_served_from_cache(monkeypatch) -> None:
    # a monotonic clock may start near 0; the first read must still grab
    monkeypatch.setattr(m, "time", SimpleNamespace(
        time=lambda: 0.0, monotonic=lambda: 0.0))
    grabs: list[int] = []
    monkeypatch.setattr(m, "_capture_full_frame", lambda: grabs.append(1))
    _reader().read()
    assert grabs == [1]


# -- S144-T-2309: no legacy pytesseract handle in the constructor -----------

def test_constructor_does_not_build_the_legacy_pytesseract_handle(monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(m, "_init_tesseract", lambda: calls.append(1))
    # ._available, not .available: tests/conftest.py pins the property False
    assert _reader()._available
    assert calls == []


def test_missing_pytesseract_does_not_warn_ocr_disabled_on_a_ready_reader(
        monkeypatch, caplog) -> None:
    monkeypatch.setitem(sys.modules, "pytesseract", None)   # import -> ImportError
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        reader = _reader()
    assert reader._available
    assert not any("disabled" in r.getMessage() for r in _warnings(caplog))


# -- S144-T-2310: one WARNING per failure streak ----------------------------

@pytest.mark.parametrize(("b64", "kind"), [
    ("!!not-base64!!", "binascii.Error"),
    (base64.b64encode(b"not an image").decode("ascii"), "PIL.UnidentifiedImageError"),
])
def test_undecodable_relay_frame_warns_once_per_streak(
        monkeypatch, caplog, b64, kind) -> None:
    from modes import shared_vision
    monkeypatch.setattr(m, "_FRAME_STREAK", m._Streak())
    body = {"b64": b64}
    monkeypatch.setattr(shared_vision, "_capture_screen", lambda: body["b64"])
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        for _ in range(3):
            assert m._capture_full_frame() is None
        assert len(_warnings(caplog)) == 1
        assert kind in _warnings(caplog)[0].getMessage()
        body["b64"] = _png_b64()
        img = m._capture_full_frame()
        assert img is not None
        assert img.mode == "RGB"
        assert img.size == (16, 9)
        body["b64"] = b64
        assert m._capture_full_frame() is None
    assert len(_warnings(caplog)) == 2


def test_no_frame_is_not_a_failure(monkeypatch, caplog) -> None:
    from modes import shared_vision
    monkeypatch.setattr(m, "_FRAME_STREAK", m._Streak())
    monkeypatch.setattr(shared_vision, "_capture_screen", lambda: None)
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert m._capture_full_frame() is None
    assert _warnings(caplog) == []


def test_read_failure_warns_once_per_streak_with_the_type_only(
        monkeypatch, caplog) -> None:
    monkeypatch.setattr(m, "_capture_full_frame", lambda: Image.new("RGB", (16, 9)))
    reader = _reader()
    outcome = {"raise": True}

    def fields(img, fields=m._LIVE_FIELDS):  # noqa: ANN001
        if outcome["raise"]:
            raise RuntimeError("secret-detail-from-the-engine")
        return {"level": 5}

    monkeypatch.setattr(reader, "read_frame_fields", fields)
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        for _ in range(4):
            assert reader.read(force=True) == {}
        warned = _warnings(caplog)
        assert len(warned) == 1
        assert "RuntimeError" in warned[0].getMessage()
        assert "secret-detail" not in warned[0].getMessage()
        outcome["raise"] = False
        assert reader.read(force=True) == {"level": 5}
        outcome["raise"] = True
        assert reader.read(force=True) == {}
    assert len(_warnings(caplog)) == 2


def test_read_stage_round_only_failure_is_logged_not_silent(
        monkeypatch, caplog) -> None:
    monkeypatch.setattr(m, "_capture_full_frame", lambda: Image.new("RGB", (16, 9)))
    reader = _reader()

    def boom(img, fields=m._LIVE_FIELDS):  # noqa: ANN001
        raise KeyError("x")

    monkeypatch.setattr(reader, "read_frame_fields", boom)
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        assert reader.read_stage_round_only() is None
        assert reader.read_stage_round_only() is None
    warned = _warnings(caplog)
    assert len(warned) == 1
    assert "KeyError" in warned[0].getMessage()


def test_streak_key_change_warns_again(caplog) -> None:
    s = m._Streak()
    with caplog.at_level(logging.DEBUG, logger=_LOGGER):
        s.fail("x", ValueError())
        s.fail("x", ValueError())
        s.fail("x", OSError())
    assert len(_warnings(caplog)) == 2


# -- S144-T-2311: a runaway digit run never raises out of _ocr_gold ----------

@pytest.mark.parametrize(("raw", "want"), [
    ("52", 52), ("0", 0), ("999", 999), ("1000", None), ("", None),
    ("1" * 5000, None), ("0" * 4400 + "7", None),
])
def test_ocr_gold_bounds(raw, want) -> None:
    assert m._ocr_gold(Image.new("RGB", (30, 12)), _FakeTess(raw)) == want
