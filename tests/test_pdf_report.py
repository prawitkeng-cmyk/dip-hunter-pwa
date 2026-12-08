"""Unit tests for Thai trading calendar, PDF report generator, and email builder."""

from __future__ import annotations

import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_pdf_report as pdf_gen  # noqa: E402
import market_calendar as mkt_cal  # noqa: E402
import send_email_report as email_rep  # noqa: E402
import thai_calendar as th_cal  # noqa: E402


class TestMarketCalendars(unittest.TestCase):
    def test_weekend_is_not_trading_day(self) -> None:
        # 2026-12-05 is Saturday, 2026-12-06 is Sunday
        ok_sat, reason_sat = th_cal.check_thai_trading_day(dt.date(2026, 12, 5))
        ok_sun, reason_sun = th_cal.check_thai_trading_day(dt.date(2026, 12, 6))
        self.assertFalse(ok_sat)
        self.assertIn("Saturday", reason_sat)
        self.assertFalse(ok_sun)
        self.assertIn("Sunday", reason_sun)

    def test_thai_public_holiday_is_skipped(self) -> None:
        # Songkran: April 13, 2026 (Monday)
        ok, reason = th_cal.check_thai_trading_day(dt.date(2026, 4, 13))
        self.assertFalse(ok)
        self.assertIn("Holiday", reason)

    def test_us_market_holiday_is_skipped(self) -> None:
        # Independence Day observed: July 3, 2026 (Friday) & Christmas: Dec 25, 2026
        ok_xmas, reason_xmas = mkt_cal.check_trading_day("us", dt.date(2026, 12, 25))
        self.assertFalse(ok_xmas)
        self.assertIn("Holiday", reason_xmas)

        ok_normal, _ = mkt_cal.check_trading_day("us", dt.date(2026, 12, 8))
        self.assertTrue(ok_normal)

    def test_us_dst_window_guard(self) -> None:
        et_10 = dt.datetime(2026, 12, 8, 10, 5, tzinfo=mkt_cal.US_TZ)
        et_11 = dt.datetime(2026, 12, 8, 11, 0, tzinfo=mkt_cal.US_TZ)
        et_16 = dt.datetime(2026, 12, 8, 16, 30, tzinfo=mkt_cal.US_TZ)
        ok10, sess10, _ = mkt_cal.check_us_dst_window(et_10)
        ok11, _, _ = mkt_cal.check_us_dst_window(et_11)
        ok16, sess16, _ = mkt_cal.check_us_dst_window(et_16)
        self.assertTrue(ok10)
        self.assertEqual(sess10, "morning")
        self.assertFalse(ok11)
        self.assertTrue(ok16)
        self.assertEqual(sess16, "close")

    def test_regular_weekday_is_trading_day(self) -> None:
        ok, _ = th_cal.check_thai_trading_day(dt.date(2026, 12, 8))
        self.assertTrue(ok)

    def test_detect_session(self) -> None:
        morning = dt.datetime(2026, 12, 8, 10, 30, tzinfo=th_cal.ICT_TZ)
        midday = dt.datetime(2026, 12, 8, 13, 0, tzinfo=th_cal.ICT_TZ)
        afternoon = dt.datetime(2026, 12, 8, 14, 30, tzinfo=th_cal.ICT_TZ)
        close = dt.datetime(2026, 12, 8, 17, 0, tzinfo=th_cal.ICT_TZ)
        self.assertEqual(th_cal.detect_session(morning), "morning")
        self.assertEqual(th_cal.detect_session(midday), "midday")
        self.assertEqual(th_cal.detect_session(afternoon), "afternoon")
        self.assertEqual(th_cal.detect_session(close), "close")


class TestPdfReportAndEmail(unittest.TestCase):
    def test_generate_pdf_and_build_email_all_categories(self) -> None:
        sample_json = ROOT / "data" / "screener_results.json"
        self.assertTrue(sample_json.exists(), "data/screener_results.json must exist")

        cases = [
            ("thai_stocks", "morning", "รายงานหุ้นไทย Top 10"),
            ("us_stocks", "morning", "รายงานหุ้นนอก Top 10"),
            ("foreign_etfs", "close", "รายงานกองทุนนอก Top 10"),
            ("thai_funds", "daily", "รายงานกองทุนไทย Top 10"),
        ]

        with tempfile.TemporaryDirectory() as tmpdir:
            for cat_key, session, expected_subj in cases:
                pdf_out = Path(tmpdir) / f"DipHunter_{cat_key}_{session}.pdf"
                pdf_gen.generate_pdf(
                    input_json=sample_json,
                    output_pdf=pdf_out,
                    category_key=cat_key,
                    session=session,
                )
                self.assertTrue(pdf_out.exists())
                raw = pdf_out.read_bytes()
                self.assertTrue(raw.startswith(b"%PDF-"))
                self.assertGreater(len(raw), 5_000)

                msg = email_rep.build_email_message(
                    pdf_path=pdf_out,
                    json_path=sample_json,
                    to_email="prawitkeng@gmail.com",
                    from_email="prawitkeng@gmail.com",
                    category_key=cat_key,
                    session=session,
                )
                self.assertEqual(msg["To"], "prawitkeng@gmail.com")
                self.assertIn(expected_subj, msg["Subject"])
                attachments = list(msg.iter_attachments())
                self.assertEqual(len(attachments), 1)
                self.assertEqual(attachments[0].get_filename(), pdf_out.name)
                self.assertEqual(attachments[0].get_content_type(), "application/pdf")


if __name__ == "__main__":
    unittest.main()
