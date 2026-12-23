"""Second lane-8 pass over ``core/riot_api_cache.py`` (S144-T-2697..2701).

The first pass (lane 8 cycle 5, LEDGER item 1182) fixed the vanished-file
no-op and three untrue docstrings. This pass is input validation and the
soft-fail contract: the module docstring promises that "any DB error is
caught + logged at WARNING; callers get None back", and ``evict_to_cap``
promises it "never raises". Measured on the code before this pass:

    set_ttl(k, v, float("inf"))      -> RAISED OverflowError
    set_ttl(k, v, 10**20)            -> RAISED OverflowError (sqlite bind)
    set_immutable(2**70, v)          -> RAISED OverflowError (sqlite bind)
    set_immutable(None, v) twice     -> True, True - two unreadable NULL-key
                                        rows (a non-INTEGER SQLite PRIMARY
                                        KEY admits NULL, and NULL != NULL, so
                                        INSERT OR REPLACE never replaces)
    set_immutable("L", [1, 2])       -> True; get_immutable("L") -> [1, 2]
                                        although both are typed dict, and a
                                        scalar / null payload was stored in
                                        either table and handed back
    get_ttl on a non-integer expires_at -> RAISED TypeError
    plan_eviction(None)              -> RAISED TypeError
    evict_to_cap(nan / inf / "x")    -> RAISED ValueError / OverflowError
    evict_to_cap(True, confirm=TOKEN) -> a 1-byte cap: evicts every row

Before the fix 40 of this file's first 54 cases were red; the rest are
positive controls or junk the old code already absorbed (a NaN TTL, a tuple
key). The TTL table legitimately holds a JSON ARRAY:
``core.riot_api.get_top_champion_masteries`` caches a bare list there, which
``tests/fu02_team_context/test_riot_api.py`` pins - a first draft of this fix
that refused lists broke it.
"""
from __future__ import annotations

import logging
import sqlite3
from contextlib import closing, contextmanager

import pytest

from core import riot_api_cache
from core.riot_api_cache import EVICT_CONFIRM_TOKEN, RiotApiCache


@pytest.fixture
def cache(tmp_path):
    return RiotApiCache(db_path=tmp_path / "c.db")


@contextmanager
def _raw(cache):
    """A second connection: commits like sqlite3's own block, and closes too."""
    with closing(sqlite3.connect(str(cache._db_path))) as con, con:
        yield con


# -- S144-T-2697: set_ttl never raises on a junk or huge TTL ---------------

class TestTtlSeconds:
    @pytest.mark.parametrize("ttl", [float("inf"), float("-inf"), float("nan"),
                                     None, "300", object(), True, False])
    def test_junk_ttl_is_refused_not_raised(self, cache, ttl):
        assert cache.set_ttl("k", {"v": 1}, ttl) is False
        assert cache.get_ttl("k") is None

    def test_huge_finite_ttl_is_clamped_not_raised(self, cache):
        assert cache.set_ttl("k", {"v": 1}, 10**20) is True
        assert cache.get_ttl("k") == {"v": 1}
        with _raw(cache) as con:
            exp, fetched = con.execute(
                "SELECT expires_at, fetched_at FROM cache_ttl").fetchone()
        assert exp - fetched == riot_api_cache._MAX_TTL_S

    def test_float_ttl_still_works(self, cache):
        assert cache.set_ttl("k", {"v": 1}, 300.7) is True
        assert cache.get_ttl("k") == {"v": 1}

    def test_negative_ttl_still_clamps_to_zero(self, cache):
        """Positive control - the old max(0, ...) floor is kept."""
        assert cache.set_ttl("k", {"v": 1}, -5) is True
        assert cache.get_ttl("k") is None


# -- S144-T-2698: keys must be non-empty str -------------------------------

class TestKeyValidation:
    @pytest.mark.parametrize("key", [None, "", 2**70, 7, b"k", ("a",)])
    def test_junk_key_set_is_refused(self, cache, key):
        assert cache.set_immutable(key, {"v": 1}) is False
        assert cache.set_ttl(key, {"v": 1}, 300) is False

    @pytest.mark.parametrize("key", [None, "", 2**70, 7, b"k"])
    def test_junk_key_get_is_a_miss_not_a_raise(self, cache, key):
        assert cache.get_immutable(key) is None
        assert cache.get_ttl(key) is None

    def test_null_key_rows_are_never_written(self, cache):
        cache.set_immutable(None, {"v": 1})
        cache.set_immutable(None, {"v": 1})
        cache.set_immutable("ok", {"v": 1})
        with _raw(cache) as con:
            nulls = con.execute(
                "SELECT COUNT(*) FROM cache_immutable WHERE key IS NULL"
            ).fetchone()[0]
        assert nulls == 0

    def test_already_written_null_key_rows_are_purged_at_schema_init(
            self, tmp_path):
        """Backfill: rows an older build left behind are removed once."""
        first = RiotApiCache(db_path=tmp_path / "c.db")
        assert first.set_immutable("keep", {"v": 1}) is True
        with _raw(first) as con:
            con.execute("INSERT INTO cache_immutable VALUES (NULL, '{}', 0)")
            con.execute("INSERT INTO cache_immutable VALUES (NULL, '{}', 0)")
            con.execute("INSERT INTO cache_ttl VALUES (NULL, '{}', 0, 9)")
        fresh = RiotApiCache(db_path=tmp_path / "c.db")
        assert fresh.get_immutable("keep") == {"v": 1}
        with _raw(fresh) as con:
            imm = con.execute("SELECT COUNT(*) FROM cache_immutable "
                              "WHERE key IS NULL").fetchone()[0]
            ttl = con.execute("SELECT COUNT(*) FROM cache_ttl "
                              "WHERE key IS NULL").fetchone()[0]
            kept = con.execute("SELECT COUNT(*) FROM cache_immutable "
                               "WHERE key = 'keep'").fetchone()[0]
        assert (imm, ttl, kept) == (0, 0, 1)


# -- S144-T-2699: the dict contract on both sides --------------------------

class TestPayloadKind:
    @pytest.mark.parametrize("value", [[1, 2], 5, "s", None, True])
    def test_immutable_takes_only_an_object(self, cache, value):
        assert cache.set_immutable("k", value) is False
        assert cache.get_immutable("k") is None

    @pytest.mark.parametrize("value", [5, "s", None, True, 1.5])
    def test_ttl_refuses_a_scalar_or_null(self, cache, value):
        assert cache.set_ttl("t", value, 300) is False
        assert cache.get_ttl("t") is None

    def test_ttl_still_takes_a_list(self, cache):
        """Positive control - get_top_champion_masteries caches a list."""
        rows = [{"championId": 1}, {"championId": 2}]
        assert cache.set_ttl("t", rows, 300) is True
        assert cache.get_ttl("t") == rows

    @pytest.mark.parametrize("stored", ["[1, 2]", "5", "null", '"s"'])
    def test_stored_non_object_immutable_row_reads_as_a_miss(
            self, cache, stored):
        assert cache.set_immutable("seed", {"v": 1}) is True
        with _raw(cache) as con:
            con.execute("INSERT INTO cache_immutable VALUES ('k', ?, 0)",
                        (stored,))
        assert cache.get_immutable("k") is None

    @pytest.mark.parametrize("stored", ["5", "null", '"s"', "true"])
    def test_stored_scalar_ttl_row_reads_as_a_miss(self, cache, stored):
        assert cache.set_ttl("seed", {"v": 1}, 300) is True
        with _raw(cache) as con:
            con.execute("INSERT INTO cache_ttl VALUES ('t', ?, 0, ?)",
                        (stored, 2**40))
        assert cache.get_ttl("t") is None

    def test_a_miss_on_a_bad_row_heals_on_the_next_write(self, cache):
        """Backfill: INSERT OR REPLACE overwrites the bad row in place."""
        assert cache.set_immutable("seed", {"v": 1}) is True
        with _raw(cache) as con:
            con.execute("INSERT INTO cache_immutable VALUES ('k', '[1]', 0)")
        assert cache.get_immutable("k") is None
        assert cache.set_immutable("k", {"v": 2}) is True
        assert cache.get_immutable("k") == {"v": 2}


# -- S144-T-2700: a junk expires_at row is a miss, not a raise -------------

class TestJunkTtlRow:
    @pytest.mark.parametrize("exp", ["abc", None, 1.5e300, b"x"])
    def test_non_integer_expiry_reads_as_a_miss(self, cache, exp):
        assert cache.set_ttl("seed", {"v": 1}, 300) is True
        with _raw(cache) as con:
            con.execute("DROP TABLE cache_ttl")
            con.execute("CREATE TABLE cache_ttl (key TEXT PRIMARY KEY, "
                        "response_json TEXT, fetched_at INTEGER, "
                        "expires_at)")
            con.execute("INSERT INTO cache_ttl VALUES ('J', '{}', 0, ?)",
                        (exp,))
        assert cache.get_ttl("J") is None


# -- S144-T-2701: the eviction cap is validated ----------------------------

class TestEvictionCap:
    def _fill(self, cache):
        for i in range(5):
            assert cache.set_immutable(f"match:v5:NA1_{i}",
                                       {"pad": "x" * 200}) is True

    @pytest.mark.parametrize("cap", [None, "x", "100", float("nan"),
                                     float("inf"), True, False, object()])
    def test_plan_eviction_refuses_a_junk_cap_with_value_error(
            self, cache, cap):
        with pytest.raises(ValueError, match="eviction cap must be"):
            cache.plan_eviction(cap)

    @pytest.mark.parametrize("cap", [None, "x", float("nan"), float("inf"),
                                     True, False])
    def test_evict_to_cap_never_raises_and_deletes_nothing_on_junk(
            self, cache, cap):
        self._fill(cache)
        out = cache.evict_to_cap(cap, confirm=EVICT_CONFIRM_TOKEN)
        assert out["applied"] is False
        assert out["deleted"] == 0
        assert out["keys"] == []
        assert out["errors"], "a refused cap must say why"
        with _raw(cache) as con:
            assert con.execute(
                "SELECT COUNT(*) FROM cache_immutable").fetchone()[0] == 5

    def test_float_cap_still_plans(self, cache):
        """Positive control - a finite float is a real cap."""
        self._fill(cache)
        plan = cache.plan_eviction(1.0)
        assert plan["over_cap"] is True
        assert plan["max_bytes"] == 1


# -- S144-T-2697 sibling: _connect releases the handle it opened ----------

class TestConnectReleasesOnPragmaFailure:
    def test_connection_is_closed_when_a_pragma_raises(
            self, cache, monkeypatch, caplog):
        closed = []

        class _Conn:
            def execute(self, sql, *a):
                raise sqlite3.DatabaseError("file is not a database")

            def close(self):
                closed.append(True)

        monkeypatch.setattr(riot_api_cache.sqlite3, "connect",
                            lambda *a, **k: _Conn())
        with caplog.at_level(logging.WARNING):
            assert cache.get_immutable("k") is None
        assert closed == [True]
