"""4-Agent Chained Equity Research Orchestrator (Contra -> Technical + Fundamental + Risk/Red-Flag)."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from config import DremanConfig
from deep_research_client import fetch_deep_many
from dreman_engine import run_dreman_pipeline
from email_notifier import IST, build_master_email_html, send_gmail_smtp
from excel_exporter import export_master_workbook
from formatter import candidate_to_dict, render_json_payload, render_markdown_report
from fundamental_agent import FundamentalConfig, analyze_fundamentals, compute_beta, render_fundamental_markdown
from ohlcv_client import OHLCVClient
from risk_redflag_agent import (
    GlobalMacroContext,
    RiskOfficerConfig,
    analyze_risk_and_redflags,
    compute_global_macro_context,
    render_risk_markdown,
)
from screener_client import ScreenerBasicClient, load_dotenv
from technical_agent import TechnicalConfig, analyze_ticker, render_technical_markdown


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run Contra Agent and immediately feed its 25 stocks into Technical, Fundamental, and Risk/Red-Flag Agents."
    )
    parser.add_argument("--min-mcap", type=float, default=10000.0, help="Contra universe min Market Cap in Rs. Cr (default: 10000)")
    parser.add_argument("--universe-limit", type=int, default=500, help="Max top companies for Contra Agent (default: 500)")
    parser.add_argument("--portfolio-size", type=int, default=25, help="Contra shortlist size fed to downstream agents (default: 25)")
    parser.add_argument("--use-existing-contra", action="store_true", help="Reuse existing output/portfolio.json instead of re-running Contra Agent")
    parser.add_argument("--no-cache", action="store_true", help="Bypass disk cache across Screener.in and OHLCV")
    parser.add_argument("--account-equity", type=float, default=100000.0, help="Account equity for Murphy position sizing (default: 100000)")
    parser.add_argument("--notify-email", action="store_true", help="Send HTML report & attachments via Gmail SMTP (uses .env credentials)")
    parser.add_argument("--output-dir", type=str, default="output", help="Output directory (default: output)")
    return parser.parse_args()


def synthesize_decision(
    contra: dict[str, Any],
    tech: dict[str, Any] | None,
    fund: dict[str, Any] | None,
    risk: dict[str, Any] | None,
) -> dict[str, Any]:
    """Synthesize final multi-agent action across Contra, Technical, Fundamental, and Risk/Red-Flag."""
    t_sig = tech["signal"] if tech else "UNAVAILABLE"
    t_grade = tech["setup_grade"] if tech else "N/A"
    f_verdict = fund["final_decision"]["verdict"] if fund else "UNAVAILABLE"
    r_decision = risk["decision"] if risk else "UNAVAILABLE"
    r_rating = risk["overall_risk_rating"] if risk else "N/A"
    g_level = risk["tier_3_global_risk"]["global_risk_level"] if risk else "N/A"
    approved_wt = risk["tier_4_position_sizing"]["approved_portfolio_weight_pct"] if risk else 0.0
    approved_sh = risk["tier_4_position_sizing"]["approved_shares"] if risk else 0

    if f_verdict == "REJECT_RED_FLAG" or r_decision == "VETO":
        master_action = "VETO_RED_FLAG"
    elif f_verdict == "SELL":
        master_action = "AVOID_OVERVALUED"
    elif f_verdict == "BUY" and t_sig == "BUY" and r_decision == "APPROVE":
        master_action = "HIGH_CONVICTION_BUY"
    elif f_verdict == "BUY" and t_sig == "BUY" and r_decision == "REDUCE_SIZE":
        master_action = "REDUCED_SIZE_BUY"
    elif f_verdict == "HOLD" and t_sig == "BUY":
        master_action = "TECHNICAL_BUY_FAIR_VALUE"
    elif f_verdict in {"BUY", "HOLD"} and t_sig != "BUY":
        master_action = "VALUE_INTACT_WAIT_TECH_ENTRY"
    else:
        master_action = "WATCHLIST"

    return {
        "ticker": contra["ticker"],
        "company_name": contra["company_name"],
        "industry": contra["industry"],
        "contra_weight_pct": contra["target_weight_pct"],
        "contra_pe_quintile": contra["pe_quintile"],
        "fundamental_verdict": f_verdict,
        "fundamental_checklist": f"{fund['stage_2_fundamentals']['checklist_score_out_of_10']}/10" if fund else "N/A",
        "intrinsic_fair_value": fund["stage_3_valuation"]["intrinsic_fair_value_per_share"] if fund else None,
        "margin_of_safety_pct": fund["stage_3_valuation"]["margin_of_safety_pct"] if fund else None,
        "technical_signal": t_sig,
        "technical_grade": t_grade,
        "technical_regime": tech["market_regime"] if tech else "N/A",
        "technical_entry": tech["execution_plan"]["entry_price"] if tech else None,
        "technical_stop": tech["execution_plan"]["stop_loss"] if tech else None,
        "technical_rrr": tech["execution_plan"]["reward_to_risk_ratio"] if tech else None,
        "risk_decision": r_decision,
        "risk_rating": r_rating,
        "global_risk_level": g_level,
        "approved_shares": approved_sh,
        "approved_weight_pct": approved_wt,
        "red_flag_count": len(risk["tier_1_governance"]["red_flags_found"]) + len(risk["veto_or_reduction_reasons"]) if risk else 0,
        "master_action": master_action,
    }


def render_master_markdown(master_rows: list[dict[str, Any]]) -> str:
    """Render unified 4-Agent Master Decision Matrix Markdown + JSON."""
    counts: dict[str, int] = {}
    for row in master_rows:
        counts[row["master_action"]] = counts.get(row["master_action"], 0) + 1

    lines = [
        "# 4-Agent Contrarian, Technical, Fundamental & Chief Risk Officer Master Report",
        "",
        "### Executive Synthesis",
        f"- **Shortlisted Contra Stocks Evaluated:** {len(master_rows)}",
        f"- **Action Breakdown:** {counts}",
        "- **Telegram Delivery:** Disabled (local reports only)",
        "",
        "| Ticker | Industry | Contra Wt% | Fund Verdict (Score) | Fair Value (MoS%) | Tech Signal (Grade / Regime) | Entry / Stop / RRR | Risk Decision (Global) | Approved Sh (Wt%) | Master Decision |",
        "| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in master_rows:
        fv_str = f"₹{r['intrinsic_fair_value']} ({r['margin_of_safety_pct']:+.1f}%)" if r["intrinsic_fair_value"] else "N/A"
        tech_lvl = f"₹{r['technical_entry']} / ₹{r['technical_stop']} / {r['technical_rrr']}:1" if r["technical_entry"] else "N/A"
        lines.append(
            f"| {r['ticker']} | {r['industry']} | {r['contra_weight_pct']:.1f}% | "
            f"{r['fundamental_verdict']} ({r['fundamental_checklist']}) | {fv_str} | "
            f"{r['technical_signal']} ({r['technical_grade']} / {r['technical_regime']}) | {tech_lvl} | "
            f"{r['risk_decision']} ({r['risk_rating']} / Global:{r['global_risk_level']}) | "
            f"{r['approved_shares']} ({r['approved_weight_pct']}%) | **{r['master_action']}** |"
        )
    lines.extend(["", "## Machine-Readable Master JSON", "```json", json.dumps(master_rows, indent=2), "```", ""])
    return "\n".join(lines)


def main() -> None:
    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env")
    args = parse_args()

    email = os.environ.get("SCREENER_EMAIL", "").strip()
    password = os.environ.get("SCREENER_PASSWORD", "").strip()
    if not email or not password:
        raise SystemExit("Missing SCREENER_EMAIL / SCREENER_PASSWORD in environment or .env.")

    out_dir = root / args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    contra_json_path = out_dir / "portfolio.json"

    client = ScreenerBasicClient(
        email=email,
        password=password,
        cache_dir=root / "cache",
        delay_sec=0.25,
        cache_ttl_hours=24.0,
    )

    # --- STEP 1: Contra Agent ---
    if args.use_existing_contra and contra_json_path.exists():
        print(f"[Agent 1 - Contra] Reusing existing {contra_json_path}...")
        contra_list: list[dict[str, Any]] = json.loads(contra_json_path.read_text(encoding="utf-8"))
    else:
        print(f"[Agent 1 - Contra] Scanning top {args.universe_limit} Indian equities (> ₹{int(args.min_mcap):,} Cr)...")
        cfg = DremanConfig(min_market_cap_cr=args.min_mcap, universe_limit=args.universe_limit, portfolio_size=args.portfolio_size)
        total_matched, universe_items = client.fetch_universe_candidates(
            min_market_cap_cr=cfg.min_market_cap_cr,
            universe_limit=cfg.universe_limit,
            use_cache=not args.no_cache,
        )
        records = client.fetch_many_companies(
            universe_items,
            max_workers=cfg.max_workers,
            use_cache=not args.no_cache,
            fetch_schedules=False,
        )
        contra_res = run_dreman_pipeline(
            records=records,
            total_universe_matched=total_matched,
            config=cfg,
            schedule_enricher=lambda recs: client.enrich_balance_sheet_schedules(recs, max_workers=cfg.max_workers),
        )
        (out_dir / "report.md").write_text(render_markdown_report(contra_res), encoding="utf-8")
        contra_json_path.write_text(render_json_payload(contra_res), encoding="utf-8")
        contra_list = [candidate_to_dict(c) for c in contra_res.portfolio]

    tickers = [c["ticker"] for c in contra_list]
    print(f"[Pipeline] Feeding {len(tickers)} Contra stocks into Technical, Fundamental & Risk/Red-Flag agents...")

    # --- Fetch Deep Screener Data & OHLCV Data for the 25 Stocks ---
    deep_map = fetch_deep_many(client, tickers, max_workers=2, use_cache=not args.no_cache)
    ohlcv_client = OHLCVClient(cache_dir=root / "cache")

    def _try_macro(sym: str) -> list[Any] | None:
        try:
            _, b = ohlcv_client.fetch_series(sym, interval="1d", range_str="2y", use_cache=not args.no_cache)
            return b
        except Exception as exc:
            print(f"[warn] Macro fetch skipped {sym}: {exc}")
            return None

    nifty_daily = _try_macro("^NSEI") or []
    usdinr_daily = _try_macro("INR=X")
    crude_daily = _try_macro("BZ=F")
    us10y_daily = _try_macro("^TNX")
    macro_ctx: GlobalMacroContext = compute_global_macro_context(
        nifty_bars=nifty_daily,
        usdinr_bars=usdinr_daily,
        crude_bars=crude_daily,
        us10y_bars=us10y_daily,
    )

    tech_cfg = TechnicalConfig(account_equity=args.account_equity)
    fund_cfg = FundamentalConfig(portfolio_weight_pct=round(100.0 / max(1, len(tickers)), 2))
    risk_cfg = RiskOfficerConfig(portfolio_equity=args.account_equity)

    tech_signals: list[dict[str, Any]] = []
    fund_reports: list[dict[str, Any]] = []
    risk_reports: list[dict[str, Any]] = []
    master_rows: list[dict[str, Any]] = []
    cum_exposure_pct = 0.0
    sector_exposure: dict[str, float] = {}

    for c in contra_list:
        tk = c["ticker"]
        daily_bars = None
        weekly_bars = None
        tech_out: dict[str, Any] | None = None
        try:
            _, daily_bars = ohlcv_client.fetch_series(tk, interval="1d", range_str="2y", use_cache=not args.no_cache)
            _, weekly_bars = ohlcv_client.fetch_series(tk, interval="1wk", range_str="2y", use_cache=not args.no_cache)
            tech_out = analyze_ticker(tk, daily_bars, weekly_bars, tech_cfg)
            tech_signals.append(tech_out)
        except Exception as exc:
            print(f"[warn] Technical agent skipped {tk}: {exc}")

        deep = deep_map.get(tk)
        beta = compute_beta(daily_bars or [], nifty_daily)
        fund_out: dict[str, Any] | None = None
        risk_out: dict[str, Any] | None = None
        if deep is not None:
            fund_out = analyze_fundamentals(deep, c, beta, fund_cfg)
            sec_key = deep.sector
            risk_out = analyze_risk_and_redflags(
                deep=deep,
                daily_bars=daily_bars,
                beta=beta,
                tech_signal=tech_out,
                fund_report=fund_out,
                macro=macro_ctx,
                cfg=risk_cfg,
                current_portfolio_exposure_pct=cum_exposure_pct,
                current_sector_exposure_pct=sector_exposure.get(sec_key, 0.0),
                usdinr_bars=usdinr_daily,
                crude_bars=crude_daily,
            )
            if risk_out["decision"] in {"APPROVE", "REDUCE_SIZE"} and tech_out and tech_out["signal"] == "BUY":
                wt = risk_out["tier_4_position_sizing"]["approved_portfolio_weight_pct"]
                cum_exposure_pct += wt
                sector_exposure[sec_key] = sector_exposure.get(sec_key, 0.0) + wt
            fund_reports.append(fund_out)
            risk_reports.append(risk_out)

        master_rows.append(synthesize_decision(c, tech_out, fund_out, risk_out))

    # Write all individual & master reports (NO Telegram delivery)
    (out_dir / "technical_report.md").write_text(render_technical_markdown(tech_signals), encoding="utf-8")
    (out_dir / "technical_signals.json").write_text(json.dumps(tech_signals, indent=2), encoding="utf-8")

    (out_dir / "fundamental_report.md").write_text(render_fundamental_markdown(fund_reports), encoding="utf-8")
    (out_dir / "fundamental_analysis.json").write_text(json.dumps(fund_reports, indent=2), encoding="utf-8")

    (out_dir / "risk_redflag_report.md").write_text(render_risk_markdown(risk_reports, macro=macro_ctx), encoding="utf-8")
    (out_dir / "risk_redflag.json").write_text(json.dumps(risk_reports, indent=2), encoding="utf-8")

    master_md = render_master_markdown(master_rows)
    (out_dir / "master_report.md").write_text(master_md, encoding="utf-8")
    (out_dir / "master_signals.json").write_text(json.dumps(master_rows, indent=2), encoding="utf-8")

    report_date = datetime.now(IST).strftime("%d %b %Y")
    excel_filename = f"Equity Research Report {report_date}.xlsx"
    excel_path = export_master_workbook(
        output_path=out_dir / excel_filename,
        master_rows=master_rows,
        contra_rows=contra_list,
        tech_rows=tech_signals,
        fund_rows=fund_reports,
        risk_rows=risk_reports,
        macro_info=asdict(macro_ctx),
        report_date=report_date,
    )

    if args.notify_email:
        sender = os.environ.get("GMAIL_SENDER", "").strip()
        app_pw = os.environ.get("GMAIL_APP_PASSWORD", "").strip()
        if not sender or not app_pw:
            raise SystemExit("Missing GMAIL_SENDER / GMAIL_APP_PASSWORD in environment or .env.")
        send_gmail_smtp(
            sender_email=sender,
            app_password=app_pw,
            recipient_email=sender,
            subject=f"Equity Research Report {report_date}",
            html_body=build_master_email_html(master_rows, report_date=report_date),
            attachments=[excel_path],
        )
        print(f"[Email] Sent 4-agent report & Excel workbook ({excel_path.name}) to {sender}.")

    print(f"[Pipeline Complete] Wrote {excel_path.name} + JSON/Markdown outputs (no Telegram sent).")
    print()
    print(master_md)


if __name__ == "__main__":
    main()
