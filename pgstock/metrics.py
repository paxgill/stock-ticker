"""Performance statistics. Returns are daily, a year is 252 days, cash earns 0%.

Anything named pct, plus CAGR, volatility and drawdown, is in percent.
"""
from __future__ import annotations

import math
from statistics import NormalDist

import numpy as np

YEAR = 252
LEVEL = 90                 # confidence level of the intervals
MEAN_BLOCK = 15            # days per block, so runs of good and bad days stay together
RESAMPLES = 1000


def _round(x, digits=2):
    return round(float(x), digits) if x is not None and math.isfinite(x) else None


def daily_returns(curve) -> np.ndarray:
    c = np.asarray(curve, dtype=float)
    return c[1:] / c[:-1] - 1


def drawdowns(curve) -> np.ndarray:
    """Percent below the highest point so far, 0 or negative"""
    c = np.asarray(curve, dtype=float)
    return (c / np.maximum.accumulate(np.r_[1.0, c])[1:] - 1) * 100 if len(c) else c


def sharpe(returns):
    if len(returns) < 2:
        return None
    sd = np.std(returns, ddof=1)
    return float(np.mean(returns) / sd * math.sqrt(YEAR)) if sd > 1e-12 else None


def summary(curve) -> dict:
    """curve starts from 1.0 before the first day. CAGR needs at least a year."""
    curve = np.asarray(curve, dtype=float)
    r = daily_returns(np.r_[1.0, curve])
    n = len(r)
    if n < 2:
        return dict.fromkeys(("cagr", "volatility", "sharpe", "sortino", "calmar", "max_drawdown"))
    cagr = (curve[-1] ** (YEAR / n) - 1) * 100 if n >= YEAR - 2 and curve[-1] > 0 else None
    down = math.sqrt(np.mean(np.minimum(r, 0) ** 2))         # over all days, not just the bad ones
    worst = -float(drawdowns(curve).min())
    return {
        "cagr": _round(cagr), "volatility": _round(np.std(r, ddof=1) * math.sqrt(YEAR) * 100),
        "sharpe": _round(sharpe(r)), "sortino": _round(np.mean(r) / down * math.sqrt(YEAR)) if down > 1e-12 else None,
        "calmar": _round(cagr / worst) if cagr is not None and worst > 0.01 else None,
        "max_drawdown": _round(worst),
    }


def psr(returns, benchmark: float = 0.0):
    """Probabilistic Sharpe ratio: how likely the true Sharpe is above benchmark, 0 to 1.

    It allows for short samples and fat tails. It doesn't allow for having tried
    several settings and kept the best one.
    """
    r = np.asarray(returns, dtype=float)
    n = len(r)
    sd = np.std(r, ddof=1) if n > 2 else 0
    if n < 60 or sd < 1e-12:
        return None
    sr = np.mean(r) / sd                                     # per day, not per year
    z = (r - np.mean(r)) / np.std(r)
    skew, kurt = np.mean(z ** 3), np.mean(z ** 4)
    var = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if var <= 0:
        return None
    return round(NormalDist().cdf((sr - benchmark / math.sqrt(YEAR)) * math.sqrt(n - 1) / math.sqrt(var)), 3)


def bootstrap(strategy, benchmark, seed: int = 1) -> dict:
    """Intervals from a stationary block bootstrap.

    Both return series are resampled on the same days, so what they share cancels out.
    """
    a, b = np.asarray(strategy, dtype=float), np.asarray(benchmark, dtype=float)
    n = len(a)
    out = {"excess_cagr_low": None, "excess_cagr_high": None, "sharpe_low": None, "sharpe_high": None,
           "level": LEVEL, "n": n}
    if n < 60:
        return out
    rng = np.random.default_rng(seed)
    idx = np.empty((RESAMPLES, n), dtype=np.int64)
    idx[:, 0] = rng.integers(0, n, RESAMPLES)
    jump = rng.random((RESAMPLES, n)) < 1 / MEAN_BLOCK
    fresh = rng.integers(0, n, (RESAMPLES, n))
    for t in range(1, n):
        idx[:, t] = np.where(jump[:, t], fresh[:, t], (idx[:, t - 1] + 1) % n)
    ra, rb = a[idx], b[idx]
    grow = lambda r: np.exp(np.log1p(np.maximum(r, -0.999999)).sum(axis=1) * YEAR / n) - 1
    lo, hi = (100 - LEVEL) / 2, 100 - (100 - LEVEL) / 2
    excess = (grow(ra) - grow(rb)) * 100
    out["excess_cagr_low"], out["excess_cagr_high"] = (_round(v) for v in np.percentile(excess, [lo, hi]))
    sd = ra.std(axis=1, ddof=1)
    ok = sd > 1e-12
    if ok.mean() > 0.9:
        s = ra.mean(axis=1)[ok] / sd[ok] * math.sqrt(YEAR)
        out["sharpe_low"], out["sharpe_high"] = (_round(v) for v in np.percentile(s, [lo, hi]))
    return out
