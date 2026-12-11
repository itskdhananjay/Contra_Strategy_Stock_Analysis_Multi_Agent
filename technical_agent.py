"""John J. Murphy Quantitative Technical Analysis Agent (Modules 1-10)."""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np

from ohlcv_client import OHLCVBar


@dataclass(frozen=True)
class TechnicalConfig:
    """Runtime configuration parameters for the Murphy Technical Analysis Agent."""

    account_equity: float = 100000.0
    max_risk_pct: float = 2.0
    max_stop_pct: float = 4.0
    min_rrr: float = 2.0
    breakout_price_major_pct: float = 3.0
    breakout_price_short_pct: float = 1.0
    breakout_time_closes: int = 2


# ---------------------------------------------------------------------------
# Indicator Math Helpers
# ---------------------------------------------------------------------------


def ema(values: np.ndarray, period: int) -> np.ndarray:
    """Compute standard Exponential Moving Average."""
    out = np.full(len(values), np.nan, dtype=float)
    if len(values) < period:
        return out
    alpha = 2.0 / (period + 1.0)
    out[period - 1] = float(np.mean(values[:period]))
    for i in range(period, len(values)):
        out[i] = alpha * float(values[i]) + (1.0 - alpha) * out[i - 1]
    return out


def sma(values: np.ndarray, period: int) -> np.ndarray:
    """Compute Simple Moving Average."""
    out = np.full(len(values), np.nan, dtype=float)
    if len(values) < period:
        return out
    csum = np.cumsum(values, dtype=float)
    out[period - 1 :] = (csum[period - 1 :] - np.concatenate(([0.0], csum[: -period]))) / period
    return out


def compute_adx(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Wilder's +DI, -DI, and ADX."""
    n = len(close)
    adx = np.full(n, np.nan, dtype=float)
    pdi = np.full(n, np.nan, dtype=float)
    mdi = np.full(n, np.nan, dtype=float)
    if n < period * 2 + 1:
        return pdi, mdi, adx

    tr = np.zeros(n, dtype=float)
    plus_dm = np.zeros(n, dtype=float)
    minus_dm = np.zeros(n, dtype=float)
    for i in range(1, n):
        hl = high[i] - low[i]
        hc = abs(high[i] - close[i - 1])
        lc = abs(low[i] - close[i - 1])
        tr[i] = max(hl, hc, lc)
        up = high[i] - high[i - 1]
        down = low[i - 1] - low[i]
        plus_dm[i] = up if (up > down and up > 0) else 0.0
        minus_dm[i] = down if (down > up and down > 0) else 0.0

    tr_s = float(np.sum(tr[1 : period + 1]))
    pdm_s = float(np.sum(plus_dm[1 : period + 1]))
    mdm_s = float(np.sum(minus_dm[1 : period + 1]))
    dx = np.full(n, np.nan, dtype=float)

    for i in range(period, n):
        if i > period:
            tr_s = tr_s - (tr_s / period) + tr[i]
            pdm_s = pdm_s - (pdm_s / period) + plus_dm[i]
            mdm_s = mdm_s - (mdm_s / period) + minus_dm[i]
        if tr_s > 0:
            pdi[i] = 100.0 * (pdm_s / tr_s)
            mdi[i] = 100.0 * (mdm_s / tr_s)
            denom = pdi[i] + mdi[i]
            dx[i] = 100.0 * abs(pdi[i] - mdi[i]) / denom if denom > 0 else 0.0

    first_adx_idx = period * 2 - 1
    if first_adx_idx < n:
        adx[first_adx_idx] = float(np.nanmean(dx[period : first_adx_idx + 1]))
        for i in range(first_adx_idx + 1, n):
            adx[i] = ((adx[i - 1] * (period - 1)) + dx[i]) / period
    return pdi, mdi, adx


def compute_rsi(close: np.ndarray, period: int = 14) -> np.ndarray:
    """Compute Wilder's 14-period RSI."""
    n = len(close)
    out = np.full(n, np.nan, dtype=float)
    if n <= period:
        return out
    deltas = np.diff(close)
    gains = np.where(deltas > 0, deltas, 0.0)
    losses = np.where(deltas < 0, -deltas, 0.0)
    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    out[period] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    for i in range(period + 1, n):
        avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        out[i] = 100.0 if avg_loss == 0 else 100.0 - (100.0 / (1.0 + avg_gain / avg_loss))
    return out


def compute_macd(close: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute MACD (12, 26, 9): (macd_line, signal_line, histogram)."""
    ema12 = ema(close, 12)
    ema26 = ema(close, 26)
    macd_line = ema12 - ema26
    valid_mask = ~np.isnan(macd_line)
    signal_line = np.full(len(close), np.nan, dtype=float)
    if np.sum(valid_mask) >= 9:
        first_valid = int(np.argmax(valid_mask))
        sig_sub = ema(macd_line[first_valid:], 9)
        signal_line[first_valid:] = sig_sub
    hist = macd_line - signal_line
    return macd_line, signal_line, hist


def compute_bollinger(close: np.ndarray, period: int = 20, num_sd: float = 2.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute Bollinger Bands (upper, mid_sma, lower)."""
    mid = sma(close, period)
    upper = np.full(len(close), np.nan, dtype=float)
    lower = np.full(len(close), np.nan, dtype=float)
    for i in range(period - 1, len(close)):
        sd = float(np.std(close[i - period + 1 : i + 1], ddof=0))
        upper[i] = mid[i] + num_sd * sd
        lower[i] = mid[i] - num_sd * sd
    return upper, mid, lower


def compute_obv(close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    """Compute cumulative On-Balance Volume."""
    obv = np.zeros(len(close), dtype=float)
    for i in range(1, len(close)):
        if close[i] > close[i - 1]:
            obv[i] = obv[i - 1] + volume[i]
        elif close[i] < close[i - 1]:
            obv[i] = obv[i - 1] - volume[i]
        else:
            obv[i] = obv[i - 1]
    return obv


# ---------------------------------------------------------------------------
# Structure, S&R, Patterns, Candlestick & Risk Logic
# ---------------------------------------------------------------------------


def find_swing_pivots(high: np.ndarray, low: np.ndarray, order: int = 4) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Return (swing_highs, swing_lows) as lists of (bar_index, price)."""
    sh: list[tuple[int, float]] = []
    sl: list[tuple[int, float]] = []
    n = len(high)
    for i in range(order, n - order):
        if high[i] == np.max(high[i - order : i + order + 1]):
            sh.append((i, float(high[i])))
        if low[i] == np.min(low[i - order : i + order + 1]):
            sl.append((i, float(low[i])))
    return sh, sl


def classify_trend(swing_highs: list[tuple[int, float]], swing_lows: list[tuple[int, float]]) -> str:
    """Classify Dow zigzag trend structure from recent swing highs and lows."""
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return "SIDEWAYS"
    h1, h2 = swing_highs[-2][1], swing_highs[-1][1]
    l1, l2 = swing_lows[-2][1], swing_lows[-1][1]
    if h2 > h1 * 1.005 and l2 > l1 * 1.005:
        return "UPTREND"
    if h2 < h1 * 0.995 and l2 < l1 * 0.995:
        return "DOWNTREND"
    return "SIDEWAYS"


def _round_number_step(price: float) -> float:
    if price < 100:
        return 10.0
    if price < 500:
        return 25.0
    if price < 2000:
        return 50.0
    return 100.0


def nearest_round_levels(price: float) -> tuple[float, float]:
    """Return (round_below, round_above) psychological round-number benchmarks."""
    step = _round_number_step(price)
    below = math.floor(price / step) * step
    above = math.ceil(price / step) * step
    if above == below:
        above += step
    return round(below, 2), round(above, 2)


def offset_from_round_number(price: float, side: str) -> float:
    """Apply Module 3 round-number offset so orders do not sit exactly on crowd clusters."""
    step = _round_number_step(price)
    offset = max(0.25, round(step * 0.012, 2))
    nearest = round(price / step) * step
    if abs(price - nearest) <= offset * 1.5:
        if side in {"BUY_LIMIT", "SHORT_STOP"}:
            return round(nearest + offset, 2)
        return round(max(0.05, nearest - offset), 2)
    return round(price, 2)


def detect_sr_zones(
    bars: list[OHLCVBar], min_touches: int = 3, min_spacing_bars: int = 10
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Identify >=3-touch well-spaced horizontal Support & Resistance zones graded by duration/volume/recency."""
    window = bars[-260:] if len(bars) > 260 else bars
    n = len(window)
    high = np.array([b.high for b in window], dtype=float)
    low = np.array([b.low for b in window], dtype=float)
    close = np.array([b.close for b in window], dtype=float)
    vol = np.array([b.volume for b in window], dtype=float)
    avg_vol = float(np.mean(vol)) if len(vol) else 1.0
    last_close = float(close[-1])

    sh, sl = find_swing_pivots(high, low, order=4)
    all_pivots = [(idx, p, "R") for idx, p in sh] + [(idx, p, "S") for idx, p in sl]
    all_pivots.sort(key=lambda x: x[1])

    # Cluster pivot prices within 1.8% tolerance
    clusters: list[list[tuple[int, float, str]]] = []
    for piv in all_pivots:
        placed = False
        for cl in clusters:
            mean_p = sum(x[1] for x in cl) / len(cl)
            if abs(piv[1] - mean_p) / mean_p <= 0.018:
                cl.append(piv)
                placed = True
                break
        if not placed:
            clusters.append([piv])

    supports: list[dict[str, Any]] = []
    resistances: list[dict[str, Any]] = []
    for cl in clusters:
        cl_sorted = sorted(cl, key=lambda x: x[0])
        spaced: list[tuple[int, float, str]] = []
        for item in cl_sorted:
            if not spaced or (item[0] - spaced[-1][0]) >= min_spacing_bars:
                spaced.append(item)
        if len(spaced) < min_touches:
            continue

        level = round(float(np.mean([x[1] for x in spaced])), 2)
        near_mask = np.abs(close - level) / level <= 0.02
        time_spent = int(np.sum(near_mask))
        zone_vol_ratio = float(np.mean(vol[near_mask]) / avg_vol) if np.any(near_mask) and avg_vol > 0 else 1.0
        recency_bars = (n - 1) - spaced[-1][0]

        score = 0
        if time_spent >= 15:
            score += 2
        elif time_spent >= 7:
            score += 1
        if zone_vol_ratio >= 1.15:
            score += 1
        if recency_bars <= 60:
            score += 1
        grade = "STRONG" if score >= 3 else ("MODERATE" if score >= 2 else "WEAK")

        entry = {
            "level": level,
            "touches": len(spaced),
            "grade": grade,
            "time_spent_bars": time_spent,
            "zone_vol_ratio": round(zone_vol_ratio, 2),
            "recency_bars": recency_bars,
            "role_reversal": (
                any(x[2] == "R" for x in spaced[:-1]) and last_close >= level * 1.03
            )
            or (any(x[2] == "S" for x in spaced[:-1]) and last_close <= level * 0.97),
        }
        if level <= last_close:
            supports.append(entry)
        else:
            resistances.append(entry)

    supports.sort(key=lambda z: abs(last_close - z["level"]))
    resistances.sort(key=lambda z: abs(z["level"] - last_close))
    return supports, resistances


def compute_fibonacci_and_speedlines(bars: list[OHLCVBar], primary_trend: str) -> dict[str, float]:
    """Compute Fibonacci retracements and 1/3 & 2/3 Speedline values on the active 1-year swing."""
    window = bars[-252:] if len(bars) > 252 else bars
    highs = [b.high for b in window]
    lows = [b.low for b in window]
    max_idx = int(np.argmax(highs))
    min_idx = int(np.argmin(lows))
    hi = highs[max_idx]
    lo = lows[min_idx]
    span = max(0.01, hi - lo)

    if primary_trend == "DOWNTREND" or max_idx < min_idx:
        # Downswing high -> low retracements upward
        fib_236 = round(lo + 0.236 * span, 2)
        fib_382 = round(lo + 0.382 * span, 2)
        fib_500 = round(lo + 0.500 * span, 2)
        fib_618 = round(lo + 0.618 * span, 2)
    else:
        # Upswing low -> high retracements downward
        fib_236 = round(hi - 0.236 * span, 2)
        fib_382 = round(hi - 0.382 * span, 2)
        fib_500 = round(hi - 0.500 * span, 2)
        fib_618 = round(hi - 0.618 * span, 2)

    # Speedlines from origin to current extreme projected to latest bar
    n = len(window) - 1
    if min_idx <= max_idx and max_idx > min_idx:
        dt = max(1, max_idx - min_idx)
        slope_two_thirds = ((2.0 / 3.0) * span) / dt
        slope_one_third = ((1.0 / 3.0) * span) / dt
        speed_23 = round(lo + slope_two_thirds * (n - min_idx), 2)
        speed_13 = round(lo + slope_one_third * (n - min_idx), 2)
    else:
        dt = max(1, min_idx - max_idx)
        speed_23 = round(hi - (((2.0 / 3.0) * span) / dt) * (n - max_idx), 2)
        speed_13 = round(hi - (((1.0 / 3.0) * span) / dt) * (n - max_idx), 2)

    return {
        "swing_high": round(hi, 2),
        "swing_low": round(lo, 2),
        "fib_236": fib_236,
        "fib_382": fib_382,
        "fib_500": fib_500,
        "fib_618": fib_618,
        "speedline_2_3": speed_23,
        "speedline_1_3": speed_13,
    }


def detect_candlestick_and_gaps(bars: list[OHLCVBar]) -> tuple[str | None, str | None]:
    """Detect latest S&R candlestick confirmation and recent price gaps."""
    if len(bars) < 4:
        return None, None
    b0, b1, b2 = bars[-3], bars[-2], bars[-1]
    candle_sig: str | None = None

    body2 = abs(b2.close - b2.open)
    rng2 = max(0.01, b2.high - b2.low)
    lower_wick2 = min(b2.open, b2.close) - b2.low
    upper_wick2 = b2.high - max(b2.open, b2.close)

    # Bullish / Bearish Engulfing
    if b1.close < b1.open and b2.close > b2.open and b2.open <= b1.close and b2.close >= b1.open:
        candle_sig = "Bullish Engulfing"
    elif b1.close > b1.open and b2.close < b2.open and b2.open >= b1.close and b2.close <= b1.open:
        candle_sig = "Bearish Engulfing"
    elif lower_wick2 >= 2.0 * max(0.01, body2) and upper_wick2 <= 0.25 * rng2:
        candle_sig = "Hammer / Pin Bar"
    elif (
        b0.close < b0.open
        and abs(b1.close - b1.open) < 0.35 * abs(b0.close - b0.open)
        and b2.close > b2.open
        and b2.close > (b0.open + b0.close) / 2.0
    ):
        candle_sig = "Morning Star"
    elif b1.close < b1.open and b2.close > b2.open and b2.open < b1.low and b2.close > (b1.open + b1.close) / 2.0:
        candle_sig = "Piercing Line"

    # Key Reversal Day
    prev_10_low = min(b.low for b in bars[-11:-1])
    prev_10_high = max(b.high for b in bars[-11:-1])
    avg_v = float(np.mean([b.volume for b in bars[-11:-1]])) if len(bars) >= 11 else b2.volume
    if b2.low < prev_10_low and b2.close > b1.close and b2.volume > 1.3 * avg_v:
        candle_sig = "Bullish Key Reversal Day"
    elif b2.high > prev_10_high and b2.close < b1.close and b2.volume > 1.3 * avg_v:
        candle_sig = "Bearish Key Reversal Day"

    gap_sig: str | None = None
    if b2.low > b1.high * 1.005:
        gap_sig = "Bullish Gap Up"
    elif b2.high < b1.low * 0.995:
        gap_sig = "Bearish Gap Down"
    return candle_sig, gap_sig


def detect_chart_pattern(bars: list[OHLCVBar], primary_trend: str) -> dict[str, Any]:
    """Detect Murphy reversal & continuation chart formations and compute measured targets."""
    window = bars[-90:] if len(bars) > 90 else bars
    high = np.array([b.high for b in window], dtype=float)
    low = np.array([b.low for b in window], dtype=float)
    close = np.array([b.close for b in window], dtype=float)
    vol = np.array([b.volume for b in window], dtype=float)
    last_close = float(close[-1])
    avg_vol_10 = float(np.mean(vol[-11:-1])) if len(vol) >= 12 else float(np.mean(vol))

    sh, sl = find_swing_pivots(high, low, order=3)

    # 1. Double Bottom ("W") with heavy volume breakout
    if len(sl) >= 2 and len(sh) >= 1:
        t1_idx, t1 = sl[-2]
        t2_idx, t2 = sl[-1]
        if (t2_idx - t1_idx) >= 8 and abs(t1 - t2) / max(t1, 0.01) <= 0.035:
            mid_peaks = [p for idx, p in sh if t1_idx < idx < t2_idx]
            if mid_peaks:
                neckline = max(mid_peaks)
                height = neckline - min(t1, t2)
                if last_close >= neckline * 0.99:
                    return {
                        "name": "Double Bottom",
                        "direction": "BULLISH",
                        "breakout_level": round(neckline, 2),
                        "pattern_height": round(height, 2),
                        "target": round(neckline + height, 2),
                        "vol_surge": float(vol[-1]) > avg_vol_10,
                    }

    # 2. Ascending Triangle / Bullish Consolidation (flat top, rising lows)
    if len(sh) >= 2 and len(sl) >= 2:
        h_vals = [p for _, p in sh[-3:]]
        l_vals = [p for _, p in sl[-3:]]
        if (max(h_vals) - min(h_vals)) / max(h_vals[-1], 0.01) <= 0.025 and l_vals[-1] > l_vals[0] * 1.02:
            res_top = float(np.mean(h_vals))
            base_low = l_vals[0]
            height = max(0.01, res_top - base_low)
            return {
                "name": "Ascending Triangle",
                "direction": "BULLISH",
                "breakout_level": round(res_top, 2),
                "pattern_height": round(height, 2),
                "target": round(res_top + height, 2),
                "vol_surge": float(vol[-1]) > avg_vol_10,
            }

    # 3. Symmetrical Triangle ("The Coil") over 20-70 bars
    if len(sh) >= 2 and len(sl) >= 2 and sh[-1][1] < sh[-2][1] * 0.995 and sl[-1][1] > sl[-2][1] * 1.005:
        base_h = max(sh[-2][1], sh[-1][1])
        base_l = min(sl[-2][1], sl[-1][1])
        height = max(0.01, base_h - base_l)
        upper_b = sh[-1][1]
        lower_b = sl[-1][1]
        direction = "BEARISH" if last_close < lower_b else "BULLISH"
        brk = lower_b if direction == "BEARISH" else upper_b
        tgt = brk - height if direction == "BEARISH" else brk + height
        return {
            "name": "Symmetrical Triangle",
            "direction": direction,
            "breakout_level": round(brk, 2),
            "pattern_height": round(height, 2),
            "target": round(tgt, 2),
            "vol_surge": float(vol[-1]) > avg_vol_10,
        }

    # 4. Bull Flag (sharp 15-bar pole >= 10% followed by tight 5-15 bar pause on lighter volume)
    if len(window) >= 30:
        pole_start = float(np.min(low[-25:-10]))
        pole_peak = float(np.max(high[-15:-3]))
        pole_gain = (pole_peak - pole_start) / max(pole_start, 0.01)
        consol_low = float(np.min(low[-10:]))
        consol_high = float(np.max(high[-10:-1]))
        if pole_gain >= 0.10 and (pole_peak - consol_low) / max(pole_peak - pole_start, 0.01) <= 0.45:
            height = pole_peak - pole_start
            return {
                "name": "Bull Flag",
                "direction": "BULLISH",
                "breakout_level": round(consol_high, 2),
                "pattern_height": round(height, 2),
                "target": round(last_close + height, 2),
                "vol_surge": float(vol[-1]) > avg_vol_10,
            }

    # 5. Horizontal Rectangle / Measured Move fallback
    rect_hi = float(np.max(high[-35:-1]))
    rect_lo = float(np.min(low[-35:-1]))
    height = max(0.01, rect_hi - rect_lo)
    if (rect_hi - rect_lo) / max(rect_lo, 0.01) <= 0.18:
        direction = "BEARISH" if last_close < rect_lo else "BULLISH"
        brk = rect_lo if direction == "BEARISH" else rect_hi
        return {
            "name": "Rectangle Consolidation",
            "direction": direction,
            "breakout_level": round(brk, 2),
            "pattern_height": round(height, 2),
            "target": round(brk + height if direction == "BULLISH" else brk - height, 2),
            "vol_surge": float(vol[-1]) > avg_vol_10,
        }

    # Default Measured Move leg
    leg_len = round(float(np.max(high) - np.min(low)) * 0.5, 2)
    return {
        "name": "Trend Continuation Pullback" if primary_trend == "UPTREND" else "Consolidation Base",
        "direction": "BEARISH" if primary_trend == "DOWNTREND" else "BULLISH",
        "breakout_level": round(float(np.max(high[-20:-1])), 2),
        "pattern_height": leg_len,
        "target": round(last_close + leg_len, 2),
        "vol_surge": float(vol[-1]) > avg_vol_10,
    }


# ---------------------------------------------------------------------------
# Main Technical Analysis Engine (Steps 1-6)
# ---------------------------------------------------------------------------


def analyze_ticker(
    ticker: str,
    daily_bars: list[OHLCVBar],
    weekly_bars: list[OHLCVBar],
    config: TechnicalConfig,
) -> dict[str, Any]:
    """Execute Murphy's 6-step pipeline on Weekly + Daily OHLCV and return structured execution dict."""
    w_high = np.array([b.high for b in weekly_bars], dtype=float)
    w_low = np.array([b.low for b in weekly_bars], dtype=float)
    w_sh, w_sl = find_swing_pivots(w_high, w_low, order=3)
    primary_trend = classify_trend(w_sh, w_sl)

    d_high = np.array([b.high for b in daily_bars], dtype=float)
    d_low = np.array([b.low for b in daily_bars], dtype=float)
    d_close = np.array([b.close for b in daily_bars], dtype=float)
    d_vol = np.array([b.volume for b in daily_bars], dtype=float)

    d_sh, d_sl = find_swing_pivots(d_high, d_low, order=4)
    intermediate_trend = classify_trend(d_sh, d_sl)

    pdi, mdi, adx_arr = compute_adx(d_high, d_low, d_close, period=14)
    adx_val = float(adx_arr[-1]) if not np.isnan(adx_arr[-1]) else 20.0
    adx_prev = float(adx_arr[-5]) if len(adx_arr) >= 6 and not np.isnan(adx_arr[-5]) else adx_val
    adx_rising = adx_val > adx_prev

    if adx_val >= 25.0 and adx_rising:
        regime = "TRENDING"
    elif adx_val < 20.0:
        regime = "RANGE_BOUND"
    else:
        regime = "TRANSITIONAL"

    # Step 2: S&R, Fibonacci, Speedlines & Round Numbers
    supports, resistances = detect_sr_zones(daily_bars)
    fibs = compute_fibonacci_and_speedlines(daily_bars, primary_trend)
    last_close = float(d_close[-1])
    last_low = float(d_low[-1])

    nearest_support = supports[0]["level"] if supports else fibs["fib_500"]
    nearest_resistance = resistances[0]["level"] if resistances else round(fibs["swing_high"], 2)

    # Step 3: Patterns, Gaps & Candlesticks
    pattern = detect_chart_pattern(daily_bars, primary_trend)
    candle_sig, gap_sig = detect_candlestick_and_gaps(daily_bars)

    # Step 4: Three-Layer False-Breakout Filter
    vol_sma10 = sma(d_vol, 10)
    vol_sma_latest = float(vol_sma10[-1]) if not np.isnan(vol_sma10[-1]) else float(np.mean(d_vol[-10:]))
    obv = compute_obv(d_close, d_vol)
    obv_ema20 = ema(obv, 20)
    obv_confirms = bool(not np.isnan(obv_ema20[-1]) and obv[-1] > obv_ema20[-1])
    vol_above_10d = bool(d_vol[-1] > vol_sma_latest)

    brk_lvl = pattern["breakout_level"]
    req_pct = config.breakout_price_short_pct / 100.0
    price_filter_passed = bool(last_close >= brk_lvl * (1.0 + req_pct))
    time_filter_passed = bool(
        len(d_close) >= config.breakout_time_closes
        and all(float(c) > brk_lvl for c in d_close[-config.breakout_time_closes :])
    )

    # Step 5: Regime-Matched Indicators
    ema9 = ema(d_close, 9)
    ema21 = ema(d_close, 21)
    ema50 = ema(d_close, 50)
    ema200 = ema(d_close, 200)
    macd_line, sig_line, _ = compute_macd(d_close)
    rsi14 = compute_rsi(d_close, 14)
    bb_up, bb_mid, bb_low = compute_bollinger(d_close, 20, 2.0)

    ema_bull = bool(
        not np.isnan(ema21[-1])
        and not np.isnan(ema50[-1])
        and last_close > ema21[-1]
        and ema9[-1] > ema21[-1]
    )
    macd_bull = bool(not np.isnan(macd_line[-1]) and not np.isnan(sig_line[-1]) and macd_line[-1] > sig_line[-1])
    rsi_val = float(rsi14[-1]) if not np.isnan(rsi14[-1]) else 50.0
    bb_low_val = float(bb_low[-1]) if not np.isnan(bb_low[-1]) else nearest_support

    if regime == "TRENDING":
        indicator_aligned = ema_bull and macd_bull
    elif regime == "RANGE_BOUND":
        near_bb_low = last_low <= bb_low_val * 1.02
        indicator_aligned = (rsi_val <= 40.0 or near_bb_low) and (last_close >= nearest_support * 0.98)
    else:
        indicator_aligned = ema_bull or macd_bull or (rsi_val <= 45.0)

    # Step 6: Entry, Structural Stop-Loss, Targets & Risk Gate
    # Support-bounce / Pullback-in-Uptrend vs Breakout entry
    near_support = abs(last_close - nearest_support) / max(last_close, 0.01) <= 0.035
    in_uptrend = primary_trend == "UPTREND" or intermediate_trend == "UPTREND"
    near_ema = (not np.isnan(ema21[-1]) and 0.985 * ema21[-1] <= last_close <= 1.035 * ema21[-1]) or (
        not np.isnan(ema50[-1]) and 0.985 * ema50[-1] <= last_close <= 1.035 * ema50[-1]
    )
    fib_lo = min(fibs["fib_382"], fibs["fib_618"])
    fib_hi = max(fibs["fib_382"], fibs["fib_618"])
    in_fib_zone = fib_lo * 0.985 <= last_close <= fib_hi * 1.02
    pullback_setup = bool(in_uptrend and (near_support or near_ema or in_fib_zone) and (obv_confirms or vol_above_10d))

    entry_price = offset_from_round_number(last_close, "BUY_LIMIT")
    raw_stop = min(nearest_support, last_low) * 0.992
    stop_loss = offset_from_round_number(raw_stop, "LONG_STOP")
    if stop_loss >= entry_price:
        stop_loss = round(entry_price * 0.97, 2)

    stop_distance_pct = round(abs(entry_price - stop_loss) / entry_price * 100.0, 2)
    target_1 = offset_from_round_number(max(nearest_resistance, entry_price * 1.04), "SELL_LIMIT")
    target_2 = offset_from_round_number(max(pattern["target"], target_1 * 1.03), "SELL_LIMIT")
    rrr = round(abs(target_2 - entry_price) / max(0.01, abs(entry_price - stop_loss)), 2)

    # Grand Checklist (6 checkpoints)
    rejection_reasons: list[str] = []
    cp1_trend = primary_trend != "DOWNTREND" and intermediate_trend != "DOWNTREND"
    if not cp1_trend:
        rejection_reasons.append(f"Dow trend alignment failed (Weekly={primary_trend}, Daily={intermediate_trend})")

    cp2_pattern = (pattern["direction"] == "BULLISH") or (candle_sig in {"Bullish Engulfing", "Hammer / Pin Bar", "Morning Star", "Piercing Line", "Bullish Key Reversal Day"})
    if not cp2_pattern:
        rejection_reasons.append(f"No bullish pattern or reversal candlestick trigger (pattern={pattern['name']})")

    cp3_sr = len(supports) > 0 or near_support or pullback_setup or (last_close >= fibs["fib_618"])
    if not cp3_sr:
        rejection_reasons.append("No graded multi-touch support or Fibonacci floor nearby")

    # Breakout trades require 3-layer breakout; Pullback-in-Uptrend / support bounce requires OBV/volume sanity
    if pullback_setup and not price_filter_passed:
        cp4_filter = True
    elif near_support and not price_filter_passed:
        cp4_filter = obv_confirms
        if not cp4_filter:
            rejection_reasons.append("Pullback near support lacks OBV accumulation confirmation")
    else:
        cp4_filter = price_filter_passed and time_filter_passed and vol_above_10d and obv_confirms
        if not cp4_filter:
            missing = []
            if not price_filter_passed:
                missing.append("1%-3% price penetration")
            if not time_filter_passed:
                missing.append("2-day close persistence")
            if not vol_above_10d:
                missing.append("volume > 10D SMA")
            if not obv_confirms:
                missing.append("OBV confirmation")
            rejection_reasons.append(f"Triple breakout filter failed: {', '.join(missing)}")

    cp5_indicators = indicator_aligned
    if not cp5_indicators:
        rejection_reasons.append(f"Regime ({regime}) indicator suite not aligned (RSI={round(rsi_val, 1)}, EMA_bull={ema_bull}, MACD_bull={macd_bull})")

    cp6_risk = (stop_distance_pct <= config.max_stop_pct) and (rrr >= config.min_rrr)
    if stop_distance_pct > config.max_stop_pct:
        rejection_reasons.append(f"Stop distance {stop_distance_pct}% exceeds max {config.max_stop_pct}%")
    if rrr < config.min_rrr:
        rejection_reasons.append(f"Reward-to-Risk {rrr}:1 below minimum {config.min_rrr}:1")

    checklist_score = sum([cp1_trend, cp2_pattern, cp3_sr, cp4_filter, cp5_indicators, cp6_risk])
    mandatory_pass = cp1_trend and cp2_pattern and cp3_sr and cp4_filter and cp6_risk
    watch_ready = cp1_trend and cp2_pattern and cp3_sr and cp6_risk and not cp4_filter

    if mandatory_pass and cp5_indicators:
        signal = "BUY"
        setup_grade = "A+"
    elif mandatory_pass:
        signal = "BUY"
        setup_grade = "B"
    elif watch_ready:
        signal = "WAIT_TRIGGER"
        setup_grade = "WATCH"
    else:
        signal = "NO_TRADE"
        setup_grade = "REJECTED"

    dollar_risk = round(config.account_equity * (config.max_risk_pct / 100.0), 2)
    if signal == "BUY":
        total_shares = int(math.floor(dollar_risk / max(0.01, abs(entry_price - stop_loss))))
        t1_shares = total_shares // 2
        t2_shares = total_shares - t1_shares
    else:
        total_shares = t1_shares = t2_shares = 0

    return {
        "ticker": ticker,
        "timestamp_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "market_regime": regime,
        "primary_trend_weekly": primary_trend,
        "intermediate_trend_daily": intermediate_trend,
        "adx_14": round(adx_val, 2),
        "signal": signal,
        "setup_grade": setup_grade,
        "checklist_score": f"{checklist_score} / 6",
        "pattern_detected": ("Pullback Setup: " if (pullback_setup and not price_filter_passed) else "") + pattern["name"] + (f" + {candle_sig}" if candle_sig else "") + (f" ({gap_sig})" if gap_sig else ""),
        "breakout_validation": {
            "price_filter_passed": price_filter_passed,
            "time_filter_passed": time_filter_passed,
            "volume_above_10d_sma": vol_above_10d,
            "obv_confirms": obv_confirms,
            "pullback_setup": pullback_setup,
        },
        "levels": {
            "nearest_support": nearest_support,
            "nearest_resistance": nearest_resistance,
            "breakout_trigger": offset_from_round_number(brk_lvl * (1.0 + req_pct), "BUY_LIMIT"),
            "fib_382": fibs["fib_382"],
            "fib_500": fibs["fib_500"],
            "fib_618": fibs["fib_618"],
            "speedline_2_3": fibs["speedline_2_3"],
            "speedline_1_3": fibs["speedline_1_3"],
        },
        "indicators": {
            "rsi_14": round(rsi_val, 2),
            "ema21": round(float(ema21[-1]), 2) if not np.isnan(ema21[-1]) else None,
            "ema50": round(float(ema50[-1]), 2) if not np.isnan(ema50[-1]) else None,
            "ema200": round(float(ema200[-1]), 2) if not np.isnan(ema200[-1]) else None,
            "macd_bull": macd_bull,
        },
        "execution_plan": {
            "entry_price": entry_price,
            "stop_loss": stop_loss,
            "stop_distance_pct": stop_distance_pct,
            "target_1_conservative": target_1,
            "target_2_measured": target_2,
            "reward_to_risk_ratio": rrr,
            "total_shares": total_shares,
            "tranche_1_shares": t1_shares,
            "tranche_2_shares": t2_shares,
            "dollar_risk": dollar_risk,
            "trailing_stop_rule": "Move Tranche 2 stop to breakeven at Target 1, then trail below 21-day EMA or prior reaction swing low.",
        },
        "rejection_reasons": rejection_reasons,
    }


def render_technical_markdown(signals: list[dict[str, Any]]) -> str:
    """Render Executive Technical Audit Markdown table + per-ticker execution JSON."""
    buys = [s for s in signals if s["signal"] == "BUY"]
    lines = [
        "# Murphy Quantitative Technical Analysis Report (25 Contra Candidates)",
        "",
        f"- **Total Analyzed:** {len(signals)} | **Actionable `BUY` Setups:** {len(buys)} | **`NO_TRADE` (Risk/Filter Rejected):** {len(signals) - len(buys)}",
        "",
        "| Ticker | Signal | Grade | Checklist | Regime | Weekly / Daily | ADX(14) | Pattern & Trigger | Entry | Stop (Dist%) | T1 / T2 | RRR | Rejection / Notes |",
        "| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :---: | :---: | :--- |",
    ]
    for s in signals:
        ep = s["execution_plan"]
        notes = "; ".join(s["rejection_reasons"]) if s["rejection_reasons"] else "All mandatory Murphy gates passed"
        lines.append(
            f"| {s['ticker']} | **{s['signal']}** | {s['setup_grade']} | {s['checklist_score']} | "
            f"{s['market_regime']} | {s['primary_trend_weekly']} / {s['intermediate_trend_daily']} | "
            f"{s['adx_14']} | {s['pattern_detected']} | {ep['entry_price']} | "
            f"{ep['stop_loss']} ({ep['stop_distance_pct']}%) | {ep['target_1_conservative']} / {ep['target_2_measured']} | "
            f"{ep['reward_to_risk_ratio']}:1 | {notes.replace('|', '/')} |"
        )
    lines.extend(["", "## Machine-Readable Execution JSON", "```json", json.dumps(signals, indent=2), "```", ""])
    return "\n".join(lines)
