#!/usr/bin/env python3
"""Dip Hunter Market Scanner — Buy-the-Dip / Pullback Screener Pipeline.

Scans 4 market universes:
  1. US Stocks (S&P 500 / Nasdaq 100 leaders) via yfinance
  2. Thai Stocks (SET100 `.BK`) via yfinance
  3. Foreign ETFs / Funds via yfinance
  4. Thai Mutual Funds via Finnomena v2 Public API (+ optional SEC Thailand Open API)

Computes 1Y return, 1Y low-to-peak rally, 30-60D pullback from peak, EMA 200,
Wilder's RSI(14), MACD (12, 26, 9), 3-Gate checklist (ดูทาง • รอย่อ • ลั่นไก),
Dip Score (0-100), and 60-day price + MACD sparklines, then selects Top 10
per category (with progressive Relaxed Filter fallback) plus a candidate pool
for real-time frontend filtering, writing `data/screener_results.json`.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import logging
import math
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import requests

try:
    import yfinance as yf
except ImportError:  # pragma: no cover - optional for pure unit tests
    yf = None  # type: ignore[assignment]

# Allow running either as `python scripts/scan_market.py` or `python -m scripts.scan_market`
SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from universe import FOREIGN_ETFS, THAI_FUNDS, THAI_STOCKS, US_STOCKS  # noqa: E402

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("dip_hunter")

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}

ICT_TZ = dt.timezone(dt.timedelta(hours=7))

CATEGORY_META: dict[str, dict[str, Any]] = {
    "us_stocks": {
        "key": "us_stocks",
        "label_th": "หุ้นนอก",
        "label_en": "US Stocks",
        "currency": "USD",
        "decimals": 2,
        "alert_type": "หุ้นนอก",
    },
    "thai_stocks": {
        "key": "thai_stocks",
        "label_th": "หุ้นไทย",
        "label_en": "Thai Stocks (SET100)",
        "currency": "THB",
        "decimals": 2,
        "alert_type": "หุ้นไทย",
    },
    "foreign_etfs": {
        "key": "foreign_etfs",
        "label_th": "กองทุนนอก",
        "label_en": "Foreign ETFs",
        "currency": "USD",
        "decimals": 2,
        "alert_type": "กองทุนนอก/ETF",
    },
    "thai_funds": {
        "key": "thai_funds",
        "label_th": "กองทุนไทย",
        "label_en": "Thai Mutual Funds",
        "currency": "THB",
        "decimals": 4,
        "alert_type": "กองทุนไทย",
    },
}

# Primary screening thresholds
PRIMARY_MIN_1Y_RETURN = 50.0
PRIMARY_MIN_P2P_WHEN_RALLY = 20.0
PRIMARY_PULLBACK_MIN = -20.0  # deeper bound
PRIMARY_PULLBACK_MAX = -10.0  # shallower bound

# Progressive relaxation steps when a category has fewer than 10 Strict Matches
RELAXATION_TIERS: list[dict[str, Any]] = [
    {
        "tier": "near_miss",
        "label": "Near Miss",
        "reason": "ใกล้เกณฑ์หลัก (1Y ≥ +40%, ย่อ -7%..-25%)",
        "short_tag": "Near Miss",
        "min_1y": 40.0,
        "min_p2p": 15.0,
        "pb_min": -25.0,
        "pb_max": -7.0,
    },
    {
        "tier": "relaxed",
        "label": "Relaxed Filter",
        "reason": "ลดเกณฑ์ 1Y Return > +30% (ย่อ -6%..-25%)",
        "short_tag": "1Y > +30%",
        "min_1y": 30.0,
        "min_p2p": 10.0,
        "pb_min": -25.0,
        "pb_max": -6.0,
    },
    {
        "tier": "relaxed",
        "label": "Relaxed Filter",
        "reason": "ลดเกณฑ์ 1Y Return > +20% (ย่อ -5%..-26%)",
        "short_tag": "1Y > +20%",
        "min_1y": 20.0,
        "min_p2p": 5.0,
        "pb_min": -26.0,
        "pb_max": -5.0,
    },
    {
        "tier": "relaxed",
        "label": "Relaxed Filter",
        "reason": "ลดเกณฑ์ 1Y Return > +15% (ย่อ -4%..-30%)",
        "short_tag": "1Y > +15%",
        "min_1y": 15.0,
        "min_p2p": 0.0,
        "pb_min": -30.0,
        "pb_max": -4.0,
    },
    {
        "tier": "relaxed",
        "label": "Relaxed Filter",
        "reason": "ลดเกณฑ์ 1Y Return > +5% (ย่อ -2%..-35%)",
        "short_tag": "1Y > +5%",
        "min_1y": 5.0,
        "min_p2p": -5.0,
        "pb_min": -35.0,
        "pb_max": -2.0,
    },
    {
        "tier": "relaxed",
        "label": "Relaxed Filter",
        "reason": "เรียงตาม Dip Score สูงสุดในหมวด",
        "short_tag": "Top Dip Score",
        "min_1y": -999.0,
        "min_p2p": -999.0,
        "pb_min": -95.0,
        "pb_max": 0.0,
    },
]


# =============================================================================
# TECHNICAL INDICATOR ENGINE
# =============================================================================


def calculate_ema(closes: pd.Series, span: int = 200) -> float:
    """Compute the latest Exponential Moving Average (default EMA 200)."""
    effective_span = min(span, max(1, len(closes)))
    ema_series = closes.ewm(span=effective_span, adjust=False).mean()
    return float(ema_series.iloc[-1])


def calculate_rsi(closes: pd.Series, period: int = 14) -> float:
    """Compute Wilder's smoothed RSI(14)."""
    if len(closes) < period + 1:
        return 50.0
    delta = closes.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, min_periods=period, adjust=False).mean()
    last_gain = float(avg_gain.iloc[-1])
    last_loss = float(avg_loss.iloc[-1])
    if math.isnan(last_gain) or math.isnan(last_loss):
        return 50.0
    if last_loss == 0.0:
        return 100.0 if last_gain > 0.0 else 50.0
    if last_gain == 0.0:
        return 0.0
    rs = last_gain / last_loss
    return float(100.0 - (100.0 / (1.0 + rs)))


def calculate_macd(
    closes: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict[str, Any]:
    """Compute MACD (12, 26, 9) line, signal line, histogram, and Gate 3 trigger status."""
    if len(closes) < slow + signal:
        zeros = pd.Series([0.0] * len(closes), index=closes.index, dtype=float)
        return {
            "macd_series": zeros,
            "signal_series": zeros,
            "hist_series": zeros,
            "macd_line": 0.0,
            "macd_signal": 0.0,
            "macd_hist": 0.0,
            "macd_above_signal": False,
            "macd_hist_rising": False,
            "macd_fresh_cross": False,
            "macd_cross_days_ago": None,
            "macd_status": "bearish",
            "macd_label_th": "รอตัดขึ้น",
        }

    ema_fast = closes.ewm(span=fast, adjust=False).mean()
    ema_slow = closes.ewm(span=slow, adjust=False).mean()
    macd_s = ema_fast - ema_slow
    sig_s = macd_s.ewm(span=signal, adjust=False).mean()
    hist_s = macd_s - sig_s

    curr_macd = float(macd_s.iloc[-1])
    prev_macd = float(macd_s.iloc[-2]) if len(macd_s) >= 2 else curr_macd
    curr_sig = float(sig_s.iloc[-1])
    curr_hist = float(hist_s.iloc[-1])
    prev_hist = float(hist_s.iloc[-2]) if len(hist_s) >= 2 else curr_hist
    prev2_hist = float(hist_s.iloc[-3]) if len(hist_s) >= 3 else prev_hist

    above_signal = curr_hist > 0.0
    macd_rising = curr_macd > prev_macd
    hist_rising = (curr_hist > prev_hist) and (above_signal or macd_rising)
    hist_turning_up = (
        (not above_signal)
        and macd_rising
        and (curr_hist > prev_hist)
        and (prev_hist > prev2_hist)
    )

    # Detect fresh bullish crossover (histogram crossed from <= 0 to > 0 within last 3 bars)
    cross_days_ago: int | None = None
    if above_signal:
        max_lookback = min(3, len(hist_s) - 1)
        for offset in range(max_lookback):
            bar_idx = -1 - offset
            prev_idx = bar_idx - 1
            if float(hist_s.iloc[bar_idx]) > 0.0 and float(hist_s.iloc[prev_idx]) <= 0.0:
                prior_start = max(-len(hist_s), prev_idx - 2)
                if any(float(hist_s.iloc[k]) < 0.0 for k in range(prior_start, prev_idx + 1)):
                    cross_days_ago = offset
                    break

    fresh_cross = cross_days_ago is not None

    if fresh_cross:
        status = "bullish_cross"
        label_th = "ลั่นไก (ตัดขึ้น)"
    elif above_signal:
        status = "bullish_above"
        label_th = "MACD > Signal"
    elif hist_turning_up:
        status = "turning_up"
        label_th = "จ่อตัดขึ้น"
    else:
        status = "bearish"
        label_th = "รอตัดขึ้น"

    return {
        "macd_series": macd_s,
        "signal_series": sig_s,
        "hist_series": hist_s,
        "macd_line": curr_macd,
        "macd_signal": curr_sig,
        "macd_hist": curr_hist,
        "macd_above_signal": bool(above_signal),
        "macd_hist_rising": bool(hist_rising),
        "macd_fresh_cross": bool(fresh_cross),
        "macd_cross_days_ago": cross_days_ago,
        "macd_status": status,
        "macd_label_th": label_th,
    }


def calculate_dip_score(
    return_1y_pct: float,
    effective_1y_pct: float,
    pullback_pct: float,
    dist_ema200_pct: float,
    rsi_14: float,
    macd_status: str = "bearish",
    macd_hist_rising: bool = False,
) -> tuple[int, dict[str, float]]:
    """Compute Dip Score (0-100) + transparent 5-factor breakdown (3-Gate + Pullback + 1Y).

    Factors:
      1. Pullback Sweet Spot (0-25): peaks inside -12% to -17% (core window -10% to -20%)
      2. Gate 1 — EMA 200 Integrity (0-20): rewards price holding above EMA 200 near support
      3. Gate 2 — RSI(14) Pullback Zone (0-20): peaks in 35-45 (healthy pullback zone 30-50)
      4. Gate 3 — MACD (12,26,9) Trigger (0-20): rewards fresh bullish cross / turning up
      5. 1Y Momentum Strength (0-15): rewards strong 1Y uptrend (+50% and above)
    """
    # 1. Pullback Score (0..25)
    pb = pullback_pct  # negative number, e.g. -14.5
    if -17.0 <= pb <= -12.0:
        pb_score = 25.0
    elif -20.0 <= pb < -17.0:
        pb_score = 21.5 + ((pb + 20.0) / 3.0) * 3.5
    elif -12.0 < pb <= -10.0:
        pb_score = 21.5 + ((-10.0 - pb) / 2.0) * 3.5
    elif -25.0 <= pb < -20.0:
        pb_score = 10.0 + ((pb + 25.0) / 5.0) * 10.0
    elif -10.0 < pb <= -5.0:
        pb_score = 8.0 + ((-5.0 - pb) / 5.0) * 12.0
    elif -32.0 <= pb < -25.0:
        pb_score = max(1.5, ((pb + 32.0) / 7.0) * 8.5)
    elif -5.0 < pb <= 0.0:
        pb_score = max(0.0, (-pb / 5.0) * 6.5)
    else:
        pb_score = 0.0

    # 2. Gate 1 — EMA 200 Score (0..20)
    d = dist_ema200_pct
    if 2.0 <= d <= 20.0:
        ema_score = 20.0
    elif 0.0 < d < 2.0:
        ema_score = 17.0 + (d / 2.0) * 3.0
    elif 20.0 < d <= 45.0:
        ema_score = 20.0 - ((d - 20.0) / 25.0) * 3.5
    elif d > 45.0:
        ema_score = 15.5
    elif -5.0 <= d <= 0.0:
        ema_score = 6.0 + ((d + 5.0) / 5.0) * 6.0
    elif -12.0 <= d < -5.0:
        ema_score = max(1.0, ((d + 12.0) / 7.0) * 5.0)
    else:
        ema_score = 0.0

    # 3. Gate 2 — RSI(14) Score (0..20)
    r = rsi_14
    if 35.0 <= r <= 45.0:
        rsi_score = 20.0
    elif 30.0 <= r < 35.0:
        rsi_score = 16.0 + ((r - 30.0) / 5.0) * 4.0
    elif 45.0 < r <= 50.0:
        rsi_score = 16.0 + ((50.0 - r) / 5.0) * 4.0
    elif 25.0 <= r < 30.0:
        rsi_score = 9.5 + ((r - 25.0) / 5.0) * 5.5
    elif 50.0 < r <= 58.0:
        rsi_score = 8.0 + ((58.0 - r) / 8.0) * 7.0
    elif 20.0 <= r < 25.0:
        rsi_score = 4.0 + ((r - 20.0) / 5.0) * 5.0
    elif 58.0 < r <= 68.0:
        rsi_score = max(1.5, ((68.0 - r) / 10.0) * 7.0)
    else:
        rsi_score = 0.5

    # 4. Gate 3 — MACD (12, 26, 9) Trigger Score (0..20)
    if macd_status == "bullish_cross":
        macd_score = 20.0
    elif macd_status == "bullish_above":
        macd_score = 18.0 if macd_hist_rising else 14.0
    elif macd_status == "turning_up":
        macd_score = 12.0
    elif macd_hist_rising:
        macd_score = 6.0
    else:
        macd_score = 0.0

    # 5. 1Y Uptrend Momentum Score (0..15)
    eff = effective_1y_pct
    if eff >= 100.0:
        trend_score = 15.0
    elif eff >= 70.0:
        trend_score = 13.0 + ((eff - 70.0) / 30.0) * 2.0
    elif eff >= 50.0:
        trend_score = 11.0 + ((eff - 50.0) / 20.0) * 2.0
    elif eff >= 30.0:
        trend_score = 7.5 + ((eff - 30.0) / 20.0) * 3.5
    elif eff >= 15.0:
        trend_score = 4.5 + ((eff - 15.0) / 15.0) * 3.0
    elif eff >= 0.0:
        trend_score = (eff / 15.0) * 4.5
    else:
        trend_score = 0.0

    # Slight penalty if actual point-to-point 1Y return turned negative
    if return_1y_pct < 0:
        trend_score = max(0.0, trend_score - 3.0)

    total = int(
        round(max(0.0, min(100.0, pb_score + ema_score + rsi_score + macd_score + trend_score)))
    )
    breakdown = {
        "pullback": round(pb_score, 1),
        "ema200": round(ema_score, 1),
        "rsi": round(rsi_score, 1),
        "macd": round(macd_score, 1),
        "momentum_1y": round(trend_score, 1),
    }
    return total, breakdown


def get_tradingview_symbol(ticker: str, category: str, tv_benchmark: str = "") -> str:
    """Resolve the best TradingView chart symbol for an asset."""
    if category == "thai_stocks":
        clean = ticker.upper().replace(".BK", "")
        return f"SET:{clean}"
    if category == "thai_funds":
        return tv_benchmark or "SET:SET"
    return ticker.upper()


def get_alert_symbol(ticker: str, category: str) -> str:
    """Format ticker to match stock-alert-pwa Watchlist sheet conventions."""
    if category == "thai_stocks":
        clean = ticker.upper().replace(".BK", "")
        return f"SET:{clean}"
    return ticker


def analyze_price_series(
    meta: dict[str, str],
    category: str,
    dates: list[dt.date],
    closes: list[float],
    highs: list[float] | None = None,
) -> dict[str, Any] | None:
    """Compute all pullback, momentum, technical, and sparkline metrics for one asset."""
    if len(dates) != len(closes) or len(closes) < 70:
        return None

    # Filter positive finite points while maintaining order
    clean_rows: list[tuple[dt.date, float, float]] = []
    raw_highs = highs if highs is not None and len(highs) == len(closes) else closes
    for d, c, h in zip(dates, closes, raw_highs):
        if c is None or math.isnan(c) or math.isinf(c) or c <= 0:
            continue
        hv = h if (h is not None and not math.isnan(h) and not math.isinf(h) and h >= c) else c
        clean_rows.append((d, float(c), float(hv)))

    if len(clean_rows) < 70:
        return None

    c_dates = [r[0] for r in clean_rows]
    c_closes = [r[1] for r in clean_rows]
    c_highs = [r[2] for r in clean_rows]

    close_s = pd.Series(c_closes, dtype=float)
    latest_date = c_dates[-1]
    current_price = c_closes[-1]
    prev_price = c_closes[-2] if len(c_closes) >= 2 else current_price
    change_1d_pct = ((current_price - prev_price) / prev_price) * 100.0 if prev_price > 0 else 0.0

    # --- 1-Year Window (~365 calendar days) ---
    cutoff_1y = latest_date - dt.timedelta(days=365)
    idx_1y = 0
    for i, d in enumerate(c_dates):
        if d >= cutoff_1y:
            idx_1y = i
            break

    price_1y_ago = c_closes[idx_1y]
    return_1y_pct = ((current_price - price_1y_ago) / price_1y_ago) * 100.0 if price_1y_ago > 0 else 0.0

    closes_1y = c_closes[idx_1y:]
    highs_1y = c_highs[idx_1y:]
    low_52w = min(closes_1y)
    high_52w = max(highs_1y)
    low_idx_1y = int(np.argmin(closes_1y))
    peak_after_low = max(highs_1y[low_idx_1y:]) if low_idx_1y < len(highs_1y) else high_52w
    rally_1y_pct = ((peak_after_low - low_52w) / low_52w) * 100.0 if low_52w > 0 else 0.0

    # Effective 1Y uptrend uses Low-to-Peak rally if asset is still firmly positive YoY
    effective_1y_pct = (
        max(return_1y_pct, rally_1y_pct)
        if return_1y_pct >= PRIMARY_MIN_P2P_WHEN_RALLY
        else return_1y_pct
    )

    # --- 1-2 Month Pullback Window (60 calendar days, ~42 trading days) ---
    cutoff_60d = latest_date - dt.timedelta(days=62)
    idx_60d = max(0, len(c_dates) - 45)
    for i, d in enumerate(c_dates):
        if d >= cutoff_60d:
            idx_60d = i
            break
    if len(c_dates) - idx_60d < 15:
        idx_60d = max(0, len(c_dates) - 35)

    dates_60d = c_dates[idx_60d:]
    closes_60d = c_closes[idx_60d:]
    highs_60d = c_highs[idx_60d:]

    high_60d_idx = int(np.argmax(highs_60d))
    high_60d = max(highs_60d[high_60d_idx], current_price)
    high_60d_date = dates_60d[high_60d_idx].isoformat()
    pullback_pct = ((current_price - high_60d) / high_60d) * 100.0 if high_60d > 0 else 0.0

    # 30-day pullback for additional detail
    cutoff_30d = latest_date - dt.timedelta(days=32)
    idx_30d = max(0, len(c_dates) - 22)
    for i, d in enumerate(c_dates):
        if d >= cutoff_30d:
            idx_30d = i
            break
    high_30d = max(max(c_highs[idx_30d:]), current_price)
    pullback_30d_pct = ((current_price - high_30d) / high_30d) * 100.0 if high_30d > 0 else 0.0

    # --- Technicals: EMA 200, RSI (14) & MACD (12, 26, 9) ---
    ema_period = min(200, len(close_s))
    ema_200 = calculate_ema(close_s, span=ema_period)
    above_ema200 = current_price >= ema_200
    dist_ema200_pct = ((current_price - ema_200) / ema_200) * 100.0 if ema_200 > 0 else 0.0
    rsi_14 = calculate_rsi(close_s, period=14)
    macd_info = calculate_macd(close_s, fast=12, slow=26, signal=9)

    gate1_trend = bool(above_ema200)
    gate2_pullback = bool(30.0 <= rsi_14 <= 50.0)
    gate3_trigger = bool(macd_info["macd_above_signal"])
    gates_passed = int(gate1_trend) + int(gate2_pullback) + int(gate3_trigger)
    all_3_gates = gates_passed == 3

    dip_score, score_breakdown = calculate_dip_score(
        return_1y_pct=return_1y_pct,
        effective_1y_pct=effective_1y_pct,
        pullback_pct=pullback_pct,
        dist_ema200_pct=dist_ema200_pct,
        rsi_14=rsi_14,
        macd_status=macd_info["macd_status"],
        macd_hist_rising=macd_info["macd_hist_rising"],
    )

    cat_info = CATEGORY_META[category]
    dec = cat_info["decimals"]
    macd_dec = 4 if dec >= 4 or abs(macd_info["macd_line"]) < 1.0 else 3

    # Sparkline peak index on the closing curve for clean SVG marker alignment
    spark_high_idx = int(np.argmax(closes_60d))

    # 60-day MACD series aligned 1:1 with sparkline_60d / sparkline_dates
    macd_60d = [round(float(v), macd_dec) for v in macd_info["macd_series"].iloc[idx_60d:].tolist()]
    macd_signal_60d = [round(float(v), macd_dec) for v in macd_info["signal_series"].iloc[idx_60d:].tolist()]
    macd_hist_60d = [round(float(v), macd_dec) for v in macd_info["hist_series"].iloc[idx_60d:].tolist()]

    # Suggested alert targets for stock-alert-pwa integration
    # Buy target: slightly below current dip (-2.5%) or EMA200 support if close
    buy_candidate = current_price * 0.975
    if above_ema200 and 0.0 < dist_ema200_pct <= 6.0:
        buy_candidate = ema_200
    suggested_buy = round(buy_candidate, dec)
    suggested_sell = round(max(high_60d, current_price * 1.15), dec)

    # Suggested Stop Loss: below recent 20-day swing low / EMA 200 support
    recent_low_20d = min(c_closes[-20:]) if len(c_closes) >= 20 else min(c_closes)
    anchor_support = min(recent_low_20d, ema_200) if (above_ema200 and dist_ema200_pct <= 10.0) else recent_low_20d
    raw_stop = anchor_support * 0.98
    min_stop_ratio = 0.88 if category != "thai_funds" else 0.92
    max_stop_ratio = 0.95 if category != "thai_funds" else 0.97
    suggested_stop_loss = round(
        max(buy_candidate * min_stop_ratio, min(raw_stop, buy_candidate * max_stop_ratio)),
        dec,
    )

    ticker = meta["ticker"]
    tv_sym = get_tradingview_symbol(ticker, category, meta.get("tv_benchmark", ""))
    finnomena_url = (
        f"https://www.finnomena.com/fund/{requests.utils.quote(ticker)}"
        if category == "thai_funds"
        else ""
    )

    return {
        "ticker": ticker,
        "display_ticker": ticker.replace(".BK", "") if category == "thai_stocks" else ticker,
        "name": meta.get("name") or ticker,
        "sector": meta.get("sector") or cat_info["label_en"],
        "category": category,
        "currency": cat_info["currency"],
        "decimals": dec,
        "price": round(current_price, dec),
        "prev_close": round(prev_price, dec),
        "change_1d_pct": round(change_1d_pct, 2),
        "last_date": latest_date.isoformat(),
        "return_1y_pct": round(return_1y_pct, 2),
        "rally_1y_pct": round(rally_1y_pct, 2),
        "effective_1y_pct": round(effective_1y_pct, 2),
        "pullback_pct": round(pullback_pct, 2),
        "pullback_30d_pct": round(pullback_30d_pct, 2),
        "high_60d": round(high_60d, dec),
        "high_60d_date": high_60d_date,
        "high_52w": round(high_52w, dec),
        "low_52w": round(low_52w, dec),
        "ema_200": round(ema_200, dec),
        "ema_period": ema_period,
        "above_ema200": bool(above_ema200),
        "dist_ema200_pct": round(dist_ema200_pct, 2),
        "rsi_14": round(rsi_14, 1),
        "macd_line": round(macd_info["macd_line"], macd_dec),
        "macd_signal": round(macd_info["macd_signal"], macd_dec),
        "macd_hist": round(macd_info["macd_hist"], macd_dec),
        "macd_above_signal": macd_info["macd_above_signal"],
        "macd_hist_rising": macd_info["macd_hist_rising"],
        "macd_fresh_cross": macd_info["macd_fresh_cross"],
        "macd_cross_days_ago": macd_info["macd_cross_days_ago"],
        "macd_status": macd_info["macd_status"],
        "macd_label_th": macd_info["macd_label_th"],
        "gate1_trend": gate1_trend,
        "gate2_pullback": gate2_pullback,
        "gate3_trigger": gate3_trigger,
        "gates_passed": gates_passed,
        "all_3_gates": all_3_gates,
        "dip_score": dip_score,
        "score_breakdown": score_breakdown,
        "sparkline_60d": [round(v, dec) for v in closes_60d],
        "sparkline_dates": [d.strftime("%m-%d") for d in dates_60d],
        "sparkline_high_idx": spark_high_idx,
        "macd_60d": macd_60d,
        "macd_signal_60d": macd_signal_60d,
        "macd_hist_60d": macd_hist_60d,
        "suggested_buy": suggested_buy,
        "suggested_sell": suggested_sell,
        "suggested_stop_loss": suggested_stop_loss,
        "tradingview_symbol": tv_sym,
        "finnomena_url": finnomena_url,
        "alert_symbol": get_alert_symbol(ticker, category),
        "alert_type": cat_info["alert_type"],
        # Populated during category selection
        "match_tier": "candidate",
        "match_label": "Candidate",
        "relaxed_reason": "",
        "short_tag": "",
        "is_top10": False,
        "rank": None,
    }


def is_strict_match(rec: dict[str, Any]) -> bool:
    """Check Primary Criteria: 1Y uptrend > +50% AND 1-2M pullback in [-20%, -10%]."""
    return (
        rec["effective_1y_pct"] >= PRIMARY_MIN_1Y_RETURN
        and rec["return_1y_pct"] > 0.0
        and PRIMARY_PULLBACK_MIN <= rec["pullback_pct"] <= PRIMARY_PULLBACK_MAX
    )


def _rank_key(rec: dict[str, Any]) -> tuple[Any, ...]:
    """Ranking priority: Dip Score DESC, 3-Gates Passed DESC, MACD Trigger DESC, 1Y Return DESC."""
    return (
        rec["dip_score"],
        rec.get("gates_passed", 0),
        1 if rec.get("macd_above_signal") else 0,
        rec["effective_1y_pct"],
    )


def select_category_results(
    records: list[dict[str, Any]],
    top_n: int = 10,
    pool_limit: int = 42,
) -> dict[str, Any]:
    """Select Top 10 (Strict first, progressive Relaxed Filter fallback) + frontend filter pool."""
    # Deduplicate by ticker
    unique_map: dict[str, dict[str, Any]] = {}
    for r in records:
        unique_map[r["ticker"]] = r
    all_recs = list(unique_map.values())

    strict = sorted([r for r in all_recs if is_strict_match(r)], key=_rank_key, reverse=True)
    selected: list[dict[str, Any]] = []
    used_tickers: set[str] = set()

    for r in strict[:top_n]:
        copy = dict(r)
        copy["match_tier"] = "strict"
        copy["match_label"] = "Strict Match"
        copy["relaxed_reason"] = ""
        copy["short_tag"] = "1Y ≥ +50%"
        selected.append(copy)
        used_tickers.add(copy["ticker"])

    relaxed_applied = False
    deepest_relax_reason = ""

    if len(selected) < top_n:
        for step in RELAXATION_TIERS:
            if len(selected) >= top_n:
                break
            tier_matches = [
                r
                for r in all_recs
                if r["ticker"] not in used_tickers
                and r["effective_1y_pct"] >= step["min_1y"]
                and r["return_1y_pct"] >= step["min_p2p"]
                and step["pb_min"] <= r["pullback_pct"] <= step["pb_max"]
            ]
            tier_matches.sort(key=_rank_key, reverse=True)
            for r in tier_matches:
                if len(selected) >= top_n:
                    break
                copy = dict(r)
                copy["match_tier"] = step["tier"]
                copy["match_label"] = step["label"]
                copy["relaxed_reason"] = step["reason"]
                copy["short_tag"] = step["short_tag"]
                selected.append(copy)
                used_tickers.add(copy["ticker"])
                if step["tier"] == "relaxed":
                    relaxed_applied = True
                    deepest_relax_reason = step["reason"]

    # Ensure consistent ranking order: Strict Match -> Near Miss -> Relaxed Filter, then Dip Score DESC
    tier_order = {"strict": 0, "near_miss": 1, "relaxed": 2, "candidate": 3}
    selected.sort(
        key=lambda item: (
            tier_order.get(item["match_tier"], 9),
            -_rank_key(item)[0],
            -_rank_key(item)[1],
            -_rank_key(item)[2],
            -_rank_key(item)[3],
        )
    )

    # Assign Top 10 flags & ranks
    for idx, item in enumerate(selected, start=1):
        item["is_top10"] = True
        item["rank"] = idx

    # Build extended candidate pool (so real-time frontend sliders can discover more assets!)
    remaining = [r for r in all_recs if r["ticker"] not in used_tickers]
    remaining.sort(key=_rank_key, reverse=True)
    extra_pool: list[dict[str, Any]] = []
    for r in remaining[: max(0, pool_limit - len(selected))]:
        copy = dict(r)
        if is_strict_match(copy):
            copy["match_tier"] = "strict"
            copy["match_label"] = "Strict Match"
            copy["short_tag"] = "1Y ≥ +50%"
        elif (
            copy["effective_1y_pct"] >= 40.0
            and copy["return_1y_pct"] >= 15.0
            and -25.0 <= copy["pullback_pct"] <= -7.0
        ):
            copy["match_tier"] = "near_miss"
            copy["match_label"] = "Near Miss"
            copy["short_tag"] = "Near Miss"
        else:
            copy["match_tier"] = "candidate"
            copy["match_label"] = "Pool"
            copy["short_tag"] = ""
        copy["is_top10"] = False
        copy["rank"] = None
        extra_pool.append(copy)

    strict_count = len(strict)
    relaxation_note = ""
    if relaxed_applied:
        if strict_count == 0:
            relaxation_note = (
                f"ไม่พบสินทรัพย์ที่ผ่านเกณฑ์หลัก (1Y ≥ +50% และย่อ -10%..-20%) "
                f"จึงเปิดใช้ Relaxed Filter ({deepest_relax_reason}) เพื่อเติมให้ครบ Top {len(selected)}"
            )
        else:
            relaxation_note = (
                f"พบสินทรัพย์ผ่านเกณฑ์หลัก {strict_count} ตัว จึงเปิดใช้ Relaxed Filter "
                f"({deepest_relax_reason}) เติมให้ครบ Top {len(selected)} โดยเรียง Strict Match ไว้บนสุด"
            )
    elif strict_count < top_n and len(selected) > strict_count:
        relaxation_note = (
            f"พบ Strict Match {strict_count} ตัว และเติมด้วย Near Miss ที่ใกล้เกณฑ์หลักมากที่สุดให้ครบ Top {len(selected)}"
        )

    return {
        "total_scanned": len(all_recs),
        "strict_count": strict_count,
        "relaxed_applied": relaxed_applied,
        "relaxation_note": relaxation_note,
        "stale": False,
        "items": selected + extra_pool,
    }


# =============================================================================
# MARKET DATA FETCHERS
# =============================================================================


def _extract_ticker_df(raw_df: pd.DataFrame, ticker: str, single_mode: bool) -> pd.DataFrame | None:
    """Safely extract OHLC DataFrame for one ticker from yfinance download output."""
    if raw_df is None or raw_df.empty:
        return None
    if single_mode:
        if isinstance(raw_df.columns, pd.MultiIndex):
            if ticker in raw_df.columns.get_level_values(0):
                return raw_df[ticker].dropna(how="all")
            if ticker in raw_df.columns.get_level_values(-1):
                return raw_df.xs(ticker, axis=1, level=-1).dropna(how="all")
            return None
        return raw_df.dropna(how="all")

    if isinstance(raw_df.columns, pd.MultiIndex):
        if ticker in raw_df.columns.get_level_values(0):
            return raw_df[ticker].dropna(how="all")
        if ticker in raw_df.columns.get_level_values(-1):
            return raw_df.xs(ticker, axis=1, level=-1).dropna(how="all")
    return None


def fetch_yfinance_category(
    universe: list[dict[str, str]],
    category: str,
    chunk_size: int = 25,
) -> list[dict[str, Any]]:
    """Download 18mo daily history from Yahoo Finance safely (no sqlite cache lock)."""
    if yf is None:
        raise RuntimeError("yfinance is not installed. Run: pip install -r requirements.txt")

    # Isolated tz cache avoids SQLite 'database is locked' errors in multi-ticker runs
    tz_cache_dir = tempfile.mkdtemp(prefix="diphunter_yf_")
    try:
        yf.set_tz_cache_location(tz_cache_dir)
    except Exception:
        pass

    records: list[dict[str, Any]] = []
    failed_metas: list[dict[str, str]] = []

    for start in range(0, len(universe), chunk_size):
        chunk = universe[start : start + chunk_size]
        tickers = [m["ticker"] for m in chunk]
        logger.info("[%s] Fetching yfinance batch %d-%d / %d...", category, start + 1, start + len(chunk), len(universe))
        try:
            raw = yf.download(
                tickers=tickers,
                period="18mo",
                interval="1d",
                group_by="ticker",
                auto_adjust=True,
                threads=False,
                progress=False,
            )
        except Exception as exc:
            logger.warning("[%s] Batch download failed (%s), queueing individual retry", category, exc)
            failed_metas.extend(chunk)
            continue

        single_mode = len(tickers) == 1
        for meta in chunk:
            sub = _extract_ticker_df(raw, meta["ticker"], single_mode)
            if sub is None or "Close" not in sub.columns or len(sub["Close"].dropna()) < 70:
                failed_metas.append(meta)
                continue
            sub = sub.dropna(subset=["Close"])
            dates = [idx.date() for idx in sub.index]
            closes = [float(v) for v in sub["Close"].tolist()]
            highs = (
                [float(v) for v in sub["High"].tolist()]
                if "High" in sub.columns
                else closes
            )
            rec = analyze_price_series(meta, category, dates, closes, highs)
            if rec:
                records.append(rec)

    # Single retry for any tickers missed in batch
    if failed_metas and len(failed_metas) <= 25:
        logger.info("[%s] Retrying %d missed tickers individually...", category, len(failed_metas))
        for meta in failed_metas:
            try:
                hist = yf.Ticker(meta["ticker"]).history(period="18mo", interval="1d", auto_adjust=True)
                if hist is None or hist.empty or "Close" not in hist.columns:
                    continue
                hist = hist.dropna(subset=["Close"])
                dates = [idx.date() for idx in hist.index]
                closes = [float(v) for v in hist["Close"].tolist()]
                highs = [float(v) for v in hist["High"].tolist()] if "High" in hist.columns else closes
                rec = analyze_price_series(meta, category, dates, closes, highs)
                if rec:
                    records.append(rec)
            except Exception as exc:
                logger.debug("[%s] Retry failed for %s: %s", category, meta["ticker"], exc)

    logger.info("[%s] Analyzed %d / %d assets successfully", category, len(records), len(universe))
    return records


def _fetch_sec_latest_nav(session: requests.Session, proj_id: str, sec_api_key: str) -> tuple[dt.date, float] | None:
    """Optional SEC Thailand Open API latest daily NAV fallback when SEC_API_KEY is configured."""
    if not sec_api_key or not proj_id:
        return None
    today = dt.datetime.now(ICT_TZ).date()
    for offset in range(5):
        day = today - dt.timedelta(days=offset)
        url = f"https://api.sec.or.th/FundDailyInfo/{proj_id}/dailynav/{day.isoformat()}"
        try:
            res = session.get(
                url,
                headers={"Ocp-Apim-Subscription-Key": sec_api_key, **HTTP_HEADERS},
                timeout=8,
            )
            if res.status_code == 200:
                payload = res.json()
                val = float(payload.get("last_val") or 0)
                if val > 0:
                    return day, val
        except Exception:
            continue
    return None


def fetch_thai_funds(
    universe: list[dict[str, str]],
    sec_api_key: str = "",
) -> list[dict[str, Any]]:
    """Fetch Thai Mutual Fund daily NAV histories from Finnomena v2 Public API (+ optional SEC fallback)."""
    session = requests.Session()
    session.headers.update(HTTP_HEADERS)

    logger.info("[thai_funds] Fetching Finnomena fund directory...")
    fund_index: dict[str, dict[str, Any]] = {}
    try:
        resp = session.get("https://www.finnomena.com/fn3/api/fund/public/list", timeout=20)
        resp.raise_for_status()
        for entry in resp.json():
            sc = str(entry.get("short_code") or "").strip()
            if sc:
                fund_index[sc.upper()] = entry
                normalized = sc.upper().replace(" ", "").replace("-", "").replace("_", "")
                fund_index.setdefault(normalized, entry)
        logger.info("[thai_funds] Loaded %d funds from Finnomena directory", len(fund_index))
    except Exception as exc:
        logger.error("[thai_funds] Failed to load Finnomena fund list: %s", exc)
        return []

    def _fetch_one(meta: dict[str, str]) -> dict[str, Any] | None:
        code = meta["ticker"]
        key_upper = code.upper()
        key_norm = key_upper.replace(" ", "").replace("-", "").replace("_", "")
        entry = fund_index.get(key_upper) or fund_index.get(key_norm)
        if not entry:
            logger.debug("[thai_funds] Code not found in Finnomena list: %s", code)
            return None

        fund_id = entry["id"]
        official_name = str(entry.get("name_th") or meta.get("name") or code).strip()
        nav_url = f"https://www.finnomena.com/fn3/api/fund/v2/public/funds/{fund_id}/nav/q?range=3Y"

        navs: list[dict[str, Any]] = []
        for attempt in range(3):
            try:
                r = session.get(nav_url, timeout=15)
                if r.status_code == 200:
                    navs = r.json().get("data", {}).get("navs", []) or []
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(1.0 * (attempt + 1))
                    continue
                break
            except Exception:
                time.sleep(0.8 * (attempt + 1))

        if len(navs) < 70:
            return None

        dates: list[dt.date] = []
        values: list[float] = []
        for point in navs:
            raw_d = str(point.get("date") or "")[:10]
            try:
                d_obj = dt.date.fromisoformat(raw_d)
                v = float(point.get("value") or 0)
            except (ValueError, TypeError):
                continue
            if v > 0:
                dates.append(d_obj)
                values.append(v)

        # Optional SEC Thailand freshest NAV check if API key is provided
        if sec_api_key and entry.get("aimc_fund_id"):
            proj_id = "M" + str(entry["aimc_fund_id"]).lstrip("M")
            sec_latest = _fetch_sec_latest_nav(session, proj_id, sec_api_key)
            if sec_latest and (not dates or sec_latest[0] > dates[-1]):
                dates.append(sec_latest[0])
                values.append(sec_latest[1])

        enriched_meta = {**meta, "name": official_name}
        rec = analyze_price_series(enriched_meta, "thai_funds", dates, values, highs=values)
        if rec:
            rec["fund_id"] = fund_id
        return rec

    records: list[dict[str, Any]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
        futures = [executor.submit(_fetch_one, meta) for meta in universe]
        for fut in concurrent.futures.as_completed(futures):
            try:
                res = fut.result()
                if res:
                    records.append(res)
            except Exception as exc:
                logger.debug("[thai_funds] Worker error: %s", exc)

    logger.info("[thai_funds] Analyzed %d / %d Thai mutual funds", len(records), len(universe))
    return records


# =============================================================================
# OFFLINE DETERMINISTIC MOCK GENERATOR (--mock)
# =============================================================================


def _generate_synthetic_series(
    seed: int,
    base_price: float,
    target_1y_rally: float,
    target_pullback: float,
    days: int = 290,
    rebound_bars: int = 0,
) -> tuple[list[dt.date], list[float], list[float]]:
    """Build a realistic synthetic uptrend-then-pullback price series for offline mock testing."""
    rng = np.random.default_rng(seed)
    today = dt.datetime.now(ICT_TZ).date()
    # Generate trading dates (Mon-Fri)
    dates: list[dt.date] = []
    cursor = today
    while len(dates) < days:
        if cursor.weekday() < 5:
            dates.append(cursor)
        cursor -= dt.timedelta(days=1)
    dates.reverse()

    peak_idx = days - int(rng.integers(18, 34))
    peak_price = base_price * (1.0 + target_1y_rally / 100.0)
    end_price = peak_price * (1.0 + target_pullback / 100.0)

    closes = np.zeros(days, dtype=float)
    # Smooth uptrend with natural volatility up to peak_idx
    t_up = np.linspace(0.0, 1.0, peak_idx + 1)
    curve_up = base_price * ((peak_price / base_price) ** (t_up**1.05))
    noise_up = rng.normal(0.0, 0.012, size=peak_idx + 1)
    noise_up[0] = 0.0
    noise_up[-1] = 0.0
    closes[: peak_idx + 1] = curve_up * (1.0 + noise_up)
    closes[peak_idx] = peak_price

    # Controlled pullback from peak_idx to end (with optional bottoming rebound for MACD trigger)
    dip_len = days - peak_idx
    rb = max(0, min(rebound_bars, dip_len - 5))
    if rb > 0:
        trough_idx = days - 1 - rb
        trough_price = end_price * 0.945
        t_down = np.linspace(0.0, 1.0, trough_idx - peak_idx + 1)
        curve_down = peak_price + (trough_price - peak_price) * (t_down**0.88)
        noise_down = rng.normal(0.0, 0.006, size=len(t_down))
        noise_down[0] = 0.0
        noise_down[-1] = 0.0
        closes[peak_idx : trough_idx + 1] = np.minimum(peak_price * 0.998, curve_down * (1.0 + noise_down))
        t_rb = np.linspace(0.0, 1.0, rb + 1)
        closes[trough_idx:] = trough_price + (end_price - trough_price) * (t_rb**0.95)
    else:
        t_dip = np.linspace(0.0, 1.0, dip_len)
        curve_dip = peak_price + (end_price - peak_price) * (t_dip**0.85)
        noise_dip = rng.normal(0.0, 0.008, size=dip_len)
        noise_dip[0] = 0.0
        noise_dip[-1] = 0.0
        closes[peak_idx:] = np.minimum(peak_price * 0.998, curve_dip * (1.0 + noise_dip))

    closes[peak_idx] = peak_price
    closes[-1] = end_price

    highs = closes * (1.0 + np.abs(rng.normal(0.005, 0.004, size=days)))
    highs[peak_idx] = max(highs[peak_idx], peak_price)
    return dates, closes.tolist(), highs.tolist()


def generate_mock_payload() -> dict[str, Any]:
    """Generate a rich, mathematically verified mock screener_results.json for offline preview."""
    now_ict = dt.datetime.now(ICT_TZ)
    specs: dict[str, list[tuple[dict[str, str], float, float, float]]] = {
        "us_stocks": [
            (US_STOCKS[0], 92.0, 88.0, -14.2),   # NVDA
            (US_STOCKS[7], 135.0, 82.0, -15.4),  # AVGO
            (US_STOCKS[12], 32.0, 145.0, -16.8), # PLTR
            (US_STOCKS[16], 72.0, 78.0, -13.1),  # ANET
            (US_STOCKS[25], 68.0, 110.0, -15.9), # VRT
            (US_STOCKS[39], 165.0, 130.0, -17.4),# APP
            (US_STOCKS[55], 88.0, 118.0, -12.6), # VST
            (US_STOCKS[57], 182.0, 96.0, -14.8), # GEV
            (US_STOCKS[59], 315.0, 76.0, -11.9), # AXON
            (US_STOCKS[71], 24.0, 135.0, -18.2), # HOOD
            (US_STOCKS[8], 145.0, 68.0, -13.5),  # TSM
            (US_STOCKS[30], 280.0, 56.0, -12.1), # CRWD
            (US_STOCKS[34], 84.0, 64.0, -16.2),  # NET
            (US_STOCKS[41], 320.0, 72.0, -10.8), # SPOT
            (US_STOCKS[1], 198.0, 28.0, -11.4),  # AAPL (relaxed candidate)
            (US_STOCKS[2], 395.0, 24.0, -12.8),  # MSFT (relaxed candidate)
        ],
        "thai_stocks": [
            (THAI_STOCKS[0], 82.0, 92.0, -14.6),   # DELTA.BK (strict)
            (THAI_STOCKS[4], 4.2, 84.0, -16.3),    # CCET.BK (strict)
            (THAI_STOCKS[2], 7.4, 68.0, -12.4),    # TRUE.BK (strict)
            (THAI_STOCKS[1], 218.0, 44.0, -11.2),  # ADVANC.BK (near miss)
            (THAI_STOCKS[3], 42.0, 42.0, -13.8),   # GULF.BK (near miss)
            (THAI_STOCKS[16], 18.2, 34.0, -10.6),  # KTB.BK (relaxed >30%)
            (THAI_STOCKS[13], 132.0, 27.0, -11.9), # KBANK.BK (relaxed >20%)
            (THAI_STOCKS[8], 11.4, 31.0, -15.1),   # SYNEX.BK (relaxed >30%)
            (THAI_STOCKS[38], 42.0, 24.0, -14.2),  # MOSHI.BK (relaxed >20%)
            (THAI_STOCKS[87], 16.8, 22.0, -12.7),  # WHA.BK (relaxed >20%)
            (THAI_STOCKS[14], 106.0, 19.0, -9.5),  # SCB.BK
            (THAI_STOCKS[20], 40.0, 18.0, -14.0),  # MTC.BK
            (THAI_STOCKS[7], 19.5, 29.0, -17.5),   # COM7.BK
            (THAI_STOCKS[77], 19.2, 26.0, -11.3),  # PR9.BK
        ],
        "foreign_etfs": [
            (FOREIGN_ETFS[11], 195.0, 74.0, -14.8), # SMH
            (FOREIGN_ETFS[35], 34.0, 88.0, -16.1),  # NUKZ
            (FOREIGN_ETFS[39], 34.0, 72.0, -13.5),  # GDX
            (FOREIGN_ETFS[43], 42.0, 95.0, -17.9),  # IBIT
            (FOREIGN_ETFS[18], 48.0, 68.0, -15.2),  # ARKK
            (FOREIGN_ETFS[20], 33.0, 58.0, -12.4),  # AIQ
            (FOREIGN_ETFS[10], 44.0, 64.0, -13.8),  # MAGS
            (FOREIGN_ETFS[12], 192.0, 54.0, -15.6), # SOXX
            (FOREIGN_ETFS[16], 56.0, 52.0, -11.7),  # CIBR
            (FOREIGN_ETFS[36], 27.0, 61.0, -16.9),  # URA
            (FOREIGN_ETFS[0], 445.0, 34.0, -11.2),  # QQQ
            (FOREIGN_ETFS[2], 478.0, 29.0, -10.4),  # VOO
            (FOREIGN_ETFS[13], 525.0, 38.0, -12.5), # VGT
            (FOREIGN_ETFS[38], 228.0, 44.0, -10.9), # GLD
        ],
        "thai_funds": [
            (THAI_FUNDS[10], 14.8, 72.0, -14.5),  # SCBSEMI(A)
            (THAI_FUNDS[11], 12.6, 68.0, -15.2),  # LHSEMICON-A
            (THAI_FUNDS[41], 11.2, 64.0, -13.6),  # KT-MINING
            (THAI_FUNDS[19], 16.4, 58.0, -14.1),  # KT-WTAI-A
            (THAI_FUNDS[36], 15.2, 46.0, -11.8),  # K-GOLD-A(A)
            (THAI_FUNDS[13], 19.5, 42.0, -13.2),  # B-INNOTECH
            (THAI_FUNDS[2], 21.8, 36.0, -12.1),   # SCBNDQ(A)
            (THAI_FUNDS[25], 24.4, 34.0, -15.4),  # ONE-UGG-RA
            (THAI_FUNDS[0], 18.6, 28.0, -10.8),   # K-US500X-A(A)
            (THAI_FUNDS[46], 13.4, 24.0, -13.9),  # K-VIETNAM
            (THAI_FUNDS[62], 19.8, 16.0, -11.2),  # SCBSET
            (THAI_FUNDS[42], 14.9, 21.0, -12.6),  # K-INDIA-A(A)
            (THAI_FUNDS[51], 10.8, 31.0, -16.4),  # K-CHINA-A(A)
            (THAI_FUNDS[8], 15.7, 48.0, -12.9),   # MEGA10-A
        ],
    }

    categories_out: dict[str, Any] = {}
    seed_counter = 100
    rebound_cycle = [7, 5, 3, 0, 6, 4, 0, 8, 2, 0]
    for cat_key, items_spec in specs.items():
        recs = []
        for idx, (meta, base_p, rally_1y, pb) in enumerate(items_spec):
            seed_counter += 7
            rb_bars = rebound_cycle[idx % len(rebound_cycle)]
            dates, closes, highs = _generate_synthetic_series(
                seed_counter, base_p, rally_1y, pb, rebound_bars=rb_bars
            )
            rec = analyze_price_series(meta, cat_key, dates, closes, highs)
            if rec:
                recs.append(rec)
        categories_out[cat_key] = {
            **CATEGORY_META[cat_key],
            **select_category_results(recs, top_n=10, pool_limit=42),
        }

    return {
        "schema_version": "2.0",
        "mode": "sample",
        "generated_at": now_ict.isoformat(),
        "generated_at_ict": now_ict.strftime("%d/%m/%Y %H:%M ICT"),
        "criteria": {
            "min_1y_return_pct": PRIMARY_MIN_1Y_RETURN,
            "pullback_min_pct": PRIMARY_PULLBACK_MIN,
            "pullback_max_pct": PRIMARY_PULLBACK_MAX,
            "ema_period": 200,
            "rsi_period": 14,
            "rsi_zone": [30, 50],
            "macd_params": [12, 26, 9],
        },
        "categories": categories_out,
    }


# =============================================================================
# MAIN PIPELINE
# =============================================================================


def load_previous_results(output_path: Path) -> dict[str, Any]:
    """Load previous screener_results.json if present for resilient fallback."""
    if not output_path.exists():
        return {}
    try:
        with output_path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return {}


def run_live_scan(
    output_path: Path,
    skip_thai_funds: bool = False,
    limit: int | None = None,
    categories: list[str] | None = None,
) -> dict[str, Any]:
    """Execute live scan across requested asset categories (default: all 4) and save JSON output."""
    now_ict = dt.datetime.now(ICT_TZ)
    prev_data = load_previous_results(output_path)
    prev_cats = prev_data.get("categories", {}) if isinstance(prev_data, dict) else {}
    sec_api_key = os.environ.get("SEC_API_KEY", "").strip()

    all_cat_keys = ("us_stocks", "thai_stocks", "foreign_etfs", "thai_funds")
    target_cats = [c for c in (categories or list(all_cat_keys)) if c in all_cat_keys]
    if not target_cats:
        target_cats = list(all_cat_keys)

    universes: dict[str, list[dict[str, str]]] = {
        "us_stocks": US_STOCKS[:limit] if limit else US_STOCKS,
        "thai_stocks": THAI_STOCKS[:limit] if limit else THAI_STOCKS,
        "foreign_etfs": FOREIGN_ETFS[:limit] if limit else FOREIGN_ETFS,
        "thai_funds": THAI_FUNDS[:limit] if limit else THAI_FUNDS,
    }

    categories_out: dict[str, Any] = {}
    for cat_key in target_cats:
        t0 = time.time()
        try:
            if cat_key == "thai_funds":
                if skip_thai_funds:
                    logger.info("[thai_funds] Skipped via SKIP_THAI_FUNDS=true")
                    recs = []
                else:
                    recs = fetch_thai_funds(universes[cat_key], sec_api_key=sec_api_key)
            else:
                recs = fetch_yfinance_category(universes[cat_key], cat_key)
        except Exception as exc:
            logger.error("[%s] Unhandled fetch error: %s", cat_key, exc)
            recs = []

        if recs:
            selected = select_category_results(recs, top_n=10, pool_limit=42)
            categories_out[cat_key] = {**CATEGORY_META[cat_key], **selected}
            logger.info(
                "[%s] Done in %.1fs | scanned=%d | strict=%d | relaxed=%s | exported=%d",
                cat_key,
                time.time() - t0,
                selected["total_scanned"],
                selected["strict_count"],
                selected["relaxed_applied"],
                len(selected["items"]),
            )
        elif cat_key in prev_cats and prev_cats[cat_key].get("items"):
            logger.warning("[%s] Live fetch returned 0 items — preserving previous data as stale", cat_key)
            preserved = dict(prev_cats[cat_key])
            preserved["stale"] = True
            categories_out[cat_key] = preserved
        else:
            categories_out[cat_key] = {
                **CATEGORY_META[cat_key],
                "total_scanned": 0,
                "strict_count": 0,
                "relaxed_applied": False,
                "relaxation_note": "ไม่สามารถดึงข้อมูลได้ชั่วคราว",
                "stale": True,
                "items": [],
            }

    payload = {
        "schema_version": "2.0",
        "mode": "live",
        "generated_at": now_ict.isoformat(),
        "generated_at_ict": now_ict.strftime("%d/%m/%Y %H:%M ICT"),
        "criteria": {
            "min_1y_return_pct": PRIMARY_MIN_1Y_RETURN,
            "pullback_min_pct": PRIMARY_PULLBACK_MIN,
            "pullback_max_pct": PRIMARY_PULLBACK_MAX,
            "ema_period": 200,
            "rsi_period": 14,
            "rsi_zone": [30, 50],
            "macd_params": [12, 26, 9],
        },
        "categories": categories_out,
    }
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Dip Hunter PWA — Daily Market Pullback Screener")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/screener_results.json"),
        help="Output JSON file path (default: data/screener_results.json)",
    )
    parser.add_argument(
        "--mock",
        action="store_true",
        help="Generate offline realistic sample data instead of querying live APIs",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional cap on assets scanned per category (useful for fast local testing)",
    )
    parser.add_argument(
        "--categories",
        type=str,
        default="",
        help="Comma-separated list of categories to scan (e.g. thai_stocks). Default: all 4.",
    )
    args = parser.parse_args()

    skip_th = os.environ.get("SKIP_THAI_FUNDS", "false").lower() == "true"
    cat_list = [c.strip() for c in args.categories.split(",") if c.strip()] or None

    if args.mock:
        logger.info("Generating deterministic sample screener data (--mock)...")
        payload = generate_mock_payload()
        if cat_list:
            payload["categories"] = {
                k: v for k, v in payload["categories"].items() if k in cat_list
            }
    else:
        payload = run_live_scan(
            args.output,
            skip_thai_funds=skip_th,
            limit=args.limit,
            categories=cat_list,
        )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, separators=(",", ":"))

    size_kb = args.output.stat().st_size / 1024.0
    logger.info("Saved %s (%.1f KB)", args.output, size_kb)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
