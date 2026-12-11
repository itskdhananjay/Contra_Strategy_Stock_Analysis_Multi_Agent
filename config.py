"""Configuration definitions for the Dreman Indian Contrarian Equity Analyst Agent."""

from dataclasses import dataclass
from typing import Literal

SelectionMode = Literal["INDUSTRY_RELATIVE", "ABSOLUTE_MARKET"]
ScreenDepth = Literal["ECLECTIC_40_PCT", "PURE_QUINTILE_20_PCT"]
TaxStatus = Literal["TAXABLE", "TAX_EXEMPT"]


@dataclass(frozen=True)
class DremanConfig:
    """Runtime configuration parameters aligned with Dreman's behavioral value methodology."""

    market_universe: str = "India NSE/BSE Large & Mid-Cap (Market Cap > ₹5,000 Cr via Screener.in Basic)"
    min_market_cap_cr: float = 5000.0
    universe_limit: int = 500
    selection_mode: SelectionMode = "INDUSTRY_RELATIVE"
    screen_depth: ScreenDepth = "ECLECTIC_40_PCT"
    tax_status: TaxStatus = "TAXABLE"
    portfolio_size: int = 25
    min_industries: int = 15
    max_per_industry: int = 2

    # Stage 1 & 3 thresholds
    min_operating_years: int = 3
    min_current_ratio: float = 1.2
    max_debt_to_capital_abs: float = 0.65
    min_interest_coverage: float = 3.0
    max_dividend_payout_pct: float = 75.0
    min_roe_3y_avg_pct: float = 10.0
    min_cfo_to_pat_3y: float = 0.60
    max_eps_cliff_drop_pct: float = 25.0
    forward_eps_haircut: float = 0.15

    # Network & cache politeness for Screener.in Basic
    request_delay_sec: float = 0.25
    max_workers: int = 3
    cache_ttl_hours: float = 24.0

    @property
    def valuation_cutoff(self) -> float:
        """Return fractional rank cutoff for Stage 2 retention."""
        return 0.20 if self.screen_depth == "PURE_QUINTILE_20_PCT" else 0.40

    @property
    def metric_weights(self) -> dict[str, float]:
        """Return Stage 2 valuation metric weights reflecting tax profile."""
        if self.tax_status == "TAXABLE":
            return {"pe": 0.32, "pcf": 0.32, "pbv": 0.28, "div_yield": 0.08}
        return {"pe": 0.25, "pcf": 0.25, "pbv": 0.25, "div_yield": 0.25}
