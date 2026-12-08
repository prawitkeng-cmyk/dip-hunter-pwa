#!/usr/bin/env python3
"""Market trading-day and DST-aware session calendar for Dip Hunter reports.

Supports:
- `th`: Thailand (SET / Thai Mutual Funds) in Asia/Bangkok (UTC+7)
- `us`: United States (NYSE / Nasdaq) in America/New_York (handles EST/EDT DST)
"""

from __future__ import annotations

import argparse
import datetime as dt
from zoneinfo import ZoneInfo

try:
    import holidays as holidays_lib
except ImportError:  # pragma: no cover
    holidays_lib = None  # type: ignore[assignment]

TH_TZ = ZoneInfo("Asia/Bangkok")
US_TZ = ZoneInfo("America/New_York")


def check_trading_day(
    market: str = "th",
    target_date: dt.date | None = None,
) -> tuple[bool, str]:
    """Return (is_trading_day, reason) for the specified market ('th' or 'us')."""
    market = market.lower()
    tz = US_TZ if market == "us" else TH_TZ
    if target_date is None:
        target_date = dt.datetime.now(tz).date()

    if target_date.weekday() >= 5:
        day_name = "Saturday" if target_date.weekday() == 5 else "Sunday"
        return False, f"Weekend ({day_name})"

    if holidays_lib is not None:
        if market == "us":
            # NYSE financial market holidays (includes Good Friday, excludes Columbus/Veterans Day)
            try:
                cal = holidays_lib.financial_holidays("XNYS", years=[target_date.year])
            except Exception:
                cal = holidays_lib.country_holidays("US", years=[target_date.year])
            if target_date in cal:
                return False, f"US Market Holiday ({cal.get(target_date)})"
        else:
            cal = holidays_lib.country_holidays("TH", years=[target_date.year])
            if target_date in cal:
                return False, f"Thai Public Holiday ({cal.get(target_date)})"

    label = "US trading day (Mon-Fri)" if market == "us" else "Thai trading day (Mon-Fri)"
    return True, label


def check_us_dst_window(now_et: dt.datetime | None = None) -> tuple[bool, str, str]:
    """Check if current America/New_York time matches US report windows.

    Because GitHub Actions cron runs in UTC, we schedule both EST and EDT UTC hours
    (14:00 & 15:00 UTC for 10:00 ET; 20:30 & 21:30 UTC for 16:30 ET) and filter
    here so each report fires exactly once per session year-round.

    Returns (in_window, session_name, detail).
    """
    now_et = now_et or dt.datetime.now(US_TZ)
    hour = now_et.hour
    if hour == 10:
        return True, "morning", f"US Open +30m window ({now_et.strftime('%H:%M %Z')})"
    if hour == 16:
        return True, "close", f"US Close +30m window ({now_et.strftime('%H:%M %Z')})"
    return False, "outside", f"Outside US report window ({now_et.strftime('%H:%M %Z')})"


def detect_session(market: str = "th", now: dt.datetime | None = None) -> str:
    """Auto-detect report session ('morning' or 'close') for the given market."""
    market = market.lower()
    if market == "us":
        now_et = now.astimezone(US_TZ) if now else dt.datetime.now(US_TZ)
        return "morning" if now_et.hour < 14 else "close"
    now_th = now.astimezone(TH_TZ) if now else dt.datetime.now(TH_TZ)
    if now_th.hour < 12:
        return "morning"
    if now_th.hour < 14:
        return "midday"
    if now_th.hour < 16:
        return "afternoon"
    return "close"


def main() -> int:
    parser = argparse.ArgumentParser(description="Market trading-day & DST window checker")
    parser.add_argument("--market", choices=["th", "us"], default="th")
    parser.add_argument("--date", type=str, default="", help="Optional ISO date YYYY-MM-DD")
    parser.add_argument(
        "--check-dst-window",
        action="store_true",
        help="For US market scheduled runs: also verify ET hour is 10 or 16 (prevents duplicate DST runs)",
    )
    parser.add_argument(
        "--print-session",
        action="store_true",
        help="Print detected session (morning/close)",
    )
    args = parser.parse_args()

    if args.print_session:
        print(detect_session(args.market))
        return 0

    tz = US_TZ if args.market == "us" else TH_TZ
    target = dt.date.fromisoformat(args.date) if args.date else dt.datetime.now(tz).date()
    is_open, reason = check_trading_day(args.market, target)
    if not is_open:
        print(f"{args.market.upper()} {target.isoformat()} | trading_day=False | {reason}")
        return 2

    if args.market == "us" and args.check_dst_window:
        in_win, session, detail = check_us_dst_window()
        if not in_win:
            print(f"US {target.isoformat()} | trading_day=True | skipped_dst_guard=True | {detail}")
            return 3
        print(f"US {target.isoformat()} | trading_day=True | session={session} | {detail}")
        return 0

    print(f"{args.market.upper()} {target.isoformat()} | trading_day=True | {reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
