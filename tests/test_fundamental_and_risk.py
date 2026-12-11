"""Offline unit tests for Fundamental Analysis, Risk/Red-Flag, and 4-Agent Synthesis."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from openpyxl import load_workbook

from deep_research_client import DeepCompanyData
from email_notifier import build_master_email_html, send_gmail_smtp
from excel_exporter import export_master_workbook
from fundamental_agent import FundamentalConfig, analyze_fundamentals, compute_beta, render_fundamental_markdown
from ohlcv_client import OHLCVBar
from risk_redflag_agent import GlobalMacroContext, RiskOfficerConfig, analyze_risk_and_redflags, render_risk_markdown
from run_pipeline import render_master_markdown, synthesize_decision


def _sample_deep(
    ticker: str = "GOODCO",
    price: float = 100.0,
    mcap: float = 10000.0,
    cons: list[str] | None = None,
    cfo_5y: list[float] | None = None,
    debtor_days_5y: list[float] | None = None,
    promoter_q: list[float] | None = None,
) -> DeepCompanyData:
    return DeepCompanyData(
        ticker=ticker,
        company_id="999",
        company_name=f"{ticker} Ltd",
        sector="Industrials",
        industry="Industrial Products",
        is_consolidated=True,
        market_cap_cr=mcap,
        current_price=price,
        stock_pe=10.0,
        book_value_per_share=75.0,
        dividend_yield_pct=2.0,
        face_value=10.0,
        roce_pct=26.0,
        roe_pct=27.0,
        annual_years=["Mar 2022", "Mar 2023", "Mar 2024", "Mar 2025", "Mar 2026"],
        sales_5y=[3000.0, 3500.0, 4100.0, 4800.0, 5600.0],
        op_profit_5y=[600.0, 720.0, 880.0, 1050.0, 1280.0],
        opm_5y=[20.0, 20.6, 21.5, 21.9, 22.8],
        other_income_5y=[30.0, 35.0, 40.0, 45.0, 50.0],
        interest_5y=[20.0, 18.0, 16.0, 14.0, 12.0],
        depreciation_5y=[120.0, 130.0, 140.0, 150.0, 160.0],
        pbt_5y=[490.0, 607.0, 764.0, 931.0, 1158.0],
        tax_pct_5y=[25.0, 25.0, 25.0, 25.0, 25.0],
        pat_5y=[365.0, 455.0, 570.0, 698.0, 868.0],
        eps_5y=[3.65, 4.55, 5.70, 6.98, 8.68],
        material_cost_pct_5y=[58.0, 57.0, 56.0, 55.0, 54.0],
        equity_capital_5y=[100.0, 100.0, 100.0, 100.0, 100.0],
        reserves_5y=[1800.0, 2150.0, 2600.0, 3100.0, 3700.0],
        borrowings_5y=[250.0, 230.0, 210.0, 190.0, 170.0],
        fixed_assets_5y=[1000.0, 1100.0, 1200.0, 1300.0, 1400.0],
        cwip_5y=[50.0, 60.0, 70.0, 80.0, 90.0],
        total_assets_5y=[2800.0, 3200.0, 3700.0, 4300.0, 5000.0],
        latest_cash_equivalents=600.0,
        cfo_5y=cfo_5y if cfo_5y is not None else [400.0, 500.0, 620.0, 740.0, 900.0],
        capex_5y=[120.0, 130.0, 140.0, 150.0, 160.0],
        fcf_5y=[280.0, 370.0, 480.0, 590.0, 740.0],
        debtor_days_5y=debtor_days_5y if debtor_days_5y is not None else [42.0, 40.0, 39.0, 38.0, 36.0],
        inventory_days_5y=[35.0, 34.0, 33.0, 32.0, 31.0],
        roce_5y=[21.0, 22.5, 24.0, 25.0, 26.5],
        promoter_pct_q=promoter_q if promoter_q is not None else [55.0, 55.0, 55.2, 55.5],
        fii_pct_q=[15.0, 15.2, 15.5, 16.0],
        dii_pct_q=[12.0, 12.1, 12.3, 12.5],
        cons=cons if cons is not None else [],
    )


def _sample_bars(n: int = 80, crash: bool = False) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    p = 100.0
    for i in range(n):
        if crash and i > n // 2:
            p *= 0.97
        else:
            p *= 1.003
        bars.append(
            OHLCVBar(
                date=f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}",
                open=round(p, 2),
                high=round(p * 1.01, 2),
                low=round(p * 0.99, 2),
                close=round(p, 2),
                volume=500000.0,
            )
        )
    return bars


class TestFundamentalAndRiskAgents(unittest.TestCase):
    def test_fundamental_buy_and_governance_reject(self) -> None:
        contra = {"ticker": "GOODCO", "company_name": "GOODCO Ltd", "industry": "Industrial Products", "target_weight_pct": 4.0, "pe_quintile": 1}
        deep = _sample_deep(price=80.0, mcap=8000.0)
        res = analyze_fundamentals(deep, contra, beta=0.95, cfg=FundamentalConfig())
        self.assertEqual(res["stage_1_governance"]["status"], "PASS")
        self.assertGreaterEqual(res["stage_2_fundamentals"]["checklist_score_out_of_10"], 8)
        self.assertGreater(res["stage_3_valuation"]["intrinsic_fair_value_per_share"], 80.0)
        self.assertEqual(res["final_decision"]["verdict"], "BUY")

        # Governance red flag hard stop
        bad_deep = _sample_deep(ticker="BADCO", cons=["Auditor resigned abruptly before FY26 filing"], promoter_q=[60.0, 58.0, 52.0])
        bad_res = analyze_fundamentals(bad_deep, contra, beta=1.1, cfg=FundamentalConfig())
        self.assertEqual(bad_res["stage_1_governance"]["status"], "REJECT_RED_FLAG")
        self.assertEqual(bad_res["final_decision"]["verdict"], "REJECT_RED_FLAG")
        self.assertIn("Fundamental Analysis", render_fundamental_markdown([res, bad_res]))

    def test_risk_redflag_pass_vs_veto_and_synthesis(self) -> None:
        clean_deep = _sample_deep()
        bars = _sample_bars()
        contra = {"ticker": "GOODCO", "company_name": "GOODCO Ltd", "industry": "Industrial Products", "target_weight_pct": 4.0, "pe_quintile": 1}
        fund_ok = analyze_fundamentals(clean_deep, contra, beta=1.0, cfg=FundamentalConfig())
        tech_buy = {
            "signal": "BUY",
            "setup_grade": "A+",
            "market_regime": "TRENDING",
            "execution_plan": {"entry_price": 100.5, "stop_loss": 97.5, "stop_distance_pct": 3.0, "reward_to_risk_ratio": 2.6},
        }
        macro_fair = GlobalMacroContext(macro_index_regime="FAIR")
        clean_risk = analyze_risk_and_redflags(
            clean_deep,
            bars,
            beta=compute_beta(bars, bars),
            tech_signal=tech_buy,
            fund_report=fund_ok,
            macro=macro_fair,
            cfg=RiskOfficerConfig(),
            usdinr_bars=bars,
            crude_bars=bars,
        )
        self.assertEqual(clean_risk["decision"], "APPROVE")
        self.assertEqual(clean_risk["tier_1_governance"]["status"], "PASS")
        self.assertIn("crude_corr", clean_risk["tier_3_global_risk"])
        self.assertGreater(clean_risk["tier_4_position_sizing"]["approved_shares"], 0)

        dirty_deep = _sample_deep(
            ticker="TRAPCO",
            cfo_5y=[50.0, 60.0, 40.0, 30.0, -20.0],
            debtor_days_5y=[30.0, 32.0, 35.0, 40.0, 95.0],
            promoter_q=[60.0, 56.0, 51.0],
            cons=["Company faces SEBI penalty and auditor resigned"],
        )
        crash_bars = _sample_bars(crash=True)
        dirty_risk = analyze_risk_and_redflags(
            dirty_deep, crash_bars, beta=1.3, tech_signal=tech_buy, fund_report=fund_ok, macro=macro_fair, cfg=RiskOfficerConfig()
        )
        self.assertEqual(dirty_risk["decision"], "VETO")
        self.assertEqual(dirty_risk["overall_risk_rating"], "CRITICAL")
        self.assertEqual(dirty_risk["tier_4_position_sizing"]["approved_shares"], 0)
        self.assertIn("Chief Risk", render_risk_markdown([clean_risk, dirty_risk], macro=macro_fair))

        m1 = synthesize_decision(contra, tech_buy, fund_ok, clean_risk)
        self.assertEqual(m1["master_action"], "HIGH_CONVICTION_BUY")
        m2 = synthesize_decision(contra, tech_buy, fund_ok, dirty_risk)
        self.assertEqual(m2["master_action"], "VETO_RED_FLAG")
        self.assertIn("Master Report", render_master_markdown([m1, m2]))

    def test_email_notifier_builds_html_and_attaches(self) -> None:
        sent_msgs = []

        class _FakeSMTP:
            def __init__(self, host: str, port: int) -> None:
                self.host = host
                self.port = port

            def __enter__(self) -> "_FakeSMTP":
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def login(self, user: str, pw: str) -> None:
                self.user = user
                self.pw = pw

            def send_message(self, msg: object) -> None:
                sent_msgs.append(msg)

        with tempfile.TemporaryDirectory() as tmpdir:
            xlsx_path = Path(tmpdir) / "Equity Research Report 12 Dec 2026.xlsx"
            master_rows = [
                {
                    "ticker": "INFY",
                    "company_name": "Infosys Ltd",
                    "industry": "IT",
                    "contra_weight_pct": 4.0,
                    "contra_pe_quintile": 1,
                    "fundamental_verdict": "HOLD",
                    "fundamental_checklist": "9/10",
                    "intrinsic_fair_value": 1173.57,
                    "margin_of_safety_pct": -2.6,
                    "technical_signal": "BUY",
                    "technical_grade": "A+",
                    "technical_regime": "TRANSITIONAL",
                    "technical_entry": 1204.0,
                    "technical_stop": 1189.83,
                    "technical_rrr": 9.92,
                    "risk_decision": "APPROVE",
                    "risk_rating": "MODERATE",
                    "global_risk_level": "MODERATE",
                    "approved_shares": 4,
                    "approved_weight_pct": 4.82,
                    "red_flag_count": 0,
                    "master_action": "TECHNICAL_BUY_FAIR_VALUE",
                }
            ]
            export_master_workbook(
                output_path=xlsx_path,
                master_rows=master_rows,
                contra_rows=[{"ticker": "INFY", "company_name": "Infosys Ltd", "industry": "IT"}],
                tech_rows=[{"ticker": "INFY", "signal": "BUY"}],
                fund_rows=[{"ticker": "INFY", "company_name": "Infosys Ltd"}],
                risk_rows=[{"ticker": "INFY", "company_name": "Infosys Ltd", "decision": "APPROVE"}],
                macro_info={"macro_index_regime": "FAIR"},
                report_date="12 Dec 2026",
            )
            wb = load_workbook(xlsx_path)
            self.assertEqual(wb.sheetnames, ["Dashboard"])
            ws = wb["Dashboard"]
            self.assertEqual(ws["A1"].value, "Equity Research Report 12 Dec 2026 - Investment Dashboard")
            self.assertEqual(len(ws._charts), 0)
            self.assertEqual(ws["A9"].value, "INFY")

            html_body = build_master_email_html(master_rows, report_date="12 Dec 2026")
            self.assertIn("Hey, Investor", html_body)
            self.assertIn("Please find the analysis report as of 12 Dec 2026", html_body)
            self.assertNotIn("Summary Breakdown", html_body)
            self.assertIn("Equity Research Report 12 Dec 2026.xlsx", html_body)

            send_gmail_smtp(
                sender_email="a@gmail.com",
                app_password="abcd efgh ijkl mnop",
                recipient_email="b@gmail.com",
                subject="Equity Research Report 12 Dec 2026",
                html_body=html_body,
                attachments=[xlsx_path],
                smtp_factory=_FakeSMTP,
            )
            self.assertEqual(len(sent_msgs), 1)
            self.assertEqual(sent_msgs[0]["Subject"], "Equity Research Report 12 Dec 2026")
            att = list(sent_msgs[0].iter_attachments())[0]
            self.assertEqual(att.get_filename(), "Equity Research Report 12 Dec 2026.xlsx")
            self.assertEqual(
                att.get_content_type(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )


if __name__ == "__main__":
    unittest.main()
