"""
tests/snapshot_panels/test_overlay_tft_compbook_place_s144u838.py
S144-U-838 (s144 uiux): the in-game TFT Comp Book pick card says its average
place again - "7 games, avg place 3.2", never just "7 games".

THE DEFECT. S144-U-835 cut the PASSIVE pick card's sample to games only
("6 games", "only 2 games") because the worst-case card then used 225 of the
228 px slot and a worded place beside PINNED + INFERRED would have needed a
second line. S144-U-837 put the carry row on one line, and that budget is gone.
MEASURED headless on the prior tree (?ui_mock=1&mode=tft&overlay=1, the s182 C5
worst-case book of test_tft_overlay_active_match.py, 1920x1080 and 2560x1440
with ovscale=1.333), painting the full line into the card's sample:
  - the tallest card stays the OWN-HISTORY + INFERRED one, whose sample
    already sits on its own line (S144-U-835): 189.9 px at 1080, 251.0 px at
    1440, the same with or without the place, and the planner does not clip;
  - PINNED + INFERRED and CLUSTER + INFERRED drop the full line WHOLE to its
    own line and reach exactly that height, never more;
  - the longest line, "only 2 games, avg place 4.5", is 152.8 of the 180 px
    row at 1080 and 203.7 of 240.6 at 1440.
So the card that tells the player WHAT to build hid the one number that says
how well it went (the average place), and showed it only on the ACTIVE list.

THE FIX. The pick card paints the same worded line as the ACTIVE row; the
games-only short form is gone.

WHAT IS MEASURED (headless Chromium, the painted widget), for five source
mixes at both scales:
  - the card sample reads the exact full line, on one line, inside its row
    and its card;
  - the planner clips neither way;
  - the card is never taller than the OWN-HISTORY + INFERRED thin case (the
    shape the slot fit of test_tft_overlay_active_match.py pins).
NEGATIVE control: a sample with no average place paints "7 games" alone,
never a dangling ", avg place" or a "-".
"""
import json

import pytest

from tests.snapshot_panels.test_overlay_tft_compbook_carry_s144u837 import _inside, _open
from tests.snapshot_panels.test_tft_overlay_active_match import _PLANNER, _worst_book

_MEASURED = {"games": 7, "avg_placement": 3.2, "insufficient": False}
_THIN = {"games": 2, "avg_placement": 4.5, "insufficient": True}
# case -> (origin, source label, inferred, sample, the exact card line)
_CASES = {
    "pinned": ("operator", "PINNED", False, _MEASURED, "7 games, avg place 3.2"),
    "pinned_inf": ("operator", "PINNED", True, _MEASURED, "7 games, avg place 3.2"),
    "own_thin": ("own", "OWN-HISTORY", False, _THIN, "only 2 games, avg place 4.5"),
    "own_thin_inf": ("own", "OWN-HISTORY", True, _THIN, "only 2 games, avg place 4.5"),
    "cluster_inf": ("cluster", "CLUSTER", True,
                    {"games": 455, "avg_placement": 4.1, "insufficient": False},
                    "455 games, avg place 4.1"),
}
_SCALES = ("1080p", "1440p")
# Anchors: an empty table would make every check below vacuous, and the
# height bound needs its reference case.
assert len(_CASES) == 5 and "own_thin_inf" in _CASES and len(_SCALES) == 2

_READ = """(sel) => {
  const w = document.querySelector(sel);
  const card = w.querySelector('.ovc-card');
  const id = card.querySelector('.ovc-id');
  const s = id.querySelector('.ovc-sample');
  const r = (e) => e.getBoundingClientRect();
  const box = (e) => { const b = r(e); return [b.left, b.top, b.right, b.bottom]; };
  const g = document.createRange(); g.selectNodeContents(s);
  return {
    hidden: card.hidden,
    text: s.textContent,
    lines: new Set([...g.getClientRects()].map(q => Math.round(q.top))).size,
    sample: box(s), row: box(id), card: box(card), cardH: r(card).height,
    clipX: w.scrollWidth - w.clientWidth, clipY: w.scrollHeight - w.clientHeight,
  };
}"""


def _book(case: str, sample: dict | None = None) -> dict:
    origin, label, inferred, smp, _ = _CASES[case]
    book = _worst_book("pinned")
    book["book"]["comps"][0].update({
        "origin": origin, "source_label": label, "inferred": inferred,
        "sample": json.loads(json.dumps(sample if sample is not None else smp)),
    })
    return book


def _measure(pw_browser, mock_server, scale: str, book: dict) -> dict:
    ctx, page, errors = _open(pw_browser, mock_server, scale, book)
    try:
        m = page.evaluate(_READ, _PLANNER)
    finally:
        page.close()
        ctx.close()
    assert not errors, f"JS errors [{scale}]: {errors[:3]}"
    assert m["hidden"] is False, f"[{scale}] no pick card painted: {m}"
    return m


@pytest.mark.parametrize("scale", _SCALES)
def test_pick_card_says_games_and_average_place(scale, mock_server, pw_browser):
    ref = _measure(pw_browser, mock_server, scale, _book("own_thin_inf"))
    for case, (_o, _l, _i, _s, want) in sorted(_CASES.items()):
        m = ref if case == "own_thin_inf" else _measure(
            pw_browser, mock_server, scale, _book(case))
        tag = f"[{scale} {case}]"
        assert m["text"] == want, f"{tag} the pick card says {m['text']!r}, not {want!r}"
        assert m["lines"] == 1, f"{tag} the sample breaks inside itself: {m}"
        assert _inside(m["sample"], m["row"]) and _inside(m["sample"], m["card"]), (
            f"{tag} the sample is cut: sample {m['sample']} row {m['row']} card {m['card']}"
        )
        assert m["clipX"] <= 0 and m["clipY"] <= 0, f"{tag} the planner clips: {m}"
        assert m["cardH"] <= ref["cardH"] + 0.5, (
            f"{tag} the card is {m['cardH']:.1f}px, taller than the OWN-HISTORY + "
            f"INFERRED case ({ref['cardH']:.1f}px) the slot fit pins"
        )


def test_no_average_place_paints_games_alone(mock_server, pw_browser):
    """NEGATIVE control: no place, no place segment - never ', avg place -'."""
    m = _measure(pw_browser, mock_server, "1080p",
                 _book("pinned_inf", {"games": 7, "insufficient": False}))
    assert m["text"] == "7 games", f"a sample with no place painted {m['text']!r}"
    assert m["clipX"] <= 0 and m["clipY"] <= 0, f"the planner clips: {m}"
