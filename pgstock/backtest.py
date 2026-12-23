"""Backtester. Runs the signal engine one day at a time, long only.

Signals use data up to day t and orders fill at the open of day t+1. If the low
hits the stop it sells at the stop, or at the open if it gapped past it. That
includes the day it bought. If the open is already at or below the stop it doesn't
buy. Costs are 0 unless cost_bps is set, and come out of every trade's return.
"""
from __future__ import annotations

from datetime import date

import pandas as pd

from . import metrics
from .indicators import round_price
from .signals import DISCLAIMER, replay_signals

FEW_TRADES = 30


def _parse_date(s, default):
    if not s:
        return default
    try:
        return date.fromisoformat(str(s)[:10])
    except ValueError:
        return default


def _finish_trade(entry, idx, day, price, reason, cost):
    gross = price / entry["price"] - 1
    net = (1 + gross) * (1 - cost) ** 2 - 1
    return {
        "entry_idx": entry["idx"], "entry_date": entry["date"], "entry_price": round_price(entry["price"]),
        "exit_idx": idx, "exit_date": day, "exit_price": round_price(price),
        "return_pct": round(net * 100, 2), "gross_return_pct": round(gross * 100, 2), "exit_reason": reason,
        "stop": round_price(entry["stop"]) if entry["stop"] is not None else None,
    }


def simulate(dates, bars, signals, first, last, cost):
    """Walks from bar first to last. signals is {bar: (signal, stop price)}.

    Returns (trades, equity at each close). Nothing is held outside the window.
    """
    opens, lows, closes = (bars[c].tolist() for c in ("Open", "Low", "Close"))
    trades, equity = [], []
    value, entry, order = 1.0, None, None
    for i in range(first, last + 1):
        mark = closes[i - 1] if i else opens[i]          # what an open position was last valued at
        stopped = False
        if order == "sell" and entry:
            value *= opens[i] / mark * (1 - cost)
            trades.append(_finish_trade(entry, i, dates[i], opens[i], "signal", cost))
            entry = None
        elif isinstance(order, tuple) and not entry and (order[1] is None or opens[i] > order[1]):
            entry = {"idx": i, "date": dates[i], "price": opens[i], "stop": order[1]}
            value *= 1 - cost
            mark = opens[i]
        order = None

        if entry:
            stop = entry["stop"]
            if stop is not None and lows[i] <= stop:
                price = min(opens[i], stop)
                value *= price / mark * (1 - cost)
                trades.append(_finish_trade(entry, i, dates[i], price, "stop", cost))
                entry, stopped = None, True
            else:
                value *= closes[i] / mark
                if i == last:
                    value *= 1 - cost
                    trades.append(_finish_trade(entry, i, dates[i], closes[i], "end-of-test", cost))
                    entry = None
        equity.append(value)

        signal, stop = signals.get(i, ("HOLD", None))
        if not stopped:
            if signal == "BUY" and not entry:
                order = ("buy", stop)
            elif signal == "SELL" and entry:
                order = "sell"
    return trades, equity


def run_backtest(symbol: str, hist: pd.DataFrame, profile: dict,
                 start=None, end=None, cost_bps: float = 0.0) -> dict:
    """Returns the equity curves, trades and stats.

    hist needs extra bars before start so the indicators can warm up.
    """
    if hist is None or len(hist) < 60:
        return {"error": "Not enough history to backtest."}
    hist = hist.dropna(subset=["Open", "High", "Low", "Close"])
    days = [d.date() if hasattr(d, "date") else d for d in hist.index]
    d0, d1 = _parse_date(start, days[0]), _parse_date(end, days[-1])
    window = [i for i, d in enumerate(days) if d0 <= d <= d1]
    if not window:
        return {"error": "No trading days in the selected range."}
    if len(window) < 2:
        return {"error": "Pick a range with at least two trading days."}
    first, last = window[0], window[-1]
    cost = max(0.0, cost_bps) / 10_000.0

    # Signal for each day, no lookahead
    records = replay_signals(symbol, hist.iloc[:last + 1], profile, since=d0)
    signals = {r["bar_index"]: (r["signal"], (r["analysis"].get("suggested_stop") or {}).get("price"))
               for r in records if r["analysis"]}
    dates = [str(d) for d in days]
    trades, equity = simulate(dates, hist.astype(float), signals, first, last, cost)

    closes = hist["Close"].astype(float).tolist()
    hold = [closes[i] / closes[first] for i in range(first, last + 1)]
    curve = [{"date": dates[i], "strategy": round(e, 5), "buy_hold": round(h, 5)}
             for i, e, h in zip(range(first, last + 1), equity, hold)]
    r_strategy, r_hold = metrics.daily_returns([1.0, *equity]), metrics.daily_returns([1.0, *hold])
    stats = _compute_stats(trades, equity, hold)
    return {
        "symbol": symbol, "start": str(d0), "end": str(d1), "cost_bps": cost_bps,
        "trades": trades, "equity_curve": curve, "stats": stats,
        "metrics": {"strategy": metrics.summary(equity), "benchmark": metrics.summary(hold)},
        "bootstrap": metrics.bootstrap(r_strategy, r_hold),
        "psr": metrics.psr(r_strategy),
        "drawdown_curve": [round(float(v), 2) for v in metrics.drawdowns(equity)],
        "benchmark_drawdown_curve": [round(float(v), 2) for v in metrics.drawdowns(hold)],
        "warnings": _warnings(stats, len(window), first, cost_bps),
        "disclaimer": "Hypothetical results — past simulated performance is not "
                      "indicative of future returns. " + DISCLAIMER,
    }


def _warnings(stats, n_days, first, cost_bps) -> list:
    out = []
    if stats["trades"] < FEW_TRADES:
        out.append(f"Only {stats['trades']} trade{'' if stats['trades'] == 1 else 's'}. "
                   "That's too few to tell skill from luck.")
    if n_days < metrics.YEAR:
        out.append("The test covers less than a year, so there is no yearly return.")
    if first < metrics.YEAR:
        out.append("There wasn't a full year of prices before the start date, so the first signals ran "
                   "without the 200-day average or 12-month momentum.")
    if cost_bps == 0:
        out.append("Trading costs are set to 0. Real trades cost something.")
    out.append("This is one stock that you picked today, already knowing how it turned out. "
               "Days out of the market earn 0%.")
    out.append("If you try several settings and keep the best one, its numbers will look better than they are.")
    return out


def _compute_stats(trades, equity, hold) -> dict:
    total = len(trades)
    wins = [t["return_pct"] for t in trades if t["return_pct"] > 0]
    losses = [t["return_pct"] for t in trades if t["return_pct"] <= 0]
    gross_win, gross_loss = sum(wins), abs(sum(losses))
    held = sum(t["exit_idx"] - t["entry_idx"] + (t["exit_reason"] != "signal") for t in trades)
    return {
        "trades": total, "wins": len(wins), "losses": len(losses),
        "hit_rate": round(len(wins) / total * 100, 1) if total else 0.0,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 0 else None,
        "profit_factor_infinite": gross_win > 0 and gross_loss == 0,
        "avg_win_pct": round(gross_win / len(wins), 2) if wins else 0.0,
        "avg_loss_pct": round(-gross_loss / len(losses), 2) if losses else 0.0,
        "max_drawdown_pct": round(-float(metrics.drawdowns(equity).min()), 1),
        "exposure_pct": round(min(1.0, held / len(equity)) * 100, 1),
        "total_return_pct": round((equity[-1] - 1) * 100, 1),
        "buy_hold_return_pct": round((hold[-1] - 1) * 100, 1),
    }
