"""Math for the scoreboard: forward returns, hit rate and IC.

A 20-day return measured every day overlaps with the 19 before it, so 100 days is
only about 5 separate results. n_effective is that smaller count, and the intervals
use it. They're 95% intervals.
"""
from __future__ import annotations

import math

import numpy as np

HORIZONS = [1, 5, 10, 20]          # trading days: 1 day, 1 week, 2 weeks, 1 month
LOW_SAMPLE = 20                    # fewer samples than this is noisy
MIN_EFFECTIVE = 5                  # fewer separate results than this and we don't judge at all
# 95% two-sided t values for 1 to 30 degrees of freedom
_T95 = (12.71, 4.30, 3.18, 2.78, 2.57, 2.45, 2.36, 2.31, 2.26, 2.23, 2.20, 2.18, 2.16, 2.14, 2.13,
        2.12, 2.11, 2.10, 2.09, 2.09, 2.08, 2.07, 2.07, 2.06, 2.06, 2.06, 2.05, 2.05, 2.05, 2.04)


def t95(df: float) -> float:
    i = int(df)
    return _T95[max(i, 1) - 1] if i <= 30 else 1.96 + 2.5 / i


def effective_n(n: int, horizon: int) -> int:
    """How many of n daily results don't overlap"""
    return 0 if n <= 0 else max(1, n // max(1, horizon))


def verdict(low, high, n_eff) -> str:
    if low is None or high is None or n_eff < MIN_EFFECTIVE:
        return "too_few"
    return "positive" if low > 0 else "negative" if high < 0 else "not_distinguishable"


_WORDS = {"positive": "meaningful", "negative": "contrarian",
          "not_distinguishable": "noise", "too_few": "insufficient data"}


# Forward returns
def forward_returns(prices: list, idx: int, horizons=HORIZONS) -> dict:
    """Returns after the signal at idx for each horizon.

    cc is close to close. no is from the next open, since that's the soonest you
    could buy. Both are None if that day hasn't happened yet.
    """
    out = {}
    n = len(prices)
    c_t = prices[idx]["close"]
    open_t1 = prices[idx + 1]["open"] if idx + 1 < n else None
    for H in horizons:
        j = idx + H
        if j < n and c_t:
            c_th = prices[j]["close"]
            cc = c_th / c_t - 1
            no = (c_th / open_t1 - 1) if open_t1 else None
            out[H] = {"cc": round(cc, 6), "no": round(no, 6) if no is not None else None, "matured": True}
        else:
            out[H] = {"cc": None, "no": None, "matured": False}
    return out


def matured_through(prices_len: int, idx: int, horizons=HORIZONS) -> int:
    """Longest horizon that has already finished"""
    best = 0
    for H in horizons:
        if idx + H < prices_len:
            best = H
    return best


# Hit rate
def hit_absolute(signal: str, ret) -> int | None:
    """1 if the direction was right, 0 if wrong, None for HOLD or not finished"""
    if ret is None:
        return None
    if signal == "BUY":
        return 1 if ret > 0 else 0
    if signal == "SELL":
        return 1 if ret < 0 else 0
    return None                      # HOLD isn't a prediction


def hit_relative(signal: str, ret, bench_ret) -> int | None:
    """Same as hit_absolute but compared to the benchmark"""
    if ret is None or bench_ret is None:
        return None
    rel = ret - bench_ret
    if signal == "BUY":
        return 1 if rel > 0 else 0
    if signal == "SELL":
        return 1 if rel < 0 else 0
    return None


def hit_rate(values: list, horizon: int = 1, tickers: int = 1) -> dict:
    """Hit rate from a list of 1, 0 and None, with a Wilson interval.

    Tickers mostly move together, so pooling several doesn't add separate results.
    """
    vals = [v for v in values if v is not None]
    n = len(vals)
    n_eff = effective_n(max(1, n // max(1, tickers)), horizon) if n else 0
    out = {"rate": None, "n": n, "low_sample": n < LOW_SAMPLE or n_eff < MIN_EFFECTIVE,
           "n_effective": n_eff, "low": None, "high": None}
    if n:
        p, z = sum(vals) / n, 1.96
        mid = (p + z * z / (2 * n_eff)) / (1 + z * z / n_eff)
        half = z / (1 + z * z / n_eff) * math.sqrt(p * (1 - p) / n_eff + z * z / (4 * n_eff ** 2))
        out.update(rate=round(p * 100, 1), low=round((mid - half) * 100, 1), high=round((mid + half) * 100, 1))
    return out


# Information coefficient
def _spearman(scores, rets):
    both = np.array([scores, rets], dtype=float)
    both = both[:, ~np.isnan(both).any(axis=0)]
    n = both.shape[1]
    if n < 2 or (both.min(axis=1) == both.max(axis=1)).any():
        return None, n
    # Pearson on the ranks is the same thing, saves needing scipy
    a, b = _ranks(both[0]), _ranks(both[1])
    a, b = a - a.mean(), b - b.mean()
    return float((a @ b) / math.sqrt((a @ a) * (b @ b))), n


def _ranks(x):
    """1 for the smallest. Equal values share the average of their places."""
    _, place, times = np.unique(x, return_inverse=True, return_counts=True)
    return (np.cumsum(times) - (times - 1) / 2)[place]


def rank_ic(scores: list, rets: list, horizon: int = 1) -> dict:
    """Spearman correlation between one ticker's scores and the returns that followed"""
    ic, n = _spearman(scores, rets)
    n_eff = effective_n(n, horizon)
    low = high = None
    if ic is not None and n_eff > 3:
        z = math.atanh(max(-0.999999, min(0.999999, ic)))        # Fisher's interval
        half = t95(n_eff - 2) / math.sqrt(n_eff - 3)
        low, high = round(math.tanh(z - half), 4), round(math.tanh(z + half), 4)
    v = verdict(low, high, n_eff)
    return {"ic": None if ic is None else round(ic, 4), "n": n, "n_effective": n_eff,
            "ic_low": low, "ic_high": high, "verdict": v,
            "low_sample": n < LOW_SAMPLE or v == "too_few", "interpretation": _WORDS[v]}


def cross_sectional_ic(by_date: dict, horizon: int = 1) -> dict:
    """Average IC across dates. by_date is {date: [(score, return)]}.

    Only counts dates with at least 5 tickers.
    """
    per_date, breadth = [], []
    for pairs in by_date.values():
        valid = [(s, r) for s, r in pairs if s is not None and r is not None]
        if len(valid) < 5:
            continue
        ic, _ = _spearman([v[0] for v in valid], [v[1] for v in valid])
        if ic is not None:
            per_date.append(ic)
            breadth.append(len(valid))
    n = len(per_date)
    n_eff = effective_n(n, horizon)
    mean = low = high = None
    if n:
        mean = sum(per_date) / n
        if n_eff > 1:
            sd = math.sqrt(sum((x - mean) ** 2 for x in per_date) / (n - 1))
            half = t95(n_eff - 1) * sd / math.sqrt(n_eff)
            low, high = round(max(-1.0, mean - half), 4), round(min(1.0, mean + half), 4)
    v = verdict(low, high, n_eff)
    return {
        "ic": None if mean is None else round(mean, 4), "n_dates": n,
        "avg_breadth": round(sum(breadth) / n, 1) if n else 0,
        "n_effective": n_eff, "ic_low": low, "ic_high": high, "verdict": v,
        "low_sample": n < LOW_SAMPLE or v == "too_few", "interpretation": _WORDS[v],
    }


def avg(values: list):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 6) if vals else None
