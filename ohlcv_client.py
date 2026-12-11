"""Multi-timeframe OHLCV data client for Indian NSE/BSE equities and global benchmarks."""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

GROWW_CHART_URL = "https://groww.in/v1/api/charting_service/v2/chart/exchange/{exchange}/segment/CASH/{symbol}"
YAHOO_CHART_URL = "https://query2.finance.yahoo.com/v8/finance/chart/{symbol}"
FRED_CSV_URL = "https://fred.stlouisfed.org/graph/fredgraph.csv"
FRED_SYMBOL_MAP = {
    "INR=X": "DEXINUS",
    "BZ=F": "DCOILBRENTEU",
    "^TNX": "DGS10",
}
USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
IST = timezone(timedelta(hours=5, minutes=30))


@dataclass(frozen=True)
class OHLCVBar:
    """Single OHLCV bar for Weekly or Daily technical analysis."""

    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


def resolve_yahoo_candidates(ticker: str) -> list[str]:
    """Map an Indian Screener ticker or global macro ticker to Yahoo Finance symbols."""
    clean = ticker.strip().upper()
    if clean.startswith("^") or "=" in clean or clean.endswith(".NS") or clean.endswith(".BO"):
        return [clean]
    if clean.isdigit():
        return [f"{clean}.BO", f"{clean}.NS"]
    return [f"{clean}.NS", f"{clean}.BO"]


def resolve_groww_candidates(ticker: str) -> list[tuple[str, str]]:
    """Map Screener.in ticker (NSE symbol, BSE numeric code, or ^NSEI) to Groww (exchange, symbol)."""
    clean = ticker.strip().upper()
    if clean in {"^NSEI", "NIFTY", "NIFTY50"}:
        return [("NSE", "NIFTY")]
    if clean.endswith(".NS"):
        return [("NSE", clean[:-3])]
    if clean.endswith(".BO"):
        return [("BSE", clean[:-3])]
    if clean.isdigit():
        return [("BSE", clean), ("NSE", clean)]
    return [("NSE", clean), ("BSE", clean)]


def resample_daily_to_weekly(daily_bars: list[OHLCVBar]) -> list[OHLCVBar]:
    """Aggregate Daily OHLCV bars into ISO Weekly (Mon-Fri) OHLCV bars."""
    buckets: dict[tuple[int, int], list[OHLCVBar]] = {}
    order: list[tuple[int, int]] = []
    for bar in daily_bars:
        dt = datetime.strptime(bar.date, "%Y-%m-%d")
        iso = dt.isocalendar()
        key = (iso[0], iso[1])
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(bar)

    weekly: list[OHLCVBar] = []
    for key in order:
        grp = buckets[key]
        weekly.append(
            OHLCVBar(
                date=grp[-1].date,
                open=grp[0].open,
                high=max(b.high for b in grp),
                low=min(b.low for b in grp),
                close=grp[-1].close,
                volume=sum(b.volume for b in grp),
            )
        )
    return weekly


class OHLCVClient:
    """Fetches and caches Daily & Weekly OHLCV series using Groww (NSE/BSE) + Yahoo fallback."""

    def __init__(self, cache_dir: Path, cache_ttl_hours: float = 12.0, delay_sec: float = 0.15) -> None:
        self.cache_dir = cache_dir / "ohlcv"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.cache_ttl_sec = cache_ttl_hours * 3600.0
        self.delay_sec = delay_sec
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT})

    def _fetch_groww_daily(self, ticker: str, days: int = 730) -> tuple[str, list[OHLCVBar]] | None:
        end_ms = int(time.time() * 1000)
        start_ms = end_ms - days * 86400 * 1000
        for exchange, sym in resolve_groww_candidates(ticker):
            try:
                if self.delay_sec > 0:
                    time.sleep(self.delay_sec)
                resp = self.session.get(
                    GROWW_CHART_URL.format(exchange=exchange, symbol=sym),
                    params={"endTimeInMillis": end_ms, "intervalInMinutes": 1440, "startTimeInMillis": start_ms},
                    timeout=15,
                )
                if resp.status_code != 200:
                    continue
                candles = (resp.json() or {}).get("candles") or []
                bars: list[OHLCVBar] = []
                for row in candles:
                    if len(row) < 5 or None in row[:5]:
                        continue
                    ts, o, h, l, c = row[0], float(row[1]), float(row[2]), float(row[3]), float(row[4])
                    v = float(row[5]) if len(row) > 5 and row[5] is not None else 0.0
                    if o <= 0 or h <= 0 or l <= 0 or c <= 0:
                        continue
                    dt_str = datetime.fromtimestamp(ts, tz=IST).strftime("%Y-%m-%d")
                    bars.append(
                        OHLCVBar(date=dt_str, open=round(o, 2), high=round(h, 2), low=round(l, 2), close=round(c, 2), volume=v)
                    )
                if len(bars) >= 30:
                    return f"{exchange}:{sym}", bars
            except Exception:
                continue
        return None

    def _fetch_yahoo_daily(self, ticker: str, range_str: str = "2y") -> tuple[str, list[OHLCVBar]] | None:
        for y_sym in resolve_yahoo_candidates(ticker):
            try:
                if self.delay_sec > 0:
                    time.sleep(self.delay_sec)
                resp = self.session.get(
                    YAHOO_CHART_URL.format(symbol=y_sym),
                    params={"range": range_str, "interval": "1d", "includeAdjustedClose": "true"},
                    timeout=15,
                )
                if resp.status_code != 200:
                    continue
                res_list = ((resp.json() or {}).get("chart") or {}).get("result") or []
                if not res_list:
                    continue
                res = res_list[0]
                timestamps = res.get("timestamp") or []
                quote = ((res.get("indicators") or {}).get("quote") or [{}])[0]
                bars: list[OHLCVBar] = []
                for ts, o, h, l, c, v in zip(
                    timestamps,
                    quote.get("open") or [],
                    quote.get("high") or [],
                    quote.get("low") or [],
                    quote.get("close") or [],
                    quote.get("volume") or [],
                ):
                    if None in (o, h, l, c) or o <= 0 or h <= 0 or l <= 0 or c <= 0:
                        continue
                    dt_str = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
                    bars.append(
                        OHLCVBar(
                            date=dt_str,
                            open=round(float(o), 2),
                            high=round(float(h), 2),
                            low=round(float(l), 2),
                            close=round(float(c), 2),
                            volume=float(v or 0.0),
                        )
                    )
                if len(bars) >= 30:
                    return y_sym, bars
            except Exception:
                continue
        return None

    def _fetch_fred_daily(self, ticker: str, days: int = 730) -> tuple[str, list[OHLCVBar]] | None:
        fred_id = FRED_SYMBOL_MAP.get(ticker.upper(), ticker.upper())
        cutoff_dt = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%d")
        try:
            if self.delay_sec > 0:
                time.sleep(self.delay_sec)
            resp = requests.get(
                FRED_CSV_URL,
                params={"id": fred_id},
                timeout=30,
            )
            if resp.status_code != 200:
                return None
            bars: list[OHLCVBar] = []
            for raw_line in resp.text.splitlines()[1:]:
                parts = raw_line.strip().split(",")
                if len(parts) != 2 or not parts[1] or parts[1] == ".":
                    continue
                if parts[0] < cutoff_dt:
                    continue
                try:
                    val = round(float(parts[1]), 4)
                except ValueError:
                    continue
                if val <= 0:
                    continue
                bars.append(OHLCVBar(date=parts[0], open=val, high=val, low=val, close=val, volume=0.0))
            if len(bars) >= 30:
                return f"FRED:{fred_id}", bars
        except Exception:
            return None
        return None

    def fetch_series(
        self, ticker: str, interval: str = "1d", range_str: str = "2y", use_cache: bool = True
    ) -> tuple[str, list[OHLCVBar]]:
        """Return (resolved_symbol, list[OHLCVBar]) for `interval` ('1d' or '1wk')."""
        safe_tk = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in ticker.upper())
        cache_file = self.cache_dir / f"{safe_tk}_1d_{range_str}.json"
        daily_bars: list[OHLCVBar] | None = None
        sym_name = ticker

        if use_cache and cache_file.exists():
            if (time.time() - cache_file.stat().st_mtime) <= self.cache_ttl_sec:
                payload = json.loads(cache_file.read_text(encoding="utf-8"))
                sym_name = payload["symbol"]
                daily_bars = [OHLCVBar(**b) for b in payload["bars"]]

        if daily_bars is None:
            is_fred_macro = ticker.upper() in FRED_SYMBOL_MAP
            is_global_only = "=" in ticker or (ticker.startswith("^") and ticker.upper() != "^NSEI")
            fetched = self._fetch_fred_daily(ticker, days=730) if is_fred_macro else None
            if fetched is None and not is_global_only:
                fetched = self._fetch_groww_daily(ticker, days=730)
            if fetched is None:
                fetched = self._fetch_yahoo_daily(ticker, range_str=range_str)
            if fetched is None:
                raise RuntimeError(f"Could not fetch {interval} OHLCV for {ticker}")
            sym_name, daily_bars = fetched
            cache_file.write_text(
                json.dumps({"symbol": sym_name, "bars": [asdict(b) for b in daily_bars]}),
                encoding="utf-8",
            )

        if interval == "1wk":
            return sym_name, resample_daily_to_weekly(daily_bars)
        return sym_name, daily_bars
