"""Five-stage David Dreman quantitative contrarian screening and portfolio engine."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any

from config import DremanConfig
from screener_client import CompanyRecord

FINANCIAL_KEYWORDS = (
    "bank",
    "nbfc",
    "finance",
    "financial",
    "insurance",
    "housing finance",
    "microfinance",
    "capital markets",
    "broking",
    "asset management",
)


def is_financial_industry(sector: str, industry: str) -> bool:
    """Return True if the company belongs to banking, NBFC, or insurance."""
    combined = f"{sector} {industry}".lower()
    return any(kw in combined for kw in FINANCIAL_KEYWORDS)


def _median(values: list[float], default: float = 0.0) -> float:
    return statistics.median(values) if values else default


def _mean(values: list[float], default: float = 0.0) -> float:
    return statistics.mean(values) if values else default


def _percentile_ranks(values: list[float], ascending: bool = True) -> list[float]:
    """Compute average-tie percentile ranks in [0.0, 1.0]; 0.0 = best/cheapest."""
    n = len(values)
    if n <= 1:
        return [0.0] * n
    indexed = sorted(enumerate(values), key=lambda x: x[1], reverse=not ascending)
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_pos = (i + j) / 2.0
        pct = avg_pos / (n - 1)
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = pct
        i = j + 1
    return ranks


def _to_quintile(pct_rank: float) -> int:
    """Map [0.0, 1.0] percentile rank to 1 (cheapest) .. 5 (most expensive)."""
    return min(5, max(1, int(pct_rank * 5.0) + 1))


@dataclass
class EvaluatedCandidate:
    """Intermediate evaluation state for a company passing through Stages 1–5."""

    record: CompanyRecord
    is_financial: bool
    pe_ratio: float
    pcf_ratio: float
    pbv_ratio: float
    dividend_yield_pct: float

    # Stage 2 peer ranking
    peer_group: str = ""
    pe_pct_rank: float = 1.0
    pcf_pct_rank: float = 1.0
    pbv_pct_rank: float = 1.0
    dy_pct_rank: float = 1.0
    pe_quintile: int = 5
    pcf_quintile: int = 5
    pbv_quintile: int = 5
    composite_raw_score: float = 1.0
    composite_pct_rank: float = 1.0

    # Stage 3 indicators
    current_ratio: float | None = None
    debt_to_capital: float | None = None
    interest_coverage: float | None = None
    equity_to_assets: float | None = None
    roe_3y_avg: float | None = None
    cfo_to_pat_3y: float | None = None
    eps_growth_1y_pct: float | None = None
    qtr_yoy_pat_latest_pct: float | None = None
    conservative_forward_pe: float | None = None
    industry_median_pe: float | None = None

    ind1_pass: bool = False
    ind1_detail: str = ""
    ind2_pass: bool = False
    ind2_detail: str = ""
    ind3_pass: bool = False
    ind3_detail: str = ""
    ind4_pass: bool = False
    ind4_detail: str = ""
    passed_stage2: bool = False
    passed_stage3: bool = False

    # Stage 4/5 output
    target_weight_pct: float = 0.0
    action: str = "BUY"
    contrarian_thesis: str = ""


@dataclass
class ScreeningFunnel:
    """Counts and audit summary across all 5 pipeline stages."""

    total_universe_matched: int
    total_fetched: int
    passed_stage1: int
    passed_stage2: int
    passed_stage3: int
    final_selected: int
    distinct_industries: int
    stage1_rejections: dict[str, int] = field(default_factory=dict)
    stage3_failures: dict[str, int] = field(default_factory=dict)


@dataclass
class PipelineResult:
    """Complete output of the 5-stage Dreman pipeline."""

    config: DremanConfig
    funnel: ScreeningFunnel
    portfolio: list[EvaluatedCandidate]
    rebalance_actions: list[EvaluatedCandidate]
    all_evaluated: list[EvaluatedCandidate]


def stage1_filter(
    records: list[CompanyRecord], config: DremanConfig
) -> tuple[list[EvaluatedCandidate], dict[str, int]]:
    """Stage 1: Universe definition, >=3-year operating history, and positive earnings/OCF filter."""
    survivors: list[EvaluatedCandidate] = []
    rejections: dict[str, int] = {
        "missing_price_or_mcap": 0,
        "insufficient_history_lt_3y": 0,
        "negative_or_missing_ttm_earnings": 0,
        "negative_or_missing_ocf": 0,
        "invalid_book_value": 0,
        "invalid_cash_flow_denominator": 0,
    }

    for rec in records:
        if (
            rec.current_price is None
            or rec.current_price <= 0
            or rec.market_cap_cr is None
            or rec.market_cap_cr < config.min_market_cap_cr
        ):
            rejections["missing_price_or_mcap"] += 1
            continue

        if rec.annual_years_count < config.min_operating_years:
            rejections["insufficient_history_lt_3y"] += 1
            continue

        if rec.ttm_net_profit is None or rec.ttm_net_profit <= 0 or (rec.ttm_eps is not None and rec.ttm_eps <= 0):
            rejections["negative_or_missing_ttm_earnings"] += 1
            continue

        if rec.latest_cfo is None or rec.latest_cfo <= 0:
            rejections["negative_or_missing_ocf"] += 1
            continue

        if rec.book_value_per_share is None or rec.book_value_per_share <= 0:
            rejections["invalid_book_value"] += 1
            continue

        pe_ratio = rec.stock_pe if (rec.stock_pe and rec.stock_pe > 0) else (rec.market_cap_cr / rec.ttm_net_profit)
        noncash_cf = rec.ttm_net_profit + max(0.0, rec.ttm_depreciation or 0.0)
        cf_denom = noncash_cf if noncash_cf > 0 else rec.latest_cfo
        if cf_denom is None or cf_denom <= 0:
            rejections["invalid_cash_flow_denominator"] += 1
            continue

        pcf_ratio = rec.market_cap_cr / cf_denom
        pbv_ratio = rec.current_price / rec.book_value_per_share
        div_yield = rec.dividend_yield_pct if (rec.dividend_yield_pct is not None and rec.dividend_yield_pct >= 0) else 0.0

        survivors.append(
            EvaluatedCandidate(
                record=rec,
                is_financial=is_financial_industry(rec.sector, rec.industry),
                pe_ratio=round(pe_ratio, 2),
                pcf_ratio=round(pcf_ratio, 2),
                pbv_ratio=round(pbv_ratio, 2),
                dividend_yield_pct=round(div_yield, 2),
            )
        )

    return survivors, rejections


def _assign_peer_groups(candidates: list[EvaluatedCandidate], config: DremanConfig) -> dict[str, list[EvaluatedCandidate]]:
    """Group candidates by industry (with sector/market fallback for sparse industries) or whole market."""
    if config.selection_mode == "ABSOLUTE_MARKET":
        for c in candidates:
            c.peer_group = "Market Universe"
        return {"Market Universe": candidates}

    by_industry: dict[str, list[EvaluatedCandidate]] = {}
    for c in candidates:
        by_industry.setdefault(c.record.industry, []).append(c)

    by_sector: dict[str, list[EvaluatedCandidate]] = {}
    for c in candidates:
        by_sector.setdefault(c.record.sector, []).append(c)

    groups: dict[str, list[EvaluatedCandidate]] = {}
    for c in candidates:
        ind = c.record.industry
        sec = c.record.sector
        if ind != "Unknown" and len(by_industry.get(ind, [])) >= 5:
            grp = ind
        elif sec != "Unknown" and len(by_sector.get(sec, [])) >= 5:
            grp = f"{sec} (Sector)"
        else:
            grp = "Broad Market Peer Pool"
        c.peer_group = grp
        groups.setdefault(grp, []).append(c)
    return groups


def stage2_valuation_rank(candidates: list[EvaluatedCandidate], config: DremanConfig) -> list[EvaluatedCandidate]:
    """Stage 2: Compute valuation quintiles and retain bottom 40% (or 20%) contrarian candidates."""
    groups = _assign_peer_groups(candidates, config)
    weights = config.metric_weights
    survivors: list[EvaluatedCandidate] = []

    for grp_name, members in groups.items():
        pe_ranks = _percentile_ranks([m.pe_ratio for m in members], ascending=True)
        pcf_ranks = _percentile_ranks([m.pcf_ratio for m in members], ascending=True)
        pbv_ranks = _percentile_ranks([m.pbv_ratio for m in members], ascending=True)
        dy_ranks = _percentile_ranks([m.dividend_yield_pct for m in members], ascending=False)
        med_pe = _median([m.pe_ratio for m in members])

        raw_scores: list[float] = []
        for idx, m in enumerate(members):
            m.pe_pct_rank = pe_ranks[idx]
            m.pcf_pct_rank = pcf_ranks[idx]
            m.pbv_pct_rank = pbv_ranks[idx]
            m.dy_pct_rank = dy_ranks[idx]
            m.pe_quintile = _to_quintile(pe_ranks[idx])
            m.pcf_quintile = _to_quintile(pcf_ranks[idx])
            m.pbv_quintile = _to_quintile(pbv_ranks[idx])
            m.industry_median_pe = round(med_pe, 2)

            score = (
                weights["pe"] * m.pe_pct_rank
                + weights["pcf"] * m.pcf_pct_rank
                + weights["pbv"] * m.pbv_pct_rank
                + weights["div_yield"] * m.dy_pct_rank
            )
            m.composite_raw_score = round(score, 4)
            raw_scores.append(score)

        comp_ranks = _percentile_ranks(raw_scores, ascending=True)
        for idx, m in enumerate(members):
            m.composite_pct_rank = round(comp_ranks[idx], 4)
            if m.composite_pct_rank <= config.valuation_cutoff:
                m.passed_stage2 = True
                survivors.append(m)

    return survivors


def _compute_balance_sheet_metrics(c: EvaluatedCandidate) -> None:
    """Populate Current Ratio, Debt/Capital, Interest Coverage, and Equity/Assets."""
    rec = c.record
    eq = (rec.equity_capital or 0.0) + (rec.reserves or 0.0)
    debt = rec.borrowings if rec.borrowings is not None else 0.0
    if eq + debt > 0:
        c.debt_to_capital = round(debt / (eq + debt), 3)

    if rec.total_assets and rec.total_assets > 0 and eq > 0:
        c.equity_to_assets = round(eq / rec.total_assets, 3)

    if not c.is_financial:
        if rec.current_assets_est is not None and rec.current_liabilities_est and rec.current_liabilities_est > 0:
            c.current_ratio = round(rec.current_assets_est / rec.current_liabilities_est, 2)

        if rec.ttm_interest is not None:
            if rec.ttm_interest <= 0:
                c.interest_coverage = 999.0
            elif rec.ttm_pbt is not None:
                ebit = rec.ttm_pbt + rec.ttm_interest
                c.interest_coverage = round(ebit / rec.ttm_interest, 2)


def _qtr_yoy_changes(series: list[float | None]) -> list[float]:
    """Compute YoY % changes for the most recent quarters where t and t-4 exist."""
    changes: list[float] = []
    n = len(series)
    for idx in range(max(4, n - 2), n):
        curr = series[idx]
        prev = series[idx - 4]
        if curr is not None and prev is not None and prev > 0:
            changes.append(((curr - prev) / prev) * 100.0)
    return changes


def stage3_eclectic_audit(
    all_stage1: list[EvaluatedCandidate],
    stage2_survivors: list[EvaluatedCandidate],
    config: DremanConfig,
) -> tuple[list[EvaluatedCandidate], dict[str, int]]:
    """Stage 3: Run Indicators 1–4 fundamental & value-trap audit across Stage 2 survivors."""
    # Compute universe-wide benchmarks from Stage 1
    market_eps_growths: list[float] = []
    market_pes = [c.pe_ratio for c in all_stage1]
    peer_debt_caps: dict[str, list[float]] = {}

    for c in all_stage1:
        _compute_balance_sheet_metrics(c)
        if c.debt_to_capital is not None and not c.is_financial:
            peer_debt_caps.setdefault(c.peer_group, []).append(c.debt_to_capital)
        rec = c.record
        if rec.ttm_eps and rec.latest_fy_eps and rec.latest_fy_eps > 0:
            market_eps_growths.append(((rec.ttm_eps - rec.latest_fy_eps) / rec.latest_fy_eps) * 100.0)
        elif rec.latest_fy_eps and rec.prev_fy_eps and rec.prev_fy_eps > 0:
            market_eps_growths.append(((rec.latest_fy_eps - rec.prev_fy_eps) / rec.prev_fy_eps) * 100.0)

    market_median_pe = _median(market_pes, default=20.0)
    market_median_eps_growth = _median(market_eps_growths, default=5.0)

    failures = {"indicator_1": 0, "indicator_2": 0, "indicator_3": 0, "indicator_4": 0}
    passed: list[EvaluatedCandidate] = []

    for c in stage2_survivors:
        rec = c.record
        _compute_balance_sheet_metrics(c)

        # --- Indicator 1: Balance Sheet Strength ---
        payout_ok = True
        if c.dividend_yield_pct > 0 and rec.latest_dividend_payout_pct is not None:
            payout_ok = rec.latest_dividend_payout_pct < config.max_dividend_payout_pct

        if c.is_financial:
            eq_assets_ok = c.equity_to_assets is not None and c.equity_to_assets >= 0.08
            c.ind1_pass = eq_assets_ok and payout_ok
            c.ind1_detail = (
                f"Financials Eq/Assets={c.equity_to_assets or 'N/A'}, "
                f"Payout={rec.latest_dividend_payout_pct if rec.latest_dividend_payout_pct is not None else 'N/A'}%"
            )
        else:
            cr_ok = c.current_ratio is not None and c.current_ratio >= config.min_current_ratio
            peer_med_dc = _median(peer_debt_caps.get(c.peer_group, []), default=0.35)
            dc_limit = min(config.max_debt_to_capital_abs, max(0.45, peer_med_dc * 1.15))
            dc_ok = c.debt_to_capital is not None and c.debt_to_capital <= dc_limit
            ic_ok = c.interest_coverage is not None and c.interest_coverage >= config.min_interest_coverage
            c.ind1_pass = cr_ok and dc_ok and ic_ok and payout_ok
            ic_str = "Debt-Free" if (c.interest_coverage and c.interest_coverage >= 900) else f"{c.interest_coverage}x"
            c.ind1_detail = (
                f"CR={c.current_ratio if c.current_ratio is not None else 'N/A'}x, "
                f"Debt/Cap={c.debt_to_capital if c.debt_to_capital is not None else 'N/A'}, "
                f"IntCov={ic_str}"
            )

        # --- Indicator 2: Operating Quality ---
        c.roe_3y_avg = round(_mean(rec.roe_3y_series), 2) if rec.roe_3y_series else rec.roe_pct
        roe_ok = c.roe_3y_avg is not None and c.roe_3y_avg >= config.min_roe_3y_avg_pct

        opm_ok = True
        if rec.opm_3y_series and rec.ttm_opm_pct is not None:
            opm_3y_avg = _mean(rec.opm_3y_series)
            if opm_3y_avg > 0 and rec.ttm_opm_pct < 0.50 * opm_3y_avg:
                opm_ok = False

        cf_ok = True
        if not c.is_financial:
            sum_cfo = sum(rec.cfo_3y_series) if rec.cfo_3y_series else 0.0
            sum_pat = sum(rec.pat_3y_series) if rec.pat_3y_series else 0.0
            if sum_pat > 0:
                c.cfo_to_pat_3y = round(sum_cfo / sum_pat, 2)
                cf_ok = sum_cfo > 0 and c.cfo_to_pat_3y >= config.min_cfo_to_pat_3y
            else:
                cf_ok = sum_cfo > 0

        c.ind2_pass = roe_ok and opm_ok and cf_ok
        c.ind2_detail = f"3Y ROE={c.roe_3y_avg}%, CFO/PAT={c.cfo_to_pat_3y if c.cfo_to_pat_3y is not None else 'N/A'}"

        # --- Indicator 3: Short-Term Directional Trajectory (Screener.in Basic trailing/quarterly proxy) ---
        if rec.ttm_eps and rec.latest_fy_eps and rec.latest_fy_eps > 0:
            c.eps_growth_1y_pct = round(((rec.ttm_eps - rec.latest_fy_eps) / rec.latest_fy_eps) * 100.0, 1)
        elif rec.latest_fy_eps and rec.prev_fy_eps and rec.prev_fy_eps > 0:
            c.eps_growth_1y_pct = round(((rec.latest_fy_eps - rec.prev_fy_eps) / rec.prev_fy_eps) * 100.0, 1)

        q_changes = _qtr_yoy_changes(rec.qtr_pat_series)  # type: ignore[arg-type]
        if q_changes:
            c.qtr_yoy_pat_latest_pct = round(q_changes[-1], 1)

        no_eps_cliff = c.eps_growth_1y_pct is not None and c.eps_growth_1y_pct >= -config.max_eps_cliff_drop_pct
        no_qtr_cliff = not (len(q_changes) >= 2 and q_changes[-1] < -30.0 and q_changes[-2] < -30.0)
        benchmark_floor = min(-10.0, market_median_eps_growth - 20.0)
        rel_trajectory_ok = c.eps_growth_1y_pct is not None and c.eps_growth_1y_pct >= benchmark_floor

        c.ind3_pass = no_eps_cliff and no_qtr_cliff and rel_trajectory_ok
        c.ind3_detail = (
            f"TTM EPS vs FY={c.eps_growth_1y_pct}%, "
            f"Latest Qtr YoY PAT={c.qtr_yoy_pat_latest_pct}% (MktMed={round(market_median_eps_growth, 1)}%)"
        )

        # --- Indicator 4: Conservative Margin of Safety (15% EPS Haircut - Rule 6) ---
        c.conservative_forward_pe = round(c.pe_ratio / (1.0 - config.forward_eps_haircut), 2)
        pe_ceiling = max(c.industry_median_pe or market_median_pe, market_median_pe)
        c.ind4_pass = c.conservative_forward_pe <= pe_ceiling
        c.ind4_detail = f"Haircut Fwd P/E={c.conservative_forward_pe} vs Peer/Mkt Ceiling={round(pe_ceiling, 2)}"

        if not c.ind1_pass:
            failures["indicator_1"] += 1
        if not c.ind2_pass:
            failures["indicator_2"] += 1
        if not c.ind3_pass:
            failures["indicator_3"] += 1
        if not c.ind4_pass:
            failures["indicator_4"] += 1

        if c.ind1_pass and c.ind2_pass and c.ind3_pass and c.ind4_pass:
            c.passed_stage3 = True
            passed.append(c)

    return passed, failures


def _build_contrarian_thesis(c: EvaluatedCandidate) -> str:
    """Create a concise, data-grounded contrarian thesis strictly from observed fundamentals."""
    rec = c.record
    discount_pct = 0.0
    if c.industry_median_pe and c.industry_median_pe > 0:
        discount_pct = round((1.0 - (c.pe_ratio / c.industry_median_pe)) * 100.0, 1)

    quality_bits = [f"3Y avg ROE {c.roe_3y_avg}%"]
    if c.cfo_to_pat_3y is not None:
        quality_bits.append(f"3Y CFO/PAT {c.cfo_to_pat_3y}x")
    if not c.is_financial and c.debt_to_capital is not None:
        quality_bits.append(f"Debt/Cap {c.debt_to_capital}")
    elif c.is_financial and c.equity_to_assets is not None:
        quality_bits.append(f"Eq/Assets {c.equity_to_assets}")

    return (
        f"Priced in {c.peer_group} bottom-40% contrarian tier at {c.pe_ratio}x P/E "
        f"({discount_pct:+.1f}% vs peer median {c.industry_median_pe}x), {c.pcf_ratio}x P/CF, and {c.pbv_ratio}x P/BV. "
        f"Fundamentals remain intact ({', '.join(quality_bits)}; "
        f"15%-haircut P/E {c.conservative_forward_pe}x), creating positive surprise asymmetry."
    )


def stage4_construct_portfolio(
    survivors: list[EvaluatedCandidate], config: DremanConfig
) -> list[EvaluatedCandidate]:
    """Stage 4: Select equal-weighted portfolio enforcing max-per-industry and >=15 industries."""
    # Sort strictly by composite valuation percentile (cheapest first), tie-breaking by 3Y ROE
    ordered = sorted(
        survivors,
        key=lambda c: (c.composite_pct_rank, c.composite_raw_score, -(c.roe_3y_avg or 0.0)),
    )

    selected: list[EvaluatedCandidate] = []
    industry_counts: dict[str, int] = {}

    # Pass 1: prioritize one stock per distinct industry first to maximize industry breadth (>= 15)
    for c in ordered:
        if len(selected) >= config.portfolio_size:
            break
        ind = c.record.industry
        if industry_counts.get(ind, 0) == 0:
            selected.append(c)
            industry_counts[ind] = 1

    # Pass 2: fill remaining slots up to max_per_industry (default 2)
    for c in ordered:
        if len(selected) >= config.portfolio_size:
            break
        if c in selected:
            continue
        ind = c.record.industry
        if industry_counts.get(ind, 0) < config.max_per_industry:
            selected.append(c)
            industry_counts[ind] = industry_counts.get(ind, 0) + 1

    if selected:
        weight = round(100.0 / len(selected), 2)
        for c in selected:
            c.target_weight_pct = weight
            c.action = "BUY"
            c.contrarian_thesis = _build_contrarian_thesis(c)

    return selected


def stage5_rebalance_decisions(
    all_stage2_evaluated: list[EvaluatedCandidate],
    portfolio: list[EvaluatedCandidate],
    existing_holdings: list[str] | None,
    config: DremanConfig,
) -> list[EvaluatedCandidate]:
    """Stage 5: Apply Dreman Rules 10–12 rebalance logic for existing holdings + new buys."""
    held_set = {t.strip().upper() for t in (existing_holdings or []) if t.strip()}
    if not held_set:
        return list(portfolio)

    by_ticker = {c.record.ticker.upper(): c for c in all_stage2_evaluated}
    decisions: list[EvaluatedCandidate] = []
    seen: set[str] = set()

    # Evaluate existing holdings first (Rules 10–12)
    for ticker in sorted(held_set):
        c = by_ticker.get(ticker)
        if c is None:
            continue
        seen.add(ticker)
        in_bottom_40 = c.composite_pct_rank <= 0.40
        expanded_to_top = (c.pe_quintile >= 4 and c.pcf_quintile >= 4) or c.composite_pct_rank > 0.60

        if not c.ind1_pass or expanded_to_top:
            c.action = "SELL"
            c.target_weight_pct = 0.0
            reason = (
                "Balance sheet solvency (Indicator 1) deteriorated"
                if not c.ind1_pass
                else f"Multiple expanded into expensive tier (P/E Q{c.pe_quintile}, P/CF Q{c.pcf_quintile})"
            )
            c.contrarian_thesis = f"ROTATE OUT (Rule 10-12): {reason}."
        elif in_bottom_40 and c.ind1_pass and c.ind2_pass and c.ind3_pass:
            c.action = "HOLD"
            c.contrarian_thesis = _build_contrarian_thesis(c)
        elif in_bottom_40 and c.ind1_pass:
            # Rule 11/12: Hold through minor negative surprises unless Indicator 1 breaks
            c.action = "HOLD"
            c.contrarian_thesis = (
                f"HOLD THROUGH MINOR SURPRISE (Rule 11-12): Balance sheet intact ({c.ind1_detail}) "
                f"and stock remains in contrarian bottom-40% tier ({c.pe_ratio}x P/E)."
            )
        else:
            c.action = "SELL"
            c.target_weight_pct = 0.0
            c.contrarian_thesis = "ROTATE OUT: Fundamental quality/trajectory or valuation discipline no longer satisfied."
        decisions.append(c)

    # Add portfolio selections (HOLD if already held and kept, BUY if new)
    for p in portfolio:
        tk = p.record.ticker.upper()
        if tk in seen:
            continue
        p.action = "HOLD" if tk in held_set else "BUY"
        decisions.append(p)

    return decisions


def run_dreman_pipeline(
    records: list[CompanyRecord],
    total_universe_matched: int,
    config: DremanConfig,
    existing_holdings: list[str] | None = None,
    schedule_enricher: Any | None = None,
) -> PipelineResult:
    """Execute Stages 1–5 sequentially and return the full PipelineResult."""
    stage1_survivors, stage1_rej = stage1_filter(records, config)
    stage2_survivors = stage2_valuation_rank(stage1_survivors, config)

    held_set = {t.strip().upper() for t in (existing_holdings or []) if t.strip()}
    held_non_stage2 = [c for c in stage1_survivors if c.record.ticker.upper() in held_set and not c.passed_stage2]
    audit_pool = stage2_survivors + held_non_stage2

    # Optionally enrich Balance Sheet schedules ONLY for Stage 2 survivors & held non-financials
    if schedule_enricher is not None and audit_pool:
        non_fin_records = [c.record for c in audit_pool if not c.is_financial]
        if non_fin_records:
            schedule_enricher(non_fin_records)

    stage3_survivors, stage3_fail = stage3_eclectic_audit(stage1_survivors, stage2_survivors, config)
    if held_non_stage2:
        stage3_eclectic_audit(stage1_survivors, held_non_stage2, config)
    portfolio = stage4_construct_portfolio(stage3_survivors, config)
    rebalance = stage5_rebalance_decisions(stage1_survivors, portfolio, existing_holdings, config)

    distinct_inds = len({c.record.industry for c in portfolio})
    funnel = ScreeningFunnel(
        total_universe_matched=total_universe_matched,
        total_fetched=len(records),
        passed_stage1=len(stage1_survivors),
        passed_stage2=len(stage2_survivors),
        passed_stage3=len(stage3_survivors),
        final_selected=len(portfolio),
        distinct_industries=distinct_inds,
        stage1_rejections=stage1_rej,
        stage3_failures=stage3_fail,
    )

    return PipelineResult(
        config=config,
        funnel=funnel,
        portfolio=portfolio,
        rebalance_actions=rebalance,
        all_evaluated=stage1_survivors,
    )
