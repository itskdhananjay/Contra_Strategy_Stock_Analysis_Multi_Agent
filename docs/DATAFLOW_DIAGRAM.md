# Data Flow & Execution Sequence Diagrams

## 1. End-to-End Data Flow Diagram (DFD)

```mermaid
flowchart LR
    U[("Screener.in Universe\n(Market Cap > 10,000 Cr\n~596 Matched / Top 500)")] -->|"Stage 1 Filter\n(>=3Y History, +PAT, +OCF)"| S1["390-405 Survivors"]
    S1 -->|"Stage 2 Valuation\n(Industry-Relative Bottom 40%\nTax-Weighted P/E, P/CF, P/BV, DY)"| S2["~170 Shortlisted"]
    S2 -->|"Stage 3 Audit\n(Ind 1-4 + 15% Haircut\n+ BS Schedule Enrichment)"| S3["~65 Audited"]
    S3 -->|"Stage 4 Diversification\n(Top 25, >=15 Industries\nMax 2/Industry, 4% Equal Wt)"| P25[("output/portfolio.json\n25 Contra Stocks")]

    P25 -->|"25 Tickers"| OHLCV["Groww NSE/BSE + FRED CSV\n(2Y Daily & Weekly Bars +\nNIFTY, DGS10, DEXINUS, BRENT)"]
    P25 -->|"25 Tickers"| DEEP["Screener.in Deep Extractor\n(5Y P&L, BS, CF, Ratios,\nShareholding, Pros/Cons, Filings)"]

    OHLCV --> AG2["Agent 2: Murphy Technical\n(Trend, ADX, S&R, Patterns,\n3-Layer Filter, Pullback, 2:1 RRR)"]
    DEEP --> AG3["Agent 3: Fundamental & DCF\n(Gov Gate, 10-Pt Checklist,\nDuPont ROE, 10Y DCF Band)"]
    OHLCV --> AG3
    DEEP --> AG4["Agent 4: Chief Risk Officer\n(T1 Gov, T2 Forensics,\nT3 Global Corr, T4 Sizing/Veto)"]
    OHLCV --> AG4
    AG2 --> AG4
    AG3 --> AG4

    AG2 --> MERGE["Master Decision Synthesis"]
    AG3 --> MERGE
    AG4 --> MERGE

    MERGE --> XLSX["Equity Research Report <Date>.xlsx\n(Single-Sheet Dashboard)"]
    MERGE --> JSON["output/master_signals.json\n& master_report.md"]
    XLSX -->|"--notify-email"| SMTP["Gmail SMTP (Port 465)"]
```

---

## 2. Runtime Sequence Diagram

```mermaid
sequenceDiagram
    autonumber
    participant CLI as run_pipeline.py
    participant A1 as Contra Agent (Dreman)
    participant SCR as Screener.in Basic
    participant EXT as Groww & FRED APIs
    participant A2 as Murphy Technical Agent
    participant A3 as Fundamental & DCF Agent
    participant A4 as Chief Risk & Global Agent
    participant OUT as Excel & Gmail SMTP

    CLI->>A1: Run 5-stage screen (Top 500)
    A1->>SCR: Login + Paginated /screen/raw/ + Company HTML
    SCR-->>A1: 500 CompanyRecords
    A1->>SCR: Expand BS Schedules for Stage 2 Non-Financials
    A1-->>CLI: 25 Equal-Weighted Picks (portfolio.json)

    par Deep & Market Data Ingestion
        CLI->>SCR: Fetch 5Y P&L, BS, CF, Shareholding, Filings (25 tickers)
        CLI->>EXT: Fetch 2Y Daily OHLCV (25 tickers + NIFTY) & FRED Macro
    end

    loop For each of 25 Stocks
        CLI->>A2: Analyze Weekly + Daily OHLCV
        A2-->>CLI: Signal (BUY / WAIT_TRIGGER / NO_TRADE), Entry/Stop/T2/RRR
        CLI->>A3: Analyze 5Y Deep Data + Beta
        A3-->>CLI: Checklist (/10), DCF Fair Value, MoS%, Verdict
        CLI->>A4: Audit Deep + OHLCV + Macro + Tech + Fund + Exposure Caps
        A4-->>CLI: Decision (APPROVE / REDUCE_SIZE / VETO), Approved Shares
    end

    CLI->>OUT: Export Single-Sheet Excel Dashboard (.xlsx)
    opt --notify-email enabled
        CLI->>OUT: Send "Hey, Investor" HTML Email + .xlsx Attachment
    end
```
