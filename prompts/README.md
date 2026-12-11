# Consolidated Agent Prompts

This folder contains the exact, sanitized prompts required to recreate the entire **MAA_StockAnalysis_V1** 4-agent equity research pipeline in Gemini, Antigravity, or any multi-agent LLM environment.

| Prompt File | Role | Input | Output |
| :--- | :--- | :--- | :--- |
| [00_master_orchestrator_prompt.md](./00_master_orchestrator_prompt.md) | End-to-End 4-Agent Pipeline + Single-Sheet Excel Dashboard + SMTP | Universe config & `.env` | All 4 agent outputs + `Equity Research Report <Date>.xlsx` |
| [01_contra_screener_agent.md](./01_contra_screener_agent.md) | Agent 1: Dreman Quantitative Contrarian Screener | Screener.in Basic (Top 500 Indian equities) | 25 equal-weighted picks (`portfolio.json`) |
| [02_technical_analysis_agent.md](./02_technical_analysis_agent.md) | Agent 2: John J. Murphy 10-Module Technical Analyst | Weekly & Daily OHLCV (Groww NSE/BSE) | `BUY` / `WAIT_TRIGGER` / `NO_TRADE` + Entry/Stop/T2/RRR |
| [03_fundamental_dcf_agent.md](./03_fundamental_dcf_agent.md) | Agent 3: Fundamental & India-Calibrated 2-Stage DCF | 5Y Screener.in financials, shareholding & filings | 10-Pt Checklist + DCF Fair Value Band + Verdict |
| [04_risk_global_forensic_agent.md](./04_risk_global_forensic_agent.md) | Agent 4: Chief Risk & Global Macro Officer | Deep filings + OHLCV + FRED Macro + Upstream signals | `APPROVE` / `REDUCE_SIZE` / `VETO` + Approved Shares |

## Chaining Order
1. Run **Prompt 01** to narrow the 500+ Indian large/mid-cap universe down to **25 diversified contrarian candidates**.
2. Pass those 25 tickers simultaneously into **Prompts 02, 03, and 04** (passing Technical & Fundamental outputs plus FRED Global Macro feeds into **Prompt 04** as the final Veto Gate).
3. Synthesize into the single-sheet `Dashboard` Excel file (`Equity Research Report <Date>.xlsx`) or run **Prompt 00** to scaffold/execute the whole system end-to-end.
