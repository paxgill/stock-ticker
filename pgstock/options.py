"""Options signals: Black-Scholes, payoffs, scoring and building trades.

A strategy is only a list of legs. Cost, max gain, max loss, break-evens and the
payoff chart all come from adding up what the legs are worth, so they can't disagree.
Leg prices are Black-Scholes estimates from the at-the-money IV, not live quotes.
"""
import math
from datetime import date

import pandas as pd

from . import market
from .signals import compute_rsi

# Constants
RISK_FREE_RATE = 0.05   # risk-free rate, estimate
IV_FALLBACK    = 0.25   # used when there's no options data

# Strategy settings, keep these matched with options_strategies.js
STRATEGY_CONFIGS = {
    'iron_condor':      {'ivr_min': 50,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'high', 'trend_requirement': 'consolidating',  'dte_entry': 45,  'profit_target_pct': 50},
    'iron_butterfly':   {'ivr_min': 60,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'high', 'trend_requirement': 'consolidating',  'dte_entry': 30,  'profit_target_pct': 25},
    'bull_put_spread':  {'ivr_min': 30,   'ivr_max': None, 'rsi_signal': 'oversold',   'iv_regime': 'any',  'trend_requirement': 'bullish',         'dte_entry': 30,  'profit_target_pct': 50},
    'bear_call_spread': {'ivr_min': 30,   'ivr_max': None, 'rsi_signal': 'overbought', 'iv_regime': 'any',  'trend_requirement': 'bearish',         'dte_entry': 30,  'profit_target_pct': 50},
    'jade_lizard':      {'ivr_min': 50,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'high', 'trend_requirement': 'any',             'dte_entry': 45,  'profit_target_pct': 50},
    'bwb_call':         {'ivr_min': 30,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'any',  'trend_requirement': 'consolidating',   'dte_entry': 30,  'profit_target_pct': 50},
    'bwb_put':          {'ivr_min': 30,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'any',  'trend_requirement': 'consolidating',   'dte_entry': 30,  'profit_target_pct': 50},
    'put_ratio_spread': {'ivr_min': 40,   'ivr_max': None, 'rsi_signal': 'overbought', 'iv_regime': 'high', 'trend_requirement': 'bearish',         'dte_entry': 45,  'profit_target_pct': 50},
    'calendar_spread':  {'ivr_min': None, 'ivr_max': 40,   'rsi_signal': 'neutral',    'iv_regime': 'low',  'trend_requirement': 'consolidating',   'dte_entry': 45,  'profit_target_pct': 25},
    'diagonal_spread':  {'ivr_min': None, 'ivr_max': 50,   'rsi_signal': 'neutral',    'iv_regime': 'any',  'trend_requirement': 'bullish',         'dte_entry': 60,  'profit_target_pct': 25},
    'pmcc':             {'ivr_min': None, 'ivr_max': 50,   'rsi_signal': 'oversold',   'iv_regime': 'any',  'trend_requirement': 'bullish',         'dte_entry': 180, 'profit_target_pct': 50},
    'long_call_put':    {'ivr_min': None, 'ivr_max': 35,   'rsi_signal': 'any',        'iv_regime': 'low',  'trend_requirement': 'any',             'dte_entry': 45,  'profit_target_pct': 100},
    'short_strangle':   {'ivr_min': 60,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'high', 'trend_requirement': 'consolidating',   'dte_entry': 45,  'profit_target_pct': 50},
    'short_straddle':   {'ivr_min': 70,   'ivr_max': None, 'rsi_signal': 'neutral',    'iv_regime': 'high', 'trend_requirement': 'consolidating',   'dte_entry': 30,  'profit_target_pct': 25},
    'the_wheel':        {'ivr_min': 30,   'ivr_max': None, 'rsi_signal': 'oversold',   'iv_regime': 'any',  'trend_requirement': 'bullish',         'dte_entry': 30,  'profit_target_pct': 50},
}


# Black-Scholes
def _norm_cdf(x):
    """Normal CDF (approximation)"""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2)))


def _norm_pdf(x):
    """Normal PDF"""
    return math.exp(-0.5 * x * x) / math.sqrt(2 * math.pi)


def bs_greeks(S, K, T, r, sigma, option_type='call'):
    """Black-Scholes price and Greeks.

    T is in years and sigma is a decimal (0.25 for 25%).
    Theta is per day, vega is per 1% move in IV.
    """
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return {'price': 0.0, 'delta': 0.0, 'gamma': 0.0, 'theta': 0.0, 'vega': 0.0}

    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T

    n_d1 = _norm_pdf(d1)
    discount = math.exp(-r * T)

    if option_type.lower() == 'call':
        price = S * _norm_cdf(d1) - K * discount * _norm_cdf(d2)
        delta = _norm_cdf(d1)
        theta = (-(S * n_d1 * sigma) / (2 * sqrt_T)
                 - r * K * discount * _norm_cdf(d2)) / 365
    else:
        price = K * discount * _norm_cdf(-d2) - S * _norm_cdf(-d1)
        delta = _norm_cdf(d1) - 1.0
        theta = (-(S * n_d1 * sigma) / (2 * sqrt_T)
                 + r * K * discount * _norm_cdf(-d2)) / 365

    gamma = n_d1 / (S * sigma * sqrt_T)
    vega  = S * n_d1 * sqrt_T / 100   # per 1% IV

    return {
        'price': round(max(price, 0.0), 4),
        'delta': round(delta, 4),
        'gamma': round(gamma, 6),
        'theta': round(theta, 4),
        'vega':  round(vega,  4),
    }


# IV level
IVR_BASIS = ("Implied volatility compared with the past year's realized volatility. True IV rank needs "
             "a year of option prices, which nobody gives away for free.")


def dte(exp: str) -> int:
    """Days until a YYYY-MM-DD date"""
    try:
        return max(0, (date.fromisoformat(exp) - market.today_et()).days)
    except ValueError:
        return 0


def nearest_expiry(exps, target=45):
    """Expiration closest to the target number of days"""
    return min(exps, key=lambda e: abs(dte(e) - target)) if exps else None


def atm_iv(chain, spot):
    """Average IV of the calls and puts closest to the current price, or None"""
    rows = pd.concat([chain.calls, chain.puts])[["strike", "impliedVolatility"]].dropna()
    rows = rows[rows["impliedVolatility"] > 0.01]         # Yahoo puts 0.00001 when it has no IV
    if rows.empty:
        return None
    near = rows.assign(dist=(rows["strike"] - spot).abs()).sort_values("dist", kind="stable").head(4)
    return float(near["impliedVolatility"].mean())


def iv_level(iv, closes):
    """0-100: where IV sits in the past year's range of 20-day realized volatility"""
    if iv is None or len(closes) < 30:
        return None
    vol = closes.tail(273).pct_change().rolling(20).std() * math.sqrt(252)
    low, high = vol.quantile(0.10), vol.quantile(0.90)
    if pd.isna(low) or pd.isna(high):
        return None
    if high <= low:
        return 50.0
    return round(max(0.0, min(100.0, (iv - low) / (high - low) * 100)), 1)


# Payoffs
def _leg(action, kind, strike, expiry, qty=1):
    return {"action": action, "type": kind, "strike": strike, "qty": qty, "expiry": expiry}


def _sign(leg):
    return leg["qty"] if leg["action"] == "BUY" else -leg["qty"]


def _leg_value(leg, price, years_left, iv):
    """Value per share at this stock price, with this much time left on the leg"""
    call = leg["type"] == "CALL"
    if years_left <= 0:
        return max(0.0, price - leg["strike"]) if call else max(0.0, leg["strike"] - price)
    if price <= 0:
        return 0.0 if call else leg["strike"] * math.exp(-RISK_FREE_RATE * years_left)
    return bs_greeks(price, leg["strike"], years_left, RISK_FREE_RATE, iv, leg["type"])["price"]


def payoff(legs, spot, iv) -> dict:
    """Profit in dollars when the first leg expires, for one contract of each leg.

    legs need action, type, strike, qty, price and expiry. If every leg expires
    together this is exact. If not, the later legs are valued with Black-Scholes.
    """
    first = min(leg["expiry"] for leg in legs)
    left = [(date.fromisoformat(leg["expiry"]) - date.fromisoformat(first)).days / 365 for leg in legs]
    exact = not any(left)
    cost = sum(_sign(leg) * leg["price"] for leg in legs)

    def pnl(s):
        return (sum(_sign(leg) * _leg_value(leg, s, t, iv) for leg, t in zip(legs, left)) - cost) * 100

    strikes = sorted({leg["strike"] for leg in legs})
    # Past the last strike every call moves dollar for dollar with the stock
    slope = sum(_sign(leg) for leg in legs if leg["type"] == "CALL")
    far = max(spot, strikes[-1]) * 4
    if exact:
        points = [0.0, *strikes, far]            # straight lines between these
    else:
        points = sorted({0.0, *strikes, *(far * i / 1600 for i in range(1601))})
    values = [pnl(s) for s in points]

    evens = []
    for (s0, v0), (s1, v1) in zip(zip(points, values), zip(points[1:], values[1:])):
        if (v0 < 0 < v1) or (v1 < 0 < v0):
            evens.append(s0 + (s1 - s0) * -v0 / (v1 - v0))
        elif v1 == 0 and v0 != 0:
            evens.append(s1)
    if slope and values[-1] * slope < 0:         # crosses zero further out than we looked
        evens.append(far - values[-1] / (slope * 100))

    lo = max(0.0, min(strikes[0], spot) * 0.75)
    hi = max(strikes[-1], spot) * 1.25
    chart = sorted({lo + (hi - lo) * i / 80 for i in range(81)} | set(strikes) | {e for e in evens if lo < e < hi})
    gain, loss = max(values), min(values)
    return {
        "payoff": {"prices": [round(s, 2) for s in chart], "pnl": [round(pnl(s), 2) for s in chart]},
        "breakevens": [round(e, 2) for e in evens],
        "max_gain": None if slope > 0 else round(max(gain, 0.0), 2),
        "max_loss": None if slope < 0 else round(max(-loss, 0.0), 2),
        "max_gain_unlimited": slope > 0, "max_loss_unlimited": slope < 0,
        "payoff_note": None if exact else (
            f"The legs expire on different days, so this is an estimate of the position on {first}, "
            "when the first one expires. It assumes implied volatility stays the same."),
    }


# Build trades
def _round_strike(raw, spot):
    """A strike that probably exists"""
    if spot < 20:
        return round(raw * 2) / 2 if spot >= 5 else round(raw, 1)
    if spot < 100:
        return round(raw * 2) / 2
    if spot < 500:
        return float(round(raw))
    return float(round(raw / 5) * 5)


TWO_EXPIRY = {"calendar_spread", "diagonal_spread", "pmcc"}


def _legs(sid, k, spot, trend, near, far):
    """The legs of a strategy. k(1.05) is the strike 5% above the current price."""
    buy = lambda kind, strike, exp=far, qty=1: _leg("BUY", kind, strike, exp, qty)
    sell = lambda kind, strike, exp=far, qty=1: _leg("SELL", kind, strike, exp, qty)
    atm = k(1.0)
    if sid == "iron_condor":
        return [sell("CALL", k(1.05)), buy("CALL", k(1.10)), sell("PUT", k(0.95)), buy("PUT", k(0.90))]
    if sid == "iron_butterfly":
        return [sell("CALL", atm), sell("PUT", atm), buy("CALL", k(1.05)), buy("PUT", k(0.95))]
    if sid == "bull_put_spread":
        return [sell("PUT", k(0.97)), buy("PUT", k(0.92))]
    if sid == "bear_call_spread":
        return [sell("CALL", k(1.03)), buy("CALL", k(1.08))]
    if sid == "jade_lizard":
        return [sell("PUT", k(0.97)), sell("CALL", k(1.03)), buy("CALL", k(1.08))]
    if sid == "bwb_call":
        return [buy("CALL", atm), sell("CALL", k(1.05), qty=2), buy("CALL", k(1.12))]
    if sid == "bwb_put":
        return [buy("PUT", k(0.88)), sell("PUT", k(0.95), qty=2), buy("PUT", atm)]
    if sid == "put_ratio_spread":
        return [buy("PUT", k(0.97)), sell("PUT", k(0.92), qty=2)]
    if sid == "calendar_spread":
        return [sell("CALL", atm, near), buy("CALL", atm)]
    if sid == "diagonal_spread":
        return [sell("CALL", k(1.05), near), buy("CALL", k(0.97))]
    if sid == "pmcc":
        return [buy("CALL", k(0.75)), sell("CALL", k(1.05), near)]
    if sid == "short_strangle":
        return [sell("CALL", k(1.05)), sell("PUT", k(0.95))]
    if sid == "short_straddle":
        return [sell("CALL", atm), sell("PUT", atm)]
    if sid == "the_wheel":
        return [sell("PUT", k(0.97))]
    # long_call_put: one leg, on the side the trend points to
    return [buy("PUT" if trend == "bearish" else "CALL", atm)]


def pick_expiries(sid, exps, target, dte_min=None, dte_max=None):
    """(near, far) expirations. They're the same for most strategies.

    dte_min and dte_max limit the far one. The near one is about 30 days out.
    """
    exps = [e for e in exps if dte(e) > 0]
    far_ok = [e for e in exps if (dte_min is None or dte(e) >= dte_min) and (dte_max is None or dte(e) <= dte_max)]
    if sid not in TWO_EXPIRY:
        far = nearest_expiry(far_ok, target)
        return far, far
    if sid == "pmcc" and dte_min is None:
        far_ok = [e for e in far_ok if dte(e) >= 180] or far_ok
    far_ok = [e for e in far_ok if e > min(exps)] if exps else []
    far = nearest_expiry(far_ok, target)
    near = nearest_expiry([e for e in exps if far and e < far], 30)
    # Leave the long leg at least two weeks after the short one, if we can
    if far and near and dte(far) - dte(near) < 14:
        later = [e for e in far_ok if dte(e) - dte(near) >= 14]
        if later:
            far = nearest_expiry(later, target)
    return (near, far) if near and far else (None, None)


def build_trade(strategy, spot, iv, exps, trend="consolidating", dte_min=None, dte_max=None):
    """Picks expirations and strikes for a strategy, or None if nothing fits.

    credit_debit is positive for a credit and negative for a debit.
    """
    sid = strategy["id"]
    near, far = pick_expiries(sid, exps, strategy.get("dte_entry", 45), dte_min, dte_max)
    if not far or not iv or iv <= 0:
        return None
    legs = _legs(sid, lambda pct: _round_strike(spot * pct, spot), spot, trend, near, far)
    for leg in legs:
        leg["price"] = bs_greeks(spot, leg["strike"], dte(leg["expiry"]) / 365, RISK_FREE_RATE, iv, leg["type"])["price"]
    if len({(leg["type"], leg["strike"], leg["expiry"]) for leg in legs}) < len(legs):
        return None                      # two legs rounded to the same strike, so it's not this strategy
    cost = sum(_sign(leg) * leg["price"] for leg in legs)
    return {
        "expiry": near, "dte": dte(near), "long_expiry": far, "long_dte": dte(far), "legs": legs,
        "credit_debit": round(-cost * 100, 2) or 0.0,
        "profit_target_pct": strategy.get("profit_target_pct", 50),
        "pricing_note": "Prices are model estimates. Check the real bid and ask before trading.",
        **payoff(legs, spot, iv),
    }


# Score a ticker
def score_ticker(symbol, strategy_id, overrides=None, data=None):
    """Scores one ticker for a strategy, None if the data is missing.

    overrides can change ivr_min, ivr_max, rsi_signal, iv_regime and
    trend_requirement, plus dte_min, dte_max and take_profit for the trade.
    data is {closes, expirations, iv} from gather().
    """
    overrides = dict(overrides or {})
    dte_min, dte_max = overrides.pop("dte_min", None), overrides.pop("dte_max", None)
    take_profit = overrides.pop("take_profit", None)
    strategy = {**STRATEGY_CONFIGS[strategy_id], **overrides, "id": strategy_id}
    if take_profit is not None:
        strategy["profit_target_pct"] = take_profit
    if not data or len(data["closes"]) < 20:
        return None

    closes = data["closes"]
    spot = float(closes.iloc[-1])
    iv, exps = data["iv"], data["expirations"] or []
    ivr = iv_level(iv, closes)
    rsi = compute_rsi(closes)
    reasons = []
    score_pts = 0   # out of 100

    ma20 = float(closes.tail(20).mean())
    ma50 = float(closes.tail(50).mean()) if len(closes) >= 50 else ma20
    ma200 = float(closes.tail(200).mean()) if len(closes) >= 200 else None

    if spot > ma20 and spot > ma50:
        trend = 'bullish'
    elif spot < ma20 and spot < ma50:
        trend = 'bearish'
    else:
        trend = 'consolidating'

    # IV rank (35 pts)
    ivr_min = strategy.get('ivr_min')
    ivr_max = strategy.get('ivr_max')

    if ivr is not None:
        if ivr_min is not None and ivr < ivr_min:
            reasons.append(f'IV level {ivr:.0f} is below the minimum ({ivr_min:g})')
        elif ivr_max is not None and ivr > ivr_max:
            reasons.append(f'IV level {ivr:.0f} is above the maximum ({ivr_max:g})')
        else:
            score_pts += 35
            reasons.append(f'IV level {ivr:.0f} — meets strategy criteria')
    else:
        score_pts += 18   # partial credit
        reasons.append('IV data limited — scoring on technicals only')

    # RSI (25 pts)
    rsi_signal = strategy.get('rsi_signal', 'neutral')
    if rsi_signal == 'oversold':
        if rsi < 35:
            score_pts += 25
            reasons.append(f'RSI {rsi:.1f} oversold — favorable for strategy')
        elif rsi < 45:
            score_pts += 13
            reasons.append(f'RSI {rsi:.1f} slightly oversold')
        else:
            reasons.append(f'RSI {rsi:.1f} — strategy wants RSI < 35')
    elif rsi_signal == 'overbought':
        if rsi > 65:
            score_pts += 25
            reasons.append(f'RSI {rsi:.1f} overbought — favorable for strategy')
        elif rsi > 55:
            score_pts += 13
            reasons.append(f'RSI {rsi:.1f} slightly overbought')
        else:
            reasons.append(f'RSI {rsi:.1f} — strategy wants RSI > 65')
    elif rsi_signal == 'any':
        score_pts += 20
    else:  # neutral
        if 35 <= rsi <= 65:
            score_pts += 25
            reasons.append(f'RSI {rsi:.1f} — neutral range favors strategy')
        else:
            score_pts += 12
            reasons.append(f'RSI {rsi:.1f} — strategy prefers neutral RSI 35–65')

    # Trend (20 pts)
    trend_req = strategy.get('trend_requirement', 'any')
    if trend_req in ('any', None):
        score_pts += 20
    elif trend_req in ('above_200sma', 'bullish'):
        # both of these mean uptrend
        if ma200 is not None and spot > ma200:
            score_pts += 20
            reasons.append('Price above MA200 — uptrend confirmed')
        elif trend == 'bullish':
            score_pts += 15
            reasons.append('Price above MA20/MA50 — short-term bullish')
        else:
            reasons.append(f'Trend is {trend} — strategy wants bullish')
    elif trend_req in ('below_200sma', 'bearish'):
        if ma200 is not None and spot < ma200:
            score_pts += 20
            reasons.append('Price below MA200 — downtrend confirmed')
        elif trend == 'bearish':
            score_pts += 15
            reasons.append('Price below MA20/MA50 — short-term bearish')
        else:
            reasons.append(f'Trend is {trend} — strategy wants bearish')
    elif trend_req == 'consolidating':
        if trend == 'consolidating':
            score_pts += 20
            reasons.append('Price consolidating — ideal for neutral strategies')
        else:
            score_pts += 8
            reasons.append(f'Trend is {trend} — strategy prefers consolidation')

    # IV level (20 pts)
    iv_regime = strategy.get('iv_regime', 'any')
    if iv_regime == 'any':
        score_pts += 20
    elif ivr is not None:
        if iv_regime == 'high' and ivr >= 50:
            score_pts += 20
            reasons.append('IV is high for this stock — premium selling conditions')
        elif iv_regime == 'low' and ivr < 40:
            score_pts += 20
            reasons.append('IV is low for this stock — premium buying conditions')
        elif iv_regime == 'high' and ivr < 50:
            reasons.append(f'IV too low (level {ivr:.0f}) — strategy wants elevated IV')
        elif iv_regime == 'low' and ivr >= 40:
            reasons.append(f'IV elevated (level {ivr:.0f}) — strategy wants low IV')

    # Final signal
    confidence = min(100, max(0, score_pts))
    if confidence >= 65:
        signal = 'OPEN'
    elif confidence >= 38:
        signal = 'MONITOR'
    else:
        signal = 'AVOID'

    trade = build_trade(strategy, spot, iv, exps, trend, dte_min, dte_max)
    note = None
    if trade is None:
        if not exps:
            note = "No options data for this ticker right now."
        elif iv is None:
            note = "No implied volatility for this ticker right now, so there is no trade to price."
        elif dte_min is not None or dte_max is not None:
            note = "No expiration fits the days you asked for."
        else:
            note = "No expirations or strikes fit this strategy."
        if signal == 'OPEN':
            signal = 'MONITOR'

    return {
        'ticker': symbol, 'signal': signal, 'confidence': confidence, 'reasons': reasons,
        'spot': round(spot, 2),
        'current_iv': round(iv * 100, 1) if iv is not None else None,
        'ivr': ivr, 'ivr_basis': IVR_BASIS,
        'rsi': round(rsi, 1), 'trend': trend,
        'suggested_trade': trade, 'trade_note': note,
    }


def gather(tickers) -> dict:
    """Prices, expirations and IV for each ticker. IV comes from the expiration closest to
    30 days, since the nearest one swings around too much.
    """
    bars = market.daily_many(tickers, "2y")
    out = {}
    for sym in tickers:
        if sym in bars:
            out[sym] = {"closes": bars[sym].value["Close"], "expirations": None, "iv": None}
    exps = market.expirations_many(list(out))
    wanted = {s: nearest_expiry([e for e in (exps.get(s) or []) if dte(e) >= 7] or exps.get(s), 30) for s in out}
    chains = market.chains_many([(s, e) for s, e in wanted.items() if e])
    for s, d in out.items():
        d["expirations"] = exps.get(s)
        chain = chains.get((s, wanted[s]))
        if chain is not None:
            d["iv"] = atm_iv(chain, float(d["closes"].iloc[-1]))
    return out


# Used by the routes
def recommend_for_strategy(strategy_id, tickers, overrides=None):
    """Scores every ticker, highest confidence first and AVOID last"""
    data = gather(tickers)
    results = [r for r in (score_ticker(s, strategy_id, overrides, data.get(s)) for s in tickers) if r]
    order = {'OPEN': 0, 'MONITOR': 1, 'AVOID': 2}
    results.sort(key=lambda x: (order[x['signal']], -x['confidence']))
    return results
