# Technical Specification — MAA_StockAnalysis_V1

## 1. Runtime Environment & Dependencies
- **Language:** Python 3.11+ (tested on Python 3.13.5)
- **Libraries:** `numpy`, `requests`, `beautifulsoup4`, `openpyxl` (standard library `smtplib`, `ssl`, `email.message`, `concurrent.futures`, `statistics`, `json`, `unittest`)

---

## 2. Core Quantitative Formulas

### 2.1 Dreman Contrarian Valuation (Agent 1)
- **P/E:** $\text{Stock P/E}$ (or $\text{Market Cap} / \text{TTM Net Profit}$)
- **P/CF:** $\frac{\text{Market Cap}}{\text{TTM Net Profit} + \max(0, \text{TTM Depreciation})}$ (fallback: $\text{Market Cap} / \text{Latest CFO}$)
- **P/BV:** $\frac{\text{Current Price}}{\text{Book Value Per Share}}$
- **Composite Score (Taxable):** $0.32 \cdot r_{PE} + 0.32 \cdot r_{PCF} + 0.28 \cdot r_{PBV} + 0.08 \cdot r_{DY}$
- **Conservative Forward P/E (Rule 6):** $\frac{\text{P/E}}{1 - 0.15}$

### 2.2 Murphy Technical Indicators (Agent 2)
- **Wilder ADX(14):** Smoothed True Range (`TR`), `+DM`, `-DM`, `+DI`, `-DI`, `DX`, and 14-period Wilder `ADX` (`adx_rising = adx[-1] > adx[-5]`).
- **EMA / MACD:** Standard $\alpha = \frac{2}{N + 1}$ EMAs (`9`, `21`, `50`, `200`), `MACD = EMA(12) - EMA(26)`, `Signal = EMA(9, MACD)`.
- **Bollinger Bands(20, 2):** $\text{SMA}_{20} \pm 2 \sigma_{20}$.
- **On-Balance Volume (OBV):** Cumulative signed volume vs `EMA(20, OBV)`.
- **Round-Number Order Offset:** Steps (`₹10` for `<100`, `₹25` for `<500`, `₹50` for `<2000`, `₹100` for `>=2000`); offsets limit buys above and long stops below cluster levels.

### 2.3 Fundamental & 2-Stage DCF (Agent 3)
- **3-Factor DuPont ROE:** $\frac{\text{PAT}}{\text{Sales}} \times \frac{\text{Sales}}{\text{Avg Assets}} \times \frac{\text{Avg Assets}}{\text{Equity}}$
- **Maintenance CapEx:** $\min(\text{CapEx}, \max(1.15 \cdot \text{Dep}, 0.60 \cdot \text{CapEx}))$ when $\text{CapEx} > 1.5 \cdot \text{Dep}$
- **CAPM & WACC:** $R_e = R_f + \beta \cdot \text{ERP}$ ($R_f = 6.8\%$, $\text{ERP} = 5.0\%$, $\beta \in [0.6, 1.8]$); $\text{WACC} = W_e R_e + W_d R_d (1 - T)$
- **Terminal Value (Year 10):** $\frac{\text{FCF}_{10} \cdot (1 + g)}{\text{WACC} - g}$ with $g = 4.8\%$ (capped $\le 5.0\%$)
- **Intrinsic Fair Value:** $\frac{\text{PV}(\text{FCFF}_{1..10}) + \text{PV}(\text{TV}) - (\text{Debt} - \text{Cash})}{\text{Diluted Shares}}$

### 2.4 Risk & Global Macro Correlations (Agent 4)
- **Pearson Return Correlation:** Computed on overlapping log-returns ($\ge 40$ dates) against FRED `DCOILBRENTEU` (`crude_corr`) and `DEXINUS` (`usdinr_corr`).
- **Position Sizing:** $\text{Approved Shares} = \min\left(\left\lfloor\frac{\text{Equity} \cdot 0.02}{|\text{Entry} - \text{Stop}|}\right\rfloor, \left\lfloor\frac{\text{Equity} \cdot 0.05}{\text{Entry}}\right\rfloor\right)$ (halved on `REDUCE_SIZE`, `0` on `VETO`).

---

## 3. Data Ingestion, Caching & Rate-Limit Resilience

| Source | Endpoint / Method | Cache Folder | TTL | Politeness / Fallback |
| :--- | :--- | :--- | :---: | :--- |
| Screener.in Universe | `/screen/raw/?limit=50&page=N` | `cache/universe_*.json` | 24h | CSRF session login + exponential backoff |
| Screener.in Company | `/company/{TICKER}/consolidated/` | `cache/companies/*.json` | 24h | Standalone fallback; `max_workers=3` |
| Screener.in Deep 5Y | Company HTML + `/api/company/{id}/schedules/` | `cache/deep/*.json` | 24h | `max_workers=2` to prevent HTTP 429 bursts |
| Groww Chart API | `/v1/api/charting_service/v2/chart/exchange/{EXCH}/segment/CASH/{SYM}` | `cache/ohlcv/*.json` | 12h | Tries `NSE` then `BSE` (or `BSE` first for numeric codes); Yahoo fallback |
| FRED CSV | `https://fred.stlouisfed.org/graph/fredgraph.csv?id={ID}` | `cache/ohlcv/*.json` | 12h | Fetches `DGS10`, `DEXINUS`, `DCOILBRENTEU` (`timeout=30s`) |

---

## 4. Excel Dashboard & Email Delivery
- **Single-Sheet `Dashboard` (`excel_exporter.py`):** Renders `Equity Research Report <Date>.xlsx` with Row 1 title (`Equity Research Report <Date> - Investment Dashboard`), Rows 3–5 live-formula KPI cards (`=COUNTA`, `=COUNTIF`), Row 7 color-coded agent banners, Row 8 frozen auto-filtered headers (`A8:AC8`), and Rows 9+ priority-sorted stock rows.
- **SMTP Delivery (`email_notifier.py`):** Uses `smtplib.SMTP_SSL("smtp.gmail.com", 465)` with MIME `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet` attachment and inline-CSS HTML summary.
