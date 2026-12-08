#!/usr/bin/env python3
"""Record dispatched Dip Hunter outputs/notifications into data/notification_log.json.

Called automatically by GitHub Actions workflows (daily-scan & PDF email reports)
so workflow.html can display today's real sent outputs.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path
from typing import Any

ICT_TZ = dt.timezone(dt.timedelta(hours=7))

CATEGORY_LABELS: dict[str, str] = {
    "all": "ทุกตลาด (4 หมวด)",
    "us_stocks": "🇺🇸 หุ้นอเมริกา (US Stocks)",
    "thai_stocks": "🇹🇭 หุ้นไทย (SET100)",
    "foreign_etfs": "🌍 กองทุนนอก (Foreign ETFs)",
    "thai_funds": "🏛️ กองทุนไทย (NAV)",
}


def extract_top_picks(scan_json_path: Path | None, category: str) -> tuple[list[str], int, int]:
    """Return (top_picks_labels, total_scanned, strict_count) from a scan JSON file."""
    if not scan_json_path or not scan_json_path.exists():
        return [], 0, 0

    try:
        data = json.loads(scan_json_path.read_text(encoding="utf-8"))
    except Exception:
        return [], 0, 0

    cats = data.get("categories", {})
    if category == "all":
        picks: list[str] = []
        total_scanned = 0
        total_strict = 0
        for key in ("us_stocks", "thai_stocks", "foreign_etfs", "thai_funds"):
            c = cats.get(key)
            if not c:
                continue
            total_scanned += int(c.get("total_scanned", 0))
            total_strict += int(c.get("strict_count", 0))
            items = c.get("items", [])
            if items:
                top = items[0]
                sym = top.get("display_ticker") or top.get("ticker") or "-"
                picks.append(f"{sym} ({top.get('dip_score', '-')})")
        return picks, total_scanned, total_strict

    c = cats.get(category)
    if not c:
        return [], 0, 0
    total_scanned = int(c.get("total_scanned", 0))
    total_strict = int(c.get("strict_count", 0))
    picks = [
        f"{item.get('display_ticker') or item.get('ticker') or '-'} ({item.get('dip_score', '-')})"
        for item in (c.get("items") or [])[:3]
    ]
    return picks, total_scanned, total_strict


def append_notification_log(
    log_path: Path,
    category: str,
    channel: str,
    session: str,
    status: str = "sent",
    summary: str = "",
    scan_json: Path | None = None,
    pdf_filename: str = "",
    now_ict: dt.datetime | None = None,
    max_entries: int = 60,
) -> dict[str, Any]:
    now_ict = now_ict or dt.datetime.now(ICT_TZ)
    date_str = now_ict.strftime("%Y-%m-%d")
    time_str = now_ict.strftime("%H:%M")
    updated_label = now_ict.strftime("%d/%m/%Y %H:%M ICT")

    picks, scanned, strict = extract_top_picks(scan_json, category)
    if not summary:
        if category == "all":
            summary = f"อัปเดต screener_results.json ({scanned} สินทรัพย์ • Strict {strict} ตัว)"
        else:
            summary = f"ส่งรายงาน PDF Top 10 ({scanned} สแกน • Strict {strict} ตัว)"

    entry_id = f"{date_str}-{category}-{session}-{channel.lower().replace(' ', '')}"
    entry: dict[str, Any] = {
        "id": entry_id,
        "date_ict": date_str,
        "time_ict": time_str,
        "category": category,
        "category_label": CATEGORY_LABELS.get(category, category),
        "channel": channel,
        "session": session,
        "status": status,
        "summary": summary,
        "top_picks": picks,
        "pdf_filename": pdf_filename,
    }

    existing_entries: list[dict[str, Any]] = []
    if log_path.exists():
        try:
            old = json.loads(log_path.read_text(encoding="utf-8"))
            existing_entries = [e for e in old.get("entries", []) if e.get("id") != entry_id]
        except Exception:
            existing_entries = []

    entries = [entry, *existing_entries][:max_entries]
    payload = {
        "schema_version": "1.0",
        "updated_at_ict": updated_label,
        "date_ict": date_str,
        "entries": entries,
    }
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(description="Append a dispatched notification entry to notification_log.json")
    parser.add_argument("--log", type=Path, default=Path("data/notification_log.json"))
    parser.add_argument("--category", type=str, required=True)
    parser.add_argument("--channel", type=str, default="PDF Email")
    parser.add_argument("--session", type=str, default="daily")
    parser.add_argument("--status", type=str, default="sent")
    parser.add_argument("--summary", type=str, default="")
    parser.add_argument("--scan-json", type=Path, default=None)
    parser.add_argument("--pdf-filename", type=str, default="")
    args = parser.parse_args()

    payload = append_notification_log(
        log_path=args.log,
        category=args.category,
        channel=args.channel,
        session=args.session,
        status=args.status,
        summary=args.summary,
        scan_json=args.scan_json,
        pdf_filename=args.pdf_filename,
    )
    print(f"Logged notification: {payload['entries'][0]['id']} -> {args.log}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
