# Test Cases & Verification Guide — MAA_StockAnalysis_V1

## 1. Automated Offline Unit Test Suite
Run all unit tests offline without network access or credentials:
```bash
python3 -m unittest discover -s tests -v
```

### Test Case Catalog

| Test ID | File | Test Name | Coverage & Assertions |
| :--- | :--- | :--- | :--- |
| `TC-01` | `tests/test_dreman_engine.py` | `test_parse_indian_numbers` | Verifies Indian comma-grouped currency (`₹ 17,38,525 Cr.`), negative percentages, and `--` null handling. |
| `TC-02` | `tests/test_dreman_engine.py` | `test_full_pipeline_diversification_and_filters` | Generates 16 industries (96 valid + 1 `<3Y` IPO + 1 negative OCF). Verifies Stage 1 exclusions, value-trap rejections in Stage 3, 25 equal-weighted picks (`100%` total weight), `>= 15` distinct industries, max 2/industry, 15% EPS haircut P/E, and JSON/Markdown schema. |
| `TC-03` | `tests/test_dreman_engine.py` | `test_stage5_rebalance_sell_and_hold_rules` | Verifies Dreman Rules 10–12: `HOLD` on healthy bottom-40% stock, `HOLD` through minor surprise when Indicator 1 holds, and `SELL` on multiple expansion to expensive quintiles. |
| `TC-04` | `tests/test_technical_agent.py` | `test_yahoo_symbol_resolution_for_indian_tickers` | Verifies NSE/BSE symbol mapping (`INFY` -> `NSE`/`BSE`, numeric `544467` -> `BSE` first, `^NSEI` -> `NIFTY`), `FRED_SYMBOL_MAP`, and Daily-to-Weekly ISO resampling. |
| `TC-05` | `tests/test_technical_agent.py` | `test_round_number_offset` | Verifies limit buys offset above round numbers and long stops/limit sells offset below round numbers. |
| `TC-06` | `tests/test_technical_agent.py` | `test_analyze_ticker_schema_and_risk_gate` | Runs full 6-step Murphy analysis on 260 synthetic daily + weekly bars, validates output JSON keys & `levels.breakout_trigger`, and confirms tight `max_stop_pct`/`min_rrr` triggers `NO_TRADE` (`REJECTED`). |
| `TC-07` | `tests/test_fundamental_and_risk.py` | `test_fundamental_buy_and_governance_reject` | Verifies Stage 1 `PASS` + `>= 8/10` checklist + `BUY` below DCF lower band, and verifies automatic `REJECT_RED_FLAG` when auditor resignation / promoter dump appears. |
| `TC-08` | `tests/test_fundamental_and_risk.py` | `test_risk_redflag_pass_vs_veto_and_synthesis` | Verifies clean stock gets `APPROVE` with `crude_corr` & `approved_shares > 0`, while CFO divergence + DSO spike + promoter dump + SEBI filing triggers `VETO` (`CRITICAL`, `0` shares), and tests `synthesize_decision` (`HIGH_CONVICTION_BUY` vs `VETO_RED_FLAG`). |
| `TC-09` | `tests/test_fundamental_and_risk.py` | `test_email_notifier_builds_html_and_attaches` | Generates single-sheet `Dashboard` `.xlsx` in temp dir, verifies `wb.sheetnames == ["Dashboard"]`, `A1` title, `0` charts, `A9` ticker, verifies `"Hey, Investor"` HTML greeting, and asserts `.xlsx` MIME attachment via mocked SMTP. |

---

## 2. End-to-End Integration Reproduction Steps
1. Configure `.env` from `.env.example` with valid Screener.in Basic credentials (`SCREENER_EMAIL`, `SCREENER_PASSWORD`).
2. Run offline suite: `python3 -m unittest discover -s tests -v` -> expect `Ran 9 tests ... OK`.
3. Run live pipeline (local files only):
   ```bash
   python3 run_pipeline.py --min-mcap 10000 --universe-limit 500 --portfolio-size 25
   ```
4. Verify `output/` contains `portfolio.json`, `technical_signals.json`, `fundamental_analysis.json`, `risk_redflag.json`, `master_signals.json`, and `Equity Research Report <Date>.xlsx` (single sheet `Dashboard`).
5. Optional Gmail delivery check: set `GMAIL_SENDER` & `GMAIL_APP_PASSWORD` in `.env` and run with `--use-existing-contra --notify-email`.
