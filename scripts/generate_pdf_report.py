#!/usr/bin/env python3
"""Generate a single-page A4 Landscape PDF report for Dip Hunter PWA categories.

Designed initially for Thai Stocks (SET100) morning (10:30 ICT) and close
(17:00 ICT) automated reports, and extensible to any category in
`screener_results.json`.
"""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import sys
from pathlib import Path
from typing import Any

ICT_TZ = dt.timezone(dt.timedelta(hours=7))

THAI_WEEKDAYS = [
    "จันทร์",
    "อังคาร",
    "พุธ",
    "พฤหัสบดี",
    "ศุกร์",
    "เสาร์",
    "อาทิตย์",
]

THAI_MONTHS_SHORT = [
    "",
    "ม.ค.",
    "ก.พ.",
    "มี.ค.",
    "เม.ย.",
    "พ.ค.",
    "มิ.ย.",
    "ก.ค.",
    "ส.ค.",
    "ก.ย.",
    "ต.ค.",
    "พ.ย.",
    "ธ.ค.",
]

SESSION_META: dict[str, dict[str, str]] = {
    "morning": {
        "badge": "รอบเช้า • เปิดตลาด +30 นาที (10:30 น.)",
        "badge_us": "รอบเปิดตลาดสหรัฐฯ • 22:00 น. ICT",
        "short": "Morning",
        "email_th": "รอบเช้า 10:30 น.",
        "email_us": "รอบเปิดตลาด US 22:00 น.",
        "accent": "#0284c7",
    },
    "midday": {
        "badge": "รอบปิดเช้า • พักเที่ยง +30 นาที (13:00 น.)",
        "badge_us": "รอบกลางวัน • สรุปตลาดสหรัฐฯ",
        "short": "Midday",
        "email_th": "รอบปิดเช้า 13:00 น.",
        "email_us": "รอบกลางวัน US",
        "accent": "#0891b2",
    },
    "afternoon": {
        "badge": "รอบเปิดบ่าย • ตลาดเปิด +30 นาที (14:30 น.)",
        "badge_us": "รอบบ่าย • สรุปตลาดสหรัฐฯ",
        "short": "Afternoon",
        "email_th": "รอบเปิดบ่าย 14:30 น.",
        "email_us": "รอบบ่าย US",
        "accent": "#2563eb",
    },
    "close": {
        "badge": "รอบเย็น • ปิดตลาด +30 นาที (17:00 น.)",
        "badge_us": "รอบสรุปปิดตลาดสหรัฐฯ • 06:00 น. ICT",
        "short": "Close",
        "email_th": "รอบเย็น 17:00 น.",
        "email_us": "รอบสรุปปิดตลาด US 06:00 น.",
        "accent": "#0f766e",
    },
    "daily": {
        "badge": "รอบค่ำประจำวัน • NAV ล่าสุด 20:30 น. (ตัดรอบ 15:30 น.)",
        "badge_us": "รอบบ่ายประจำวัน • อัปเดตวันถัดไป 14:00 น. (ตัดรอบ 15:30 น.)",
        "short": "Daily",
        "email_th": "รอบค่ำ 20:30 น. (NAV ล่าสุด • ตัดรอบ 15:30 น.)",
        "email_us": "รอบบ่าย 14:00 น. (วันถัดไป • ตัดรอบ 15:30 น.)",
        "accent": "#7c3aed",
    },
    "manual": {
        "badge": "รอบพิเศษ • สั่งสร้างรายงานด้วยตนเอง",
        "badge_us": "รอบพิเศษ • สั่งสร้างรายงานด้วยตนเอง",
        "short": "Manual",
        "email_th": "รอบพิเศษ",
        "email_us": "รอบพิเศษ",
        "accent": "#4f46e5",
    },
}


def get_session_info(session: str, category_key: str = "thai_stocks") -> dict[str, str]:
    """Return session badge/accent/email label tailored to Thai vs US markets."""
    base = SESSION_META.get(session, SESSION_META["manual"])
    is_us = category_key in ("us_stocks", "foreign_etfs")
    return {
        "badge": base["badge_us"] if is_us else base["badge"],
        "short": base["short"],
        "email_label": base["email_us"] if is_us else base["email_th"],
        "accent": base["accent"],
    }


CURRENCY_SYMBOLS: dict[str, str] = {
    "THB": "฿",
    "USD": "$",
}


def format_thai_datetime(now_ict: dt.datetime) -> str:
    wd = THAI_WEEKDAYS[now_ict.weekday()]
    month = THAI_MONTHS_SHORT[now_ict.month]
    be_year = now_ict.year + 543
    return f"วัน{wd} {now_ict.day} {month} {be_year} • {now_ict.strftime('%H:%M')} น. ICT"


def fmt_price(val: Any, decimals: int = 2, cur_sym: str = "฿") -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "-"
    return f"{cur_sym}{num:,.{decimals}f}"


def fmt_signed_pct(val: Any, decimals: int = 1) -> str:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return "-"
    sign = "+" if num > 0 else ""
    return f"{sign}{num:.{decimals}f}%"


def compute_price_plan(item: dict[str, Any]) -> dict[str, float]:
    """Extract or derive Buy, Stop Loss, Sell targets and Risk/Reward ratio."""
    price = float(item.get("price") or 0.0)
    dec = int(item.get("decimals") or 2)

    buy = item.get("suggested_buy")
    if buy is None:
        buy = round(price * 0.975, dec)
    buy = float(buy)

    sell = item.get("suggested_sell")
    if sell is None:
        high_60d = float(item.get("high_60d") or 0.0)
        sell = round(max(high_60d, price * 1.15), dec)
    sell = float(sell)

    stop = item.get("suggested_stop_loss")
    if stop is None:
        stop = round(buy * 0.93, dec)
    stop = float(stop)

    buy_pct = ((buy - price) / price * 100.0) if price > 0 else 0.0
    stop_pct = ((stop - price) / price * 100.0) if price > 0 else 0.0
    sell_pct = ((sell - price) / price * 100.0) if price > 0 else 0.0

    # Risk/Reward from current price (fallback to buy price if price <= stop)
    risk = max(price - stop, 0.0)
    reward = max(sell - price, 0.0)
    rr = (reward / risk) if risk > 1e-6 else 0.0

    return {
        "price": price,
        "buy": buy,
        "stop": stop,
        "sell": sell,
        "buy_pct": buy_pct,
        "stop_pct": stop_pct,
        "sell_pct": sell_pct,
        "rr": rr,
    }


def get_top10_items(cat_data: dict[str, Any]) -> list[dict[str, Any]]:
    """Return up to 10 Top 10 items from a category payload."""
    items = cat_data.get("items") or []
    top10 = [it for it in items if it.get("is_top10")]
    if not top10:
        top10 = items[:10]
    top10.sort(key=lambda x: (x.get("rank") or 999, -(x.get("dip_score") or 0)))
    return top10[:10]


def _tier_badge_html(item: dict[str, Any]) -> str:
    tier = (item.get("match_tier") or "relaxed").lower()
    if tier == "strict":
        return '<span class="badge badge-strict">Strict</span>'
    if tier == "near_miss":
        return '<span class="badge badge-near">Near Miss</span>'
    tag = html.escape(str(item.get("short_tag") or "Relaxed"))
    return f'<span class="badge badge-relaxed">{tag}</span>'


def _score_class(score: float) -> str:
    if score >= 80:
        return "score-high"
    if score >= 65:
        return "score-mid"
    return "score-low"


def _macd_chip(item: dict[str, Any]) -> tuple[str, str]:
    status = str(item.get("macd_status") or "bearish")
    if status == "bullish_cross":
        return "MACD ตัดขึ้น", "chip-pass"
    if status == "bullish_above":
        return "MACD > Sig", "chip-pass"
    if status == "turning_up":
        return "MACD งัดขึ้น", "chip-warn"
    return "MACD รอ", "chip-muted"


def build_report_html(
    payload: dict[str, Any],
    category_key: str = "thai_stocks",
    session: str = "morning",
    generated_at: dt.datetime | None = None,
) -> str:
    """Render complete HTML document for WeasyPrint PDF conversion."""
    categories = payload.get("categories") or {}
    if category_key not in categories:
        raise KeyError(f"Category '{category_key}' not found in screener data")

    cat = categories[category_key]
    top10 = get_top10_items(cat)
    now_ict = generated_at or dt.datetime.now(ICT_TZ)
    session_info = get_session_info(session, category_key)

    label_th = str(cat.get("label_th") or "หุ้นไทย")
    label_en = str(cat.get("label_en") or "Thai Stocks (SET100)")
    cur_code = str(cat.get("currency") or "THB")
    cur_sym = CURRENCY_SYMBOLS.get(cur_code, "")
    decimals = int(cat.get("decimals") or 2)

    total_scanned = int(cat.get("total_scanned") or 0)
    strict_count = int(cat.get("strict_count") or 0)
    all3_count = sum(1 for it in top10 if it.get("all_3_gates"))
    avg_score = (
        sum(float(it.get("dip_score") or 0) for it in top10) / len(top10)
        if top10
        else 0.0
    )
    relaxation_note = str(cat.get("relaxation_note") or "").strip()
    data_date = str(top10[0].get("last_date") or "") if top10 else ""

    rows_html: list[str] = []
    for idx, item in enumerate(top10, start=1):
        rank = item.get("rank") or idx
        ticker = html.escape(str(item.get("display_ticker") or item.get("ticker") or "-"))
        name = html.escape(str(item.get("name") or ""))
        sector = html.escape(str(item.get("sector") or ""))
        change_1d = float(item.get("change_1d_pct") or 0.0)
        change_cls = "val-pos" if change_1d > 0 else ("val-neg" if change_1d < 0 else "val-flat")

        pb = float(item.get("pullback_pct") or 0.0)
        ret_1y = float(item.get("return_1y_pct") or 0.0)
        ret_cls = "val-pos" if ret_1y >= 0 else "val-neg"

        gate1 = bool(item.get("gate1_trend"))
        gate2 = bool(item.get("gate2_pullback"))
        rsi_val = float(item.get("rsi_14") or 0.0)
        macd_text, macd_cls = _macd_chip(item)

        score = float(item.get("dip_score") or 0)
        plan = compute_price_plan(item)

        ema_chip_cls = "chip-pass" if gate1 else "chip-fail"
        ema_chip_txt = "EMA ✓" if gate1 else "EMA ✗"
        rsi_chip_cls = "chip-pass" if gate2 else "chip-muted"
        rsi_chip_txt = f"RSI {rsi_val:.0f}"

        rr_str = f"R:R {plan['rr']:.1f}x" if plan["rr"] > 0 else "R:R -"
        row_cls = "row-alt" if idx % 2 == 0 else ""

        rows_html.append(
            f"""
            <tr class="{row_cls}">
              <td class="col-rank">
                <div class="rank-num">{rank}</div>
                {_tier_badge_html(item)}
              </td>
              <td class="col-asset">
                <div class="ticker">{ticker}</div>
                <div class="asset-name">{name}</div>
                <div class="asset-sector">{sector}</div>
              </td>
              <td class="col-num">
                <div class="price-main">{fmt_price(plan['price'], decimals, cur_sym)}</div>
                <div class="sub-val {change_cls}">{fmt_signed_pct(change_1d, 2)} (1D)</div>
              </td>
              <td class="col-num">
                <div class="pb-main">{fmt_signed_pct(pb, 1)}</div>
                <div class="sub-val {ret_cls}">1Y {fmt_signed_pct(ret_1y, 1)}</div>
              </td>
              <td class="col-gates">
                <div class="chips-wrap">
                  <span class="chip {ema_chip_cls}">{ema_chip_txt}</span>
                  <span class="chip {rsi_chip_cls}">{rsi_chip_txt}</span>
                  <span class="chip {macd_cls}">{html.escape(macd_text)}</span>
                </div>
              </td>
              <td class="col-score">
                <span class="score-pill {_score_class(score)}">{score:.0f}</span>
              </td>
              <td class="col-plan col-buy">
                <div class="plan-price plan-buy">{fmt_price(plan['buy'], decimals, cur_sym)}</div>
                <div class="sub-val val-muted">{fmt_signed_pct(plan['buy_pct'], 1)}</div>
              </td>
              <td class="col-plan col-stop">
                <div class="plan-price plan-stop">{fmt_price(plan['stop'], decimals, cur_sym)}</div>
                <div class="sub-val val-neg">{fmt_signed_pct(plan['stop_pct'], 1)}</div>
              </td>
              <td class="col-plan col-sell">
                <div class="plan-price plan-sell">{fmt_price(plan['sell'], decimals, cur_sym)}</div>
                <div class="sub-val val-pos">{fmt_signed_pct(plan['sell_pct'], 1)} • {rr_str}</div>
              </td>
            </tr>
            """
        )

    if not rows_html:
        rows_html.append(
            '<tr><td colspan="9" class="empty-row">ไม่พบข้อมูลหุ้นในหมวดหมู่นี้</td></tr>'
        )

    relax_banner = (
        f'<div class="note-banner">หมายเหตุการคัดกรอง: {html.escape(relaxation_note)}</div>'
        if relaxation_note
        else ""
    )

    data_date_chip = (
        f" • ข้อมูลราคาล่าสุด: {html.escape(data_date)}" if data_date else ""
    )

    return f"""<!DOCTYPE html>
<html lang="th">
<head>
  <meta charset="UTF-8" />
  <title>Dip Hunter Report — {html.escape(label_th)} Top 10</title>
  <style>
    @page {{
      size: A4 landscape;
      margin: 7.5mm 10mm 7.5mm 10mm;
    }}
    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}
    body {{
      font-family: "Noto Sans Thai", "Noto Sans", "Garuda", "Loma", sans-serif;
      color: #0f172a;
      background: #ffffff;
      font-size: 9pt;
      line-height: 1.3;
    }}
    .header {{
      background: #0f172a;
      color: #f8fafc;
      border-radius: 8px;
      padding: 9px 14px;
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-bottom: 8px;
    }}
    .brand-row {{
      display: flex;
      align-items: center;
      gap: 8px;
      margin-bottom: 2px;
    }}
    .brand-tag {{
      background: #10b981;
      color: #052e16;
      font-weight: 700;
      font-size: 7.4pt;
      padding: 2px 7px;
      border-radius: 4px;
      letter-spacing: 0.4px;
    }}
    .header h1 {{
      font-size: 13.5pt;
      font-weight: 700;
      color: #ffffff;
    }}
    .header-sub {{
      font-size: 8pt;
      color: #cbd5e1;
    }}
    .header-right {{
      text-align: right;
    }}
    .session-pill {{
      display: inline-block;
      background: {session_info['accent']};
      color: #ffffff;
      font-weight: 700;
      font-size: 8.3pt;
      padding: 2.5px 10px;
      border-radius: 999px;
      margin-bottom: 3px;
    }}
    .timestamp {{
      font-size: 7.8pt;
      color: #cbd5e1;
    }}

    .kpi-grid {{
      display: flex;
      gap: 8px;
      margin-bottom: 7px;
    }}
    .kpi-card {{
      flex: 1;
      background: #f8fafc;
      border: 1px solid #e2e8f0;
      border-radius: 6px;
      padding: 5px 10px;
    }}
    .kpi-label {{
      font-size: 7.2pt;
      color: #64748b;
    }}
    .kpi-val {{
      font-size: 11pt;
      font-weight: 700;
      color: #0f172a;
    }}
    .kpi-val.accent-green {{
      color: #059669;
    }}
    .kpi-val.accent-blue {{
      color: #0284c7;
    }}

    .note-banner {{
      background: #fffbeb;
      border: 1px solid #fde68a;
      color: #92400e;
      font-size: 7.5pt;
      padding: 3.5px 10px;
      border-radius: 5px;
      margin-bottom: 6px;
    }}

    table {{
      width: 100%;
      border-collapse: collapse;
      border: 1px solid #cbd5e1;
      border-radius: 6px;
      overflow: hidden;
    }}
    thead th {{
      background: #1e293b;
      color: #f1f5f9;
      font-size: 7.8pt;
      font-weight: 700;
      padding: 6px 6px;
      text-align: left;
      border-bottom: 2px solid #0f172a;
    }}
    thead th.th-num, thead th.th-plan {{
      text-align: right;
    }}
    thead th.th-center {{
      text-align: center;
    }}
    tbody td {{
      padding: 3.2px 5.5px;
      border-bottom: 1px solid #e2e8f0;
      vertical-align: middle;
    }}
    tbody tr.row-alt {{
      background: #f8fafc;
    }}

    .col-rank {{
      width: 7%;
      text-align: center;
    }}
    .rank-num {{
      font-size: 9.6pt;
      font-weight: 700;
      color: #0f172a;
      line-height: 1.08;
    }}
    .badge {{
      display: inline-block;
      font-size: 6.2pt;
      font-weight: 700;
      padding: 1px 4px;
      border-radius: 3px;
      margin-top: 1.5px;
      white-space: nowrap;
    }}
    .badge-strict {{
      background: #dcfce7;
      color: #166534;
    }}
    .badge-near {{
      background: #fef3c7;
      color: #92400e;
    }}
    .badge-relaxed {{
      background: #e2e8f0;
      color: #475569;
    }}

    .col-asset {{
      width: 18%;
    }}
    .ticker {{
      font-size: 9.6pt;
      font-weight: 700;
      color: #0f172a;
      line-height: 1.1;
    }}
    .asset-name {{
      font-size: 7.4pt;
      color: #334155;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 140px;
      line-height: 1.2;
    }}
    .asset-sector {{
      font-size: 6.6pt;
      color: #64748b;
      line-height: 1.15;
    }}

    .col-num {{
      width: 10%;
      text-align: right;
      white-space: nowrap;
    }}
    .price-main {{
      font-size: 9.3pt;
      font-weight: 700;
      color: #0f172a;
    }}
    .pb-main {{
      font-size: 9.2pt;
      font-weight: 700;
      color: #b45309;
    }}
    .sub-val {{
      font-size: 7pt;
      margin-top: 0.5px;
    }}
    .val-pos {{
      color: #059669;
      font-weight: 600;
    }}
    .val-neg {{
      color: #dc2626;
      font-weight: 600;
    }}
    .val-flat, .val-muted {{
      color: #64748b;
    }}

    .col-gates {{
      width: 19%;
      white-space: nowrap;
    }}
    .chips-wrap {{
      display: flex;
      flex-wrap: nowrap;
      gap: 2.5px;
      align-items: center;
    }}
    .chip {{
      font-size: 6.5pt;
      font-weight: 600;
      padding: 1px 4px;
      border-radius: 3px;
      white-space: nowrap;
    }}
    .chip-pass {{
      background: #dcfce7;
      color: #166534;
    }}
    .chip-warn {{
      background: #fef3c7;
      color: #92400e;
    }}
    .chip-fail {{
      background: #fee2e2;
      color: #991b1b;
    }}
    .chip-muted {{
      background: #f1f5f9;
      color: #475569;
    }}

    .col-score {{
      width: 6%;
      text-align: center;
    }}
    .score-pill {{
      display: inline-block;
      min-width: 28px;
      padding: 2px 5px;
      border-radius: 5px;
      font-size: 9.4pt;
      font-weight: 700;
      text-align: center;
    }}
    .score-high {{
      background: #059669;
      color: #ffffff;
    }}
    .score-mid {{
      background: #0284c7;
      color: #ffffff;
    }}
    .score-low {{
      background: #d97706;
      color: #ffffff;
    }}

    .col-plan {{
      width: 10%;
      text-align: right;
      white-space: nowrap;
    }}
    .col-buy {{
      background: rgba(16, 185, 129, 0.05);
    }}
    .col-stop {{
      background: rgba(239, 68, 68, 0.05);
    }}
    .col-sell {{
      background: rgba(59, 130, 246, 0.05);
    }}
    .plan-price {{
      font-size: 9.5pt;
      font-weight: 700;
    }}
    .plan-buy {{
      color: #047857;
    }}
    .plan-stop {{
      color: #b91c1c;
    }}
    .plan-sell {{
      color: #1d4ed8;
    }}

    .empty-row {{
      text-align: center;
      padding: 20px;
      color: #64748b;
    }}

    .footer {{
      margin-top: 8px;
      padding-top: 6px;
      border-top: 1px solid #e2e8f0;
      display: flex;
      justify-content: space-between;
      align-items: flex-end;
      font-size: 7.2pt;
      color: #64748b;
    }}
    .footer-left {{
      max-width: 72%;
    }}
    .footer-right {{
      text-align: right;
    }}
    .footer strong {{
      color: #334155;
    }}
  </style>
</head>
<body>
  <div class="header">
    <div>
      <div class="brand-row">
        <span class="brand-tag">DIP HUNTER PWA</span>
        <h1>รายงานคัดกรอง{html.escape(label_th)} ({html.escape(label_en)}) — Top 10</h1>
      </div>
      <div class="header-sub">
        กลยุทธ์ซื้อตอนย่อในเทรนด์ขาขึ้น (Buy-the-Dip) • สูตร 3 ด่าน: ดูทาง (EMA 200) • รอย่อ (RSI 30–50) • ลั่นไก (MACD){data_date_chip}
      </div>
    </div>
    <div class="header-right">
      <div class="session-pill">{html.escape(session_info['badge'])}</div>
      <div class="timestamp">{html.escape(format_thai_datetime(now_ict))}</div>
    </div>
  </div>

  <div class="kpi-grid">
    <div class="kpi-card">
      <div class="kpi-label">สแกนทั้งหมด</div>
      <div class="kpi-val">{total_scanned:,} ตัว</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">ผ่านเกณฑ์หลัก (Strict Match)</div>
      <div class="kpi-val accent-green">{strict_count} ตัว</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">ผ่านครบ 3 ด่าน (Top 10)</div>
      <div class="kpi-val accent-blue">{all3_count} / {len(top10)} ตัว</div>
    </div>
    <div class="kpi-card">
      <div class="kpi-label">Dip Score เฉลี่ย Top 10</div>
      <div class="kpi-val">{avg_score:.1f} / 100</div>
    </div>
  </div>

  {relax_banner}

  <table>
    <thead>
      <tr>
        <th class="th-center">#</th>
        <th>หุ้น / กลุ่มธุรกิจ</th>
        <th class="th-num">ราคาล่าสุด</th>
        <th class="th-num">ย่อจาก High</th>
        <th>สถานะ 3 ด่าน</th>
        <th class="th-center">Score</th>
        <th class="th-plan">แนวรับ (Buy)</th>
        <th class="th-plan">Stop Loss</th>
        <th class="th-plan">เป้าขาย (Sell)</th>
      </tr>
    </thead>
    <tbody>
      {''.join(rows_html)}
    </tbody>
  </table>

  <div class="footer">
    <div class="footer-left">
      <strong>คำอธิบายแผนราคา:</strong> แนวรับ (Buy) = ต่ำกว่าราคาปัจจุบัน 2.5% หรือแนวรับ EMA 200 •
      Stop Loss = ใต้จุดต่ำสุด 20 วัน / EMA 200 (-2%) • เป้าขาย (Sell) = High 60 วัน หรือ +15% •
      R:R = อัตราส่วนกำไรคาดหวังต่อความเสี่ยงจากราคาปัจจุบัน<br />
      <em>หมายเหตุ: รายงานนี้สร้างขึ้นโดยอัตโนมัติเพื่อประกอบการวิเคราะห์เท่านั้น ไม่ใช่คำแนะนำการซื้อขายหลักทรัพย์</em>
    </div>
    <div class="footer-right">
      <strong>Dip Hunter PWA</strong><br />
      prawitkeng-cmyk.github.io/dip-hunter-pwa
    </div>
  </div>
</body>
</html>
"""


def generate_pdf(
    input_json: Path,
    output_pdf: Path,
    category_key: str = "thai_stocks",
    session: str = "morning",
) -> Path:
    """Read screener JSON and render PDF to output_pdf."""
    import weasyprint  # Lazy import so unit tests without weasyprint can still test HTML

    with input_json.open("r", encoding="utf-8") as fh:
        payload = json.load(fh)

    html_str = build_report_html(
        payload=payload,
        category_key=category_key,
        session=session,
    )

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    weasyprint.HTML(string=html_str).write_pdf(str(output_pdf))
    return output_pdf


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Dip Hunter Top 10 PDF report")
    parser.add_argument(
        "--input",
        type=Path,
        default=Path("data/screener_results.json"),
        help="Input screener JSON path",
    )
    parser.add_argument(
        "--category",
        type=str,
        default="thai_stocks",
        help="Category key to render (default: thai_stocks)",
    )
    parser.add_argument(
        "--session",
        type=str,
        choices=["morning", "midday", "afternoon", "close", "daily", "manual"],
        default="morning",
        help="Market session label (morning/midday/afternoon/close/daily/manual)",
    )
    parser.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output PDF file path",
    )
    args = parser.parse_args()

    out = generate_pdf(
        input_json=args.input,
        output_pdf=args.output,
        category_key=args.category,
        session=args.session,
    )
    size_kb = out.stat().st_size / 1024.0
    print(f"Generated PDF: {out} ({size_kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
