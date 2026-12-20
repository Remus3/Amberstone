"""S144-R-87 / S144-T-3333..3336: the TFT scouting digest never states what it did not read.

A history that failed to load, or that lost a match on the way, is shown as
partial and is not kept for 15 minutes. One junk value in a payload costs that
value, not the opponent's whole card, and a cache row whose write time is not a
real past time is expired. Offline: the fakes of test_tft_scouting_s134.py.
"""
from __future__ import annotations

import copy
import json

import pytest

from core import riot_api as RA
from tests.test_tft_scouting_s134 import (
    RANKED,
    ZERO,
    FakeLcu,
    RiotSpy,
    _riot_ok,
    lcu_page,
    make_scouter,
    opp_puuid,
    riot_env,  # noqa: F401 - a fixture, used by name
)
from tft import tft_scouting as TS

PUUID = opp_puuid(1)
IDENT = TS.Identity("Opp", "TST", lcu_puuid=PUUID)
HIST = f"/lol-match-history/v1/products/tft/{PUUID}/"
RANK = f"/lol-ranked/v1/ranked-stats/{PUUID}"
NOW = 1_800_000_000.0


def _card(tmp_path, routes):
    """Return (card, cached digest) of one LCU-only run over `routes`."""
    sc = make_scouter(tmp_path, FakeLcu(routes), sources=("lcu",))
    return sc.scout([IDENT])["opponents"][0], sc._cache.get(IDENT)


def _ranked_gold():
    return {"queueMap": {"RANKED_TFT": {"tier": "GOLD", "division": "II", "leaguePoints": 40,
                                        "wins": 60, "losses": 40}}}


# -- S144-T-3333: the sample (S144-R-87) ---------------------------------------

@pytest.mark.parametrize("history", [None, [], "error", {"errorCode": "RPC_ERROR"},
                                     {"games": 5}])
@pytest.mark.parametrize("ranked", [RANKED, _ranked_gold()], ids=["unranked", "gold"])
def test_failed_lcu_history_is_partial_and_never_cached(tmp_path, history, ranked):
    card, cached = _card(tmp_path, {HIST: history, RANK: ranked})
    assert card["status"] == "ready" and card["partial"] is True
    assert card["rank"]["display"]
    assert card["sample"]["n"] == 0
    assert "no recent" not in card["threat"]["summary"]
    assert cached is None


@pytest.mark.parametrize(("ranked", "summary"), [
    (RANKED, "Unranked - recent games could not be read"),
    (_ranked_gold(), "GOLD II 40 LP"),
], ids=["unranked", "gold"])
def test_failed_lcu_history_says_so(tmp_path, ranked, summary):
    card, _ = _card(tmp_path, {RANK: ranked})
    assert card["threat"]["summary"] == summary


def test_lcu_history_without_the_player_is_unavailable(tmp_path):
    page = lcu_page(PUUID, "Opp", "TST", [2, 3, 4])
    for g in page["games"]:
        for p in g["json"]["participants"]:
            p.update(puuid=ZERO, riotIdGameName="Else", riotIdTagline="X")
    card, cached = _card(tmp_path, {HIST: page, RANK: RANKED})
    assert card["status"] == "unavailable" and card["reason"] == "unavailable"
    assert cached is None


def test_empty_lcu_history_is_an_honest_cached_fact(tmp_path):
    card, cached = _card(tmp_path, {HIST: {"games": []}, RANK: RANKED})
    assert card["status"] == "ready" and card["partial"] is False
    assert card["threat"]["summary"] == "Unranked - no recent TFT games"
    assert cached is not None


def test_missing_rank_beside_a_read_history_is_unchanged(tmp_path):
    card, cached = _card(tmp_path, {HIST: lcu_page(PUUID, "Opp", "TST", [2, 3, 4])})
    assert card["partial"] is False and card["sample"]["n"] == 3
    assert card["threat"]["summary"].startswith("Rank unknown - avg 3.0")
    assert cached is not None


@pytest.mark.parametrize("code", [404, 503])
def test_riot_match_lost_to_an_error_is_partial_and_never_cached(
        riot_env, monkeypatch, code):  # noqa: F811
    lost = []

    def handler(url, n):
        if "/tft/match/v1/matches/NA1_" in url:
            mid = url.split("/matches/")[1].split("?")[0]
            if not lost or mid in lost:
                lost.append(mid)
                return code, {}, None
        return _riot_ok(url, n)
    monkeypatch.setattr(RA, "_http_get", RiotSpy(handler))
    sc = make_scouter(riot_env, None, riot=RA, sources=("riot_api",))
    ident = TS.Identity("Alpha", "TST")
    card = sc.scout([ident])["opponents"][0]
    assert lost and card["status"] == "ready"
    assert card["sample"]["n"] > 0 and card["partial"] is True
    assert sc._cache.get(ident) is None


def test_double_up_only_history_shows_no_last_match(tmp_path):
    page = lcu_page(PUUID, "Opp", "TST", [2, 3, 4], game_type="pairs")
    card, cached = _card(tmp_path, {HIST: page, RANK: RANKED})
    assert card["sample"]["n"] == 0 and card["last_match"] is None
    assert card["threat"]["summary"] == "Unranked - no recent standard TFT games"
    assert card["partial"] is False and cached is not None


# -- S144-T-3334: one junk value is not the whole card -------------------------

@pytest.mark.parametrize("big", [float("inf"), float("-inf"), float("nan")])
def test_int_reads_a_non_finite_number_as_the_default(big):
    assert TS._int(big) is None and TS._int(big, 0) == 0


@pytest.mark.parametrize(("where", "key", "junk"), [
    ("row", "traits", 5), ("row", "traits", True), ("row", "units", 7),
    ("row", "level", float("inf")), ("info", "game_datetime", float("inf")),
    ("info", "tft_set_number", float("inf")),
])
def test_one_junk_match_field_keeps_every_match(tmp_path, where, key, junk):
    page = lcu_page(PUUID, "Opp", "TST", [2, 3, 4])
    info = page["games"][0]["json"]
    row = next(p for p in info["participants"] if p["puuid"] == PUUID)
    (row if where == "row" else info)[key] = junk
    card, _ = _card(tmp_path, {HIST: page, RANK: RANKED})
    assert card["status"] == "ready" and card["sample"]["n"] == 3


def test_junk_league_points_keep_the_rank():
    stats = copy.deepcopy(_ranked_gold())
    stats["queueMap"]["RANKED_TFT"]["leaguePoints"] = float("inf")
    assert TS.rank_from_lcu_ranked(stats)["display"] == "GOLD II 0 LP"


# -- S144-T-3335: the cache row's write time -----------------------------------

@pytest.mark.parametrize("at", [float("nan"), float("inf"), "1e999", 10**400, NOW + 3600],
                         ids=["nan", "inf", "1e999", "huge", "future"])
def test_a_row_without_a_real_past_time_is_expired_and_evicted(tmp_path, at):
    p = tmp_path / "cache.json"
    key = TS.DigestCache._hkey(IDENT)
    p.write_text(json.dumps({key: {"at": at, "digest": {"status": "ready"}}}), encoding="ascii")
    cache = TS.DigestCache(p, clock=lambda: NOW)
    assert cache.get(IDENT) is None
    cache.put(TS.Identity("Other", "TST"), {"status": "ready"})
    assert key not in json.loads(p.read_text(encoding="ascii"))


@pytest.mark.parametrize(("age", "hit"), [(0.0, True), (TS.DIGEST_TTL_S, True),
                                          (TS.DIGEST_TTL_S + 1, False)])
def test_the_ttl_boundary_is_unchanged(tmp_path, age, hit):
    now = [NOW]
    cache = TS.DigestCache(tmp_path / "c.json", clock=lambda: now[0])
    cache.put(IDENT, {"status": "ready"})
    now[0] += age
    assert (cache.get(IDENT) is not None) is hit


def test_a_cache_file_nested_too_deep_is_an_empty_cache(tmp_path):
    p = tmp_path / "cache.json"
    p.write_text("[" * 200_000, encoding="ascii")
    assert TS.DigestCache(p, clock=lambda: NOW).get(IDENT) is None


# -- S144-T-3336: identities are text ------------------------------------------

@pytest.mark.parametrize("junk", [{"a": 1}, {"a#b": 1}, ["Name"], True, 1.5])
def test_a_non_text_name_or_puuid_is_no_identity(junk):
    session = {"gameData": {"teamOne": [{"gameName": junk, "tagLine": "TST"},
                                        {"riotId": junk, "puuid": junk}]}}
    assert TS.identities_from_session(session) == []


@pytest.mark.parametrize("junk", [{"long": "enough"}, ["0000-1111"], 123456789])
def test_real_puuid_is_text_only(junk):
    assert TS.real_puuid(junk) == ""
