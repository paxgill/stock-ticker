"""Portfolio risk from the last year of daily returns, and a position size calculator"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

YEAR = 252
MIN_DAYS = 60


FAR_APART = 4             # hours between two closes before the same date stops meaning the same news
ASYNC_NOTE = ("Some of these markets close hours apart, so news in one shows up in the other a day later. "
              "Those pairs also count the following day, which makes them rougher estimates.")


def _lagged_cov(x, y, x_closes, y_closes) -> float:
    """Covariance of two return series. If one market closes much earlier, its reaction to the other's
    news comes the next day, so that day is added (Scholes and Williams, 1977).
    """
    cov = float(np.cov(x, y, ddof=1)[0, 1])
    if x_closes is None or y_closes is None or abs(x_closes - y_closes) < FAR_APART:
        return cov
    early, late = (x, y) if x_closes < y_closes else (y, x)
    return cov + float(np.cov(early[1:], late[:-1], ddof=1)[0, 1])


def correlations(returns: pd.DataFrame, hours: dict | None = None):
    """(correlation table, whether any pair had to be corrected). hours is {symbol: closing hour in UTC}."""
    corr, hours, shifted = returns.corr(), hours or {}, False
    names, sd = list(returns.columns), returns.std().to_numpy()
    for i, a in enumerate(names):
        for j, b in enumerate(names[:i]):
            x, y = hours.get(a), hours.get(b)
            if x is None or y is None or abs(x - y) < FAR_APART or not sd[i] * sd[j] > 0:
                continue
            v = _lagged_cov(returns[a].to_numpy(), returns[b].to_numpy(), x, y) / (sd[i] * sd[j])
            corr.iloc[i, j] = corr.iloc[j, i] = max(-1.0, min(1.0, v))
            shifted = True
    return corr, shifted


def portfolio_risk(values: dict, bars: dict, spy, sectors: dict, hours: dict | None = None) -> dict:
    """values is {symbol: dollars}, bars is {symbol: daily bars}. Weights and risk are in percent.

    hours is {symbol: closing hour in UTC}, with SPY's too, for holdings in other countries.
    """
    hours = hours or {}
    known = {s: v for s, v in values.items() if v > 0 and s in bars}
    missing = sorted(set(values) - set(known))
    out = {"value": round(sum(known.values()), 2), "beta": None, "volatility": None, "var_95_1d": None,
           "var_95_1d_pct": None, "effective_holdings": None, "hhi": None, "top_weight": None, "positions": [],
           "correlation_avg": None, "sector_weights": [], "drawdown_1y": None, "observations": 0,
           "warnings": [], "missing": missing, "insufficient": True}
    if missing:
        out["warnings"].append(f"No usable prices for {', '.join(missing)}, so {'it is' if len(missing) == 1 else 'they are'} left out.")
    if not known:
        return out
    names = sorted(known, key=known.get, reverse=True)
    w = np.array([known[s] for s in names]) / sum(known.values())
    hhi = float((w ** 2).sum())
    sector = {}
    for s, wi in zip(names, w):
        sector[sectors.get(s) or "Unknown"] = sector.get(sectors.get(s) or "Unknown", 0) + wi
    out.update({
        "hhi": round(hhi, 4), "effective_holdings": round(1 / hhi, 2), "top_weight": round(float(w.max()) * 100, 1),
        "sector_weights": [{"sector": k, "weight": round(float(v) * 100, 1)}
                           for k, v in sorted(sector.items(), key=lambda kv: -kv[1])],
        "positions": [{"symbol": s, "weight": round(float(wi) * 100, 1), "beta": None, "volatility": None,
                       "risk_share": None} for s, wi in zip(names, w)],
    })

    closes = pd.DataFrame({s: bars[s]["Close"] for s in names})
    # Only days everything traded. Otherwise crypto's weekends would throw out every Monday.
    returns = closes.dropna().pct_change().dropna().tail(YEAR)
    n = len(returns)
    out["observations"] = n
    if n < MIN_DAYS:
        out["warnings"].append(f"Only {n} days where every holding has a price. Risk numbers need at least {MIN_DAYS}.")
        return out
    r = returns.to_numpy()
    cov = np.atleast_2d(np.cov(r, rowvar=False, ddof=1))
    var = float(w @ cov @ w)
    port = r @ w
    share = w * (cov @ w) / var if var > 0 else np.zeros(len(w))
    out.update({"insufficient": False, "volatility": round(math.sqrt(var * YEAR) * 100, 2)})
    loss = max(0.0, -float(np.percentile(port, 5)))
    out["var_95_1d_pct"], out["var_95_1d"] = round(loss * 100, 2), round(loss * out["value"], 2)
    curve = np.cumprod(np.r_[1.0, 1 + port])
    out["drawdown_1y"] = round(-float((curve / np.maximum.accumulate(curve) - 1).min()) * 100, 2)
    if len(names) > 1:
        corr, shifted = correlations(returns, hours)
        corr = corr.to_numpy()
        if shifted:
            out["warnings"].append("Some holdings trade in markets that close hours apart. Beta and correlation allow "
                                   "for that. Volatility and the bad-day estimate don't, so they read a bit low.")
        out["correlation_avg"] = round(float(np.nanmean(corr[np.triu_indices(len(names), 1)])), 2)

    betas = [None] * len(names)
    if spy is not None:
        both = closes.join(spy["Close"].rename("__spy__"), how="inner").dropna().pct_change().dropna().tail(YEAR)
        m = both["__spy__"].to_numpy()
        if len(m) >= MIN_DAYS and m.var() > 0:
            betas = [_lagged_cov(both[s].to_numpy(), m, hours.get(s), hours.get("SPY")) / m.var(ddof=1) for s in names]
            out["beta"] = round(float(np.dot(w, betas)), 2)
    if out["beta"] is None:
        out["warnings"].append("Couldn't get SPY prices, so there is no beta.")
    for i, p in enumerate(out["positions"]):
        p.update({"beta": round(betas[i], 2) if betas[i] is not None else None,
                  "volatility": round(math.sqrt(cov[i, i] * YEAR) * 100, 2), "risk_share": round(float(share[i]) * 100, 1)})
    if n < YEAR * 0.9:
        out["warnings"].append(f"Based on {n} days, because the newest holding has no longer history.")
    out["warnings"].append("This assumes today's holdings for the whole year. Worse days than the 1-in-20 figure do happen.")
    return out


def position_size(entry: float, stop: float, equity: float, risk_pct: float, max_position_pct: float = 100.0) -> dict:
    """Shares so that hitting the stop loses risk_pct of the account. A stop above entry means a short."""
    per_share = abs(entry - stop)
    budget = equity * risk_pct / 100
    # The tiny addition keeps 10.000 from rounding down to 9
    by_risk = math.floor(budget / per_share + 1e-9)
    by_size = math.floor(equity * max_position_pct / 100 / entry + 1e-9)
    shares = min(by_risk, by_size)
    warnings = []
    if shares == 0:
        warnings.append("Even one share is over your limits.")
    if per_share / entry < 0.005:
        warnings.append("The stop is under 0.5% away. Normal daily noise would hit it.")
    if risk_pct > 2:
        warnings.append("Risking more than 2% on one trade adds up fast after a few losses.")
    if stop > entry:
        warnings.append("The stop is above the entry, so this is sized as a short.")
    warnings.append("If the price gaps past the stop, the loss will be bigger than this.")
    return {
        "shares": shares, "position_value": round(shares * entry, 2), "risk_amount": round(shares * per_share, 2),
        "risk_per_share": round(per_share, 4), "side": "short" if stop > entry else "long",
        "position_pct": round(shares * entry / equity * 100, 1),
        "capped_by": "max_position" if by_size < by_risk else "risk", "warnings": warnings,
    }
