#!/usr/bin/env python3
"""Send Dip Hunter PDF report via Gmail SMTP with an HTML summary body."""

from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Any

# Allow importing sibling helpers when run directly
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from generate_pdf_report import (  # noqa: E402
    CURRENCY_SYMBOLS,
    ICT_TZ,
    SESSION_META,
    compute_price_plan,
    fmt_price,
    fmt_signed_pct,
    format_thai_datetime,
    get_top10_items,
)

DEFAULT_RECIPIENT = "prawitkeng@gmail.com"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465


def build_email_message(
    pdf_path: Path,
    json_path: Path,
    to_email: str,
    from_email: str,
    category_key: str = "thai_stocks",
    session: str = "morning",
    now_ict: dt.datetime | None = None,
) -> EmailMessage:
    """Build MIME EmailMessage with plain-text fallback, HTML summary, and PDF attachment."""
    now_ict = now_ict or dt.datetime.now(ICT_TZ)
    session_info = SESSION_META.get(session, SESSION_META["manual"])

    with json_path.open("r", encoding="utf-8") as fh:
        payload: dict[str, Any] = json.load(fh)

    cat = (payload.get("categories") or {}).get(category_key, {})
    label_th = str(cat.get("label_th") or "หุ้นไทย")
    cur_sym = CURRENCY_SYMBOLS.get(str(cat.get("currency") or "THB"), "฿")
    decimals = int(cat.get("decimals") or 2)
    top10 = get_top10_items(cat)

    date_str = now_ict.strftime("%d/%m/%Y")
    session_th = (
        "รอบเช้า 10:30 น."
        if session == "morning"
        else ("รอบเย็น 17:00 น." if session == "close" else "รอบพิเศษ")
    )
    subject = f"[Dip Hunter] รายงาน{label_th} Top 10 ({session_th}) — {date_str}"

    # Plain-text summary
    text_lines = [
        f"Dip Hunter — รายงานคัดกรอง{label_th} Top 10 ({session_info['badge']})",
        f"เวลาสร้างรายงาน: {format_thai_datetime(now_ict)}",
        "",
        "Top 5 ไฮไลท์ (ดูตารางเต็ม 10 ตัวและแผนราคาได้ในไฟล์ PDF ที่แนบมา):",
    ]
    for idx, item in enumerate(top10[:5], start=1):
        plan = compute_price_plan(item)
        ticker = item.get("display_ticker") or item.get("ticker")
        text_lines.append(
            f"{idx}. {ticker} | ราคา {fmt_price(plan['price'], decimals, cur_sym)} "
            f"| ย่อ {fmt_signed_pct(item.get('pullback_pct'), 1)} "
            f"| Score {item.get('dip_score')} "
            f"| แนวรับ {fmt_price(plan['buy'], decimals, cur_sym)} "
            f"| SL {fmt_price(plan['stop'], decimals, cur_sym)} "
            f"| เป้าขาย {fmt_price(plan['sell'], decimals, cur_sym)}"
        )
    text_lines.extend(
        [
            "",
            "เปิดเว็บ Dip Hunter PWA: https://prawitkeng-cmyk.github.io/dip-hunter-pwa/",
        ]
    )

    # Compact HTML email body
    rows_html = []
    for idx, item in enumerate(top10, start=1):
        plan = compute_price_plan(item)
        ticker = html.escape(str(item.get("display_ticker") or item.get("ticker") or "-"))
        name = html.escape(str(item.get("name") or ""))
        bg = "#f8fafc" if idx % 2 == 0 else "#ffffff"
        rows_html.append(
            f"<tr style='background:{bg};'>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:center;font-weight:700;'>{idx}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;'><strong>{ticker}</strong><br/>"
            f"<span style='font-size:11px;color:#64748b;'>{name}</span></td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;font-weight:600;'>{fmt_price(plan['price'], decimals, cur_sym)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;color:#b45309;font-weight:600;'>{fmt_signed_pct(item.get('pullback_pct'), 1)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:center;font-weight:700;color:#059669;'>{item.get('dip_score', 0)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;color:#047857;font-weight:600;'>{fmt_price(plan['buy'], decimals, cur_sym)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;color:#b91c1c;font-weight:600;'>{fmt_price(plan['stop'], decimals, cur_sym)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e2e8f0;text-align:right;color:#1d4ed8;font-weight:600;'>{fmt_price(plan['sell'], decimals, cur_sym)}</td>"
            f"</tr>"
        )

    html_body = f"""<!DOCTYPE html>
<html lang="th">
<body style="font-family:'Noto Sans Thai',Tahoma,Arial,sans-serif;color:#0f172a;background:#f1f5f9;margin:0;padding:16px;">
  <div style="max-width:720px;margin:0 auto;background:#ffffff;border-radius:10px;overflow:hidden;border:1px solid #e2e8f0;">
    <div style="background:#0f172a;color:#ffffff;padding:16px 20px;">
      <div style="font-size:11px;color:#10b981;font-weight:700;letter-spacing:0.5px;">DIP HUNTER PWA • AUTOMATED REPORT</div>
      <div style="font-size:18px;font-weight:700;margin-top:4px;">รายงานคัดกรอง{html.escape(label_th)} Top 10</div>
      <div style="font-size:12px;color:#cbd5e1;margin-top:4px;">{html.escape(session_info['badge'])} • {html.escape(format_thai_datetime(now_ict))}</div>
    </div>
    <div style="padding:16px 20px;">
      <p style="margin:0 0 12px 0;font-size:13px;color:#334155;">
        แนบไฟล์รายงานฉบับเต็ม <strong>{html.escape(pdf_path.name)}</strong> (ตารางสรุป Top 10 + แผนราคา แนวรับ / Stop Loss / เป้าขาย) เรียบร้อยแล้วครับ
      </p>
      <table style="width:100%;border-collapse:collapse;font-size:12px;border:1px solid #e2e8f0;">
        <thead>
          <tr style="background:#1e293b;color:#f8fafc;">
            <th style="padding:7px 8px;text-align:center;">#</th>
            <th style="padding:7px 8px;text-align:left;">หุ้น</th>
            <th style="padding:7px 8px;text-align:right;">ราคา</th>
            <th style="padding:7px 8px;text-align:right;">ย่อตัว</th>
            <th style="padding:7px 8px;text-align:center;">Score</th>
            <th style="padding:7px 8px;text-align:right;">แนวรับ</th>
            <th style="padding:7px 8px;text-align:right;">Stop Loss</th>
            <th style="padding:7px 8px;text-align:right;">เป้าขาย</th>
          </tr>
        </thead>
        <tbody>
          {''.join(rows_html)}
        </tbody>
      </table>
      <div style="margin-top:14px;text-align:center;">
        <a href="https://prawitkeng-cmyk.github.io/dip-hunter-pwa/" style="display:inline-block;background:#0f172a;color:#ffffff;text-decoration:none;padding:9px 18px;border-radius:6px;font-size:12px;font-weight:700;">
          เปิดดูกราฟและรายละเอียดใน Dip Hunter PWA
        </a>
      </div>
      <p style="margin:14px 0 0 0;font-size:11px;color:#64748b;text-align:center;">
        ข้อมูลนี้สร้างขึ้นอัตโนมัติเพื่อประกอบการวิเคราะห์เท่านั้น ไม่ใช่คำแนะนำการลงทุน
      </p>
    </div>
  </div>
</body>
</html>
"""

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Dip Hunter Report <{from_email}>"
    msg["To"] = to_email
    msg.set_content("\n".join(text_lines))
    msg.add_alternative(html_body, subtype="html")

    pdf_bytes = pdf_path.read_bytes()
    msg.add_attachment(
        pdf_bytes,
        maintype="application",
        subtype="pdf",
        filename=pdf_path.name,
    )
    return msg


def send_email(msg: EmailMessage, gmail_user: str, gmail_app_password: str) -> None:
    """Send EmailMessage through Gmail SMTP (STARTTLS 587 with SMTP_SSL 465 fallback)."""
    context = ssl.create_default_context()
    last_exc: Exception | None = None

    # 1) Try STARTTLS on port 587 (most reliable from GitHub Actions runners)
    try:
        with smtplib.SMTP(SMTP_HOST, 587, timeout=30) as server:
            server.ehlo()
            server.starttls(context=context)
            server.ehlo()
            server.login(gmail_user, gmail_app_password)
            server.send_message(msg)
            return
    except smtplib.SMTPAuthenticationError:
        raise
    except Exception as exc:
        last_exc = exc

    # 2) Fallback to SMTP_SSL on port 465
    try:
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=context, timeout=30) as server:
            server.ehlo()
            server.login(gmail_user, gmail_app_password)
            server.send_message(msg)
            return
    except Exception as exc:
        raise RuntimeError(f"Gmail SMTP failed (587: {last_exc}; 465: {exc})") from exc


def main() -> int:
    parser = argparse.ArgumentParser(description="Send Dip Hunter PDF report via Gmail SMTP")
    parser.add_argument("--pdf", type=Path, required=True, help="Path to generated PDF file")
    parser.add_argument(
        "--json",
        type=Path,
        default=Path("data/screener_results.json"),
        help="Path to screener JSON for email summary",
    )
    parser.add_argument("--category", type=str, default="thai_stocks")
    parser.add_argument(
        "--session",
        type=str,
        choices=["morning", "close", "manual"],
        default="morning",
    )
    parser.add_argument(
        "--to",
        type=str,
        default=os.environ.get("REPORT_TO_EMAIL", DEFAULT_RECIPIENT),
        help=f"Recipient email address (default: {DEFAULT_RECIPIENT})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Build the MIME message and validate attachment without connecting to SMTP",
    )
    args = parser.parse_args()

    if not args.pdf.exists():
        raise FileNotFoundError(f"PDF file not found: {args.pdf}")

    gmail_user = os.environ.get("GMAIL_USER", "").replace("\r", "").replace("\n", "").strip()
    gmail_pass = (
        os.environ.get("GMAIL_APP_PASSWORD", "")
        .replace("\r", "")
        .replace("\n", "")
        .replace(" ", "")
        .strip()
    )
    to_email = (args.to or DEFAULT_RECIPIENT).replace("\r", "").replace("\n", "").strip()

    from_email = gmail_user or DEFAULT_RECIPIENT
    msg = build_email_message(
        pdf_path=args.pdf,
        json_path=args.json,
        to_email=to_email,
        from_email=from_email,
        category_key=args.category,
        session=args.session,
    )

    if args.dry_run:
        print(f"[DRY-RUN] Subject: {msg['Subject']}")
        print(f"[DRY-RUN] From: {msg['From']} -> To: {msg['To']}")
        print(f"[DRY-RUN] Attachment: {args.pdf.name} ({args.pdf.stat().st_size / 1024.0:.1f} KB)")
        return 0

    if not gmail_user or not gmail_pass:
        raise RuntimeError(
            "Missing GMAIL_USER or GMAIL_APP_PASSWORD environment variables. "
            "Add them in GitHub Repository Settings -> Secrets and variables -> Actions."
        )

    print(
        f"SMTP config check: user_len={len(gmail_user)}, has_at={'@' in gmail_user}, "
        f"pass_len={len(gmail_pass)}, pass_ascii={gmail_pass.isascii()}, to_len={len(to_email)}"
    )
    if "@" not in gmail_user:
        raise RuntimeError("GMAIL_USER does not look like an email address (missing '@').")
    if len(gmail_pass) != 16 or not gmail_pass.isascii():
        print(
            "WARNING: Gmail App Passwords are normally 16 ASCII letters (without spaces). "
            f"Got pass_len={len(gmail_pass)}, ascii={gmail_pass.isascii()}."
        )

    send_email(msg, gmail_user=gmail_user, gmail_app_password=gmail_pass)
    print(f"Email sent successfully to {to_email} with attachment {args.pdf.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
