#!/usr/bin/env python3
"""Thai Stock Exchange (SET) trading day checker.

Checks whether a given date (default: today in Asia/Bangkok, UTC+7) is a Thai
business day (Monday-Friday and not a Thai public holiday via `holidays`).
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys

try:
    import holidays as holidays_lib
except ImportError:  # pragma: no cover
    holidays_lib = None  # type: ignore[assignment]

ICT_TZ = dt.timezone(dt.timedelta(hours=7))


def check_thai_trading_day(target_date: dt.date | None = None) -> tuple[bool, str]:
    """Return (is_trading_day, reason) for a date in Thailand (ICT)."""
    if target_date is None:
        target_date = dt.datetime.now(ICT_TZ).date()

    if target_date.weekday() >= 5:
        day_name = "Saturday" if target_date.weekday() == 5 else "Sunday"
        return False, f"Weekend ({day_name})"

    if holidays_lib is not None:
        th_holidays = holidays_lib.country_holidays("TH", years=[target_date.year])
        if target_date in th_holidays:
            return False, f"Thai Public Holiday ({th_holidays.get(target_date)})"

    return True, "Thai trading day (Mon-Fri)"


def detect_session(now_ict: dt.datetime | None = None) -> str:
    """Auto-detect Thai market report session (+30m after open/close) based on ICT clock."""
    if now_ict is None:
        now_ict = dt.datetime.now(ICT_TZ)
    hour = now_ict.hour
    if hour < 12:
        return "morning"
    if hour < 14:
        return "midday"
    if hour < 16:
        return "afternoon"
    return "close"


def main() -> int:
    parser = argparse.ArgumentParser(description="Check if today (ICT) is a Thai trading day")
    parser.add_argument(
        "--date",
        type=str,
        default="",
        help="Optional ISO date YYYY-MM-DD (default: today in Asia/Bangkok)",
    )
    parser.add_argument(
        "--print-session",
        action="store_true",
        help="Print detected session (morning/close) instead of status text",
    )
    args = parser.parse_args()

    if args.print_session:
        print(detect_session())
        return 0

    target = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(ICT_TZ).date()
    is_open, reason = check_thai_trading_day(target)
    print(f"{target.isoformat()} | trading_day={is_open} | {reason}")
    return 0 if is_open else 2


if __name__ == "__main__":
    raise SystemExit(main())
