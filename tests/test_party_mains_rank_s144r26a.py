"""S144-R-26 (a): the live lobby party row shows each partner's solo rank.

The party row in web/js/main.js (_renderPartyMembers) renders tier, division
and LP only when a member carries ``m.rank.tier``; the LCU member wire shape
(lcu/snapshot_shape.py) has no ``rank`` key and nothing added one, so every
partner read "LVL n : Unranked" live. dashboard/_party_mains.py now reads
each eligible member's League-V4 RANKED_SOLO_5x5 entry in the existing
background refresh, with the PUUID its one Account-V1 lookup resolved, and
enrich_party_mains merges ``{tier, division, lp}`` into that member's
``lobby.members[]`` entry.

No network and no real threads: every Riot call is monkeypatched and the
refresh body is called directly. Every name is synthetic (RM-906).
"""
from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import core.archetype_picks as AP  # noqa: E402
import core.riot_api as RA  # noqa: E402
import dashboard._party_mains as PM  # noqa: E402

_SOLO_DIAMOND = [
    {"queueType": "RANKED_FLEX_SR", "tier": "GOLD", "rank": "I",
     "leaguePoints": 10},
    {"queueType": "RANKED_SOLO_5x5", "tier": "DIAMOND", "rank": "IV",
     "leaguePoints": 47},
]
_FLEX_ONLY = [
    {"queueType": "RANKED_FLEX_SR", "tier": "PLATINUM", "rank": "II",
     "leaguePoints": 5},
]
_TOP = [{"championId": 222, "championLevel": 7, "championPoints": 43989}]


def _member(game, tag, *, is_self=False, level=100, puuid="LCU-FORM"):
    return {"riot_id": f"{game}#{tag}", "game_name": game, "tag_line": tag,
            "summoner_name": game, "is_self": is_self,
            "summoner_level": level, "puuid": puuid}


def _lobby():
    return [
        _member("SampleSelf", "NA1", is_self=True, level=372),
        _member("RankedMate", "NA1", level=218),
        _member("FlexMate", "EUW", level=55),
    ]


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    PM._reset_cache_for_tests()
    # No refresh thread ever starts in this file: the body is called directly.
    monkeypatch.setattr(PM, "_maybe_trigger", lambda *a, **k: None)
    yield
    PM._reset_cache_for_tests()


class _Riot:
    """Records every stubbed Riot call."""

    def __init__(self, monkeypatch, *, ranks=None, tops=_TOP, account=None):
        self.accounts: list = []
        self.rank_calls: list = []
        self.mastery_calls: list = []
        self.ranks = ranks if ranks is not None else {
            "P-RankedMate": _SOLO_DIAMOND, "P-FlexMate": _FLEX_ONLY}
        self.tops = tops
        self.account = account
        monkeypatch.setattr(RA, "get_account_by_riot_id", self._acct)
        monkeypatch.setattr(RA, "get_summoner_rank", self._rank)
        monkeypatch.setattr(RA, "get_top_champion_masteries", self._tops)
        monkeypatch.setattr(AP, "champion_name_by_key", lambda cid: "Jinx")

    def _acct(self, game, tag, **_k):
        self.accounts.append((game, tag))
        if self.account is not None:
            return self.account(game, tag)
        return {"puuid": f"P-{game}"}

    def _rank(self, puuid, region="na1"):
        self.rank_calls.append((puuid, region))
        got = self.ranks.get(puuid, [])
        if isinstance(got, Exception):
            raise got
        return got

    def _tops(self, puuid, **_k):
        self.mastery_calls.append(puuid)
        return self.tops


def _enriched(members):
    key = PM._member_key(members)
    PM._refresh(members, key, PM._DEFAULT_REGION)
    return PM.enrich_party_mains({"lobby": {"members": members}})


def _by_name(snap):
    return {m["game_name"]: m for m in snap["lobby"]["members"]}


def test_ranked_member_gets_rank_and_no_solo_member_gets_none(monkeypatch):
    _Riot(monkeypatch)
    rows = _by_name(_enriched(_lobby()))
    assert rows["RankedMate"]["rank"] == {
        "tier": "DIAMOND", "division": "IV", "lp": 47}
    # Flex only is not a solo rank: the tierless rank the row reads as
    # "LVL n : Unranked" (S144-U-471 claims Unranked only on the producer's word).
    assert rows["FlexMate"]["rank"] == PM.UNRANKED_RANK
    # The self row is out of scope (own rank is the home header's).
    assert "rank" not in rows["SampleSelf"]


def test_unranked_member_gets_the_tierless_rank(monkeypatch):
    _Riot(monkeypatch, ranks={"P-RankedMate": _SOLO_DIAMOND, "P-FlexMate": []})
    rows = _by_name(_enriched(_lobby()))
    assert "rank" in rows["RankedMate"]
    assert rows["FlexMate"]["rank"] == {"tier": None, "division": None, "lp": None}


def test_no_answer_or_junk_solo_tier_claims_no_rank(monkeypatch):
    # A None answer (a League-V4 failure) or a solo entry with no real tier is
    # not the producer saying "unranked": no rank key, so no Unranked claim.
    _Riot(monkeypatch, ranks={
        "P-RankedMate": [{"queueType": "RANKED_SOLO_5x5", "tier": "BOGUS"}],
        "P-FlexMate": None})
    rows = _by_name(_enriched(_lobby()))
    assert "rank" not in rows["RankedMate"]
    assert "rank" not in rows["FlexMate"]


def test_one_account_call_per_member_shared_by_mastery_and_rank(monkeypatch):
    riot = _Riot(monkeypatch)
    _enriched(_lobby())
    assert sorted(riot.accounts) == [("FlexMate", "EUW"), ("RankedMate", "NA1")]
    # League-V4 gets the Account-V1 PUUID, never the LCU member form.
    assert sorted(riot.rank_calls) == [("P-FlexMate", "na1"),
                                       ("P-RankedMate", "na1")]
    assert sorted(riot.mastery_calls) == ["P-FlexMate", "P-RankedMate"]


def test_failed_account_lookup_keeps_unranked_and_never_raises(monkeypatch):
    def _acct(game, tag):
        # RankedMate's lookup raises; FlexMate's answers with no PUUID.
        if game == "RankedMate":
            raise RuntimeError("boom")
        return {}
    riot = _Riot(monkeypatch, account=_acct)
    rows = _by_name(_enriched(_lobby()))
    assert "rank" not in rows["RankedMate"]
    assert "rank" not in rows["FlexMate"]
    assert riot.rank_calls == []


def test_rank_failure_keeps_the_mastery_card(monkeypatch):
    _Riot(monkeypatch, ranks={"P-RankedMate": RuntimeError("league down"),
                              "P-FlexMate": _SOLO_DIAMOND})
    snap = _enriched(_lobby())
    rows = _by_name(snap)
    assert "rank" not in rows["RankedMate"]
    assert rows["FlexMate"]["rank"]["tier"] == "DIAMOND"
    assert sorted(c["player"] for c in snap["party_mains"]) == [
        "FlexMate", "RankedMate"]


def test_mastery_miss_keeps_the_rank_and_the_long_ttl(monkeypatch):
    _Riot(monkeypatch, tops=[])
    snap = _enriched(_lobby())
    assert "party_mains" not in snap
    assert _by_name(snap)["RankedMate"]["rank"]["lp"] == 47
    assert PM._cache["ttl"] == PM._TTL_S


def test_forwarded_snapshot_is_not_mutated(monkeypatch):
    _Riot(monkeypatch)
    members = _lobby()
    before = copy.deepcopy(members)
    lobby = {"members": members, "queue_id": 420}
    key = PM._member_key(members)
    PM._refresh(members, key, PM._DEFAULT_REGION)
    snap = PM.enrich_party_mains({"lobby": lobby})
    assert members == before
    assert lobby["members"] is members
    assert snap["lobby"] is not lobby
    assert snap["lobby"]["queue_id"] == 420
    # Members that gain no rank pass through as the same objects.
    assert _by_name(snap)["SampleSelf"] is members[0]


def test_rank_is_served_only_for_its_own_lobby(monkeypatch):
    _Riot(monkeypatch)
    members = _lobby()
    PM._refresh(members, PM._member_key(members), PM._DEFAULT_REGION)
    other = [_member("SampleSelf", "NA1", is_self=True),
             _member("RankedMate", "NA1"), _member("Stranger", "NA1")]
    snap = PM.enrich_party_mains({"lobby": {"members": other}})
    assert all("rank" not in m for m in snap["lobby"]["members"])


def test_cached_rank_is_a_copy_per_caller(monkeypatch):
    _Riot(monkeypatch)
    members = _lobby()
    PM._refresh(members, PM._member_key(members), PM._DEFAULT_REGION)
    first = PM.enrich_party_mains({"lobby": {"members": members}})
    _by_name(first)["RankedMate"]["rank"]["tier"] = "MUTATED"
    again = PM.enrich_party_mains({"lobby": {"members": members}})
    assert _by_name(again)["RankedMate"]["rank"]["tier"] == "DIAMOND"


def test_self_row_never_takes_a_rank_even_on_a_shared_identity(monkeypatch):
    # Forwarded LCU bytes may list one identity twice; the self row stays
    # out of scope even when a non-self entry with its identity is ranked.
    _Riot(monkeypatch)
    members = [_member("RankedMate", "NA1", is_self=True),
               _member("RankedMate", "NA1")]
    PM._refresh(members, PM._member_key(members), PM._DEFAULT_REGION)
    snap = PM.enrich_party_mains({"lobby": {"members": members}})
    got = snap["lobby"]["members"]
    assert "rank" not in got[0]
    assert got[1]["rank"]["tier"] == "DIAMOND"


def test_build_party_mains_without_ranks_makes_no_league_call(monkeypatch):
    riot = _Riot(monkeypatch)
    assert len(PM.build_party_mains(_lobby())) == 2
    assert riot.rank_calls == []


@pytest.mark.parametrize(("entry", "want"), [
    ({"queueType": "RANKED_SOLO_5x5", "tier": "challenger", "rank": "I",
      "leaguePoints": 1234},
     {"tier": "CHALLENGER", "division": "I", "lp": 1234}),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "V",
      "leaguePoints": 3}, {"tier": "GOLD", "division": None, "lp": 3}),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
      "leaguePoints": -1}, {"tier": "GOLD", "division": "II", "lp": None}),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
      "leaguePoints": True}, {"tier": "GOLD", "division": "II", "lp": None}),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
      "leaguePoints": "47"}, {"tier": "GOLD", "division": "II", "lp": None}),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "WOOD", "rank": "I",
      "leaguePoints": 1}, None),
    ({"queueType": "RANKED_SOLO_5x5", "tier": "<b>GOLD</b>", "rank": "I",
      "leaguePoints": 1}, None),
    ({"queueType": "RANKED_SOLO_5x5", "tier": None}, None),
    ({"queueType": "RANKED_TFT", "tier": "GOLD", "rank": "I"}, None),
])
def test_solo_rank_shape(entry, want):
    assert PM._solo_rank([entry]) == want


@pytest.mark.parametrize("entries", [None, {}, "x", [None, 3, "s"], []])
def test_solo_rank_junk_list(entries):
    assert PM._solo_rank(entries) is None
