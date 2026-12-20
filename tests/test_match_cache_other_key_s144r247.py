"""S144-R-247: a match stored under an older Riot API key still counts.

Riot encrypts player ids per API key, and the match cache never expires, so a
stored match can name its ten players with ids the current key does not use.
`summarize_recent` looked for the player by id, did not find them, and skipped
the match without a message: the champ-select team panel lost the mains, the
win rate and the streak after every key change.

All ids here are synthetic. The HTTP call is faked and the cache sits under
`tmp_path`.
"""
from __future__ import annotations

import json
import urllib.error

import pytest

from core import riot_api as RA
from core import riot_api_cache as RIC

NEW = "new-key-player"
OLD = "old-key-player"
MID = "NA1_111"
KEY = f"match:v5:{MID}"


def _match(puuid: str, champ: str = "Ashe", win: bool = True) -> dict:
    return {"info": {"participants": [
        {"puuid": f"{puuid}-mate", "championName": "Braum", "win": win},
        {"puuid": puuid, "championName": champ, "win": win},
    ]}}


class _Http:
    """Fake `_http_get`: answers by match id and records each match asked for."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.answers: dict[str, object] = {}

    def __call__(self, url, _key, _timeout_s=None):
        mid = url.rsplit("/", 1)[-1]
        self.calls.append(mid)
        answer = self.answers[mid]
        if isinstance(answer, BaseException):
            raise answer
        status, body = answer
        return RA._HttpResp(status, json.dumps(body).encode("utf-8"), {})


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setattr(RA, "_KEY_CACHE", "RGAPI-test-key-" + "a" * 28)
    monkeypatch.setattr(RA, "_PLAYER_ABSENT", set(), raising=False)
    RA._reset_bucket_for_tests()
    RIC._reset_for_tests(db_path=tmp_path / "cache.db")
    fake = _Http()
    monkeypatch.setattr(RA, "_http_get", fake)
    yield fake
    RA._reset_bucket_for_tests()
    RIC._reset_for_tests(db_path=None)


def _store(match: dict, key: str = KEY) -> None:
    assert RIC.get_cache().set_immutable(key, match)


def _stored(key: str = KEY) -> dict | None:
    return RIC.get_cache().get_immutable(key)


def test_a_match_from_an_older_key_is_fetched_once_and_counted(http):
    _store(_match(OLD))
    _store(_match(OLD, "Jinx"), "match:v5:NA1_222")
    http.answers = {MID: (200, _match(NEW)), "NA1_222": (200, _match(NEW, "Jinx"))}

    first = RA.summarize_recent(NEW, [MID, "NA1_222"])
    assert first == {"mains": ["Ashe", "Jinx"], "win_rate_recent": 1.0,
                     "w_l_streak_7": [2, 0]}
    assert http.calls == [MID, "NA1_222"]
    assert _stored() == _match(NEW)

    assert RA.summarize_recent(NEW, [MID, "NA1_222"]) == first
    assert len(http.calls) == 2


def test_a_stored_match_with_the_right_id_causes_no_fetch(http):
    _store(_match(NEW))
    assert RA.summarize_recent(NEW, [MID])["mains"] == ["Ashe"]
    assert http.calls == []


@pytest.mark.parametrize("answer", [
    (404, {}), (403, {}), (401, {}), (429, {}), (500, {}),
    urllib.error.URLError("down"), TimeoutError(),
])
def test_a_refused_fetch_keeps_the_stored_copy(http, answer):
    _store(_match(OLD))
    http.answers = {MID: answer}
    assert RA.get_match(MID, want_puuid=NEW) == _match(OLD)
    assert http.calls == [MID]
    assert _stored() == _match(OLD)


@pytest.mark.parametrize("status", [403, 404])
def test_a_refusal_is_remembered_and_does_not_hide_the_stored_copy(http, status):
    _store(_match(OLD))
    http.answers = {MID: (status, {})}
    for _ in range(3):
        assert RA.get_match(MID, want_puuid=NEW) == _match(OLD)
    assert http.calls == [MID]
    assert RA.get_match(MID) == _match(OLD)


def test_a_throttled_fetch_is_tried_again_and_reported(http):
    # The team panel retries players whose calls were throttled. Giving up on
    # the pair here would make that retry useless.
    _store(_match(OLD))
    http.answers = {MID: (429, {})}
    with RA.track_outcomes() as scope:
        assert RA.summarize_recent(NEW, [MID])["mains"] == []
    assert scope.rate_limited

    RA._reset_bucket_for_tests()
    http.answers = {MID: (200, _match(NEW))}
    assert RA.summarize_recent(NEW, [MID])["mains"] == ["Ashe"]


def test_without_the_player_id_the_stored_copy_is_served_as_is(http):
    _store(_match(OLD))
    assert RA.get_match(MID) == _match(OLD)
    assert http.calls == []

    http.answers = {"NA1_333": (200, _match(OLD))}
    assert RA.get_match("NA1_333") == _match(OLD)
    assert _stored("match:v5:NA1_333") == _match(OLD)


def test_a_fetched_copy_without_the_player_is_not_asked_for_again(http):
    _store(_match(OLD))
    http.answers = {MID: (200, _match("someone-else"))}
    for _ in range(3):
        assert RA.summarize_recent(NEW, [MID])["mains"] == []
    assert http.calls == [MID]
    # It is no better than the stored one, so the stored one stays.
    assert _stored() == _match(OLD)


def test_the_limit_is_per_player_not_per_match(http):
    _store(_match(OLD))
    http.answers = {MID: (200, _match("someone-else"))}
    RA.get_match(MID, want_puuid=NEW)
    http.answers = {MID: (200, _match("third-player"))}
    assert RA.get_match(MID, want_puuid="third-player") == _match("third-player")
    assert http.calls == [MID, MID]


def test_the_limit_is_per_match_too(http):
    other = "match:v5:NA1_222"
    _store(_match(OLD))
    _store(_match(OLD), other)
    http.answers = {MID: (200, _match("someone-else")), "NA1_222": (200, _match(NEW))}
    RA.get_match(MID, want_puuid=NEW)
    assert RA.get_match("NA1_222", want_puuid=NEW) == _match(NEW)
    assert _stored(other) == _match(NEW)


def test_a_first_fetch_without_the_player_is_stored_and_not_repeated(http):
    http.answers = {MID: (200, _match(OLD))}
    for _ in range(2):
        assert RA.get_match(MID, want_puuid=NEW) == _match(OLD)
    assert http.calls == [MID]
    assert _stored() == _match(OLD)


@pytest.mark.parametrize("junk", [
    {}, {"info": None}, {"info": []}, {"info": {"participants": None}},
    {"info": {"participants": 7}}, {"info": {"participants": [None, "x"]}},
])
def test_a_malformed_stored_match_is_replaced(http, junk):
    _store(junk)
    http.answers = {MID: (200, _match(NEW))}
    assert RA.get_match(MID, want_puuid=NEW) == _match(NEW)
    assert _stored() == _match(NEW)


@pytest.mark.parametrize("junk", [[], [1], "x", 5, {"info": []}])
def test_a_malformed_answer_never_replaces_a_stored_match(http, junk):
    _store(_match(OLD))
    http.answers = {MID: (200, junk)}
    assert RA.get_match(MID, want_puuid=NEW) == _match(OLD)
    assert _stored() == _match(OLD)
