"""RM-2244: a HUD field whose OCR input did not change costs no Tesseract call.

The screen reader remembers, per field, the exact image it handed Tesseract and
the text that came back. The pause between reads could then drop from 2 s to 1 s.
What must never happen is a remembered value standing in for one that changed, or
for a field that is no longer readable; most tests here are about that.
"""
from __future__ import annotations

import itertools
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image, ImageDraw, ImageFont

from tests.test_tft_cv_ocr_fields import ANSWERS, SIZE, FakeEngine, _blocks, needs_tesseract, synthetic_frame
from tft import tft_ocr_reader as tor
from tft import tft_state_reader as tsr
from tft.cv import ocr_fields as of
from tft.cv.profile import load_profile
from tft.hud import publish as hud_mod

BRIGHT, DIM = (240, 240, 240), (95, 95, 95)  # DIM: text under a dimming overlay
BACKDROP = (25, 25, 25)
VALUES = {"stage_round": "3-6", "level": 7, "gold": 50, "hp": 100}


@pytest.fixture(scope="module")
def prof():
    return load_profile()


def _reader(prof, answers=None):
    engine = FakeEngine(answers or ANSWERS)
    return tor.TftOcrReader(engine=engine, profile=prof), engine


def _write(frame, prof, field, text, ink=BRIGHT):
    """Print ``text`` in the box of ``field``, over a plain backdrop."""
    box = prof.box(field, frame.size)
    draw = ImageDraw.Draw(frame)
    draw.rectangle((box[0], box[1], box[2] - 1, box[3] - 1), fill=BACKDROP)
    height = box[3] - box[1]
    big = field == "own_hp"  # the local player's row is found by the size of its digits
    font = ImageFont.load_default(height * (0.85 if big else 0.7))
    x = box[0] + 4
    for glyph in text:  # apart, as the game prints them: own HP counts its glyphs
        draw.text((x, box[1] + height * (0 if big else 0.1)), glyph, fill=ink, font=font)
        x += round(font.getlength(glyph)) + 1
    return frame


# -- what is skipped -----------------------------------------------------------


def test_an_unchanged_frame_costs_no_tesseract_call(prof):
    reader, engine = _reader(prof)
    assert reader.read_frame_fields(synthetic_frame(prof)) == VALUES
    asked = len(engine.calls)
    assert asked == 6, "stage and own HP take two recipes each"
    first_conf = dict(reader.conf)
    assert reader.read_frame_fields(synthetic_frame(prof)) == VALUES
    assert len(engine.calls) == asked
    assert reader.conf == first_conf


def test_only_the_field_that_changed_is_read_again(prof):
    reader, engine = _reader(prof)
    reader.read_frame_fields(synthetic_frame(prof))
    engine.calls.clear()
    engine.answers["gold"] = ["38"]
    frame = _write(synthetic_frame(prof), prof, "gold", "38")
    assert reader.read_frame_fields(frame) == {**VALUES, "gold": 38}
    assert engine.calls == ["gold"]


def test_a_value_seen_earlier_in_the_game_is_not_read_again(prof):
    reader, engine = _reader(prof)
    frames = [_write(synthetic_frame(prof), prof, "gold", text) for text in ("38", "40")]
    for frame, text in zip(frames, ("38", "40"), strict=True):
        engine.answers["gold"] = [text]
        assert reader.read_frame_fields(frame)["gold"] == int(text)
    engine.calls.clear()
    assert reader.read_frame_fields(frames[0])["gold"] == 38
    assert engine.calls == []


# -- a change is never missed --------------------------------------------------


@pytest.mark.parametrize(("field", "shape", "ink"), [
    ("gold", "5{}", BRIGHT), ("gold", "{}5", BRIGHT), ("gold", "5{}", DIM), ("gold", "{}5", DIM),
    ("level", "{}", BRIGHT), ("stage", "3-{}", BRIGHT), ("stage", "3-{}", DIM),
    ("own_hp", "8{}", BRIGHT), ("own_hp", "8{}", DIM)])
def test_every_one_digit_change_reaches_tesseract(prof, field, shape, ink):
    """A dim level is left out: one dim thin digit is under the reader's text floor."""
    pictures = {d: _write(synthetic_frame(prof), prof, field, shape.format(d), ink) for d in "123456789"}
    for old, new in itertools.permutations(pictures, 2):
        reader, engine = _reader(prof, {field: [shape.format(old)]})
        assert reader.read_frame_fields(pictures[old], (field,)), "remembered, or this proves nothing"
        engine.calls.clear()
        reader.read_frame_fields(pictures[old], (field,))
        assert engine.calls == []
        reader.read_frame_fields(pictures[new], (field,))
        assert engine.calls, f"{field} {shape.format(old)} -> {shape.format(new)} was taken as unchanged"


# -- what is never remembered --------------------------------------------------


@pytest.mark.parametrize("bad", ["", "no digits", "7"], ids=["engine-failed", "junk", "too-short"])
def test_a_failed_read_is_tried_again_on_the_same_picture(prof, bad):
    reader, engine = _reader(prof, {**ANSWERS, "gold": [bad, "50"]})
    assert "gold" not in reader.read_frame_fields(synthetic_frame(prof))
    assert reader.read_frame_fields(synthetic_frame(prof))["gold"] == 50


def test_a_stage_its_two_recipes_disagree_on_is_tried_again(prof):
    reader, engine = _reader(prof, {**ANSWERS, "stage": ["3-2", "5-2", "3-2"]})
    assert "stage_round" not in reader.read_frame_fields(synthetic_frame(prof))
    assert reader.read_frame_fields(synthetic_frame(prof))["stage_round"] == "3-2"
    assert engine.calls.count("stage") == 4


def test_a_check_that_gave_no_answer_is_asked_again(prof):
    """The second stage recipe may read nothing without a veto; that is not an answer."""
    reader, engine = _reader(prof, {**ANSWERS, "stage": ["3-2", "", "3-2"]})
    for calls in (2, 3, 3):
        assert reader.read_frame_fields(synthetic_frame(prof))["stage_round"] == "3-2"
        assert engine.calls.count("stage") == calls


def test_the_memory_is_bounded(prof):
    reader, _engine = _reader(prof)
    for n in range(100):
        reader.read_frame_fields(_write(synthetic_frame(prof), prof, "gold", str(n)), ("gold",))
    assert 1 < reader._memory.count("gold") <= 64


# -- when it is forgotten ------------------------------------------------------


def test_a_new_resolution_and_a_new_profile_each_clear_the_memory(prof):
    reader, engine = _reader(prof)
    reader.read_frame_fields(synthetic_frame(prof))
    reader.read_frame_fields(synthetic_frame(prof, size=(1920, 1080)))
    engine.calls.clear()
    reader.read_frame_fields(synthetic_frame(prof))
    assert len(engine.calls) == 6, "back at the first size, nothing is remembered from before"
    reader._profile = load_profile()  # what a changed settings file leads to
    engine.calls.clear()
    reader.read_frame_fields(synthetic_frame(prof))
    assert len(engine.calls) == 6


def test_a_new_game_starts_with_an_empty_memory(prof):
    """Each game builds its own reader (TftWorker), so the memory lives on it."""
    old, _engine = _reader(prof)
    old.read_frame_fields(synthetic_frame(prof))
    new, engine = _reader(prof)
    new.read_frame_fields(synthetic_frame(prof))
    assert len(engine.calls) == 6


# -- freshness -----------------------------------------------------------------


class _Clock:
    """The ``time`` module of the reader: sleeping only moves the clock."""

    EPOCH = 1_800_000_000.0

    def __init__(self) -> None:
        self.mono, self.on_sleep = 100.0, lambda: None

    def monotonic(self) -> float:
        return self.mono

    def time(self) -> float:
        return self.EPOCH + self.mono

    def sleep(self, seconds: float) -> None:
        self.mono += seconds
        self.on_sleep()


@pytest.fixture
def game(prof, monkeypatch):
    """One open game: ``play(frame, reads)`` runs the real loop over a held screen."""
    clock = _Clock()
    hud = hud_mod.HudPublisher(clock=clock.monotonic, wall=clock.time)
    screen = SimpleNamespace(frame=None, grabs=0)

    def grab():
        screen.grabs += 1
        return screen.frame

    monkeypatch.setattr(tsr, "HUD", hud)
    monkeypatch.setattr(tsr, "time", clock)
    monkeypatch.setattr(tor, "time", clock)
    monkeypatch.setattr(tor, "_capture_full_frame", grab)
    monkeypatch.setattr("modes.shared_vision.last_frame_ts", clock.time)
    rdr = tsr.TftStateReader()  # the suite's guard keeps the real OCR thread off
    monkeypatch.setattr(tor.TftOcrReader, "available", property(lambda _s: True))  # only now
    rdr._ocr, engine = _reader(prof)
    rdr._poll_clock = (3, 900.0)

    def play(frame, reads):
        screen.frame, screen.grabs, left = frame, 0, itertools.count(reads - 1, -1)

        def after_sleep():
            rdr._ocr_running = next(left) > 0

        clock.on_sleep, rdr._ocr_running = after_sleep, True
        start = clock.mono
        rdr._ocr_loop()
        return screen.grabs, clock.mono - start

    yield SimpleNamespace(play=play, hud=hud, clock=clock, engine=engine)
    rdr.shutdown()


def test_every_turn_of_the_loop_looks_at_the_screen_and_the_pause_is_1_s(game, prof):
    """The reader's own 2 s answer cache would have hidden a shorter pause."""
    grabs, took = game.play(synthetic_frame(prof), 5)
    assert (grabs, took) == (5, 5.0)
    assert len(game.engine.calls) == 6, "one read, then four looks that found no change"


def test_a_value_seen_again_stays_fresh_and_one_not_seen_goes_stale(game, prof):
    held = synthetic_frame(prof)
    game.play(held, 1 + int(hud_mod.HUD_HOLD_S))
    row = game.hud.block()["fields"]["gold"]
    assert (row["value"], row["stale"]) == (50, False), "still on the screen a second ago"
    assert row["captured_at"] == pytest.approx(game.clock.time(), abs=1.5)

    box = prof.box("gold", held.size)
    blank = held.copy()
    blank.paste(BACKDROP, box)
    game.play(blank, 1 + int(hud_mod.HUD_STALE_S))
    row = game.hud.block()["fields"]["gold"]
    assert (row["value"], row["stale"]) == (50, True), "a blank box is not 'unchanged'"
    game.play(Image.new("RGB", SIZE), int(hud_mod.HUD_HOLD_S))
    assert game.hud.block()["fields"]["gold"]["value"] is None, "nor is a hidden panel"


def test_own_hp_is_looked_at_every_other_turn(game, prof, monkeypatch):
    """Its picture moves with the scene behind it, so the memory saves little there."""
    looks = []
    read = tor.TftOcrReader.read_frame_fields
    monkeypatch.setattr(tor.TftOcrReader, "read_frame_fields",
                        lambda self, img, fields: looks.append(fields) or read(self, img, fields))
    game.play(synthetic_frame(prof), 5)
    assert ["own_hp" in fields for fields in looks] == [True, False, True, False, True]
    assert all({"stage", "level", "gold"} <= set(fields) for fields in looks)


# -- own HP: calls that could not have given a value ---------------------------


def test_a_box_with_more_glyphs_than_an_hp_has_digits_is_not_sent(prof):
    reader, engine = _reader(prof)
    frame = _write(synthetic_frame(prof), prof, "own_hp", "")
    box = prof.box("own_hp", frame.size)
    _blocks(ImageDraw.Draw(frame), box, 3, thin=True, tall=0.62)
    assert reader.read_frame_fields(frame, ("own_hp",)) == {"hp": 100}, "three of them are sent"
    engine.calls.clear()
    _blocks(ImageDraw.Draw(frame), box, 4, thin=True, tall=0.62)
    assert reader.read_frame_fields(frame, ("own_hp",)) == {}
    assert engine.calls == []


def test_four_glyphs_never_made_an_hp_whatever_tesseract_said():
    """Why skipping that call changes no value."""
    wide, thin = (0, 0, 10, 12), (0, 0, 3, 12)
    texts = ["", *("".join(t) for n in range(1, 6) for t in itertools.product("017", repeat=n))]
    for count in (4, 5, 6):
        for glyphs in itertools.product((wide, thin), repeat=count):
            for text in texts:
                got = of.reconcile_digits(text, list(glyphs))
                assert got is None or of.parse_int(got, 0, of.OWN_HP_MAX) is None


def test_the_second_hp_recipe_runs_only_when_the_first_read_one(prof):
    reader, engine = _reader(prof, {"own_hp": ["10", "100"]})
    assert reader.read_frame_fields(synthetic_frame(prof), ("own_hp",)) == {}
    assert engine.calls == ["own_hp"]


# -- recorded games ------------------------------------------------------------

# Gitignored, in the main checkout only; a worktree or CI skips without it.
QA_ROOT = Path(os.environ.get("RC_TFT_QA_ROOT")
               or Path(__file__).resolve().parent.parent / "ops" / "runtime" / "tft_qa")
RECORDED = QA_ROOT / "20261025-153652" / "frames"


@needs_tesseract
@pytest.mark.skipif(not RECORDED.is_dir(), reason="local s136 recording absent (gitignored)")
def test_a_recorded_game_reads_the_same_with_and_without_the_memory(prof):
    engine = of.TesseractEngine(timeout_s=120)  # a busy machine must not decide this
    keeps = tor.TftOcrReader(engine=engine, profile=prof)
    paths = sorted(RECORDED.glob("vision_*_gt*.jpg"))[20:50]
    assert len(paths) == 30
    for path in paths:
        with Image.open(path) as im:
            frame = im.convert("RGB")
        fresh = tor.TftOcrReader(engine=engine, profile=prof)
        assert keeps.read_frame_fields(frame) == fresh.read_frame_fields(frame), path.name
        assert keeps.read_frame_fields(frame) == fresh.read_frame_fields(frame), path.name
