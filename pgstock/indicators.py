"""Technical indicators. RSI, ATR and ADX use Wilder's smoothing so they match
TradingView.

Values are NaN until there are enough bars.
"""
from __future__ import annotations

import numpy as np
import pandas as pd


def last_value(series: pd.Series, default=None):
    """Last value that isn't NaN, or default"""
    if series is None or len(series) == 0:
        return default
    s = series.dropna()
    return float(s.iloc[-1]) if len(s) else default


def round_price(x, digits: int = 2):
    """Cents, or 4 significant digits under $1, so a coin at $0.1234 isn't shown as $0.12"""
    return round(x, digits) if abs(x) >= 1 or not x else float(f"{x:.4g}")


# Moving averages
def ema(series: pd.Series, span: int) -> pd.Series:
    """Exponential moving average"""
    return series.ewm(span=span, adjust=False).mean()


def wilder_ema(series: pd.Series, period: int) -> pd.Series:
    """Wilder's smoothing, an EMA with alpha = 1/period.

    The first few values are a little off from the textbook version but they match
    after about 5 periods. wilder_ema_seeded is the exact one.
    """
    return series.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def wilder_ema_seeded(series: pd.Series, period: int) -> pd.Series:
    """Textbook Wilder's smoothing, starts from the average of the first period.

    Slower than wilder_ema, only used to check it.
    """
    arr = series.to_numpy(dtype=float)
    out = np.full(len(arr), np.nan)
    valid = ~np.isnan(arr)
    if not valid.any():
        return pd.Series(out, index=series.index)
    first = int(np.argmax(valid))
    if len(arr) - first < period:
        return pd.Series(out, index=series.index)
    seed_idx = first + period - 1
    out[seed_idx] = np.nanmean(arr[first:seed_idx + 1])
    for t in range(seed_idx + 1, len(arr)):
        cur = arr[t]
        if np.isnan(cur):
            cur = 0.0
        out[t] = (out[t - 1] * (period - 1) + cur) / period
    return pd.Series(out, index=series.index)


def true_range(high: pd.Series, low: pd.Series, close: pd.Series) -> pd.Series:
    """Biggest of high-low, high-previous close and low-previous close"""
    prev_close = close.shift(1)
    ranges = pd.concat([
        high - low,
        (high - prev_close).abs(),
        (low - prev_close).abs(),
    ], axis=1)
    return ranges.max(axis=1)


# Momentum
def wilder_rsi(closes: pd.Series, period: int = 14) -> pd.Series:
    """RSI from 0 to 100"""
    delta = closes.diff()
    gain = delta.clip(lower=0)
    loss = (-delta).clip(lower=0)
    avg_gain = wilder_ema(gain, period)
    avg_loss = wilder_ema(loss, period)
    rs = avg_gain / avg_loss
    rsi = 100 - (100 / (1 + rs))
    # only gains divides by 0, so RSI is 100. A price that never moved is neutral.
    rsi = rsi.where(avg_loss != 0, 100.0)
    rsi = rsi.mask((avg_gain == 0) & (avg_loss != 0), 0.0)
    rsi = rsi.mask((avg_gain == 0) & (avg_loss == 0), 50.0)
    return rsi.where(avg_gain.notna())


def macd(closes: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> dict:
    """MACD line, signal line and histogram"""
    line = ema(closes, fast) - ema(closes, slow)
    sig = ema(line, signal)
    hist = line - sig
    return {"macd": line, "signal": sig, "hist": hist}


# Trend strength
def adx(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> dict:
    """ADX is how strong the trend is, +DI and -DI give the direction"""
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0),
        index=high.index,
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0),
        index=high.index,
    )

    atr_ = wilder_ema(true_range(high, low, close), period)
    plus_di = 100 * wilder_ema(plus_dm, period) / atr_
    minus_di = 100 * wilder_ema(minus_dm, period) / atr_

    di_sum = (plus_di + minus_di).replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / di_sum
    adx_series = wilder_ema(dx, period)
    return {"adx": adx_series, "plus_di": plus_di, "minus_di": minus_di}


# Volatility
def atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """Average true range"""
    return wilder_ema(true_range(high, low, close), period)


def atr_pct(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
    """ATR as a percent of price, so tickers can be compared"""
    return atr(high, low, close, period) / close * 100


def bollinger(closes: pd.Series, period: int = 20, num_std: float = 2.0) -> dict:
    """Bollinger Bands with %B (0 is the lower band, 1 is the upper) and bandwidth"""
    mid = closes.rolling(period, min_periods=period).mean()
    sd = closes.rolling(period, min_periods=period).std(ddof=0)
    upper = mid + num_std * sd
    lower = mid - num_std * sd
    span = (upper - lower).replace(0, np.nan)
    pct_b = (closes - lower) / span
    bandwidth = span / mid
    return {"mid": mid, "upper": upper, "lower": lower,
            "pct_b": pct_b, "bandwidth": bandwidth}


# Volume
def obv(closes: pd.Series, volumes: pd.Series) -> pd.Series:
    """On-balance volume, adds volume on up days and subtracts it on down days"""
    direction = np.sign(closes.diff()).fillna(0.0)
    return (direction * volumes).cumsum()


def obv_slope(closes: pd.Series, volumes: pd.Series, window: int = 20) -> float:
    """Slope of OBV over the last window bars, divided by the average daily volume.

    About 1 if every day closed up, -1 if every day closed down. It only looks at the
    window, so loading more history doesn't change it.
    """
    if len(closes) < window + 1:
        return 0.0
    o = obv(closes.tail(window + 1), volumes.tail(window + 1)).tail(window)
    avg_volume = float(volumes.tail(window).mean())
    if not avg_volume > 0:
        return 0.0
    slope = np.polyfit(np.arange(window, dtype=float), o.to_numpy(dtype=float), 1)[0]
    return float(slope / avg_volume)


# Range
def high_low_distance(closes: pd.Series, window: int = 252) -> dict:
    """Percent from the recent high and low"""
    tail = closes.tail(window)
    hi = float(tail.max())
    lo = float(tail.min())
    cur = float(closes.iloc[-1])
    return {
        "high": hi,
        "low": lo,
        "pct_from_high": (cur - hi) / hi * 100 if hi else 0.0,
        "pct_from_low": (cur - lo) / lo * 100 if lo else 0.0,
    }


def momentum_12_1(closes: pd.Series, lookback: int = 252, skip: int = 21) -> float | None:
    """Percent return over lookback days, leaving out the last skip days.

    None if there isn't enough history.
    """
    if len(closes) < lookback + 1:
        return None
    end = float(closes.iloc[-1 - skip])
    start = float(closes.iloc[-1 - lookback])
    if start == 0:
        return None
    return (end / start - 1) * 100


def momentum_simple(closes: pd.Series, n: int = 10) -> float | None:
    """Percent return over n days"""
    if len(closes) <= n:
        return None
    prev = float(closes.iloc[-n - 1])
    if prev == 0:
        return None
    return (float(closes.iloc[-1]) / prev - 1) * 100


def sma(series: pd.Series, n: int) -> pd.Series:
    return series.rolling(n, min_periods=n).mean()
