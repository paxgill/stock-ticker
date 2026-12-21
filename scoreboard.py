"""Math for the scoreboard: forward returns, hit rate and IC"""
from __future__ import annotations

import pandas as pd

HORIZONS = [1, 5, 10, 20]          # trading days: 1 day, 1 week, 2 weeks, 1 month
LOW_SAMPLE = 20                    # fewer samples than this is noisy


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


def hit_rate(values: list) -> dict:
    """Hit rate from a list of 1, 0 and None"""
    vals = [v for v in values if v is not None]
    n = len(vals)
    return {
        "rate": round(sum(vals) / n * 100, 1) if n else None,
        "n": n,
        "low_sample": n < LOW_SAMPLE,
    }


# Information coefficient
def rank_ic(scores: list, rets: list) -> dict:
    """Spearman correlation between the scores and the returns that followed"""
    df = pd.DataFrame({"s": scores, "r": rets}).dropna()
    n = len(df)
    if n < 2 or df["s"].nunique() < 2 or df["r"].nunique() < 2:
        return {"ic": None, "n": n, "low_sample": n < LOW_SAMPLE, "interpretation": "insufficient data"}
    # Pearson on the ranks is the same thing, saves needing scipy
    ic = df["s"].rank().corr(df["r"].rank())
    ic = None if pd.isna(ic) else round(float(ic), 4)
    return {"ic": ic, "n": n, "low_sample": n < LOW_SAMPLE, "interpretation": interpret_ic(ic)}


def interpret_ic(ic) -> str:
    if ic is None:
        return "insufficient data"
    if ic > 0.05:
        return "meaningful"
    if ic < -0.05:
        return "contrarian"
    return "noise"


def cross_sectional_ic(by_date: dict) -> dict:
    """Average IC across dates. by_date is {date: [(score, return)]}.

    Only counts dates with at least 5 tickers.
    """
    per_date, breadth = [], []
    for _, pairs in by_date.items():
        scores = [p[0] for p in pairs]
        rets = [p[1] for p in pairs]
        valid = [(s, r) for s, r in zip(scores, rets) if s is not None and r is not None]
        if len(valid) < 5:
            continue
        res = rank_ic([v[0] for v in valid], [v[1] for v in valid])
        if res["ic"] is not None:
            per_date.append(res["ic"])
            breadth.append(len(valid))
    if not per_date:
        return {"ic": None, "n_dates": 0, "avg_breadth": 0, "low_sample": True,
                "interpretation": "insufficient data"}
    mean_ic = round(sum(per_date) / len(per_date), 4)
    return {
        "ic": mean_ic, "n_dates": len(per_date),
        "avg_breadth": round(sum(breadth) / len(breadth), 1),
        "low_sample": len(per_date) < LOW_SAMPLE,
        "interpretation": interpret_ic(mean_ic),
    }


def avg(values: list):
    vals = [v for v in values if v is not None]
    return round(sum(vals) / len(vals), 6) if vals else None
