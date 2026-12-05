"""s144 true-audit cycle 617: dashboard/_party_mains.py second pass.

The S144-R-26 (a) party-row rank merge (and the S144-U-471 "Unranked only on
League-V4's word" rule) landed after the cycle-120 audit, so this pass reads
the rank half and the refresh scheduler against the same trust boundary.

  S144-T-2542  a League-V4 list holding a non-dict entry, an entry with no
               str queueType, or a non-ASCII queueType was read as "no solo
               entry", so the party row claimed Unranked from a body that said
               nothing about the player's rank. Unranked is now claimed only
               for a well-formed list (every entry a dict naming its queue in
               ASCII) with no solo entry.
  S144-T-2543  str.upper() maps non-ASCII letters onto ASCII ones (dotless i
               -> I, long s -> S), and strip() eats non-ASCII padding, so a
               junk tier, division or queueType read as a real one. Each now
               has to be ASCII before it is normalised.
  S144-T-2544  only a rate-limited refresh retried on the short cadence; a
               member dropped by a transient Riot "error" outcome (network,
               5xx, unparsable body) was held absent for the full 5-min TTL.
  S144-T-2545  every new member-set spawned its own refresh thread with no
               bound, so a lobby whose members change on every poll fanned
               out a new thread (up to 30 Riot calls) per poll. At most
               _MAX_IN_FLIGHT refreshes run at once; the next poll retries.
  S144-T-2546  two members with one normalised identity got the SAME rank
               dict in one returned lobby, so a caller editing one edited both.

No network and no real threads. Every name is synthetic (RM-906).
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import core.riot_api as RA  # noqa: E402
import dashboard._party_mains as PM  # noqa: E402

_SOLO = {"queueType": "RANKED_SOLO_5x5", "tier": "GOLD", "rank": "II",
         "leaguePoints": 12}
_FLEX = {"queueType": "RANKED_FLEX_SR", "tier": "PLATINUM", "rank": "I",
         "leaguePoints": 3}
_IDENT = ("Alpha", "NA1")
_NORM = "alpha#na1"


@pytest.fixture(autouse=True)
def _reset():
    PM._reset_cache_for_tests()
    yield
    PM._reset_cache_for_tests()


class _RankApi:
    """A riot_api stand-in whose get_summoner_rank answers ``entries``."""

    def __init__(self, entries):
        self.entries = entries

    def get_summoner_rank(self, puuid, region="na1"):
        return self.entries


def _stored(entries) -> dict:
    ranks: dict = {}
    PM._store_rank(_RankApi(entries), "P-Alpha", _IDENT, "na1", ranks)
    return ranks


def _member(game, tag, *, is_self=False):
    return {"riot_id": f"{game}#{tag}", "game_name": game, "tag_line": tag,
            "summoner_name": game, "is_self": is_self}


# -- characterization (green before and after) --------------------------------

@pytest.mark.parametrize("entries", [[], [_FLEX]])
def test_well_formed_list_without_solo_is_unranked(entries):
    assert _stored(entries) == {_NORM: PM.UNRANKED_RANK}


def test_solo_entry_is_stored():
    assert _stored([_FLEX, _SOLO]) == {
        _NORM: {"tier": "GOLD", "division": "II", "lp": 12}}


@pytest.mark.parametrize("entries", [None, {"entries": []}, "x"])
def test_non_list_answer_claims_nothing(entries):
    assert _stored(entries) == {}


def test_padded_ascii_values_still_read():
    entry = {"queueType": " ranked_solo_5x5 ", "tier": " gold ",
             "rank": " ii ", "leaguePoints": 1}
    assert PM._solo_rank([entry]) == {"tier": "GOLD", "division": "II",
                                      "lp": 1}


# -- S144-T-2542: Unranked only from a well-formed League-V4 list --------------

@pytest.mark.parametrize("entries", [
    [42],
    [None],
    ["RANKED_SOLO_5x5"],
    [{"tier": "GOLD", "rank": "I"}],
    [{"queueType": 5, "tier": "GOLD"}],
    [{"queueType": None}],
    [_FLEX, 42],
    [_FLEX, {"tier": "DIAMOND"}],
])
def test_malformed_list_never_claims_unranked(entries):
    assert _stored(entries) == {}


# -- S144-T-2543: non-ASCII never normalises onto a real value -----------------

@pytest.mark.parametrize("tier", [
    "\u017fILVER",          # long s upper-cases to S
    "\u0131RON",            # dotless i upper-cases to I
    "\u3000GOLD",           # ideographic space is stripped by str.strip()
    "GOLD\u2003",
])
def test_non_ascii_tier_is_not_a_tier(tier):
    entry = dict(_SOLO, tier=tier)
    assert PM._solo_rank([entry]) is None
    # A solo entry was present, so no Unranked claim either.
    assert _stored([entry]) == {}


@pytest.mark.parametrize("division", ["\u0131\u0131", "\u0131V", "\u3000II"])
def test_non_ascii_division_is_unknown(division):
    rank = PM._solo_rank([dict(_SOLO, rank=division)])
    assert rank == {"tier": "GOLD", "division": None, "lp": 12}


@pytest.mark.parametrize("queue", [
    "RANKED_\u017fOLO_5x5",
    "\u3000RANKED_SOLO_5x5",
])
def test_non_ascii_queue_is_neither_solo_nor_unranked(queue):
    entry = dict(_SOLO, queueType=queue)
    assert PM._solo_rank([entry]) is None
    assert PM._has_solo_entry([entry]) is False
    assert _stored([entry]) == {}


# -- S144-T-2544: a transient error retries on the short cadence ---------------

def _refresh_with(monkeypatch, outcome):
    members = [_member("Me", "NA1", is_self=True), _member("Alpha", "NA1"),
               _member("Beta", "NA1")]

    def _build(m, **k):
        if outcome is not None:
            RA._record_outcome(outcome)
        return [{"name": "Jinx"}]

    monkeypatch.setattr(PM, "build_party_mains", _build)
    PM._refresh(members, PM._member_key(members), PM._DEFAULT_REGION)
    return PM._cache["ttl"]


@pytest.mark.parametrize("outcome", [None, "ok", "not_found"])
def test_clean_partial_result_keeps_full_ttl(monkeypatch, outcome):
    assert _refresh_with(monkeypatch, outcome) == PM._TTL_S


@pytest.mark.parametrize("outcome", ["429", "rate_limited", "error"])
def test_dropped_member_retries_soon(monkeypatch, outcome):
    assert _refresh_with(monkeypatch, outcome) == PM._EMPTY_RETRY_S


# -- S144-T-2545: in-flight refreshes are bounded -------------------------------

class _ThreadRecorder:
    started: list = []

    def __init__(self, *, target=None, args=(), daemon=None, name=None):
        self.args = args

    def start(self):
        _ThreadRecorder.started.append(self.args)


def _lobby(i):
    return [_member("Me", "NA1", is_self=True), _member(f"Mate{i}", "NA1")]


def test_refresh_threads_are_capped_and_the_next_poll_retries(monkeypatch):
    _ThreadRecorder.started = []
    monkeypatch.setattr(PM.threading, "Thread", _ThreadRecorder)
    lobbies = [_lobby(i) for i in range(PM._MAX_IN_FLIGHT + 3)]
    for members in lobbies:
        PM.enrich_party_mains({"lobby": {"members": members}})
    assert len(_ThreadRecorder.started) == PM._MAX_IN_FLIGHT
    assert len(PM._refreshing) == PM._MAX_IN_FLIGHT
    # One finishes: the newest lobby's next poll starts its refresh.
    monkeypatch.setattr(PM, "build_party_mains", lambda m, **k: [])
    PM._refresh(*_ThreadRecorder.started[0])
    PM.enrich_party_mains({"lobby": {"members": lobbies[-1]}})
    assert len(_ThreadRecorder.started) == PM._MAX_IN_FLIGHT + 1
    assert _ThreadRecorder.started[-1][1] == PM._member_key(lobbies[-1])


def test_cap_never_blocks_a_key_already_in_flight(monkeypatch):
    _ThreadRecorder.started = []
    monkeypatch.setattr(PM.threading, "Thread", _ThreadRecorder)
    members = _lobby(0)
    for _ in range(5):
        PM.enrich_party_mains({"lobby": {"members": members}})
    assert len(_ThreadRecorder.started) == 1


# -- S144-T-2546: each merged member owns its rank dict ------------------------

def test_duplicate_identity_members_get_separate_rank_dicts(monkeypatch):
    monkeypatch.setattr(PM, "_maybe_trigger", lambda *a, **k: None)
    members = [_member("Me", "NA1", is_self=True), _member("Alpha", "NA1"),
               _member("ALPHA", "na1")]
    key = PM._member_key(members)
    with PM._lock:
        PM._cache.update(key=key, data=[], ranks={_NORM: dict(PM.UNRANKED_RANK)})
    out = PM.enrich_party_mains({"lobby": {"members": members}})
    a, b = out["lobby"]["members"][1], out["lobby"]["members"][2]
    assert a["rank"] == b["rank"] == PM.UNRANKED_RANK
    assert a["rank"] is not b["rank"]
    a["rank"]["tier"] = "EDITED"
    assert b["rank"]["tier"] is None
