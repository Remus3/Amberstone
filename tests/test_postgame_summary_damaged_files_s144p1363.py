"""S144-P-1363: a damaged coaching or rating file costs the post-game summary
only that file's fields, never the summary.

``Supervisor._file_post_game_summary`` caught ``(OSError, JSONDecodeError)``
around its two reads. A byte that is not UTF-8, a number with too many digits
and a file nested too deep each raise something else, so the exception left the
method and no ``game-summary`` task was filed for that game. A file that parses
to something other than an object got past both handlers: a list holding a field
name raised on the lookup that followed.

The match length in the coaching file feeds the rating freshness check
(RM-259), so the two lengths that broke it are here too.
"""
from __future__ import annotations

import json
import os
import sys
import time

import pytest

import agents.supervisor as sup_mod
from agents.supervisor import Supervisor, _rating_file_is_current

COACHING = {"mode": "game", "game_mode": "ARAM", "champion": "Ahri",
            "kda": "5/2/7", "game_time_s": 1200}
RATING = {"rating": "S", "label": "carry", "stats": {"kills": 5},
          "mode_category": "ARAM", "champion": "Ahri", "game_mode": "ARAM"}

_DEEP = sys.getrecursionlimit() * 200

DAMAGED = {
    "empty": b"",
    "torn": b'{"champion": "Ah',
    "bad_byte": b'{"champion": "Ahri\xff"}',
    "too_deep": b"[" * _DEEP + b"]" * _DEEP,
    "too_many_digits": b'{"kda": ' + b"9" * 5000 + b"}",
    "list_naming_fields": b'["champion", "mode", "rating", "game_mode"]',
    "string_naming_fields": b'"champion mode rating game_mode"',
    "number": b"7",
    "null": b"null",
}

each_damage = pytest.mark.parametrize("raw", DAMAGED.values(), ids=DAMAGED.keys())


class _Scheduler:
    """Records what the supervisor files."""

    def __init__(self) -> None:
        self.filed: list[dict] = []

    def file_task(self, **kwargs):
        self.filed.append(kwargs)
        return "task-1"


@pytest.fixture
def summarise(tmp_path, monkeypatch):
    """Return a runner: write the two files, end a game, give the filed payloads."""
    monkeypatch.setattr(sup_mod, "_PROJECT_ROOT", tmp_path)
    rating_file = tmp_path / "last_aram.json"
    monkeypatch.setattr("performance_tracker._latest_rating_file",
                        lambda _sd: rating_file)
    (tmp_path / "data").mkdir()

    def run(coaching: bytes, rating: bytes) -> list[dict]:
        (tmp_path / "data" / "aram_coaching_data.json").write_bytes(coaching)
        rating_file.write_bytes(rating)
        sup = object.__new__(Supervisor)
        sup._scheduler = _Scheduler()
        sup._file_post_game_summary("game", "client")
        return [task["payload"] for task in sup._scheduler.filed]

    return run


def _bytes(payload: dict) -> bytes:
    return json.dumps(payload).encode("utf-8")


def test_two_good_files_fill_the_summary(summarise):
    (payload,) = summarise(_bytes(COACHING), _bytes(RATING))
    assert payload.pop("finished_at")
    assert payload == {
        **COACHING, "prev_mode": "game", "new_mode": "client",
        "source": "aram_coaching_data.json", "rating": "S", "label": "carry",
        "stats": {"kills": 5}, "mode_category": "ARAM"}


@each_damage
def test_a_damaged_coaching_file_leaves_the_rating_fields(summarise, raw):
    (payload,) = summarise(raw, _bytes(RATING))
    assert payload.pop("finished_at")
    assert payload == {**RATING, "prev_mode": "game", "new_mode": "client"}


@each_damage
def test_a_damaged_rating_file_leaves_the_coaching_fields(summarise, raw):
    (payload,) = summarise(_bytes(COACHING), raw)
    assert payload.pop("finished_at")
    assert payload == {**COACHING, "prev_mode": "game", "new_mode": "client",
                       "source": "aram_coaching_data.json"}


@each_damage
def test_two_damaged_files_file_nothing_and_do_not_raise(summarise, raw):
    assert summarise(raw, raw) == []


@each_damage
def test_a_damaged_file_is_named_in_the_log(summarise, raw, caplog):
    with caplog.at_level("WARNING"):
        summarise(raw, _bytes(RATING))
    assert "aram_coaching_data.json" in caplog.text


@pytest.mark.parametrize("length", [10 ** 400, float("inf"), float("nan"), -5, "x"],
                         ids=["too_large", "inf", "nan", "negative", "text"])
def test_an_unusable_match_length_uses_the_freshness_window(tmp_path, length):
    rating_file = tmp_path / "last_aram.json"
    rating_file.write_bytes(b"{}")
    now = time.time()
    os.utime(rating_file, (now - 60, now - 60))
    assert _rating_file_is_current(rating_file, length, now=now) is True
    old = now - sup_mod._RATING_FRESH_MAX_AGE_S - 60
    os.utime(rating_file, (old, old))
    assert _rating_file_is_current(rating_file, length, now=now) is False


def test_a_match_length_too_large_for_a_float_still_files_the_summary(summarise):
    (payload,) = summarise(_bytes({**COACHING, "game_time_s": 10 ** 400}),
                           _bytes(RATING))
    assert payload["champion"] == "Ahri"
    assert payload["rating"] == "S"
