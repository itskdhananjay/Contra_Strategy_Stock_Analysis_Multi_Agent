# MAA_StockAnalysis_V1 — Multi-Agent Indian Equity Contrarian Research & Risk System

An autonomous **4-Agent Quantitative Equity Research Pipeline** for Indian NSE/BSE equities built on:
1. **Agent 1 — Contrarian Screener** (David Dreman's *Contrarian Investment Strategies: The Next Generation* via Screener.in Basic)
2. **Agent 2 — Quantitative Technical Analyst** (John J. Murphy's *Technical Analysis of the Financial Markets* — 10 operational modules on Weekly & Daily OHLCV)
3. **Agent 3 — Fundamental Research & 2-Stage DCF Valuation** (3-Stage Limited-Resource Equity Research + India-calibrated 10-year FCFF DCF / Excess-Return Bank Model + DuPont + 10-Point Checklist)
4. **Agent 4 — Chief Risk & Forensic Audit Officer** (Tier 1 Governance, Tier 2 Accounting Forensics, Tier 3 Global Macro Contagion & Correlations via FRED, Tier 4 Position Sizing & Veto Gate)

---

## Architecture Overview

```
[Screener.in Basic] ──► Agent 1: Contra Screener (500+ → 25 Stocks)
                              │
        ┌─────────────────────┼─────────────────────┐
        ▼                     ▼                     ▼
  Agent 2: Technical    Agent 3: Fundamental   Agent 4: Chief Risk
  (Groww NSE/BSE OHLCV) (5Y Deep Screener.in)  (& FRED Global Macro)
        └─────────────────────┼─────────────────────┘
                              ▼
             Master 4-Agent Decision Synthesis
        ┌─────────────────────┴─────────────────────┐
        ▼                                           ▼
  Single-Sheet Excel Dashboard              Optional Gmail SMTP
  (Equity Research Report <Date>.xlsx)      (HTML Table + .xlsx)
```

---

## Repository Structure

```text
MAA_StockAnalysis_V1/
├── README.md
├── requirements.txt
├── .env.example
├── .gitignore
├── config.py                     # Dreman universe & screening thresholds
├── screener_client.py            # Screener.in Basic authenticated client & parser
├── dreman_engine.py              # 5-stage contrarian screening & diversification engine
├── formatter.py                  # Markdown + JSON output formatters
├── run_agent.py                  # Standalone Agent 1 (Contra) CLI runner
├── ohlcv_client.py               # Groww NSE/BSE OHLCV + FRED global macro + Yahoo fallback
├── technical_agent.py            # Agent 2: John J. Murphy 10-module technical engine
├── deep_research_client.py       # 5-year consolidated financials, shareholding & filings parser
├── fundamental_agent.py          # Agent 3: 10-point checklist, DuPont & 2-stage DCF
├── risk_redflag_agent.py         # Agent 4: Governance, forensics, global macro & veto gate
├── excel_exporter.py             # Single-sheet Executive Excel Dashboard (.xlsx) generator
├── email_notifier.py             # Gmail SMTP App-Password HTML + Excel sender
├── run_pipeline.py               # End-to-end 4-agent chained orchestrator
├── docs/
│   ├── ARCHITECTURE.md           # System & component architecture (Mermaid diagrams)
│   ├── DATAFLOW_DIAGRAM.md       # End-to-end Data Flow & Sequence diagrams
│   ├── FUNCTIONAL_SPEC.md        # Business & strategy rules for all 4 agents
│   ├── TECHNICAL_SPEC.md         # Formulas, data schemas, caching & error handling
│   └── TEST_CASES.md             # Test catalog & reproduction guide
├── prompts/
│   ├── README.md                 # Guide to reproducing the system via LLM prompts
│   ├── 00_master_orchestrator_prompt.md
│   ├── 01_contra_screener_agent.md
│   ├── 02_technical_analysis_agent.md
│   ├── 03_fundamental_dcf_agent.md
│   └── 04_risk_global_forensic_agent.md
└── tests/
    ├── test_dreman_engine.py
    ├── test_technical_agent.py
    └── test_fundamental_and_risk.py
```

---

## Quickstart

### 1. Install Dependencies
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Configure Credentials
Copy `.env.example` to `.env` (never commit `.env` to Git):
```bash
cp .env.example .env
```
Populate:
- `SCREENER_EMAIL` / `SCREENER_PASSWORD` — Free/Basic Screener.in account
- `GMAIL_SENDER` / `GMAIL_APP_PASSWORD` — Optional, only if running with `--notify-email`

### 3. Run Offline Unit Tests
```bash
python3 -m unittest discover -s tests -v
```

### 4. Run the Full 4-Agent Pipeline
```bash
# Run Contra Agent + Technical + Fundamental + Chief Risk Officer (local outputs only)
python3 run_pipeline.py --min-mcap 10000 --universe-limit 500 --portfolio-size 25

# Reuse existing 25 Contra picks and email the single-sheet Excel Dashboard
python3 run_pipeline.py --use-existing-contra --notify-email

# Specify custom portfolio capital (e.g. Rs. 10,00,000) for share sizing
python3 run_pipeline.py --account-equity 1000000 --no-cache --notify-email
```

### 5. Generated Outputs (`output/`)
- `Equity Research Report <Date>.xlsx` — Single-sheet `Dashboard` with 6 live-formula KPI cards and a unified 29-column 4-agent table
- `master_report.md` & `master_signals.json` — Combined 4-agent synthesis decisions
- `report.md` & `portfolio.json` — Agent 1 (Contra funnel + 25 picks)
- `technical_report.md` & `technical_signals.json` — Agent 2 (Murphy setups & execution levels)
- `fundamental_report.md` & `fundamental_analysis.json` — Agent 3 (10-pt checklist + DCF bands)
- `risk_redflag_report.md` & `risk_redflag.json` — Agent 4 (Governance, forensics, global risk & veto reasons)

---

## Documentation & Prompts
- [Architecture Diagram & Overview](docs/ARCHITECTURE.md)
- [Data Flow & Sequence Diagrams](docs/DATAFLOW_DIAGRAM.md)
- [Functional Specification](docs/FUNCTIONAL_SPEC.md)
- [Technical Specification](docs/TECHNICAL_SPEC.md)
- [Test Cases & Verification](docs/TEST_CASES.md)
- [Consolidated Agent Prompts](prompts/README.md)

## Disclaimer
This repository is an educational and quantitative research framework. It does not constitute investment advice. Always verify filings directly against official exchange disclosures before deploying capital.
