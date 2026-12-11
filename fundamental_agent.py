"""Stage 1-4 Fundamental Equity Research & 2-Stage DCF Valuation Agent."""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import dataclass
from typing import Any

import numpy as np

from deep_research_client import DeepCompanyData
from dreman_engine import is_financial_industry
from ohlcv_client import OHLCVBar


@dataclass(frozen=True)
class FundamentalConfig:
    """Runtime configuration parameters calibrated for Indian INR equities."""

    risk_free_rate_pct: float = 6.8
    erp_pct: float = 5.0
    terminal_growth_pct: float = 4.8
    max_fcf_growth_pct: float = 20.0
    mos_band_pct: float = 10.0
    forecast_haircut_pct: float = 15.0
    portfolio_weight_pct: float = 4.0


DISQUALIFIER_KEYWORDS = (
    "auditor resigned",
    "qualified opinion",
    "adverse opinion",
    "fraud",
    "sebi order",
    "sebi penalty",
    "insolvency",
    "nclt",
    "wilful defaulter",
    "defaulted on",
    "forensic audit",
)


def compute_beta(stock_bars: list[OHLCVBar], index_bars: list[OHLCVBar] | None) -> float:
    """Compute historical daily return beta relative to benchmark index (clipped to [0.6, 1.8])."""
    if not stock_bars or not index_bars:
        return 1.0
    idx_map = {b.date: b.close for b in index_bars}
    s_closes: list[float] = []
    i_closes: list[float] = []
    for b in stock_bars:
        if b.date in idx_map:
            s_closes.append(b.close)
            i_closes.append(idx_map[b.date])
    if len(s_closes) < 60:
        return 1.0
    s_ret = np.diff(np.log(np.array(s_closes, dtype=float)))
    i_ret = np.diff(np.log(np.array(i_closes, dtype=float)))
    var_i = float(np.var(i_ret))
    if var_i <= 1e-12:
        return 1.0
    cov = float(np.cov(s_ret, i_ret)[0, 1])
    beta = cov / var_i
    return round(max(0.6, min(1.8, beta)), 2)


def _cagr(series: list[float]) -> float | None:
    if len(series) < 2 or series[0] <= 0 or series[-1] <= 0:
        return None
    years = len(series) - 1
    return round(((series[-1] / series[0]) ** (1.0 / years) - 1.0) * 100.0, 2)


def _quintile_label(q: int) -> str:
    mapping = {
        1: "Q1_CHEAPEST",
        2: "Q2",
        3: "Q3",
        4: "Q4",
        5: "Q5_EXPENSIVE",
    }
    return mapping.get(q, "Q3")


def analyze_fundamentals(
    deep: DeepCompanyData,
    contra_entry: dict[str, Any],
    beta: float,
    cfg: FundamentalConfig,
) -> dict[str, Any]:
    """Execute Stage 1 (Governance Gate), Stage 2 (10-Pt Checklist & DuPont), Stage 3 (2-Stage DCF), Stage 4 (Verdict)."""
    is_fin = is_financial_industry(deep.sector, deep.industry)
    price = deep.current_price or 0.0
    mcap = deep.market_cap_cr or 0.0

    # --- STAGE 1: Qualitative Business & Corporate Governance Gate ---
    red_flags: list[str] = []
    text_blob = " | ".join(deep.cons + deep.recent_announcements).lower()
    for kw in DISQUALIFIER_KEYWORDS:
        if kw in text_blob:
            red_flags.append(f"Governance/document alert matched: '{kw}'")

    # Check severe promoter holding dump (> 5 percentage points drop across tracked quarters)
    if len(deep.promoter_pct_q) >= 2:
        prom_drop = deep.promoter_pct_q[0] - deep.promoter_pct_q[-1]
        if prom_drop > 5.0:
            red_flags.append(f"Promoter holding dropped {prom_drop:.2f} pp over recent quarters")

    # Check Screener cons for low promoter holding or pledge warnings
    for con in deep.cons:
        clow = con.lower()
        if "pledge" in clow or "contingent liabilities" in clow:
            red_flags.append(f"Screener governance/BS flag: {con}")

    roce_avg = statistics.mean(deep.roce_5y) if deep.roce_5y else (deep.roce_pct or 0.0)
    latest_opm = deep.opm_5y[-1] if deep.opm_5y else 0.0
    if roce_avg >= 20.0 and latest_opm >= 18.0:
        moat_rating = "WIDE"
    elif roce_avg >= 12.0 and latest_opm >= 10.0:
        moat_rating = "NARROW"
    else:
        moat_rating = "NONE"

    # Hard Stop only on severe governance/accounting disqualifiers (not minor contingent liability notes alone)
    hard_disqualifiers = [rf for rf in red_flags if "Governance/document alert" in rf or "Promoter holding dropped" in rf]
    stage1_status = "REJECT_RED_FLAG" if hard_disqualifiers else "PASS"

    # --- STAGE 2: 5-Year Quantitative Ratios, DuPont & 10-Point Checklist ---
    latest_sales = deep.sales_5y[-1] if deep.sales_5y else (deep.ttm_sales or 0.0)
    latest_pat = deep.pat_5y[-1] if deep.pat_5y else (deep.ttm_pat or 0.0)
    latest_op = deep.op_profit_5y[-1] if deep.op_profit_5y else (deep.ttm_op_profit or 0.0)
    latest_eq = (deep.equity_capital_5y[-1] if deep.equity_capital_5y else 0.0) + (
        deep.reserves_5y[-1] if deep.reserves_5y else 0.0
    )
    latest_debt = deep.borrowings_5y[-1] if deep.borrowings_5y else 0.0
    latest_assets = deep.total_assets_5y[-1] if deep.total_assets_5y else 0.0
    avg_assets = statistics.mean(deep.total_assets_5y[-2:]) if len(deep.total_assets_5y) >= 2 else latest_assets

    if deep.material_cost_pct_5y and deep.material_cost_pct_5y[-1] > 0:
        gpm_pct = round(100.0 - deep.material_cost_pct_5y[-1], 2)
    else:
        gpm_pct = round(latest_opm, 2)
    ebitda_margin_pct = round((latest_op / latest_sales) * 100.0, 2) if latest_sales > 0 else round(latest_opm, 2)

    # 3-Factor DuPont ROE
    npm = (latest_pat / latest_sales) if latest_sales > 0 else 0.0
    asset_turn = (latest_sales / avg_assets) if avg_assets > 0 else 0.0
    fin_lev = (avg_assets / latest_eq) if latest_eq > 0 else 1.0
    dupont_roe = round(npm * asset_turn * fin_lev * 100.0, 2)
    roe_pct = round(deep.roe_pct if deep.roe_pct is not None else dupont_roe, 2)

    debt_to_equity = round(latest_debt / latest_eq, 3) if latest_eq > 0 else 0.0
    latest_int = deep.interest_5y[-1] if deep.interest_5y else (deep.ttm_interest or 0.0)
    latest_pbt = deep.pbt_5y[-1] if deep.pbt_5y else (deep.ttm_pbt or 0.0)
    interest_coverage = 999.0 if latest_int <= 0 else round((latest_pbt + latest_int) / latest_int, 2)

    cfo_5yr_positive = bool(deep.cfo_5y) and all(c > 0 for c in deep.cfo_5y)

    # DSO / Debtor Days trend
    dso_trend = "STABLE"
    if len(deep.debtor_days_5y) >= 3 and any(d > 0 for d in deep.debtor_days_5y):
        avg_dso = statistics.mean(deep.debtor_days_5y[:-1])
        latest_dso = deep.debtor_days_5y[-1]
        if avg_dso > 0:
            if latest_dso > avg_dso * 1.25:
                dso_trend = "DETERIORATING"
            elif latest_dso < avg_dso * 0.90:
                dso_trend = "IMPROVING"

    inv_stable = True
    if len(deep.inventory_days_5y) >= 3 and any(d > 0 for d in deep.inventory_days_5y):
        avg_inv = statistics.mean(deep.inventory_days_5y[:-1])
        if avg_inv > 0 and deep.inventory_days_5y[-1] > avg_inv * 1.30:
            inv_stable = False

    sales_cagr = _cagr(deep.sales_5y) or 0.0
    pat_cagr = _cagr(deep.pat_5y) or 0.0
    eps_cagr = _cagr(deep.eps_5y) or 0.0

    # 10-Point Checklist
    checks = [
        gpm_pct > 20.0,
        (pat_cagr >= 0.0 and pat_cagr >= sales_cagr * 0.75),
        (eps_cagr >= pat_cagr * 0.80) if pat_cagr > 0 else (eps_cagr >= -5.0),
        (latest_eq / latest_assets >= 0.09 if latest_assets > 0 else True) if is_fin else (debt_to_equity < 0.50 and interest_coverage >= 3.0),
        inv_stable,
        dso_trend != "DETERIORATING",
        cfo_5yr_positive,
        (roe_pct > 25.0 and (is_fin or debt_to_equity < 0.50)),
        len(deep.annual_years) >= 5,
        len(hard_disqualifiers) == 0,
    ]
    checklist_score = sum(1 for c in checks if c)

    # --- STAGE 3: Conservative 2-Stage 10-Year DCF (Calibrated for India + Maintenance CapEx) ---
    tax_rate = min(0.35, max(0.15, (statistics.mean(deep.tax_pct_5y) / 100.0) if deep.tax_pct_5y else 0.25))
    r_f = cfg.risk_free_rate_pct / 100.0
    erp = cfg.erp_pct / 100.0
    r_e = r_f + beta * erp
    g_term = min(cfg.terminal_growth_pct, 5.0) / 100.0

    diluted_shares_cr = (mcap / price) if (mcap > 0 and price > 0) else 1.0
    cash_eq = deep.latest_cash_equivalents or 0.0
    net_debt = round(latest_debt - cash_eq, 2)

    blended_cagr = pat_cagr if (pat_cagr > 0 and sales_cagr <= 0) else (
        0.6 * max(0.0, pat_cagr) + 0.4 * max(0.0, sales_cagr)
    )
    hist_growth_proxy = max(
        6.0,
        min(cfg.max_fcf_growth_pct, (blended_cagr if blended_cagr > 0 else 8.0) * (1.0 - cfg.forecast_haircut_pct / 100.0)),
    )
    g1 = hist_growth_proxy / 100.0
    g2 = max(g_term + 0.01, g1 * 0.60)

    if is_fin:
        # Excess Return Model for Banks/NBFCs/Insurers: apply 15% haircut only to Years 1-3, not terminal ROE
        wacc = r_e
        bvps = deep.book_value_per_share or (latest_eq / diluted_shares_cr if diluted_shares_cr > 0 else price)
        sustainable_roe = min(0.22, max(0.09, roe_pct / 100.0))
        haircut_roe = sustainable_roe * (1.0 - cfg.forecast_haircut_pct / 100.0)
        pv_excess = 0.0
        curr_bv = bvps
        for t in range(1, 11):
            roe_t = haircut_roe if t <= 3 else sustainable_roe
            excess_per_sh = curr_bv * (roe_t - r_e)
            pv_excess += excess_per_sh / ((1.0 + r_e) ** t)
            curr_bv *= 1.0 + min(0.14, roe_t * 0.70)
        term_excess = (curr_bv * max(0.0, sustainable_roe - r_e) / max(0.02, r_e - g_term)) / ((1.0 + r_e) ** 10)
        fair_value = max(1.0, round(bvps + pv_excess + term_excess, 2))
        enterprise_value = round(fair_value * diluted_shares_cr, 2)
    else:
        total_cap = max(1.0, mcap + latest_debt)
        w_e = mcap / total_cap
        w_d = latest_debt / total_cap
        r_d = min(0.12, max(0.06, latest_int / latest_debt)) if latest_debt > 0 else 0.08
        wacc = max(g_term + 0.02, w_e * r_e + w_d * r_d * (1.0 - tax_rate))

        # Estimate Maintenance CapEx vs Expansionary Growth CapEx (avoids penalizing ROIC > WACC growers)
        hist_fcffs: list[float] = []
        for idx in range(len(deep.cfo_5y)):
            cap = deep.capex_5y[idx] if idx < len(deep.capex_5y) else 0.0
            dep = deep.depreciation_5y[idx] if idx < len(deep.depreciation_5y) else 0.0
            maint_cap = min(cap, max(dep * 1.15, cap * 0.60)) if (dep > 0 and cap > dep * 1.5) else cap
            hist_fcffs.append(deep.cfo_5y[idx] - maint_cap)
        base_fcf = statistics.median(hist_fcffs[-3:]) if len(hist_fcffs) >= 3 else (hist_fcffs[-1] if hist_fcffs else latest_pat * 0.75)
        if base_fcf <= 0:
            base_fcf = max(1.0, latest_pat * 0.70)

        # Apply 15% Dreman haircut in Stage 1 growth (already baked into g1) and project 10Y FCFF
        pv_fcf = 0.0
        fcf_t = base_fcf * (1.0 - (cfg.forecast_haircut_pct / 100.0) * 0.5)
        for t in range(1, 11):
            gt = g1 if t <= 5 else g2
            fcf_t = fcf_t * (1.0 + gt)
            pv_fcf += fcf_t / ((1.0 + wacc) ** t)

        term_val = (fcf_t * (1.0 + g_term)) / max(0.015, wacc - g_term)
        pv_tv = term_val / ((1.0 + wacc) ** 10)
        enterprise_value = round(pv_fcf + pv_tv, 2)
        equity_value = enterprise_value - net_debt
        fair_value = max(1.0, round(equity_value / diluted_shares_cr, 2))

    band_low = round(fair_value * (1.0 - cfg.mos_band_pct / 100.0), 2)
    band_high = round(fair_value * (1.0 + cfg.mos_band_pct / 100.0), 2)
    mos_pct = round(((fair_value - price) / fair_value) * 100.0, 2) if fair_value > 0 else 0.0

    # --- STAGE 4: Final Decision ---
    if stage1_status == "REJECT_RED_FLAG":
        verdict = "REJECT_RED_FLAG"
        weight = 0.0
    elif checklist_score >= 7 and price < band_low:
        verdict = "BUY"
        weight = cfg.portfolio_weight_pct
    elif price <= band_high and checklist_score >= 4:
        verdict = "HOLD"
        weight = cfg.portfolio_weight_pct if price < band_low else round(cfg.portfolio_weight_pct * 0.5, 2)
    else:
        verdict = "SELL"
        weight = 0.0

    thesis_summary = (
        f"{deep.company_name} ({deep.industry}): Checklist {checklist_score}/10, "
        f"5Y Sales/PAT CAGR {sales_cagr}%/{pat_cagr}%, DuPont ROE {dupont_roe}% (ROE {roe_pct}%), "
        f"D/E {debt_to_equity}. {'Excess-return' if is_fin else '2-stage DCF'} Fair Value ₹{fair_value} "
        f"(Band ₹{band_low}–₹{band_high}) vs CMP ₹{price} ({mos_pct:+.1f}% MoS) -> {verdict}."
    )

    return {
        "ticker": deep.ticker,
        "company_name": deep.company_name,
        "sector_industry": f"{deep.sector} / {deep.industry}",
        "stage_1_governance": {
            "status": stage1_status,
            "moat_rating": moat_rating,
            "red_flags_detected": red_flags,
            "annual_reports_available": len(deep.annual_report_links),
        },
        "stage_2_fundamentals": {
            "checklist_score_out_of_10": checklist_score,
            "gpm_pct": gpm_pct,
            "ebitda_margin_pct": ebitda_margin_pct,
            "roe_pct": roe_pct,
            "dupont_roe_pct": dupont_roe,
            "roce_pct": round(roce_avg, 2),
            "debt_to_equity": debt_to_equity,
            "interest_coverage": interest_coverage,
            "cfo_5yr_positive": cfo_5yr_positive,
            "dso_trend": dso_trend,
            "sales_cagr_5y_pct": sales_cagr,
            "pat_cagr_5y_pct": pat_cagr,
        },
        "stage_3_valuation": {
            "valuation_method": "Excess-Return (Financials)" if is_fin else "2-Stage 10Y FCFF DCF",
            "beta": beta,
            "wacc_pct": round(wacc * 100.0, 2),
            "terminal_growth_pct": round(g_term * 100.0, 2),
            "enterprise_value": enterprise_value,
            "net_debt": net_debt,
            "intrinsic_fair_value_per_share": fair_value,
            "intrinsic_band_low": band_low,
            "intrinsic_band_high": band_high,
            "current_market_price": price,
            "margin_of_safety_pct": mos_pct,
            "peer_valuation_quintile": _quintile_label(int(contra_entry.get("pe_quintile", 1))),
        },
        "final_decision": {
            "verdict": verdict,
            "target_portfolio_weight_pct": weight,
            "thesis_summary": thesis_summary,
        },
    }


def render_fundamental_markdown(reports: list[dict[str, Any]]) -> str:
    """Render One-Page Executive Equity Research Dossier Markdown + JSON."""
    buys = [r for r in reports if r["final_decision"]["verdict"] == "BUY"]
    holds = [r for r in reports if r["final_decision"]["verdict"] == "HOLD"]
    rejects = [r for r in reports if r["final_decision"]["verdict"] in {"SELL", "REJECT_RED_FLAG"}]

    lines = [
        "# Fundamental Analysis & 2-Stage DCF Valuation Report (25 Contra Candidates)",
        "",
        f"- **Analyzed:** {len(reports)} | **`BUY`:** {len(buys)} | **`HOLD`:** {len(holds)} | **`SELL` / `REJECT_RED_FLAG`:** {len(rejects)}",
        "",
        "| Ticker | Moat | Gov Gate | Checklist | GPM % | ROE % | D/E | CFO 5Y+ | WACC % | Fair Value | ±10% Band | CMP | MoS % | Verdict |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |",
    ]
    for r in reports:
        g = r["stage_1_governance"]
        f = r["stage_2_fundamentals"]
        v = r["stage_3_valuation"]
        d = r["final_decision"]
        lines.append(
            f"| {r['ticker']} | {g['moat_rating']} | {g['status']} | {f['checklist_score_out_of_10']}/10 | "
            f"{f['gpm_pct']}% | {f['roe_pct']}% | {f['debt_to_equity']} | {'Yes' if f['cfo_5yr_positive'] else 'No'} | "
            f"{v['wacc_pct']}% | ₹{v['intrinsic_fair_value_per_share']} | ₹{v['intrinsic_band_low']}–₹{v['intrinsic_band_high']} | "
            f"₹{v['current_market_price']} | {v['margin_of_safety_pct']:+.1f}% | **{d['verdict']}** |"
        )
    lines.extend(["", "## Machine-Readable Research & Valuation JSON", "```json", json.dumps(reports, indent=2), "```", ""])
    return "\n".join(lines)
