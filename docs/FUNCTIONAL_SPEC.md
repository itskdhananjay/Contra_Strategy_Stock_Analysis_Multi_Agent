# Functional Specification — MAA_StockAnalysis_V1

## 1. Purpose & Scope
`MAA_StockAnalysis_V1` systematically identifies out-of-favor, financially sound Indian large/mid-cap equities and validates each candidate across four independent analytical disciplines before sizing positions or issuing execution signals.

---

## 2. Hard Negative Guardrails (Enforced Across Agent 1)
1. **No Technical Timing in Screening (Rule 1):** Agent 1 uses zero price/volume momentum or technical oscillators during universe selection.
2. **No Beta / Correlation Selection (Rule 3):** Agent 1 never ranks stocks by beta or price correlation.
3. **No 3–5 Year Consensus Extrapolation (Rule 8):** Never justifies high multiples using multi-year growth targets.
4. **No Recent IPOs or Concept Stocks (Rule 15):** Excludes companies with `< 3` full annual audited financial periods or negative TTM earnings/operating cash flow.

---

## 3. Agent Functional Rules

### Agent 1: David Dreman Contrarian Screener (`dreman_engine.py`)
- **Stage 1 (Universe & Quality):** Filters Indian equities above `min_market_cap_cr` (default `₹10,000 Cr`, top `500`), requiring `>= 3` annual years, `TTM Net Profit > 0`, `Latest CFO > 0`, and `Book Value > 0`.
- **Stage 2 (Industry-Relative Bottom 40%):** Groups by Screener.in industry (`>= 5` peers, else sector fallback), ranks `P/E`, `P/CF`, `P/BV` ascending and `Dividend Yield` descending. Under `TAXABLE` profile, weights `(P/E: 0.32, P/CF: 0.32, P/BV: 0.28, DivYield: 0.08)` and retains the cheapest `40%`.
- **Stage 3 (Eclectic Audit — Indicators 1–4):**
  - *Indicator 1 (Balance Sheet):* Non-financials require `Current Ratio >= 1.2x`, `Debt/Capital <= min(0.65, max(0.45, peer_median * 1.15))`, `Interest Coverage >= 3.0x`, `Dividend Payout < 75%`. Financials require `Equity/Assets >= 8%` and `Payout < 75%`.
  - *Indicator 2 (Operating Quality):* `3Y avg ROE >= 10%`, no `> 50%` OPM collapse, and `3Y CFO/PAT >= 0.60` (non-financials).
  - *Indicator 3 (Near-Term Trajectory):* Rejects `> 25%` TTM vs FY EPS cliffs or two consecutive `> 30%` YoY quarterly PAT drops (Screener.in Basic proxy for consensus revisions).
  - *Indicator 4 (Margin of Safety):* Applies a `15%` haircut to TTM EPS (`conservative_forward_pe = P/E / 0.85`) and requires it to remain below `max(peer_median_pe, market_median_pe)`.
- **Stage 4 (Diversification):** Selects `25` equal-weighted (`4.0%`) stocks spanning `>= 15` distinct industries (max `2` per industry).
- **Stage 5 (Rebalance Rules 10–12):** Supports optional `holdings.txt` to emit `HOLD` (value & solvency intact, even through minor surprises), `SELL` (multiple expanded to top quintiles or Indicator 1 broke), or `BUY` (new picks).

### Agent 2: John J. Murphy Technical Analyst (`technical_agent.py`)
- **Step 1 (Multi-Degree Trend & Regime):** Weekly swing pivots (`Primary`), Daily swing pivots (`Intermediate`), and 14-period `ADX` (`TRENDING` if `ADX >= 25` & rising, `RANGE_BOUND` if `ADX < 20`, else `TRANSITIONAL`).
- **Step 2 (Levels & Offsets):** Clusters `>= 3`-touch S&R zones spaced `>= 10` bars apart (graded `STRONG`/`MODERATE`/`WEAK`), computes Fibonacci (`23.6%`–`61.8%`) and `1/3` & `2/3` Speedlines, and offsets entries/stops away from psychological round numbers.
- **Step 3 (Patterns & Triggers):** Detects Double Bottom, Ascending/Symmetrical Triangle, Bull Flag, Rectangle, Measured Move, Key Reversal Day, Engulfing/Hammer/Morning Star/Piercing candles, and Gaps.
- **Step 4 (3-Layer Breakout + Pullback Entry):** Requires `>= 1%` close penetration, `2` consecutive closes, `Volume > 10D SMA`, and `OBV > OBV EMA(20)` for breakouts—OR qualifies **Pullback-in-Uptrend** setups (`21/50 EMA`, `38.2%–61.8%` Fib, or Support with OBV/volume confirmation). Setups passing trend/pattern/S&R/risk without breakout yet emit `WAIT_TRIGGER` (`WATCH`) with `breakout_trigger`.
- **Step 5–6 (Regime Indicators & Risk Gate):** Checks EMA/MACD (trending) or RSI/Bollinger (range-bound). Hard-rejects (`NO_TRADE`) if `stop_distance_pct > 4.0%` or `RRR < 2.0:1`. Sizes `2` equal tranches risking `<= 2.0%` equity.

### Agent 3: Fundamental Research & 2-Stage DCF (`fundamental_agent.py`)
- **Stage 1 (Governance Gate):** Scans `#analysis .cons`, `#documents` BSE Reg 30 announcements, and quarterly promoter holding for disqualifiers (`REJECT_RED_FLAG`).
- **Stage 2 (10-Point Checklist & DuPont):** Evaluates `GPM > 20%`, Sales/PAT alignment, EPS/PAT dilution check, `D/E < 0.50` & `IntCov >= 3.0x`, Inventory & DSO (`channel stuffing`) trends, `5Y CFO > 0`, DuPont `ROE > 25%`, and 5Y track record.
- **Stage 3 (India-Calibrated 2-Stage DCF):** Uses `R_f = 6.8%`, `ERP = 5.0%`, `beta` vs Nifty 50, `g_term = 4.8%` (capped `<= 5.0%`), Maintenance CapEx adjustment, and 15% near-term haircut. Computes `Fair Value` and `±10%` Intrinsic Value Band (Excess-Return model for Financials).
- **Stage 4 (Verdict):** `BUY` (`checklist >= 7` & `CMP < Band Low`), `HOLD` (`CMP <= Band High`), `SELL` (`CMP > Band High`), or `REJECT_RED_FLAG`.

### Agent 4: Chief Risk & Forensic Audit Officer (`risk_redflag_agent.py`)
- **Tier 1 (Governance):** 11-category keyword/filing & promoter/FII/DII ownership audit -> `FAIL` triggers `VETO`.
- **Tier 2 (Accounting Forensics):** Checks 5Y CFO/PAT `< 0.65x`, DSO spike `> +25%`, DuPont debt trap, `> 30%` depreciation rate drop, and `> 15%` equity dilution. Overpayment is tracked separately (`valuation_overpayment_flag`) without causing false forensic vetoes.
- **Tier 3 (Global & Macro Risk):** Pulls live `^NSEI` (Groww) and `DGS10` / `DEXINUS` / `DCOILBRENTEU` (FRED CSV), computes stock return correlations (`crude_corr`, `usdinr_corr`), and grades `import_commodity_dependency`, `low_cost_replication_threat`, `fx_geopolitical_exposure`, and `macro_index_regime`.
- **Tier 4 (Position Sizing & Caps):** Enforces `<= 50%` deployed exposure, `<= 15%` sector cap, `<= 5%` single-stock cap, `<= 2%` per-trade risk, `4%` stop / `2:1` RRR, and cuts size by 50% (`REDUCE_SIZE`) on `HIGH` global risk or Tier-2 warnings.

---

## 4. Master Synthesis Decision Matrix (`run_pipeline.py`)

| Fundamental Verdict | Technical Signal | Risk Decision | Master Decision |
| :--- | :--- | :--- | :--- |
| `REJECT_RED_FLAG` or any | Any | `VETO` | `VETO_RED_FLAG` |
| `SELL` | Any | `APPROVE` / `REDUCE_SIZE` | `AVOID_OVERVALUED` |
| `BUY` | `BUY` | `APPROVE` | `HIGH_CONVICTION_BUY` |
| `BUY` | `BUY` | `REDUCE_SIZE` | `REDUCED_SIZE_BUY` |
| `HOLD` | `BUY` | `APPROVE` / `REDUCE_SIZE` | `TECHNICAL_BUY_FAIR_VALUE` |
| `BUY` / `HOLD` | `WAIT_TRIGGER` / `NO_TRADE` | `APPROVE` / `REDUCE_SIZE` | `VALUE_INTACT_WAIT_TECH_ENTRY` |
