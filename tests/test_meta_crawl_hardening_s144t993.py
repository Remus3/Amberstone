"""True-audit hardening of core/meta_crawl.py (S144-T-993..1001).

The crawler walks a graph built from payloads RC did not author (the
service-gateway match history of ARBITRARY players), so every field it reads
off a game is untrusted. Each class below pins one finding of the s144 cycle
339 audit; every test failed against the pre-fix module unless its docstring
says it is a positive control.

  S144-T-993  a non-str, unhashable or non-path-segment participant puuid
              crashed the crawl (``not in visited`` on a list) or reached
              the fetcher; an unusable seed was fetched anyway.
  S144-T-994  an unhashable queueId / gameId / matchId / gameCreation raised
              TypeError out of record() and so out of crawl(), losing every
              game already folded in.
  S144-T-995  every game with no usable identity shared the key
              ("gameCreation", None): the first was counted, every later
              distinct one dropped as a "duplicate"; a blank gameId keyed
              every such game alike instead of falling back to matchId.
  S144-T-996  a bool or non-positive championId was credited (True is
              champion 1).
  S144-T-997  a truthy non-bool ``win`` ("false", 1) counted as a win.
  S144-T-998  a fetcher stream that raised MID-iteration, or a fetcher that
              returned a non-iterable, escaped crawl(); the fetch-failure
              log carried the exception text.
  S144-T-999  a junk cap (None, str, bool, float, inf, NaN) raised, silently
              crawled nothing, or - inf per-player - hung on an endless
              stream, against the docstring's "never to a hang".
  S144-T-1000 patch_label read non-ASCII digits, unbounded digit runs and
              non-str versions, kept leading zeros, and a target_patch given
              as a full version or padded never matched anything.
  S144-T-1001 the frontier kept a duplicate entry per sighting (and popped
              from the front of a list): a co-player seen in N games was
              queued N times.
"""

from __future__ import annotations

import itertools
import logging
import math
import tracemalloc

import pytest

from core import meta_crawl
from core.smoothed_rates import laplace_rate

# Arabic-Indic digits "16.14.1": a bare \d matches them, so they must be built
# here rather than typed (the source stays 7-bit ASCII).
_ARABIC_INDIC_VERSION = "".join(map(chr, (0x661, 0x666))) + "." + "".join(map(chr, (0x661, 0x664))) + ".1"


@pytest.fixture(autouse=True)
def _crawl_enabled(monkeypatch):
    monkeypatch.delenv("RC_META_CRAWL", raising=False)


def _game(game_id=1, queue_id=2400, version="16.14.1", participants=None, creation=1000):
    if participants is None:
        participants = [
            {"puuid": "p1", "championId": 22, "win": True},
            {"puuid": "p2", "championId": 51, "win": False},
        ]
    detail = {
        "queueId": queue_id,
        "gameVersion": version,
        "participants": participants,
    }
    if game_id is not None:
        detail["gameId"] = game_id
    if creation is not None:
        detail["gameCreation"] = creation
    return {"json": detail}


class _Fetcher:
    def __init__(self, by_puuid):
        self.by_puuid = by_puuid
        self.calls = []

    def __call__(self, puuid):
        self.calls.append(puuid)
        return self.by_puuid.get(puuid, [])


_TRIPWIRE = 5000


def _endless(sample):
    def _fetch(_puuid):
        for pulled, item in enumerate(itertools.repeat(sample)):
            if pulled >= _TRIPWIRE:
                raise AssertionError("crawl pulled the tripwire - unbounded stream")
            yield item

    return _fetch


class TestPuuidShape:
    """S144-T-993."""

    BAD = (["x"], {"a": 1}, 5, True, "", "   ", "a b", "x" * 129, "p/../q", "p\nq")

    def test_record_returns_only_usable_puuids(self):
        participants = [{"puuid": bad, "championId": 1, "win": True} for bad in self.BAD]
        participants.append({"puuid": "good-1_A", "championId": 2, "win": False})
        acc = meta_crawl.CrawlAccumulator()
        assert acc.record(_game(participants=participants)) == ["good-1_A"]

    def test_unhashable_co_player_does_not_crash_the_crawl(self):
        fetcher = _Fetcher({
            "seed": [_game(participants=[
                {"puuid": "seed", "championId": 1, "win": True},
                {"puuid": ["x"], "championId": 2, "win": False},
                {"puuid": "next", "championId": 3, "win": False},
            ])],
        })
        result = meta_crawl.crawl("seed", fetcher, max_games=50, max_players=10)
        assert result.total_games == 1
        assert fetcher.calls == ["seed", "next"]

    @pytest.mark.parametrize("seed", [None, ["x"], 5, "", "bad seed", "x" * 129])
    def test_unusable_seed_is_refused_without_a_fetch(self, seed):
        fetcher = _Fetcher({})
        writes = []
        result = meta_crawl.crawl(seed, fetcher, writer=writes.append)
        assert fetcher.calls == []
        assert writes == []
        assert result.total_games == 0
        assert result.visited_players == 0


class TestUnhashableIdentityFields:
    """S144-T-994. The True and 2400.0 queueId cases are positive controls
    (they were already uncounted, by set-membership luck)."""

    @pytest.mark.parametrize("queue_id", [[2400], {"q": 2400}, True, "2400", 2400.0])
    def test_junk_queue_id_is_not_counted_and_never_raises(self, queue_id):
        acc = meta_crawl.CrawlAccumulator()
        puuids = acc.record(_game(queue_id=queue_id))
        assert acc.total_games == 0
        assert set(puuids) == {"p1", "p2"}

    def test_unhashable_game_id_falls_back_to_creation(self):
        acc = meta_crawl.CrawlAccumulator()
        acc.record(_game(game_id=[7], creation=1000))
        acc.record(_game(game_id=[7], creation=1000))
        assert acc.total_games == 1

    @pytest.mark.parametrize(
        ("first_id", "second_id"),
        [(0, -1), ("x" * 129, "y" * 129), (False, True), (1.5, 2.5)],
    )
    def test_unusable_game_ids_fall_back_to_creation(self, first_id, second_id):
        """A non-positive, over-long, bool or float gameId is not an id: both
        games fall back to the shared creation stamp and count once."""
        acc = meta_crawl.CrawlAccumulator()
        acc.record(_game(game_id=first_id, creation=1000))
        acc.record(_game(game_id=second_id, creation=1000))
        assert acc.total_games == 1

    @pytest.mark.parametrize("creation", [{"t": 1}, [1], True, 1.5])
    def test_junk_creation_without_ids_is_not_counted(self, creation):
        acc = meta_crawl.CrawlAccumulator()
        puuids = acc.record(_game(game_id=None, creation=creation))
        assert acc.total_games == 0
        assert set(puuids) == {"p1", "p2"}

    def test_unhashable_field_mid_stream_keeps_the_crawl_alive(self):
        fetcher = _Fetcher({
            "seed": [
                _game(game_id=1),
                _game(game_id={"x": 1}, creation=[1]),
                _game(game_id=2),
            ],
        })
        result = meta_crawl.crawl("seed", fetcher, max_games=50, max_players=1)
        assert result.total_games == 2


class TestIdentityLessGames:
    """S144-T-995."""

    def test_identity_less_games_are_never_counted(self):
        acc = meta_crawl.CrawlAccumulator()
        first = acc.record(_game(game_id=None, creation=None))
        acc.record(_game(game_id=None, creation=None, participants=[
            {"puuid": "p9", "championId": 99, "win": True},
        ]))
        assert acc.total_games == 0
        assert acc.champion_stats() == {}
        assert set(first) == {"p1", "p2"}

    def test_blank_game_id_falls_back_to_match_id(self):
        """Two distinct games whose gameId is blank are keyed by matchId, so
        neither is mistaken for the other and a repeat still dedupes."""
        acc = meta_crawl.CrawlAccumulator()
        for match_id in ("NA1_7", "NA1_8", "NA1_7"):
            game = _game(game_id="   ", creation=None)
            game["json"]["matchId"] = match_id
            acc.record(game)
        assert acc.total_games == 2


class TestChampionId:
    """S144-T-996."""

    def test_only_positive_int_champion_ids_are_credited(self):
        participants = [
            {"puuid": f"p{n}", "championId": cid, "win": True}
            for n, cid in enumerate([True, False, 0, -5, "22", 22.0, None, 22])
        ]
        acc = meta_crawl.CrawlAccumulator()
        acc.record(_game(participants=participants))
        assert acc.champion_stats() == {22: {
            "games": 1, "wins": 1, "win_rate": pytest.approx(laplace_rate(1, 1)),
        }}


class TestWinFlag:
    """S144-T-997. ``None`` and ``True`` are positive controls."""

    @pytest.mark.parametrize("win", ["false", "False", "true", 1, "yes", [1], None])
    def test_only_json_true_is_a_win(self, win):
        acc = meta_crawl.CrawlAccumulator()
        acc.record(_game(participants=[{"puuid": "p1", "championId": 7, "win": win}]))
        assert acc.champion_stats()[7]["wins"] == 0

    def test_json_true_is_a_win(self):
        acc = meta_crawl.CrawlAccumulator()
        acc.record(_game(participants=[{"puuid": "p1", "championId": 7, "win": True}]))
        assert acc.champion_stats()[7]["wins"] == 1


class _Boom(RuntimeError):
    pass


class TestFetcherFaults:
    """S144-T-998."""

    def test_stream_raising_mid_iteration_keeps_folded_games(self, caplog):
        def _seed_stream():
            yield _game(game_id=1)
            yield _game(game_id=2)
            raise _Boom("sk-secret-token-in-the-message")  # rc-credential-scan: allow-fixture

        def fetcher(puuid):
            if puuid == "seed":
                return _seed_stream()
            return [_game(game_id=50, participants=[
                {"puuid": "p2", "championId": 51, "win": True},
            ])]

        writes = []
        with caplog.at_level(logging.DEBUG, logger="core.meta_crawl"):
            result = meta_crawl.crawl(
                "seed", fetcher, max_games=50, max_players=10, writer=writes.append
            )
        assert result.total_games == 3
        assert len(writes) == 1
        assert "sk-secret-token-in-the-message" not in caplog.text  # rc-credential-scan: allow-fixture
        assert "_Boom" in caplog.text
        assert any(r.levelno == logging.WARNING for r in caplog.records)

    def test_call_raising_logs_class_only(self, caplog):
        def fetcher(_puuid):
            raise _Boom("sk-secret-token-in-the-message")  # rc-credential-scan: allow-fixture

        with caplog.at_level(logging.DEBUG, logger="core.meta_crawl"):
            result = meta_crawl.crawl("seed", fetcher, max_players=1)
        assert result.visited_players == 1
        assert "sk-secret-token-in-the-message" not in caplog.text  # rc-credential-scan: allow-fixture
        assert "_Boom" in caplog.text

    @pytest.mark.parametrize("reply", [5, 1.5, True, object()])
    def test_non_iterable_reply_is_skipped(self, reply):
        def fetcher(puuid):
            if puuid == "seed":
                return reply
            return [_game(game_id=9)]

        result = meta_crawl.crawl("seed", fetcher, max_players=1)
        assert result.total_games == 0
        assert result.visited_players == 1


_JUNK_CAPS = [None, "10", True, False, 1.5, math.inf, math.nan, 10.0]


class TestCapValidation:
    """S144-T-999."""

    @pytest.mark.parametrize("cap_name", ["max_games", "max_players", "max_games_per_player"])
    @pytest.mark.parametrize("cap", _JUNK_CAPS)
    def test_junk_cap_is_refused_before_any_fetch(self, cap_name, cap):
        fetcher = _Fetcher({"seed": [_game()]})
        writes = []
        result = meta_crawl.crawl("seed", fetcher, writer=writes.append, **{cap_name: cap})
        assert fetcher.calls == []
        assert writes == []
        assert result.total_games == 0

    def test_infinite_per_player_cap_never_hangs(self):
        result = meta_crawl.crawl(
            "seed",
            _endless(_game(queue_id=420)),
            max_games=10,
            max_players=1,
            max_games_per_player=math.inf,
        )
        assert result.total_games == 0


class TestPatchLabel:
    """S144-T-1000. The padded, 1614, bytes and list rows are positive
    controls (already None or already right)."""

    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            (_ARABIC_INDIC_VERSION, None),
            ("1" * 50 + ".14", None),
            ("16." + "1" * 50, None),
            ("016.014.1", "16.14"),
            ("  16.14.1  ", "16.14"),
            (16.14, None),
            (1614, None),
            (b"16.14", None),
            (["16.14"], None),
        ],
    )
    def test_patch_label_hardened(self, raw, expected):
        assert meta_crawl.patch_label(raw) == expected

    @pytest.mark.parametrize("target", ["16.14.1", " 16.14 ", "016.14"])
    def test_full_or_padded_target_patch_still_matches(self, target):
        acc = meta_crawl.CrawlAccumulator(target_patch=target)
        acc.record(_game(game_id=1, version="16.14.3"))
        acc.record(_game(game_id=2, version="16.13.1"))
        assert acc.total_games == 1

    @pytest.mark.parametrize("target", ["junk", 16.14, ["16.14"]])
    def test_unparseable_target_patch_is_refused_by_crawl(self, target):
        fetcher = _Fetcher({"seed": [_game()]})
        result = meta_crawl.crawl("seed", fetcher, target_patch=target)
        assert fetcher.calls == []
        assert result.total_games == 0

    def test_unparseable_target_patch_counts_nothing_in_the_accumulator(self):
        """Positive control: fails closed, never open."""
        acc = meta_crawl.CrawlAccumulator(target_patch="junk")
        acc.record(_game(game_id=1, version="16.14.3"))
        assert acc.total_games == 0


class TestFrontierDedupe:
    """S144-T-1001."""

    def test_a_co_player_seen_many_times_is_queued_once(self):
        others = [f"q{n}" for n in range(9)]
        sample = _game(queue_id=420, participants=[
            {"puuid": p, "championId": 1, "win": False} for p in ["seed", *others]
        ])
        sightings = 20000

        def fetcher(_puuid):
            return itertools.repeat(sample, sightings)

        tracemalloc.start()
        try:
            meta_crawl.crawl(
                "seed",
                fetcher,
                max_games=10,
                max_players=1,
                max_games_per_player=sightings,
            )
            _current, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        # 9 co-players x 20000 sightings = 180000 queued references (about
        # 1.4 MB of list) before the fix; a deduped frontier holds 9.
        assert peak < 400_000

    def test_breadth_first_order_is_kept(self):
        """Positive control: the deque keeps the list's BFS order."""
        fetcher = _Fetcher({
            "seed": [_game(game_id=1, participants=[
                {"puuid": "seed", "championId": 1, "win": True},
                {"puuid": "a", "championId": 2, "win": True},
                {"puuid": "b", "championId": 3, "win": True},
            ])],
            "a": [_game(game_id=2, participants=[
                {"puuid": "a", "championId": 2, "win": True},
                {"puuid": "c", "championId": 4, "win": True},
                {"puuid": "b", "championId": 3, "win": True},
            ])],
        })
        meta_crawl.crawl("seed", fetcher, max_games=50, max_players=10)
        assert fetcher.calls == ["seed", "a", "b", "c"]
