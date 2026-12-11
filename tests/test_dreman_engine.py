"""Unit tests for the Dreman Indian Contrarian Equity Analyst Agent."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DremanConfig
from dreman_engine import run_dreman_pipeline
from formatter import candidate_to_dict, render_json_payload, render_markdown_report
from screener_client import CompanyRecord, parse_number


def _make_company(
    idx: int,
    industry: str,
    sector: str = "Industrials",
    pe: float = 10.0,
    price: float = 100.0,
    bvps: float = 80.0,
    mcap: float = 10000.0,
    pat: float = 1000.0,
    dep: float = 200.0,
    cfo: float = 1100.0,
    div_yield: float = 2.0,
    annual_years: int = 5,
    curr_assets: float = 3000.0,
    curr_liab: float = 1500.0,
    borrowings: float = 400.0,
    equity_plus_res: float = 4000.0,
    interest: float = 30.0,
    pbt: float = 1300.0,
    roe_3y: list[float] | None = None,
    opm_3y: list[float] | None = None,
    ttm_opm: float = 18.0,
    ttm_eps: float = 10.0,
    latest_fy_eps: float = 9.5,
    qtr_pat: list[float] | None = None,
) -> CompanyRecord:
    return CompanyRecord(
        ticker=f"STK{idx:02d}",
        company_id=str(1000 + idx),
        company_name=f"Sample Company {idx}",
        sector=sector,
        industry=industry,
        is_consolidated=True,
        market_cap_cr=mcap,
        current_price=price,
        stock_pe=pe,
        book_value_per_share=bvps,
        dividend_yield_pct=div_yield,
        roce_pct=18.0,
        roe_pct=16.0,
        annual_years_count=annual_years,
        ttm_sales=8000.0,
        ttm_operating_profit=1440.0,
        ttm_opm_pct=ttm_opm,
        ttm_interest=interest,
        ttm_depreciation=dep,
        ttm_pbt=pbt,
        ttm_net_profit=pat,
        ttm_eps=ttm_eps,
        latest_fy_eps=latest_fy_eps,
        prev_fy_eps=9.0,
        fy_3y_ago_eps=7.5,
        latest_dividend_payout_pct=25.0,
        opm_3y_series=opm_3y if opm_3y is not None else [17.0, 18.0, 18.5],
        roe_3y_series=roe_3y if roe_3y is not None else [15.0, 16.0, 17.0],
        cfo_3y_series=[cfo * 0.9, cfo, cfo * 1.05],
        fcf_3y_series=[cfo * 0.6, cfo * 0.7, cfo * 0.75],
        pat_3y_series=[pat * 0.85, pat * 0.92, pat],
        latest_cfo=cfo,
        qtr_eps_series=[2.2, 2.3, 2.4, 2.5, 2.4, 2.5, 2.6, 2.7],
        qtr_pat_series=qtr_pat if qtr_pat is not None else [220.0, 230.0, 240.0, 250.0, 240.0, 250.0, 260.0, 270.0],
        qtr_labels=["Q1", "Q2", "Q3", "Q4", "Q5", "Q6", "Q7", "Q8"],
        equity_capital=500.0,
        reserves=equity_plus_res - 500.0,
        borrowings=borrowings,
        other_liabilities=curr_liab,
        other_assets=curr_assets,
        total_assets=equity_plus_res + borrowings + curr_liab,
        current_assets_est=curr_assets,
        current_liabilities_est=curr_liab,
    )


class TestDremanEngine(unittest.TestCase):
    def test_parse_indian_numbers(self) -> None:
        self.assertEqual(parse_number("₹ 17,38,525 Cr."), 1738525.0)
        self.assertEqual(parse_number("-12.4%"), -12.4)
        self.assertIsNone(parse_number("--"))

    def test_full_pipeline_diversification_and_filters(self) -> None:
        records: list[CompanyRecord] = []
        # Create 16 distinct industries, 5 companies each (total 80):
        # 2 cheap solid contrarians, 1 cheap value-trap, 2 expensive peers
        idx = 1
        for ind_num in range(1, 17):
            ind_name = f"Industry_{ind_num:02d}"
            sec_name = f"Sector_{(ind_num - 1) // 4 + 1}"
            # 2 solid cheap companies
            records.append(_make_company(idx, ind_name, sec_name, pe=9.0, price=90.0, bvps=100.0, mcap=9000.0))
            idx += 1
            records.append(_make_company(idx, ind_name, sec_name, pe=10.5, price=105.0, bvps=95.0, mcap=10500.0))
            idx += 1
            # 1 cheap value trap (Current Ratio < 1.2 & weak interest coverage -> must fail Stage 3 Ind 1)
            records.append(
                _make_company(
                    idx,
                    ind_name,
                    sec_name,
                    pe=7.0,
                    price=70.0,
                    bvps=110.0,
                    mcap=7000.0,
                    curr_assets=800.0,
                    curr_liab=1500.0,
                    interest=600.0,
                    pbt=700.0,
                )
            )
            idx += 1
            # 3 mid/expensive peers (so peer & market median P/E is realistic ~20x)
            records.append(_make_company(idx, ind_name, sec_name, pe=20.0, price=200.0, bvps=70.0, mcap=20000.0))
            idx += 1
            records.append(_make_company(idx, ind_name, sec_name, pe=32.0, price=320.0, bvps=60.0, mcap=32000.0))
            idx += 1
            records.append(_make_company(idx, ind_name, sec_name, pe=40.0, price=400.0, bvps=50.0, mcap=40000.0))
            idx += 1

        # Add Rule 15 recent IPO (<3Y) and negative OCF stocks -> must be rejected in Stage 1
        records.append(_make_company(901, "Industry_01", "Sector_1", annual_years=2, pe=6.0))
        records.append(_make_company(902, "Industry_02", "Sector_1", cfo=-150.0, pe=6.0))

        cfg = DremanConfig(portfolio_size=25, min_industries=15, max_per_industry=2)
        res = run_dreman_pipeline(records, total_universe_matched=len(records), config=cfg)

        self.assertEqual(res.funnel.stage1_rejections["insufficient_history_lt_3y"], 1)
        self.assertEqual(res.funnel.stage1_rejections["negative_or_missing_ocf"], 1)
        self.assertEqual(res.funnel.passed_stage1, 96)
        self.assertEqual(res.funnel.final_selected, 25)
        self.assertGreaterEqual(res.funnel.distinct_industries, 15)

        # Verify equal weight sums ~100% and max 2 per industry
        total_w = sum(c.target_weight_pct for c in res.portfolio)
        self.assertAlmostEqual(total_w, 100.0, places=1)
        ind_counts: dict[str, int] = {}
        for c in res.portfolio:
            ind_counts[c.record.industry] = ind_counts.get(c.record.industry, 0) + 1
            # Verify 15% forward EPS haircut calculation: pe / 0.85
            self.assertAlmostEqual(c.conservative_forward_pe or 0.0, round(c.pe_ratio / 0.85, 2), places=2)
            # Ensure none of the cheap value traps snuck in
            self.assertGreaterEqual(c.current_ratio or 0.0, 1.2)
        self.assertTrue(all(cnt <= 2 for cnt in ind_counts.values()))

        # Verify JSON & Markdown schema
        parsed = json.loads(render_json_payload(res))
        self.assertEqual(len(parsed), 25)
        required_keys = {
            "ticker",
            "company_name",
            "industry",
            "target_weight_pct",
            "pe_ratio",
            "pe_quintile",
            "pcf_ratio",
            "pcf_quintile",
            "pbv_ratio",
            "pbv_quintile",
            "dividend_yield_pct",
            "conservative_forward_pe",
            "balance_sheet_status",
            "contrarian_thesis",
            "action",
        }
        self.assertTrue(required_keys.issubset(set(parsed[0].keys())))
        md = render_markdown_report(res)
        self.assertIn("Executive Summary & Screening Funnel", md)

    def test_stage5_rebalance_sell_and_hold_rules(self) -> None:
        # 5 companies in one industry: 1 cheap healthy (HOLD), 1 cheap minor earnings dip (HOLD), 3 expensive (one held -> SELL)
        recs = [
            _make_company(1, "Auto Ancillaries", pe=8.0, price=80.0, bvps=80.0, mcap=8000.0),
            _make_company(
                2,
                "Auto Ancillaries",
                pe=9.0,
                price=90.0,
                bvps=85.0,
                mcap=9000.0,
                ttm_eps=8.5,
                latest_fy_eps=9.8,
                qtr_pat=[250.0, 260.0, 265.0, 270.0, 230.0, 235.0, 210.0, 200.0],
            ),
            _make_company(3, "Auto Ancillaries", pe=22.0, price=220.0, bvps=70.0, mcap=22000.0),
            _make_company(4, "Auto Ancillaries", pe=30.0, price=300.0, bvps=60.0, mcap=30000.0),
            _make_company(5, "Auto Ancillaries", pe=42.0, price=420.0, bvps=40.0, mcap=42000.0),
        ]
        cfg = DremanConfig(portfolio_size=2, min_industries=1, max_per_industry=2)
        res = run_dreman_pipeline(
            recs,
            total_universe_matched=5,
            config=cfg,
            existing_holdings=["STK01", "STK02", "STK05"],
        )
        actions = {c.record.ticker: c.action for c in res.rebalance_actions}
        self.assertEqual(actions["STK01"], "HOLD")
        self.assertEqual(actions["STK02"], "HOLD")
        self.assertEqual(actions["STK05"], "SELL")
        self.assertIn("ticker", candidate_to_dict(res.rebalance_actions[0]))


if __name__ == "__main__":
    unittest.main()
