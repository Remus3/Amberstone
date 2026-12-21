"""RM-2240 / TFT-11: the round-by-round blocks inside the TFT review card.

A recorded game (synthetic rounds) is opened from the History tab; the blocks
must fit the page at every width, and their controls must be big enough.
"""
from __future__ import annotations

import json

import pytest

from tests.snapshot_panels.test_tft_history_tab_rm2239 import (  # noqa: F401 - fixture
    FULL,
    GAMES,
    ROW,
    _review,
    _tft_tab,
    opened,
)

GAME = GAMES["matches"][0]
BOARD = [u["character_id"] for u in FULL["board"]]
VERDICTS = ("pve_win", "win", "loss", "draw", None)


def _detail():
    rounds = [{"label": f"{2 + i // 7}-{1 + i % 7}", "verdict": VERDICTS[i % 5],
               "hp_end": 100 - 3 * i, "gold_start": (i * 7) % 61, "level": min(9, 3 + i // 4)}
              for i in range(33)]
    stone = {"milestone": "level_7", "this_match": "3-2", "median": "3-5",
             "verdict": "earlier", "games": 4, "insufficient": False}
    return {"ok": True, "found": True, "id": GAME["id"], "source": "store", "store": "ok",
            "match": GAME, "postgame": {}, "review": _review(GAME["id"]),
            "rounds_db": {"rounds": rounds, "accuracy": [
                {"field": "final_level", "n": 1, "correct": 1, "coverage": 1.0}]},
            "engine": {"status": "ready", "comp": {"label": "Lunar"}, "milestones": [
                stone, {**stone, "milestone": "gold_at_3-2", "games": 1, "insufficient": True}]}}


def _pairs():
    pairs = [{"self": a, "partner": b, "count": 5 if i < 4 else 1, "delta": -0.5,
              "delta2": 0.1, "place": 4.0, "insufficient": i >= 4, "rank": i + 1 if i < 4 else None}
             for i, (a, b) in enumerate((a, b) for a in BOARD[:4] for b in BOARD[:4] if a != b)]
    return {"ok": True, "status": "ready", "suppressed": None, "pairs": {"pairs": pairs}}


@pytest.fixture
def review(opened):  # noqa: F811
    def make(size):
        p = opened("history", size=size)
        p.page.route("**/api/tft/match/**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(_detail())))
        p.page.route("**/api/tft/engine/pairs**", lambda r: r.fulfill(
            content_type="application/json", body=json.dumps(_pairs())))
        _tft_tab(p)
        p.page.locator(ROW).first.click()
        p.page.wait_for_selector('#hpgr-tft [data-block="pairs"] .tftpm-line')
        return p
    return make


@pytest.mark.parametrize("size", [(1920, 920), (923, 1280), (360, 800)], ids=str)
def test_the_blocks_fit_and_their_controls_are_big_enough(review, size):
    p = review(size)
    p.page.click("#hpgr-tft .tftpm-more summary")
    blocks = p.page.eval_on_selector_all("#hpgr-tft [data-block]", "els => els.map(e => e.dataset.block)")
    assert blocks == ["timeline", "econ", "milestones", "accuracy", "pairs", "export"]
    spill = p.page.evaluate("""() => {
      const card = document.getElementById('hpgr-tft').getBoundingClientRect();
      const own = document.querySelector('.tftpm-gold');
      return [...document.querySelectorAll('.tftpm *')].filter((e) => !own.contains(e) || e === own)
        .filter((e) => { const r = e.getBoundingClientRect();
          return r.width && (r.right > card.right + 1 || r.left < card.left - 1); })
        .map((e) => e.className);
    }""")
    assert spill == []
    for control in (".tftpm-export", ".tftpm-more summary"):
        assert p.page.locator(f"#hpgr-tft {control}").bounding_box()["height"] >= 44
    clipped = p.page.eval_on_selector_all(
        ".tftpm-round-label, .tftpm-gold-n, .tftpm-gold-level, .tftpm-round-hp",
        "els => els.filter(e => e.scrollWidth > e.clientWidth + 1 && e.clientWidth).length")
    assert clipped == 0
    bars = p.page.eval_on_selector_all(
        ".tftpm-gold-bar", "els => els.map(e => e.getBoundingClientRect().height)")
    gold = [r["gold_start"] for r in _detail()["rounds_db"]["rounds"]]
    unit = max(bars) / max(gold)
    assert all(abs(h - g * unit) < 1 for h, g in zip(bars, gold, strict=True))


def test_every_list_is_named_by_its_own_head_and_thin_rows_are_greyed(review):
    p = review((1920, 920))
    heads = p.page.eval_on_selector_all(
        "#hpgr-tft [data-block] > [aria-labelledby]",
        "els => els.map(e => document.getElementById(e.getAttribute('aria-labelledby')).textContent)")
    assert heads == ["Round timeline", "Gold and level", "Milestones", "Reading accuracy",
                     "Unit pairs on this board"]
    colour = "e => getComputedStyle(e).color"
    lines = p.page.locator('#hpgr-tft [data-block="pairs"] .tftpm-line')
    assert lines.count() == 12
    assert lines.nth(0).evaluate(colour) != lines.nth(4).evaluate(colour)
    assert "1 game" in lines.nth(4).text_content()
    assert "round timeline below" in p.text('#hpgr-tft [data-note="hp"]')
