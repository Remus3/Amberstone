"""TFT-HUD-05: own HP is read from whichever scoreboard row is the local player's.

The scoreboard is sorted by HP, and the reader looked at the top place only, so
it had a value while the player was first and none after that. The local row is
the large one: its digits are 11 px tall on a 1280x720 frame, and nothing the
other rows show at that spot is over 9.
"""
from __future__ import annotations

import csv
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from tests.test_tft_cv_ocr_fields import SIZE, FakeEngine, _rect, needs_tesseract
from tests.test_tft_ocr_read_memory_rm2244 import QA_ROOT
from tft import tft_ocr_reader as tor
from tft.cv import ocr_fields as of
from tft.cv.profile import load_profile

PITCH = 106.67  # base pixels from one place to the next
OWN, OTHER = 11, 7  # digit heights at 1280x720, measured on 677 recorded frames
RUNS = ("20261025-153652", "20261025-162857")


@pytest.fixture(scope="module")
def prof():
    return load_profile()


def _scoreboard(prof, own, size=SIZE, own_glyphs=2):
    """Draw eight rows; the places in ``own`` hold large digits, the others small text."""
    img = Image.new("RGB", size, (12, 18, 20))
    draw = ImageDraw.Draw(img)
    scale = size[0] / SIZE[0]
    left, top, right, bottom = prof.boxes["own_hp"]
    for place in range(8):
        box = prof.scale([left, top + place * PITCH, right, bottom + place * PITCH], *size)
        count, height = (own_glyphs, OWN) if place in own else (4, OTHER)
        x, y = box[0] + round(5 * scale), (box[1] + box[3] - round(height * scale)) // 2
        for _ in range(count):
            _rect(draw, (x, y, x + round(5 * scale), y + round(height * scale)), (235, 230, 215))
            x += round(8 * scale)
    return img


def _read(prof, img, answers=("73",)):
    engine = FakeEngine({"own_hp": answers})
    fields = of.read_frame(img, profile=prof, engine=engine, fields=("own_hp",)).fields
    return fields["own_hp"], engine.calls


@pytest.mark.parametrize("size", [SIZE, (1920, 1080), (2560, 1440)])
@pytest.mark.parametrize("place", range(8))
def test_own_hp_is_read_in_every_place(prof, place, size):
    value, calls = _read(prof, _scoreboard(prof, {place}, size))
    assert value.value == 73, value.reason
    assert set(calls) == {"own_hp"}


@pytest.mark.parametrize("own", [set(), {2, 5}], ids=["no large row", "two large rows"])
def test_without_one_clear_row_nothing_is_read_and_nothing_is_asked(prof, own):
    value, calls = _read(prof, _scoreboard(prof, own))
    assert not value.present
    assert calls == []


def test_a_read_that_lost_a_digit_is_refused(prof):
    value, _calls = _read(prof, _scoreboard(prof, {4}), answers=("7",))
    assert not value.present


def test_the_hp_of_an_eliminated_player_is_not_read_without_its_minus(prof):
    """The combat recap prints "-12" at full size; its digits alone say 12."""
    img = _scoreboard(prof, {4})
    left, top = (prof.boxes["own_hp"][0], prof.boxes["own_hp"][1] + 4 * PITCH)
    x, y, _right, bottom = prof.scale([left, top, left + 68, top + 36], *img.size)
    middle = (y + bottom) // 2
    _rect(ImageDraw.Draw(img), (x + 1, middle - 1, x + 4, middle + 1), (235, 230, 215))
    value, calls = _read(prof, img, answers=("12",))
    assert (value.value, value.reason, calls) == (None, "below_zero", [])


def test_the_live_reader_passes_it_on(prof):
    reader = tor.TftOcrReader(engine=FakeEngine({"own_hp": ["73"]}), profile=prof)
    assert reader.read_frame_fields(_scoreboard(prof, {6}), ("own_hp",)) == {"hp": 73}


@needs_tesseract
@pytest.mark.parametrize("run", RUNS)
def test_the_labelled_frames_of_a_recorded_game(prof, run):
    labels = QA_ROOT / run / "hud_labels_s136_t16.csv"
    if not labels.is_file():
        pytest.skip("local s136 recording absent (gitignored)")
    lines = [line for line in labels.read_text(encoding="utf-8").splitlines() if line[:1] != "#"]
    rows = [row for row in csv.DictReader(lines) if row["hp_local"]]
    engine = of.TesseractEngine(timeout_s=120)  # a busy machine must not decide this
    wrong = {}
    for row in rows:
        with Image.open(Path(QA_ROOT / run / row["file"])) as img:
            got = of.read_frame(img, profile=prof, engine=engine, fields=("own_hp",)).fields["own_hp"]
        if got.value != int(row["hp_local"]):
            wrong[row["file"]] = (row["hp_local"], got.value, got.reason)
    assert len(rows) >= 30
    assert not wrong
