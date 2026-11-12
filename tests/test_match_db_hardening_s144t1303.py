"""
tests/test_match_db_hardening_s144t1303.py - s144 true-audit cycle 389.

core/match_db.py, five defects found by probe (S144-T-1303..1307):

1303 `_as_int` / `_as_float` let OverflowError escape: `int(float("inf"))`,
     `int(float("1e400"))` and `float(10**400)` raise OverflowError, which
     neither helper caught. `_insert_sql` runs the coercion OUTSIDE the
     try in save_match, and upsert_by_game_id coerces game_id outside its
     try, so one infinite stat RAISED out of two methods documented as
     never raising. An int past SQLite's 64-bit range was kept and the whole
     row was lost at bind time ("Python int too large").
1304 `_as_float` kept NaN and +-inf. SQLite stores a NaN REAL as NULL, and
     get_mode_stats then raised TypeError (int + None) for that mode; an
     infinite gold_per_min made `round()` raise OverflowError there too.
1305 save_match / upsert_by_game_id raised on a non-mapping record
     (AttributeError) and save_match raised on a list column holding a
     value json cannot encode (TypeError) - both outside the try.
1306 a save_match INSERT that failed after Python's implicit BEGIN (for
     example a None mode hitting NOT NULL) left that thread's connection
     IN a transaction holding the write lock, so every other writer to
     match_history.db got "database is locked" until that thread wrote
     again.
1307 RM-233 clamped `get_recent`'s LIMIT, but get_best_comps,
     get_worst_comps, get_tft_streak and get_mode_stats still passed a
     negative limit straight to SQLite, which reads it as UNLIMITED.
"""

import math
import sqlite3
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import match_db  # noqa: E402
from core.match_db import MatchDB, coerce_numeric  # noqa: E402

_INT64_MAX = 2 ** 63 - 1


class _Base(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "match_history.db"
        self.db = MatchDB(self.path)
        self.addCleanup(self.db.close)

    def _count(self):
        conn = sqlite3.connect(str(self.path))
        try:
            return conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0]
        finally:
            conn.close()


class TestCoercionNeverOverflows(unittest.TestCase):
    """S144-T-1303 / 1304: the bind-time coercion is total and finite."""

    def test_int_columns_map_unrepresentable_values_to_zero(self):
        for bad in (float("inf"), float("-inf"), float("nan"), "1e400",
                    "-1e400", "inf", "nan", 10 ** 30, -(10 ** 30),
                    _INT64_MAX + 1, -_INT64_MAX - 2):
            with self.subTest(value=repr(bad)):
                self.assertEqual(coerce_numeric("kills", bad), 0)

    def test_int_columns_keep_the_64_bit_edges(self):
        self.assertEqual(coerce_numeric("game_id", _INT64_MAX), _INT64_MAX)
        self.assertEqual(coerce_numeric("game_id", -_INT64_MAX - 1),
                         -_INT64_MAX - 1)

    def test_real_columns_map_non_finite_values_to_zero(self):
        for bad in (float("inf"), float("-inf"), float("nan"), "1e400",
                    "inf", "-inf", "nan", 10 ** 400):
            with self.subTest(value=repr(bad)):
                out = coerce_numeric("cs_per_min", bad)
                self.assertIsInstance(out, float)
                self.assertEqual(out, 0.0)

    def test_valid_values_are_unchanged(self):
        self.assertEqual(coerce_numeric("kills", "7"), 7)
        self.assertEqual(coerce_numeric("kills", 7.9), 7)
        self.assertEqual(coerce_numeric("kills", "7.9"), 7)
        self.assertEqual(coerce_numeric("kills", None), 0)
        self.assertEqual(coerce_numeric("kills", ""), 0)
        self.assertEqual(coerce_numeric("cs_per_min", "6.5"), 6.5)
        self.assertEqual(coerce_numeric("cs_per_min", 1e300), 1e300)
        self.assertEqual(coerce_numeric("champion", "Ahri"), "Ahri")

    def test_helpers_never_raise_on_odd_objects(self):
        for bad in (object(), [], {}, b"\xff", "x" * 10000):
            with self.subTest(value=type(bad).__name__):
                self.assertEqual(match_db._as_int(bad), 0)
                self.assertEqual(match_db._as_float(bad), 0.0)


class TestSaveMatchNonFinite(_Base):
    """S144-T-1303 / 1304 at the method level."""

    def test_infinite_int_stat_saves_instead_of_raising(self):
        self.assertTrue(self.db.save_match({"mode": "SR", "kills": float("inf")}))
        self.assertEqual(self.db.get_recent("SR", 1)[0]["kills"], 0)

    def test_huge_int_stat_saves_instead_of_losing_the_row(self):
        self.assertTrue(self.db.save_match({"mode": "SR", "gold": 10 ** 30}))
        self.assertEqual(self._count(), 1)

    def test_nan_and_inf_reals_never_reach_disk(self):
        self.assertTrue(self.db.save_match({
            "mode": "SR", "kills": 3, "cs_per_min": float("nan"),
            "gold_per_min": float("inf"), "kp_pct": float("-inf"),
            "game_time_s": "1e400"}))
        row = self.db.get_recent("SR", 1)[0]
        for col in ("cs_per_min", "gold_per_min", "kp_pct", "game_time_s"):
            with self.subTest(col=col):
                self.assertIsNotNone(row[col])
                self.assertTrue(math.isfinite(row[col]))

    def test_get_mode_stats_survives_a_nan_save(self):
        self.db.save_match({"mode": "SR", "kills": 4, "cs_per_min": 7.0,
                            "gold_per_min": 400.0})
        self.db.save_match({"mode": "SR", "kills": 2,
                            "cs_per_min": float("nan"),
                            "gold_per_min": float("inf")})
        stats = self.db.get_mode_stats("SR")  # raised TypeError pre-fix
        self.assertEqual(stats["games"], 2)
        self.assertEqual(stats["avg_kills"], 3.0)

    def test_upsert_infinite_game_id_is_refused_not_raised(self):
        self.assertEqual(
            self.db.upsert_by_game_id({"mode": "TFT", "game_id": "1e400"}),
            "failed")
        self.assertEqual(
            self.db.upsert_by_game_id({"mode": "TFT", "game_id": float("inf")}),
            "failed")
        self.assertEqual(self._count(), 0)

    def test_upsert_infinite_stat_is_written_as_zero(self):
        self.assertEqual(self.db.upsert_by_game_id(
            {"mode": "TFT", "game_id": 11, "tft_placement": 3}), "inserted")
        self.assertEqual(self.db.upsert_by_game_id(
            {"mode": "TFT", "game_id": 11, "tft_placement": float("inf"),
             "game_time_s": float("nan")}), "updated")
        row = self.db.get_recent("TFT", 1)[0]
        self.assertEqual(row["tft_placement"], 0)
        self.assertEqual(row["game_time_s"], 0.0)


class TestNeverRaises(_Base):
    """S144-T-1305: both writers keep their documented never-raises contract."""

    def test_save_match_non_mapping_returns_false(self):
        for bad in (None, ["SR"], "SR", 5):
            with self.subTest(value=repr(bad)):
                self.assertFalse(self.db.save_match(bad))
        self.assertEqual(self._count(), 0)

    def test_upsert_non_mapping_returns_failed(self):
        for bad in (None, ["TFT"], "TFT", 5):
            with self.subTest(value=repr(bad)):
                self.assertEqual(self.db.upsert_by_game_id(bad), "failed")
        self.assertEqual(self._count(), 0)

    def test_save_match_unencodable_list_column_still_saves(self):
        self.assertTrue(self.db.save_match(
            {"mode": "TFT", "tft_placement": 2, "tft_units": [{1, 2}]}))
        row = self.db.get_recent("TFT", 1)[0]
        self.assertEqual(row["tft_placement"], 2)
        self.assertTrue(row["tft_units"].startswith("["))

    def test_save_match_circular_raw_data_still_saves(self):
        data = {"mode": "SR", "kills": 1}
        data["self"] = data
        self.assertTrue(self.db.save_match(data))
        self.assertEqual(self.db.get_recent("SR", 1)[0]["kills"], 1)

    def test_upsert_unencodable_list_column_does_not_raise(self):
        self.assertEqual(self.db.upsert_by_game_id(
            {"mode": "TFT", "game_id": 5, "tft_units": [{1, 2}]}), "inserted")
        self.assertEqual(self.db.upsert_by_game_id(
            {"mode": "TFT", "game_id": 5, "tft_traits": [{3}]}), "updated")

    def test_list_columns_still_store_plain_json(self):
        self.assertTrue(self.db.save_match(
            {"mode": "TFT", "tft_units": ["Ahri", "Zed"]}))
        self.assertEqual(self.db.get_recent("TFT", 1)[0]["tft_units"],
                         '["Ahri", "Zed"]')


class TestFailedSaveReleasesTheWriteLock(_Base):
    """S144-T-1306: a failed INSERT rolls back instead of holding the lock."""

    def test_failed_save_leaves_no_open_transaction(self):
        self.assertFalse(self.db.save_match({"mode": None}))
        self.assertFalse(self.db._conn().in_transaction)

    def test_other_writer_is_not_blocked_after_a_failed_save(self):
        self.assertFalse(self.db.save_match({"mode": None}))
        other = sqlite3.connect(str(self.path), timeout=0.2)
        try:
            with other:
                other.execute(
                    "INSERT INTO matches (timestamp, mode) VALUES ('t', 'SR')")
        finally:
            other.close()
        self.assertEqual(self._count(), 1)

    def test_next_save_on_same_thread_is_its_own_transaction(self):
        self.assertFalse(self.db.save_match({"mode": None}))
        self.assertTrue(self.db.save_match({"mode": "SR"}))
        self.assertEqual(self._count(), 1)


class TestReadLimitsAreClamped(_Base):
    """S144-T-1307: LIMIT n returns at most n rows on every read method."""

    def setUp(self):
        super().setUp()
        for i in range(6):
            self.db.save_match({
                "mode": "TFT", "tft_comp": f"C{i % 3}", "tft_placement": 1 + i,
                "timestamp": f"2026-11-0{i + 1} 12:00:00"})

    def test_negative_limits_return_nothing(self):
        self.assertEqual(self.db.get_best_comps(min_games=1, limit=-1), [])
        self.assertEqual(self.db.get_worst_comps(min_games=1, limit=-1), [])
        self.assertEqual(self.db.get_tft_streak(limit=-1), {})
        self.assertEqual(self.db.get_mode_stats("TFT", limit=-1), {})

    def test_positive_limits_still_bound_the_result(self):
        self.assertEqual(len(self.db.get_best_comps(min_games=1, limit=2)), 2)
        self.assertEqual(len(self.db.get_worst_comps(min_games=1, limit=1)), 1)
        self.assertEqual(self.db.get_tft_streak(limit=4)["last_n"], 4)
        self.assertEqual(self.db.get_mode_stats("TFT", limit=5)["games"], 5)

    def test_defaults_and_numeric_strings_still_work(self):
        self.assertEqual(len(self.db.get_best_comps()), 3)
        self.assertEqual(len(self.db.get_worst_comps()), 3)
        self.assertEqual(self.db.get_tft_streak()["last_n"], 6)
        self.assertEqual(self.db.get_mode_stats("TFT", "3")["games"], 3)
        self.assertEqual(len(self.db.get_best_comps("2", "2")), 2)

    def test_junk_limit_is_zero_rows_not_a_crash(self):
        self.assertEqual(self.db.get_best_comps(limit="abc"), [])
        self.assertEqual(self.db.get_mode_stats("TFT", limit=None), {})


if __name__ == "__main__":
    unittest.main()
