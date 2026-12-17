"""S144-T-2600..2603: second true-audit pass of core/lcu_mastery.py.

First pass: S144-T-744 (fb2fa64b50, tests/test_lcu_mastery_hardening_s144.py).
Each class pins one finding measured on HEAD by calling the real code:

- S144-T-2600: the PUUID alphabet admits the literal "local-player", so
  ``mastery_route("local-player")`` built the LOCAL player's own mastery route
  and ``top_masteries`` answered the operator's rows as another player's;
- S144-T-2601: the boundary dispatched to a caller's str / int subclass - a
  ``strip`` override reached the URL (measured route
  ``/lol-champion-mastery/v1/../../lol-login/v1/session/champion-mastery``),
  a ``strip`` or ``__lt__`` that raises escaped ``top_masteries`` despite its
  "returns [] on any fault" contract, and an ``__int__`` override made
  ``_clean_count`` return -2 (outside its documented [1, MAX_COUNT]) so a
  valid count of 5 was refused and logged as an LCU failure;
- S144-T-2602: rows tied on points kept PAYLOAD order, so the same rows in
  another order named a different top champion (the top route and the
  full-list fallback could disagree), and a duplicate champion tied on points
  kept whichever row came first rather than the higher level;
- S144-T-2603: ``lcu_mastery_enabled`` said "False only when ... =0" while
  false / no / off also disable it.
"""

import itertools
import logging

import pytest

from core import lcu_mastery


class _FakeLcu:
    def __init__(self, responses=None):
        self.responses = responses or {}
        self.calls = []

    def __call__(self, method, endpoint):
        self.calls.append((method, endpoint))
        return self.responses.get((method, endpoint))


def _rows(*triples):
    return [
        {"championId": c, "championLevel": lvl, "championPoints": pts}
        for c, lvl, pts in triples
    ]


class TestLocalPlayerIsNotAPuuid:
    @pytest.mark.parametrize(
        "puuid", ["local-player", "LOCAL-PLAYER", "Local-Player", " local-player "]
    )
    def test_routes_refuse_the_local_player_segment(self, puuid):
        with pytest.raises(ValueError, match="not a PUUID"):
            lcu_mastery.mastery_route(puuid)
        with pytest.raises(ValueError, match="not a PUUID"):
            lcu_mastery.top_route(puuid, 1)

    def test_top_masteries_never_reads_the_operators_own_rows(self):
        lcu = _FakeLcu({
            ("GET", "/lol-champion-mastery/v1/local-player/champion-mastery"):
                _rows((51, 7, 900)),
        })
        assert lcu_mastery.top_masteries(lcu, "local-player", count=1) == []
        assert lcu.calls == []

    @pytest.mark.parametrize("puuid", ["local-players", "xlocal-player", "local_player"])
    def test_a_near_miss_is_still_a_puuid(self, puuid):
        assert lcu_mastery.mastery_route(puuid) == (
            f"/lol-champion-mastery/v1/{puuid}/champion-mastery"
        )


class _StripToTraversal(str):
    __slots__ = ()

    def strip(self, *_args):
        return self

    def __format__(self, _spec):
        return "../../lol-login/v1/session"


class _StripRaises(str):
    __slots__ = ()

    def strip(self, *_args):
        raise RuntimeError("strip")


class _LtRaises(int):
    def __lt__(self, _other):
        raise RuntimeError("lt")


class _IntLies(int):
    def __int__(self):
        return -2


class TestSubclassesNeverDriveTheBoundary:
    def test_a_strip_override_never_reaches_the_url(self):
        route = lcu_mastery.mastery_route(_StripToTraversal("PU"))
        assert route == "/lol-champion-mastery/v1/PU/champion-mastery"
        assert type(lcu_mastery._clean_puuid(_StripToTraversal("PU"))) is str

    def test_a_raising_strip_cannot_escape_top_masteries(self):
        lcu = _FakeLcu({("GET", lcu_mastery.top_route("PU", 1)): _rows((51, 5, 9))})
        got = lcu_mastery.top_masteries(lcu, _StripRaises(" PU "), count=1)
        assert [r["champion_id"] for r in got] == [51]

    def test_a_raising_compare_cannot_escape_top_masteries(self):
        lcu = _FakeLcu({("GET", lcu_mastery.top_route("PU", 3)): _rows((51, 5, 9))})
        got = lcu_mastery.top_masteries(lcu, "PU", count=_LtRaises(3))
        assert [r["champion_id"] for r in got] == [51]

    def test_an_int_override_cannot_change_the_count(self):
        assert lcu_mastery._clean_count(_IntLies(5)) == 5
        assert type(lcu_mastery._clean_count(_IntLies(5))) is int
        assert lcu_mastery.top_route("PU", _IntLies(5)).endswith("?count=5")

    def test_a_valid_subclass_count_is_not_logged_as_an_lcu_failure(self, caplog):
        lcu = _FakeLcu({("GET", lcu_mastery.top_route("PU", 5)): _rows((51, 5, 9))})
        with caplog.at_level(logging.DEBUG, logger=lcu_mastery.__name__):
            got = lcu_mastery.top_masteries(lcu, "PU", count=_IntLies(5))
        assert [r["champion_id"] for r in got] == [51]
        assert caplog.records == []

    def test_a_str_subclass_count_never_runs_its_own_strip(self):
        assert lcu_mastery._clean_count(_StripRaises(" 3 ")) == 3
        lcu = _FakeLcu({("GET", lcu_mastery.top_route("PU", 3)): _rows((51, 5, 9))})
        got = lcu_mastery.top_masteries(lcu, "PU", count=_StripRaises("3"))
        assert [r["champion_id"] for r in got] == [51]

    @pytest.mark.parametrize("count", [_IntLies(0), _IntLies(-4)])
    def test_a_non_positive_subclass_count_is_still_refused(self, count):
        assert lcu_mastery._clean_count(count) is None


class TestTieOrderIsDeterministic:
    def test_a_points_tie_names_the_same_top_champion_in_any_order(self):
        rows = _rows((7, 5, 100), (3, 5, 100), (12, 5, 100))
        firsts = {
            lcu_mastery.normalize(list(p))[0]["champion_id"]
            for p in itertools.permutations(rows)
        }
        assert firsts == {3}

    def test_a_points_tie_ranks_the_higher_level_first(self):
        got = lcu_mastery.normalize(_rows((3, 4, 100), (7, 6, 100)))
        assert [r["champion_id"] for r in got] == [7, 3]

    def test_every_permutation_normalizes_identically(self):
        rows = _rows((7, 5, 100), (3, 5, 100), (9, 2, 0), (4, 2, 0), (8, 7, 900))
        outs = {
            repr(lcu_mastery.normalize(list(p))) for p in itertools.permutations(rows)
        }
        assert len(outs) == 1

    def test_a_duplicate_tied_on_points_keeps_the_higher_level(self):
        for order in ([(22, 3, 50), (22, 7, 50)], [(22, 7, 50), (22, 3, 50)]):
            assert lcu_mastery.normalize(_rows(*order)) == [
                {"champion_id": 22, "level": 7, "points": 50}
            ]

    def test_top_route_and_fallback_agree_on_a_tie(self):
        rows = _rows((7, 5, 100), (3, 5, 100))
        fast = _FakeLcu({("GET", lcu_mastery.top_route("PU", 1)): rows})
        slow = _FakeLcu({("GET", lcu_mastery.mastery_route("PU")): rows[::-1]})
        assert lcu_mastery.top_masteries(fast, "PU", count=1) == (
            lcu_mastery.top_masteries(slow, "PU", count=1)
        )


class TestKillSwitchDocstring:
    def test_docstring_names_every_disabling_value(self):
        doc = lcu_mastery.lcu_mastery_enabled.__doc__
        for value in ("0", "false", "no", "off"):
            assert value in doc

    @pytest.mark.parametrize("value", ["FALSE", " Off ", "No"])
    def test_disabling_values_are_case_and_padding_insensitive(self, monkeypatch, value):
        monkeypatch.setenv("RC_LCU_MASTERY", value)
        assert lcu_mastery.lcu_mastery_enabled() is False
