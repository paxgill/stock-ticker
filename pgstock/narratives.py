"""Writes the market summary and trade descriptions from templates, no AI"""
from datetime import date

from . import market

# Market summary

INDICES = {
    "^GSPC": "S&P 500",
    "^IXIC": "Nasdaq",
    "^DJI":  "Dow Jones",
}


def fetch_index_data() -> dict:
    """Price and change for the three big indexes"""
    results = {}
    for sym, r in market.daily_many(list(INDICES), "1mo").items():
        closes = r.value["CloseRaw"]
        if len(closes) < 2:
            continue
        cur, (change, pct) = float(closes.iloc[-1]), market.day_change(r.value)
        results[sym] = {"name": INDICES[sym], "price": round(cur, 2), "pct": round(pct, 2),
                        "change": round(change, 2), "date": closes.index[-1].date().isoformat(), "stale": r.stale}
    return results


def _magnitude_verb(pct: float) -> str:
    a = abs(pct)
    if a >= 2.0:
        return "surged" if pct > 0 else "plunged"
    if a >= 1.0:
        return "gained" if pct > 0 else "fell"
    if a >= 0.3:
        return "rose" if pct > 0 else "slipped"
    return "was little changed"


def _index_phrase(name: str, pct: float) -> str:
    """Example: the S&P 500 gained 0.72%"""
    if abs(pct) < 0.3:
        return f"the {name} was little changed ({pct:+.2f}%)"
    return f"the {name} {_magnitude_verb(pct)} {abs(pct):.2f}%"


def _when(indices: dict) -> str:
    """Which day these numbers are from"""
    days = [v["date"] for v in indices.values() if v.get("date")]
    if not days:
        return "At the last update"
    day, now = date.fromisoformat(max(days)), market.now_et()
    if day == now.date():
        return "So far today" if (now.hour, now.minute) < (16, 0) else "Today"
    return f"On {day:%A, %B} {day.day}"


def generate_market_summary(indices: dict) -> str:
    """2-3 sentence market summary from fetch_index_data(). It only says what the numbers say."""
    names = [("^GSPC", "S&P 500"), ("^IXIC", "Nasdaq"), ("^DJI", "Dow")]
    got = [(name, indices[sym]["pct"]) for sym, name in names if indices and indices.get(sym)]
    if not got:
        return "Market index data is unavailable at this time."
    phrases = [_index_phrase(n, p) for n, p in got]
    listed = phrases[0] if len(phrases) == 1 else ", ".join(phrases[:-1]) + (", and " if len(phrases) > 2 else " and ") + phrases[-1]
    out = [f"{_when(indices)}, {listed}."]
    up = sum(p > 0 for _, p in got)
    if len(got) > 1:
        size = abs(sum(p for _, p in got) / len(got))
        if up == len(got) or up == 0:
            word = "up" if up else "down"
            out.append(f"All of them are {word}, {'by a lot for one day' if size >= 1.5 else 'by a normal amount' if size >= 0.3 else 'but barely'}.")
        else:
            out.append(f"It's mixed: {up} up and {len(got) - up} down.")
        top, low = max(got, key=lambda g: g[1]), min(got, key=lambda g: g[1])
        if top[1] - low[1] >= 0.5:
            out.append(f"The {top[0]} did best and the {low[0]} did worst, {top[1] - low[1]:.1f} points apart.")
    return " ".join(out)


# Trade description

_SCALE = "On this scale 0 is the most bearish, 50 is neutral and 100 is the most bullish."


# What each family says when it's positive and when it's negative
_FAMILY_TEXT = {
    "trend": ("the trend is up", "the trend is down"),
    "momentum": ("past returns are strong", "past returns are weak"),
    "volume_flow": ("volume leans toward buyers", "volume leans toward sellers"),
    "oscillator": ("the price looks low for the short term", "the price looks high for the short term"),
}


def _listed(items: list) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _plain_note(note: str) -> str:
    return note.replace(" — capped to HOLD", "").replace("; capped to HOLD", "")


def generate_trade_description(analysis: dict) -> str:
    """A few plain sentences on why a ticker got its rating, takes one entry from /api/suggestions.

    It only repeats what the families scored, so it can't say something the score didn't use.
    """
    symbol = analysis.get("symbol", "?")
    signal = analysis.get("signal", "HOLD")
    score = analysis.get("confidence", 50)
    limits = analysis.get("thresholds") or {}
    notes = (analysis.get("confirmations") or {}).get("notes") or []

    if signal == "HOLD":
        if notes:
            out = [f"The rules rate {symbol} a HOLD with a score of {score}. {_plain_note(notes[-1])}."]
        else:
            lean = "leaning bullish" if score >= 55 else "leaning bearish" if score <= 45 else "with no clear direction"
            out = [f"The rules rate {symbol} a HOLD with a score of {score}, {lean}."]
        side = 1 if score >= 50 else -1
    else:
        side = 1 if signal == "BUY" else -1
        limit = limits.get(signal.lower())
        past = abs(score - limit) if limit is not None else abs(score - 50)
        strength = "strong" if past >= 12 else "moderate" if past >= 5 else "borderline"
        out = [f"The rules rate {symbol} a {strength} {signal} with a score of {score}."]
    out.append(_SCALE)

    families = analysis.get("families") or {}
    ranked = sorted(((k, f.get("score") or 0, f.get("contribution") or 0) for k, f in families.items() if k in _FAMILY_TEXT),
                    key=lambda f: -abs(f[2]))
    said = lambda way: [_FAMILY_TEXT[k][0 if score > 0 else 1] for k, score, _ in ranked if abs(score) > 0.15 and score * way > 0]
    agree, against = said(side), said(-side)
    if agree:
        out.append(f"{'Pulling it up' if side > 0 else 'Pulling it down'}: {_listed(agree)}.")
    if against:
        out.append(f"Against that: {_listed(against)}.")

    # The engine's own words for the one indicator that counted most
    def pull(s):
        fam = families.get(s.get("family")) or {}
        return (s.get("score") or 0) * (fam.get("eff_weight") or 0) / max(1, len(fam.get("members") or [1]))
    top = max(analysis.get("signals") or [], key=lambda s: pull(s) * side, default=None)
    if top and pull(top) * side > 0:
        out.append(f"Biggest single clue: {top['reason'].rstrip('.')}.")
    return " ".join(out)


# Options plan
def _money(x):
    return f"${x:,.0f}"


def _strike(x):
    return f"${x:,.2f}".removesuffix(".00")


def _find(legs, kind, action):
    return next((_strike(l["strike"]) for l in legs if l["type"] == kind and l["action"] == action), None)


def _plan_summary(sid, ticker, trade, spot):
    """One sentence on what the trade is betting on"""
    legs, expiry = trade["legs"], trade["expiry"]
    cd = trade["credit_debit"]
    cash = f"Collect {_money(cd)} now" if cd >= 0 else f"Pay {_money(-cd)} now"
    call_sold, put_sold = _find(legs, "CALL", "SELL"), _find(legs, "PUT", "SELL")
    call_bought, put_bought = _find(legs, "CALL", "BUY"), _find(legs, "PUT", "BUY")
    if sid in ("iron_condor", "short_strangle"):
        return f"{cash}, and keep it if {ticker} stays between {put_sold} and {call_sold} through {expiry}."
    if sid in ("iron_butterfly", "short_straddle"):
        return f"{cash}. It does best if {ticker} closes right at {call_sold} on {expiry}."
    if sid == "bull_put_spread":
        return f"{cash}, and keep it if {ticker} is above {put_sold} on {expiry}."
    if sid == "bear_call_spread":
        return f"{cash}, and keep it if {ticker} is below {call_sold} on {expiry}."
    if sid == "jade_lizard":
        top = trade["payoff"]["pnl"][-1]
        tail = ("The credit covers the call side, so a rally can't lose money." if top >= 0 else
                f"The credit doesn't cover the whole call side, so a big rally loses up to {_money(-top)}.")
        return f"{cash}, and keep it if {ticker} is between {put_sold} and {call_sold} on {expiry}. {tail}"
    if sid == "the_wheel":
        return (f"{cash} for agreeing to buy 100 shares of {ticker} at {put_sold} if it's below that on {expiry}. "
                "If you get the shares, the next step is selling calls against them.")
    if sid == "long_call_put":
        way, strike = ("rises well above", call_bought) if call_bought else ("falls well below", put_bought)
        return f"{cash}. It pays off if {ticker} {way} {strike} by {expiry}."
    if sid in ("bwb_call", "bwb_put", "put_ratio_spread"):
        middle = call_sold or put_sold
        return f"{cash}. It does best if {ticker} closes right at {middle} on {expiry}."
    if sid == "calendar_spread":
        return (f"{cash}. It does best if {ticker} sits near {call_sold} on {expiry}, when the option you sold "
                "expires and the one you bought still has time left.")
    if sid in ("diagonal_spread", "pmcc"):
        return (f"{cash} for a long call at {call_bought}, and sell a shorter one at {call_sold} against it. "
                f"It does best if {ticker} rises to about {call_sold} by {expiry}.")
    return f"{cash} for a {len(legs)}-leg options trade on {ticker} expiring {expiry}."


def _breakeven_text(ticker, trade):
    evens, day = trade["breakevens"], trade["expiry"]
    about = "" if trade["payoff_note"] is None else "about "
    prices, pnl = trade["payoff"]["prices"], trade["payoff"]["pnl"]
    if not evens:
        always = "makes" if pnl and pnl[0] >= 0 else "loses"
        return f"None. On these prices it {always} money wherever {ticker} ends up."
    # Which stretches make money, going up from $0
    edges = [0.0, *evens, float("inf")]
    good = []
    for lo, hi in zip(edges, edges[1:]):
        inside = [v for p, v in zip(prices, pnl) if lo < p < hi]
        if inside and max(inside, key=abs) > 0:
            if lo == 0.0:
                good.append(f"below {about}${hi:,.2f}")
            elif hi == float("inf"):
                good.append(f"above {about}${lo:,.2f}")
            else:
                good.append(f"between {about}${lo:,.2f} and ${hi:,.2f}")
    return f"{ticker} has to be {' or '.join(good)} on {day} for this to make money." if good else \
        "Break-even at " + about + " and ".join(f"${e:,.2f}" for e in evens) + "."


def generate_options_plan(rec: dict, strategy_id: str) -> dict | None:
    """Plain English plan for an options trade from recommend_for_strategy().

    Returns summary, order_lines, max_loss_note, max_gain_note, breakeven,
    exit_plan, is_credit and net_str. Everything comes from the payoff numbers.
    """
    trade = rec.get("suggested_trade")
    if not trade:
        return None
    ticker, day = rec.get("ticker", "?"), trade["expiry"]
    cd, days = trade["credit_debit"], trade["dte"]
    max_gain, max_loss = trade["max_gain"], trade["max_loss"]
    target = trade["profit_target_pct"]
    is_credit = cd >= 0
    estimate = trade["payoff_note"] is not None
    about = "About " if estimate else ""

    order_lines = [f"{l['action']} {l['qty']} × {ticker} {l['expiry']} {_strike(l['strike'])} {l['type']}"
                   f"  @ ${l['price']:.2f} " + (f"(bid {l['bid']:.2f}, ask {l['ask']:.2f})" if l.get("quoted") else "(estimate)")
                   for l in trade["legs"]]

    if max_loss is None:
        loss = ("Unlimited. The higher the stock goes, the more this loses, and there is no cap. "
                "It needs margin approval, and one bad gap can cost far more than you collected.")
    elif not is_credit and abs(max_loss + cd) < 1.5:
        loss = f"{about}{_money(max_loss)}, everything you paid."
    else:
        naked_put = sum(l["qty"] * (1 if l["action"] == "SELL" else -1) for l in trade["legs"] if l["type"] == "PUT") > 0
        loss = f"{about}{_money(max_loss)}" + (", if the stock goes all the way to $0." if naked_put else ", the worst case at expiration.")
        if is_credit:
            loss += " Your broker will hold collateral for it."

    if max_gain is None:
        gain = "No cap. It keeps growing as the stock rises."
    elif is_credit and abs(max_gain - cd) < 1.5:
        gain = f"{_money(max_gain)}, the cash you collected, if every option expires worthless."
    else:
        gain = f"{about}{_money(max_gain)}, if the stock lands on the best price at expiration."

    close_by = max(1, days - 21) if days > 28 else max(1, days // 2)
    out_dte = days - close_by
    when = f"Close whatever is left about {out_dte} days before {day}. Losses move fastest near expiration."
    if max_gain is None or strategy_id == "long_call_put":      # a put's best case is the stock at $0
        goal = f"{_money(-cd * target / 100)} ({target:g}% of what you paid)"
    else:
        goal = f"{_money(max_gain * target / 100)} ({target:g}% of the most it can make)"
    if is_credit:
        # Twice the credit is the usual rule, unless that's nearly the whole possible loss
        stop = 2 * cd if max_loss is None or 2 * cd < 0.9 * max_loss else max_loss / 2
    elif abs(max_loss + cd) < 1.5:
        stop = -cd / 2
    else:
        stop = min(max_gain, max_loss) / 2
    exit_plan = f"Take profit when it's up about {goal}. Consider getting out if it's down {_money(stop)}. {when}"
    return {
        "summary": _plan_summary(strategy_id, ticker, trade, rec.get("spot")),
        "order_lines": order_lines, "max_loss_note": loss, "max_gain_note": gain,
        "breakeven": _breakeven_text(ticker, trade), "exit_plan": exit_plan, "is_credit": is_credit,
        "net_str": f"+{_money(cd)} credit" if is_credit else f"-{_money(-cd)} debit",
    }
