"""S144-R-99 - the TFT reply parser keeps correct level and round advice.

`tft/tft_coach_engine.py` `_parse_response` read the stage from a key nothing
had set yet, so it clamped every LEVEL 7 / 8 / 9 at every stage, and its round
sanitiser turned gold and HP ranges into rounds and real rounds into others.
"""

from pathlib import Path
from unittest.mock import patch

import pytest

from core.tft_stage_gate import STAGE1_ROUNDS, STAGE_MAX, STAGE_ROUNDS
from tft import tft_coach_engine as eng

STRONGEST = "PLAY STRONGEST BOARD"


def _field(text: str, key: str, stage=None) -> str:
    return eng._parse_response(text, gods=False, stage=stage)[key]


# -- the Action clamp ---------------------------------------------------------

@pytest.mark.parametrize(("level", "stage", "want"), [
    (7, 1, STRONGEST), (7, 2, STRONGEST), (7, 3, "LEVEL 7"), (7, 4, "LEVEL 7"),
    (8, 1, STRONGEST), (8, 2, STRONGEST), (8, 3, "LEVEL 8"), (8, 4, "LEVEL 8"),
    (9, 2, STRONGEST), (9, 3, STRONGEST), (9, 4, "LEVEL 8"), (9, 5, "LEVEL 9"),
    (9, 7, "LEVEL 9"), (6, 1, "LEVEL 6"),
])
def test_action_level_is_clamped_by_the_known_stage(level, stage, want):
    assert _field(f"Action: LEVEL {level}", "action", stage) == want


@pytest.mark.parametrize("level", [7, 8, 9])
def test_an_unknown_stage_rewrites_no_action(level):
    assert _field(f"Action: LEVEL {level}", "action") == f"LEVEL {level}"


# -- "level 9" in the text fields ---------------------------------------------

@pytest.mark.parametrize("label", ["Econ", "Rolldown", "Upgrade"])
@pytest.mark.parametrize("spelling", ["level 9", "Level 9", "LEVEL 9", "LeVeL 9"])
def test_level_9_text_becomes_hold_only_before_stage_5(label, spelling):
    text, key = f"{label}: {spelling} now", label.lower()
    assert _field(text, key, 4) == "hold now"
    assert _field(text, key, 5) == f"{spelling} now"
    assert _field(text, key) == f"{spelling} now"


def test_level_9_text_planned_for_stage_5_is_kept_before_stage_5():
    text = "level 9 at 5-1 if healthy"
    for stage in (4, 5, None):
        assert _field(f"Econ: {text}", "econ", stage) == text
    assert _field("Econ: level 9 at 4-5", "econ", 4) == "hold at 4-5"


@pytest.mark.parametrize("stage", [None, 1, 4, 7])
def test_the_clamp_adds_no_field_the_reply_lacked(stage):
    assert eng._parse_response("no field here", gods=False, stage=stage) == {}
    assert set(eng._parse_response("Risk: dive", gods=False, stage=stage)) == {"risk"}


# -- ranges and rounds --------------------------------------------------------

@pytest.mark.parametrize("stage", [None, 2, 4, 6])
@pytest.mark.parametrize("text", [
    "save to 30-50g then roll", "lose 10-20 HP next fight",
    "hold 1-4 then 2-1", "roll at 2-6 then 3-7", "roll at 3-6 and 4-6",
    "pivot at 7-5",
])
@pytest.mark.parametrize("label", ["Econ", "Rolldown", "Upgrade", "Risk"])
def test_ranges_and_rounds_are_kept(label, text, stage):
    assert _field(f"{label}: {text}", label.lower(), stage) == text


def test_every_round_of_the_structure_is_kept():
    for stage in range(1, STAGE_MAX + 1):
        for rnd in range(1, (STAGE1_ROUNDS if stage == 1 else STAGE_ROUNDS) + 1):
            text = f"roll at {stage}-{rnd}"
            assert _field(f"Rolldown: {text}", "rolldown", stage) == text


# -- the writer hands its stage to the parser ---------------------------------

def _written_action(tmp_path: Path, state: dict, reply: str = "Action: LEVEL 8") -> str:
    with patch("core.anthropic_key.read_anthropic_key", return_value=""), \
            patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
        engine = eng.TftCoachEngine(tmp_path / "tft.json")
    written = []
    with patch.object(eng, "atomic_write_json", lambda _path, data: written.append(data)), \
            patch("core.coaching_timestamps.write_coaching_ts"):
        engine._write_fields(reply, state)
    assert len(written) == 1
    return written[0]["action"]


def test_write_fields_passes_the_stage(tmp_path):
    assert _written_action(tmp_path, {"stage": 4, "round": 2}) == "LEVEL 8"
    assert _written_action(tmp_path, {"stage": 2, "round": 5}) == STRONGEST


@pytest.mark.parametrize("state", [
    {}, {"stage": None}, {"stage": 0}, {"stage": -1}, {"stage": STAGE_MAX + 1},
    {"stage": True}, {"stage": "?"}, {"stage": float("nan")},
])
def test_a_stage_outside_the_structure_is_unknown(tmp_path, state):
    assert _written_action(tmp_path, state) == "LEVEL 8"
