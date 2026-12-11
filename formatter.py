"""Output formatters (Executive Summary, Markdown Table, and JSON) for Dreman portfolios."""

from __future__ import annotations

import json
from typing import Any

from dreman_engine import EvaluatedCandidate, PipelineResult


def candidate_to_dict(c: EvaluatedCandidate) -> dict[str, Any]:
    """Serialize an EvaluatedCandidate into the exact required JSON schema."""
    return {
        "ticker": c.record.ticker,
        "company_name": c.record.company_name,
        "industry": c.record.industry,
        "target_weight_pct": c.target_weight_pct,
        "pe_ratio": c.pe_ratio,
        "pe_quintile": c.pe_quintile,
        "pcf_ratio": c.pcf_ratio,
        "pcf_quintile": c.pcf_quintile,
        "pbv_ratio": c.pbv_ratio,
        "pbv_quintile": c.pbv_quintile,
        "dividend_yield_pct": c.dividend_yield_pct,
        "conservative_forward_pe": c.conservative_forward_pe,
        "balance_sheet_status": c.ind1_detail,
        "contrarian_thesis": c.contrarian_thesis,
        "action": c.action,
    }


def render_json_payload(result: PipelineResult) -> str:
    """Render the selected portfolio (or rebalance list) as valid JSON."""
    rows = result.rebalance_actions if result.rebalance_actions else result.portfolio
    return json.dumps([candidate_to_dict(c) for c in rows], indent=2)


def render_markdown_report(result: PipelineResult) -> str:
    """Render Section 1 (Executive Summary & Funnel) and Section 2 (Markdown + JSON)."""
    cfg = result.config
    f = result.funnel
    rows = result.rebalance_actions if result.rebalance_actions else result.portfolio
    diversification_ok = f.distinct_industries >= cfg.min_industries
    status_badge = "PASS" if diversification_ok else f"PARTIAL ({f.distinct_industries} < {cfg.min_industries})"

    lines: list[str] = [
        "# Quantitative Contrarian Equity Portfolio (David Dreman Methodology)",
        "",
        "### 1. Executive Summary & Screening Funnel",
        f"- **Market Universe:** {cfg.market_universe}",
        f"- **Selection Scope:** {cfg.selection_mode} | **Screening Depth:** {cfg.screen_depth} | **Tax Profile:** {cfg.tax_status}",
        "- **Data Source Mode:** Screener.in Basic (Free Tier; uses trailing/quarterly EPS trajectory & 15% TTM-EPS haircut proxy for Stage 3 Indicators 3–4)",
        "",
        "| Screening Stage | Count | Notes |",
        "| :--- | :---: | :--- |",
        f"| Total Universe Scanned (Market Cap > ₹{int(cfg.min_market_cap_cr):,} Cr) | {f.total_fetched} (of {f.total_universe_matched} matched) | Top liquid NSE/BSE equities sorted by Market Cap |",
        f"| Passed Stage 1 (Size, >=3Y History, +TTM PAT, +OCF) | {f.passed_stage1} | Rejections: {f.stage1_rejections} |",
        f"| Passed Stage 2 (Valuation Cut: Bottom {int(cfg.valuation_cutoff * 100)}%) | {f.passed_stage2} | Composite P/E, P/CF, P/BV, Div Yield |",
        f"| Passed Stage 3 (Eclectic Fundamental Audit: Ind 1–4) | {f.passed_stage3} | Failures: {f.stage3_failures} |",
        f"| **Final Selected Portfolio** | **{f.final_selected}** | Equal-weighted (`{round(100.0 / f.final_selected, 2) if f.final_selected else 0.0}%` each) |",
        "",
        f"- **Industry Diversification Verification:** **{f.distinct_industries} distinct industries** represented (Target `>= {cfg.min_industries}`, max `{cfg.max_per_industry}` stocks/industry) -> **{status_badge}**",
        "",
        "---",
        "",
        "### 2. Final Contrarian Portfolio Table",
        "",
        "| Ticker | Company | Industry | Wt % | P/E (Q) | P/CF (Q) | P/BV (Q) | Div Yld % | Cons. Fwd P/E | Balance Sheet Status | Contrarian Thesis | Action |",
        "| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: |",
    ]

    for c in rows:
        thesis = c.contrarian_thesis.replace("|", "/")
        bs = c.ind1_detail.replace("|", "/")
        ind = c.record.industry.replace("|", "/")
        name = c.record.company_name.replace("|", "/")
        lines.append(
            f"| {c.record.ticker} | {name} | {ind} | {c.target_weight_pct:.2f}% | "
            f"{c.pe_ratio} (Q{c.pe_quintile}) | {c.pcf_ratio} (Q{c.pcf_quintile}) | "
            f"{c.pbv_ratio} (Q{c.pbv_quintile}) | {c.dividend_yield_pct:.2f}% | "
            f"{c.conservative_forward_pe} | {bs} | {thesis} | **{c.action}** |"
        )

    lines.extend(
        [
            "",
            "#### Machine-Readable JSON",
            "```json",
            render_json_payload(result),
            "```",
            "",
        ]
    )
    return "\n".join(lines)
