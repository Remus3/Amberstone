"""S144-R-94: the TFT coach prompt states the roll odds at the level cap.

tft/tft_coach_engine.py `_build_prompt` printed its two "Roll odds at Lv"
lines only while `level + 1 <= 10`, so at level 10, the client's cap and the
level late-game 5-cost rolls happen at, the prompt carried no odds although
the resolved set's table (tft/tft_data.py `tier_odds_for_set`) has an L10
row. The current-level line now needs only that row; the next-level line
also needs a level below the cap.

Synthetic states and the shipped tables only: no live state, no network.
"""
from __future__ import annotations

import pytest

from tft import tft_coach_engine as eng
from tft import tft_data
from tft import tft_pbe_data as pbe
from tft import tft_roll_odds
from tft import tft_set

PREFIX = "Roll odds at Lv"
UNVERIFIED = " [unverified: not read in client]"
CAP = 10


@pytest.fixture(autouse=True)
def _isolated(monkeypatch):
    monkeypatch.delenv(tft_set.ENV_PIN, raising=False)
    monkeypatch.setattr(tft_set, "comp_state", lambda root=None: {})
    monkeypatch.setattr(eng, "_META_SECTION_CACHE", {})
    monkeypatch.setattr(eng, "_live_data", dict)
    tft_set.clear_live_set()
    yield
    tft_set.clear_live_set()


def _odds_lines(level, **state) -> list[str]:
    prompt = eng._build_prompt({"stage": 6, "round": 2, "level": level, **state})
    return [ln for ln in prompt.splitlines() if ln.startswith(PREFIX)]


def _row(row: dict) -> str:
    return "  ".join(f"{c}c={v:.0%}" for c, v in row.items() if v > 0)


def test_set18_level_10_states_its_own_odds_once(monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    assert _odds_lines(CAP) == [
        "Roll odds at Lv10: 1c=5%  2c=10%  3c=20%  4c=40%  5c=25%" + UNVERIFIED,
    ]


def test_set18_level_9_keeps_both_lines(monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    assert _odds_lines(9) == [
        "Roll odds at Lv9: 1c=10%  2c=17%  3c=25%  4c=33%  5c=15%",
        "Roll odds at Lv10: 1c=5%  2c=10%  3c=20%  4c=40%  5c=25%" + UNVERIFIED,
    ]


@pytest.mark.parametrize("level", range(1, CAP))
def test_below_the_cap_the_current_and_next_level_are_stated(level, monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    expected = [
        f"{PREFIX}{lv}: {_row(tft_data.TIER_ODDS[lv])}"
        + ("" if lv in tft_data.TIER_ODDS_VERIFIED_LEVELS else UNVERIFIED)
        for lv in (level, level + 1)
    ]
    assert _odds_lines(level) == expected


def test_set17_level_10_reads_its_own_table(monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "17")
    assert pbe.TIER_ODDS[CAP] != tft_data.TIER_ODDS[CAP]
    assert _odds_lines(CAP) == [f"{PREFIX}10: {_row(pbe.TIER_ODDS[CAP])}{UNVERIFIED}"]


def test_a_level_the_table_lacks_gets_no_line(monkeypatch):
    """No blank line and no other set's row for a missing level."""
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    table = {k: v for k, v in tft_data.TIER_ODDS.items() if k in (8, 9)}
    monkeypatch.setitem(tft_data.TIER_ODDS_BY_SET, 18, table)
    assert [ln.split(":")[0] for ln in _odds_lines(9)] == [f"{PREFIX}9"]
    assert [ln.split(":")[0] for ln in _odds_lines(7)] == [f"{PREFIX}8"]
    assert _odds_lines(CAP) == []


def test_a_set_with_no_table_gets_no_odds_at_level_10(monkeypatch):
    monkeypatch.setattr(tft_set, "resolve_set", lambda *a, **k: 19)
    assert tft_data.tier_odds_for_set(19) is None
    assert _odds_lines(CAP) == []


def test_an_unread_level_gets_no_odds(monkeypatch):
    monkeypatch.setenv(tft_set.ENV_PIN, "18")
    assert _odds_lines(CAP, level_known=False) == []


def test_default_constants_docstring_names_no_fixed_set():
    doc = tft_roll_odds.default_constants.__doc__
    assert "declares Set 14" not in doc
    assert "CONSTANTS_SET" in doc
    assert tft_roll_odds.default_constants().set_number == tft_data.CONSTANTS_SET
