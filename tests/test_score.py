"""Stdlib tests for the explainable scoring rules."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scanner.score import WEIGHTS, score_token  # noqa: E402


def strong_token(**overrides):
    token = {
        "symbol": "strong",
        "price_usd": 0.01,
        "market_cap": 20_000_000,
        "market_cap_rank": 250,
        "fully_diluted_valuation": 20_000_000,
        "volume_24h": 10_000_000,
        "turnover_volume_usd": 10_000_000,
        "liquidity_usd": 20_000_000,
        "price_change_24h": 1.0,
        "price_change_7d": 1.0,
        "ath_change_percentage": -5.0,
        "holders_count": 50_000,
        "top10_holder_pct": 15.0,
        "info": {
            "mint_authority": "no",
            "freeze_authority": "no",
            "is_honeypot": "unknown",
            "developer_holding_pct": 0.0,
        },
    }
    token.update(overrides)
    return token


def weak_token(**overrides):
    token = {
        "symbol": "weak",
        "price_usd": 0.000001,
        "market_cap": 100_000_000,
        "market_cap_rank": 1500,
        "volume_24h": 50_000,
        "turnover_volume_usd": 50_000,
        "liquidity_usd": 1_000,
        "price_change_24h": -80.0,
        "price_change_7d": 80.0,
        "ath_change_percentage": -99.0,
        "holders_count": 40,
        "top10_holder_pct": 95.0,
        "info": {
            "mint_authority": "yes",
            "freeze_authority": "yes",
            "is_honeypot": "yes",
            "developer_holding_pct": 40.0,
        },
    }
    token.update(overrides)
    return token


def thin_token(**overrides):
    token = {
        "symbol": "thin",
        "price_usd": 0.1,
        "market_cap": 5_000_000,
        "market_cap_rank": 600,
        "volume_24h": 50_000,
        "turnover_volume_usd": 50_000,
        "liquidity_usd": 100_000,
        "price_change_24h": -20.0,
        "price_change_7d": 20.0,
        "ath_change_percentage": -50.0,
        "holders_count": 1_000,
        "top10_holder_pct": 55.0,
        "info": {"mint_authority": "no", "freeze_authority": "no"},
    }
    token.update(overrides)
    return token


class ScoreShapeTests(unittest.TestCase):
    def test_weights_sum_to_100(self):
        self.assertEqual(sum(WEIGHTS.values()), 100)
        self.assertEqual(
            set(WEIGHTS),
            {
                "liquidity_depth",
                "turnover_quality",
                "market_cap_liquidity",
                "volatility",
                "ath_drawdown",
                "holder_concentration",
                "data_completeness",
            },
        )

    def test_result_shape_and_range(self):
        result = score_token(strong_token())
        self.assertIsInstance(result["score"], int)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 100)
        self.assertIn(result["band"], {"solid", "thin", "risky", "unknown"})
        self.assertEqual(set(result["components"]), set(WEIGHTS))
        self.assertIsInstance(result["reasons"], list)
        self.assertTrue(result["reasons"])
        for component in result["components"].values():
            self.assertLessEqual(component["points"], component["weight"])
            self.assertGreaterEqual(component["points"], 0)

    def test_band_classification(self):
        self.assertEqual(score_token(strong_token())["band"], "solid")
        self.assertEqual(score_token(thin_token())["band"], "thin")
        self.assertEqual(score_token(weak_token())["band"], "risky")

    def test_unknown_without_liquidity(self):
        result = score_token(
            {
                "symbol": "mystery",
                "price_usd": 0.01,
                "market_cap": 1_000_000,
                "volume_24h": 10_000,
                "market_cap_rank": 900,
            }
        )
        self.assertEqual(result["band"], "unknown")
        self.assertFalse(result["components"]["liquidity_depth"]["available"])
        self.assertEqual(result["components"]["liquidity_depth"]["points"], 0)
        self.assertTrue(any("unknown" in reason for reason in result["reasons"]))

    def test_empty_token_does_not_raise(self):
        result = score_token({})
        self.assertEqual(result["band"], "unknown")
        self.assertEqual(result["score"], 0)
        self.assertEqual(result["coverage"], 0.1)  # completeness is always computable

    def test_missing_optional_data_is_graceful(self):
        token = strong_token()
        for key in ("price_change_7d", "ath_change_percentage", "top10_holder_pct", "holders_count"):
            token.pop(key, None)
        result = score_token(token)
        self.assertTrue(result["components"]["volatility"]["available"])
        self.assertFalse(result["components"]["ath_drawdown"]["available"])
        self.assertFalse(result["components"]["holder_concentration"]["available"])
        self.assertLess(result["coverage"], 1.0)
        self.assertIn(result["band"], {"solid", "thin", "risky"})


class ScoreMonotonicityTests(unittest.TestCase):
    def test_more_liquidity_scores_higher(self):
        low = score_token(strong_token(liquidity_usd=50_000))["score"]
        mid = score_token(strong_token(liquidity_usd=1_000_000))["score"]
        high = score_token(strong_token(liquidity_usd=20_000_000))["score"]
        self.assertLess(low, mid)
        self.assertLess(mid, high)

    def test_absurd_turnover_is_penalised_and_flagged(self):
        normal = score_token(strong_token(turnover_volume_usd=10_000_000))
        absurd = score_token(strong_token(turnover_volume_usd=500_000_000))
        self.assertGreater(normal["score"], absurd["score"])
        self.assertTrue(any("wash" in flag for flag in absurd["flags"]))
        self.assertFalse(any("wash" in flag for flag in normal["flags"]))

    def test_better_turnover_beats_dormant(self):
        dormant = score_token(strong_token(turnover_volume_usd=500))["score"]
        healthy = score_token(strong_token(turnover_volume_usd=10_000_000))["score"]
        self.assertLess(dormant, healthy)

    def test_deeper_drawdown_scores_lower(self):
        shallow = score_token(strong_token(ath_change_percentage=-5))["score"]
        deep = score_token(strong_token(ath_change_percentage=-95))["score"]
        self.assertLess(deep, shallow)

    def test_more_concentrated_holders_score_lower(self):
        dispersed = score_token(strong_token(top10_holder_pct=10))["score"]
        concentrated = score_token(strong_token(top10_holder_pct=90))["score"]
        self.assertLess(concentrated, dispersed)

    def test_higher_volatility_scores_lower(self):
        calm = score_token(strong_token(price_change_24h=1, price_change_7d=1))["score"]
        wild = score_token(strong_token(price_change_24h=30, price_change_7d=40))["score"]
        self.assertLess(wild, calm)

    def test_high_market_cap_to_liquidity_ratio_scores_lower(self):
        backed = score_token(strong_token(market_cap=20_000_000))["score"]
        hollow = score_token(strong_token(market_cap=5_000_000_000))["score"]
        self.assertLess(hollow, backed)

    def test_holder_flags_and_authority_flags(self):
        result = score_token(weak_token())
        flags = " | ".join(result["flags"])
        self.assertIn("concentrated holders", flags)
        self.assertIn("mint authority", flags)
        self.assertIn("freeze authority", flags)
        self.assertIn("honeypot", flags)
        self.assertIn("developer holds", flags)

    def test_aliases_for_raw_coingecko_fields(self):
        raw = {
            "current_price": 0.01,
            "market_cap": 20_000_000,
            "total_volume": 2_000_000,
            "market_cap_rank": 200,
            "ath_change_percentage": -10,
            "price_change_percentage_24h_in_currency": 2,
            "price_change_percentage_7d_in_currency": 3,
            "total_reserve_in_usd": "1000000.5",
            "holders": {
                "count": 1000,
                "distribution_percentage": {"top_10": "25"},
            },
        }
        result = score_token(raw)
        self.assertTrue(result["components"]["liquidity_depth"]["available"])
        self.assertTrue(result["components"]["holder_concentration"]["available"])
        self.assertNotEqual(result["band"], "unknown")


if __name__ == "__main__":
    unittest.main()
