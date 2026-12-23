"""Technical indicators. RSI, ATR and ADX use Wilder's smoothing so they match
TradingView.

Values are NaN until there are enough bars. The moving averages, RSI, MACD, ADX, ATR and
Bollinger also take tables with one column per ticker or period, and do every column at once.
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
    """Wilder's smoothing, an EMA with alpha = 1/period that starts from the average of the first period.

    Starting from the first value alone put RSI up to 14 points off in a stock's first weeks.
    wilder_ema_seeded is the same thing written as a loop.
    """
    values = series.to_numpy(dtype=float)
    known = ~np.isnan(values)
    seen = known.cumsum(axis=0)                  # how many values so far, in each column
    start = np.where(known & (seen <= period), values, 0.0).sum(axis=0) / period
    values = np.where(seen > period, values, np.where(known & (seen == period), start, np.nan))
    smooth = series._constructor(values, index=series.index)
    if isinstance(series, pd.DataFrame):
        smooth.columns = series.columns
    return smooth.ewm(alpha=1.0 / period, adjust=False).mean()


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
    # fmax skips the first bar's missing previous close
    return np.fmax(np.fmax(high - low, (high - prev_close).abs()), (low - prev_close).abs())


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

    # The first bar has nothing before it to compare with, so all three start from the second
    known = up_move.notna()
    plus_dm = up_move.where((up_move > down_move) & (up_move > 0), 0.0).where(known)
    minus_dm = down_move.where((down_move > up_move) & (down_move > 0), 0.0).where(known)

    atr_ = wilder_ema(true_range(high, low, close).where(known), period)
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
    return float(obv_slopes(closes.to_numpy(float)[None], volumes.to_numpy(float)[None], window)[0])


def obv_slopes(closes: np.ndarray, volumes: np.ndarray, window: int = 20) -> np.ndarray:
    """obv_slope for several tickers or periods, one per row. 0 where there isn't enough history."""
    closes, volumes = closes[:, -window - 1:], volumes[:, -window:]
    total = np.cumsum(np.sign(np.diff(closes, axis=1)) * volumes, axis=1)
    average = volumes.mean(axis=1)
    ok = np.isfinite(total).all(axis=1) & (average > 0)
    out = np.zeros(len(closes))
    if ok.any():
        out[ok] = np.polyfit(np.arange(window, dtype=float), total[ok].T, 1)[0] / average[ok]
    return out


# Share of the day's volume done by each point of the session, open to close. Medians of 24 US stocks
# over 2 years of hourly prices. The start and the end are the busiest.
_SESSION = (0, 1 / 6.5, 2 / 6.5, 3 / 6.5, 4 / 6.5, 5 / 6.5, 6 / 6.5, 1)
_TRADED = (0, 0.245, 0.392, 0.508, 0.608, 0.710, 0.828, 1)


def full_day_volume(volumes: pd.Series, share: float) -> pd.Series:
    """Volumes with today's scaled up to a whole day, when only this share of the session is over.

    Without it every stock looks quiet all morning. The first minutes say too little, so they
    count as an average day.
    """
    if share >= 1 or volumes.empty:
        return volumes
    out = volumes.astype(float).copy()
    if share < 0.05:
        out.iloc[-1] = out.iloc[-21:-1].mean() if len(out) > 1 else out.iloc[-1]
    else:
        out.iloc[-1] /= float(np.interp(share, _SESSION, _TRADED))
    return out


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
