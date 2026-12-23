"""Options signals: Black-Scholes, payoffs, scoring and building trades.

A strategy is only a list of legs. Cost, max gain, max loss, break-evens and the
payoff chart all come from adding up what the legs are worth, so they can't disagree.
Strikes and prices come from the real option chain, halfway between the bid and the ask.
Black-Scholes fills in when there's no quote, and values the later leg of two-date trades.
"""
import math
from datetime import date

import pandas as pd

from . import indicators as ind
from . import market

# Constants
RISK_FREE_RATE = 0.05   # only used when we can't get the Treasury bill rate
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


def bs_price(S, K, T, r, sigma, option_type='call', q=0.0):
    """Only the price from bs_greeks, for when it's needed thousands of times"""
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return 0.0
    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T
    S, strike = S * math.exp(-q * T), K * math.exp(-r * T)
    if option_type.lower() == 'call':
        price = S * _norm_cdf(d1) - strike * _norm_cdf(d2)
    else:
        price = strike * _norm_cdf(-d2) - S * _norm_cdf(-d1)
    return round(max(price, 0.0), 4)


def bs_greeks(S, K, T, r, sigma, option_type='call', q=0.0):
    """Black-Scholes price and Greeks.

    T is in years, sigma is a decimal (0.25 for 25%) and q is the yearly dividend yield.
    Theta is per day, vega is per 1% move in IV.
    """
    if T <= 0 or sigma <= 0 or S <= 0 or K <= 0:
        return {'price': 0.0, 'delta': 0.0, 'gamma': 0.0, 'theta': 0.0, 'vega': 0.0}

    sqrt_T = math.sqrt(T)
    d1 = (math.log(S / K) + (r - q + 0.5 * sigma ** 2) * T) / (sigma * sqrt_T)
    d2 = d1 - sigma * sqrt_T

    n_d1 = _norm_pdf(d1)
    discount = math.exp(-r * T)
    paid_out = math.exp(-q * T)          # what's left of the stock after the dividends
    S = S * paid_out

    if option_type.lower() == 'call':
        price = S * _norm_cdf(d1) - K * discount * _norm_cdf(d2)
        delta = paid_out * _norm_cdf(d1)
        theta = (-(S * n_d1 * sigma) / (2 * sqrt_T) + q * S * _norm_cdf(d1)
                 - r * K * discount * _norm_cdf(d2)) / 365
    else:
        price = K * discount * _norm_cdf(-d2) - S * _norm_cdf(-d1)
        delta = paid_out * (_norm_cdf(d1) - 1.0)
        theta = (-(S * n_d1 * sigma) / (2 * sqrt_T) - q * S * _norm_cdf(-d1)
                 + r * K * discount * _norm_cdf(-d2)) / 365

    gamma = n_d1 * paid_out ** 2 / (S * sigma * sqrt_T)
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


def quoted(chain, kind) -> dict:
    """{strike: (bid, ask)} for the options someone is really bidding on"""
    side = chain.calls if kind == "CALL" else chain.puts
    if not {"strike", "bid", "ask"}.issubset(side.columns):
        return {}
    return {float(k): (float(b), float(a)) for k, b, a in zip(side["strike"], side["bid"], side["ask"]) if 0 < b <= a}


def implied_vol(price, S, K, T, r, q, kind):
    """The volatility that gives this price, or None if no volatility does"""
    low, high = 0.01, 5.0
    value = lambda v: bs_price(S, K, T, r, v, kind, q)
    if T <= 0 or not value(low) < price < value(high):
        return None
    for _ in range(40):
        mid = (low + high) / 2
        low, high = (mid, high) if value(mid) < price else (low, mid)
    return mid


def carry(chain, spot, years, r):
    """The dividend yield the market expects until then, from the gap between calls and puts at the
    same strike. 0 if there aren't enough quotes.
    """
    calls, puts = quoted(chain, "CALL"), quoted(chain, "PUT")
    both = sorted(set(calls) & set(puts), key=lambda k: abs(k - spot))[:4]
    if years <= 0 or not both or abs(both[0] / spot - 1) > 0.05:
        return 0.0
    gaps = sorted(sum(calls[k]) / 2 - sum(puts[k]) / 2 + k * math.exp(-r * years) for k in both)
    left = (gaps[(len(gaps) - 1) // 2] + gaps[len(gaps) // 2]) / 2 / spot
    q = -math.log(left) / years if left > 0 else 0.0
    return q if -0.5 < q < 0.5 else 0.0          # past this it's bad quotes, not dividends


def atm_iv(chain, spot, years=0.0, r=RISK_FREE_RATE):
    """Average IV of the calls and puts closest to the current price, or None.

    Worked out from the bid and ask when there are any, because Yahoo's own IV ignores dividends
    and can be from an old trade.
    """
    if years > 0:
        q, found = carry(chain, spot, years, r), []
        for kind in ("CALL", "PUT"):
            near = sorted(quoted(chain, kind).items(), key=lambda x: abs(x[0] - spot))[:2]
            found += [implied_vol((b + a) / 2, spot, k, years, r, q, kind) for k, (b, a) in near if abs(k / spot - 1) < 0.1]
        found = [v for v in found if v]
        if len(found) >= 2:
            return sum(found) / len(found)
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


def _leg_value(leg, price, years_left, iv, r=RISK_FREE_RATE, q=0.0):
    """Value per share at this stock price, with this much time left on the leg"""
    call = leg["type"] == "CALL"
    if years_left <= 0:
        return max(0.0, price - leg["strike"]) if call else max(0.0, leg["strike"] - price)
    if price <= 0:
        return 0.0 if call else leg["strike"] * math.exp(-r * years_left)
    return bs_price(price, leg["strike"], years_left, r, leg.get("iv") or iv, leg["type"], q)


def payoff(legs, spot, iv, r=RISK_FREE_RATE, q=0.0) -> dict:
    """Profit in dollars when the first leg expires, for one contract of each leg.

    legs need action, type, strike, qty, price and expiry. If every leg expires
    together this is exact. If not, the later legs are valued with Black-Scholes.
    """
    first = min(leg["expiry"] for leg in legs)
    left = [(date.fromisoformat(leg["expiry"]) - date.fromisoformat(first)).days / 365 for leg in legs]
    exact = not any(left)
    cost = sum(_sign(leg) * leg["price"] for leg in legs)

    def pnl(s):
        return (sum(_sign(leg) * _leg_value(leg, s, t, iv, r, q) for leg, t in zip(legs, left)) - cost) * 100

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


def _listed(legs, chains) -> bool:
    """Moves each leg to a strike that exists, with a quote if possible. Legs that are meant to share
    a strike still do. False if the chain has nothing for them.
    """
    for target in {leg["strike"] for leg in legs}:
        group = [leg for leg in legs if leg["strike"] == target]
        sides = [chains[leg["expiry"]].calls if leg["type"] == "CALL" else chains[leg["expiry"]].puts for leg in group]
        live = set.intersection(*(set(quoted(chains[leg["expiry"]], leg["type"])) for leg in group))
        strikes = live or set.intersection(*({float(k) for k in side["strike"]} for side in sides))
        if not strikes:
            return False
        for leg in group:
            leg["target"] = min(strikes, key=lambda k: (abs(k - target), k))
    for leg in legs:
        leg["strike"] = leg.pop("target")
    return True


def build_trade(strategy, spot, iv, exps, trend="consolidating", dte_min=None, dte_max=None, chains=None, r=RISK_FREE_RATE,
                use_quotes=True):
    """Picks expirations and strikes for a strategy, or None if nothing fits.

    credit_debit is positive for a credit and negative for a debit. chains is {expiration: chain}.
    Without it the strikes are guesses and the prices come from the model.
    """
    sid = strategy["id"]
    near, far = pick_expiries(sid, exps, strategy.get("dte_entry", 45), dte_min, dte_max)
    if not far or not iv or iv <= 0:
        return None
    real = bool(chains) and near in chains and far in chains
    legs = _legs(sid, (lambda pct: spot * pct) if real else (lambda pct: _round_strike(spot * pct, spot)), spot, trend, near, far)
    if real and not _listed(legs, chains):
        return None
    q = {e: carry(chains[e], spot, dte(e) / 365, r) if real else 0.0 for e in {near, far}}
    for leg in legs:
        years, leg["quoted"] = dte(leg["expiry"]) / 365, False
        leg["price"] = bs_price(spot, leg["strike"], years, r, iv, leg["type"], q[leg["expiry"]])
        bid_ask = quoted(chains[leg["expiry"]], leg["type"]).get(leg["strike"]) if real and use_quotes else None
        if bid_ask:
            leg.update(bid=bid_ask[0], ask=bid_ask[1], price=round(sum(bid_ask) / 2, 4), quoted=True)
            leg["iv"] = implied_vol(leg["price"], spot, leg["strike"], years, r, q[leg["expiry"]], leg["type"])
    if len({(leg["type"], leg["strike"], leg["expiry"]) for leg in legs}) < len(legs):
        return None                      # two legs rounded to the same strike, so it's not this strategy
    cost = sum(_sign(leg) * leg["price"] for leg in legs)
    result = payoff(legs, spot, iv, r, q[far])
    if 0 in (result["max_gain"], result["max_loss"]) and any(leg["quoted"] for leg in legs):
        # No real trade is free money or a sure loss, so these quotes are too old or too wide to use
        return build_trade(strategy, spot, iv, exps, trend, dte_min, dte_max, chains, r, use_quotes=False)
    return {
        "expiry": near, "dte": dte(near), "long_expiry": far, "long_dte": dte(far), "legs": legs,
        "credit_debit": round(-cost * 100, 2) or 0.0,
        "profit_target_pct": strategy.get("profit_target_pct", 50),
        "quoted": all(leg["quoted"] for leg in legs), "pricing_note": _pricing_note(legs),
        **result,
    }


def _pricing_note(legs) -> str:
    n = sum(leg["quoted"] for leg in legs)
    if not n:
        return "Prices are model estimates. Check the real bid and ask before trading."
    note = "Prices are halfway between the last bid and ask. Expect to do a little worse."
    if n < len(legs):
        note += " Legs without a quote are model estimates."
    if any(leg["quoted"] and leg["ask"] - leg["bid"] > 0.25 * leg["price"] for leg in legs):
        note += " At least one leg has a wide gap between bid and ask, so getting in and out costs a lot."
    return note


# Score a ticker
def score_ticker(symbol, strategy_id, overrides=None, data=None):
    """Scores one ticker for a strategy, None if the data is missing.

    overrides can change ivr_min, ivr_max, rsi_signal, iv_regime and
    trend_requirement, plus dte_min, dte_max and take_profit for the trade.
    data is {closes, expirations, iv, chains, rate} from gather().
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
    rsi = ind.last_value(ind.wilder_rsi(closes), 50.0)            # the same RSI as everywhere else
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
            reasons.append(f'RSI {rsi:.1f} oversold, which this strategy looks for')
        elif rsi < 45:
            score_pts += 13
            reasons.append(f'RSI {rsi:.1f} slightly oversold')
        else:
            reasons.append(f'RSI {rsi:.1f} — strategy wants RSI < 35')
    elif rsi_signal == 'overbought':
        if rsi > 65:
            score_pts += 25
            reasons.append(f'RSI {rsi:.1f} overbought, which this strategy looks for')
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
            reasons.append('IV is high for this stock, so its options cost more than usual')
        elif iv_regime == 'low' and ivr < 40:
            score_pts += 20
            reasons.append('IV is low for this stock, so its options cost less than usual')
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

    trade = build_trade(strategy, spot, iv, exps, trend, dte_min, dte_max, data.get("chains"),
                        data.get("rate", RISK_FREE_RATE))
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


def gather(tickers, strategy_id=None, dte_min=None, dte_max=None) -> dict:
    """Prices, expirations, IV and the option chains the strategy needs, for each ticker. IV comes from
    the expiration closest to 30 days, since the nearest one swings around too much.
    """
    bars = market.daily_many(tickers, "2y")
    out = {}
    for sym in tickers:
        if sym in bars:
            out[sym] = {"closes": bars[sym].value["Close"], "expirations": None, "iv": None}
    exps = market.expirations_many(list(out))
    wanted = {s: nearest_expiry([e for e in (exps.get(s) or []) if dte(e) >= 7] or exps.get(s), 30) for s in out}
    need = {s: set() for s in out}
    if strategy_id:
        for s in out:
            near, far = pick_expiries(strategy_id, exps.get(s) or [], STRATEGY_CONFIGS[strategy_id]["dte_entry"], dte_min, dte_max)
            need[s] = {near, far} - {None}
    chains = market.chains_many([(s, e) for s in out for e in sorted({wanted[s], *need[s]} - {None})])
    rate = market.risk_free(RISK_FREE_RATE) if chains else RISK_FREE_RATE
    for s, d in out.items():
        d.update(expirations=exps.get(s), rate=rate, chains={e: c for (t, e), c in chains.items() if t == s})
        chain = d["chains"].get(wanted[s])
        if chain is not None:
            d["iv"] = atm_iv(chain, float(d["closes"].iloc[-1]), dte(wanted[s]) / 365, rate)
    return out


# Used by the routes
def recommend_for_strategy(strategy_id, tickers, overrides=None):
    """Scores every ticker, highest confidence first and AVOID last"""
    data = gather(tickers, strategy_id, *((overrides or {}).get(k) for k in ("dte_min", "dte_max")))
    results = [r for r in (score_ticker(s, strategy_id, overrides, data.get(s)) for s in tickers) if r]
    order = {'OPEN': 0, 'MONITOR': 1, 'AVOID': 2}
    results.sort(key=lambda x: (order[x['signal']], -x['confidence']))
    return results
