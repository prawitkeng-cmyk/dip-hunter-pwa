"""Unit tests for Dip Hunter PWA screening math, scoring, and progressive relaxation."""

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path
import unittest

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import scan_market as sm  # noqa: E402


class TestTechnicalIndicators(unittest.TestCase):
    def test_ema_monotonic_uptrend(self) -> None:
        prices = pd.Series([100.0 + i * 0.5 for i in range(250)])
        ema = sm.calculate_ema(prices, span=200)
        self.assertGreater(prices.iloc[-1], ema)
        self.assertGreater(ema, prices.iloc[0])

    def test_rsi_bounds_and_direction(self) -> None:
        rising = pd.Series([100.0 + i for i in range(50)])
        falling = pd.Series([200.0 - i for i in range(50)])
        self.assertGreaterEqual(sm.calculate_rsi(rising, 14), 99.0)
        self.assertLessEqual(sm.calculate_rsi(falling, 14), 1.0)

        # Mild pullback from uptrend should land near 30-55
        seq = [100.0 + i * 0.8 for i in range(60)] + [147.0 - i * 1.1 for i in range(12)]
        rsi = sm.calculate_rsi(pd.Series(seq), 14)
        self.assertGreater(rsi, 20.0)
        self.assertLess(rsi, 65.0)

    def test_macd_states_and_crossover(self) -> None:
        # Flat prices should not falsely trigger bullish cross
        flat = pd.Series([100.0] * 60)
        res_flat = sm.calculate_macd(flat)
        self.assertFalse(res_flat["macd_above_signal"])
        self.assertEqual(res_flat["macd_status"], "bearish")

        # Continuous decline -> bearish
        falling = pd.Series([200.0 - i * 1.2 for i in range(60)])
        res_fall = sm.calculate_macd(falling)
        self.assertFalse(res_fall["macd_above_signal"])
        self.assertEqual(res_fall["macd_status"], "bearish")
        self.assertLess(res_fall["macd_hist"], 0.0)

        # Uptrend -> sharp pullback (deep negative hist) -> gradual rebound -> bullish crossover
        uptrend = [100.0 + i * 0.9 for i in range(40)]       # 100 -> 135.1
        pullback = [135.0 - i * 2.0 for i in range(1, 14)]   # sharp drop -> 109.0 (hist deeply < 0)
        rebound = [109.0 + i * 1.1 for i in range(1, 14)]    # gradual rebound -> turns up then crosses
        seq = uptrend + pullback + rebound
        seen_statuses: set[str] = set()
        for end_idx in range(len(uptrend) + len(pullback), len(seq) + 1):
            st = sm.calculate_macd(pd.Series(seq[:end_idx]))["macd_status"]
            seen_statuses.add(st)
        self.assertIn("bearish", seen_statuses)
        self.assertIn("turning_up", seen_statuses)
        self.assertIn("bullish_cross", seen_statuses)
        self.assertIn("bullish_above", seen_statuses)

    def test_dip_score_sweet_spot_beats_broken_trend(self) -> None:
        ideal_score, ideal_bd = sm.calculate_dip_score(
            return_1y_pct=85.0,
            effective_1y_pct=95.0,
            pullback_pct=-14.5,
            dist_ema200_pct=8.0,
            rsi_14=41.0,
            macd_status="bullish_cross",
            macd_hist_rising=True,
        )
        waiting_score, waiting_bd = sm.calculate_dip_score(
            return_1y_pct=85.0,
            effective_1y_pct=95.0,
            pullback_pct=-14.5,
            dist_ema200_pct=8.0,
            rsi_14=41.0,
            macd_status="bearish",
            macd_hist_rising=False,
        )
        broken_score, broken_bd = sm.calculate_dip_score(
            return_1y_pct=-12.0,
            effective_1y_pct=-12.0,
            pullback_pct=-36.0,
            dist_ema200_pct=-18.0,
            rsi_14=18.0,
            macd_status="bearish",
            macd_hist_rising=False,
        )
        self.assertGreaterEqual(ideal_score, 95)
        self.assertLessEqual(ideal_score, 100)
        self.assertGreater(ideal_score, waiting_score)
        self.assertEqual(ideal_bd["macd"], 20.0)
        self.assertEqual(waiting_bd["macd"], 0.0)
        self.assertLessEqual(broken_score, 15)
        self.assertAlmostEqual(
            sum(ideal_bd.values()),
            float(ideal_score),
            delta=1.0,
        )
        self.assertGreaterEqual(sum(broken_bd.values()), 0.0)


class TestScreenerPipeline(unittest.TestCase):
    def _make_record(
        self,
        ticker: str,
        category: str,
        rally: float,
        pullback: float,
        seed: int = 1,
        rebound_bars: int = 0,
    ) -> dict:
        dates, closes, highs = sm._generate_synthetic_series(
            seed=seed,
            base_price=100.0,
            target_1y_rally=rally,
            target_pullback=pullback,
            days=285,
            rebound_bars=rebound_bars,
        )
        meta = {"ticker": ticker, "name": f"Test {ticker}", "sector": "Tech"}
        rec = sm.analyze_price_series(meta, category, dates, closes, highs)
        assert rec is not None
        return rec

    def test_thai_stock_and_fund_symbol_mapping(self) -> None:
        rec_th = self._make_record("DELTA.BK", "thai_stocks", 80.0, -14.0, seed=11)
        self.assertEqual(rec_th["display_ticker"], "DELTA")
        self.assertEqual(rec_th["tradingview_symbol"], "SET:DELTA")
        self.assertEqual(rec_th["alert_symbol"], "SET:DELTA")
        self.assertEqual(rec_th["alert_type"], "หุ้นไทย")
        self.assertEqual(rec_th["currency"], "THB")
        self.assertLess(rec_th["suggested_stop_loss"], rec_th["suggested_buy"])
        self.assertEqual(len(rec_th["macd_60d"]), len(rec_th["sparkline_60d"]))
        self.assertEqual(len(rec_th["macd_signal_60d"]), len(rec_th["sparkline_60d"]))
        self.assertEqual(len(rec_th["macd_hist_60d"]), len(rec_th["sparkline_60d"]))

        rec_fund = self._make_record("K-US500X-A(A)", "thai_funds", 45.0, -12.0, seed=12)
        self.assertEqual(rec_fund["decimals"], 4)
        self.assertEqual(rec_fund["alert_type"], "กองทุนไทย")
        self.assertIn("finnomena.com/fund/", rec_fund["finnomena_url"])

    def test_strict_first_and_relaxed_fill_to_ten(self) -> None:
        # 3 strict matches + 9 relaxed assets (1Y between +18% and +34%)
        records = [
            self._make_record(f"STRICT{i}", "thai_stocks", 90.0 + i * 5, -14.0, seed=20 + i)
            for i in range(3)
        ] + [
            self._make_record(f"RELAX{i}", "thai_stocks", 22.0 + i * 2, -12.0, seed=40 + i)
            for i in range(9)
        ]

        selected = sm.select_category_results(records, top_n=10, pool_limit=20)
        top10 = [x for x in selected["items"] if x["is_top10"]]

        self.assertEqual(len(top10), 10)
        self.assertEqual(selected["strict_count"], 3)
        self.assertTrue(selected["relaxed_applied"])
        # Strict matches MUST always appear first (#1..#3)
        for idx in range(3):
            self.assertEqual(top10[idx]["match_tier"], "strict")
            self.assertEqual(top10[idx]["rank"], idx + 1)
        # Remaining slots filled with Relaxed Filter / Near Miss
        for idx in range(3, 10):
            self.assertIn(top10[idx]["match_tier"], ("near_miss", "relaxed"))
            self.assertEqual(top10[idx]["rank"], idx + 1)

    def test_mock_payload_schema_has_all_four_categories(self) -> None:
        payload = sm.generate_mock_payload()
        self.assertEqual(payload["schema_version"], "2.0")
        self.assertEqual(payload["mode"], "sample")
        self.assertEqual(payload["criteria"]["macd_params"], [12, 26, 9])
        self.assertEqual(
            set(payload["categories"].keys()),
            {"us_stocks", "thai_stocks", "foreign_etfs", "thai_funds"},
        )
        for cat_key, cat in payload["categories"].items():
            top10 = [x for x in cat["items"] if x["is_top10"]]
            self.assertEqual(len(top10), 10, f"{cat_key} should have 10 top items")
            for item in top10:
                self.assertGreaterEqual(item["dip_score"], 0)
                self.assertLessEqual(item["dip_score"], 100)
                self.assertGreaterEqual(len(item["sparkline_60d"]), 20)
                self.assertEqual(len(item["macd_60d"]), len(item["sparkline_60d"]))
                self.assertIn(item["macd_status"], ("bullish_cross", "bullish_above", "turning_up", "bearish"))
                self.assertIn("macd", item["score_breakdown"])
                self.assertEqual(
                    item["gates_passed"],
                    int(item["gate1_trend"]) + int(item["gate2_pullback"]) + int(item["gate3_trigger"]),
                )


if __name__ == "__main__":
    unittest.main()
