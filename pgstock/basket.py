"""Momentum basket backtest: once a month, hold the stocks that did best over the past
year, leaving out the last month.

The ranking uses the last close of the month and trades happen at the next open. The
fair comparison is holding every stock in the list equally, not only SPY.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from . import metrics
from .signals import DISCLAIMER

LOOKBACK, SKIP, VOL_DAYS = 252, 21, 60
ENOUGH_NAMES = 10


def _curve(opens, closes, plan, first, cost):
    """Equity at each close for {bar: target weights}, trading at that bar's open"""
    held = np.zeros(opens.shape[1])          # dollars in each stock
    cash, equity, trades = 1.0, [], []
    for i in range(first, len(closes)):
        if i > first:
            held = held * np.nan_to_num(opens[i] / closes[i - 1], nan=1.0)
        if i in plan:
            total = held.sum() + cash
            target = plan[i] * total
            moves = target - held
            traded = np.abs(moves).sum()
            # Costs come out of the whole portfolio, so shrink everything by the same amount
            shrink = 1 - traded * cost / total
            held, cash = target * shrink, (total - target.sum()) * shrink
            # Bigger of bought and sold, so going from cash to all in is 100%
            trades.append((i, max(moves.clip(min=0).sum(), -moves.clip(max=0).sum()) / total))
        held = held * np.nan_to_num(closes[i] / opens[i], nan=1.0)
        equity.append(float(held.sum() + cash))
    return equity, trades


def run_basket(bars: dict, spy: pd.DataFrame, top_k: int = 5, start=None, end=None,
               cost_bps: float = 0.0, vol_target: float | None = None) -> dict:
    """bars is {symbol: daily bars}. vol_target is in percent a year."""
    names = sorted(bars)
    index = spy.index
    closes_df = pd.DataFrame({s: bars[s]["Close"] for s in names}).reindex(index).ffill(limit=5)
    opens_df = pd.DataFrame({s: bars[s]["Open"] for s in names}).reindex(index).fillna(closes_df)
    closes, opens = closes_df.to_numpy(float), opens_df.to_numpy(float)
    lo = pd.Timestamp(start) if start else index[0]
    hi = pd.Timestamp(end) if end else index[-1]
    n_all = int((index <= hi).sum())
    index, closes, opens = index[:n_all], closes[:n_all], opens[:n_all]

    # Rank on the last close of each month, trade on the next open
    month = index.year * 12 + index.month
    ranks = {}
    for t in range(LOOKBACK, len(index) - 1):
        if month[t] == month[t + 1] or index[t + 1] < lo:
            continue
        past, recent = closes[t - LOOKBACK], closes[t - SKIP]
        score = recent / past - 1
        ok = np.isfinite(score) & np.isfinite(closes[t]) & np.isfinite(opens[t + 1])
        if ok.sum() >= 2:
            ranks[t + 1] = (score, ok)
    if not ranks:
        return {"error": "Not enough history. This needs a year of prices before the first month it trades."}

    def exposure(picks, i):
        if not vol_target:
            return 1.0
        window = closes[i - 1 - VOL_DAYS:i, :][:, picks]        # ends the day before trading
        r = np.nanmean(window[1:] / window[:-1] - 1, axis=1)
        vol = np.std(r, ddof=1) * np.sqrt(metrics.YEAR) * 100
        return min(1.0, vol_target / vol) if vol > 0 else 1.0

    plan, equal, chosen = {}, {}, {}
    for i, (score, ok) in ranks.items():
        order = [j for j in np.argsort(-np.where(ok, score, -np.inf), kind="stable") if ok[j]][:top_k]
        w = np.zeros(len(names))
        w[order] = exposure(order, i) / len(order)
        plan[i], chosen[i] = w, [names[j] for j in order]
        equal[i] = ok / ok.sum()

    first, cost = min(ranks), max(0.0, cost_bps) / 10_000
    strategy, trades = _curve(opens, closes, plan, first, cost)
    equal_weight, _ = _curve(opens, closes, equal, first, cost)
    spy = spy.iloc[:n_all]
    spy_curve = (spy["Close"].iloc[first:] / spy["Open"].iloc[first]).tolist()
    years = len(strategy) / metrics.YEAR
    turnover = sum(t for _, t in trades[1:]) / years * 100 if years else 0.0
    returns = lambda c: metrics.daily_returns([1.0, *c])
    breadth = [int(ok.sum()) for _, ok in ranks.values()]

    warnings = [
        "You picked this list knowing which companies did well, so the past looks better than it would have "
        "at the time (survivorship bias). Compare with the equal-weight line, which has the same bias.",
    ]
    if len(names) < ENOUGH_NAMES:
        warnings.append(f"Only {len(names)} stocks. Ranking needs about {ENOUGH_NAMES} or more to mean much.")
    if top_k >= min(breadth):
        warnings.append("In some months it held every stock it could, which is the same as equal weight.")
    if min(breadth) < len(names):
        warnings.append("Some stocks didn't have a year of history at first and joined later.")
    if len(strategy) < 3 * metrics.YEAR:
        warnings.append("Under three years of results. One good or bad stretch decides the outcome.")
    if cost_bps == 0:
        warnings.append("Trading costs are set to 0. Real trades cost something.")
    return {
        "symbols": names, "top_k": top_k, "cost_bps": cost_bps, "vol_target": vol_target,
        "dates": [d.date().isoformat() for d in index[first:]],
        "strategy": [round(v, 5) for v in strategy], "equal_weight": [round(v, 5) for v in equal_weight],
        "spy": [round(v, 5) for v in spy_curve],
        "metrics": {"strategy": metrics.summary(strategy), "equal_weight": metrics.summary(equal_weight),
                    "spy": metrics.summary(spy_curve)},
        "bootstrap": {**metrics.bootstrap(returns(strategy), returns(equal_weight)), "versus": "equal_weight"},
        "rebalances": [{"date": index[i].date().isoformat(), "holdings": chosen[i],
                        "turnover": round(t * 100, 1), "invested": round(float(plan[i].sum()) * 100, 1)}
                       for i, t in trades],
        "turnover_annual": round(turnover, 1), "warnings": warnings,
        "disclaimer": "Hypothetical results. " + DISCLAIMER,
    }
