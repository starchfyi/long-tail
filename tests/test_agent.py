"""Stdlib tests for the rule-based snapshot agent."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scanner.agent import answer_query  # noqa: E402

ROWS = [
    {
        "id": "bonk",
        "symbol": "bonk",
        "name": "Bonk",
        "price_usd": 0.00002,
        "market_cap": 2_000_000_000,
        "market_cap_rank": 120,
        "volume_24h": 3_000_000,
        "turnover_volume_usd": 3_000_000,
        "liquidity_usd": 5_000_000,
        "vol_liq_ratio": 0.6,
        "top10_holder_pct": 30.0,
        "holders_count": 900_000,
        "price_change_24h": 2.0,
        "price_change_7d": 4.0,
        "ath_change_percentage": -40.0,
        "score": 82,
        "band": "solid",
        "band_reason": "solid: several independent liquidity and holder signals agree",
        "reasons": ["solid: signals agree", "onchain liquidity $5.00m"],
        "flags": [],
    },
    {
        "id": "dogwifcoin",
        "symbol": "wif",
        "name": "dogwifhat",
        "price_usd": 0.002,
        "market_cap": 200_000_000,
        "market_cap_rank": 130,
        "volume_24h": 4_000_000,
        "turnover_volume_usd": 4_000_000,
        "liquidity_usd": 1_000_000,
        "vol_liq_ratio": 4.0,
        "top10_holder_pct": 45.0,
        "holders_count": 200_000,
        "price_change_24h": -8.0,
        "price_change_7d": 12.0,
        "ath_change_percentage": -70.0,
        "score": 66,
        "band": "thin",
        "band_reason": "thin: real but shallow — treat size and exits with care",
        "reasons": ["thin: shallow"],
        "flags": [],
    },
    {
        "id": "popcat",
        "symbol": "popcat",
        "name": "Popcat",
        "price_usd": 0.5,
        "market_cap": 500_000_000,
        "market_cap_rank": 110,
        "volume_24h": 2_000_000,
        "turnover_volume_usd": 2_000_000,
        "liquidity_usd": 2_000_000,
        "vol_liq_ratio": 1.0,
        "top10_holder_pct": 50.0,
        "holders_count": 80_000,
        "price_change_24h": 5.0,
        "price_change_7d": -10.0,
        "ath_change_percentage": -55.0,
        "score": 47,
        "band": "thin",
        "band_reason": "thin: real but shallow — treat size and exits with care",
        "reasons": ["thin: shallow"],
        "flags": [],
    },
    {
        "id": "ruggy",
        "symbol": "ruggy",
        "name": "Ruggy Token",
        "price_usd": 0.000001,
        "market_cap": 1_000_000,
        "market_cap_rank": 1500,
        "volume_24h": 500_000,
        "turnover_volume_usd": 500_000,
        "liquidity_usd": 10_000,
        "vol_liq_ratio": 50.0,
        "top10_holder_pct": 85.0,
        "holders_count": 60,
        "price_change_24h": -60.0,
        "price_change_7d": -80.0,
        "ath_change_percentage": -99.0,
        "score": 22,
        "band": "risky",
        "band_reason": "risky: weak or missing liquidity/survivability signals",
        "reasons": ["risky: weak signals"],
        "flags": ["possible wash trading (50.0x volume/liquidity)"],
    },
    {
        "id": "jeff",
        "symbol": "jeff",
        "name": "Jeff",
        "price_usd": 0.0005,
        "market_cap": 5_000_000,
        "market_cap_rank": 900,
        "volume_24h": 100_000,
        "turnover_volume_usd": 100_000,
        "liquidity_usd": 200_000,
        "vol_liq_ratio": 0.5,
        "top10_holder_pct": 70.0,
        "holders_count": 2_000,
        "price_change_24h": -30.0,
        "price_change_7d": 25.0,
        "ath_change_percentage": -90.0,
        "score": 30,
        "band": "risky",
        "band_reason": "risky: weak or missing liquidity/survivability signals",
        "reasons": ["risky: weak signals"],
        "flags": ["concentrated holders (top 10 hold 70%)"],
    },
    {
        "id": "mystery",
        "symbol": "mystery",
        "name": "Mystery Coin",
        "price_usd": 0.1,
        "market_cap": 10_000_000,
        "market_cap_rank": 800,
        "volume_24h": 100_000,
        "turnover_volume_usd": None,
        "liquidity_usd": None,
        "vol_liq_ratio": None,
        "top10_holder_pct": None,
        "holders_count": None,
        "price_change_24h": 10.0,
        "price_change_7d": 10.0,
        "ath_change_percentage": -20.0,
        "score": 55,
        "band": "unknown",
        "band_reason": "unknown: no onchain liquidity proxy for this token",
        "reasons": ["unknown: no onchain liquidity proxy for this token"],
        "flags": [],
    },
]

SNAPSHOT = {
    "generated_at": "2026-12-07T00:00:00+00:00",
    "summary": {"tokens": len(ROWS)},
    "rows": ROWS,
}


class AgentTopTests(unittest.TestCase):
    def test_top_five_highest(self):
        result = answer_query(SNAPSHOT, "show me the 5 highest scoring tokens")
        self.assertEqual(result["intent"], "top")
        self.assertEqual(len(result["rows"]), 5)
        self.assertEqual(result["rows"][0]["symbol"], "bonk")
        self.assertIn("top 5", result["answer"])
        self.assertIn("bonk", result["answer"])
        scores = [row["score"] for row in result["rows"]]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_top_default_and_missing_scores(self):
        rows = [dict(row) for row in ROWS[:3]]
        for row in rows:
            row.pop("score")
            row.pop("band")
        result = answer_query({"rows": rows}, "highest scoring tokens")
        self.assertEqual(result["intent"], "top")
        self.assertEqual(len(result["rows"]), 3)
        self.assertTrue(all("score" in row and "band" in row for row in result["rows"]))


class AgentFilterTests(unittest.TestCase):
    def test_turnover_filter(self):
        result = answer_query(SNAPSHOT, "which tokens have volume/liquidity above 3")
        self.assertEqual(result["intent"], "turnover")
        self.assertEqual({row["symbol"] for row in result["rows"]}, {"wif", "ruggy"})
        self.assertIn("volume/liquidity", result["answer"])

    def test_turnover_filter_is_tolerant(self):
        result = answer_query(SNAPSHOT, "VOL/LIQ > 3.5x")
        self.assertEqual({row["symbol"] for row in result["rows"]}, {"wif", "ruggy"})

    def test_price_under(self):
        result = answer_query(SNAPSHOT, "tokens priced under $0.01")
        self.assertEqual(
            {row["symbol"] for row in result["rows"]},
            {"bonk", "wif", "ruggy", "jeff"},
        )
        self.assertIn("priced under", result["answer"])

    def test_bare_price_filter(self):
        result = answer_query(SNAPSHOT, "under $0.001")
        self.assertEqual(
            {row["symbol"] for row in result["rows"]}, {"bonk", "ruggy", "jeff"}
        )

    def test_score_threshold(self):
        result = answer_query(SNAPSHOT, "show tokens with score above 60")
        self.assertEqual({row["symbol"] for row in result["rows"]}, {"bonk", "wif"})

    def test_liquidity_filter(self):
        result = answer_query(SNAPSHOT, "liquidity above $1m")
        self.assertEqual(
            {row["symbol"] for row in result["rows"]}, {"bonk", "popcat"}
        )

    def test_market_cap_filter(self):
        result = answer_query(SNAPSHOT, "market cap under $10m")
        self.assertEqual({row["symbol"] for row in result["rows"]}, {"ruggy", "jeff"})

    def test_highest_turnover(self):
        result = answer_query(SNAPSHOT, "which token has the highest turnover")
        self.assertEqual(result["intent"], "turnover_top")
        self.assertEqual(result["rows"][0]["symbol"], "ruggy")


class AgentLookupTests(unittest.TestCase):
    def test_is_real_solid(self):
        result = answer_query(SNAPSHOT, "is BONK real")
        self.assertEqual(result["intent"], "real")
        self.assertEqual(result["rows"][0]["symbol"], "bonk")
        self.assertIn("looks real", result["answer"])
        self.assertIn("solid", result["answer"])

    def test_is_real_by_name(self):
        result = answer_query(SNAPSHOT, "is dogwifhat legit?")
        self.assertEqual(result["rows"][0]["symbol"], "wif")

    def test_is_real_unknown(self):
        result = answer_query(SNAPSHOT, "is mystery real?")
        self.assertIn("cannot be verified", result["answer"])

    def test_score_of_symbol(self):
        result = answer_query(SNAPSHOT, "what is the score of WIF?")
        self.assertEqual(result["intent"], "score")
        self.assertEqual(result["rows"][0]["symbol"], "wif")
        self.assertIn("66", result["answer"])
        self.assertIn("thin", result["answer"])

    def test_score_of_missing_symbol(self):
        result = answer_query(SNAPSHOT, "what is the score of nope")
        self.assertEqual(result["intent"], "not_found")
        self.assertEqual(result["rows"], [])
        self.assertIn("no token matching", result["answer"])

    def test_explain(self):
        result = answer_query(SNAPSHOT, "why is ruggy risky")
        self.assertEqual(result["intent"], "explain")
        self.assertIn("wash", result["answer"])


class AgentBandTests(unittest.TestCase):
    def test_count_risky(self):
        result = answer_query(SNAPSHOT, "how many risky tokens are there")
        self.assertEqual(result["intent"], "band_count")
        self.assertEqual(len(result["rows"]), 2)
        self.assertIn("2 of 6", result["answer"])

    def test_count_solid(self):
        result = answer_query(SNAPSHOT, "count solid tokens")
        self.assertEqual(len(result["rows"]), 1)

    def test_count_unknown(self):
        result = answer_query(SNAPSHOT, "how many unknown tokens")
        self.assertEqual(len(result["rows"]), 1)

    def test_list_risky(self):
        result = answer_query(SNAPSHOT, "show me the risky tokens")
        self.assertEqual(result["intent"], "band")
        self.assertEqual({row["symbol"] for row in result["rows"]}, {"ruggy", "jeff"})

    def test_help_fallback(self):
        result = answer_query(SNAPSHOT, "hello there")
        self.assertEqual(result["intent"], "help")
        self.assertEqual(result["rows"], [])

    def test_empty_snapshot(self):
        result = answer_query({"rows": []}, "top 5")
        self.assertEqual(result["intent"], "empty")
        self.assertIn("make scan", result["answer"])


if __name__ == "__main__":
    unittest.main()
