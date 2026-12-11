# System Architecture — MAA_StockAnalysis_V1

## 1. High-Level Architecture Diagram

```mermaid
flowchart TD
    ENV[".env Credentials & CLI Config"] --> ORCH["run_pipeline.py (4-Agent Orchestrator)"]

    subgraph External_Data["External Free-Tier Data Sources"]
        SCR["Screener.in Basic (HTML & Schedules JSON)"]
        GRW["Groww Public Chart API (NSE/BSE Daily OHLCV + NIFTY)"]
        FRED["FRED St. Louis CSV (DGS10, DEXINUS, DCOILBRENTEU)"]
    end

    subgraph Agent_1["Agent 1: Dreman Contrarian Screener"]
        SC["screener_client.py"] --> DE["dreman_engine.py (Stages 1-5)"]
        DE --> FM["formatter.py (portfolio.json / report.md)"]
    end

    subgraph Downstream_Agents["Downstream 25-Stock Specialist Agents"]
        OC["ohlcv_client.py"] --> TA["technical_agent.py (Agent 2: Murphy 10-Module)"]
        DRC["deep_research_client.py"] --> FA["fundamental_agent.py (Agent 3: 10-Pt + 2-Stage DCF)"]
        DRC --> RA["risk_redflag_agent.py (Agent 4: Chief Risk & Global Macro)"]
        OC --> RA
        FA --> RA
        TA --> RA
    end

    SCR --> SC
    SCR --> DRC
    GRW --> OC
    FRED --> OC

    ORCH --> Agent_1
    FM -->|"Top 25 Equal-Weighted Picks"| Downstream_Agents
    TA --> SYN["synthesize_decision()"]
    FA --> SYN
    RA --> SYN

    SYN --> XLSX["excel_exporter.py -> Equity Research Report <Date>.xlsx"]
    SYN --> MDJ["master_report.md & master_signals.json"]
    XLSX --> EMAIL["email_notifier.py (Optional Gmail SMTP)"]
```

---

## 2. Component Responsibilities

| Component | Layer | Responsibility |
| :--- | :--- | :--- |
| `config.py` | Config | Holds immutable `DremanConfig` thresholds (market cap, `INDUSTRY_RELATIVE`, `ECLECTIC_40_PCT`, `TAXABLE`, `portfolio_size=25`, `min_industries=15`). |
| `screener_client.py` | Ingestion | Authenticates with Screener.in Basic via CSRF login, paginates `/screen/raw/`, parses `#top-ratios`, `#profit-loss`, `#balance-sheet`, `#cash-flow`, `#quarters`, and Balance Sheet schedules (`/api/company/{id}/schedules/`). |
| `dreman_engine.py` | Agent 1 | Executes Dreman Stages 1–5: universe/history filter, industry-relative valuation quintiles, Indicators 1–4 with 15% EPS haircut, diversification (`>= 15` industries, max 2/industry), and rebalance actions. |
| `ohlcv_client.py` | Ingestion | Fetches 2-year Daily OHLCV from Groww (`NSE`/`BSE`/`NIFTY`), resamples ISO Weekly bars, fetches global macro series (`DGS10`, `DEXINUS`, `DCOILBRENTEU`) from FRED CSV, and caches JSON locally (`12h` TTL). |
| `technical_agent.py` | Agent 2 | Executes John J. Murphy's 6-step pipeline: Weekly/Daily Dow swing trends, ADX(14) regime lock, 3-touch graded S&R, Fibonacci, Speedlines, round-number offsets, chart/candlestick patterns, 3-layer breakout & pullback logic, and 4% stop / 2:1 RRR sizing. |
| `deep_research_client.py` | Ingestion | Extracts 5-year consolidated financials, `Material Cost %`, `CapEx` (`Fixed assets purchased - sold`), `Cash Equivalents`, `Debtor/Inventory Days`, `#shareholding`, `#analysis` pros/cons, and BSE Reg 30 headlines (`24h` TTL). |
| `fundamental_agent.py` | Agent 3 | Executes Stage 1 governance gate, Stage 2 10-Point Checklist & 3-factor DuPont ROE, Stage 3 India-calibrated 2-Stage 10Y FCFF DCF (with Maintenance CapEx & Excess-Return bank model) + ±10% Intrinsic Value Band, and Stage 4 Verdict. |
| `risk_redflag_agent.py` | Agent 4 | Chief Risk Officer with absolute VETO power: Tier 1 Governance (11-point keyword/ownership scan), Tier 2 Accounting Forensics (CFO/PAT, DSO, DuPont leverage, depreciation, dilution), Tier 3 Global Macro & stock return correlations (`crude_corr`, `usdinr_corr`), Tier 4 Position Sizing. |
| `excel_exporter.py` | Presentation | Generates single-sheet `Dashboard` `.xlsx` with title banner, 6 live-formula KPI cards, color-coded 4-agent headers, frozen panes, and auto-filters. |
| `email_notifier.py` | Delivery | Builds clean inline-CSS HTML summary email (`Hey, Investor`) and sends `.xlsx` over Gmail SMTP SSL (port 465). |
| `run_pipeline.py` | Orchestrator | Chains Agent 1 -> Agents 2, 3, 4 -> Master Synthesis -> Excel + optional Email. |

---

## 3. Architectural Design Choices
1. **Two-Pass Polite Scraping:** Agent 1 fetches only main company pages during the 500-stock scan (`fetch_schedules=False`) and expands Balance Sheet schedules only for the ~150 Stage 2 non-financial survivors—cutting Screener.in HTTP traffic by ~70%.
2. **Separation of Valuation vs. Forensic Vetoes:** Overpaying relative to DCF (`AVOID_OVERVALUED`) is kept separate from `VETO_RED_FLAG` so clean quality compounders are never mislabeled as governance/accounting frauds.
3. **Graceful External Feed Fallbacks:** Indian equity OHLCV routes through Groww (`NSE`/`BSE`) with Yahoo Finance fallback, while global macro feeds (`US10Y`, `USD/INR`, `Brent Crude`) route through FRED CSV to avoid Yahoo rate-limit (`429`) outages.
4. **Disk Caching with TTL:** Every HTTP layer (`universe`, `companies`, `deep`, `ohlcv`) caches JSON locally so development iterations and re-runs execute in seconds.
