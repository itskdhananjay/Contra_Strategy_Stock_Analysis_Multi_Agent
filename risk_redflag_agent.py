"""Chief Risk & Forensic Audit Officer Agent (Tiers 1-4 + Global & Macro Risk)."""

from __future__ import annotations

import json
import math
import statistics
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import numpy as np

from deep_research_client import DeepCompanyData
from dreman_engine import is_financial_industry
from ohlcv_client import OHLCVBar


@dataclass(frozen=True)
class RiskOfficerConfig:
    """Runtime parameters for the Chief Risk & Forensic Audit Officer."""

    portfolio_equity: float = 100000.0
    max_portfolio_exposure_pct: float = 50.0
    max_position_weight_pct: float = 5.0
    max_sector_weight_pct: float = 15.0
    max_trade_risk_pct: float = 2.0
    max_stop_distance_pct: float = 4.0
    min_rrr: float = 2.0


@dataclass(frozen=True)
class GlobalMacroContext:
    """Intermarket & macro regime snapshot from benchmark index, crude oil, FX, and US yields."""

    macro_index_regime: str = "FAIR"
    nifty_1y_drawdown_pct: float = 0.0
    nifty_52w_percentile: float = 0.5
    usdinr_3m_change_pct: float = 0.0
    crude_3m_change_pct: float = 0.0
    us10y_yield_pct: float | None = None
    macro_stress_high: bool = False


TIER_1_CRITICAL_TERMS = (
    "auditor resigned",
    "qualified opinion",
    "adverse opinion",
    "fraud",
    "sebi order",
    "sebi penalty",
    "nclt",
    "insolvency",
    "wilful defaulter",
    "defaulted",
    "forensic audit",
    "related party",
    "operator",
    "bribery",
)

TIER_1_WARN_TERMS = (
    "litigation",
    "show cause",
    "pledge",
    "contingent liabilities",
    "credit rating downgrade",
    "low promoter holding",
    "strike",
    "labour",
)

IMPORT_COMMODITY_SECTORS = (
    "refiner",
    "chemical",
    "fertilizer",
    "paint",
    "tyre",
    "rubber",
    "ceramic",
    "photovoltaic",
    "electrical",
    "auto component",
    "metal",
    "mineral",
)

FX_GEO_SECTORS = (
    "software",
    "consulting",
    "pharma",
    "shipping",
    "refiner",
    "chemical",
    "fertilizer",
    "auto component",
    "travel",
    "castings",
)


def compute_global_macro_context(
    nifty_bars: list[OHLCVBar] | None,
    usdinr_bars: list[OHLCVBar] | None = None,
    crude_bars: list[OHLCVBar] | None = None,
    us10y_bars: list[OHLCVBar] | None = None,
) -> GlobalMacroContext:
    """Assess global intermarket stress across Equities (Nifty 50), FX (USD/INR), Commodities (Crude), and Bonds (US10Y)."""
    nifty_dd = 0.0
    nifty_pct = 0.5
    regime = "FAIR"
    if nifty_bars and len(nifty_bars) >= 60:
        closes = [b.close for b in nifty_bars[-252:]]
        hi, lo, cur = max(closes), min(closes), closes[-1]
        nifty_dd = round(((hi - cur) / max(hi, 1e-6)) * 100.0, 2)
        nifty_pct = round((cur - lo) / max(hi - lo, 1e-6), 2)
        if nifty_dd >= 18.0:
            regime = "CRISIS_PANIC"
        elif nifty_pct >= 0.88:
            regime = "OVERHEATED"
        elif nifty_pct <= 0.25:
            regime = "UNDERVALUED"
        else:
            regime = "FAIR"

    fx_chg = 0.0
    if usdinr_bars and len(usdinr_bars) >= 65:
        fx_chg = round(((usdinr_bars[-1].close - usdinr_bars[-63].close) / max(usdinr_bars[-63].close, 1e-6)) * 100.0, 2)

    crude_chg = 0.0
    if crude_bars and len(crude_bars) >= 65:
        crude_chg = round(((crude_bars[-1].close - crude_bars[-63].close) / max(crude_bars[-63].close, 1e-6)) * 100.0, 2)

    us10y = round(us10y_bars[-1].close, 2) if us10y_bars else None
    macro_stress = (regime == "CRISIS_PANIC") or (crude_chg > 20.0) or (fx_chg > 4.0) or (us10y is not None and us10y >= 5.0)

    return GlobalMacroContext(
        macro_index_regime=regime,
        nifty_1y_drawdown_pct=nifty_dd,
        nifty_52w_percentile=nifty_pct,
        usdinr_3m_change_pct=fx_chg,
        crude_3m_change_pct=crude_chg,
        us10y_yield_pct=us10y,
        macro_stress_high=macro_stress,
    )


def _return_correlation(stock_bars: list[OHLCVBar] | None, macro_bars: list[OHLCVBar] | None) -> float:
    """Compute Pearson return correlation between stock and macro series on overlapping dates."""
    if not stock_bars or not macro_bars:
        return 0.0
    m_map = {b.date: b.close for b in macro_bars}
    s_px: list[float] = []
    m_px: list[float] = []
    for b in stock_bars[-252:]:
        if b.date in m_map and b.close > 0 and m_map[b.date] > 0:
            s_px.append(b.close)
            m_px.append(m_map[b.date])
    if len(s_px) < 40:
        return 0.0
    s_ret = np.diff(np.log(np.array(s_px, dtype=float)))
    m_ret = np.diff(np.log(np.array(m_px, dtype=float)))
    if np.std(s_ret) <= 1e-12 or np.std(m_ret) <= 1e-12:
        return 0.0
    corr = float(np.corrcoef(s_ret, m_ret)[0, 1])
    return round(0.0 if np.isnan(corr) else corr, 2)


def _assess_global_vectors(
    deep: DeepCompanyData,
    fund_report: dict[str, Any] | None,
    macro: GlobalMacroContext,
    crude_corr: float = 0.0,
    usdinr_corr: float = 0.0,
) -> dict[str, Any]:
    """Evaluate Tier-3 Global Supply Chain, Replication, FX/Geopolitical, and Macro Risks."""
    sec_ind = f"{deep.sector} {deep.industry}".lower()
    text = " | ".join(deep.pros + deep.cons + deep.recent_announcements).lower()

    # 1. Import & Commodity Dependency (sector + empirical Brent Crude correlation)
    if any(k in sec_ind for k in IMPORT_COMMODITY_SECTORS) or any(w in text for w in ("import", "crude", "subsidy", "commodity")):
        imp_dep = "HIGH" if (macro.crude_3m_change_pct > 15.0 or abs(crude_corr) >= 0.25 or "refiner" in sec_ind or "fertilizer" in sec_ind) else "MODERATE"
    elif abs(crude_corr) >= 0.25:
        imp_dep = "MODERATE"
    else:
        imp_dep = "LOW"

    # 2. Low-Cost Global Replication Threat
    moat = fund_report["stage_1_governance"]["moat_rating"] if fund_report else "NARROW"
    gpm = fund_report["stage_2_fundamentals"]["gpm_pct"] if fund_report else 20.0
    if moat == "WIDE" and gpm >= 25.0:
        rep_threat = "LOW"
    elif any(k in sec_ind for k in ("textile", "garment", "commodity", "ceramic", "photovoltaic", "tyre")):
        rep_threat = "HIGH" if gpm < 20.0 else "MODERATE"
    else:
        rep_threat = "MODERATE" if gpm < 22.0 else "LOW"

    # 3. FX, Geopolitical & Cross-Border Exposure (sector/filings + empirical USD/INR correlation)
    if any(k in sec_ind for k in FX_GEO_SECTORS) or any(w in text for w in ("us fda", "u.s.", "export", "tariff", "antitrust", "shipping")):
        fx_geo = "HIGH" if (any(w in text for w in ("antitrust", "litigation", "sanction", "tariff")) or abs(usdinr_corr) >= 0.25) else "MODERATE"
    elif abs(usdinr_corr) >= 0.25:
        fx_geo = "MODERATE"
    else:
        fx_geo = "LOW"

    high_cnt = sum(1 for v in (imp_dep, rep_threat, fx_geo) if v == "HIGH")
    mod_cnt = sum(1 for v in (imp_dep, rep_threat, fx_geo) if v == "MODERATE")
    if macro.macro_index_regime == "CRISIS_PANIC" and high_cnt >= 2:
        g_lvl = "CRITICAL"
    elif high_cnt >= 2 or (high_cnt >= 1 and macro.macro_stress_high):
        g_lvl = "HIGH"
    elif high_cnt == 1 or mod_cnt >= 2 or macro.macro_index_regime == "OVERHEATED":
        g_lvl = "MODERATE"
    else:
        g_lvl = "LOW"

    return {
        "global_risk_level": g_lvl,
        "import_commodity_dependency": imp_dep,
        "low_cost_replication_threat": rep_threat,
        "fx_geopolitical_exposure": fx_geo,
        "macro_index_regime": macro.macro_index_regime,
        "crude_corr": crude_corr,
        "usdinr_corr": usdinr_corr,
    }


def analyze_risk_and_redflags(
    deep: DeepCompanyData,
    daily_bars: list[OHLCVBar] | None,
    beta: float,
    tech_signal: dict[str, Any] | None = None,
    fund_report: dict[str, Any] | None = None,
    macro: GlobalMacroContext | None = None,
    cfg: RiskOfficerConfig | None = None,
    current_portfolio_exposure_pct: float = 0.0,
    current_sector_exposure_pct: float = 0.0,
    usdinr_bars: list[OHLCVBar] | None = None,
    crude_bars: list[OHLCVBar] | None = None,
) -> dict[str, Any]:
    """Execute Tier 1-4 Forensic, Global Risk, and Quantitative Position Sizing Audit."""
    cfg = cfg or RiskOfficerConfig()
    macro = macro or GlobalMacroContext()
    is_fin = is_financial_industry(deep.sector, deep.industry)
    veto_reasons: list[str] = []

    # --- TIER 1: Qualitative & Corporate Governance Red-Flag Audit ---
    tier1_flags: list[str] = []
    if len(deep.promoter_pct_q) >= 2:
        prom_chg = deep.promoter_pct_q[-1] - deep.promoter_pct_q[0]
        if prom_chg < -5.0:
            tier1_flags.append(f"Promoter holding dropped {abs(prom_chg):.2f} pp over recent quarters")
        elif prom_chg < -2.0:
            tier1_flags.append(f"Minor promoter stake trim ({abs(prom_chg):.2f} pp)")

    if len(deep.fii_pct_q) >= 2 and len(deep.dii_pct_q) >= 2:
        inst_chg = (deep.fii_pct_q[-1] + deep.dii_pct_q[-1]) - (deep.fii_pct_q[0] + deep.dii_pct_q[0])
        if inst_chg < -4.0:
            tier1_flags.append(f"Institutional (FII+DII) stake declined {abs(inst_chg):.2f} pp")

    blob = " | ".join(deep.cons + deep.recent_announcements).lower()
    hard_gov_fail = False
    for term in TIER_1_CRITICAL_TERMS:
        if term in blob:
            tier1_flags.append(f"Critical governance/filing term detected: '{term}'")
            hard_gov_fail = True
    for term in TIER_1_WARN_TERMS:
        if term in blob:
            tier1_flags.append(f"Governance/legal caution noted in filings: '{term}'")

    if len(deep.promoter_pct_q) >= 2 and (deep.promoter_pct_q[-1] - deep.promoter_pct_q[0]) < -5.0:
        hard_gov_fail = True

    tier1_status = "FAIL" if hard_gov_fail else "PASS"
    if tier1_status == "FAIL":
        veto_reasons.extend([f for f in tier1_flags if "Critical" in f or "dropped" in f])

    # --- TIER 2: Financial Statement & Accounting Forensics ---
    cfo_divergent = False
    if not is_fin and deep.cfo_5y and deep.pat_5y:
        sum_cfo = sum(deep.cfo_5y)
        sum_pat = sum(deep.pat_5y)
        if deep.cfo_5y[-1] <= 0 or (sum_pat > 0 and (sum_cfo / sum_pat) < 0.65):
            cfo_divergent = True
            veto_reasons.append(f"CFO/PAT divergence (5Y sum ratio={round(sum_cfo / max(sum_pat, 1.0), 2)}x)")

    dso_flag = False
    if len(deep.debtor_days_5y) >= 3 and any(d > 0 for d in deep.debtor_days_5y[:-1]):
        avg_d = statistics.mean(deep.debtor_days_5y[:-1])
        if avg_d > 0 and deep.debtor_days_5y[-1] > avg_d * 1.25:
            dso_flag = True
            veto_reasons.append(f"Channel-stuffing risk: Debtor Days spiked to {deep.debtor_days_5y[-1]:.1f} vs {avg_d:.1f} avg")

    dupont_lev_flag = False
    if fund_report:
        f2 = fund_report["stage_2_fundamentals"]
        if not is_fin and (f2["debt_to_equity"] > 0.50 or f2["interest_coverage"] < 3.0):
            dupont_lev_flag = True
            veto_reasons.append(f"DuPont leverage alert (D/E={f2['debt_to_equity']}, IntCov={f2['interest_coverage']}x)")

    acct_shift_flag = False
    if len(deep.depreciation_5y) >= 3 and len(deep.fixed_assets_5y) >= 3:
        prev_fa, curr_fa = deep.fixed_assets_5y[-2], deep.fixed_assets_5y[-1]
        if prev_fa > 0 and curr_fa > 0 and deep.depreciation_5y[-2] > 0:
            if (deep.depreciation_5y[-1] / curr_fa) < 0.70 * (deep.depreciation_5y[-2] / prev_fa):
                acct_shift_flag = True
                veto_reasons.append("Depreciation/Fixed-Assets ratio dropped >30% YoY")

    if len(deep.equity_capital_5y) >= 2 and deep.equity_capital_5y[0] > 0:
        if (deep.equity_capital_5y[-1] - deep.equity_capital_5y[0]) / deep.equity_capital_5y[0] > 0.15:
            veto_reasons.append("Stealth equity dilution (>15% Equity Capital expansion over 5Y)")

    overpay_flag = False
    if fund_report:
        v3 = fund_report["stage_3_valuation"]
        if v3["current_market_price"] > v3["intrinsic_band_high"]:
            overpay_flag = True

    # Separate true accounting/forensic traps from valuation overpayment (handled by Fundamental SELL/AVOID)
    t2_forensic_count = sum([cfo_divergent, dso_flag, dupont_lev_flag, acct_shift_flag])
    tier2_status = (
        "FAIL"
        if (cfo_divergent and dso_flag) or t2_forensic_count >= 2
        else ("WARNING" if t2_forensic_count == 1 else "PASS")
    )

    # --- TIER 3: Global & Macroeconomic Risk Assessment ---
    crude_corr = _return_correlation(daily_bars, crude_bars)
    usdinr_corr = _return_correlation(daily_bars, usdinr_bars)
    tier3_global = _assess_global_vectors(deep, fund_report, macro, crude_corr=crude_corr, usdinr_corr=usdinr_corr)
    if tier3_global["global_risk_level"] in {"HIGH", "CRITICAL"}:
        veto_reasons.append(
            f"Global risk elevated ({tier3_global['global_risk_level']}): "
            f"Import={tier3_global['import_commodity_dependency']}, FX/Geo={tier3_global['fx_geopolitical_exposure']}, "
            f"Macro={tier3_global['macro_index_regime']}"
        )

    # --- Market Volatility, Drawdown & Liquidity Telemetry ---
    max_dd_pct = 0.0
    ann_vol_pct = 0.0
    avg_turnover_cr = 0.0
    z_score_20d = 0.0
    if daily_bars and len(daily_bars) >= 30:
        closes = np.array([b.close for b in daily_bars[-252:]], dtype=float)
        vols = np.array([b.volume for b in daily_bars[-20:]], dtype=float)
        peaks = np.maximum.accumulate(closes)
        max_dd_pct = round(float(np.max((peaks - closes) / np.maximum(peaks, 1e-6))) * 100.0, 2)
        rets = np.diff(np.log(closes))
        ann_vol_pct = round(float(np.std(rets) * math.sqrt(252.0) * 100.0), 2)
        avg_turnover_cr = round(float(np.mean(closes[-len(vols) :] * vols)) / 1e7, 2)
        sma20 = float(np.mean(closes[-20:]))
        sd20 = float(np.std(closes[-20:], ddof=0))
        z_score_20d = round((float(closes[-1]) - sma20) / sd20, 2) if sd20 > 1e-6 else 0.0
        if 0.0 < avg_turnover_cr < 5.0:
            veto_reasons.append(f"Thin liquidity: 20D avg daily turnover ₹{avg_turnover_cr} Cr (< ₹5 Cr)")

    # --- TIER 4: Quantitative Position Sizing & Veto Gate ---
    cmp_price = deep.current_price or 1.0
    if tech_signal and tech_signal.get("execution_plan"):
        ep = tech_signal["execution_plan"]
        entry_px = float(ep.get("entry_price") or cmp_price)
        stop_px = float(ep.get("stop_loss") or round(entry_px * 0.96, 2))
        stop_dist_pct = float(ep.get("stop_distance_pct") or 4.0)
        rrr_val = float(ep.get("reward_to_risk_ratio") or 0.0)
    else:
        entry_px = cmp_price
        stop_px = round(entry_px * 0.96, 2)
        stop_dist_pct = 4.0
        rrr_val = 2.0

    max_dollar_risk = cfg.portfolio_equity * (cfg.max_trade_risk_pct / 100.0)
    risk_per_share = max(0.01, abs(entry_px - stop_px))
    risk_shares = int(math.floor(max_dollar_risk / risk_per_share))
    cap_shares = int(math.floor((cfg.portfolio_equity * (cfg.max_position_weight_pct / 100.0)) / max(entry_px, 0.01)))
    approved_shares = min(risk_shares, cap_shares)

    # Exposure caps check
    proposed_wt = round((approved_shares * entry_px / cfg.portfolio_equity) * 100.0, 2)
    if current_portfolio_exposure_pct + proposed_wt > cfg.max_portfolio_exposure_pct:
        veto_reasons.append("Portfolio deployed exposure cap exceeded")
    if current_sector_exposure_pct + proposed_wt > cfg.max_sector_weight_pct:
        veto_reasons.append("Single-sector 15% exposure cap exceeded")

    # Technical gate check if tactical trade
    tech_gate_fail = False
    if tech_signal and tech_signal.get("signal") == "BUY":
        if stop_dist_pct > cfg.max_stop_distance_pct:
            tech_gate_fail = True
            veto_reasons.append(f"Stop distance {stop_dist_pct}% > {cfg.max_stop_distance_pct}%")
        if rrr_val < cfg.min_rrr:
            tech_gate_fail = True
            veto_reasons.append(f"RRR {rrr_val}:1 < {cfg.min_rrr}:1")

    # Overall Risk Rating & Final Veto/Approve Decision (forensic/governance/global/tech gates only; valuation handled by Agent 3)
    if tier1_status == "FAIL" or tier2_status == "FAIL" or tier3_global["global_risk_level"] == "CRITICAL" or tech_gate_fail:
        decision = "VETO"
        overall_rating = "CRITICAL"
        approved_shares = 0
    elif tier3_global["global_risk_level"] == "HIGH" or tier2_status == "WARNING":
        decision = "REDUCE_SIZE"
        overall_rating = "HIGH" if tier3_global["global_risk_level"] == "HIGH" else "MODERATE"
        approved_shares = approved_shares // 2
    else:
        decision = "APPROVE"
        overall_rating = "MODERATE" if (tier1_flags or tier3_global["global_risk_level"] == "MODERATE") else "LOW"

    approved_val = round(approved_shares * entry_px, 2)
    approved_wt = round((approved_val / cfg.portfolio_equity) * 100.0, 2)
    max_loss = round(approved_shares * risk_per_share, 2)
    acct_risk_pct = round((max_loss / cfg.portfolio_equity) * 100.0, 2)

    return {
        "ticker": deep.ticker,
        "company_name": deep.company_name,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "decision": decision,
        "overall_risk_rating": overall_rating,
        "tier_1_governance": {
            "status": tier1_status,
            "red_flags_found": tier1_flags,
        },
        "tier_2_accounting_forensics": {
            "status": tier2_status,
            "cfo_quality": "DIVERGENT" if cfo_divergent else "HEALTHY",
            "receivables_dso_flag": dso_flag,
            "leverage_dupont_flag": dupont_lev_flag,
            "accounting_policy_shift_flag": acct_shift_flag,
            "valuation_overpayment_flag": overpay_flag,
        },
        "tier_3_global_risk": tier3_global,
        "tier_4_position_sizing": {
            "approved_shares": approved_shares,
            "approved_position_value": approved_val,
            "approved_portfolio_weight_pct": approved_wt,
            "max_dollar_loss_at_stop": max_loss,
            "account_risk_pct": acct_risk_pct,
            "stop_loss_price": stop_px,
            "statistical_zscore_stop": f"3.0 SD (20D Z={z_score_20d})",
        },
        "market_risk_metrics": {
            "beta_vs_nifty50": beta,
            "max_1y_drawdown_pct": max_dd_pct,
            "annualized_volatility_pct": ann_vol_pct,
            "avg_20d_turnover_cr": avg_turnover_cr,
        },
        "veto_or_reduction_reasons": veto_reasons,
    }


def render_risk_markdown(risk_reports: list[dict[str, Any]], macro: GlobalMacroContext | None = None) -> str:
    """Render Forensic Risk & Global Exposure Summary Markdown + JSON."""
    vetoes = [r for r in risk_reports if r["decision"] == "VETO"]
    reduces = [r for r in risk_reports if r["decision"] == "REDUCE_SIZE"]
    approves = [r for r in risk_reports if r["decision"] == "APPROVE"]

    lines = [
        "# Chief Risk & Forensic Audit Officer Report (Global + Governance + Tail-Risk)",
        "",
        f"- **Audited:** {len(risk_reports)} | **`APPROVE`:** {len(approves)} | **`REDUCE_SIZE`:** {len(reduces)} | **`VETO`:** {len(vetoes)}",
    ]
    if macro is not None:
        lines.append(
            f"- **Global Macro Context:** Regime=`{macro.macro_index_regime}` | Nifty 1Y DD=`{macro.nifty_1y_drawdown_pct}%` | "
            f"USD/INR 3M=`{macro.usdinr_3m_change_pct:+.2f}%` | Crude 3M=`{macro.crude_3m_change_pct:+.2f}%` | "
            f"US10Y=`{macro.us10y_yield_pct}%`"
        )
    lines.extend(
        [
            "",
            "| Ticker | Decision | Rating | Gov (T1) | Acct (T2) | Global (T3) | Import / Rep / FX | Shares (Wt%) | Beta / 1Y DD | Reasons |",
            "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |",
        ]
    )
    for r in risk_reports:
        t1 = r["tier_1_governance"]["status"]
        t2 = r["tier_2_accounting_forensics"]["status"]
        t3 = r["tier_3_global_risk"]
        t4 = r["tier_4_position_sizing"]
        m = r["market_risk_metrics"]
        reasons = "; ".join(r["veto_or_reduction_reasons"]) or "All Tiers 1-4 clean"
        lines.append(
            f"| {r['ticker']} | **{r['decision']}** | {r['overall_risk_rating']} | {t1} | {t2} | "
            f"{t3['global_risk_level']} | {t3['import_commodity_dependency']}/{t3['low_cost_replication_threat']}/{t3['fx_geopolitical_exposure']} | "
            f"{t4['approved_shares']} ({t4['approved_portfolio_weight_pct']}%) | "
            f"{m['beta_vs_nifty50']} / {m['max_1y_drawdown_pct']}% | {reasons.replace('|', '/')} |"
        )
    lines.extend(["", "## Machine-Readable Risk Gate JSON", "```json", json.dumps(risk_reports, indent=2), "```", ""])
    return "\n".join(lines)
