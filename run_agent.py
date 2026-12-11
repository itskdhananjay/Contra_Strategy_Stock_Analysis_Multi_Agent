"""CLI entrypoint for the Autonomous Quantitative Contrarian Equity Analyst Agent."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from config import DremanConfig
from dreman_engine import run_dreman_pipeline
from formatter import render_json_payload, render_markdown_report
from screener_client import ScreenerBasicClient, load_dotenv


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the David Dreman Indian Contrarian Equity Analyst Agent via Screener.in Basic."
    )
    parser.add_argument("--min-mcap", type=float, default=5000.0, help="Minimum Market Cap in Rs. Cr (default: 5000)")
    parser.add_argument("--universe-limit", type=int, default=500, help="Max top companies to scan (default: 500)")
    parser.add_argument(
        "--selection-mode",
        choices=["INDUSTRY_RELATIVE", "ABSOLUTE_MARKET"],
        default="INDUSTRY_RELATIVE",
        help="Rule 20 industry-relative or Rule 14 market-wide ranking",
    )
    parser.add_argument(
        "--screen-depth",
        choices=["ECLECTIC_40_PCT", "PURE_QUINTILE_20_PCT"],
        default="ECLECTIC_40_PCT",
        help="Bottom 40%% eclectic or Bottom 20%% pure quintile",
    )
    parser.add_argument(
        "--tax-status",
        choices=["TAXABLE", "TAX_EXEMPT"],
        default="TAXABLE",
        help="Tax profile weighting (default: TAXABLE)",
    )
    parser.add_argument("--portfolio-size", type=int, default=25, help="Target number of stocks (default: 25)")
    parser.add_argument("--min-industries", type=int, default=15, help="Minimum distinct industries (default: 15)")
    parser.add_argument("--holdings-file", type=str, default="", help="Optional JSON/TXT file of existing tickers for Stage 5 rebalance")
    parser.add_argument("--no-cache", action="store_true", help="Ignore local cache and fetch fresh data from Screener.in")
    parser.add_argument("--output-dir", type=str, default="output", help="Directory to write report.md and portfolio.json")
    return parser.parse_args()


def _load_holdings(path_str: str) -> list[str]:
    if not path_str:
        return []
    p = Path(path_str)
    if not p.exists():
        raise FileNotFoundError(f"Holdings file not found: {p}")
    raw = p.read_text(encoding="utf-8").strip()
    if p.suffix.lower() == ".json":
        data = json.loads(raw)
        if isinstance(data, list):
            return [str(item["ticker"] if isinstance(item, dict) else item) for item in data]
    return [line.strip() for line in raw.splitlines() if line.strip() and not line.strip().startswith("#")]


def main() -> None:
    root = Path(__file__).resolve().parent
    load_dotenv(root / ".env")
    args = parse_args()

    email = os.environ.get("SCREENER_EMAIL", "").strip()
    password = os.environ.get("SCREENER_PASSWORD", "").strip()
    if not email or not password:
        raise SystemExit(
            "Missing credentials. Set SCREENER_EMAIL and SCREENER_PASSWORD in environment or .env."
        )

    config = DremanConfig(
        min_market_cap_cr=args.min_mcap,
        universe_limit=args.universe_limit,
        selection_mode=args.selection_mode,
        screen_depth=args.screen_depth,
        tax_status=args.tax_status,
        portfolio_size=args.portfolio_size,
        min_industries=min(args.min_industries, args.portfolio_size),
    )

    client = ScreenerBasicClient(
        email=email,
        password=password,
        cache_dir=root / "cache",
        delay_sec=config.request_delay_sec,
        cache_ttl_hours=config.cache_ttl_hours,
    )

    print(f"[1/4] Authenticating & fetching Indian universe (Market Cap > ₹{int(config.min_market_cap_cr):,} Cr)...")
    total_matched, universe_items = client.fetch_universe_candidates(
        min_market_cap_cr=config.min_market_cap_cr,
        universe_limit=config.universe_limit,
        use_cache=not args.no_cache,
    )
    print(f"      Matched {total_matched} companies on Screener.in; scanning top {len(universe_items)}.")

    print("[2/4] Fetching company financial statements from Screener.in Basic...")
    records = client.fetch_many_companies(
        universe_items,
        max_workers=config.max_workers,
        use_cache=not args.no_cache,
        fetch_schedules=False,
    )
    print(f"      Parsed {len(records)} company records.")

    print("[3/4] Running Dreman 5-stage contrarian screening & enriching shortlisted balance-sheet schedules...")
    holdings = _load_holdings(args.holdings_file)
    result = run_dreman_pipeline(
        records=records,
        total_universe_matched=total_matched,
        config=config,
        existing_holdings=holdings,
        schedule_enricher=lambda recs: client.enrich_balance_sheet_schedules(recs, max_workers=config.max_workers),
    )

    out_dir = root / args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    report_md = render_markdown_report(result)
    portfolio_json = render_json_payload(result)

    report_path = out_dir / "report.md"
    json_path = out_dir / "portfolio.json"
    report_path.write_text(report_md, encoding="utf-8")
    json_path.write_text(portfolio_json, encoding="utf-8")

    print(f"[4/4] Done! Wrote {report_path} and {json_path}.")
    print()
    print(report_md)


if __name__ == "__main__":
    main()
