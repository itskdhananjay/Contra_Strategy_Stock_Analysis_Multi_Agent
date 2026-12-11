"""Gmail SMTP App-Password notifier for sending 4-agent equity research reports."""

from __future__ import annotations

import html
import smtplib
import ssl
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any

IST = timezone(timedelta(hours=5, minutes=30))


def build_master_email_html(master_rows: list[dict[str, Any]], report_date: str | None = None) -> str:
    """Build a styled inline-CSS HTML summary email from 4-agent master rows."""
    date_str = report_date or datetime.now(IST).strftime("%d %b %Y")
    badge_colors = {
        "HIGH_CONVICTION_BUY": "#137333",
        "TECHNICAL_BUY_FAIR_VALUE": "#137333",
        "VALUE_INTACT_WAIT_TECH_ENTRY": "#1a73e8",
        "AVOID_OVERVALUED": "#b06000",
        "VETO_RED_FLAG": "#c5221f",
    }

    trs: list[str] = []
    for r in master_rows:
        act = r["master_action"]
        col = badge_colors.get(act, "#3c4043")
        fv = f"&#8377;{r['intrinsic_fair_value']} ({r['margin_of_safety_pct']:+.1f}%)" if r.get("intrinsic_fair_value") else "N/A"
        tech = f"{r['technical_signal']} ({r['technical_grade']} / {r['technical_regime']})"
        lvl = f"&#8377;{r['technical_entry']} / &#8377;{r['technical_stop']} / {r['technical_rrr']}:1" if r.get("technical_entry") else "N/A"
        risk = f"{r['risk_decision']} ({r['risk_rating']} / Global:{r['global_risk_level']})"
        sh = f"{r['approved_shares']} ({r['approved_weight_pct']}%)"
        trs.append(
            "<tr>"
            f'<td style="padding:6px 8px;border:1px solid #dadce0;font-weight:600;">{html.escape(r["ticker"])}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{html.escape(r["industry"])}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{html.escape(r["fundamental_verdict"])} ({html.escape(r["fundamental_checklist"])})</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{fv}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{html.escape(tech)}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{lvl}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{html.escape(risk)}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;">{sh}</td>'
            f'<td style="padding:6px 8px;border:1px solid #dadce0;font-weight:700;color:{col};">{html.escape(act)}</td>'
            "</tr>"
        )

    return (
        '<div style="font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#202124;line-height:1.5;">'
        '<p style="margin:0 0 12px 0;">Hey, Investor<br/>'
        f"Please find the analysis report as of {html.escape(date_str)}</p>"
        '<table style="border-collapse:collapse;width:100%;font-size:12px;">'
        '<thead><tr style="background:#f1f3f4;text-align:left;">'
        '<th style="padding:8px;border:1px solid #dadce0;">Ticker</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Industry</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Fundamental (Score)</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">DCF Fair Value (MoS%)</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Murphy Tech (Grade/Regime)</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Entry / Stop / RRR</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Risk Gate (Global)</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Approved Sh (Wt%)</th>'
        '<th style="padding:8px;border:1px solid #dadce0;">Master Decision</th>'
        "</tr></thead>"
        f"<tbody>{''.join(trs)}</tbody>"
        "</table>"
        '<p style="margin:14px 0 0 0;color:#5f6368;font-size:12px;">'
        f"Attached: single-sheet Executive Excel Dashboard (<code>Equity Research Report {html.escape(date_str)}.xlsx</code>)."
        "</p></div>"
    )


def send_gmail_smtp(
    sender_email: str,
    app_password: str,
    recipient_email: str,
    subject: str,
    html_body: str,
    attachments: list[Path] | None = None,
    smtp_factory: Any | None = None,
) -> None:
    """Send an HTML report email with file attachments over Gmail SMTP SSL (port 465)."""
    clean_pw = app_password.replace(" ", "").strip()
    if not sender_email or not clean_pw or not recipient_email:
        raise ValueError("sender_email, app_password, and recipient_email are required.")

    msg = EmailMessage()
    msg["From"] = sender_email
    msg["To"] = recipient_email
    msg["Subject"] = subject
    msg.set_content("Please view this email in an HTML-capable client or inspect the attached Excel workbook.")
    msg.add_alternative(html_body, subtype="html")

    for file_path in attachments or []:
        if not file_path.exists():
            continue
        data = file_path.read_bytes()
        suf = file_path.suffix.lower()
        if suf == ".xlsx":
            maintype, subtype = "application", "vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif suf == ".json":
            maintype, subtype = "application", "json"
        else:
            maintype, subtype = "text", "markdown"
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=file_path.name)

    if smtp_factory is not None:
        with smtp_factory("smtp.gmail.com", 465) as server:
            server.login(sender_email, clean_pw)
            server.send_message(msg)
        return

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context, timeout=30) as server:
        server.login(sender_email, clean_pw)
        server.send_message(msg)
