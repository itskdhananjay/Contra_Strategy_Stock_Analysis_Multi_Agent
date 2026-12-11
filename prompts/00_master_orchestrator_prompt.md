# Master Orchestrator Prompt — MAA_StockAnalysis_V1 (4-Agent System)

Use this consolidated prompt to instruct an autonomous coding/research agent (Gemini / Antigravity) to build and run the complete **MAA_StockAnalysis_V1** pipeline from scratch.

---

```markdown
# SYSTEM ROLE & OBJECTIVE
Build and execute an autonomous 4-Agent Indian Equity Contrarian Research & Risk Pipeline (`MAA_StockAnalysis_V1`) using free-tier data sources:
1. **Agent 1 — Dreman Contrarian Screener** (Screener.in Basic, free tier)
2. **Agent 2 — John J. Murphy Technical Analyst** (2-Year Daily & Weekly OHLCV via Groww NSE/BSE API)
3. **Agent 3 — Fundamental Research & India-Calibrated 2-Stage DCF Valuation Agent** (5Y consolidated financials, schedules, shareholding, BSE announcements)
4. **Agent 4 — Chief Risk, Forensic Audit & Global Macro Officer** (Tier 1 Governance, Tier 2 Accounting Forensics, Tier 3 Global Macro & Correlations via FRED CSV `DGS10` / `DEXINUS` / `DCOILBRENTEU` + `NIFTY`, Tier 4 Position Sizing & Veto Gate)

---

# CREDENTIALS & SECURITY RULES
- Read all credentials strictly from `.env` (`SCREENER_EMAIL`, `SCREENER_PASSWORD`, and optional `GMAIL_SENDER`, `GMAIL_APP_PASSWORD`).
- NEVER hardcode passwords, tokens, or personal emails in source code or documentation.

---

# CHAINED PIPELINE SPECIFICATION

### Step 1: Agent 1 — Dreman Contrarian Screen (`500 -> 25`)
- Scan top 500 NSE/BSE equities (`Market Capitalization > 10000` Cr) on Screener.in Basic.
- Enforce Dreman Hard Negative Constraints: no technicals, no beta/correlation selection, no 3–5Y EPS projections, no `< 3` years audited history or negative TTM PAT/OCF.
- Rank `INDUSTRY_RELATIVE` (Rule 20) across P/E, P/CF, P/BV, and Dividend Yield (`TAXABLE` weights: 0.32/0.32/0.28/0.08), retain Bottom 40% (`ECLECTIC_40_PCT`).
- Expand Balance Sheet schedules for shortlisted non-financials and apply Indicators 1–4 (Current Ratio >= 1.2x, conservative Debt/Cap, IntCov >= 3.0x, Payout < 75%; 3Y ROE >= 10%, CFO/PAT >= 0.60; no earnings cliff; 15% EPS haircut `conservative_forward_pe`).
- Select **25 equal-weighted (4.0%) stocks** across **`>= 15` distinct industries** (max 2/industry) -> `output/portfolio.json`.

### Step 2: Downstream 25-Stock Analysis (Agents 2, 3 & 4)
Feed all 25 tickers from `output/portfolio.json` immediately into:
- **Agent 2 (Murphy Technical):** Fetch 2Y Daily & Weekly OHLCV (`Groww` NSE/BSE + ISO weekly resample). Run Weekly/Daily Dow swing trend, ADX(14) regime (`TRENDING` / `RANGE_BOUND` / `TRANSITIONAL`), `>=3`-touch graded S&R, Fibonacci, Speedlines, round-number order offsets, chart/candle patterns, 3-layer breakout filter + **Pullback-in-Uptrend** setup, `WAIT_TRIGGER` watch state, and `<= 4.0%` stop / `>= 2.0:1` RRR hard gates.
- **Agent 3 (Fundamental & 2-Stage DCF):** Fetch 5Y consolidated P&L, `Material Cost %`, Balance Sheet, `CapEx`, Ratios (`Debtor/Inventory Days`), Shareholding, Pros/Cons, and BSE announcements. Run Stage 1 governance gate, Stage 2 10-Point Checklist & 3-Factor DuPont ROE, Stage 3 India-calibrated 10Y DCF (`R_f=6.8%`, `ERP=5.0%`, `g_term=4.8%`, Maintenance CapEx adjustment, 15% near-term haircut; Excess-Return model for Financials) + ±10% Intrinsic Value Band -> `BUY` / `HOLD` / `SELL` / `REJECT_RED_FLAG`.
- **Agent 4 (Chief Risk & Global Macro Officer):** Fetch FRED macro (`DGS10`, `DEXINUS`, `DCOILBRENTEU`) + `NIFTY`. Run Tier 1 Governance (11 checks), Tier 2 Accounting Forensics (separating `valuation_overpayment_flag` from forensic vetoes), Tier 3 Global Risk (sector + `crude_corr`, `usdinr_corr`), and Tier 4 Sizing (`<=2%` risk, `<=5%` position cap, `<=15%` sector cap, `<=50%` deployed cap, 50% cut on `REDUCE_SIZE`, `0` on `VETO`).

### Step 3: Synthesis & Single-Sheet Excel Dashboard
Synthesize `HIGH_CONVICTION_BUY`, `REDUCED_SIZE_BUY`, `TECHNICAL_BUY_FAIR_VALUE`, `VALUE_INTACT_WAIT_TECH_ENTRY`, `AVOID_OVERVALUED`, and `VETO_RED_FLAG`.
Export a single-sheet Excel Dashboard `output/Equity Research Report <Date>.xlsx` (`Dashboard`):
- **Row 1:** `Equity Research Report <Date> - Investment Dashboard`
- **Rows 3–5:** 6 live-formula KPI Cards (`Shortlisted Stocks`, `Actionable Buys`, `Value / Wait Tech`, `Risk Vetoes`, `Overvalued (Avoid)`, `Macro Regime`)
- **Row 7:** Color-coded 5-group banner (`CORE & MASTER` | `AGENT 1: CONTRA` | `AGENT 2: TECHNICAL` | `AGENT 3: FUNDAMENTAL` | `AGENT 4: RISK & GLOBAL`)
- **Row 8:** Frozen, auto-filtered 29-column headers
- **Rows 9+:** Priority-sorted stock rows (no charts).

### Step 4: Optional Gmail SMTP Delivery (`--notify-email`)
When `--notify-email` is enabled, send over `smtp.gmail.com:465` using `GMAIL_SENDER` & `GMAIL_APP_PASSWORD`:
- **Subject:** `Equity Research Report <Date>`
- **Body:** `Hey, Investor` / `Please find the analysis report as of <Date>` + inline-CSS Master table
- **Attachment:** ONLY `Equity Research Report <Date>.xlsx`.
```
