"""S144-R-96: an XP read whose ``/`` was lost splits on the set's own XP maxima.

``tft.cv.ocr_fields`` kept a hand-typed list of XP-bar maxima. It left out the
ones measured in a Set 18 game under the 1-1 opener "each level costs 2 XP less"
(2/4/8/18/34/54/66/66 for L2-L9, ``tft/tft_data.py``), so every opener read that
lost its separator was refused, and so were the base reads 0/36 and 0/56.

Synthetic strings only: no Tesseract, no frame file, no network.
"""
from __future__ import annotations

import pytest
from PIL import Image, ImageDraw

from tft import tft_set
from tft.cv import ocr_fields as of
from tft.cv.layout import Layout
from tft.cv.profile import load_profile

# Read off the HUD level box in two live Set 18 games (see tft/tft_data.py).
BASE_MAXIMA = (2, 6, 10, 20, 36, 56, 68)
OPENER_MAXIMA = (4, 8, 18, 34, 54, 66)
STATES = [(cur, mx) for mx in BASE_MAXIMA + OPENER_MAXIMA for cur in range(mx)]


def test_every_set18_state_survives_a_lost_separator():
    assert len(STATES) == 382
    wrong = {f"{cur}{mx}": of.parse_xp(f"{cur}{mx}", 18) for cur, mx in STATES
             if of.parse_xp(f"{cur}{mx}", 18) != ((cur, mx), True)}
    assert wrong == {}


@pytest.mark.parametrize(("text", "want"), [
    ("1018", (10, 18)),    # opener L5
    ("036", (0, 36)),      # 03|6 is not a reading of the HUD
    ("056", (0, 56)),
    ("3436", (34, 36)),
])
def test_named_lost_separator_reads(text, want):
    assert of.parse_xp(text, 18) == (want, True)


@pytest.mark.parametrize("text", ["00", "1019", "1880", "6684", "5656", "7"])
def test_a_maximum_set18_never_shows_is_still_refused(text):
    assert of.parse_xp(text, 18) == (None, False)


def test_a_read_with_the_separator_needs_no_known_maximum():
    assert of.parse_xp("2/56", 18) == ((2, 56), False)
    assert of.parse_xp("7/19", 18) == ((7, 19), False)
    assert of.parse_xp("56/2", 18) == (None, False)


def test_a_set_without_an_xp_table_keeps_the_fallback_list():
    for mx in of.XP_MAX_KNOWN:
        assert of.parse_xp(f"1{mx}", 16) == ((1, mx), True)
    assert of.parse_xp("1084", 16) == ((10, 84), True)
    assert of.parse_xp("1018", 16) == (None, False)


def test_an_ambiguous_split_is_refused_not_guessed():
    # Set 14's table carries 120, so 1120 is 1/120 or 11/20
    assert of.parse_xp("1120", 14) == (None, False)


def test_no_set_number_means_the_resolved_set(monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 18)
    assert of.parse_xp("1018") == ((10, 18), True)
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 16)
    assert of.parse_xp("1018") == (None, False)


class _XpEngine:
    def read(self, img, *, field, allowlist="", psm=7):
        return "1018" if field == "xp" else ""


def _xp_frame(prof, size=(1280, 720)):
    img = Image.new("RGB", size, (0, 0, 0))
    left, top, right, bottom = prof.box("xp", size)
    ImageDraw.Draw(img).rectangle((left + 2, top + 2, right - 3, bottom - 3),
                                  fill=(240, 240, 240))
    return img


@pytest.mark.parametrize(("set_number", "want"), [(18, (10, 18)), (16, (None, None))])
def test_read_frame_splits_on_the_set_it_was_given(monkeypatch, set_number, want):
    # the resolved set is the other one, so only the argument can decide
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 34 - set_number)
    prof = load_profile()
    fr = of.read_frame(_xp_frame(prof), profile=prof, engine=_XpEngine(),
                       layout=Layout(panels=dict.fromkeys(prof.panels, True)),
                       fields=("xp",), vocab=of.Vocab(), set_number=set_number)
    assert (fr.value("xp_cur"), fr.value("xp_max")) == want
    if want[0] is not None:
        # a recovered split is trusted less than a read that kept its separator
        assert fr.fields["xp_cur"].conf == pytest.approx(
            of.FIELD_CONF["xp"] * prof.conf_factor * 0.7)
