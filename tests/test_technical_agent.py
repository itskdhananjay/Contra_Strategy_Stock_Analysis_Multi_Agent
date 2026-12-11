"""Offline unit tests for the Murphy Quantitative Technical Analysis Agent."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ohlcv_client import FRED_SYMBOL_MAP, OHLCVBar, resample_daily_to_weekly, resolve_groww_candidates, resolve_yahoo_candidates
from technical_agent import TechnicalConfig, analyze_ticker, offset_from_round_number, render_technical_markdown


def _gen_daily_bars(n: int = 260, start_price: float = 100.0, slope: float = 0.25) -> list[OHLCVBar]:
    """Generate synthetic trending OHLCV bars with periodic pullbacks and rising volume."""
    bars: list[OHLCVBar] = []
    price = start_price
    for i in range(n):
        wave = 2.5 * ((i % 20) - 10) / 10.0 if (i % 20) < 10 else -1.5 * ((i % 20) - 10) / 10.0
        o = price + wave * 0.4
        c = o + slope + (1.2 if i >= n - 3 else 0.0)
        h = max(o, c) + 0.8
        l = min(o, c) - 0.7
        v = 100000.0 * (2.2 if i >= n - 2 else 1.0)
        bars.append(
            OHLCVBar(
                date=f"2026-01-{(i % 28) + 1:02d}",
                open=round(o, 2),
                high=round(h, 2),
                low=round(l, 2),
                close=round(c, 2),
                volume=v,
            )
        )
        price += slope
    return bars


def _gen_weekly_bars(daily_bars: list[OHLCVBar]) -> list[OHLCVBar]:
    weekly: list[OHLCVBar] = []
    for idx in range(0, len(daily_bars), 5):
        chunk = daily_bars[idx : idx + 5]
        if not chunk:
            continue
        weekly.append(
            OHLCVBar(
                date=chunk[-1].date,
                open=chunk[0].open,
                high=max(b.high for b in chunk),
                low=min(b.low for b in chunk),
                close=chunk[-1].close,
                volume=sum(b.volume for b in chunk),
            )
        )
    return weekly


class TestTechnicalAgent(unittest.TestCase):
    def test_yahoo_symbol_resolution_for_indian_tickers(self) -> None:
        self.assertEqual(resolve_yahoo_candidates("INFY"), ["INFY.NS", "INFY.BO"])
        self.assertEqual(resolve_yahoo_candidates("544467"), ["544467.BO", "544467.NS"])
        self.assertEqual(resolve_yahoo_candidates("^NSEI"), ["^NSEI"])
        self.assertEqual(resolve_groww_candidates("INFY"), [("NSE", "INFY"), ("BSE", "INFY")])
        self.assertEqual(resolve_groww_candidates("544467"), [("BSE", "544467"), ("NSE", "544467")])
        self.assertEqual(resolve_groww_candidates("^NSEI"), [("NSE", "NIFTY")])
        self.assertEqual(FRED_SYMBOL_MAP["BZ=F"], "DCOILBRENTEU")
        weekly = resample_daily_to_weekly(_gen_daily_bars(20))
        self.assertGreaterEqual(len(weekly), 3)

    def test_round_number_offset(self) -> None:
        self.assertGreater(offset_from_round_number(100.0, "BUY_LIMIT"), 100.0)
        self.assertLess(offset_from_round_number(100.0, "LONG_STOP"), 100.0)
        self.assertLess(offset_from_round_number(100.0, "SELL_LIMIT"), 100.0)

    def test_analyze_ticker_schema_and_risk_gate(self) -> None:
        daily = _gen_daily_bars(260, start_price=120.0, slope=0.35)
        weekly = _gen_weekly_bars(daily)
        res = analyze_ticker("TESTCO", daily, weekly, TechnicalConfig())

        for key in (
            "ticker",
            "timestamp_utc",
            "market_regime",
            "primary_trend_weekly",
            "intermediate_trend_daily",
            "adx_14",
            "signal",
            "setup_grade",
            "pattern_detected",
            "breakout_validation",
            "levels",
            "execution_plan",
            "rejection_reasons",
        ):
            self.assertIn(key, res)
        self.assertIn(res["signal"], {"BUY", "SHORT", "WAIT_TRIGGER", "NO_TRADE"})
        self.assertIn(res["market_regime"], {"TRENDING", "RANGE_BOUND", "TRANSITIONAL"})
        self.assertIn("breakout_trigger", res["levels"])

        # Strict 1% stop gate should force NO_TRADE when stop distance > 1.0%
        tight_cfg = TechnicalConfig(max_stop_pct=0.2, min_rrr=5.0)
        rejected = analyze_ticker("TESTCO", daily, weekly, tight_cfg)
        self.assertEqual(rejected["signal"], "NO_TRADE")
        self.assertEqual(rejected["setup_grade"], "REJECTED")
        self.assertTrue(len(rejected["rejection_reasons"]) >= 1)

        md = render_technical_markdown([res, rejected])
        self.assertIn("Murphy Quantitative Technical Analysis Report", md)


if __name__ == "__main__":
    unittest.main()
