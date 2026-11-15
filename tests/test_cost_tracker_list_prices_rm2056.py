"""RM-2056 (S144-R-14): the spend ledger prices Claude calls at list.

`core/cost_tracker.py` `MODEL_PRICING` priced `claude-haiku-4-5-20251001` at
0.80 / 4.00 USD per MTok (the list price is 1.00 / 5.00, so every Haiku cost
RC recorded was 20 pct low), had no row for the undated alias
`claude-haiku-4-5` (it fell through to `DEFAULT_PRICING` 3.00 / 15.0, 3x
over), and gave `claude-sonnet-5-5` a cache-read multiplier of 0.10 where
the list hit price is 0.10 / MTok on a 2.00 input, i.e. 0.05x.

List prices pinned here (Anthropic pricing, as recorded in the row and in the
claude-api model table): Haiku 4.5 input 1.00, output 5.00, cache hit 0.10
(0.10x); Sonnet 5.5 input 2.00, hit 0.10 (0.05x); Opus 5.5 input 4.00, hit
0.20 (0.05x).

`tools/repair_spend_ledger.py` derives its leak fingerprint from the same
table. The historical leak buckets were booked at the old Haiku price, so the
tool must still recognise a bucket at 0.000088 USD per 10-in / 20-out call
(and subtract the bucket's own recorded USD), as well as one at today's
0.00011.
"""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

from core import cost_tracker  # noqa: E402
from tools import repair_spend_ledger as rsl  # noqa: E402

HAIKU = "claude-haiku-4-5-20251001"
HAIKU_ALIAS = "claude-haiku-4-5"

# One synthetic leak call (10 in + 20 out) at each Haiku 4.5 price.
LIST_SYNTH_USD = 0.00011    # 10 * 1.00 / 1e6 + 20 * 5.00 / 1e6
LEGACY_SYNTH_USD = 0.000088  # 10 * 0.80 / 1e6 + 20 * 4.00 / 1e6


class ListPriceRows(unittest.TestCase):

    def test_haiku_4_5_dated_id_is_at_list(self):
        row = cost_tracker.MODEL_PRICING[HAIKU]
        self.assertEqual((row["input"], row["output"]), (1.0, 5.0))
        self.assertEqual(row["cache_read_mult"], 0.10)
        self.assertEqual(row["cache_write_mult"], 1.25)

    def test_haiku_4_5_undated_alias_has_the_same_row(self):
        self.assertIn(HAIKU_ALIAS, cost_tracker.MODEL_PRICING)
        self.assertEqual(cost_tracker.MODEL_PRICING[HAIKU_ALIAS],
                         cost_tracker.MODEL_PRICING[HAIKU])
        self.assertIsNot(cost_tracker.MODEL_PRICING[HAIKU_ALIAS],
                         cost_tracker.DEFAULT_PRICING)

    def test_current_sonnet_and_opus_cache_reads_are_0_05x(self):
        for model, hit_per_mtok in (("claude-sonnet-5-5", 0.10),
                                    ("claude-opus-5-5", 0.20)):
            row = cost_tracker.MODEL_PRICING[model]
            self.assertEqual(row["cache_read_mult"], 0.05, model)
            self.assertAlmostEqual(row["input"] * row["cache_read_mult"],
                                   hit_per_mtok, places=12, msg=model)


class LoopMeterCacheReadsAtList(unittest.TestCase):
    """Same root, second table: the loop meter's per-MTok rows in every
    tracked `ops/loop/config*.json` (read by `ops/loop/loop_controller.py`)
    carried the same "0.20 on both" belief for the sonnet row. Opus-priced
    rows (opus, default) hit at 0.20, sonnet at 0.10, haiku at 0.10."""

    def test_every_tracked_loop_config_prices_hits_at_list(self):
        import json
        import subprocess
        rels = subprocess.run(
            ["git", "ls-files", "ops/loop/config*.json"], cwd=_PROJECT_ROOT,
            capture_output=True, text=True, check=True).stdout.split()
        self.assertGreater(len(rels), 0)
        want = {"opus": (4.0, 0.20), "sonnet": (2.0, 0.10),
                "haiku": (1.0, 0.10)}
        seen = 0
        for rel in rels:
            cfg = json.loads((_PROJECT_ROOT / rel).read_text(encoding="utf-8"))
            prices = cfg.get("price_per_mtok") or {}
            for key, (inp, hit) in want.items():
                row = prices.get(key)
                if not isinstance(row, dict):
                    continue
                seen += 1
                self.assertEqual(row.get("input"), inp, f"{rel} {key}")
                self.assertAlmostEqual(row.get("cache_read"), hit, places=12,
                                       msg=f"{rel} {key}")
        self.assertEqual(seen, 3 * len(rels))


class RecordCallPricesAtList(unittest.TestCase):

    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.tracker = cost_tracker.CostTracker(
            config_provider=dict, spend_dir=Path(self._td.name))

    def tearDown(self):
        self._td.cleanup()

    def test_haiku_call_and_alias_call_cost_the_same(self):
        dated = self.tracker.record_call(
            model=HAIKU, input_tokens=1000, output_tokens=500,
            purpose="rm2056")
        alias = self.tracker.record_call(
            model=HAIKU_ALIAS, input_tokens=1000, output_tokens=500,
            purpose="rm2056")
        # 1000 in @ 1.00 + 500 out @ 5.00 = 0.001 + 0.0025
        self.assertAlmostEqual(dated["usd"], 0.0035, places=9)
        self.assertAlmostEqual(alias["usd"], 0.0035, places=9)

    def test_sonnet_5_5_cache_read_costs_0_10_per_mtok(self):
        out = self.tracker.record_call(
            model="claude-sonnet-5-5", cache_read=1_000_000,
            purpose="rm2056")
        self.assertAlmostEqual(out["usd"], 0.10, places=9)


def _day(purposes: dict, model_usd: float) -> dict:
    calls = sum(p["calls"] for p in purposes.values())
    return {
        "date": "2026-07-28",
        "total_usd": round(sum(p["usd"] for p in purposes.values()), 6),
        "calls": calls,
        "tokens_in": calls * 10,
        "tokens_out": calls * 20,
        "cache_in": 0,
        "cache_write": 0,
        "by_model": {rsl.SYNTH_MODEL: {
            "calls": calls, "usd": model_usd,
            "tokens_in": calls * 10, "tokens_out": calls * 20,
            "cache_in": 0, "cache_write": 0,
        }},
        "by_purpose": purposes,
    }


def _bucket(n: int, per_call: float) -> dict:
    return {"calls": n, "usd": round(n * per_call, 6), "tokens": n * 30}


class RepairFingerprintAcrossThePriceChange(unittest.TestCase):

    def test_current_fingerprint_follows_the_table(self):
        self.assertAlmostEqual(rsl.synth_usd_per_call(), LIST_SYNTH_USD,
                               places=12)

    def test_every_fingerprint_names_the_legacy_price_too(self):
        prices = rsl.synth_usd_prices()
        self.assertAlmostEqual(prices[0], LIST_SYNTH_USD, places=12)
        self.assertTrue(any(abs(p - LEGACY_SYNTH_USD) < 1e-12 for p in prices),
                        prices)

    def test_legacy_bucket_is_pure_and_dropped_at_its_own_usd(self):
        doc = _day({"aram_coach": _bucket(40, LEGACY_SYNTH_USD)},
                   model_usd=round(40 * LEGACY_SYNTH_USD, 6))
        res = rsl.repair_doc(doc, rsl.synth_usd_prices())
        self.assertIsNone(res["error"])
        self.assertTrue(res["changed"])
        self.assertEqual(res["dropped_calls"], 40)
        self.assertAlmostEqual(res["dropped_usd"], 0.00352, places=9)
        self.assertNotIn(rsl.SYNTH_MODEL, doc["by_model"])
        self.assertEqual(doc["total_usd"], 0.0)

    def test_list_price_bucket_is_pure_and_dropped(self):
        doc = _day({"arena_coach": _bucket(40, LIST_SYNTH_USD)},
                   model_usd=round(40 * LIST_SYNTH_USD, 6))
        res = rsl.repair_doc(doc, rsl.synth_usd_prices())
        self.assertIsNone(res["error"])
        self.assertAlmostEqual(res["dropped_usd"], 0.0044, places=9)
        self.assertEqual(doc["total_usd"], 0.0)

    def test_one_bucket_at_each_price_subtracts_each_own_usd(self):
        real = 1.234567
        legacy = _bucket(10, LEGACY_SYNTH_USD)
        listed = _bucket(5, LIST_SYNTH_USD)
        doc = _day({"aram_coach": legacy, "arena_coach": listed},
                   model_usd=round(real + legacy["usd"] + listed["usd"], 6))
        doc["by_model"][rsl.SYNTH_MODEL]["calls"] += 7
        doc["by_model"][rsl.SYNTH_MODEL]["tokens_in"] += 7000
        doc["by_model"][rsl.SYNTH_MODEL]["tokens_out"] += 700
        doc["total_usd"] = round(doc["total_usd"] + real, 6)
        res = rsl.repair_doc(doc, rsl.synth_usd_prices())
        self.assertIsNone(res["error"])
        self.assertEqual(res["dropped_calls"], 15)
        self.assertAlmostEqual(res["dropped_usd"],
                               legacy["usd"] + listed["usd"], places=9)
        self.assertAlmostEqual(doc["by_model"][rsl.SYNTH_MODEL]["usd"], real,
                               places=9)
        self.assertAlmostEqual(doc["total_usd"], real, places=9)

    def test_a_bucket_at_neither_price_is_kept(self):
        odd = {"calls": 10, "usd": round(10 * 0.0001, 6), "tokens": 300}
        self.assertEqual(
            rsl.classify_bucket("aram_coach", odd, rsl.synth_usd_prices()),
            "clean")


if __name__ == "__main__":
    unittest.main()
